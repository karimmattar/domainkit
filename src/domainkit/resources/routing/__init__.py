"""Resources: an aggregate over REST, read through routes and changed by commands.

A ``ResourceRouter`` is an ``APIRouter`` that lists and reads one kind of
aggregate, and runs commands on it through the application's services::

    products = ResourceRouter(
        "/products",
        model=Product,
        unit_of_work=get_unit_of_work,          # a dependency; tests override it
        repository=lambda uow: uow.products,
        filters=ProductFilters,                 # a FilterSet
        rule=ModelActions(Product),             # view, add, change, delete
    )
    products.command_route(
        CreateProduct, service=services.create_product, body=ProductIn
    )
    products.command_route(
        RenameProduct, service=services.rename_product, body=RenameIn, path="/rename"
    )
    products.command_route(
        DeleteProduct, service=services.delete_product, method="DELETE"
    )

That gives:

- ``GET /products``: a page, filtered, ordered, and searched by the
  ``FilterSet``, paged by ``Pagination`` (``?limit=&cursor=``).
- ``GET /products/{product_id}``: one, with an ``ETag``; ``If-None-Match``
  answers ``304``.
- ``POST /products``: ``CreateProduct`` built from the body, run by the
  service in its unit of work; ``201`` with ``Location`` and ``ETag``.
- ``POST /products/{product_id}/rename``: a command on one product; the id
  comes from the path. ``If-Match`` makes it conditional (``412`` if the
  product changed meanwhile); ``require_if_match=True`` makes it
  mandatory (``428`` without).
- ``DELETE /products/{product_id}``: ``204``.

``query_route`` answers a ``Query`` message through its handler:
``GET /products/by-owner?owner_id=...``, from the query string.

Task-based commands are the norm: each request is one use case. For
reference data, ``crud=True`` adds a generic ``POST``, ``PATCH`` (a
``PatchModel``; JSON or ``application/merge-patch+json``), and ``DELETE``
that set fields directly and record ``RecordCreated``, ``RecordChanged``,
and ``RecordDeleted``.

Every route needs the resource's ``rule``: a ``Rule`` for all of them, or
``ModelActions`` for the model permission of each route's action. A
resource without one declares no rule, so ``check`` lists its routes and
staging and production refuse to start (deny by default); add
``dependencies=[Public]`` for a resource anyone may call. ``scope``
narrows what a caller sees to criteria of its own (``VisibleTo``), and
what is out of scope is ``404``, in lists and items alike. ``policy``
(a ``FieldPolicy``) hides fields, or keeps them from being changed, by
permission. ``parent`` nests a resource: ``/orders/{order_id}/invoices``.
``tenant`` (a ``PathTenant``) serves each route whose path holds its
parameter as that tenant: ``tenant=PathTenant("company_id")`` serves
``/companies/{company_id}`` and its commands, and lists ``/companies``
as no tenant (ADR 0170).

The router is a facade over one module per kind of route (``listing``,
``reading``, ``commands``, ``batching``, ``queries``, ``crud``), each a
class that declares its route (``declaring.add_route``) and answers each
request from a typed ``RouteContext``; what they share is in ``reach``
(what a caller may reach) and ``presenting`` (how aggregates are shown).
A new kind of route is a module of that shape and a method here (ADR 0025).
"""

import dataclasses
import re
from collections.abc import (
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
    Sequence,
)
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, params
from fastapi.routing import APIRoute
from pydantic import BaseModel
from starlette.requests import HTTPConnection
from starlette.routing import BaseRoute

from domainkit.ddd.fields import InvalidQuery, base_type, fields_of
from domainkit.ddd.messages import Command
from domainkit.ddd.messages import Query as QueryMessage
from domainkit.ddd.query import resolve
from domainkit.ddd.uow import Retry, UnitOfWork
from domainkit.ddd.usecases import UseCase
from domainkit.http.access import Rule, check_object_permissions
from domainkit.http.filters import FilterSet
from domainkit.http.middleware import body_limit
from domainkit.http.pagination import Pagination
from domainkit.http.routing import plain_routes
from domainkit.tenancy import PathTenant, serve_no_tenant
from domainkit.utils.text import pluralize, snake_case

from ..access import VIEW, Actions, MemberActions
from ..batches import MAX_ITEMS
from ..policies import FieldPolicy
from ..renderers import FORMATS, JSON
from ..schemas import PatchModel, schema_for
from . import presenting, reach
from .authorizing import asking_authorization as asking_authorization
from .batching import BatchRoute
from .commands import CommandRoute
from .context import ALL_FIELDS as ALL_FIELDS
from .context import BODY_KINDS
from .context import DEFAULT as DEFAULT
from .context import MERGE_PATCH as MERGE_PATCH
from .context import PROVIDED as PROVIDED
from .context import RESERVED as RESERVED
from .context import Aggregate as Aggregate
from .context import BeforeRules as BeforeRules
from .context import Handler as Handler
from .context import Operation as Operation
from .context import RepositoryOf as RepositoryOf
from .context import Returns as Returns
from .context import RouteContext as RouteContext
from .context import Scope as Scope
from .context import Service as Service
from .context import UnitOfWorkFactory as UnitOfWorkFactory
from .crud import CrudRoutes
from .declaring import awaited, unit_of_work_dependency
from .listing import EXPORT_CHUNK as EXPORT_CHUNK
from .listing import ListRoute
from .queries import QueryRoute
from .reading import ReadRoute
from .values import to_domain as to_domain

if TYPE_CHECKING:
    from domainkit.http.uploads import FileType
    from domainkit.storage.base import Storage

    from .uploading import Decided, Receiving


class ResourceRouter(APIRouter):
    """The routes of one aggregate type (see the module)."""

    def __init__(  # noqa: C901, PLR0913, PLR0915
        self,
        prefix: str,
        *,
        model: type | Callable[[], type],
        unit_of_work: UnitOfWorkFactory | type[UnitOfWork],
        repository: RepositoryOf,
        schema: type[BaseModel] | None = None,
        present: Callable[[Any], BaseModel | Awaitable[BaseModel]] | None = None,
        present_many: presenting.ManyPresenter | None = None,
        rule: Rule | Actions | None = None,
        filters: type[FilterSet] | Callable[..., object] | None = None,
        pagination: Pagination | None = None,
        page_schema: type[BaseModel] | None = None,
        lookup: str | None = None,
        id_type: type | None = None,
        basename: str | None = None,
        plural: str | None = None,
        parent: "ResourceRouter | None" = None,
        parent_field: str | None = None,
        scope: Scope | None = None,
        policy: FieldPolicy | None = None,
        require_if_match: bool = False,
        last_modified: str | None = None,
        links: bool = False,
        crud: bool = False,
        create: type[BaseModel] | None = None,
        update: type[PatchModel] | None = None,
        writable: Sequence[str] | str | None = None,
        new_id: Callable[[], object] = uuid4,
        not_found: Callable[[Any], Exception] | None = None,
        list_fields: Sequence[str] | None = None,
        name_prefix: str = "",
        exports: Sequence[str] = (),
        max_export: int = 10_000,
        body_limits: Mapping[str, int] | None = None,
        tenant: PathTenant | None = None,
        after_rules: Sequence[params.Depends] = (),
        keep_responses: bool = True,
        open_unshown_sealed: bool = False,
        **options: Any,  # noqa: ANN401 - APIRouter's options (tags, dependencies).
    ) -> None:
        """Declare the resource and add its list and read routes.

        ``model`` is the aggregate class, or a function returning it (for a
        swappable model); then ``schema``, ``basename``, and ``id_type``
        must be given. ``unit_of_work`` is a FastAPI dependency (a class is
        called without arguments); ``repository`` picks the repository from
        a unit of work. ``present`` turns an aggregate into ``schema``
        (default: its ``from_domain``). ``present_many``, async, in its
        place, turns the aggregates of one answer (a page, a query's items,
        an export's chunk, or one aggregate) and the request into their
        schemas, in order: one call per answer, so it can load what another
        domain holds for all of them at once. ``filters`` is a ``FilterSet``, or
        a dependency returning a ``Query`` or criteria. ``page_schema``
        replaces the page's schema; ``lookup`` names the id in the path
        (``<basename>_id``). ``not_found(id)`` is the error for an id that
        names nothing (default: the repository's ``not_found``).
        ``list_fields`` keeps only those fields of the schema in lists.
        ``name_prefix`` starts every route's name, hence its operation id,
        so two resources of one model can live in one application.
        ``exports`` (``"csv"``, ``"ndjson"``) lets the listing answer in
        those media types, by ``Accept``: every match, up to ``max_export``
        of them, streamed.

        ``crud=True`` writes the fields ``writable`` names (or every plain
        one, with ``ALL_FIELDS``), or takes the ``create`` and ``update``
        schemas given; without either it is refused. ``body_limits`` gives
        each kind of route that takes a body (``create``, ``update``,
        ``command``, ``batch``) a body limit in bytes of its own
        (``domainkit.http.middleware.body_limit``); ``command_route`` and
        ``batch_route`` take ``body_limit=`` per route.

        ``tenant`` serves every route whose path holds its parameter as the
        tenant that parameter names, before the route's rules run: the
        resource's own id (``PathTenant("company_id")`` for a lookup of
        ``company_id``), a parent's, or one in its prefix. A route
        without it (the collection's, for the resource's own id) serves no
        tenant. Routes of your own on the resource are served alike. A
        nested resource takes its parent's ``tenant``, and names no other.
        A resource whose own id is the tenant has a prefix of no parameters,
        names the action of each command on its collection
        (``reach.named_action``), and, under ``MemberActions(outside=rule)``,
        a ``scope``: its collection serves no tenant, so no member's rule
        narrows the list. The ``PathTenant`` reads the id as its type.

        ``dependencies`` (FastAPI's, of the router) run before every route's
        own, so before its rules: for a caller the rules then refuse too.
        ``after_rules`` (since 2.11) are FastAPI dependencies that run on
        every route the resource declares once its rules have passed, before
        the route's own ``dependencies``: what writes as the resource is
        read (a request marked opened as its person reads it) runs for a
        caller the rules let through alone. They run on a twin that asks for
        an authorization too, whose rules ran: ``asking_authorization``
        tells it.

        ``keep_responses=False`` (since 2.11) marks every route it declares
        ``response_unkept``: ``IdempotencyMiddleware`` keeps a keyed write's
        key without its answer, for a resource whose answers show a sealed
        value opened.

        A list, and an export, leave the ``Encrypted`` fields of the
        aggregate its schema never reads sealed (since 3.2,
        ``Selection.leave_sealed``): a page of 50 sessions does not open
        each one's national ID when the schema shows neither (user report
        U21). It does so where what is read is known: the schema shows the
        aggregate field by field (``schema_for``'s, or a schema read from
        its attributes, without a ``from_domain`` or a model validator that
        runs before its fields), each field one of the aggregate's own, and
        neither ``present`` nor ``present_many`` is given; the repository's
        ``filter`` and ``paginate`` are the framework's. Anywhere else, every
        field is opened, as before. ``open_unshown_sealed=True`` opens them
        all regardless.

        Raises:
            TypeError: A declaration does not fit the model.
            ValueError: A body limit is out of bounds.
        """
        if not prefix.startswith("/") or prefix.endswith("/"):
            raise TypeError(
                f"A resource's prefix starts with / and does not end with one: "
                f"{prefix!r}."
            )
        if not isinstance(model, type) and (schema is None or basename is None):
            raise TypeError(
                "A resource whose model is resolved later needs a schema and a "
                "basename."
            )
        if unknown := sorted(set(body_limits or {}) - set(BODY_KINDS)):
            raise TypeError(
                f"body_limits= names kinds of route ({', '.join(BODY_KINDS)}), "
                f"not {', '.join(unknown)}."
            )
        for size in (body_limits or {}).values():
            body_limit(size)  # Checks the bound now, not at the first route.
        self.body_limits = dict(body_limits or {})
        """Body limits by kind of route; a kind left out has the global one."""
        self.after_rules = tuple(after_rules)
        """FastAPI dependencies of every route it declares, after the rules."""
        self.keep_responses = keep_responses
        """Whether a middleware may keep its routes' answers (``response_unkept``)."""
        if writable is not None and not crud:
            raise TypeError("writable= names what crud=True writes; crud is off.")
        if present is not None and present_many is not None:
            raise TypeError("Give present= or present_many=, not both.")
        self._model = model
        self.basename = basename or snake_case(model.__name__)
        self.plural = plural or pluralize(self.basename)
        self.lookup = lookup or f"{self.basename}_id"
        if self.lookup in RESERVED or not self.lookup.isidentifier():
            raise TypeError(f"{self.lookup!r} cannot name a resource's id.")
        self.id_type = id_type or _id_type(model)
        self.parent = parent
        self.parent_field = parent_field
        super().__init__(prefix=self._nested(prefix), **options)
        inherited = parent.tenant if parent is not None else None
        if (
            tenant is not None
            and inherited is not None
            and tenant.parameter != inherited.parameter
        ):
            raise TypeError(
                f"A resource nested under the tenant {{{inherited.parameter}}} "
                f"is served as it; PathTenant({tenant.parameter!r}) would leave "
                "its routes that name no other open to the parent's strangers."
            )
        self.tenant: PathTenant | None = self._tenant(tenant or inherited)
        """What serves this resource's routes as a tenant, if its path names one."""
        if (
            isinstance(rule, MemberActions)
            and rule.outside is not None
            and self.tenant is None
        ):
            raise TypeError(
                "MemberActions(outside=...) rules the routes that serve no "
                "tenant; this resource serves none, so it would rule them all. "
                'Give the resource tenant=PathTenant("...").'
            )
        if (
            isinstance(rule, MemberActions)
            and rule.outside is not None
            and not isinstance(rule.outside, Actions)
            and self.tenant is not None
            and self.tenant.parameter == self.lookup
            and scope is None
        ):
            raise TypeError(
                "The collection of a resource whose items are tenants serves "
                "none, so no member's rule narrows its list: give scope= the "
                "tenants the caller belongs to (a scope that returns None lists "
                "every one, on purpose)."
            )
        self.unit_of_work = unit_of_work_dependency(unit_of_work)
        self.repository = repository
        self.missing = not_found
        """The error for an id that names nothing; None: the repository's."""
        self.rule = rule
        self.scope = scope
        self.policy = policy
        self.require_if_match = require_if_match
        if last_modified is not None and isinstance(model, type):
            _check_last_modified(model, last_modified)
        self.last_modified = last_modified
        """The datetime field a read's ``Last-Modified`` comes from, if any:
        ``If-Modified-Since`` then answers ``304`` for an unchanged one."""
        self.links = links
        self.pagination = pagination or Pagination()
        self.filters = filters
        self.filters_dependency = awaited(filters)
        """``filters`` as FastAPI awaits it: a ``FilterSet`` built on the loop."""
        given = schema or schema_for(model)  # type: ignore[arg-type]
        if policy is not None:
            policy.check(given.model_fields, given.__name__)
            _check_filters(filters, policy)
        if isinstance(model, type):
            _check_encrypted_filters(filters, model, given.model_fields)
        self.source_schema = given
        self.schema = presenting.documented(self, given)
        self.present = present or presenting.presenter(given)
        self.present_many = present_many
        """Shows the aggregates of one answer at once, in ``present``'s place."""
        self.shown_by_fields = (
            None
            if open_unshown_sealed or present is not None or present_many is not None
            else self.present
        )
        """``present`` while it is the schema's own, read field by field
        (``presenting.left_sealed``); None where every field is opened."""
        self.unshown_sealed: dict[type, frozenset[str]] = {}
        """The encrypted fields lists leave sealed, by model, once known."""
        self.list_fields = presenting.listed(self.schema, list_fields)
        """The fields lists show; None: all of them."""
        if unknown := sorted(set(exports) - set(FORMATS)):
            raise TypeError(
                f"Resources export {', '.join(sorted(FORMATS))}, not "
                f"{', '.join(unknown)}."
            )
        self.media_types = (JSON, *(FORMATS[name] for name in exports))
        """What the listing answers in, by ``Accept``; JSON first."""
        self.max_export = max_export
        self.page_schema = page_schema or presenting.page_schema(self)
        self.name_prefix = name_prefix
        self.read_name = f"{name_prefix}read_{self.basename}"
        self.operations: list[Operation] = []
        """Every route, in the order declared."""
        ListRoute(self).declare()
        ReadRoute(self).declare()
        if crud:
            CrudRoutes(self, create, update, new_id, writable).declare()

    def body_limit_of(self, kind: str, own: int | None = None) -> int | None:
        """The body limit of a route of ``kind``: its ``own``, else the kind's."""
        return own if own is not None else self.body_limits.get(kind)

    def _nested(self, prefix: str) -> str:
        """The router's prefix: under the parent's item, for a nested resource.

        Raises:
            TypeError: The parent and its field are not given together, or
                the parent names its id as this resource does.
        """
        parent = self.parent
        if (parent is None) != (self.parent_field is None):
            raise TypeError("A nested resource needs both parent and parent_field.")
        if parent is None:
            return prefix
        if parent.lookup == self.lookup:
            raise TypeError(f"The parent and the resource both use {self.lookup!r}.")
        return f"{parent.prefix}/{{{parent.lookup}}}{prefix}"

    def _tenant(self, tenant: PathTenant | None) -> PathTenant | None:
        """``tenant``, reading its parameter as the id it names is typed.

        Raises:
            TypeError: No route's path would hold its parameter.
        """
        if tenant is None:
            return None
        name = tenant.parameter
        typed: dict[str, type] = {}
        owner: ResourceRouter | None = self
        while owner is not None:
            typed.setdefault(owner.lookup, owner.id_type)
            owner = owner.parent
        if name != self.lookup and not holds(self.prefix, name):
            raise TypeError(
                f"No route of this resource has {{{name}}} in its path, so "
                f"PathTenant({name!r}) would serve none; name its id "
                f"({self.lookup!r}), a parent's, or a parameter of its prefix."
            )
        if name == self.lookup and "{" in self.prefix:
            raise TypeError(
                f"{self.prefix} names a parameter, yet PathTenant({name!r}) would "
                "serve its collection as no tenant: take the tenant from that "
                "parameter, or keep a resource whose items are tenants at the top."
            )
        kind = typed.get(name, tenant.id_type)
        strict = tenant.strict or name == self.lookup
        if tenant.id_type is kind and tenant.strict is strict:
            return tenant
        return PathTenant(name, id_type=kind, strict=strict)

    def serves_tenant(self, path: str) -> bool:
        """Whether the route at ``path`` (after the prefix) is served as a tenant."""
        tenant: PathTenant | None = getattr(self, "tenant", None)
        return tenant is not None and holds(f"{self.prefix}{path}", tenant.parameter)

    def tenancy(self, path: str) -> list[params.Depends]:
        """What serves the route at ``path`` (after the prefix): its tenant, or none.

        On a resource with a ``tenant``, a route whose path holds its
        parameter is served as that tenant (``PathTenant``), and every other
        route as no tenant (``serve_no_tenant``), whatever a middleware
        chose: the collection of a resource whose items are tenants belongs
        to none of them (ADR 0170). Either comes first, before the route's
        rules. Without a ``tenant``, nothing.
        """
        tenant: PathTenant | None = getattr(self, "tenant", None)
        if tenant is None:
            return []
        return [Depends(tenant if self.serves_tenant(path) else serve_no_tenant)]

    def add_api_route(
        self,
        path: str,
        endpoint: Callable[..., Any],
        **options: Any,  # noqa: ANN401 - APIRouter's options.
    ) -> None:
        """Add a route, served as its tenant or as none (``tenancy``).

        Routes of your own on the resource are too.
        """
        if served := self.tenancy(path):
            options["dependencies"] = [*served, *(options.get("dependencies") or ())]
        super().add_api_route(path, endpoint, **options)

    def add_api_websocket_route(
        self,
        path: str,
        endpoint: Callable[..., Any],
        name: str | None = None,
        *,
        dependencies: Sequence[params.Depends] | None = None,
    ) -> None:
        """Add a WebSocket route, served as its tenant or as none (``tenancy``)."""
        if served := self.tenancy(path):
            dependencies = [*served, *(dependencies or ())]
        super().add_api_websocket_route(path, endpoint, name, dependencies=dependencies)

    def include_router(
        self,
        router: APIRouter,
        *,
        prefix: str = "",
        dependencies: Sequence[params.Depends] | None = None,
        **options: Any,  # noqa: ANN401 - APIRouter's options.
    ) -> None:
        """Include ``router``; on a resource with a ``tenant``, under its parameter.

        Its routes are then served as the tenant the prefix names, before
        their own dependencies. A route of ``router``, or of a router it
        includes, that takes no dependency (a Starlette route or WebSocket
        route, a mount, a host, frontend routes) would not be: FastAPI
        serves it without the include's. ``check`` finds one added later
        (``tenancy.E003``).

        Raises:
            TypeError: The resource has a ``tenant`` whose parameter the
                prefix does not hold: the included routes would be served as
                no tenant, or name one unchecked; or ``router`` holds a route
                that takes no dependency.
        """
        tenant: PathTenant | None = getattr(self, "tenant", None)
        if tenant is not None:
            if not holds(f"{self.prefix}{prefix}", tenant.parameter):
                raise TypeError(
                    f"Include routers into {self.prefix} under its tenant, "
                    f"prefix='/{{{tenant.parameter}}}/...', or declare their "
                    "routes on the resource: each route of it is served as the "
                    "tenant its path names, or as none."
                )
            for route in plain_routes(router):
                raise TypeError(
                    f"The router included into {self.prefix} holds "
                    f"{type(route).__name__} {getattr(route, 'path', '')!r}, "
                    "which takes no dependency, so would not be served as the "
                    "tenant its path names. Declare it with @router.get, .post, "
                    ".websocket, ..., or serve it outside the resource."
                )
            dependencies = [Depends(tenant), *(dependencies or ())]
        super().include_router(
            router, prefix=prefix, dependencies=dependencies, **options
        )

    def add_route(self, *args: Any, **options: Any) -> None:  # noqa: ANN401 - Starlette's.
        """Add a Starlette route: refused on a resource with a ``tenant``.

        Raises:
            TypeError: It would take no dependency, so no tenant.
        """
        self._refuse_plain("a Starlette route")
        super().add_route(*args, **options)

    def add_websocket_route(self, *args: Any, **options: Any) -> None:  # noqa: ANN401 - Starlette's.
        """Add a Starlette WebSocket route: refused on a resource with a ``tenant``.

        Raises:
            TypeError: It would take no dependency, so no tenant.
        """
        self._refuse_plain("a Starlette WebSocket route")
        super().add_websocket_route(*args, **options)

    def mount(self, *args: Any, **options: Any) -> None:  # noqa: ANN401 - Starlette's.
        """Mount an application: refused on a resource with a ``tenant``.

        Raises:
            TypeError: It would take no dependency, so no tenant.
        """
        self._refuse_plain("a mounted application")
        super().mount(*args, **options)

    def host(self, *args: Any, **options: Any) -> None:  # noqa: ANN401 - Starlette's.
        """Route by host: refused on a resource with a ``tenant``.

        Raises:
            TypeError: It would take no dependency, so no tenant.
        """
        self._refuse_plain("a host's application")
        super().host(*args, **options)

    def _refuse_plain(self, what: str) -> None:
        """Refuse ``what``, which takes no dependency, on a resource with a tenant.

        Raises:
            TypeError: The resource has a ``tenant``.
        """
        if getattr(self, "tenant", None) is not None:
            raise TypeError(
                f"{self.prefix} serves each route as its tenant or as none; "
                f"{what} takes no dependency to do so. Declare it with "
                "@resource.get, .post, .websocket, ..., or include a router."
            )

    @property
    def model(self) -> type:
        """The aggregate class (resolved now, if it is resolved per request)."""
        model = self._model
        return model if isinstance(model, type) else model()

    # Declaring routes -----------------------------------------------------------

    def command_route(  # noqa: PLR0913
        self,
        command: type[Command],
        *,
        service: Service,
        body: type[BaseModel] | None = None,
        returns: Returns = DEFAULT,
        method: Literal["POST", "PUT", "PATCH", "DELETE"] = "POST",
        path: str = "",
        action: str | None = None,
        rule: Rule | None = None,
        status_code: int | None = None,
        name: str | None = None,
        summary: str | None = None,
        provide: Mapping[str, Callable[..., object]] | None = None,
        body_limit: int | None = None,
        retry: Retry | None = None,
        dependencies: Sequence[params.Depends] = (),
        before_rules: Sequence[params.Depends] = (),
        require_if_match: bool | None = None,
    ) -> None:
        """Add a route that runs ``command`` through ``service(command, uow)``.

        A command with the resource's ``lookup`` field (``product_id``)
        changes one aggregate: its route is ``/{product_id}{path}``, and
        the id comes from the path. Others act on the collection (``path``
        after the prefix). The body's fields, the path's ids (and the
        parent's, by ``parent_field``) build the command; a ``PatchModel``
        body gives only the fields the request set, and a dataclass the
        command declares comes as the body validated it
        (``values.instances``). ``provide`` maps other
        fields to FastAPI dependencies that give them, such as the caller's
        id for an ``owner_id``: the path wins over them, and they over the
        body.

        ``returns`` is the answer's schema: by default the resource's, for
        the aggregate the service returns (``201`` with ``Location`` for a
        ``POST`` on the collection, ``ETag`` always); None answers ``204``,
        as a ``DELETE`` does by default. ``action`` names the permission
        ``ModelActions`` asks for (default: ``add`` to create, ``delete``,
        or ``change``); ``rule`` adds a rule of the route's own.
        ``body_limit`` holds its bodies to that many bytes (default: the
        resource's for commands, else ``MAX_REQUEST_BODY_SIZE``).
        ``dependencies`` are FastAPI dependencies of the route's own, such
        as a limit, ``Depends(Throttle("50/day"))``: run after its rules
        (a request they refuse is not counted), before the aggregate is
        reached and the body and ``If-Match`` are checked.
        ``before_rules`` (New in 2.8) are FastAPI dependencies that run
        before its rules: a limit there counts a request before a rule reads
        its body (``DeviceSigned`` does), the requests the rules refuse
        included.

        A route whose rules ask for an authorization of the act gets a twin,
        ``POST <path>/authorization`` (``/authorization/<method>`` where
        routes of one path ask by several methods). The twin asks the
        route's rules and builds the command with ``provide``, but runs none
        of ``dependencies``: a limit there counts acts, not asks. So a check
        of who may act goes in ``rule``, never in ``dependencies``. The twin
        runs ``before_rules``, as it runs the rules they come before; one
        that counts acts alone skips a twin's request
        (``asking_authorization``).

        ``require_if_match`` (since 2.11) says whether this route, on one
        aggregate, needs ``If-Match`` (``428 precondition_required``
        without), whatever the resource says: ``True`` for one command
        that must name the version it read, among routes that need not;
        ``False`` for one that needs none on a resource that requires it.
        None: as the resource says (``ResourceRouter(require_if_match=)``).

        ``retry`` runs the service again, whole, when its transaction loses
        a race (``UnitOfWork.run``): the check that the caller may reach the
        aggregate and ``If-Match`` are made again with it, in its new
        transaction. Declare it for services that change nothing outside
        their unit of work, on a unit of work whose isolation can fail
        (``Isolation.SERIALIZABLE``) or whose locks can deadlock.

        Raises:
            TypeError: The body has fields the command lacks, or the
                command needs fields nothing gives; or ``require_if_match``
                is given to a command on the collection.
        """
        CommandRoute(
            self,
            command,
            service=service,
            body=body,
            returns=returns,
            method=method,
            path=path,
            action=action,
            rule=rule,
            status_code=status_code,
            name=name,
            summary=summary,
            provide=provide,
            body_limit=body_limit,
            retry=retry,
            dependencies=dependencies,
            before_rules=before_rules,
            require_if_match=require_if_match,
        ).declare()

    def use_case(
        self,
        use_case: UseCase[Any],
        *,
        body: type[BaseModel] | None = None,
        provide: Mapping[str, Callable[..., object]] | None = None,
        **options: Any,  # noqa: ANN401 - command_route's other options.
    ) -> None:
        """Add the route of a ``@use_case``: ``command_route`` for its command.

        ``body`` defaults to a schema of the command's fields, with their
        ``Annotated`` limits, but those the path or ``provide`` gives (the
        resource's ``lookup``, as ``product_id``, and ``parent_field``); a
        command they give whole takes no body. Its route is named after the
        use case, and one declared ``-> None`` answers ``204``. Other
        options are ``command_route``'s.
        """
        if body is None:
            given = {self.lookup, *(provide or {})}
            if self.parent_field is not None:
                given.add(self.parent_field)
            sent = [name for name in use_case.fields if name not in given]
            if sent:
                body = schema_for(use_case.command, write=True, include=sent)
        options.setdefault("name", use_case.name)
        if use_case.returns_nothing:
            options.setdefault("returns", None)
        self.command_route(
            use_case.command,
            service=use_case.run,
            body=body,
            provide=provide,
            **options,
        )

    def batch_route(  # noqa: PLR0913
        self,
        command: type[Command],
        *,
        service: Service,
        body: type[BaseModel] | None = None,
        path: str = "/batch",
        action: str | None = None,
        rule: Rule | None = None,
        returns: Returns = DEFAULT,
        max_items: int = MAX_ITEMS,
        name: str | None = None,
        summary: str | None = None,
        provide: Mapping[str, Callable[..., object]] | None = None,
        body_limit: int | None = None,
        retry: Retry | None = None,
    ) -> None:
        """Add ``POST <path>``: ``command`` for each of many items, ``207``.

        Each item is ``body``'s fields, and, for a command with the
        resource's ``lookup`` field, the id of the aggregate it acts on
        (and an ``if_match`` of its own). The request holds 1 to
        ``max_items`` items and ``atomic`` (default false); see
        ``domainkit.resources.batches`` for what each answers. ``action``
        defaults to ``change`` for commands on one aggregate and ``add``
        for the others; pass ``action="delete"`` for deletions, which
        answer ``204`` per item unless ``returns`` says otherwise.
        ``body_limit`` holds its bodies to that many bytes (default: the
        resource's for batches, else ``MAX_REQUEST_BODY_SIZE``).

        ``retry`` runs work that lost a race again, as a command route's
        does (``UnitOfWork.run``): without ``atomic``, the item that lost,
        its reach check and ``If-Match`` made again; with ``atomic``, the
        whole batch, in a new transaction, since the race ended the one it
        ran in. Once the runs are spent, the item answers as without
        ``retry`` (``503 database_busy``). Declare it as for a command
        route: for services that change nothing outside their unit of
        work, on one whose isolation can fail or whose locks can deadlock.

        On a resource whose items are tenants (``tenant`` names its id), a
        batch of commands on single items is refused: each item names a
        tenant of its own, which the batch is not served as, so no member's
        rule could hold for it. Declare a command route on one item, which
        is served as it.

        Raises:
            TypeError: The path, the bound, or the body does not fit the
                command, or its items name tenants.
        """
        tenant = self.tenant
        if (
            tenant is not None
            and tenant.parameter == self.lookup
            and self.lookup in {field.name for field in dataclasses.fields(command)}
        ):
            raise TypeError(
                f"A batch of {command.__name__} names a tenant per item "
                f"({self.lookup}), which it is not served as: no member's rule "
                f"holds for it. Declare command_route({command.__name__}, ...), "
                "served as the tenant its path names."
            )
        BatchRoute(
            self,
            command,
            service=service,
            body=body,
            path=path,
            action=action,
            rule=rule,
            returns=returns,
            max_items=max_items,
            name=name,
            summary=summary,
            provide=provide,
            body_limit=body_limit,
            retry=retry,
        ).declare()

    def query_route(
        self,
        query: type[QueryMessage],
        *,
        handler: Handler,
        path: str,
        action: str = VIEW,
        rule: Rule | None = None,
        name: str | None = None,
        summary: str | None = None,
    ) -> None:
        """Add a ``GET`` route that answers ``query`` with ``handler(query, uow)``.

        The query's fields come from the query string, as
        ``schema_for(query, write=True)`` describes them (bounded; unknown
        parameters are refused), and the resource's ids from the path: a
        query with the ``lookup`` field asks about one aggregate, at
        ``/{product_id}{path}``. The handler returns an aggregate, answered
        as a read is, with its ``ETag``; or, as its return annotation
        says, a sequence of them, answered as ``{"items": [...]}``. Either
        way, what the caller may not reach (``scope``, ``parent``) or see
        (``policy``) is left out. ``action`` names the permission
        ``ModelActions`` asks for (``view``); ``rule`` adds one.

        Raises:
            TypeError: The path is empty, or does not start with ``/``; the
                handler does not annotate what it returns.
        """
        QueryRoute(
            self,
            query,
            handler=handler,
            path=path,
            action=action,
            rule=rule,
            name=name,
            summary=summary,
        ).declare()

    def upload_route(  # noqa: PLR0913
        self,
        command: type[Command],
        *,
        service: "Service | Receiving",
        field: str,
        types: "Iterable[FileType] | Decided[Iterable[FileType]]",
        max_size: "int | Decided[int]",
        storage: "Storage | str | Decided[Storage | str]" = "default",
        directory: "str | Decided[str]" = "",
        digest: str | None = None,
        returns: Returns = DEFAULT,
        method: Literal["POST", "PUT", "PATCH"] = "POST",
        path: str = "",
        action: str | None = None,
        rule: Rule | None = None,
        status_code: int | None = None,
        name: str | None = None,
        summary: str | None = None,
        provide: Mapping[str, Callable[..., object]] | None = None,
        body_limit: "int | Decided[int] | BeforeRules | None" = None,
        retry: Retry | None = None,
        dependencies: Sequence[params.Depends] = (),
        before_rules: Sequence[params.Depends] = (),
    ) -> None:
        """Add a route that stores the file sent and runs ``command`` with it.

        The body is the file, its name in ``X-Filename`` (percent-encoded
        UTF-8), or a ``multipart/form-data`` form whose part ``field``
        holds it. It is received as ``save_upload`` receives a file: one of
        ``types`` by its content, checked by its type's ``inspect``, at most
        ``max_size`` bytes. It is stored in ``storage`` (an alias or a
        ``Storage``), under ``directory``, and the command's ``field`` gets
        the ``StoredUpload``; ``digest`` names a field that gets its
        SHA-256, in hex. A request that fails before the service returns
        deletes the file (New in 2.5). A service that names a ``received``
        parameter (New in 2.8) is given the file as received, a
        ``ReceivedUpload`` whose temporary file is open at its start, to
        read what it holds without reading the storage again; the route
        closes it once the service is done.

        ``types``, ``max_size``, ``storage`` and ``directory`` may each be
        decided per request (New in 2.7), and ``body_limit`` too (New in
        2.8): a callable given the request and the aggregate the route
        reached (None on the collection), sync or async, run once the reach
        is checked and before the body is read. A ``max_size`` so decided
        needs ``body_limit``, the most a request may send. A body limit so
        decided holds the body from then on, and the file to it; what reads
        the body before (a rule such as ``DeviceSigned``, ``before_rules``,
        ``IdempotencyMiddleware``) is held as on a command route without
        ``body_limit``. A route whose rule reads the body decides it before
        the rules instead (New in 2.10): ``BeforeRules(decide)``, given the
        request alone, runs first among ``before_rules``, and holds every
        read of the body after it, the rule's included.

        The rest is ``command_route``'s: the path's ids, ``provide``, the
        aggregate within the caller's reach, ``If-Match``, ``returns``,
        ``retry``, ``dependencies`` (New in 2.7), ``before_rules`` (New in
        2.8), and a twin that asks for an authorization of the act when a
        rule asks for one; the twin takes the same body, stores nothing,
        gives ``field`` an upload whose name is empty, runs none of
        ``dependencies``, and runs ``before_rules``. The act does not check
        again a file of the content its twin checked for the same caller.
        ``body_limit`` defaults to ``max_size`` and 64 KiB for a form.

        Raises:
            TypeError: The command lacks ``field`` or ``digest``, ``provide``
                gives one of them, or the command needs fields nothing
                gives; or ``max_size`` is decided per request without a
                ``body_limit``.
            ValueError: No type is taken, ``max_size`` is not positive, or
                the body limit is out of bounds.
        """
        from .uploading import UploadRoute  # Loaded by the routes that take files.

        UploadRoute(
            self,
            command,
            service=service,
            field=field,
            types=types,
            max_size=max_size,
            storage=storage,
            directory=directory,
            digest=digest,
            returns=returns,
            method=method,
            path=path,
            action=action,
            rule=rule,
            status_code=status_code,
            name=name,
            summary=summary,
            provide=provide,
            body_limit=body_limit,
            retry=retry,
            dependencies=dependencies,
            before_rules=before_rules,
        ).declare()

    def before_items(self, route: BaseRoute) -> None:
        """Put ``route`` before the routes of one item, so its path matches first.

        ``/products/by-owner`` would otherwise be read as the id of
        ``/products/{product_id}``.
        """
        item = f"{self.prefix}/{{{self.lookup}}}"
        first = next(
            index
            for index, each in enumerate(self.routes)
            if isinstance(each, APIRoute) and each.path.startswith(item)
        )
        self.routes.insert(first, route)

    # Reaching aggregates ----------------------------------------------------------

    async def fetch(
        self, request: HTTPConnection, uow: UnitOfWork, id_: object, action: str = VIEW
    ) -> Aggregate:
        """The aggregate ``id_``, as a route of ``action`` would reach it.

        For routes of your own on the resource: what is out of the caller's
        scope is not found, and rules that look at objects are asked.

        Raises:
            TypeError: The resource is nested; its routes take the parent too.
            NotFound: There is none, or it is out of the caller's reach.
            PermissionDenied: A rule refuses the caller this aggregate.
        """
        if self.parent is not None:
            raise TypeError(
                "fetch() reaches aggregates of resources that are not nested."
            )
        async with uow:
            aggregate = await reach.load(self, uow, request, {self.lookup: id_})
        rules = reach.rules_of(self, action)
        if reach.asks_objects(rules):
            await check_object_permissions(request, aggregate, *rules)
        return aggregate


def holds(path: str, parameter: str) -> bool:
    """Whether ``path`` has the parameter ``parameter``: ``{name}``, ``{name:type}``."""
    return re.search(rf"\{{{re.escape(parameter)}(:[^}}]*)?\}}", path) is not None


def _id_type(model: type | Callable[[], type]) -> type:
    """The type of the model's ids in paths: ``UUID`` unless the hint says."""
    if not isinstance(model, type):
        return UUID
    kind = fields_of(model)["id"].kind
    return kind if kind in {UUID, int, str} else UUID


def _filtered(filters: object) -> set[str]:
    """The fields a ``FilterSet`` filters, orders, or searches; none otherwise."""
    if not (isinstance(filters, type) and issubclass(filters, FilterSet)):
        return set()
    used = {
        *(each.field or name for name, (each, _, _) in filters.filters.items()),
        *filters.ordering_fields,
        *(item.removeprefix("-") for item in filters.default_ordering),
        *filters.search_fields,
        *filters.search_through,
    }
    return {name for name in used if name}


def _name_of(filters: object) -> str:
    """The ``FilterSet``'s class name, as errors name it."""
    return str(getattr(filters, "__name__", filters))


def _check_encrypted_filters(
    filters: object, model: type, shown: Collection[str]
) -> None:
    """Refuse filters on encrypted fields the read schema does not name.

    A filter of a field with a blind index answers whether a guessed value
    is stored: an equality oracle on what the schema keeps hidden. As a
    derived schema shows an ``Encrypted`` field only where ``include``
    names it, a ``FilterSet`` may filter one only where the resource shows
    it (DSGN-19); one inside a child entity, never.

    Raises:
        TypeError: The ``FilterSet`` filters an encrypted field not shown.
    """
    hidden = sorted(
        name
        for name in _filtered(filters)
        if _encrypted(model, name) and name not in shown
    )
    if hidden:
        raise TypeError(
            f"{_name_of(filters)} filters encrypted fields the resource does not "
            f"show: {', '.join(hidden)}. A filter of one tells whether a "
            "guessed value is stored; name the field in the schema "
            '(schema_for(..., include=[..., "field"])) to expose it on purpose.'
        )


def _encrypted(model: type, name: str) -> bool:
    """Whether ``name`` (dotted through child entities) is a field stored encrypted."""
    try:
        path = resolve(model, name)
    except InvalidQuery:
        return False  # A field of the FilterSet's own model, not this one's.
    return path[-1].encrypted


def _check_filters(filters: object, policy: FieldPolicy) -> None:
    """Refuse filters on fields the policy hides: values leak through them.

    Filtering, ordering (and the cursors it makes), and searching on a
    field tell its values to a caller who may not see it.

    Raises:
        TypeError: The ``FilterSet`` filters, orders, or searches a hidden field.
    """
    if hidden := sorted(
        {name.partition(".")[0] for name in _filtered(filters)} & set(policy.visible)
    ):
        raise TypeError(
            f"{_name_of(filters)} filters, orders, or searches fields some callers "
            f"may not see: {', '.join(hidden)}."
        )


def _check_last_modified(model: type, name: str) -> None:
    """Refuse a ``last_modified`` that names no datetime field of ``model``.

    Raises:
        TypeError: It does not.
    """
    info = fields_of(model).get(name)
    kind = base_type(info.kind) if info is not None else None
    if kind is None or not issubclass(kind, datetime):
        raise TypeError(
            f"last_modified names a datetime field of {model.__name__}, not {name!r}."
        )
