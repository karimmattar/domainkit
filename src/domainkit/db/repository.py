"""Repository adapter backed by an SQLAlchemy ``AsyncSession``.

Queries compile to SQL (``domainkit.db.query``); every aggregate they load is
tracked, so its events are published on commit. ``get_for_update`` and locking
queries use ``SELECT ... FOR UPDATE`` on PostgreSQL. SQLite has no row locks:
it reads without one, and serializes writers on the whole database instead.

``update_rows`` and ``delete_rows`` change rows in one statement, without
loading aggregates: no invariant is checked, and no event is recorded. They
are an escape hatch for infrastructure code (see ADR 0022).
"""

import operator
from collections.abc import Callable, Hashable, Mapping, Sequence
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import Delete, Select, Update, delete, func, literal, select, update
from sqlalchemy.engine import CursorResult, Result, Row
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Mapper, defer
from sqlalchemy.orm.attributes import instance_state
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.elements import ClauseElement, ColumnElement
from sqlalchemy.sql.expression import Executable

from domainkit.db.encrypted import encrypted_attributes, guarded_attributes
from domainkit.db.errors import duplicate_value
from domainkit.db.money import money_columns
from domainkit.db.orm import metadata, unversioned_names
from domainkit.db.query import (
    column_of,
    compile_criteria,
    compile_ordering,
    mapper_of,
    shape_of,
    with_parameters,
)
from domainkit.ddd import AggregateRoot, Repository
from domainkit.ddd.fields import FieldInfo, InvalidQuery, base_type, fields_of
from domainkit.ddd.query import (
    ID,
    Arithmetic,
    Criteria,
    CriteriaLike,
    Measure,
    RowLock,
    Selection,
    as_query,
)
from domainkit.ddd.repository import LockNotAvailable
from domainkit.ddd.tenancy import TENANT_ID_FIELD, TenantOwned
from domainkit.money import Money


class Explain(Executable, ClauseElement):
    """``EXPLAIN`` of a statement, its parameters still bound."""

    inherit_cache = False

    def __init__(self, statement: Select[Any], *, analyze: bool) -> None:
        """Plan ``statement``; ``analyze`` runs it too (PostgreSQL)."""
        self.statement = statement
        self.analyze = analyze


@compiles(Explain)
def _explain(element: Explain, compiler: SQLCompiler, **options: Any) -> str:  # noqa: ANN401 - the compiler's options.
    """``EXPLAIN [ANALYZE]`` on PostgreSQL, ``EXPLAIN QUERY PLAN`` on SQLite."""
    if compiler.dialect.name == "sqlite":
        prefix = "EXPLAIN QUERY PLAN"
    else:
        prefix = "EXPLAIN ANALYZE" if element.analyze else "EXPLAIN"
    planned = compiler.process(element.statement, **options)
    # The rows are the plan's, not the SELECT's: read them untyped.
    compiler._result_columns = []
    return f"{prefix} {planned}"


def _plan_line(row: Row[Any]) -> str:
    """One step of a plan: PostgreSQL's line, or SQLite's detail column."""
    return str(row[-1])


_OPERATORS: Final[dict[str, Callable[[Any, Any], Any]]] = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
}


def _computed(
    mapper: Any,  # noqa: ANN401 - SQLAlchemy's Mapper.
    fields: Mapping[str, FieldInfo],
    name: str,
    value: Arithmetic,
) -> Any:  # noqa: ANN401 - a SQL expression.
    """``name``'s new value as SQL: ``value.field <operator> value.operand``.

    Raises:
        InvalidQuery: The fields are not numbers stored in columns of their
            own (money, encrypted), or the operand is not a number.
    """
    for each in (name, value.field):
        info = fields.get(each)
        kind = base_type(info.kind) if info is not None else None
        if (
            info is None
            or info.encrypted
            or kind is None
            or kind is bool
            or not issubclass(kind, (int, Decimal))
        ):
            raise InvalidQuery(
                f"update_rows computes only whole numbers and decimals; "
                f"{each!r} is not one."
            )
    operand = value.operand
    if isinstance(operand, bool) or not isinstance(operand, (int, Decimal)):
        raise InvalidQuery(
            f"F({value.field!r}) {value.operator} takes an int or a Decimal, "
            f"not {type(operand).__name__}."
        )
    column = column_of(mapper, value.field)
    return _OPERATORS[value.operator](column, operand)


def affected_rows(result: Result[Any]) -> int:
    """How many rows the ``UPDATE`` or ``DELETE`` that gave ``result`` changed.

    ``AsyncSession.execute`` is typed to return any ``Result``; the result
    of a change is a ``CursorResult``, whose ``rowcount`` counts them
    (since 2.9).

    Raises:
        TypeError: ``result`` counts no rows: the ORM's objects, say.
    """
    if not isinstance(result, CursorResult):
        raise TypeError(
            f"A {type(result).__name__} counts no changed rows: pass the result "
            "of an UPDATE or DELETE."
        )
    return int(result.rowcount)


LOCK_NOT_AVAILABLE: Final = "55P03"
"""PostgreSQL's SQLSTATE for a row lock that ``NOWAIT`` would not wait for."""


class SqlAlchemyRepository[AggregateT: AggregateRoot[Any], IdT: Hashable](
    Repository[AggregateT, IdT]
):
    """Store one imperatively mapped aggregate type; set ``model`` in subclasses."""

    model: type[AggregateT]

    def __init__(self, session: AsyncSession) -> None:
        """Work inside ``session``, which the unit of work owns."""
        super().__init__()
        self.session = session

    async def _add(self, aggregate: AggregateT) -> None:
        """Add ``aggregate`` to the session."""
        self.session.add(aggregate)

    async def _add_now(self, aggregate: AggregateT) -> None:
        """Insert ``aggregate`` in a savepoint; a unique violation undoes only it.

        Raises:
            DuplicateValue: A unique constraint refused it; it is not stored.
        """
        try:
            async with self.session.begin_nested():
                self.session.add(aggregate)
        except IntegrityError as exc:
            duplicate = duplicate_value(exc, metadata)
            if duplicate is None:
                raise
            raise duplicate from exc

    async def _get(self, id_: IdT) -> AggregateT | None:
        """Load by primary key, whole.

        An aggregate a query of this session loaded leaving fields sealed
        (``Selection.leave_sealed``) is the one the session holds: they are
        read and opened now.
        """
        found = await self.session.get(self.aggregate_type, id_)
        if found is None:
            return None
        state = instance_state(found)
        if (sealed := encrypted_attributes(state.mapper)) and (
            left := state.unloaded & sealed
        ):
            await self.session.refresh(found, attribute_names=sorted(left))
        return found

    async def _remove(self, aggregate: AggregateT) -> None:
        """Mark ``aggregate`` for deletion."""
        await self.session.delete(aggregate)

    async def _filter(self, query: Selection) -> list[AggregateT]:
        """Select, order, skip, limit, and lock in one statement.

        A locking query reloads rows it had loaded already, so the aggregate
        shows what the lock holder committed.
        """
        statement, parameters = self._statement(query)
        lock = query.lock
        if lock is None or not lock.nowait:
            return list(await self.session.scalars(statement, parameters))
        try:  # A refused NOWAIT aborts the transaction; the savepoint keeps it.
            async with self.session.begin_nested():
                return list(await self.session.scalars(statement, parameters))
        except DBAPIError as exc:
            if sqlstate_of(exc) == LOCK_NOT_AVAILABLE:
                raise LockNotAvailable(
                    "The data is being changed by another request; try again."
                ) from exc
            raise

    def _statement(self, query: Selection) -> tuple[Select[Any], dict[str, object]]:
        """``_filter``'s statement and its parameters.

        A query of a shape ``shape_of`` takes, without an offset, uses the
        statement made once for its shape; any other is made now.
        """
        model = self.aggregate_type
        dialect = self.session.get_bind().dialect.name
        mapper = mapper_of(model)
        shaped = None if query.criteria is None else shape_of(query.criteria, mapper)
        if (query.criteria is None or shaped is not None) and not query.offset:
            criteria, values = (None, []) if shaped is None else shaped
            key: tuple[object, ...] = (dialect, criteria, query.ordering)
            key += (query.limit, query.lock, model, mapper, query.leave_sealed)
            statement = _SHAPES.get(key)
            if statement is None:
                statement = _shaped_select(model, mapper, dialect, criteria, values)
                statement = statement.order_by(
                    *compile_ordering(query.ordering, model)
                ).limit(query.limit)
                if query.lock is not None:
                    statement = _locked(statement, query.lock, model)
                statement = _leaving_sealed(statement, model, query.leave_sealed)
                if len(_SHAPES) >= MAX_SHAPES:
                    _SHAPES.clear()
                _SHAPES[key] = statement
            return statement, {f"p{n}": value for n, value in enumerate(values)}
        statement = self._select(query)
        if query.lock is not None:
            statement = _locked(statement, query.lock, model)
        return _leaving_sealed(statement, model, query.leave_sealed), {}

    def _select(self, query: Selection) -> Select[Any]:
        """The ``SELECT`` of the bound ``query``: where, order, offset, limit."""
        model = self.aggregate_type
        return (
            self._where(select(model), query.criteria)
            .order_by(*compile_ordering(query.ordering, model))
            .offset(query.offset or None)
            .limit(query.limit)
        )

    async def explain(
        self, query: Selection | CriteriaLike | None = None, *, analyze: bool = False
    ) -> str:
        """The database's plan for ``filter(query)``, one line per step.

        Django's ``explain()``: ``EXPLAIN`` on PostgreSQL (``analyze=True``
        runs the query and adds what it cost), ``EXPLAIN QUERY PLAN`` on
        SQLite. The values stay bound parameters. Nothing is loaded or
        tracked; a locking query is planned without its lock. A page that
        ``filter`` reads in two parts (``following_parts``) gets the plan
        of each, in turn: the second's is the statement ``filter`` runs
        only while the first leaves the page short (there with the limit
        that is left).

        Raises:
            ValueError: ``analyze`` on a database that cannot.
        """
        dialect = self.session.get_bind().dialect.name
        if analyze and dialect != "postgresql":
            raise ValueError(f"EXPLAIN ANALYZE is PostgreSQL's, not {dialect!r}'s.")
        lines: list[str] = []
        for part in self._parts(as_query(query)):
            rows = await self.session.execute(
                Explain(self._select(part.replace(lock=None)), analyze=analyze)
            )
            lines += (_plan_line(row) for row in rows)
        return "\n".join(lines)

    async def _values(
        self, query: Selection, fields: Sequence[str]
    ) -> list[dict[str, object]]:
        """One ``SELECT`` of the fields' columns; a money field as its ``Money``."""
        model = self.aggregate_type
        attributes = [getattr(model, name) for name in fields]
        statement = (
            self._where(select(*attributes), query.criteria)
            .order_by(*compile_ordering(query.ordering, model))
            .offset(query.offset or None)
            .limit(query.limit)
        )
        rows = await self.session.execute(statement)
        return [dict(zip(fields, row, strict=True)) for row in rows]

    async def _aggregate(
        self, criteria: Criteria | None, measures: dict[str, Measure]
    ) -> dict[str, object]:
        """One ``SELECT`` of every measure; a mean as its total over its count.

        Totals, smallest, and largest values come back in the column's type,
        exact on SQLite too (``ExactDecimal``); a mean is divided here, so a
        ``Decimal`` field's stays a ``Decimal``.
        """
        model = self.aggregate_type
        mapper = mapper_of(model)
        columns: list[ColumnElement[Any]] = []
        for measure in measures.values():
            if measure.field is None:
                columns.append(func.count())
                continue
            money = money_columns(mapper, measure.field)  # Counted by its amount.
            column = money[0] if money else column_of(mapper, measure.field)
            if measure.function == "avg":
                columns += [func.sum(column), func.count(column)]
            else:
                columns.append(getattr(func, measure.function)(column))
        statement = self._where(select(*columns).select_from(model), criteria)
        row = iter((await self.session.execute(statement)).one())
        answer: dict[str, object] = {}
        for name, measure in measures.items():
            value = next(row)
            if measure.function == "avg":
                count = next(row)
                value = value / count if count else None
            answer[name] = measure.present(model, value)
        return answer

    async def _count(self, criteria: Criteria | None) -> int:
        """``SELECT count(*)`` of the matches."""
        counted = select(func.count()).select_from(self.aggregate_type)
        statement = self._where(counted, criteria)
        return int(await self.session.scalar(statement) or 0)

    async def _count_at_most(self, criteria: Criteria | None, limit: int) -> int:
        """``SELECT count(*)`` of the first ``limit`` matches; none past is read.

        A subclass that counts in a way of its own (``_count``) is asked
        that way, and its answer stops at ``limit``.
        """
        if type(self)._count is not SqlAlchemyRepository._count:
            return await super()._count_at_most(criteria, limit)
        matches = self._where(
            select(literal(1)).select_from(self.aggregate_type), criteria
        ).limit(limit)
        statement = select(func.count()).select_from(matches.subquery())
        return int(await self.session.scalar(statement) or 0)

    async def _exists(self, criteria: Criteria | None) -> bool:
        """``SELECT EXISTS (...)`` of the matches."""
        matches = self._where(
            select(literal(1)).select_from(self.aggregate_type), criteria
        )
        return bool(await self.session.scalar(select(matches.exists())))

    async def update_rows(
        self,
        criteria: CriteriaLike | None,
        /,
        *,
        include_deleted: bool = False,
        **values: object,
    ) -> int:
        """Set ``values`` on every matching row in one statement; return how many.

        This bypasses the aggregates: their methods and invariants are not
        run and no event is recorded, so the audit trail and the outbox
        never hear of it. A ``version`` column is still bumped, so a copy
        loaded earlier cannot overwrite the change unseen. Aggregates this
        session holds are updated in place. ``criteria`` None means every
        row (soft-deleted ones only with ``include_deleted``).

        A value of an encrypted field, or of the field naming its subject,
        is set on each matching aggregate and flushed through the ORM
        instead, so it is sealed for its row and subject and its blind
        index follows (SEC-15a-1); still without invariants or events.

        Raises:
            InvalidQuery: A value names no mapped column, the id or the
                version, or does not fit its field.
        """
        model = self.aggregate_type
        mapper = mapper_of(model)
        fields = fields_of(model)
        changes: dict[str, Any] = {}
        given: dict[str, Any] = {}
        for name, value in values.items():
            if name in {ID, "version"} or name not in fields or _tenant_of(model, name):
                raise InvalidQuery(f"update_rows cannot set {name!r}.")
            if isinstance(value, Arithmetic):
                changes[name] = _computed(mapper, fields, name, value)
                continue
            if (money := money_columns(mapper, name)) is None:
                column_of(mapper, name)
                changes[name] = given[name] = fields[name].coerce(value)
                continue
            coerced = given[name] = fields[name].coerce(value)
            amount, code = (
                coerced.__composite_values__()
                if isinstance(coerced, Money)
                else (None, None)
            )
            changes[mapper.get_property_by_column(money[0]).key] = amount
            changes[mapper.get_property_by_column(money[1]).key] = code
        if not changes:
            raise InvalidQuery("update_rows needs at least one value to set.")
        scope = self._scope(criteria, include_deleted=include_deleted)
        if set(given) & guarded_attributes(mapper):
            if len(given) < len(values):
                raise InvalidQuery(
                    "update_rows cannot compute a value (F) while it sets an "
                    "encrypted field: set them in two calls."
                )
            found = list(await self.session.scalars(self._where(select(model), scope)))
            for aggregate in found:
                for name, value in given.items():
                    setattr(aggregate, name, value)
            await self.session.flush()
            return len(found)
        version = mapper.version_id_col
        if version is not None and not set(values) <= unversioned_names(model):
            changes[mapper.get_property_by_column(version).key] = version + 1
        statement = self._where(update(model), scope).values(changes)
        result = await self.session.execute(
            statement.execution_options(synchronize_session="fetch")
        )
        await reload_expired(self.session)  # The version was computed in SQL.
        return affected_rows(result)

    async def delete_rows(
        self, criteria: CriteriaLike | None, /, *, include_deleted: bool = False
    ) -> int:
        """Delete every matching row in one statement; return how many.

        This bypasses the aggregates, as ``update_rows`` does, and deletes
        rows for good, also those of soft-deletable aggregates. Child rows
        go only where their foreign key says ``ON DELETE CASCADE``.
        """
        scope = self._scope(criteria, include_deleted=include_deleted)
        statement = self._where(delete(self.aggregate_type), scope)
        result = await self.session.execute(
            statement.execution_options(synchronize_session="fetch")
        )
        return affected_rows(result)

    def _where[StatementT: (Select[Any], Update, Delete)](
        self, statement: StatementT, criteria: Criteria | None
    ) -> StatementT:
        """``statement`` filtered by the bound ``criteria``."""
        if criteria is None:
            return statement
        dialect = self.session.get_bind().dialect.name
        return statement.where(compile_criteria(criteria, self.aggregate_type, dialect))


MAX_SHAPES: Final = 1024
"""The most query shapes whose statements are kept; more start the set again."""
_SHAPES: Final[dict[tuple[object, ...], Select[Any]]] = {}
"""The statement of each query shape (``shape_of``), by the model, its
mapping (a mapping made again makes others), the dialect, the shape, the
ordering, the limit, and the lock."""


def _shaped_select(
    model: type,
    mapper: Mapper[Any],
    dialect: str,
    criteria: Criteria | None,
    values: list[object],
) -> Select[Any]:
    """``SELECT`` of ``model`` where the shape's ``criteria`` hold, bound later."""
    statement: Select[Any] = select(model)
    if criteria is None:
        return statement
    condition = with_parameters(criteria, mapper, values)
    return statement.where(compile_criteria(condition, model, dialect))


def _leaving_sealed(
    statement: Select[Any], model: type, names: frozenset[str]
) -> Select[Any]:
    """``statement``, not reading the encrypted columns ``names``.

    Each is deferred to raise once read (``raiseload``): an aggregate so
    loaded never gives None for a value it holds, nor reads it behind the
    caller's back. ``_seal`` reads what the row holds for one a change
    seals again.
    """
    if not names:
        return statement
    return statement.options(
        *(defer(getattr(model, name), raiseload=True) for name in sorted(names))
    )


def _locked(statement: Select[Any], lock: RowLock, model: type) -> Select[Any]:
    """``statement`` locking its rows; rows loaded already are read again."""
    return statement.with_for_update(
        nowait=lock.nowait, skip_locked=lock.skip_locked, of=model
    ).execution_options(populate_existing=True)


async def reload_expired(session: AsyncSession) -> None:
    """Read again what SQLAlchemy expired in ``session``.

    Reading an expired attribute later would need I/O outside ``await``,
    which async sessions refuse.
    """
    for instance in list(session.identity_map.values()):
        if instance_state(instance).expired_attributes:
            await session.refresh(instance)


def sqlstate_of(exc: DBAPIError) -> str | None:
    """The SQLSTATE of a driver's error, from asyncpg or psycopg."""
    state = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
    return state if isinstance(state, str) else None


def _tenant_of(model: type, name: str) -> bool:
    """Whether ``name`` is the tenant of a tenant's aggregate: never moved.

    Rows stay with the tenant that made them; ``update_rows`` setting it
    would move them to another.
    """
    return name == TENANT_ID_FIELD and issubclass(model, TenantOwned)
