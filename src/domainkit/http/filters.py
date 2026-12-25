"""Filters, ordering, and search from the query string (django-filter's FilterSet).

A ``FilterSet`` names, per field, the lookups clients may use, and turns
the query string into a ``Selection``::

    class OrderFilters(FilterSet):
        model = Order
        status = Filter("exact", "in")
        total = Filter("gte", "lte")
        customer = Filter("icontains", field="customer_name")
        ordering_fields = ("placed_at", "total")
        default_ordering = ("-placed_at",)
        search_fields = ("customer_name", "reference")

    @router.get("/orders")
    async def list_orders(filters: Annotated[OrderFilters, Depends()], ...):
        query = filters.query()

``?status=open&total__gte=10&ordering=-placed_at&search=acme`` then means
``status == open``, ``total >= 10``, newest first, and every word of the
search in one of the search fields. ``__in`` and ``ordering`` repeat:
``?status__in=open&status__in=paid``.

``search_through`` searches what a field refers to, in another aggregate
or domain: ``{"user_id": users_named}`` asks ``users_named(word, limit)``
for the ids of at most ``max_reference_matches`` users each word names,
and keeps the rows whose ``user_id`` is one of them (ADR 0170).
``EveryWord(users_named)`` asks ``users_named(words, limit)`` with every
word at once too, so two common words find the rows whose user holds
both, though each word alone names more users than the bound (ADR 0177).

A filter of a money field (``domainkit.money.Money``) compares amounts,
and brings a ``<name>_currency`` parameter: amounts compare only within a
currency, so ``?total__gte=10.00&total_currency=USD`` means totals in USD
of at least 10.00, and an amount without the currency is refused.
``?total_currency=USD`` alone keeps the totals in USD.

Parameters are typed from the model's fields, so OpenAPI lists each with
its type (and an enum's values), and FastAPI answers a value of the wrong
type, or out of the field's bounds (an amount past its ``Digits``), with
422 ``validation_error``. What FastAPI cannot see (an unknown
lookup such as ``total__regex``, a filter given twice, a repeated ordering
field, or more conditions, values, or search words than the bounds allow)
is refused with 422 ``invalid_filter``. Values only ever reach SQL as bound
parameters.
"""

import inspect
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from datetime import datetime
from decimal import Decimal
from enum import Enum
from inspect import Parameter, Signature
from itertools import islice
from typing import Annotated, Any, ClassVar, Final, Literal, cast

from fastapi import Depends, Request, status
from fastapi import Query as QueryParameter
from pydantic import AwareDatetime, Field

from domainkit.ddd.exceptions import DomainError
from domainkit.ddd.fields import (
    Digits,
    FieldInfo,
    InvalidQuery,
    base_field,
    base_type,
)
from domainkit.ddd.query import (
    ORDERING_LOOKUPS,
    PATTERN_LOOKUPS,
    TEXT_LOOKUPS,
    And,
    Criteria,
    F,
    Lookup,
    Or,
    Ordering,
    Referenced,
    Selection,
    Within,
    resolve,
    total_ordering,
)
from domainkit.http.errors import APIError
from domainkit.http.pagination import (
    MAX_CURSOR_LENGTH,
    cursor_length,
    longest_ordering,
)
from domainkit.money import Currency, Money

SEPARATOR: Final = "__"
"""Between a field and its lookup: ``total__gte``."""
CURRENCY: Final = "_currency"
"""After a money filter's name, its currency's parameter: ``total_currency``."""
ORDERING: Final = "ordering"
SEARCH: Final = "search"
REQUEST: Final = "_request"
THROUGH: Final = "_through"
"""The parameter that takes what ``search_through`` found, by word and field."""
ID: Final = "id"
_INT64: Final = 2**63
_ANY_AMOUNT: Final = Digits(80, 40)
"""The bounds of amounts filtered on a field without ``Digits``: 40 digits
either side of the point, as in cursors; past any column's, with no
exponent that costs the database anything."""
_DESCRIPTIONS: Final = {
    Lookup.EXACT: "is this",
    Lookup.IEXACT: "is this, ignoring case",
    Lookup.CONTAINS: "contains this",
    Lookup.ICONTAINS: "contains this, ignoring case",
    Lookup.STARTSWITH: "starts with this",
    Lookup.ISTARTSWITH: "starts with this, ignoring case",
    Lookup.ENDSWITH: "ends with this",
    Lookup.IENDSWITH: "ends with this, ignoring case",
    Lookup.GT: "is greater than this",
    Lookup.GTE: "is at least this",
    Lookup.LT: "is less than this",
    Lookup.LTE: "is at most this",
    Lookup.IN: "is one of these",
    Lookup.ISNULL: "is missing (true) or present (false)",
    Lookup.SEARCH: "has every one of these words",
}


class InvalidFilter(APIError):
    """The query string asks for a filter the endpoint does not offer."""

    def __init__(self, detail: str) -> None:
        """Answer with 422 and the ``invalid_filter`` code."""
        super().__init__(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail, code="invalid_filter"
        )


type Finder = Callable[[str, int], Awaitable[Iterable[object]] | Iterable[object]]
"""What ``search_through`` asks: the ids of at most ``limit`` rows a word names."""
type WordsFinder = Callable[
    [tuple[str, ...], int], Awaitable[Iterable[object]] | Iterable[object]
]
"""What ``EveryWord`` asks: the ids of at most ``limit`` rows the words name."""
type Found = Mapping[str, Mapping[str, tuple[object, ...]]]
"""The ids each search word names through each field (``FilterSet.through``),
and those every word names together, under the words joined by spaces."""


class EveryWord:
    """A ``search_through`` finder asked with every word of a search at once.

    ``search_through = {"user_id": EveryWord(users_named)}``:
    ``users_named(words, limit)``, async or not, returns the ids of at most
    ``limit`` rows that hold every one of ``words`` (all of them, or the
    phrase they make, as the finder searches). It is asked with each word
    alone, as a plain finder is, and, for two words or more, with all of
    them where one alone named ``limit`` rows (some may have been left
    out): a row whose field is among those ids matches the whole search.
    So "ada lovelace" finds Ada Lovelace's rows though "ada" and
    "lovelace" each name more users than the bound (ADR 0177).
    """

    def __init__(self, finder: WordsFinder) -> None:
        """Ask ``finder`` with the words of a search.

        Raises:
            TypeError: ``finder`` cannot be called.
        """
        if not callable(finder):
            raise TypeError(
                "EveryWord takes a function of the words and a limit that "
                "returns the ids the words name."
            )
        self.finder = finder

    def __call__(
        self, words: tuple[str, ...], limit: int
    ) -> Awaitable[Iterable[object]] | Iterable[object]:
        """The ids of at most ``limit`` rows that hold every one of ``words``."""
        return self.finder(words, limit)


class Filter:
    """One filtered field of a ``FilterSet`` and the lookups it allows.

    The field defaults to the attribute's name; ``field`` names another, or
    a child entity's (``"lines.sku"``). ``exact`` is the bare parameter
    (``?status=open``); every other lookup is ``<name>__<lookup>``.
    ``range`` is not offered: use ``gte`` and ``lte``.

    ``referenced=("contract_id", Contract)`` (since 2.12) filters a field
    of the aggregate a ``Reference`` names, not of the set's model:
    ``Filter("exact", field="status", referenced=("contract_id",
    Contract))`` keeps the rows whose contract's status is the one given,
    as ``Referenced("contract_id", Contract, F("status") == value)``, one
    ``EXISTS`` in SQL. The reference may be a child entity's
    (``"lines.product_id"``); the field is typed from the referenced
    aggregate. A row that references none meets no such filter.

    ``when={False: ~F("status").in_(ENDED), True: F("status").in_(ENDED)}``
    (since 2.16, user report D2) makes a ``true``/``false`` parameter that
    stands for a condition of its own, not a lookup of one field:
    ``?ended=false`` keeps the rows ``when[False]`` meets. With
    ``referenced``, the conditions are the referenced aggregate's, as
    ``Referenced(reference, model, when[value])``; a value ``when`` does
    not name is refused. ``field`` is then only the parameter's
    description.
    """

    def __init__(
        self,
        *lookups: Lookup | str,
        field: str | None = None,
        max_length: int = 200,
        referenced: tuple[str, type] | None = None,
        when: Mapping[bool, Criteria] | None = None,
    ) -> None:
        """Allow ``lookups`` (default: ``exact``) on ``field``.

        ``max_length`` bounds text values. ``referenced`` is a
        ``Reference`` field of the set's model and the aggregate it names,
        whose ``field`` is filtered. ``when`` maps ``True``, ``False``, or
        both to the conditions they stand for.

        Raises:
            ValueError: A lookup cannot be offered, or ``when`` is empty,
                names a key that is not a ``bool``, or comes with a lookup
                other than ``exact``.
        """
        self.lookups = tuple(
            dict.fromkeys(Lookup(each) for each in lookups or ("exact",))
        )
        if Lookup.RANGE in self.lookups:
            raise ValueError("Offer gte and lte instead of range.")
        if Lookup.WITHIN in self.lookups:
            raise ValueError(
                "within takes a point and a distance: filter by it in the view."
            )
        if Lookup.HOLDS in self.lookups:
            raise ValueError("holds is offered in code: filter by it in the view.")
        if PATTERN_LOOKUPS & set(self.lookups):
            raise ValueError(
                "regex and iregex are not offered over HTTP: a caller's pattern "
                "can take exponential time. Offer icontains, or match in code."
            )
        if when is not None:
            if not when or not all(type(key) is bool for key in when):
                raise ValueError("when maps True, False, or both to conditions.")
            if self.lookups != (Lookup.EXACT,):
                raise ValueError("A filter with when takes the exact lookup alone.")
        self.field = field
        self.max_length = max_length
        self.referenced = referenced
        self.when = dict(when) if when is not None else None
        self.name = ""

    def __set_name__(self, owner: type, name: str) -> None:
        """Take the attribute's name, and the field's if none was given."""
        self.name = name
        self.field = self.field or name

    def parameter(self, lookup: Lookup) -> str:
        """The query parameter of ``lookup``: ``total`` or ``total__gte``."""
        return (
            self.name if lookup is Lookup.EXACT else f"{self.name}{SEPARATOR}{lookup}"
        )


class FilterSet:
    """Declarative filters, ordering, and search for one aggregate's listing.

    Subclasses set ``model`` and declare ``Filter`` attributes, and may set
    the class variables below. Used as a FastAPI dependency
    (``Annotated[MyFilters, Depends()]``), the class reads its parameters
    from the query string; ``query()`` and ``criteria`` give the result.
    """

    model: ClassVar[type]
    ordering_fields: ClassVar[tuple[str, ...]] = ()
    """Fields clients may order by, each ascending or descending."""
    default_ordering: ClassVar[tuple[str, ...]] = ()
    """The ordering without ``?ordering=`` (``"-placed_at"``); the id ends every one."""
    search_fields: ClassVar[tuple[str, ...]] = ()
    """Text fields ``?search=`` looks in (case-insensitively)."""
    search_through: ClassVar[Mapping[str, Finder | EveryWord]] = {}
    """Fields that refer to other rows, and how to find the ones a word names.

    ``{"user_id": users_named}``: ``users_named(word, limit)``, async or
    not, returns the ids of at most ``limit`` users the word names (in
    their own fields, indexed there); a row matches the word when its
    ``user_id`` is one of them. Index the field: it is read with ``in``.
    ``EveryWord(users_named)`` asks with every word at once too.
    """
    max_reference_matches: ClassVar[int] = 100
    """The most ids one search word names through one field; the rest are left out."""
    max_conditions: ClassVar[int] = 10
    """The most filters and search words one request may combine."""
    max_values: ClassVar[int] = 50
    """The most values an ``__in`` filter may list."""
    max_search_length: ClassVar[int] = 100
    max_search_words: ClassVar[int] = 5
    max_ordering: ClassVar[int] = 3
    """The most fields one ``?ordering=`` may name."""

    filters: ClassVar[Mapping[str, tuple[Filter, Lookup, FieldInfo]]] = {}
    """Every query parameter, with its filter, lookup, and field."""
    currencies: ClassVar[Mapping[str, str]] = {}
    """The currency parameter of each money filter, by the filter's name."""

    def __init_subclass__(cls) -> None:
        """Check the declarations against the model and build the parameters."""
        super().__init_subclass__()
        if not hasattr(cls, "model"):
            return
        declared = [
            value
            for klass in reversed(cls.__mro__)
            for value in vars(klass).values()
            if isinstance(value, Filter)
        ]
        cls.filters = {
            each.parameter(lookup): (each, lookup, _checked(cls.model, each, lookup))
            for each in declared
            for lookup in each.lookups
        }
        cls.currencies = _currency_parameters(cls, declared)
        if taken := {ORDERING, SEARCH, REQUEST, THROUGH} & set(cls.filters):
            names = ", ".join(sorted(taken))
            raise TypeError(f"{cls.__name__}: {names} cannot name a filter.")
        for name in (*cls.ordering_fields, *_fields(cls.default_ordering)):
            _orderable(cls.model, name)
        _check_cursors(cls)
        for name in cls.search_fields:
            if not resolve(cls.model, name)[-1].text:
                raise TypeError(f"{cls.__name__}: {name} is not text to search.")
        for name, finder in cls.search_through.items():
            resolve(cls.model, name)
            if not callable(finder):
                raise TypeError(
                    f"{cls.__name__}: search_through[{name!r}] finds the ids a "
                    "word names; give a function of the word and a limit."
                )
        if cls.max_reference_matches < 1:
            raise TypeError(f"{cls.__name__}: max_reference_matches is at least 1.")
        setattr(cls, "__signature__", Signature(_parameters(cls)))  # noqa: B010 - not a declared attribute.

    def __init__(
        self,
        _request: Request | None = None,
        _through: Found | None = None,
        **values: Any,  # noqa: ANN401 - each parameter's type.
    ) -> None:
        """Take the parameters FastAPI parsed; refuse what it cannot check.

        ``_through`` is what ``through`` found for the search: FastAPI
        passes it; a set built by hand searches only its own fields
        without it.

        Raises:
            InvalidFilter: An unknown or repeated filter, a repeated ordering
                field, or more conditions or search words than allowed.
        """
        if _request is not None:
            self._check_names(_request)
        self.found: Found = _through or {}
        """The ids each search word named through ``search_through``, by the
        word in lowercase."""
        given = {name: value for name, value in values.items() if value is not None}
        ordering: list[str] = list(given.pop(ORDERING, ()))
        search: str = given.pop(SEARCH, "")
        words = search.split()
        self._check_bounds(len(given), len(words), ordering)
        unknown = set(given) - set(self.filters)
        if unknown:
            from domainkit.utils.text import did_you_mean

            names = (
                name + did_you_mean(name, self.filters) for name in sorted(unknown)
            )
            raise InvalidFilter(f"Unknown filter: {', '.join(names)}.")
        self.values = given
        self.search = words
        self.ordering = tuple(
            Ordering.parse(item) for item in ordering or self.default_ordering
        )
        self.criteria = self._criteria()

    def query(self, **options: Any) -> Selection:  # noqa: ANN401 - Selection's keywords.
        """The query: the criteria and the ordering, plus ``options`` (``limit=``)."""
        return Selection(self.criteria, ordering=self.ordering, **options)

    @classmethod
    async def through(cls, search: str | None) -> Found:
        """The ids each word of ``search`` names through ``search_through``.

        Each finder is asked once per distinct word, whatever its case, for
        at most ``max_reference_matches`` ids: what it answers past that is
        left out, unread. An ``EveryWord`` finder is asked once more, with
        every distinct word, where two or more were given and one alone
        named that many. A search the set would refuse (too long, too many
        words) asks nothing; over HTTP, neither does a query string it
        refuses (an unknown lookup, too many conditions). The answer is
        keyed by each word in lowercase, and the words together by those
        keys joined by spaces.
        """
        if not cls.search_through or not search:
            return {}
        words = search.split()
        if len(search) > cls.max_search_length or len(words) > cls.max_search_words:
            return {}
        limit = cls.max_reference_matches
        distinct: dict[str, str] = {}
        for word in words:
            distinct.setdefault(word.lower(), word)
        found: dict[str, dict[str, tuple[object, ...]]] = {}
        cut: set[str] = set()
        for key, word in distinct.items():
            for name, finder in cls.search_through.items():
                ids = await _asked(finder, (word,), limit)
                found.setdefault(key, {})[name] = ids
                if len(ids) == limit:
                    cut.add(name)
        together = {
            name: finder
            for name, finder in cls.search_through.items()
            if isinstance(finder, EveryWord) and name in cut
        }
        if len(distinct) > 1 and together:
            asked = tuple(distinct.values())
            found[_together(distinct)] = {
                name: await _asked(finder, asked, limit)
                for name, finder in together.items()
            }
        return found

    @classmethod
    def _check_bounds(cls, conditions: int, words: int, ordering: list[str]) -> None:
        """Refuse more search words or conditions than allowed, or an ordering twice.

        Raises:
            InvalidFilter: One of them.
        """
        if words > cls.max_search_words:
            raise InvalidFilter(f"Search for at most {cls.max_search_words} words.")
        if conditions + words > cls.max_conditions:
            raise InvalidFilter(f"Combine at most {cls.max_conditions} filters.")
        if len({item.removeprefix("-") for item in ordering}) != len(ordering):
            raise InvalidFilter("Name each field once in the ordering.")

    @classmethod
    async def _through_accepted(cls, request: Request) -> Found:
        """``through`` the search of a query string the set accepts.

        The finders run only once the names and the bounds are checked.

        Raises:
            InvalidFilter: The set refuses the query string.
        """
        cls._check_names(request)
        parameters = request.query_params
        search = parameters.get(SEARCH) or ""
        given = {name for name in parameters if name in cls.filters}
        cls._check_bounds(len(given), len(search.split()), parameters.getlist(ORDERING))
        return await cls.through(search)

    def _criteria(self) -> Criteria | None:
        """The conditions the parameters and search words ask for.

        Raises:
            InvalidFilter: A value does not fit its field (a value object
                refused it, say).
        """
        priced = {
            each.name
            for each, lookup, field in map(self.filters.__getitem__, self.values)
            if field.kind is Money and lookup is not Lookup.ISNULL
        }
        compared = {self.currencies[name] for name in priced}
        parts: list[Criteria] = []
        amounts: dict[Filter, list[tuple[Lookup, object]]] = {}
        for name, value in self.values.items():
            each, lookup, field = self.filters[name]
            argument = tuple(value) if lookup is Lookup.IN else value
            if field.kind is Money and lookup is not Lookup.ISNULL:
                amounts.setdefault(each, []).append((lookup, argument))
            elif name not in compared:
                condition: Criteria
                if each.when is not None:
                    if value not in each.when:
                        allowed = " or ".join(
                            str(key).lower() for key in sorted(each.when)
                        )
                        raise InvalidFilter(f"{name} takes {allowed}.")
                    condition = each.when[value]
                else:
                    condition = F(each.field or name).lookup(lookup, argument)
                if each.referenced is not None:
                    reference, model = each.referenced
                    condition = Referenced(reference, model, condition)
                parts.append(condition)
        parts.extend(self._money(each, given) for each, given in amounts.items())
        if self.search:
            parts.extend(self._search())
        if not parts:
            return None
        criteria = And.of(*parts)
        try:
            criteria.bind(self.model)
        except (InvalidQuery, DomainError) as exc:  # Their messages hold no values.
            raise InvalidFilter(
                f"A filter value does not fit its field: {exc}"
            ) from exc
        except (ValueError, TypeError) as exc:  # A value object's; it may quote one.
            raise InvalidFilter("A filter value does not fit its field.") from exc
        return criteria

    def _search(self) -> list[Criteria]:
        """Rows that hold every search word, each as ``_searched`` finds it.

        Or, with two words or more, rows whose field is among the ids an
        ``EveryWord`` finder gave for the words together.
        """
        each = [self._searched(word) for word in self.search]
        distinct = dict.fromkeys(word.lower() for word in self.search)
        named = self.found.get(_together(distinct), {}) if len(distinct) > 1 else {}
        together = [F(name).in_(ids) for name, ids in named.items() if ids]
        return [Or.of(And.of(*each), *together)] if together else each

    def _searched(self, word: str) -> Criteria:
        """Rows that hold ``word`` in a search field, or refer to a row it names."""
        named = self.found.get(word.lower(), {})
        alternatives = [
            *(F(name).icontains(word) for name in self.search_fields),
            *(F(name).in_(ids) for name, ids in named.items() if ids),
        ]
        return Or.of(*alternatives) if alternatives else F(ID).in_(())

    def _money(self, each: Filter, amounts: list[tuple[Lookup, object]]) -> Criteria:
        """The amounts given to the money filter ``each``, in its currency.

        The currency and the amounts are those of one value: through child
        entities, of one child (``Within``), so no amount is compared under
        another child's currency.

        Raises:
            InvalidFilter: The currency is not given.
        """
        currency = self.currencies[each.name]
        if currency not in self.values:
            raise InvalidFilter(
                f"Give {currency} with an amount of {each.name}: amounts compare "
                "only within a currency."
            )
        relation, _, leaf = (each.field or each.name).rpartition(".")
        criteria = And.of(
            F(f"{leaf}.currency") == self.values[currency],
            *(F(f"{leaf}.amount").lookup(*given) for given in amounts),
        )
        return Within(relation, criteria) if relation else criteria

    @classmethod
    def _check_names(cls, request: Request) -> None:
        """Refuse lookups this set does not offer, and filters given twice.

        Messages name only the filters the set declares, never what the
        client sent. Other parameters are left alone, ``x__y`` too, whether
        or not the model has a field ``x``: answers tell nothing of the
        fields the set does not filter.
        """
        offered: dict[str, list[str]] = {}
        for name in cls.filters:
            offered.setdefault(name.partition(SEPARATOR)[0], []).append(name)
        for name in request.query_params:
            base, separator, _ = name.partition(SEPARATOR)
            if name in cls.filters:
                if len(request.query_params.getlist(name)) > 1 and not name.endswith(
                    f"{SEPARATOR}{Lookup.IN}"
                ):
                    raise InvalidFilter(f"Give the {name} filter once.")
            elif separator and base in offered:
                raise InvalidFilter(
                    f"Unknown lookup on {base}; it offers {', '.join(offered[base])}."
                )


async def _asked(
    finder: Finder | EveryWord, words: tuple[str, ...], limit: int
) -> tuple[object, ...]:
    """The ids ``finder`` names for ``words``, at most ``limit``, each once.

    ``EveryWord`` takes the words; a plain finder, the one word.
    """
    answer = (
        finder(words, limit)
        if isinstance(finder, EveryWord)
        else finder(words[0], limit)
    )
    ids = await answer if inspect.isawaitable(answer) else answer
    return tuple(islice(_unique(ids), limit))


def _together(words: Iterable[str]) -> str:
    """The key of what the words (in lowercase) name together: joined by spaces."""
    return " ".join(words)


def _unique(ids: Iterable[object]) -> Iterator[object]:
    """``ids`` without repeats, as they come: a bound cuts it after reading no more."""
    seen: set[object] = set()
    for each in ids:
        if each not in seen:
            seen.add(each)
            yield each


def _currency_parameters(
    cls: type[FilterSet], declared: list[Filter]
) -> dict[str, str]:
    """Add the ``<name>_currency`` parameter of each money filter to ``cls.filters``.

    Raises:
        TypeError: A filter of the set already has that name.
    """
    currencies: dict[str, str] = {}
    filters = dict(cls.filters)
    money = [
        each
        for each in declared
        if filters[each.parameter(each.lookups[0])][2].kind is Money
    ]
    for each in money:
        name = f"{each.name}{CURRENCY}"
        if name in filters:
            raise TypeError(
                f"{cls.__name__}: {name} is the currency of the money filter "
                f"{each.name}; name the other filter otherwise."
            )
        path = f"{each.field}.currency"
        *_, part = resolve(cls.model, path)
        filters[name] = (Filter(field=path, max_length=8), Lookup.EXACT, part)
        currencies[each.name] = name
    cls.filters = filters
    return currencies


def _checked(model: type, each: Filter, lookup: Lookup) -> FieldInfo:
    """The field ``each`` filters, if ``lookup`` applies to it.

    The field is the referenced aggregate's, given ``referenced``.

    Raises:
        TypeError: It does not, or ``referenced`` names no ``Reference``,
            or a money field: amounts compare within a currency on the
            set's own model alone.
    """
    if each.referenced is not None:
        model = _referenced(model, each)
    if each.when is not None:
        for condition in each.when.values():
            try:
                condition.bind(model)
            except InvalidQuery as exc:  # UnknownField too.
                raise TypeError(f"{each.name}: {exc}") from None
        return FieldInfo(each.name, model, bool)
    field = resolve(model, each.field or each.name)[-1]
    if each.referenced is not None and field.kind is Money:
        raise TypeError(
            f"{each.name}: a money field is filtered on the set's own model, "
            "with its currency."
        )
    if lookup in TEXT_LOOKUPS and not field.text:
        raise TypeError(f"{each.name}: {lookup} needs a text field.")
    if lookup in ORDERING_LOOKUPS and not field.orderable:
        raise TypeError(f"{each.name}: {lookup} needs a field whose values sort.")
    return field


def _referenced(model: type, each: Filter) -> type:
    """The aggregate ``each.referenced`` names, through a ``Reference`` of ``model``.

    Raises:
        TypeError: It is not one.
    """
    reference, target = cast("tuple[str, type]", each.referenced)
    if not resolve(model, reference)[-1].reference:
        raise TypeError(
            f"{each.name}: {reference} is not a Reference to filter through."
        )
    return target


def _orderable(model: type, name: str) -> None:
    """Refuse an ordering field that does not exist or does not sort."""
    Ordering(name).bind(model)


def _check_cursors(cls: type[FilterSet]) -> None:
    """Refuse orderings whose cursors could be longer than ``MAX_CURSOR_LENGTH``.

    The default ordering is checked, and the longest one clients may ask
    for: the ``max_ordering`` fields of ``ordering_fields`` whose cursors
    take most room. A field must have a bound in a cursor (``MaxLength`` on
    text), so a page can always tell clients where the next one starts.

    Raises:
        TypeError: A field has no bound, or a cursor could be too long.
    """
    try:
        orderings = (
            tuple(Ordering.parse(item) for item in cls.default_ordering),
            longest_ordering(cls.ordering_fields, cls.model, cls.max_ordering),
        )
        lengths = [(each, cursor_length(each, cls.model)) for each in orderings]
    except TypeError as exc:
        raise TypeError(f"{cls.__name__}: {exc}") from None
    for ordering, length in lengths:
        if length > MAX_CURSOR_LENGTH:
            raise TypeError(
                f"{cls.__name__}: a cursor for the ordering "
                f"{','.join(map(str, total_ordering(ordering)))} can take {length} "
                f"characters, more than MAX_CURSOR_LENGTH ({MAX_CURSOR_LENGTH}): "
                "lower its text fields' MaxLength, or max_ordering."
            )


def _fields(ordering: Iterable[str]) -> list[str]:
    """The field names of ``"-placed_at"``-style orderings."""
    return [item.removeprefix("-") for item in ordering]


def _parameters(cls: type[FilterSet]) -> list[Parameter]:
    """FastAPI's view of the set: one typed query parameter per filter."""
    parameters = [
        Parameter(REQUEST, Parameter.POSITIONAL_OR_KEYWORD, annotation=Request)
    ]
    for name, (each, lookup, field) in cls.filters.items():
        parameters.append(
            Parameter(
                name,
                Parameter.KEYWORD_ONLY,
                default=None,
                annotation=_annotation(cls, each, lookup, field),
            )
        )
    if cls.ordering_fields:
        choices = tuple(
            f"{sign}{name}" for name in cls.ordering_fields for sign in ("", "-")
        )
        parameters.append(
            Parameter(
                ORDERING,
                Parameter.KEYWORD_ONLY,
                default=None,
                annotation=Annotated[
                    list[Literal[choices]] | None,  # type: ignore[valid-type]
                    QueryParameter(
                        max_length=cls.max_ordering,
                        description="Order by these fields; - for descending.",
                    ),
                ],
            )
        )
    searched = (
        *cls.search_fields,
        *(f"what {name} refers to" for name in cls.search_through),
    )
    if searched:
        parameters.append(
            Parameter(
                SEARCH,
                Parameter.KEYWORD_ONLY,
                default=None,
                annotation=Annotated[
                    str | None,
                    QueryParameter(
                        max_length=cls.max_search_length,
                        description=(
                            f"Words to find in {', '.join(searched)}, ignoring case."
                        ),
                    ),
                ],
            )
        )
    if cls.search_through:

        async def through(request: Request) -> Found:
            return await cls._through_accepted(request)

        parameters.append(
            Parameter(
                THROUGH,
                Parameter.KEYWORD_ONLY,
                default=None,
                annotation=Annotated[object, Depends(through)],
            )
        )
    return parameters


def _annotation(
    cls: type[FilterSet], each: Filter, lookup: Lookup, field: FieldInfo
) -> object:
    """The typed, documented annotation of one filter parameter."""
    description = f"Only items whose {each.field} {_DESCRIPTIONS[lookup]}."
    if lookup is Lookup.ISNULL:
        return Annotated[bool | None, QueryParameter(description=description)]
    kind: Any = str if lookup in TEXT_LOOKUPS else _value_type(field)
    if kind is str:
        kind = Annotated[str, Field(max_length=each.max_length)]
    elif kind is int:  # What a 64-bit column holds.
        kind = Annotated[int, Field(ge=-_INT64, lt=_INT64)]
    elif kind is Decimal:  # What the column holds: 1e999999999 is no amount.
        digits = base_field(field).marker(Digits) or _ANY_AMOUNT
        kind = Annotated[
            Decimal,
            Field(max_digits=digits.precision, decimal_places=digits.scale),
        ]
    if lookup is Lookup.IN:
        return Annotated[
            list[kind] | None,
            QueryParameter(max_length=cls.max_values, description=description),
        ]
    return Annotated[kind | None, QueryParameter(description=description)]


def _value_type(field: FieldInfo) -> object:
    """The type a parameter for ``field`` parses: an enum, or what a value wraps."""
    kind = field.kind
    if kind is not None and not issubclass(kind, Enum):
        kind = base_type(kind)
    if kind is Money:  # Its amount: the currency has a parameter of its own.
        return Decimal
    if kind is None or kind is Currency:  # A currency's code, which the field checks.
        return str
    if kind is datetime:
        return AwareDatetime
    return kind
