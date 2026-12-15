"""``Referenced``: a condition on the aggregate a reference names, in SQL and memory."""

from collections.abc import AsyncIterator, Iterator
from dataclasses import field
from typing import NewType
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Column, ForeignKey, MetaData
from sqlalchemy.ext.asyncio import AsyncSession

from domainkit.conf import override_settings
from domainkit.db import (
    SqlAlchemyRepository,
    SqlAlchemyUnitOfWork,
    children,
    connections,
    map_imperatively,
    table_for,
)
from domainkit.db.query import compile_criteria
from domainkit.ddd import (
    AggregateRoot,
    Entity,
    F,
    InMemoryRepository,
    InvalidQuery,
    Reference,
    Referenced,
    Selection,
    UnknownField,
)
from domainkit.ddd.query import Criteria
from domainkit.http.filters import Filter, FilterSet
from domainkit_tests.gadgets import (
    Color,
    Gadget,
    GadgetId,
    GadgetRepository,
    InMemoryGadgets,
    make_gadget,
    make_part,
)
from domainkit_tests.gadgets import metadata as gadget_metadata

pytestmark = pytest.mark.anyio

ReviewId = NewType("ReviewId", UUID)
MentionId = NewType("MentionId", UUID)


class Mention(Entity[MentionId]):
    """A child entity that references a gadget."""

    gadget_id: Reference[GadgetId]


class Review(AggregateRoot[ReviewId]):
    """An aggregate that references a gadget, and perhaps another review."""

    stars: int
    gadget_id: Reference[GadgetId]
    reply_to: Reference[ReviewId] | None = None
    mentions: list[Mention] = field(default_factory=list)


class Tally(AggregateRoot[int]):
    """An aggregate whose ids are numbers: no gadget's reference names one."""

    count: int


metadata = MetaData()
reviews = table_for(Review, "framework_test_reviews", metadata=metadata)
mentions = table_for(
    Mention,
    "framework_test_review_mentions",
    Column(
        "review_id",
        ForeignKey("framework_test_reviews.id", ondelete="CASCADE"),
        nullable=False,
    ),
    metadata=metadata,
)
map_imperatively(Mention, mentions)
map_imperatively(Review, reviews, properties={"mentions": children(Mention)})


class ReviewRepository(SqlAlchemyRepository[Review, ReviewId]):
    """Reviews in SQL."""


class ReviewsUnitOfWork(SqlAlchemyUnitOfWork):
    """One transaction over the gadgets and their reviews."""

    gadgets: GadgetRepository
    reviews: ReviewRepository

    def create_repositories(self, session: AsyncSession) -> None:
        """Bind both repositories."""
        self.gadgets = GadgetRepository(session)
        self.reviews = ReviewRepository(session)


@pytest.fixture
def database(database_url: str) -> Iterator[str]:
    """An empty database, selected in the settings."""
    with override_settings(DATABASES={"default": {"URL": database_url}}):
        yield database_url


@pytest.fixture
async def tables(database: str) -> AsyncIterator[None]:
    """The gadget and review tables, in the running loop's engine."""
    async with connections.engine().begin() as connection:
        await connection.run_sync(gadget_metadata.create_all)
        await connection.run_sync(metadata.create_all)
    yield
    await connections.close_all()


def made() -> tuple[Gadget, Gadget, Gadget]:
    """A red gadget, a blue one, and a blue one soft-deleted, which none reaches."""
    gone = make_gadget("gone", color=Color.BLUE)
    gone.mark_deleted()
    return (
        make_gadget("red", stock=5, parts=[make_part("X1")]),
        make_gadget("blue", color=Color.BLUE, stock=1, parts=[make_part("X2")]),
        gone,
    )


def review(
    stars: int,
    gadget: Gadget,
    *,
    reply_to: Review | None = None,
    mentioned: tuple[Gadget, ...] = (),
) -> Review:
    """A review of ``gadget``."""
    return Review(
        id=ReviewId(uuid4()),
        stars=stars,
        gadget_id=gadget.id,
        reply_to=None if reply_to is None else reply_to.id,
        mentions=[Mention(id=MentionId(uuid4()), gadget_id=g.id) for g in mentioned],
    )


def dataset(red: Gadget, blue: Gadget, gone: Gadget) -> list[Review]:
    """Reviews of each gadget, replies, and mentions."""
    first = review(5, red, mentioned=(blue,))
    second = review(2, blue)
    return [
        first,
        second,
        review(4, gone, mentioned=(gone, red)),
        review(1, red, reply_to=first),
        review(3, blue, reply_to=second, mentioned=(red,)),
        review(5, gone, reply_to=first),
    ]


def cases(
    gadgets: InMemoryGadgets, stored: InMemoryRepository[Review, ReviewId]
) -> list[Criteria]:
    """Conditions through each kind of reference, reading the fakes in memory."""

    def of_gadget(criteria: Criteria) -> Referenced:
        return Referenced("gadget_id", Gadget, criteria, gadgets)

    return [
        of_gadget(F("color") == Color.RED),
        ~of_gadget(F("color") == Color.RED),
        of_gadget(F("color") == Color.BLUE),  # Not GONE: it is deleted.
        ~of_gadget(F("color") == Color.BLUE),
        of_gadget(F("parts.sku") == "X2"),
        of_gadget(F("stock") > 1) & (F("stars") >= 3),
        of_gadget(F("stock") > 1) | (F("stars") == 4),
        Referenced("reply_to", Review, F("stars") == 5, stored),  # Its own table.
        ~Referenced("reply_to", Review, F("stars") == 5, stored),  # None: no reply.
        Referenced("reply_to", Review, of_gadget(F("color") == Color.BLUE), stored),
        Referenced("mentions.gadget_id", Gadget, F("name") == "red", gadgets),
        Referenced("mentions.gadget_id", Gadget, F("name") == "gone", gadgets),
        ~Referenced("mentions.gadget_id", Gadget, F("name") == "blue", gadgets),
    ]


async def test_a_condition_reaches_the_aggregate_a_reference_names(
    tables: None,
) -> None:
    """One query, the referenced fakes' answer (user report D2)."""
    red, blue, gone = made()
    items = dataset(red, blue, gone)
    async with ReviewsUnitOfWork() as uow:
        await uow.gadgets.add_all([red, blue, gone])
        await uow.reviews.add_all(items)
        await uow.commit()
    gadgets = InMemoryGadgets([red, blue, gone])
    stored = InMemoryRepository[Review, ReviewId](items)
    answers = []
    async with ReviewsUnitOfWork() as uow:
        for criteria in cases(gadgets, stored):
            expected = [each.id for each in await stored.filter(Selection(criteria))]
            found = [each.id for each in await uow.reviews.filter(Selection(criteria))]
            assert found == expected, criteria
            assert await uow.reviews.count(criteria) == len(expected), criteria
            answers.append(len(expected))
    assert answers == [2, 4, 2, 4, 2, 1, 3, 2, 4, 1, 2, 0, 5]
    same = Referenced("gadget_id", Gadget, F("color") == Color.RED)
    assert same == Referenced("gadget_id", Gadget, F("color") == Color.RED, gadgets)


async def test_a_referenced_condition_is_refused_where_it_cannot_hold() -> None:
    """Not a reference, ids of another type, a stray field, nothing to read."""
    reds = F("color") == Color.RED
    with pytest.raises(InvalidQuery, match=r"Review\.stars is not a Reference"):
        Referenced("stars", Gadget, reds).bind(Review)
    with pytest.raises(InvalidQuery, match="cannot name a Tally"):
        Referenced("gadget_id", Tally, F("count") == 1).bind(Review)
    with pytest.raises(UnknownField, match="Gadget has no field 'colour'"):
        Referenced("gadget_id", Gadget, F("colour") == "red").bind(Review)
    with pytest.raises(UnknownField):
        Referenced("gizmo_id", Gadget, reds).bind(Review)
    unread = Referenced("gadget_id", Gadget, reds)
    with pytest.raises(InvalidQuery, match="among="):
        unread.matches(review(1, made()[0]))
    with pytest.raises(InvalidQuery, match="Bind the criteria"):
        unread.evaluate(review(1, made()[0]))
    with pytest.raises(InvalidQuery, match="Bind the criteria"):
        compile_criteria(unread, Review, "sqlite")
    assert list(unread.conditions()) == []
    sql = str(compile_criteria(unread.bind(Review), Review, "postgresql"))
    assert "EXISTS" in sql
    assert "framework_test_gadgets_1.deleted_at IS NULL" in sql


async def test_a_filter_set_reaches_a_referenced_aggregate_in_sql(
    tables: None,
) -> None:
    """``Filter(referenced=...)``'s criteria, in one query (user report D2).

    The reviews of a blue gadget, of a gadget mentioned by name, and those
    of no gadget a read reaches (soft-deleted) meet neither.
    """

    class ReviewFilters(FilterSet):
        model = Review
        stars = Filter("gte")
        color = Filter("exact", referenced=("gadget_id", Gadget))
        mentioned = Filter(
            "exact", field="name", referenced=("mentions.gadget_id", Gadget)
        )

    red, blue, gone = made()
    items = dataset(red, blue, gone)
    async with ReviewsUnitOfWork() as uow:
        await uow.gadgets.add_all([red, blue, gone])
        await uow.reviews.add_all(items)
        await uow.commit()
    async with ReviewsUnitOfWork() as uow:
        blues = await uow.reviews.filter(ReviewFilters(color=Color.BLUE).query())
        loved = await uow.reviews.filter(
            ReviewFilters(stars__gte=3, mentioned="red").query()
        )

    assert {each.id for each in blues} == {items[1].id, items[4].id}
    assert {each.id for each in loved} == {items[2].id, items[4].id}
