"""Push notifications to a user: to every app of theirs that gave a token.

An app registers the token its push service gave it
(``POST /devices/push-tokens``, with its ``platform``: ``fcm``, ``apns``,
or ``huawei``); a token moves to whoever registers it last, and past
``DEVICES.MAX_PUSH_TOKENS`` a user's oldest tokens end. A use case then
notifies the user, through ``domainkit.contrib.notifications``::

    await notify_user(order.customer_id, "Shipped", "On its way", uow=uow)

One notification is queued per token, for the backend of its platform
(``NOTIFICATIONS.PUSH_BACKENDS``). A token its service no longer knows
is forgotten when the worker learns so (``PushTokenExpired``).

Each push to a user, ``notify_user``'s and the framework's own (CIBA's
requests), is told to the ``on_push`` hooks as it is queued, in its unit
of work, so a project keeps what a user can read again (an inbox) from
one place (since 3.1, user report N1).
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final
from uuid import UUID

from domainkit.apps.hooks import HookPoint

from .stores import DevicesUnitOfWork

if TYPE_CHECKING:
    from domainkit.ddd import UnitOfWork

__all__ = ["Push", "PushHook", "notify_user", "on_push"]


@dataclass(frozen=True, slots=True)
class Push:
    """A push to a user, queued to each of their apps that gave a token."""

    user_id: UUID
    title: str
    body: str
    data: Mapping[str, str]
    tokens: int
    """How many apps it was queued to; 0 when none of the user's gave a token."""
    uow: "UnitOfWork | None"
    """What it goes out with when it commits; None when it was sent at once."""


type PushHook = Callable[[Push], Awaitable[None]]
"""What is told of a push as it is queued."""

on_push: Final[HookPoint[PushHook]] = HookPoint("push", arguments=1, awaited=True)
"""Register what hears a push to a user as it is queued (since 3.1).

Each is awaited with the ``Push`` before ``notify_user`` returns, and
before a CIBA request that pushes commits: in the push's unit of work,
which a hook writes with (an inbox's row) or writes nothing with, as its
domain's own unit of work does. It is told of a push to a user with no
token too (``tokens`` 0). What it raises fails the push's work, and its
unit of work rolls back: a hook that must never stop a push catches its
own errors.
"""


async def _pushed(push: Push) -> None:
    """Tell each ``on_push`` hook of ``push``."""
    for hook in on_push:
        await hook.call(push)


async def notify_user(
    user_id: UUID,
    title: str,
    body: str,
    *,
    data: Mapping[str, str] | None = None,
    uow: "UnitOfWork | None" = None,
) -> int:
    """Queue a notification to each of the user's tokens; how many.

    With ``uow``, they go out when it commits (see ``send_push``), and
    since 2.11 the tokens are read in its transaction where it is open on
    the devices' database (``within``): no connection is taken of the
    pool. Under SQLite's write lock (``uow.lock``, ``get_for_update``), a
    second one waited for those the requests waiting for the lock held,
    and the worker hung (user report M1). Since 3.1 the ``on_push`` hooks
    are told of it, a user with no token included.

    Raises:
        pydantic.ValidationError: A field is refused, or too long.
    """
    from domainkit.contrib.notifications import PushMessage
    from domainkit.db import SqlAlchemyUnitOfWork

    within = uow if isinstance(uow, SqlAlchemyUnitOfWork) else None
    async with DevicesUnitOfWork(within=within) as tokens:
        held = await tokens.push_tokens.of_user(user_id)
    for each in held:
        await PushMessage(
            token=each.token,
            title=title,
            body=body,
            data=dict(data or {}),
            platform=each.platform,
        ).send(uow)
    await _pushed(Push(user_id, title, body, dict(data or {}), len(held), uow))
    return len(held)
