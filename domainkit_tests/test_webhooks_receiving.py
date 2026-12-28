"""Receiving webhooks: other senders' schemes, and each delivery's work done once."""

import asyncio
import base64
import hashlib
import hmac
import re
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import insert, select

from domainkit import setup
from domainkit.apps import registry
from domainkit.conf import override_settings
from domainkit.contrib.messaging import registry as tasks
from domainkit.contrib.webhooks import (
    GITHUB,
    STANDARD_WEBHOOKS,
    STRIPE,
    InvalidSignature,
    Scheme,
    received,
    sign,
    verify,
)
from domainkit.contrib.webhooks import receiving as receiving_module
from domainkit.contrib.webhooks.tables import receipts
from domainkit.contrib.webhooks.uow import WebhooksUnitOfWork
from domainkit.db import SqlAlchemyUnitOfWork, connections
from domainkit.ddd import ReadOnlyError
from domainkit.exceptions import ImproperlyConfigured
from domainkit_tests.test_db import Note, NoteId, NotesUnitOfWork, notes

# GitHub's own test values (docs.github.com, "Validating webhook deliveries").
GITHUB_SECRET = "It's a Secret to Everybody"
GITHUB_BODY = b"Hello, World!"
GITHUB_SIGNATURE = (
    "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"
)
# Signed by Stripe's Python library 17.2.0 (WebhookSignature), which verified it.
STRIPE_SECRET = "whsec_test_secret_abc"
STRIPE_BODY = b'{"id":"evt_1","object":"event"}'
STRIPE_TIME = 1766930000
STRIPE_HEADER = (
    f"t={STRIPE_TIME},"
    "v1=248ff45d23d58898268d556e3af38ae38578ce961c3d8945d67d2bbc97d053d7,"
    "v0=deadbeef"
)
# Signed by the standardwebhooks Python library 1.0.
STANDARD_SECRET = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"
STANDARD_HEADERS = {
    "webhook-id": "msg_x",
    "webhook-timestamp": "1766930000",
    "webhook-signature": "v1,9N9FIOz8maGfnIk00oWt14I6J+Dkta+lyLERbrUCrQM=",
}
# A partner's own: X-Partner-Signature: sha256=<hex> over <timestamp>.<body>.
PARTNER = Scheme(
    signature_header="X-Partner-Signature",
    signed="{timestamp}.{body}",
    timestamp_header="X-Partner-Timestamp",
    prefix="sha256=",
    encoding="hex",
)
PARTNER_SECRET = "whsec_partner-secret-text"


def partner_headers(
    body: bytes, stamp: int, secret: str = PARTNER_SECRET
) -> dict[str, str]:
    """A delivery the partner signed, worked out by hand."""
    digest = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256)
    return {
        "X-Partner-Timestamp": str(stamp),
        "X-Partner-Signature": f"sha256={digest.hexdigest()}",
    }


# Schemes ------------------------------------------------------------------------


def test_github_deliveries_are_checked_with_githubs_test_values() -> None:
    """GitHub's documented signature; no timestamp, so no time to check."""
    headers = {"X-Hub-Signature-256": GITHUB_SIGNATURE, "X-GitHub-Delivery": "d-1"}
    digest = "sha256:" + hashlib.sha256(GITHUB_BODY).hexdigest()

    assert sign(GITHUB_SECRET, "", 0, GITHUB_BODY, scheme=GITHUB) == GITHUB_SIGNATURE
    assert verify(GITHUB_SECRET, headers, GITHUB_BODY, scheme=GITHUB) == digest
    upper = {**headers, "X-Hub-Signature-256": "sha256=" + GITHUB_SIGNATURE[7:].upper()}
    assert verify(GITHUB_SECRET, upper, GITHUB_BODY, scheme=GITHUB) == digest
    for wrong in (b"Hello, World", GITHUB_BODY + b"\n"):
        with pytest.raises(InvalidSignature, match="No webhook signature matches"):
            verify(GITHUB_SECRET, headers, wrong, scheme=GITHUB)
    # Another delivery id is no other delivery: no signature covers it.
    replayed = {**headers, "X-GitHub-Delivery": "d-2"}
    assert verify(GITHUB_SECRET, replayed, GITHUB_BODY, scheme=GITHUB) == digest
    with pytest.raises(InvalidSignature, match="missing or malformed"):
        verify(GITHUB_SECRET, {"X-GitHub-Delivery": "d-1"}, GITHUB_BODY, scheme=GITHUB)


def test_stripe_deliveries_are_checked_as_stripes_library_signs_them() -> None:
    """``t=`` in the signature header; v0 passed over; the body's digest is the id."""
    headers = {"Stripe-Signature": STRIPE_HEADER}
    digest = "sha256:" + hashlib.sha256(STRIPE_BODY).hexdigest()

    assert (
        verify(STRIPE_SECRET, headers, STRIPE_BODY, scheme=STRIPE, now=STRIPE_TIME)
        == digest
    )
    assert (
        verify(
            STRIPE_SECRET, headers, STRIPE_BODY, scheme=STRIPE, now=STRIPE_TIME + 300
        )
        == digest
    )
    with pytest.raises(InvalidSignature, match="too old or too new"):
        verify(
            STRIPE_SECRET, headers, STRIPE_BODY, scheme=STRIPE, now=STRIPE_TIME + 301
        )
    with pytest.raises(InvalidSignature, match="No webhook signature matches"):
        verify("whsec_other", headers, STRIPE_BODY, scheme=STRIPE, now=STRIPE_TIME)
    later = STRIPE_HEADER.replace(f"t={STRIPE_TIME}", f"t={STRIPE_TIME + 1}")
    with pytest.raises(InvalidSignature, match="No webhook signature matches"):
        verify(
            STRIPE_SECRET,
            {"Stripe-Signature": later},
            STRIPE_BODY,
            scheme=STRIPE,
            now=STRIPE_TIME,
        )
    for header in (
        STRIPE_HEADER.split(",", 1)[1],  # No t=.
        f"t={STRIPE_TIME},{STRIPE_HEADER}",  # Two.
        STRIPE_HEADER.replace(f"t={STRIPE_TIME}", "t=soon"),
        f"t={STRIPE_TIME}",  # No signature.
    ):
        with pytest.raises(InvalidSignature, match="missing or malformed"):
            verify(
                STRIPE_SECRET,
                {"Stripe-Signature": header},
                STRIPE_BODY,
                scheme=STRIPE,
                now=STRIPE_TIME,
            )


def test_standard_webhooks_library_deliveries_pass_as_before() -> None:
    """The default scheme is Standard Webhooks', as the library signs it."""
    assert (
        verify(STANDARD_SECRET, STANDARD_HEADERS, b'{"a":1}', now=1766930000) == "msg_x"
    )
    assert (
        verify(
            STANDARD_SECRET,
            STANDARD_HEADERS,
            b'{"a":1}',
            now=1766930000,
            scheme=STANDARD_WEBHOOKS,
        )
        == "msg_x"
    )


def test_a_partners_own_scheme_is_checked_by_its_scheme() -> None:
    """Header names, what is signed, hex, and the secret's text as the key."""
    body = b'{"event":"signing.completed","id":"ev-7"}'
    headers = partner_headers(body, 1766930000)

    assert (
        sign(PARTNER_SECRET, "", 1766930000, body, scheme=PARTNER)
        == headers["X-Partner-Signature"]
    )
    assert verify(PARTNER_SECRET, headers, body, scheme=PARTNER, now=1766930000) == (
        "sha256:" + hashlib.sha256(body).hexdigest()
    )
    lowered = {name.lower(): value for name, value in headers.items()}
    assert verify(PARTNER_SECRET, lowered, body, scheme=PARTNER, now=1766930000)
    with pytest.raises(InvalidSignature, match="too old or too new"):
        verify(PARTNER_SECRET, headers, body, scheme=PARTNER, now=1766930000 + 301)
    # Its secret is text: in Standard Webhooks' reading it is not base64 at all.
    with pytest.raises(ValueError, match="'whsec_' and base64"):
        sign(PARTNER_SECRET, "x", 1, body)
    with pytest.raises(ValueError, match="is not empty"):
        sign("", "", 1, body, scheme=PARTNER)
    # Standard Webhooks' headers mean nothing to it, and its to them.
    with pytest.raises(InvalidSignature, match="missing or malformed"):
        verify(PARTNER_SECRET, headers, body, now=1766930000)
    with pytest.raises(InvalidSignature, match="missing or malformed"):
        verify(
            STANDARD_SECRET,
            STANDARD_HEADERS,
            b'{"a":1}',
            scheme=PARTNER,
            now=1766930000,
        )


@pytest.mark.parametrize(
    ("signature", "error"),
    [
        ("sha256=" + "0" * 64, "No webhook signature matches"),
        ("sha256=" + "z" * 64, "No webhook signature matches"),
        ("sha256=abc", "No webhook signature matches"),
        ("sha1=" + "0" * 40, "No webhook signature matches"),
        ("", "missing or malformed"),
        ("   ", "missing or malformed"),
    ],
)
def test_signatures_a_scheme_cannot_read_match_nothing(
    signature: str, error: str
) -> None:
    """Another prefix, the wrong length, or not hex: no match, never an error."""
    body = b"{}"
    headers = {**partner_headers(body, 1766930000), "X-Partner-Signature": signature}

    with pytest.raises(InvalidSignature, match=error):
        verify(PARTNER_SECRET, headers, body, scheme=PARTNER, now=1766930000)


def test_ten_signatures_at_most_are_looked_at_in_any_scheme() -> None:
    """A rotation's two fit; a header of eleven has its eleventh passed over."""
    body = b"{}"
    good = partner_headers(body, 1766930000)["X-Partner-Signature"]
    nine = " ".join(["sha256=" + "0" * 64] * 9)

    for count, header in (
        (10, f"{nine} {good}"),
        (11, f"{nine} sha256={'1' * 64} {good}"),
    ):
        headers = {"X-Partner-Timestamp": "1766930000", "X-Partner-Signature": header}
        if count == 10:
            assert verify(PARTNER_SECRET, headers, body, scheme=PARTNER, now=1766930000)
        else:
            with pytest.raises(InvalidSignature, match="No webhook signature matches"):
                verify(PARTNER_SECRET, headers, body, scheme=PARTNER, now=1766930000)


@pytest.mark.parametrize("between", [" ", "  ", "\t", "\n", " \t "])
def test_standard_signatures_are_apart_by_any_whitespace(between: str) -> None:
    """As before schemes: a tab or a line break between two signatures, too."""
    good = STANDARD_HEADERS["webhook-signature"]
    headers = {**STANDARD_HEADERS, "webhook-signature": f"v1,bogus{between}{good}"}

    assert verify(STANDARD_SECRET, headers, b'{"a":1}', now=1766930000) == "msg_x"


def test_an_id_that_reads_like_a_place_is_signed_as_it_is() -> None:
    """``{timestamp}`` inside an id is the id's text, not the time."""
    secret = STANDARD_SECRET
    message_id = "msg_{timestamp}{body}"
    signature = sign(secret, message_id, 1766930000, b"{}")
    headers = {
        "webhook-id": message_id,
        "webhook-timestamp": "1766930000",
        "webhook-signature": signature,
    }
    by_hand = hmac.new(
        base64.b64decode(secret.removeprefix("whsec_")),
        f"{message_id}.1766930000.{{}}".encode(),
        hashlib.sha256,
    ).digest()

    assert signature == "v1," + base64.b64encode(by_hand).decode()
    assert verify(secret, headers, b"{}", now=1766930000) == message_id


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"signed": "{id}.{timestamp}"}, "signs '{body}' once"),
        ({"signed": "{body}{body}"}, "signs '{body}' once"),
        ({"signed": "{nonce}.{body}"}, "signs '{body}' once"),
        ({"signed": "{}.{body}"}, "signs '{body}' once"),
        ({"signed": "{id}.{body}", "id_header": None}, "if, and only if"),
        ({"id_header": "X-Partner-Id"}, "if, and only if, it signs '{id}'"),
        (
            {"signed": "{timestamp}.{body}", "timestamp_header": None},
            "says where it is",
        ),
        ({"timestamp_prefix": "t="}, "in a header or an item, not both"),
        ({"signature_header": ""}, "names its signature header"),
        ({"separator": ""}, "names its signature header and separator"),
    ],
)
def test_schemes_that_cannot_work_are_refused_when_made(
    change: dict[str, Any], error: str
) -> None:
    """A scheme is checked once, where it is written, not at each delivery."""
    with pytest.raises(ValueError, match=re.escape(error)):
        replace(PARTNER, **change)


def test_schemes_match_headers_in_any_case_and_compare_as_values() -> None:
    """Header names are kept in lower case; equal schemes are equal."""
    assert PARTNER.signature_header == "x-partner-signature"
    assert replace(PARTNER) == PARTNER
    assert GITHUB.has_timestamp is False
    assert STRIPE.has_timestamp is STANDARD_WEBHOOKS.has_timestamp is True


# Receipts ------------------------------------------------------------------------

MESSAGING = "domainkit.contrib.messaging"
WEBHOOKS = "domainkit.contrib.webhooks"
ALPHA = "domainkit_tests.sample_domains.alpha"


@pytest.fixture
def webhooks(database_url: str) -> Iterator[str]:
    """Messaging and webhooks on an empty database; its URL."""
    registry.clear()
    if database_url.startswith("sqlite"):
        database_url += "?timeout=60"
    with override_settings(
        INSTALLED_DOMAINS=[MESSAGING, WEBHOOKS, ALPHA],
        DATABASES={"default": {"URL": database_url}},
    ):
        setup()
        yield database_url
    registry.clear()


@pytest.fixture
async def tables(webhooks: str) -> AsyncIterator[str]:
    """The receipts and notes tables."""
    async with connections.engine().begin() as connection:
        for table in (receipts, notes):
            await connection.run_sync(table.create)
    yield webhooks
    await connections.close_all()


async def take(delivery_id: str, *, sender: str = "", commit: bool = True) -> bool:
    """Take a delivery in a unit of work that writes a note; whether it was new."""
    async with NotesUnitOfWork() as uow:
        new = await received(uow, delivery_id, sender=sender)
        if new:
            await uow.notes.add(Note(id=NoteId(uuid.uuid4()), text=delivery_id))
        if commit:
            await uow.commit()
    return new


async def note_texts() -> list[str]:
    """The text of every note: one per delivery whose work was done."""
    async with connections.engine().connect() as connection:
        return sorted((await connection.execute(select(notes.c.text))).scalars())


@pytest.mark.anyio
async def test_a_delivery_is_taken_once_and_its_work_done_once(tables: str) -> None:
    """A second delivery of an id finds it taken; another id or sender is new."""
    assert await take("ev-1") is True
    assert await take("ev-1") is False
    assert await take("ev-2") is True
    assert await take("ev-1", sender="partner") is True
    assert await take("ev-1", sender="partner") is False

    assert await note_texts() == ["ev-1", "ev-1", "ev-2"]


@pytest.mark.anyio
async def test_a_delivery_whose_work_rolled_back_is_taken_again(tables: str) -> None:
    """The receipt commits with the work, or not at all."""
    assert await take("ev-1", commit=False) is True
    assert await take("ev-1") is True
    assert await take("ev-1") is False

    assert await note_texts() == ["ev-1"]


@pytest.mark.anyio
async def test_one_delivery_twice_at_once_is_taken_by_one(tables: str) -> None:
    """The second waits for the first's transaction, and finds it taken."""
    started = asyncio.Event()
    finish = asyncio.Event()

    async def first() -> bool:
        async with NotesUnitOfWork() as uow:
            new = await received(uow, "ev-1")
            started.set()
            await finish.wait()
            await uow.notes.add(Note(id=NoteId(uuid.uuid4()), text="first"))
            await uow.commit()
        return new

    async def second() -> bool:
        await started.wait()
        return await take("ev-1")

    running = asyncio.gather(first(), second())
    await asyncio.sleep(0.2)
    finish.set()

    assert tuple(await running) == (True, False)
    assert await note_texts() == ["first"]


@pytest.mark.anyio
async def test_receipts_are_taken_only_where_they_can_commit(tables: str) -> None:
    """Another database, a read-only or closed unit of work, bad ids: refused."""
    async with WebhooksUnitOfWork(readonly=True) as readonly:
        with pytest.raises(ReadOnlyError, match="read-only; deliveries are taken"):
            await received(readonly, "ev-1")
    with pytest.raises(RuntimeError, match="inside the unit of work"):
        await received(NotesUnitOfWork(), "ev-1")
    async with WebhooksUnitOfWork() as uow:
        for wrong in ("", "x" * 256):
            with pytest.raises(ValueError, match="1 to 255 characters"):
                await received(uow, wrong)
        with pytest.raises(ValueError, match="at most 64 characters"):
            await received(uow, "ev-1", sender="s" * 65)
        assert await received(uow, "x" * 255, sender="s" * 64) is True

    class Elsewhere(SqlAlchemyUnitOfWork):
        database = "other"

        def create_repositories(self, session: object) -> None:
            """None."""

    with override_settings(
        DATABASES={"default": {"URL": tables}, "other": {"URL": "sqlite+aiosqlite://"}}
    ):
        with pytest.raises(ImproperlyConfigured) as refused:
            async with Elsewhere() as elsewhere:
                await received(elsewhere, "ev-1")
        await connections.close_all()
    assert str(refused.value) == (
        "Deliveries taken live in 'default' (DATABASE_ROUTING['webhooks']), and "
        "the unit of work in 'other': take a delivery in a unit of work on the "
        "webhooks' database."
    )


@pytest.mark.anyio
async def test_receipts_need_the_webhooks_app(database_url: str) -> None:
    """Without it, no table holds them: said at once."""
    registry.clear()
    with override_settings(
        INSTALLED_DOMAINS=[ALPHA], DATABASES={"default": {"URL": database_url}}
    ):
        setup()
        with pytest.raises(ImproperlyConfigured, match="add it to INSTALLED_DOMAINS"):
            async with NotesUnitOfWork() as uow:
                await received(uow, "ev-1")
        await connections.close_all()
    registry.clear()


@pytest.mark.anyio
async def test_old_receipts_are_purged_hourly(
    tables: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past RECEIPT_RETENTION_SECONDS (30 days) a receipt goes, in batches."""
    monkeypatch.setattr(receiving_module, "PURGE_BATCH", 2)
    now = datetime.now(UTC)
    async with connections.engine().begin() as connection:
        await connection.execute(
            insert(receipts),
            [
                {
                    "sender": "",
                    "delivery_id": f"old-{n}",
                    "received_at": now - timedelta(days=31),
                }
                for n in range(5)
            ]
            + [
                {
                    "sender": "",
                    "delivery_id": "new",
                    "received_at": now - timedelta(days=29),
                }
            ],
        )
    spec = tasks.get_task("domainkit.contrib.webhooks.purge_receipts")
    assert spec is not None
    assert spec.every == timedelta(hours=1)

    await spec.function()

    async with connections.engine().connect() as connection:
        left = (await connection.execute(select(receipts.c.delivery_id))).scalars()
        assert list(left) == ["new"]
    assert await receiving_module.purge_receipts(timedelta(days=1)) == 1
    assert await receiving_module.purge_receipts(timedelta(days=1)) == 0
