"""The data keys a process encrypts values with, and the envelope they make.

A ``Keyring`` holds the data keys (``KEYS.DATA_KEYS``: id to wrapped key),
unwrapped once through its ``KeyProvider``, and the id of the current one,
which seals new values; the others still open what they sealed, until
``manage.py keys reencrypt`` moves it to the current key. A value sealed
for a person (a subject) is sealed under that person's own key instead,
made on first use, stored wrapped under the current data key
(``SubjectKeyStore``), and destroyed when the person is erased: the
values it sealed can then never be opened again (crypto-shredding).

A sealed value is text::

    dk1:k.2026-10:<nonce and ciphertext, URL-safe base64>     # a data key
    dk1:s.<32 hex digits>:<nonce and ciphertext>             # a subject's key

``dk1`` is the format, then the key that sealed it; AES-256-GCM
authenticates both and the value's context (its table, column and row,
``domainkit.db.encrypted``), so a value moved to another row or column,
or claiming another key, does not open. See ADR 0119 and ADR 0120.

Opening never blocks on the network once the ring is loaded (``load()``,
at startup). A ring used before, inside SQLAlchemy's async session (whose
events run in a greenlet), loads itself there; a local provider's keys
load anywhere.
"""

import hashlib
import hmac
import secrets
import threading
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol
from weakref import WeakKeyDictionary

from sqlalchemy import Connection
from sqlalchemy.engine import Transaction

from domainkit.encryption import DecryptionFailed
from domainkit.exceptions import DomainkitError, ImproperlyConfigured
from domainkit.keys import (
    DATA_KEY_BYTES,
    NONCE_BYTES,
    KeyProvider,
    LocalKeyProvider,
    _aesgcm,
    _b64,
    _unb64,
)
from domainkit.signing import hkdf

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncConnection

__all__ = [
    "Keyring",
    "KeysNotLoaded",
    "StoredSubjectKey",
    "SubjectErased",
    "SubjectKeyStore",
    "digest_matches",
    "keyed_digest",
    "keyring",
    "use_keyring",
]

FORMAT: Final = "dk1"
"""The envelope's format: AES-256-GCM, a 96-bit nonce, the key named."""
DATA: Final = "k"
"""Sealed under a data key (``dk1:k.<id>:``)."""
SUBJECT: Final = "s"
"""Sealed under a subject's key (``dk1:s.<id>:``)."""
INDEX_DIGITS: Final = 32
"""Hex digits of the HMAC kept in a blind index (128 bits)."""
_SUBJECT_AAD: Final = b"dk1.subject\x00"
_INDEX_INFO: Final = b"domainkit:keys.blind-index"
_INDEX_AAD: Final = b"dk1.index\x00"
_DIGEST_CONTEXT: Final = b"\x00dk1.digest\x00"
"""Starts a keyed digest's context: no column's blind index has one so."""


class KeysNotLoaded(ImproperlyConfigured):
    """The ring's keys are not unwrapped, and cannot be here: ``await ring.load()``."""


class SubjectErased(DomainkitError):
    """A value was to be sealed for a subject whose keys an erasure destroyed.

    Nothing is sealed, and no key is made for them: a new key would hold
    what was written about them after they were erased, readable for good
    and destroyed by no erasure (since 3.1, user report N2). ``subject``
    names them. ``domainkit keys lift`` lets a subject have a key again.
    """

    def __init__(self, subject: str) -> None:
        """Name the subject."""
        super().__init__(
            "This subject's keys were destroyed by an erasure: nothing is "
            "sealed for them, and no key is made (domainkit keys lift)."
        )
        self.subject = subject


@dataclass(frozen=True, slots=True, repr=False)
class StoredSubjectKey:
    """A subject's key as stored: wrapped under the data key ``wrapping_key``."""

    id: str
    subject: str
    wrapping_key: str
    wrapped: bytes

    def __repr__(self) -> str:
        """The ids, never the key."""
        return f"StoredSubjectKey(id={self.id!r}, wrapping_key={self.wrapping_key!r})"


class SubjectKeyStore(Protocol):
    """Where subjects' keys are kept, read on the transaction's own connection."""

    def find(self, connection: Connection, key_id: str) -> StoredSubjectKey | None:
        """The key ``key_id``; None once destroyed."""

    def find_many(
        self, connection: Connection, key_ids: Collection[str]
    ) -> list[StoredSubjectKey]:
        """The keys of ``key_ids`` still stored, read together (in few statements)."""

    def of_subject(
        self, connection: Connection, subject: str
    ) -> StoredSubjectKey | None:
        """The key of ``subject``, if it has one."""

    def add(self, connection: Connection, key: StoredSubjectKey) -> StoredSubjectKey:
        """Store ``key``, unless the subject has one: the one stored wins."""

    # Optional, since 3.1: ``erased(connection, subject) -> bool``, whether an
    # erasure destroyed the subject's keys; True refuses them a new key.


def sealed_key(text: str) -> tuple[str, str] | None:
    """The kind (``k`` or ``s``) and id of the key that sealed ``text``, if sealed."""
    form, _, rest = text.partition(":")
    reference, _, payload = rest.partition(":")
    kind, _, key_id = reference.partition(".")
    if form != FORMAT or kind not in {DATA, SUBJECT} or not key_id or not payload:
        return None
    return kind, key_id


_held: WeakKeyDictionary[Transaction, dict[str, tuple[str, str, bytes]]] = (
    WeakKeyDictionary()
)
"""Subjects' keys each open transaction read, by subject and by ``#<id>``:
the subject, the key's id, and the key.

Kept for the transaction only: a key destroyed elsewhere is never used by
a transaction that starts afterwards. Read and changed under ``_held_lock``.
"""
_held_lock: Final = threading.Lock()


class Keyring:
    """Data keys by id, the current one, and the subjects' keys (see the module)."""

    def __init__(
        self,
        provider: KeyProvider,
        data_keys: Mapping[str, str],
        current: str,
        *,
        known: Mapping[str, bytes] | None = None,
        alternates: Mapping[str, Sequence[bytes]] | None = None,
        subject_keys: SubjectKeyStore | None = None,
    ) -> None:
        """Seal under ``current``; open under any key of ``data_keys`` or ``known``.

        ``data_keys`` maps ids to keys wrapped by ``provider``; ``known``
        maps ids to keys already unwrapped (a development key).
        ``alternates`` gives older keys of the same ids, which open what they
        sealed but never seal: the development key under each of
        ``SECRET_KEY_FALLBACKS`` (SEC-15a-4). ``subject_keys`` keeps
        subjects' keys; without it, sealing for a subject is refused.

        Raises:
            ImproperlyConfigured: ``current`` is not one of the keys.
        """
        self.provider = provider
        self.data_keys = dict(data_keys)
        self.current = current
        self.subject_keys = subject_keys
        self._known = dict(known or {})
        self._alternates = {
            key: tuple(keys) for key, keys in (alternates or {}).items()
        }
        self._keys: dict[str, bytes] | None = None
        self._index_keys: dict[bytes, bytes] = {}
        """The blind index's key derived from each data key, by data key."""
        ids = {*self.data_keys, *self._known}
        if current not in ids:
            raise ImproperlyConfigured(
                f"The current data key {current!r} is not one of the ring's keys."
            )
        self.ids = (current, *sorted(ids - {current}))
        """Every data key's id, the current one first."""

    def __repr__(self) -> str:
        """The ids and the provider, never a key."""
        return (
            f"Keyring(current={self.current!r}, ids={self.ids!r}, "
            f"provider={self.provider!r})"
        )

    @property
    def loaded(self) -> bool:
        """Whether the data keys are unwrapped."""
        return self._keys is not None

    async def load(self) -> None:
        """Unwrap every data key through the provider, once.

        Raises:
            KeyProviderError: The provider could not unwrap one.
        """
        if self._keys is not None:
            return
        keys = dict(self._known)
        for key_id, wrapped in self.data_keys.items():
            keys[key_id] = _checked(key_id, await self.provider.unwrap(wrapped))
        self._keys = keys

    def _load_now(self) -> dict[str, bytes]:
        """Unwrap the data keys where this code runs, or say why it cannot.

        A local provider unwraps in the process; any other only inside
        SQLAlchemy's async session or connection, whose greenlet can wait
        on the provider's call.

        Raises:
            KeysNotLoaded: Neither applies.
        """
        provider = self.provider
        if isinstance(provider, LocalKeyProvider):
            keys = dict(self._known)
            for key_id, wrapped in self.data_keys.items():
                keys[key_id] = _checked(key_id, provider.unwrap_now(wrapped))
            self._keys = keys
            return keys
        from sqlalchemy.exc import MissingGreenlet
        from sqlalchemy.util import await_only

        loading = self.load()
        try:
            await_only(loading)
        except MissingGreenlet:
            loading.close()
            raise KeysNotLoaded(
                "The data keys are not unwrapped yet, and the key service cannot "
                "be called here: await the ring's load() first (startup does)."
            ) from None
        return self._keys or {}

    def data_key(self, key_id: str) -> bytes:
        """The data key ``key_id``, unwrapped.

        Raises:
            DecryptionFailed: The ring holds no key ``key_id``.
            KeysNotLoaded: The keys are not unwrapped, and cannot be here.
        """
        keys = self._keys if self._keys is not None else self._load_now()
        try:
            return keys[key_id]
        except KeyError:
            raise DecryptionFailed(
                f"The value was sealed under the data key {key_id!r}, which "
                "KEYS.DATA_KEYS no longer holds."
            ) from None

    def seal(
        self,
        plaintext: bytes,
        context: bytes,
        *,
        connection: Connection | None = None,
        subject: str | None = None,
    ) -> str:
        """``plaintext`` sealed for ``context``, under ``subject``'s key or the current.

        Raises:
            ImproperlyConfigured: A subject without a store or a connection.
        """
        if subject is None:
            return _seal(
                self.data_key(self.current), DATA, self.current, plaintext, context
            )
        key_id, key = self.subject_key(self._connection(connection), subject)
        return _seal(key, SUBJECT, key_id, plaintext, context)

    def open(
        self,
        text: str,
        context: bytes,
        *,
        connection: Connection | None = None,
        subject_keys: Mapping[str, bytes | None] | None = None,
    ) -> bytes | None:
        """The plaintext ``text`` sealed for ``context``; None if its subject key went.

        ``subject_keys`` are subjects' keys read already (``subject_keys_by_id``),
        by id: a value sealed under one of them is opened without a read.

        Raises:
            DecryptionFailed: It is not a sealed value, it was sealed for
                another context or changed, or its data key is not held.
        """
        found = sealed_key(text)
        if found is None:
            raise DecryptionFailed("The value is not one the key ring sealed.")
        kind, key_id = found
        if kind == DATA:
            keys = self._every(key_id)
        else:
            if subject_keys is not None and key_id in subject_keys:
                subject_key = subject_keys[key_id]
            else:
                subject_key = self._subject_key_by_id(
                    self._connection(connection), key_id
                )
            if subject_key is None:
                return None
            keys = (subject_key,)
        reference, payload = text.split(":", 2)[1:]
        try:
            data = _unb64(payload)
        except ValueError:
            data = b""
        opened = _decrypt(keys, data, _aad(reference, context))
        if opened is None:
            raise DecryptionFailed(
                "The value does not open here: it was sealed for another row or "
                "column, or changed."
            )
        return opened

    async def aseal(
        self,
        plaintext: bytes,
        context: bytes,
        *,
        connection: "AsyncConnection | None" = None,
        subject: str | None = None,
    ) -> str:
        """``seal`` from async code: a subject's key on ``connection`` (since 2.11).

        The key is read, or made, on the async connection's transaction,
        in SQLAlchemy's greenlet (``run_sync``), where the data keys load
        if they have not: the event loop never waits on a call that blocks.
        A value sealed under the current data key needs no connection.

        Raises:
            ImproperlyConfigured: A subject without a store or a connection.
        """
        if subject is None:
            await self.load()
            return self.seal(plaintext, context)
        if connection is None:
            raise ImproperlyConfigured(
                "A value sealed for a subject is sealed and opened on a connection."
            )
        return await connection.run_sync(
            lambda sync: self.seal(plaintext, context, connection=sync, subject=subject)
        )

    async def aopen(
        self,
        text: str,
        context: bytes,
        *,
        connection: "AsyncConnection | None" = None,
    ) -> bytes | None:
        """``open`` from async code: a subject's key on ``connection`` (since 2.11).

        None once the subject's key is destroyed.

        Raises:
            DecryptionFailed: As ``open``.
            ImproperlyConfigured: A value sealed for a subject, without a
                connection.
        """
        found = sealed_key(text)
        if found is None or found[0] == DATA or connection is None:
            await self.load()
            return self.open(text, context)
        return await connection.run_sync(
            lambda sync: self.open(text, context, connection=sync)
        )

    def _every(self, key_id: str) -> tuple[bytes, ...]:
        """The data key ``key_id``, then its alternates."""
        return (self.data_key(key_id), *self._alternates.get(key_id, ()))

    def blind_index(self, plaintext: bytes, context: bytes) -> str:
        """``plaintext``'s blind index under the current key: ``<id>:<hex>``."""
        return self._index(self.current, plaintext, context)

    def blind_indexes(self, plaintext: bytes, context: bytes) -> tuple[str, ...]:
        """``plaintext``'s blind index under each data key: what a lookup matches."""
        return tuple(
            self._index(key_id, plaintext, context, data_key)
            for key_id in self.ids
            for data_key in self._every(key_id)
        )

    def _index(
        self,
        key_id: str,
        plaintext: bytes,
        context: bytes,
        data_key: bytes | None = None,
    ) -> str:
        """HMAC-SHA256 under a key derived from data key ``key_id``, cut to 128 bits.

        The derived key is made once per data key and kept (PERF-33).
        """
        base = data_key or self.data_key(key_id)
        key = self._index_keys.get(base)
        if key is None:
            key = self._index_keys[base] = hkdf(base, info=_INDEX_INFO)
        digest = hmac.new(
            key, _INDEX_AAD + context + b"\x00" + plaintext, hashlib.sha256
        )
        return f"{key_id}:{digest.hexdigest()[:INDEX_DIGITS]}"

    def subject_key(self, connection: Connection, subject: str) -> tuple[str, bytes]:
        """The id and key of ``subject``, made and stored if it has none.

        A subject an erasure left without keys gets none (since 3.1, user
        report N2), when the store remembers erasures (``erased``).

        Raises:
            ImproperlyConfigured: The ring has no subject key store.
            SubjectErased: The subject's keys were destroyed by an erasure.
        """
        held = _kept(connection)
        if (kept := held.get(f"s:{subject}")) is not None:
            return kept[1], kept[2]
        store = self._store()
        stored = store.of_subject(connection, subject)
        if stored is None:
            erased = getattr(store, "erased", None)
            if erased is not None and erased(connection, subject):
                raise SubjectErased(subject)
            key = secrets.token_bytes(DATA_KEY_BYTES)
            made = self.wrap_subject_key(uuid.uuid4().hex, subject, key)
            stored = store.add(connection, made)
        key = self.unwrap_subject_key(stored)
        _hold(held, stored, key)
        return stored.id, key

    def _subject_key_by_id(self, connection: Connection, key_id: str) -> bytes | None:
        """Subject key ``key_id``, unwrapped; None once destroyed."""
        held = _kept(connection)
        if (kept := held.get(f"#{key_id}")) is not None:
            return kept[2]
        stored = self._store().find(connection, key_id)
        if stored is None:
            return None
        key = self.unwrap_subject_key(stored)
        _hold(held, stored, key)
        return key

    def subject_keys_by_id(
        self, connection: Connection, key_ids: Collection[str]
    ) -> dict[str, bytes | None]:
        """Subjects' keys ``key_ids``, unwrapped; None for those destroyed.

        Those the transaction holds are not read again; the others are read
        together, so a page of rows sealed for as many people costs one
        statement, not one each (PERF-22), and the transaction holds them
        from then on.
        """
        held = _kept(connection)
        found: dict[str, bytes | None] = {}
        missing: list[str] = []
        for key_id in dict.fromkeys(key_ids):
            kept = held.get(f"#{key_id}")
            if kept is None:
                missing.append(key_id)
            else:
                found[key_id] = kept[2]
        if missing:
            for stored in self._store().find_many(connection, missing):
                key = self.unwrap_subject_key(stored)
                _hold(held, stored, key)
                found[stored.id] = key
            for key_id in missing:
                found.setdefault(key_id, None)
        return found

    def wrap_subject_key(
        self, key_id: str, subject: str, key: bytes
    ) -> StoredSubjectKey:
        """``key`` of ``subject``, wrapped under the current data key."""
        nonce = secrets.token_bytes(NONCE_BYTES)
        aad = _subject_aad(key_id, subject)
        wrapped = _aesgcm()(self.data_key(self.current)).encrypt(nonce, key, aad)
        return StoredSubjectKey(key_id, subject, self.current, nonce + wrapped)

    def unwrap_subject_key(self, stored: StoredSubjectKey) -> bytes:
        """The key ``stored`` holds.

        Raises:
            DecryptionFailed: It was changed, or its data key is not held.
        """
        key = _decrypt(
            self._every(stored.wrapping_key),
            stored.wrapped,
            _subject_aad(stored.id, stored.subject),
        )
        if key is None:
            raise DecryptionFailed(f"The key of subject key {stored.id} was changed.")
        return key

    def _store(self) -> SubjectKeyStore:
        """The subject key store.

        Raises:
            ImproperlyConfigured: There is none.
        """
        if self.subject_keys is None:
            raise ImproperlyConfigured(
                "Values sealed for a subject need a store of subjects' keys: "
                "install domainkit.contrib.keys."
            )
        return self.subject_keys

    @staticmethod
    def _connection(connection: Connection | None) -> Connection:
        """``connection``; subjects' keys are read on the writer's own.

        Raises:
            ImproperlyConfigured: None was given.
        """
        if connection is None:
            raise ImproperlyConfigured(
                "A value sealed for a subject is sealed and opened on a connection."
            )
        return connection


_ring: Keyring | Callable[[], Keyring] | None = None
"""The process's ring, or what gives it, which ``domainkit.contrib.keys`` sets up."""


def use_keyring(ring: Keyring | Callable[[], Keyring] | None) -> None:
    """Seal and open with ``ring`` from now on; None forgets the ring.

    ``ring`` may be a function that returns the ring to use each time it
    is asked: ``domainkit.contrib.keys`` gives one that follows the
    settings (TEST-15).
    """
    global _ring
    _ring = ring


def keyring() -> Keyring:
    """The process's ring.

    Raises:
        ImproperlyConfigured: None is set up: ``domainkit.contrib.keys`` is
            not installed.
    """
    if _ring is None:
        raise ImproperlyConfigured(
            "Encrypted fields need keys: install domainkit.contrib.keys, which "
            "reads them from KEYS (docs/contrib/keys.md)."
        )
    return _ring if isinstance(_ring, Keyring) else _ring()


def keyed_digest(value: str | bytes, purpose: str) -> str:
    """A keyed digest of ``value`` for ``purpose``, for an event to carry (since 2.11).

    A plain SHA-256 of a short value (a date, a mobile number, an amount)
    is reversed by trying every candidate, and an audit trail keeps it for
    good. This is HMAC-SHA256 under a key derived from the ring's current
    data key, as a blind index is, cut to 128 bits: ``<data key id>:<32 hex
    digits>``. Without the data keys, no candidate can be tried. The same
    value and ``purpose`` give the same digest under one data key, and
    another under another ``purpose``. A domain's model imports no key:
    its application layer computes the digest and hands it to the event.
    Check a value against one with ``digest_matches``, which reads every
    data key's, so a digest made before a rotation still matches.

    Raises:
        ValueError: ``purpose`` is empty, or holds a NUL.
        KeysNotLoaded: The data keys are not unwrapped, and cannot be here.
    """
    return keyring().blind_index(_digested(value), _purpose(purpose))


def digest_matches(value: str | bytes, purpose: str, digest: str) -> bool:
    """Whether ``digest`` is ``keyed_digest(value, purpose)`` under one of the keys.

    Each data key's digest is compared in constant time (since 2.11).

    Raises:
        ValueError: ``purpose`` is empty, or holds a NUL.
        KeysNotLoaded: The data keys are not unwrapped, and cannot be here.
    """
    found = False
    for candidate in keyring().blind_indexes(_digested(value), _purpose(purpose)):
        found |= hmac.compare_digest(candidate.encode(), digest.encode())
    return found


def _digested(value: str | bytes) -> bytes:
    """``value`` as bytes: text in UTF-8."""
    return value.encode() if isinstance(value, str) else bytes(value)


def _purpose(purpose: str) -> bytes:
    """A keyed digest's context, for ``purpose``.

    Raises:
        ValueError: ``purpose`` is empty, or holds a NUL: the byte that ends
            it, so no purpose and value run into another's.
    """
    if not purpose:
        raise ValueError("A keyed digest names its purpose: a non-empty string.")
    if "\x00" in purpose:
        raise ValueError("A keyed digest's purpose holds no NUL character.")
    return _DIGEST_CONTEXT + purpose.encode()


def forget_held(subjects: Collection[str]) -> None:
    """Drop the keys of ``subjects`` from every open transaction of this process."""
    with _held_lock:
        for held in _held.values():
            for name in [
                name for name, (subject, _, _) in held.items() if subject in subjects
            ]:
                del held[name]


def _kept(connection: Connection) -> dict[str, tuple[str, str, bytes]]:
    """The subjects' keys the connection's transaction holds (none without one)."""
    transaction = connection.get_transaction()
    if transaction is None:
        return {}
    with _held_lock:
        return _held.setdefault(transaction, {})


def _hold(
    held: dict[str, tuple[str, str, bytes]], stored: StoredSubjectKey, key: bytes
) -> None:
    """Keep ``key`` in ``held``, by its subject and by its id.

    Apart (``s:`` and ``#``): a subject whose text is ``#`` and another
    key's id never names that key.
    """
    with _held_lock:
        entry = (stored.subject, stored.id, key)
        held[f"s:{stored.subject}"] = held[f"#{stored.id}"] = entry


def _checked(key_id: str, key: bytes) -> bytes:
    """``key``, if it is 32 bytes.

    Raises:
        ImproperlyConfigured: It is not.
    """
    if len(key) != DATA_KEY_BYTES:
        raise ImproperlyConfigured(
            f"KEYS.DATA_KEYS[{key_id!r}] unwraps to {len(key)} bytes, not 32."
        )
    return key


def _decrypt(keys: Sequence[bytes], data: bytes, aad: bytes) -> bytes | None:
    """``data`` (nonce, then ciphertext) opened by the first of ``keys`` that can."""
    from cryptography.exceptions import InvalidTag

    for key in keys:
        try:
            return bytes(
                _aesgcm()(key).decrypt(data[:NONCE_BYTES], data[NONCE_BYTES:], aad)
            )
        except (InvalidTag, ValueError):
            continue
    return None


def _aad(reference: str, context: bytes) -> bytes:
    """What a sealed value's tag also covers: the format, the key, the context."""
    return f"{FORMAT}\x00{reference}\x00".encode() + context


def _subject_aad(key_id: str, subject: str) -> bytes:
    """What a wrapped subject key's tag also covers: its id and subject."""
    return _SUBJECT_AAD + f"{key_id}\x00{subject}".encode("utf-8", "surrogatepass")


def _seal(key: bytes, kind: str, key_id: str, plaintext: bytes, context: bytes) -> str:
    """``plaintext`` under ``key``, for ``context``: ``dk1:<kind>.<id>:<payload>``."""
    reference = f"{kind}.{key_id}"
    nonce = secrets.token_bytes(NONCE_BYTES)
    sealed = _aesgcm()(key).encrypt(nonce, plaintext, _aad(reference, context))
    return f"{FORMAT}:{reference}:{_b64(nonce + sealed)}"
