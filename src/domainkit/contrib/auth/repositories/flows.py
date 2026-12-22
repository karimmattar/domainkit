"""Signups and password resets in steps, by the digest of their token (ADR 0204)."""

import dataclasses
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..tables import auth_flows
from ..tokens import utc_now
from ._shared import changed_rows


@dataclass(frozen=True, slots=True)
class StepFlow:
    """A signup or a password reset a client goes through in steps.

    Found by the digest of its token (``id``); the token itself is never
    stored. Its ``repr`` names its kind and step alone: the rest is
    personal data, or opens it.
    """

    id: str = dataclasses.field(repr=False)
    kind: str
    """``signup`` or ``password_reset``."""
    next_step: str
    """``verify_email``, ``verify_mobile``, or ``set_password``."""
    target: str = dataclasses.field(repr=False)
    """The HMAC of where its code goes (``codes.target_of``)."""
    signup_id: UUID | None = dataclasses.field(repr=False)
    user_id: UUID | None = dataclasses.field(repr=False)
    identifier: str | None = dataclasses.field(repr=False)
    """A reset's identifier as given, to send its code again."""
    sent_at: datetime = dataclasses.field(repr=False)
    created_at: datetime = dataclasses.field(repr=False)
    expires_at: datetime = dataclasses.field(repr=False)

    def expired(self, now: datetime | None = None) -> bool:
        """Whether it can no longer be resumed."""
        return self.expires_at <= (now or utc_now())


class StepFlowStore:
    """Flows in ``domainkit_auth_flows``; the caller commits."""

    def __init__(self, session: AsyncSession) -> None:
        """Work in ``session``."""
        self.session = session

    async def add(self, flow: StepFlow) -> StepFlow:
        """Store ``flow``."""
        await self.session.execute(
            insert(auth_flows).values(
                {
                    field.name: getattr(flow, field.name)
                    for field in dataclasses.fields(flow)
                }
            )
        )
        return flow

    async def get(self, digest: str, *, now: datetime | None = None) -> StepFlow | None:
        """The live flow whose token has ``digest``; None if none, or expired."""
        row = (
            await self.session.execute(
                select(auth_flows).where(
                    auth_flows.c.id == digest,
                    auth_flows.c.expires_at > (now or utc_now()),
                )
            )
        ).first()
        return None if row is None else StepFlow(**row._mapping)

    async def advance(
        self,
        flow: StepFlow,
        *,
        next_step: str,
        expires_at: datetime,
        user_id: UUID | None = None,
    ) -> bool:
        """Move ``flow`` from its step to ``next_step``; False if it moved already.

        One statement, guarded by the step it was at: two requests at once
        cannot both move it.
        """
        values: dict[str, object] = {"next_step": next_step, "expires_at": expires_at}
        if user_id is not None:
            values["user_id"] = user_id
        result = await self.session.execute(
            update(auth_flows)
            .where(auth_flows.c.id == flow.id, auth_flows.c.next_step == flow.next_step)
            .values(values)
        )
        return changed_rows(result) == 1

    async def sent(
        self, flow: StepFlow, *, at: datetime, expires_at: datetime | None = None
    ) -> bool:
        """Record that ``flow`` sent a code ``at``; False if another just did.

        Guarded by when it last sent one: two resends at once send once.
        """
        values: dict[str, object] = {"sent_at": at}
        if expires_at is not None:
            values["expires_at"] = expires_at
        result = await self.session.execute(
            update(auth_flows)
            .where(auth_flows.c.id == flow.id, auth_flows.c.sent_at == flow.sent_at)
            .values(values)
        )
        return changed_rows(result) == 1

    async def finish(self, flow: StepFlow, *, now: datetime | None = None) -> bool:
        """Delete ``flow`` at its step; False if another request finished it.

        Its last step claims it so: a token works once.
        """
        result = await self.session.execute(
            delete(auth_flows).where(
                auth_flows.c.id == flow.id,
                auth_flows.c.next_step == flow.next_step,
                auth_flows.c.expires_at > (now or utc_now()),
            )
        )
        return changed_rows(result) == 1

    async def clear_expired(self, now: datetime | None = None) -> int:
        """Delete the flows that can no longer be resumed; return how many."""
        result = await self.session.execute(
            delete(auth_flows).where(auth_flows.c.expires_at <= (now or utc_now()))
        )
        return changed_rows(result)
