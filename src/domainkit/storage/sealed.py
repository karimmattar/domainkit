"""A storage that seals what it keeps under a person's key (crypto-shredding).

A file that holds a person's data (a contract's PDF, a payslip) is sealed
as it is saved, under the subject's own key (the key ring's, which
``domainkit.contrib.keys`` keeps), and opened as it is read. When the
person is erased (``shred_subject``), the key goes, and the file, in each
of the bucket's versions and backups, can never be opened again::

    storage = SealedStorage("employment", subject=f"person:{person.id}")
    name = await storage.save(content, extension=".pdf")
    return await serve(storage, name, content_type="application/pdf")

The file is sealed in segments of ``SEGMENT`` bytes, each authenticated on
its own (AES-256-GCM, in the STREAM construction): it is saved and read a
segment at a time, never whole in memory, and a segment changed, dropped
or moved, or a file cut short, does not open. A sealed file is::

    DKS1 <key id, 32 hex digits> <salt, 16 bytes> <segment> ... <last segment>

The salt makes the file's own key from the subject's (HKDF-SHA256). A
segment's nonce is its number and whether it is the last, and its tag
covers the header and the file's name: a file renamed, or copied under
another name, does not open. 16 bytes a segment and 52 a file are added.

A storage given a ``purpose`` (since 2.16) binds each file to it too: a
contract's draft sealed with ``purpose=b"contract:7:draft"`` opens only
under that purpose, never as the document to sign, whatever name a row
gives for it. A file sealed without one opens only without one; since
3.1, ``reseal`` moves it onto the storage's purpose, under the key that
sealed it.
"""

import re
import secrets
from collections.abc import AsyncIterator, Callable
from typing import TYPE_CHECKING, Final

from domainkit.encryption import DecryptionFailed
from domainkit.storage.base import (
    CHUNK_SIZE,
    FileMissing,
    Storage,
    StorageError,
    StoredFile,
    check_name,
)

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from sqlalchemy import Connection
    from sqlalchemy.ext.asyncio import AsyncConnection

    from domainkit.keys.ring import Keyring

__all__ = ["SEGMENT", "FileShredded", "SealedStorage"]

MAGIC: Final = b"DKS1"
"""The format: AES-256-GCM segments under a subject's key, named in the header."""
KEY_ID_DIGITS: Final = 32
SALT_BYTES: Final = 16
HEADER_BYTES: Final = len(MAGIC) + KEY_ID_DIGITS + SALT_BYTES
SEGMENT: Final = CHUNK_SIZE
"""Bytes of the file sealed in each segment; the last holds what is left."""
TAG_BYTES: Final = 16
SEALED_SEGMENT: Final = SEGMENT + TAG_BYTES
MAX_SEGMENTS: Final = 2**32
"""A segment's number takes 4 bytes of its nonce: 256 TiB a file."""
_KEY_ID: Final = re.compile(rb"[0-9a-f]{32}")
_INFO: Final = b"domainkit:storage.sealed\x00"
MAX_PURPOSE: Final = 1024
"""Bytes a purpose may have: what a file is sealed for, not data."""


class FileShredded(FileMissing):
    """The file's subject was erased: its key is gone, and it never opens again.

    A ``FileMissing``, answered as one (404, "No file has that name."): a
    client learns nothing of an erasure.
    """

    code = "file_not_found"


class SealedStorage(Storage):
    """``storage``'s files, sealed under ``subject``'s key as they are saved.

    ``storage`` is a ``STORAGES`` alias or a ``Storage``; the files are
    kept there, sealed, under the same names. ``subject`` names whose key
    seals what ``save`` keeps; a file opens under the key that sealed it,
    so a storage without ``subject`` opens, serves and deletes files, and
    saves none. The keys are read, and a subject's first one made, on
    ``connection``'s transaction where one is given (the writer's own, as
    an encrypted field's are; a tenant's schema needs it), or each time in
    a transaction of its own on ``database``. Since 2.11.
    """

    def __init__(
        self,
        storage: Storage | str = "default",
        *,
        subject: str | None = None,
        connection: "AsyncConnection | None" = None,
        database: str = "default",
        purpose: bytes | None = None,
    ) -> None:
        """Seal for ``subject`` into ``storage``; read keys on ``connection``.

        ``purpose`` binds each file to what it was sealed for (since 2.16,
        user report U11): a file opens only under the purpose it was saved
        with, as the key ring's ``associated_data`` did.

        Raises:
            TypeError: ``storage`` is a ``SealedStorage``: a file is sealed
                once.
            ValueError: ``subject`` or ``purpose`` is empty, or ``purpose``
                is longer than ``MAX_PURPOSE`` bytes.
        """
        if isinstance(storage, SealedStorage):
            raise TypeError(
                "A SealedStorage keeps its files in a storage that seals none."
            )
        if subject is not None and not subject:
            raise ValueError("A subject is a non-empty string, or None.")
        if purpose is not None and not 0 < len(purpose) <= MAX_PURPOSE:
            raise ValueError(
                f"A purpose is 1 to {MAX_PURPOSE} bytes, or None: what the "
                "file is sealed for, such as b'contract:7:draft'."
            )
        self.storage = storage
        self.purpose = purpose
        self.subject = subject
        self.connection = connection
        self.database = database

    def __repr__(self) -> str:
        """The storage and whether it seals, never the subject (a person's id)."""
        sealing = "a subject" if self.subject is not None else "none"
        bound = ", bound to a purpose" if self.purpose is not None else ""
        return f"SealedStorage({self.storage!r}, seals for {sealing}{bound})"

    def url(self, name: str) -> str | None:
        """None: what clients would fetch themselves is sealed; ``serve`` opens it."""
        check_name(name)
        return None

    async def _write(self, name: str, chunks: AsyncIterator[bytes]) -> None:
        """Seal ``chunks`` under the subject's key into the storage, under ``name``.

        Raises:
            ValueError: The storage has no subject to seal for.
        """
        if self.subject is None:
            raise ValueError(
                "A SealedStorage without a subject opens files and saves none: "
                "give it the subject whose key seals them."
            )
        subject = self.subject
        key_id, key = await self._keys(
            lambda ring, connection: ring.subject_key(connection, subject)
        )
        encoded = key_id.encode()
        if not _KEY_ID.fullmatch(encoded):
            raise StorageError("The subject's key id is not 32 hex digits.")
        header = MAGIC + encoded + secrets.token_bytes(SALT_BYTES)
        aad = _aad(header, name, self.purpose)
        await self._inner().save(_sealed(header, aad, key, chunks), name=name)

    async def reseal(self, name: str) -> bool:
        """Seal ``name`` again under this storage's purpose, if it was sealed without.

        For the files a project sealed before it gave its storage a purpose
        (since 3.1, user report U11): the file is opened without one and
        sealed again under it, keeping its name, under the key that sealed
        it, which is never made anew: a subject erased since has no key,
        and its file stays shredded. The file is read and sealed a segment
        at a time, never whole in memory nor written out opened, and
        replaced whole once sealed, or not at all. A file already sealed
        under the purpose is left as it is (False), so a job may run again
        over files it did. Nothing else should write the file meanwhile:
        what it wrote would be replaced with what this read.

        Raises:
            ValueError: The storage has no purpose to seal under.
            FileMissing: No file has the name.
            FileShredded: Its subject's key was destroyed.
            DecryptionFailed: It opens neither without the purpose nor under
                it (another purpose's, or no file a ``SealedStorage`` sealed).
        """
        if self.purpose is None:
            raise ValueError(
                "reseal seals a file under the storage's purpose: give the "
                "SealedStorage the purpose to bind its files to."
            )
        file, header, key = await self._sealed(name)
        unbound = _aad(header, name, None)
        opened = _SealedFile(name, _opened_size(file.size), file, header, key, unbound)
        try:
            try:
                first = await opened.read(SEGMENT)
            except DecryptionFailed:
                bound = await self.open(name)
                try:
                    await bound.read(1)  # DecryptionFailed unless bound already.
                finally:
                    await bound.close()
                return False

            async def opening() -> AsyncIterator[bytes]:
                yield first
                while chunk := await opened.read(SEGMENT):
                    yield chunk

            sealed = header[: len(MAGIC) + KEY_ID_DIGITS] + secrets.token_bytes(
                SALT_BYTES
            )
            aad = _aad(sealed, name, self.purpose)
            await self._inner().save(_sealed(sealed, aad, key, opening()), name=name)
        finally:
            await opened.close()
        return True

    async def _open(self, name: str) -> StoredFile:
        """Open ``name`` and the key that sealed it.

        Raises:
            FileMissing: No file has the name.
            FileShredded: Its subject's key was destroyed.
            DecryptionFailed: It is no file a ``SealedStorage`` sealed.
        """
        file, header, key = await self._sealed(name)
        aad = _aad(header, name, self.purpose)
        return _SealedFile(name, _opened_size(file.size), file, header, key, aad)

    async def _sealed(self, name: str) -> tuple[StoredFile, bytes, bytes]:
        """The stored file ``name``, past its header, the header, and its key.

        Raises:
            FileMissing: No file has the name.
            FileShredded: Its subject's key was destroyed.
            DecryptionFailed: It is no file a ``SealedStorage`` sealed.
        """
        file = await self._inner().open(name)
        try:
            header = await _exactly(file, HEADER_BYTES)
            key_id = header[len(MAGIC) : len(MAGIC) + KEY_ID_DIGITS]
            if len(header) < HEADER_BYTES or not header.startswith(MAGIC):
                raise DecryptionFailed("The file is not one a SealedStorage sealed.")
            if not _KEY_ID.fullmatch(key_id):
                raise DecryptionFailed("The file is not one a SealedStorage sealed.")
            wanted = key_id.decode()
            keys = await self._keys(
                lambda ring, connection: ring.subject_keys_by_id(connection, [wanted])
            )
            key = keys.get(wanted)
            if key is None:
                raise FileShredded
        except BaseException:
            await file.close()
            raise
        return file, header, key

    async def _delete(self, name: str) -> bool:
        """Delete ``name`` from the storage."""
        return await self._inner().delete(name)

    async def _exists(self, name: str) -> bool:
        """Whether the storage has ``name``."""
        return await self._inner().exists(name)

    async def _size(self, name: str) -> int:
        """The size of the file ``name`` once opened, from its size sealed."""
        return _opened_size(await self._inner().size(name))

    def _inner(self) -> Storage:
        """The storage the sealed files are kept in."""
        if isinstance(self.storage, Storage):
            return self.storage
        from domainkit.storage.handler import storages

        return storages[self.storage]

    async def _keys[T](self, work: "Callable[[Keyring, Connection], T]") -> T:
        """``work`` with the key ring, on ``connection`` or a transaction of its own."""
        from domainkit.keys.ring import keyring

        ring = keyring()
        if self.connection is not None:
            return await self.connection.run_sync(lambda sync: work(ring, sync))
        from domainkit.db import connections

        async with connections.engine(self.database).begin() as connection:
            return await connection.run_sync(lambda sync: work(ring, sync))


class _SealedFile(StoredFile):
    """A sealed file, opened a segment at a time as it is read."""

    def __init__(
        self,
        name: str,
        size: int,
        file: StoredFile,
        header: bytes,
        key: bytes,
        aad: bytes,
    ) -> None:
        """Read ``file`` past its ``header``, opened with ``key`` and ``aad``."""
        super().__init__(name, size)
        self._file = file
        self._cipher = _cipher(key, header)
        self._aad = aad
        self._sealed = bytearray()
        self._opened = bytearray()
        self._number = 0
        self._ended = False

    async def read(self, size: int = -1) -> bytes:
        """Up to ``size`` more bytes, opened (the rest if negative).

        Raises:
            DecryptionFailed: A segment was changed, dropped or moved, or
                the file was cut short.
        """
        while not self._ended and (size < 0 or len(self._opened) < size):
            await self._next()
        if size < 0:
            size = len(self._opened)
        taken = bytes(self._opened[:size])
        del self._opened[:size]
        return taken

    async def close(self) -> None:
        """Close the stored file."""
        await self._file.close()

    async def _next(self) -> None:
        """Open the next segment: the last once nothing follows it."""
        while len(self._sealed) <= SEALED_SEGMENT:
            chunk = await self._file.read(SEALED_SEGMENT + 1 - len(self._sealed))
            if not chunk:
                break
            self._sealed += chunk
        last = len(self._sealed) <= SEALED_SEGMENT
        segment = bytes(self._sealed[:SEALED_SEGMENT])
        del self._sealed[:SEALED_SEGMENT]
        self._opened += _open_segment(
            self._cipher, self._number, segment, self._aad, last=last
        )
        self._number += 1
        self._ended = last


def _aad(header: bytes, name: str, purpose: bytes | None) -> bytes:
    """What each segment's tag covers: the header, the name, and the purpose.

    A name holds no NUL (``check_name``), so the purpose that follows one,
    with its length, is never read as part of the name. Without a purpose,
    2.11's: the header and the name.
    """
    aad = header + name.encode()
    if purpose is None:
        return aad
    return aad + b"\x00purpose" + len(purpose).to_bytes(4, "big") + purpose


async def _sealed(
    header: bytes, aad: bytes, key: bytes, chunks: AsyncIterator[bytes]
) -> AsyncIterator[bytes]:
    """``header``, then ``chunks`` sealed a segment at a time, the last marked so."""
    cipher = _cipher(key, header)
    yield header
    pending = bytearray()
    number = 0
    async for chunk in chunks:
        pending += chunk
        while len(pending) > SEGMENT:
            yield _seal_segment(
                cipher, number, bytes(pending[:SEGMENT]), aad, last=False
            )
            del pending[:SEGMENT]
            number += 1
    yield _seal_segment(cipher, number, bytes(pending), aad, last=True)


def _cipher(key: bytes, header: bytes) -> "AESGCM":
    """AES-256-GCM under the file's key: the subject's, through the header's salt.

    The key ring that gave the subject's key needs ``cryptography`` too.
    """
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from domainkit.signing import hkdf

    return AESGCM(hkdf(key, info=_INFO + header))


def _nonce(number: int, *, last: bool) -> bytes:
    """A segment's nonce: 7 zero bytes, its number in 4, and 1 if it is the last.

    Raises:
        StorageError: The file has more segments than a nonce can number.
    """
    if number >= MAX_SEGMENTS:
        raise StorageError("The file is too large to seal: 256 TiB at most.")
    return bytes(7) + number.to_bytes(4, "big") + (b"\x01" if last else b"\x00")


def _seal_segment(
    cipher: "AESGCM",
    number: int,
    data: bytes,
    aad: bytes,
    *,
    last: bool,
) -> bytes:
    """``data`` sealed as segment ``number``."""
    return bytes(cipher.encrypt(_nonce(number, last=last), data, aad))


def _open_segment(
    cipher: "AESGCM",
    number: int,
    data: bytes,
    aad: bytes,
    *,
    last: bool,
) -> bytes:
    """Segment ``number`` opened.

    Raises:
        DecryptionFailed: It does not open as that segment.
    """
    from cryptography.exceptions import InvalidTag

    try:
        return bytes(cipher.decrypt(_nonce(number, last=last), data, aad))
    except (InvalidTag, ValueError):
        raise DecryptionFailed(
            "The sealed file does not open: it was changed, cut short, or moved "
            "from another name."
        ) from None


def _opened_size(sealed: int) -> int:
    """The size of a file once opened, from its size sealed."""
    body = sealed - HEADER_BYTES
    segments = max(1, -(-body // SEALED_SEGMENT))
    return max(0, body - segments * TAG_BYTES)


async def _exactly(file: StoredFile, size: int) -> bytes:
    """Up to ``size`` bytes of ``file``: fewer only at its end."""
    read = bytearray()
    while len(read) < size and (chunk := await file.read(size - len(read))):
        read += chunk
    return bytes(read)
