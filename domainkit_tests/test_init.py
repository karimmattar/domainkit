"""``init`` and the ``domainkit`` program: a new project that works at once."""

import io
import json
import os
import re
import runpy
import shlex
import sqlite3
import subprocess
import sys
import tomllib
from importlib.metadata import entry_points
from importlib.util import find_spec
from pathlib import Path

import pytest
import yaml
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

import domainkit
from domainkit.contrib.auth.settings import AuthSettings
from domainkit.management import (
    CommandError,
    call_command,
    execute_from_command_line,
)
from domainkit.management.commands.init import (
    EXTRAS,
    TEMPLATE_DIR,
    docs_url,
    requirement,
)
from domainkit.utils import formatting
from domainkit_tests.test_sec12c_2_image_bakes_env_file import ignored

CHECKED = "System check identified no issues. Domains: messaging, contenttypes, auth.\n"
REDIS_URL = "rediss://:s3cret@cache.internal:6380/0"
"""The shared cache of the production settings: TLS, and a password."""
PROJECT_FILES = {
    ".dockerignore",
    ".env",
    ".github/dependabot.yml",
    ".github/workflows/ci.yml",
    ".gitignore",
    "Dockerfile",
    "manage.py",
    "pyproject.toml",
    "src/config/__init__.py",
    "src/config/asgi.py",
    "src/config/settings/__init__.py",
    "src/config/settings/base.py",
    "src/config/settings/local.py",
    "src/config/settings/production.py",
    "src/config/settings/test.py",
    "src/config/urls.py",
    "src/domains/__init__.py",
    "tests/__init__.py",
    "tests/test_health.py",
}


def init(*args: str) -> str:
    """Run ``init`` and return what it printed."""
    output = io.StringIO()
    call_command("init", *args, stdout=output)
    return output.getvalue()


def run(
    cwd: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run ``python *args`` in ``cwd`` as a user would: no test settings.

    Nor mutmut's: under its stats run the child would look for mutmut's
    settings in the project, and fail.
    """
    clean = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("DOMAINKIT_", "BILLING_API_"))
        and name != "MUTANT_UNDER_TEST"
    }
    return subprocess.run(  # noqa: S603 - the test interpreter and generated files.
        [sys.executable, *args],
        cwd=cwd,
        env={**clean, **(env or {})},
        capture_output=True,
        text=True,
        check=False,
    )


def test_init_creates_a_project_that_passes_check_and_its_tests(
    tmp_path: Path,
) -> None:
    """The generated project needs no edits: check passes, and so do its tests."""
    project = tmp_path / "billing"

    output = init("billingAPI", str(project))

    assert output == (
        f"Created billingAPI in {project}.\n"
        "Next steps:\n"
        f"  cd {project.relative_to(Path.cwd(), walk_up=True)}\n"
        '  pip install "domainkit[postgres,redis,sqlite,uvicorn,testing]"'
        "   # or: uv sync, for both\n"
        "  pip install --group dev   # ruff formats what the generators write\n"
        "  python manage.py check\n"
        '  python manage.py makemigrations -m "auth"\n'
        "  python manage.py migrate\n"
        "  python manage.py createsuperuser\n"
        "  python manage.py startdomain <name>\n"
        "  pytest\n"
    )
    files = {
        path.relative_to(project).as_posix()
        for path in project.rglob("*")
        if path.is_file()
    }
    assert files == PROJECT_FILES
    assert not [
        path
        for path in project.rglob("*")
        if path.is_file() and "{{" in path.read_text(encoding="utf-8")
    ]
    env_file = (project / ".env").read_text(encoding="utf-8")
    assert "BILLING_API_SETTINGS_MODULE=config.settings.local" in env_file
    pyproject = (project / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "billingAPI"' in pyproject

    # From outside the project: manage.py finds its own pyproject.toml and .env.
    checked = run(tmp_path, str(project / "manage.py"), "check")
    assert checked.stdout == CHECKED
    tested = run(project, "-m", "pytest", "-q", "-p", "no:cacheprovider")
    assert tested.returncode == 0, tested.stdout + tested.stderr
    assert "3 passed" in tested.stdout


def test_generated_code_never_blocks_the_event_loop(tmp_path: Path) -> None:
    """Ruff's ASYNC rules are on, and generated routes need no thread pool."""
    project = tmp_path / "billing"
    init("billingAPI", str(project))
    started = run(
        project,
        "manage.py",
        "startdomain",
        "invoices",
        "--aggregate",
        "Invoice",
        "--layered",
    )
    assert started.returncode == 0, started.stderr
    smaller = run(project, "manage.py", "startdomain", "notes", "--minimal")
    assert smaller.returncode == 0, smaller.stderr

    linted = run(project, "-m", "ruff", "check", "--no-cache", ".")
    checked = run(project, "manage.py", "check")

    pyproject = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["tool"]["ruff"]["lint"]["extend-select"] == ["ASYNC"]
    assert linted.returncode == 0, linted.stdout + linted.stderr
    assert checked.stdout == (
        "System check identified no issues. "
        "Domains: messaging, contenttypes, auth, invoices, notes.\n"
    )


@pytest.mark.parametrize("name", ["billingAPI", "ledger.payments-and-settlements_API"])
def test_a_new_project_passes_its_own_ruff_as_written(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without ruff where init runs, the project still passes its own ruff.

    init runs before the project's environment exists, so nothing formats
    what it writes: the templates are sorted and formatted as the project's
    configuration wants (``domainkit`` is a third-party package there).
    """
    monkeypatch.setattr(
        formatting,
        "find_spec",
        lambda module: None if module == "ruff" else find_spec(module),
    )
    project = tmp_path / "project"
    init(name, str(project))

    linted = run(project, "-m", "ruff", "check", "--no-cache", ".")
    formatted = run(project, "-m", "ruff", "format", "--check", "--no-cache", ".")

    assert linted.returncode == 0, linted.stdout + linted.stderr
    assert formatted.returncode == 0, formatted.stdout + formatted.stderr
    assert "already formatted" in formatted.stdout


def test_projects_get_the_ruff_the_templates_are_checked_with() -> None:
    """The project's dev group installs ruff, in domainkit's own tested range."""
    template = (TEMPLATE_DIR / "pyproject.toml-tpl").read_text(encoding="utf-8")
    framework = Path(__file__).parents[1] / "pyproject.toml"

    def ruff_in(requirements: list[str]) -> SpecifierSet:
        (found,) = [
            Requirement(each.replace(" (", "").replace(")", ""))
            for each in requirements
            if each.startswith("ruff")
        ]
        return found.specifier

    project_dev = tomllib.loads(template)["dependency-groups"]["dev"]
    own = tomllib.loads(framework.read_text(encoding="utf-8"))
    own_dev = own["dependency-groups"]["dev"]
    assert ruff_in(project_dev) == ruff_in(own_dev)
    assert "domainkit[testing]" in project_dev
    # The workflow's audit, in the range domainkit's own CI audits with.
    own_audit = next(each for each in own_dev if each.startswith("pip-audit"))
    assert "pip-audit>=2.9.0,<3" in project_dev
    assert own_audit == "pip-audit (>=2.9.0,<3.0.0)"


def test_production_settings_come_from_the_environment(tmp_path: Path) -> None:
    """Production starts only with its hosts, database, Redis, and proxies set."""
    project = tmp_path / "billing"
    init("billingAPI", str(project))
    production = {
        "BILLING_API_SETTINGS_MODULE": "config.settings.production",
        "BILLING_API_ALLOWED_HOSTS": "api.example.com",
        "BILLING_API_TRUSTED_PROXIES": "10.0.0.0/8, fd00::/8",
        "BILLING_API_SECRET_KEY": "s3cret-" * 8,
        "BILLING_API_REDIS_URL": REDIS_URL,
    }
    database = {"BILLING_API_DATABASE_URL": "postgresql+asyncpg://app@db/billing"}

    missing = run(project, "manage.py", "check", env=production)
    no_proxies = {**production, **database}
    del no_proxies["BILLING_API_TRUSTED_PROXIES"]
    without_proxies = run(project, "manage.py", "check", env=no_proxies)
    direct = {**no_proxies, "BILLING_API_TRUSTED_PROXIES": ""}
    directly = run(project, "manage.py", "check", env=direct)
    ready = run(project, "manage.py", "check", env={**production, **database})
    no_key = {**production, **database}
    del no_key["BILLING_API_SECRET_KEY"]
    without_key = run(project, "manage.py", "check", env=no_key)
    weak_key = {**no_key, "BILLING_API_SECRET_KEY": "domainkit-insecure-" * 3}
    with_weak_key = run(project, "manage.py", "check", env=weak_key)
    no_redis = {**production, **database}
    del no_redis["BILLING_API_REDIS_URL"]
    without_redis = run(project, "manage.py", "check", env=no_redis)
    quiet = run(
        project / "src",
        "-c",
        "from config.settings.production import LOGGING as L; "
        "print(L['loggers']['httpx2']['level'], L['loggers']['httpcore2']['level'])",
        env={**production, **database},
    )

    assert missing.returncode == 1
    assert "Set the BILLING_API_DATABASE_URL environment variable." in missing.stderr
    assert without_proxies.returncode == 1
    assert "Set the BILLING_API_TRUSTED_PROXIES" in without_proxies.stderr
    # Empty: callers connect directly, and check says what that means.
    assert directly.returncode == 0
    assert "security.W004" in warned(directly.stdout)
    # Docs are off, HSTS is on, and callers, passwords, and codes are counted
    # in Redis; only the pool, left to SQLAlchemy's default size and smaller
    # than the requests a process admits, is left to warn about.
    summary = ready.stdout.splitlines()[0]
    assert summary == CHECKED.replace("issues.", "issues and 2 warnings.").strip()
    assert warned(ready.stdout) == ["deploy.W004", "deploy.W006"]
    assert without_redis.returncode == 1
    assert "Set the BILLING_API_REDIS_URL environment variable." in (
        without_redis.stderr
    )
    assert without_key.returncode == 1
    assert "Set the BILLING_API_SECRET_KEY environment variable." in (
        without_key.stderr
    )
    assert with_weak_key.returncode == 1
    assert "SECRET_KEY holds a development key in production" in with_weak_key.stderr
    assert "domainkit-insecure-" not in with_weak_key.stderr
    # httpx2's own lines name whole URLs, query strings included.
    assert quiet.stdout.split() == ["WARNING", "WARNING"], quiet.stderr


@pytest.mark.parametrize("profile", [[], ["--profile", "fintech"]])
def test_a_new_project_runs_signup_and_reset_in_steps(
    profile: list[str], tmp_path: Path
) -> None:
    """``init`` turns step flows on; the library keeps them off (since 3.0)."""
    project = tmp_path / "billing"
    init("billingAPI", str(project), *profile)

    flows = run(
        project / "src",
        "-c",
        "from config.settings.base import AUTH; "
        "from domainkit.contrib.auth.settings import AuthSettings; "
        "print(AuthSettings.model_validate(AUTH).STEP_FLOWS.ENABLED)",
    )

    assert flows.stdout.split() == ["True"], flows.stderr
    assert AuthSettings().STEP_FLOWS.ENABLED is False


def test_production_hardening_can_be_relaxed_from_the_environment(
    tmp_path: Path,
) -> None:
    """Docs and HSTS are switched by variables, and check warns when they are."""
    project = tmp_path / "billing"
    init("billingAPI", str(project))
    relaxed = {
        "BILLING_API_SETTINGS_MODULE": "config.settings.production",
        "BILLING_API_ALLOWED_HOSTS": "api.example.com",
        "BILLING_API_DATABASE_URL": "postgresql+asyncpg://app@db/billing",
        "BILLING_API_TRUSTED_PROXIES": "10.0.0.0/8",
        "BILLING_API_SECRET_KEY": "s3cret-" * 8,
        "BILLING_API_API_DOCS": "true",
        "BILLING_API_SECURE_HSTS_SECONDS": "0",
        "BILLING_API_REDIS_URL": REDIS_URL,
    }

    checked = run(project, "manage.py", "check", env=relaxed)

    assert checked.stdout.splitlines()[0] == (
        "System check identified no issues and 4 warnings. "
        "Domains: messaging, contenttypes, auth."
    )
    assert warned(checked.stdout) == [
        "security.W001",
        "security.W002",
        "deploy.W004",
        "deploy.W006",
    ]


def warned(output: str) -> list[str]:
    """The ids of the warnings ``check`` printed."""
    return [
        line.split()[1].rstrip(":")
        for line in output.splitlines()
        if line.startswith("  Warning: ")
    ]


def test_production_samples_access_lines_from_the_environment(
    tmp_path: Path,
) -> None:
    """Every access line unless the rate is set; then that share, checked."""
    project = tmp_path / "billing"
    init("billingAPI", str(project))
    production = {
        "BILLING_API_SETTINGS_MODULE": "config.settings.production",
        "BILLING_API_ALLOWED_HOSTS": "api.example.com",
        "BILLING_API_DATABASE_URL": "postgresql+asyncpg://app@db/billing",
        "BILLING_API_TRUSTED_PROXIES": "10.0.0.0/8",
        "BILLING_API_SECRET_KEY": "s3cret-" * 8,
        "BILLING_API_REDIS_URL": REDIS_URL,
    }
    show = "from domainkit.conf import settings; print(settings.ACCESS_LOG_SAMPLE_RATE)"

    unset = run(project / "src", "-c", show, env=production)
    sampled = run(
        project / "src",
        "-c",
        show,
        env={**production, "BILLING_API_ACCESS_LOG_SAMPLE_RATE": "0.25"},
    )
    wrong = run(
        project,
        "manage.py",
        "check",
        env={**production, "BILLING_API_ACCESS_LOG_SAMPLE_RATE": "2"},
    )

    assert unset.stdout.strip() == "1.0", unset.stderr
    assert sampled.stdout.strip() == "0.25", sampled.stderr
    assert wrong.returncode == 1
    assert "ACCESS_LOG_SAMPLE_RATE" in wrong.stderr


@pytest.mark.parametrize(
    ("name", "message"),
    [
        (
            "_billing",
            (
                r"^'_billing' is not a valid project name: use letters, digits, "
                r"'\.', '-', and '_', starting and ending with a letter or digit\.$"
            ),
        ),
        ("billing-", "not a valid project name"),
        ("billing api", "not a valid project name"),
        ("2fa", "must start with a letter"),
    ],
)
def test_init_refuses_bad_names(name: str, message: str, tmp_path: Path) -> None:
    """A name must be a package name that can prefix environment variables."""
    with pytest.raises(CommandError, match=message):
        init(name, str(tmp_path / "project"))

    assert not (tmp_path / "project").exists()


def test_init_writes_into_a_directory_with_other_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fresh clone (``.git``, a README, ``.github``) takes a project; nothing is lost.

    ``init`` refused any directory that was not empty, so ``init name .``
    failed in the repository the project was meant for.
    """
    clone = tmp_path / "billing"
    (clone / ".git").mkdir(parents=True)
    (clone / "README.md").write_text("# Billing\n", encoding="utf-8")
    (clone / ".github" / "ISSUE_TEMPLATE").mkdir(parents=True)
    (clone / ".github" / "ISSUE_TEMPLATE" / "bug.md").write_text("x", encoding="utf-8")
    (clone / "dot-notes").mkdir()  # The user's own, named like a template's.
    monkeypatch.chdir(clone)

    output = init("billingAPI", ".")

    assert (clone / "README.md").read_text(encoding="utf-8") == "# Billing\n"
    assert (clone / ".github" / "ISSUE_TEMPLATE" / "bug.md").is_file()
    assert (clone / ".github" / "workflows" / "ci.yml").is_file()
    assert (clone / ".gitignore").is_file()
    assert (clone / "manage.py").is_file()
    assert [path.name for path in clone.glob("dot-*")] == ["dot-notes"]
    assert output.splitlines()[:2] == [f"Created billingAPI in {clone}.", "Next steps:"]
    assert "  cd " not in output  # Already there.


def test_init_never_overwrites_a_file_it_would_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It names the files in the way, writes nothing, and a file is no directory."""
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "manage.py").write_text("keep me", encoding="utf-8")
    (busy / ".gitignore").write_text("mine", encoding="utf-8")
    a_file = tmp_path / "file"
    a_file.write_text("", encoding="utf-8")

    with pytest.raises(CommandError) as taken:
        init("billingAPI", str(busy))
    with pytest.raises(CommandError, match=r"is a file, not a directory\.$"):
        init("billingAPI", str(a_file))
    monkeypatch.chdir(tmp_path)
    output = init("ledgerAPI")

    assert str(taken.value) == (
        f"{busy} already has files init would write: .gitignore, manage.py. "
        "Move them, or choose another directory."
    )
    assert sorted(path.name for path in busy.iterdir()) == [".gitignore", "manage.py"]
    assert (busy / "manage.py").read_text(encoding="utf-8") == "keep me"
    assert (tmp_path / "ledgerAPI" / "manage.py").is_file()
    assert "  cd ledgerAPI\n" in output


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("0.1.1", "domainkit[postgres,redis,sqlite]>=0.1.1,<0.2"),
        ("1.4.0", "domainkit[postgres,redis,sqlite]>=1.4.0,<2"),
        ("0.0.0+unknown", "domainkit[postgres,redis,sqlite]"),
    ],
)
def test_projects_depend_on_the_running_release_series(
    version: str, expected: str
) -> None:
    """Up to the next release that may break them (a minor one before 1.0)."""
    assert requirement(version) == expected


def test_the_domainkit_program_runs_init(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The installed ``domainkit`` script is the command-line dispatcher."""
    (script,) = entry_points(group="console_scripts", name="domainkit")

    execute_from_command_line(["domainkit", "init", "billingAPI", str(tmp_path / "b")])
    execute_from_command_line(["domainkit"])

    assert script.load() is execute_from_command_line
    assert (tmp_path / "b" / "manage.py").is_file()
    assert "    init\n" in capsys.readouterr().out


def test_python_dash_m_domainkit_is_the_domainkit_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``python -m domainkit`` runs the same dispatcher, under its own name."""
    import domainkit.__main__ as main_module

    def run_module(*args: str) -> None:
        monkeypatch.setattr(sys, "argv", [main_module.__file__, *args])
        runpy.run_path(main_module.__file__, run_name="__main__")

    monkeypatch.chdir(tmp_path)
    run_module("init", "billingAPI", "b")
    run_module()
    with pytest.raises(SystemExit) as exited:
        run_module("migrat")

    assert (tmp_path / "b" / "manage.py").is_file()
    out, err = capsys.readouterr()
    assert "Usage: python -m domainkit <command> [options]\n" in out
    assert err == "Error: Unknown command 'migrat'. Did you mean 'migrate'?\n"
    assert exited.value.code == 1


ROUTED_BASE = '''"""Settings shared by every environment."""

from pathlib import Path

from domainkit.conf.env import Env

env = Env()
BASE_DIR = Path(__file__).resolve().parents[3]

INSTALLED_DOMAINS = [
    "domainkit.contrib.messaging",
    "domainkit.contrib.contenttypes",
    "domainkit.contrib.auth",
    "domains.invoices",
]
ROOT_ROUTER = "config.urls.router"
MIDDLEWARE = [
    "domainkit.http.middleware.RequestContextMiddleware",
    "domainkit.contrib.auth.middleware.AuthenticationMiddleware",
]
DATABASE_ROUTING = {"invoices": "billing"}
'''
ROUTED_LOCAL = """from config.settings.base import *
from config.settings.base import BASE_DIR

DATABASES = {
    "default": {"URL": f"sqlite+aiosqlite:///{BASE_DIR / 'db.sqlite3'}"},
    "billing": {"URL": f"sqlite+aiosqlite:///{BASE_DIR / 'billing.sqlite3'}"},
}
"""
ROUTED_TEST = """from config.settings.base import *

ENVIRONMENT = "test"
ALLOWED_HOSTS = ["testserver"]
DATABASES = {
    "default": {"URL": "sqlite+aiosqlite:///:memory:"},
    "billing": {"URL": "sqlite+aiosqlite:///:memory:"},
}
AUTH = {"PASSWORD_HASHERS": ["domainkit.contrib.auth.hashers.FastPBKDF2PasswordHasher"]}
"""
ROUTES = """
from domains.invoices.api.routes import router as invoices_router

router.include_router(invoices_router, prefix="/api/v1/invoices")
"""


def test_a_generated_domain_can_live_in_its_own_database(tmp_path: Path) -> None:
    """Route a generated domain: its table and its sessions both move there."""
    project = tmp_path / "billing"
    init("billingAPI", str(project))
    started = run(
        project,
        "manage.py",
        "startdomain",
        "invoices",
        "--aggregate",
        "Invoice",
        "--layered",
        "--manual",  # The test installs and mounts it, routed, below.
    )
    assert started.returncode == 0, started.stderr
    settings_dir = project / "src" / "config" / "settings"
    (settings_dir / "base.py").write_text(ROUTED_BASE, encoding="utf-8")
    (settings_dir / "local.py").write_text(ROUTED_LOCAL, encoding="utf-8")
    (settings_dir / "test.py").write_text(ROUTED_TEST, encoding="utf-8")
    with (project / "src" / "config" / "urls.py").open("a", encoding="utf-8") as urls:
        urls.write(ROUTES)

    created = run(project, "manage.py", "makemigrations", "-m", "create invoices")
    migrated = run(project, "manage.py", "migrate")
    tested = run(project, "-m", "pytest", "-q", "-p", "no:cacheprovider")

    assert created.returncode == 0, created.stderr
    assert (project / "migrations" / "billing").is_dir()
    assert migrated.stdout == (
        "Database 'default' is at head.\nDatabase 'billing' is at head.\n"
    )
    billing = sqlite3.connect(project / "billing.sqlite3")
    default = sqlite3.connect(project / "db.sqlite3")
    try:
        billing_tables = {row[0] for row in billing.execute(TABLES)}
        default_tables = {row[0] for row in default.execute(TABLES)}
    finally:
        billing.close()
        default.close()
    assert "invoices_invoices" in billing_tables
    assert "invoices_invoices" not in default_tables
    assert tested.returncode == 0, tested.stdout + tested.stderr


TABLES = "SELECT name FROM sqlite_master WHERE type = 'table'"


ROOT = Path(__file__).parents[1]


def test_the_image_runs_as_a_user_who_cannot_change_the_code(tmp_path: Path) -> None:
    """Dependencies in a build stage; code owned by root; ``serve`` on port 8000.

    CI's build job builds the image of a new project with the wheel, and
    runs it: id, a write refused, check, and /health (INFRA-09).
    """
    project = tmp_path / "billing"
    init("billingAPI", str(project))
    dockerfile = (project / "Dockerfile").read_text(encoding="utf-8")
    lines = [line for line in dockerfile.splitlines() if not line.startswith("#")]
    final = lines[max(i for i, line in enumerate(lines) if line.startswith("FROM "))]

    assert "{{" not in dockerfile
    assert "docker build -t billingapi ." in dockerfile
    # Both stages start from one image, pinned by digest; Dependabot moves it.
    assert re.fullmatch(r"FROM python:3\.13-slim@sha256:[0-9a-f]{64}", final)
    assert f"{final} AS build" in lines
    dependabot = (project / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert "package-ecosystem: docker" in dependabot
    stage = lines[lines.index(final) :]
    user = stage.index("USER 10001")
    assert [line for line in stage if line.startswith("COPY ")] == [
        "COPY --from=build /opt/venv /opt/venv",
        "COPY . .",
    ]
    assert all(stage.index(line) < user for line in stage if line.startswith("COPY "))
    assert "    BILLING_API_SETTINGS_MODULE=config.settings.production" in stage
    # serve: uvicorn, as Granian is not installed, on 0.0.0.0:8000 (user report S1).
    assert image_command(dockerfile) == ["python", "manage.py", "serve"]
    # A lock, when the project keeps one, is installed by its hashes (A7-2).
    assert "COPY pyproject.toml requirements.loc[k] ./" in lines
    assert (
        "        /opt/venv/bin/pip install --require-hashes --no-deps -r "
        "requirements.lock; \\" in lines
    )
    patterns = (project / ".dockerignore").read_text(encoding="utf-8").splitlines()
    copied = [
        "manage.py",
        "pyproject.toml",
        "requirements.lock",
        "src/config/settings/production.py",
        "migrations/0001_ab12_create.py",
    ]
    left_out = [
        ".env",
        ".git/config",
        ".venv/bin/python",
        "tests/test_health.py",
        "db.sqlite3",
        "production.env",
        "secrets/jwt.key",
        "src/config/.env.production",
        "src/config/settings/__pycache__/base.cpython-313.pyc",
    ]
    assert [path for path in copied if ignored(patterns, path)] == []
    assert [path for path in left_out if not ignored(patterns, path)] == []
    gitignored = (project / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert {".env", ".env.*", "*.env", "secrets/"} <= set(gitignored)


def image_command(dockerfile: str) -> list[str]:
    """The ``CMD`` of a ``Dockerfile``, its lines joined as Docker joins them."""
    command: list[str] = json.loads(
        " ".join(dockerfile.split("CMD ", 1)[1].split("\\\n")).replace("\n", " ")
    )
    return command


def test_init_writes_an_image_that_serves_with_granian(tmp_path: Path) -> None:
    """``--server granian``: the same project, its image served by Granian.

    The image runs ``serve``, as the uvicorn image does: with Granian's
    extra installed, it starts Granian with the options of "Server
    limits", and ``LOGGING`` for its main process, with no file to write
    first. Its notes link to this release's documentation. The project
    depends on Granian's extra, and uvloop's for the loop it runs; all
    else is the uvicorn image's (user report S1).
    """
    project, other = tmp_path / "billing", tmp_path / "uvicorn"

    output = init("billingAPI", str(project), "--server", "granian")
    init("billingAPI", str(other))

    files = {
        path.relative_to(project).as_posix()
        for path in project.rglob("*")
        if path.is_file()
    }
    assert files == PROJECT_FILES
    dockerfile = (project / "Dockerfile").read_text(encoding="utf-8")
    uvicorn = (other / "Dockerfile").read_text(encoding="utf-8")
    assert "{{" not in dockerfile
    assert image_command(dockerfile) == image_command(uvicorn)
    assert image_command(dockerfile) == ["python", "manage.py", "serve"]
    assert "/tmp" not in dockerfile  # noqa: S108 - no file to write as it starts.
    header = dockerfile.split("FROM", 1)[0]
    assert "with Granian" in header
    assert "WEB_CONCURRENCY sets Granian's worker processes" in header
    docs = docs_url(domainkit.__version__)
    assert f"({docs}/reference/servers.md#granian)" in dockerfile
    assert f"({docs}/reference/servers.md#the-serve-command)" in uvicorn
    assert "docs/reference/servers.md" not in dockerfile.replace(f"{docs}/", "")

    def stages(text: str) -> str:
        return text.split("\nFROM scratch AS wheels\n", 1)[1].split("\nEXPOSE 8000\n")[
            0
        ]

    assert stages(dockerfile) == stages(uvicorn)
    pyproject = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
    extras = ("granian", "postgres", "redis", "sqlite", "uvloop")
    assert pyproject["project"]["dependencies"] == [
        requirement(domainkit.__version__, extras)
    ]
    assert (
        '  pip install "domainkit[granian,postgres,redis,sqlite,uvloop,testing]"'
        in output
    )


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("2.4.0", "https://github.com/karimmattar/domainkit/blob/v2.4.0/docs"),
        ("0.0.0+unknown", "https://github.com/karimmattar/domainkit/blob/main/docs"),
        ("2.4.0rc1", "https://github.com/karimmattar/domainkit/blob/v2.4.0rc1/docs"),
        ("2.4.0.dev3", "https://github.com/karimmattar/domainkit/blob/main/docs"),
    ],
)
def test_the_templates_link_to_their_releases_documentation(
    version: str, expected: str
) -> None:
    """A release's tag, as the package's own links; ``main`` from a checkout.

    The notes once named a path of the repository, which a project does
    not have (user report S1). A pre-release is tagged too, and its
    README's links name its tag (user report D2).
    """
    assert docs_url(version) == expected


def test_the_projects_workflow_passes_on_a_new_project(tmp_path: Path) -> None:
    """Every step of its test job but the install, as CI runs them, without .env."""
    project = tmp_path / "billing"
    init("billingAPI", str(project))
    assert (
        run(project, "manage.py", "startdomain", "invoices", "--minimal").returncode
        == 0
    )
    made = run(project, "manage.py", "makemigrations", "-m", "first")
    assert made.returncode == 0, made.stderr
    (project / ".env").unlink()  # Not committed: CI never has it.
    workflow = yaml.safe_load(
        (project / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    job = workflow["jobs"]["test"]
    programs = {
        "python": [],
        "ruff": ["-m", "ruff"],
        "pytest": ["-m", "pytest", "-p", "no:cacheprovider"],
    }

    ran = []
    for step in job["steps"]:
        # Both reach the package index: pip and pip-audit's advisories.
        if "run" not in step or step["name"] in {"Install", "Audit"}:
            continue
        for line in step["run"].splitlines():
            program, *args = shlex.split(line)
            done = run(project, *programs[program], *args, env=job["env"])
            assert done.returncode == 0, f"{line}\n{done.stdout}{done.stderr}"
            ran.append(line)

    assert workflow["permissions"] == {"contents": "read"}
    assert ran == [
        "ruff check .",
        "ruff format --check .",
        "python manage.py check",
        "python manage.py migrate",
        'python manage.py makemigrations --check -m "unused"',
        "pytest",
    ]
    audit = next(step for step in job["steps"] if step.get("name") == "Audit")
    assert audit["run"] == "pip-audit --progress-spinner off"  # INFRA-21
    names = [step.get("name") for step in job["steps"]]
    assert names.index("Audit") == names.index("Install") + 1
    install = next(step for step in job["steps"] if step.get("name") == "Install")
    listing = re.search(r'(python -c ".*") > requirements.txt', install["run"])
    assert listing is not None
    listed = run(project, *shlex.split(listing[1])[1:])
    assert listed.stdout.splitlines() == [
        requirement(domainkit.__version__, (*EXTRAS[None], "uvicorn"))
    ]


def test_the_projects_workflow_pins_the_actions_domainkits_ci_does(
    tmp_path: Path,
) -> None:
    """Commit SHAs, as Renovate keeps domainkit's own: one update moves both."""
    init("billingAPI", str(tmp_path / "billing"))
    ours = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    theirs = (tmp_path / "billing" / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )
    uses = re.findall(r"uses: (\S+@\S+ # \S+)", theirs)

    assert len(uses) == 3
    assert all(re.fullmatch(r"[\w/-]+@[0-9a-f]{40} # v[\d.]+", use) for use in uses)
    assert all(f"uses: {use}" in ours for use in uses)
    assert theirs.count("persist-credentials: false") == 2


def test_ci_builds_the_image_under_a_name_docker_accepts(tmp_path: Path) -> None:
    """Docker refuses capitals in an image's name, which a project's may have.

    The newcomer study found CI's build step tagging ``bankAPI``, which
    ``docker build`` refuses.
    """
    project = tmp_path / "bank"
    init("bankAPI", str(project))
    workflow = (project / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )

    assert "docker build -t bankapi ." in workflow
    assert "bankAPI ." not in workflow
