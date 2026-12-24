"""Settings of ``domainkit.contrib.ciba``: ``CIBA = {...}``."""

from datetime import timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from domainkit.utils.rates import parse_rate

__all__ = ["CibaSettings", "PushText"]

type PushKind = Literal["sign_in", "step_up", "transaction", "authorization"]
"""The kinds of request a push asks about; a phone's own request to be bound
(``device``) is scanned, never pushed."""


class PushText(BaseModel):
    """The notification of one kind of request: ``CIBA["PUSH_TEXTS"][kind]``.

    A field left None takes ``PUSH_TITLE`` or ``PUSH_BODY``, else the
    kind's own text.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    TITLE: str | None = Field(default=None, min_length=1, max_length=100)
    """The notification's title."""
    BODY: str | None = Field(default=None, min_length=1, max_length=200)
    """Its text, under the title."""


class CibaSettings(BaseModel):
    """How sign-in requests reach the phone, last, and are limited; all optional."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    APPROVE_LOGINS: Literal["always"] | bool = False
    """Make the mobile app the user's identity: a login of a user with a
    bound device works only from that device, or once approved from it.
    ``"always"`` refuses users with no bound device too: they enroll one
    first (``DEVICES.ENROLLMENT``)."""
    REQUEST_TTL: timedelta = Field(
        default=timedelta(minutes=2), gt=timedelta(0), le=timedelta(minutes=10)
    )
    """How long a push request, or a scanned QR code's, waits for the phone."""
    QR_TTL: timedelta = Field(
        default=timedelta(seconds=60), gt=timedelta(0), le=timedelta(minutes=5)
    )
    """How long a QR code can be scanned; then ``REQUEST_TTL`` to answer it."""
    INTERVAL: int = Field(default=5, ge=1, le=60)
    """Seconds an initiator waits between polls; sooner gets ``slow_down``."""
    WAIT_SECONDS: int = Field(default=20, ge=1, le=55)
    """Seconds a page's ``…/wait`` holds at most, until the phone answers.

    Within the request's deadline (``REQUEST_TIMEOUT``), less a second.
    """
    MAX_PENDING: int = Field(default=3, ge=1, le=20)
    """Live push requests a user may have; past it, no push is sent."""
    REPORT_COOLDOWN: timedelta = Field(
        default=timedelta(minutes=15), ge=timedelta(0), le=timedelta(days=1)
    )
    """How long no push reaches a user who reported a request."""
    NUMBER_MATCHING: bool = True
    """Web push sign-ins show a two-digit code the phone must type; a page's
    ``on_start`` hook may ask otherwise (``SignInPolicy``)."""
    QR_NUMBER_MATCHING: bool = False
    """Web QR sign-ins show one too, which the phone types once it scanned
    the code; a page's ``on_start`` hook may ask otherwise."""
    REQUIRE_BINDING_MESSAGE: bool = True
    """CIBA clients must send a ``binding_message``, shown on both devices."""
    QR_SAME_NETWORK: Literal["warn", "require"] = "warn"
    """When the phone claiming a QR code is on another address than the page
    showing it: tell the app (``"warn"``), or refuse the claim. The
    project's own pages only: a CIBA client's server is not the page. A
    page's ``on_start`` hook may ask otherwise (``SignInPolicy``)."""
    QR_FORMAT: str = Field(default="{code}", max_length=300)
    """What a QR code holds; ``{code}`` is replaced by the secret
    (``"https://id.example.com/qr#{code}"`` for a universal link)."""
    START_RATE: str | None = "10/minute"
    """Sign-ins the public routes start per client address; and, per user,
    the acts and transactions a user's signed-in sessions ask their phone
    to confirm, whatever address they come from."""
    CLIENT_RATE: str | None = "60/minute"
    """Requests each CIBA client starts."""
    ACCESS_TOKEN_TTL: timedelta = Field(
        default=timedelta(minutes=10), gt=timedelta(0), le=timedelta(hours=1)
    )
    """How long a CIBA client's access token works."""
    ID_TOKEN_TTL: timedelta = Field(
        default=timedelta(minutes=5), gt=timedelta(0), le=timedelta(hours=1)
    )
    """How long a CIBA client's ID token works."""
    ASSERTION_MAX_AGE: timedelta = Field(
        default=timedelta(minutes=5), gt=timedelta(0), le=timedelta(hours=1)
    )
    """The furthest a client's ``private_key_jwt`` assertion may expire."""
    PUSH_TITLE: str | None = Field(default=None, min_length=1, max_length=100)
    PUSH_BODY: str | None = Field(default=None, min_length=1, max_length=200)
    """The notification's text for every kind of request ``PUSH_TEXTS``
    gives none; None: each kind's own ("Approve sign-in?", "Approve an
    action?", ...). No personal data: it goes through the push service;
    the app fetches the request's details itself. Translated into the
    user's language, or the request's: domainkit's catalogs have the
    defaults in Arabic, and a project's catalogs may translate its own."""
    PUSH_TEXTS: dict[PushKind, PushText] = Field(default_factory=dict)
    """The notification's text per kind of request (``sign_in``,
    ``step_up``, ``authorization``), before ``PUSH_TITLE`` and
    ``PUSH_BODY``. ``transaction``, auth.sca's until 3.0, is still read,
    so that settings that name it load; nothing asks it now."""

    @field_validator("QR_FORMAT")
    @classmethod
    def _format_holds_the_code(cls, value: str) -> str:
        """A QR code with no ``{code}`` would claim nothing."""
        if value.count("{code}") != 1 or value.replace("{code}", "").count("{") > 0:
            raise ValueError("QR_FORMAT holds {code} once, and no other {...}")
        return value

    @field_validator("START_RATE", "CLIENT_RATE")
    @classmethod
    def _check_rate(cls, value: str | None) -> str | None:
        """Refuse rates ``parse_rate`` cannot read."""
        if value is not None:
            parse_rate(value)
        return value
