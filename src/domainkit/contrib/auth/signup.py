"""Signing up: anyone may ask for an account, if ``AUTH.SIGNUP_ENABLED`` says so.

Off by default: the routes answer 404 until it is on. Install messaging
and mail, and mount the router::

    from domainkit.contrib.auth.signup import router as signup_router

    router.include_router(signup_router, prefix="/auth")

``POST /signup`` (anyone) takes an email address (or, where numbers
identify users, a ``mobile_number`` alone), a username where usernames
identify users (``AUTH.IDENTIFIERS``), and no password; a user model's other
``REQUIRED_FIELDS`` (``signup_fields()``) come under ``fields``, every one,
with any of its ``SIGNUP_OPTIONAL_FIELDS`` (``signup_optional_fields()``,
since 2.13), each checked by its type and markers as any change to a user
is. The fields are checked at once: a refusal there says nothing about
other accounts. Whether optional fields are given changes neither the
answer nor the work done; they are kept with the pending signup and set
on the account its code makes.
Then the request is kept as a pending signup, and it answers 202, doing
the same work whatever accounts exist. The worker sends a code of 6
digits (ADR 0126) to the address, or by text message to a number given
alone, or, when the username is taken, or an account proved what the
code would prove, word that it is. An account that holds that address
or number but never proved it does not stop a signup: the signup whose
code proves it takes it from that account (ADR 0133).
``POST /signup/code`` (anyone) takes the address or the number, the code,
and a password, checked by ``AUTH.PASSWORD_VALIDATORS``, and makes the
account, its address or number verified.

A signup that gives an address and a number sends its code to the
address, or, where neither the address nor a username given identifies
users (``AUTH.IDENTIFIERS``), to the number. The code proves that one
alone: the account is made without the other, which is held
(``uow.pending_identifiers``) and sent a code of its own, which
``/mobile-verification/code`` (or ``/email-verification/code``) takes, as
for a user's own new value (ADR 0153). Until then it neither leaves an
account that holds it, nor decides which mail or text the signup gets,
so that tells nothing of it (ADR 0171).

Whoever reads the mail chooses the password, so whoever asked with
someone else's address gains nothing: the account made is the address
owner's, with a password only they know (no pre-account hijacking). No
account exists until then, so nothing anyone else can see differs
between an address that has an account and one that has none: whether
it has one is told only to whoever reads its mail. A pending signup
reserves nothing: several may name one username, and the first confirmed
gets it; the others' codes then answer 409. A username taken is told to
whoever gives their own address, as any signup must. Attempts count
against ``AUTH.EMAIL_RATE`` per client address and per address or
number, wrong codes against ``AUTH.LOGIN_RATE`` per client address.
Pending signups (a username and an address, no password) are kept in a
table of their own, never in fixtures, and deleted once used, when the
address is taken, or hourly once their code has expired. Since 2.0,
codes are the only way: the signup links of 1.x are gone.

With ``AUTH["STEP_FLOWS"]`` (since 2.14, ADR 0204), a signup also goes in
steps a client resumes with a flow token: ``/signup/verify`` takes the
code, ``/signup/password`` the password, ``GET /signup/flow`` tells where
the flow is, and ``/signup/resend`` sends the code again (``flows``).
"""

import dataclasses
from typing import Final, cast
from uuid import UUID

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from domainkit.contrib.messaging import task
from domainkit.exceptions import DomainkitError
from domainkit.http.access import Public
from domainkit.http.errors import APIError, error_responses
from domainkit.i18n import gettext, override

from ._http import PASSWORD_MAX_LENGTH, no_store
from .captcha import captcha
from .codes import SIGNUP, target_of
from .events import UserSignedUp
from .exceptions import InvalidUserField, UnknownUserField
from .flows import (
    LOGIN,
    SET_PASSWORD,
    SIGNUP_FLOW,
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
from .hashers import amake_password
from .models import (
    USERNAME_MAX_LENGTH,
    AbstractBaseUser,
    AbstractUser,
    PasswordHash,
    normalize_mobile_number,
)
from .recovery import (
    IDENTIFIER_MAX_LENGTH,
    CodeIn,
    EmailAddress,
    InvalidCode,
    code_context,
    language_argument,
    language_of,
    release,
    send_email_verification,
    send_mobile_verification,
    text_code,
)
from .repositories import PendingSignup, StepFlow
from .settings import AuthSettings, auth_settings, identifier_fields
from .throttling import (
    address_key,
    audit_refusal,
    count_failure,
    email_key,
    throttle,
)
from .tokens import utc_now
from .uow import AuthUnitOfWork
from .users import FieldValue, get_user_model, typed_fields
from .validators import avalidate_password

__all__ = [
    "router",
]

SIGNUP_CODE_TASK: Final = "domainkit.auth.send_signup_code"
MOBILE_NUMBER: Final = "mobile_number"
EMAIL: Final = "email"
"""What a held address replaces (``uow.pending_identifiers``)."""
TAKEN: Final = {
    False: (
        "An account already uses this address. If it was you, log in, or "
        "reset your password."
    ),
    True: (
        "An account already uses this address, or the username chosen. If it "
        "was you, log in, reset your password, or sign up again with another "
        "username."
    ),
}
"""What ``auth/signup_exists`` says is taken (its ``taken``), by whether the
signup chose a username, which only ``AUTH.IDENTIFIERS`` lets it choose. A
number given with the address plays no part (ADR 0171)."""
TAKEN_NAME: Final = (
    "An account already uses this username or this address; sign up again "
    "with another username, or log in."
)
SIGNUP_TAKEN: Final = {
    (False, False): (
        "An account already uses this address; log in, or reset your password."
    ),
    (False, True): (
        "An account already uses this number; log in, or reset your password."
    ),
    (True, False): TAKEN_NAME,
    (True, True): (
        "An account already uses this username or this number; sign up again "
        "with another username, or log in."
    ),
}
"""The detail of ``409 signup_taken``, by whether the signup chose a
username, and was made by a number alone: what its code proves, and no
more."""

router = APIRouter(tags=["auth"])


class SignupIn(BaseModel):
    """The account to ask for: its email address, or its mobile number.

    No password: whoever reads the code chooses it (``SignupCodeIn``).
    """

    model_config = ConfigDict(extra="forbid")

    username: str | None = Field(
        default=None, min_length=1, max_length=USERNAME_MAX_LENGTH
    )
    """Only where usernames identify users (``AUTH.IDENTIFIERS``): elsewhere
    nobody logs in with it, and a name anyone chose (someone else's address)
    would only stand in an operator's way."""
    email: EmailAddress | None = None
    mobile_number: str | None = Field(default=None, min_length=1, max_length=32)
    """Where ``mobile_number`` identifies users: the code goes to it when no
    email address is given."""
    fields: dict[str, FieldValue] = Field(default_factory=dict)
    """The user model's other ``REQUIRED_FIELDS`` (``signup_fields()``), every
    one, and any of its ``SIGNUP_OPTIONAL_FIELDS``
    (``signup_optional_fields()``, since 2.13)."""


class SignupCodeIn(BaseModel):
    """The address or number the code went to, the code, and the password."""

    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=1, max_length=IDENTIFIER_MAX_LENGTH)
    code: str = Field(min_length=1, max_length=32, repr=False)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH, repr=False)


class SignupPasswordIn(BaseModel):
    """The password of the account a signup flow makes (``/signup/password``)."""

    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH, repr=False)


class SignupTaken(APIError):
    """The username or the address got an account before the code was used (409)."""

    def __init__(self, pending: PendingSignup, number: str | None) -> None:
        """Use status 409 and the code ``signup_taken``.

        The detail names what the signup gave (``SIGNUP_TAKEN``), and the
        ``number`` its code proved, if it was texted; another username is
        suggested only to a signup that chose one: elsewhere usernames
        identify no one (``AUTH.IDENTIFIERS``).
        """
        given = (pending.username is not None, number is not None)
        super().__init__(
            status.HTTP_409_CONFLICT, SIGNUP_TAKEN[given], code="signup_taken"
        )


@router.post(
    "/signup",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Public, captcha("signup")],
    response_model_exclude_none=True,
    responses=error_responses(
        status.HTTP_404_NOT_FOUND,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
)
async def signup(body: SignupIn, request: Request, response: Response) -> StartedOut:
    """Check the account's fields; keep it until its code is used.

    With step flows (``AUTH["STEP_FLOWS"]``, ADR 0204), the answer also
    holds a ``flow_token`` and the ``next_step``, the same whatever
    accounts exist, and the pending signup is kept ``SIGNUP_TTL``.

    Raises:
        APIError: 422 ``missing_value`` without an address (or, where
            numbers identify users, a number).
        InvalidUserField: No ``mobile_number``, where the user model
            requires one (``REQUIRED_FIELDS``) and numbers identify users.
        UnknownUserField: A number, where numbers do not identify users,
            or a username, where usernames do not.
        InvalidMobileNumber: The number is not in international form.
    """
    config = _enabled()
    no_store(response)  # With step flows, it holds the flow's token.
    model = get_user_model()
    identifiers = identifier_fields(model)
    if body.mobile_number is not None and MOBILE_NUMBER not in identifiers:
        raise UnknownUserField(
            "A mobile number can be given only where it identifies users "
            "(AUTH.IDENTIFIERS)."
        )
    if body.mobile_number is None and MOBILE_NUMBER in _own(model, identifiers):
        raise InvalidUserField(f"These user fields are required: {MOBILE_NUMBER}.")
    if body.email is None and body.mobile_number is None:
        raise APIError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Give an email address.",
            code="missing_value",
        )
    if body.username is not None and model.USERNAME_FIELD not in identifiers:
        # Nobody logs in with it there: a name anyone chose, such as
        # someone else's address, would only stand in an operator's way.
        raise UnknownUserField(
            "A username can be chosen only where usernames identify users "
            "(AUTH.IDENTIFIERS)."
        )
    number = (
        None
        if body.mobile_number is None
        else normalize_mobile_number(body.mobile_number)
    )
    texted = _by_text(body.username, body.email, number)
    contact = cast(str, number if texted else body.email)
    await throttle(
        request,
        config.EMAIL_RATE,
        [address_key(request, "signup"), email_key("signup", contact)],
        action="auth.signup",
        detail="Too many requests for mail; try again later.",
    )
    given = _given(model, body.fields, identifiers)
    fields: dict[str, object] = {}
    if body.username is not None:
        fields[model.USERNAME_FIELD] = body.username
    if body.email is not None:
        fields[cast(str, model.EMAIL_FIELD)] = body.email
    if number is not None:
        fields[MOBILE_NUMBER] = number
    # Builds a user the way confirming will, so its fields are checked now.
    candidate = model.create(
        password=PasswordHash.unusable(), **fields, **typed_fields(model, given)
    )
    stepped = config.STEP_FLOWS.ENABLED
    flow: dict[str, object] = {}
    async with AuthUnitOfWork() as uow:
        pending = await uow.signups.add(
            username=getattr(candidate, model.USERNAME_FIELD, None) or None,
            email=getattr(candidate, cast(str, model.EMAIL_FIELD)) or None,
            mobile_number=getattr(candidate, MOBILE_NUMBER, None),
            ttl=config.STEP_FLOWS.SIGNUP_TTL if stepped else config.CODE_TTL,
            fields=given,
        )
        if stepped:
            token, started = new_flow(
                SIGNUP_FLOW,
                VERIFY_MOBILE if texted else VERIFY_EMAIL,
                target_of(contact),
                expires_at=pending.expires_at,
                now=pending.created_at,
                signup_id=pending.id,
            )
            await uow.step_flows.add(started)
            flow = {"flow_token": token, **described(started)}
        uow.defer(send_signup_code, signup_id=pending.id, **language_argument())
        await uow.commit()
    return StartedOut(detail=_check_detail(texted), **flow)


def _check_detail(texted: bool) -> str:
    """What a signup's answer says: where to look for its code."""
    if texted:
        return "Check your text messages to finish signing up."
    return "Check your email to finish signing up."


@router.post(
    "/signup/code",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Public],
    responses=error_responses(
        status.HTTP_400_BAD_REQUEST,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_429_TOO_MANY_REQUESTS,
        status.HTTP_503_SERVICE_UNAVAILABLE,
    ),
)
async def confirm_signup_code(body: SignupCodeIn, request: Request) -> None:
    """Make the account the code was sent for, with the password chosen now.

    A password the validators refuse leaves the code working, to try
    another; the address, or the number, is verified by the code: the one
    the code was sent to, whatever ``AUTH.IDENTIFIERS`` says now.
    """
    config = _enabled()
    async with AuthUnitOfWork() as uow:
        target = target_of(body.identifier)
        proven = await uow.verification_codes.check(SIGNUP, target, body.code)
        pending = None
        if proven is not None and proven.signup_id is not None:
            pending = await uow.signups.get(proven.signup_id)
        if pending is not None and not pending.expired():
            number = _proved_number(pending, target)
            user = await _finish(uow, pending, number, body.password)
            await _hold_other(request, user, pending, number)
            return
        await uow.commit()  # A wrong try stays counted.
    await count_failure(
        request,
        config.LOGIN_RATE,
        address_key(request, "signup-confirm"),
        action="auth.signup",
        detail="Too many attempts; try again later.",
    )
    await audit_refusal("auth.signup", "invalid_verification_code")
    raise InvalidCode


@router.get(
    "/signup/flow",
    dependencies=[Public],
    response_model_exclude_none=True,
    responses=error_responses(status.HTTP_404_NOT_FOUND, status.HTTP_410_GONE),
)
async def signup_flow(token: FlowToken) -> FlowOut:
    """Where the signup flow is: its ``next_step``, for a client that came back.

    The same before its code comes back whatever accounts exist: a code
    sent to an address an account proved says so to its reader alone.
    """
    _enabled()
    step_flows()
    return FlowOut(**described(await find_flow(token, SIGNUP_FLOW)))


@router.post(
    "/signup/resend",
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
async def resend_signup_code(token: FlowToken, request: Request) -> FlowOut:
    """Send the flow's code again, once ``RESEND_AFTER`` has passed.

    Counted against ``AUTH.EMAIL_RATE`` per client address and per
    address or number, as ``/signup`` is. The worker sends it as it sent
    the first, or word that an account has the address.
    """
    config = _enabled()
    step_flows()
    flow = await find_flow(token, SIGNUP_FLOW)
    at_step(flow, *VERIFYING)
    if wait := resend_in(flow):
        raise too_soon(wait)
    async with AuthUnitOfWork() as uow:
        pending = await uow.signups.get(cast(UUID, flow.signup_id))
    contact = _contact(pending, flow)
    await throttle(
        request,
        config.EMAIL_RATE,
        [address_key(request, "signup"), email_key("signup", contact)],
        action="auth.signup",
        detail="Too many requests for mail; try again later.",
    )
    now = utc_now()
    async with AuthUnitOfWork() as uow:
        if not await uow.step_flows.sent(flow, at=now):
            raise too_soon(resend_in(dataclasses.replace(flow, sent_at=now)))
        if pending is not None:
            uow.defer(send_signup_code, signup_id=pending.id, **language_argument())
        await uow.commit()
    detail = _check_detail(flow.next_step == VERIFY_MOBILE)
    return FlowOut(detail=detail, **described(dataclasses.replace(flow, sent_at=now)))


@router.post(
    "/signup/verify",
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
async def verify_signup_code(
    body: CodeIn, token: FlowToken, request: Request
) -> FlowOut:
    """Prove the address or the number with the code the flow sent; no account yet.

    The code must be the one sent for this flow's signup. The password
    then waits ``PROVED_TTL``, never past the flow's end. A wrong code
    is counted as ``/signup/code`` counts it.
    """
    config = _enabled()
    flows = step_flows()
    flow = await find_flow(token, SIGNUP_FLOW)
    at_step(flow, *VERIFYING)
    moved = None
    async with AuthUnitOfWork() as uow:
        proven = await uow.verification_codes.check(
            SIGNUP, flow.target, body.code, signup_id=flow.signup_id
        )
        if proven is not None:
            until = min(flow.expires_at, utc_now() + flows.PROVED_TTL)
            if await uow.step_flows.advance(
                flow, next_step=SET_PASSWORD, expires_at=until
            ):
                moved = dataclasses.replace(
                    flow, next_step=SET_PASSWORD, expires_at=until
                )
        await uow.commit()  # A wrong try stays counted.
    if moved is not None:
        return FlowOut(**described(moved))
    await count_failure(
        request,
        config.LOGIN_RATE,
        address_key(request, "signup-confirm"),
        action="auth.signup",
        detail="Too many attempts; try again later.",
    )
    await audit_refusal("auth.signup", "invalid_verification_code")
    raise InvalidCode


@router.post(
    "/signup/password",
    dependencies=[Public],
    response_model_exclude_none=True,
    responses=error_responses(
        status.HTTP_404_NOT_FOUND,
        status.HTTP_409_CONFLICT,
        status.HTTP_410_GONE,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        status.HTTP_503_SERVICE_UNAVAILABLE,
    ),
)
async def set_signup_password(
    body: SignupPasswordIn, token: FlowToken, request: Request
) -> FlowOut:
    """Make the account the flow proved, with this password; the flow ends.

    As ``/signup/code`` makes it, once the code came back at
    ``/signup/verify``: a password the validators refuse leaves the flow
    at this step. The client then logs in (``next_step`` ``login``), so
    that every login goes through ``/login``'s checks (ADR 0204).

    Raises:
        SignupTaken: The username, the address, or the number got an
            account first; the flow ends.
    """
    _enabled()
    step_flows()
    flow = await find_flow(token, SIGNUP_FLOW)
    at_step(flow, SET_PASSWORD)
    async with AuthUnitOfWork() as uow:
        pending = await uow.signups.get(cast(UUID, flow.signup_id))
        if pending is None or pending.expired():
            raise FlowExpired  # Made at /signup/code, or taken.
        number = _proved_number(pending, flow.target)
        user = await _finish(uow, pending, number, body.password, flow)
    await _hold_other(request, user, pending, number)
    return FlowOut(next_step=LOGIN)


async def _finish(
    uow: AuthUnitOfWork,
    pending: PendingSignup,
    number: str | None,
    password: str,
    flow: StepFlow | None = None,
) -> AbstractBaseUser:
    """Make the account ``pending`` asks for, with ``password``; commit.

    A password the validators refuse raises before anything is spent. The
    ``flow`` it finishes, if any, ends with it.

    Raises:
        FlowExpired: Another request finished ``flow``.
        SignupTaken: What the code proved got an account first; the
            pending signup is gone.
    """
    model = get_user_model()
    account = _account(model, pending, PasswordHash.unusable(), number)
    # Raises: nothing is spent.
    await avalidate_password(password, account)
    hashed = PasswordHash(await amake_password(password))
    if flow is not None and not await uow.step_flows.finish(flow):
        raise FlowExpired
    await uow.signups.remove(pending.id)  # The code works once.
    holders = await _unproved_holders(uow, pending, number)
    if holders is None:
        await uow.commit()
        raise SignupTaken(pending, number)
    for holder in holders:  # The code proved what they never did.
        await _release(uow, holder, pending, number)
    await uow.session.flush()  # A released number is free to insert.
    user = await _make_account(uow, pending, hashed, number)
    await uow.commit()
    return user


async def _hold_other(
    request: Request, user: AbstractBaseUser, pending: PendingSignup, number: str | None
) -> None:
    """Hold what the signup gave and its code did not prove (``_hold``)."""
    if number is None and pending.mobile_number:
        await _hold(request, user, MOBILE_NUMBER, pending.mobile_number)
    elif number is not None and pending.email:
        await _hold(request, user, EMAIL, pending.email)


def _contact(pending: PendingSignup | None, flow: StepFlow) -> str:
    """Where a signup flow's code goes, as ``/signup`` counted it.

    The flow's target, where the pending signup is gone: nothing is sent.
    """
    if pending is None:
        return flow.target
    if flow.next_step == VERIFY_MOBILE:
        return cast(str, pending.mobile_number)
    return cast(str, pending.email)


async def send_signup_code(signup_id: UUID, language: str | None = None) -> None:
    """Send the address, or the number, a code that makes the account.

    The ``domainkit.auth.send_signup_code`` task. An address or a number
    an account proved, or a username taken, is told so instead, and the
    pending signup is deleted (an account that never proved the address
    or the number does not hold it against a signup: ADR 0133):
    a text goes with that commit, and a mail before it, so a retry after a
    failed delivery still tells. One gone or expired is left alone. There
    is no user yet: it is written in ``language``, the request's
    (``language_of``).
    """
    with override(language_of(None, language)):
        await _send_signup_code(signup_id)


async def _send_signup_code(signup_id: UUID) -> None:
    """``send_signup_code``, in the active language."""
    from domainkit.contrib.mail import deliver, render_mail

    async with AuthUnitOfWork() as uow:
        pending = await uow.signups.get(signup_id)
        if pending is None or pending.expired():
            return
        number = _texted(pending)
        holders = await _unproved_holders(uow, pending, number)
        if holders is None:
            if number is None:
                context: dict[str, object] = {
                    "email": pending.email,
                    "taken": gettext(TAKEN[pending.username is not None]),
                }
                to = [cast(str, pending.email)]
                await deliver([render_mail("auth/signup_exists", context, to=to)])
            else:  # auth.E107: notifications are installed.
                await _text_taken(number, uow)
            await uow.signups.remove(pending.id)
            await uow.commit()
            return
        contact = cast(str, number or pending.email)
        code = await uow.verification_codes.issue(
            SIGNUP, target_of(contact), signup_id=pending.id
        )
        if number is not None:
            await text_code(number, code, "finish signing up", uow)
        await uow.commit()
    if number is None:
        # An account holds the address unproved: the reader learns what
        # using the code does to it (ADR 0133).
        template = "auth/signup_code_held" if holders else "auth/signup_code"
        mail = render_mail(template, code_context(code), to=[contact])
        await deliver([mail])


async def _text_taken(number: str, uow: AuthUnitOfWork) -> None:
    """Tell ``number`` that an account uses it already."""
    from domainkit.contrib.notifications import send_sms

    body = gettext(
        "Someone tried to sign up with this number, and an account uses it "
        "already. If it was you, log in, or reset your password."
    )
    await send_sms(number, body, uow=uow)


def register_tasks() -> None:
    """Register the task that sends signup codes (with messaging)."""
    task(name=SIGNUP_CODE_TASK)(send_signup_code)


def _enabled() -> AuthSettings:
    """The settings, if signing up is on.

    Raises:
        APIError: 404, while ``AUTH.SIGNUP_ENABLED`` is off.
    """
    config = auth_settings()
    if not config.SIGNUP_ENABLED:
        raise APIError(status.HTTP_404_NOT_FOUND, "Not Found", code="not_found")
    return config


async def _unproved_holders(
    uow: AuthUnitOfWork, pending: PendingSignup, number: str | None
) -> list[AbstractBaseUser] | None:
    """The accounts that hold what the signup's code proves, unproved.

    The code proves the address, or a number given alone (``_texted``): a
    number given with an address is proved by a code of its own, later,
    and counts for nothing here (ADR 0171). None when the signup cannot be
    made: an account has its username (in any case), or proved its address
    (in any case of its ASCII letters) or that number. An account that
    holds it but never proved it does not stop a signup whose code proves
    it: the signup takes it (ADR 0133). A user model with no such proof
    counts as having proved it.
    """
    if pending.username and await uow.users.username_taken(pending.username):
        return None
    holders: list[AbstractBaseUser] = []
    if number is None and pending.email:
        for user in await uow.users.find_by_email(pending.email):
            if getattr(user, "email_verified", True):
                return None
            holders.append(user)
    if number is not None:
        texted = await uow.users.find_by_mobile_number(number)
        if texted is not None:
            if getattr(texted, "mobile_number_verified", True):
                return None
            holders.append(texted)  # Texted: no address holder.
    return holders


def _by_text(username: str | None, email: str | None, number: str | None) -> bool:
    """Whether a signup's code goes to its number, and proves the number.

    A number given alone; or with an address where neither the address
    nor a username given identifies users (``AUTH.IDENTIFIERS``): the
    account made with the address alone could not log in.
    """
    if number is None:
        return False
    if email is None:
        return True
    model = get_user_model()
    fields = identifier_fields(model)
    named = username is not None and model.USERNAME_FIELD in fields
    return model.EMAIL_FIELD not in fields and not named


def _texted(pending: PendingSignup) -> str | None:
    """The number the signup's code is to be texted to, if any (``_by_text``).

    Decided when the code is sent; once it comes back, what it proves is
    where it went (``_proved_number``).
    """
    if _by_text(pending.username, pending.email, pending.mobile_number):
        return pending.mobile_number
    return None


def _proved_number(pending: PendingSignup, target: str) -> str | None:
    """The number a signup's code proved: the one it was texted to, if it was.

    Read from the target the code was kept under, not from the settings of
    the moment: were ``AUTH.IDENTIFIERS`` changed while the code was out,
    a code texted to one value must not prove the other.
    """
    number = pending.mobile_number
    return number if number and target_of(number) == target else None


async def _release(
    uow: AuthUnitOfWork,
    holder: AbstractBaseUser,
    pending: PendingSignup,
    number: str | None,
) -> None:
    """Take what the code proved from ``holder``: ``number``, or the address."""
    email = None if number else pending.email
    await release(uow, holder, email=email, mobile_number=number)


SENDS: Final = {EMAIL: send_email_verification, MOBILE_NUMBER: send_mobile_verification}
"""The task that sends a held value of each field its code."""


async def _hold(
    request: Request, user: AbstractBaseUser, field: str, value: str
) -> None:
    """Hold what the signup's code did not prove, and send it a code of its own.

    As ``POST /mobile-verification`` (or ``/email-verification``) holds a
    user's new value (ADR 0153): its own verification route takes the
    code, and only then does the value reach the account, or its reader
    learn that another account proved it (ADR 0171). The ``on_manage_logins``
    checks do not run: they keep a session from adding a way into an
    account that has logins, and this account was just made, by a request
    with no session. Counted against ``AUTH.EMAIL_RATE`` per value among
    signups, as a signup by that value is. Past the rate, or where it
    cannot be counted, the account is made without it, and its user asks
    for a code later, with the value in the body. Held once the account
    is: in a transaction of its own. The task sends only to this value.
    """
    try:
        await throttle(
            request,
            auth_settings().EMAIL_RATE,
            [email_key("signup", value)],
            action="auth.signup",
            detail="Too many requests for mail; try again later.",
        )
    except DomainkitError:  # Refused, or counted out.
        return
    ttl = auth_settings().CODE_TTL
    async with AuthUnitOfWork() as uow:
        await uow.pending_identifiers.hold(user.id, field, value, ttl=ttl)
        uow.defer(SENDS[field], user_id=user.id, value=value, **language_argument())
        await uow.commit()


def _account(
    model: type[AbstractBaseUser],
    pending: PendingSignup,
    password: PasswordHash,
    number: str | None,
) -> AbstractBaseUser:
    """The user the signup asks for, with ``password``.

    Only what the code proved is on it, ``number`` or else the address: the
    other's own code adds it (``_hold``).
    """
    fields: dict[str, object] = {}
    if pending.username is not None:
        fields[model.USERNAME_FIELD] = pending.username
    if number is None and pending.email is not None:
        fields[cast(str, model.EMAIL_FIELD)] = pending.email
    if number is not None:
        fields[MOBILE_NUMBER] = number
    extra = typed_fields(model, pending.fields or {})
    return model.create(password=password, **fields, **extra)


def _own(model: type[AbstractBaseUser], identifiers: tuple[str, ...]) -> set[str]:
    """The ``signup_fields()`` a signup takes on their own, not under ``fields``.

    ``mobile_number``, where it identifies users: it comes as
    ``mobile_number``, and is proved by a code, as a signup proves it
    (ADR 0171). Under ``fields`` it would be stored unproved.
    """
    wanted = set(model.signup_fields())
    return wanted & {MOBILE_NUMBER} & set(identifiers)


def _given(
    model: type[AbstractBaseUser],
    fields: dict[str, FieldValue],
    identifiers: tuple[str, ...],
) -> dict[str, FieldValue]:
    """``fields``, if they are the model's ``signup_fields()``, every one.

    But those the signup takes on their own (``_own``); with any of its
    ``signup_optional_fields()``, which may be left out.

    Raises:
        UnknownUserField: A field is not one a signup gives.
        InvalidUserField: One of them is missing.
    """
    own = _own(model, identifiers)
    wanted = [name for name in model.signup_fields() if name not in own]
    allowed = set(wanted) | model.signup_optional_fields()
    if unknown := sorted(set(fields) - allowed):
        raise UnknownUserField(
            f"These user fields cannot be given here: {', '.join(unknown)}."
        )
    if missing := [name for name in wanted if name not in fields]:
        raise InvalidUserField(f"These user fields are required: {', '.join(missing)}.")
    return fields


async def _make_account(
    uow: AuthUnitOfWork,
    pending: PendingSignup,
    password: PasswordHash,
    number: str | None,
) -> AbstractBaseUser:
    """Add the user the signup asked for, verified by the code; return it.

    What the code proved is verified: ``number``, or else the address. The
    password is kept in the history, as every password stored is
    (``AUTH.PASSWORD_HISTORY``, AUTH-15).
    """
    user = _account(uow.users.model, pending, password, number)
    # Startup checks that the user model can (AbstractUser can).
    if number is None:
        cast(AbstractUser, user).verify_email()
    else:
        cast(AbstractUser, user).verify_mobile_number()
    await uow.users.add(user)
    await uow.passwords.record(user.id, password)
    user.record(UserSignedUp(user_id=user.id))
    return user
