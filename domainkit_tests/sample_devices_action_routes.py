"""Acts confirmed by a bound device or a passkey, for the tests (user report A6).

The routes of ``sample_action_routes`` (auth's, the confirmations by code,
and renaming oneself with an authorization of that very name), and the
routes of passkeys and bound devices. And two of an app's own (user report
U23): a step that proves the phone in hand with the authenticator's code
alone, and one that keeps what the user's device signed for it.
"""

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from domainkit.contrib.auth import AuthenticatedUser
from domainkit.contrib.auth.mfa import second_factor_holds
from domainkit.contrib.devices.api import router as devices_router
from domainkit.contrib.devices.binding import DeviceSigned, device_proof
from domainkit.http.access import Require
from domainkit_tests import sample_action_routes as acts

__all__ = ["router"]

router = APIRouter()
router.include_router(acts.router)
router.include_router(devices_router, prefix="/auth")


class CodeIn(BaseModel):
    """A code the user typed."""

    code: str


@router.post("/me/phone-in-hand")
async def phone_in_hand(
    body: CodeIn, request: Request, user: AuthenticatedUser
) -> dict[str, bool]:
    """Whether the code is the authenticator's: no recovery code proves the phone."""
    return {
        "holds": await second_factor_holds(request, user, body.code, recovery=False)
    }


@router.post("/me/second-factor")
async def second_factor(
    body: CodeIn, request: Request, user: AuthenticatedUser
) -> dict[str, bool]:
    """Whether the code proves the second factor, a recovery code too."""
    return {"holds": await second_factor_holds(request, user, body.code)}


@router.post("/me/signed", dependencies=[Depends(Require(DeviceSigned()))])
async def signed_by_device(request: Request, user: AuthenticatedUser) -> dict[str, Any]:
    """What the user's device signed for this request, as evidence."""
    proof = await device_proof(request, user)
    assert proof is not None  # DeviceSigned let it through.
    return proof.as_evidence()
