"""Deliveries a receiver took: each one's work done once, however often it comes.

A sender delivers at least once: the same delivery may come again, after a
timeout or a replay. Check its signature (``signing.verify``), then, in the
unit of work that does its work, take it::

    delivery_id = verify(secret, request.headers, body, scheme=PARTNER)
    async with OrdersUnitOfWork() as uow:
        if not await received(uow, delivery_id, sender="partner"):
            return  # taken before: answer 2xx, do nothing
        ...  # the delivery's work
        await uow.commit()

``received`` writes ``(sender, delivery_id)`` in that unit of work's
transaction, so it commits with the work or rolls back with it. A second
delivery of the same id, at the same time, waits for the first's
transaction and finds it taken; if the first rolled back, the second takes
it. The unit of work must be on the webhooks' database
(``DATABASE_ROUTING['webhooks']``). Ids are kept
``RECEIPT_RETENTION_SECONDS`` (30 days), then deleted by the hourly purge.
"""

from datetime import timedelta
from typing import Any, Final

from sqlalchemy import delete, select, tuple_
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from domainkit import clock
from domainkit.apps import registry
from domainkit.db import SqlAlchemyUnitOfWork, connections
from domainkit.ddd import ReadOnlyError
from domainkit.exceptions import ImproperlyConfigured

from .tables import receipts

__all__ = ["received"]

WEBHOOKS: Final = "domainkit.contrib.webhooks"
MAX_ID_LENGTH: Final = 255
MAX_SENDER_LENGTH: Final = 64
PURGE_BATCH: Final = 5000
"""Receipts the purge deletes at a time."""


async def received(
    uow: SqlAlchemyUnitOfWork, delivery_id: str, *, sender: str = ""
) -> bool:
    """Take the delivery ``delivery_id`` of ``sender`` in ``uow``; whether it is new.

    False when ``uow``'s transaction, or one committed before, took it.
    Call it inside ``uow`` (``async with uow:``), before its commit, with
    the id ``verify`` returned: an id from a delivery whose signature was
    not checked lets anyone use up the ids to come.

    Raises:
        ImproperlyConfigured: ``domainkit.contrib.webhooks`` is not
            installed, or ``uow`` is on another database.
        ReadOnlyError: ``uow`` is read-only.
        ValueError: ``delivery_id`` is empty or longer than 255
            characters, or ``sender`` longer than 64.
        RuntimeError: ``uow`` is not open.
    """
    if not delivery_id or len(delivery_id) > MAX_ID_LENGTH:
        raise ValueError("A delivery's id is 1 to 255 characters.")
    if len(sender) > MAX_SENDER_LENGTH:
        raise ValueError("A sender's name is at most 64 characters.")
    session = _session(uow)
    dialect = session.get_bind().dialect.name
    insert = (postgresql if dialect == "postgresql" else sqlite).insert
    statement: Any = (
        insert(receipts)
        .values(sender=sender, delivery_id=delivery_id, received_at=clock.now())
        .on_conflict_do_nothing(index_elements=["sender", "delivery_id"])
    )
    result = await session.execute(statement)
    return bool(result.rowcount)  # type: ignore[attr-defined]


def _session(uow: SqlAlchemyUnitOfWork) -> AsyncSession:
    """The open session of ``uow``, if it may take deliveries."""
    if not registry.is_installed(WEBHOOKS):
        raise ImproperlyConfigured(
            "received() keeps the deliveries taken in domainkit.contrib.webhooks' "
            "tables: add it to INSTALLED_DOMAINS."
        )
    from .delivery import webhooks_alias

    alias = webhooks_alias()
    if uow.alias != alias:
        raise ImproperlyConfigured(
            f"Deliveries taken live in {alias!r} (DATABASE_ROUTING['webhooks']), "
            f"and the unit of work in {uow.alias!r}: take a delivery in a unit "
            "of work on the webhooks' database."
        )
    if uow.readonly:
        raise ReadOnlyError(
            f"{type(uow).__name__} is read-only; deliveries are taken in one "
            "that writes."
        )
    session: AsyncSession | None = getattr(uow, "session", None)
    if session is None:
        raise RuntimeError("Take a delivery inside the unit of work: async with uow.")
    return session


async def purge_receipts(retention: timedelta) -> int:
    """Delete the receipts older than ``retention``; how many."""
    from .delivery import webhooks_alias

    cutoff = clock.now() - retention
    removed = 0
    async with connections.engine(webhooks_alias()).begin() as connection:
        while True:
            batch = (
                select(receipts.c.sender, receipts.c.delivery_id)
                .where(receipts.c.received_at < cutoff)
                .limit(PURGE_BATCH)
            )
            rows = (await connection.execute(batch)).all()
            if rows:
                key = tuple_(receipts.c.sender, receipts.c.delivery_id)
                await connection.execute(
                    delete(receipts).where(key.in_([tuple(row) for row in rows]))
                )
            removed += len(rows)
            if len(rows) < PURGE_BATCH:
                return removed
