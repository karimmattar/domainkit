"""``SealedStorage``: files sealed under a subject's key, streamed both ways, shredded.

And the key ring's ``aseal`` and ``aopen``, which seal a value for a subject
from async code (user report U7).
"""

import io
import secrets
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Final

import pytest
from fastapi import Request

from domainkit import setup
from domainkit.apps import registry
from domainkit.conf import override_settings
from domainkit.contrib.keys import shred_subject
from domainkit.db import connections
from domainkit.encryption import DecryptionFailed
from domainkit.exceptions import ImproperlyConfigured
from domainkit.http.uploads import UNCHECKED_PDF, save_upload, serve
from domainkit.keys.ring import keyring
from domainkit.management import call_command
from domainkit.management.base import run_async
from domainkit.storage import FileMissing, FileTooLarge, MemoryStorage, storages
from domainkit.storage.sealed import SEGMENT, FileShredded, SealedStorage
from domainkit_tests.conftest import ALPHA, AUTH, CONTENTTYPES, UseAuth
from domainkit_tests.gadgets import InMemoryGadgets, make_gadget
from domainkit_tests.test_resource_upload_bounds import App
from domainkit_tests.test_resource_uploads import PDF_FILE, AttachManual, Run, ids
from domainkit_tests.test_resources import LOCATION, as_, gadgets

KEYS: Final = "domainkit.contrib.keys"
CARDS: Final = "domainkit_tests.sample_domains.cards"
ANN: Final = f"person:{uuid.UUID(int=10)}"
BOB: Final = f"person:{uuid.UUID(int=11)}"
TAG: Final = 16


@contextmanager
def project(url: str, tmp_path: Path) -> Iterator[None]:
    """The key app, its subjects' keys in ``url``, migrated."""
    registry.clear()
    migrations = tmp_path / "migrations"
    with override_settings(
        INSTALLED_DOMAINS=[KEYS, CARDS, ALPHA],
        DATABASES={"default": {"URL": url}},
        MIGRATIONS_DIR=migrations,
        KEYS={},
    ):
        setup()
        call_command("makemigrations", "-m", "keys", stdout=io.StringIO())
        call_command("migrate", stdout=io.StringIO())
        yield
    registry.clear()


async def opened(storage: SealedStorage, name: str, size: int = -1) -> bytes:
    """The file ``name``, read ``size`` bytes at a time."""
    async with await storage.open(name) as file:
        if size < 0:
            return await file.read()
        read = b""
        while chunk := await file.read(size):
            read += chunk
        return read


@pytest.mark.anyio
@pytest.mark.parametrize(
    "size", [0, 1, SEGMENT - 1, SEGMENT, SEGMENT + 1, 2 * SEGMENT, 3 * SEGMENT + 7]
)
async def test_a_file_is_sealed_as_it_is_saved_and_opened_as_it_is_read(
    database_url: str, tmp_path: Path, size: int
) -> None:
    """Nothing of the file is kept in clear; it reads back whole, in any pieces.

    Its size is the file's own, though 16 bytes a segment are kept more.
    """
    content = secrets.token_bytes(size)
    kept = MemoryStorage()
    with project(database_url, tmp_path):
        storage = SealedStorage(kept, subject=ANN)
        name = await storage.save(content, directory="contracts", extension=".pdf")

        raw = kept.files[name]
        assert raw.startswith(b"DKS1")
        # A byte or two of random content may well be found in random
        # ciphertext; 16 bytes in clear would not be.
        assert content[:64] not in raw or size < 16
        segments = max(1, -(-size // SEGMENT))
        assert len(raw) == 52 + size + segments * TAG
        assert await storage.size(name) == size
        assert await opened(storage, name) == content
        assert await opened(storage, name, 1000) == content
        async with await storage.open(name) as file:
            assert file.size == size
            assert b"".join([chunk async for chunk in file.chunks()]) == content
        assert storage.url(name) is None
        assert await storage.exists(name)
        assert await storage.delete(name)
        assert not await storage.exists(name)


@pytest.mark.anyio
async def test_a_file_streams_in_as_it_is_sealed(
    database_url: str, tmp_path: Path
) -> None:
    """Chunks of any size are sealed a segment at a time; past ``max_size``, none."""

    async def pieces() -> AsyncIterator[bytes]:
        for _ in range(5):
            yield secrets.token_bytes(SEGMENT // 3 + 1)

    kept = MemoryStorage()
    with project(database_url, tmp_path):
        storage = SealedStorage(kept, subject=ANN)
        name = await storage.save(pieces())
        assert await storage.size(name) == 5 * (SEGMENT // 3 + 1)
        with pytest.raises(FileTooLarge):
            await storage.save(pieces(), max_size=SEGMENT)
        assert list(kept.files) == [name]


@pytest.mark.anyio
async def test_a_changed_cut_or_moved_file_does_not_open(
    database_url: str, tmp_path: Path
) -> None:
    """A segment changed, dropped, or swapped, the end cut, or the name changed."""
    content = secrets.token_bytes(3 * SEGMENT + 9)
    kept = MemoryStorage()
    with project(database_url, tmp_path):
        storage = SealedStorage(kept, subject=ANN)
        name = await storage.save(content)
        raw = kept.files[name]
        segment = SEGMENT + TAG
        first, second = 52, 52 + segment
        changed = bytearray(raw)
        changed[second + 5] ^= 1
        variants = {
            "changed": bytes(changed),
            "dropped": raw[:first] + raw[second:],
            "swapped": raw[:first]
            + raw[second : second + segment]
            + raw[first:second]
            + raw[second + segment :],
            "cut at a segment": raw[: 52 + 3 * segment],
            "cut short": raw[:-1],
            "header only": raw[:52],
        }
        for label, data in variants.items():
            kept.files["tampered"] = data
            with pytest.raises(DecryptionFailed, match="does not open"):
                await opened(storage, "tampered")
            assert label
        kept.files["moved"] = raw
        with pytest.raises(DecryptionFailed, match="moved from another name"):
            await opened(storage, "moved")
        kept.files["plain"] = b"%PDF-1.7 a file stored in clear"
        with pytest.raises(DecryptionFailed, match="not one a SealedStorage sealed"):
            await storage.open("plain")
        assert await opened(storage, name) == content


@pytest.mark.anyio
async def test_a_file_never_opens_once_its_subject_is_erased(
    database_url: str, tmp_path: Path
) -> None:
    """``shred_subject`` destroys the key: the file is missing, others are not.

    A storage without a subject opens what any sealed, and saves nothing.
    """
    kept = MemoryStorage()
    with project(database_url, tmp_path):
        ann = await SealedStorage(kept, subject=ANN).save(b"Ann's contract")
        bob = await SealedStorage(kept, subject=BOB).save(b"Bob's contract")
        reader = SealedStorage(kept)
        assert await opened(reader, ann) == b"Ann's contract"
        with pytest.raises(ValueError, match="saves none"):
            await reader.save(b"no subject")

        assert await shred_subject(ANN) == 1

        with pytest.raises(FileShredded) as gone:
            await reader.open(ann)
        assert isinstance(gone.value, FileMissing)
        assert gone.value.message == "No file has that name."
        assert await opened(reader, bob) == b"Bob's contract"
        assert await reader.exists(ann)  # Still kept, sealed: it can be deleted.
        assert await reader.delete(ann)


@pytest.mark.anyio
async def test_a_subjects_first_key_is_made_in_the_writers_transaction(
    database_url: str, tmp_path: Path
) -> None:
    """On the connection given: rolled back, the key is gone, and so is the file.

    Without one, each key is read in a transaction of its own, which keeps
    the key it made.
    """
    kept = MemoryStorage()
    with project(database_url, tmp_path):
        async with connections.engine().connect() as connection:
            transaction = await connection.begin()
            storage = SealedStorage(kept, subject=ANN, connection=connection)
            name = await storage.save(b"a draft")
            assert await opened(storage, name) == b"a draft"
            await transaction.rollback()

        with pytest.raises(FileShredded):
            await SealedStorage(kept).open(name)
        kept_key = await SealedStorage(kept, subject=BOB).save(b"kept")
        assert await opened(SealedStorage(kept), kept_key) == b"kept"


@pytest.mark.anyio
async def test_a_sealed_file_is_served_opened_and_an_upload_stored_sealed(
    database_url: str, tmp_path: Path
) -> None:
    """``serve`` streams the file opened; an upload is stored sealed.

    The response's length is the file's own, as are the upload's size and
    digest.
    """
    content = b"%PDF-1.7\n" + secrets.token_bytes(2 * SEGMENT)
    kept = MemoryStorage()
    with project(database_url, tmp_path):
        storage = SealedStorage(kept, subject=ANN)
        stored = await save_upload(
            content, types=[UNCHECKED_PDF], max_size=len(content), storage=storage
        )
        assert stored.size == len(content)
        assert content[:64] not in kept.files[stored.name]

        response = await serve(storage, stored.name, content_type="application/pdf")
        body = b"".join([chunk async for chunk in response.body_iterator])  # type: ignore[misc]
        assert body == content
        assert response.headers["content-length"] == str(len(content))


@pytest.mark.anyio
async def test_a_sealed_storage_keeps_its_files_in_an_alias(
    database_url: str, tmp_path: Path
) -> None:
    """``storage`` may be a ``STORAGES`` alias; a storage that seals is refused."""
    memory = {"BACKEND": "domainkit.storage.MemoryStorage"}
    with project(database_url, tmp_path), override_settings(STORAGES={"files": memory}):
        storage = SealedStorage("files", subject=ANN)
        name = await storage.save(b"in the files storage")
        assert await storages["files"].size(name) == 52 + 20 + TAG
        assert await opened(storage, name) == b"in the files storage"
    with pytest.raises(TypeError, match="seals none"):
        SealedStorage(SealedStorage(MemoryStorage()))
    with pytest.raises(ValueError, match="non-empty"):
        SealedStorage(MemoryStorage(), subject="")
    assert "person" not in repr(SealedStorage(MemoryStorage(), subject=ANN))


@pytest.mark.anyio
async def test_a_value_is_sealed_for_a_subject_from_async_code(
    database_url: str, tmp_path: Path
) -> None:
    """``aseal`` and ``aopen`` read the subject's key on the async connection."""
    with project(database_url, tmp_path):
        ring = keyring()
        async with connections.engine().begin() as connection:
            sealed = await ring.aseal(
                b"1234", b"contracts.id", connection=connection, subject=ANN
            )
            assert sealed.startswith("dk1:s.")
            assert await ring.aopen(sealed, b"contracts.id", connection=connection) == (
                b"1234"
            )
        plain = await ring.aseal(b"5678", b"contracts.id")
        assert await ring.aopen(plain, b"contracts.id") == b"5678"
        with pytest.raises(ImproperlyConfigured, match="on a connection"):
            await ring.aseal(b"1234", b"contracts.id", subject=ANN)
        with pytest.raises(ImproperlyConfigured, match="on a connection"):
            await ring.aopen(sealed, b"contracts.id")

        await shred_subject(ANN)

        async with connections.engine().connect() as connection:
            assert await ring.aopen(sealed, b"contracts.id", connection=connection) is (
                None
            )


def test_an_upload_route_stores_the_file_sealed_for_the_aggregate_reached(
    database_url: str, tmp_path: Path, use_auth: UseAuth
) -> None:
    """A storage decided per request seals for the aggregate the route reached.

    The file is scanned and stored as it streams in, sealed: nothing to
    scan first, store, then seal again (user report U7).
    """
    kept = MemoryStorage()
    store = InMemoryGadgets([make_gadget("a", price="1.00")])

    def sealed(request: Request, gadget: Any) -> SealedStorage:  # noqa: ANN401 - the aggregate.
        return SealedStorage(kept, subject=f"gadget:{gadget.name}")

    use_auth(
        settings={
            "INSTALLED_DOMAINS": [CONTENTTYPES, AUTH, KEYS, CARDS, ALPHA],
            "DATABASES": {"default": {"URL": database_url}},
            "MIGRATIONS_DIR": tmp_path / "migrations",
            "KEYS": {},
        }
    )
    call_command("makemigrations", "-m", "keys", stdout=io.StringIO())
    call_command("migrate", stdout=io.StringIO())
    resource = gadgets(store)
    resource.upload_route(
        AttachManual,
        service=Run().attach,
        field="manual",
        types=[UNCHECKED_PDF],
        max_size=10_000,
        storage=sealed,
        path="/manual",
    )
    client = App(resource).client

    answer = client.post(
        f"{LOCATION}{ids(store)['a']}/manual",
        content=PDF_FILE,
        headers=as_("changer"),
    )

    assert answer.status_code == 200
    [name] = kept.files
    assert PDF_FILE[:32] not in kept.files[name]
    assert run_async(opened(SealedStorage(kept), name)) == PDF_FILE


@pytest.mark.anyio
async def test_a_file_opens_only_for_the_purpose_it_was_sealed_for(
    database_url: str, tmp_path: Path
) -> None:
    """A draft never opens as the document to sign (since 2.16, user report U11).

    The key ring's envelope took associated data; ``SealedStorage`` bound a
    file to its name alone, so any name a row gave of a subject's file
    opened it.
    """
    kept = MemoryStorage()
    with project(database_url, tmp_path):
        draft = SealedStorage(kept, subject=ANN, purpose=b"contract:7:draft")
        document = SealedStorage(kept, subject=ANN, purpose=b"contract:7:document")
        plain = SealedStorage(kept, subject=ANN)
        name = await draft.save(b"the draft", extension=".pdf")
        unbound = await plain.save(b"as in 2.11", extension=".pdf")

        assert await opened(draft, name) == b"the draft"
        assert await opened(SealedStorage(kept, purpose=b"contract:7:draft"), name)
        for other in (document, plain):
            with pytest.raises(DecryptionFailed):
                await opened(other, name)
        assert await opened(plain, unbound) == b"as in 2.11"  # 2.11's files open.
        with pytest.raises(DecryptionFailed):
            await opened(draft, unbound)
        assert "purpose" in repr(draft)
        assert b"contract" not in repr(draft).encode()
    for refused in (b"", b"x" * 1025):
        with pytest.raises(ValueError, match="A purpose is 1 to 1024 bytes"):
            SealedStorage(kept, subject=ANN, purpose=refused)


@pytest.mark.anyio
@pytest.mark.parametrize("size", [0, SEGMENT, 2 * SEGMENT + 7])
async def test_a_file_sealed_without_a_purpose_is_resealed_under_one(
    database_url: str, tmp_path: Path, size: int
) -> None:
    """Under the key that sealed it, keeping its name (since 3.1, user report U11).

    It opens under the purpose and no longer without one; a second run
    leaves it as it is; another purpose's file is not taken for one
    sealed without. No key is made: no storage needs a subject to reseal.
    """
    kept = MemoryStorage()
    content = bytes(range(256)) * (size // 256) + b"x" * (size % 256)
    with project(database_url, tmp_path):
        plain = SealedStorage(kept, subject=ANN)
        name = await plain.save(content, extension=".pdf")
        other = await SealedStorage(kept, subject=ANN, purpose=b"other").save(b"o")
        before = kept.files[name]
        draft = SealedStorage(kept, purpose=b"contract:7:draft")

        assert await draft.reseal(name) is True

        assert await opened(draft, name) == content
        with pytest.raises(DecryptionFailed):
            await opened(plain, name)
        assert kept.files[name][4:36] == before[4:36]  # The same key.
        assert kept.files[name][36:52] != before[36:52]  # A new salt.
        assert await draft.reseal(name) is False
        assert await opened(draft, name) == content
        with pytest.raises(DecryptionFailed):
            await draft.reseal(other)
        with pytest.raises(ValueError, match="reseal seals a file under the"):
            await plain.reseal(name)


@pytest.mark.anyio
async def test_a_file_is_resealed_whole_or_not_at_all(
    database_url: str, tmp_path: Path
) -> None:
    """A segment that does not open leaves the file as it was; a shredded one too.

    The subject erased before its file is resealed has no key, and none is
    made for it.
    """
    kept = MemoryStorage()
    with project(database_url, tmp_path):
        plain = SealedStorage(kept, subject=ANN)
        draft = SealedStorage(kept, purpose=b"contract:7:draft")
        name = await plain.save(b"y" * (2 * SEGMENT + 1), extension=".pdf")
        broken = bytearray(kept.files[name])
        broken[-1] ^= 1
        kept.files[name] = bytes(broken)

        with pytest.raises(DecryptionFailed):
            await draft.reseal(name)
        assert kept.files[name] == bytes(broken)

        whole = await plain.save(b"z", extension=".pdf")
        assert await shred_subject(ANN) == 1
        with pytest.raises(FileShredded):
            await draft.reseal(whole)
        with pytest.raises(FileMissing):
            await draft.reseal("missing.pdf")
