"""Approve sign-ins from the user's mobile app: OIDC CIBA, push and QR.

Install it after auth, messaging, notifications, and devices, and mount
its routes (ADR 0128)::

    INSTALLED_DOMAINS = [
        ...,
        "domainkit.contrib.auth",
        "domainkit.contrib.messaging",
        "domainkit.contrib.notifications",
        "domainkit.contrib.devices",
        "domainkit.contrib.ciba",
    ]
    CIBA = {"APPROVE_LOGINS": True}

A sign-in request reaches a phone the user bound (``devices``) by push,
when the initiator names the user, or by a QR code its page shows. The
phone sees who asks, from where, and approves or denies with a request its
key signs; the initiator polls until then. The project's own web pages
start requests at ``/app-sign-in`` and get a login or a browser session;
OIDC clients use the CIBA endpoints and get a scoped token and an ID
token. With ``APPROVE_LOGINS``, every login of a user with a bound device
needs it: the mobile app is the user's identity. With ``"always"``, users
with none enroll one first (``DEVICES.ENROLLMENT``). See
``docs/auth/ciba.md``.
"""

import sys
import warnings
from typing import TYPE_CHECKING

from domainkit.deprecation import DomainkitDeprecationWarning
from domainkit.http.errors import APIError

from .events import ReportLifted, SignInApproved, SignInDenied, SignInReported
from .exceptions import (
    SCA_ERRORS,
    AccessDenied,
    AuthorizationPending,
    DifferentNetwork,
    DigestRequired,
    PhoneApprovalRequired,
    PhoneEnrollmentRequired,
    PhoneRequired,
    PhoneUnavailable,
    PollRefused,
    QrCodeExpired,
    SignInExpired,
    SignInNotFound,
    SignInUnknown,
    SlowDown,
    WrongMatchCode,
    sca_error_warning,
)
from .services import (
    Hold,
    PhoneStatus,
    Requester,
    Started,
    approve,
    ask_signed_in,
    cancel,
    claim,
    deny,
    lift_report,
    phone_status,
    poll,
    start_push,
    start_qr,
    wait,
)
from .settings import CibaSettings
from .stores import CibaClient, CibaUnitOfWork, SignInRequest

if TYPE_CHECKING:
    from ._sca_errors import TransactionClosed as TransactionClosed
    from ._sca_errors import (
        TransactionNeedsOtherFactors as TransactionNeedsOtherFactors,
    )

__all__ = [
    "AccessDenied",
    "AuthorizationPending",
    "CibaClient",
    "CibaSettings",
    "CibaUnitOfWork",
    "DifferentNetwork",
    "DigestRequired",
    "Hold",
    "PhoneApprovalRequired",
    "PhoneEnrollmentRequired",
    "PhoneRequired",
    "PhoneStatus",
    "PhoneUnavailable",
    "PollRefused",
    "QrCodeExpired",
    "ReportLifted",
    "Requester",
    "SignInApproved",
    "SignInDenied",
    "SignInExpired",
    "SignInNotFound",
    "SignInReported",
    "SignInRequest",
    "SignInUnknown",
    "SlowDown",
    "Started",
    "TransactionClosed",
    "TransactionNeedsOtherFactors",
    "WrongMatchCode",
    "approve",
    "ask_signed_in",
    "cancel",
    "claim",
    "deny",
    "lift_report",
    "phone_status",
    "poll",
    "start_push",
    "start_qr",
    "wait",
]


def __getattr__(name: str) -> type[APIError]:
    """A refusal of ``SCA_ERRORS``, the same class; warned of (2.17).

    ``from domainkit.contrib.ciba import ...`` reads a package's name twice:
    the import system's look first (``hasattr``), unwarned, then the code's.
    """
    if name not in SCA_ERRORS:
        msg = f"module {__name__!r} has no attribute {name!r}"
        raise AttributeError(msg)
    from . import _sca_errors

    error: type[APIError] = getattr(_sca_errors, name)
    if sys._getframe(1).f_globals.get("__name__") == "importlib._bootstrap":
        return error
    warnings.warn(
        sca_error_warning(f"{__name__}.{name}"),
        DomainkitDeprecationWarning,
        stacklevel=2,
    )
    return error
