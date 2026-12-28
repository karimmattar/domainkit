"""Queries over aggregates: criteria, ordering, and specifications.

A repository answers queries built from field expressions::

    from domainkit.ddd import F, Selection

    late = (F("status") == "open") & (F("due") < today)
    invoices = await uow.invoices.filter(Selection(late, ordering=["-due"], limit=20))
    count = await uow.invoices.count(late)

Conditions compose with ``&``, ``|``, and ``~``. A dotted name reaches into
child entities: ``F("lines.sku") == "A-1"`` holds when some line has that
sku. ``Referenced`` reaches the aggregate a ``Reference`` field names:
``Referenced("contract_id", Contract, F("status") == "sent")``.
``Specification`` names a rule, so the domain can test an aggregate against
it and a repository can find the aggregates that meet it.

Every repository evaluates a query the same way; the in-memory one in
Python, the SQL one in the database:

- A condition on a missing value (None, or no child entity) is false, and
  ``~`` negates exactly: ``~(F("stock") > 5)`` includes rows without stock.
- ``F("x") == None`` is ``F("x").isnull()``.
- None sorts after every value in ascending order, and first in descending.
- Results come in the query's ordering, then by id, so the order is total.
- Text lookups compare characters; the ``i`` lookups fold case with
  ``str.lower`` (``lower()`` in SQL, which folds only ASCII on SQLite).
- Values are checked against the field's type hint: an amount compares
  exactly, a datetime must be aware, an enum field takes a member or its
  value. Single-field value objects compare by what they wrap.
- A money field (``domainkit.money.Money``) compares only with money of the
  same currency: ``F("total") >= Money.of("10", "USD")`` holds for totals
  in USD of at least 10.00, and for no total in another currency. Its
  parts are fields too: ``F("total.currency") == "USD"``,
  ``F("total.amount") > Decimal("9.995")``. It sorts by currency, then
  amount.

``Selection`` says which aggregates to load. It was called ``Query`` before
0.9.2, a name 0.11 removed: ``domainkit.ddd.Query`` is the base of CQRS
query messages, a different thing.
"""

import dataclasses
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Final,
    NoReturn,
    Protocol,
    Self,
    cast,
)

from domainkit.ddd.fields import (
    FieldInfo,
    InvalidQuery,
    UnknownField,
    base_type,
    fields_of,
    money_part,
    primitive,
)
from domainkit.money import Money

if TYPE_CHECKING:
    from domainkit.ddd.places import Point

__all__ = [
    "Arithmetic",
    "Avg",
    "Count",
    "Criteria",
    "F",
    "Max",
    "Measure",
    "Min",
    "Ordering",
    "Referenced",
    "RowLock",
    "Selection",
    "Specification",
    "Sum",
]

ID: Final = "id"
"""The field every ordering ends with, so the order is total."""


class Lookup(StrEnum):
    """How a condition compares a field with its value (Django's lookups)."""

    EXACT = "exact"
    IEXACT = "iexact"
    CONTAINS = "contains"
    ICONTAINS = "icontains"
    STARTSWITH = "startswith"
    ISTARTSWITH = "istartswith"
    ENDSWITH = "endswith"
    IENDSWITH = "iendswith"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    IN = "in"
    RANGE = "range"
    ISNULL = "isnull"
    REGEX = "regex"
    IREGEX = "iregex"
    SEARCH = "search"
    WITHIN = "within"
    HOLDS = "holds"


TEXT_LOOKUPS: Final = frozenset(
    {
        Lookup.IEXACT,
        Lookup.CONTAINS,
        Lookup.ICONTAINS,
        Lookup.STARTSWITH,
        Lookup.ISTARTSWITH,
        Lookup.ENDSWITH,
        Lookup.IENDSWITH,
        Lookup.SEARCH,
    }
)
"""Lookups that take a piece of text and need a text field."""
CASE_FOLDED: Final = frozenset(
    {Lookup.IEXACT, Lookup.ICONTAINS, Lookup.ISTARTSWITH, Lookup.IENDSWITH}
)
"""Text lookups that ignore case."""
PATTERN_LOOKUPS: Final = frozenset({Lookup.REGEX, Lookup.IREGEX})
"""Lookups that take a regular expression; in code only, never over HTTP."""
ORDERING_LOOKUPS: Final = frozenset(
    {Lookup.GT, Lookup.GTE, Lookup.LT, Lookup.LTE, Lookup.RANGE}
)
"""Lookups that need a field whose values sort."""

_TEXT_TESTS: Final[dict[Lookup, Callable[[str, str], bool]]] = {
    Lookup.IEXACT: str.__eq__,
    Lookup.CONTAINS: str.__contains__,
    Lookup.ICONTAINS: str.__contains__,
    Lookup.STARTSWITH: str.startswith,
    Lookup.ISTARTSWITH: str.startswith,
    Lookup.ENDSWITH: str.endswith,
    Lookup.IENDSWITH: str.endswith,
    Lookup.SEARCH: lambda text, words: all(
        word in text.lower() for word in words.lower().split()
    ),
}
_COMPARISONS: Final[dict[Lookup, Callable[[Any, Any], bool]]] = {
    Lookup.GT: lambda left, right: left > right,
    Lookup.GTE: lambda left, right: left >= right,
    Lookup.LT: lambda left, right: left < right,
    Lookup.LTE: lambda left, right: left <= right,
}


class Criteria(ABC):
    """A condition on aggregates; combine them with ``&``, ``|``, and ``~``.

    Use ``&`` and ``|``, never ``and`` and ``or``: criteria refuse to be
    true or false in Python, so a mistaken ``and`` fails loudly.
    """

    __slots__ = ()

    def __and__(self, other: "Criteria | Specification[Any]") -> "Criteria":
        """Both hold."""
        return And.of(self, as_criteria(other))

    def __or__(self, other: "Criteria | Specification[Any]") -> "Criteria":
        """Either holds."""
        return Or.of(self, as_criteria(other))

    def __invert__(self) -> "Criteria":
        """This does not hold."""
        return Not(self)

    def __bool__(self) -> NoReturn:
        """Refuse: ``and``, ``or``, and ``if`` would drop conditions silently."""
        raise TypeError("Combine criteria with &, | and ~, not with and, or, not.")

    @abstractmethod
    def bind(self, model: type) -> "Criteria":
        """These criteria checked against ``model``'s fields, values coerced.

        Raises:
            UnknownField: A field is not one of the model's.
            InvalidQuery: A lookup or value does not fit its field.
        """

    @abstractmethod
    def evaluate(self, candidate: object) -> bool:
        """Whether ``candidate`` meets these criteria, once bound to its class."""

    @abstractmethod
    def conditions(self) -> Iterator["Condition"]:
        """Every condition, in order."""

    def matches(self, candidate: object) -> bool:
        """Whether ``candidate`` meets these criteria."""
        return self.bind(type(candidate)).evaluate(candidate)


@dataclass(frozen=True, slots=True)
class Condition(Criteria):
    """One field compared with one value: ``F("amount") >= 10``."""

    field: str
    """The field's name; a dotted name reaches into child entities."""
    lookup: Lookup
    value: object = None
    path: tuple[FieldInfo, ...] = dataclasses.field(
        default=(), compare=False, repr=False
    )
    """The fields the name resolved to, once bound."""

    def bind(self, model: type) -> Criteria:
        """Resolve the field and check, and coerce, the value.

        A condition on money with a value becomes conditions on its parts:
        the currency, and the amount. Through child entities, both parts
        are of one child (``Within``): ``lines.price >= 100 USD`` is some
        line priced in USD at 100 or more, never the currency of one line
        and the amount of another.
        """
        path = resolve(model, self.field)
        value = _bound_value(path[-1], self.lookup, self.value)
        if path[-1].kind is Money and _compares(self.lookup, value):
            prefix, _, leaf = self.field.rpartition(".")
            parts = _on_money_parts(leaf, self.lookup, value)
            return (Within(prefix, parts) if prefix else parts).bind(model)
        return Condition(self.field, self.lookup, value, path)

    def evaluate(self, candidate: object) -> bool:
        """Follow the path from ``candidate``, then compare."""
        if not self.path:
            raise InvalidQuery("Bind the criteria to a class before evaluating them.")
        return _holds(candidate, self.path, self.lookup, self.value)

    def conditions(self) -> Iterator["Condition"]:
        """This condition."""
        yield self


@dataclass(frozen=True, slots=True)
class And(Criteria):
    """Every part holds."""

    parts: tuple[Criteria, ...]

    @classmethod
    def of(cls, *parts: Criteria) -> Criteria:
        """Join ``parts``, flattening nested conjunctions."""
        flat = tuple(p for part in parts for p in _parts(part, cls))
        return flat[0] if len(flat) == 1 else cls(flat)

    def bind(self, model: type) -> "And":
        """Bind every part."""
        return And(tuple(part.bind(model) for part in self.parts))

    def evaluate(self, candidate: object) -> bool:
        """All parts hold."""
        return all(part.evaluate(candidate) for part in self.parts)

    def conditions(self) -> Iterator[Condition]:
        """The parts' conditions."""
        for part in self.parts:
            yield from part.conditions()


@dataclass(frozen=True, slots=True)
class Or(Criteria):
    """At least one part holds."""

    parts: tuple[Criteria, ...]

    @classmethod
    def of(cls, *parts: Criteria) -> Criteria:
        """Join ``parts``, flattening nested disjunctions."""
        flat = tuple(p for part in parts for p in _parts(part, cls))
        return flat[0] if len(flat) == 1 else cls(flat)

    def bind(self, model: type) -> "Or":
        """Bind every part."""
        return Or(tuple(part.bind(model) for part in self.parts))

    def evaluate(self, candidate: object) -> bool:
        """Some part holds."""
        return any(part.evaluate(candidate) for part in self.parts)

    def conditions(self) -> Iterator[Condition]:
        """The parts' conditions."""
        for part in self.parts:
            yield from part.conditions()


@dataclass(frozen=True, slots=True)
class Not(Criteria):
    """The part does not hold."""

    part: Criteria

    def __invert__(self) -> Criteria:
        """Two negations cancel."""
        return self.part

    def bind(self, model: type) -> "Not":
        """Bind the part."""
        return Not(self.part.bind(model))

    def evaluate(self, candidate: object) -> bool:
        """The part does not hold."""
        return not self.part.evaluate(candidate)

    def conditions(self) -> Iterator[Condition]:
        """The part's conditions."""
        return self.part.conditions()


@dataclass(frozen=True, slots=True)
class Period(Criteria):
    """A date or datetime field within ``[start, end)``.

    Django's ``__year``, ``__month``, and ``__date``, made with
    ``F("x").year(2026)``, ``.month(2026, 3)``, and ``.on(day)``. It binds
    to ``field >= start & field < end``, a range an index answers; for a
    datetime field the bounds are the dates' midnights in UTC, as domainkit
    stores every datetime.
    """

    field: str
    start: date
    end: date

    def bind(self, model: type) -> Criteria:
        """``field >= start & field < end``, in the field's own type.

        Raises:
            InvalidQuery: The field holds neither dates nor datetimes.
        """
        info = resolve(model, self.field)[-1]
        kind = base_type(info.kind)
        if kind is datetime or (kind is not None and issubclass(kind, datetime)):
            low: object = datetime.combine(self.start, time(), UTC)
            high: object = datetime.combine(self.end, time(), UTC)
        elif kind is date:
            low, high = self.start, self.end
        else:
            raise InvalidQuery(
                f"{model.__name__}.{self.field} holds no dates; a period does "
                "not apply."
            )
        field = F(self.field)
        return ((field >= low) & (field < high)).bind(model)

    def evaluate(self, candidate: object) -> bool:
        """Refuse: a period is evaluated once bound, as its range.

        Raises:
            InvalidQuery: Always.
        """
        raise InvalidQuery("Bind the criteria to a class before evaluating them.")

    def conditions(self) -> Iterator[Condition]:
        """The range's two conditions, on dates."""
        yield F(self.field) >= self.start
        yield F(self.field) < self.end


@dataclass(frozen=True, slots=True)
class Within(Criteria):
    """Criteria on one child entity: some child at ``relation`` meets them all.

    ``Within("lines", (F("price.currency") == "USD") & (F("price.amount")
    >= 100))`` holds when one line meets both, where ``F("lines.price.currency")
    == "USD"`` and ``F("lines.price.amount") >= 100`` would each look at
    every line on its own. Money through child entities binds to it; in
    SQL it is one ``EXISTS``.
    """

    relation: str
    """The (dotted) name of the child entities, from the model."""
    criteria: Criteria
    """The criteria, on the child entity's fields."""
    path: tuple[FieldInfo, ...] = dataclasses.field(
        default=(), compare=False, repr=False
    )
    """The relations the name resolved to, once bound."""

    def bind(self, model: type) -> "Within":
        """Resolve the relation, and bind the criteria to its entity.

        Raises:
            UnknownField: A part of the relation names no field.
            InvalidQuery: A part of the relation is not a child entity.
        """
        path = _relations(model, self.relation)
        entity = cast("type", path[-1].entity)
        return Within(self.relation, self.criteria.bind(entity), path)

    def evaluate(self, candidate: object) -> bool:
        """Some child at the relation meets the criteria."""
        if not self.path:
            raise InvalidQuery("Bind the criteria to a class before evaluating them.")
        return any(
            self.criteria.evaluate(child) for child in _reached(candidate, self.path)
        )

    def conditions(self) -> Iterator[Condition]:
        """The criteria's conditions, named from the model."""
        for each in self.criteria.conditions():
            yield Condition(f"{self.relation}.{each.field}", each.lookup, each.value)


class Stored(Protocol):
    """What ``Referenced`` reads in memory: an ``InMemoryRepository``."""

    @property
    def items(self) -> Mapping[Any, Any]:
        """The stored aggregates, by id."""
        ...


@dataclass(frozen=True, slots=True)
class Referenced(Criteria):
    """The aggregate a ``Reference`` field names meets ``criteria``.

    ``Referenced("contract_id", Contract, F("status") == "sent")`` holds for
    a party whose contract is still sent: a condition on another
    aggregate's fields, in the query that pages this one's. In SQL it is
    one ``EXISTS`` on the referenced aggregate's table. In memory it reads
    the aggregates it is given: ``among=`` an ``InMemoryRepository`` (or
    its ``items``). *New in 2.11.*

    A reference to no aggregate meets nothing, and ``~`` negates exactly.
    A soft-deleted aggregate is not reached, nor one of another tenant, as
    a read of its repository would not reach it.
    """

    field: str
    """The ``Reference`` field; a dotted name reaches one of a child entity."""
    model: type
    """The aggregate it references."""
    criteria: "Criteria | Specification[Any]"
    """The criteria, on the referenced aggregate's fields."""
    among: "Stored | Mapping[Any, Any] | None" = dataclasses.field(
        default=None, compare=False, repr=False
    )
    """In memory: the referenced aggregates (an ``InMemoryRepository``)."""
    path: tuple[FieldInfo, ...] = dataclasses.field(
        default=(), compare=False, repr=False
    )
    """The field the name resolved to, once bound."""
    bound: "Criteria | None" = dataclasses.field(
        default=None, compare=False, repr=False
    )
    """The criteria bound to ``model``, with its reads' scope, once bound."""

    def bind(self, model: type) -> Criteria:
        """Resolve the field, and bind the criteria to the referenced aggregate.

        Raises:
            UnknownField: The field, or one the criteria name, is no field.
            InvalidQuery: The field is not a ``Reference``, or the
                referenced class has no ``id`` of the field's type.
        """
        prefix, _, leaf = self.field.rpartition(".")
        if prefix:
            inner = Referenced(leaf, self.model, self.criteria, self.among)
            return Within(prefix, inner).bind(model)
        path = resolve(model, self.field)
        info = path[-1]
        if not info.reference:
            raise InvalidQuery(
                f"{model.__name__}.{self.field} is not a Reference to an aggregate."
            )
        target = fields_of(self.model).get(ID)
        if target is None or (
            None not in (target.kind, info.kind) and target.kind is not info.kind
        ):
            raise InvalidQuery(
                f"{model.__name__}.{self.field} cannot name a {self.model.__name__}: "
                "the ids differ in type."
            )
        from domainkit.ddd.repository import read_scope

        scoped = cast("Criteria", read_scope(self.model, as_criteria(self.criteria)))
        bound = scoped.bind(self.model)
        return dataclasses.replace(self, path=path, bound=bound)

    def evaluate(self, candidate: object) -> bool:
        """Whether the aggregate referenced is among those given, and meets them.

        Raises:
            InvalidQuery: It is not bound, or no aggregates were given to read.
        """
        if self.bound is None:
            raise InvalidQuery("Bind the criteria to a class before evaluating them.")
        if self.among is None:
            raise InvalidQuery(
                "Referenced evaluates in memory against the aggregates it is "
                "given (among=the InMemoryRepository); the database checks it "
                "in SQL."
            )
        value = getattr(candidate, self.path[-1].name)
        if value is None:
            return False
        stored = self.among if isinstance(self.among, Mapping) else self.among.items
        found = stored.get(value)
        return found is not None and self.bound.evaluate(found)

    def conditions(self) -> Iterator[Condition]:
        """No condition on the model's own fields: they are another aggregate's."""
        return iter(())


def _relations(model: type, name: str) -> tuple[FieldInfo, ...]:
    """The child entity fields a (dotted) name passes through, from ``model``.

    Raises:
        UnknownField: A part names no field.
        InvalidQuery: A part is not a child entity.
    """
    path: list[FieldInfo] = []
    owner = model
    for part in name.split("."):
        try:
            info = fields_of(owner)[part]
        except KeyError:
            raise UnknownField(f"{owner.__name__} has no field {part!r}.") from None
        if info.entity is None:
            raise InvalidQuery(f"{name!r}: {part} holds no child entities.")
        path.append(info)
        owner = info.entity
    return tuple(path)


def _reached(candidate: object, path: tuple[FieldInfo, ...]) -> Iterator[object]:
    """The child entities at the end of ``path`` from ``candidate``."""
    head, rest = path[0], path[1:]
    current = getattr(candidate, head.name)
    children = current if head.many else () if current is None else (current,)
    for child in children:
        if rest:
            yield from _reached(child, rest)
        else:
            yield child


def _parts(criteria: Criteria, kind: type[And | Or]) -> tuple[Criteria, ...]:
    """The parts of ``criteria`` if it is a ``kind`` itself, else just it."""
    return criteria.parts if isinstance(criteria, kind) else (criteria,)


class F:
    """A field of an aggregate, by name, to build conditions and orderings.

    ``F("status") == "open"``, ``F("amount") >= 10``, ``F("name").icontains("x")``,
    ``F("created_at").desc()``. A dotted name reaches into child entities.
    """

    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        """Name the field; each part of a dotted name must be an identifier."""
        if not name or not all(part.isidentifier() for part in name.split(".")):
            raise InvalidQuery(f"{name!r} is not a field name.")
        self.name = name

    def __repr__(self) -> str:
        """``F('name')``."""
        return f"F({self.name!r})"

    def __eq__(self, value: object) -> Condition:  # type: ignore[override]
        """Equal to ``value``; ``== None`` is ``isnull()``."""
        return Condition(self.name, Lookup.EXACT, value)

    def __ne__(self, value: object) -> Criteria:  # type: ignore[override]
        """Not equal to ``value``, missing values included."""
        return Not(Condition(self.name, Lookup.EXACT, value))

    def __add__(self, operand: object) -> "Arithmetic":
        """The field plus ``operand``, as ``update_rows`` computes it in SQL."""
        return Arithmetic(self.name, "+", operand)

    def __sub__(self, operand: object) -> "Arithmetic":
        """The field minus ``operand``."""
        return Arithmetic(self.name, "-", operand)

    def __mul__(self, operand: object) -> "Arithmetic":
        """The field times ``operand``."""
        return Arithmetic(self.name, "*", operand)

    def __lt__(self, value: object) -> Condition:
        """Less than ``value``."""
        return Condition(self.name, Lookup.LT, value)

    def __le__(self, value: object) -> Condition:
        """At most ``value``."""
        return Condition(self.name, Lookup.LTE, value)

    def __gt__(self, value: object) -> Condition:
        """Greater than ``value``."""
        return Condition(self.name, Lookup.GT, value)

    def __ge__(self, value: object) -> Condition:
        """At least ``value``."""
        return Condition(self.name, Lookup.GTE, value)

    __hash__ = None  # type: ignore[assignment]

    def in_(self, values: Iterable[object]) -> Condition:
        """Equal to one of ``values``."""
        if isinstance(values, str | bytes):
            raise InvalidQuery("in_ takes a collection of values, not one string.")
        return Condition(self.name, Lookup.IN, tuple(values))

    def range(self, low: object, high: object) -> Condition:
        """Between ``low`` and ``high``, both included (SQL's ``BETWEEN``)."""
        return Condition(self.name, Lookup.RANGE, (low, high))

    between = range

    def isnull(self, value: bool = True) -> Condition:
        """Missing (or, with ``False``, present)."""
        return Condition(self.name, Lookup.ISNULL, value)

    def iexact(self, text: str) -> Condition:
        """Equal to ``text``, ignoring case."""
        return Condition(self.name, Lookup.IEXACT, text)

    def contains(self, text: str) -> Condition:
        """Contains ``text``."""
        return Condition(self.name, Lookup.CONTAINS, text)

    def icontains(self, text: str) -> Condition:
        """Contains ``text``, ignoring case."""
        return Condition(self.name, Lookup.ICONTAINS, text)

    def startswith(self, text: str) -> Condition:
        """Starts with ``text``."""
        return Condition(self.name, Lookup.STARTSWITH, text)

    def istartswith(self, text: str) -> Condition:
        """Starts with ``text``, ignoring case."""
        return Condition(self.name, Lookup.ISTARTSWITH, text)

    def endswith(self, text: str) -> Condition:
        """Ends with ``text``."""
        return Condition(self.name, Lookup.ENDSWITH, text)

    def iendswith(self, text: str) -> Condition:
        """Ends with ``text``, ignoring case."""
        return Condition(self.name, Lookup.IENDSWITH, text)

    def search(self, words: str) -> Condition:
        """Holds every word of ``words`` (Django's ``search``).

        On PostgreSQL, full-text search (``websearch_to_tsquery``, the
        ``simple`` configuration: words as written, no stemming), which an
        index on ``to_tsvector('simple', field)`` answers; elsewhere and in
        memory, each word as characters, ignoring case.
        """
        return Condition(self.name, Lookup.SEARCH, words)

    def holds(self, item: object) -> Condition:
        """A tuple field (``tuple[str, ...]``) holds ``item`` (since 3.1).

        Its JSON array is looked into in SQL (``json_each`` on SQLite,
        ``@>`` on PostgreSQL), and the tuple in memory: ``F("editors")
        .holds(user_id)`` (user report U17). In code only: a filter does not
        offer it.
        """
        return Condition(self.name, Lookup.HOLDS, item)

    def within(self, point: "Point", meters: float) -> Condition:
        """A ``Point`` field within ``meters`` of ``point`` (``ddd.places``)."""
        return Condition(self.name, Lookup.WITHIN, (point, meters))

    def regex(self, pattern: str) -> Condition:
        """Matches the regular expression ``pattern`` (Django's ``regex``).

        Write patterns both engines read alike, as PostgreSQL's and
        Python's expressions differ at the edges (no ``(?P<name>)`` or
        lookbehind in SQL). Never take a pattern from a caller: some take
        exponential time.
        """
        return Condition(self.name, Lookup.REGEX, pattern)

    def iregex(self, pattern: str) -> Condition:
        """Matches the regular expression ``pattern``, ignoring case."""
        return Condition(self.name, Lookup.IREGEX, pattern)

    def year(self, year: int) -> "Period":
        """In ``year`` (Django's ``__year``), as a range an index answers."""
        return Period(self.name, date(year, 1, 1), date(year + 1, 1, 1))

    def month(self, year: int, month: int) -> "Period":
        """In ``month`` of ``year`` (``__year`` and ``__month`` together)."""
        start = date(year, month, 1)
        end = date(year + month // 12, month % 12 + 1, 1)
        return Period(self.name, start, end)

    def on(self, day: date) -> "Period":
        """On ``day``, UTC (Django's ``__date``)."""
        return Period(self.name, day, day + timedelta(days=1))

    def lookup(self, lookup: Lookup | str, value: object) -> Condition:
        """The condition ``lookup`` names, as in ``amount__gte``."""
        return Condition(self.name, Lookup(lookup), value)

    def asc(self) -> "Ordering":
        """Order by this field, smallest first (missing values last)."""
        return Ordering(self.name)

    def desc(self) -> "Ordering":
        """Order by this field, largest first (missing values first)."""
        return Ordering(self.name, descending=True)


@dataclass(frozen=True, slots=True)
class Ordering:
    """Sort by one field of the aggregate itself."""

    field: str
    descending: bool = False

    @classmethod
    def parse(cls, text: str) -> Self:
        """``"name"`` or ``"-name"`` (descending), as Django writes orderings."""
        descending = text.startswith("-")
        name = text.removeprefix("-")
        if not name.isidentifier():
            raise InvalidQuery(f"{text!r} is not an ordering.")
        return cls(name, descending)

    def __str__(self) -> str:
        """``name`` or ``-name``."""
        return f"-{self.field}" if self.descending else self.field

    def bind(self, model: type) -> Self:
        """Check that ``model`` has the field, and that its values sort.

        Raises:
            UnknownField: The model has no such field.
            InvalidQuery: The field is a relation, or its values do not sort.
        """
        (info,) = resolve(model, self.field)
        if not info.orderable:
            raise InvalidQuery(f"{model.__name__}.{self.field} cannot be ordered by.")
        return self


type OrderingLike = Ordering | F | str
"""An ordering, a field (ascending), or Django's ``"-name"``."""
type CriteriaLike = Criteria | Specification[Any]


@dataclass(frozen=True, slots=True)
class Measure:
    """What ``repository.aggregate`` works out over the aggregates selected.

    ``Count()`` counts them, ``Count("field")`` the ones whose field is
    set; ``Sum``, ``Avg``, ``Min``, and ``Max`` take a field and leave out
    the aggregates without a value, and are None when none has one.
    """

    field: str | None = None
    function: ClassVar[str] = "count"

    def bind(self, model: type) -> Self:
        """Check that ``model`` has the field and that the measure fits it.

        Raises:
            UnknownField: The model has no such field.
            InvalidQuery: The field is a relation, does not sort, holds
                amounts of money (measure them per currency), or is not a
                number for ``Sum`` and ``Avg``.
        """
        if self.field is None:
            if self.function != "count":
                raise InvalidQuery(f"{type(self).__name__}() measures a field.")
            return self
        (info,) = resolve(model, self.field)
        kind = base_type(info.kind)
        where = f"{model.__name__}.{self.field}"
        if not info.orderable:
            raise InvalidQuery(f"{where} cannot be measured.")
        if self.function != "count" and kind is not None and issubclass(kind, Money):
            raise InvalidQuery(
                f"{where} holds money: measure its amount per currency, with the "
                "currency in the criteria."
            )
        if self.function in {"sum", "avg"} and not (
            kind is not None and issubclass(kind, NUMBERS) and kind is not bool
        ):
            raise InvalidQuery(f"{where} is not a number to {self.function}.")
        return self

    def present(self, model: type, value: object) -> object:
        """``value`` as the answer gives it: ``Min`` and ``Max`` as the field holds it.

        A count, a total, and a mean are plain numbers.
        """
        if value is None or self.field is None or self.function not in {"min", "max"}:
            return value
        (info,) = resolve(model, self.field)
        return info.coerce(primitive(value))

    def compute(self, values: Sequence[object]) -> object:
        """The measure of ``values``, the field's values that are set."""
        if self.function == "count":
            return len(values)
        if not values:
            return None
        if self.function == "min":
            return min(values)  # type: ignore[type-var]
        if self.function == "max":
            return max(values)  # type: ignore[type-var]
        total = sum(values)  # type: ignore[arg-type]
        return total if self.function == "sum" else total / len(values)


@dataclass(frozen=True, slots=True)
class Count(Measure):
    """How many aggregates there are, or how many have the field set."""


@dataclass(frozen=True, slots=True)
class Sum(Measure):
    """The total of a number field."""

    field: str | None
    function: ClassVar[str] = "sum"


@dataclass(frozen=True, slots=True)
class Avg(Measure):
    """The mean of a number field: exact for a ``Decimal`` field."""

    field: str | None
    function: ClassVar[str] = "avg"


@dataclass(frozen=True, slots=True)
class Min(Measure):
    """The smallest value of a field whose values sort."""

    field: str | None
    function: ClassVar[str] = "min"


@dataclass(frozen=True, slots=True)
class Max(Measure):
    """The largest value of a field whose values sort."""

    field: str | None
    function: ClassVar[str] = "max"


NUMBERS: Final = (int, float, Decimal)
"""The kinds of values ``Sum`` and ``Avg`` take."""


@dataclass(frozen=True, slots=True)
class Arithmetic:
    """A field's value changed by a number, computed by the database.

    Django's ``F()`` in an update: ``update_rows(criteria, stock=F("stock")
    - 1)`` sets each row from its own value in one statement, so two
    updates at once never read and overwrite each other.
    """

    field: str
    operator: str
    """``+``, ``-``, or ``*``."""
    operand: object
    """A number (an ``int`` or a ``Decimal``)."""


@dataclass(frozen=True, slots=True)
class RowLock:
    """Lock the rows a query returns until the transaction ends (``FOR UPDATE``).

    ``nowait`` raises ``LockNotAvailable`` instead of waiting for another
    transaction's lock; ``skip_locked`` leaves locked rows out instead.
    """

    nowait: bool = False
    skip_locked: bool = False

    def __post_init__(self) -> None:
        """Refuse both at once, as PostgreSQL does."""
        if self.nowait and self.skip_locked:
            raise ValueError("A row lock takes nowait or skip_locked, not both.")


@dataclass(frozen=True, slots=True, init=False)
class Selection:
    """Which aggregates to load, in which order, and how many.

    ``after`` continues past a position: the values of the ordering's fields,
    and the id last, of the last aggregate of the previous page. ``offset``
    skips aggregates instead; a query takes one or the other.

    ``leave_sealed`` (since 3.2) names ``Encrypted`` fields of the aggregate
    that a database leaves where they are: not read, not opened, so a page
    that never shows them costs no key and no decryption for them (user
    report U21). Reading one on an aggregate so loaded raises, never gives
    None; a change of the aggregate keeps what the row holds.
    """

    criteria: Criteria | None
    ordering: tuple[Ordering, ...]
    limit: int | None
    offset: int
    after: tuple[object, ...] | None
    lock: RowLock | None
    include_deleted: bool
    """Include soft-deleted aggregates (see ``SoftDeletable``)."""
    leave_sealed: frozenset[str]
    """Encrypted fields not read nor opened (since 3.2; ``Repository.filter``)."""

    def __init__(
        self,
        criteria: CriteriaLike | None = None,
        *,
        ordering: Iterable[OrderingLike] = (),
        limit: int | None = None,
        offset: int = 0,
        after: Sequence[object] | None = None,
        lock: RowLock | None = None,
        include_deleted: bool = False,
        leave_sealed: Iterable[str] = (),
    ) -> None:
        """Describe the query; the ordering is normalized, the bounds checked."""
        if limit is not None and limit < 0:
            raise ValueError(f"A query's limit cannot be negative, not {limit}.")
        if offset < 0:
            raise ValueError(f"A query's offset cannot be negative, not {offset}.")
        if offset and after is not None:
            raise ValueError("A query continues after a position or skips, not both.")
        assign = object.__setattr__
        assign(self, "criteria", None if criteria is None else as_criteria(criteria))
        assign(self, "ordering", tuple(as_ordering(item) for item in ordering))
        assign(self, "limit", limit)
        assign(self, "offset", offset)
        assign(self, "after", None if after is None else tuple(after))
        assign(self, "lock", lock)
        assign(self, "include_deleted", include_deleted)
        if isinstance(leave_sealed, str):
            raise TypeError(
                f"leave_sealed takes field names, as ({leave_sealed!r},), not a string."
            )
        assign(self, "leave_sealed", frozenset(leave_sealed))

    def where(self, *criteria: CriteriaLike) -> "Selection":
        """This query, with ``criteria`` also required."""
        if not criteria:
            return self
        parts = [] if self.criteria is None else [self.criteria]
        return self.replace(criteria=And.of(*parts, *map(as_criteria, criteria)))

    def replace(self, **changes: Any) -> "Selection":  # noqa: ANN401 - any field.
        """A copy with ``changes`` (the constructor's keywords)."""
        fields = {
            "criteria": self.criteria,
            "ordering": self.ordering,
            "limit": self.limit,
            "offset": self.offset,
            "after": self.after,
            "lock": self.lock,
            "include_deleted": self.include_deleted,
            "leave_sealed": self.leave_sealed,
        }
        return Selection(**{**fields, **changes})


class Specification[T](ABC):
    """A named business rule about aggregates, for Python and for queries.

    Subclasses state the rule as criteria; the domain asks
    ``is_satisfied_by(invoice)``, a repository ``filter(spec)``::

        class Overdue(Specification[Invoice]):
            def __init__(self, today: date) -> None:
                self.today = today

            def to_criteria(self) -> Criteria:
                return (F("status") == Status.OPEN) & (F("due") < self.today)

    Specifications compose with ``&``, ``|``, and ``~``. A subclass that
    overrides ``is_satisfied_by`` must keep it in step with its criteria.
    """

    @abstractmethod
    def to_criteria(self) -> Criteria:
        """The rule as criteria a repository can evaluate."""

    def is_satisfied_by(self, candidate: T) -> bool:
        """Whether ``candidate`` meets the rule."""
        return self.to_criteria().matches(candidate)

    def __and__(self, other: "Specification[T] | Criteria") -> "Specification[T]":
        """Both rules hold."""
        return _AllOf((self, as_specification(other)))

    def __or__(self, other: "Specification[T] | Criteria") -> "Specification[T]":
        """Either rule holds."""
        return _AnyOf((self, as_specification(other)))

    def __invert__(self) -> "Specification[T]":
        """The rule does not hold."""
        return _NoneOf(self)

    def __repr__(self) -> str:
        """The rule's name: its class."""
        return type(self).__name__


class _Matching[T](Specification[T]):
    """Criteria used as a specification."""

    def __init__(self, criteria: Criteria) -> None:
        """Wrap ``criteria``."""
        self.criteria = criteria

    def to_criteria(self) -> Criteria:
        """The wrapped criteria."""
        return self.criteria

    def __repr__(self) -> str:
        """The criteria."""
        return repr(self.criteria)


class _AllOf[T](Specification[T]):
    """Every one of several rules holds."""

    def __init__(self, parts: tuple[Specification[T], ...]) -> None:
        """Combine ``parts``."""
        self.parts = parts

    def to_criteria(self) -> Criteria:
        """The parts' criteria, joined."""
        return And.of(*(part.to_criteria() for part in self.parts))

    def is_satisfied_by(self, candidate: T) -> bool:
        """Every part is satisfied."""
        return all(part.is_satisfied_by(candidate) for part in self.parts)

    def __repr__(self) -> str:
        """``A & B``."""
        return "(" + " & ".join(map(repr, self.parts)) + ")"


class _AnyOf[T](Specification[T]):
    """At least one of several rules holds."""

    def __init__(self, parts: tuple[Specification[T], ...]) -> None:
        """Combine ``parts``."""
        self.parts = parts

    def to_criteria(self) -> Criteria:
        """The parts' criteria, as alternatives."""
        return Or.of(*(part.to_criteria() for part in self.parts))

    def is_satisfied_by(self, candidate: T) -> bool:
        """Some part is satisfied."""
        return any(part.is_satisfied_by(candidate) for part in self.parts)

    def __repr__(self) -> str:
        """``A | B``."""
        return "(" + " | ".join(map(repr, self.parts)) + ")"


class _NoneOf[T](Specification[T]):
    """A rule does not hold."""

    def __init__(self, part: Specification[T]) -> None:
        """Negate ``part``."""
        self.part = part

    def to_criteria(self) -> Criteria:
        """The part's criteria, negated."""
        return Not(self.part.to_criteria())

    def is_satisfied_by(self, candidate: T) -> bool:
        """The part is not satisfied."""
        return not self.part.is_satisfied_by(candidate)

    def __repr__(self) -> str:
        """``~A``."""
        return f"~{self.part!r}"


def as_criteria(value: CriteriaLike) -> Criteria:
    """Criteria, or a specification's criteria."""
    if isinstance(value, Specification):
        return value.to_criteria()
    if isinstance(value, Criteria):
        return value
    raise TypeError(
        f"Expected criteria or a specification, not {type(value).__name__}."
    )


def as_specification[T](value: Specification[T] | Criteria) -> Specification[T]:
    """A specification, or criteria wrapped as one."""
    return value if isinstance(value, Specification) else _Matching(as_criteria(value))


def as_ordering(value: OrderingLike) -> Ordering:
    """An ordering from an ``Ordering``, an ``F`` (ascending), or ``"-name"``."""
    if isinstance(value, Ordering):
        return value
    if isinstance(value, F):
        return value.asc()
    if isinstance(value, str):
        return Ordering.parse(value)
    raise TypeError(f"Expected an ordering, not {type(value).__name__}.")


def as_query(value: "Selection | CriteriaLike | None") -> Selection:
    """A selection from a selection, criteria, a specification, or nothing (all)."""
    return value if isinstance(value, Selection) else Selection(value)


def resolve(model: type, name: str) -> tuple[FieldInfo, ...]:
    """The fields a (dotted) name passes through, from ``model``.

    Raises:
        UnknownField: A part names no field.
        InvalidQuery: A part before the last is not a child entity, or the
            last one is (a relation is not a value to compare).
    """
    path: list[FieldInfo] = []
    owner = model
    for part in name.split("."):
        if path and (inner := money_part(path[-1], part)) is not None:
            path.append(inner)
            continue
        if path:
            entity = path[-1].entity
            if entity is None:
                raise InvalidQuery(
                    f"{name!r}: {path[-1].name} holds no child entities to look into."
                )
            owner = entity
        try:
            path.append(fields_of(owner)[part])
        except KeyError:
            raise UnknownField(f"{owner.__name__} has no field {part!r}.") from None
    if path[-1].entity is not None:
        raise InvalidQuery(f"{name!r} holds child entities; name one of their fields.")
    return tuple(path)


def _bound_item(info: FieldInfo, value: object) -> object:
    """``value``, an item the tuple field ``info`` may hold.

    Raises:
        InvalidQuery: ``info`` is no tuple of one class of items, or
            ``value`` is not one of them (a bool is no int).
    """
    item = info.item
    if item is None:
        raise InvalidQuery(
            f"{info.name} is not a tuple of items; holds does not apply."
        )
    if not isinstance(value, item) or (isinstance(value, bool) and item is not bool):
        raise InvalidQuery(
            f"{info.name} holds {item.__name__} items, not {type(value).__name__}."
        )
    return value


def _bound_value(info: FieldInfo, lookup: Lookup, value: object) -> object:
    """``value`` checked and coerced for ``lookup`` on the field ``info``."""
    if lookup is Lookup.ISNULL:
        if not isinstance(value, bool):
            raise InvalidQuery(
                f"isnull takes True or False, not {type(value).__name__}."
            )
        return value
    if lookup is Lookup.WITHIN:
        return _bound_place(info, value)
    if lookup is Lookup.HOLDS:
        return _bound_item(info, value)
    if lookup is Lookup.SEARCH and (not isinstance(value, str) or not value.split()):
        raise InvalidQuery("search takes one word or more.")
    if lookup in TEXT_LOOKUPS or lookup in PATTERN_LOOKUPS:
        if not info.text:
            raise InvalidQuery(f"{info.name} is not text; {lookup} does not apply.")
        if not isinstance(value, str):
            raise InvalidQuery(f"{lookup} takes text, not {type(value).__name__}.")
        if lookup in PATTERN_LOOKUPS:
            try:
                re.compile(value)
            except re.error as exc:
                raise InvalidQuery(
                    f"{value!r} is not a regular expression: {exc}."
                ) from None
        return value
    if lookup is Lookup.EXACT:
        return info.coerce(value)
    values = value if lookup in {Lookup.IN, Lookup.RANGE} else (value,)
    if not isinstance(values, tuple) or None in values:
        raise InvalidQuery(f"{lookup} on {info.name} takes values, not None.")
    if lookup in ORDERING_LOOKUPS and not info.orderable:
        raise InvalidQuery(f"{info.name} cannot be compared by {lookup}.")
    coerced = tuple(info.coerce(each) for each in values)
    if lookup is Lookup.RANGE and len(coerced) != 2:
        raise InvalidQuery("range takes a low and a high value.")
    return coerced if lookup in {Lookup.IN, Lookup.RANGE} else coerced[0]


def _bound_place(info: FieldInfo, value: object) -> tuple["Point", float]:
    """``within``'s point and distance, on a ``Point`` field.

    Raises:
        InvalidQuery: The field is not a ``Point``, or the value not a
            point and a distance of more than 0 meters.
    """
    from domainkit.ddd.places import Point

    if not (isinstance(info.kind, type) and issubclass(info.kind, Point)):
        raise InvalidQuery(f"{info.name} is not a Point; within does not apply.")
    point, meters = value if isinstance(value, tuple) and len(value) == 2 else (None, 0)
    if (
        not isinstance(point, Point)
        or isinstance(meters, bool)
        or not isinstance(meters, int | float)
        or not 0 < meters < float("inf")
    ):
        raise InvalidQuery("within takes a Point and a distance of more than 0 meters.")
    return point, float(meters)


def _compares(lookup: Lookup, value: object) -> bool:
    """Whether a condition compares values: not ``isnull``, None, or ``in_(())``."""
    return lookup is not Lookup.ISNULL and value is not None and value != ()


def _on_money_parts(name: str, lookup: Lookup, value: Any) -> Criteria:  # noqa: ANN401 - money, or a tuple of it.
    """A condition on the money field ``name``, as conditions on its parts.

    Money compares only with money of its currency, so each comparison is
    also one of currencies: ``total >= 10 USD`` is ``total.currency == USD
    and total.amount >= 10``.

    Raises:
        InvalidQuery: A range's two amounts are in different currencies.
    """
    amount, code = F(f"{name}.amount"), F(f"{name}.currency")
    if lookup is Lookup.IN:
        moneys: tuple[Money, ...] = value
        return Or.of(
            *((code == each.currency) & (amount == each.amount) for each in moneys)
        )
    if lookup is Lookup.RANGE:
        low: Money
        high: Money
        low, high = value
        if low.currency != high.currency:
            raise InvalidQuery(f"A range of {name} takes two amounts of one currency.")
        return (code == low.currency) & amount.range(low.amount, high.amount)
    money: Money = value
    return (code == money.currency) & amount.lookup(lookup, money.amount)


def _holds(
    candidate: object, path: tuple[FieldInfo, ...], lookup: Lookup, value: object
) -> bool:
    """Whether the field at ``path`` from ``candidate`` meets the lookup."""
    head, rest = path[0], path[1:]
    current = getattr(candidate, head.name)
    if not rest:
        return _compare(current, lookup, value)
    if head.many:
        return any(_holds(child, rest, lookup, value) for child in current)
    return current is not None and _holds(current, rest, lookup, value)


def _compare(current: object, lookup: Lookup, value: object) -> bool:
    """Compare a field's value with a bound value, missing values false."""
    if lookup is Lookup.ISNULL:
        return (current is None) is value
    if current is None or value is None:
        return current is None and value is None and lookup is Lookup.EXACT
    if lookup is Lookup.WITHIN:
        point, meters = cast("tuple[Any, float]", value)
        return bool(current.distance_to(point) <= meters)  # type: ignore[attr-defined]
    if lookup is Lookup.HOLDS:
        return value in cast("tuple[object, ...]", current)
    left = primitive(current)
    if lookup is Lookup.EXACT:
        return bool(left == primitive(value))
    if lookup is Lookup.IN:
        return any(left == primitive(each) for each in value)  # type: ignore[attr-defined]
    if lookup is Lookup.RANGE:
        low, high = cast("tuple[Any, Any]", value)
        return bool(primitive(low) <= left <= primitive(high))  # type: ignore[operator]
    if lookup in _COMPARISONS:
        return _COMPARISONS[lookup](left, primitive(value))
    text, piece = str(left), str(value)
    if lookup in PATTERN_LOOKUPS:
        flags = re.IGNORECASE if lookup is Lookup.IREGEX else 0
        return re.search(piece, text, flags) is not None
    if lookup in CASE_FOLDED:
        text, piece = text.lower(), piece.lower()
    return _TEXT_TESTS[lookup](text, piece)


def total_ordering(ordering: Iterable[Ordering]) -> tuple[Ordering, ...]:
    """``ordering`` up to the id, with the id added if it is missing."""
    result: list[Ordering] = []
    for item in ordering:
        result.append(item)
        if item.field == ID:
            return tuple(result)
    return (*result, Ordering(ID))


def order[T](candidates: Iterable[T], ordering: Sequence[Ordering]) -> list[T]:
    """``candidates`` sorted as a repository sorts them: missing values last."""
    result = list(candidates)
    for item in reversed(ordering):
        result.sort(key=_sort_key(item.field), reverse=item.descending)
    return result


def _sort_key(name: str) -> Callable[[object], tuple[bool, Any]]:
    """Sort by the field ``name``: values first, then missing ones."""

    def key(candidate: object) -> tuple[bool, Any]:
        value = primitive(getattr(candidate, name))
        if isinstance(value, Money):
            return False, (value.currency.code, value.amount)
        return value is None, value

    return key


def position_of(candidate: object, ordering: Sequence[Ordering]) -> tuple[object, ...]:
    """Where ``candidate`` sits in ``ordering``: its values of the fields."""
    return tuple(getattr(candidate, item.field) for item in ordering)


def following(
    model: type, ordering: Sequence[Ordering], position: Sequence[object]
) -> Criteria:
    """Criteria for what sorts after ``position`` in ``ordering`` (keyset paging).

    ``ordering`` is total (see ``total_ordering``), and ``position`` has a
    value for each of its fields. Missing values sort last, as ``order``
    sorts them: after the present ones ascending, before them descending.
    The parts of ``following_parts``, joined.

    Raises:
        InvalidQuery: The position does not fit the ordering.
    """
    return Or.of(*following_parts(model, ordering, position))


def following_parts(
    model: type, ordering: Sequence[Ordering], position: Sequence[object]
) -> tuple[Criteria, ...]:
    """What sorts after ``position`` in ``ordering``, in parts that follow in turn.

    The alternatives come after a bound on the first field that everything
    after the position meets: ``>=`` the value ascending, ``<=`` descending
    (``_from``), ``IS NULL`` past a missing value ascending. It selects
    nothing more, but lets a database read an index from the position on,
    not from its first row. One part, then. Two where no bound holds it
    all: the first field may be missing, and the rest of the position's
    group is followed by the whole other group (the missing values,
    ascending, after a present one; the present ones, descending, after a
    missing one). Each part has a bound of its own; a repository reads
    them one after the other, while its page is not full.

    Raises:
        InvalidQuery: The position does not fit the ordering.
    """
    if len(position) != len(ordering):
        raise InvalidQuery(
            f"A position needs {len(ordering)} values for "
            f"{', '.join(map(str, ordering))}, not {len(position)}."
        )
    fields = fields_of(model)
    alternatives: list[Criteria] = []
    same: list[Criteria] = []
    for item, value in zip(ordering, position, strict=True):
        item.bind(model)
        name = F(item.field)
        nullable = fields[item.field].nullable
        beyond = _beyond(name, value, descending=item.descending, nullable=nullable)
        if beyond is not None:
            alternatives.append(And.of(*same, beyond))
        same.append(name.isnull() if value is None else name == value)
    if not alternatives:
        raise InvalidQuery("Nothing sorts after a position whose values are missing.")
    if len(ordering) == 1:  # The id alone: its one alternative is a range already.
        return (Or.of(*alternatives),)
    first, value = ordering[0], position[0]
    name = F(first.field)
    if value is None and not first.descending:  # The missing values come last.
        return (_under(name.isnull(), Or.of(*alternatives)),)
    if value is None:  # The rest of the missing values, then the present ones.
        rest = Or.of(*alternatives[1:])  # The first is the first field's.
        return (_under(name.isnull(), rest), name.isnull(value=False))
    bound = _from(name, value, first.descending)
    if first.descending or not fields[first.field].nullable:
        return (And.of(bound, Or.of(*alternatives)),)
    # Ascending past a present value of a field that may be missing: the rest
    # of the present values, then every missing one.
    after = _past(name, value, False)
    return (And.of(bound, Or.of(after, *alternatives[1:])), name.isnull())


def _under(bound: Criteria, rest: Criteria) -> Criteria:
    """``rest`` within ``bound``, which a lone alternative already starts with."""
    if isinstance(rest, And) and rest.parts[0] == bound:
        return rest
    return And.of(bound, rest)


def _from(name: F, value: object, descending: bool) -> Criteria:
    """``value`` and the present values past it: ``>=``, or ``<=`` if ``descending``.

    On a money field, of its currency: amounts sort within their currency.
    """
    if isinstance(value, Money):
        name, value = F(f"{name.name}.currency"), value.currency
    return name <= value if descending else name >= value


def _beyond(
    name: F, value: object, *, descending: bool, nullable: bool
) -> Criteria | None:
    """Criteria for values that sort after ``value``; None if nothing does."""
    if descending:
        return name.isnull(value=False) if value is None else _past(name, value, True)
    if value is None:
        return None
    after = _past(name, value, False)
    return after | name.isnull() if nullable else after


def _past(name: F, value: object, descending: bool) -> Criteria:
    """Present values past ``value``: greater, or less if ``descending``.

    Money sorts by currency, then amount: past 10 USD are the amounts in
    USD above 10, and every amount in a currency whose code sorts after.
    """
    if not isinstance(value, Money):
        return name < value if descending else name > value
    code, amount = F(f"{name.name}.currency"), F(f"{name.name}.amount")
    if not descending:
        return (code > value.currency) | (
            (code == value.currency) & (amount > value.amount)
        )
    return (code < value.currency) | (
        (code == value.currency) & (amount < value.amount)
    )


_CHECKS: Final[dict[type, dict[str, Criteria]]] = {}


def declared_checks(model: type) -> dict[str, Criteria]:
    """The aggregate's ``Meta.checks`` (Django's ``CheckConstraint``), bound.

    ``Meta.checks`` maps a name to criteria on the aggregate's own fields::

        class Meta:
            checks = {"stock_not_negative": F("stock") >= 0}

    Each holds for every aggregate a unit of work commits, and ``table_for``
    writes it as a check constraint, so rows written past the domain keep
    it too. Kept once read.

    Raises:
        TypeError: It is not a dict of names to criteria, or a name is no
            identifier.
        UnknownField: A field is not one of the model's.
        InvalidQuery: A lookup or value does not fit its field.
    """
    found = _CHECKS.get(model)
    if found is not None:
        return found
    declared = getattr(getattr(model, "Meta", None), "checks", {})
    if not isinstance(declared, dict) or not all(
        isinstance(name, str) and name.isidentifier() and isinstance(rule, Criteria)
        for name, rule in declared.items()
    ):
        raise TypeError(
            f"{model.__qualname__}.Meta.checks maps names to criteria, as "
            f"{{'stock_not_negative': F('stock') >= 0}}, not {declared!r}."
        )
    found = {name: rule.bind(model) for name, rule in declared.items()}
    _CHECKS[model] = found
    return found
