"""``keys``: make, rewrap, count and move data keys; lift an erasure."""

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager

from domainkit import clock
from domainkit.apps import registry
from domainkit.contrib.keys import KeysSettings, key_status, reencrypt
from domainkit.contrib.keys.operations import BATCH_SIZE, lift_erasure, provider_for
from domainkit.contrib.keys.settings import KEY_ID_PATTERN
from domainkit.keys import KeyProviderError
from domainkit.keys.ring import keyring
from domainkit.management import ActionCommand, CommandError, action, option


class Command(ActionCommand):
    """Manage the data keys of ``KEYS`` and what they seal."""

    help = (
        "Make a data key (generate), wrap DATA_KEYS under the KEK's newest "
        "version (rewrap), count what each key seals (status), or seal "
        "everything under CURRENT_KEY (reencrypt), or let an erased subject "
        "have a key again (lift)."
    )
    operator_actions = True
    """A re-encryption is audited as the operator who ran it."""

    @action(
        help="make a data key, wrapped",
        options=[
            option(
                "--id",
                dest="key_id",
                help="its id in DATA_KEYS (default: today's date)",
            )
        ],
    )
    async def generate(self, *, key_id: str | None = None) -> None:
        """Print a new data key, wrapped, as a ``DATA_KEYS`` entry."""
        with _provider_errors():
            await self._generate(key_id or clock.today().isoformat())

    @action(help="print DATA_KEYS wrapped under the KEK's newest version")
    async def rewrap(self) -> None:
        """Print ``DATA_KEYS`` wrapped under the KEK's newest version."""
        with _provider_errors():
            await self._rewrap()

    @action(
        help="count what each key seals",
        options=[
            option(
                "--check",
                action="store_true",
                help="fail while anything is sealed under a retired key (keys.W001)",
            )
        ],
    )
    async def status(self, *, check: bool = False) -> None:
        """Count what each key seals."""
        with _provider_errors():
            await self._status(check=check)

    @action(
        help="seal everything still under a retired key again",
        options=[
            option(
                "--batch-size",
                type=int,
                default=BATCH_SIZE,
                help=f"rows per transaction (default: {BATCH_SIZE})",
            )
        ],
    )
    async def reencrypt(self, *, batch_size: int = BATCH_SIZE) -> None:
        """Seal everything still under a retired key again."""
        with _provider_errors():
            await self._reencrypt(batch_size)

    @action(
        help="let a subject an erasure destroyed the keys of have a key again",
        options=[option("subject", help="the subject's id, as its values name it")],
    )
    async def lift(self, *, subject: str) -> None:
        """Forget ``subject``'s erasure, so values can be sealed for them again.

        What their erasure shredded stays unreadable (since 3.1, user report N2).
        """
        async with self.recorded("keys_lift", subject=subject):
            lifted = await lift_erasure(subject)
        if lifted:
            self.write(
                "The subject can have a key again; what their erasure "
                "shredded stays unreadable."
            )
        else:
            self.write("No erasure of this subject is remembered: nothing to lift.")

    async def _generate(self, key_id: str) -> None:
        """Print a new data key, wrapped, as a ``DATA_KEYS`` entry."""
        if not re.fullmatch(KEY_ID_PATTERN, key_id):
            raise CommandError(
                "A key's id is 1 to 32 letters, digits, '_' and '-', such as 2026-10."
            )
        config = registry.settings(KeysSettings)
        ids: tuple[str, ...] = ()
        if config.missing_keys:  # The first key: there is no ring yet.
            provider = provider_for(config)
        else:
            ring = keyring()
            provider, ids = ring.provider, ring.ids
        if key_id in ids:
            raise CommandError(
                f"DATA_KEYS already holds {key_id!r}; choose another id."
            )
        made = await provider.generate_data_key()
        self.write(json.dumps({key_id: made.wrapped}))
        self.write(
            f"Add it to KEYS['DATA_KEYS'] in every process, then set "
            f"KEYS['CURRENT_KEY'] = {key_id!r} and run 'manage.py keys reencrypt'."
        )

    async def _rewrap(self) -> None:
        """Print ``DATA_KEYS``, each wrapped again by the provider."""
        config = registry.settings(KeysSettings)
        provider = keyring().provider
        again = {
            key_id: await provider.rewrap(wrapped)
            for key_id, wrapped in config.DATA_KEYS.items()
        }
        self.write(json.dumps(again, indent=2))
        self.write("Replace KEYS['DATA_KEYS'] with these: the data keys are the same.")

    async def _status(self, *, check: bool) -> None:
        """Print what each key seals; ``check`` fails while a retired key still does."""
        ring = keyring()
        await ring.load()
        status = await key_status(ring)
        retired = ", ".join(status.retired) or "none"
        self.write(f"Current key: {status.current}; retired: {retired}.")
        for column in status.columns:
            counts = ", ".join(
                f"{key}: {count}" for key, count in column.by_key.items()
            )
            line = (
                f"{column.database} {column.table}.{column.column}: {counts}; "
                f"subjects' keys: {column.subjects}"
            )
            if column.other:
                line += f"; under no key held: {column.other}"
            if column.stale_indexes:
                line += f"; indexes to remake: {column.stale_indexes}"
            self.write(line)
        for database, wrapped in status.subject_keys.items():
            listed = ", ".join(
                f"{key}: {count}" for key, count in sorted(wrapped.items())
            )
            self.write(f"{database} subjects' keys wrapped under {listed or 'none'}")
        if check and status.on_retired:
            raise CommandError(
                f"keys.W001: {status.on_retired} value(s), index(es), or subject "
                "key(s) are still under a retired key; run 'manage.py keys reencrypt'."
            )

    async def _reencrypt(self, batch_size: int) -> None:
        """Move everything to the current key, recorded as the operator's action."""
        if batch_size < 1:
            raise CommandError("--batch-size must be at least 1.")
        ring = keyring()
        await ring.load()
        async with self.recorded("keys_reencrypt", current=ring.current) as details:
            done = await reencrypt(ring, batch_size=batch_size)
            details.update(
                values=done.values,
                indexes=done.indexes,
                subject_keys=done.subject_keys,
                failed=done.failed,
            )
        self.write(
            f"Sealed {done.values} value(s) again, remade {done.indexes} blind "
            f"index(es), and wrapped {done.subject_keys} subject key(s) under "
            f"{ring.current}."
        )
        if done.failed:
            raise CommandError(
                f"{done.failed} value(s) did not open: tampered, or sealed under a "
                "key the ring no longer holds. They were left as they are."
            )


@contextmanager
def _provider_errors() -> Iterator[None]:
    """Report a key provider's refusal as the command's error.

    Raises:
        CommandError: The provider refused.
    """
    try:
        yield
    except KeyProviderError as exc:
        raise CommandError(str(exc)) from None
