"""Logins with a second factor: an authenticator app (TOTP), and recovery codes.

Needs the ``mfa`` extra (``cryptography``). Mount the router next to the
one that logs in::

    from domainkit.contrib.auth.mfa import router as mfa_router

    router.include_router(mfa_router, prefix="/auth")

- ``POST /mfa/totp`` (a user, with the password) starts enrolment: a new
  secret, in base 32 and as an ``otpauth://`` URI for a QR code.
- ``POST /mfa/totp/confirm`` with a first code from the app turns the
  second factor on, and returns recovery codes, shown once; every other
  login and token of the user ends.
- From then on, ``/login`` (and ``/session``) answer 202 with an
  ``mfa_token``: a signed challenge that works for ``AUTH.MFA.CHALLENGE_TTL``
  and ends once the login is done. ``POST /mfa/login`` with it and a code
  (or a recovery code) returns the tokens.
- ``POST /mfa/totp/disable`` and ``POST /mfa/recovery-codes`` need the
  password and a code; ``GET /mfa`` says whether it is on.

A code works once: its step is recorded, and an earlier or equal step is
refused. Recovery codes are stored as digests and work once. Secrets are
encrypted under a key derived from ``SECRET_KEY`` (``domainkit.encryption``). Wrong
codes count against ``AUTH.MFA.RATE`` per user and, at ``/mfa/login``,
against ``AUTH.MFA.ADDRESS_RATE`` per client address, once the challenge
holds; codes that work are not counted. Challenges that do not hold count
against ``AUTH.LOGIN_RATE`` per client address, after they are checked;
wrong passwords count against ``AUTH.LOGIN_RATE``. Credentials limited to
scopes cannot change the factors. Turning it on or off, new recovery codes,
used ones, and refusals are audited.
"""

import hashlib
import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Final, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from domainkit import clock
from domainkit.conf import settings
from domainkit.encryption import DecryptionFailed, SecretBox
from domainkit.http.access import IsUnscoped, Public, Require
from domainkit.http.errors import APIError, error_responses
from domainkit.log import SECURITY_LOGGER

from . import totp
from ._http import PASSWORD_MAX_LENGTH, credentials_of, no_store, password_throttle
from .access import AuthenticatedUser
from .api import (
    MfaChallengeOut,
    TokenOut,
    changed_on_first_use,
    device_logins_kept,
    issue_login,
    password_holds,
    token_out,
)
from .devices import hand_out
from .events import MfaDisabled, MfaEnabled, RecoveryCodesRegenerated, RecoveryCodeUsed
from .gates import MANAGES_LOGINS, pass_login_gates
from .models import AbstractBaseUser, UserId
from .onetime import TOKEN_MAX_LENGTH, UserTokenGenerator
from .repositories import TotpDevice
from .settings import auth_settings
from .throttling import (
    Attempt,
    Limit,
    address_key,
    attempt,
    audit_refusal,
    count_failure,
)
from .tokens import PWD_OTP, LoginMethod
from .uow import AuthUnitOfWork

__all__ = [
    "router",
]

RECOVERY_ALPHABET: Final = "abcdefghijklmnopqrstuvwxyz234567"
RECOVERY_LENGTH: Final = 16
"""Characters of a recovery code: 80 random bits, in groups of four."""
BOX_PURPOSE: Final = "domainkit.auth.totp"
"""What the key that encrypts TOTP secrets is derived for."""
TOO_MANY: Final = "Too many attempts; try again later."
"""The detail of a throttled code check."""

type Method = Literal["totp", "recovery"]

security_logger = logging.getLogger(SECURITY_LOGGER)
router = APIRouter(tags=["auth"])
UNSCOPED: Final = [Depends(Require(IsUnscoped()))]
"""Changes to the factors need credentials that scopes do not limit."""


class MfaChallengeTokenGenerator(UserTokenGenerator):
    """The challenge between a password and a code: it ends with the login."""

    salt = "domainkit.auth.mfa_challenge"

    def state(self, user: AbstractBaseUser) -> tuple[object, ...]:
        """The password hash, last login, and status: logging in ends it."""
        return (user.password.value, user.last_login, user.is_active)

    def max_age(self) -> timedelta:
        """``AUTH.MFA.CHALLENGE_TTL``."""
        return auth_settings().MFA.CHALLENGE_TTL


challenges: Final = MfaChallengeTokenGenerator()


class MfaLoginIn(BaseModel):
    """The challenge from logging in, and a code."""

    model_config = ConfigDict(extra="forbid")

    mfa_token: str = Field(min_length=1, max_length=TOKEN_MAX_LENGTH, repr=False)
    code: str = Field(min_length=1, max_length=64, repr=False)
    new_password: str | None = Field(
        default=None, min_length=1, max_length=PASSWORD_MAX_LENGTH, repr=False
    )
    """The password to change to, where staff set the current one
    (``AUTH.PASSWORD_CHANGE_ON_FIRST_USE``): changed once the code holds."""


class PasswordIn(BaseModel):
    """The user's password, again."""

    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH, repr=False)


class CodeIn(BaseModel):
    """A code from the authenticator app."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64, repr=False)
    keep_device_logins: bool | None = None
    """With ``AUTH.CREDENTIAL_CHANGE_DEVICE_LOGINS = "ask"``: keep the logins
    of the user's bound devices (true, the default), or end them too."""


class ReauthenticateIn(PasswordIn):
    """The password, and a code (or a recovery code)."""

    code: str = Field(min_length=1, max_length=64, repr=False)


class EnrolmentOut(BaseModel):
    """The secret to put in the authenticator app, shown once."""

    secret: str = Field(repr=False)
    """In base 32, for typing in."""
    otpauth_uri: str = Field(repr=False)
    """For a QR code."""


class RecoveryCodesOut(BaseModel):
    """Recovery codes, shown once: each stands in for the app, once."""

    recovery_codes: list[str] = Field(repr=False)


class MfaStatusOut(BaseModel):
    """Whether logins need a second factor, and recovery codes left."""

    enabled: bool
    recovery_codes_left: int


class InvalidChallenge(APIError):
    """The challenge is wrong, used, or expired: log in again (400)."""

    def __init__(self) -> None:
        """Use status 400 and the code ``invalid_token``."""
        super().__init__(
            status.HTTP_400_BAD_REQUEST,
            "The login has expired; log in again.",
            code="invalid_token",
        )


class InvalidCode(APIError):
    """The code is wrong, or was used already (401)."""

    def __init__(self) -> None:
        """Use status 401 and the code ``invalid_code``."""
        super().__init__(
            status.HTTP_401_UNAUTHORIZED,
            "The code is wrong, or was used already.",
            code="invalid_code",
        )


class SecondFactorUnreadable(APIError):
    """No key held opens the user's TOTP secret (409): ``SECRET_KEY`` changed.

    The secret was sealed under a key since dropped from
    ``SECRET_KEY_FALLBACKS`` (``resealmfa`` moves secrets before that).
    The user's authenticator cannot work again: staff turn it off
    (``resetmfa``), or the user starts an enrolment never confirmed again.
    """

    def __init__(self) -> None:
        """Use status 409 and the code ``second_factor_unreadable``."""
        super().__init__(
            status.HTTP_409_CONFLICT,
            "Your authenticator can no longer be checked here; ask for your "
            "second factor to be reset.",
            code="second_factor_unreadable",
        )


@asynccontextmanager
async def audited_unreadable(action: str) -> AsyncIterator[None]:
    """Audit a ``SecondFactorUnreadable`` raised inside under ``action``."""
    try:
        yield
    except SecondFactorUnreadable:
        await audit_refusal(action, "second_factor_unreadable")
        raise


def open_secret(device: TotpDevice) -> tuple[bytes, bool]:
    """The device's TOTP secret, and whether ``SECRET_KEY`` sealed it.

    Raises:
        SecondFactorUnreadable: No key held opens it (logged).
    """
    try:
        return secret_box().decrypt(device.secret, associated=device.user_id.bytes)
    except DecryptionFailed:
        security_logger.warning(
            "The TOTP secret of user %s opens under no key held: SECRET_KEY "
            "changed without it in SECRET_KEY_FALLBACKS (run resealmfa before "
            "dropping a fallback); turn it off with resetmfa",
            device.user_id,
        )
        raise SecondFactorUnreadable from None


async def challenge(user: AbstractBaseUser) -> MfaChallengeOut | None:
    """A challenge, if ``user`` has a second factor; None if not."""
    async with AuthUnitOfWork() as uow:
        if not await uow.mfa.enabled(user.id):
            return None
    return MfaChallengeOut(
        mfa_token=challenges.make_token(user),
        expires_in=int(auth_settings().MFA.CHALLENGE_TTL.total_seconds()),
    )


async def verify_challenge(request: Request, token: str, code: str) -> AbstractBaseUser:
    """The user a challenge and its code prove; the code is spent.

    A code checked with a challenge that holds (it took the password)
    counts against ``AUTH.MFA.RATE`` for its user and
    ``AUTH.MFA.ADDRESS_RATE`` for the client address, and is given back if
    it works: only wrong codes use the counts up. A challenge that does not
    hold costs no count of a code; it counts against ``AUTH.LOGIN_RATE``
    for the address once checked, so forged challenges, however many, never
    hold a valid one back.

    Raises:
        InvalidChallenge: The challenge is wrong, used, or expired.
        InvalidCode: The code is wrong, or was used.
        SecondFactorUnreadable: No key held opens the user's secret.
        APIError: 429, past a rate for the address or the user.
    """
    user_id = challenges.user_id(token)
    async with audited_unreadable("auth.mfa"), AuthUnitOfWork() as uow:
        user = None if user_id is None else await uow.users.find(user_id)
        held = challenges.check_token(user, token)  # As long without a user.
        method = None
        if user is not None and held:
            counted = await _limit(
                request,
                [
                    (_user_key(user), auth_settings().MFA.RATE),
                    (address_key(request, "mfa"), auth_settings().MFA.ADDRESS_RATE),
                ],
            )
            method = await spend_code(uow, user, code)
            if method is not None:
                await uow.commit()
                await counted.succeeded()
    if user is None or not held:
        await count_failure(
            request,
            auth_settings().LOGIN_RATE,
            address_key(request, "mfa-challenge"),
            action="auth.mfa",
            detail=TOO_MANY,
        )
        await audit_refusal("auth.mfa", "invalid_token")
        raise InvalidChallenge
    if method is None:
        await audit_refusal("auth.mfa", "invalid_code")
        raise InvalidCode
    return user


async def needs_second_factor(user: AbstractBaseUser) -> bool:
    """Whether ``user`` turned a second factor on: a login needs its code."""
    async with AuthUnitOfWork() as uow:
        return await uow.mfa.enabled(user.id)


async def second_factor_holds(
    request: Request, user: AbstractBaseUser, code: str, *, recovery: bool = True
) -> bool:
    """Whether ``code`` proves ``user``'s second factor; a code that does is spent.

    For a login made with no challenge, as a device's enrollment is. A
    TOTP code or a recovery code; each try counts against
    ``AUTH.MFA.RATE`` for the user, and one that works is given back.
    Without ``recovery``, the authenticator's codes alone: a step that
    proves the phone in hand, as a step-up does. A recovery code is then
    wrong, and not spent.

    Raises:
        SecondFactorUnreadable: No key held opens the user's secret.
        APIError: 429 past ``AUTH.MFA.RATE``.
    """
    counted = await limit_user(request, user)
    async with audited_unreadable("auth.mfa"), AuthUnitOfWork() as uow:
        stored = await uow.users.get(UserId(user.id))
        method = await spend_code(uow, stored, code, recovery=recovery)
        if method is None:
            return False
        await uow.commit()
    await counted.succeeded()
    return True


async def first_use_after_code(
    user: AbstractBaseUser, new_password: str | None
) -> AbstractBaseUser:
    """``user``, a password staff set changed now that the second factor held.

    Raises:
        APIError: 403 ``password_change_required`` without ``new_password``.
        InvalidPassword: The new password breaks a rule.
    """
    if not auth_settings().PASSWORD_CHANGE_ON_FIRST_USE:
        return user
    return await changed_on_first_use(user, new_password, factor_proven=True)


async def spend_code(
    uow: AuthUnitOfWork, user: AbstractBaseUser, code: str, *, recovery: bool = True
) -> Method | None:
    """Spend ``code`` of ``user``: a TOTP code, or a recovery code; None if wrong.

    The caller commits. A recovery code records ``RecoveryCodeUsed``;
    without ``recovery`` it is not taken (nor spent): a step-up and a
    transaction's authorization take the authenticator's codes alone.

    Raises:
        SecondFactorUnreadable: A TOTP code, and no key held opens the
            secret (AUTH-17); wrap the call in ``audited_unreadable``.
    """
    device = await uow.mfa.device(user.id)
    if device is None or not device.confirmed:
        return None
    entered = _normalize(code)
    if entered.isdigit():
        return "totp" if await _spend_totp(uow, user, device, entered) else None
    if (
        not recovery
        or len(entered) != RECOVERY_LENGTH
        or not set(entered) <= set(RECOVERY_ALPHABET)
    ):
        return None
    if not await uow.mfa.use_code(user.id, recovery_digest(user.id, entered)):
        return None
    left = await uow.mfa.codes_left(user.id)
    stored = await uow.users.get(UserId(user.id))
    stored.record(RecoveryCodeUsed(user_id=user.id, remaining=left))
    return "recovery"


def new_recovery_codes(count: int) -> list[str]:
    """``count`` new recovery codes, such as ``abcd-efgh-ijkl-mnop``."""
    codes = []
    for _ in range(count):
        raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_LENGTH))
        codes.append("-".join(raw[index : index + 4] for index in range(0, 16, 4)))
    return codes


def recovery_digest(user_id: UUID, code: str) -> str:
    """What the table keeps of a recovery code: SHA-256 with the user's id."""
    return hashlib.sha256(f"{user_id.hex}:{_normalize(code)}".encode()).hexdigest()


def secret_box() -> SecretBox:
    """The box TOTP secrets are encrypted in."""
    return SecretBox(BOX_PURPOSE)


@router.get(
    "/mfa",
    dependencies=UNSCOPED,
    responses=error_responses(status.HTTP_401_UNAUTHORIZED),
)
async def mfa_status(user: AuthenticatedUser) -> MfaStatusOut:
    """Whether the user's logins need a second factor."""
    async with AuthUnitOfWork() as uow:
        return MfaStatusOut(
            enabled=await uow.mfa.enabled(user.id),
            recovery_codes_left=await uow.mfa.codes_left(user.id),
        )


@router.post(
    "/mfa/totp",
    dependencies=[*UNSCOPED, MANAGES_LOGINS],
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_409_CONFLICT,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def start_enrolment(
    body: PasswordIn, request: Request, response: Response, user: AuthenticatedUser
) -> EnrolmentOut:
    """A new secret for the authenticator app; confirm it with a code.

    Checked by ``on_manage_logins`` first: in the phone modes, the phone
    signs it (ADR 0132).
    """
    no_store(response)
    await _reauthenticate(request, user, body.password)
    secret = totp.new_secret()
    sealed = secret_box().encrypt(secret, associated=user.id.bytes)
    async with AuthUnitOfWork() as uow:
        device = await uow.mfa.device(user.id)
        if device is not None and device.confirmed:
            raise APIError(
                status.HTTP_409_CONFLICT,
                "A second factor is on; turn it off first.",
                code="mfa_enabled",
            )
        await uow.mfa.start(user.id, sealed)
        await uow.commit()
    issuer = auth_settings().MFA.ISSUER or settings.PROJECT_NAME
    return EnrolmentOut(
        secret=totp.encode_secret(secret),
        otpauth_uri=totp.otpauth_uri(
            secret, account=user.get_username(), issuer=issuer
        ),
    )


@router.post(
    "/mfa/totp/confirm",
    dependencies=[*UNSCOPED, MANAGES_LOGINS],
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def confirm_enrolment(
    body: CodeIn, request: Request, response: Response, user: AuthenticatedUser
) -> RecoveryCodesOut:
    """Turn the second factor on with a first code; return recovery codes.

    Every other login and token of the user ends, as a new password ends
    them: what logged in with the password alone, before the factor, may
    not be the user's. The logins of the user's bound devices end too, or
    stay, as ``AUTH.CREDENTIAL_CHANGE_DEVICE_LOGINS`` says. Checked by
    ``on_manage_logins`` first (ADR 0132).
    """
    no_store(response)
    keep_devices = device_logins_kept(body.keep_device_logins)
    counted = await limit_user(request, user)
    codes = new_recovery_codes(auth_settings().MFA.RECOVERY_CODES)
    async with audited_unreadable("auth.mfa"), AuthUnitOfWork() as uow:
        device = await uow.mfa.device(user.id)
        if device is None or device.confirmed:
            raise APIError(
                status.HTTP_400_BAD_REQUEST,
                "No enrolment is waiting for a code; start one first.",
                code="no_enrolment",
            )
        secret, _ = open_secret(device)
        step = totp.match(
            secret, _normalize(body.code), _now(), window=auth_settings().MFA.WINDOW
        )
        confirmed = step is not None and await uow.mfa.confirm(device.id, step)
        if confirmed:
            await uow.mfa.replace_codes(
                user.id, [recovery_digest(user.id, code) for code in codes]
            )
            credentials = credentials_of(request)
            await uow.tokens.revoke_user(
                user.id,
                keep=credentials.token_id,
                keep_family=credentials.login,
                keep_devices=keep_devices,
            )
            stored = await uow.users.get(UserId(user.id))
            stored.record(MfaEnabled(user_id=user.id))
            await uow.commit()
            await counted.succeeded()
    if not confirmed:
        await audit_refusal("auth.mfa", "invalid_code")
        raise InvalidCode
    return RecoveryCodesOut(recovery_codes=codes)


@router.post(
    "/mfa/totp/disable",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[*UNSCOPED, MANAGES_LOGINS],
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def disable(
    body: ReauthenticateIn, request: Request, user: AuthenticatedUser
) -> None:
    """Turn the second factor off: the password and a code are needed.

    Checked by ``on_manage_logins`` first (ADR 0132).
    """
    await _reauthenticate(request, user, body.password, body.code)
    async with AuthUnitOfWork() as uow:
        await uow.mfa.remove(user.id)
        stored = await uow.users.get(UserId(user.id))
        stored.record(MfaDisabled(user_id=user.id))
        await uow.commit()


@router.post(
    "/mfa/recovery-codes",
    dependencies=[*UNSCOPED, MANAGES_LOGINS],
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def regenerate_recovery_codes(
    body: ReauthenticateIn,
    request: Request,
    response: Response,
    user: AuthenticatedUser,
) -> RecoveryCodesOut:
    """Replace the recovery codes: the password and a code are needed.

    Checked by ``on_manage_logins`` first (ADR 0132).
    """
    no_store(response)
    await _reauthenticate(request, user, body.password, body.code)
    codes = new_recovery_codes(auth_settings().MFA.RECOVERY_CODES)
    async with AuthUnitOfWork() as uow:
        await uow.mfa.replace_codes(
            user.id, [recovery_digest(user.id, code) for code in codes]
        )
        stored = await uow.users.get(UserId(user.id))
        stored.record(RecoveryCodesRegenerated(user_id=user.id))
        await uow.commit()
    return RecoveryCodesOut(recovery_codes=codes)


@router.post(
    "/mfa/login",
    dependencies=[Public],
    response_model_exclude_none=True,
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def mfa_login(body: MfaLoginIn, request: Request, response: Response) -> TokenOut:
    """Finish a login with the challenge and a code; return tokens."""
    no_store(response)
    user = await first_use_after_code(
        await verify_challenge(request, body.mfa_token, body.code), body.new_password
    )
    await pass_login_gates(request, user, method=LoginMethod.PASSWORD, amr=PWD_OTP)
    issued = await issue_login(user, method=LoginMethod.PASSWORD, amr=PWD_OTP)
    await hand_out(request, response, user)
    return token_out(issued)


async def _reauthenticate(
    request: Request, user: AbstractBaseUser, password: str, code: str | None = None
) -> None:
    """Check the password (and a code) again before a change to the factors.

    Only a wrong password, and a wrong code, count against the rates.

    Raises:
        APIError: 400 ``wrong_password``; 429 past ``AUTH.LOGIN_RATE``.
        InvalidCode: The code is wrong, or was used.
    """
    password_counted = await password_throttle(request, user)
    if not await password_holds(user, password):
        raise APIError(
            status.HTTP_400_BAD_REQUEST,
            "Your password was entered incorrectly.",
            code="wrong_password",
        )
    await password_counted.succeeded()
    if code is None:
        return
    counted = await limit_user(request, user)
    async with audited_unreadable("auth.mfa"), AuthUnitOfWork() as uow:
        stored = await uow.users.get(UserId(user.id))
        method = await spend_code(uow, stored, code)
        if method is not None:
            await uow.commit()
            await counted.succeeded()
    if method is None:
        await audit_refusal("auth.mfa", "invalid_code")
        raise InvalidCode


async def _spend_totp(
    uow: AuthUnitOfWork, user: AbstractBaseUser, device: TotpDevice, code: str
) -> bool:
    """Spend a TOTP code; a secret under a fallback key is sealed again.

    Raises:
        SecondFactorUnreadable: No key held opens the secret.
    """
    secret, current = open_secret(device)
    step = totp.match(secret, code, _now(), window=auth_settings().MFA.WINDOW)
    if step is None or not await uow.mfa.use_step(device.id, step):
        return False
    if not current:
        sealed = secret_box().encrypt(secret, associated=user.id.bytes)
        await uow.mfa.reseal(device.id, sealed)
    return True


async def _limit(request: Request, limits: list[Limit]) -> Attempt:
    """Count a code check against each ``(key, rate)``."""
    return await attempt(request, limits, action="auth.mfa", detail=TOO_MANY)


async def limit_user(request: Request, user: AbstractBaseUser) -> Attempt:
    """Count a code check of ``user`` against ``AUTH.MFA.RATE``."""
    return await _limit(request, [(_user_key(user), auth_settings().MFA.RATE)])


def _user_key(user: AbstractBaseUser) -> str:
    """The count of ``user``'s wrong codes, wherever they come from."""
    return f"mfa:user:{user.id}"


def _normalize(code: str) -> str:
    """A code as typed, without spaces or dashes, in lower case."""
    return "".join(code.split()).replace("-", "").lower()


def _now() -> float:
    """Seconds since the epoch, on ``domainkit.clock``."""
    return clock.now().timestamp()
