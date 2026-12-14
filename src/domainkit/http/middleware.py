"""Pure-ASGI middleware enforcing the HTTP security baseline.

List them in ``settings.MIDDLEWARE``, outermost first (Django's order). Each
class takes only the wrapped app and reads its options from settings. The
default order:

1. ``ProxyHeadersMiddleware``: the real client address behind a load balancer.
2. ``SecurityHeadersMiddleware``: headers on every response, including errors.
3. ``RequestContextMiddleware``: request id, access log, safe 500 responses,
   for HTTP requests and WebSocket connections.
4. ``AllowedHostsMiddleware``: rejects untrusted ``Host`` headers (logged).
5. ``RequestBodyLimitMiddleware``: rejects oversized bodies, and bodies that
   take too long to arrive (logged).

Add ``CORSMiddleware`` right after ``SecurityHeadersMiddleware`` when browsers
on other origins call the API. Pure ASGI (not ``BaseHTTPMiddleware``) keeps
streaming responses intact and context variables visible to endpoints.
"""

import asyncio
import functools
import ipaddress
import logging
import os
import re
import threading
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from typing import Any, Final

import anyio.lowlevel
from fastapi import status
from starlette.middleware import cors
from starlette.requests import Request
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from domainkit import clock
from domainkit.conf import settings
from domainkit.context import ADDRESS_CACHE as ADDRESS_CACHE
from domainkit.context import MAX_CACHED_ADDRESS as MAX_CACHED_ADDRESS
from domainkit.context import UNMATCHED_PATH as UNMATCHED_PATH
from domainkit.context import (
    RequestContext,
    RoutedRequestContext,
    enter_request,
    leave_request,
)
from domainkit.context import route_template as route_template
from domainkit.http.errors import (
    DATABASE_UNAVAILABLE,
    APIError,
    database_refusal,
    error_response,
    refusal_reason,
)
from domainkit.log import (
    ACCESS_LOGGER,
    SECURITY_LOGGER,
    AccessSampler,
    ThrottledLog,
    log_enabled,
)
from domainkit.reporting import report_error

__all__ = [
    "AllowedHostsMiddleware",
    "CORSMiddleware",
    "ProxyHeadersMiddleware",
    "RequestBodyLimitMiddleware",
    "RequestContextMiddleware",
    "SecurityHeadersMiddleware",
    "body_limit",
    "decide_body_limit",
    "keeps_response",
    "response_unkept",
    "routes_decide_first",
]

REQUEST_ID_HEADER: Final = "X-Request-ID"
_REQUEST_ID_NAME: Final = REQUEST_ID_HEADER.lower().encode("latin-1")
# Accept a proxy's ids only in a safe, bounded format; otherwise mint one.
_REQUEST_ID: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_HOST: Final = re.compile(r"([a-z0-9.-]+|\[[a-f0-9]*:[a-f0-9.:]+\])(?::[0-9]+)?")
"""A valid Host header (lowercased): the host, then an optional port."""
WEBSOCKET_METHOD: Final = "WS"
"""The method a WebSocket connection's request context and access log show."""
_STARTS: Final = frozenset(
    {"http.response.start", "websocket.http.response.start", "websocket.accept"}
)
"""Messages that answer a request (a WebSocket's accept, or its denial)."""
MESSAGE_TOO_BIG: Final = 1009
"""WebSocket close code for a message over ``MAX_REQUEST_BODY_SIZE``."""

access_logger = logging.getLogger(ACCESS_LOGGER)
security_logger = logging.getLogger(SECURITY_LOGGER)
logger = logging.getLogger(__name__)

PEER: Final = "domainkit.peer"
"""Scope key: the socket peer (a trusted proxy) whose headers replaced ``client``."""

TRY_AGAIN_LATER: Final = 1013
"""WebSocket close code: the server is busy."""
INVALID_DATA: Final = 1007
"""WebSocket close code: a value the server cannot take."""


type _Network = ipaddress.IPv4Network | ipaddress.IPv6Network
type RawHeaders = list[tuple[bytes, bytes]]
"""Headers as ASGI messages carry them: lowercase names, latin-1 values."""

UNIX: Final = "unix"
"""In ``TRUSTED_PROXIES``: the peer of a unix socket, which has no address."""
UNIX_PEER: Final = (UNIX, 0)
"""``scope["domainkit.peer"]`` for a proxy that connected over a unix socket."""
_PROXIED: Final = frozenset({"http", "websocket"})


class ProxyHeadersMiddleware:
    """Take the client address and scheme from trusted proxies' headers.

    Only connections from ``TRUSTED_PROXIES`` are believed; ``"unix"``
    there believes the peer of a unix socket, which has no address
    (``scope["client"]`` is None under uvicorn, and has an empty host,
    ``("", "0")``, under Granian). The client is found by walking
    ``X-Forwarded-For`` from the right, through trusted proxies only: it
    is the first hop that is not one, so a client cannot spoof its address
    by sending the header itself, and what it wrote to the left of its own
    hop is never read. Every line of a header counts (some proxies add a
    line instead of extending one), in order. A hop that is no address,
    where the walk stops, is the client's, written by a trusted proxy: the
    client is then the last proxy the walk passed (the peer, if none), and
    a warning says so, throttled (``ThrottledLog``).

    The scheme is the ``PROXY_SCHEME_HEADER`` value (``X-Forwarded-Proto``)
    at the client's place, counted from the right as its address was, or
    the right-most value, the nearest proxy's, when there are fewer. With
    ``PROXY_SCHEME_HEADER = None`` the scheme is never taken from a header:
    set it so when the proxies do not set the header, or a client's own
    value would be read. The proxy's own address stays in
    ``scope["domainkit.peer"]`` (``PEER``; ``UNIX_PEER`` for a unix
    socket), for what only a trusted proxy may say (a client certificate
    it checked). Without trusted proxies this middleware does nothing.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app`` with the configured proxy networks."""
        self.app = app
        trusted = settings.TRUSTED_PROXIES
        self.networks: tuple[_Network, ...] = tuple(
            network for network in trusted if not isinstance(network, str)
        )
        self.unix = UNIX in trusted
        """Whether the peer of a unix socket is a trusted proxy."""
        self.enabled = bool(self.networks) or self.unix
        header = settings.PROXY_SCHEME_HEADER
        self.scheme_header = None if header is None else header.lower().encode()
        """The header that carries the client's scheme, as ASGI names it."""
        self.log = ThrottledLog(security_logger)
        self._addresses: functools._lru_cache_wrapper[tuple[str, bool] | None] = (
            functools.lru_cache(maxsize=ADDRESS_CACHE)(
                functools.partial(_address, self.networks)
            )
        )
        """``address``, remembered: parsing an address costs about 2.5 µs."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Rewrite ``client`` and ``scheme`` for requests from a trusted proxy."""
        client = scope.get("client")
        socket = client if client and client[0] else None  # None: a unix socket.
        if (
            self.enabled
            and scope["type"] in _PROXIED
            and (self.trusted(socket[0]) if socket else self.unix)
        ):
            scope = dict(scope)
            peer = scope[PEER] = socket or UNIX_PEER
            address, place, unreadable = self._walk(_values(scope, b"x-forwarded-for"))
            if address is not None:
                scope["client"] = (address, 0)
            if unreadable:
                self.log.warning(
                    "unreadable_forwarded_for",
                    peer[0],
                    "X-Forwarded-For from trusted proxy %s holds a hop that is "
                    "no address where the client's should be; counting the "
                    "client as %s",
                    peer[0],
                    address or peer[0],
                )
            if self.scheme_header is not None:
                _set_scheme(scope, _values(scope, self.scheme_header), place)
        await self.app(scope, receive, send)

    def trusted(self, address: str) -> bool:
        """Report whether ``address`` belongs to a trusted proxy."""
        found = self.address(address)
        return found is not None and found[1]

    def client_hop(self, hops: list[str]) -> tuple[str, int] | None:
        """The client's hop and its place from the right; None if it is no address.

        The walk goes from the right through trusted proxies and stops at
        the first hop that is not one: the client's. Every hop trusted, the
        left-most is the client. A hop that is no address stops the walk
        too: the client is then the last trusted hop passed, at the
        unreadable hop's place, or None if it is the right-most. Hops may
        carry a port (``203.0.113.9:4711``, ``[2001:db8::1]:443``), and IPv4
        addresses mapped into IPv6 count as IPv4.
        """
        address, place, _ = self._walk(hops)
        return None if address is None else (address, place)

    def _walk(self, hops: list[str]) -> tuple[str | None, int, bool]:
        """``client_hop``'s address and place, and whether a hop was unreadable.

        Only the hops up to the client's are parsed.
        """
        passed: str | None = None
        place = 0
        for place, hop in enumerate(reversed(hops), start=1):
            found = self.address(hop)
            if found is None:
                return passed, place, True
            address, trusted = found
            if not trusted:
                return address, place, False
            passed = address
        return passed, max(place, 1), False

    def address(self, text: str) -> tuple[str, bool] | None:
        """``text`` as an address, and whether a trusted proxy has it; None if not one.

        The address is in its usual form (``_ip``, then ``str``). The last
        ``ADDRESS_CACHE`` texts of up to ``MAX_CACHED_ADDRESS`` characters
        are remembered, so the proxy's own address, and a client seen
        again, are not parsed again.
        """
        if len(text) > MAX_CACHED_ADDRESS:
            return _address(self.networks, text)
        return self._addresses(text)


def _set_scheme(scope: Scope, protos: list[str], place: int) -> None:
    """Set the scheme of ``protos`` at the client's ``place`` from the right.

    With fewer values than that, the right-most is taken: the nearest
    proxy's, never one further left that a client may have written.
    """
    if not protos:
        return
    proto = (protos[-place] if place <= len(protos) else protos[-1]).lower()
    if proto in {"http", "https"}:
        secure = proto == "https"
        if scope["type"] == "websocket":
            scope["scheme"] = "wss" if secure else "ws"
        else:
            scope["scheme"] = proto


def _address(networks: tuple[_Network, ...], text: str) -> tuple[str, bool] | None:
    """``text`` as an address in its usual form, and whether ``networks`` hold it."""
    ip = _ip(text)
    if ip is None:
        return None
    return str(ip), any(ip in network for network in networks)


def _values(scope: Scope, name: bytes) -> list[str]:
    """Every comma-separated value of every ``name`` line (lowercase), in order."""
    return [
        value.strip()
        for key, line in request_headers(scope)
        if key == name
        for value in line.decode("latin-1").split(",")
        if value.strip()
    ]


def _ip(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """``text`` as an address, after any port; IPv4-mapped IPv6 as IPv4."""
    host, port = text, None
    if text.startswith("["):  # [2001:db8::1]:443
        host, bracket, rest = text[1:].partition("]")
        if not bracket or rest[:1] not in {"", ":"}:
            return None
        port = rest[1:] if rest else None
    elif text.count(":") == 1:  # 203.0.113.9:4711
        host, _, port = text.partition(":")
    if port is not None and not port.isdecimal():
        return None
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def request_headers(scope: Scope) -> RawHeaders:
    """``scope["headers"]`` as a list, as ``Headers(scope=scope)`` leaves it.

    ASGI allows any iterable; a list can be read again and again.
    """
    headers = scope["headers"]
    if type(headers) is not list:
        headers = scope["headers"] = list(headers)
    return headers


def refused_caller(scope: Scope) -> str:
    """Whom a refused request is from, for ``ThrottledLog``: its address's key.

    It is the key rate limits count an address by (``address_key``): an
    IPv6 client's network, so a client that changes its address within
    its network is still one caller.
    """
    from domainkit.http.ratelimit import address_key  # It imports this module.

    return address_key(scope)


def request_path(scope: Scope) -> str:
    """The request's path within the application: without its ``root_path``.

    Every list of paths in settings (``PROBE_PATHS``,
    ``RATE_LIMIT_EXEMPT_PATHS``, ``CONCURRENCY_EXEMPT_PATHS``,
    ``AUTHENTICATION_EXEMPT_PATHS``, ``ACCESS_LOG_QUIET_PATHS``) is compared
    with it, so they hold the same under ``--root-path /api`` as without. A
    root path the path does not start with, at a ``/``, is left on.
    """
    path: str = scope["path"]
    # No method call while there is no root path: every request asks.
    if "root_path" not in scope or not scope["root_path"]:
        return path
    root: str = scope["root_path"].rstrip("/")
    if root and path.startswith(root) and path[len(root) : len(root) + 1] in {"", "/"}:
        return path[len(root) :]
    return path


def _header(scope: Scope, name: bytes) -> str | None:
    """The first ``name`` header of ``scope`` (lowercase), as ``Headers`` reads it."""
    headers = scope["headers"]
    if type(headers) is not list:  # request_headers(), inline: once per header read.
        headers = scope["headers"] = list(headers)
    for key, value in headers:
        if key == name:
            found: str = value.decode("latin-1")
            return found
    return None


def set_headers(
    headers: Iterable[tuple[bytes, bytes]], items: Iterable[tuple[bytes, bytes]]
) -> RawHeaders:
    """``headers`` with ``items`` set, as ``MutableHeaders`` sets them one by one.

    A name already there keeps its place, with the new value, and loses
    its repeats; the others come last, in order. Names are compared as
    they are, so the names of ``items`` must be lowercase. The result is a
    new list: the application's own is never changed.
    """
    pending = dict(items)
    result: RawHeaders = []
    seen: set[bytes] = set()
    for header in headers:
        name = header[0]
        if name in pending:
            result.append((name, pending.pop(name)))
            seen.add(name)
        elif name not in seen:
            result.append(header)
    result.extend(pending.items())
    return result


def add_missing_headers(
    headers: Iterable[tuple[bytes, bytes]], defaults: Iterable[tuple[bytes, bytes]]
) -> RawHeaders:
    """``headers``, then each of ``defaults`` whose name they lack, as a new list.

    It is what checking a ``MutableHeaders`` for each default, and setting
    the missing ones, gives: names are compared as they are, so the names
    of ``defaults`` must be lowercase.
    """
    result = list(headers)
    present = {name for name, _ in result}
    result.extend([header for header in defaults if header[0] not in present])
    return result


def security_headers(
    *,
    hsts_seconds: int,
    hsts_include_subdomains: bool,
    content_type_nosniff: bool,
    referrer_policy: str | None,
    frame_options: str,
    content_security_policy: str | None = None,
    permissions_policy: str | None = None,
    cross_origin_opener_policy: str | None = None,
) -> list[tuple[str, str]]:
    """Translate Django-style ``SECURE_*`` settings into response headers."""
    headers = [("Cache-Control", "no-store"), ("X-Frame-Options", frame_options)]
    if content_type_nosniff:
        headers.append(("X-Content-Type-Options", "nosniff"))
    if referrer_policy:
        headers.append(("Referrer-Policy", referrer_policy))
    if hsts_seconds > 0:
        value = f"max-age={hsts_seconds}"
        if hsts_include_subdomains:
            value += "; includeSubDomains"
        headers.append(("Strict-Transport-Security", value))
    if content_security_policy:
        headers.append(("Content-Security-Policy", content_security_policy))
    if permissions_policy:
        headers.append(("Permissions-Policy", permissions_policy))
    if cross_origin_opener_policy:
        headers.append(("Cross-Origin-Opener-Policy", cross_origin_opener_policy))
    return headers


class SecurityHeadersMiddleware:
    """Add security headers unless the endpoint already set them.

    The baseline: ``Cache-Control: no-store``, ``X-Frame-Options``,
    ``X-Content-Type-Options``, ``Referrer-Policy``, HSTS once set, and a
    ``Content-Security-Policy`` that lets nothing load, run, or frame what
    the API answers, a ``Permissions-Policy`` that turns powerful browser
    features off, and ``Cross-Origin-Opener-Policy: same-origin``. A route
    that answers a page sets its own (``domainkit.http.apidocs``,
    ``domainkit.http.uploads.serve``), which is kept.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app`` with the headers derived from ``SECURE_*`` settings."""
        self.app = app
        self.headers = security_headers(
            hsts_seconds=settings.SECURE_HSTS_SECONDS,
            hsts_include_subdomains=settings.SECURE_HSTS_INCLUDE_SUBDOMAINS,
            content_type_nosniff=settings.SECURE_CONTENT_TYPE_NOSNIFF,
            referrer_policy=settings.SECURE_REFERRER_POLICY,
            frame_options=settings.X_FRAME_OPTIONS,
            content_security_policy=settings.SECURE_CONTENT_SECURITY_POLICY,
            permissions_policy=settings.SECURE_PERMISSIONS_POLICY,
            cross_origin_opener_policy=settings.SECURE_CROSS_ORIGIN_OPENER_POLICY,
        )
        self.raw_headers: RawHeaders = [
            (name.lower().encode("latin-1"), value.encode("latin-1"))
            for name, value in self.headers
        ]
        """``headers`` encoded once, as the response start carries them."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Add headers to the response start message, in one append."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        defaults = self.raw_headers

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = add_missing_headers(message["headers"], defaults)
            await send(message)

        await self.app(scope, receive, send_with_headers)


class CORSMiddleware(cors.CORSMiddleware):
    """Starlette's CORS middleware configured from ``CORS_*`` settings.

    Scripts on an allowed origin may read the headers ``CORS_EXPOSE_HEADERS``
    lists (by default ``ETag``, ``Location``, ``Retry-After``, the quota,
    ...), and send those ``CORS_ALLOWED_HEADERS`` lists (by default
    ``If-Match`` and ``Idempotency-Key`` among them): a single-page app on
    another origin can make conditional and keyed writes (WEB-19).
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app`` with the configured origins, methods, and headers."""
        super().__init__(
            app,
            allow_origins=settings.CORS_ALLOWED_ORIGINS,
            allow_methods=settings.CORS_ALLOWED_METHODS,
            allow_headers=settings.CORS_ALLOWED_HEADERS,
            allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
            expose_headers=settings.CORS_EXPOSE_HEADERS,
            max_age=settings.CORS_MAX_AGE,
        )


class RequestContextMiddleware:
    """Bind request context, echo the request id, and write the access log.

    Unhandled exceptions are logged once with the request id. Outside debug
    mode the client gets a generic JSON 500 with no internal details.

    A WebSocket connection gets a context too (method ``WS``), so the actor,
    the audit trail, and logs name its user. The request id is sent with the
    accept, and the access log line, written when the connection ends, shows
    101 if it was accepted and 403 if it was closed first. An error before
    the accept closes it with 1011, the WebSocket equivalent of a 500.

    The path the context, the access log, and error reports show is the
    route's template (``/accounts/{account_id}``), or ``unmatched``
    (``RoutedRequestContext``): ids, tokens, and emails in paths stay out
    of logs. ``ACCESS_LOG_PATH = "raw"`` shows the path as sent instead.

    The request id is the ``X-Request-ID`` a trusted proxy sent, the one
    ``ProxyHeadersMiddleware`` (before this one) believed, if it is up to
    128 letters, digits, ``.``, ``_``, ``:``, or ``-``; else a new one
    (``new_request_id``). Of several lines, the last is read: the nearest
    proxy's, as for the scheme, since a proxy that adds its line (HAProxy's
    ``unique-id-header``, Apache's ``RequestHeader add``) leaves a
    client's in front of it. A caller's own header is dropped: it would name
    the lines, reports, audit rows, and outgoing calls of its request.
    ``ACCEPT_REQUEST_ID`` takes any caller's (``"anyone"``) or nobody's
    (``"never"``) instead.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app``; in debug mode errors reach the framework debug page."""
        self.app = app
        self.debug = settings.DEBUG
        self.quiet_paths = frozenset(
            (*settings.PROBE_PATHS, *settings.ACCESS_LOG_QUIET_PATHS)
        )
        self.sampler = AccessSampler(
            settings.ACCESS_LOG_SAMPLE_RATE, settings.ACCESS_LOG_SLOW_DURATION
        )
        self.raw_path = settings.ACCESS_LOG_PATH == "raw"
        """Whether logs show the path as sent, not the route's template."""
        self.unavailable = ThrottledLog(logger)
        """Requests answered while the database cannot be reached: a line a while."""
        accept = settings.ACCEPT_REQUEST_ID
        self.ids_from_anyone = accept == "anyone"
        """Whether any caller's ``X-Request-ID`` is read."""
        self.ids_from_proxies = accept == "proxies"
        """Whether a trusted proxy's is (``PEER`` in the scope)."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Serve one request, or one WebSocket connection, inside its context."""
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        websocket = scope["type"] == "websocket"
        supplied = (
            _last_header(scope, _REQUEST_ID_NAME)
            if self.ids_from_anyone or (self.ids_from_proxies and PEER in scope)
            else None
        )
        request_id = (
            supplied
            if supplied and _REQUEST_ID.fullmatch(supplied)
            else new_request_id()
        )
        echoed = ((_REQUEST_ID_NAME, request_id.encode("latin-1")),)
        client = scope.get("client")
        client_ip = client[0] if client else None
        method = WEBSOCKET_METHOD if websocket else scope["method"]
        context = (
            RequestContext(request_id, client_ip, method, scope["path"])
            if self.raw_path
            else RoutedRequestContext(
                request_id, client_ip, method, UNMATCHED_PATH, scope=scope
            )
        )
        response_status: int | None = None
        started = time.perf_counter()

        async def send_with_id(message: Message) -> None:
            nonlocal response_status
            if message["type"] in _STARTS:
                accepted = message["type"] == "websocket.accept"
                response_status = (
                    status.HTTP_101_SWITCHING_PROTOCOLS
                    if accepted
                    else message["status"]
                )
                message["headers"] = set_headers(message.get("headers", ()), echoed)
            elif message["type"] == "websocket.close" and response_status is None:
                response_status = status.HTTP_403_FORBIDDEN  # Closed before accept.
            await send(message)

        token = enter_request(context)  # bind_request(), in two calls, not nine.
        try:
            try:
                await self.app(scope, receive, send_with_id)
            except Exception as exc:
                refusal = database_refusal(exc)
                path = context.path
                if refusal is not None and response_status is None:
                    self._log_refusal(refusal, exc, context.method, path)
                    await self._refuse(refusal, scope, receive, send_with_id)
                    return
                logger.exception("Unhandled error in %s %s", context.method, path)
                report_error(
                    exc,
                    request_id=context.request_id,
                    method=context.method,
                    path=path,
                )
                if self.debug or response_status is not None:
                    raise
                if websocket:
                    await send({"type": "websocket.close", "code": 1011})
                    return
                response = error_response(
                    500, "Internal server error.", code="internal_error"
                )
                await response(scope, receive, send_with_id)
            finally:
                self._log_access(
                    context,
                    response_status,
                    started,
                    quiet=response_status == status.HTTP_200_OK
                    and request_path(scope) in self.quiet_paths,
                )
        finally:
            leave_request(token)

    def _log_refusal(
        self, refusal: APIError, exc: Exception, method: str, path: str
    ) -> None:
        """Warn of a database's refusal; of a database out of reach, once a while.

        While the database cannot be reached, every request fails the same
        way: one line per reason each interval, with a count, says so.
        """
        reason = refusal_reason(exc)
        if refusal.code != DATABASE_UNAVAILABLE:
            logger.warning(
                "Database refused %s %s: %s (%s)", method, path, refusal.code, reason
            )
            return
        self.unavailable.warning(
            DATABASE_UNAVAILABLE,
            reason,
            "The database is unavailable (%s): %s %s answered 503 %s",
            reason,
            method,
            path,
            DATABASE_UNAVAILABLE,
        )

    async def _refuse(
        self, refusal: APIError, scope: Scope, receive: Receive, send: Send
    ) -> None:
        """Answer ``refusal``; a WebSocket is closed as busy (1013) or invalid."""
        if scope["type"] == "websocket":
            busy = refusal.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
            code = TRY_AGAIN_LATER if busy else INVALID_DATA
            await send({"type": "websocket.close", "code": code})
            return
        response = error_response(
            refusal.status_code,
            str(refusal.detail),
            code=refusal.code,
            errors=refusal.errors,
            extensions=refusal.extensions(),
        )
        response.headers.update(refusal.headers or {})
        await response(scope, receive, send)

    def _log_access(
        self,
        context: RequestContext,
        response_status: int | None,
        started: float,
        *,
        quiet: bool = False,
    ) -> None:
        """Log method, path (never the query string), status, and duration.

        Nothing is built for a line the logger's level would drop, or that
        ``ACCESS_LOG_SAMPLE_RATE`` leaves out of the sample.
        """
        if quiet and response_status == status.HTTP_200_OK:
            level = logging.DEBUG
        elif response_status is None or response_status >= 500:
            level = logging.ERROR
        elif response_status >= 400:
            level = logging.WARNING
        else:
            level = logging.INFO
        if not access_logger.isEnabledFor(level):
            return
        seconds = time.perf_counter() - started
        if not self.sampler.keep(response_status, seconds):
            return
        duration_ms = round(seconds * 1000, 1)
        path = context.path
        log_enabled(
            access_logger,
            level,
            "%s %s %s %.1fms",
            context.method,
            path,
            response_status if response_status is not None else "-",
            duration_ms,
            extra={
                "access": {
                    "method": context.method,
                    "path": path,
                    "status": response_status,
                    "duration_ms": duration_ms,
                }
            },
        )


def new_request_id() -> str:
    """A new request id: 32 lowercase hexadecimal digits, 128 random bits.

    The format of ``uuid4().hex``, at a quarter of the cost: no UUID is
    built, and no bits are spent on a version.
    """
    return os.urandom(16).hex()


def _last_header(scope: Scope, name: bytes) -> str | None:
    """The last ``name`` line of ``scope`` (lowercase): the nearest proxy's."""
    headers = scope["headers"]
    if type(headers) is not list:  # request_headers(), inline, as in _header.
        headers = scope["headers"] = list(headers)
    found: str | None = None
    for key, value in headers:
        if key == name:
            found = value.decode("latin-1")
    return found


def _hostname(host_header: str) -> str:
    """The lowercase host name of a Host header, without its port; "" if malformed.

    As in Django, a host is a name (letters, digits, dots, hyphens), an IPv4
    address, or a bracketed IPv6 address, with an optional numeric port.
    Anything else, such as ``evil.com/.example.com``, is no host at all, so
    a wildcard pattern cannot be matched by what follows a path or query.
    """
    match = _HOST.fullmatch(host_header.lower())
    return "" if match is None else match[1].removesuffix(".")


def host_allowed(host_header: str, allowed: Sequence[str]) -> bool:
    """Match exact names, ``*.example.com`` subdomains, or ``*`` (any host)."""
    name = _hostname(host_header)
    if not name:
        return False
    for pattern in allowed:
        pattern = pattern.lower()
        if pattern == "*" or name == pattern:
            return True
        if pattern.startswith("*.") and name.endswith(pattern[1:]):
            return True
    return False


class AllowedHostsMiddleware:
    """Reject requests whose Host header is not in ``ALLOWED_HOSTS``."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app`` with the configured host patterns."""
        self.app = app
        self.allowed_hosts = tuple(settings.ALLOWED_HOSTS)
        self.log = ThrottledLog(security_logger)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass trusted hosts through; answer 400 and log everything else."""
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        host = _header(scope, b"host") or ""
        if host_allowed(host, self.allowed_hosts):
            await self.app(scope, receive, send)
            return
        self.log.warning(
            "invalid_host",
            refused_caller(scope),
            "Rejected untrusted Host header %r",
            host[:255],
        )
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await error_response(400, "Invalid host header.", code="invalid_host")(
            scope, receive, send
        )


class RequestBodyTooLarge(APIError):
    """The request body exceeded ``MAX_REQUEST_BODY_SIZE``.

    It is an ``HTTPException`` so FastAPI's body parsing re-raises it unchanged
    instead of turning it into a generic 400.
    """

    def __init__(self) -> None:
        """Use status 413."""
        super().__init__(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "Request body too large.",
            code="content_too_large",
        )


class RequestBodyTimeout(APIError):
    """The request body took longer than ``REQUEST_BODY_TIMEOUT`` to arrive.

    The connection is closed after the answer: the rest of the body may
    still come.
    """

    def __init__(self) -> None:
        """Use status 408, and close the connection."""
        super().__init__(
            status.HTTP_408_REQUEST_TIMEOUT,
            "The request body took too long to arrive.",
            code="request_timeout",
            headers={"Connection": "close"},
        )


UTF8_CHUNK: Final = 65_536
"""Characters measured at a time by ``utf8_size``."""


def utf8_size(text: str) -> int:
    """The size of ``text`` in UTF-8, without encoding all of it at once.

    ASCII text is one byte a character. Other text is encoded a chunk at a
    time, so measuring a large message never holds a second copy of it.
    """
    if text.isascii():
        return len(text)
    return sum(
        len(text[start : start + UTF8_CHUNK].encode())
        for start in range(0, len(text), UTF8_CHUNK)
    )


MAX_ROUTE_BODY_SIZE: Final = 1 << 30
"""The largest body limit a route may set: 1 GiB."""
BODY_LIMIT: Final = "__domainkit_body_limit__"
"""The endpoint attribute that holds its route's body limit (``body_limit``)."""
PER_REQUEST: Final = "__domainkit_body_limit_per_request__"
"""The endpoint attribute that marks a route deciding its body limit per request."""
DECIDED: Final = "domainkit.body_limit"
"""Where a request keeps the body limit its route decided for it (``hold_body``)."""
FIRST: Final = "__domainkit_body_limit_first__"
"""The endpoint attribute that holds how its route decides its body limit from
the request alone (``decides_body_limit(first=...)``)."""


def body_limit[F: Callable[..., object]](size: int) -> Callable[[F], F]:
    """Give a route a body limit of its own: ``size`` bytes, above or below the global.

    ``RequestBodyLimitMiddleware`` holds the route's requests to it instead
    of ``MAX_REQUEST_BODY_SIZE``, as the body arrives: a larger body is
    refused with 413 before it is read to the end, so an upload route can
    take more than the JSON routes, and a login route less::

        @router.post("/avatars", dependencies=[Depends(Require())])
        @body_limit(2_000_000)
        async def upload_avatar(file: UploadFile) -> AvatarOut: ...

    It marks the endpoint, so the decorator may go above or below the
    route's. ``ResourceRouter`` routes take ``body_limit=`` (and
    ``body_limits=`` per kind) instead.

    Raises:
        ValueError: ``size`` is not between 1 and ``MAX_ROUTE_BODY_SIZE``.
    """
    if not 1 <= size <= MAX_ROUTE_BODY_SIZE:
        raise ValueError(
            f"A route's body limit is 1 to {MAX_ROUTE_BODY_SIZE} bytes, not {size}."
        )

    def mark(endpoint: F) -> F:
        setattr(endpoint, BODY_LIMIT, size)
        return endpoint

    return mark


UNKEPT: Final = "__domainkit_response_unkept__"
"""The endpoint attribute that marks a route whose answers are never kept."""


def response_unkept[F: Callable[..., object]](endpoint: F) -> F:
    """Mark ``endpoint`` as a route whose answers no middleware keeps (since 2.11).

    ``IdempotencyMiddleware`` keeps a keyed write's answer, to replay it to
    a retry, for ``TTL_SECONDS``, in plaintext: a route whose answer shows
    a sealed value opened, or a secret answered once, is marked so, and
    the key is kept without the answer, as for ``Cache-Control:
    no-store``. A retry after the commit is then ``409
    idempotency_response_unavailable``; the write never runs twice::

        @router.post("/links", dependencies=[Depends(Require())])
        @response_unkept
        async def make_link(body: LinkIn) -> LinkOut: ...

    ``ResourceRouter(keep_responses=False)`` marks every route it declares.
    """
    setattr(endpoint, UNKEPT, True)
    return endpoint


def keeps_response(scope: Scope) -> bool:
    """Whether the route the request was routed to lets its answer be kept.

    False once the router chose a route marked ``response_unkept`` (since
    2.11).
    """
    return not getattr(scope.get("endpoint"), UNKEPT, False)


def route_body_limit(route: object) -> int | None:
    """The body limit ``route``'s endpoint was given (``body_limit``), if any."""
    size: int | None = getattr(getattr(route, "endpoint", None), BODY_LIMIT, None)
    return size


def decides_body_limit[F: Callable[..., object]](
    endpoint: F, *, first: Callable[[Request], Awaitable[int]] | None = None
) -> F:
    """Mark ``endpoint`` as one whose route decides its body limit per request.

    The route holds each request's body to its own limit before reading it
    (``hold_body``), up to ``MAX_ROUTE_BODY_SIZE``: ``RequestBodyLimitMiddleware``
    then refuses a declared length only past that before routing. Until
    the route decides, the endpoint's ``body_limit``, if it has one, or
    ``MAX_REQUEST_BODY_SIZE`` holds the body.

    ``first`` (since 2.11) is how the route decides from the request alone
    (an upload route's ``BeforeRules``): what reads the body before the
    router matches decides with it first (``decide_body_limit``).
    """
    setattr(endpoint, PER_REQUEST, True)
    if first is not None:
        setattr(endpoint, FIRST, first)
    return endpoint


async def decide_body_limit(scope: Scope) -> int | None:
    """Hold the body to the limit its route decides from the request alone, now.

    For what reads the body before the router matches
    (``IdempotencyMiddleware``): the route that will serve ``scope``
    decides as it would (``decides_body_limit(first=...)``), given the
    request with its path's parameters, and the body is held to that
    (``hold_body``), not to the limit of a route that has not decided.
    The route then takes the limit decided, and decides no more. The
    limit, or None where the route decides none from the request alone
    (since 2.11).

    Raises:
        Exception: What the route's decision raises: the route, deciding
            again, answers it.
    """
    if DECIDED in scope:
        decided: int = scope[DECIDED]
        return decided
    route, matched = _matched_scope(scope)
    first = getattr(getattr(route, "endpoint", None), FIRST, None)
    if first is None:
        return None
    limit: int = await first(Request(matched))
    hold_body(scope, limit)
    return limit


def routes_decide_first(routes: Iterable[object]) -> bool:
    """Whether a route at or below ``routes`` decides its body limit first.

    From the request alone, before the router (``decides_body_limit(first=...)``,
    ``BeforeRules``). Until one does, ``decide_body_limit`` decides nothing,
    and what reads the body before the router need not match the request's
    route to ask it: ``IdempotencyMiddleware`` asks this once of the
    application's routes, complete by the first request (ADR 0060). Mounts
    and routers are walked into, as ``largest_body_limit`` walks them
    (since 2.11).
    """
    pending = list(routes)
    while pending:
        route = pending.pop()
        if getattr(getattr(route, "endpoint", None), FIRST, None) is not None:
            return True
        pending.extend(_inner_routes(route) or ())
    return False


def hold_body(scope: Scope, size: int) -> None:
    """Hold the request's body to ``size`` bytes, decided now by its route.

    ``RequestBodyLimitMiddleware`` reads it when the body is first read: a
    declared length over it is refused before a byte is read, a streamed
    body as soon as it passes it. A body something read before (a rule,
    a dependency, ``IdempotencyMiddleware``) was held to the limit then.

    Raises:
        ValueError: ``size`` is not between 1 and ``MAX_ROUTE_BODY_SIZE``.
    """
    if not 1 <= size <= MAX_ROUTE_BODY_SIZE:
        raise ValueError(
            f"A route's body limit is 1 to {MAX_ROUTE_BODY_SIZE} bytes, not {size}."
        )
    scope[DECIDED] = size


def _inner_routes(route: object) -> list[Any] | None:
    """The routes below ``route`` (a mount, a router, an included router), if any."""
    inner = getattr(getattr(route, "original_router", route), "routes", None)
    return inner if isinstance(inner, list) else None


def largest_body_limit(routes: Iterable[object]) -> int:
    """The largest body limit of ``routes`` and the routes below them; 0 if none.

    Mounts, routers, and routers FastAPI keeps included (ADR 0060) are
    walked into.
    """
    largest = 0
    pending = list(routes)
    while pending:
        route = pending.pop()
        if getattr(getattr(route, "endpoint", None), PER_REQUEST, False):
            return MAX_ROUTE_BODY_SIZE  # Decided per request, up to it.
        largest = max(largest, route_body_limit(route) or 0)
        pending.extend(_inner_routes(route) or ())
    return largest


def smallest_body_limit(routes: Iterable[object], default: int) -> int:
    """The smallest limit a route at or below ``routes`` is held to.

    A route without a limit of its own is held to ``default``. Asked for a
    mount or a router whose route cannot be told before it routes: the body
    is then held to the strictest limit it could meet.
    """
    smallest: int | None = None
    pending = list(routes)
    while pending:
        route = pending.pop()
        inner = _inner_routes(route)
        if inner is None:
            own = route_body_limit(route)
            limit = default if own is None else own
            smallest = limit if smallest is None else min(smallest, limit)
        else:
            pending.extend(inner)
    return default if smallest is None else smallest


def _matched_route(scope: Scope) -> object:
    """The route that will serve ``scope``, as deep as it can be told; or None.

    Only asked when something reads the body before the router has matched
    (``IdempotencyMiddleware``), or while ``scope["route"]`` is still a
    mount above the application. Mounts and routers are matched into, as
    the router will; a router FastAPI keeps included (ADR 0060) names its
    route itself. What cannot be told below a mount or router leaves that
    mount or router, whose strictest limit then holds (``smallest_body_limit``).
    """
    return _matched_scope(scope)[0]


def _matched_scope(scope: Scope) -> tuple[object, Scope]:
    """``_matched_route``, and ``scope`` as the router will hand it to the route.

    With the path's parameters, the endpoint, and what the routes matched
    on the way add; ``scope`` itself where nothing matches.
    """
    routes = getattr(getattr(scope.get("app"), "router", None), "routes", ())
    return _match_in(routes, scope)


def _match_in(routes: Iterable[Any], scope: Scope) -> tuple[object, Scope]:
    """``_matched_scope`` among ``routes``, and below the one that matches."""
    for route in routes:
        chosen = getattr(route, "_match", None)
        if callable(chosen):  # FastAPI's included router: it names the route.
            found, child, inner, _ = chosen(dict(scope))
        else:
            found, child = route.matches(scope)
            inner = route
        if found is not Match.FULL:
            continue
        below: list[Any] | None = _inner_routes(route)
        if inner is not route:  # An included router chose it.
            below = None if _inner_routes(inner) is None else [inner]
        matched = {**scope, **child}
        if below is None:
            return inner, matched
        nested, deeper = _match_in(below, matched)
        return (inner, matched) if nested is None else (nested, deeper)
    return None, scope


class RequestBodyLimitMiddleware:
    """Refuse bodies over the limit, or too slow to arrive.

    A body over ``MAX_REQUEST_BODY_SIZE`` is refused with 413, by declared
    length and while streaming. A body whose chunks the application waits
    for longer than ``REQUEST_BODY_TIMEOUT`` seconds in all is refused with
    408, and the connection closed: a client that sends its headers, then
    its body slowly or never, holds the request no longer. The time counts
    only while the application waits in ``receive()`` before the body is
    in and the response starts, never while it works.

    A route with a limit of its own (``body_limit``) is held to it instead,
    once the router has matched it: a declared length over it is refused
    before a byte is read, and a streamed body as soon as it passes it.
    Before routing, a declared length is checked against the largest
    limit, the global one or a route's. A route that decides its limit per
    request (``decides_body_limit``) is held, from the first read of the
    body on, to the limit it decided before (``hold_body``). A route's
    limit is fixed by the first message of its body. A probe for a
    disconnect (``Request.is_disconnected``, a ``receive()`` in a cancelled
    scope) made before such a route decides is cancelled before it takes a
    message: the server keeps it for the read.

    A WebSocket message over the limit closes the connection with 1009
    (message too big); the application sees the client disconnect. The
    server has read the whole message by then: run it with
    ``--ws-max-size`` at the same limit, so it refuses larger ones first.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app`` with the size and time limits of request bodies."""
        self.app = app
        self.max_body_size = settings.MAX_REQUEST_BODY_SIZE
        self.body_timeout = settings.REQUEST_BODY_TIMEOUT
        self.log = ThrottledLog(security_logger)
        self._largest: int | None = None
        """The largest body limit a route of the application sets; 0: none does.

        Worked out at the first request, from ``scope["app"]``'s routes."""
        self._lock = threading.Lock()
        """Guards working ``_largest`` out, once, whichever thread asks first."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:  # noqa: C901, PLR0915
        """Check ``Content-Length`` first, then count streamed bytes."""
        if scope["type"] == "websocket":
            await self._websocket(scope, receive, send)
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        largest = self._largest
        if largest is None:
            largest = self._largest_of(scope)
        # No route sets a limit of its own: the global one, as it always was.
        limit = self.max_body_size if not largest else None
        declared = _header(scope, b"content-length")
        size = None
        if declared is not None:
            # isdigit() alone accepts "²", which int() then rejects.
            if not (declared.isascii() and declared.isdigit()):
                await error_response(
                    400, "Invalid Content-Length header.", code="invalid_content_length"
                )(scope, receive, send)
                return
            size = int(declared)
            if size > self.max_body_size and size > largest:
                self._reject(scope, size, max(self.max_body_size, largest))
                await error_response(
                    413, "Request body too large.", code="content_too_large"
                )(scope, receive, send)
                return
        received = 0
        waited = 0.0
        body_read = False
        started = False

        async def timed_receive() -> Message:
            nonlocal waited
            if body_read or started:
                return await receive()
            began = clock.monotonic()
            try:
                async with asyncio.timeout(self.body_timeout - waited):
                    return await receive()
            except TimeoutError:
                self._too_slow(scope)
                raise RequestBodyTimeout from None
            finally:
                waited += clock.monotonic() - began

        async def limited_receive() -> Message:
            nonlocal received, body_read, limit
            current = limit
            if current is None:  # The route's own, fixed at the first body read.
                current, undecided = self._route_limit(scope)
                if undecided:
                    # Its route decides the limit before it reads the body: a
                    # probe for a disconnect before then (is_disconnected, in
                    # a cancelled scope) ends here, and takes no message.
                    await anyio.lowlevel.checkpoint_if_cancelled()
                if size is not None and size > current:
                    self._reject(scope, size, current)
                    raise RequestBodyTooLarge
            message = await timed_receive()
            if message["type"] != "http.request":
                body_read = True
                return message
            limit = current
            body_read = not message.get("more_body", False)
            received += len(message.get("body", b""))
            if received > limit:
                self._reject(scope, received, limit)
                raise RequestBodyTooLarge
            return message

        async def send_tracked(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, limited_receive, send_tracked)
        except (RequestBodyTooLarge, RequestBodyTimeout) as refused:
            # Middleware that reads the body itself (IdempotencyMiddleware)
            # raises outside FastAPI's error handling: answer for it.
            if started:
                raise
            response = error_response(
                refused.status_code, str(refused.detail), code=refused.code
            )
            response.headers.update(refused.headers or {})
            await response(scope, receive, send)

    async def _websocket(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Close the connection on a message over the limit, text or bytes."""
        closed = False

        async def limited_receive() -> Message:
            nonlocal closed
            message = await receive()
            if message["type"] == "websocket.receive":
                size = len(message.get("bytes") or b"") + utf8_size(
                    message.get("text") or ""
                )
                if size > self.max_body_size:
                    self._reject(scope, size, self.max_body_size)
                    closed = True
                    await send({"type": "websocket.close", "code": MESSAGE_TOO_BIG})
                    return {"type": "websocket.disconnect", "code": MESSAGE_TOO_BIG}
            return message

        async def open_send(message: Message) -> None:
            if not closed:  # After the close, the application talks to no one.
                await send(message)

        await self.app(scope, limited_receive, open_send)

    def _largest_of(self, scope: Scope) -> int:
        """``_largest``, worked out once from the application's routes.

        They are complete by the first request (ADR 0060). Loops on several
        threads may ask at once: one works it out, under the lock.
        """
        with self._lock:
            if self._largest is None:
                self._largest = largest_body_limit(
                    getattr(scope.get("app"), "routes", ())
                )
            return self._largest

    def _route_limit(self, scope: Scope) -> tuple[int, bool]:
        """The body limit of the route serving ``scope``, and whether it is to come.

        The limit is the route's own, or the global. One the route decided
        for the request (``hold_body``) comes first; a route that decides it
        (``decides_body_limit``) and has not yet is held to the rest until
        it does, and its limit is to come.

        The route is the one the router matched, or, while nothing has
        matched yet (or only a mount above the application), the one it will
        match (``_matched_route``); below a mount or router whose route it
        cannot tell, the strictest limit there (``smallest_body_limit``).
        """
        if DECIDED in scope:
            decided: int = scope[DECIDED]
            return decided, False
        route = scope.get("route")
        if route is None or _inner_routes(route) is not None:
            route = _matched_route(scope)
        inner = _inner_routes(route)
        if inner is not None:  # Its route below cannot be told yet.
            return smallest_body_limit(inner, self.max_body_size), False
        own = route_body_limit(route)
        undecided = getattr(getattr(route, "endpoint", None), PER_REQUEST, False)
        return self.max_body_size if own is None else own, undecided

    def _reject(self, scope: Scope, size: int, limit: int) -> None:
        """Log an oversized request as a security event, throttled."""
        self.log.warning(
            "body_too_large",
            refused_caller(scope),
            "Rejected request body of %d bytes (limit %d)",
            size,
            limit,
        )

    def _too_slow(self, scope: Scope) -> None:
        """Log a body that took too long as a security event, throttled."""
        self.log.warning(
            "body_too_slow",
            refused_caller(scope),
            "Rejected request body that took over %gs to arrive",
            self.body_timeout,
        )
