"""Budgets of acts that are not money, over rolling windows (user report U16).

``spend`` counts a subject's acts in the caller's unit of work, under a
lock of the budget's subject, and refuses one a window has no room for,
saying when there will be room. Acts are kept their budget's longest
window, purged after, and erased and exported with the subject.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Final

import pytest
from sqlalchemy import func, select

from domainkit.apps.hooks import on_erase_subject, on_export_subject
from domainkit.clock import freeze_time
from domainkit.contrib.limits import (
    Budget,
    BudgetExceeded,
    BudgetUse,
    LimitsUnitOfWork,
    budget_use,
    purge_acts,
    spend,
)
from domainkit.contrib.limits.tables import acts
from domainkit.db import Isolation, connections
from domainkit.ddd import ReadOnlyError
from domainkit.exceptions import ImproperlyConfigured
from domainkit_tests.conftest import Migrated
from domainkit_tests.test_limits import LIMITED, NOON

pytestmark = pytest.mark.anyio

DAY: Final = timedelta(days=1)
MONTH: Final = timedelta(days=30)
CODES: Final = Budget("codes.sent", {MONTH: 300, DAY: 30})


@pytest.fixture
async def books(migrated: Migrated) -> AsyncIterator[str]:
    """Limits in a migrated database of the test's own; its URL."""
    with migrated(LIMITED) as url:
        yield url
        await connections.close_all()


async def take(
    budget: Budget = CODES, subject: str = "u-1", *, cost: int = 1, commit: bool = True
) -> tuple[BudgetUse, ...]:
    """Spend ``cost`` acts of ``subject`` in a unit of work of their own."""
    async with LimitsUnitOfWork() as uow:
        used = await spend(uow, budget, subject, cost=cost)
        if commit:
            await uow.commit()
    return used


async def refused(budget: Budget = CODES, subject: str = "u-1") -> BudgetExceeded:
    """The refusal of one more act of ``subject``."""
    with pytest.raises(BudgetExceeded) as caught:
        await take(budget, subject)
    return caught.value


async def rows() -> int:
    """How many acts are kept."""
    async with connections.engine().connect() as connection:
        return (
            await connection.execute(select(func.count()).select_from(acts))
        ).scalar_one()


def test_a_budget_keeps_its_windows_shortest_first_and_refuses_what_cannot_be() -> None:
    """Sorted windows, the longest kept; codes, windows and counts checked."""
    assert CODES.windows == ((DAY, 30), (MONTH, 300))
    assert CODES.longest == MONTH
    for code, windows in (
        ("", {DAY: 1}),
        ("x" * 65, {DAY: 1}),
        ("a", {}),
        ("a", {timedelta(milliseconds=10): 1}),
        ("a", {timedelta(days=367): 1}),
        ("a", {DAY: 0}),
        ("a", {DAY: 1_000_001}),
        ("a", {DAY: True}),
        ("a", {DAY: 1.5}),
        ("a", {86400: 1}),
    ):
        with pytest.raises(ValueError, match="udget"):
            Budget(code, windows)  # type: ignore[arg-type]


async def test_acts_are_counted_until_the_day_is_full_then_room_comes_back(
    books: str,
) -> None:
    """30 a day: the 31st is refused until the first has left the last 24 hours."""
    with freeze_time(NOON) as frozen:
        for hour in range(30):
            used = await take()
            assert used[0] == BudgetUse(DAY, 30, hour + 1, frozen.now() - DAY)
            assert used[1].used == hour + 1
            frozen.tick(timedelta(minutes=30))
        error = await refused()
        assert error.code == "budget_exceeded"
        assert (error.budget, error.window) == ("codes.sent", DAY)
        assert error.retry_at == NOON + DAY
        assert error.retry_after == int((NOON + DAY - frozen.now()).total_seconds())
        assert error.extensions() == {}
        frozen.move_to(NOON + DAY - timedelta(microseconds=1))
        await refused()
        frozen.move_to(NOON + DAY)  # The first act, a day ago, has left.
        assert (await take())[0].used == 30
        assert (await take(subject="u-2"))[0].used == 1  # Each subject its own.
        assert (await take(Budget("mails", {DAY: 30})))[0].used == 1


async def test_the_month_refuses_what_each_day_allows(books: str) -> None:
    """30 a day for ten days fills 300 in 30 days: the month says when room comes."""
    with freeze_time(NOON) as frozen:
        for _ in range(10):
            await take(cost=30)
            frozen.tick(DAY)
        error = await refused()
        assert error.window == MONTH
        assert error.retry_at == NOON + MONTH
        uses = await budget_use(CODES, "u-1")
        assert [(each.used, each.left) for each in uses] == [(0, 30), (300, 0)]


async def test_room_is_when_enough_acts_have_left_for_the_cost(books: str) -> None:
    """Asking 3 with 1 left waits for the oldest two to leave the window."""
    budget = Budget("calls", {DAY: 5})
    with freeze_time(NOON) as frozen:
        for _ in range(4):
            await take(budget)
            frozen.tick(timedelta(hours=1))
        with pytest.raises(BudgetExceeded) as caught:
            await take(budget, cost=3)
        assert caught.value.retry_at == NOON + timedelta(hours=1) + DAY
        await take(budget, cost=1)  # The fifth fits.


async def test_room_is_when_every_full_window_has_room(books: str) -> None:
    """Two windows full: the one whose room comes last says when to come back."""
    budget = Budget("two", {timedelta(minutes=1): 2, timedelta(hours=1): 3})
    with freeze_time(NOON - timedelta(minutes=50)) as frozen:
        await take(budget)
        frozen.move_to(NOON - timedelta(seconds=30))
        await take(budget)
        frozen.move_to(NOON - timedelta(seconds=20))
        await take(budget)
        frozen.move_to(NOON)
        error = await refused(budget)
        assert error.window == timedelta(hours=1)
        assert error.retry_at == NOON + timedelta(minutes=10)
        frozen.move_to(NOON + timedelta(seconds=30))
        assert (await refused(budget)).retry_at == NOON + timedelta(minutes=10)
        frozen.move_to(error.retry_at)
        assert [each.used for each in await take(budget)] == [1, 3]


async def test_an_act_rolled_back_counts_nothing(books: str) -> None:
    """The count is in the caller's transaction: no commit, no act."""
    with freeze_time(NOON):
        await take(commit=False)
        await take(Budget("one", {DAY: 1}), commit=False)
        assert await rows() == 0
        assert (await take(Budget("one", {DAY: 1})))[0].used == 1


async def test_a_subject_and_a_cost_no_act_has_are_refused(books: str) -> None:
    """Empty or long subjects, costs under 1, not whole, or past a window."""
    for subject, cost in (("", 1), ("x" * 256, 1), ("u", 0), ("u", 31), ("u", True)):
        with pytest.raises(ValueError, match=r"subject|cost|never fit"):
            await take(subject=subject, cost=cost)
    with pytest.raises(ValueError, match="subject"):
        await budget_use(CODES, "")
    assert await rows() == 0


async def test_spend_refuses_a_unit_of_work_it_cannot_count_in(books: str) -> None:
    """Read-only, unopened, or one snapshot on PostgreSQL."""
    async with LimitsUnitOfWork(readonly=True) as uow:
        with pytest.raises(ReadOnlyError):
            await spend(uow, CODES, "u-1")
    with pytest.raises(RuntimeError):
        await spend(LimitsUnitOfWork(), CODES, "u-1")
    snapshot = LimitsUnitOfWork(isolation=Isolation.REPEATABLE_READ)
    async with snapshot as uow:
        if books.startswith("sqlite"):  # One writer at a time: always current.
            await spend(uow, CODES, "u-1")
        else:
            with pytest.raises(ImproperlyConfigured, match="REPEATABLE READ"):
                await spend(uow, CODES, "u-1")
    async with LimitsUnitOfWork(isolation=Isolation.SERIALIZABLE) as uow:
        await spend(uow, CODES, "u-1")
        await uow.commit()


async def test_acts_at_once_never_pass_more_than_the_budget(books: str) -> None:
    """Twelve at once on a budget of five: five counted, seven refused."""
    budget = Budget("burst", {DAY: 5})

    async def one() -> bool:
        async with LimitsUnitOfWork() as uow:
            try:
                await spend(uow, budget, "u-1")
            except BudgetExceeded:
                return False
            await asyncio.sleep(0.01)  # Hold the lock while others wait.
            await uow.commit()
            return True

    results = await asyncio.gather(*(one() for _ in range(12)))
    assert results.count(True) == 5
    assert await rows() == 5
    assert (await budget_use(budget, "u-1"))[0].used == 5


async def test_a_waiter_counts_once_the_holder_rolled_back(books: str) -> None:
    """The lock is the transaction's: a rollback frees it and its act."""
    if books.startswith("sqlite"):
        pytest.skip("SQLite runs one writer at a time.")
    budget = Budget("single", {DAY: 1})
    held, go = asyncio.Event(), asyncio.Event()

    async def holder() -> None:
        async with LimitsUnitOfWork() as uow:
            await spend(uow, budget, "u-1")
            held.set()
            await go.wait()  # Leaves without a commit.

    first = asyncio.create_task(holder())
    await held.wait()
    second = asyncio.create_task(take(budget))
    await asyncio.sleep(0.2)
    assert not second.done()  # Waiting for the lock.
    go.set()
    await first
    assert (await second)[0].used == 1


async def test_the_purge_deletes_acts_past_their_budget_s_longest_window(
    books: str,
) -> None:
    """Kept as long as the longest window when counted, then deleted."""
    with freeze_time(NOON) as frozen:
        await take(CODES)
        await take(Budget("short", {DAY: 3}))
        frozen.move_to(NOON + DAY + timedelta(seconds=1))
        assert await purge_acts() == 1
        assert await rows() == 1
        frozen.move_to(NOON + MONTH + timedelta(seconds=1))
        assert await purge_acts() == 1
        assert await rows() == 0
        assert await purge_acts() == 0


async def test_a_subject_s_acts_are_exported_and_erased(books: str) -> None:
    """By budget in the export; all of them deleted on erasure, others kept."""
    (export,) = on_export_subject.of("limits")
    (erase,) = on_erase_subject.of("limits")
    with freeze_time(NOON) as frozen:
        await take(cost=2)
        frozen.tick(timedelta(hours=1))
        await take()
        await take(Budget("mails", {DAY: 3}))
        await take(subject="u-2")
    assert await export.call("u-1") == {
        "limits": [],
        "usage": [],
        "acts": [
            {
                "budget": "codes.sent",
                "acts": 3,
                "first": NOON.isoformat(),
                "last": (NOON + timedelta(hours=1)).isoformat(),
            },
            {
                "budget": "mails",
                "acts": 1,
                "first": (NOON + timedelta(hours=1)).isoformat(),
                "last": (NOON + timedelta(hours=1)).isoformat(),
            },
        ],
    }
    assert await export.call("u-3") == {}
    assert dict(await erase.call("u-1", "asked")) == {
        "limits": 0,
        "usage": 0,
        "acts": 3,
    }
    assert await export.call("u-1") == {}
    assert await rows() == 1
