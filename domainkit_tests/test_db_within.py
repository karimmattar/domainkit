"""A unit of work that reads in another's transaction (``within=``, since 2.11).

A unit of work opened while the same task held SQLite's write lock waited
for a pooled connection that the units of work waiting for that lock
held: the worker hung (user report M1). A route's unit of work held its
connection while the service opened another domain's: a burst of them
ran the pool out. ``within`` reads on the connection already held.
"""

import uuid
from collections.abc import Iterator

import pytest

from domainkit.conf import override_settings
from domainkit.db import connections
from domainkit.ddd import ReadOnlyError
from domainkit_tests.test_db import Note, NoteId, NotesUnitOfWork, test_metadata

pytestmark = pytest.mark.anyio


@pytest.fixture
def one_connection(database_url: str) -> Iterator[str]:
    """A pool of one connection: a second unit of work would wait for it."""
    with override_settings(
        DATABASES={"default": {"URL": database_url, "POOL_SIZE": 1, "MAX_OVERFLOW": 0}}
    ):
        yield database_url


@pytest.fixture
async def notes(one_connection: str) -> None:
    """The notes table, in the running loop's engine."""
    async with connections.engine().begin() as connection:
        await connection.run_sync(test_metadata.create_all)


@pytest.mark.usefixtures("notes")
async def test_a_unit_of_work_within_another_reads_on_its_connection() -> None:
    """Under the lock, the rows it flushed, on the one connection there is.

    It is read-only, with a session of its own: what it changes is never
    written by the other's commit, and its exit and rollback leave the
    other's transaction as it is.
    """
    id_ = NoteId(uuid.uuid4())
    async with NotesUnitOfWork() as uow:
        await uow.lock("notes")
        await uow.notes.add(Note(id=id_, text="kept"))
        await uow.session.flush()
        async with NotesUnitOfWork(within=uow) as inner:
            found = await inner.notes.find(id_)
            assert connections.engine().pool.checkedout() == 1  # type: ignore[attr-defined]
            assert found is not None
            assert found.text == "kept"
            assert inner.session is not uow.session
            assert inner.readonly
            found.text = "changed"
            with pytest.raises(ReadOnlyError):
                await inner.commit()
            await inner.rollback()
        await uow.commit()

    async with NotesUnitOfWork() as again:
        stored = await again.notes.find(id_)
    assert stored is not None
    assert stored.text == "kept"
    await connections.close_all()


@pytest.mark.usefixtures("notes")
async def test_within_one_not_open_it_opens_its_own() -> None:
    """Before the other is entered, or once it is left: a session of its own."""
    outer = NotesUnitOfWork()

    async with NotesUnitOfWork(within=outer) as inner:
        assert await inner.notes.find(NoteId(uuid.uuid4())) is None
        assert inner.readonly
    async with outer:
        pass
    async with NotesUnitOfWork(within=outer) as later:
        assert await later.notes.find(NoteId(uuid.uuid4())) is None
    await connections.close_all()


@pytest.mark.parametrize(
    "options",
    [{"readonly": False}, {"reads": "statements"}, {"isolation": "serializable"}],
)
def test_within_takes_the_transaction_as_it_is(
    one_connection: str, options: dict[str, object]
) -> None:
    """No unit of work that writes, nor another way to read."""
    with pytest.raises(ValueError, match="within= reads in that unit of work"):
        NotesUnitOfWork(within=NotesUnitOfWork(), **options)  # type: ignore[arg-type]
