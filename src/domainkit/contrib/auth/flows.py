"""Signup and password reset in steps a client resumes (ADR 0204).

With ``AUTH["STEP_FLOWS"]["ENABLED"]``, ``POST /signup`` and ``POST
/password-reset`` answer, beside their ``detail``, a ``flow_token`` and the
``next_step``; each step after takes the token in the ``X-Flow-Token``
header, and answers the step after it::

    POST /signup             -> flow_token, next_step "verify_mobile"
    POST /signup/verify      -> next_step "set_password"   (the code)
    POST /signup/password    -> next_step "login"          (the account is made)

    POST /password-reset           -> flow_token, next_step "verify_email"
    POST /password-reset/verify    -> next_step "set_password"
    POST /password-reset/password  -> next_step "login"    (sessions end)

``GET /signup/flow`` (``/password-reset/flow``) tells a client that comes
back which step it is at, and ``POST /signup/resend``
(``/password-reset/resend``) sends its code again. A token that names no
flow, or an expired one, gets ``410 flow_expired``: start again.

Nothing a flow answers before its code comes back depends on whether an
account uses the address or the number: what that is told is told only to
whoever reads there, as the one-step routes do. The account is made at the
password step, never before (ADR 0126, 0133): a flow left at a step leaves
a pending signup, which the hourly purge deletes, and no user.

The token is 256 random bits; the table keeps only its SHA-256, the HMAC of
where the code goes, and, for a reset, the identifier given, which lives as
long as a code. The flow's last step deletes it: a token works once.
"""

import math
from datetime import datetime, timedelta
from typing import Annotated, Final, Literal
from uuid import UUID

from fastapi import Header, status
from pydantic import BaseModel

from domainkit.http.errors import APIError

from .repositories import StepFlow
from .settings import StepFlowSettings, auth_settings
from .tokens import new_token, token_digest, utc_now, well_formed
from .uow import AuthUnitOfWork

__all__ = [
    "FLOW_HEADER",
    "FLOW_TOKEN_PREFIX",
    "FlowExpired",
    "FlowOut",
    "WrongStep",
]

FLOW_TOKEN_PREFIX: Final = "dkf_"  # noqa: S105 - a prefix, not a secret.
"""What flow tokens start with: a scanner tells them from other secrets."""
FLOW_HEADER: Final = "X-Flow-Token"
"""The header each step after the first takes the token in.

Not ``Authorization``: a signed-in client's bearer token goes there, and a
flow token is no login."""
SIGNUP_FLOW: Final = "signup"
RESET_FLOW: Final = "password_reset"
VERIFY_EMAIL: Final = "verify_email"
VERIFY_MOBILE: Final = "verify_mobile"
SET_PASSWORD: Final = "set_password"  # noqa: S105 - a step, not a secret.
LOGIN: Final = "login"
VERIFYING: Final = frozenset({VERIFY_EMAIL, VERIFY_MOBILE})

Step = Literal["verify_email", "verify_mobile", "set_password", "login"]

FlowToken = Annotated[
    str,
    Header(
        alias=FLOW_HEADER,
        min_length=1,
        max_length=64,
        description="The flow_token the flow's first step answered.",
    ),
]


class FlowOut(BaseModel):
    """Where a flow is, and what its client does next."""

    detail: str | None = None
    next_step: Step
    """``verify_email`` or ``verify_mobile`` (send the code), then
    ``set_password``, then ``login``: the flow is over."""
    expires_in: int | None = None
    """Seconds the flow can still be resumed."""
    resend_in: int | None = None
    """At a verify step, seconds before a code can be sent again."""


class StartedOut(BaseModel):
    """What happens next; and, with step flows, the flow (``FlowOut``).

    The answer that holds the token is never cached nor replayed
    (``no_store``): a later step's answer holds none.
    """

    detail: str
    flow_token: str | None = None
    """Only with step flows: keep it until the flow ends."""
    next_step: Step | None = None
    expires_in: int | None = None
    resend_in: int | None = None


class FlowExpired(APIError):
    """The token names no flow that can be resumed (410): start again."""

    def __init__(self) -> None:
        """Use status 410 and the code ``flow_expired``."""
        super().__init__(
            status.HTTP_410_GONE,
            "This flow has ended or expired; start again.",
            code="flow_expired",
        )


class WrongStep(APIError):
    """The flow is at another step (409); ``GET`` its flow to see which."""

    def __init__(self) -> None:
        """Use status 409 and the code ``wrong_step``."""
        super().__init__(
            status.HTTP_409_CONFLICT,
            "The flow is not at this step.",
            code="wrong_step",
        )


def step_flows() -> StepFlowSettings:
    """``AUTH["STEP_FLOWS"]``, if on.

    Raises:
        APIError: 404, while ``AUTH["STEP_FLOWS"]["ENABLED"]`` is off.
    """
    config = auth_settings().STEP_FLOWS
    if not config.ENABLED:
        raise APIError(status.HTTP_404_NOT_FOUND, "Not Found", code="not_found")
    return config


def new_flow(
    kind: str,
    next_step: str,
    target: str,
    *,
    expires_at: datetime,
    now: datetime,
    signup_id: UUID | None = None,
    identifier: str | None = None,
) -> tuple[str, StepFlow]:
    """A new token, and the flow to store under its digest."""
    token = new_token(FLOW_TOKEN_PREFIX)
    flow = StepFlow(
        id=token_digest(token),
        kind=kind,
        next_step=next_step,
        target=target,
        signup_id=signup_id,
        user_id=None,
        identifier=identifier,
        sent_at=now,
        created_at=now,
        expires_at=expires_at,
    )
    return token, flow


async def find_flow(token: str, kind: str) -> StepFlow:
    """The live flow of ``kind`` ``token`` names.

    Raises:
        FlowExpired: None does: a token of another form, another kind's,
            ended, or expired.
    """
    if not well_formed(token, FLOW_TOKEN_PREFIX):
        raise FlowExpired
    async with AuthUnitOfWork() as uow:
        flow = await uow.step_flows.get(token_digest(token))
    if flow is None or flow.kind != kind:
        raise FlowExpired
    return flow


def at_step(flow: StepFlow, *steps: str) -> None:
    """Refuse a request for a step ``flow`` is not at.

    Raises:
        WrongStep: It is at another.
    """
    if flow.next_step not in steps:
        raise WrongStep


def resend_in(flow: StepFlow, now: datetime | None = None) -> int:
    """Seconds before ``flow`` may send its code again (0: now)."""
    ready = flow.sent_at + auth_settings().STEP_FLOWS.RESEND_AFTER
    return max(0, _seconds(ready - (now or utc_now())))


def described(flow: StepFlow) -> dict[str, object]:
    """What ``FlowOut`` says of ``flow``: its step, and its times."""
    now = utc_now()
    return {
        "next_step": flow.next_step,
        "expires_in": _seconds(flow.expires_at - now),
        "resend_in": resend_in(flow, now) if flow.next_step in VERIFYING else None,
    }


def too_soon(wait: int) -> APIError:
    """The 429 of a resend before ``RESEND_AFTER``: ``rate_limited``."""
    return APIError(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "A code was sent a moment ago; wait before asking for another.",
        code="rate_limited",
        headers={"Retry-After": str(max(1, wait))},
    )


def _seconds(span: timedelta) -> int:
    """Whole seconds in ``span``, rounded up; never below 0."""
    return max(0, math.ceil(span.total_seconds()))
