"""Framework settings and their defaults (Django's ``global_settings``).

Every UPPERCASE name in the selected settings module is validated here. A name
the framework does not declare must belong to an installed domain (see
``DomainConfig.settings_class``) or to the project's own ``SETTINGS_CLASS``,
so a misspelled setting fails at startup instead of being silently ignored.
"""

import re
from collections.abc import Callable, Iterator, Mapping
from ipaddress import ip_address
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Final, Literal, NamedTuple, Self
from urllib.parse import SplitResult, parse_qs, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    IPvAnyNetwork,
    SecretStr,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from domainkit.checks import (
    MAX_SILENCED_CHECKS,
    CheckFailed,
    CheckMessage,
    validate_silenced,
)
from domainkit.conf.env import project_root
from domainkit.utils.rates import parse_rate
from domainkit.utils.redis_urls import REDIS_SCHEMES as REDIS_SCHEMES
from domainkit.utils.redis_urls import SENTINEL_SCHEMES, parse_redis_url

DEFAULT_DB_ALIAS: Final = "default"
HIDDEN: Final = "**********"
"""What ``repr`` and dumps of the settings show for domain settings."""

Environment = Literal["local", "test", "staging", "production"]
DEPLOYED_ENVIRONMENTS: Final = frozenset({"staging", "production"})
"""Environments held to the deployment checks in ``Settings``."""

SECRET_KEY_MIN_LENGTH: Final = 50
SECRET_KEY_MIN_CHARACTERS: Final = 5
"""Different characters a deployed ``SECRET_KEY`` needs, at the least."""
DEVELOPMENT_KEY_PREFIXES: Final = ("domainkit-insecure-", "django-insecure-")
"""Start keys made for development; staging and production refuse them."""
LANGUAGE_PATTERN: Final = r"^[a-z]{2,3}(-[a-z0-9]{2,8})*$"
"""A language code in settings: lower case, as ``ar`` or ``pt-br``."""

MAX_REAUTH_INTERVAL: Final = 3600.0
"""The longest an open live connection may go between re-checks, in seconds."""
MAX_LIFETIME: Final = 86_400.0
"""The longest a WebSocket or an event stream may stay open: a day (WEB-24)."""

RATE_LIMIT_MIDDLEWARE: Final = "domainkit.http.ratelimit.RateLimitMiddleware"
DEBUG_TOOLBAR_MIDDLEWARE: Final = "domainkit.debug.DebugToolbarMiddleware"
"""Development middleware: SQL per request, N+1 warnings, profiles."""
DEADLINE_MIDDLEWARE: Final = "domainkit.http.deadlines.DeadlineMiddleware"
"""Gives each request its ``REQUEST_TIMEOUT`` deadline."""
CONCURRENCY_MIDDLEWARE: Final = "domainkit.http.shedding.ConcurrencyLimitMiddleware"
"""Sheds requests past ``MAX_CONCURRENT_REQUESTS``."""
HEADER_VALUE: Final = r"^[\x20-\x7e]{1,4096}$"
SERVER_HEADER_VALUE: Final = (
    r"^(?:[\x21-\x7e]|[\x21-\x7e][\x20-\x7e]{0,254}[\x21-\x7e])?$"
)
"""A ``Server`` header: printable ASCII, no space at either end, up to 256; or none."""
_REFERRER: Final = (
    r"(?:no-referrer|no-referrer-when-downgrade|origin|origin-when-cross-origin|"
    r"same-origin|strict-origin|strict-origin-when-cross-origin|unsafe-url)"
)
REFERRER_POLICY: Final = rf"^{_REFERRER}(?:, ?{_REFERRER})*$"
"""``Referrer-Policy``: one of its policies, or several, comma-separated."""
CORS_NAME: Final = r"^(?:\*|[!#$%&'*+.^_`|~0-9A-Za-z-]{1,64})$"
"""A method or header name a CORS answer lists (RFC 9110 token), or ``*``."""
ORIGIN: Final = r"^(?:\*|[A-Za-z][A-Za-z0-9+.-]*://[^\s/,]{1,253})$"
DOTTED_PATH: Final = r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*){1,15}$"
BACKEND_NAME: Final = (
    r"^([A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*){1,15}"
    r"|[A-Za-z0-9][A-Za-z0-9_-]{0,63})$"
)
"""A backend's dotted path, or the name an installed package offers it by
(``domainkit.utils.module_loading.import_backend``)."""
"""A class by module and name: ``accounts.infrastructure.cache.FileStore``."""
"""A CORS origin: ``*``, or a scheme and host (and port), without a path."""
"""A header value a setting gives: printable ASCII, no line breaks, bounded."""
BACKEND_PATH: Final = (
    r"^(?:[^\W\d]\w*(?:[.:][^\W\d]\w*)+|[A-Za-z0-9][A-Za-z0-9_-]{0,63})$"
)
"""What ``import_backend`` can load: a dotted path (``module:Class`` too), or a
name an installed package offers (``RATE_LIMIT_BACKEND``, ADR 0196)."""
DEFAULT_CONTENT_SECURITY_POLICY: Final = "default-src 'none'; frame-ancestors 'none'"
"""An API answers data: nothing in it may load, run, or be framed."""
DEFAULT_PERMISSIONS_POLICY: Final = (
    "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), "
    "microphone=(), payment=(), usb=()"
)
"""No powerful browser feature for anything the API answers."""
DEFAULT_MIDDLEWARE: Final = (
    "domainkit.http.middleware.ProxyHeadersMiddleware",
    "domainkit.http.middleware.SecurityHeadersMiddleware",
    "domainkit.http.middleware.RequestContextMiddleware",
    DEADLINE_MIDDLEWARE,
    CONCURRENCY_MIDDLEWARE,
    "domainkit.http.middleware.AllowedHostsMiddleware",
    "domainkit.http.websockets.WebSocketLimitsMiddleware",
    "domainkit.http.middleware.RequestBodyLimitMiddleware",
)


def _minimal_logging() -> dict[str, Any]:
    """Leave existing logging untouched when a module does not define LOGGING."""
    return {"version": 1, "disable_existing_loggers": False}


SSLMode = Literal["disable", "require", "verify-ca", "verify-full"]
"""libpq TLS modes, minus ``allow`` and ``prefer`` (they fall back to plaintext)."""


def is_network_database(url: str) -> bool:
    """Report whether ``url`` reaches a server over the network (not SQLite)."""
    return not url.split(":", 1)[0].split("+", 1)[0].startswith("sqlite")


LEDGER_SCHEMES: Final = frozenset({"immudb", "memory"})
"""URL schemes of ledgers (``LEDGERS``); ``DATABASES`` refuses them."""
IMMUDB_PORT: Final = 3322
PGBOUNCER_PORT: Final = 6432
"""The port PgBouncer listens on unless told otherwise."""
PGBOUNCER_CACHE_ARGUMENTS: Final = (
    "statement_cache_size",
    "prepared_statement_cache_size",
    "prepare_threshold",
)
"""Driver arguments that turn prepared statements off, as PgBouncer needed."""
DEFAULT_POOL_SIZE: Final = 5
DEFAULT_MAX_OVERFLOW: Final = 10
"""SQLAlchemy's pool, when ``POOL_SIZE`` and ``MAX_OVERFLOW`` are unset."""
MAX_DATABASE_TIMEOUT: Final = 2_147_483.647
"""Seconds: PostgreSQL's longest timeout, 2147483647 milliseconds (24.8 days)."""
MAX_REQUEST_SECONDS: Final = 3600.0
"""The most seconds a request, its body, an outgoing call, or a circuit's
cooldown may be given: an hour. Longer work belongs in a task."""
MAX_BACKOFF_SECONDS: Final = 600.0
"""The longest wait before an outgoing call's retry: ten minutes."""
MAX_RESPONSE_SIZE: Final = 1_073_741_824
"""The largest answer an outgoing call may be allowed to read: 1 GiB."""
MAX_REQUESTS_AT_ONCE: Final = 100_000
"""The most requests an event loop may admit, or queue, at once."""
MAX_LOOKUP_THREADS: Final = 256
"""The most threads the URL guard may look host names up on (each holds a stack)."""
MAX_REPLICA_LAG: Final = 86_400.0
"""The longest ``MAX_LAG`` a replica may be given: a day."""


class DatabaseConfig(BaseModel):
    """One ``DATABASES`` entry: an SQLAlchemy async URL plus connection options."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    URL: SecretStr
    """``dialect+driver://user:password@host/name``; hidden in reprs and errors."""
    MIGRATION_URL: SecretStr | None = None
    """Schema-owner credentials used by ``migrate``; defaults to ``URL``."""
    ECHO: bool = False
    """Log every statement (development only)."""
    LOG_PARAMETERS: bool = False
    """Show bound values in SQL logs and error messages; they may hold secrets."""

    SSLMODE: SSLMode | None = None
    """TLS mode; None keeps the driver default. Deployments need ``verify-full``."""
    SSLROOTCERT: Path | None = None
    """CA bundle that signed the server certificate; None uses the system CAs."""
    SSLCERT: Path | None = None
    """Client certificate for mutual TLS; requires ``SSLKEY``."""
    SSLKEY: Path | None = None

    STATEMENT_TIMEOUT: float | None = Field(default=30.0, gt=0, le=MAX_DATABASE_TIMEOUT)
    """Seconds before PostgreSQL cancels a statement; migrations are exempt."""
    LOCK_TIMEOUT: float | None = Field(default=10.0, gt=0, le=MAX_DATABASE_TIMEOUT)
    """Seconds a statement may wait for a lock."""
    IDLE_IN_TRANSACTION_TIMEOUT: float | None = Field(
        default=60.0, gt=0, le=MAX_DATABASE_TIMEOUT
    )
    """Seconds an open transaction may sit idle before the server ends it."""
    CONNECT_TIMEOUT: float = Field(default=10.0, gt=0, le=MAX_DATABASE_TIMEOUT)
    """Seconds to open a connection (asyncpg's ``timeout``, libpq's)."""
    COMMAND_TIMEOUT: float | None = Field(default=None, gt=0, le=MAX_DATABASE_TIMEOUT)
    """Seconds asyncpg waits for one statement; None: ``STATEMENT_TIMEOUT`` plus 5."""
    PGBOUNCER: bool = False
    """Connect through PgBouncer's transaction pooling (no session state kept)."""

    POOL_SIZE: int | None = Field(default=None, ge=1)
    MAX_OVERFLOW: int | None = Field(default=None, ge=0)
    POOL_TIMEOUT: float | None = Field(default=None, gt=0)
    POOL_RECYCLE: int | None = Field(default=None, gt=0)
    POOL_PRE_PING: bool = True
    CONNECT_ARGS: dict[str, Any] = Field(default_factory=dict)
    """Extra driver arguments; they may not replace TLS or the timeouts above."""
    REPLICAS: tuple[str, ...] = ()
    """Aliases of read replicas of this database; read-only work goes there."""
    MAX_LAG: float | None = Field(default=None, ge=1, le=MAX_REPLICA_LAG)
    """On a replica: the most seconds it may be behind its primary and still be
    read; past it, or out of reach, read-only work reads the primary. None
    reads it however far behind (ADR 0159)."""
    TEST_NAME: str | None = None
    """The PostgreSQL database the tests create (``test_<name>`` when None)."""

    @model_validator(mode="after")
    def check_client_certificate(self) -> Self:
        """Keep the client certificate and key paired."""
        if (self.SSLCERT is None) != (self.SSLKEY is None):
            raise ValueError("SSLCERT and SSLKEY must be set together")
        return self

    @model_validator(mode="after")
    def check_not_a_ledger(self) -> Self:
        """Point ledger URLs to ``LEDGERS``, where they belong."""
        scheme = urlsplit(self.URL.get_secret_value()).scheme.split("+", 1)[0]
        if scheme in LEDGER_SCHEMES:
            raise ValueError(f"{scheme}:// is a ledger; configure it in LEDGERS")
        return self

    @model_validator(mode="after")
    def check_pgbouncer(self) -> Self:
        """PgBouncer pools PostgreSQL connections only."""
        scheme = urlsplit(self.URL.get_secret_value()).scheme.split("+", 1)[0]
        if self.PGBOUNCER and scheme != "postgresql":
            raise ValueError("PGBOUNCER needs a postgresql:// URL")
        return self

    def looks_pooled(self) -> bool:
        """Whether the entry seems to go through PgBouncer without ``PGBOUNCER``.

        PgBouncer listens on 6432 by default, and a statement cache turned
        off in ``CONNECT_ARGS`` is the usual way around it by hand.
        """
        if self.PGBOUNCER:
            return False
        try:
            port = urlsplit(self.URL.get_secret_value()).port
        except ValueError:
            port = None
        args = self.CONNECT_ARGS
        uncached = any(
            name in args and not args[name] for name in PGBOUNCER_CACHE_ARGUMENTS
        )
        return port == PGBOUNCER_PORT or uncached


def _check_port(parts: SplitResult) -> None:
    """Refuse a URL whose port is not a number, without quoting it.

    A ``/`` in the password ends the host early, so the port Python reads is
    part of the password; its own error would quote it.
    """
    try:
        parts.port  # noqa: B018 - reading it parses it.
    except ValueError:
        raise ValueError(
            "the URL's port is not a number; percent-encode / ? # @ and : in "
            "the user name and password"
        ) from None


class LedgerConfig(BaseModel):
    """One ``LEDGERS`` entry: write once, read many, verified on the client.

    Ledgers hold evidence (see ``domainkit.contrib.evidence``). They are never
    migrated and never take part in a unit of work.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    URL: SecretStr
    """``immudb://user:password@host:3322/database``, or ``memory://`` for tests."""
    TLS_CA: Path | None = None
    """CA certificate that signed the server's; setting it enables TLS."""
    SERVER_SIGNING_KEY: Path | None = None
    """Public key the server signs its states with (immudb ``--signingKey``)."""
    TIMEOUT: float = Field(default=10.0, gt=0)
    """Seconds each ledger call may take."""

    @model_validator(mode="after")
    def check_url(self) -> Self:
        """Accept immudb URLs with a host, or the in-memory ledger."""
        parts = urlsplit(self.URL.get_secret_value())
        if parts.scheme not in LEDGER_SCHEMES:
            raise ValueError("a ledger URL starts with immudb:// or memory://")
        _check_port(parts)
        if parts.scheme == "immudb" and not parts.hostname:
            raise ValueError("an immudb URL needs a host: immudb://user:pw@host/db")
        return self

    @property
    def scheme(self) -> str:
        """``immudb`` or ``memory``."""
        return urlsplit(self.URL.get_secret_value()).scheme


class ShardConfig(BaseModel):
    """One ``SHARDS`` group: SQL databases that share a schema, split by key.

    A shard key hashes to one of ``BUCKETS`` buckets, and each bucket belongs
    to one database. Moving buckets between databases is how a group grows.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    DATABASES: tuple[str, ...] = Field(min_length=1)
    """The group's SQL aliases; ``makemigrations`` compares against the first."""
    BUCKETS: int = Field(default=4096, ge=1, le=1_048_576)
    """Number of hash buckets. Never change it once the group holds data."""
    RANGES: dict[str, tuple[tuple[int, int], ...]] = Field(default_factory=dict)
    """Inclusive bucket ranges per alias; default: equal ranges in list order."""
    PINNED: dict[str, str] = Field(default_factory=dict)
    """Shard keys (as text) always routed to an alias, such as a large tenant."""

    @model_validator(mode="after")
    def check_layout(self) -> Self:
        """Every bucket has exactly one owner, and pins stay inside the group."""
        if len(set(self.DATABASES)) != len(self.DATABASES):
            raise ValueError("a shard group lists an alias twice")
        if len(self.DATABASES) > self.BUCKETS:
            raise ValueError("BUCKETS must be at least the number of DATABASES")
        if outside := sorted(set(self.PINNED.values()) - set(self.DATABASES)):
            raise ValueError(f"PINNED names aliases outside the group: {outside}")
        if not self.RANGES:
            return self
        if set(self.RANGES) != set(self.DATABASES):
            raise ValueError("RANGES must give ranges for exactly the group's aliases")
        owned = sorted(
            (low, high) for ranges in self.RANGES.values() for low, high in ranges
        )
        expected = 0
        for low, high in owned:
            if low != expected or high < low:
                raise ValueError(
                    f"RANGES must cover buckets 0-{self.BUCKETS - 1} once each; "
                    f"bucket {expected} is missing or overlapped"
                )
            expected = high + 1
        if expected != self.BUCKETS:
            raise ValueError(
                f"RANGES must cover buckets 0-{self.BUCKETS - 1} once each; "
                f"they end at {expected - 1}"
            )
        return self

    def ranges(self) -> dict[str, tuple[tuple[int, int], ...]]:
        """Bucket ranges per alias: ``RANGES``, or equal contiguous ranges."""
        if self.RANGES:
            return dict(self.RANGES)
        count, buckets = len(self.DATABASES), self.BUCKETS
        return {
            alias: ((index * buckets // count, (index + 1) * buckets // count - 1),)
            for index, alias in enumerate(self.DATABASES)
        }


DEFAULT_CACHE_ALIAS: Final = "default"
CACHE_SCHEMES: Final = frozenset({"memory", "dummy"}) | REDIS_SCHEMES
"""URL schemes of caches (``CACHES``): Redis's include Sentinel and Cluster."""
LOCAL_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})
_UNVERIFIED_TLS: Final = {
    "ssl_cert_reqs": frozenset({"none", "optional"}),
    "ssl_check_hostname": frozenset({"false", "0", "no", "off", "n", "f"}),
}
"""redis-py URL options that weaken certificate checks, with the weak values."""


class CacheConfig(BaseModel):
    """One ``CACHES`` entry: where cached values live, and for how long.

    Values are JSON. A cache is an optimization: when Redis is unreachable,
    ``get_or_set`` and ``@cached`` compute values instead (see ADR 0012).
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    URL: SecretStr = SecretStr("memory://")
    """``memory://`` (this process), ``redis://``/``rediss://`` (Redis, Valkey), ``dummy://``.

    ``redis+sentinel://`` and ``redis+cluster://`` (``rediss`` for TLS) name a
    Sentinel group or a Cluster by several addresses.
    """
    TTL: float | None = Field(default=300.0, gt=0)
    """Seconds an entry lives unless a call says otherwise; None keeps entries."""
    KEY_PREFIX: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    """Namespace of every key (default: the alias). Redis caches must set one."""
    VERSION: int = Field(default=1, ge=1)
    """Part of every key: raise it to drop every entry, as after changing a type."""
    MAX_ENTRIES: int = Field(default=10_000, ge=1)
    """``memory://``: the least recently used entries are evicted beyond it."""
    SOCKET_TIMEOUT: float = Field(default=1.0, gt=0)
    """Seconds one Redis command may take."""
    CONNECT_TIMEOUT: float = Field(default=1.0, gt=0)
    """Seconds to connect, or to wait for a free connection from the pool."""
    RETRIES: int = Field(default=1, ge=0)
    """Retries of a command after a connection error or timeout."""
    MAX_CONNECTIONS: int = Field(default=50, ge=1)
    """Redis connections per process and event loop."""
    FAILURE_COOLDOWN: float = Field(default=5.0, ge=0)
    """Seconds the cache is skipped after it fails, so requests do not each wait."""
    EARLY_RECOMPUTE: float = Field(default=1.0, ge=0)
    """How early ``get_or_set`` refreshes hot entries (XFetch's beta); 0 disables."""
    COMPUTE_TIMEOUT: float | None = Field(default=None, gt=0, le=MAX_REQUEST_SECONDS)
    """Seconds a shared ``get_or_set`` computation may run (at most an hour).

    It goes on after its callers stop waiting, so a slow factory still fills
    the cache; this bounds it. None (the default, as in 0.9.0) leaves it
    unbounded; set it, to ``REQUEST_TIMEOUT``'s value for example.
    """
    TLS_CA: Path | None = None
    """CA bundle for ``rediss://``; default: the system's."""
    TLS_CERT: Path | None = None
    """Client certificate for ``rediss://`` (with ``TLS_KEY``)."""
    TLS_KEY: Path | None = None
    READINESS: bool = False
    """Fail ``/ready`` while this cache is unreachable (off: the service copes)."""
    SENTINEL_PASSWORD: SecretStr | None = None
    """``redis+sentinel://``: the Sentinels' own password, if they ask for one."""
    BACKEND: str | None = Field(default=None, pattern=BACKEND_NAME)
    """Dotted path to a ``domainkit.cache.Store`` of the project's own, made
    as ``Store(config)`` once per event loop; its ``URL`` is the store's to
    read, with a scheme of its choosing. None: the store ``URL`` names."""

    @model_validator(mode="after")
    def check_url(self) -> Self:
        """Accept cache URLs; Redis needs a host and a key prefix of its own."""
        scheme = self.scheme
        if self.BACKEND is not None and scheme not in CACHE_SCHEMES:
            return self
        if scheme not in CACHE_SCHEMES:
            raise ValueError(
                "a cache URL starts with memory://, redis://, rediss://, "
                "redis+sentinel://, redis+cluster://, or dummy://"
            )
        if scheme in REDIS_SCHEMES:
            parse_redis_url(self.URL.get_secret_value())
            if self.KEY_PREFIX is None:
                raise ValueError(
                    "Redis caches need a KEY_PREFIX, unique among the services "
                    "that share the server"
                )
        else:
            _check_port(urlsplit(self.URL.get_secret_value()))
        tls = (self.TLS_CA, self.TLS_CERT, self.TLS_KEY)
        if not scheme.startswith("rediss") and any(tls):
            raise ValueError("TLS_CA, TLS_CERT and TLS_KEY need a rediss:// URL")
        if (self.TLS_CERT is None) != (self.TLS_KEY is None):
            raise ValueError("TLS_CERT and TLS_KEY go together")
        if self.SENTINEL_PASSWORD is not None and scheme not in SENTINEL_SCHEMES:
            raise ValueError("SENTINEL_PASSWORD needs a redis+sentinel:// URL")
        return self

    @property
    def scheme(self) -> str:
        """``memory``, ``dummy``, ``redis``, ``rediss``, or a Sentinel or Cluster's."""
        return self.URL.get_secret_value().partition("://")[0].lower()

    def is_network(self) -> bool:
        """Report whether this cache is a Redis server on another host."""
        if self.scheme not in REDIS_SCHEMES:
            return False
        hosts = parse_redis_url(self.URL.get_secret_value()).hosts
        return any(host not in LOCAL_HOSTS for host, _ in hosts)

    def uses_tls(self) -> bool:
        """Report whether connections to this Redis use TLS (a ``rediss`` scheme)."""
        return self.scheme.startswith("rediss")

    def verifies_tls(self) -> bool:
        """Report whether the URL leaves redis-py's certificate checks on."""
        options = parse_qs(urlsplit(self.URL.get_secret_value()).query)
        return not any(
            value.lower() in weak
            for name, weak in _UNVERIFIED_TLS.items()
            for value in options.get(name, ())
        )

    def has_credentials(self) -> bool:
        """Report whether the cache authenticates: a password or a certificate."""
        if self.TLS_CERT is not None:
            return True
        if self.scheme not in REDIS_SCHEMES:
            return False
        return bool(parse_redis_url(self.URL.get_secret_value()).password)


BROKER_SCHEMES: Final = frozenset(
    {
        "amqp",
        "amqps",
        "memory",
        "redis",
        "rediss",
        "nats",
        "nats+tls",
        "kafka",
        "kafka+ssl",
        "sqs",
    }
)
"""URL schemes of message brokers (``BROKERS``)."""
BROKER_TLS_SCHEMES: Final = frozenset(
    {"amqps", "rediss", "nats+tls", "kafka+ssl", "sqs"}
)
"""Schemes whose connections are encrypted (SQS's always are: HTTPS)."""
NAME_PATTERN: Final = r"^[A-Za-z0-9_.-]{1,64}$"
"""Queue names and broker prefixes: safe in AMQP names and routing keys."""


class BrokerConfig(BaseModel):
    """One ``BROKERS`` entry: a message broker the worker takes its work from.

    The outbox stays the record of every message; the broker only hands due
    messages to workers, so a broker that loses messages delays them but
    never drops them (see ADR 0014).
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    URL: SecretStr
    """``amqps://user:password@host:5671/vhost`` (RabbitMQ),
    ``rediss://:password@host:6379/0`` (Redis Streams),
    ``nats+tls://user:password@host:4222`` (NATS JetStream),
    ``kafka+ssl://host1:9093,host2:9093`` (Kafka), ``sqs://<region>``
    (Amazon SQS), or ``memory://``."""
    PREFIX: str | None = Field(default=None, pattern=NAME_PATTERN)
    """Starts every exchange, stream, topic, and queue name; every broker but
    ``memory://`` must set one."""
    TLS_CA: Path | None = None
    """CA bundle for a broker over TLS (``amqps://``, ``kafka+ssl://``, ...);
    default: the system's."""
    TLS_CERT: Path | None = None
    """Client certificate for a broker over TLS (with ``TLS_KEY``)."""
    TLS_KEY: Path | None = None
    CONNECT_TIMEOUT: float = Field(default=10.0, gt=0)
    """Seconds to connect before the attempt counts as failed."""
    PUBLISH_TIMEOUT: float = Field(default=10.0, gt=0)
    """Seconds to wait for the broker to confirm a published message."""
    REDELIVER_AFTER: float = Field(default=300.0, gt=0, le=43200)
    """Seconds a message taken and not answered waits before another consumer
    may take it (Redis, NATS, SQS); RabbitMQ and Kafka hand it on when its
    consumer goes away."""
    PARTITIONS: int = Field(default=6, ge=1, le=1000)
    """Partitions of each topic a Kafka broker creates: consumers at most."""
    REPLICAS: int = Field(default=3, ge=1, le=10)
    """Copies of each partition a Kafka broker creates (1 for one server)."""
    BACKEND: str | None = Field(default=None, pattern=BACKEND_NAME)
    """Dotted path to a ``domainkit.broker.Broker`` of the project's own, made
    as ``Broker(config)`` once per event loop; its ``URL`` is the broker's to
    read, with a scheme of its choosing. None: the adapter ``URL`` names."""

    @model_validator(mode="after")
    def check_url(self) -> Self:
        """Accept a broker URL with a host and a prefix, or the in-memory broker."""
        url = self.URL.get_secret_value()
        parts = urlsplit(url)
        if self.BACKEND is not None and parts.scheme not in BROKER_SCHEMES:
            if self.PREFIX is None:
                raise ValueError(
                    "brokers need a PREFIX, unique among the services that "
                    "share the server"
                )
            return self
        if parts.scheme not in BROKER_SCHEMES:
            raise ValueError(
                "a broker URL starts with amqp(s)://, redis(s)://, nats(+tls)://, "
                "kafka(+ssl)://, sqs://, or memory://"
            )
        if parts.scheme.startswith("kafka"):
            for server in parts.netloc.rpartition("@")[2].split(","):
                _check_port(urlsplit(f"kafka://{server}"))
        else:
            _check_port(parts)
        if parts.scheme != "memory":
            if not parts.netloc.rpartition("@")[2]:
                raise ValueError(
                    "a broker URL needs a host (a region for sqs://): "
                    "amqps://user:pw@host/vhost"
                )
            if self.PREFIX is None:
                raise ValueError(
                    "brokers need a PREFIX, unique among the services that "
                    "share the server"
                )
        tls = (self.TLS_CA, self.TLS_CERT, self.TLS_KEY)
        if (parts.scheme not in BROKER_TLS_SCHEMES or parts.scheme == "sqs") and any(
            tls
        ):
            raise ValueError(
                "TLS_CA, TLS_CERT and TLS_KEY need a TLS URL: amqps://, rediss://, "
                "nats+tls://, or kafka+ssl://"
            )
        if (self.TLS_CERT is None) != (self.TLS_KEY is None):
            raise ValueError("TLS_CERT and TLS_KEY go together")
        return self

    @property
    def scheme(self) -> str:
        """``amqp``, ``amqps``, or ``memory``."""
        return urlsplit(self.URL.get_secret_value()).scheme

    def is_network(self) -> bool:
        """Report whether the broker is a server on another host."""
        host = urlsplit(self.URL.get_secret_value()).hostname
        return self.scheme != "memory" and host not in LOCAL_HOSTS

    def verifies_tls(self) -> bool:
        """Report whether certificate checks stay on (no ``no_verify_ssl``)."""
        options = parse_qs(urlsplit(self.URL.get_secret_value()).query)
        return all(value == "0" for value in options.get("no_verify_ssl", ()))

    def has_credentials(self) -> bool:
        """Report whether the broker logs in as a real user, not RabbitMQ's guest.

        A user, a password (Redis's), or a client certificate; SQS signs
        every call with AWS credentials.
        """
        parts = urlsplit(self.URL.get_secret_value())
        if self.scheme == "sqs":
            return True
        user = (
            parts.username
            or ("password" if parts.password else "")
            or ("" if self.TLS_CERT is None else "certificate")
        )
        return user not in {"", "guest"}


MEMORY_STORAGE: Final = "domainkit.storage.MemoryStorage"
MEMORY_SEARCH: Final = "domainkit.search.MemorySearchBackend"


class StorageConfig(BaseModel):
    """One ``STORAGES`` entry: a ``Storage`` class and its arguments (Django's)."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    BACKEND: str = "domainkit.storage.FileSystemStorage"
    """Dotted path to a ``domainkit.storage.Storage`` class."""
    OPTIONS: dict[str, Any] = Field(default_factory=dict)
    """Keyword arguments of the class, such as ``{"location": "/srv/files"}``."""


class SearchConfig(BaseModel):
    """``SEARCH``: the search engine documents are indexed in (``domainkit.search``)."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    BACKEND: str = MEMORY_SEARCH
    """Dotted path to a ``SearchBackend``: Meilisearch's, OpenSearch's, or one of
    the project's."""
    OPTIONS: dict[str, Any] = Field(default_factory=dict)
    """Keyword arguments of the backend: its ``url``, and its key or login."""


class TenancyConfig(BaseModel):
    """``TENANCY``: how a request names its tenant, and where its data lives."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    SUBDOMAIN_OF: str | None = Field(default=None, pattern=r"^[a-z0-9.-]+$")
    """``example.com``: ``acme.example.com`` is served as the tenant ``acme``."""
    HEADER: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]+$")
    """A header that names the tenant (``X-Tenant``), when there is no subdomain;
    with ``MEMBERSHIP``, as any caller may send any value."""
    RESOLVER: str | None = None
    """Dotted path to a function of the request (async or not) that returns
    its tenant, or None; it replaces ``SUBDOMAIN_OF`` and ``HEADER``."""
    MEMBERSHIP: str | None = None
    """Dotted path to a function of the user and a tenant id (async or not):
    whether the user may act in that tenant (``403 not_a_member`` if not)."""
    MEMBER_PERMISSIONS: str | None = None
    """Dotted path to a function of the user and a tenant id (async or not):
    the permission keys the user holds as a member of that tenant, or None
    for one who is not a member. It replaces ``MEMBERSHIP``, and
    ``MembershipBackend`` answers ``has_perm`` with it (ADR 0150)."""
    MEMBER_TENANTS: str | None = None
    """Dotted path to a function of the user (async or not): the ids of the
    tenants the user belongs to. Staff then change through the admin API
    only users who hold nothing beyond them in any tenant; with
    ``MEMBER_PERMISSIONS`` and without it, only superusers change users."""
    MEMBER_GRANTS: str | None = None
    """Dotted path to a function of the user and a tenant id (async or not):
    every key the user's roles there grant whatever the tenant's state (a
    suspended company's owner, an owner's), or None for one who is not a
    member. The admin API adds them to a membership ``MEMBER_PERMISSIONS``
    answers for, never in its place (ADR 0177); no request is served with
    them."""
    ALL_TENANTS_PERMISSION: str | None = Field(
        default=None, max_length=255, pattern=r"^\w+\.\w+$"
    )
    """A permission key, such as ``companies.administer_company``: staff who
    hold it everywhere (not through a role) change and act as, through the
    admin API, every member of a tenant they do not belong to who holds no
    key there they lack everywhere; under ``MEMBERSHIP`` alone, every member
    (ADR 0177). Unset, staff change only the members of tenants they
    belong to."""
    REQUIRED: bool = True
    """Refuse a request that names no tenant (``400 tenant_not_named``)."""
    EXEMPT_PATHS: tuple[str, ...] = ("/health",)
    """Paths that start with one of these may name no tenant, besides the
    probes (``PROBE_PATHS``), which never need one."""
    SCHEMA: str = Field(
        default="tenant_{tenant}", pattern=r"^[a-z_]*\{tenant\}[a-z_]*$"
    )
    """A tenant's PostgreSQL schema, on the ``SCHEMA_DATABASES``."""
    SCHEMA_DATABASES: tuple[str, ...] = ()
    """Database aliases (PostgreSQL) whose every table lives in a schema per
    tenant: their units of work use the current tenant's."""

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        """One way to name the tenant, and one to say who belongs to it."""
        if self.SUBDOMAIN_OF is not None and self.HEADER is not None:
            raise ValueError("name the tenant by SUBDOMAIN_OF or by HEADER, not both")
        if self.MEMBERSHIP is not None and self.MEMBER_PERMISSIONS is not None:
            raise ValueError(
                "say who belongs to a tenant by MEMBERSHIP or by "
                "MEMBER_PERMISSIONS, not both"
            )
        if self.MEMBER_TENANTS is not None and (
            self.MEMBERSHIP is None and self.MEMBER_PERMISSIONS is None
        ):
            raise ValueError(
                "MEMBER_TENANTS lists the tenants MEMBERSHIP or "
                "MEMBER_PERMISSIONS admits to: set one of them"
            )
        if self.MEMBER_GRANTS is not None and (
            self.MEMBER_PERMISSIONS is None or self.MEMBER_TENANTS is None
        ):
            raise ValueError(
                "MEMBER_GRANTS adds to what MEMBER_PERMISSIONS answers, in the "
                "tenants MEMBER_TENANTS lists: set both"
            )
        if self.ALL_TENANTS_PERMISSION is not None and self.MEMBER_TENANTS is None:
            raise ValueError(
                "ALL_TENANTS_PERMISSION lets staff change members of tenants "
                "MEMBER_TENANTS lists: set it"
            )
        return self


CLAMAV_SCANNER: Final = "domainkit.storage.scanning.ClamAVScanner"
"""The scanner ``UPLOAD_SCANNER`` names unless told: clamd's."""


class ScannerConfig(BaseModel):
    """``UPLOAD_SCANNER``: the virus scanner every upload streams through."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    BACKEND: str = CLAMAV_SCANNER
    """Dotted path to a ``domainkit.storage.scanning.Scanner`` class."""
    OPTIONS: dict[str, Any] = Field(default_factory=dict)
    """Keyword arguments of the class, such as ``{"host": "clamav"}``."""

    def sends_in_clear(self) -> str | None:
        """The host clamd is reached at in clear, if not this one; else None.

        Only ``ClamAVScanner`` and its subclasses are judged, however
        ``BACKEND`` names them: clamd speaks no TLS, so uploads reach
        another host in clear unless a TLS proxy is in front (``tls``). A
        backend that cannot be imported is judged where it is made.
        """
        if self.OPTIONS.get("tls"):
            return None
        from domainkit.storage.scanning import ClamAVScanner
        from domainkit.utils.module_loading import import_backend

        try:
            backend = import_backend(self.BACKEND)
        except ImportError:
            return None
        if not (isinstance(backend, type) and issubclass(backend, ClamAVScanner)):
            return None
        host = str(self.OPTIONS.get("host", "localhost"))
        return None if host in LOCAL_HOSTS else host


RENDERER_SCHEMES: Final = frozenset({"http", "https"})
"""The schemes a renderer's URL may have."""


class RendererConfig(BaseModel):
    """``DOCUMENTS["RENDERER"]``: the Gotenberg server that renders documents.

    ``domainkit.documents.renderer()`` calls it (ADR 0168). Gotenberg's own
    flags, which harden it, are set where it runs: no setting here can
    read them (docs/documents.md, "Hardening Gotenberg").
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    URL: str = Field(min_length=1, max_length=2048)
    """Gotenberg's address, as ``https://gotenberg.internal:3000``: http or
    https, a host, and a path if ``--api-root-path`` sets one."""
    USERNAME: str | None = Field(default=None, pattern=r"^[\x21-\x39\x3b-\x7e]{1,256}$")
    """The user of its basic auth (``--api-enable-basic-auth``): printable
    ASCII, no space or colon; with ``PASSWORD``."""
    PASSWORD: SecretStr | None = Field(default=None, min_length=1, max_length=1024)
    """The password of its basic auth; with ``USERNAME``."""
    TIMEOUT: float = Field(default=30.0, gt=0, le=MAX_REQUEST_SECONDS)
    """Seconds a rendering may take, its retries included (Gotenberg's
    ``--api-timeout`` is 30 by default), and never past the deadline."""
    TRACE_HEADER: str = Field(
        default="Gotenberg-Trace", pattern=r"^[A-Za-z0-9-]{1,64}$"
    )
    """The header Gotenberg reads a request's id from and logs it with
    (``--api-correlation-id-header`` since 8.29; ``--api-trace-header``
    before, which Gotenberg 9 removed)."""
    ALLOW_HTTP: bool = False
    """Let staging and production call Gotenberg over plain http on another
    host, for a network that encrypts by itself (a service mesh)."""

    @field_validator("URL")
    @classmethod
    def _check_url(cls, url: str) -> str:
        """Http or https, a host, no login, query, or fragment."""
        parts = urlsplit(url)
        if parts.scheme not in RENDERER_SCHEMES or not parts.hostname:
            raise ValueError(
                "URL is an http or https URL with a host, as 'https://gotenberg:3000'"
            )
        parts.port  # noqa: B018 - raises ValueError on a port that is not one.
        if parts.username is not None or parts.password is not None:
            raise ValueError("give the login as USERNAME and PASSWORD, not in the URL")
        if parts.query or parts.fragment:
            raise ValueError("URL has no query or fragment")
        return url

    @model_validator(mode="after")
    def _login(self) -> Self:
        """A user and a password, or neither."""
        if (self.USERNAME is None) != (self.PASSWORD is None):
            raise ValueError("set USERNAME and PASSWORD together, or neither")
        return self

    def plain_http(self) -> bool:
        """Whether calls would cross a network unencrypted.

        That is http to a host other than this one (``localhost``, a
        loopback address), unless ``ALLOW_HTTP`` says the network encrypts.
        """
        parts = urlsplit(self.URL)
        return (
            parts.scheme == "http"
            and not self.ALLOW_HTTP
            and not is_loopback(parts.hostname or "")
        )


def is_loopback(host: str) -> bool:
    """Whether ``host`` names this machine: ``localhost``, or a loopback address."""
    if host.lower() == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


class DocumentsConfig(BaseModel):
    """``DOCUMENTS``: how ``domainkit.documents`` renders and reads documents."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    RENDERER: RendererConfig | None = None
    """The Gotenberg server ``renderer()`` calls; None: no renderer."""
    DOCX_AT_ONCE: int = Field(default=2, ge=1, le=64)
    """Word documents ``afill_docx`` and ``aplaceholders`` read at once in a
    process, every event loop's calls together; the others wait their turn
    (New in 2.10). A call takes up to 340 MiB at the default
    ``ArchiveLimits``."""


MIB: Final = 1024 * 1024
"""A mebibyte, in bytes."""


class UploadChecksConfig(BaseModel):
    """``UPLOAD_CHECKS``: how the checks of uploaded files run, each in a process."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    PROCESSES: int = Field(default=4, ge=1, le=64)
    """Checks that run at once in this process, each in a child process."""
    MEMORY: int = Field(default=512 * MIB, ge=128 * MIB, le=16 * 1024 * MIB)
    """Bytes of address space a check's process may take (``RLIMIT_AS``).

    More than the largest upload checked, which the process holds whole;
    Python and pypdf or lxml take the first hundred MiB. Each worker runs
    ``PROCESSES`` of them at once: workers times ``PROCESSES`` times
    ``MEMORY`` must fit the host or the container."""
    SECONDS: float = Field(default=15.0, gt=0, le=300)
    """Seconds a check's process may run: its CPU, and the parent's clock."""


GRANIAN_MAX_KEEP_ALIVE: Final = 60
"""The most seconds Granian keeps an idle connection open (60,000 ms)."""
MAX_SERVE_WORKERS: Final = 1024
"""The most worker processes ``serve`` starts."""


class ServeConfig(BaseModel):
    """``SERVE``: the server ``manage.py serve`` starts, and its limits.

    The defaults are the options of docs/reference/servers.md ("Server
    limits"). The limits are each worker process's, but ``BACKLOG``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    SERVER: Literal["auto", "granian", "uvicorn"] = "auto"
    """``auto``: Granian where the ``granian`` extra is installed, else uvicorn."""
    WORKERS: int | None = Field(default=None, ge=1, le=MAX_SERVE_WORKERS)
    """Worker processes; None: ``WEB_CONCURRENCY`` if set, else one."""
    MAX_CONNECTIONS: int = Field(default=1200, ge=1, le=MAX_REQUESTS_AT_ONCE)
    """Connections a worker takes at once, idle ones included (uvicorn's
    ``--limit-concurrency``, Granian's ``--backpressure``)."""
    BACKLOG: int = Field(default=2048, ge=128, le=65_535)
    """Connections waiting to be accepted, for every worker together."""
    KEEP_ALIVE: int | None = Field(default=None, ge=1, le=3600)
    """Seconds an idle connection stays open; None: 5 on uvicorn, 60 on Granian.

    Granian keeps one 60 seconds at most.
    """
    GRACEFUL_TIMEOUT: int = Field(default=10, ge=1, le=600)
    """Seconds requests in flight may take to finish once the server stops;
    Granian's workers are killed this plus ``SHUTDOWN_TIMEOUT`` later."""
    MAX_HEADER_SIZE: int = Field(default=16_384, ge=8192, le=1_048_576)
    """Bytes of a request line and headers (uvicorn's h11 limit, Granian's
    ``--http1-buffer-size``)."""
    WEBSOCKETS: bool = True
    """Accept WebSockets; uvicorn reads messages up to ``MAX_REQUEST_BODY_SIZE``."""
    HTTP: Literal["auto", "1", "2"] = "auto"
    """The HTTP versions Granian speaks (``--http``): ``auto`` takes HTTP/1.1
    and, from a client that opens with it, HTTP/2 without TLS (h2c); ``1``
    HTTP/1.1 only; ``2`` h2c only. uvicorn speaks HTTP/1.1 only."""
    EXIT_ON_FAILED_START: bool = False
    """Stop the server, exit status 3, when a worker fails as it starts (its
    application cannot be imported, or its startup fails), instead of
    starting it again. uvicorn stops so whatever this says."""

    @model_validator(mode="after")
    def _granian_keep_alive(self) -> Self:
        """Granian refuses a keep-alive past 60 seconds: so does this."""
        if (
            self.SERVER == "granian"
            and self.KEEP_ALIVE is not None
            and self.KEEP_ALIVE > GRANIAN_MAX_KEEP_ALIVE
        ):
            raise ValueError(
                f"KEEP_ALIVE is {self.KEEP_ALIVE}, but Granian keeps an idle "
                f"connection {GRANIAN_MAX_KEEP_ALIVE} seconds at most"
            )
        return self

    @model_validator(mode="after")
    def _http_two(self) -> Self:
        """HTTP/2 alone: Granian's, and with no WebSockets, which it cannot carry."""
        if self.HTTP != "2":
            return self
        if self.SERVER == "uvicorn":
            raise ValueError('HTTP is "2", but uvicorn speaks HTTP/1.1 only')
        if self.WEBSOCKETS:
            raise ValueError(
                'HTTP is "2", over which Granian serves no WebSocket: set '
                "WEBSOCKETS to False"
            )
        return self


class DebugToolbarConfig(BaseModel):
    """``DEBUG_TOOLBAR``: what ``DebugToolbarMiddleware`` adds while ``DEBUG``."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    REPEATED_QUERIES: int = Field(default=5, ge=2)
    """A statement run this often in one request is logged as a likely N+1."""
    HEADERS: bool = False
    """Add ``X-Debug-Queries``, ``-Query-Time``, and ``-Repeated-Queries``."""
    PROFILE_DIR: Path | None = None
    """Where requests sent with ``X-Debug-Profile: 1`` leave a cProfile file;
    None turns profiling off."""


class LiveFanoutConfig(BaseModel):
    """``LIVE_FANOUT``: how committed live events reach every process (ADR 0143)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    BACKEND: Literal["postgres", "redis"] | None = None
    """``postgres`` (``LISTEN``/``NOTIFY``) or ``redis`` (publish/subscribe).

    None: live events stay in the process that committed them.
    """
    ALIAS: str = DEFAULT_DB_ALIAS
    """The alias in ``DATABASES`` (postgres) or ``CACHES`` (redis) that carries them."""
    CHANNEL: str = Field(default="domainkit_live", pattern=r"^[a-z_][a-z0-9_]{0,62}$")
    """The channel; projects that share a database or a cache each need one."""


class HttpClientConfig(BaseModel):
    """``HTTP_CLIENT``: what ``domainkit.outbound.client`` clients do by default.

    Each ``HttpClient`` may change the timeout and the retries for itself.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    TIMEOUT: float = Field(default=10.0, gt=0, le=MAX_REQUEST_SECONDS)
    """Seconds one call may take, its retries included, and never past the deadline."""
    CONNECT_TIMEOUT: float = Field(default=5.0, gt=0)
    """Seconds to open a connection."""
    RETRIES: int = Field(default=2, ge=0, le=10)
    """Retries of a call that failed in a way worth trying again."""
    BACKOFF: float = Field(default=0.1, ge=0)
    """Seconds before the first retry, doubling for each next one, jittered."""
    MAX_BACKOFF: float = Field(default=2.0, ge=0, le=MAX_BACKOFF_SECONDS)
    """The longest wait before a retry, ``Retry-After`` included."""
    BREAKER_FAILURES: int = Field(default=5, ge=1)
    """Failures in a row that open a host's circuit: its calls then fail at once."""
    BREAKER_COOLDOWN: float = Field(default=30.0, gt=0, le=MAX_REQUEST_SECONDS)
    """Seconds a host's circuit stays open before one call may try it again."""
    MAX_CONNECTIONS: int = Field(default=100, ge=1)
    """Connections per client and event loop."""
    MAX_KEEPALIVE_CONNECTIONS: int = Field(default=20, ge=0)
    """Idle connections each client keeps open for the next calls."""
    MAX_RESPONSE_BYTES: int = Field(default=10_485_760, ge=1, le=MAX_RESPONSE_SIZE)
    """Largest response body read, decompressed; a larger one fails the call."""
    USER_AGENT: str = Field(default="domainkit", pattern=r"^[\x20-\x7e]{1,256}$")
    """The ``User-Agent`` of every call."""
    CA_BUNDLE: Path | None = None
    """CA certificates that sign the servers' certificates; default: the system's."""


MODULE_NAME: Final = r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*){0,15}$"
"""A dotted module name, as ``myproject.kernel`` (16 parts at most)."""
LAYER_NAME: Final = r"^[A-Za-z_][A-Za-z0-9_]{0,63}$"
"""A layer package's name, as ``ports``."""
LAYERS: Final = ("domain", "application", "infrastructure", "api")
"""Layer packages of a domain, innermost first; ``domainkit.architecture``'s."""
LAYER_MODULES: Final = MappingProxyType(
    {
        "domain": "domain",
        "controllers": "application",
        "models": "infrastructure",
        "routes": "api",
    }
)
"""The simple layout's modules, and the layer each one is."""
MAX_ARCHITECTURE_ENTRIES: Final = 64
"""The most names one ``ARCHITECTURE`` list may hold."""
MAX_EXTRA_LAYERS: Final = 8
"""The most layers ``ARCHITECTURE.EXTRA_LAYERS`` may add."""
MAX_LAYERS: Final = MAX_EXTRA_LAYERS + 4
"""The most layers there can be: the four built in, and the extra ones."""

type _ModuleName = Annotated[str, Field(pattern=MODULE_NAME, max_length=256)]
type _LayerName = Annotated[str, Field(pattern=LAYER_NAME)]
type _Layers = Annotated[tuple[_LayerName, ...], Field(max_length=MAX_LAYERS)]
type _Modules = Annotated[
    tuple[_ModuleName, ...], Field(max_length=MAX_ARCHITECTURE_ENTRIES)
]


class ArchitectureConfig(BaseModel):
    """``ARCHITECTURE``: what the project adds to the layer rules ``check`` enforces.

    Each entry extends ``domainkit.architecture``'s defaults; none removes a
    rule. Empty, the rules are the framework's own.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    DOMAIN_ALLOWED: _Modules = ()
    """More packages a domain layer may import, such as a shared kernel."""
    FORBIDDEN_LIBRARIES: dict[_LayerName, _Modules] = Field(
        default_factory=dict, max_length=MAX_LAYERS
    )
    """More libraries a layer must not import: ``{"application": ("httpx",)}``."""
    EXTRA_LAYERS: tuple[_LayerName, ...] = Field(
        default=(), max_length=MAX_EXTRA_LAYERS
    )
    """Layer packages of the project's own, such as ``ports``; rules name them below."""
    FORBIDDEN_LAYERS: dict[_LayerName, _Layers] = Field(
        default_factory=dict, max_length=MAX_LAYERS
    )
    """More layers of the same domain a layer must not import, by layer."""
    PUBLIC_SURFACE: _Modules = ()
    """More parts of a domain other domains may import, as ``domain.values``."""
    LAYER_MODULES: dict[_LayerName, _LayerName] = Field(
        default_factory=dict, max_length=MAX_ARCHITECTURE_ENTRIES
    )
    """Modules of the project's own that are a built-in layer (since 2.10).

    ``{"gateways": "infrastructure"}``: a domain's ``gateways.py`` (or
    ``gateways/``) is held to that layer's rules, as ``models.py`` is.
    """

    @model_validator(mode="after")
    def check_layers(self) -> Self:
        """Every layer named is known, and the domain layer keeps its allowlist."""
        builtin = LAYERS
        if clash := sorted(set(self.EXTRA_LAYERS) & set(builtin)):
            raise ValueError(f"EXTRA_LAYERS repeats a built-in layer: {clash}")
        if len(set(self.EXTRA_LAYERS)) != len(self.EXTRA_LAYERS):
            raise ValueError("EXTRA_LAYERS names a layer twice")
        self._check_layer_modules()
        layers = {*builtin, *self.EXTRA_LAYERS}
        for name, table in (
            ("FORBIDDEN_LIBRARIES", self.FORBIDDEN_LIBRARIES),
            ("FORBIDDEN_LAYERS", self.FORBIDDEN_LAYERS),
        ):
            if unknown := sorted(set(table) - layers):
                raise ValueError(
                    f"{name} names layers that are not in the layer rules: "
                    f"{unknown}; {self._unknown_hint(unknown)}"
                )
            if "domain" in table:
                raise ValueError(
                    f"{name} cannot name the domain layer: it may import only "
                    "what the rules allow; add packages to DOMAIN_ALLOWED"
                )
        for layer, forbidden in self.FORBIDDEN_LAYERS.items():
            if unknown := sorted(set(forbidden) - layers):
                raise ValueError(
                    f"FORBIDDEN_LAYERS[{layer!r}] names layers that are not in "
                    f"the layer rules: {unknown}; {self._unknown_hint(unknown)}"
                )
            if layer in forbidden:
                raise ValueError(
                    f"FORBIDDEN_LAYERS[{layer!r}] forbids the layer itself"
                )
        parts = {*layers, *self.LAYER_MODULES}
        if outside := sorted(
            part for part in self.PUBLIC_SURFACE if part.partition(".")[0] not in parts
        ):
            raise ValueError(
                f"PUBLIC_SURFACE names parts outside the layers: {outside}; "
                "start each with a layer, as domain.values"
            )
        return self

    def _unknown_hint(self, unknown: list[str]) -> str:
        """What to do with ``unknown`` layers: add them, or name a module's layer.

        A module of ``LAYER_MODULES`` is its layer, which its rules name;
        ``EXTRA_LAYERS``, which would refuse it, is for the others.
        """
        named = [name for name in unknown if name in self.LAYER_MODULES]
        if not named:
            return "add them to EXTRA_LAYERS"
        layers = ", ".join(f"{name} is {self.LAYER_MODULES[name]}" for name in named)
        rest = "; add the others to EXTRA_LAYERS" if len(named) < len(unknown) else ""
        return f"name the layer of each module of LAYER_MODULES ({layers}){rest}"

    def _check_layer_modules(self) -> None:
        """Each module names a built-in layer, and is no layer or module already.

        A module named in ``EXTRA_LAYERS`` too would be two layers: refused,
        rather than one of them silently winning.
        """
        if unknown := sorted(set(self.LAYER_MODULES.values()) - set(LAYERS)):
            raise ValueError(
                f"LAYER_MODULES names layers that are not built in: {unknown}; "
                "name domain, application, infrastructure, or api"
            )
        if clash := sorted(set(self.LAYER_MODULES) & {*LAYERS, *LAYER_MODULES}):
            raise ValueError(
                f"LAYER_MODULES names built-in layers or their modules: {clash}; "
                "they keep their layers"
            )
        if both := sorted(set(self.LAYER_MODULES) & set(self.EXTRA_LAYERS)):
            raise ValueError(
                f"LAYER_MODULES and EXTRA_LAYERS both name {both}: a module is "
                "one layer, so name it in one of them"
            )


ABSOLUTE_URI: Final = r"^[A-Za-z][A-Za-z0-9+.-]*:[^\s]+$"
"""An absolute URI without whitespace (``https://...``, ``urn:...``)."""
HEADER_NAME: Final = r"^[A-Za-z0-9-]{1,64}$"
"""A header name: letters, digits, and hyphens."""


class _StoreRule(NamedTuple):
    """One deployment rule over the entries of ``DATABASES`` or another store."""

    id: str
    message: str
    setting: str
    """``LEDGERS``, ``CACHES``, ``BROKERS``; empty for ``DATABASES``, unnamed."""
    breaks: Callable[[Any], bool]


class Settings(BaseModel):
    """Validated, read-only settings; extra names are checked at ``setup()``."""

    model_config = ConfigDict(frozen=True, extra="allow", allow_inf_nan=False)

    SETTINGS_MODULE: str = ""
    """Set by the loader to the module that produced these settings."""
    BASE_DIR: Path = Field(default_factory=project_root)
    ENVIRONMENT: Environment = "local"
    """Staging and production get the deployment checks below."""
    SILENCED_CHECKS: tuple[str, ...] = Field(default=(), max_length=MAX_SILENCED_CHECKS)
    """Ids of warnings ``check`` stops reporting, as ``security.W001``.

    Errors cannot be silenced (``domainkit.checks``)."""
    DEBUG: bool = False
    SLOW_CALLBACK_DURATION: float | None = Field(default=0.1, gt=0)
    """With ``DEBUG``: log loop steps this slow (asyncio debug mode); None: off."""
    PROJECT_NAME: str = "API"
    VERSION: str = "0.1.0"

    SECRET_KEY: SecretStr | None = Field(default=None, min_length=1)
    """Signs what the service hands out (``domainkit.signing``); hidden in reprs."""
    SECRET_KEY_FALLBACKS: tuple[SecretStr, ...] = ()
    """Earlier keys: what they signed still verifies, while ``SECRET_KEY`` signs."""

    INSTALLED_DOMAINS: tuple[str, ...] = ()
    """Domain packages, started in order and stopped in reverse order."""
    ARCHITECTURE: ArchitectureConfig = Field(default_factory=ArchitectureConfig)
    """What the project adds to the layer rules ``check`` enforces (none)."""
    MIDDLEWARE: tuple[str, ...] = DEFAULT_MIDDLEWARE
    """ASGI middleware classes by dotted path; the first one is outermost."""
    ROOT_ROUTER: str | None = None
    """Dotted path to the ``APIRouter`` that mounts every route (``ROOT_URLCONF``)."""
    FLATTEN_ROUTERS: bool = True
    """Serve the routes of included routers from the top (ADR 0060); False nests."""
    REQUIRE_ROUTE_RULES: bool = True
    """Every route must say who may call it (``Require``, or ``Public``); staging
    and production refuse to start otherwise (``domainkit.http.access``)."""
    SCOPED_CREDENTIALS: Literal["warn", "refuse"] = "refuse"
    """Credentials limited to scopes on a route that declares no rule that
    checks scopes: ``refuse`` answers 403; ``warn`` lets them through with a
    security log line, as 0.10 did by default."""
    ASGI_APPLICATION: str | None = None
    """``module:attribute`` that ``runserver`` serves."""
    EVENT_LOOP: Literal["auto", "asyncio", "uvloop"] = "auto"
    """Commands' and ``runserver``'s loop: uvloop when installed (``auto``), or not."""
    RUNSERVER_SERVER: Literal["uvicorn", "granian"] = "uvicorn"
    """The server ``runserver`` starts when ``--server`` names none."""
    SERVE: ServeConfig = Field(default_factory=ServeConfig)
    """The production server ``serve`` starts, and its limits."""

    DATABASES: dict[str, DatabaseConfig] = Field(default_factory=dict)
    """SQL databases by alias; if any are set, ``default`` is required."""
    LEDGERS: dict[str, LedgerConfig] = Field(default_factory=dict)
    """Ledgers by alias: write once, read many (``immudb://``, ``memory://``)."""
    SHARDS: dict[str, ShardConfig] = Field(default_factory=dict)
    """Shard groups by name; route a domain to one in ``DATABASE_ROUTING``."""
    DATABASE_ROUTING: dict[str, str] = Field(default_factory=dict)
    """Domain label to target: a SQL alias or a shard group; others use default."""
    MIGRATIONS_DIR: Path = Field(default_factory=lambda: project_root() / "migrations")
    """Revisions of ``default``; any other target uses ``MIGRATIONS_DIR/<target>``."""
    CACHES: dict[str, CacheConfig] = Field(
        default_factory=lambda: {DEFAULT_CACHE_ALIAS: CacheConfig()}
    )
    """Caches by alias; ``default`` is required (``memory://`` unless set)."""
    BROKERS: dict[str, BrokerConfig] = Field(default_factory=dict)
    """Message brokers by alias; ``MESSAGING.BROKER`` names the worker's."""
    STORAGES: dict[str, StorageConfig] = Field(default_factory=dict)
    """File storages by alias (``domainkit.storage``); none unless set."""
    UPLOAD_SCANNER: ScannerConfig | None = None
    """The virus scanner ``save_upload`` streams uploads through; none unless set."""
    UPLOAD_CHECKS: UploadChecksConfig = Field(default_factory=UploadChecksConfig)
    """How the checks of uploaded files run: each in a process, under limits."""
    SEARCH: SearchConfig | None = None
    """The search engine ``search_backend()`` makes; none unless set."""
    TENANCY: TenancyConfig | None = None
    """Multi-tenancy (``domainkit.tenancy``); None: one tenant, no scoping."""
    DOCUMENTS: DocumentsConfig = Field(default_factory=DocumentsConfig)
    """How ``domainkit.documents`` renders documents: its Gotenberg server."""
    LOGGING: dict[str, Any] = Field(default_factory=_minimal_logging)
    """``logging.config.dictConfig`` mapping applied by ``setup()``."""
    EVENT_HANDLER_TIMEOUT: float = Field(default=10.0, gt=0, le=3600)
    """Seconds an in-process event handler may run before it is cut off."""
    SHUTDOWN_TIMEOUT: float = Field(default=15.0, gt=0, le=300)
    """Seconds a shutdown may take in all, split across its phases.

    Domain hooks, work in flight, background tasks, then connections (see
    ``domainkit.lifecycle``). With the server's own graceful shutdown, keep
    it under the orchestrator's grace period (30 s in Kubernetes).
    """

    ALLOWED_HOSTS: tuple[str, ...] = ("localhost", "127.0.0.1", "[::1]")
    """Accepted ``Host`` header values; ``*.example.com`` matches subdomains."""
    API_DOCS: bool | None = None
    """Serve ``/docs``, ``/redoc``, and ``/openapi.json``; None: with ``DEBUG`` only."""
    OPENAPI_OPERATION_IDS: Literal["fastapi", "route_name"] = "route_name"
    """Operation ids: the route's name (since 1.0), or FastAPI's (name, path, verb)."""
    ERROR_FORMAT: Literal["domainkit", "problem+json"] = "problem+json"
    """Error bodies: RFC 9457 problem details (since 1.0), or ``{"detail", "code"}``."""
    ERROR_TYPE_BASE_URL: str | None = Field(default=None, pattern=ABSOLUTE_URI)
    """Problem details: each code's ``type`` is this URL plus the code."""
    DEBUG_TOOLBAR: DebugToolbarConfig = Field(default_factory=DebugToolbarConfig)
    """Options of ``DebugToolbarMiddleware`` (development only)."""
    MAX_REQUEST_BODY_SIZE: int = Field(default=1_048_576, ge=1)
    """Largest accepted request body in bytes; larger requests get 413."""
    REQUEST_BODY_TIMEOUT: float = Field(default=10.0, gt=0, le=MAX_REQUEST_SECONDS)
    """Seconds a request may spend waiting for its body; longer gets 408."""
    REQUEST_TIMEOUT: float | None = Field(default=30.0, gt=0, le=MAX_REQUEST_SECONDS)
    """Seconds an HTTP request may take until its response starts; None: no limit."""
    MAX_CONCURRENT_REQUESTS: int | None = Field(
        default=1000, ge=1, le=MAX_REQUESTS_AT_ONCE
    )
    """HTTP requests each event loop works on at once; None: no cap."""
    MAX_QUEUED_REQUESTS: int = Field(default=100, ge=0, le=MAX_REQUESTS_AT_ONCE)
    """Requests past the cap that may wait for a slot; more are refused at once."""
    REQUEST_QUEUE_TIMEOUT: float = Field(default=1.0, ge=0, le=60)
    """Seconds a request past the cap waits for a slot before it is refused."""
    GZIP_MINIMUM_SIZE: int = Field(default=500, ge=0)
    """Bytes a response needs before ``GZipMiddleware`` compresses it."""
    GZIP_LEVEL: int = Field(default=6, ge=1, le=9)
    """``GZipMiddleware``'s compression level: 1 fastest, 9 smallest."""
    PROBE_PATHS: tuple[str, ...] = ("/health", "/ready", "/metrics")
    """Exact paths of the probes and the metrics scrape (``domainkit.http.health``,
    ``domainkit.http.metrics``). They are never counted against the rate limit
    or the concurrency cap, are served without reading credentials or naming
    a tenant, and are logged at DEBUG when they succeed. Change it where the
    probes are mounted elsewhere; the lists of each concern add paths of the
    project's own (ADR 0186)."""
    CONCURRENCY_EXEMPT_PATHS: tuple[str, ...] = ()
    """Exact paths never counted against the cap, besides ``PROBE_PATHS``."""
    HTTP_CLIENT: HttpClientConfig = Field(default_factory=HttpClientConfig)
    """Defaults of outgoing calls through ``domainkit.outbound.client``."""
    GUARD_LOOKUP_THREADS: int = Field(default=16, ge=1, le=MAX_LOOKUP_THREADS)
    """Threads that look host names up for guarded calls and webhooks, per process."""
    READINESS_TIMEOUT: float = Field(default=5.0, gt=0, le=60)
    """Seconds each readiness check may take before it counts as failed."""
    READINESS_CACHE_SECONDS: float = Field(default=1.0, ge=0)
    """Reuse a readiness result this long, so probe floods cannot load the database."""
    READINESS_DETAILS: bool = False
    """Name failing components in ``/ready`` responses; they are always logged."""
    READINESS_BROKERS: bool = False
    """``/ready`` checks each broker of ``BROKERS`` too (``broker:<alias>``).

    Off by default: a process serves while its broker is away, and commits
    leave their messages to the outbox's relay. Turn it on where a process
    cannot do its work without one.
    """
    ACCESS_LOG_QUIET_PATHS: tuple[str, ...] = ()
    """Successful requests to these paths, and to ``PROBE_PATHS``, are logged
    at DEBUG, not INFO."""
    ACCESS_LOG_SAMPLE_RATE: float = Field(default=1.0, ge=0.0, le=1.0)
    """Share of access lines written; from status 400 up, and slow ones: all of them."""
    ACCESS_LOG_SLOW_DURATION: float = Field(default=1.0, gt=0, le=MAX_REQUEST_SECONDS)
    """Seconds after which a request's access line is written whatever the rate."""
    ACCESS_LOG_PATH: Literal["template", "raw"] = "template"
    """The path logs, error reports, and the request context show: the route's
    template (``/accounts/{account_id}``, ``unmatched``), or the path as sent."""
    TRUSTED_PROXIES: tuple[IPvAnyNetwork | Literal["unix"], ...] = ()
    """Load balancers whose ``X-Forwarded-For``/``-Proto`` headers are believed.

    ``"unix"`` names the peer of a unix socket (``uvicorn --uds``), which
    has no address: the proxy that connects to it."""
    PROXY_SCHEME_HEADER: str | None = Field(
        default="X-Forwarded-Proto", pattern=HEADER_NAME
    )
    """The header in which trusted proxies say the client's scheme; None: none does."""
    PROXY_IDLE_TIMEOUT: float | None = Field(default=None, gt=0, le=MAX_LIFETIME)
    """Seconds the proxy in front keeps an idle connection to the server open;
    ``check`` warns where the server's keep-alive is not longer. None: unchecked."""
    ACCEPT_REQUEST_ID: Literal["proxies", "anyone", "never"] = "proxies"
    """Whose ``X-Request-ID`` names a request: ``TRUSTED_PROXIES``' only, any
    caller's (0.10's rule), or nobody's (always a new id). Out of format, it
    is replaced either way."""
    ACCEPT_TRACE_CONTEXT: Literal["proxies", "anyone", "never"] = "proxies"
    """Whose ``traceparent`` a request's span continues (``TracingMiddleware``):
    ``TRUSTED_PROXIES``' only, any caller's, or nobody's (each request starts a
    trace). Out of the W3C format, it is ignored either way."""
    RATE_LIMIT: str | None = None
    """Requests per caller, e.g. ``"300/minute"``; None disables the limit."""
    RATE_LIMIT_EXEMPT_PATHS: tuple[str, ...] = ()
    """Exact paths never counted, besides ``PROBE_PATHS``."""
    RATE_LIMIT_BACKEND: str = Field(
        default="domainkit.http.ratelimit.MemoryBackend", pattern=BACKEND_PATH
    )
    """A ``Backend`` class, by dotted path or by name; the default counts per process.
    ``check`` and the application's start refuse one with no ``hit``."""
    RATE_LIMIT_CACHE: str = DEFAULT_CACHE_ALIAS
    """The Redis cache ``RedisBackend`` keeps counts in, shared by every replica."""
    RATE_LIMIT_FALLBACK_REPLICAS: int | None = Field(default=None, ge=1, le=1024)
    """While Redis is down, ``RedisBackend`` counts each caller in its process at
    ``RATE_LIMIT`` divided by this many replicas; None lets requests through."""
    RATE_LIMIT_IPV6_PREFIX: int = Field(default=64, ge=1, le=128)
    """IPv6 clients are counted per network of this prefix length (one customer's)."""
    METRICS_TOKEN: SecretStr | None = None
    """Bearer token for ``/metrics``; without it staging and production refuse."""
    METRICS_STATEMENTS: bool = False
    """Time each SQL statement of the pools (``db_statement_duration_seconds``),
    by alias and first keyword (``domainkit[metrics]``); off, it costs nothing."""

    LIVE_MAX_CONNECTIONS: int = Field(default=1000, ge=1, le=1_000_000)
    """Open WebSockets and event streams per process; more are refused (503)."""
    LIVE_MAX_CONNECTIONS_PER_CALLER: int = Field(default=10, ge=1, le=1_000_000)
    """Open WebSockets and event streams per user, or per address if anonymous."""
    LIVE_SEND_QUEUE: int = Field(default=64, ge=1, le=10_000)
    """Messages or events a live connection may have waiting to be sent."""
    LIVE_SEND_TIMEOUT: float = Field(default=10.0, gt=0)
    """Seconds a message may take to reach the client before it counts as too slow."""
    LIVE_REAUTH_INTERVAL: float | None = Field(
        default=60.0, gt=0, le=MAX_REAUTH_INTERVAL
    )
    """Seconds between re-checks of an open connection's credentials and rules."""
    LIVE_FANOUT: LiveFanoutConfig = Field(default_factory=LiveFanoutConfig)
    """How committed live events reach every process (``live_events.share``)."""
    WEBSOCKET_IDLE_TIMEOUT: float = Field(default=300.0, gt=0)
    """Seconds without a message either way before a WebSocket is closed (1001)."""
    WEBSOCKET_MAX_LIFETIME: float = Field(default=3600.0, gt=0, le=MAX_LIFETIME)
    """Seconds a WebSocket may stay open before it is closed (1001)."""
    WEBSOCKET_MESSAGE_RATE: str | None = "20/second"
    """Messages a WebSocket client may send, such as ``"20/second"``; None: any."""
    SSE_KEEPALIVE: float = Field(default=15.0, gt=0)
    """Seconds of silence before an event stream sends a keep-alive comment."""
    SSE_MAX_LIFETIME: float = Field(default=3600.0, gt=0, le=MAX_LIFETIME)
    """Seconds an event stream may stay open; the client then reconnects."""
    ERROR_REPORTERS: tuple[str, ...] = ()
    """Callables ``(exc, context) -> None`` by dotted path, e.g. a Sentry adapter."""

    SECURE_HSTS_SECONDS: int = Field(default=0, ge=0)
    """``Strict-Transport-Security`` max-age; 0 omits the header."""
    SECURE_HSTS_INCLUDE_SUBDOMAINS: bool = False
    SECURE_CONTENT_TYPE_NOSNIFF: bool = True
    SECURE_REFERRER_POLICY: str | None = Field(
        default="no-referrer", pattern=REFERRER_POLICY
    )
    """``Referrer-Policy``: its policies, comma-separated; None omits it."""
    X_FRAME_OPTIONS: Literal["DENY", "SAMEORIGIN"] = "DENY"
    SECURE_CONTENT_SECURITY_POLICY: str | None = Field(
        default=DEFAULT_CONTENT_SECURITY_POLICY, pattern=HEADER_VALUE
    )
    """``Content-Security-Policy`` of responses that set none; None omits it."""
    SECURE_PERMISSIONS_POLICY: str | None = Field(
        default=DEFAULT_PERMISSIONS_POLICY, pattern=HEADER_VALUE
    )
    """``Permissions-Policy`` of responses that set none; None omits it."""
    SECURE_CROSS_ORIGIN_OPENER_POLICY: (
        Literal["same-origin", "same-origin-allow-popups", "unsafe-none"] | None
    ) = "same-origin"
    """``Cross-Origin-Opener-Policy`` of responses that set none; None omits it."""
    SERVER_HEADER: str | None = Field(default=None, pattern=SERVER_HEADER_VALUE)
    """The ``Server`` header of every HTTP answer, errors too; "" none; None as sent."""

    CORS_ALLOWED_ORIGINS: tuple[Annotated[str, Field(pattern=ORIGIN)], ...] = ()
    CORS_ALLOWED_METHODS: tuple[Annotated[str, Field(pattern=CORS_NAME)], ...] = (
        "GET",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
    )
    CORS_ALLOWED_HEADERS: tuple[Annotated[str, Field(pattern=CORS_NAME)], ...] = (
        "Authorization",
        "Content-Type",
        "X-Request-ID",
        "If-Match",
        "If-None-Match",
        "Idempotency-Key",
        "X-Flow-Token",
    )
    """Request headers a browser may send: conditional and keyed writes too,
    and the steps of a signup or reset flow (``X-Flow-Token``, since 2.14)."""
    CORS_EXPOSE_HEADERS: tuple[Annotated[str, Field(pattern=CORS_NAME)], ...] = (
        "X-Request-ID",
        "ETag",
        "Location",
        "Retry-After",
        "RateLimit-Limit",
        "RateLimit-Remaining",
        "RateLimit-Reset",
        "Idempotent-Replayed",
        "Content-Language",
        "Deprecation",
        "Sunset",
        "Link",
    )
    """Response headers a browser lets a script on an allowed origin read (WEB-19)."""
    CORS_MAX_AGE: int = Field(default=600, ge=0, le=86_400)
    """Seconds a browser may keep a preflight's answer."""
    CORS_ALLOW_CREDENTIALS: bool = False

    LANGUAGE_CODE: str = Field(default="en", pattern=LANGUAGE_PATTERN)
    """The language of responses when the caller asks for none of ``LANGUAGES``."""
    LANGUAGES: tuple[tuple[str, str], ...] = (("en", "English"), ("ar", "Arabic"))
    """``(code, name)`` of each language responses may be in (``LocaleMiddleware``)."""
    LOCALE_PATHS: tuple[Path, ...] = ()
    """Directories of ``<locale>/LC_MESSAGES/messages.mo``, ahead of the domains'."""
    TIME_ZONE: str = "UTC"
    """The zone dates are shown in (``localtime``); they are stored in UTC."""

    @field_validator("SILENCED_CHECKS")
    @classmethod
    def check_silenced(cls, ids: tuple[str, ...]) -> tuple[str, ...]:
        """Warnings' ids, each once: an error cannot be silenced."""
        return validate_silenced(ids)

    def __repr_args__(self) -> Iterator[tuple[str | None, Any]]:
        """Show declared settings; domain settings, which may hold keys, hidden."""
        domain = self.model_extra or {}
        for name, value in super().__repr_args__():
            yield name, HIDDEN if name in domain else value

    @model_serializer(mode="wrap")
    def _hide_domain_settings(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, Any]:
        """Dump domain settings hidden: they are checked, and typed, elsewhere."""
        dumped: dict[str, Any] = handler(self)
        return {
            name: HIDDEN if name in (self.model_extra or {}) else value
            for name, value in dumped.items()
        }

    @model_validator(mode="after")
    def check_consistency(self) -> Self:
        """Reject combinations that are unsafe or would fail later at runtime."""
        self._check_databases()
        if DEFAULT_CACHE_ALIAS not in self.CACHES:
            raise ValueError("CACHES must define the 'default' alias")
        if len(set(self.INSTALLED_DOMAINS)) != len(self.INSTALLED_DOMAINS):
            raise ValueError("INSTALLED_DOMAINS contains duplicates")
        if self.CORS_ALLOW_CREDENTIALS and "*" in self.CORS_ALLOWED_ORIGINS:
            raise ValueError("CORS_ALLOW_CREDENTIALS cannot be used with origin '*'")
        if self.RATE_LIMIT is not None:
            parse_rate(self.RATE_LIMIT)
        self._check_live_connections()
        self._check_i18n()
        if self.ENVIRONMENT in DEPLOYED_ENVIRONMENTS and (
            errors := self.deployment_errors()
        ):
            raise ValueError(str(CheckFailed("The deployment checks failed", errors)))
        return self

    def _check_databases(self) -> None:
        """Validate aliases, shard groups, and routing targets together."""
        sql = self.DATABASES
        if sql and DEFAULT_DB_ALIAS not in sql:
            raise ValueError(f"DATABASES must define the {DEFAULT_DB_ALIAS!r} alias")
        sharded: dict[str, str] = {}
        for group, shards in self.SHARDS.items():
            if group in self.DATABASES:
                raise ValueError(f"shard group {group!r} has the name of an alias")
            for alias in shards.DATABASES:
                if alias not in sql or alias == DEFAULT_DB_ALIAS:
                    raise ValueError(
                        f"shard group {group!r}: {alias!r} must be a SQL alias "
                        f"other than {DEFAULT_DB_ALIAS!r}"
                    )
                if alias in sharded:
                    raise ValueError(
                        f"{alias!r} is in shard groups {sharded[alias]!r} and {group!r}"
                    )
                sharded[alias] = group
        replicas = self._check_replicas(sharded)
        for label, target in self.DATABASE_ROUTING.items():
            if target in self.SHARDS or (
                target in sql and target not in sharded and target not in replicas
            ):
                continue
            raise ValueError(
                f"DATABASE_ROUTING[{label!r}] = {target!r} must name a shard group "
                "or a SQL alias outside the shard groups that is not a replica"
            )

    def _check_live_connections(self) -> None:
        """The message rate reads, and a caller's cap fits in the process's."""
        if self.WEBSOCKET_MESSAGE_RATE is not None:
            parse_rate(self.WEBSOCKET_MESSAGE_RATE)
        if self.LIVE_MAX_CONNECTIONS_PER_CALLER > self.LIVE_MAX_CONNECTIONS:
            raise ValueError(
                "LIVE_MAX_CONNECTIONS_PER_CALLER cannot exceed LIVE_MAX_CONNECTIONS"
            )
        fanout = self.LIVE_FANOUT
        if fanout.BACKEND == "postgres" and fanout.ALIAS not in self.DATABASES:
            raise ValueError(f"LIVE_FANOUT.ALIAS {fanout.ALIAS!r} is not in DATABASES")
        if fanout.BACKEND == "redis" and fanout.ALIAS not in self.CACHES:
            raise ValueError(f"LIVE_FANOUT.ALIAS {fanout.ALIAS!r} is not in CACHES")

    def _check_i18n(self) -> None:
        """Languages are codes like ``pt-br``, listed once; the zone exists."""
        codes = [code for code, _ in self.LANGUAGES]
        if not codes:
            raise ValueError("LANGUAGES must list at least one language")
        if bad := [code for code in codes if not re.fullmatch(LANGUAGE_PATTERN, code)]:
            raise ValueError(
                f"LANGUAGES codes are lower case, as 'ar' or 'pt-br', not {bad}"
            )
        if len(set(codes)) != len(codes):
            raise ValueError("LANGUAGES lists a language twice")
        if self.LANGUAGE_CODE not in codes:
            raise ValueError(
                f"LANGUAGE_CODE {self.LANGUAGE_CODE!r} is not in LANGUAGES"
            )
        try:
            ZoneInfo(self.TIME_ZONE)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError(
                f"TIME_ZONE {self.TIME_ZONE!r} is not a time zone, such as "
                "'Africa/Cairo' or 'UTC' (install tzdata if the system has none)"
            ) from None

    def _check_replicas(self, sharded: Mapping[str, str]) -> dict[str, str]:
        """Each replica is another alias, of one primary, and nothing more.

        A replica is not ``default``, in no shard group, and has no replicas
        of its own, so nothing ever writes to or migrates it. Only a
        replica takes ``MAX_LAG``.
        """
        replicas: dict[str, str] = {}
        for primary, config in self.DATABASES.items():
            for alias in config.REPLICAS:
                if alias not in self.DATABASES or alias in {primary, DEFAULT_DB_ALIAS}:
                    raise ValueError(
                        f"DATABASES[{primary!r}].REPLICAS: {alias!r} must be "
                        f"another SQL alias in DATABASES, not {DEFAULT_DB_ALIAS!r}"
                    )
                if alias in replicas or alias in sharded:
                    raise ValueError(
                        f"{alias!r} is a replica of {primary!r}, so it cannot also "
                        "be another's replica or in a shard group"
                    )
                if self.DATABASES[alias].REPLICAS:
                    raise ValueError(f"replica {alias!r} cannot have REPLICAS")
                replicas[alias] = primary
        for alias, config in self.DATABASES.items():
            if config.MAX_LAG is not None and alias not in replicas:
                raise ValueError(
                    f"DATABASES[{alias!r}].MAX_LAG bounds a read replica's lag, "
                    f"and no alias lists {alias!r} in its REPLICAS"
                )
        return replicas

    def deployment_warnings(self) -> list[str]:
        """Weak but valid choices in staging and production; ``check`` lists them.

        Unlike the deployment checks, they do not stop the application: an
        API may publish its documentation on purpose, for example. Each is
        a ``CheckMessage`` with an id that ``SILENCED_CHECKS`` may list.
        """
        if self.ENVIRONMENT not in DEPLOYED_ENVIRONMENTS:
            return []
        warnings: list[str] = []
        if self.API_DOCS:
            warnings.append(
                CheckMessage(
                    "security.W001",
                    "API_DOCS publishes /docs, /redoc, and /openapi.json to "
                    "anyone; set it to False unless the API is public.",
                )
            )
        if not self.SECURE_HSTS_SECONDS:
            warnings.append(
                CheckMessage(
                    "security.W002",
                    "SECURE_HSTS_SECONDS is 0, so browsers may still use plain "
                    "HTTP; set it (31536000 is a year) once HTTPS works everywhere.",
                )
            )
        if self.RATE_LIMIT is None or RATE_LIMIT_MIDDLEWARE not in self.MIDDLEWARE:
            warnings.append(
                CheckMessage(
                    "security.W003",
                    f"Requests are not rate limited; set RATE_LIMIT and list "
                    f"{RATE_LIMIT_MIDDLEWARE} in MIDDLEWARE.",
                )
            )
        elif not self.TRUSTED_PROXIES:
            warnings.append(
                CheckMessage(
                    "security.W004",
                    "TRUSTED_PROXIES is empty, so callers are rate limited by the "
                    "address they connect from: behind a load balancer or proxy, "
                    "they all share its count. List its networks in TRUSTED_PROXIES.",
                )
            )
        if self.LIVE_REAUTH_INTERVAL is None:
            warnings.append(
                CheckMessage(
                    "security.W005",
                    "LIVE_REAUTH_INTERVAL is None, so an open WebSocket or event "
                    "stream keeps a revoked token or a removed permission until it "
                    "closes; set it (60 is a minute).",
                )
            )
        if "*" in self.CORS_ALLOWED_ORIGINS:
            warnings.append(
                CheckMessage(
                    "security.W006",
                    "CORS_ALLOWED_ORIGINS allows '*': any web site may call the "
                    "API from its visitors' browsers and read the answers.",
                    "List the origins of the sites that call the API, as "
                    "'https://app.example.com'.",
                )
            )
        renderer = self.DOCUMENTS.RENDERER
        if renderer is not None and renderer.USERNAME is None:
            warnings.append(
                CheckMessage(
                    "documents.W001",
                    "DOCUMENTS.RENDERER has no USERNAME and PASSWORD: Gotenberg "
                    "renders, and fetches what a page links, for anyone who "
                    "reaches it.",
                    "Start Gotenberg with --api-enable-basic-auth, give it "
                    "GOTENBERG_API_BASIC_AUTH_USERNAME and "
                    "GOTENBERG_API_BASIC_AUTH_PASSWORD, and set them here; or "
                    "silence documents.W001 where only this service reaches it.",
                )
            )
        if self.UPLOAD_SCANNER is not None and (
            clear := self.UPLOAD_SCANNER.sends_in_clear()
        ):
            warnings.append(
                CheckMessage(
                    "security.W007",
                    f"UPLOAD_SCANNER sends every upload to clamd at {clear} in "
                    "clear: clamd speaks no TLS, and asks no one who they are.",
                    "Put a TLS proxy in front of clamd (stunnel) and set "
                    "UPLOAD_SCANNER's OPTIONS tls=True, or run clamd on this "
                    "host. On a network only the service reaches, silence "
                    "security.W007 (docs/uploads.md, 'Virus scanning').",
                )
            )
        warnings.extend(self._load_warnings())
        warnings.extend(self._database_warnings())
        return warnings

    def _load_warnings(self) -> list[str]:
        """Requests without a deadline or a cap, and PgBouncer left unsaid."""
        warnings: list[str] = []
        if self.REQUEST_TIMEOUT is None or DEADLINE_MIDDLEWARE not in self.MIDDLEWARE:
            warnings.append(
                CheckMessage(
                    "deploy.W001",
                    f"Requests have no deadline, so a slow one holds its resources "
                    f"for as long as it takes; set REQUEST_TIMEOUT and list "
                    f"{DEADLINE_MIDDLEWARE} in MIDDLEWARE.",
                )
            )
        if (
            self.MAX_CONCURRENT_REQUESTS is None
            or CONCURRENCY_MIDDLEWARE not in self.MIDDLEWARE
        ):
            warnings.append(
                CheckMessage(
                    "deploy.W002",
                    f"Requests are not shed under load, so they queue without end; "
                    f"set MAX_CONCURRENT_REQUESTS and list {CONCURRENCY_MIDDLEWARE} "
                    f"in MIDDLEWARE.",
                )
            )
        if pooled := sorted(a for a, db in self.DATABASES.items() if db.looks_pooled()):
            warnings.append(
                CheckMessage(
                    "deploy.W003",
                    f"DATABASES {pooled} seem to go through PgBouncer (port "
                    f"{PGBOUNCER_PORT}, or a statement cache turned off in "
                    f"CONNECT_ARGS); set PGBOUNCER = True, so timeouts hold per "
                    f"transaction and prepared statements do not clash.",
                )
            )
        return warnings

    def _database_warnings(self) -> list[str]:
        """Pools sized by default, and SQLite, where deployed (INFRA-08)."""
        warnings: list[str] = []
        network = {
            alias: db
            for alias, db in self.DATABASES.items()
            if is_network_database(db.URL.get_secret_value())
        }
        if unsized := sorted(a for a, db in network.items() if db.POOL_SIZE is None):
            warnings.append(
                CheckMessage(
                    "deploy.W004",
                    f"DATABASES {unsized} have no POOL_SIZE, so each process "
                    f"opens up to {DEFAULT_POOL_SIZE + DEFAULT_MAX_OVERFLOW} "
                    f"connections (SQLAlchemy's {DEFAULT_POOL_SIZE} plus "
                    f"{DEFAULT_MAX_OVERFLOW} overflow), whatever the server's "
                    "max_connections allows.",
                    "Set POOL_SIZE and MAX_OVERFLOW so that processes x replicas "
                    "x (POOL_SIZE + MAX_OVERFLOW) stays below max_connections.",
                )
            )
        if local := sorted(set(self.DATABASES) - set(network)):
            warnings.append(
                CheckMessage(
                    "deploy.W005",
                    f"DATABASES {local} are SQLite files: each process and host "
                    "sees its own, and writes wait for one another.",
                    "Use PostgreSQL in staging and production.",
                )
            )
        return warnings

    def deployment_errors(self) -> list[CheckMessage]:
        """Every breach of the security baseline for staging and production.

        Staging and production refuse to load settings with any; all of
        them are reported at once. Errors are never silenced. The messages
        never quote a key.
        """
        where = f"in {self.ENVIRONMENT}"
        errors: list[CheckMessage] = []
        if self.DEBUG:
            errors.append(
                CheckMessage(
                    "security.E001",
                    f"DEBUG must be False {where}",
                    "DEBUG shows tracebacks and settings to callers.",
                )
            )
        if DEBUG_TOOLBAR_MIDDLEWARE in self.MIDDLEWARE:
            errors.append(
                CheckMessage(
                    "security.E002",
                    f"{DEBUG_TOOLBAR_MIDDLEWARE} is for development; remove it "
                    f"from MIDDLEWARE {where}",
                )
            )
        if "*" in self.ALLOWED_HOSTS:
            errors.append(
                CheckMessage(
                    "security.E003",
                    f"ALLOWED_HOSTS must list real host names {where}",
                    "List the names clients reach the service by, as "
                    "'api.example.com'.",
                )
            )
        if any(
            not isinstance(network, str) and network.prefixlen == 0
            for network in self.TRUSTED_PROXIES
        ):
            errors.append(
                CheckMessage(
                    "security.E004",
                    f"TRUSTED_PROXIES must list the proxies' networks, not every "
                    f"address {where}: any caller could choose its own address",
                )
            )
        errors.extend(self._store_errors(where))
        errors.extend(self._secret_key_errors(where))
        renderer = self.DOCUMENTS.RENDERER
        if renderer is not None and renderer.plain_http():
            errors.append(
                CheckMessage(
                    "documents.E001",
                    f"DOCUMENTS.RENDERER.URL must use https {where}: documents, "
                    "and the renderer's password, would cross the network "
                    "unencrypted",
                    "Serve Gotenberg over TLS (--api-tls-cert-file and "
                    "--api-tls-key-file) and give its https URL. A renderer on "
                    "this host (localhost) may keep http, and so may a network "
                    "that encrypts by itself, with ALLOW_HTTP = True.",
                )
            )
        return errors

    def _store_errors(self, where: str) -> Iterator[CheckMessage]:
        """Databases, ledgers, caches, brokers, and storages that cannot hold."""
        rules: tuple[_StoreRule, ...] = (
            _StoreRule(
                "security.E005",
                "ECHO logs every statement; disable it",
                "",
                lambda db: db.ECHO,
            ),
            _StoreRule(
                "security.E006",
                "LOG_PARAMETERS exposes bound values; disable it",
                "",
                lambda db: db.LOG_PARAMETERS,
            ),
            _StoreRule(
                "security.E007",
                "SSLMODE must be 'verify-full'",
                "",
                lambda db: (
                    is_network_database(db.URL.get_secret_value())
                    and db.SSLMODE != "verify-full"
                ),
            ),
            _StoreRule(
                "deploy.E001",
                "memory:// ledgers are for tests; use immudb",
                "LEDGERS",
                lambda ledger: ledger.scheme == "memory",
            ),
            _StoreRule(
                "security.E008",
                "ledgers need TLS_CA (TLS)",
                "LEDGERS",
                lambda ledger: ledger.TLS_CA is None,
            ),
            _StoreRule(
                "security.E009",
                "ledgers need SERVER_SIGNING_KEY (signed states)",
                "LEDGERS",
                lambda ledger: ledger.SERVER_SIGNING_KEY is None,
            ),
            _StoreRule(
                "security.E010",
                "network caches need rediss:// (TLS)",
                "CACHES",
                lambda cache: cache.is_network() and not cache.uses_tls(),
            ),
            _StoreRule(
                "security.E011",
                "caches must verify the server certificate",
                "CACHES",
                lambda cache: not cache.verifies_tls(),
            ),
            _StoreRule(
                "security.E012",
                "network caches need a password or a client certificate",
                "CACHES",
                lambda cache: cache.is_network() and not cache.has_credentials(),
            ),
            _StoreRule(
                "deploy.E002",
                "memory:// brokers serve one process; use RabbitMQ",
                "BROKERS",
                lambda broker: broker.scheme == "memory",
            ),
            _StoreRule(
                "security.E013",
                "network brokers need TLS (amqps, rediss, nats+tls, kafka+ssl)",
                "BROKERS",
                lambda broker: (
                    broker.is_network() and broker.scheme not in BROKER_TLS_SCHEMES
                ),
            ),
            _StoreRule(
                "security.E014",
                "brokers must verify the server certificate",
                "BROKERS",
                lambda broker: not broker.verifies_tls(),
            ),
            _StoreRule(
                "security.E015",
                "brokers need a user of their own, not guest",
                "BROKERS",
                lambda broker: (
                    broker.scheme != "memory" and not broker.has_credentials()
                ),
            ),
        )
        stores: dict[str, Mapping[str, Any]] = {
            "": self.DATABASES,
            "LEDGERS": self.LEDGERS,
            "CACHES": self.CACHES,
            "BROKERS": self.BROKERS,
        }
        for rule in rules:
            configs = stores[rule.setting]
            if aliases := sorted(
                a for a, config in configs.items() if rule.breaks(config)
            ):
                named = f"{rule.setting} {aliases}" if rule.setting else str(aliases)
                yield CheckMessage(rule.id, f"{rule.message} {where} for {named}")
        if aliases := sorted(
            alias
            for alias, storage in self.STORAGES.items()
            if storage.BACKEND == MEMORY_STORAGE
        ):
            yield CheckMessage(
                "deploy.E003",
                f"memory storages keep files in one process, until it ends; use "
                f"FileSystemStorage or a storage of your own {where} for "
                f"STORAGES {aliases}",
            )
        if self.SEARCH is not None and self.SEARCH.BACKEND == MEMORY_SEARCH:
            yield CheckMessage(
                "deploy.E007",
                f"a memory search index lives in one process; use Meilisearch or "
                f"OpenSearch {where} for SEARCH",
            )

    def _secret_key_errors(self, where: str) -> Iterator[CheckMessage]:
        """A missing, short, simple, or development ``SECRET_KEY``.

        Fallbacks are held to the same rules: they still verify signatures.
        The errors never quote a key.
        """
        if self.SECRET_KEY is None:
            yield CheckMessage(
                "security.E016",
                f"SECRET_KEY is required {where}: it signs cookies, codes, "
                "and other values the service hands out",
                "Make one with: python -c 'import secrets; "
                "print(secrets.token_urlsafe(64))'.",
            )
            return
        keys = [("SECRET_KEY", self.SECRET_KEY)]
        keys += [("SECRET_KEY_FALLBACKS", key) for key in self.SECRET_KEY_FALLBACKS]
        for name, key in keys:
            value = key.get_secret_value()
            if value.startswith(DEVELOPMENT_KEY_PREFIXES):
                yield CheckMessage(
                    "security.E017", f"{name} holds a development key {where}"
                )
            elif (
                len(value) < SECRET_KEY_MIN_LENGTH
                or len(set(value)) < SECRET_KEY_MIN_CHARACTERS
            ):
                yield CheckMessage(
                    "security.E018",
                    f"{name} must be random, with at least "
                    f"{SECRET_KEY_MIN_LENGTH} characters, {where}",
                )
