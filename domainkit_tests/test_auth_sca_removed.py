"""3.0 removed ``auth.sca`` (ADR 0144's 2026-12-24 amendment).

What is left is how its leftovers are met: ``AUTH["SCA"]`` set is refused,
naming the fix, and the revision that drops its table goes to the
database that keeps auth's tables, wherever ``auth`` is routed. The
routes and the phone's side are tested with them
(``test_auth_account_router``, ``test_ciba_step_up``).
"""

import io
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import inspect, text

from domainkit import setup
from domainkit.apps import registry
from domainkit.conf import override_settings
from domainkit.contrib.auth.settings import AuthSettings
from domainkit.db import connections, migrations
from domainkit.db.routing import router
from domainkit.management import call_command
from domainkit.management.base import run_async
from domainkit_tests.conftest import ALPHA, AUTH, CONTENTTYPES, FAST_HASHER, SHOP


def test_auth_sca_set_is_refused_naming_the_fix() -> None:
    """Left in the settings, it fails as they load, as 2.0's removed keys do."""
    with pytest.raises(ValidationError) as refused:
        AuthSettings.model_validate({"SCA": {"TTL": 300}})

    message = str(refused.value)
    assert "AUTH.SCA was removed in 3.0 with auth.sca" in message
    assert "Move from auth.sca to action authorizations" in message
    assert AuthSettings.model_validate({}).AUTHORIZATIONS.TTL.total_seconds() == 300


def test_its_table_is_dropped_where_auth_keeps_its_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``REMOVED_TABLES`` names it auth's: only auth's database drops it."""
    routed = {("auth", "accounts"), (None, "default")}
    monkeypatch.setattr(
        router,
        "holds_tables",
        lambda label, target: (label, target) in routed,
    )

    def dropped(name: str, target: str) -> bool:
        return migrations.include_object(None, name, "table", True, None, target=target)

    assert migrations.REMOVED_TABLES == {"domainkit_sca_challenges": "auth"}
    assert dropped("domainkit_sca_challenges", "accounts")
    assert not dropped("domainkit_sca_challenges", "default")
    assert dropped("a_leftover_of_no_app", "default")  # Untagged: default's, as before.
    assert not dropped("a_leftover_of_no_app", "accounts")


def test_makemigrations_drops_the_table_a_2x_project_has(
    database_url: str, tmp_path: Path
) -> None:
    """A database migrated on 2.x keeps the table until the next revision drops it."""
    registry.clear()
    with override_settings(
        INSTALLED_DOMAINS=[CONTENTTYPES, AUTH, SHOP, ALPHA],
        DATABASES={"default": {"URL": database_url}},
        MIGRATIONS_DIR=tmp_path / "migrations",
        AUTH={"PASSWORD_HASHERS": [FAST_HASHER]},
    ):
        setup()
        call_command("makemigrations", "-m", "initial", stdout=io.StringIO())
        call_command("migrate", stdout=io.StringIO())
        run_async(_add_the_2x_table())
        call_command("makemigrations", "-m", "after 3.0", stdout=io.StringIO())

        [revision] = [
            path.read_text(encoding="utf-8")
            for path in (tmp_path / "migrations").rglob("*after_3_0*.py")
        ]
        call_command("migrate", stdout=io.StringIO())
        left = run_async(_tables())
    registry.clear()

    assert 'op.drop_table("domainkit_sca_challenges")' in revision
    assert "domainkit_sca_challenges" not in left
    assert "domainkit_authorizations" in left


async def _add_the_2x_table() -> None:
    """The table 2.x made, as a project migrated on it has it."""
    async with connections.engine().begin() as connection:
        await connection.execute(
            text("CREATE TABLE domainkit_sca_challenges (id CHAR(32) PRIMARY KEY)")
        )


async def _tables() -> set[str]:
    """The tables of the default database."""
    async with connections.engine().begin() as connection:
        return set(
            await connection.run_sync(lambda sync: inspect(sync).get_table_names())
        )
