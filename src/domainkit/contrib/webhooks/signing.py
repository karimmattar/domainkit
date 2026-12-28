"""Webhook signatures: Standard Webhooks' scheme, and the schemes of other senders.

Deliveries this app sends are signed in the Standard Webhooks scheme
(https://www.standardwebhooks.com). Each carries three headers:

- ``webhook-id``: the delivery's id, the same on every retry and replay, so
  receivers can drop duplicates;
- ``webhook-timestamp``: seconds since the epoch when this attempt was signed;
- ``webhook-signature``: ``v1,<base64 HMAC-SHA256>`` over
  ``<id>.<timestamp>.<body>``, keyed with the secret's bytes. Several
  signatures, separated by spaces, appear while a secret is being rotated.

Secrets look like ``whsec_<base64 of 32 random bytes>``.

A receiver checks a delivery with ``verify``. A sender that signs in a
scheme of its own (GitHub's ``X-Hub-Signature-256``, Stripe's
``Stripe-Signature``, a partner's ``sha256=<hex>``) is checked with a
``Scheme`` that says where its signature is, what it signs, and how.
"""

import base64
import binascii
import hashlib
import hmac
import re
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Final, Literal

from domainkit import clock
from domainkit.exceptions import DomainkitError

__all__ = [
    "GITHUB",
    "STANDARD_WEBHOOKS",
    "STRIPE",
    "InvalidSignature",
    "Scheme",
    "sign",
    "verify",
]

SECRET_PREFIX: Final = "whsec_"  # noqa: S105 - a prefix, not a secret.
SECRET_BYTES: Final = 32
ID_HEADER: Final = "webhook-id"
TIMESTAMP_HEADER: Final = "webhook-timestamp"
SIGNATURE_HEADER: Final = "webhook-signature"
VERSION: Final = "v1"
DEFAULT_TOLERANCE: Final = 300
"""Seconds a receiver accepts between the timestamp and its own clock."""
MAX_SIGNATURES: Final = 10
"""Most signatures a header may carry for ``verify`` to look at."""
MAX_TIMESTAMP_DIGITS: Final = 12
HEX_LENGTH: Final = 2 * hashlib.sha256().digest_size
BODY_DIGEST: Final = "sha256:"
"""Before the body's SHA-256 in hex: the id ``verify`` gives for a scheme with none."""
_PLACES: Final = re.compile(r"\{(\w*)\}")
_KNOWN: Final = frozenset({"id", "timestamp", "body"})


class InvalidSignature(ValueError, DomainkitError):
    """A delivery that is not signed with the secret, or is stale."""


@dataclass(frozen=True, slots=True)
class Scheme:
    """How a sender signs its deliveries: HMAC-SHA256, always.

    ``signed`` is what the sender signs: ``{body}`` once, and ``{id}``
    and ``{timestamp}`` where it signs them, such as
    ``"{timestamp}.{body}"``. The signature header holds signatures
    separated by ``separator``, each ``prefix`` and the digest in
    ``encoding``; others there (another version) are passed over. The
    timestamp is in ``timestamp_header``, or, with
    ``timestamp_prefix``, an item of the signature header (Stripe's
    ``t=``). The key is the secret's text (``key="text"``), or the
    bytes of the base64 after ``whsec_`` (``key="whsec"``).

    Raises:
        ValueError: ``signed`` names a place the scheme cannot fill, or
            not ``{body}`` exactly once; or a timestamp in two places.
    """

    signature_header: str
    signed: str
    id_header: str | None = None
    timestamp_header: str | None = None
    timestamp_prefix: str | None = None
    prefix: str = ""
    separator: str = " "
    encoding: Literal["base64", "hex"] = "base64"
    key: Literal["text", "whsec"] = "text"
    _parts: tuple[str, str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Check the scheme once, and lower its header names."""
        names = _PLACES.findall(self.signed)
        if names.count("body") != 1 or not set(names) <= _KNOWN:
            raise ValueError(
                "A scheme signs '{body}' once, and '{id}' or '{timestamp}'."
            )
        if ("id" in names) != bool(self.id_header):
            raise ValueError(
                "A scheme names an id_header if, and only if, it signs '{id}': "
                "an id no signature covers can be changed by anyone."
            )
        if self.timestamp_header and self.timestamp_prefix:
            raise ValueError(
                "A scheme's timestamp is in a header or an item, not both."
            )
        if "timestamp" in names and not self.has_timestamp:
            raise ValueError("A scheme that signs '{timestamp}' says where it is.")
        if not self.signature_header or not self.separator:
            raise ValueError("A scheme names its signature header and separator.")
        for name in ("signature_header", "id_header", "timestamp_header"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, value.lower())
        before, after = self.signed.split("{body}")
        object.__setattr__(self, "_parts", (before, after))

    @property
    def has_timestamp(self) -> bool:
        """Whether the deliveries carry a timestamp, which ``verify`` checks."""
        return bool(self.timestamp_header or self.timestamp_prefix)

    def message(self, message_id: str, timestamp: int | None, body: bytes) -> bytes:
        """The bytes the sender signs."""
        values = {"id": message_id, "timestamp": str(timestamp)}
        before, after = (
            _PLACES.sub(lambda place: values[place.group(1)], part)
            for part in self._parts
        )
        return before.encode() + body + after.encode()

    def key_of(self, secret: str) -> bytes:
        """The HMAC key of ``secret``.

        Raises:
            ValueError: The scheme reads ``whsec_`` and base64, and
                ``secret`` is not; or ``secret`` is empty. The message never
                quotes it.
        """
        if self.key == "whsec":
            return secret_key(secret)
        if not secret:
            raise ValueError("A webhook secret is not empty.")
        return secret.encode()

    def encode(self, digest: bytes) -> str:
        """``digest`` as an item of the signature header."""
        text = (
            digest.hex()
            if self.encoding == "hex"
            else base64.b64encode(digest).decode()
        )
        return self.prefix + text

    def decode(self, item: str) -> bytes | None:
        """The digest an item of the signature header holds; None if it holds none."""
        if not item.startswith(self.prefix):
            return None
        text = item.removeprefix(self.prefix)
        try:
            if self.encoding == "hex":
                return bytes.fromhex(text) if len(text) == HEX_LENGTH else None
            return base64.b64decode(text, validate=True)
        except (binascii.Error, ValueError):
            return None


STANDARD_WEBHOOKS: Final = Scheme(
    signature_header=SIGNATURE_HEADER,
    signed="{id}.{timestamp}.{body}",
    id_header=ID_HEADER,
    timestamp_header=TIMESTAMP_HEADER,
    prefix=f"{VERSION},",
    key="whsec",
)
"""Standard Webhooks' scheme: the one this app signs its deliveries in."""

GITHUB: Final = Scheme(
    signature_header="X-Hub-Signature-256",
    signed="{body}",
    prefix="sha256=",
    encoding="hex",
)
"""GitHub's: ``sha256=<hex>`` over the body, no timestamp. Its
``X-GitHub-Delivery`` id is in no signature, so the body's digest is the id."""

STRIPE: Final = Scheme(
    signature_header="Stripe-Signature",
    signed="{timestamp}.{body}",
    timestamp_prefix="t=",
    prefix="v1=",
    separator=",",
    encoding="hex",
)
"""Stripe's: ``t=<timestamp>,v1=<hex>`` over ``<timestamp>.<body>``, keyed
with the secret's text, ``whsec_`` included. No id header: the event's id
is in the body."""


def new_secret() -> str:
    """Return a new random secret, ``whsec_`` and 32 bytes in base64."""
    return SECRET_PREFIX + base64.b64encode(secrets.token_bytes(SECRET_BYTES)).decode()


def secret_key(secret: str) -> bytes:
    """The key bytes of ``secret`` (``whsec_`` and base64).

    Raises:
        ValueError: ``secret`` is not one; the message never quotes it.
    """
    encoded = secret.removeprefix(SECRET_PREFIX)
    try:
        key = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("A webhook secret is 'whsec_' and base64.") from None
    if not key:
        raise ValueError("A webhook secret is 'whsec_' and base64.")
    return key


def _digest(
    scheme: Scheme, secret: str, message_id: str, timestamp: int | None, body: bytes
) -> bytes:
    """The HMAC-SHA256 ``scheme`` makes of a delivery."""
    signed = scheme.message(message_id, timestamp, body)
    return hmac.new(scheme.key_of(secret), signed, hashlib.sha256).digest()


def sign(
    secret: str,
    message_id: str,
    timestamp: int,
    body: bytes,
    *,
    scheme: Scheme = STANDARD_WEBHOOKS,
) -> str:
    """Return the signature of ``body`` sent as ``message_id`` at ``timestamp``.

    As its header holds it: ``v1,<base64>`` in Standard Webhooks' scheme,
    ``sha256=<hex>`` in GitHub's. ``message_id`` and ``timestamp`` count
    where the scheme signs them.
    """
    return scheme.encode(_digest(scheme, secret, message_id, timestamp, body))


def signed_headers(
    secrets_: Iterable[str], message_id: str, timestamp: int, body: bytes
) -> dict[str, str]:
    """The three headers of a delivery, signed with each secret in turn."""
    return {
        ID_HEADER: message_id,
        TIMESTAMP_HEADER: str(timestamp),
        SIGNATURE_HEADER: " ".join(
            sign(secret, message_id, timestamp, body) for secret in secrets_
        ),
    }


def verify(
    secret: str,
    headers: Mapping[str, str],
    body: bytes,
    *,
    tolerance: int = DEFAULT_TOLERANCE,
    now: float | None = None,
    scheme: Scheme = STANDARD_WEBHOOKS,
) -> str:
    """Check a delivery as a receiver would; return its id.

    ``headers`` names are matched in any case. Signatures are compared in
    constant time, at most ten of them. Where ``scheme`` has a timestamp,
    it must be within ``tolerance`` seconds of ``now`` (seconds since the
    epoch), or else of ``domainkit.clock``'s time, so a frozen clock moves
    it too. A scheme without one (GitHub's) has no time to check: drop
    the deliveries already taken (``receiving.received``).

    The id is the id header's value, which the signature covers; for a
    scheme with none (Stripe's, GitHub's), ``sha256:`` and the body's
    SHA-256 in hex, the same on every retry and on a replay.

    Raises:
        InvalidSignature: a header is missing or malformed, the timestamp is
            more than ``tolerance`` seconds away, or no signature matches.
    """
    lowered = {name.lower(): value for name, value in headers.items()}
    message_id = lowered.get(scheme.id_header, "") if scheme.id_header else ""
    header = lowered.get(scheme.signature_header, "")
    # A space stands for any whitespace, as the Standard Webhooks libraries read it.
    parts = (
        header.split() if scheme.separator == " " else header.split(scheme.separator)
    )
    items = [item.strip() for item in parts if item.strip()]
    stamp: str | None = None
    if scheme.timestamp_header:
        stamp = lowered.get(scheme.timestamp_header, "")
    elif scheme.timestamp_prefix:
        found = [item for item in items if item.startswith(scheme.timestamp_prefix)]
        items = [item for item in items if not item.startswith(scheme.timestamp_prefix)]
        stamp = (
            found[0].removeprefix(scheme.timestamp_prefix) if len(found) == 1 else ""
        )
    well_formed = stamp is None or (
        stamp.isascii() and stamp.isdigit() and len(stamp) <= MAX_TIMESTAMP_DIGITS
    )
    if not ((message_id or not scheme.id_header) and well_formed and items):
        raise InvalidSignature("The webhook headers are missing or malformed.")
    timestamp = None if stamp is None else int(stamp)
    if (
        timestamp is not None
        and abs((clock.now().timestamp() if now is None else now) - timestamp)
        > tolerance
    ):
        raise InvalidSignature("The webhook timestamp is too old or too new.")
    expected = _digest(scheme, secret, message_id, timestamp, body)
    matched = False
    for item in items[:MAX_SIGNATURES]:
        digest = scheme.decode(item)
        # Every item is compared: the time taken says nothing of which matched.
        matched |= digest is not None and hmac.compare_digest(expected, digest)
    if not matched:
        raise InvalidSignature("No webhook signature matches.")
    return message_id or BODY_DIGEST + hashlib.sha256(body).hexdigest()
