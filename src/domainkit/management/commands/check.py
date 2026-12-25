"""``check``: validate the project without starting a server.

Every finding is a ``domainkit.checks.CheckMessage`` with an id. Errors
fail the command, all of them listed at once; warnings are listed, except
those ``SILENCED_CHECKS`` names. ``check --deploy`` checks a staging or
production configuration for a deployment pipeline: there, warnings fail
the command too.
"""

import importlib.util
from argparse import ArgumentParser
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Final

from fastapi import FastAPI

from domainkit.apps import registry
from domainkit.apps.hooks import on_deployment_warnings, unregistered_methods
from domainkit.architecture import check_domains, iter_names
from domainkit.cache.handler import deployment_warnings as cache_deployment_warnings
from domainkit.checks import CheckMessage, Level, describe, probes_left_out, silence
from domainkit.conf import settings
from domainkit.conf.global_settings import DEPLOYED_ENVIRONMENTS
from domainkit.db import migrations
from domainkit.db.connections import pool_sizing_warnings
from domainkit.ddd import event_bus
from domainkit.documents.base import flags_statement
from domainkit.http import websockets
from domainkit.http.application import (
    application_problems,
    backend_warnings,
    build_application,
)
from domainkit.http.blocking import awaited_sync, sync_calls
from domainkit.http.live import unchecked_routes
from domainkit.http.live_events import fanout_warnings
from domainkit.http.servers import (
    keep_alive_warnings,
    server_keep_alive,
    unix_socket_warnings,
)
from domainkit.management.base import BaseCommand, CommandError
from domainkit.tenancy import shared_apps, unsaid_throttles


class Command(BaseCommand):
    """Load settings, domains, routes, and middleware; enforce layer rules."""

    help = (
        "Validate settings, installed domains, routes and their access rules, "
        "middleware, the dependency rules between domain layers, and the "
        "migration history; warn about migrations a database does not have yet "
        "(outside staging and production), route handlers and dependencies that "
        "run on the thread pool, and event handlers and tasks that would "
        "block the event loop, and about weak choices in staging and "
        "production, and say how HTTPS reaches the application there. With "
        "--deploy, warnings fail too."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        """``--deploy``: fail on warnings, for a deployment pipeline."""
        parser.add_argument(
            "--deploy",
            action="store_true",
            help=(
                "check a staging or production configuration: warnings not "
                "in SILENCED_CHECKS fail the command too"
            ),
        )

    def handle(self, *, deploy: bool = False, **options: object) -> None:
        """Fail with every problem found, or report success."""
        if deploy and settings.ENVIRONMENT not in DEPLOYED_ENVIRONMENTS:
            raise CommandError(
                "check --deploy checks a deployed configuration; run it with "
                f"ENVIRONMENT set to staging or production, not "
                f"{settings.ENVIRONMENT!r}."
            )
        app = build_application()
        problems = application_problems(app)
        problems.extend(
            CheckMessage("architecture.E001", str(violation))
            for violation in check_domains(settings.INSTALLED_DOMAINS)
        )
        problems.extend(
            CheckMessage(
                "migrations.E001",
                f"Migrations of {target!r} have {len(heads)} heads "
                f"({', '.join(sorted(heads))}); run 'manage.py makemigrations "
                "--merge'.",
            )
            for target in migrations.migration_targets()
            if len(heads := migrations.heads(target)) > 1
        )
        if problems:
            raise CommandError(_listed("System check found problems", problems))
        found = _warnings(app)
        # Infos (``<label>.I001``) say what is under way: listed, never refused.
        infos = [each for each in found if _is_info(each)]
        found = [each for each in found if not _is_info(each)]
        warnings = silence(found, settings.SILENCED_CHECKS)
        if deploy and warnings:
            raise CommandError(
                _listed("System check --deploy refuses these warnings", warnings)
            )
        labels = ", ".join(config.label for config in registry) or "none"
        plural = "s" if len(warnings) > 1 else ""
        counted = f" and {len(warnings)} warning{plural}" if warnings else ""
        if silenced := len(found) - len(warnings):
            counted += f" ({silenced} silenced)"
        self.write(f"System check identified no issues{counted}. Domains: {labels}.")
        if settings.ENVIRONMENT in DEPLOYED_ENVIRONMENTS:
            self.write(describe(https_statement(), label="Info: "))
            if settings.DOCUMENTS.RENDERER is not None:
                self.write(describe(flags_statement(), label="Info: "))
        for info in infos:  # Nothing to silence: they never fail.
            self.write(describe(info, label="Info: "))
        for warning in warnings:
            self.write(describe(warning, label="Warning: "))


def _warnings(app: FastAPI) -> list[str]:
    """Every warning, the framework's first, then the domains', each with an id."""
    deployed = settings.ENVIRONMENT in DEPLOYED_ENVIRONMENTS
    warnings: list[str] = list(settings.deployment_warnings())
    warnings += unregistered_methods()
    warnings += _tagged("caches.W001", cache_deployment_warnings())
    warnings += _tagged("deploy.W006", pool_sizing_warnings())
    warnings += _tagged("live.W001", websockets.deployment_warnings(app))
    warnings += _tagged("live.W003", fanout_warnings(app.routes))
    warnings += [found for hook in on_deployment_warnings for found in hook.call()]
    if deployed:
        warnings += _tagged("live.W002", unchecked_routes(app.routes))
        warnings += _tagged("servers.W001", websockets.server_warnings(app))
        warnings += _tagged(
            "servers.W002", unix_socket_warnings(settings.TRUSTED_PROXIES)
        )
        warnings += keep_alive_warnings(
            settings.PROXY_IDLE_TIMEOUT, server_keep_alive()
        )
    warnings += _tagged("blocking.W001", sync_calls(app, _project_domains()))
    warnings += _tagged("blocking.W002", awaited_sync(_event_handlers()))
    warnings += _tagged("tenancy.W001", unsaid_throttles(app))
    warnings += missing_checkers(_project_domains())
    warnings += _partial_probe_lists()
    warnings += backend_warnings(app)
    if not deployed:  # A deployment migrates as it rolls out, after its checks.
        warnings += _tagged("migrations.W001", migrations.unapplied_warnings())
    warnings += shared_apps()
    return warnings


@dataclass(frozen=True, slots=True)
class _Checker:
    """A library some checked types need, and the warning when it is missing."""

    id: str
    module: str
    """What the checks import, as ``lxml.etree``."""
    names: frozenset[str]
    """The names that use it, each as ``module.name``."""
    what: str
    hint: str


_UPLOADS: Final = "domainkit.http.uploads"
_CHECKERS: Final = (
    _Checker(
        "uploads.W001",
        "pypdf",
        frozenset(
            {f"{_UPLOADS}.PDF", f"{_UPLOADS}.CHECKED_PDF", f"{_UPLOADS}.PdfCheck"}
            | {"domainkit.inspection.PdfCheck"}
        ),
        "PDF uploads are checked whole with pypdf",
        'Install the uploads extra, pip install "domainkit[uploads]", or take '
        "UNCHECKED_PDF where reading the first bytes is enough "
        "(docs/uploads.md, 'Checking documents').",
    ),
    _Checker(
        "uploads.W002",
        "lxml.etree",
        frozenset(
            {f"{_UPLOADS}.{name}" for name in ("DOCX", "XLSX", "PPTX", "OFFICE")}
            | {f"{_UPLOADS}.OfficeCheck", "domainkit.inspection.OfficeCheck"}
        ),
        "Office uploads (DOCX, XLSX, PPTX) are checked whole with lxml",
        'Install the documents extra, pip install "domainkit[documents]" '
        "(docs/uploads.md, 'Checking documents').",
    ),
)


def missing_checkers(packages: Iterable[str]) -> list[CheckMessage]:
    """Warn where ``packages`` use a checked type whose library is not installed.

    ``PDF`` (or ``CHECKED_PDF``, or a ``PdfCheck`` of the project's own)
    needs pypdf, from the ``uploads`` extra since 3.0 (``uploads.W001``);
    ``DOCX``, ``XLSX``, ``PPTX`` and ``OFFICE`` (or an ``OfficeCheck``)
    need lxml, from the ``documents`` extra (``uploads.W002``). Without it
    every such upload fails with 500. The packages' source is read for
    the names (``architecture.iter_names``), only while a library is
    missing; nothing is imported (New in 3.1).
    """
    missing = [checker for checker in _CHECKERS if not _installed(checker.module)]
    if not missing:  # The usual case: nothing to read.
        return []
    users: dict[str, dict[str, None]] = {checker.id: {} for checker in missing}
    for package in packages:
        for module, name in iter_names(package):
            for checker in missing:
                if name in checker.names:
                    users[checker.id][module] = None
    found = []
    for checker in missing:
        if modules := users[checker.id]:
            library = checker.module.partition(".")[0]
            found.append(
                CheckMessage(
                    checker.id,
                    f"{checker.what}, and {library} is not installed: every one "
                    f"that {', '.join(sorted(modules))} accepts fails with 500 "
                    "instead of being checked.",
                    checker.hint,
                )
            )
    return found


def _installed(module: str) -> bool:
    """Whether ``module`` would import, found without importing it."""
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):  # Its package is missing, or is None.
        return False


def _event_handlers() -> list[tuple[str, Callable[..., Any]]]:
    """Every handler on the process's event bus, with what it handles."""
    return [
        (
            f"{'a durable' if durable else 'a'} handler of {event_type.__name__}",
            handler,
        )
        for event_type, handler, durable in event_bus.subscriptions()
    ]


def https_statement() -> CheckMessage:
    """What ``check`` cannot see of HTTPS, and where the scheme comes from.

    domainkit serves plain HTTP: TLS ends in front of it, where no setting
    reaches. A request counts as HTTPS (for the origin check of cookie
    logins, and the URLs the application builds) only when a trusted proxy
    says so, so the statement names the header it reads, or says that
    nothing will.
    """
    header = settings.PROXY_SCHEME_HEADER
    if settings.TRUSTED_PROXIES and header is not None:
        source = (
            f"from the {header} header of TRUSTED_PROXIES only, so the proxy "
            f"must set it, over a caller's"
        )
    else:
        missing = "TRUSTED_PROXIES is empty"
        if header is None:
            missing = "PROXY_SCHEME_HEADER is None"
        source = (
            f"from the connection alone ({missing}), so every request counts "
            "as plain HTTP, even one a proxy received over HTTPS"
        )
    return CheckMessage(
        "security.I001",
        "HTTPS is not checked: the application serves plain HTTP, and TLS "
        f"must end in front of it. It takes a request's scheme {source}.",
        "Redirect plain HTTP to HTTPS at the proxy, and keep SECURE_HSTS_SECONDS "
        "set (docs/security.md, 'The edge').",
    )


def _is_info(message: str) -> bool:
    """Whether ``message`` is an info (``<label>.I001``), which never fails a check."""
    return isinstance(message, CheckMessage) and message.level is Level.INFO


PROBE_LISTS: Final = (
    "RATE_LIMIT_EXEMPT_PATHS",
    "CONCURRENCY_EXEMPT_PATHS",
    "ACCESS_LOG_QUIET_PATHS",
)
"""The framework's lists of exact paths that add to ``PROBE_PATHS`` (ADR 0186)."""


def _partial_probe_lists() -> list[str]:
    """``probes.W001``: a list that names some of ``PROBE_PATHS``, not all.

    Before 2.9 such a list left the others out on purpose, or kept the old
    default (``/metrics`` was logged at INFO); since, ``PROBE_PATHS``
    exempts them all, whatever it says (``probes_left_out``). The auth app
    checks ``AUTH.AUTHENTICATION_EXEMPT_PATHS`` so (``on_deployment_warnings``).
    """
    probes = settings.PROBE_PATHS
    found = (
        probes_left_out(name, getattr(settings, name), probes) for name in PROBE_LISTS
    )
    return [each for each in found if each is not None]


def _tagged(check_id: str, messages: Iterable[str]) -> list[str]:
    """``messages`` of one check, given its id."""
    return [CheckMessage(check_id, message) for message in messages]


def _listed(heading: str, messages: list[str]) -> str:
    """``heading``, then each message with its id and hint, one per line."""
    return f"{heading}:\n" + "\n".join(describe(message) for message in messages)


def _project_domains() -> list[str]:
    """The installed domains that are the project's, not domainkit's own."""
    return [
        name for name in settings.INSTALLED_DOMAINS if not name.startswith("domainkit.")
    ]
