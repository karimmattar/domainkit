"""Routes' own body limits (``body_limit``), above or below the global one."""

import asyncio
import logging
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from types import SimpleNamespace
from typing import Final

import pytest
from fastapi import APIRouter, FastAPI, Request, UploadFile
from fastapi.testclient import TestClient
from starlette.routing import Mount
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from domainkit.conf import override_settings
from domainkit.http import get_asgi_application
from domainkit.http import middleware as middleware_module
from domainkit.http.access import Public
from domainkit.http.middleware import (
    MAX_ROUTE_BODY_SIZE,
    RequestBodyLimitMiddleware,
    body_limit,
    decides_body_limit,
    hold_body,
    largest_body_limit,
    route_body_limit,
    routes_decide_first,
    smallest_body_limit,
)
from domainkit.log import SECURITY_LOGGER

UPLOAD_LIMIT: Final = 100_000
LOGIN_LIMIT: Final = 64
CHUNK: Final = 65_536
"""What a server hands the application at a time, as uvicorn does."""
BOUNDARY: Final = "domainkit-test-boundary"

router = APIRouter(dependencies=[Public])


@router.post("/avatars")
@body_limit(UPLOAD_LIMIT)
async def upload(file: UploadFile) -> dict[str, int]:
    """Take one file: the route's limit is above the global one, or below it."""
    return {"size": len(await file.read())}


@body_limit(LOGIN_LIMIT)  # Above the route's decorator: it marks the same function.
@router.post("/login")
async def login(request: Request) -> dict[str, int]:
    """Take a small body only."""
    return {"size": len(await request.body())}


@router.post("/echo")
async def echo(request: Request) -> dict[str, int]:
    """Take a body under the global limit."""
    return {"size": len(await request.body())}


@router.post("/ignore")
async def ignore() -> dict[str, bool]:
    """Never read the body."""
    return {"read": False}


nested = APIRouter(dependencies=[Public])
nested.include_router(router, prefix="/inner")

sub = FastAPI()
sub.include_router(router)
mounted = APIRouter(dependencies=[Public])
mounted.mount("/v2", sub)

ROUTES: Final = "domainkit_tests.test_route_body_limits.router"
MOUNTED: Final = "domainkit_tests.test_route_body_limits.mounted"
NESTED: Final = "domainkit_tests.test_route_body_limits.nested"
LIMITS: Final = ("domainkit.http.middleware.RequestBodyLimitMiddleware",)


class ReadsFirst:
    """Middleware that reads the whole body before routing, as idempotency does."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app``."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Read every body message, then replay them to the application."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        messages = [await receive()]
        while messages[-1].get("more_body"):
            messages.append(await receive())
        messages.reverse()

        async def replay() -> Message:
            return messages.pop() if messages else await receive()

        await self.app(scope, replay, send)


type MakeClient = Callable[..., TestClient]


@pytest.fixture
def make_client() -> Iterator[MakeClient]:
    """Build a client of these routes, with setting overrides."""
    with ExitStack() as stack:

        def make(**overrides: object) -> TestClient:
            values: dict[str, object] = {
                "ROOT_ROUTER": ROUTES,
                "MIDDLEWARE": LIMITS,
                **overrides,
            }
            stack.enter_context(override_settings(**values))
            return stack.enter_context(TestClient(get_asgi_application()))

        yield make


def multipart(size: int) -> Iterator[bytes]:
    """A form with one file of ``size`` bytes, in chunks of ``CHUNK``."""
    yield (
        f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="a.png"\r\nContent-Type: image/png\r\n\r\n'
    ).encode()
    sent = 0
    while sent < size:
        part = min(CHUNK, size - sent)
        yield b"\0" * part
        sent += part
    yield f"\r\n--{BOUNDARY}--\r\n".encode()


async def post(
    app: ASGIApp, path: str, chunks: Iterator[bytes], *, length: int | None = None
) -> tuple[int, int]:
    """POST ``chunks`` to ``app`` as a server would; the status, and bytes read."""
    headers = [
        (b"host", b"testserver"),
        (b"content-type", f"multipart/form-data; boundary={BOUNDARY}".encode()),
    ]
    if length is not None:
        headers.append((b"content-length", str(length).encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": headers,
        "client": ("203.0.113.9", 4711),
        "server": ("testserver", 80),
    }
    pending = list(chunks)
    pending.reverse()
    read = 0
    statuses: list[int] = []

    async def receive() -> Message:
        nonlocal read
        if not pending:
            return {"type": "http.disconnect"}
        body = pending.pop()
        read += len(body)
        return {"type": "http.request", "body": body, "more_body": bool(pending)}

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    await app(scope, receive, send)
    return statuses[0], read


@pytest.mark.anyio
async def test_an_upload_over_its_routes_limit_stops_being_read_at_the_limit() -> None:
    """20 MiB to a 100 kB route: 413 after the limit and one chunk, not 20 MiB."""
    size = 20 * 2**20
    with override_settings(
        ROOT_ROUTER=ROUTES, MIDDLEWARE=LIMITS, MAX_REQUEST_BODY_SIZE=50 * 2**20
    ):
        app = get_asgi_application()
        streamed = await post(app, "/avatars", multipart(size))
        declared = await post(app, "/avatars", multipart(size), length=size + 200)
        within = await post(app, "/avatars", multipart(UPLOAD_LIMIT // 2))

    assert streamed[0] == 413
    assert UPLOAD_LIMIT < streamed[1] <= UPLOAD_LIMIT + CHUNK
    assert declared == (413, 0)  # Refused by its length, before a byte is read.
    assert within[0] == 200


def test_a_route_takes_more_than_the_global_limit(
    make_client: MakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """The upload route takes 50 kB; every other route stays at the global 1 kB."""
    client = make_client(MAX_REQUEST_BODY_SIZE=1_000)
    form = {"file": ("a.png", b"\0" * 50_000, "image/png")}

    with caplog.at_level(logging.WARNING, logger=SECURITY_LOGGER):
        uploaded = client.post("/avatars", files=form)
        echoed = client.post("/echo", content=b"x" * 50_000)
        within = client.post("/echo", content=b"x" * 1_000)
        beyond = client.post("/ignore", content=b"x" * (UPLOAD_LIMIT + 1))

    assert (uploaded.status_code, uploaded.json()) == (200, {"size": 50_000})
    assert (echoed.status_code, echoed.json()["code"]) == (413, "content_too_large")
    assert echoed.json()["detail"] == "Request body too large."
    assert within.json() == {"size": 1_000}
    # Over every limit: refused by its length before the application runs.
    assert (beyond.status_code, beyond.json()["code"]) == (413, "content_too_large")
    # One line per caller and reason, then a count (ThrottledLog).
    assert caplog.messages[0] == "Rejected request body of 50000 bytes (limit 1000)"


def test_a_body_over_every_limit_is_logged_with_the_largest(
    make_client: MakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Refused by its length before routing: the limit it broke is the largest.

    The log named the global limit, which a route's larger one had raised.
    """
    client = make_client(MAX_REQUEST_BODY_SIZE=1_000)

    with caplog.at_level(logging.WARNING, logger=SECURITY_LOGGER):
        beyond = client.post("/ignore", content=b"x" * (UPLOAD_LIMIT + 1))

    assert beyond.status_code == 413
    assert caplog.messages == [
        f"Rejected request body of {UPLOAD_LIMIT + 1} bytes (limit {UPLOAD_LIMIT})"
    ]


def test_a_route_takes_less_than_the_global_limit(
    make_client: MakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    """The login route takes 64 bytes, declared or streamed; the others 1 MiB."""
    client = make_client()

    def chunks() -> Iterator[bytes]:
        yield b"x" * 40
        yield b"x" * 40

    with caplog.at_level(logging.WARNING, logger=SECURITY_LOGGER):
        exact = client.post("/login", content=b"x" * LOGIN_LIMIT)
        declared = client.post("/login", content=b"x" * (LOGIN_LIMIT + 1))
        streamed = client.post("/login", content=chunks())
        other = client.post("/echo", content=b"x" * 10_000)

    assert exact.json() == {"size": LOGIN_LIMIT}
    assert (declared.status_code, declared.json()["code"]) == (413, "content_too_large")
    assert (streamed.status_code, streamed.json()["code"]) == (413, "content_too_large")
    assert other.json() == {"size": 10_000}
    assert caplog.messages == ["Rejected request body of 65 bytes (limit 64)"]


def test_a_body_read_before_routing_is_held_to_its_routes_limit(
    make_client: MakeClient,
) -> None:
    """Middleware that reads first (idempotency) meets the route's limit too."""
    client = make_client(
        MAX_REQUEST_BODY_SIZE=1_000,
        MIDDLEWARE=(
            *LIMITS,
            "domainkit_tests.test_route_body_limits.ReadsFirst",
        ),
    )

    small = client.post("/login", content=b"x" * (LOGIN_LIMIT + 1))
    large = client.post(
        "/avatars", files={"file": ("a.png", b"\0" * 50_000, "image/png")}
    )
    unrouted = client.post("/missing", content=b"x" * 1_001)

    assert small.status_code == 413
    assert large.json() == {"size": 50_000}
    assert unrouted.status_code == 413  # No route: the global limit.


def test_routes_of_nested_routers_keep_their_limits(make_client: MakeClient) -> None:
    """Not flattened (ADR 0060), an included route still has its own limit."""
    client = make_client(
        ROOT_ROUTER=NESTED, FLATTEN_ROUTERS=False, MAX_REQUEST_BODY_SIZE=1_000
    )

    uploaded = client.post(
        "/inner/avatars", files={"file": ("a.png", b"\0" * 50_000, "image/png")}
    )
    small = client.post("/inner/login", content=b"x" * (LOGIN_LIMIT + 1))

    assert uploaded.json() == {"size": 50_000}
    assert small.status_code == 413


def test_the_largest_limit_is_found_below_mounts_and_routers() -> None:
    """Included routers and mounts are walked; none set is 0."""
    mount = Mount("/files", routes=list(router.routes))

    assert largest_body_limit([mount]) == UPLOAD_LIMIT
    assert largest_body_limit(nested.routes) == UPLOAD_LIMIT
    assert largest_body_limit([]) == 0
    assert route_body_limit(mount) is None


@pytest.mark.anyio
async def test_without_an_application_the_global_limit_holds() -> None:
    """A bare ASGI application has no routes to read limits from."""
    seen: list[int] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(len((await receive())["body"]))
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive() -> Message:
        return {"type": "http.request", "body": b"x" * 10}

    async def send(message: Message) -> None:
        pass

    with override_settings(MAX_REQUEST_BODY_SIZE=10):
        middleware = RequestBodyLimitMiddleware(app)
    await middleware({"type": "http", "headers": []}, receive, send)

    assert seen == [10]


@pytest.mark.parametrize("size", [0, -1, MAX_ROUTE_BODY_SIZE + 1])
def test_a_routes_limit_is_bounded(size: int) -> None:
    """1 byte to 1 GiB; the message names the bound."""
    with pytest.raises(ValueError, match=f"1 to {MAX_ROUTE_BODY_SIZE} bytes, not"):
        body_limit(size)


@pytest.mark.parametrize("size", [1, 2, MAX_ROUTE_BODY_SIZE])
def test_a_routes_limit_may_be_one_byte_to_the_largest(size: int) -> None:
    """The bounds are the limit's own: one byte is a limit, as 1 GiB is."""

    async def endpoint() -> None:
        """Take nothing."""

    assert body_limit(size)(endpoint) is endpoint
    assert route_body_limit(SimpleNamespace(endpoint=endpoint)) == size


def test_limits_mark_the_endpoint() -> None:
    """Either side of the route's decorator, the endpoint carries the limit."""

    async def endpoint() -> None:
        """Take nothing."""

    assert body_limit(MAX_ROUTE_BODY_SIZE)(endpoint) is endpoint
    assert route_body_limit(SimpleNamespace(endpoint=endpoint)) == MAX_ROUTE_BODY_SIZE
    assert [route_body_limit(route) for route in router.routes] == [
        UPLOAD_LIMIT,
        LOGIN_LIMIT,
        None,
        None,
    ]


def test_a_largest_limit_worked_out_meanwhile_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A thread that waited for the lock reads what the first one worked out."""

    def walk(routes: object) -> int:
        raise AssertionError("worked out once only")

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        """Answer nothing."""

    middleware = RequestBodyLimitMiddleware(app)
    middleware._largest = 64  # Another thread's, set while this one waited.
    monkeypatch.setattr(middleware_module, "largest_body_limit", walk)

    assert middleware._largest_of({"type": "http"}) == 64


READS_FIRST: Final = (*LIMITS, "domainkit_tests.test_route_body_limits.ReadsFirst")


@pytest.mark.parametrize("stack", [LIMITS, READS_FIRST])
def test_routes_of_a_mounted_application_keep_their_limits(
    make_client: MakeClient, stack: tuple[str, ...]
) -> None:
    """SEC-10c-4: below a mount, read before routing or not, the route's limit holds."""
    client = make_client(ROOT_ROUTER=MOUNTED, MIDDLEWARE=stack)

    small = client.post("/v2/login", content=b"x" * 500_000)
    exact = client.post("/v2/login", content=b"x" * LOGIN_LIMIT)
    other = client.post("/v2/echo", content=b"x" * 500_000)

    assert (small.status_code, exact.json(), other.json()) == (
        413,
        {"size": LOGIN_LIMIT},
        {"size": 500_000},
    )


def test_a_read_before_routing_meets_an_included_routers_route_limit(
    make_client: MakeClient,
) -> None:
    """Not flattened (ADR 0060), FastAPI's included router names the route."""
    client = make_client(
        ROOT_ROUTER=NESTED,
        FLATTEN_ROUTERS=False,
        MAX_REQUEST_BODY_SIZE=1_000,
        MIDDLEWARE=READS_FIRST,
    )

    small = client.post("/inner/login", content=b"x" * (LOGIN_LIMIT + 1))
    large = client.post(
        "/inner/avatars", files={"file": ("a.png", b"\0" * 50_000, "image/png")}
    )

    assert (small.status_code, large.json()) == (413, {"size": 50_000})


def test_below_a_mount_no_route_matches_the_strictest_limit_holds(
    make_client: MakeClient,
) -> None:
    """Read before routing, a path the mount takes but no route of it: fail closed."""
    client = make_client(ROOT_ROUTER=MOUNTED, MIDDLEWARE=READS_FIRST)

    refused = client.post("/v2/missing", content=b"x" * (LOGIN_LIMIT + 1))
    missing = client.post("/v2/missing", content=b"x" * LOGIN_LIMIT)

    assert (refused.status_code, missing.status_code) == (413, 404)


@pytest.mark.anyio
async def test_a_mount_above_the_application_is_matched_into() -> None:
    """``scope["route"]`` a parent's mount: the application's route still counts."""
    seen: list[int] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(len((await receive())["body"]))

    async def receive() -> Message:
        return {"type": "http.request", "body": b"x" * 10}

    async def send(message: Message) -> None:
        raise AssertionError("not refused")

    login_route = next(r for r in router.routes if getattr(r, "path", "") == "/login")
    parent = Mount("/v2", routes=[login_route])
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/login",
        "root_path": "",
        "headers": [],
        "route": parent,
        "app": SimpleNamespace(
            routes=[login_route], router=SimpleNamespace(routes=[login_route])
        ),
    }
    with override_settings(MAX_REQUEST_BODY_SIZE=5):
        middleware = RequestBodyLimitMiddleware(app)
    await middleware(scope, receive, send)

    assert seen == [10]  # 10 bytes under the route's 64, over the global 5.


def test_the_smallest_limit_below_counts_routes_without_one_at_the_default() -> None:
    """Each leaf's own limit, or the default; none at all: the default."""
    assert smallest_body_limit(router.routes, 1_000) == LOGIN_LIMIT
    assert smallest_body_limit([Mount("/x", routes=list(router.routes))], 10) == 10
    assert smallest_body_limit([], 1_000) == 1_000


# A limit decided per request, and a probe for a disconnect (U7) ----------------------


def server(messages: list[Message], *, suspends: bool) -> Receive:
    """A server's ``receive``: ``suspends`` first, as one with nothing buffered does.

    uvicorn's returns a message it holds already without suspending.
    """
    queue = list(messages)

    async def receive() -> Message:
        if suspends:
            await asyncio.sleep(0)
        return queue.pop(0) if queue else {"type": "http.disconnect"}

    return receive


async def probed(
    messages: list[Message], *, suspends: bool, declared: int | None
) -> tuple[int, dict[str, object]]:
    """A route that probes for a disconnect, decides 500,000 bytes, then reads.

    The global limit is 10,000 bytes: what a body read before the route
    decides is held to.
    """
    seen: dict[str, object] = {}

    async def endpoint(scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        seen["disconnected"] = await request.is_disconnected()
        hold_body(scope, 500_000)
        seen["read"] = len(await request.body())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    decides_body_limit(endpoint)
    route = SimpleNamespace(endpoint=endpoint)
    headers = [] if declared is None else [(b"content-length", str(declared).encode())]
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": headers,
        "app": SimpleNamespace(routes=[route], router=None),
        "route": route,
    }
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    with override_settings(MAX_REQUEST_BODY_SIZE=10_000):
        limits = RequestBodyLimitMiddleware(endpoint)
        await limits(scope, server(messages, suspends=suspends), send)
    started = next(each for each in sent if each["type"] == "http.response.start")
    return started["status"], seen


@pytest.mark.parametrize("suspends", [True, False], ids=["suspends", "at-once"])
@pytest.mark.parametrize("declared", [None, 50_000], ids=["chunked", "declared"])
def test_a_probe_before_the_route_decides_takes_no_message(
    suspends: bool, declared: int | None
) -> None:
    """The probe is cancelled before it reaches the server: the body is read whole.

    Where the server held the first chunk already, 2.8.0's first cut
    handed it to the probe, which dropped it, and fixed the limit at the
    global 10,000 bytes: 413 under a decided limit of 500,000.
    """
    body: list[Message] = [
        {"type": "http.request", "body": b"x" * 25_000, "more_body": True},
        {"type": "http.request", "body": b"x" * 25_000, "more_body": False},
    ]

    status, seen = asyncio.run(probed(body, suspends=suspends, declared=declared))

    assert (status, seen) == (200, {"disconnected": False, "read": 50_000})


def test_a_route_that_decides_its_limit_meets_the_largest_before_routing() -> None:
    """Its limit may be anything up to 1 GiB: a declared length is held to that."""
    decided = SimpleNamespace(endpoint=decides_body_limit(lambda: None))

    assert largest_body_limit([decided]) == MAX_ROUTE_BODY_SIZE


def test_the_routes_that_decide_their_limit_first_are_found_below_mounts() -> None:
    """``routes_decide_first``: what reads the body before the router asks it once.

    A route that decides per request, not first, is not one; one below a
    mount or an included router is (user report U7's keyed upload).
    """

    async def first(request: Request) -> int:
        return 1_000

    later = SimpleNamespace(endpoint=decides_body_limit(lambda: None))
    early = SimpleNamespace(endpoint=decides_body_limit(lambda: None, first=first))

    async def take() -> None:
        """Take a body to the limit decided first."""

    included = APIRouter()
    included.add_api_route(
        "/a", decides_body_limit(take, first=first), methods=["POST"]
    )
    app = FastAPI()
    app.include_router(included)

    assert not routes_decide_first([])
    assert not routes_decide_first([*router.routes, later])
    assert routes_decide_first([later, early])
    deep = Mount("/v2", routes=[Mount("/x", routes=list(included.routes))])
    assert routes_decide_first([deep])
    assert routes_decide_first(app.routes)
