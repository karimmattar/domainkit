"""Why a user's phone cannot be asked, and lifting a report, over REST, for staff.

Mount it next to the auth admin API (since 3.2, user report A29)::

    from domainkit.contrib.ciba.admin import router as ciba_admin_router

    router.include_router(ciba_admin_router, prefix="/admin/ciba")

- ``GET /users/{user_id}/phone``: what ``phone_status`` gives, for staff
  with ``view`` on the user model: whether a phone is bound, why a push
  cannot reach it now (``hold``: its ``reason`` and ``until``), the
  counts behind it, and the user's last requests (no address, agent, or
  code of theirs).
- ``POST /users/{user_id}/phone/lift-report`` ``{"reason"}``: what
  ``lift_report`` does, as a change of the admin API, for staff who may
  change the user (``change`` on the user model, and every permission the
  user holds; superusers for superusers). With ``AUTH.ADMIN_ACTION`` on,
  it is an act as ``POST /admin/auth/users/{id}/logout`` is: ask for an
  authorization of it at ``POST .../lift-report/authorization`` with the
  same body, confirm it, then send it with ``Action-Authorization``. The
  domains' ``on_admin_change`` checks see it as ``lift_report``, with its
  ``reason``; approvals holds none of it. The authorization is spent and
  the reports are lifted in one transaction, and the lift is audited
  (``ciba.report_lifted``), as the staff member's, with the reason.
  Answers ``lifted``, how many reports were lifted (0: none held the
  pushes back, and nothing is recorded).

A staff member whose own phone a report holds back cannot confirm an act
on it: another staff member lifts it, or an operator runs ``manage.py
ciba liftreport``.
"""

from datetime import datetime
from typing import Annotated, Final, Self
from uuid import UUID

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from domainkit.contrib.auth.actions import ActionAuthorizationOut
from domainkit.contrib.auth.admin import (
    admin_twin,
    admin_user,
    admin_user_change,
    ask_admin_user_change,
    changing_users,
    staff_on_users,
)
from domainkit.contrib.auth.gates import AdminChange
from domainkit.contrib.auth.models import AnyUser
from domainkit.http import error_responses

from .exceptions import UnavailableReason
from .services import PhoneStatus, lift_reports_in, phone_status
from .stores import CibaUnitOfWork, SignInRequest

__all__ = [
    "router",
]

router = APIRouter(tags=["ciba admin"])
"""The routes: why a user's phone is not asked, and lifting a report, for staff."""

COMMON: Final = (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
ONE: Final = (*COMMON, status.HTTP_404_NOT_FOUND)
CHANGE: Final = (*ONE, status.HTTP_409_CONFLICT, status.HTTP_422_UNPROCESSABLE_CONTENT)
ASK: Final = (status.HTTP_400_BAD_REQUEST, *CHANGE)

REASON_MAX_LENGTH: Final = 500
"""The longest reason a lift is given, as an impersonation's."""


class HoldOut(BaseModel):
    """Why no push reaches the user's phone now, and when that passes."""

    reason: UnavailableReason
    until: datetime | None
    """When it passes by itself; None for ``unbound``, which never does."""


class PhoneRequestOut(BaseModel):
    """One of the user's last requests, as support reads it."""

    id: UUID
    kind: str
    channel: str
    state: str
    reported: bool
    created_at: datetime
    expires_at: datetime

    @classmethod
    def of(cls, request: SignInRequest) -> Self:
        """``request`` without its digests, codes, addresses, or agent."""
        return cls(
            id=request.id,
            kind=request.kind,
            channel=request.channel,
            state=request.state,
            reported=request.reported,
            created_at=request.created_at,
            expires_at=request.expires_at,
        )


class PhoneStatusOut(BaseModel):
    """What staff see of a user's phone (``phone_status``)."""

    user_id: UUID
    bound_devices: int
    hold: HoldOut | None
    """The first reason a request would be refused with; None: it can be asked."""
    live_pushes: int
    max_pending: int
    unanswered: int
    unanswered_limit: int
    reported_at: datetime | None
    recent: list[PhoneRequestOut]
    """The last requests, newest first."""

    @classmethod
    def of(cls, found: PhoneStatus) -> Self:
        """``found`` as the API answers it."""
        hold = None
        if found.hold is not None:
            hold = HoldOut(reason=found.hold.reason, until=found.hold.until)
        return cls(
            user_id=found.user_id,
            bound_devices=found.bound_devices,
            hold=hold,
            live_pushes=found.live_pushes,
            max_pending=found.max_pending,
            unanswered=found.unanswered,
            unanswered_limit=found.unanswered_limit,
            reported_at=found.reported_at,
            recent=[PhoneRequestOut.of(each) for each in found.recent],
        )


class LiftReportIn(BaseModel):
    """Why the report is lifted: recorded in the audit trail."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=REASON_MAX_LENGTH, pattern=r"\S")


class LiftReportOut(BaseModel):
    """How many reports were lifted: 0, none held the pushes back."""

    lifted: int


@router.get(
    "/users/{user_id}/phone",
    name="ciba_admin_phone_status",
    responses=error_responses(*ONE),
    dependencies=[staff_on_users("view")],
)
async def phone(
    user_id: UUID,
    response: Response,
    actor: Annotated[AnyUser, staff_on_users("view")],
) -> PhoneStatusOut:
    """Why the user's phone can or cannot be asked now, and their last requests."""
    response.headers["Cache-Control"] = "no-store"
    async with CibaUnitOfWork() as uow:
        await admin_user(uow, user_id)  # 404 user_not_found, as the admin API's.
    return PhoneStatusOut.of(await phone_status(user_id))


@router.post(
    "/users/{user_id}/phone/lift-report",
    name="ciba_admin_lift_report",
    responses=error_responses(*CHANGE),
    dependencies=[changing_users("change")],
)
async def lift_report(
    user_id: UUID,
    body: LiftReportIn,
    actor: Annotated[AnyUser, changing_users("change")],
) -> LiftReportOut:
    """Lift the user's reports within ``REPORT_COOLDOWN``: pushes reach them again.

    The requests reported stay denied; the lift is audited, with the reason.
    """
    async with CibaUnitOfWork() as uow:
        user = await admin_user(uow, user_id)
        await admin_user_change(actor, user, _lifting(body), uow)
        lifted = await lift_reports_in(uow, user, reason=body.reason)
        await uow.commit()
    return LiftReportOut(lifted=lifted)


@router.post(
    "/users/{user_id}/phone/lift-report/authorization",
    name="ciba_admin_ask_to_lift_report",
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(*ASK),
    dependencies=[staff_on_users("change")],
)
@admin_twin
async def ask_to_lift_report(
    user_id: UUID,
    body: LiftReportIn,
    request: Request,
    response: Response,
    actor: Annotated[AnyUser, staff_on_users("change")],
) -> ActionAuthorizationOut:
    """Ask for an authorization of lifting a user's reports, for ``reason``."""
    async with CibaUnitOfWork() as uow:
        user = await admin_user(uow, user_id)
    return await ask_admin_user_change(request, response, actor, user, _lifting(body))


def _lifting(body: LiftReportIn) -> AdminChange:
    """The change of lifting a user's reports, for ``body.reason``."""
    return AdminChange("lift_report", values={"reason": body.reason})
