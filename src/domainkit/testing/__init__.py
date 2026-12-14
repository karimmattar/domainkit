"""pytest plugin for domainkit projects: test settings, databases, clients.

Enable it, and name the test settings, in the project's ``pyproject.toml``::

    [tool.pytest.ini_options]
    addopts = "-p domainkit.testing"
    domainkit_settings = "config.settings.test"

The ``.env`` file is never read during tests. The database fixtures empty
every database the settings name, so they refuse settings whose
``ENVIRONMENT`` is not ``"test"``. The fixtures:

``database``
    Session-wide: makes the test databases (``test_<name>`` on PostgreSQL,
    dropped after the run unless ``--keepdb``; a temporary file for
    in-memory SQLite), and migrates them up, down to base, and up again,
    which proves every revision reversible. Yields the default's URL.
``db``
    The migrated databases, put back as ``migrate`` left them before the
    test: whatever earlier tests committed is gone, and the rows
    ``migrate`` wrote (content types, permissions) are there. Request it in
    tests that reach the database without a client: a test that did not
    request it is refused the databases (``DatabaseAccessRefused``).
``database_blocker``
    Session-wide: ``with database_blocker.unblock():`` lets a fixture wider
    than one test reach the databases, as pytest-django's
    ``django_db_blocker`` does.
``client``, ``async_client``
    A ``TestClient`` (an ``AsyncTestClient``) for the project's application,
    lifespan included, on the ``db`` databases. Requests send no credentials.
``live_server``
    ``live_server.url``: the application served by uvicorn on a port of the
    test process, for browsers and other processes, on the ``db``
    databases, with ``127.0.0.1`` added to ``ALLOWED_HOSTS``. Started for
    the test, lifespan included, and stopped after it.
``client_for``, ``async_client_for``
    ``client_for("shop.view_product", ...)``: a client of the same
    application that authenticates as a new user granted those
    permissions. Keyword arguments set the user's fields
    (``is_staff=True``); the username is unique unless given. Needs
    ``domainkit.contrib.auth``. The async one is awaited.
``admin_client``, ``async_admin_client``
    A client that authenticates as a new superuser.
``freeze_time``
    ``clock = freeze_time("2026-01-01")``: the framework's clock stands at
    that moment (or ticks from it, ``tick=True``) until the test ends;
    ``clock.tick()`` and ``clock.move_to()`` move it.
``assert_num_queries``, ``assert_max_queries``
    ``with assert_num_queries(3):``: fail unless the block runs exactly
    three SQL statements (at most three), listing those it ran.
``settings``
    ``settings.DEBUG = True``: the setting is changed, and validated, until
    the test ends, as ``override_settings`` changes it for a block;
    ``del settings.CACHES`` restores a default.

``@pytest.mark.allow_database`` lets a test reach the databases without
``db``, as every test could until 0.13: they are not put back first. The
ini option ``domainkit_allow_database = true`` does it for every test.

``pytest --detect-blocking`` fails a test that holds its event loop for
``--blocking-seconds`` (0.1) or more in one step (``domainkit.testing.blocking``).

The async fixtures need async tests run by AnyIO (``pytest.mark.anyio``).
Since 2.11, the engines of an async test's loop are disposed once the test
and its fixtures are done: what it opened without ``async_client`` leaves
no connection open on the server.
Memory caches (``memory://``) are emptied before every test, so no test
sees what another one cached. Redis caches are left alone. The memory
backends' outboxes (``mail.outbox``, ``sms_outbox``, ``push_outbox``) are
emptied too, every ``Factory`` numbers its objects from 0 again, the
throttled logs forget what they held back, and the principal cache is
empty. Once the domains are loaded, the subscriptions, hooks, tasks, and metric
refreshers a test adds are dropped when it ends. Error reports and queued
logs are sent before the next test starts; call
``domainkit.reporting.flush_reports()`` before checking what a test reported.
Each of these goes through a public reset, which a project's own fixtures
may call too.
"""

import inspect
import os
import sys
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Generator,
    Iterator,
    Mapping,
)
from contextlib import ExitStack
from types import MappingProxyType
from typing import Any, Final

import pytest

from domainkit.apps import registry
from domainkit.cache import caches
from domainkit.clock import FrozenClock, Moment, freeze_time
from domainkit.conf import UNSET, override_settings
from domainkit.conf import settings as current_settings
from domainkit.conf.env import project_prefix
from domainkit.db import connections
from domainkit.db.snapshots import Snapshot, restore_snapshot, take_snapshot
from domainkit.ddd import event_bus
from domainkit.http import get_asgi_application
from domainkit.log import flush_logs, reset_throttled
from domainkit.management.base import run_async
from domainkit.money import currencies_kept
from domainkit.reporting import flush_reports

from . import blocking
from .authenticators import (
    Authenticator,
    UnexpectedResponse,
    approve_request,
    authorize_act,
    confirm_authorization,
    confirm_sca,
    enrol_totp,
    step_up,
    totp_code,
)
from .clients import (
    AsyncTestClient,
    TestClient,
    browser_session_for,
    token_for,
    user_token,
)
from .databases import IN_MEMORY, REFUSAL, DatabaseBlocker, migrated_database, worker_id
from .factories import (
    Factory,
    LazyAttribute,
    LazyFunction,
    Maybe,
    MoneyFactory,
    RelatedFactory,
    SelfAttribute,
    Sequence,
    SubFactory,
    Trait,
    post_generation,
)
from .live import LIVE_HOST, LiveServer
from .queries import CapturedQueries, assert_max_queries, assert_num_queries

__all__ = [
    "IN_MEMORY",
    "AsyncClientFor",
    "AsyncTestClient",
    "Authenticator",
    "CapturedQueries",
    "ClientFor",
    "DatabaseBlocker",
    "Factory",
    "FreezeTime",
    "FrozenClock",
    "LazyAttribute",
    "LazyFunction",
    "LiveServer",
    "Maybe",
    "MoneyFactory",
    "RelatedFactory",
    "SelfAttribute",
    "Sequence",
    "SettingsOverrides",
    "SubFactory",
    "TestClient",
    "Trait",
    "UnexpectedResponse",
    "approve_request",
    "assert_max_queries",
    "assert_num_queries",
    "authorize_act",
    "browser_session_for",
    "confirm_authorization",
    "confirm_sca",
    "enrol_totp",
    "freeze_time",
    "migrated_database",
    "post_generation",
    "step_up",
    "token_for",
    "totp_code",
    "user_token",
]

SETTINGS_INI: Final = "domainkit_settings"
ALLOW_DATABASE_INI: Final = "domainkit_allow_database"
ALLOW_DATABASE_MARK: Final = "allow_database"
ENGINES_CLOSED: Final = "_engines_closed"
"""The fixture every async test requests first, to dispose its loop's engines last."""
_REFUSED_BEFORE: Final = pytest.StashKey[str | None]()
"""What ``connections`` refused before the plugin did, put back at the end."""
OUTBOXES: Final = (
    ("domainkit.contrib.mail.backends", "outbox"),
    ("domainkit.contrib.notifications.backends", "sms_outbox"),
    ("domainkit.contrib.notifications.backends", "push_outbox"),
)
"""Where the memory backends keep what they sent: (module, list)."""
RESETS: Final = (
    ("domainkit.contrib.auth.principals", "invalidate_all"),
    ("domainkit.contrib.mail.admins", "reset_reports"),
    ("domainkit.contrib.notifications.push", "reset_tokens"),
    ("domainkit.outbound.client", "reset_circuits"),
    ("domainkit.ledger.handler", "ledgers.reset"),
    ("domainkit.storage.handler", "storages.reset"),
)
"""What forgets a module's state before each test: (module, dotted function)."""
_KEPT: Final = pytest.StashKey["Kept"]()
"""The registrations a test's run keeps, put back after its teardown."""
KEPT: Final = (
    ("domainkit.apps.hooks", "hooks_kept"),
    ("domainkit.contrib.flags.store", "declared_kept"),
    ("domainkit.contrib.messaging.registry", "tasks_kept"),
    ("domainkit.http.metrics", "refreshers_kept"),
    ("domainkit.money", "currencies_kept"),
)
"""What puts a module's registrations back after each test: (module, function)."""

type ClientFor = Callable[..., TestClient]
type AsyncClientFor = Callable[..., Awaitable[AsyncTestClient]]
type FreezeTime = Callable[..., FrozenClock]


class SettingsOverrides:
    """The ``settings`` fixture: settings changed until the test ends.

    ``settings.DEBUG = True`` overrides one, validated as
    ``override_settings`` validates it; ``del settings.CACHES`` puts its
    default back. Reading an attribute reads the current setting, read-only:
    a mapping changed in place would change the settings of every later
    test, unvalidated (TEST-19), so ``settings.CACHES["x"] = ...`` raises
    ``TypeError``; assign the whole setting instead
    (``settings.CACHES = {**settings.CACHES, "x": ...}``). The changes are
    undone in reverse order when the test ends, as pytest-django's
    ``settings`` fixture undoes them.
    """

    def __init__(self, stack: ExitStack) -> None:
        """Keep the changes on ``stack``, which the fixture closes."""
        object.__setattr__(self, "_stack", stack)

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - any setting.
        """The current value of setting ``name``, its mappings and lists read-only."""
        return _read_only(getattr(current_settings, name))

    def __setattr__(self, name: str, value: object) -> None:
        """Change setting ``name`` until the test ends.

        Raises:
            ImproperlyConfigured: The settings refuse the value.
        """
        self._stack.enter_context(override_settings(**{name: value}))

    def __delattr__(self, name: str) -> None:
        """Put setting ``name``'s default back until the test ends."""
        self._stack.enter_context(override_settings(**{name: UNSET}))


def _read_only(value: object) -> Any:  # noqa: ANN401 - any setting.
    """``value`` with its mappings, lists and sets made read-only, all the way down.

    Mappings become ``MappingProxyType`` views of copies, lists tuples, and
    sets frozensets; anything else is returned as it is.
    """
    if isinstance(value, Mapping):
        return MappingProxyType({key: _read_only(item) for key, item in value.items()})
    if isinstance(value, list | tuple):
        return tuple(_read_only(item) for item in value)
    if isinstance(value, set | frozenset):
        return frozenset(_read_only(item) for item in value)
    return value


def pytest_addoption(parser: pytest.Parser) -> None:
    """Declare the ini options, ``--keepdb``, and ``--detect-blocking``."""
    parser.addini(SETTINGS_INI, "Settings module for the tests (config.settings.test)")
    parser.addini(
        ALLOW_DATABASE_INI,
        "Let every test reach the databases without requesting db, as before "
        "0.13 (false)",
        type="bool",
        default=False,
    )
    group = parser.getgroup("domainkit")
    group.addoption(
        "--keepdb",
        action="store_true",
        help="Keep the PostgreSQL test databases for the next run, and only "
        "migrate them up.",
    )
    blocking.add_options(group)


def pytest_configure(config: pytest.Config) -> None:
    """Select the test settings, keep the ``.env`` out, and refuse the databases.

    The databases stay refused for the whole run, outside the moments a
    fixture or a test asked for them (``database_blocker``).
    """
    prefix = project_prefix()
    if module := config.getini(SETTINGS_INI):
        os.environ[f"{prefix}SETTINGS_MODULE"] = str(module)
    os.environ[f"{prefix}ENV_FILE"] = ""
    config.addinivalue_line(
        "markers",
        f"{ALLOW_DATABASE_MARK}: the test may reach the test databases without "
        f"requesting db; they are not put back first",
    )
    if not config.getini(ALLOW_DATABASE_INI):
        config.stash[_REFUSED_BEFORE] = connections.refusal
        connections.refuse(REFUSAL)
    blocking.configure(config)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Give a test marked ``allow_database`` the test databases, first of all.

    So what it reaches are the databases ``database`` made, never the ones
    the settings name, whichever test runs first. An async test run by
    AnyIO gets ``_engines_closed`` first of all (since 2.11), so that it is
    torn down last, on the test's loop. A test that is not a coroutine
    does not, though a module's ``pytestmark`` marks it ``anyio`` too.
    """
    for item in items:
        names = getattr(item, "fixturenames", None)
        if names is None:
            continue
        if _run_by_anyio(item) and ENGINES_CLOSED not in names:
            names.insert(0, ENGINES_CLOSED)
        if item.get_closest_marker(ALLOW_DATABASE_MARK) is None:
            continue
        if "database" not in names:
            names.insert(0, "database")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item) -> Generator[None, object, object]:
    """Reset module state around each test; allow a marked test the databases.

    Before the test, the throttled logs and the principal cache forget what
    they hold, and every factory numbers from 0 again: before any of the
    test's fixtures, a module's too. Once the domains are loaded
    (``registry.ready``), the subscriptions, hooks, tasks, and refreshers the
    test adds are dropped after it; the test that loads them keeps what their
    ``ready()`` registered. Currencies a test registers before then are
    dropped after it too.
    A test marked ``allow_database`` reaches the databases from its first
    fixture to its last teardown, as 0.12 let it; they are not put back
    first. A hook, not autouse fixtures: each of those costs every test.
    """
    reset_throttled()
    _reset_sequences()
    for module, name in RESETS:
        if (loaded := sys.modules.get(module)) is not None:
            target: Any = loaded
            for part in name.split("."):
                target = getattr(target, part)
            target()
    with ExitStack() as stack:
        item.stash[_KEPT] = kept = Kept()
        stack.callback(kept.stack.close)
        if registry.ready:
            kept.keep()
        else:  # Currencies registered by hand; the domains' ready() keeps its own.
            stack.enter_context(currencies_kept(unless=lambda: registry.ready))
        if item.get_closest_marker(ALLOW_DATABASE_MARK) is not None:
            stack.enter_context(DatabaseBlocker().unblock())
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, object, object]:
    """Keep the registrations from here if the test's setup loaded the domains.

    So a client fixture's first ``setup()`` keeps what ``ready()``
    registered, and what the test's body adds still ends with it. A body
    that loads the domains itself keeps what it registers.
    """
    kept = item.stash.get(_KEPT, None)
    if kept is not None and not kept.keeping and registry.ready:
        kept.keep()
    return (yield)


class Kept:
    """The subscriptions, hooks, tasks, refreshers, and currencies kept for a test."""

    def __init__(self) -> None:
        """Keep nothing yet."""
        self.stack = ExitStack()
        self.keeping = False

    def keep(self) -> None:
        """Keep them as they are now, until ``stack`` closes."""
        self.keeping = True
        self.stack.enter_context(event_bus.subscriptions_kept())
        for module, name in KEPT:
            if (loaded := sys.modules.get(module)) is not None:
                self.stack.enter_context(getattr(loaded, name)())


def pytest_unconfigure(config: pytest.Config) -> None:
    """Put back what ``connections`` refused before the run."""
    if _REFUSED_BEFORE in config.stash:
        if (previous := config.stash[_REFUSED_BEFORE]) is None:
            connections.allow()
        else:
            connections.refuse(previous)


@pytest.fixture(autouse=True)
def empty_memory_caches() -> None:
    """Start every test with empty memory caches."""
    caches.reset()


@pytest.fixture(autouse=True)
def empty_outboxes() -> None:
    """Start every test with the memory backends' outboxes empty, as Django does.

    Only those of modules already imported: no other one holds anything.
    """
    for module, name in OUTBOXES:
        if (loaded := sys.modules.get(module)) is not None:
            getattr(loaded, name).clear()


@pytest.fixture(autouse=True)
def fresh_sequences() -> None:
    """Number every factory's objects from 0 again, whatever ran before.

    After the fixtures of wider scopes, so a test's own objects start at 0;
    ``pytest_runtest_protocol`` did so before them too, so theirs do.
    """
    _reset_sequences()


def _reset_sequences() -> None:
    """Number every factory's objects from 0 again."""
    factories = Factory.__subclasses__()
    while factories:
        factory = factories.pop()
        factory.reset_sequence()
        factories.extend(factory.__subclasses__())


@pytest.fixture(autouse=True)
def reports_and_logs_written() -> Iterator[None]:
    """Send a test's error reports, and write its logs, before the next test.

    Reporters and log handlers run on threads of their own; this keeps what
    one test reported out of the next one's assertions.
    """
    yield
    flush_reports()
    flush_logs()


def _run_by_anyio(item: pytest.Item) -> bool:
    """Whether AnyIO runs ``item`` on a loop: a coroutine test marked ``anyio``."""
    function = getattr(item, "obj", None)
    return item.get_closest_marker("anyio") is not None and (
        inspect.iscoroutinefunction(function) or inspect.isasyncgenfunction(function)
    )


@pytest.fixture(name=ENGINES_CLOSED)
async def _engines_closed() -> AsyncIterator[None]:
    """Dispose the test loop's engines once the test and its fixtures are done.

    Every async test runs on a loop of its own, and each loop has engines
    of its own: one that opened units of work without ``async_client``,
    whose lifespan closes them, left its pool's connections open on the
    server, and on PostgreSQL they added up past ``max_connections`` (user
    report M1). Requested first by every test marked ``anyio`` (since
    2.11), so torn down last: ``connections.close_all()`` on the test's
    loop.
    """
    yield
    await connections.close_all()


@pytest.fixture(scope="session")
def database_blocker() -> DatabaseBlocker:
    """Refuse the test databases, or allow them for a block."""
    return DatabaseBlocker()


@pytest.fixture(scope="session")
def database(
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
    database_blocker: DatabaseBlocker,
) -> Iterator[str]:
    """The migrated test database's URL.

    The databases are reached while they are made and dropped, not between.
    """
    keepdb = bool(request.config.getoption("keepdb"))
    scratch = tmp_path_factory.mktemp("database")
    made = migrated_database(scratch, keepdb=keepdb, worker=worker_id())
    with database_blocker.unblock():
        url = made.__enter__()
    try:
        yield url
    finally:
        with database_blocker.unblock():
            made.__exit__(None, None, None)


@pytest.fixture(scope="session")
def _migrated_rows(database: str, database_blocker: DatabaseBlocker) -> Snapshot:
    """Every table's rows, as ``migrate`` left them."""
    with database_blocker.unblock():
        return run_async(take_snapshot())


@pytest.fixture
def db(_migrated_rows: Snapshot, database_blocker: DatabaseBlocker) -> Iterator[None]:
    """Put the test databases back as ``migrate`` left them; allow them in the test."""
    with database_blocker.unblock():
        run_async(restore_snapshot(_migrated_rows))
        yield


@pytest.fixture
def client(db: None) -> Iterator[TestClient]:
    """Serve the project's application on the test database."""
    with TestClient(get_asgi_application()) as test_client:
        yield test_client


@pytest.fixture
def live_server(db: None, settings: SettingsOverrides) -> Iterator[LiveServer]:
    """Serve the project's application on a port of this process, for one test.

    The host goes through the ``settings`` fixture, so it is undone with
    the test's other changes, in reverse order, however the fixtures were
    ordered (SEC-13b-1).
    """
    settings.ALLOWED_HOSTS = [*current_settings.ALLOWED_HOSTS, LIVE_HOST]
    with LiveServer(get_asgi_application()) as server:
        yield server


@pytest.fixture
def client_for(client: TestClient) -> ClientFor:
    """Make clients that authenticate as new users with permissions."""
    return client.authenticated


@pytest.fixture
def admin_client(client: TestClient) -> TestClient:
    """A client that authenticates as a new superuser."""
    return client.authenticated(is_superuser=True)


@pytest.fixture
async def async_client(db: None) -> AsyncIterator[AsyncTestClient]:
    """Serve the project's application in the test's event loop."""
    async with AsyncTestClient(get_asgi_application()) as test_client:
        yield test_client


@pytest.fixture
async def async_client_for(
    async_client: AsyncTestClient,
) -> AsyncIterator[AsyncClientFor]:
    """Make async clients that authenticate as new users with permissions."""
    made: list[AsyncTestClient] = []

    async def make(
        *permissions: str,
        **fields: Any,  # noqa: ANN401 - the user model's fields.
    ) -> AsyncTestClient:
        made.append(await async_client.authenticated(*permissions, **fields))
        return made[-1]

    yield make
    for client in made:
        await client.aclose()


@pytest.fixture
async def async_admin_client(async_client_for: AsyncClientFor) -> AsyncTestClient:
    """An async client that authenticates as a new superuser."""
    return await async_client_for(is_superuser=True)


@pytest.fixture(name="freeze_time")
def _freeze_time() -> Iterator[FreezeTime]:
    """Freeze the framework's clock until the test ends."""
    started: list[FrozenClock] = []

    def freeze(when: Moment | None = None, *, tick: bool = False) -> FrozenClock:
        started.append(freeze_time(when, tick=tick).start())
        return started[-1]

    yield freeze
    for clock in reversed(started):
        clock.stop()


@pytest.fixture(name="settings")
def _settings() -> Iterator[SettingsOverrides]:
    """Change settings until the test ends: ``settings.DEBUG = True``."""
    with ExitStack() as stack:
        yield SettingsOverrides(stack)


@pytest.fixture(name="assert_num_queries")
def _assert_num_queries() -> Callable[..., CapturedQueries]:
    """``with assert_num_queries(n):`` checks the block runs ``n`` statements."""
    return assert_num_queries


@pytest.fixture(name="assert_max_queries")
def _assert_max_queries() -> Callable[..., CapturedQueries]:
    """``with assert_max_queries(n):`` checks the block runs at most ``n``."""
    return assert_max_queries
