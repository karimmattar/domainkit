"""What a sign-in request may be refused, and what a poll may answer.

A poll's answers follow CIBA's token errors (``authorization_pending``,
``slow_down``, ``expired_token``, ``access_denied``, ``invalid_grant``):
the first-party routes answer them as any API error, by their ``code``
(``sign_in_unknown`` for ``invalid_grant``, a code another app uses), and
the OIDC token endpoint in OAuth's format, by their ``oauth_error``.
"""

import math
from datetime import datetime
from typing import ClassVar, Final, Literal

from fastapi import status

from domainkit.exceptions import DomainkitError
from domainkit.http.errors import APIError

__all__ = [
    "AccessDenied",
    "AuthorizationPending",
    "DifferentNetwork",
    "DigestRequired",
    "OAuthError",
    "PhoneApprovalRequired",
    "PhoneEnrollmentRequired",
    "PhoneRequired",
    "PhoneUnavailable",
    "PollRefused",
    "QrCodeExpired",
    "SignInExpired",
    "SignInNotFound",
    "SignInUnknown",
    "SlowDown",
    "TransactionClosed",
    "TransactionNeedsOtherFactors",
    "WrongMatchCode",
    "invalid_client",
]


class PhoneApprovalRequired(APIError):
    """This login must be approved from the user's mobile app (403).

    ``CIBA.APPROVE_LOGINS``: start the sign-in at ``/app-sign-in/push`` or
    ``/app-sign-in/qr``, or log in from a bound device.
    """

    def __init__(self) -> None:
        """Use status 403 and the code ``phone_approval_required``."""
        super().__init__(
            status.HTTP_403_FORBIDDEN,
            "Approve this sign-in from your mobile app.",
            code="phone_approval_required",
        )


class PhoneRequired(APIError):
    """Only the user's mobile app manages their logins (403).

    ``CIBA.APPROVE_LOGINS``: list and end logins from a bound device, which
    signs the request (ADR 0130).
    """

    def __init__(self) -> None:
        """Use status 403 and the code ``phone_required``."""
        super().__init__(
            status.HTTP_403_FORBIDDEN,
            "Manage your logins from your mobile app.",
            code="phone_required",
        )


UNAVAILABLE_REASONS: Final = ("unbound", "pending", "unanswered", "reported")
"""Why a phone cannot be asked, in the order they are looked at."""
type UnavailableReason = Literal["unbound", "pending", "unanswered", "reported"]


class PhoneUnavailable(APIError):
    """No phone of the signed-in user can be asked now (409).

    The body's ``reason`` says which of four holds (since 2.16, user report
    A29): ``unbound`` (no device is bound, or the account is inactive: bind
    one), ``pending`` (``MAX_PENDING`` requests wait: answer them),
    ``unanswered`` (the user's sessions asked twice as many within
    ``REQUEST_TTL`` that were not answered, withdrawn ones too), or
    ``reported`` (the user reported one within ``REPORT_COOLDOWN``). For the
    three that pass, ``retry_at`` and ``Retry-After`` say when it clears.
    Only the signed-in user is ever told: it is about their own phone.
    """

    def __init__(
        self,
        reason: UnavailableReason | None = None,
        retry_at: datetime | None = None,
        now: datetime | None = None,
    ) -> None:
        """Use status 409 and the code ``phone_unavailable``; say why, until when."""
        extensions: dict[str, object] = {}
        headers: dict[str, str] = {}
        if reason is not None:
            extensions["reason"] = reason
        if retry_at is not None:
            extensions["retry_at"] = retry_at.isoformat()
            if now is not None:
                seconds = math.ceil((retry_at - now).total_seconds())
                headers["Retry-After"] = str(max(seconds, 1))
        super().__init__(
            status.HTTP_409_CONFLICT,
            "Your mobile app cannot be asked now: bind it, or answer what waits.",
            code="phone_unavailable",
            headers=headers or None,
            extensions=extensions or None,
        )
        self.reason = reason
        self.retry_at = retry_at


class TransactionClosed(APIError):
    """The transaction was confirmed or used already, or expired (409)."""

    def __init__(self) -> None:
        """Use status 409 and the code ``transaction_closed``."""
        super().__init__(
            status.HTTP_409_CONFLICT,
            "This transaction was confirmed already, or expired; start it again.",
            code="transaction_closed",
        )


class TransactionNeedsOtherFactors(APIError):
    """``AUTH.SCA.METHODS`` asks for more than the phone's key proves (409).

    A bound device proves ``hwk``, which stands for an authenticator's code
    (``otp``) and nothing else: confirm with ``/sca/{id}/confirm`` instead.
    """

    def __init__(self) -> None:
        """Use status 409 and the code ``transaction_needs_other_factors``."""
        super().__init__(
            status.HTTP_409_CONFLICT,
            "This transaction needs your password too: confirm it on this page.",
            code="transaction_needs_other_factors",
        )


class PhoneEnrollmentRequired(APIError):
    """The user has no bound device, and every login comes from one (403).

    ``CIBA.APPROVE_LOGINS = "always"``: enroll the phone first, at
    ``/devices/enroll``; that is the user's first login.
    """

    def __init__(self) -> None:
        """Use status 403 and the code ``phone_enrollment_required``."""
        super().__init__(
            status.HTTP_403_FORBIDDEN,
            "Enroll your mobile app first: you log in from it.",
            code="phone_enrollment_required",
        )


class SignInNotFound(APIError):
    """The user has no sign-in request with that id that waits for an answer (404)."""

    def __init__(self) -> None:
        """Use status 404 and the code ``sign_in_not_found``."""
        super().__init__(
            status.HTTP_404_NOT_FOUND,
            "No sign-in request of yours waits with that id.",
            code="sign_in_not_found",
        )


class QrCodeExpired(APIError):
    """The QR code is unknown, was claimed, or expired (422)."""

    def __init__(self) -> None:
        """Use status 422 and the code ``qr_code_expired``."""
        super().__init__(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "That code expired or was used; scan the new one on the page.",
            code="qr_code_expired",
        )


class DifferentNetwork(APIError):
    """The phone is not on the address of the page (403, ``QR_SAME_NETWORK``)."""

    def __init__(self) -> None:
        """Use status 403 and the code ``different_network``."""
        super().__init__(
            status.HTTP_403_FORBIDDEN,
            "Scan the code from a phone on the same network as the page.",
            code="different_network",
        )


class WrongMatchCode(APIError):
    """The number typed is not the page's: the sign-in is denied (422)."""

    def __init__(self) -> None:
        """Use status 422 and the code ``wrong_match_code``."""
        super().__init__(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "That is not the number on the sign-in page; the sign-in is denied.",
            code="wrong_match_code",
        )


class DigestRequired(APIError):
    """Approving an act needs the digest the phone was shown (422).

    A request of kind ``authorization`` is approved with ``{"digest"}``,
    the act's digest as the phone listed it, which the device signs.
    """

    def __init__(self) -> None:
        """Use status 422 and the code ``digest_required``."""
        super().__init__(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Send the digest of the act you were shown to approve it.",
            code="digest_required",
        )


class PollRefused(APIError):
    """A poll that gives no tokens (400); ``code`` says why.

    ``oauth_error`` is CIBA's name for it, which the token endpoint answers.
    """

    oauth_error: ClassVar[str]


class AuthorizationPending(PollRefused):
    """The phone has not answered yet: poll again after the interval."""

    oauth_error = "authorization_pending"

    def __init__(self) -> None:
        """Use status 400 and the code ``authorization_pending``."""
        super().__init__(
            status.HTTP_400_BAD_REQUEST,
            "The sign-in waits for the phone; ask again later.",
            code="authorization_pending",
        )


class SlowDown(PollRefused):
    """A poll came before the interval: wait 5 seconds more from now on."""

    oauth_error = "slow_down"

    def __init__(self) -> None:
        """Use status 400 and the code ``slow_down``."""
        super().__init__(
            status.HTTP_400_BAD_REQUEST,
            "Asked too often; wait longer between polls.",
            code="slow_down",
        )


class SignInExpired(PollRefused):
    """The request's time is up before the phone approved it."""

    oauth_error = "expired_token"

    def __init__(self) -> None:
        """Use status 400 and the code ``expired_token``."""
        super().__init__(
            status.HTTP_400_BAD_REQUEST,
            "The sign-in expired; start a new one.",
            code="expired_token",
        )


class AccessDenied(PollRefused):
    """The phone denied the sign-in."""

    oauth_error = "access_denied"

    def __init__(self) -> None:
        """Use status 400 and the code ``access_denied``."""
        super().__init__(
            status.HTTP_400_BAD_REQUEST,
            "The sign-in was denied.",
            code="access_denied",
        )


class SignInUnknown(PollRefused):
    """No request has that handle, or it was redeemed, or is another client's."""

    oauth_error = "invalid_grant"

    def __init__(self) -> None:
        """Use status 400 and the code ``sign_in_unknown`` (``invalid_grant``)."""
        super().__init__(
            status.HTTP_400_BAD_REQUEST,
            "No sign-in waits with that handle.",
            code="sign_in_unknown",
        )


class OAuthError(DomainkitError):
    """An OAuth error the OpenID Provider routes answer in OAuth's format.

    ``{"error": error, "error_description": description}``, with ``status``
    (400, or 401 for ``invalid_client``) and ``Cache-Control: no-store``.
    """

    def __init__(
        self,
        error: str,
        description: str,
        *,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        headers: dict[str, str] | None = None,
    ) -> None:
        """Keep what the answer carries."""
        super().__init__(description)
        self.error = error
        self.description = description
        self.status_code = status_code
        self.headers = headers or {}


def invalid_client(description: str, *, basic: bool = False) -> OAuthError:
    """``401 invalid_client``; a challenge where Basic authentication was tried."""
    return OAuthError(
        "invalid_client",
        description,
        status_code=status.HTTP_401_UNAUTHORIZED,
        headers={"WWW-Authenticate": 'Basic realm="ciba"'} if basic else None,
    )
