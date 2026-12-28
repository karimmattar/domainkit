"""Encrypted fields a query leaves sealed: not read, not opened (user report U21)."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Final

import pytest
from sqlalchemy import event
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm.attributes import instance_state
from sqlalchemy.orm.exc import DetachedInstanceError

from domainkit.db import connections
from domainkit.ddd import F, InMemoryRepository, InvalidQuery, NotFound
from domainkit.ddd.query import RowLock, Selection
from domainkit.keys.ring import Keyring
from domainkit_tests.sample_domains.cards.models import Cardholder, CardNumber, Payment
from domainkit_tests.sample_domains.cards.uow import CardsUnitOfWork
from domainkit_tests.support.keys import bank

__all__ = ["bank"]  # The fixture the tests take.

PAN: Final = "4111111111111111"
ANN: Final = uuid.UUID("00000000-0000-4000-8000-00000000000a")
BOB: Final = uuid.UUID("00000000-0000-4000-8000-00000000000b")


async def seed() -> None:
    """Ann, with every sealed field, and two payments of hers."""
    async with CardsUnitOfWork() as uow:
        await uow.cardholders.add(
            Cardholder(
                id=ANN, name="Ann", passport="P123", card_number=PAN, api_secret=b"s3"
            )
        )
        await uow.cardholders.add(Cardholder(id=BOB, name="Bob"))
        for number in (1, 2):
            await uow.payments.add(
                Payment(
                    id=uuid.UUID(int=number),
                    holder_id=ANN,
                    pan=CardNumber(PAN),
                    note=f"gift {number}",
                )
            )
        await uow.commit()


@contextmanager
def statements() -> Iterator[list[str]]:
    """The SQL the default engine runs meanwhile."""
    seen: list[str] = []
    engine = connections.engine("default").sync_engine

    def record(*args: Any) -> None:  # noqa: ANN401 - the event's arguments.
        seen.append(args[2])

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)


@contextmanager
def opened(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """The sealed values the key ring opens meanwhile."""
    texts: list[str] = []
    real = Keyring.open

    def counting(self: Keyring, text: str, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        texts.append(text)
        return real(self, text, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Keyring, "open", counting)
        yield texts


@pytest.mark.anyio
async def test_a_page_leaves_what_it_names_unread_and_unopened(
    bank: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The done-when test: the columns are not selected, nothing is opened for them."""
    await seed()
    query = Selection(
        F("id") == ANN, leave_sealed=("passport", "card_number", "api_secret")
    )
    with statements() as seen, opened(monkeypatch) as texts:
        async with CardsUnitOfWork() as uow:
            [ann] = await uow.cardholders.filter(query)
    [select] = [each for each in seen if each.lstrip().startswith("SELECT")]
    assert "cards_cardholders.name" in select
    assert "card_number_index" in select  # An HMAC, not the value: still read.
    for column in ("passport", "card_number ", "card_number,", "api_secret"):
        assert f"cards_cardholders.{column}" not in select
    assert texts == []
    assert ann.name == "Ann"
    state = instance_state(ann)
    assert {"passport", "card_number", "api_secret"} <= state.unloaded


@pytest.mark.anyio
async def test_reading_a_field_left_sealed_raises_never_gives_none(bank: str) -> None:
    """A value the aggregate holds is never mistaken for none."""
    await seed()
    async with CardsUnitOfWork() as uow:
        [ann] = await uow.cardholders.filter(
            Selection(F("id") == ANN, leave_sealed=["passport"])
        )
        with pytest.raises(InvalidRequestError, match="passport"):
            _ = ann.passport
    with pytest.raises(DetachedInstanceError, match="passport"):
        _ = ann.passport  # Nor once the unit of work is closed.
    assert ann.card_number == PAN


@pytest.mark.anyio
async def test_a_page_opens_the_fields_it_does_not_leave(
    bank: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only what it names is left: two payments, their notes opened, their cards not."""
    await seed()
    with opened(monkeypatch) as texts:
        async with CardsUnitOfWork() as uow:
            page = await uow.payments.paginate(
                Selection(leave_sealed=("pan",)), limit=1
            )
            following = await uow.payments.paginate(
                Selection(leave_sealed=("pan",)), limit=1, after=page.next_position
            )
    payments = [*page.items, *following.items]
    assert [each.note for each in payments] == ["gift 1", "gift 2"]
    assert len(texts) == 2  # The notes, not the cards.
    assert all(text.startswith("dk1:s.") for text in texts)


@pytest.mark.anyio
async def test_get_in_the_same_unit_of_work_gives_the_aggregate_whole(
    bank: str,
) -> None:
    """The session hands back the aggregate it holds: get reads what was left."""
    await seed()
    async with CardsUnitOfWork() as uow:
        [ann] = await uow.cardholders.filter(
            Selection(F("id") == ANN, leave_sealed=("passport", "card_number"))
        )
        again = await uow.cardholders.get(ANN)
        assert again is ann
        with pytest.raises(NotFound):
            await uow.cardholders.get(uuid.UUID(int=99))
        assert (ann.passport, ann.card_number, ann.api_secret) == ("P123", PAN, b"s3")


@pytest.mark.anyio
async def test_a_whole_query_in_the_same_unit_of_work_opens_what_was_left(
    bank: str,
) -> None:
    """A later query that leaves nothing fills in the fields the first left."""
    await seed()
    async with CardsUnitOfWork() as uow:
        [ann] = await uow.cardholders.filter(
            Selection(F("id") == ANN, leave_sealed=("passport", "card_number"))
        )
        [again] = await uow.cardholders.filter(F("id") == ANN)
        assert again is ann
        assert (ann.passport, ann.card_number) == ("P123", PAN)


@pytest.mark.anyio
async def test_a_change_keeps_what_the_row_holds_for_a_field_left_sealed(
    bank: str,
) -> None:
    """A new holder seals the note again, read from the row; nothing is lost."""
    await seed()
    async with CardsUnitOfWork() as uow:
        [payment] = await uow.payments.filter(
            Selection(F("id") == uuid.UUID(int=1), leave_sealed=("note", "pan"))
        )
        payment.holder_id = BOB  # The note's subject: it is sealed for Bob now.
        await uow.commit()
    async with CardsUnitOfWork() as uow:
        stored = await uow.payments.get(uuid.UUID(int=1))
    assert (stored.holder_id, stored.note, stored.pan) == (
        BOB,
        "gift 1",
        CardNumber(PAN),
    )


@pytest.mark.anyio
async def test_a_change_of_another_field_leaves_the_sealed_ones_as_stored(
    bank: str,
) -> None:
    """Renaming Ann, loaded without her card and passport, keeps both."""
    await seed()
    async with CardsUnitOfWork() as uow:
        [ann] = await uow.cardholders.filter(
            Selection(F("id") == ANN, leave_sealed=("passport", "card_number"))
        )
        ann.name = "Ann B."
        await uow.commit()
    async with CardsUnitOfWork() as uow:
        stored = await uow.cardholders.get(ANN)
        [found] = await uow.cardholders.filter(F("card_number") == PAN)
    assert (stored.name, stored.passport, stored.card_number) == ("Ann B.", "P123", PAN)
    assert found is stored  # The blind index still finds her.


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("names", "lock", "message"),
    [
        (("nothing",), None, "nothing"),
        (("name",), None, "Encrypted fields of Cardholder itself, not 'name'"),
        (("passport",), RowLock(), "locks rows"),
    ],
)
async def test_what_cannot_be_left_sealed_is_refused(
    bank: str, names: tuple[str, ...], lock: RowLock | None, message: str
) -> None:
    """An unknown field, one in clear, or a lock: refused before any statement."""
    async with CardsUnitOfWork() as uow:
        with pytest.raises(InvalidQuery, match=message):
            await uow.cardholders.filter(Selection(leave_sealed=names, lock=lock))


def test_a_name_alone_is_refused() -> None:
    """A string is not a set of field names: each letter would be one."""
    with pytest.raises(TypeError, match="not a string"):
        Selection(leave_sealed="passport")


def test_replace_and_where_keep_what_is_left() -> None:
    """A query narrowed or paged keeps the fields it leaves."""
    query = Selection(leave_sealed=["passport"]).where(F("name") == "Ann")
    assert query.leave_sealed == frozenset({"passport"})
    assert query.replace(limit=2).leave_sealed == frozenset({"passport"})
    assert Selection().leave_sealed == frozenset()


@pytest.mark.anyio
async def test_a_store_in_memory_gives_its_aggregates_whole() -> None:
    """It holds the objects: it checks the names, and has nothing to leave."""

    class Cardholders(InMemoryRepository[Cardholder, uuid.UUID]):
        pass

    repository = Cardholders([Cardholder(id=ANN, name="Ann", passport="P123")])
    [ann] = await repository.filter(Selection(leave_sealed=("passport",)))
    assert ann.passport == "P123"
    with pytest.raises(InvalidQuery, match="not 'name'"):
        await repository.filter(Selection(leave_sealed=("name",)))
