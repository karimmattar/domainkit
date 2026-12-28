"""How a resource answers: aggregates as JSON, tagged, linked, as the caller sees them.

Each aggregate is shown through the resource's schema (``present``), without
the fields its ``FieldPolicy`` hides from the caller, with its links if the
resource has them, and with an ``ETag`` of what was sent, so a later
``If-None-Match`` answers ``304``. Writes answer the aggregate (``Location``
for one created), another schema, or nothing. A resource with
``present_many`` shows the aggregates of one answer (a page, an export's
chunk, a query's items, or one aggregate) in one call, which may load
what other domains hold for all of them at once (ADR 0170).
"""

import inspect
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime
from typing import TYPE_CHECKING, Any, Final, cast
from urllib.parse import quote
from weakref import WeakKeyDictionary

from fastapi import Response, status
from fastapi.routing import iter_route_contexts
from pydantic import AliasChoices, BaseModel, Field, create_model
from pydantic.fields import FieldInfo
from starlette.applications import Starlette
from starlette.convertors import PathConvertor
from starlette.requests import HTTPConnection
from starlette.routing import compile_path

from domainkit.ddd.fields import fields_of
from domainkit.ddd.model import AggregateRoot
from domainkit.ddd.repository import Repository
from domainkit.http.responses import BuiltJSONResponse
from domainkit.utils.headers import none_match

from ..batches import BatchResult
from ..conditional import entity_tag
from ..schemas import DomainSchema
from .context import DEFAULT, MODELS, Aggregate, Returns, RouteContext

if TYPE_CHECKING:
    from . import ResourceRouter

_PARAMETERS: Final = WeakKeyDictionary[
    Starlette, dict[str, tuple[tuple[str, str], ...]]
]()
"""The path parameters of each read route, by application and route name."""


async def answer(
    router: "ResourceRouter",
    context: RouteContext,
    result: object,
    returns: Returns,
    status_code: int,
) -> Response:
    """The answer to a write: the aggregate (tagged), another schema, or none.

    Raises:
        RuntimeError: The service returned nothing to answer with.
    """
    if returns is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if result is None:
        raise RuntimeError("The service returned nothing; set returns=None.")
    if (returns is DEFAULT or returns is router.source_schema) and isinstance(
        result, AggregateRoot
    ):
        headers = {}
        if status_code == status.HTTP_201_CREATED:
            headers["Location"] = url(router, context, router.read_name, result.id)
        return await respond(
            router, context, result, status_code=status_code, headers=headers
        )
    document = await shown_as(router, context, returns, result)
    return BuiltJSONResponse(document, status_code=status_code)


async def batch_result(
    router: "ResourceRouter",
    context: RouteContext,
    result: object,
    returns: Returns,
    status_code: int,
) -> BatchResult:
    """One item's result: the aggregate (tagged), another schema, or none.

    Raises:
        RuntimeError: The service returned nothing to answer with.
    """
    if returns is None:
        return BatchResult(status=status.HTTP_204_NO_CONTENT)
    if result is None:
        raise RuntimeError("The service returned nothing; set returns=None.")
    if (returns is DEFAULT or returns is router.source_schema) and isinstance(
        result, AggregateRoot
    ):
        document, _, etag = await tagged(router, context, result)
        location = (
            url(router, context, router.read_name, result.id)
            if status_code == status.HTTP_201_CREATED
            else None
        )
        return BatchResult(
            status=status_code, item=document, etag=etag, location=location
        )
    document = await shown_as(router, context, returns, result)
    return BatchResult(status=status_code, item=document)


async def shown_as(
    router: "ResourceRouter", context: RouteContext, returns: Returns, result: object
) -> dict[str, Any]:
    """``result``'s JSON as the schema a write returns (the resource's, by default).

    The fields the resource's policy hides from the caller are left out
    of whatever schema it is (WEB-20), by the attribute each field is read
    from, so a field that renames a hidden one (``validation_alias``) is
    left out too: another view of the aggregate shows no more of it than a
    read does. A ``from_domain`` that is a coroutine is awaited (since
    2.11): it may read another domain, as ``present_many`` does.
    """
    schema = router.source_schema if returns is DEFAULT else returns
    made = presenter(schema)(result)  # type: ignore[arg-type] # Not None: 204.
    shown: BaseModel = await made if inspect.isawaitable(made) else made
    hidden = await hidden_fields(router, context.request)
    if not hidden:
        return shown.model_dump(mode="json")
    left_out = {
        name
        for name, field in type(shown).model_fields.items()
        if sources(name, field) & hidden
    }
    return shown.model_dump(mode="json", exclude=left_out)


def sources(name: str, field: FieldInfo) -> set[str]:
    """The attributes a schema's field ``name`` may be read from.

    Its name, and its ``validation_alias``'s, or, for a path or choices,
    the first attribute of each.
    """
    alias = field.validation_alias  # An ``alias`` sets it too.
    if alias is None or isinstance(alias, str):
        return {name, alias or name}
    paths = alias.choices if isinstance(alias, AliasChoices) else [alias]
    return {
        name,
        *(str(path if isinstance(path, str) else path.path[0]) for path in paths),
    }


async def tagged(
    router: "ResourceRouter", context: RouteContext, aggregate: Aggregate
) -> tuple[dict[str, Any], bytes, str]:
    """An aggregate's JSON for this caller, its bytes, and its ``ETag``."""
    hidden = await hidden_fields(router, context.request)
    [document] = await documents(router, context, [aggregate], hidden)
    body = bytes(BuiltJSONResponse(document).body)
    return document, body, entity_tag(aggregate.version, body)


async def respond(
    router: "ResourceRouter",
    context: RouteContext,
    aggregate: Aggregate,
    *,
    status_code: int = status.HTTP_200_OK,
    headers: Mapping[str, str] | None = None,
    if_none_match: str | None = None,
    modified: datetime | None = None,
    if_modified_since: str | None = None,
) -> Response:
    """One aggregate as JSON, tagged; ``304`` if the caller's copy is current.

    It is current when ``If-None-Match`` names the tag or, without one,
    when ``modified`` (``Last-Modified``) is no later than
    ``If-Modified-Since``, to the second.
    """
    _, body, etag = await tagged(router, context, aggregate)
    tags = {"ETag": etag}
    if modified is not None:
        tags["Last-Modified"] = format_datetime(modified.astimezone(UTC), usegmt=True)
    if none_match(if_none_match, etag) or (
        if_none_match is None and unmodified(modified, if_modified_since)
    ):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=tags)
    return Response(
        body,
        status_code=status_code,
        media_type="application/json",
        headers={**(headers or {}), **tags},
    )


def unmodified(modified: datetime | None, since: str | None) -> bool:
    """Whether ``modified`` is no later than the HTTP date ``since``, to the second.

    A date that does not parse, or one without a zone, counts as absent
    (RFC 9110: the condition is then ignored).
    """
    if modified is None or since is None:
        return False
    try:
        held = parsedate_to_datetime(since)
    except (TypeError, ValueError):
        return False
    if held.tzinfo is None:
        return False
    return modified.replace(microsecond=0) <= held


type ManyPresenter = Callable[
    [Sequence[Any], HTTPConnection], Awaitable[Sequence[BaseModel]]
]
"""``present_many``: the aggregates of one answer, and the request; their schemas."""


async def documents(
    router: "ResourceRouter",
    context: RouteContext,
    aggregates: Sequence[Aggregate],
    hidden: frozenset[str],
    include: set[str] | None = None,
) -> list[dict[str, Any]]:
    """The JSON of each aggregate (``include``'s fields), without the hidden ones.

    ``present_many`` shows them all in one call; else ``present`` shows
    each.

    Raises:
        RuntimeError: ``present_many`` answered other than one schema for
            each aggregate, in their order: a schema with an ``id`` must
            show the aggregate's.
    """
    many = router.present_many
    if many is None:
        made = [router.present(each) for each in aggregates]
        if made and inspect.isawaitable(made[0]):
            shown = await awaited(made)
        else:
            shown = cast("list[BaseModel]", made)
    elif not aggregates:
        shown = []
    else:
        shown = list(await many(aggregates, context.request))
        if len(shown) != len(aggregates) or any(
            str(getattr(each, "id", aggregate.id)) != str(aggregate.id)
            for aggregate, each in zip(aggregates, shown, strict=False)
        ):
            raise RuntimeError(
                f"present_many answered {len(shown)} for {len(aggregates)} "
                "aggregates, or not in their order: it answers one for each, "
                "in their order."
            )
    return [
        dump(router, context, aggregate, each, hidden, include)
        for aggregate, each in zip(aggregates, shown, strict=True)
    ]


async def awaited(made: list[Any]) -> list[BaseModel]:
    """Each schema a coroutine ``from_domain`` makes, awaited in order.

    Asked only where the first is awaitable, so a page that a synchronous
    ``present`` shows costs one check, not one an aggregate. Those not
    started when one raises are closed, so none is left never awaited.
    """
    try:
        return [await each if inspect.isawaitable(each) else each for each in made]
    finally:
        for each in made:
            if inspect.iscoroutine(each):
                each.close()  # Nothing, for one that ran.


def dump(
    router: "ResourceRouter",
    context: RouteContext,
    aggregate: Aggregate,
    shown: BaseModel,
    hidden: frozenset[str],
    include: set[str] | None = None,
) -> dict[str, Any]:
    """One aggregate's JSON, as ``shown`` (``include``'s fields), less the hidden."""
    document = shown.model_dump(mode="json", include=include, exclude=set(hidden))
    if router.links:
        document["links"] = links(router, context, aggregate)
    return document


def links(
    router: "ResourceRouter", context: RouteContext, aggregate: Aggregate
) -> dict[str, str]:
    """The aggregate's own URL, and its parent's."""
    found = {"self": url(router, context, router.read_name, aggregate.id)}
    if router.parent is not None:
        found["parent"] = url(
            router,
            context,
            router.parent.read_name,
            context.ids[router.parent.lookup],
            parent=True,
        )
    return found


def url(
    router: "ResourceRouter",
    context: RouteContext,
    name: str,
    id_: object,
    *,
    parent: bool = False,
) -> str:
    """The path of the read route ``name`` for ``id_``, percent-encoded.

    The other parameters of its path are the request's: the parent's id,
    and those of the resource's prefix (``/companies/{company_id}/...``)
    and of the routers it is included in (``/orgs/{org}``). The ids the
    route read are written as their type writes them.
    """
    owner = router.parent if parent else router
    assert owner is not None  # noqa: S101 - a parent was asked for only with one.
    request = context.request
    given = {
        **request.path_params,
        **{key: str(value) for key, value in context.ids.items()},
        owner.lookup: str(id_),
    }
    params = {
        each: quote(str(given[each]), safe=kept)
        for each, kept in parameters(request.app, name, owner)
        if each in given
    }
    path = request.app.url_path_for(name, **params)
    # A path for a response's links, not a response (a Flask rule).
    # nosemgrep: directly-returned-format-string  # noqa: ERA001
    return f"{request.scope.get('root_path', '')}{path}"


def parameters(
    app: Starlette, name: str, owner: "ResourceRouter"
) -> tuple[tuple[str, str], ...]:
    """The path parameters of ``app``'s route ``name``, and what each keeps as is.

    A ``path`` parameter keeps its slashes. Read once per application,
    from the first route of that name FastAPI lists, under the prefixes of
    the routers it is included in; one it does not list (in a mount), from
    ``owner``'s prefix.
    """
    known = _PARAMETERS.setdefault(app, {})
    found = known.get(name)
    if found is None:
        path = next(
            (
                each.path
                for each in iter_route_contexts(app.routes)
                if each.name == name and each.path
            ),
            f"{owner.prefix}/{{{owner.lookup}}}",
        )
        convertors = compile_path(path)[2]
        found = known[name] = tuple(
            (each, "/" if isinstance(convertor, PathConvertor) else "")
            for each, convertor in convertors.items()
        )
    return found


async def hidden_fields(
    router: "ResourceRouter", request: HTTPConnection
) -> frozenset[str]:
    """The fields the caller may not see."""
    return (
        await router.policy.hidden(request)
        if router.policy is not None
        else frozenset()
    )


def presenter(schema: type[BaseModel]) -> Callable[[Any], BaseModel]:
    """How to show an aggregate as ``schema``: ``from_domain``, or its attributes."""
    if issubclass(schema, DomainSchema):
        return schema.from_domain
    from_domain = getattr(schema, "from_domain", None)
    if callable(from_domain):
        return from_domain  # type: ignore[no-any-return]

    def show(value: object) -> BaseModel:
        if isinstance(value, schema):
            return value
        return schema.model_validate(value, from_attributes=True)

    return show


def left_sealed(router: "ResourceRouter", repository: object) -> frozenset[str]:
    """The encrypted fields a list of ``router`` leaves sealed (user report U21).

    Those of the aggregate itself its schema never reads, while it shows
    the aggregate field by field (``router.shown_by_fields``, still its
    ``present``) and ``repository`` filters and pages as the framework does:
    a repository that overrides either may read the aggregates it loads.
    Empty anywhere else, so every field is opened, as before.
    """
    shown = router.shown_by_fields
    if (
        shown is None
        or router.present is not shown
        or router.present_many is not None
        or getattr(type(repository), "filter", None) is not Repository.filter
        or getattr(type(repository), "paginate", None) is not Repository.paginate
    ):
        return frozenset()
    model = router.model
    found = router.unshown_sealed.get(model)
    if found is None:
        found = router.unshown_sealed[model] = _unread_sealed(
            model, router.source_schema
        )
    return found


def _unread_sealed(model: type, schema: type[BaseModel]) -> frozenset[str]:
    """``model``'s encrypted fields that showing it as ``schema`` never reads.

    Empty unless every attribute ``schema`` reads is known, and a field of
    ``model``: a property may read a sealed field.
    """
    fields = fields_of(model)
    sealed = {name for name, info in fields.items() if info.encrypted}
    read = read_attributes(schema) if sealed else None
    if read is None or not read <= fields.keys():
        return frozenset()
    return frozenset(sealed - read)


def read_attributes(schema: type[BaseModel]) -> set[str] | None:
    """The attributes of an aggregate ``presenter(schema)`` reads, if known.

    A ``DomainSchema`` reads its ``domain_fields``; a schema read from the
    aggregate's attributes, each field's ``sources``. None where code of the
    schema's own may read others: a ``from_domain`` of its own, or code
    that is handed the aggregate before its fields are read
    (``_validated_as_declared``).
    """
    if issubclass(schema, DomainSchema):
        own = getattr(schema.from_domain, "__func__", None)
        if own is not DomainSchema.from_domain.__func__:  # type: ignore[attr-defined]
            return None
        return {name for name, _ in schema.domain_fields}
    if callable(getattr(schema, "from_domain", None)) or not _validated_as_declared(
        schema
    ):
        return None
    read: set[str] = set()
    for name, field in schema.model_fields.items():
        read |= sources(name, field)
    return read


def _validated_as_declared(schema: type[BaseModel]) -> bool:
    """Whether validating ``schema`` from an object reads its fields alone.

    Not where code of the schema's own is handed the object first: a model
    validator that runs before its fields (``before`` or ``wrap``), a
    root validator of pydantic 1's style (one ``pre=True`` is handed the
    object; any is treated alike), or a ``model_validate`` or
    ``__get_pydantic_core_schema__`` of its own.
    """
    decorators = schema.__pydantic_decorators__
    model_validate = getattr(schema.model_validate, "__func__", None)
    core_schema = getattr(schema.__get_pydantic_core_schema__, "__func__", None)
    return not (
        decorators.root_validators
        or any(
            each.info.mode in {"before", "wrap"}
            for each in decorators.model_validators.values()
        )
        or model_validate is not BaseModel.model_validate.__func__  # type: ignore[attr-defined]
        or core_schema is not BaseModel.__get_pydantic_core_schema__.__func__  # type: ignore[attr-defined]
    )


def documented(router: "ResourceRouter", schema: type[BaseModel]) -> type[BaseModel]:
    """``schema`` as OpenAPI shows it: policies noted, links added."""
    shown = router.policy.document(schema) if router.policy is not None else schema
    if not router.links:
        return shown
    return create_model(
        schema.__name__,
        __module__=MODELS,
        __base__=shown,
        links=(
            dict[str, str],
            Field(description="URLs: self, and parent for a nested resource."),
        ),
    )


def page_schema(router: "ResourceRouter") -> type[BaseModel]:
    """``<Name>Page``: the items, and how to ask for the next page."""
    item = router.schema
    if router.list_fields is not None:
        kept: dict[str, Any] = {
            name: (field.annotation, field)
            for name, field in router.schema.model_fields.items()
            if name in router.list_fields
        }
        item = create_model(
            f"{router.schema.__name__.removesuffix('Out')}Summary",
            __module__=MODELS,
            **kept,
        )
    fields: dict[str, Any] = {"items": (list[item], ...)}
    if router.pagination.offset:
        fields["next_offset"] = (
            int | None,
            Field(default=None, description="Pass back as offset."),
        )
    else:
        fields["next_cursor"] = (
            str | None,
            Field(default=None, description="Pass back as cursor."),
        )
    if router.pagination.count:
        fields["total"] = (
            int | None,
            Field(default=None, description="Every match."),
        )
    name = router.schema.__name__.removesuffix("Out")
    return create_model(f"{name}Page", __module__=MODELS, **fields)


def listed(schema: type[BaseModel], fields: Sequence[str] | None) -> set[str] | None:
    """The fields lists show, if they show only some.

    Raises:
        TypeError: The schema lacks one.
    """
    if fields is None:
        return None
    if unknown := sorted(set(fields) - set(schema.model_fields)):
        raise TypeError(f"{schema.__name__} has no field {', '.join(unknown)}.")
    return set(fields)
