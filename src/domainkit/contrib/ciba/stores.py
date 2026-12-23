"""The CIBA tables, read and written in a ``CibaUnitOfWork``.

Every change of a request's state is one guarded update, so two phones,
two polls, or a phone and a poll racing never both win: the update that
matched no row lost.
"""

from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, delete, func, insert, or_, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from domainkit.contrib.devices import DevicesUnitOfWork
from domainkit.db import affected_rows

from .tables import assertions, clients, sign_in_requests

__all__ = ["CibaClient", "CibaUnitOfWork", "SignInRequest"]

PUSH = "push"
QR = "qr"
SIGN_IN = "sign_in"
STEP_UP = "step_up"
TRANSACTION = "transaction"
AUTHORIZATION = "authorization"
"""A request to confirm one act, its action authorization linked to it (ADR 0144)."""
DEVICE = "device"
"""A request to bind the asking phone's key (ADR 0137)."""


@dataclass(frozen=True, slots=True, repr=False)
class CibaClient:
    """An OIDC client that may ask users' phones: who, how it proves it, what for."""

    client_id: str
    name: str
    auth_method: str
    secret_digest: str | None
    jwks: str | None
    scopes: str
    created_at: datetime

    def __repr__(self) -> str:
        """The id, name and method: the digest and keys stay out of logs."""
        return (
            f"CibaClient(client_id={self.client_id!r}, name={self.name!r}, "
            f"auth_method={self.auth_method!r})"
        )

    @property
    def allowed_scopes(self) -> frozenset[str]:
        """The permission keys its tokens may carry."""
        return frozenset(self.scopes.split())


@dataclass(frozen=True, slots=True, repr=False)
class SignInRequest:
    """A sign-in a phone is asked to approve, as its row keeps it."""

    id: UUID
    handle_digest: str
    qr_digest: str | None
    client_id: str | None
    user_id: UUID | None
    channel: str
    scope: str
    binding_message: str | None
    match_code: str | None
    requester_ip: str | None
    requester_agent: str | None
    decoy: bool
    created_at: datetime
    expires_at: datetime
    interval: int
    last_polled_at: datetime | None
    claimed_at: datetime | None
    claimed_ip: str | None
    approved_at: datetime | None
    device_id: UUID | None
    denied_at: datetime | None
    reported: bool
    redeemed_at: datetime | None
    kind: str = SIGN_IN
    """``sign_in``, ``step_up``, ``transaction``, ``authorization``, or ``device``."""
    credential_digest: str | None = None
    """A step-up's, a transaction's, or an authorization's: the session that
    asked, which redeems it (a device's: the key it binds)."""
    sca_challenge_id: UUID | None = None
    """A transaction's: the ``auth.sca`` transaction it confirms."""
    same_network: str | None = None
    """A QR request's: what its page asked of a phone on another network,
    ``"warn"`` or ``"require"``; None: ``QR_SAME_NETWORK`` (ADR 0155)."""

    def __repr__(self) -> str:
        """The id, kind, channel and state: digests, addresses and codes stay out."""
        return (
            f"SignInRequest(id={self.id!r}, kind={self.kind!r}, "
            f"channel={self.channel!r}, state={self.state!r})"
        )

    @property
    def state(self) -> str:
        """``redeemed``, ``approved``, ``denied``, ``claimed``, or ``pending``."""
        if self.redeemed_at is not None:
            return "redeemed"
        if self.approved_at is not None:
            return "approved"
        if self.denied_at is not None:
            return "denied"
        if self.claimed_at is not None:
            return "claimed"
        return "pending"

    def expired(self, now: datetime) -> bool:
        """Whether its time is up at ``now``."""
        return now >= self.expires_at


def _row(row: object) -> SignInRequest:
    """The request a row of ``sign_in_requests`` keeps."""
    return SignInRequest(**row._mapping)  # type: ignore[attr-defined]


def _answerable() -> object:
    """Neither approved, denied, nor redeemed: the phone may still answer."""
    columns = sign_in_requests.c
    return and_(
        columns.approved_at.is_(None),
        columns.denied_at.is_(None),
        columns.redeemed_at.is_(None),
        columns.decoy.is_(False),
    )


class SignInRequestStore:
    """Sign-in requests."""

    def __init__(self, session: AsyncSession) -> None:
        """Work in ``session``."""
        self.session = session

    async def add(self, request: SignInRequest) -> SignInRequest:
        """Keep a new request."""
        await self.session.execute(
            insert(sign_in_requests).values(
                {field.name: getattr(request, field.name) for field in fields(request)}
            )
        )
        return request

    async def get(self, request_id: UUID) -> SignInRequest | None:
        """The request ``request_id`` names."""
        row = (
            await self.session.execute(
                select(sign_in_requests).where(sign_in_requests.c.id == request_id)
            )
        ).first()
        return None if row is None else _row(row)

    async def by_handle(self, digest: str) -> SignInRequest | None:
        """The request whose poll handle has the digest ``digest``."""
        row = (
            await self.session.execute(
                select(sign_in_requests).where(
                    sign_in_requests.c.handle_digest == digest
                )
            )
        ).first()
        return None if row is None else _row(row)

    async def by_qr(self, digest: str) -> SignInRequest | None:
        """The request whose QR code has the digest ``digest``, if unclaimed."""
        row = (
            await self.session.execute(
                select(sign_in_requests).where(sign_in_requests.c.qr_digest == digest)
            )
        ).first()
        return None if row is None else _row(row)

    async def waiting_for(
        self, user_id: UUID, now: datetime, *, withdrawn_since: datetime | None = None
    ) -> list[SignInRequest]:
        """The user's requests their phone may still answer, oldest first.

        With ``withdrawn_since``, the pushes asked after it that ended
        unanswered too: those their session withdrew, which the phone may
        still report.
        """
        columns = sign_in_requests.c
        live = columns.expires_at > now
        if withdrawn_since is not None:
            live = or_(
                live,
                and_(columns.channel == PUSH, columns.created_at > withdrawn_since),
            )
        rows = await self.session.execute(
            select(sign_in_requests)
            .where(
                columns.user_id == user_id,
                live,
                _answerable(),  # type: ignore[arg-type]
            )
            .order_by(columns.created_at, columns.id)
        )
        return [_row(row) for row in rows]

    async def live_pushes(self, user_id: UUID, now: datetime) -> int:
        """How many push requests of the user the phone may still answer."""
        return int(
            await self.session.scalar(
                select(func.count()).where(
                    sign_in_requests.c.user_id == user_id,
                    sign_in_requests.c.channel == PUSH,
                    sign_in_requests.c.expires_at > now,
                    _answerable(),  # type: ignore[arg-type]
                )
            )
            or 0
        )

    async def unanswered_asks(
        self, user_id: UUID, kinds: frozenset[str], since: datetime
    ) -> int:
        """How many of the user's requests of ``kinds`` since ``since`` are unanswered.

        Live or ended: what its session withdrew counts too.
        """
        columns = sign_in_requests.c
        return int(
            await self.session.scalar(
                select(func.count()).where(
                    columns.user_id == user_id,
                    columns.kind.in_(sorted(kinds)),
                    columns.created_at > since,
                    columns.approved_at.is_(None),
                    columns.denied_at.is_(None),
                )
            )
            or 0
        )

    async def reported_since(self, user_id: UUID, since: datetime) -> bool:
        """Whether the user reported a request after ``since``."""
        found = await self.session.scalar(
            select(sign_in_requests.c.id)
            .where(
                sign_in_requests.c.user_id == user_id,
                sign_in_requests.c.reported.is_(True),
                sign_in_requests.c.denied_at > since,
            )
            .limit(1)
        )
        return found is not None

    async def first_push_expiry(self, user_id: UUID, now: datetime) -> datetime | None:
        """When the first of the user's live push requests runs out, if any."""
        found: datetime | None = await self.session.scalar(
            select(func.min(sign_in_requests.c.expires_at)).where(
                sign_in_requests.c.user_id == user_id,
                sign_in_requests.c.channel == PUSH,
                sign_in_requests.c.expires_at > now,
                _answerable(),  # type: ignore[arg-type]
            )
        )
        return found

    async def unanswered_times(
        self, user_id: UUID, kinds: frozenset[str], since: datetime
    ) -> list[datetime]:
        """When each request ``unanswered_asks`` counts was made, oldest first."""
        columns = sign_in_requests.c
        found = await self.session.scalars(
            select(columns.created_at)
            .where(
                columns.user_id == user_id,
                columns.kind.in_(sorted(kinds)),
                columns.created_at > since,
                columns.approved_at.is_(None),
                columns.denied_at.is_(None),
            )
            .order_by(columns.created_at)
        )
        return list(found)

    async def last_report(self, user_id: UUID, since: datetime) -> datetime | None:
        """When the user last reported a request after ``since``, if they did."""
        found: datetime | None = await self.session.scalar(
            select(func.max(sign_in_requests.c.denied_at)).where(
                sign_in_requests.c.user_id == user_id,
                sign_in_requests.c.reported.is_(True),
                sign_in_requests.c.denied_at > since,
            )
        )
        return found

    async def lift_reports(self, user_id: UUID, since: datetime) -> int:
        """Take back the user's reports after ``since``; how many.

        Each request stays denied: only its report, which holds pushes
        back, is lifted.
        """
        result = await self.session.execute(
            update(sign_in_requests)
            .where(
                sign_in_requests.c.user_id == user_id,
                sign_in_requests.c.reported.is_(True),
                sign_in_requests.c.denied_at > since,
            )
            .values(reported=False)
        )
        return affected_rows(result)

    async def latest(self, user_id: UUID, limit: int) -> list[SignInRequest]:
        """The user's last ``limit`` requests, newest first."""
        columns = sign_in_requests.c
        rows = await self.session.execute(
            select(sign_in_requests)
            .where(columns.user_id == user_id)
            .order_by(columns.created_at.desc(), columns.id.desc())
            .limit(limit)
        )
        return [_row(row) for row in rows]

    async def claim(
        self, request_id: UUID, user_id: UUID, address: str | None, now: datetime
    ) -> bool:
        """Make the unclaimed QR request the user's; whether this claim won.

        Its code works once: the digest is cleared with the claim.
        """
        result = await self.session.execute(
            update(sign_in_requests)
            .where(
                sign_in_requests.c.id == request_id,
                sign_in_requests.c.user_id.is_(None),
                sign_in_requests.c.claimed_at.is_(None),
                sign_in_requests.c.expires_at > now,
                _answerable(),  # type: ignore[arg-type]
            )
            .values(user_id=user_id, claimed_at=now, claimed_ip=address, qr_digest=None)
        )
        return bool(affected_rows(result))

    async def approve(
        self, request_id: UUID, user_id: UUID, device_id: UUID, now: datetime
    ) -> bool:
        """Approve the user's request from ``device_id``; whether this answer won."""
        result = await self.session.execute(
            update(sign_in_requests)
            .where(
                sign_in_requests.c.id == request_id,
                sign_in_requests.c.user_id == user_id,
                sign_in_requests.c.expires_at > now,
                _answerable(),  # type: ignore[arg-type]
            )
            .values(approved_at=now, device_id=device_id)
        )
        return bool(affected_rows(result))

    async def deny(
        self,
        request_id: UUID,
        user_id: UUID,
        now: datetime,
        *,
        reported: bool,
        since: datetime | None = None,
    ) -> bool:
        """Deny the user's request; whether this answer won.

        Live, or, with ``since``, created after it: a withdrawn push the
        user reports.
        """
        columns = sign_in_requests.c
        live = columns.expires_at > now
        result = await self.session.execute(
            update(sign_in_requests)
            .where(
                columns.id == request_id,
                columns.user_id == user_id,
                live if since is None else or_(live, columns.created_at > since),
                _answerable(),  # type: ignore[arg-type]
            )
            .values(denied_at=now, reported=reported)
        )
        return bool(affected_rows(result))

    async def deny_waiting(self, user_id: UUID, now: datetime) -> int:
        """Deny every request of the user still waiting; how many."""
        result = await self.session.execute(
            update(sign_in_requests)
            .where(
                sign_in_requests.c.user_id == user_id,
                sign_in_requests.c.expires_at > now,
                _answerable(),  # type: ignore[arg-type]
            )
            .values(denied_at=now)
        )
        return affected_rows(result)

    async def end(self, request_id: UUID, now: datetime) -> None:
        """End the request at ``now``, unless scanned, answered, or ended already.

        Its initiator withdrew it: the phone can no longer answer it, nor
        anyone redeem it, and it is forgotten as an expired request is. An
        approved request stays redeemable: the phone answered first. A QR
        request a phone claimed stays for that phone to answer or report.
        """
        await self.session.execute(
            update(sign_in_requests)
            .where(
                sign_in_requests.c.id == request_id,
                sign_in_requests.c.claimed_at.is_(None),
                sign_in_requests.c.approved_at.is_(None),
                sign_in_requests.c.denied_at.is_(None),
                sign_in_requests.c.redeemed_at.is_(None),
                sign_in_requests.c.expires_at > now,
            )
            .values(expires_at=now)
        )

    async def polled(self, request_id: UUID, now: datetime, interval: int) -> bool:
        """Record a poll at ``now``; False if the last came within ``interval`` s."""
        columns = sign_in_requests.c
        result = await self.session.execute(
            update(sign_in_requests)
            .where(
                columns.id == request_id,
                columns.interval == interval,
                (columns.last_polled_at.is_(None))
                | (columns.last_polled_at <= now - timedelta(seconds=interval)),
            )
            .values(last_polled_at=now)
        )
        return bool(affected_rows(result))

    async def slow_down(self, request_id: UUID, now: datetime, step: int) -> None:
        """Make the initiator wait ``step`` seconds more between polls, from now."""
        await self.session.execute(
            update(sign_in_requests)
            .where(sign_in_requests.c.id == request_id)
            .values(interval=sign_in_requests.c.interval + step, last_polled_at=now)
        )

    async def redeem(self, request_id: UUID, now: datetime) -> bool:
        """Spend the approved request; whether this poll is the one that did.

        Not once it ended: a poll that read it before it expired, or before
        its initiator withdrew it, redeems nothing after.
        """
        result = await self.session.execute(
            update(sign_in_requests)
            .where(
                sign_in_requests.c.id == request_id,
                sign_in_requests.c.approved_at.is_not(None),
                sign_in_requests.c.redeemed_at.is_(None),
                sign_in_requests.c.expires_at > now,
            )
            .values(redeemed_at=now)
        )
        return bool(affected_rows(result))

    async def purge(self, before: datetime) -> int:
        """Forget requests that ended before ``before``; how many."""
        result = await self.session.execute(
            delete(sign_in_requests).where(sign_in_requests.c.expires_at < before)
        )
        return affected_rows(result)

    async def forget_user(self, user_id: UUID) -> int:
        """Forget every request of a user who is gone; how many."""
        result = await self.session.execute(
            delete(sign_in_requests).where(sign_in_requests.c.user_id == user_id)
        )
        return affected_rows(result)


class ClientStore:
    """CIBA clients."""

    def __init__(self, session: AsyncSession) -> None:
        """Work in ``session``."""
        self.session = session

    async def add(self, client: CibaClient) -> CibaClient:
        """Keep a new client."""
        await self.session.execute(
            insert(clients).values(
                {field.name: getattr(client, field.name) for field in fields(client)}
            )
        )
        return client

    async def get(self, client_id: str) -> CibaClient | None:
        """The client ``client_id`` names."""
        row = (
            await self.session.execute(
                select(clients).where(clients.c.client_id == client_id)
            )
        ).first()
        return None if row is None else CibaClient(**row._mapping)

    async def all(self) -> list[CibaClient]:
        """Every client, oldest first."""
        rows = await self.session.execute(
            select(clients).order_by(clients.c.created_at, clients.c.client_id)
        )
        return [CibaClient(**row._mapping) for row in rows]

    async def replace(self, client: CibaClient, **changes: object) -> CibaClient:
        """Change the client's stored fields."""
        changed = replace(client, **changes)  # type: ignore[arg-type]
        await self.session.execute(
            update(clients)
            .where(clients.c.client_id == client.client_id)
            .values(**changes)
        )
        return changed

    async def remove(self, client_id: str) -> bool:
        """Forget the client; whether there was one."""
        result = await self.session.execute(
            delete(clients).where(clients.c.client_id == client_id)
        )
        return bool(affected_rows(result))


class AssertionStore:
    """The ``jti`` of client assertions already used."""

    def __init__(self, session: AsyncSession) -> None:
        """Work in ``session``."""
        self.session = session

    async def use(self, client_id: str, jti: str, expires_at: datetime) -> bool:
        """Keep that ``jti`` was used; False if it was before (a replay)."""
        dialect = self.session.get_bind().dialect.name
        statement = (postgresql if dialect == "postgresql" else sqlite).insert(
            assertions
        )
        result = await self.session.execute(
            statement.values(client_id=client_id, jti=jti, expires_at=expires_at)
            .on_conflict_do_nothing(index_elements=["client_id", "jti"])
            .returning(assertions.c.jti)
        )
        return result.first() is not None

    async def purge(self, before: datetime) -> int:
        """Forget assertions that expired before ``before``; how many."""
        result = await self.session.execute(
            delete(assertions).where(assertions.c.expires_at < before)
        )
        return affected_rows(result)


class CibaUnitOfWork(DevicesUnitOfWork):
    """The devices unit of work, with the CIBA tables (on the same database)."""

    requests: SignInRequestStore
    clients: ClientStore
    assertions: AssertionStore

    def create_repositories(self, session: AsyncSession) -> None:
        """Bind the auth and device repositories, then the CIBA stores."""
        super().create_repositories(session)
        self.requests = SignInRequestStore(session)
        self.clients = ClientStore(session)
        self.assertions = AssertionStore(session)
