"""Shared SQLAlchemy metadata and imperative mapping.

Domains declare ``Table`` objects on ``metadata`` in their infrastructure layer
and map aggregates with ``map_imperatively`` from ``DomainConfig.ready()``.
The domain model itself never imports SQLAlchemy.

A table may name its domain label in ``info={"domain": ...}``; migrations then
ignore it while that domain is not installed (``domainkit.contrib`` apps do).

Child entities live in their own tables, with a foreign key to the
aggregate's, and are mapped as relationships of the aggregate::

    map_imperatively(OrderLine, order_lines)
    map_imperatively(Order, orders, properties={"lines": children(OrderLine)})

``children`` and ``child`` load them with the aggregate and save and delete
them with it. Other aggregates are referenced by id, not by relationship.

Any other relationship that leaves ``lazy`` at SQLAlchemy's default
(``"select"``, a load on first access) raises on access instead
(``lazy="raise"``), and so does the reverse side its ``backref`` makes:
a lazy load needs I/O, which an attribute access in async code cannot do,
so it would fail elsewhere with ``MissingGreenlet``. Load it in the query
(``selectinload``), or ask for lazy loading on purpose with ``lazy=True``,
for ``AsyncAttrs.awaitable_attrs`` or ``run_sync``.

Money columns (``MoneyColumns``, or a field hinted ``Money`` in ``table_for``)
are mapped to one ``Money`` attribute per pair. Encrypted columns
(``EncryptedColumns``, or a field marked ``Encrypted``) are sealed as rows
are written and opened as they load, and their blind indexes mapped to
private attributes (``domainkit.db.encrypted``).

An aggregate's table needs a ``version`` column: it is what makes a stale
copy fail with ``ConcurrentUpdate`` instead of overwriting a concurrent
change. ``map_imperatively`` refuses an aggregate table without one, unless
the mapping says ``versioned=False`` (an aggregate written by one writer
only, or read-only).
"""

from typing import Any, Final, cast

from sqlalchemy import Column, MetaData, Table, event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import (
    InstanceState,
    Mapper,
    RelationshipProperty,
    registry,
    relationship,
)

from domainkit.db.encrypted import index_properties, watch
from domainkit.db.money import guard_money, money_properties
from domainkit.ddd import AggregateRoot
from domainkit.ddd.fields import fields_of
from domainkit.exceptions import ImproperlyConfigured
from domainkit.money import Money

VERSION: Final = "version"
"""The column that holds an aggregate's version (``AggregateRoot.version``)."""

DEFAULT_LAZY: Final = "select"
"""SQLAlchemy's default ``lazy``, which ``map_imperatively`` makes raise."""

NAMING_CONVENTION: Final = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
"""Deterministic constraint names, so migrations can alter and drop them."""

metadata: Final = MetaData(naming_convention=NAMING_CONVENTION)
"""Every table of every domain; the target of ``makemigrations``."""

mapper_registry: Final = registry(metadata=metadata)


def map_imperatively(
    class_: type,
    table: Table,
    *,
    versioned: bool = True,
    **options: Any,  # noqa: ANN401 - SQLAlchemy mapper options.
) -> None:
    """Map ``class_`` to ``table`` once; later calls are ignored.

    An aggregate gets optimistic locking from its table's ``version``
    column: every UPDATE and DELETE checks and bumps the version, so saving
    a stale copy raises ``ConcurrentUpdate``. Relationships in
    ``properties`` that leave ``lazy`` at its default raise on an unloaded
    access, their backrefs too (see the module's docstring). Each pair of
    money columns is mapped to its ``Money`` attribute, unless
    ``properties`` maps that name; each encrypted column is sealed and
    opened, and its blind index mapped to ``_<column>``.

    Args:
        class_: The class to map.
        table: Its table.
        versioned: False maps an aggregate without optimistic locking, on
            purpose: concurrent changes to one row then overwrite each
            other. Classes other than aggregates ignore it.
        **options: SQLAlchemy mapper options; ``version_id_col`` names
            another version column.

    Raises:
        ImproperlyConfigured: ``class_`` is an aggregate, ``versioned`` is
            true, and ``table`` has no ``version`` column.
    """
    if sa_inspect(class_, raiseerr=False) is not None:
        return
    unversioned: frozenset[str] = frozenset()
    if issubclass(class_, AggregateRoot) and versioned:
        _version_aggregate(class_, table, options)
        unversioned = _unversioned(class_, options)
    given = dict(options.get("properties") or {})
    if money := money_properties(table, given):
        options["properties"] = {**given, **money}
    if indexes := index_properties(table, given):
        options["properties"] = {**dict(options.get("properties") or {}), **indexes}
    for prop in dict(options.get("properties") or {}).values():
        if isinstance(prop, RelationshipProperty):
            _raise_on_lazy_loads(prop)
    computed = [column.key for column in table.c if column.computed is not None]
    if computed:
        # Read what the database works out back as it writes (RETURNING),
        # so an aggregate never lazy-loads it after a commit.
        options.setdefault("eager_defaults", True)
    mapper_registry.map_imperatively(class_, table, **options)
    if unversioned:
        _version_by_hand(class_, unversioned)
    if money:
        guard_money(class_, table, money)
    if computed:
        _leave_to_the_database(class_, computed)
    watch(class_, table)


def _leave_to_the_database(class_: type, names: list[str]) -> None:
    """Write rows of ``class_`` without ``names``: the database computes them.

    The aggregate holds a value for each (its default, or what was read),
    which a database refuses to be given for a generated column; it is
    dropped before each INSERT and UPDATE, and read back after.
    """

    def drop(mapper: Any, connection: Any, target: object) -> None:  # noqa: ANN401
        state: InstanceState[Any] = sa_inspect(target, raiseerr=True)
        for name in names:
            state.dict.pop(name, None)
            state.committed_state.pop(name, None)

    event.listen(class_, "before_insert", drop)
    event.listen(class_, "before_update", drop)


def _version_aggregate(class_: type, table: Table, options: dict[str, Any]) -> None:
    """Point the aggregate's mapping at its version column, or refuse it.

    A subclass mapped with ``inherits`` shares its base's version, and a
    mapping that passes ``version_id_col`` has chosen; neither needs a
    ``version`` column.
    """
    if options.get("inherits") is not None or "version_id_col" in options:
        return
    if VERSION not in table.c:
        raise ImproperlyConfigured(
            f"{class_.__module__}.{class_.__qualname__} is an aggregate, but its "
            f"table {table.name!r} has no {VERSION!r} column, so concurrent "
            "changes to one row would overwrite each other without an error. "
            f'Add Column("{VERSION}", Integer, nullable=False) to the table '
            '(server_default="0" in the migration for existing rows), or pass '
            "versioned=False to map_imperatively to map it without optimistic "
            "locking on purpose."
        )
    options["version_id_col"] = table.c[VERSION]


def _unversioned(class_: type, options: dict[str, Any]) -> frozenset[str]:
    """The aggregate's ``Unversioned`` fields; with any, its version is bumped by hand.

    Raises:
        ImproperlyConfigured: One is money or encrypted (more than one
            column), or the mapping names its own version generator or
            inherits its base's version.
    """
    names = unversioned_names(class_)
    if not names:
        return names
    where = f"{class_.__module__}.{class_.__qualname__}"
    for name in sorted(names):
        info = fields_of(class_)[name]
        if info.kind is Money or info.encrypted:
            raise ImproperlyConfigured(
                f"{where}.{name} is Unversioned, but it is stored in more than "
                "one column: only a field of one column can be."
            )
    if options.get("inherits") is not None or "version_id_generator" in options:
        raise ImproperlyConfigured(
            f"{where} has Unversioned fields, so domainkit counts its version: "
            "map it without inherits= and version_id_generator=."
        )
    options["version_id_generator"] = False
    return names


def _version_by_hand(class_: type, unversioned: frozenset[str]) -> None:
    """Start the version at 1, and bump it before an UPDATE of a versioned column.

    SQLAlchemy still checks the version in each UPDATE's ``WHERE``; it no
    longer bumps it (``version_id_generator=False``), so an UPDATE of
    ``Unversioned`` columns alone leaves it. Registered before the
    encrypted columns are sealed, which sets them on every UPDATE.

    Raises:
        ImproperlyConfigured: An ``Unversioned`` field is not a mapped column.
    """
    mapper: Mapper[Any] = sa_inspect(class_, raiseerr=True)
    columns = set(mapper.column_attrs.keys())
    if missing := sorted(unversioned - columns):
        raise ImproperlyConfigured(
            f"{class_.__module__}.{class_.__qualname__}: Unversioned "
            f"{', '.join(missing)} is not a column of its table."
        )
    version_column = cast("Column[Any]", mapper.version_id_col)
    version = mapper.get_property_by_column(version_column).key
    watched = tuple(sorted(columns - unversioned - {version}))

    def first(mapper: Any, connection: Any, target: object) -> None:  # noqa: ANN401
        setattr(target, version, 1)  # As SQLAlchemy's own counter starts.

    def bump(mapper: Any, connection: Any, target: object) -> None:  # noqa: ANN401
        state: InstanceState[Any] = sa_inspect(target, raiseerr=True)
        if any(state.attrs[key].history.has_changes() for key in watched):
            setattr(target, version, getattr(target, version) + 1)

    event.listen(class_, "before_insert", first)
    event.listen(class_, "before_update", bump)


def unversioned_names(model: type) -> frozenset[str]:
    """The fields of ``model`` whose change alone leaves its version."""
    return frozenset(
        info.name for info in fields_of(model).values() if not info.versioned
    )


def _raise_on_lazy_loads(prop: RelationshipProperty[Any]) -> None:
    """Make ``prop``, and the backref it makes, raise where they would lazy load."""
    if prop.lazy == DEFAULT_LAZY:
        prop.lazy = "raise"
        # SQLAlchemy picks the loader by this key, as it does for its own
        # changes to ``lazy`` (a ``WriteOnlyMapped`` annotation).
        prop.strategy_key = (("lazy", prop.lazy),)
    if isinstance(prop.backref, str):
        prop.backref = (prop.backref, {"lazy": "raise"})
    elif prop.backref is not None:
        prop.backref[1].setdefault("lazy", "raise")


def children(entity: type, **options: Any) -> RelationshipProperty[Any]:  # noqa: ANN401 - relationship() options.
    """A relationship to the child entities an aggregate owns (``list[Line]``).

    They load with the aggregate, in one more query for a page of
    aggregates (``selectin``), so reading them never needs lazy I/O. They
    are saved with it, and deleted with it or when removed from the
    collection (``delete-orphan``). ``order_by`` sorts them;
    ``collection_class=set`` suits a ``set[...]`` field.
    """
    options.setdefault("lazy", "selectin")
    options.setdefault("cascade", "all, delete-orphan")
    return relationship(entity, **options)


def child(entity: type, **options: Any) -> RelationshipProperty[Any]:  # noqa: ANN401 - relationship() options.
    """A relationship to the one child entity an aggregate owns, or None."""
    options.setdefault("uselist", False)
    return children(entity, **options)
