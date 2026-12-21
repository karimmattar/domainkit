"""Security notices: a password reset, and an address or a number replaced.

With ``AUTH.SECURITY_NOTICES`` (ADR 0204), durable handlers tell the user:

- ``PasswordReset``: a mail to their address, or, without one that takes
  mail, a text message to their number; each only if the user proved it.
- ``EmailChanged``: a mail to the address replaced, if the user had
  proved it; ``MobileNumberChanged``: a text to the number replaced.

NIST SP 800-63B-4 (4.2.3, 4.6) and OWASP ASVS 5.0 (6.3.7) ask for both: the
owner learns of a change they did not make while it can still be undone.
Nothing is sent to an address or number nobody proved: it may be anyone's
(ADR 0141). They run in the worker, in the user's language; the mails skip
the outbox, so no address is stored there but the event's own.
"""

from typing import Final

from domainkit.ddd import event_bus
from domainkit.i18n import gettext, override

from .events import EmailChanged, MobileNumberChanged, PasswordReset
from .models import AbstractBaseUser, UserId
from .onetime import email_of
from .recovery import can_text, language_of, mail_user
from .uow import AuthUnitOfWork

__all__ = [
    "notify_email_changed",
    "notify_number_changed",
    "notify_password_reset",
    "register_notices",
]

PASSWORD_RESET_NOTICE: Final = "auth/password_reset_notice"  # noqa: S105 - a template.
EMAIL_CHANGED_NOTICE: Final = "auth/email_changed_notice"


async def notify_password_reset(event: PasswordReset) -> None:
    """Tell the user their password was reset: by mail, else by text."""
    async with AuthUnitOfWork() as uow:
        user = await uow.users.find(UserId(event.user_id))
    if user is None:
        return
    proved = email_of(user) and getattr(user, "email_verified", True)
    if proved and await mail_user(user, PASSWORD_RESET_NOTICE):
        return
    number = getattr(user, "mobile_number", None)
    if number and getattr(user, "mobile_number_verified", True):
        await _text(user, number, reset=True)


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
        await _text(*notified, reset=False)


async def _notified(
    event: EmailChanged | MobileNumberChanged,
) -> tuple[AbstractBaseUser, str] | None:
    """The user to tell of ``event``, and where: none if nothing proved was replaced."""
    if not event.previous or not event.previous_verified:
        return None
    async with AuthUnitOfWork() as uow:
        user = await uow.users.find(UserId(event.user_id))
    return None if user is None else (user, event.previous)


async def _text(user: AbstractBaseUser, number: str, *, reset: bool) -> None:
    """Text ``number`` of a reset, or that it was replaced, if texts can go."""
    if not can_text(f"User {user.id}"):
        return
    from domainkit.contrib.notifications import send_sms

    with override(language_of(user)):
        if reset:
            body = gettext(
                "Your password was just reset. If it was not you, reset it "
                "again now, and tell us."
            )
        else:
            body = gettext(
                "This number no longer receives your account's codes: another "
                "one replaced it. If it was not you, tell us now."
            )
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
