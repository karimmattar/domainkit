"""Declare a route of a resource on FastAPI: its parameters, answers, and endpoint.

A route kind describes a route (``RouteSpec``) and how it answers
(``handle``); ``add_route`` gives FastAPI an endpoint whose signature names
what the route reads (the unit of work, the ids in the path, the page, the
body, the conditional headers, the dependencies of ``provide``), documents
the errors it may answer with, guards it with the resource's rules, and
hands each request's values to ``handle`` as a ``RouteContext``.
"""

import inspect
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Annotated, Any, Final, cast

from fastapi import Body, Depends, Path, Request, status
from fastapi import Query as QueryParameters
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel

from domainkit.ddd.uow import UnitOfWork
from domainkit.http.access import Require, Rule
from domainkit.http.errors import error_responses
from domainkit.http.middleware import (
    body_limit,
    decides_body_limit,
    response_unkept,
)
from domainkit.http.openapi import REQUIRED_HEADERS
from domainkit.http.pagination import PageRequest

from .context import (
    DEFAULT,
    MERGE_PATCH,
    PROVIDED,
    Handle,
    Operation,
    RouteContext,
    RouteSpec,
    UnitOfWorkFactory,
)
from .reach import check_parent, rules_of

if TYPE_CHECKING:
    from fastapi.routing import APIRoute

    from . import ResourceRouter

IF_NONE_MATCH: Final = "The ETag you hold: 304 if it is current."
IF_MODIFIED_SINCE: Final = (
    "The Last-Modified you hold: 304 if it is current, unless If-None-Match is sent."
)
ETAG: Final = {
    "description": "The version of the aggregate answered: send it back as "
    "If-Match to change it, or If-None-Match to read it again.",
    "schema": {"type": "string"},
}
LOCATION: Final = {
    "description": "Where the aggregate created is read.",
    "schema": {"type": "string"},
}
OPTIONAL: Final = (
    "parent_uow",
    "body",
    "parameters",
    "page",
    "filters",
)
"""Parameters some routes take, which the context names alike."""
IF_MATCH_ASKED: Final = (
    "The ETag of the version you read, one tag; 412 if it changed since."
)
"""What a twin's ``If-Match`` does, whose rule is not given it (ADR 0178)."""
IF_MATCH_BOUND: Final = (
    "The ETag of the version you read, one tag: the act is bound to it, and must "
    "send the same; 412 if it changed since."
)
"""What a twin's ``If-Match`` does, whose rule binds the act to it (ADR 0178)."""
MAX_HEADER: Final = 4096
"""The longest ``If-Match`` or ``If-None-Match`` a route reads."""


def add_route(router: "ResourceRouter", spec: RouteSpec, handle: Handle) -> "APIRoute":
    """Add the route ``spec`` describes to ``router``, and return it."""
    name = f"{router.name_prefix}{spec.name}"
    rules = spec.rules
    if rules is None:
        rules = rules_of(router, spec.action, spec.rule)
    endpoint = _endpoint(router, spec, handle, name)
    if spec.body_limit is not None:
        body_limit(spec.body_limit)(endpoint)
    if spec.body_limit_per_request:
        decides_body_limit(endpoint, first=spec.body_limit_first)
    if not router.keep_responses:
        response_unkept(endpoint)
    served = router.serves_tenant(spec.path)  # The router puts it first.
    router.add_api_route(
        spec.path,
        endpoint,
        methods=[spec.method],
        name=name,
        summary=spec.summary,
        status_code=spec.status_code,
        response_model=(
            None if spec.returns is None or spec.returns is DEFAULT else spec.returns
        ),
        responses=_responses(router, spec, rules, served=served),
        dependencies=[
            *spec.before_rules,
            *([Depends(Require(*rules))] if rules else []),
            *router.after_rules,
            *spec.dependencies,
        ]
        or None,
        openapi_extra=_extra(router, spec),
    )
    router.operations.append(
        Operation(
            name=name,
            method=spec.method,
            path=f"{router.prefix}{spec.path}",
            action=spec.action,
            rules=rules,
            summary=spec.summary,
            detail=spec.detail,
            body=spec.body,
            parameters=spec.asked,
        )
    )
    return cast("APIRoute", router.routes[-1])  # add_api_route appends it.


def _endpoint(
    router: "ResourceRouter", spec: RouteSpec, handle: Handle, name: str
) -> Callable[..., Awaitable[object]]:
    """The endpoint FastAPI calls: it takes the parameters and answers by ``handle``.

    Its signature is made here, so FastAPI reads what to resolve from it,
    as from a function written by hand.
    """
    parent = router.parent
    parameters = _parameters(router, spec)
    taken = {each.name for each in parameters}
    ids = tuple(
        each
        for each in (router.lookup, parent.lookup if parent is not None else None)
        if each in taken
    )
    optional = tuple(each for each in OPTIONAL if each in taken)
    provided = tuple((f"{PROVIDED}{field}", field) for field in spec.provided)
    headers = _headers(router, spec)

    async def endpoint(**values: Any) -> object:  # noqa: ANN401 - the route's parameters.
        request = values["request"]
        conditions = _read_headers(request, headers) if headers else {}
        context = RouteContext(
            request=request,
            uow=values["uow"],
            ids={each: values[each] for each in ids},
            provided={field: values[key] for key, field in provided},
            if_match=conditions.get("if_match"),
            if_none_match=conditions.get("if_none_match"),
            if_modified_since=conditions.get("if_modified_since"),
            **{each: values[each] for each in optional},
        )
        if parent is not None:
            await check_parent(router, context)
        return await handle(context)

    endpoint.__name__ = endpoint.__qualname__ = name
    endpoint.__doc__ = spec.summary
    if spec.detail and spec.writes and spec.requires_if_match(router.require_if_match):
        setattr(endpoint, REQUIRED_HEADERS, ("If-Match",))
    endpoint.__signature__ = inspect.Signature(parameters)  # type: ignore[attr-defined]
    return endpoint


def _parameters(router: "ResourceRouter", spec: RouteSpec) -> list[inspect.Parameter]:
    """What the endpoint takes, in order: what FastAPI resolves for the route."""
    parameters = [
        parameter("request", Request),
        parameter("uow", Annotated[object, Depends(router.unit_of_work)]),
    ]
    if router.parent is not None:
        parameters += [
            parameter(router.parent.lookup, Annotated[router.parent.id_type, Path()]),
            parameter(
                "parent_uow", Annotated[object, Depends(router.parent.unit_of_work)]
            ),
        ]
    if spec.detail:
        parameters.append(parameter(router.lookup, Annotated[router.id_type, Path()]))
    if spec.listing:
        parameters.append(
            parameter("page", Annotated[PageRequest, Depends(router.pagination)])
        )
        if router.filters is not None:
            parameters.append(
                parameter(
                    "filters", Annotated[object, Depends(router.filters_dependency)]
                )
            )
    if spec.body is not None:
        parameters.append(parameter("body", Annotated[spec.body, Body()]))
    if spec.asked is not None:
        parameters.append(
            parameter("parameters", Annotated[spec.asked, QueryParameters()])
        )
    parameters.extend(
        parameter(f"{PROVIDED}{field}", Annotated[object, Depends(dependency)])
        for field, dependency in spec.provided.items()
    )
    return parameters


def _headers(
    router: "ResourceRouter", spec: RouteSpec
) -> tuple[tuple[str, str, str], ...]:
    """The conditional headers the route reads: the field, the header, its doc.

    They are read from the request itself, not resolved by FastAPI as
    parameters: the work is the same on every request, and FastAPI's costs
    a route about as much as the rest of its routing (C6).
    """
    found: list[tuple[str, str, str]] = []
    if spec.reads:
        found.append(("if_none_match", "If-None-Match", IF_NONE_MATCH))
    if spec.reads and spec.detail and router.last_modified is not None:
        found.append(
            (
                "if_modified_since",
                "If-Modified-Since",
                IF_MODIFIED_SINCE,
            )
        )
    if spec.detail and spec.writes:
        found.append(
            (
                "if_match",
                "If-Match",
                "Required: the ETag of the version you change; 412 if it changed since."
                if spec.requires_if_match(router.require_if_match)
                else "The ETag of the version you change; 412 if it changed since.",
            )
        )
    elif spec.detail and spec.conditional:
        said = IF_MATCH_BOUND if spec.binds_if_match else IF_MATCH_ASKED
        found.append(("if_match", "If-Match", said))
    return tuple(found)


def _read_headers(
    request: Request, headers: tuple[tuple[str, str, str], ...]
) -> dict[str, str | None]:
    """Each conditional header the route reads, by its context's field.

    Raises:
        RequestValidationError: One is longer than ``MAX_HEADER``: 422, as
            for any parameter out of bounds.
    """
    found: dict[str, str | None] = {}
    for field, header, _ in headers:
        value = request.headers.get(header)
        if value is not None and len(value) > MAX_HEADER:
            raise RequestValidationError(
                [
                    {
                        "type": "string_too_long",
                        "loc": ("header", header.lower()),
                        "msg": f"String should have at most {MAX_HEADER} characters",
                        "input": value,
                        "ctx": {"max_length": MAX_HEADER},
                    }
                ]
            )
        found[field] = value
    return found


def _responses(
    router: "ResourceRouter",
    spec: RouteSpec,
    rules: tuple[Rule, ...],
    *,
    served: bool = False,
) -> dict[int | str, dict[str, Any]]:
    """The answers OpenAPI documents for the route, errors first.

    A route ``served`` as a tenant answers ``401`` and ``404`` to callers
    who do not belong to it.
    """
    codes = [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN] if rules else []
    if served and not rules:
        codes.append(status.HTTP_401_UNAUTHORIZED)
    if spec.detail or served:
        codes.append(status.HTTP_404_NOT_FOUND)
    if spec.writes:
        codes += [status.HTTP_409_CONFLICT, status.HTTP_422_UNPROCESSABLE_CONTENT]
    if spec.writes and spec.detail:
        codes.append(status.HTTP_412_PRECONDITION_FAILED)
        if spec.requires_if_match(router.require_if_match):
            codes.append(status.HTTP_428_PRECONDITION_REQUIRED)
    elif spec.conditional and spec.detail:
        codes.append(status.HTTP_412_PRECONDITION_FAILED)
    if spec.body is not None:
        codes.append(status.HTTP_408_REQUEST_TIMEOUT)
    exporting = spec.listing and len(router.media_types) > 1
    if spec.listing or spec.asked is not None or _headers(router, spec):
        codes.append(status.HTTP_422_UNPROCESSABLE_CONTENT)
    if exporting:
        codes.append(status.HTTP_406_NOT_ACCEPTABLE)
    responses: dict[int | str, dict[str, Any]] = dict(error_responses(*codes))
    if exporting:
        exports = router.media_types[1:]
        responses[status.HTTP_200_OK] = {
            "content": {media: {"schema": {"type": "string"}} for media in exports},
            "description": "A page as JSON; every match as "
            + " or ".join(exports)
            + f", by Accept, up to {router.max_export}.",
        }
    if spec.reads:
        responses[status.HTTP_304_NOT_MODIFIED] = {
            "description": "The ETag sent is still current."
        }
    answers_aggregate = spec.returns is DEFAULT or spec.returns is router.schema
    if spec.reads or (spec.writes and answers_aggregate):
        headers = {"ETag": ETAG}
        if spec.status_code == status.HTTP_201_CREATED:
            headers["Location"] = LOCATION
        responses.setdefault(spec.status_code, {})["headers"] = headers
    return responses


def _extra(router: "ResourceRouter", spec: RouteSpec) -> dict[str, Any] | None:
    """What OpenAPI says beyond FastAPI.

    The conditional headers the route reads itself; and ``PATCH`` takes
    JSON Merge Patch too.
    """
    extra: dict[str, Any] = {}
    if headers := _headers(router, spec):
        extra["parameters"] = [
            {
                "name": header,
                "in": "header",
                "required": False,
                "description": description,
                "schema": {"type": "string", "maxLength": MAX_HEADER},
            }
            for _, header, description in headers
        ]
    if spec.body is not None and spec.method == "PATCH":
        extra["requestBody"] = {"content": {MERGE_PATCH: {"schema": inline(spec.body)}}}
    return extra or None


def parameter(
    name: str, annotation: object, default: object = inspect.Parameter.empty
) -> inspect.Parameter:
    """A keyword-only parameter of a generated endpoint."""
    return inspect.Parameter(
        name, inspect.Parameter.KEYWORD_ONLY, annotation=annotation, default=default
    )


def inline(body: type[BaseModel]) -> dict[str, Any]:
    """``body``'s JSON schema, inline: a reference by name could miss a renamed one.

    FastAPI names a schema after its class, or after its module too when two
    classes share a name; nested schemas are referred to as components.
    """
    schema = body.model_json_schema(ref_template="#/components/schemas/{model}")
    schema.pop("$defs", None)
    return schema


def unit_of_work_dependency(
    factory: UnitOfWorkFactory | type[UnitOfWork],
) -> UnitOfWorkFactory:
    """A unit of work dependency; a class is called without arguments.

    FastAPI would read a class's ``__init__`` parameters from the query
    string, and call it on its thread pool, so it is wrapped in a coroutine.
    """
    if not isinstance(factory, type):
        return factory

    async def unit_of_work() -> UnitOfWork:
        made: UnitOfWork = factory()
        return made

    return unit_of_work


def awaited[T](dependency: T) -> T:
    """A class dependency (a ``FilterSet``) FastAPI awaits, built on the loop.

    FastAPI calls a class on its thread pool; this coroutine takes the
    class's parameters and builds it where the request runs.
    """
    if not isinstance(dependency, type):
        return dependency
    cls: type = dependency

    async def build(**values: Any) -> object:  # noqa: ANN401 - the class's own parameters.
        return cls(**values)

    build.__signature__ = inspect.signature(cls)  # type: ignore[attr-defined]
    return cast("T", build)
