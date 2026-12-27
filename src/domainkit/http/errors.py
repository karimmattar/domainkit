"""One error format for every failure, and the mapping from domain errors.

Every error body is ``{"detail", "code", "request_id"}``; validation errors add
``errors`` with the location, message, and type of each problem, and so do
taken unique values, under the fields' API names. Submitted values are never
echoed back, because they may hold secrets.

With ``ERROR_FORMAT = "problem+json"`` the same errors are RFC 9457 problem
details instead: ``type``, ``title``, ``status``, ``detail``, and
``instance`` (the request's path), with ``code``, ``request_id``, and
``errors`` as extension members, as ``application/problem+json``.

The domain layer raises ``DomainError`` subclasses and never mentions HTTP;
this module is the only place that maps them to status codes. Modules below
the HTTP layer raise errors of their own, never an HTTP exception, and are
mapped here too: ``ServiceBusy`` is 503 with ``Retry-After``
(``busy_refusal``), an ``UpstreamError`` (an outgoing call that failed) is
its own 502, 503, or 504 (``upstream_refusal``), database refusals that are
not bugs, a database out of reach included, are mapped by
``database_refusal``, and a ``MoneyError`` (two
currencies added, an amount with too many places) is 422 with its code and
its summary.

Details and validation messages are translated into the request's language
here, as the body is built (``gettext`` and ``validation_message``, see
``domainkit.i18n``): pass English text, and add its translations to the
catalogs.

``APIError`` and ``FieldError`` are defined in ``domainkit.http.problems``,
which the infrastructure layer may import (since 2.8, ADR 0182); this module
re-exports them, and ``DomainkitError``, as 2.7's did. Its ``__all__`` lists
the names ``domainkit.http`` takes from it, the two problems, and
``transient`` (since 2.9): the rest is the framework's own.
"""

import re
import socket
from collections.abc import Iterator, Mapping
from http import HTTPStatus
from typing import Final
from urllib.parse import quote

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException
from starlette.routing import Match

from domainkit.conf import settings
from domainkit.context import RequestContext, RoutedRequestContext, current_request
from domainkit.db.errors import (
    CONNECTION_EXCEPTION,
    UNAVAILABLE_STATES,
    IntegrityViolation,
    duplicate_value,
    integrity_violation,
)
from domainkit.db.orm import metadata
from domainkit.ddd.exceptions import (
    BusinessRuleViolation,
    Conflict,
    DomainError,
    DuplicateValue,
    InvalidField,
    NotFound,
    PermissionDenied,
    PreconditionFailed,
)
from domainkit.ddd.markers import Refusal
from domainkit.ddd.uow import failed_in_doubt
from domainkit.deadlines import DeadlineExceeded
from domainkit.exceptions import DomainkitError as DomainkitError
from domainkit.exceptions import ImproperlyConfigured, ServiceBusy, UpstreamError
from domainkit.http.problems import APIError as APIError
from domainkit.http.problems import FieldError as FieldError
from domainkit.http.responses import BuiltJSONResponse, JSONResponse
from domainkit.i18n import gettext, validation_message
from domainkit.money import MoneyError

__all__ = [
    "APIError",
    "ErrorResponse",
    "FieldError",
    "error_response",
    "error_responses",
    "transient",
]

STATUS_CODES: Final[tuple[tuple[type[DomainError], int], ...]] = (
    (PreconditionFailed, status.HTTP_412_PRECONDITION_FAILED),
    (NotFound, status.HTTP_404_NOT_FOUND),
    (Conflict, status.HTTP_409_CONFLICT),
    (PermissionDenied, status.HTTP_403_FORBIDDEN),
    (BusinessRuleViolation, status.HTTP_422_UNPROCESSABLE_CONTENT),
)
"""Status for each base error; any other ``DomainError`` is a 400."""

DATA_EXCEPTION: Final = "22"
"""SQLSTATE class of values the database cannot take (a NUL, an overflow)."""
BUSY_STATES: Final = frozenset(
    {
        "57014",  # query_canceled: STATEMENT_TIMEOUT ran out.
        "55P03",  # lock_not_available: LOCK_TIMEOUT ran out.
        "40001",  # serialization_failure
        "40P01",  # deadlock_detected
    }
)
"""SQLSTATEs of statements worth trying again later."""
DATABASE_UNAVAILABLE: Final = "database_unavailable"
"""The code of a request answered 503 because its database cannot be reached."""
UNAVAILABLE_RETRY_AFTER: Final = "5"
"""Seconds a client should wait while the database cannot be reached: longer
than ``database_busy``'s, as a restart or a failover takes seconds."""
IN_DOUBT: Final = "in_doubt"
"""The member a 503 carries, true, when its commit may have been made (since
2.10): ``commit_in_doubt``, without ``Retry-After``."""
COMMIT_IN_DOUBT: Final = "commit_in_doubt"
"""The code of a 503 whose commit may have been made: its deadline passed, or
its connection was lost, as it committed (since 3.0; ``deadline_exceeded`` or
``database_unavailable`` with ``in_doubt`` before)."""
RETRIED_STATUSES: Final = frozenset({408, 429})
"""The 4xx answers worth trying again after: a timeout, too many requests."""
_CAUSES: Final = 16
"""Errors ``transient`` reads down an error's chain at most."""
_READ: Final = 64
"""Errors ``transient`` reads at most in all, the groups' included."""
_POOL: Final = "sqlalchemy.pool.base"
"""The module of the pool's ``__connect``, which opens each connection."""
_EVENTS: Final = "sqlalchemy.event"
"""The package that calls an engine's or a pool's listeners."""

_BODILESS: Final = frozenset({status.HTTP_204_NO_CONTENT, status.HTTP_304_NOT_MODIFIED})
_METHODS: Final = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")

PROBLEM_FORMAT: Final = "problem+json"
"""The ``ERROR_FORMAT`` of RFC 9457 problem details."""
PROBLEM_MEDIA_TYPE: Final = "application/problem+json"
ABOUT_BLANK: Final = "about:blank"
"""The problem type that adds nothing to the status (RFC 9457, section 4.2.1)."""
_PATH_SAFE: Final = "/:@!$&'()*+,;=-._~"
"""Characters a URI path keeps as they are; ``instance`` escapes the rest."""


class ErrorResponse(BaseModel):
    """Body of every error response; also the schema documented in OpenAPI."""

    detail: str
    code: str
    request_id: str | None = None
    errors: list[FieldError] | None = None


class ProblemDetails(BaseModel):
    """An error as RFC 9457 problem details (``ERROR_FORMAT = "problem+json"``).

    ``code``, ``request_id``, and ``errors`` are extension members, the
    same as in ``ErrorResponse``.
    """

    type: str = ABOUT_BLANK
    """``about:blank``, or ``ERROR_TYPE_BASE_URL`` followed by the code."""
    title: str
    """The same for every occurrence of the type: the status phrase for
    ``about:blank``, else the code in words."""
    status: int
    detail: str
    instance: str | None = None
    """The path of the request that failed."""
    code: str
    request_id: str | None = None
    errors: list[FieldError] | None = None


_BODY_MEMBERS: Final = frozenset(ErrorResponse.model_fields) | frozenset(
    ProblemDetails.model_fields
)
"""The members of an error body, in either format: no extension replaces one."""


def error_response(
    status_code: int,
    detail: str,
    *,
    code: str,
    errors: list[FieldError] | None = None,
    extensions: Mapping[str, object] | None = None,
) -> JSONResponse:
    """Build an error body that carries the request id for support cases.

    It is problem details when ``ERROR_FORMAT`` says so. ``extensions``
    are members of the error's own (``DomainError.extensions``), added
    after the body's; one named as a member of a body, in either format,
    is left out. A lazy string (``gettext_lazy``) is taken as its text.
    """
    request = current_request()
    detail = gettext(str(detail))
    if settings.ERROR_FORMAT == PROBLEM_FORMAT:
        problem = problem_details(
            status_code, detail, code=code, errors=errors, request=request
        )
        return BuiltJSONResponse(
            _extended(problem, extensions),
            status_code=status_code,
            media_type=PROBLEM_MEDIA_TYPE,
        )
    body = ErrorResponse(
        detail=detail,
        code=code,
        request_id=request.request_id if request else None,
        errors=errors,
    )
    return BuiltJSONResponse(_extended(body, extensions), status_code=status_code)


def _extended(
    body: BaseModel, extensions: Mapping[str, object] | None
) -> dict[str, object]:
    """``body``'s members, then each extension not named as a member of a body.

    The names of both formats are left out, so an error extends either
    format with the same members.
    """
    members: dict[str, object] = body.model_dump(exclude_none=True)
    if extensions:
        members.update(
            (name, value)
            for name, value in extensions.items()
            if name not in _BODY_MEMBERS
        )
    return members


def problem_details(
    status_code: int,
    detail: str,
    *,
    code: str,
    errors: list[FieldError] | None = None,
    request: RequestContext | None = None,
) -> ProblemDetails:
    """The RFC 9457 problem for an error answered with ``status_code``.

    Without ``ERROR_TYPE_BASE_URL`` the type is ``about:blank`` and the
    title the status phrase, as RFC 9457 asks; with it, each code is a
    type of its own.
    """
    base = settings.ERROR_TYPE_BASE_URL
    if base is None:
        problem_type, title = ABOUT_BLANK, status_phrase(status_code)
    else:
        problem_type, title = f"{base}{code}", code.replace("_", " ").capitalize()
    return ProblemDetails(
        type=problem_type,
        title=title,
        status=status_code,
        detail=detail,
        instance=quote(_answered_path(request), safe=_PATH_SAFE) if request else None,
        code=code,
        request_id=request.request_id if request else None,
        errors=errors,
    )


def _answered_path(request: RequestContext) -> str:
    """The path the caller sent, which answers to it name (not logs' template)."""
    if isinstance(request, RoutedRequestContext):
        return request.request_path
    return request.path


def status_phrase(status_code: int) -> str:
    """The reason phrase of a status (409: ``Conflict``); ``Error`` if unknown."""
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "Error"


def default_code(status_code: int) -> str:
    """Name a status in snake case (404: ``not_found``); unknown ones are generic."""
    try:
        phrase = HTTPStatus(status_code).phrase
    except ValueError:
        return "http_error"
    return re.sub(r"[^a-z0-9]+", "_", phrase.lower()).strip("_")


def status_code_for(error: DomainError) -> int:
    """Return the HTTP status for ``error`` from its closest mapped base class."""
    for error_type, status_code in STATUS_CODES:
        if isinstance(error, error_type):
            return status_code
    return status.HTTP_400_BAD_REQUEST


async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
    """Answer a ``DomainError`` with its status, message, error code, and extensions."""
    message = str(exc.message)  # A lazy string's text (domainkit.i18n.lazy).
    errors = None
    if isinstance(exc, DuplicateValue):
        errors = duplicate_errors(exc)
    elif isinstance(exc, InvalidField):
        problem = str(exc.problem)
        named = message == f"{exc.field}: {problem}"
        if isinstance(exc.problem, Refusal):  # A built-in marker's (user report A28).
            problem = exc.problem.in_language(gettext)
        if named:  # The marker's own message: the detail says the problem alone.
            message = problem
        errors = [FieldError(loc=["body", exc.field], msg=problem, type=exc.code)]
    return error_response(
        status_code_for(exc),
        message,
        code=exc.code,
        errors=errors,
        extensions=exc.extensions(),
    )


def busy_refusal(error: ServiceBusy) -> APIError:
    """503 for ``error``: its message and code, and ``Retry-After``."""
    return APIError(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        error.message,
        code=error.code,
        headers={"Retry-After": str(error.retry_after)},
    )


def upstream_refusal(error: UpstreamError) -> APIError:
    """The answer to ``error``: its status, code, and detail; ``Retry-After`` if known.

    The detail is the class's, which names no host or URL: the message,
    for logs, may.
    """
    headers = None
    if error.retry_after is not None:
        headers = {"Retry-After": str(error.retry_after)}
    return APIError(error.status_code, error.detail, code=error.code, headers=headers)


async def upstream_error_handler(request: Request, exc: UpstreamError) -> Response:
    """Answer ``UpstreamError`` as ``upstream_refusal`` makes it: not a bug (WEB-23).

    The client logged the failure where it happened; the request is not
    reported to ``ERROR_REPORTERS`` as an unhandled error would be.
    """
    return await http_error_handler(request, upstream_refusal(exc))


async def money_error_handler(request: Request, exc: MoneyError) -> JSONResponse:
    """Answer a ``MoneyError`` with 422, its code, and its summary.

    Its message may name amounts and currencies; the summary names none.
    """
    return error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT, exc.summary, code=exc.code
    )


async def service_busy_handler(request: Request, exc: ServiceBusy) -> Response:
    """Answer ``ServiceBusy`` as the ``APIError`` ``busy_refusal`` makes of it."""
    return await http_error_handler(request, busy_refusal(exc))


def duplicate_errors(error: DuplicateValue) -> list[FieldError] | None:
    """One error per field of a taken value, under ``body``; None if unnamed."""
    if not error.fields:
        return None
    message = (
        "This value is already taken."
        if len(error.fields) == 1
        else "This combination of values is already taken."
    )
    return [
        FieldError(loc=["body", field], msg=message, type=error.code)
        for field in error.fields
    ]


async def http_error_handler(request: Request, exc: HTTPException) -> Response:
    """Answer ``HTTPException`` (unknown routes, 405, ``APIError``) uniformly."""
    if exc.status_code in _BODILESS:
        return Response(status_code=exc.status_code, headers=exc.headers)
    detail = exc.detail if isinstance(exc.detail, str) else _lazy_text(exc.detail)
    code = exc.code if isinstance(exc, APIError) else default_code(exc.status_code)
    response = error_response(
        exc.status_code,
        detail or code.replace("_", " ").capitalize(),
        code=code,
        errors=exc.errors if isinstance(exc, APIError) else None,
        extensions=_members(exc) if isinstance(exc, APIError) else None,
    )
    if exc.headers:
        response.headers.update(exc.headers)
    if exc.status_code == status.HTTP_405_METHOD_NOT_ALLOWED:
        # Starlette lists only the first matching route's methods.
        response.headers["Allow"] = ", ".join(allowed_methods(request))
    return response


def _members(error: APIError) -> Mapping[str, object]:
    """``error.extensions()``; none where a subclass's attribute hides the method.

    A subclass of 2.9's that set ``self.extensions`` to a value of its own
    answered no members with it then: it answers none now, never a 500.
    """
    found: object = error.extensions
    return found() if callable(found) else {}


def _lazy_text(detail: object) -> str | None:
    """A detail that is not text: a lazy string's text, in the active language.

    Anything else (a mapping given to FastAPI's ``HTTPException``) is None.
    The lazy module is imported here, not with this one: serving loads it
    only when something uses it.
    """
    from domainkit.i18n.lazy import LazyString

    return str(detail) if isinstance(detail, LazyString) else None


def allowed_methods(request: Request) -> list[str]:
    """Return every method some route accepts for the request's path."""
    return [
        method
        for method in _METHODS
        if any(
            route.matches({**request.scope, "method": method})[0] is Match.FULL
            for route in request.app.router.routes
        )
    ]


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Answer invalid requests with what is wrong where, never with the input."""
    errors = [
        FieldError(
            loc=list(error.get("loc", ())),
            msg=validation_message(error),
            type=str(error.get("type", "")),
        )
        for error in exc.errors()
    ]
    return error_response(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "The request is invalid.",
        code="validation_error",
        errors=errors,
    )


def database_refusal(exc: BaseException) -> APIError | None:
    """The answer to a database error that is not a bug; None for any other.

    The pool out of connections, and statements cancelled by a timeout or
    lost to another transaction, are 503 ``database_busy``: try again
    shortly. A database that cannot be reached, or cannot serve now, is
    503 ``database_unavailable`` (``unreachable``), with ``Retry-After``
    unless the connection was lost as a commit was sent: that change may
    have been made (``failed_in_doubt``), and the answer is 503
    ``commit_in_doubt`` (since 3.0), its body ``"in_doubt": true``. A value the database
    cannot store (a NUL character, a number or text too long for its
    column) is 422 ``invalid_value``. Integrity errors are answered as
    ``integrity_refusal`` says.
    """
    if isinstance(exc, PoolTimeout):
        return _busy()
    if isinstance(exc, IntegrityError):
        return integrity_refusal(exc)
    if unreachable(exc):
        if failed_in_doubt(exc):  # Lost as it committed: it may be stored.
            return APIError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "The database was lost as the change was committed, so it may "
                "have been made; check before you send it again.",
                code=COMMIT_IN_DOUBT,
                extensions={IN_DOUBT: True},
            )
        return APIError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The database is unavailable; try again shortly.",
            code=DATABASE_UNAVAILABLE,
            headers={"Retry-After": UNAVAILABLE_RETRY_AFTER},
        )
    if not isinstance(exc, DBAPIError):
        return None
    state = sqlstate(exc)
    if state in BUSY_STATES:
        return _busy()
    if state is not None and state.startswith(DATA_EXCEPTION):
        return APIError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "A value cannot be stored: it is too long, out of range, or holds "
            "a character the database refuses.",
            code="invalid_value",
        )
    return None


def transient(exc: BaseException) -> bool:
    """Whether ``exc`` says that what the work needs cannot serve now: try later.

    Read on the error and on what it was raised from (``_chain``), from
    the error outwards, the first that settles it deciding:

    - Transient: a connection that failed (``ConnectionError``), a
      timeout (``TimeoutError``), a name that did not resolve
      (``socket.gaierror``), ``ServiceBusy``, a cache, ledger, or broker
      out of reach (``CacheUnavailable``, ``LedgerUnavailable``,
      ``BrokerUnavailable``), or a database that is busy or out of reach,
      as ``database_refusal`` answers with 503.
    - Not: a refusal (a ``DomainError``, such as the guard's
      ``UnsafeURL``), the settings (``ImproperlyConfigured``), an outgoing
      call's failure that trying again cannot change (``UpstreamError``
      whose ``retryable`` is False: an answer too large to read), a 4xx
      answer but 408 and 429, or another answer of the database.

    An ``UpstreamError`` that none of these settles, or a host's circuit
    open, is transient, and so is a 5xx answer; any other error is the
    work's own. An exception group is transient if an error it holds is.
    No error is read twice, though a group may hold the error raised from
    it, and ``_READ`` errors at most are read in all (since 2.9, ADR 0196).
    """
    return _transient(exc, set())


def _transient(exc: BaseException, read: set[int]) -> bool:
    """``transient``, past the errors ``read`` holds the ids of already."""
    found_upstream = False
    for seen in _chain(exc):
        if id(seen) in read or len(read) >= _READ:
            break
        read.add(id(seen))
        if isinstance(seen, BaseExceptionGroup):
            return any(_transient(each, read) for each in seen.exceptions)
        decided = _settles(seen)
        if decided is not None:
            return decided
        found_upstream = found_upstream or isinstance(seen, UpstreamError)
    return found_upstream


def _settles(exc: BaseException) -> bool | None:
    """True or False if ``exc`` alone says whether to try again; None if not."""
    from domainkit.broker.base import BrokerUnavailable  # Loaded when asked.
    from domainkit.cache.base import CacheUnavailable
    from domainkit.ledger.base import LedgerUnavailable

    if isinstance(exc, DomainError | ImproperlyConfigured):
        return False
    if isinstance(exc, UpstreamError) and not exc.retryable:
        return False
    answered = getattr(getattr(exc, "response", None), "status_code", None)
    if (
        isinstance(answered, int)
        and status.HTTP_400_BAD_REQUEST
        <= answered
        < status.HTTP_500_INTERNAL_SERVER_ERROR
    ):
        return answered in RETRIED_STATUSES
    if isinstance(answered, int) and answered >= status.HTTP_500_INTERNAL_SERVER_ERROR:
        return True
    state = getattr(exc, "sqlstate", None)
    if isinstance(state, str) and not isinstance(exc, DBAPIError):  # A driver's own.
        return state in BUSY_STATES | UNAVAILABLE_STATES or state.startswith(
            CONNECTION_EXCEPTION
        )
    if isinstance(
        exc,
        ConnectionError
        | TimeoutError
        | socket.gaierror
        | ServiceBusy
        | CacheUnavailable
        | LedgerUnavailable
        | BrokerUnavailable,
    ):
        return True
    refusal = database_refusal(exc)
    if refusal is None:
        return None
    return refusal.status_code == status.HTTP_503_SERVICE_UNAVAILABLE


def _chain(exc: BaseException) -> Iterator[BaseException]:
    """``exc``, then what it was raised from, ``_CAUSES`` errors at most.

    Its cause where one is set; else the error it was raised while
    handling, unless that is suppressed (``raise ... from None``).
    """
    seen: BaseException | None = exc
    for _ in range(_CAUSES):
        if seen is None:
            return
        yield seen
        if seen.__cause__ is not None or seen.__suppress_context__:
            seen = seen.__cause__
        else:
            seen = seen.__context__


def unreachable(exc: BaseException) -> bool:
    """Whether ``exc`` says the database cannot be reached, or cannot serve now.

    A connection lost or refused: SQLAlchemy found it disconnected, or its
    SQLSTATE is of class ``08``. A server shutting down, starting up or
    failing over, or out of connections (``UNAVAILABLE_STATES``). And a
    connection that could not be opened: asyncpg raises the socket's error
    (refused, an unknown host, ``CONNECT_TIMEOUT``) as it is, so an
    ``OSError`` raised while SQLAlchemy's pool opened a connection counts.
    A login refused (a wrong password, a database that does not exist) is
    a mistake in the settings, reported as any other error.
    """
    if isinstance(exc, DBAPIError):
        state = sqlstate(exc)
        return exc.connection_invalidated or (
            state is not None
            and (state.startswith(CONNECTION_EXCEPTION) or state in UNAVAILABLE_STATES)
        )
    return (
        isinstance(exc, OSError)
        and not isinstance(exc, DeadlineExceeded)
        and _raised_connecting(exc)
    )


def _raised_connecting(exc: BaseException) -> bool:
    """Whether ``exc`` was raised as SQLAlchemy's pool opened a connection.

    By the driver, or the engine's creator, under the pool's ``__connect``:
    not by a listener (a pool's ``connect`` or ``checkout`` listener of a
    project's), whose error is the project's own.
    """
    connecting = False
    trace = exc.__traceback__
    while trace is not None:
        frame = trace.tb_frame
        module = frame.f_globals.get("__name__", "")
        if module == _POOL and frame.f_code.co_name == "__connect":
            connecting = True
        elif connecting and module.startswith(_EVENTS):
            return False
        trace = trace.tb_next
    return connecting


def integrity_refusal(exc: IntegrityError) -> APIError | None:
    """The answer to a constraint the database enforced; None if unknown.

    A taken unique value is 409 with the constraint's code (outside a unit
    of work, which raises ``DuplicateValue`` itself). A foreign key is 409
    ``referenced``: the row is still referenced, or refers to a row that
    does not exist. A NOT NULL column is 422 ``missing_value``, and a CHECK
    constraint 422 ``check_violation``. Fields are named where the
    database says which; values never are.
    """
    duplicate = duplicate_value(exc, metadata)
    if duplicate is not None:
        return APIError(
            status.HTTP_409_CONFLICT,
            duplicate.message,
            code=duplicate.code,
            errors=duplicate_errors(duplicate),
        )
    violation = integrity_violation(exc, metadata)
    if violation is None:
        return None
    if violation.kind == "foreign_key":
        return _referenced(violation)
    if violation.kind == "not_null":
        return APIError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "A required value is missing.",
            code="missing_value",
            errors=_field_errors(violation, "This field is required.", "missing_value"),
        )
    return APIError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "A value breaks a rule of the data: it is out of the range or set the "
        "database accepts.",
        code="check_violation",
        errors=_field_errors(
            violation, "This value is not allowed.", "check_violation"
        ),
    )


def _referenced(violation: IntegrityViolation) -> APIError:
    """409 ``referenced``, saying which side of the reference broke, if known."""
    if violation.still_referenced is True:
        detail = "Other records still refer to this one; change or remove them first."
    elif violation.still_referenced is False:
        detail = "A record this one refers to does not exist."
    else:
        detail = (
            "A reference between records would break: a record this one refers "
            "to does not exist, or other records still refer to it."
        )
    return APIError(
        status.HTTP_409_CONFLICT,
        detail,
        code="referenced",
        errors=_field_errors(violation, "No such record.", "referenced"),
    )


def _field_errors(
    violation: IntegrityViolation, message: str, kind: str
) -> list[FieldError] | None:
    """One error per field the violation names, under ``body``."""
    return [
        FieldError(loc=["body", field], msg=message, type=kind)
        for field in violation.fields
    ] or None


def sqlstate(exc: DBAPIError) -> str | None:
    """The SQLSTATE of a driver's error, from asyncpg or psycopg."""
    state = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
    return state if isinstance(state, str) else None


def refusal_reason(exc: BaseException) -> str:
    """How logs name a refused statement: its SQLSTATE, or SQLite's error name.

    Constraints are named too; values never are.
    """
    if not isinstance(exc, DBAPIError):
        return type(exc).__name__
    state = sqlstate(exc)
    name = getattr(exc.orig, "sqlite_errorname", None)
    reason = f"SQLSTATE {state}" if state or not isinstance(name, str) else name
    if isinstance(exc, IntegrityError):
        violation = integrity_violation(exc, metadata)
        constraint = violation.constraint if violation else None
        if constraint is None:
            duplicate = duplicate_value(exc, metadata)
            constraint = duplicate.constraint if duplicate else None
        if constraint:
            reason += f", constraint {constraint}"
    return reason


def _busy() -> APIError:
    """503: the database cannot take the request now."""
    return APIError(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "The database is busy; try again shortly.",
        code="database_busy",
        headers={"Retry-After": "1"},
    )


def install_exception_handlers(app: FastAPI) -> None:
    """Register the error handlers on ``app``: domain, HTTP, busy, upstream, money."""
    app.add_exception_handler(DomainError, domain_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(ServiceBusy, service_busy_handler)  # type: ignore[arg-type]
    app.add_exception_handler(UpstreamError, upstream_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(MoneyError, money_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(HTTPException, http_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(
        RequestValidationError,
        validation_error_handler,  # type: ignore[arg-type]
    )


def error_responses(*codes: int) -> dict[int | str, dict[str, object]]:
    """OpenAPI ``responses`` for the error statuses a route may answer with.

    ``@router.get("/x", responses=error_responses(401, 403, 404))`` documents
    each with the ``ErrorResponse`` body. 400, 413, 422, 429, and 500 are
    documented on every route by the application already.
    """
    return {code: {"model": ErrorResponse} for code in codes}
