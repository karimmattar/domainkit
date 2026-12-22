"""The reference documentation names every setting and command."""

import ast
import json
import re
import shlex
import tomllib
from datetime import timedelta
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, TypeAdapter
from pydantic.fields import FieldInfo

from domainkit.conf import override_settings
from domainkit.conf.env import project_root
from domainkit.conf.global_settings import (
    ArchitectureConfig,
    BrokerConfig,
    CacheConfig,
    DatabaseConfig,
    DebugToolbarConfig,
    DocumentsConfig,
    HttpClientConfig,
    LedgerConfig,
    LiveFanoutConfig,
    RendererConfig,
    ServeConfig,
    Settings,
    ShardConfig,
    StorageConfig,
    TenancyConfig,
    UploadChecksConfig,
)
from domainkit.contrib.accounting import AccountingSettings
from domainkit.contrib.approvals import ApprovalsSettings
from domainkit.contrib.audit.settings import AuditSettings
from domainkit.contrib.auth.settings import (
    ActionSettings,
    AuthorizationsSettings,
    AuthSettings,
    BreachedPasswordSettings,
    ClientCertSettings,
    CookieSettings,
    JWTSettings,
    MfaSettings,
    PasswordValidatorConfig,
    PreviousJWTKey,
    PrincipalCacheSettings,
    ScaSettings,
    StepFlowSettings,
    StepUpSettings,
)
from domainkit.contrib.evidence.settings import EvidenceSettings
from domainkit.contrib.flags.settings import FlagsSettings
from domainkit.contrib.idempotency.settings import IdempotencySettings
from domainkit.contrib.keys.settings import (
    AwsKmsSettings,
    KeysSettings,
    VaultSettings,
)
from domainkit.contrib.limits import LimitsSettings
from domainkit.contrib.mail.settings import MailSettings, SmtpSettings
from domainkit.contrib.messaging.settings import MessagingSettings
from domainkit.contrib.notifications.settings import NotificationsSettings
from domainkit.contrib.webhooks.settings import WebhooksSettings
from domainkit.log import build_logging_config
from domainkit.management import BUILTIN_COMMANDS, _find_commands, call_command
from domainkit.management.commands.docs import link

DOCS = Path(__file__).parents[1] / "docs"
REFERENCE = "reference/*.md"
"""The reference's pages, by area (``docs/reference.md`` lists them)."""
CONTRIB_COMMANDS = (
    "domainkit.contrib.messaging.management.commands",
    "domainkit.contrib.audit.management.commands",
    "domainkit.contrib.evidence.management.commands",
    "domainkit.contrib.auth.management.commands",
    "domainkit.contrib.flags.management.commands",
    "domainkit.contrib.objectpermissions.management.commands",
    "domainkit.contrib.webhooks.management.commands",
    "domainkit.contrib.privacy.management.commands",
)


def read(pages: str) -> list[str]:
    """The text of ``pages``: one page, or each page a pattern matches."""
    found = sorted(DOCS.glob(pages))
    assert found, f"no page {pages}"
    return [page.read_text(encoding="utf-8") for page in found]


def documented(pages: str) -> set[str]:
    """Return every word written in backticks on ``pages``."""
    return {
        word
        for text in read(pages)
        for code in re.findall(r"`([^`]+)`", re.sub(r"```.*?```", "", text, flags=re.S))
        for word in code.split()
    }


@pytest.mark.parametrize(
    ("model", "page"),
    [
        (Settings, REFERENCE),
        (DatabaseConfig, REFERENCE),
        (LedgerConfig, REFERENCE),
        (ShardConfig, REFERENCE),
        (CacheConfig, REFERENCE),
        (BrokerConfig, REFERENCE),
        (StorageConfig, REFERENCE),
        (TenancyConfig, REFERENCE),
        (DebugToolbarConfig, REFERENCE),
        (HttpClientConfig, REFERENCE),
        (ServeConfig, REFERENCE),
        (DocumentsConfig, REFERENCE),
        (RendererConfig, REFERENCE),
        (LiveFanoutConfig, "live.md"),
        (ArchitectureConfig, REFERENCE),
        (MessagingSettings, "contrib/messaging.md"),
        (AuditSettings, "contrib/audit.md"),
        (IdempotencySettings, "contrib/idempotency.md"),
        (EvidenceSettings, "contrib/evidence.md"),
        (FlagsSettings, "contrib/flags.md"),
        (WebhooksSettings, "contrib/webhooks.md"),
        (AccountingSettings, "contrib/accounting.md"),
        (KeysSettings, "contrib/keys.md"),
        (AwsKmsSettings, "contrib/keys.md"),
        (VaultSettings, "contrib/keys.md"),
        (ApprovalsSettings, "contrib/approvals.md"),
        (LimitsSettings, "contrib/limits.md"),
        (AuthSettings, "auth.md"),
        (BreachedPasswordSettings, "auth.md"),
        (JWTSettings, "auth.md"),
        (PreviousJWTKey, "auth.md"),
        (CookieSettings, "auth.md"),
        (MfaSettings, "auth.md"),
        (StepUpSettings, "auth.md"),
        (StepFlowSettings, "auth.md"),
        (ScaSettings, "auth.md"),
        (AuthorizationsSettings, "auth.md"),
        (ActionSettings, "auth.md"),
        (ClientCertSettings, "auth.md"),
        (PrincipalCacheSettings, "auth.md"),
        (MailSettings, "mail.md"),
        (SmtpSettings, "mail.md"),
        (NotificationsSettings, "mail.md"),
    ],
)
def test_every_setting_is_documented(model: type[BaseModel], page: str) -> None:
    """A new field needs a row in its table."""
    assert set(model.model_fields) - documented(page) == set()


def test_every_password_validator_key_is_documented() -> None:
    """``PASSWORD_VALIDATORS`` entries are shown as dicts, not as a table."""
    page = (DOCS / "auth/users.md").read_text(encoding="utf-8")

    assert [
        name for name in PasswordValidatorConfig.model_fields if f'"{name}"' not in page
    ] == []


def test_every_command_is_documented() -> None:
    """Built-in and contrib commands each have a row."""
    commands = set(_find_commands(import_module(BUILTIN_COMMANDS).__path__))
    for package in CONTRIB_COMMANDS:
        commands |= set(_find_commands(import_module(package).__path__))

    assert commands - documented("reference/commands.md") == set()


ROOT = DOCS.parent
REPOSITORY = "https://github.com/karimmattar/domainkit/"
"""Absolute links to this repository (the README's, for PyPI) name local files."""
_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_DEFINITION = re.compile(r"^\[[^\]]+\]:\s+(\S+)$", re.MULTILINE)
_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^```.*?^```$", re.DOTALL | re.MULTILINE)


def pages() -> list[Path]:
    """Every page whose links are checked: docs/, the README, and its neighbours.

    The examples' walkthroughs too (ADR 0190): they link the docs' pages.
    """
    return [
        ROOT / "README.md",
        ROOT / "SECURITY.md",
        ROOT / "CHANGELOG.md",
        ROOT / "CONTRIBUTING.md",
        ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md",
        # The ADR template's links are placeholders.
        *sorted(set(DOCS.rglob("*.md")) - {DOCS / "adr" / "template.md"}),
        ROOT / "examples" / "README.md",
        *sorted((ROOT / "examples").glob("*/README.md")),
    ]


def slug(heading: str) -> str:
    """The anchor GitHub gives a heading: lower case, punctuation dropped."""
    text = re.sub(r"`([^`]*)`", r"\1", heading)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[^\w\- ]", "", text.lower())
    return text.replace(" ", "-")


def anchors(page: Path) -> set[str]:
    """Every heading anchor of ``page``; repeated headings get ``-1``, ``-2``."""
    seen: dict[str, int] = {}
    found = set()
    for line in _FENCE.sub("", page.read_text(encoding="utf-8")).splitlines():
        if match := _HEADING.match(line):
            anchor = slug(match[1])
            count = seen.get(anchor, 0)
            found.add(anchor if count == 0 else f"{anchor}-{count}")
            seen[anchor] = count + 1
    return found


def links(page: Path) -> list[str]:
    """The targets of the page's links, outside code blocks and code spans."""
    text = re.sub(r"`[^`\n]*`", "", _FENCE.sub("", page.read_text(encoding="utf-8")))
    return _LINK.findall(text) + _DEFINITION.findall(text)


def broken(page: Path, target: str) -> str | None:
    """Why the link from ``page`` to ``target`` leads nowhere, or None."""
    if target.startswith(REPOSITORY):
        path, _, anchor = target.removeprefix(REPOSITORY).partition("#")
        kind, _, path = path.partition("/main/")
        if kind not in {"blob", "tree"}:
            return None  # Issues, compare views, releases: not files.
        file = ROOT / path
    elif re.match(r"^[a-z][a-z0-9+.-]*:", target):
        return None  # Other sites, and mailto:.
    else:
        path, _, anchor = target.partition("#")
        file = (page.parent / path).resolve() if path else page
    if not file.exists():
        return f"{target}: no such file"
    if anchor and file.suffix == ".md" and anchor not in anchors(file):
        return f"{target}: no such heading"
    return None


@pytest.mark.parametrize("page", pages(), ids=lambda page: page.name)
def test_every_link_leads_somewhere(page: Path) -> None:
    """Relative links, and links to this repository, name files and headings."""
    assert [
        problem for target in links(page) if (problem := broken(page, target))
    ] == []


_NAMED_PAGE = re.compile(
    r"\bdocs/(?P<path>[\w./-]+\.md)(?:#(?P<anchor>[\w-]+))?"
    r"(?:(?:,\s*|\s+gives\s+\()[\"'](?P<heading>[^\"']+)[\"'])?"
)


def named_pages(text: str) -> list[tuple[str, str, str]]:
    """The ``docs/`` pages a text names: (path, anchor, the heading it quotes).

    Comments wrapped over lines are read as one line, so a heading quoted
    across a line break is found whole.
    """
    joined = re.sub(r"\s*\n\s*(?:#\s*)?", " ", text)
    return [
        (match["path"], match["anchor"] or "", match["heading"] or "")
        for match in _NAMED_PAGE.finditer(joined)
    ]


_LABEL = re.compile(r"^\*\*([^*]+)\*\*$")


def headings(page: Path) -> list[str]:
    """The headings of ``page`` without their marks, and its labels on a line.

    A label (``**The edge**``) names a part of a list, as on security.md.
    """
    text = _FENCE.sub("", page.read_text(encoding="utf-8"))
    return [
        match[1]
        for line in text.splitlines()
        if (match := _HEADING.match(line) or _LABEL.match(line))
    ]


def sources() -> list[Path]:
    """The code that names pages in its messages, docstrings, and comments."""
    return [
        *(ROOT / "src" / "domainkit").rglob("*.py"),
        *(ROOT / "src" / "domainkit").rglob("*-tpl"),
        *(ROOT / "benchmarks").rglob("*.py"),
        ROOT / "benchmarks" / "budgets.toml",
        ROOT / "Makefile",
        ROOT / "pyproject.toml",
    ]


def unreachable(path: str, anchor: str, heading: str) -> str | None:
    """Why ``docs/<path>``, at ``anchor`` or the quoted ``heading``, is not there."""
    page = DOCS / path
    if not page.is_file():
        return f"docs/{path}: no such page"
    if anchor and anchor not in anchors(page):
        return f"docs/{path}#{anchor}: no such heading"
    if heading and not any(
        each.lower().startswith(heading.lower()) for each in headings(page)
    ):
        return f'docs/{path}, "{heading}": no such heading'
    return None


def test_every_page_the_code_names_has_the_section_it_names() -> None:
    """``(docs/reference/servers.md, "Server limits")`` in a message leads there.

    Error messages, docstrings, and the templates' comments name pages as
    text, not links: a section that moves must take them along. A quoted
    heading may be its first words (``"Logging"``).
    """
    problems = [
        f"{source.relative_to(ROOT)}: {problem}"
        for source in sources()
        for named in named_pages(source.read_text(encoding="utf-8"))
        if (problem := unreachable(*named))
    ]
    assert problems == []


def test_the_named_pages_are_read_with_their_anchors_and_headings() -> None:
    """Each way the code names a section is found, and a wrong one is refused."""
    text = (
        '# SQL per request (docs/reference/settings.md, "Debug\n# toolbar").\n'
        "    \"set (docs/security.md, 'The edge').\",\n"
        '# The limits docs/reference/servers.md gives ("Server limits")\n'
        "See ``docs/cache.md`` and docs/databases.md#ledgers-immudb.\n"
    )

    assert named_pages(text) == [
        ("reference/settings.md", "", "Debug toolbar"),
        ("security.md", "", "The edge"),
        ("reference/servers.md", "", "Server limits"),
        ("cache.md", "", ""),
        ("databases.md", "ledgers-immudb", ""),
    ]
    assert [unreachable(*named) for named in named_pages(text)] == [None] * 5
    assert unreachable("reference.md", "", "Server limits") == (
        'docs/reference.md, "Server limits": no such heading'
    )
    assert unreachable("reference.md", "server-limits", "") == (
        "docs/reference.md#server-limits: no such heading"
    )
    assert unreachable("nowhere.md", "", "") == "docs/nowhere.md: no such page"


_CITED = re.compile(
    r"\bADRs?\s+(\d{4}\b(?:(?:,\s*|,?\s+and\s+|,?\s+or\s+)\d{4}\b(?!-))*)"
)


def cited_decisions(text: str) -> list[str]:
    """The numbers of the decisions a text cites: ``ADR 0057``, ``ADRs 0008 and 0009``.

    Comments wrapped over lines are read as one line, as ``named_pages``
    reads them.
    """
    joined = re.sub(r"\s*\n\s*(?:#\s*)?", " ", text)
    return [
        number
        for match in _CITED.finditer(joined)
        for number in re.findall(r"\d{4}", match[1])
    ]


def references(text: str) -> list[str]:
    """Every page and decision a text names, as ``domainkit docs`` takes them."""
    return [
        f"docs/{path}#{anchor}" if anchor else f"docs/{path}"
        for path, anchor, _ in named_pages(text)
    ] + [f"ADR {number}" for number in cited_decisions(text)]


def test_every_decision_the_code_cites_has_a_record() -> None:
    """``ADR 0057`` in a docstring, a message, or a template names a record.

    The index of decisions lists every record (the test below), so the
    link ``domainkit docs`` gives for it, the index, leads to the record
    (user report D2).
    """
    problems = [
        f"{source.relative_to(ROOT)}: ADR {number}: no such record"
        for source in sources()
        for number in cited_decisions(source.read_text(encoding="utf-8"))
        if number not in records()
    ]
    assert problems == []


def test_the_cited_decisions_are_read_in_each_way_the_code_cites_them() -> None:
    """One, two, or a list of numbers, over a line break; a year is not one."""
    text = (
        "See ADR 0057. ADRs 0008 and 0009 decided it\n"
        "# (ADR 0130, 0131, 0132; ADRs 0111, 0125, or\n# 0042). In 2026 a record\n"
        "# (ADR 0062, 2026-10-21).\n"
    )

    assert cited_decisions(text) == [
        "0057",
        "0008",
        "0009",
        "0130",
        "0131",
        "0132",
        "0111",
        "0125",
        "0042",
        "0062",
    ]
    assert references("docs/live.md, ADR 0057, docs/databases.md#ledgers-immudb") == [
        "docs/live.md",
        "docs/databases.md#ledgers-immudb",
        "ADR 0057",
    ]


def test_every_page_and_decision_the_code_names_links_into_its_release() -> None:
    """From a wheel, which holds no docs/, each one links to a file of the tag.

    A docstring, a message, a ``check`` hint, or a note a template writes
    that names ``docs/live.md`` or ``ADR 0057`` reaches, through
    ``domainkit docs``, a page of this commit, at its anchor, which the
    release's tag keeps (ADR 0152, user report D2).
    """
    tag = f"{REPOSITORY}blob/v9.8.7/"
    named = [
        (source, reference, link(reference, "9.8.7"))
        for source in sources()
        for reference in references(source.read_text(encoding="utf-8"))
    ]
    problems = [
        f"{source.relative_to(ROOT)}: {reference}: {problem}"
        for source, reference, url in named
        if (
            problem := broken(
                ROOT / "README.md", url.replace(tag, f"{REPOSITORY}blob/main/")
            )
        )
    ]

    assert len(named) > 200
    assert all(url.startswith(f"{tag}docs/") for _, _, url in named)
    assert problems == []


def test_the_middleware_table_is_the_order_the_template_and_defaults_keep() -> None:
    """The template's and the default stacks are the table's, with rows left out."""
    from domainkit.conf.global_settings import DEFAULT_MIDDLEWARE

    reference = (DOCS / "reference/http.md").read_text(encoding="utf-8")
    table = section_of(reference, "## Middleware")
    order = re.findall(r"^\| `(domainkit\.[\w.]+Middleware)` \|", table, re.MULTILINE)
    template = (
        ROOT
        / "src/domainkit/management/templates/project/src/config/settings/base.py-tpl"
    ).read_text(encoding="utf-8")
    listed = r'^    "(domainkit\.[\w.]+Middleware)",'
    installed = re.findall(listed, template, re.MULTILINE)

    assert len(installed) == 11
    assert len(DEFAULT_MIDDLEWARE) == 8
    for stack in (installed, list(DEFAULT_MIDDLEWARE)):
        assert [name for name in order if name in stack] == stack


def section_of(text: str, heading: str) -> str:
    """The text under ``heading``, up to the next heading of its level or above."""
    level = heading.split(" ", 1)[0]
    _, _, rest = text.partition(f"\n{heading}\n")
    return re.split(rf"\n#{{1,{len(level)}}} ", rest, maxsplit=1)[0]


ADRS = DOCS / "adr"
_STATUS = re.compile(r"^- Status: (.*)$", re.MULTILINE)
_STATUS_WORD = re.compile(r"(Proposed|Accepted|Superseded by \[\d{4}\]\([^)]+\))(;|$)")


def records() -> dict[str, Path]:
    """Every decision record, by number."""
    return {path.name[:4]: path for path in sorted(ADRS.glob("[0-9]" * 4 + "-*.md"))}


def status(record: Path) -> str:
    """The record's status line, as written."""
    match = _STATUS.search(record.read_text(encoding="utf-8"))
    assert match, f"{record.name} has no status line"
    return match[1]


def test_the_decision_index_lists_every_record_in_order_with_its_status() -> None:
    """One row per record, by number, each showing the record's own status."""
    index = (ADRS / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| \[(\d{4})\]\(([^)]+)\) \| .*? \| (.*) \|$", index, re.M)

    assert [number for number, _, _ in rows] == list(records())
    for number, path, shown in rows:
        assert path == records()[number].name
        assert shown == status(records()[number]), f"{number}: copy its status line"


def test_every_status_names_its_amendments() -> None:
    """A status starts with the template's word and names what changed the record.

    Records that another ``- Amends:`` or ``- Supersedes:``, dated
    ``## Amendment``/``## Addendum`` sections at the end, and the earlier
    ``(Amended DATE.)`` marks each appear in the status line.
    """
    changed_by: dict[str, set[str]] = {}
    for number, record in records().items():
        header = record.read_text(encoding="utf-8").split("\n## ", 1)[0]
        for line in re.findall(r"^- (?:Amends|Supersedes): (.*)$", header, re.M):
            for target in re.findall(r"\[(\d{4})\]", line):
                changed_by.setdefault(target, set()).add(number)

    for number, record in records().items():
        text = record.read_text(encoding="utf-8")
        line = status(record)
        assert _STATUS_WORD.match(line), f"{number}: {line!r}"
        dates = re.findall(
            r"^## (?:Amendment|Addendum) \((\d{4}-\d\d-\d\d)[,)]", text, re.M
        ) + re.findall(r"\(Amended (\d{4}-\d\d-\d\d)\.\)", text)
        assert [date for date in dates if date not in line] == [], number
        assert [
            other for other in changed_by.get(number, ()) if f"[{other}](" not in line
        ] == [], number


SETTINGS_TABLES: tuple[tuple[type[BaseModel], str, str], ...] = (
    (Settings, REFERENCE, "Setting"),
    (DatabaseConfig, REFERENCE, "DATABASES"),
    (LedgerConfig, REFERENCE, "LEDGERS"),
    (ShardConfig, REFERENCE, "SHARDS"),
    (CacheConfig, REFERENCE, "CACHES"),
    (StorageConfig, REFERENCE, "STORAGES"),
    (BrokerConfig, REFERENCE, "BROKERS"),
    (TenancyConfig, REFERENCE, "TENANCY"),
    (HttpClientConfig, REFERENCE, "HTTP_CLIENT"),
    (UploadChecksConfig, REFERENCE, "UPLOAD_CHECKS"),
    (ServeConfig, REFERENCE, "SERVE"),
    (DocumentsConfig, REFERENCE, "DOCUMENTS"),
    (RendererConfig, REFERENCE, 'DOCUMENTS["RENDERER"]'),
    (LiveFanoutConfig, "live.md", "LIVE_FANOUT"),
    (DebugToolbarConfig, REFERENCE, "DEBUG_TOOLBAR"),
    (MessagingSettings, "contrib/messaging.md", "MESSAGING"),
    (WebhooksSettings, "contrib/webhooks.md", "WEBHOOKS"),
    (AccountingSettings, "contrib/accounting.md", "ACCOUNTING"),
    (ApprovalsSettings, "contrib/approvals.md", "APPROVALS"),
    (LimitsSettings, "contrib/limits.md", "LIMITS"),
    (AuditSettings, "contrib/audit.md", "AUDIT"),
    (IdempotencySettings, "contrib/idempotency.md", "IDEMPOTENCY"),
    (EvidenceSettings, "contrib/evidence.md", "EVIDENCE"),
    (FlagsSettings, "contrib/flags.md", "FLAGS"),
    (KeysSettings, "contrib/keys.md", "KEYS"),
    (AwsKmsSettings, "contrib/keys.md", 'KEYS["AWS_KMS"]'),
    (VaultSettings, "contrib/keys.md", 'KEYS["VAULT"]'),
    (AuthSettings, "auth.md", "AUTH"),
    (BreachedPasswordSettings, "auth.md", 'AUTH["BREACHED_PASSWORDS"]'),
    (CookieSettings, "auth.md", 'AUTH["COOKIE"]'),
    (MfaSettings, "auth.md", 'AUTH["MFA"]'),
    (StepUpSettings, "auth.md", 'AUTH["STEP_UP"]'),
    (StepFlowSettings, "auth.md", 'AUTH["STEP_FLOWS"]'),
    (ScaSettings, "auth.md", 'AUTH["SCA"]'),
    (AuthorizationsSettings, "auth.md", 'AUTH["AUTHORIZATIONS"]'),
    (ActionSettings, "auth.md", "ACTIONS"),
    (ClientCertSettings, "auth.md", 'AUTH["CLIENT_CERT"]'),
    (PrincipalCacheSettings, "auth.md", 'AUTH["PRINCIPAL_CACHE"]'),
    (JWTSettings, "auth.md", 'AUTH["JWT"]'),
    (PreviousJWTKey, "auth.md", "PREVIOUS_KEYS"),
    (MailSettings, "mail.md", "MAIL"),
    (SmtpSettings, "mail.md", "MAIL.SMTP"),
    (NotificationsSettings, "mail.md", "NOTIFICATIONS"),
)
"""Each settings model, the page of its table, and how the table is found."""
PROSE_DEFAULTS = {
    "Settings": {"SETTINGS_MODULE", "BASE_DIR", "MIDDLEWARE", "LOGGING"}
    | {"HTTP_CLIENT", "DEBUG_TOOLBAR", "ARCHITECTURE", "LIVE_FANOUT", "SERVE"}
    | {"UPLOAD_CHECKS", "DOCUMENTS"},
    "DatabaseConfig": {"URL", "COMMAND_TIMEOUT", "POOL_SIZE", "MAX_OVERFLOW"}
    | {"POOL_TIMEOUT", "POOL_RECYCLE"},
    "LedgerConfig": {"URL"},
    "RendererConfig": {"URL"},
    "ShardConfig": {"DATABASES", "RANGES"},
    "CacheConfig": {"KEY_PREFIX", "TLS_CA"},
    "BrokerConfig": {"URL", "PREFIX", "TLS_CA"},
    "AuthSettings": {"USER_TABLE", "PASSWORD_HASHERS", "PASSWORD_VALIDATORS"}
    | {"JWT", "COOKIE", "MFA", "STEP_UP", "SCA", "CLIENT_CERT", "PRINCIPAL_CACHE"}
    | {"AUTHORIZATIONS", "BREACHED_PASSWORDS", "STEP_FLOWS"},
    "CookieSettings": {"NAME", "CSRF_NAME"},
    "JWTSettings": {"SIGNING_KEY"},
    "PreviousJWTKey": {"KEY", "RETIRED_AT"},
    "AwsKmsSettings": {"KEY_ID", "REGION"},
    "VaultSettings": {"URL", "KEY", "TOKEN"},
    "MailSettings": {"SMTP"},
    "AuditSettings": {"REQUIRE"},
}
"""Defaults the tables state in words (computed, required, or "see below")."""
_UNITS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 604800}


def settings_tables(pages: str) -> dict[str, dict[str, tuple[str, str]]]:
    """Each table of ``pages`` with a Default column: {key: {name: (default, row)}}.

    A table is known by its first header cell (``AUTH`` key), by the
    ``Each `X` entry`` line above a ``Key`` table, or as ``Setting``: the
    top-level settings, whose tables the reference splits by subject, over
    several pages.
    """
    tables: dict[str, dict[str, tuple[str, str]]] = {}
    for text in read(pages):
        _read_tables(text.splitlines(), tables)
    return tables


def _read_tables(
    lines: list[str], tables: dict[str, dict[str, tuple[str, str]]]
) -> None:
    """Add the tables of one page's ``lines`` to ``tables``."""
    for number, line in enumerate(lines):
        if not line.startswith("| --- |") or "| Default |" not in lines[number - 1]:
            continue
        first = lines[number - 1].strip("| ").split(" | ")[0]
        above = "\n".join(lines[max(0, number - 8) : number - 1])
        if named := re.fullmatch(r"`([^`]+)`(?: key)?", first):
            key = named[1]
        elif first == "Key":
            key = re.findall(r"Each `([A-Z_]+)` (?:entry|group)", above)[-1]
        else:
            key = first
        rows = tables.setdefault(key, {})
        for row in lines[number + 1 :]:
            if not row.startswith("|"):
                break
            names, default, *meaning = row.strip("| ").split(" | ")
            for name in re.findall(r"`([^`]+)`", names):
                rows[name] = (default, " | ".join([default, *meaning]))


def documented_default(cell: str) -> tuple[bool, Any]:
    """The value a Default cell states, if it states one (not in words)."""
    if code := re.fullmatch(r"`([^`]*)`", cell):
        try:
            return True, ast.literal_eval(code[1])
        except (ValueError, SyntaxError):
            return True, code[1]  # memory://, dotted paths, ...
    if spans := re.fullmatch(r"`[^`]+`(?:, `[^`]+`)*", cell):
        return True, tuple(re.findall(r"`([^`]+)`", spans[0]))
    if amount := re.fullmatch(r"(\d+(?:\.\d+)?) (second|minute|hour|day)s?", cell):
        return True, float(amount[1]) * _UNITS[amount[2]]
    if re.fullmatch(r"\d+(?:\.\d+)?", cell):
        return True, ast.literal_eval(cell)
    return False, cell


def bounds(info: FieldInfo) -> list[tuple[str, float]]:
    """The limits a field enforces that a reader needs told (not "positive")."""
    found = []
    for constraint in info.metadata:
        for name in ("gt", "ge", "lt", "le", "min_length", "max_length"):
            value = getattr(constraint, name, None)
            if isinstance(value, timedelta):
                value = value.total_seconds()
            if value is not None and not (name in {"gt", "ge"} and value in (0, 1)):
                found.append((name, float(value)))
    return found


def spellings(value: float) -> set[str]:
    """How a row may write ``value``: ``86400``, ``86,400``, ``1 day``, ``10 MiB``."""
    forms = {str(value), f"{value:,}"}
    if value.is_integer():
        whole = int(value)
        forms |= {str(whole), f"{whole:,}"}
        for unit, seconds in _UNITS.items():
            if whole >= seconds and whole % seconds == 0:
                count = whole // seconds
                forms |= {f"{count:,} {unit}", f"{count:,} {unit}s"}
                if count == 1:
                    forms.add(f"{'an' if unit == 'hour' else 'a'} {unit}")
        for unit, size in (("KiB", 2**10), ("MiB", 2**20), ("GiB", 2**30)):
            if whole >= size and whole % size == 0:
                forms.add(f"{whole // size:,} {unit}")
    return forms


def states(text: str, value: float) -> bool:
    """Whether ``text`` writes ``value`` in one of its spellings, as a whole number."""
    return any(
        re.search(rf"(?<!\d)(?<!\d[,.]){re.escape(form)}(?!\d|[,.]\d)", text)
        for form in spellings(value)
    )


@pytest.mark.parametrize(
    ("model", "page", "key"),
    SETTINGS_TABLES,
    ids=[model.__name__ for model, _, _ in SETTINGS_TABLES],
)
def test_every_setting_row_states_its_default_and_bounds(
    model: type[BaseModel], page: str, key: str
) -> None:
    """Each field has a row whose default is the model's, and whose text its limits.

    A default in code (`"local"`, `10.0`, `()`) must validate to the model's
    own; one in words must be listed in ``PROSE_DEFAULTS``. Every bound the
    model enforces (``le=86400``, ``max_length=200``) is written in the row.
    """
    rows = settings_tables(page)[key]
    prose = PROSE_DEFAULTS.get(model.__name__, set())
    problems = []
    for name, info in model.model_fields.items():
        if name not in rows:
            problems.append(f"{name}: no row")
            continue
        cell, text = rows[name]
        parsed, value = documented_default(cell)
        if name in prose:
            if parsed:
                problems.append(f"{name}: states {cell}; take it out of PROSE_DEFAULTS")
        elif not parsed:
            problems.append(f"{name}: default {cell!r} is in words")
        else:
            real = model.model_fields[name].get_default(call_default_factory=True)
            if isinstance(value, str) and value.startswith("..."):
                value = (real or "") if str(real).endswith(value[3:]) else value
            if isinstance(value, str) and isinstance(real, tuple):
                value = tuple(value.split())  # `GET POST PUT PATCH DELETE`
            if value == "<BASE_DIR>/migrations":
                value = project_root() / "migrations"
            annotation: Any = info.annotation  # Every settings field has one.
            stated = TypeAdapter(annotation).validate_python(value)
            if stated != real:
                problems.append(f"{name}: documented {cell}, but it is {real!r}")
        for kind, limit in bounds(info):
            if kind == "min_length" and limit == 1:
                if not re.search(r"\bempty\b|at least one|one or more", text):
                    problems.append(f"{name}: say that it may not be empty")
            elif not states(text, limit):
                problems.append(f"{name}: the limit {limit:,.12g} is not stated")
    assert problems == []


AUDIT_PAGE = DOCS / "audit" / "0.9.0.md"
AUDIT_28_PAGE = DOCS / "audit" / "2.8.0.md"
_AUDIT_ID = re.compile(
    r"\b(?<!A28-)(?:DJ-\d+|N-?\d+|ASYNC-R?\d+|R\d{2}|FX-\d+|SEC-(?:r\d|a|1[0-6][abc]|121)-\d+|"
    r"(?:PERF|FIN|AUTH|CONC|WEB|DATA|TEST|INFRA|DOCS|DSGN)-\d+)\b"
)
_AUDIT_28_ID = re.compile(r"\bA28-(?:SEC|ARCH|REL|PERF|TEST|DX)-\d{2}\b")


def test_every_audit_id_the_changelog_cites_is_on_the_audit_page() -> None:
    """A reader can look up each ``(FIN-77)``; ``R22`` is listed as ``ASYNC-R22``."""
    page = AUDIT_PAGE.read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    cited = {
        f"ASYNC-{ident}" if re.fullmatch(r"R\d{2}", ident) else ident
        for ident in _AUDIT_ID.findall(changelog)
    }

    assert sorted(i for i in cited if not re.search(rf"\b{i}\b", page)) == []
    assert "docs/audit/0.9.0.md" in changelog.split("## [Unreleased]")[0]


def test_every_2_8_audit_id_the_changelog_cites_is_on_its_page() -> None:
    """``(audit A28-REL-01)`` is on the 2.8 audit's page, never read as 0.9.0's."""
    page = AUDIT_28_PAGE.read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    listed = set(_AUDIT_28_ID.findall(page))

    assert sorted(set(_AUDIT_28_ID.findall(changelog)) - listed) == []
    assert "docs/audit/2.8.0.md" in changelog.split("## [Unreleased]")[0]
    assert _AUDIT_ID.findall("(audit A28-PERF-01, A28-TEST-02)") == []


@pytest.mark.parametrize(
    "audit_page", [AUDIT_PAGE, AUDIT_28_PAGE], ids=lambda page: page.name
)
def test_open_security_findings_are_listed_without_their_detail(
    audit_page: Path,
) -> None:
    """Until a release fixes one, an audit page names its id and severity only."""
    page = audit_page.read_text(encoding="utf-8")
    security = re.findall(r"^### Security: .*?(?=^#)", page, re.MULTILINE | re.DOTALL)

    # Every row, so that a page the pattern no longer reads fails here; a
    # release that fixes the last withheld finding leaves no row open.
    rows = [
        row
        for table in security
        for row in table.splitlines()
        if row.startswith("| ") and not row.startswith("| Id |")
    ]
    assert rows
    shown = [
        cells[0]
        for cells in (row.split(" | ") for row in rows if row.endswith(" | Open |"))
        if not cells[1].startswith("Withheld while open")
    ]
    assert shown == []


def upgrade_entries(changelog: str) -> list[str]:
    """The entries a project must act on to reach the newest minor release.

    Breaking ones, from any section, and Deprecated ones: those of
    ``[Unreleased]`` when it has some, as a patch release has none
    (``docs/versioning.md``); else those of the releases down to the newest
    ``X.Y.0``.
    """
    unreleased = changelog.split("\n## [Unreleased]\n", 1)[1]
    first, *released = re.split(r"\n## \[([^\]]+)\][^\n]*\n", unreleased)
    entries = _upgrade_entries(first)
    if entries:
        return entries
    for version, text in zip(released[::2], released[1::2], strict=True):
        entries += _upgrade_entries(text)
        if version.endswith(".0"):
            break
    return entries


def _upgrade_entries(section: str) -> list[str]:
    """A release's Breaking entries, whichever section files them, and Deprecated.

    A removal (``### Removed``) or a security fix (``### Security``) can
    break a project as a change can (SEC-13c-1).
    """
    entries = []
    for part in re.split(r"^### ", section, flags=re.MULTILINE)[1:]:
        title, _, body = part.partition("\n")
        items = re.split(r"^- ", body, flags=re.MULTILINE)[1:]
        if title == "Deprecated":
            entries += items
        else:
            entries += [item for item in items if item.startswith("**Breaking:**")]
    return entries


def test_the_upgrade_guide_covers_every_breaking_change_and_deprecation() -> None:
    """Each audit id of a Breaking or Deprecated entry is on upgrading.md.

    A minor release may have no such entry (it breaks nothing,
    ``docs/versioning.md``), but the guide has its section all the same.
    """
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    guide = (DOCS / "upgrading.md").read_text(encoding="utf-8")
    entries = upgrade_entries(changelog)
    newest = re.search(r"^## \[(\d+\.\d+)\.0\]", changelog, flags=re.MULTILINE)

    assert newest is not None
    assert re.search(rf"^## \d+\.\d+ to {re.escape(newest[1])}$", guide, re.MULTILINE)
    cited = {ident for entry in entries for ident in _AUDIT_ID.findall(entry)}
    assert sorted(i for i in cited if not re.search(rf"\b{i}\b", guide)) == []


def test_the_upgrade_entries_are_read_from_their_sections() -> None:
    """Breaking entries of any section and every Deprecated one; nothing else.

    Those of ``[Unreleased]``, or, when it has none, of every release down
    to the newest minor one.
    """
    changelog = (
        "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- New (A-1).\n\n"
        "### Changed\n\n- **Breaking:** b (B-1).\n- Quiet (C-1).\n\n"
        "### Deprecated\n\n- Old (D-1).\n\n## [0.9.2] - 2026-10-26\n\n"
        "### Changed\n\n- **Breaking:** before (E-1).\n"
    )

    assert upgrade_entries(changelog) == ["**Breaking:** b (B-1).\n", "Old (D-1).\n"]
    assert upgrade_entries(
        "# Changelog\n\n## [Unreleased]\n\n## [0.10.1] - 2026-11-02\n\n"
        "### Changed\n\n- **Breaking:** a security fix (S-1).\n\n"
        "## [0.10.0] - 2026-10-26\n\n### Deprecated\n\n- Old (D-2).\n\n"
        "## [0.9.0] - 2026-10-01\n\n### Deprecated\n\n- Older (D-3).\n"
    ) == ["**Breaking:** a security fix (S-1).\n", "Old (D-2).\n"]


def test_the_runbook_analyzes_the_tables_the_webhook_checks_read() -> None:
    """The runbook's "Webhook deliveries fail" has PostgreSQL analyse its tables.

    A table no one has analysed has none until autovacuum analyses it, and
    the hourly check for abandoned deliveries, which reads the deliveries
    and the outbox, was planned as a nested loop: 15.7 s over 6,000
    deliveries. The ``ANALYZE`` names both tables as they are named (found
    in review).
    """
    from domainkit.contrib.messaging.tables import messages
    from domainkit.contrib.webhooks.tables import deliveries

    runbook = (DOCS / "runbook.md").read_text(encoding="utf-8")
    entry = runbook.split("\n## Webhook deliveries fail\n", 1)[1].split("\n## ", 1)[0]
    analyzed = re.findall(r"`ANALYZE ([a-z_, ]+);`", entry)

    assert [names.split(", ") for names in analyzed] == [
        [deliveries.name, messages.name]
    ]


def test_the_projects_images_run_serve() -> None:
    """Both ``Dockerfile``s ``init`` writes run ``manage.py serve`` (INFRA-09).

    Its processes are the image's ``WEB_CONCURRENCY``, said up top; its
    limits are ``SERVE``'s, which the tests below hold to "Server limits".
    The Granian image's notes link to its section (user report S1).
    """
    templates = ROOT / "src/domainkit/management/templates"
    images = {
        "uvicorn": templates / "project/Dockerfile-tpl",
        "Granian": templates / "servers/granian/Dockerfile-tpl",
    }
    for server, path in images.items():
        dockerfile = path.read_text(encoding="utf-8")
        command = json.loads(dockerfile.split("CMD ", 1)[1])
        header = dockerfile.split("FROM", 1)[0]

        assert command == ["python", "manage.py", "serve"], server
        assert f"WEB_CONCURRENCY sets {server}'s worker processes" in header
    granian = images["Granian"].read_text(encoding="utf-8")
    assert "{{ docs }}/reference/servers.md#granian" in granian


APPLICATION = "config.asgi:application"


def reference_block(intro: str) -> str:
    """The ``bash`` block under ``intro`` in "Server limits", its lines joined."""
    reference = (DOCS / "reference/servers.md").read_text(encoding="utf-8")
    block = reference.split(f"{intro}\n\n```bash\n", 1)[1].split("```", 1)[0]
    return block.replace("\\\n", " ")


def test_serve_gives_uvicorn_the_command_line_of_the_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``serve`` starts uvicorn as "Server limits"' command line does.

    The line goes through uvicorn's own parser; each option ``serve``
    gives must be what the line gives, with ``SERVE = {"WORKERS": 4}``.
    The line leaves logging to the application, whose ``LOGGING`` turns
    uvicorn's access log off; ``serve`` gives uvicorn ``LOGGING`` itself,
    so its main process writes its lines as the application does.
    """
    main = import_module("uvicorn.main")  # The module: uvicorn.main is the command.
    given = shlex.split(reference_block("uvicorn, one process per core:"))
    parsed: list[dict[str, Any]] = []
    started: list[dict[str, Any]] = []
    monkeypatch.setattr(
        main, "run", lambda app, **kw: parsed.append({"app": app, **kw})
    )
    monkeypatch.setattr("uvicorn.run", lambda **options: started.append(options))
    main.main(given[1:], standalone_mode=False)
    with override_settings(
        ASGI_APPLICATION=APPLICATION, SERVE={"SERVER": "uvicorn", "WORKERS": 4}
    ):
        call_command("serve", "127.0.0.1:8000")

    assert given[:2] == ["uvicorn", APPLICATION]
    (line,), (options,) = parsed, started
    logging = {"log_config", "access_log"}
    assert {name: line[name] for name in options if name not in logging} == {
        name: value for name, value in options.items() if name not in logging
    }
    assert (options["log_config"]["version"], options["access_log"]) == (1, False)


def test_serve_gives_granian_the_command_lines_of_the_reference(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``serve`` starts Granian as "Server limits"' two lines do.

    ``logconfig`` writes ``LOGGING``, which Granian's own parser reads with
    the rest of its line; each option ``serve`` gives must be what they
    give, with ``SERVE = {"WORKERS": 4, "WEBSOCKETS": False}``, the
    reference's API taking no WebSockets.
    """
    from granian import cli

    written, served = reference_block(
        "Granian, the same, with `LOGGING` written for its own process first:"
    ).split("\n", 1)
    given = shlex.split(served)
    file = shlex.split(written)[-1]
    logging_config = build_logging_config(log_format="json", level="INFO")
    parsed: list[dict[str, Any]] = []
    started: list[dict[str, Any]] = []

    def recorder(made: list[dict[str, Any]]) -> type:
        class Recorded:
            def __init__(self, target: str, **options: Any) -> None:  # noqa: ANN401
                made.append({"target": target, **options})

            def serve(self) -> None:
                pass

        return Recorded

    monkeypatch.setattr(cli, "Server", recorder(parsed))
    monkeypatch.setattr("granian.Granian", recorder(started))
    with override_settings(
        ASGI_APPLICATION=APPLICATION,
        LOGGING=logging_config,
        SERVE={"SERVER": "granian", "WORKERS": 4, "WEBSOCKETS": False},
    ):
        call_command("logconfig", output=tmp_path / "logging.json")
        line = [str(tmp_path / "logging.json") if arg == file else arg for arg in given]
        cli.cli.main(line[1:], standalone_mode=False)
        call_command("serve", "0.0.0.0:8000")

    assert shlex.split(written)[:4] == ["python", "manage.py", "logconfig", "--output"]
    assert given[:5] == ["granian", "--interface", "asgi", APPLICATION, "--host"]
    (from_line,), (options,) = parsed, started
    assert {name: from_line[name] for name in options} == options


_PYTHON = re.compile(r"^```python\n(.*?)^```$", re.DOTALL | re.MULTILINE)


def snippets(page: Path) -> list[tuple[int, str]]:
    """Each Python snippet of ``page``, with the line its code starts on."""
    text = page.read_text(encoding="utf-8")
    return [
        (text[: found.start()].count("\n") + 2, found[1])
        for found in _PYTHON.finditer(text)
    ]


def snippet_problems(page: Path, root: Path = ROOT) -> list[str]:
    """What is wrong with ``page``'s snippets, named from ``root``.

    A snippet that does not parse, and a name imported from domainkit that
    is not there.

    Top-level ``await`` is allowed, as in ``manage.py shell``.
    """
    problems = []
    for line, code in snippets(page):
        where = f"{page.relative_to(root)}:{line}"
        try:
            tree = compile(
                code,
                where,
                "exec",
                flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT,
            )
        except SyntaxError as exc:
            problems.append(f"{where}: {exc.msg} (line {exc.lineno} of the snippet)")
            continue
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.ImportFrom)
                and node.level == 0
                and (node.module or "").split(".")[0] == "domainkit"
            ):
                continue
            module = import_module(str(node.module))
            for alias in node.names:
                if not hasattr(module, alias.name):
                    try:
                        import_module(f"{node.module}.{alias.name}")
                    except ImportError:
                        problems.append(f"{where}: {node.module} has no {alias.name}")
    return problems


@pytest.mark.filterwarnings(  # The pages of a deprecated API show its imports.
    "ignore::domainkit.deprecation.DomainkitDeprecationWarning"
)
def test_every_python_snippet_parses_and_imports_what_is_there() -> None:
    """A reader can paste a snippet: it is Python, and its imports exist."""
    assert [
        problem
        for page in pages()
        if "adr" not in page.parts
        for problem in snippet_problems(page)
    ] == []


def test_a_snippet_that_does_not_parse_or_import_is_named(tmp_path: Path) -> None:
    """The line, and what is wrong.

    The page is written under the test's own directory, never the
    repository's ``docs/``, which the other tests read (A28-TEST-10).
    """
    page = tmp_path / "docs" / "_snippet_probe.md"
    page.parent.mkdir()
    page.write_text(
        "# Probe\n\n```python\nf(...,)\nx = {..., 1: 2}\n```\n\n"
        "```python\nfrom domainkit.tenancy import nothing_here\n```\n",
        encoding="utf-8",
    )
    found = snippet_problems(page, root=tmp_path)

    assert found == [
        "docs/_snippet_probe.md:4: invalid syntax (line 2 of the snippet)",
        "docs/_snippet_probe.md:9: domainkit.tenancy has no nothing_here",
    ]


_TITLED = re.compile(r'^```\S* title="(?P<path>[^"]+)"$', re.MULTILINE)
_SECTION_START = re.compile(r"^#{1,6} .*$", re.MULTILINE)


def unnamed_files(text: str) -> list[str]:
    """The files that the page's titled blocks name in their title only.

    GitHub shows a block's language, not its title, so the prose since the
    heading above the block names the file too, in a code span. A ``*`` in
    a title, a migration's revision, stands for any part of a file name;
    " (new file)" and " (whole file)" after it are not part of the name.
    """
    unnamed = []
    for found in _TITLED.finditer(text):
        path = re.sub(r" \((?:new|whole) file\)$", "", found["path"])
        prose = _SECTION_START.split(_FENCE.sub("", text[: found.start()]))[-1]
        name = re.escape(path).replace(r"\*", r"[^`/]+")
        if not any(
            re.fullmatch(name, span) for span in re.findall(r"`([^`]+)`", prose)
        ):
            unnamed.append(path)
    return unnamed


def test_every_titled_block_names_its_file_where_github_shows_it() -> None:
    """A reader on GitHub sees which file each block makes or changes."""
    assert [
        f"{page.relative_to(ROOT)}: {path}"
        for page in pages()
        if "adr" not in page.parts
        for path in unnamed_files(page.read_text(encoding="utf-8"))
    ] == []


def test_a_file_named_only_in_its_title_is_found() -> None:
    """The prose of the block's own section counts, not an earlier one's."""
    page = (
        "## One\n\nMake `a.py`:\n\n"
        '```python title="a.py (new file)"\nx = 1\n```\n\n'
        "## Two\n\n```bash\n# b.py\n```\n\nMake this new file:\n\n"
        '```python title="b.py"\nx = 1\n```\n\n'
        "Edit `migrations/0002_<id>_x.py`:\n\n"
        '```python title="migrations/0002_*_x.py"\nx = 1\n```\n\n'
        "Edit `a.py` again:\n\n"
        '```python title="c/a.py"\nx = 1\n```\n\n'
        "Replace `d.py`:\n\n"
        '```python title="d.py (whole file)"\nx = 1\n```\n'
    )

    assert unnamed_files(page) == ["b.py", "c/a.py"]


WHEN = "## When to use it, and when not to"
CHOSEN = (
    "resources.md",
    "validation.md",
    "contrib/messaging.md",
    "contrib/webhooks.md",
    "contrib/audit.md",
    "contrib/idempotency.md",
    "contrib/evidence.md",
    "contrib/keys.md",
    "contrib/accounting.md",
    "contrib/approvals.md",
    "contrib/limits.md",
    "auth/step-up.md",
    "auth/actions.md",
    "tenancy.md",
    "uploads.md",
    "databases.md",
)
"""The key features' pages, which say when not to use them (A28-DX-05)."""


@pytest.mark.parametrize("name", CHOSEN)
def test_each_key_feature_says_when_to_use_it_and_what_instead(name: str) -> None:
    """Right after its opening, a page names the needs it does not serve.

    The section comes before the first example, and links what to use
    instead; the decision guide links the page.
    """
    text = (DOCS / name).read_text(encoding="utf-8")
    [first] = re.findall(r"^## .*$", text, re.MULTILINE)[:1]
    when = section_of(text, WHEN)

    assert first == WHEN
    assert re.search(r"\*\*Do not (?:use|shard|read|keep)", when), name
    assert re.search(r"\]\([^)#]*\.md", when), f"{name}: link what to use instead"
    assert f"]({name}" in (DOCS / "choosing.md").read_text(encoding="utf-8")


BUDGETS = ROOT / "benchmarks" / "budgets.toml"
_RUNG_ROW = re.compile(
    r"^\| `(?P<rung>[\w-]+)` \| [^|]+ \| (?P<calls>[\d,]+)(?: \([\d,]+\))? "
    r"\| (?P<trips>\d+/\d+/\d+/\d+) \| (?P<modules>[\d,]+) \| [\d.,]+ \|$",
    re.MULTILINE,
)


def test_the_ladders_table_shows_the_budgets_ci_holds() -> None:
    """Each rung's calls, round trips, and modules are its budgets (A28-PERF-09)."""
    page = (DOCS / "performance.md").read_text(encoding="utf-8")
    written = tomllib.loads(BUDGETS.read_text(encoding="utf-8"))
    budgets = written["rungs"]
    shown = {
        row["rung"]: (
            int(row["calls"].replace(",", "")),
            row["trips"],
            int(row["modules"].replace(",", "")),
        )
        for row in _RUNG_ROW.finditer(section_of(page, "## What a request costs"))
    }

    assert shown == {
        rung: (
            budget["calls"],
            "/".join(
                str(budget[measure])
                for measure in ("statements", "transactions", "checkouts", "pings")
            ),
            budget["modules"],
        )
        for rung, budget in budgets.items()
    }
    # The budgets the page quotes "as the file holds them now".
    gate = section_of(page, "## Budgets and the CI gate")
    [quoted] = re.findall(r"^```toml\n(.*?)^```$", gate, re.DOTALL | re.MULTILINE)
    held = tomllib.loads(quoted)
    assert held["tolerance"] == written["tolerance"]
    assert held["rungs"] == {name: budgets[name] for name in held["rungs"]}
