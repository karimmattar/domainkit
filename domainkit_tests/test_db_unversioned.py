"""``Unversioned``: a field whose change alone leaves the aggregate's version."""

from collections.abc import AsyncIterator, Iterator
from typing import Annotated, NewType
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Column, Integer, MetaData
from sqlalchemy.ext.asyncio import AsyncSession

from domainkit.conf import override_settings
from domainkit.db import (
    SqlAlchemyRepository,
    SqlAlchemyUnitOfWork,
    connections,
    map_imperatively,
    table_for,
)
from domainkit.ddd import (
    AggregateRoot,
    ConcurrentUpdate,
    Encrypted,
    F,
    MaxLength,
    Unversioned,
)
from domainkit.exceptions import ImproperlyConfigured
from domainkit.money import Money

pytestmark = pytest.mark.anyio

RequestId = NewType("RequestId", UUID)


class Request(AggregateRoot[RequestId]):
    """What a company reads; whom it was delivered to, it is never shown."""

    title: Annotated[str, MaxLength(40)]
    delivered_to: Annotated[UUID | None, Unversioned()] = None


metadata = MetaData()
requests = table_for(
    Request,
    "framework_test_unversioned_requests",
    Column("version", Integer, nullable=False),
    metadata=metadata,
)
map_imperatively(Request, requests)


class RequestRepository(SqlAlchemyRepository[Request, RequestId]):
    """Requests in SQL."""


class RequestsUnitOfWork(SqlAlchemyUnitOfWork):
    """One transaction over the requests."""

    requests: RequestRepository

    def create_repositories(self, session: AsyncSession) -> None:
        """Bind the repository."""
        self.requests = RequestRepository(session)


@pytest.fixture
def database(database_url: str) -> Iterator[str]:
    """An empty database, selected in the settings."""
    with override_settings(DATABASES={"default": {"URL": database_url}}):
        yield database_url


@pytest.fixture
async def tables(database: str) -> AsyncIterator[None]:
    """The table, in the running loop's engine."""
    async with connections.engine().begin() as connection:
        await connection.run_sync(metadata.create_all)
    yield
    await connections.close_all()


async def stored(title: str = "Offer") -> Request:
    """A request, committed: version 1."""
    request = Request(id=RequestId(uuid4()), title=title)
    async with RequestsUnitOfWork() as uow:
        await uow.requests.add(request)
        await uow.commit()
    return request


async def version_of(request: Request) -> int:
    """The version stored now."""
    async with RequestsUnitOfWork() as uow:
        return (await uow.requests.get(request.id)).version


async def test_a_change_of_an_unversioned_field_alone_keeps_the_version(
    tables: None,
) -> None:
    """No reader's tag moves; a change of another field moves it (user report D2)."""
    request = await stored()
    assert await version_of(request) == 1
    async with RequestsUnitOfWork() as uow:
        (await uow.requests.get(request.id)).delivered_to = uuid4()
        await uow.commit()
    assert await version_of(request) == 1
    async with RequestsUnitOfWork() as uow:
        loaded = await uow.requests.get(request.id)
        loaded.title, loaded.delivered_to = "Offer, again", None
        await uow.commit()
    assert await version_of(request) == 2
    async with RequestsUnitOfWork() as uow:
        (await uow.requests.get(request.id)).title = "Offer, once more"
        await uow.commit()
    assert await version_of(request) == 3
    async with RequestsUnitOfWork() as uow:
        assert await uow.requests.update_rows(F("id") == request.id, delivered_to=None)
        assert await uow.requests.update_rows(
            F("id") == request.id, delivered_to=uuid4()
        )
        await uow.commit()
    assert await version_of(request) == 3
    async with RequestsUnitOfWork() as uow:
        await uow.requests.update_rows(F("id") == request.id, title="Bulk")
        await uow.commit()
    assert await version_of(request) == 4


async def test_a_stale_copy_is_refused_though_the_version_stays(tables: None) -> None:
    """Each write still checks the version it read (user report D2)."""
    request = await stored()
    async with RequestsUnitOfWork() as first, RequestsUnitOfWork() as second:
        mine = await first.requests.get(request.id)
        theirs = await second.requests.get(request.id)
        mine.title, theirs.delivered_to = "Mine", uuid4()
        await first.commit()
        with pytest.raises(ConcurrentUpdate):
            await second.commit()
    async with RequestsUnitOfWork() as first, RequestsUnitOfWork() as second:
        mine = await first.requests.get(request.id)
        theirs = await second.requests.get(request.id)
        mine.delivered_to, theirs.delivered_to = uuid4(), uuid4()
        await first.commit()
        await second.commit()  # Neither moved the version the other read.
    assert await version_of(request) == 2


def test_unversioned_is_a_field_of_one_column() -> None:
    """Money and encrypted fields are stored in more than one column."""

    class Priced(AggregateRoot[UUID]):
        price: Annotated[Money, Unversioned()]

    class Sealed(AggregateRoot[UUID]):
        note: Annotated[str | None, Encrypted(), Unversioned()] = None

    for model, name in ((Priced, "price"), (Sealed, "note")):
        table = table_for(
            model, f"framework_test_unversioned_{name}", metadata=MetaData()
        )
        with pytest.raises(ImproperlyConfigured, match=f"{name} is Unversioned"):
            map_imperatively(model, table)

    class Chosen(AggregateRoot[UUID]):
        seen: Annotated[bool, Unversioned()] = False

    table = table_for(Chosen, "framework_test_unversioned_chosen", metadata=MetaData())
    with pytest.raises(ImproperlyConfigured, match="version_id_generator"):
        map_imperatively(
            Chosen, table, version_id_generator=lambda version: version + 2
        )
