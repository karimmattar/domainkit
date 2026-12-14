"""What a domain class's fields hold, read from its type hints.

Queries, tables, and filters all need to know a field's type: whether it
may be None, whether it sorts or is searched as text, and which child
entities it leads to. ``fields_of(cls)`` reads that once per class from the
dataclass fields and their hints, so every adapter agrees.

Limits that storage needs, and that the domain should state anyway, are
``Annotated`` metadata::

    class Product(AggregateRoot[ProductId]):
        name: Annotated[str, MaxLength(200)]
        price: Annotated[Decimal, Digits(12, 2)]

Others say what input may hold; the API checks them before a use case
runs, and OpenAPI shows them: ``MinLength(3)``, ``Pattern(r"[A-Z]{3}-[0-9]{4}")``,
and ``Range(min=1, max=100)``. A rule that must hold however a value is
made belongs in the domain too: a value object that checks itself.

A value object with a single field (``ProductName(value: str)``) counts as
that field's value: it is compared, ordered, and searched by it, as the
column holding it is.

``Money`` (``domainkit.money``) is held in two columns, so a money field
has two parts queries can name: ``total.amount`` and ``total.currency``.

Another aggregate is referenced by its id only, never held as an object
(each aggregate is its own consistency boundary)::

    class Invoice(AggregateRoot[InvoiceId]):
        customer_id: Reference[CustomerId]

``Reference[CustomerId]`` is ``CustomerId`` to type checkers; ``fields_of``
marks the field as a reference, so a derived table indexes its column and a
derived schema says what it is.
"""

import dataclasses
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from functools import cache
from types import NoneType, UnionType
from typing import (
    Annotated,
    Any,
    Final,
    TypeAliasType,
    TypeVar,
    Union,
    cast,
    get_args,
    get_origin,
    get_type_hints,
)
from uuid import UUID

from pydantic.fields import FieldInfo as PydanticField

from domainkit.ddd.markers import MaxLength as MaxLength
from domainkit.ddd.markers import MinLength as MinLength
from domainkit.ddd.markers import Pattern as Pattern
from domainkit.ddd.markers import Range as Range
from domainkit.ddd.model import Entity, ValueObject
from domainkit.exceptions import DomainkitError
from domainkit.money import Currency, Money, MoneyError, currency

COLLECTIONS: Final = frozenset({list, set, frozenset, tuple})
"""Containers that hold child entities: the "many" side of a relation."""
ORDERED: Final = (
    int,
    float,
    Decimal,
    str,
    datetime,
    date,
    time,
    UUID,
    Enum,
    Currency,
    Money,
)
"""Types whose values sort (``bool`` with ``int``; enums by their values).

A currency sorts by its code, and money by its currency, then its amount.
"""
MONEY_PARTS: Final = ("amount", "currency")
"""The parts of a money field a query can name: ``total.amount``, ``total.currency``."""


class InvalidQuery(ValueError, DomainkitError):
    """A query names a field, lookup, or value its aggregate cannot take."""


class UnknownField(InvalidQuery):
    """A query names a field the class does not have."""


@dataclass(frozen=True, slots=True)
class Digits:
    """``Annotated`` metadata: ``precision`` digits, ``scale`` of them decimal."""

    precision: int
    scale: int

    def __post_init__(self) -> None:
        """Refuse a scale outside the precision."""
        if not 0 <= self.scale <= self.precision or self.precision < 1:
            raise ValueError(
                f"Digits needs 1 <= precision and 0 <= scale <= precision, not "
                f"precision={self.precision}, scale={self.scale}."
            )


class Sensitive:
    """A type whose values no schema shows or takes, such as a password hash.

    Subclass it beside ``ValueObject``: ``schema_for`` refuses a field that
    holds one, so a secret never leaves or enters through a derived schema
    unless the field is excluded::

        class PinHash(ValueObject, Sensitive):
            value: str
    """

    __slots__ = ()


@dataclass(frozen=True, slots=True)
class Encrypted:
    """``Annotated`` metadata: the field is stored encrypted, never in clear.

    Text or bytes (or a single-field value object of them)::

        class Card(AggregateRoot[CardId]):
            holder_id: CustomerId
            number: Annotated[
                str | None, Encrypted(subject="holder_id", blind_index=True)
            ]

    ``table_for`` stores it in an ``EncryptedType`` column, sealed under a
    data key from ``KEYS`` (``domainkit.contrib.keys``) and bound to its
    table, column and row. ``subject`` names the field that identifies
    the person it is about: the value is then sealed under that person's
    own key, which erasing them destroys, so the field must allow None,
    which it reads as afterwards. A field also marked ``Personal`` is
    sealed for the person its ``of`` names, unless ``subject`` says
    otherwise. ``blind_index`` adds a column of keyed hashes, so the
    field can be looked up by equality; without one, a query can only ask
    whether it is None. See ``domainkit.db.encrypted``.
    """

    subject: str | None = None
    """The field naming whose key seals it; default: its ``Personal`` marker's."""
    blind_index: bool = False
    """Whether equality lookups are kept possible, through keyed hashes."""


@dataclass(frozen=True, slots=True)
class Unique:
    """``Annotated`` metadata: no two aggregates hold the same value.

    ``table_for`` gives the column a unique constraint, so a duplicate is a
    409 ``duplicate_value`` naming the field, and ``get_or_create`` on it
    answers the one stored first. Several fields unique together go in the
    aggregate's ``Meta.unique``.
    """


@dataclass(frozen=True, slots=True)
class Indexed:
    """``Annotated`` metadata: queries look the field up; give it an index.

    Several fields indexed together go in the aggregate's ``Meta.indexes``.
    """


@dataclass(frozen=True, slots=True)
class DatabaseDefault:
    """``Annotated`` metadata: the database's default for the column (``db_default``).

    ``sql`` is an SQL expression, such as ``"0"`` or ``"CURRENT_TIMESTAMP"``.
    The aggregate's own default still fills a new aggregate; the database's
    fills rows written without the column: by another writer, and the rows
    a migration adds the column to, which ``makemigrations`` then needs no
    hand to fill.
    """

    sql: str


@dataclass(frozen=True, slots=True)
class Generated:
    """``Annotated`` metadata: the database computes the column (``GeneratedField``).

    ``sql`` is an expression of the row's other columns, such as
    ``"price * quantity"``; ``stored`` keeps it on disk (``False``: worked
    out on each read, where the database can). Rows are written without
    it, and it is read with the rest, so an aggregate sees it once loaded.
    """

    sql: str
    stored: bool = True


@dataclass(frozen=True, slots=True)
class Unversioned:
    """``Annotated`` metadata: a change of the field alone leaves the version.

    An aggregate's ``version`` counts its stored changes, and a resource's
    ``ETag`` carries it, so every reader sees a change of any field. A
    field a reader is never shown (whom a request was delivered to) is
    marked ``Annotated[UUID | None, Unversioned()]``: a write that changes
    it and no other column keeps the version, so no reader's tag moves.
    The write still checks the version, so a stale copy is refused as
    ever. A field of one column only: not money, nor encrypted.
    *New in 2.11.*
    """


@dataclass(frozen=True, slots=True)
class AggregateReference:
    """``Annotated`` metadata: the field holds another aggregate's id."""


REFERENCE: Final = AggregateReference()

type Reference[IdT] = Annotated[IdT, REFERENCE]
"""The id of another aggregate, which is referenced by id only (``Reference[XId]``)."""


@dataclass(frozen=True, slots=True)
class FieldInfo:
    """One field of a domain class, as queries and tables see it."""

    name: str
    owner: type
    """The class the field belongs to."""
    kind: type | None
    """The class of its values (of its entities, if ``many``); None if unknown."""
    nullable: bool = False
    """Whether the hint allows None."""
    metadata: tuple[object, ...] = ()
    """The ``Annotated`` metadata, such as ``MaxLength``."""
    many: bool = False
    """A collection of child entities (``list[OrderLine]``)."""
    item: type | None = None
    """The class of a tuple's items, if they are all of one (``tuple[str, ...]``)."""

    @property
    def entity(self) -> type[Entity[object]] | None:
        """The child entity class this field leads to, if it is a relation."""
        if self.kind is not None and issubclass(self.kind, Entity):
            return self.kind
        return None

    @property
    def versioned(self) -> bool:
        """Whether a change of the field moves the version (not ``Unversioned``)."""
        return self.marker(Unversioned) is None

    @property
    def reference(self) -> bool:
        """Whether the field holds another aggregate's id (``Reference[XId]``)."""
        return self.marker(AggregateReference) is not None

    @property
    def encrypted(self) -> bool:
        """Whether the field is stored encrypted (``Encrypted``)."""
        return self.marker(Encrypted) is not None

    @property
    def shown(self) -> bool:
        """Whether its value shows in ``repr``: not with ``Field(repr=False)``.

        ``Annotated[str, Field(repr=False)]`` (pydantic's ``Field``) hides a
        password as a request model hides one; a ``@use_case`` parameter so
        hinted is a command field with ``repr=False``.
        """
        return not any(
            isinstance(item, PydanticField) and item.repr is False
            for item in self.metadata
        )

    @property
    def text(self) -> bool:
        """Whether text lookups apply: the values are, or wrap, ``str``.

        Not for an encrypted field: the database holds only its ciphertext.
        """
        kind = base_type(self.kind)
        return (
            kind is not None
            and issubclass(kind, str)
            and not issubclass(kind, Enum)
            and not self.encrypted
        )

    @property
    def orderable(self) -> bool:
        """Whether values sort; a field of unknown type is assumed to.

        An encrypted field does not: its ciphertexts sort at random.
        """
        if self.encrypted:
            return False
        if self.kind is None:
            return not self.many
        kind = base_type(self.kind)
        return kind is not None and issubclass(kind, ORDERED)

    def marker[MarkerT](self, kind: type[MarkerT]) -> MarkerT | None:
        """The ``Annotated`` metadata of type ``kind``, if the field has one."""
        for item in self.metadata:
            if isinstance(item, kind):
                return item
        return None

    def coerce(self, value: object) -> object:
        """``value`` as this field holds it: checked, and wrapped if need be.

        An enum field takes a member or a member's value. A single-field
        value object field takes the object or what it wraps. A currency
        field takes a ``Currency`` or its code. Other fields take values of
        their type; an amount (``Decimal``) also takes an ``int``, and
        ``bool`` is never taken for a number. Floats and amounts must be
        finite, and datetimes aware.

        Raises:
            InvalidQuery: The value does not fit the field.
        """
        kind = self.kind
        if value is None or kind is None:
            return value
        if isinstance(value, bool) and base_type(kind) is not bool:
            raise self._refuse(kind, value)
        if isinstance(value, datetime) and kind is date:
            raise self._refuse(kind, value)
        if isinstance(value, kind):
            return self._finite(value)
        if issubclass(kind, Enum):
            try:
                return kind(value)
            except ValueError:
                raise self._refuse(kind, value) from None
        if (inner := wrapped_field(kind)) is not None:
            return cast("Callable[[object], object]", kind)(inner.coerce(value))
        if kind is Currency and isinstance(value, str):
            try:
                return currency(value)
            except MoneyError:
                raise InvalidQuery(f"{self.name} takes a known currency.") from None
        if kind is Decimal and isinstance(value, int):
            return value
        raise self._refuse(kind, value)

    def _finite(self, value: object) -> object:
        """Refuse what compares unlike anywhere else: NaN, infinity, naive times."""
        if isinstance(value, float | Decimal) and not _is_finite(value):
            raise InvalidQuery(f"{self.name} cannot be compared with {value}.")
        if isinstance(value, datetime) and value.utcoffset() is None:
            raise InvalidQuery(f"{self.name} needs a timezone-aware datetime.")
        return value

    def _refuse(self, kind: type, value: object) -> InvalidQuery:
        """The error for a value of the wrong type; the value itself stays out."""
        return InvalidQuery(
            f"{self.owner.__name__}.{self.name} holds {kind.__name__}, "
            f"not {type(value).__name__}."
        )


def _is_finite(value: float | Decimal) -> bool:
    """Whether a float or an amount is a number, and not infinite."""
    return value.is_finite() if isinstance(value, Decimal) else math.isfinite(value)


@cache
def fields_of(cls: type) -> Mapping[str, FieldInfo]:
    """The fields of the dataclass ``cls`` (an entity or aggregate), by name.

    Raises:
        TypeError: ``cls`` is not a dataclass.
    """
    if not (isinstance(cls, type) and dataclasses.is_dataclass(cls)):
        raise TypeError(f"{cls!r} is not a dataclass.")
    hints = get_type_hints(cls, include_extras=True)
    bound = type_arguments(cls)
    return {
        field.name: describe(cls, field.name, _bind(hints[field.name], bound))
        for field in dataclasses.fields(cls)
    }


def _bind(hint: object, bound: Mapping[object, object]) -> object:
    """``hint``, or what it stands for if it is a bound type parameter."""
    return bound.get(hint, hint) if isinstance(hint, TypeVar) else hint


def type_arguments(cls: type) -> dict[object, object]:
    """What each type parameter of ``cls``'s generic bases stands for.

    ``class Order(AggregateRoot[OrderId])`` binds the ``IdT`` that
    ``Entity.id`` is declared with to ``OrderId``.
    """
    bound: dict[object, object] = {}
    for klass in cls.__mro__:
        for alias in klass.__dict__.get("__orig_bases__", ()):
            origin = get_origin(alias)
            parameters = getattr(origin, "__parameters__", ())
            for parameter, argument in zip(parameters, get_args(alias), strict=False):
                bound.setdefault(parameter, bound.get(argument, argument))
    return bound


def describe(owner: type, name: str, hint: object) -> FieldInfo:
    """Describe the field ``name`` of ``owner`` from its type hint."""
    metadata, hint = _annotations(hint)
    members = list(get_args(hint)) if get_origin(hint) in {Union, UnionType} else [hint]
    nullable = NoneType in members
    kinds: list[type | None] = []
    many = False
    item: type | None = None
    for member in members:
        if member is NoneType:
            continue
        extra, member_type = _annotations(member)
        metadata += extra
        origin = get_origin(member_type)
        entities = [
            argument
            for argument in map(_supertype, get_args(member_type))
            if isinstance(argument, type) and issubclass(argument, Entity)
        ]
        if origin in COLLECTIONS and entities:
            many = True
            kinds.append(entities[0])
        elif origin is not None:
            kinds.append(origin if isinstance(origin, type) else None)
            item = _item(origin, get_args(member_type))
        elif member_type is Any or not isinstance(member_type, type):
            kinds.append(None)  # Any is a class since Python 3.11.
        else:
            kinds.append(member_type)
    kind = kinds[0] if len(kinds) == 1 else None
    item = item if kind is tuple else None
    return FieldInfo(name, owner, kind, nullable, tuple(metadata), many, item)


def _item(origin: object, arguments: tuple[object, ...]) -> type | None:
    """The class of a ``tuple[X, ...]``'s items; None for any other hint."""
    if origin is not tuple or len(arguments) != 2 or arguments[1] is not Ellipsis:
        return None
    item = _annotations(arguments[0])[1]
    return item if isinstance(item, type) and item is not Any else None


def _annotations(hint: object) -> tuple[tuple[object, ...], object]:
    """The ``Annotated`` metadata of ``hint``, and the type beneath, unaliased."""
    hint = unaliased(hint)
    if get_origin(hint) is Annotated:
        return hint.__metadata__, _supertype(hint.__origin__)  # type: ignore[attr-defined]
    return (), _supertype(hint)


def unaliased(hint: object) -> object:
    """What a ``type`` alias (``Reference[CustomerId]``) stands for; others as given."""
    while True:
        alias = hint if isinstance(hint, TypeAliasType) else get_origin(hint)
        if not isinstance(alias, TypeAliasType):
            return hint
        value: Any = alias.__value__
        hint = value[get_args(hint)] if alias.__type_params__ else value


def _supertype(hint: object) -> object:
    """The type behind ``NewType`` aliases."""
    while hasattr(hint, "__supertype__"):
        hint = hint.__supertype__
    return hint


def money_part(field: FieldInfo, name: str) -> FieldInfo | None:
    """The part ``name`` (``amount`` or ``currency``) of a money field; else None."""
    if field.kind is not Money or field.many or name not in MONEY_PARTS:
        return None
    kind = Decimal if name == "amount" else Currency
    return FieldInfo(name, Money, kind, field.nullable, field.metadata)


def wrapped_field(cls: type) -> FieldInfo | None:
    """The one field of a single-field value object; None for any other class."""
    if not issubclass(cls, ValueObject):
        return None
    fields = fields_of(cls)
    return next(iter(fields.values())) if len(fields) == 1 else None


def base_field(field: FieldInfo) -> FieldInfo:
    """The field whose ``Annotated`` metadata bounds what ``field`` holds.

    For a single-field value object, the field it wraps, followed down as
    ``base_type`` follows types (and as ``table_for`` derives the column):
    its ``MaxLength`` or ``Digits`` apply. For any other field, ``field``.
    """
    while field.kind is not None and (inner := wrapped_field(field.kind)) is not None:
        field = inner
    return field


def base_type(kind: type | None) -> type | None:
    """The type values are compared as: what single-field value objects wrap."""
    while kind is not None and (inner := wrapped_field(kind)) is not None:
        kind = inner.kind
    return kind


def primitive(value: object) -> object:
    """``value`` as a column holds it: enums by value, value objects unwrapped.

    A currency is its code.
    """
    while True:
        if isinstance(value, Enum):
            value = value.value
        elif isinstance(value, Currency):
            value = value.code
        elif isinstance(value, ValueObject) and (inner := wrapped_field(type(value))):
            value = getattr(value, inner.name)
        else:
            return value
