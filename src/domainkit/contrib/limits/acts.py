"""Budgets of acts that are not money, counted over rolling windows.

A use case that does something costly for a subject (texts a code, mails
a link) counts it against a budget in its own unit of work, so the count
commits with the act, or rolls back with it::

    CODES_SENT = Budget(
        "codes.sent", {timedelta(days=1): 30, timedelta(days=30): 300}
    )

    async with uow:  # a unit of work on DATABASE_ROUTING['limits']
        await spend(uow, CODES_SENT, str(user_id))
        ...  # the act
        await uow.commit()

``spend`` refuses an act a window has no room for (``BudgetExceeded``,
which says when there will be room again) and counts one within all of
them. Two acts of one subject under one budget are counted one after the
other: each takes a lock named after the budget and the subject
(``uow.lock``), then sums the subject's acts in each window, on the
database's clock. A window reaches back from now: an act counted exactly
a window ago has left it. Each act is a row of ``acts``, kept as long as
the budget's longest window, then deleted by the purge (``purge_acts``).

A budget is defined in code, not stored: its numbers may come from the
project's settings. Changing them changes what the next act is judged by,
over the acts already counted. See ``docs/contrib/limits.md``.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, cast
from uuid import uuid4

from sqlalchemy import ColumnElement, case, delete, func, insert, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from domainkit import clock
from domainkit.db import Isolation, SqlAlchemyUnitOfWork, connections, dbclock
from domainkit.exceptions import ImproperlyConfigured

from .exceptions import BudgetExceeded
from .tables import MAX_BUDGET_CODE, MAX_SUBJECT, acts
from .uow import limits_alias
from .usage import PURGE_BATCH, counting_session

SHORTEST_WINDOW: Final = timedelta(seconds=1)
LONGEST_WINDOW: Final = timedelta(days=366)
"""The longest a budget's window may reach back: its acts are kept as long."""
MOST: Final = 1_000_000
"""The most acts a window may allow."""
LOCK_PREFIX: Final = "domainkit.limits.budget"
"""The start of the name of the lock ``spend`` takes: ``<prefix>:<code>:<subject>``."""


@dataclass(frozen=True, slots=True, init=False)
class Budget:
    """How many acts one subject may do in each of a few rolling windows.

    ``Budget("codes.sent", {timedelta(days=1): 30, timedelta(days=30): 300})``
    allows 30 in any 24 hours and 300 in any 30 days. ``windows`` is kept
    sorted, shortest first.

    Raises:
        ValueError: The code is empty or longer than 64 characters, there
            is no window, a window is under a second or over 366 days, or
            a window allows fewer than 1 act or more than a million.
    """

    code: str
    windows: tuple[tuple[timedelta, int], ...]

    def __init__(self, code: str, windows: Mapping[timedelta, int]) -> None:
        """Check and keep the budget's code and windows."""
        if not code or len(code) > MAX_BUDGET_CODE:
            raise ValueError("A budget's code is 1 to 64 characters.")
        if not windows:
            raise ValueError(f"Budget {code!r} has no window.")
        for window, most in windows.items():
            if not isinstance(window, timedelta) or not (
                SHORTEST_WINDOW <= window <= LONGEST_WINDOW
            ):
                raise ValueError(
                    f"Budget {code!r}: a window is a timedelta of 1 second to 366 "
                    f"days, not {window!r}."
                )
            if isinstance(most, bool) or not isinstance(most, int):
                raise ValueError(f"Budget {code!r}: {most!r} is not a number of acts.")
            if not 1 <= most <= MOST:
                raise ValueError(
                    f"Budget {code!r}: a window allows 1 to {MOST:,} acts, not {most}."
                )
        object.__setattr__(self, "code", code)
        object.__setattr__(self, "windows", tuple(sorted(windows.items())))

    @property
    def longest(self) -> timedelta:
        """The longest of its windows: how long its acts are kept."""
        return self.windows[-1][0]


@dataclass(frozen=True, slots=True)
class BudgetUse:
    """What one subject used of one window of a budget, now.

    ``since`` is when the window starts: acts after it count.
    """

    window: timedelta
    most: int
    used: int
    since: datetime

    @property
    def left(self) -> int:
        """How many more acts the window takes."""
        return max(self.most - self.used, 0)


async def spend(
    uow: SqlAlchemyUnitOfWork, budget: Budget, subject: str, *, cost: int = 1
) -> tuple[BudgetUse, ...]:
    """Count ``cost`` acts of ``subject`` against ``budget``, or refuse them.

    Call it inside ``uow``, on the limits' database, before its commit: the
    count commits with the use case's changes, or rolls back with them. It
    locks the budget's subject until the transaction ends, so take it after
    the locks of the use case's own rows, and spend several budgets in one
    order everywhere.

    Returns:
        Each window's use, shortest first, with these acts counted.

    Raises:
        BudgetExceeded: A window has no room for ``cost`` more acts; it
            names the window whose room comes last, and when every window
            will have room.
        ValueError: ``subject`` is empty or longer than 255 characters, or
            ``cost`` is under 1 or more than a window allows.
        ImproperlyConfigured: ``uow`` is on another database, or reads one
            snapshot on PostgreSQL (``REPEATABLE READ``), which would not
            see what another transaction counted while it waited.
        ReadOnlyError, RuntimeError: ``uow`` is read-only, or not open.
    """
    _check(budget, subject, cost)
    session = counting_session(uow, writes=True)
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql" and uow.isolation == Isolation.REPEATABLE_READ:
        raise ImproperlyConfigured(
            "spend() counts what other transactions committed while it waited "
            "for its lock, which one snapshot (REPEATABLE READ) cannot see: spend "
            "in a unit of work that reads committed, or is serializable."
        )
    await uow.lock(f"{LOCK_PREFIX}:{budget.code}:{subject}")
    now = await _now(session)
    used = await _used(session, budget, subject, now)
    refusals = [
        (
            await _room_at(
                session, budget, subject, now, window, counted + cost - most
            ),
            window,
        )
        for (window, most), counted in zip(budget.windows, used, strict=True)
        if counted + cost > most
    ]
    if refusals:
        # Room in every window comes when the last of them has room: acts only
        # leave a window until then, so the others still have theirs.
        retry_at, window = max(refusals, key=lambda each: (each[0], each[1]))
        raise BudgetExceeded(
            "There have been as many of these as allowed for now.",
            budget=budget.code,
            window=window,
            retry_at=retry_at,
            retry_after=max(1, math.ceil((retry_at - now).total_seconds())),
        )
    await session.execute(
        insert(acts).values(
            id=uuid4(),
            budget=budget.code,
            subject=subject,
            cost=cost,
            at=now,
            keep_until=now + budget.longest,
        )
    )
    return tuple(
        BudgetUse(window, most, counted + cost, now - window)
        for (window, most), counted in zip(budget.windows, used, strict=True)
    )


async def budget_use(budget: Budget, subject: str) -> tuple[BudgetUse, ...]:
    """What ``subject`` used of each window of ``budget``, now; counting nothing.

    It takes no lock: an act that has room now may still be refused by
    ``spend``, if another was counted meanwhile.
    """
    _check(budget, subject, 1)
    async with connections.session(limits_alias(), readonly=True) as session:
        now = await _now(session)
        used = await _used(session, budget, subject, now)
    return tuple(
        BudgetUse(window, most, counted, now - window)
        for (window, most), counted in zip(budget.windows, used, strict=True)
    )


async def purge_acts() -> int:
    """Delete the acts no window of their budget reaches any more; how many.

    Each act is kept until its budget's longest window, as it was when the
    act was counted, has passed (``keep_until``).
    """
    deleted = 0
    engine = connections.engine(limits_alias())
    while True:
        async with engine.begin() as connection:
            now = dbclock.now(connection.dialect.name)
            batch = (
                select(acts.c.id).where(acts.c.keep_until < now).limit(PURGE_BATCH)
            ).scalar_subquery()
            done = await connection.execute(delete(acts).where(acts.c.id.in_(batch)))
        deleted += done.rowcount
        if done.rowcount < PURGE_BATCH:
            return deleted


def _check(budget: Budget, subject: str, cost: int) -> None:
    """Refuse a subject or a cost no act may have."""
    if not subject or len(subject) > MAX_SUBJECT:
        raise ValueError("A budget's subject is 1 to 255 characters.")
    if isinstance(cost, bool) or not isinstance(cost, int) or cost < 1:
        raise ValueError(f"An act's cost is a whole number from 1, not {cost!r}.")
    tightest = min(most for _, most in budget.windows)
    if cost > tightest:
        raise ValueError(
            f"Budget {budget.code!r} allows at most {tightest} acts in a window: "
            f"{cost} never fit."
        )


async def _now(session: AsyncSession) -> datetime:
    """Now, on the database's clock: read once, so every window ends at it."""
    dialect = session.get_bind().dialect.name
    if not dbclock.uses_database(dialect):
        return clock.now()
    moment = cast("ColumnElement[datetime]", dbclock.now(dialect))
    found: datetime = (await session.execute(select(moment))).scalar_one()
    return found


async def _used(
    session: AsyncSession, budget: Budget, subject: str, now: datetime
) -> list[int]:
    """How many acts ``subject`` counted in each window of ``budget`` by ``now``.

    One statement, over the longest window's rows, through the index on
    budget, subject, and time.
    """
    sums = [
        func.coalesce(
            func.sum(case((acts.c.at > now - window, acts.c.cost), else_=literal(0))),
            0,
        )
        for window, _ in budget.windows
    ]
    row = (
        await session.execute(
            select(*sums).where(
                acts.c.budget == budget.code,
                acts.c.subject == subject,
                acts.c.at > now - budget.longest,
            )
        )
    ).one()
    return [int(value) for value in row]


async def _room_at(
    session: AsyncSession,
    budget: Budget,
    subject: str,
    now: datetime,
    window: timedelta,
    excess: int,
) -> datetime:
    """When enough of the window's acts will have left it for ``excess`` more.

    The window's acts leave oldest first, each a window after it was
    counted: room comes when the ones that make up ``excess`` have gone.
    """
    found = await session.execute(
        select(acts.c.at, acts.c.cost)
        .where(
            acts.c.budget == budget.code,
            acts.c.subject == subject,
            acts.c.at > now - window,
        )
        .order_by(acts.c.at)
    )
    freed = 0
    for at, cost in found:
        freed += cost
        if freed >= excess:
            leaves: datetime = at + window
            return leaves
    return now + window  # pragma: no cover - the window's acts make up its count.
