"""How long a domain keeps its rows: ``Retention`` policies on ``DomainConfig``.

And what of a person a domain keeps when the rest of them is erased
(``Retained``, since 2.11).
"""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Final

type PurgeRow = Callable[[Any], Awaitable[bool | None]]
"""A domain's own purge of one row, given its primary key (a tuple if composite).

It answers False for a row it leaves, which is then not counted purged.
"""

type DueRows = Callable[[Any], Any]
"""What else a row must hold to be purged: given the table, a SQL condition."""

_TEXT: Final = re.compile(r"[^\x00-\x1f\x7f]{1,255}")


@dataclass(frozen=True, slots=True)
class Retention:
    """How long rows of one table, or one aggregate's personal data, are kept.

    Declare policies on the domain's configuration; ``manage.py privacy
    purge`` applies them::

        class ClinicConfig(DomainConfig):
            retention = (
                Retention(
                    table="clinic_access_log",
                    field="accessed_at",
                    keep=timedelta(days=90),
                ),
                Retention(
                    aggregate=Visit,
                    field="visited_at",
                    keep=timedelta(days=3650),
                    erase=True,
                ),
            )

    A table's rows older than ``keep`` (by ``field``, a ``UTCDateTime`` or
    ``Date`` column) are deleted. With ``erase``, an aggregate's rows are
    kept and their ``Personal`` fields erased instead, through units of
    work, as ``privacy erase`` does; every such field must be optional.

    Without ``keep`` (since 2.11), ``field`` holds each row's own end: a
    row goes once that moment (or day) is past, so a row's span may hang
    on how it ended (a contract completed, kept 15 years; one never
    signed, 180 days), computed as it ends. ``purge`` (since 2.11) is the
    domain's own purge of one row, in place of deleting it: it is given
    the row's primary key, and does what purging it takes (destroys its
    key, appends to a register, lets its files go), in its own
    transactions. A row it leaves, answering False, is not counted purged
    and is asked again on the next purge::

        Retention(aggregate=Contract, field="purge_after", purge=purge_contract)

    ``due`` (since 3.1) is what else a row must hold to be purged, a SQL
    condition on the table it is given, for a purge that keeps the row and
    changes it (blanks an address): the purge's own change makes it false,
    so a row done is never selected again, nor counted (user report U15)::

        Retention(
            table="invitations",
            field="closed_at",
            keep=timedelta(days=30),
            purge=forget_invitation,
            due=lambda table: table.c.email != "",
        )
    """

    field: str
    """The column (or the aggregate's field) that dates each row: when it
    was made, or, without ``keep``, when its keep ends."""
    keep: timedelta | None = None
    """How long after ``field`` a row is kept; None: until ``field``."""
    table: str | None = None
    aggregate: type | None = None
    erase: bool = False
    purge: PurgeRow | None = None
    """The domain's own purge of a row, by its primary key (since 2.11)."""
    due: DueRows | None = None
    """What else a row must hold to be purged, given the table (since 3.1)."""

    def __post_init__(self) -> None:
        """Refuse policies that name both a table and an aggregate, or neither.

        Raises:
            ValueError: The policy cannot be applied.
        """
        if (self.table is None) == (self.aggregate is None):
            raise ValueError("A Retention names a table or an aggregate, not both.")
        if self.keep is not None and self.keep <= timedelta(0):
            raise ValueError("A Retention keeps rows for a positive time.")
        if self.erase and self.aggregate is None:
            raise ValueError("erase=True erases an aggregate's fields; name it.")
        if self.purge is not None and not callable(self.purge):
            raise ValueError("purge is the domain's own purge of a row: a function.")
        if self.purge is not None and self.erase:
            raise ValueError("A Retention erases fields or purges rows, not both.")
        if self.due is not None and not callable(self.due):
            raise ValueError("due is a function of the table: a SQL condition.")


@dataclass(frozen=True, slots=True)
class Retained:
    """What of a person a domain keeps, while the rest of their data is erased.

    An ``on_retain_subject`` hook answers one (since 2.11) where a domain
    must keep some of a person's records (a completed contract, which the
    law asks it to keep) and may let the rest go: the erasure goes on,
    every other domain's data erased, and the ``Personal`` fields of
    ``aggregates``, the domain's own, are left as they are. The domain's
    ``on_erase_subject`` hooks run as ever, and keep what it keeps. A
    sentence, as a hold answers, says why, for the audit trail::

        async def retain_person(subject: str, reason: str) -> Retained | None:
            if await signed_contracts(subject):
                return Retained("Signed contracts are kept 15 years.", (Contract,))
            return None

    One domain's sentence (a ``str``) still holds the whole erasure.
    """

    reason: str
    aggregates: tuple[type, ...] = ()
    """The domain's aggregates whose ``Personal`` fields are kept."""

    def __post_init__(self) -> None:
        """Check the sentence and the aggregates.

        Raises:
            ValueError: ``reason`` is not 1 to 255 printable characters, or
                ``aggregates`` holds something other than classes.
        """
        if not isinstance(self.reason, str) or not _TEXT.fullmatch(self.reason):
            raise ValueError(
                "What a domain retains is said in 1 to 255 printable characters."
            )
        object.__setattr__(self, "aggregates", tuple(self.aggregates))
        if not all(isinstance(each, type) for each in self.aggregates):
            raise ValueError("Retained names the aggregates' classes.")
