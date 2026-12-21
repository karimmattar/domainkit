"""Security notices: a password reset, a second factor, an address replaced.

With ``AUTH.SECURITY_NOTICES`` (ADR 0204), durable handlers tell the user:

- ``PasswordReset``: a mail to their address, or, without one that takes
  mail, a text message to their number; each only if the user proved it.
- ``EmailChanged``: a mail to the address replaced, if the user had
  proved it; ``MobileNumberChanged``: a text to the number replaced.
- ``MfaEnabled`` and ``MfaDisabled``: as for a reset, that a second
  factor now guards logins, or no longer does.

NIST SP 800-63B-4 (4.2.3, 4.6) and OWASP ASVS 5.0 (6.3.7) ask for both: the
owner learns of a change they did not make while it can still be undone.
Nothing is sent to an address or number nobody proved: it may be anyone's
(ADR 0141). They run in the worker, in the user's language; the mails skip
the outbox, so no address is stored there but the event's own.
"""

from typing import Final
from uuid import UUID

from domainkit.ddd import event_bus
from domainkit.i18n import gettext, override

from .events import (
    EmailChanged,
    MfaDisabled,
    MfaEnabled,
    MobileNumberChanged,
    PasswordReset,
)
from .models import AbstractBaseUser, UserId
from .onetime import email_of
from .recovery import can_text, language_of, mail_user
from .uow import AuthUnitOfWork

__all__ = [
    "notify_email_changed",
    "notify_mfa_disabled",
    "notify_mfa_enabled",
    "notify_number_changed",
    "notify_password_reset",
    "register_notices",
]

PASSWORD_RESET_NOTICE: Final = "auth/password_reset_notice"  # noqa: S105 - a template.
EMAIL_CHANGED_NOTICE: Final = "auth/email_changed_notice"
MFA_ENABLED_NOTICE: Final = "auth/mfa_enabled_notice"
MFA_DISABLED_NOTICE: Final = "auth/mfa_disabled_notice"
RESET: Final = "reset"
REPLACED: Final = "replaced"
MFA_ON: Final = "mfa_on"
MFA_OFF: Final = "mfa_off"


async def notify_password_reset(event: PasswordReset) -> None:
    """Tell the user their password was reset: by mail, else by text."""
    await _tell(event.user_id, PASSWORD_RESET_NOTICE, RESET)


async def notify_mfa_enabled(event: MfaEnabled) -> None:
    """Tell the user a second factor now guards their logins."""
    await _tell(event.user_id, MFA_ENABLED_NOTICE, MFA_ON)


async def notify_mfa_disabled(event: MfaDisabled) -> None:
    """Tell the user their second factor was removed."""
    await _tell(event.user_id, MFA_DISABLED_NOTICE, MFA_OFF)


async def _tell(user_id: UUID, template: str, kind: str) -> None:
    """Mail the user from ``template``, else text them; only where they proved."""
    async with AuthUnitOfWork() as uow:
        user = await uow.users.find(UserId(user_id))
    if user is None:
        return
    proved = email_of(user) and getattr(user, "email_verified", True)
    if proved and await mail_user(user, template):
        return
    number = getattr(user, "mobile_number", None)
    if number and getattr(user, "mobile_number_verified", True):
        await _text(user, number, kind)


async def notify_email_changed(event: EmailChanged) -> None:
    """Mail the address replaced, if the user had proved it."""
    notified = await _notified(event)
    if notified is None:
        return
    user, previous = notified
    from domainkit.contrib.mail import deliver, render_mail

    # Neither the username nor the new address: either may be the new one.
    context = {"user": user}
    with override(language_of(user)):
        mail = render_mail(EMAIL_CHANGED_NOTICE, context, to=[previous])
    await deliver([mail])


async def notify_number_changed(event: MobileNumberChanged) -> None:
    """Text the number replaced, if the user had proved it."""
    notified = await _notified(event)
    if notified is not None:
        await _text(*notified, REPLACED)


async def _notified(
    event: EmailChanged | MobileNumberChanged,
) -> tuple[AbstractBaseUser, str] | None:
    """The user to tell of ``event``, and where: none if nothing proved was replaced."""
    if not event.previous or not event.previous_verified:
        return None
    async with AuthUnitOfWork() as uow:
        user = await uow.users.find(UserId(event.user_id))
    return None if user is None else (user, event.previous)


def _wording(kind: str) -> str:
    """The text message of a notice of ``kind``, in the active language."""
    if kind == RESET:
        return gettext(
            "Your password was just reset. If it was not you, reset it "
            "again now, and tell us."
        )
    if kind == MFA_ON:
        return gettext(
            "A second factor now guards the logins of your account. If it "
            "was not you, reset your password now, and tell us."
        )
    if kind == MFA_OFF:
        return gettext(
            "The second factor of your account was removed: a password alone "
            "now logs in. If it was not you, reset your password now, and "
            "tell us."
        )
    return gettext(
        "This number no longer receives your account's codes: another "
        "one replaced it. If it was not you, tell us now."
    )


async def _text(user: AbstractBaseUser, number: str, kind: str) -> None:
    """Text ``number`` the notice of ``kind``, if texts can go."""
    if not can_text(f"User {user.id}"):
        return
    from domainkit.contrib.notifications import send_sms

    with override(language_of(user)):
        body = _wording(kind)
    async with AuthUnitOfWork() as uow:
        await send_sms(number, body, uow=uow)
        await uow.commit()


def register_notices() -> None:
    """Subscribe the notices' durable handlers (``AuthConfig.ready``)."""
    event_bus.subscribe(
        PasswordReset,
        notify_password_reset,
        durable=True,
        name="domainkit.auth.notify_password_reset",
    )
    event_bus.subscribe(
        MfaEnabled,
        notify_mfa_enabled,
        durable=True,
        name="domainkit.auth.notify_mfa_enabled",
    )
    event_bus.subscribe(
        MfaDisabled,
        notify_mfa_disabled,
        durable=True,
        name="domainkit.auth.notify_mfa_disabled",
    )
    event_bus.subscribe(
        EmailChanged,
        notify_email_changed,
        durable=True,
        name="domainkit.auth.notify_email_changed",
    )
    event_bus.subscribe(
        MobileNumberChanged,
        notify_number_changed,
        durable=True,
        name="domainkit.auth.notify_number_changed",
    )
