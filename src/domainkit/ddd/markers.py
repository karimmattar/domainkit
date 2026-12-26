"""Field markers: ``Annotated`` limits a field's values keep everywhere.

``name: Annotated[str, MaxLength(100)]`` is checked by the object itself
whenever the field is set (``domainkit.ddd._validation``), by request
schemas before a use case runs, and by the database column it makes. Each
marker says what is wrong with a value in ``problem``; None means nothing.

Plain Python, imported by the dataclass machinery, so it imports nothing
of domainkit's but ``domainkit.i18n.lazy``, which loads no settings and no
catalog. Since 3.1 a built-in marker's ``problem`` is a ``Refusal``: plain
English text, as before, that also keeps the message it was made from, so
that the API can answer it in the caller's language (user report A28).
Reading it needs no settings.
"""

import ipaddress
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Final, Protocol, runtime_checkable

from domainkit.i18n.lazy import LazyString, gettext_noop


class Refusal(str):
    """A built-in marker's problem: English text that can be said in another language.

    It is the English text (``Refusal("Use {max} or less.", max=5)`` is
    ``"Use 5 or less."``), so it compares, prints, and serializes as that
    text without settings. ``message`` and ``values`` make it again in
    another language: ``in_language(gettext)``, as the API does (since 3.1,
    user report A28).
    """

    message: str
    values: dict[str, object]

    def __new__(cls, message: str, /, **values: object) -> "Refusal":
        """The English text of ``message`` with ``values`` in its placeholders."""
        refusal = super().__new__(cls, message.format(**values))
        refusal.message = message
        refusal.values = values
        return refusal

    def __getnewargs_ex__(self) -> tuple[tuple[str], dict[str, object]]:
        """Make it again from its message and values (``pickle``, ``copy``)."""
        return (self.message,), self.values

    def in_language(self, translate: Callable[[str], str]) -> str:
        """The text with its message put through ``translate``.

        The English text when the translation names other placeholders.
        """
        try:
            return translate(self.message).format(**self.values)
        except (KeyError, IndexError, ValueError):
            return str(self)


def _said(message: str, **values: object) -> Refusal:
    """``message``, a text to translate, with ``values`` in its placeholders."""
    return Refusal(message, **values)


def _is_number(value: object) -> bool:
    """An int, Decimal, or float, but not a bool."""
    return isinstance(value, (int, Decimal, float)) and not isinstance(value, bool)


@dataclass(frozen=True, slots=True)
class MaxLength:
    """``Annotated`` metadata: text of at most ``length`` characters."""

    length: int

    def __post_init__(self) -> None:
        """Refuse lengths below one."""
        if self.length < 1:
            raise ValueError(
                f"MaxLength needs a length of at least 1, not {self.length}."
            )

    def problem(self, value: object) -> Refusal | None:
        """What is wrong with ``value``: text longer than ``length``."""
        if isinstance(value, str) and len(value) > self.length:
            return _said(
                gettext_noop("Use at most {length} characters."), length=self.length
            )
        return None


@dataclass(frozen=True, slots=True)
class MinLength:
    """``Annotated`` metadata: text of at least ``length`` characters."""

    length: int

    def __post_init__(self) -> None:
        """Refuse lengths below one."""
        if self.length < 1:
            raise ValueError(
                f"MinLength needs a length of at least 1, not {self.length}."
            )

    def problem(self, value: object) -> Refusal | None:
        """What is wrong with ``value``: text shorter than ``length``."""
        if isinstance(value, str) and len(value) < self.length:
            return _said(
                gettext_noop("Use at least {length} characters."), length=self.length
            )
        return None


@dataclass(frozen=True, slots=True)
class Pattern:
    """``Annotated`` metadata: text that matches ``regex`` from end to end.

    The API checks it with pydantic's engine, which has no look-arounds or
    back-references; write ``[0-9]`` for digits, since a class of any digit
    also matches the digits of other scripts.
    """

    regex: str

    def __post_init__(self) -> None:
        """Refuse a pattern that does not compile."""
        try:
            re.compile(self.regex)
        except re.error as exc:
            raise ValueError(f"Pattern {self.regex!r} is not a regex: {exc}.") from None

    def problem(self, value: object) -> Refusal | None:
        """What is wrong with ``value``: text that does not match, whole."""
        if isinstance(value, str) and re.fullmatch(self.regex, value) is None:
            return _said(gettext_noop("Enter a value in the expected format."))
        return None


@dataclass(frozen=True, slots=True)
class Range:
    """``Annotated`` metadata: a number from ``min`` to ``max``, both included.

    Either may be None, for no bound on that side.
    """

    min: int | Decimal | float | None = None
    max: int | Decimal | float | None = None

    def __post_init__(self) -> None:
        """Refuse an empty range, and one without a bound."""
        if self.min is None and self.max is None:
            raise ValueError("Range needs min, max, or both.")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"Range has min {self.min} above max {self.max}.")

    def problem(self, value: object) -> Refusal | None:
        """What is wrong with ``value``: a number outside the range."""
        if not _is_number(value):
            return None
        if self.min is not None and value < self.min:  # type: ignore[operator]
            return _said(gettext_noop("Use {min} or more."), min=self.min)
        if self.max is not None and value > self.max:  # type: ignore[operator]
            return _said(gettext_noop("Use {max} or less."), max=self.max)
        return None


@dataclass(frozen=True, slots=True)
class IPAddressFormat:
    """``Annotated`` metadata: an IPv4 or IPv6 address, as ``ipaddress`` reads it.

    ``version=4`` or ``6`` takes only that one.
    """

    version: int | None = None

    def __post_init__(self) -> None:
        """Refuse a version other than 4 and 6."""
        if self.version not in {None, 4, 6}:
            raise ValueError(
                f"IPAddressFormat takes version 4 or 6, not {self.version}."
            )

    def problem(self, value: object) -> Refusal | None:
        """What is wrong with ``value``: text that is no address of the version."""
        if not isinstance(value, str):
            return None
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            return _said(gettext_noop("Enter a valid IP address."))
        if self.version is not None and address.version != self.version:
            return _said(
                gettext_noop("Enter a valid IPv{version} address."),
                version=self.version,
            )
        return None


@dataclass(frozen=True, slots=True)
class Age:
    """``Annotated`` metadata: a date from ``min`` to ``max`` whole years ago.

    Read against today's date (``domainkit.clock``) as the field is set,
    never as it is stored: a date of birth set at 14 is not refused once
    its owner turns 121, nor is a row loaded judged again (since 2.16,
    user report A28). Either bound may be None. Request schemas and columns
    leave it alone: a date is a date to them.
    """

    min: int | None = None
    max: int | None = None

    def __post_init__(self) -> None:
        """Refuse an empty range, a negative bound, and one without a bound."""
        if self.min is None and self.max is None:
            raise ValueError("Age needs min, max, or both.")
        if any(bound is not None and bound < 0 for bound in (self.min, self.max)):
            raise ValueError("Age takes bounds of 0 or more.")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"Age has min {self.min} above max {self.max}.")

    def problem(self, value: object) -> Refusal | None:
        """What is wrong with ``value``: a date outside the ages, or ahead."""
        if not isinstance(value, date) or isinstance(value, datetime):
            return None
        from domainkit.clock import today  # Imported late: see the module.

        years = age_on(value, today())
        if years < 0:
            return _said(gettext_noop("Enter a date that has passed."))
        if self.min is not None and years < self.min:
            return _said(
                gettext_noop("Enter a date at least {years} years ago."), years=self.min
            )
        if self.max is not None and years > self.max:
            return _said(
                gettext_noop("Enter a date at most {years} years ago."), years=self.max
            )
        return None


def age_on(born: date, day: date) -> int:
    """The whole years from ``born`` to ``day``; negative when ``born`` is later.

    Born on 29 February, a person turns a year older on 1 March of a
    year that has no 29 February.
    """
    years = day.year - born.year
    return years - 1 if (day.month, day.day) < (born.month, born.day) else years


@dataclass(frozen=True, slots=True)
class OneOf:
    """``Annotated`` metadata: one of ``choices``, or of what ``choices()`` gives.

    A callable is read each time a value is judged, so a choice a setting
    holds follows the setting (since 2.16, user report A28)::

        language: Annotated[
            str, OneOf(lambda: [code for code, _ in settings.LANGUAGES])
        ]

    Request schemas and columns leave it alone.
    """

    choices: Iterable[object] | Callable[[], Iterable[object]]

    def __post_init__(self) -> None:
        """Keep fixed choices as a tuple; refuse none."""
        if not callable(self.choices):
            fixed = tuple(self.choices)
            if not fixed:
                raise ValueError("OneOf needs at least one choice.")
            object.__setattr__(self, "choices", fixed)

    def allowed(self) -> tuple[object, ...]:
        """The choices, read now."""
        found = self.choices() if callable(self.choices) else self.choices
        return tuple(found)

    def problem(self, value: object) -> Refusal | None:
        """What is wrong with ``value``: it is not one of the choices."""
        if value in self.allowed():
            return None
        return _said(gettext_noop("Choose one of the values offered."))


@runtime_checkable
class Marker(Protocol):
    """What makes ``Annotated`` metadata a marker: a ``problem`` method.

    A project's own marker is checked as the built-in ones are, whenever
    its field is set (since 2.16, user report A28): ``problem`` says what
    is wrong with a value, or None. Request schemas and columns read only
    the built-in markers they know.
    """

    def problem(self, value: object) -> str | LazyString | None:
        """What is wrong with ``value``; None when nothing is."""


MARKERS: tuple[type, ...] = (
    MaxLength,
    MinLength,
    Pattern,
    Range,
    IPAddressFormat,
    Age,
    OneOf,
)
"""The built-in markers; any other object with ``problem`` is one too (``Marker``)."""


def is_marker(metadata: object) -> bool:
    """Whether ``metadata``, an ``Annotated`` argument, is a marker an object checks.

    A built-in one, or an instance (never a class) with a ``problem`` method.
    """
    return isinstance(metadata, MARKERS) or (
        not isinstance(metadata, type) and isinstance(metadata, Marker)
    )


EMAIL_PATTERN: Final = r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+"
"""A local part, an ``@``, and a domain of two labels or more: what an address
needs to be deliverable at all; whether it is, only sending to it shows."""
URL_PATTERN: Final = r"https?://[^\s/?#@]+(?::[0-9]+)?(?:[/?#][^\s]*)?"
"""``http`` or ``https``, a host, and an optional port, path, query, and fragment."""
SLUG_PATTERN: Final = r"[-a-zA-Z0-9_]+"
"""Letters of the Latin alphabet, digits, hyphens, and underscores."""

Email = Annotated[str, MaxLength(254), Pattern(EMAIL_PATTERN)]
"""An email address (Django's ``EmailField``): at most 254 characters."""
URL = Annotated[str, MaxLength(2048), Pattern(URL_PATTERN)]
"""An ``http`` or ``https`` address (Django's ``URLField``): at most 2,048
characters."""
Slug = Annotated[str, MaxLength(50), Pattern(SLUG_PATTERN)]
"""A slug (Django's ``SlugField``): at most 50 characters."""
IPAddress = Annotated[str, MaxLength(45), IPAddressFormat()]
"""An IPv4 or IPv6 address (Django's ``GenericIPAddressField``)."""
