"""Password resets, and email and mobile verification, by codes.

Install ``domainkit.contrib.messaging`` and ``domainkit.contrib.mail``, and
mount the router next to the one that logs in::

    from domainkit.contrib.auth.recovery import router as recovery_router

    router.include_router(recovery_router, prefix="/auth")

A code is 6 digits, works for ``AUTH.CODE_TTL``, and is spent after
``AUTH.CODE_ATTEMPTS`` wrong tries (ADR 0126). Codes are made in the
worker, so no code is ever in the outbox. Since 2.0, codes are the only
way: the links of 1.x are gone.

- ``POST /password-reset`` (anyone) always answers 202, whether or not an
  account uses the value, and takes the same time either way. It takes an
  ``identifier`` (an email address, a mobile number, or a username; or
  ``email``), and the worker sends a code to the user's address, or by
  text message to their number. ``POST /password-reset/code`` takes the
  identifier, the code, and a new password; every session of the user
  ends.
- ``POST /email-verification`` (a user, with credentials not limited to
  scopes) mails a code to the user's address; ``POST
  /email-verification/code`` takes it.
- ``POST /mobile-verification`` (a user) texts a code to the user's
  ``mobile_number``; ``POST /mobile-verification/code`` takes it. Texts
  need ``domainkit.contrib.notifications``.
- Given a new ``email`` or ``mobile_number``, those two hold it apart
  (``uow.pending_identifiers``) and send the code to it; the account keeps
  the one it has, which still logs in and receives codes, until the code
  comes back. Then the new one replaces it, proved (ADR 0153). It lasts as
  long as its last code.

Requests that send a code count against ``AUTH.EMAIL_RATE`` per client
address and per recipient (or user); wrong codes count against
``AUTH.LOGIN_RATE`` per client address. Refusals, refusals by the rate,
resets, and verifications go to the audit trail.

Codes go out in the user's language (``LANGUAGE_FIELD``), or the language
of the request that asked for them, or ``LANGUAGE_CODE``
(``language_of``): texts through the gettext catalogs, mails from the
language's templates where there are some (ADR 0149).

With ``AUTH["STEP_FLOWS"]`` (since 2.14, ADR 0204), a reset also goes in
steps a client resumes with a flow token: ``/password-reset/verify``,
``/password-reset/password``, ``GET /password-reset/flow``, and
``/password-reset/resend`` (``flows``). With ``AUTH.SECURITY_NOTICES``,
the user is told of a reset (``notices``).
"""

import dataclasses
import logging
import math
import re
from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from typing import Annotated, Final, TypedDict, cast
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Request, Response, status
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from domainkit.conf import settings
from domainkit.contrib.messaging import enqueue, task
from domainkit.http.access import IsUnscoped, Public, Require
from domainkit.http.errors import APIError, error_responses
from domainkit.i18n import (
    get_language,
    gettext,
    negotiate,
    ngettext,
    override,
    pgettext,
)

from ._http import PASSWORD_MAX_LENGTH, no_store
from .access import AuthenticatedUser
from .api import device_logins_kept
from .captcha import captcha
from .codes import (
    EMAIL_VERIFICATION,
    MOBILE_VERIFICATION,
    PASSWORD_RESET,
    target_of,
    targets_of,
    user_target,
)
from .events import PasswordReset, PasswordResetRequested
from .exceptions import EmailTaken, InvalidEmail, MobileNumberTaken, UnknownUserField
from .flows import (
    LOGIN,
    RESET_FLOW,
    SET_PASSWORD,
    VERIFY_EMAIL,
    VERIFY_MOBILE,
    VERIFYING,
    FlowExpired,
    FlowOut,
    FlowToken,
    StartedOut,
    at_step,
    described,
    find_flow,
    new_flow,
    resend_in,
    step_flows,
    too_soon,
)
from .gates import check_manage_logins
from .models import (
    EMAIL_MAX_LENGTH,
    AbstractBaseUser,
    AbstractUser,
    UserId,
    as_mobile_number,
    clean_email,
    normalize_mobile_number,
    same_email,
    validate_email,
)
from .onetime import email_of
from .repositories import PendingIdentifier
from .settings import auth_settings, identifier_fields
from .throttling import address_key, audit_refusal, count_failure, email_key, throttle
from .tokens import utc_now
from .uow import AuthUnitOfWork
from .validators import avalidate_password

__all__ = [
    "router",
]

EMAIL_PATTERN: Final = r"^[^@\s\x00-\x1f\x7f]{1,64}@[^@\s\x00-\x1f\x7f]{1,253}$"
"""The shape of an address, checked first; ``EmailAddress`` checks the rest."""
EMAIL_SHAPE: Final = re.compile(EMAIL_PATTERN)
INVALID_EMAIL: Final = "Enter a valid email address."
"""The refusal of a value not shaped as an address, rather than the pattern."""
RESET_CODE_TASK: Final = "domainkit.auth.send_password_reset_code"
MOBILE_VERIFICATION_TASK: Final = "domainkit.auth.send_mobile_verification"
NOTIFICATIONS: Final = "domainkit.contrib.notifications"
IDENTIFIER_MAX_LENGTH: Final = 255
VERIFICATION_TASK: Final = "domainkit.auth.send_email_verification"
EMAIL: Final = "email"
"""What a held address replaces (``uow.pending_identifiers``)."""
MOBILE_NUMBER: Final = "mobile_number"
"""What a held number replaces."""
SCOPES: Final = {EMAIL: "email-verification", MOBILE_NUMBER: "mobile-verification"}
"""What the requests that send a code for each field are counted under."""
UNCHANGEABLE: Final = {
    EMAIL: "This account's email address cannot be changed here.",
    MOBILE_NUMBER: "This account's mobile number cannot be changed here.",
}
"""Why a user model without ``change_email`` (or ``change_mobile_number``)
holds nothing."""

logger = logging.getLogger(__name__)
router = APIRouter(tags=["auth"])


def _plain_address(value: str) -> str:
    """``validate_email``, for pydantic: a refusal is a ``ValueError``.

    A value not shaped as an address (``EMAIL_PATTERN``) is refused with a
    message of its own, which the catalogs translate, not with the pattern.
    """
    if not EMAIL_SHAPE.fullmatch(value):
        raise ValueError(INVALID_EMAIL)
    try:
        return validate_email(value)
    except InvalidEmail as exc:
        raise ValueError(exc.message) from None


EmailAddress = Annotated[
    str,
    Field(max_length=EMAIL_MAX_LENGTH, json_schema_extra={"pattern": EMAIL_PATTERN}),
    AfterValidator(_plain_address),
]
"""One plain address, trimmed (``validate_email``): no display name, ASCII.

OpenAPI shows its pattern; a value that does not match it is refused as
``Enter a valid email address.``, in the request's language.
"""


class PasswordResetIn(BaseModel):
    """What names the account: an ``identifier``, or its ``email``."""

    model_config = ConfigDict(extra="forbid")

    email: EmailAddress | None = None
    identifier: str | None = Field(
        default=None, min_length=1, max_length=IDENTIFIER_MAX_LENGTH
    )
    """An email address, a mobile number, or a username."""


class PasswordResetCodeIn(BaseModel):
    """The identifier the code was sent for, the code, and the new password."""

    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=1, max_length=IDENTIFIER_MAX_LENGTH)
    code: str = Field(min_length=1, max_length=32, repr=False)
    new_password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH, repr=False)
    keep_device_logins: bool | None = None
    """With ``AUTH.CREDENTIAL_CHANGE_DEVICE_LOGINS = "ask"``: keep the logins of
    the user's bound devices (true, the default), or end them too."""


class NewPasswordIn(BaseModel):
    """The new password of a reset flow (``/password-reset/password``)."""

    model_config = ConfigDict(extra="forbid")

    new_password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH, repr=False)
    keep_device_logins: bool | None = None
    """As ``PasswordResetCodeIn``'s."""


class NewEmailIn(BaseModel):
    """The address to change to; none: verify the account's own."""

    model_config = ConfigDict(extra="forbid")

    email: EmailAddress | None = None
    """Held, and sent the code, until the code comes back (ADR 0153)."""


class NewMobileNumberIn(BaseModel):
    """The number to change to; none: verify the account's own."""

    model_config = ConfigDict(extra="forbid")

    mobile_number: str | None = Field(default=None, min_length=1, max_length=32)
    """Held, and texted the code, until the code comes back (ADR 0153)."""


class CodeIn(BaseModel):
    """A code that was sent: 6 digits."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=32, repr=False)


class AcceptedOut(BaseModel):
    """What happens next."""

    detail: str


class InvalidCode(APIError):
    """The code is wrong, used, or expired: which one is not said (400)."""

    def __init__(self) -> None:
        """Use status 400 and the code ``invalid_verification_code``."""
        super().__init__(
            status.HTTP_400_BAD_REQUEST,
            "The code is wrong or has expired; ask for a new one.",
            code="invalid_verification_code",
        )


@router.post(
    "/password-reset",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Public, captcha("password_reset")],
    response_model_exclude_none=True,
    responses=error_responses(status.HTTP_429_TOO_MANY_REQUESTS),
)
async def request_password_reset(
    body: PasswordResetIn, request: Request, response: Response
) -> StartedOut:
    """Send a code to the one account the value names, if any.

    By mail, or by text message for a mobile number. With step flows
    (``AUTH["STEP_FLOWS"]``, ADR 0204), the answer also holds a
    ``flow_token`` and the ``next_step``, the same whether or not an
    account uses the value; the flow lasts as long as a code.

    Raises:
        APIError: 422 ``missing_value`` without ``email`` or ``identifier``.
    """
    no_store(response)  # With step flows, it holds the flow's token.
    value = body.identifier or body.email
    if value is None:
        raise APIError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Give an email address, or an identifier.",
            code="missing_value",
        )
    value = value.strip()
    recipient = as_mobile_number(value) or value
    await _limit_mail(request, "password-reset", email_key("password-reset", recipient))
    detail = "If an account uses it, a code is on its way."
    if not auth_settings().STEP_FLOWS.ENABLED:
        await enqueue(send_password_reset_code, identifier=value, **language_argument())
        return StartedOut(detail=detail)
    now = utc_now()
    token, flow = new_flow(
        RESET_FLOW,
        VERIFY_MOBILE if as_mobile_number(value) else VERIFY_EMAIL,
        target_of(value),
        expires_at=now + auth_settings().CODE_TTL,
        now=now,
        identifier=value,
    )
    async with AuthUnitOfWork() as uow:
        await uow.step_flows.add(flow)
        uow.defer(send_password_reset_code, identifier=value, **language_argument())
        await uow.commit()
    return StartedOut(detail=detail, flow_token=token, **described(flow))


@router.post(
    "/password-reset/code",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Public],
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def confirm_password_reset_code(
    body: PasswordResetCodeIn, request: Request
) -> None:
    """Set a new password with the code sent for ``identifier``; sessions end.

    A wrong code, and one for an identifier no account uses, get the same
    answer. A password the validators refuse leaves the code working. The
    logins of the user's bound devices end too, or stay, as
    ``AUTH.CREDENTIAL_CHANGE_DEVICE_LOGINS`` says (ADR 0131).
    """
    keep_devices = device_logins_kept(body.keep_device_logins)
    if body.keep_device_logins is False:
        # Ending the devices' logins is managing logins: checked once the
        # code names the user, in a transaction that spends nothing.
        async with AuthUnitOfWork() as uow:
            named = await _proven_user(uow, body)
        if named is not None:
            await check_manage_logins(request, named)
    user = None
    async with AuthUnitOfWork() as uow:
        user = await _proven_user(uow, body)
        if user is not None:
            # Raises: nothing is spent.
            await avalidate_password(body.new_password, user)
            await _reset(uow, user, body.new_password, body.identifier, keep_devices)
        await uow.commit()  # A wrong try stays counted.
    if user is None:
        await _count_failed_check(request, "password-reset")
        await audit_refusal("auth.password_reset", "invalid_verification_code")
        raise InvalidCode


async def _reset(
    uow: AuthUnitOfWork,
    user: AbstractBaseUser,
    password: str,
    identifier: str,
    keep_devices: bool,
) -> None:
    """Set ``user``'s new password; end their sessions; record ``PasswordReset``.

    What the code reached for ``identifier`` is proved (``_prove_reached``).
    """
    await uow.users.set_password(user, password)
    await uow.tokens.revoke_user(user.id, keep_devices=keep_devices)
    _prove_reached(user, identifier)
    user.record(PasswordReset(user_id=user.id))


@router.get(
    "/password-reset/flow",
    dependencies=[Public],
    response_model_exclude_none=True,
    responses=error_responses(status.HTTP_404_NOT_FOUND, status.HTTP_410_GONE),
)
async def password_reset_flow(token: FlowToken) -> FlowOut:
    """Where the reset flow is: its ``next_step``, for a client that came back.

    The same before its code comes back whether or not an account uses
    the identifier.
    """
    step_flows()
    return FlowOut(**described(await find_flow(token, RESET_FLOW)))


@router.post(
    "/password-reset/resend",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Public],
    response_model_exclude_none=True,
    responses=error_responses(
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_410_GONE,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def resend_password_reset_code(token: FlowToken, request: Request) -> FlowOut:
    """Send the flow's code again, once ``RESEND_AFTER`` has passed.

    Counted as ``/password-reset`` is; the flow then lasts as long as the
    new code.
    """
    step_flows()
    flow = await find_flow(token, RESET_FLOW)
    at_step(flow, *VERIFYING)
    if wait := resend_in(flow):
        raise too_soon(wait)
    value = cast(str, flow.identifier)
    recipient = as_mobile_number(value) or value
    await _limit_mail(request, "password-reset", email_key("password-reset", recipient))
    now = utc_now()
    until = now + auth_settings().CODE_TTL
    async with AuthUnitOfWork() as uow:
        if not await uow.step_flows.sent(flow, at=now, expires_at=until):
            raise too_soon(resend_in(dataclasses.replace(flow, sent_at=now)))
        uow.defer(send_password_reset_code, identifier=value, **language_argument())
        await uow.commit()
    sent = dataclasses.replace(flow, sent_at=now, expires_at=until)
    return FlowOut(
        detail="If an account uses it, a code is on its way.",
        **described(sent),
    )


@router.post(
    "/password-reset/verify",
    dependencies=[Public],
    response_model_exclude_none=True,
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_410_GONE,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def verify_password_reset_code(
    body: CodeIn, token: FlowToken, request: Request
) -> FlowOut:
    """Check the code the flow sent; the new password may then be set.

    A wrong code, and one for an identifier no account uses, get the same
    answer, counted as ``/password-reset/code`` counts it. The password
    then waits as long as a code works.
    """
    step_flows()
    flow = await find_flow(token, RESET_FLOW)
    at_step(flow, *VERIFYING)
    moved = None
    async with AuthUnitOfWork() as uow:
        proven = await uow.verification_codes.check(
            PASSWORD_RESET, flow.target, body.code
        )
        user = await _active(uow, None if proven is None else proven.user_id)
        until = utc_now() + auth_settings().CODE_TTL
        if user is not None and await uow.step_flows.advance(
            flow, next_step=SET_PASSWORD, expires_at=until, user_id=user.id
        ):
            moved = dataclasses.replace(
                flow, next_step=SET_PASSWORD, expires_at=until, user_id=user.id
            )
        await uow.commit()  # A wrong try stays counted.
    if moved is None:
        await _count_failed_check(request, "password-reset")
        await audit_refusal("auth.password_reset", "invalid_verification_code")
        raise InvalidCode
    return FlowOut(**described(moved))


@router.post(
    "/password-reset/password",
    dependencies=[Public],
    response_model_exclude_none=True,
    responses=error_responses(
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_410_GONE,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
    ),
)
async def set_reset_password(
    body: NewPasswordIn, token: FlowToken, request: Request
) -> FlowOut:
    """Set the new password of the user the flow's code proved; the flow ends.

    As ``/password-reset/code`` sets it: every session of the user ends,
    and their bound devices' too, or not, as
    ``AUTH.CREDENTIAL_CHANGE_DEVICE_LOGINS`` says. A password the
    validators refuse leaves the flow at this step. No login is made:
    the client logs in (``next_step`` ``login``).
    """
    step_flows()
    flow = await find_flow(token, RESET_FLOW)
    at_step(flow, SET_PASSWORD)
    keep_devices = device_logins_kept(body.keep_device_logins)
    if body.keep_device_logins is False:
        async with AuthUnitOfWork() as uow:
            named = await _active(uow, flow.user_id)
        if named is not None:
            await check_manage_logins(request, named)
    async with AuthUnitOfWork() as uow:
        user = await _active(uow, flow.user_id)
        if user is None:
            raise FlowExpired
        # Raises: nothing is spent.
        await avalidate_password(body.new_password, user)
        if not await uow.step_flows.finish(flow):
            raise FlowExpired
        identifier = cast(str, flow.identifier)
        await _reset(uow, user, body.new_password, identifier, keep_devices)
        await uow.commit()
    return FlowOut(next_step=LOGIN)


def _prove_reached(user: AbstractBaseUser, identifier: str) -> None:
    """Mark proved the address or the number a reset code reached.

    The code went to the user's number when ``identifier`` is it, and to
    their address when ``identifier`` is it: whoever used it reads there
    (ADR 0133). A code asked for by username went to an address that may
    have changed since: nothing is marked.
    """
    number = as_mobile_number(identifier)
    if number is not None and getattr(user, "mobile_number", None) == number:
        verify = getattr(user, "verify_mobile_number", None)
    elif "@" in identifier and same_email(email_of(user) or "", identifier):
        verify = getattr(user, "verify_email", None)
    else:
        return
    if verify is not None:
        verify()


async def _proven_user(
    uow: AuthUnitOfWork, body: PasswordResetCodeIn
) -> AbstractBaseUser | None:
    """The active user ``body``'s code was sent for, if the code holds."""
    proven = await uow.verification_codes.check(
        PASSWORD_RESET, target_of(body.identifier), body.code
    )
    return await _active(uow, None if proven is None else proven.user_id)


async def _active(uow: AuthUnitOfWork, user_id: UUID | None) -> AbstractBaseUser | None:
    """The active user ``user_id``, if any."""
    if user_id is None:
        return None
    user = await uow.users.find(UserId(user_id))
    return user if user is not None and user.is_active else None


@router.post(
    "/mobile-verification",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(Require(IsUnscoped()))],
    responses=error_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_403_FORBIDDEN,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def request_mobile_verification(
    request: Request,
    user: AuthenticatedUser,
    body: Annotated[NewMobileNumberIn | None, Body()] = None,
) -> AcceptedOut:
    """Text a code that verifies the user's mobile number (none if verified).

    With a ``mobile_number``, the code goes to it instead, held until the
    code comes back (ADR 0153); the user's own number, given, drops what
    was held. Holding one runs the ``on_manage_logins`` checks: it is to
    become a way in.

    Raises:
        InvalidMobileNumber: The number is not in international form.
        UnknownUserField: The user model cannot change its number.
    """
    given = None if body is None else body.mobile_number
    number = None if given is None else normalize_mobile_number(given)
    await _hold(request, user, MOBILE_NUMBER, number, send_mobile_verification)
    return AcceptedOut(detail="A code to verify your number is on its way.")


@router.post(
    "/mobile-verification/code",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(Require(IsUnscoped()))],
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_403_FORBIDDEN,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def confirm_mobile_verification_code(
    body: CodeIn, request: Request, user: AuthenticatedUser
) -> None:
    """Mark the user's mobile number verified with the code texted to it.

    A number held for a change (ADR 0153) takes the code instead, and
    replaces the user's own, verified.

    Raises:
        MobileNumberTaken: Another account proved the held number first.
    """
    verified = taken = False
    async with AuthUnitOfWork() as uow:
        stored = await uow.users.get(UserId(user.id))
        held = await uow.pending_identifiers.get(stored.id, MOBILE_NUMBER)
        number = held.value if held else getattr(stored, "mobile_number", None)
        if number:
            target = user_target(number, stored.id)
            proven = await uow.verification_codes.check(
                MOBILE_VERIFICATION, target, body.code
            )
            if proven is not None and proven.user_id == stored.id:
                if held is None:
                    cast(AbstractUser, stored).verify_mobile_number()
                    verified = True
                else:
                    verified = await _take(uow, cast(AbstractUser, stored), held)
                    taken = not verified
        await uow.commit()  # A wrong try stays counted.
    if taken:
        raise MobileNumberTaken(
            "Another user has that mobile number.", fields=(MOBILE_NUMBER,)
        )
    if not verified:
        await _count_failed_check(request, "mobile-verification")
        await audit_refusal("auth.mobile_verification", "invalid_verification_code")
        raise InvalidCode


@router.post(
    "/email-verification",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(Require(IsUnscoped()))],
    responses=error_responses(
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_403_FORBIDDEN,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def request_email_verification(
    request: Request,
    user: AuthenticatedUser,
    body: Annotated[NewEmailIn | None, Body()] = None,
) -> AcceptedOut:
    """Mail a code that verifies the user's address.

    Nothing goes to an address that is verified already. With an
    ``email``, the code goes to it instead, held until the code comes back
    (ADR 0153); the user's own address, given, drops what was held.
    Holding one runs the ``on_manage_logins`` checks: it is to become a
    way in.

    Raises:
        UnknownUserField: The user model cannot change its address.
    """
    given = None if body is None else body.email
    address = None if given is None else clean_email(given)
    await _hold(request, user, EMAIL, address, send_email_verification)
    return AcceptedOut(detail="A code to verify your address is on its way.")


@router.post(
    "/email-verification/code",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(Require(IsUnscoped()))],
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_401_UNAUTHORIZED,
        status.HTTP_403_FORBIDDEN,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def confirm_email_verification_code(
    body: CodeIn, request: Request, user: AuthenticatedUser
) -> None:
    """Mark the user's address verified with the code mailed to it.

    The code holds for the address it went to: once the address changes,
    it no longer works. An address held for a change (ADR 0153) takes the
    code instead, and replaces the user's own, verified.

    Raises:
        EmailTaken: Another account proved the held address first, where
            addresses identify users.
    """
    verified = taken = False
    async with AuthUnitOfWork() as uow:
        stored = await uow.users.get(UserId(user.id))
        held = await uow.pending_identifiers.get(stored.id, EMAIL)
        address = held.value if held else email_of(stored)
        if address is not None:
            target = user_target(address, stored.id)
            proven = await uow.verification_codes.check(
                EMAIL_VERIFICATION, target, body.code
            )
            if proven is not None and proven.user_id == stored.id:
                if held is None:
                    # Startup checks that the user model can (AbstractUser can).
                    cast(AbstractUser, stored).verify_email()
                    verified = True
                else:
                    verified = await _take(uow, cast(AbstractUser, stored), held)
                    taken = not verified
        await uow.commit()  # A wrong try stays counted.
    if taken:
        raise EmailTaken("Another user has that email address.", fields=(EMAIL,))
    if not verified:
        await _count_failed_check(request, "email-verification")
        await audit_refusal("auth.email_verification", "invalid_verification_code")
        raise InvalidCode


async def _hold(
    request: Request,
    user: AbstractBaseUser,
    field: str,
    value: str | None,
    send: Callable[..., Awaitable[None]],
) -> None:
    """Hold ``value`` for ``user``'s ``field``, if given; queue ``send``.

    The code goes to what is held, or to the user's own while nothing is
    (``send``). Counted per client address, per user, and per recipient:
    the value given, or, without one, the one the code goes to (since 2.5,
    so asking again cannot text a held number past the rate). The user's
    own value, given, drops what was held: nothing is to change.

    Raises:
        UnknownUserField: The user model cannot change ``field``.
    """
    scope = SCOPES[field]
    if value is None:
        async with AuthUnitOfWork() as uow:
            held = await uow.pending_identifiers.get(user.id, field)
        own = email_of(user) if field == EMAIL else getattr(user, field, None)
        to = held.value if held else own
        recipients = [email_key(scope, target_of(str(to)))] if to else []
        await _limit_mail(request, scope, f"{scope}:user:{user.id}", *recipients)
        # Only to the value counted: "" matches none.
        await enqueue(send, user_id=user.id, value=to or "", **language_argument())
        return
    if not hasattr(user, f"change_{field}"):
        raise UnknownUserField(UNCHANGEABLE[field])
    await check_manage_logins(request, user)
    recipient = email_key(scope, target_of(value))
    await _limit_mail(request, scope, f"{scope}:user:{user.id}", recipient)
    async with AuthUnitOfWork() as uow:
        stored = await uow.users.get(UserId(user.id))
        own = getattr(stored, field, None) or ""
        if own == value or (field == EMAIL and same_email(own, value)):
            await uow.pending_identifiers.drop(stored.id, field)
        else:
            ttl = auth_settings().CODE_TTL
            await uow.pending_identifiers.hold(stored.id, field, value, ttl=ttl)
        uow.defer(send, user_id=stored.id, value=value, **language_argument())
        await uow.commit()


async def _take(
    uow: AuthUnitOfWork, user: AbstractUser, held: PendingIdentifier
) -> bool:
    """Give ``user`` the address or number its code just proved; False if taken.

    Another account that proved it keeps it, where it must be unique: a
    number always, an address where addresses identify users. One that
    holds it unproved gives it up, as to a signup (ADR 0133). Either way,
    nothing stays held. Codes sent to the one replaced stop working: it
    opens the account no more, and the password resets under way end.
    """
    await uow.pending_identifiers.drop(user.id, held.field)
    holders = await _holders(uow, user, held)
    if holders is None:
        return False
    for holder in holders:
        await release(uow, holder, **{held.field: held.value})
    await uow.session.flush()  # A released number is free to take.
    replaced = getattr(user, held.field, None)
    if held.field == EMAIL:
        user.change_email(held.value)
    else:
        user.change_mobile_number(held.value)
    if replaced:
        await uow.verification_codes.forget(user.id, targets_of(replaced, user.id))
    # A reset code went to the one replaced, or by username to the old
    # address: it no longer sets a password (since 2.15.3).
    await uow.users.end_password_resets(user.id)
    return True


async def _holders(
    uow: AuthUnitOfWork, user: AbstractUser, held: PendingIdentifier
) -> list[AbstractBaseUser] | None:
    """The other accounts that hold ``held``'s value unproved; None if one proved it."""
    model = type(user)
    if held.field == EMAIL:
        if model.EMAIL_FIELD not in identifier_fields(model):
            return []  # Two users may share an address.
        found = await uow.users.find_by_email(held.value)
        proof = "email_verified"
    else:
        number = await uow.users.find_by_mobile_number(held.value)
        found = [] if number is None else [number]
        proof = "mobile_number_verified"
    others = [other for other in found if other.id != user.id]
    if any(getattr(other, proof, True) for other in others):
        return None
    return others


async def release(
    uow: AuthUnitOfWork,
    holder: AbstractBaseUser,
    *,
    email: str | None = None,
    mobile_number: str | None = None,
) -> None:
    """Take ``email`` and ``mobile_number`` from ``holder``, who never proved them.

    Someone else's code proved them (ADR 0133). The holder's codes sent
    there stop working. A holder left with nothing that logs it in
    (``AUTH.IDENTIFIERS``) is ended, as an erased account is: deactivated,
    its password unusable, its tokens and second factor deleted. Its data
    stays, for staff.
    """
    user = cast(AbstractUser, holder)
    targets: list[str] = []
    if email and same_email(user.email, email):
        user.release_email()
        targets.extend(targets_of(email, user.id))
    if mobile_number and user.mobile_number == mobile_number:
        user.release_mobile_number()
        targets.extend(targets_of(mobile_number, user.id))
    if any(getattr(user, name, None) for name in identifier_fields(type(user))):
        await uow.verification_codes.forget(user.id, targets)
        return
    user.set_active(False)
    if user.has_usable_password():
        user.set_unusable_password()
    await uow.users.forget_credentials(user.id)


async def send_password_reset_code(
    identifier: str, language: str | None = None
) -> None:
    """Send a reset code to the account ``identifier`` names, if any.

    The ``domainkit.auth.send_password_reset_code`` task. The account must
    be active, with a usable password. An email address names the one
    account that has it, even where addresses do not log in, unless
    ``AUTH.RESET_BY_ANY_EMAIL`` is False (since 2.12). A mobile number gets a text
    message; an email address, or any other identifier, a mail to the
    account's address. Nothing goes where nothing can be sent, nor to an
    address or a number the user never proved (``reaches_proved``).
    ``language`` is the request's (``language_of``).
    """
    async with AuthUnitOfWork() as uow:
        user = await uow.users.find_by_identifier(identifier)
        if (
            user is None and "@" in identifier and auth_settings().RESET_BY_ANY_EMAIL
        ):  # By any address, as 1.x's links.
            found = await uow.users.find_by_email(identifier)
            user = found[0] if len(found) == 1 else None
        if user is None or not (user.is_active and user.has_usable_password()):
            return
        number = as_mobile_number(identifier)
        address = email_of(user)
        texted = number is not None and getattr(user, "mobile_number", None) == number
        if not texted and (address is None or not _mailable(user, address)):
            return  # Texts can go: auth.E107 needs notifications for numbers.
        if not reaches_proved(user, texted=texted):
            return
        target = target_of(identifier)
        code = await uow.verification_codes.issue(
            PASSWORD_RESET, target, user_id=user.id
        )
        user.record(PasswordResetRequested(user_id=user.id))
        written_in = language_of(user, language)
        if texted:
            with override(written_in):
                await text_code(cast(str, number), code, "reset your password", uow)
        await uow.commit()
    if not texted:
        with override(written_in):
            await _mail_code(user, cast(str, address), code, "auth/password_reset_code")


async def send_code(
    user: AbstractBaseUser,
    identifier: str,
    *,
    purpose: str,
    wording: str,
    template: str,
    language: str | None = None,
) -> bool:
    """Issue a code for ``purpose`` and send it where ``identifier`` reaches ``user``.

    A mobile number of the user's gets a text message, with ``wording``
    ("reset your password"), through the outbox; anything else, a mail to
    the user's address from ``template`` (given ``username``, ``code``,
    ``valid_for``). The code is kept for ``identifier``: check it with
    ``uow.verification_codes.check(purpose, target_of(identifier), code)``.
    False, and nothing issued, where nothing can be sent, or where the
    address or number is one the user never proved (``reaches_proved``).
    For apps built on auth, from a task (``integration``). Both are written
    in ``language_of(user, language)``: ``wording`` is translated in the
    ``code`` context of the catalogs (``pgettext``), and the mail comes
    from the language's template where there is one.
    """
    number = as_mobile_number(identifier)
    texted = number is not None and getattr(user, "mobile_number", None) == number
    address = None if texted else email_of(user)
    if not texted and (address is None or not _mailable(user, address)):
        return False
    if not reaches_proved(user, texted=texted):
        return False
    with override(language_of(user, language)):
        async with AuthUnitOfWork() as uow:
            code = await uow.verification_codes.issue(
                purpose, target_of(identifier), user_id=user.id
            )
            if texted:
                await text_code(cast(str, number), code, wording, uow)
            await uow.commit()
        if not texted:
            await _mail_code(user, cast(str, address), code, template)
    return True


async def send_mobile_verification(
    user_id: UUID, language: str | None = None, value: str | None = None
) -> None:
    """Text a verification code to the user's mobile number, unless verified.

    The ``domainkit.auth.send_mobile_verification`` task; ``language`` is
    the request's (``language_of``). A number held for a change gets it
    instead, and is held as long as the code works (ADR 0153). With
    ``value``, the number the request was counted for, nothing goes to any
    other: one held since would get a text it was never counted for.
    """
    async with AuthUnitOfWork() as uow:
        user = await uow.users.find(UserId(user_id))
        if user is None or not user.is_active:
            return
        held = await uow.pending_identifiers.get(user.id, MOBILE_NUMBER)
        number = held.value if held else getattr(user, "mobile_number", None)
        if held is None and (
            not number or getattr(user, "mobile_number_verified", True)
        ):
            return
        if value is not None and number != value:
            return
        if not can_text(f"User {user.id}"):
            return
        code = await _issue(uow, MOBILE_VERIFICATION, cast(str, number), user, held)
        with override(language_of(user, language)):
            await text_code(cast(str, number), code, "verify your number", uow)
        await uow.commit()


async def _issue(
    uow: AuthUnitOfWork,
    purpose: str,
    value: str,
    user: AbstractBaseUser,
    held: PendingIdentifier | None,
) -> str:
    """Issue a code for ``value``; what is held lasts as long as the code."""
    moment = utc_now()
    code = await uow.verification_codes.issue(
        purpose, user_target(value, user.id), user_id=user.id, now=moment
    )
    if held is not None:
        await uow.pending_identifiers.extend(
            held, until=moment + auth_settings().CODE_TTL
        )
    return code


def can_text(label: str) -> bool:
    """Whether text messages can go out; a warning names ``label`` if not.

    ``label`` names who waits for the code, by id: never the number.
    """
    from domainkit.apps import registry

    if registry.is_installed(NOTIFICATIONS):
        return True
    logger.warning(
        "%s has a code to text, and %s is not installed.", label, NOTIFICATIONS
    )
    return False


async def text_code(number: str, code: str, purpose: str, uow: AuthUnitOfWork) -> None:
    """Queue a text message with ``code``; it leaves with ``uow``'s commit.

    Written in the active language (``code_text``).
    """
    from domainkit.contrib.notifications import send_sms

    await send_sms(number, code_text(code, purpose), uow=uow)


def code_text(code: str, purpose: str) -> str:
    """The text message that carries ``code``, in the active language.

    ``purpose`` ("reset your password") is translated in the ``code``
    context (``pgettext``), so a project adds its own purposes to its
    catalogs that way.
    """
    return gettext(
        "{code} is your code to {purpose}. It works for {valid_for}. "
        "Never give it to anyone."
    ).format(
        code=code,
        purpose=pgettext("code", purpose),
        valid_for=describe(auth_settings().CODE_TTL),
    )


async def mail_user(
    user: AbstractBaseUser, template: str, context: Mapping[str, object] | None = None
) -> bool:
    """Mail ``user`` at their address from ``template``; False where none can go.

    The template is given ``user``, ``username``, and ``context``. For a
    notice an app built on auth sends, from a task (``integration``): a
    device was bound, say. Nothing is mailed to a user with no address, or
    with one that cannot take mail. The mail is in the user's language
    (``language_of``), from its template where there is one.
    """
    from domainkit.contrib.mail import deliver, render_mail

    address = email_of(user)
    if address is None or not _mailable(user, address):
        return False
    filled = {"user": user, "username": user.get_username(), **(context or {})}
    with override(language_of(user)):
        mail = render_mail(template, filled, to=[address])
    await deliver([mail])
    return True


def language_of(user: AbstractBaseUser | None, requested: str | None = None) -> str:
    """The language to write to ``user`` in: one of ``LANGUAGES``.

    The user's own, where the user model names it (``LANGUAGE_FIELD``);
    else ``requested``, the language of the request that asked (a task's
    ``language``); else the active language: the request's, or
    ``LANGUAGE_CODE``. A value ``LANGUAGES`` does not list is passed over;
    ``ar-eg`` is ``ar`` where only ``ar`` is listed.
    """
    languages = [code for code, _ in settings.LANGUAGES]
    chosen = get_language()
    if requested:
        chosen = negotiate(requested, languages, chosen)
    field = None if user is None else user.LANGUAGE_FIELD
    stored = getattr(user, field, None) if field else None
    if isinstance(stored, str) and stored:
        return negotiate(stored, languages, chosen)
    return chosen


class LanguageArgument(TypedDict, total=False):
    """A task's ``language`` keyword argument (``language_argument``)."""

    language: str


def language_argument() -> LanguageArgument:
    """The request's language, as a task's keyword argument: ``{"language": "ar"}``.

    Nothing when it is ``LANGUAGE_CODE``, which the worker writes in
    anyway: the task's arguments are then what they were before 2.4.
    """
    language = get_language()
    if language == settings.LANGUAGE_CODE:
        return {}
    return {"language": language}


async def _mail_code(
    user: AbstractBaseUser, address: str, code: str, template: str
) -> None:
    """Mail ``code`` to ``address`` with ``template``."""
    from domainkit.contrib.mail import deliver, render_mail

    context = code_context(code, user)
    await deliver([render_mail(template, context, to=[address])])


async def send_email_verification(
    user_id: UUID, language: str | None = None, value: str | None = None
) -> None:
    """Mail a verification code to the user's address.

    The ``domainkit.auth.send_email_verification`` task. Nothing goes to an
    address that is verified already. A new code replaces the one before.
    ``language`` is the request's (``language_of``). An address held for a
    change gets it instead, and is held as long as the code works
    (ADR 0153). With ``value``, the address the request was counted for,
    nothing goes to any other.
    """
    async with AuthUnitOfWork() as uow:
        user = await uow.users.find(UserId(user_id))
        held = None
        if user is not None:
            held = await uow.pending_identifiers.get(user.id, EMAIL)
    if user is None or not user.is_active:
        return
    if held is None and getattr(user, "email_verified", True):
        return
    address = held.value if held else email_of(user)
    if address is None or not _mailable(user, address):
        return
    if value is not None and not same_email(address, value):
        return
    async with AuthUnitOfWork() as uow:
        code = await _issue(uow, EMAIL_VERIFICATION, address, user, held)
        await uow.commit()
    with override(language_of(user, language)):
        await _mail_code(user, address, code, "auth/email_verification_code")


def _mailable(user: AbstractBaseUser, address: str) -> bool:
    """Whether ``address`` can take mail; a warning names the user if not.

    The warning gives the user's id, never the address: logs keep no
    personal data.
    """
    try:
        validate_email(address)
    except InvalidEmail:
        logger.warning("User %s has an address that cannot take mail.", user.id)
        return False
    return True


def reaches_proved(user: AbstractBaseUser, *, texted: bool) -> bool:
    """Whether a code may go to ``user``'s number (``texted``), or address.

    Only where the user proved it, unless ``AUTH.CODES_TO_UNPROVED``: a
    code that opens an account goes nowhere its owner never showed they
    read. A user model without the ``*_verified`` field counts it proved,
    as before 2.4. The user's id is logged, never the identifier.
    """
    if auth_settings().CODES_TO_UNPROVED:
        return True
    proved = bool(
        getattr(user, "mobile_number_verified" if texted else "email_verified", True)
    )
    if not proved:
        logger.info(
            "Sent no code to user %s: their %s is not proved.",
            user.id,
            "number" if texted else "address",
        )
    return proved


def register_tasks() -> None:
    """Register the tasks that send the codes (with messaging installed)."""
    task(name=VERIFICATION_TASK)(send_email_verification)
    task(name=RESET_CODE_TASK)(send_password_reset_code)
    task(name=MOBILE_VERIFICATION_TASK)(send_mobile_verification)


async def _limit_mail(request: Request, scope: str, *recipients: str) -> None:
    """Count a request that sends mail, per client address and per recipient."""
    await throttle(
        request,
        auth_settings().EMAIL_RATE,
        [address_key(request, scope), *recipients],
        action=f"auth.{scope.replace('-', '_')}",
        detail="Too many requests for mail; try again later.",
    )


async def _count_failed_check(request: Request, scope: str) -> None:
    """Count a code that did not hold, per client address (``LOGIN_RATE``).

    Raises:
        APIError: 429, past the rate.
    """
    await count_failure(
        request,
        auth_settings().LOGIN_RATE,
        address_key(request, f"{scope}-confirm"),
        action=f"auth.{scope.replace('-', '_')}",
        detail="Too many attempts; try again later.",
    )


def code_context(code: str, user: AbstractBaseUser | None = None) -> dict[str, object]:
    """What the code templates are given (no user yet for a signup)."""
    return {
        "user": user,
        "username": "" if user is None else user.get_username(),
        "code": code,
        "valid_for": describe(auth_settings().CODE_TTL),
    }


def describe(duration: timedelta) -> str:
    """``duration`` in words, in the active language: ``3 days``, ``1 hour``."""
    seconds = math.ceil(duration.total_seconds())
    if seconds % 86400 == 0:
        count = seconds // 86400
        words = ngettext("{count} day", "{count} days", count)
    elif seconds % 3600 == 0:
        count = seconds // 3600
        words = ngettext("{count} hour", "{count} hours", count)
    else:
        count = math.ceil(seconds / 60)
        words = ngettext("{count} minute", "{count} minutes", count)
    return words.format(count=count)
