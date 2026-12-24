"""Transactions authorized for one amount and one payee (PSD2's dynamic linking).

Deprecated in 2.15, removed in 3.0 (ADR 0144's amendment): declare a
payment as an ``Action`` instead (``docs/upgrading.md``,
"Move from auth.sca to action authorizations"). This module is ``auth.sca``'s
implementation; ``domainkit.contrib.auth.sca``, its public path, warns of
each name read through it, and its routes answer with ``Deprecation``
and ``Link`` headers and warn. Auth's own code (the
routes ``account_router`` mounts, ``auth.integration``) reads it here,
unwarned.

Strong customer authentication of a payment must be bound to its amount
and its payee: the code the user's authentication produces is specific to
both, and any change to either makes it fail (PSD2 RTS, Article 5). A use
case asks for an authorization, the user confirms it with a second
factor, and the use case spends it on that very transaction::

    from domainkit.contrib.auth.sca import consume_authorization, request_authorization

    challenge = await request_authorization(
        user.id, Money.of("250.00", "EUR"), "DE89370400440532013000", purpose="transfer"
    )
    # The client shows the amount and payee (GET /sca/{id}), and the user
    # confirms with a code: POST /sca/{id}/confirm answers the authorization.

    await consume_authorization(
        authorization, user_id=user.id, amount=amount, payee=payee, purpose="transfer"
    )  # Refused (403 transaction_not_authorized) for any other amount or payee.

How it is bound (ADR 0122): the request is a stored row (the user, the
amount and currency, the payee, the purpose, the expiry). Confirming it
returns ``<id>.<code>``, the code an HMAC-SHA256, under a key derived from
``SECRET_KEY``, of the canonical encoding of the row's id (a random nonce),
user, currency, amount, payee, and purpose. Spending it recomputes the code
from the values the use case is about to act on and checks it, then marks
the row used in one statement, so it works once, by one caller, within
``AUTH.SCA.TTL``. A substituted amount or payee fails the code, and voids
the authorization; a replay finds the row used; a row edited after its
confirmation fails the code too.

Spend the authorization before the transaction acts, in a transaction of
its own: a transfer that fails after it needs a new authorization, never
a second use of the old one.
"""

import base64
import hashlib
import hmac
import json
import re
import warnings
from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime
from typing import Final, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from domainkit.ddd import BusinessRuleViolation, NotFound, PermissionDenied
from domainkit.deprecation import DomainkitDeprecationWarning
from domainkit.http.access import IsUnscoped, Require
from domainkit.http.errors import APIError, error_responses
from domainkit.http.versioning import Deprecation
from domainkit.money import Money
from domainkit.signing import derive_keys

from ._http import PASSWORD_MAX_LENGTH, no_store
from .access import AuthenticatedUser
from .events import TransactionAuthorizationUsed, TransactionAuthorized
from .models import UserId
from .repositories import ScaChallenge
from .settings import auth_settings
from .stepup import verify_factors
from .tables import PAYEE_MAX_LENGTH, PURPOSE_MAX_LENGTH
from .throttling import audit_refusal
from .tokens import utc_now
from .uow import AuthUnitOfWork

KEY_PURPOSE: Final = "auth.sca"
"""What the key of authentication codes is derived for."""
ENCODING: Final = "domainkit.sca.v1"
"""Starts every canonical encoding: a later one never matches it."""
PURPOSE: Final = re.compile(r"[a-z][a-z0-9_.:-]*")
"""A purpose: a lower-case name, such as ``transfer`` or ``payments.payout``."""
MAX_PLACES: Final = 4
"""The most places an amount may have: the table's scale."""
ACTION: Final = "auth.sca"
"""The audit trail's action for refused authorizations."""

DEPRECATED: Final = Deprecation(
    since=date(2026, 12, 22),
    link="https://github.com/karimmattar/domainkit/blob/main/docs/upgrading.md"
    "#move-from-authsca-to-action-authorizations",
)
"""``/sca/{id}`` and ``/sca/{id}/confirm``: deprecated in 2.15, gone in 3.0."""
ROUTES_WARNING: Final = (
    "The auth.sca routes (/sca/{id}, /sca/{id}/confirm) are deprecated: declare "
    "the payment as an Action, ask for its authorization (POST <the route's "
    "path>/authorization), and confirm it at POST /authorizations/{id}/confirm; "
    "see docs/upgrading.md. The routes are removed in domainkit 3.0."
)

router = APIRouter(tags=["auth"])
DEPENDENCIES: Final = [Depends(Require(IsUnscoped())), Depends(DEPRECATED)]


class TransactionNotAuthorized(PermissionDenied):
    """No authorization holds for this transaction: get one, then try again (403).

    The authorization is unknown, another user's, unconfirmed, expired,
    used, or for another amount, payee, or purpose.
    """

    code = "transaction_not_authorized"

    def __init__(self) -> None:
        """Say what to do, and nothing of why."""
        super().__init__(
            "This transaction is not authorized: confirm its amount and payee, "
            "then try again."
        )


class InvalidTransaction(BusinessRuleViolation):
    """The amount, payee, or purpose cannot be authorized as given."""

    code = "invalid_transaction"


class TransactionNotFound(NotFound):
    """No transaction of the user waits under that id (404)."""

    code = "transaction_not_found"


async def request_authorization(
    user_id: UUID, amount: Money, payee: str, *, purpose: str
) -> ScaChallenge:
    """Store a transaction for ``user_id`` to confirm, for ``AUTH.SCA.TTL``.

    Show the user what they confirm (``GET /sca/{id}``): its amount and
    payee, as the use case will act on them.

    Raises:
        InvalidTransaction: The amount is not positive, or its currency has
            more than 4 places (the table's scale); the payee is empty, too
            long, or holds control characters; or the purpose is not a
            lower-case name.
    """
    _check(amount, payee, purpose)
    async with AuthUnitOfWork() as uow:
        challenge = await uow._sca.add(
            user_id, amount, payee, purpose, ttl=auth_settings().SCA.TTL
        )
        await uow.commit()
    return challenge


async def consume_authorization(
    authorization: str,
    *,
    user_id: UUID,
    amount: Money,
    payee: str,
    purpose: str,
) -> ScaChallenge:
    """Spend ``authorization`` on this transaction, once; return what it was for.

    It holds only for ``user_id``, the exact ``amount`` (currency
    included), ``payee``, and ``purpose`` its user confirmed, before it
    expires, and once. An authorization used for anything else is voided:
    any change asks for a new one. Call it before the transaction acts.

    Raises:
        TransactionNotAuthorized: It does not hold for this transaction.
    """
    challenge_id, code = _parsed(authorization)
    async with AuthUnitOfWork() as uow:
        challenge = await uow._sca.get(challenge_id)
        if challenge is None or not _usable(challenge, code, user_id):
            reason: str | None = "invalid_authorization"
        else:
            reason = await _spend(uow, challenge, code, user_id, amount, payee, purpose)
            await uow.commit()
    if reason is not None:
        await audit_refusal(ACTION, reason)
        raise TransactionNotAuthorized
    return cast(ScaChallenge, challenge)  # Spent: it was stored.


def _usable(challenge: ScaChallenge, code: str, user_id: UUID) -> bool:
    """Whether ``user_id`` may spend ``challenge`` with ``code``.

    Not another user's, unconfirmed, used, expired, or changed since its
    confirmation (the code no longer covers the row).
    """
    return (
        challenge.user_id == user_id
        and challenge.confirmed_at is not None
        and challenge.consumed_at is None
        and not challenge.expired()
        and _matches(code, challenge)
    )


async def _spend(
    uow: AuthUnitOfWork,
    challenge: ScaChallenge,
    code: str,
    user_id: UUID,
    amount: Money,
    payee: str,
    purpose: str,
) -> str | None:
    """Spend ``challenge`` on these values; why it was refused, or None.

    It is spent either way: values other than those confirmed void it.
    """
    asked = replace(
        challenge, user_id=user_id, amount=amount, payee=payee, purpose=purpose
    )
    bound = _matches(code, asked)
    if not await uow._sca.consume(challenge.id, utc_now()):
        return "used"
    if not bound:
        return "changed"
    stored = await uow.users.get(UserId(user_id))
    stored.record(
        TransactionAuthorizationUsed(
            user_id=user_id, challenge_id=challenge.id, purpose=purpose
        )
    )
    return None


class ScaConfirmIn(BaseModel):
    """A code of the authenticator app, and the password where it is asked."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64, repr=False)
    password: str | None = Field(
        default=None, min_length=1, max_length=PASSWORD_MAX_LENGTH, repr=False
    )
    """Needed with ``AUTH.SCA.METHODS = ("pwd", "otp")``; ignored otherwise."""


class ScaChallengeOut(BaseModel):
    """What the user is asked to confirm."""

    id: UUID
    amount: Money
    payee: str
    purpose: str
    expires_at: datetime
    confirmed: bool


class AuthorizationOut(BaseModel):
    """The authorization: hand it to the use case that acts, once."""

    authorization: str = Field(repr=False)
    expires_at: datetime


@router.get(
    "/sca/{challenge_id}",
    dependencies=DEPENDENCIES,
    responses=error_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_404_NOT_FOUND),
)
async def show_transaction(
    challenge_id: UUID, user: AuthenticatedUser
) -> ScaChallengeOut:
    """The amount, payee, and purpose of one of the user's transactions.

    Deprecated in 2.15, removed in 3.0: ``GET /authorizations/{id}``.
    """
    _warn_of_routes()
    challenge = await _own(challenge_id, user.id)
    return ScaChallengeOut(
        id=challenge.id,
        amount=challenge.amount,
        payee=challenge.payee,
        purpose=challenge.purpose,
        expires_at=challenge.expires_at,
        confirmed=challenge.confirmed_at is not None,
    )


@router.post(
    "/sca/{challenge_id}/confirm",
    dependencies=DEPENDENCIES,
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def confirm_transaction(
    challenge_id: UUID,
    body: ScaConfirmIn,
    request: Request,
    response: Response,
    user: AuthenticatedUser,
) -> AuthorizationOut:
    """Confirm a transaction with a second factor; return its authorization.

    Deprecated in 2.15, removed in 3.0: ``POST /authorizations/{id}/confirm``.
    """
    _warn_of_routes()
    no_store(response)
    challenge = await _own(challenge_id, user.id)
    _unconfirmed(challenge)
    methods = tuple(sorted(auth_settings().SCA.METHODS))

    async def confirm(uow: AuthUnitOfWork) -> bool:
        return await _record_confirmation(uow, challenge, methods)

    if challenge.expired() or not await verify_factors(
        request,
        user,
        methods,
        code=body.code,
        password=body.password,
        action=ACTION,
        then=confirm,
    ):
        raise _expired()
    return AuthorizationOut(
        authorization=_authorization(challenge), expires_at=challenge.expires_at
    )


def _warn_of_routes() -> None:
    """Warn that the ``auth.sca`` routes go in 3.0, at each use.

    No state of its own: Python's filters show a ``DeprecationWarning``
    once a place, or not at all outside tests, and a project's tests that
    turn it into an error fail at each use.
    """
    warnings.warn(ROUTES_WARNING, DomainkitDeprecationWarning, stacklevel=2)


async def sca_transaction(challenge_id: UUID, user_id: UUID) -> ScaChallenge:
    """The user's transaction ``challenge_id``: its amount, payee, and state.

    Raises:
        TransactionNotFound: There is none, or it is another user's.
    """
    return await _own(challenge_id, user_id)


async def confirm_transaction_with(
    challenge: ScaChallenge, methods: Iterable[str]
) -> str:
    """Confirm ``challenge``, which ``methods`` proved; return its authorization.

    For an app that proves a factor auth does not check itself, such as a
    bound phone's approval (``hwk``): the caller proved ``methods``, and
    checked they stand for what ``AUTH.SCA.METHODS`` asks. The
    authorization is ``<id>.<code>``, as ``/sca/{id}/confirm`` answers it.

    Raises:
        APIError: 409 ``transaction_confirmed``: confirmed or used already;
            409 ``transaction_expired``: it can no longer be confirmed.
    """
    _unconfirmed(challenge)
    proven = tuple(sorted(set(methods)))
    async with AuthUnitOfWork() as uow:
        confirmed = not challenge.expired() and await _record_confirmation(
            uow, challenge, proven
        )
        if confirmed:
            await uow.commit()
    if not confirmed:
        raise _expired()
    return _authorization(challenge)


def _unconfirmed(challenge: ScaChallenge) -> None:
    """Refuse a transaction confirmed or used already.

    Raises:
        APIError: 409 ``transaction_confirmed``.
    """
    if challenge.confirmed_at is not None or challenge.consumed_at is not None:
        raise APIError(
            status.HTTP_409_CONFLICT,
            "This transaction was confirmed already.",
            code="transaction_confirmed",
        )


def _expired() -> APIError:
    """409 ``transaction_expired``: confirm it no more; start it again."""
    return APIError(
        status.HTTP_409_CONFLICT,
        "This transaction can no longer be confirmed; start it again.",
        code="transaction_expired",
    )


async def _record_confirmation(
    uow: AuthUnitOfWork, challenge: ScaChallenge, methods: tuple[str, ...]
) -> bool:
    """Confirm ``challenge`` by ``methods`` in ``uow``; False if it no longer can."""
    if not await uow._sca.confirm(challenge.id, utc_now(), methods):
        return False
    stored = await uow.users.get(UserId(challenge.user_id))
    stored.record(
        TransactionAuthorized(
            user_id=challenge.user_id,
            challenge_id=challenge.id,
            purpose=challenge.purpose,
            methods=methods,
        )
    )
    return True


def _authorization(challenge: ScaChallenge) -> str:
    """``<id>.<code>``: what spends ``challenge``, once."""
    return f"{challenge.id}.{authentication_code(challenge)}"


def authentication_code(challenge: ScaChallenge, key: bytes | None = None) -> str:
    """The code that binds an authorization to ``challenge``'s values.

    HMAC-SHA256 of ``canonical(challenge)`` under a key derived from
    ``SECRET_KEY`` (or ``key``), in base64url without padding.
    """
    secret = derive_keys(KEY_PURPOSE)[0] if key is None else key
    digest = hmac.new(secret, canonical(challenge), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def canonical(challenge: ScaChallenge) -> bytes:
    """The bytes an authentication code covers: one encoding per transaction.

    A JSON array of the encoding's name, the id (the nonce), the user, the
    currency's code, the amount in fixed point with the currency's places,
    the payee exactly as given, and the purpose.
    """
    return json.dumps(
        [
            ENCODING,
            str(challenge.id),
            str(challenge.user_id),
            challenge.amount.currency.code,
            format(challenge.amount.amount, "f"),
            challenge.payee,
            challenge.purpose,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()


def _parsed(authorization: str) -> tuple[UUID, str]:
    """The challenge's id and the code of ``<id>.<code>``.

    A malformed id is the nil UUID, which no transaction has (``uuid4``).
    """
    head, _, code = authorization.partition(".")
    try:
        return UUID(head), code
    except ValueError:
        return UUID(int=0), code


def _matches(code: str, challenge: ScaChallenge) -> bool:
    """Whether ``code`` is the authentication code of ``challenge``, under any key."""
    return any(
        hmac.compare_digest(code.encode(), authentication_code(challenge, key).encode())
        for key in derive_keys(KEY_PURPOSE)
    )


async def _own(challenge_id: UUID, user_id: UUID) -> ScaChallenge:
    """The user's transaction ``challenge_id``.

    Raises:
        TransactionNotFound: There is none, or it is another user's.
    """
    async with AuthUnitOfWork() as uow:
        challenge = await uow._sca.get(challenge_id)
    if challenge is None or challenge.user_id != user_id:
        raise TransactionNotFound("No such transaction.")
    return challenge


def _check(amount: Money, payee: str, purpose: str) -> None:
    """Refuse what cannot be authorized as given.

    Raises:
        InvalidTransaction: See ``request_authorization``.
    """
    if amount.amount <= 0:
        raise InvalidTransaction("A transaction's amount must be more than zero.")
    if amount.currency.minor_units > MAX_PLACES:
        raise InvalidTransaction(
            f"A transaction's currency may have {MAX_PLACES} places at most."
        )
    if not 0 < len(payee) <= PAYEE_MAX_LENGTH or not payee.isprintable():
        raise InvalidTransaction(
            f"A payee is 1 to {PAYEE_MAX_LENGTH} printable characters."
        )
    if len(purpose) > PURPOSE_MAX_LENGTH or not PURPOSE.fullmatch(purpose):
        raise InvalidTransaction(
            "A purpose is a lower-case name, such as transfer or payments.payout."
        )
