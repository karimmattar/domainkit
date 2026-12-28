"""Lists that leave sealed the encrypted fields they never show (user report U21).

A page of card holders shown through a schema that reads neither card nor
passport opens neither: no key is read and nothing decrypted for them.
Where what the schema reads is not known, every field is opened, as
before 3.2, and the list answers as it did.
"""

import uuid
import warnings
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import contextmanager
from typing import Any, Final, Self
from uuid import UUID

import pytest
from fastapi import FastAPI
from pydantic import BaseModel, model_validator, root_validator
from starlette.requests import HTTPConnection

from domainkit.db import connections
from domainkit.http.access import Public
from domainkit.http.errors import install_exception_handlers
from domainkit.keys.ring import Keyring
from domainkit.resources import DomainSchema, ResourceRouter, schema_for
from domainkit.resources.routing import presenting
from domainkit.testing import AsyncTestClient
from domainkit_tests.sample_domains.cards.models import Cardholder
from domainkit_tests.sample_domains.cards.uow import Cardholders, CardsUnitOfWork
from domainkit_tests.support.keys import bank

__all__ = ["bank"]  # The fixture the tests take.

pytestmark = pytest.mark.anyio

PEOPLE: Final = 3
SEALED: Final = 3
"""Each holder's sealed fields: passport, card number, and API secret."""


class Named(BaseModel):
    """A holder's name, read from the aggregate's attributes."""

    id: UUID
    name: str


class WithCard(BaseModel):
    """A holder's name and card number."""

    id: UUID
    name: str
    card_number: str | None


class Checked(BaseModel):
    """A name, through a validator handed the aggregate itself."""

    id: UUID
    name: str

    @model_validator(mode="before")
    @classmethod
    def read(cls, value: Any) -> Any:  # noqa: ANN401 - pydantic's input.
        """Whatever the aggregate holds may be read here."""
        return value


class OwnDomainSchema(DomainSchema):
    """A derived schema with a ``from_domain`` of its own."""

    id: UUID
    name: str

    @classmethod
    def from_domain(cls, obj: object) -> Self:
        """Reads the passport too."""
        assert getattr(obj, "passport", None) is not None
        return cls(id=obj.id, name=obj.name)  # type: ignore[attr-defined]


class Reading(Cardholders):
    """A repository whose ``filter`` reads what it loads."""

    async def filter(self, query: Any = None) -> list[Cardholder]:  # noqa: ANN401
        """Each holder's card, read."""
        found = await super().filter(query)
        assert all(each.card_number for each in found)
        return found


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


@pytest.fixture
async def holders(bank: str) -> AsyncIterator[None]:
    """Three holders, each with a passport, a card, and a secret."""
    async with CardsUnitOfWork() as uow:
        for number in range(1, PEOPLE + 1):
            await uow.cardholders.add(
                Cardholder(
                    id=uuid.UUID(int=number),
                    name=f"Person {number}",
                    passport=f"P{number}",
                    card_number=f"41111111111{number:05d}",
                    api_secret=b"s",
                )
            )
        await uow.commit()
    yield
    await connections.close_all()


def served(**options: Any) -> AsyncTestClient:  # noqa: ANN401 - the router's.
    """A client of the card holders' resource made with ``options``."""
    repository = options.pop("repository", lambda uow: uow.cardholders)
    resource = ResourceRouter(
        "/holders",
        model=Cardholder,
        unit_of_work=CardsUnitOfWork,
        repository=repository,
        dependencies=[Public],
        **options,
    )
    app = FastAPI()
    install_exception_handlers(app)
    app.include_router(resource)
    return AsyncTestClient(app)


async def listed(client: AsyncTestClient) -> list[dict[str, Any]]:
    """The first page's items."""
    async with client:
        answer = await client.get("/holders")
    assert answer.status_code == 200, answer.text
    return answer.json()["items"]  # type: ignore[no-any-return]


async def test_a_derived_schema_lists_without_opening_anything(
    holders: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The done-when test: ``schema_for`` shows no sealed field, so none is opened."""
    with opened(monkeypatch) as texts:
        items = await listed(served())
    assert [each["name"] for each in items] == [
        f"Person {number}" for number in range(1, PEOPLE + 1)
    ]
    assert texts == []


async def test_an_export_leaves_them_sealed_too(
    holders: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each chunk an export reads leaves what the schema never shows."""
    client = served(exports=["csv"])
    with opened(monkeypatch) as texts:
        async with client:
            answer = await client.get("/holders", headers={"Accept": "text/csv"})
    assert answer.status_code == 200
    assert answer.text.count("Person ") == PEOPLE
    assert texts == []


async def test_a_field_the_schema_shows_is_opened_alone(
    holders: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``include`` names the card: it is opened, the passport and secret are not."""
    schema = schema_for(Cardholder, include=["id", "name", "card_number"])
    with opened(monkeypatch) as texts:
        items = await listed(served(schema=schema))
    assert [each["card_number"] for each in items] == [
        f"41111111111{number:05d}" for number in range(1, PEOPLE + 1)
    ]
    assert len(texts) == PEOPLE


@pytest.mark.parametrize(
    ("schema", "opens"), [(Named, 0), (WithCard, PEOPLE)], ids=["named", "with-card"]
)
async def test_a_schema_read_from_attributes_opens_what_it_names(
    holders: None, monkeypatch: pytest.MonkeyPatch, schema: type[BaseModel], opens: int
) -> None:
    """A schema of the project's own, read field by field, is known too."""
    with opened(monkeypatch) as texts:
        items = await listed(served(schema=schema))
    assert len(items) == PEOPLE
    assert len(texts) == opens


async def test_a_list_still_answers_where_what_is_read_is_not_known(
    holders: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each of these may read any field: every one is opened, as before 3.2."""
    monkeypatch.setattr(
        Cardholder,
        "card_end",
        property(lambda self: self.card_number[-4:]),
        raising=False,
    )

    class Ending(BaseModel):
        id: UUID
        card_end: str

    async def many(
        aggregates: Sequence[Cardholder], request: HTTPConnection
    ) -> list[Named]:
        assert all(each.passport for each in aggregates)
        return [Named(id=each.id, name=each.name) for each in aggregates]

    def present(holder: Cardholder) -> Named:
        assert holder.api_secret == b"s"
        return Named(id=holder.id, name=holder.name)

    cases: list[dict[str, Any]] = [
        {"schema": Ending},  # A property: it reads the card.
        {"schema": Checked},  # A validator handed the aggregate.
        {"schema": OwnDomainSchema},  # A from_domain of its own.
        {"schema": Named, "present": present},
        {"schema": Named, "present_many": many},
        {"schema": Named, "open_unshown_sealed": True},
        {"schema": Named, "repository": lambda uow: Reading(uow.session)},
    ]
    for options in cases:
        with opened(monkeypatch) as texts:
            items = await listed(served(**options))
        assert len(items) == PEOPLE, options
        assert len(texts) == PEOPLE * SEALED, options
    assert items[0]["name"] == "Person 1"


async def test_what_a_list_leaves_is_read_once_per_model(holders: None) -> None:
    """The fields are worked out at the first page, then kept."""
    resource = ResourceRouter(
        "/holders",
        model=Cardholder,
        unit_of_work=CardsUnitOfWork,
        repository=lambda uow: uow.cardholders,
        dependencies=[Public],
    )
    async with CardsUnitOfWork() as uow:
        left = presenting.left_sealed(resource, uow.cardholders)
        assert left == frozenset({"passport", "card_number", "api_secret"})
        assert resource.unshown_sealed == {Cardholder: left}
        assert presenting.left_sealed(resource, uow.cardholders) is left
        resource.present = lambda holder: Named(id=holder.id, name=holder.name)
        assert presenting.left_sealed(resource, uow.cardholders) == frozenset()


def test_read_attributes_knows_the_schemas_it_can() -> None:
    """``schema_for``'s fields; a plain schema's sources; None for the others."""
    derived = schema_for(Cardholder, include=["id", "name", "card_number"])
    assert presenting.read_attributes(derived) == {"id", "name", "card_number"}
    assert presenting.read_attributes(Named) == {"id", "name"}
    assert presenting.read_attributes(Checked) is None
    assert presenting.read_attributes(OwnDomainSchema) is None

    class WithDomain(BaseModel):
        id: UUID

        @classmethod
        def from_domain(cls, obj: object) -> Self:
            return cls(id=obj.id)  # type: ignore[attr-defined]

    assert presenting.read_attributes(WithDomain) is None


def test_code_handed_the_aggregate_before_the_fields_makes_it_unknown() -> None:
    """A v1 root validator, a model_validate or a core schema of its own."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # root_validator is deprecated, and runs.

        class Rooted(BaseModel):
            id: UUID

            @root_validator(pre=True)
            @classmethod
            def read(cls, value: Any) -> Any:  # noqa: ANN401 - pydantic's input.
                return value

    class Validating(BaseModel):
        id: UUID

        @classmethod
        def model_validate(cls, obj: Any, **options: Any) -> Self:  # noqa: ANN401
            return super().model_validate(obj, **options)

    class Cored(BaseModel):
        id: UUID

        @classmethod
        def __get_pydantic_core_schema__(cls, source: Any, handler: Any) -> Any:  # noqa: ANN401
            return handler(source)

    for schema in (Rooted, Validating, Cored):
        assert presenting.read_attributes(schema) is None, schema


async def test_a_v1_root_validator_reading_a_sealed_field_still_lists(
    holders: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review's case: ``pre=True`` is handed the aggregate, so all is opened."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")

        class Rooted(BaseModel):
            id: UUID
            name: str

            @root_validator(pre=True)
            @classmethod
            def read(cls, value: Any) -> Any:  # noqa: ANN401 - pydantic's input.
                assert getattr(value, "passport", None)
                return value

    with opened(monkeypatch) as texts:
        items = await listed(served(schema=Rooted))
    assert len(items) == PEOPLE
    assert len(texts) == PEOPLE * SEALED
