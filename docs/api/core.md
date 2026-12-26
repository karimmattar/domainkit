# Public API: setup, settings, and the process

`domainkit` itself, its domains and their hooks, settings, checks, the
clock and deadlines, logs, reports, and traces, translations, signing,
commands, tasks, and the test tools. Part of the [public API](../api.md),
under its compatibility policy.

## `domainkit`

domainkit: a Django-style framework for domain-driven FastAPI services.

- `__version__`: The installed distribution's version, as `importlib.metadata` reports it.
- `setup`: Configure logging and load the installed domains (`django.setup()`).

## `domainkit.apps`

Installed domains (`django.apps`): configuration classes and the registry.

- `DomainConfig`: Describe one installed domain: its label, settings, and what it requires.
- `DomainRegistry`: Installed domains in `INSTALLED_DOMAINS` order.
- `Requirement`: A domain package another needs in `INSTALLED_DOMAINS`, and why.
- `registry`: The process-wide registry populated by `domainkit.setup()`.

## `domainkit.apps.hooks`

Typed hooks a domain registers for what it takes part in.

- `Hook`: One registered function, and the domain that registered it.
- `HookPoint`: Functions installed domains registered for one purpose, in domain order.
- `hooks_kept`: Put every hook point's registrations back as they were, when the block ends.
- `on_check_application`: Problems with the built application: `(app)`, best as `CheckMessage`.
- `on_deployment_warnings`: Weak but valid settings where deployed: `()`; none elsewhere.
- `on_erase_subject`: Erase the copies kept of a person's data: `(subject, reason)`.
- `on_export_subject`: What the domain keeps about a person outside its aggregates: `(subject)`.
- `on_ready`: Raise when the domain cannot serve traffic (`/ready`): `()`.
- `on_retain_subject`: Say why a person's data must be kept for now: `(subject, reason)`.
- `on_seed`: Add the rows a fresh database needs (`manage.py seed`): `()`.
- `on_shutdown`: Release what the domain's startup hooks opened: `()`.
- `on_startup`: Open process resources, such as clients and pools: `()`.
- `unregistered_methods`: `apps.W001`: each `start` or `stop` coroutine method no point holds.

## `domainkit.architecture`

Enforce the dependency rules of a domain-driven package layout.

- `ALLOWED_MODULES`: Modules a layer may import although a library it must not use holds them.
- `FORBIDDEN_LAYERS`: Layers of the same domain that each layer must not import.
- `FORBIDDEN_LIBRARIES`: Libraries each layer must not import.
- `LAYER_MODULES`: The simple layout's modules, and the layer each one is.
- `PUBLIC_SURFACE`: Parts of a domain that other domains may import.
- `LayerRules`: The rules one check applies; the defaults are the tables above.
- `Violation`: One import that breaks a rule.
- `check_domain`: Return the rule violations in domain `package`.
- `check_domains`: Check every domain in `installed`, under `rules` (the project's).
- `layer_warnings`: Nothing since 3.0: what it warned of is `check_domains`'s error now. Deprecated in 3.0, removed in 4.0.

## `domainkit.checks`

System checks: what `check` and startup find, each with an id and a level.

- `MAX_SILENCED_CHECKS`: The most ids `SILENCED_CHECKS` may list.
- `CheckFailed`: Checks found errors; the message lists every one, with its id.
- `CheckMessage`: One finding of a check: the message, with an `id` and a `hint`.
- `Level`: How serious a check's finding is, read from its id's letter.
- `describe`: One finding as `check` prints it: the id, the message, the hint.
- `probes_left_out`: `probes.W001`: the list `name` names some of `probes`, not all.
- `silence`: `messages` without those whose id `SILENCED_CHECKS` lists.
- `validate_silenced`: Check `SILENCED_CHECKS`: ids of warnings, each once, and not too many.

## `domainkit.clock`

The framework's clock: the one place domainkit reads the time.

- `FrozenClock`: A clock that stands at a moment, or ticks on from it, until moved.
- `Moment`: A time to freeze at: an ISO 8601 string, a date (its midnight), or a datetime.
- `freeze_time`: Return a clock frozen at `when` (default: now), for a `with` block.
- `frozen`: Return the frozen clock in use in this context, or None for real time.
- `moment`: Return `when` as an aware datetime in UTC; None means `now()`.
- `monotonic`: Return seconds from an arbitrary start, for intervals (`time.monotonic`).
- `now`: Return the current time, aware and in UTC (the frozen clock's, if any).
- `today`: Return today's date in UTC (the frozen clock's, if any).

## `domainkit.cloud`

Credentials for cloud services, shared by the adapters that call them.

- `CloudAuthError`: A cloud service refused the credentials, or could not be asked for a token.
- `TokenSource`: Access tokens per scope, each kept until five minutes before it expires.

## `domainkit.cloud.azure`

Microsoft Entra ID tokens, and Azure Storage's Shared Key (`domainkit[cloud]`).

- `EntraApplication`: An application registered in Entra ID, with a client secret.
- `ManagedIdentity`: The identity Azure gives this host, through its instance metadata service.
- `blob_sas`: A service SAS for one blob: the query string to append to its URL.
- `shared_key`: The `Authorization` header Azure Storage's Shared Key gives this request.

## `domainkit.cloud.google`

OAuth tokens for a Google service account (`domainkit[cloud]`).

- `GoogleAccount`: Who calls Google's APIs: an email, and access tokens per scope.
- `MetadataAccount`: The account Google Cloud runs this code as, through the metadata server.
- `ServiceAccount`: A service account from its key file: it signs its own token requests.

## `domainkit.conf`

Django-style settings access.

- `DEFAULT_CACHE_ALIAS`: The alias of the cache used when none is named: `"default"`.
- `DEFAULT_DB_ALIAS`: The alias of the database used when none is named: `"default"`.
- `DEPLOYED_ENVIRONMENTS`: Environments held to the deployment checks in `Settings`.
- `SETTINGS_MODULE_VARIABLE`: The environment variable naming the settings module, after the project's prefix.
- `UNSET`: Pass to `override_settings` to remove a setting (Django's `del settings.X`); the same object as `domainkit.ddd.UNSET`.
- `ArchitectureConfig`: `ARCHITECTURE`: what the project adds to the layer rules `check` enforces.
- `BrokerConfig`: One `BROKERS` entry: a message broker the worker takes its work from.
- `CacheConfig`: One `CACHES` entry: where cached values live, and for how long.
- `DatabaseConfig`: One `DATABASES` entry: an SQLAlchemy async URL plus connection options.
- `DebugToolbarConfig`: `DEBUG_TOOLBAR`: what `DebugToolbarMiddleware` adds while `DEBUG`.
- `Env`: Read prefixed variables and convert them, failing with the variable name.
- `HttpClientConfig`: `HTTP_CLIENT`: what `domainkit.outbound.client` clients do by default.
- `LedgerConfig`: One `LEDGERS` entry: write once, read many, verified on the client.
- `SearchConfig`: `SEARCH`: the search engine documents are indexed in (`domainkit.search`).
- `ServeConfig`: `SERVE`: the server `manage.py serve` starts, and its limits.
- `Settings`: Validated, read-only settings; extra names are checked at `setup()`.
- `ShardConfig`: One `SHARDS` group: SQL databases that share a schema, split by key.
- `StorageConfig`: One `STORAGES` entry: a `Storage` class and its arguments (Django's).
- `TenancyConfig`: `TENANCY`: how a request names its tenant, and where its data lives.
- `configure`: Load `module_name` now instead of `<PREFIX>SETTINGS_MODULE`.
- `load_settings`: Validate every public UPPERCASE name of `module_name`.
- `override_settings`: Temporarily replace settings, re-running schema validation.
- `reset_settings`: Forget loaded settings; the next access loads them again.
- `settings`: Typed, lazily loaded settings for the selected module.
- `use_settings`: Temporarily load another settings module, then restore the current one.

## `domainkit.conf.backends`

The backend classes a setting names, loaded one way (ADR 0196, new in 2.9).

- `BackendHandler`: The classes one setting names, imported, checked, and made once per settings.

## `domainkit.context`

Per-request context shared by logging and error responses.

- `SYSTEM_ACTOR`: The actor of work no caller asked for: periodic tasks, commands' messages.
- `RequestContext`: Facts about the request or job being served; no personal data.
- `bind_request`: Make `context` current for the duration of the block.
- `client_group`: The address a client is counted by: IPv4 as is, IPv6 by its network.
- `current_request`: Return the request being served, or None outside a request.

## `domainkit.deadlines`

Deadlines: how long the work of a request, or of a block, may take.

- `AfterCommit`: What follows a commit, free of the task's deadlines (see `after_commit`).
- `Deadline`: When the work of a request, or of a `timeout` block, must be done.
- `DeadlineExceeded`: The deadline ran out: the request's, or that of a `timeout` block.
- `Timeout`: A block bounded by its seconds and the deadline (see `timeout`).
- `after_commit`: Run what follows a commit in a `with` block no deadline cuts off.
- `current_deadline`: Return the deadline of the work being done, or None outside one.
- `enforced`: Whether a timer cuts the running task off when its deadline passes.
- `remaining`: Return the seconds left before the deadline; None without one.
- `timeout`: Bound an `async with` block by `seconds` and by the deadline.
- `within`: Await `awaitable`, bounded by `seconds` and by the deadline.

## `domainkit.debug`

Development aids: SQL per request, likely N+1 queries, and profiles.

- `DebugToolbarMiddleware`: Time the SQL of each request; warn about likely N+1 queries.
- `QueryLog`: The statements run while it was recording.
- `record_queries`: Record the statements run in this context (and tasks it starts).

## `domainkit.deprecation`

How domainkit retires an API (the policy is in `docs/versioning.md`).

- `DomainkitDeprecationWarning`: A domainkit API that a later release removes; the message says what to use.
- `moved`: A module `__getattr__` for `names` that moved: name to its new module.
- `renamed`: A module `__getattr__` for `names` that were renamed: old name to new path.

## `domainkit.encryption`

Secrets the database keeps, encrypted: AES-256-GCM under a key from `SECRET_KEY`.

- `DecryptionFailed`: No key decrypts the value: wrong key, other associated data, or tampering.
- `SecretBox`: Encrypts and decrypts values for one purpose.

## `domainkit.exceptions`

Errors raised by the framework itself (`django.core.exceptions`).

- `DomainkitError`: The root of every exception domainkit raises.
- `ImproperlyConfigured`: Settings, the environment, or the installed domains are invalid.
- `ServiceBusy`: Something the operation needs is busy now; trying again later may work.
- `UpstreamError`: A service this one called failed it: unavailable, too slow, or too large.

## `domainkit.inspection`

What an uploaded document holds, checked before it is kept (`documents` extra).

- `DecodeBudget`: What a call may still decode, and pypdf's limits within it: one per call.
- `FileRefused`: The file is of its type, but holds what is not accepted.
- `NotOfType`: The file is not of the type its first bytes suggested.
- `OfficeCheck`: Refuse an Office document with macros, objects, or outside links.
- `PdfCheck`: Refuse a PDF that runs, sends, or hides something; or is too long.
- `Tally`: What a `bounded_reader` may read of a file, and what it read.
- `bounded_reader`: A `PdfReader` of pypdf that reads a file within a `Tally`'s bounds.
- `decoded_in_python`: The filter of `IN_PYTHON` decoding `stream` first, and the bytes it stores.
- `filters_refused`: Why `stream` is not decoded, read from its filters before it is, or None.
- `run_checks`: Run `checks` on `file` in a process of their own; the first that took it.

## `domainkit.i18n`

Responses in the caller's language, and dates in the business's time zone.

- `LazyString`: A translation made each time the string is used, in the language active then.
- `date_format`: A date, or the local date of an aware datetime: `Oct 19, 2026`.
- `datetime_format`: An aware datetime in the current zone: `Oct 19, 2026, 3:04 PM`.
- `get_language`: The language of the request or block being served (`LANGUAGE_CODE` if none).
- `gettext`: `message` in the active language, or itself when no catalog has it.
- `gettext_lazy`: `gettext` when the string is used.
- `gettext_noop`: Mark `message` for translators without translating it now.
- `localdate`: The date `value` (default: now) falls on in `timezone`.
- `localtime`: `value` (default: now) in `timezone` (default: the current zone).
- `negotiate`: The language of `languages` an `Accept-Language` header prefers most.
- `ngettext`: The form of `singular`/`plural` for `n`, by the language's plural rule.
- `ngettext_lazy`: `ngettext` when the string is used.
- `npgettext`: `ngettext` within `context`.
- `number_format`: `value` with the language's digits and separators (`1,234.5` in English).
- `override`: Use `language` (`"ar"`) inside the block, as a request in it would.
- `pgettext`: `message` as translated in `context` (a `msgctxt`).
- `pgettext_lazy`: `pgettext` when the string is used.
- `time_format`: A time, or the local time of an aware datetime: `3:04 PM`.
- `timezone`: Local time for display (Django's `django.utils.timezone`).
- `validation_message`: The `msg` of one pydantic (or FastAPI) validation error, translated.

## `domainkit.i18n.formats`

Numbers and dates written as each language writes them.

- `ARABIC`: CLDR's `ar`: Arabic-Indic digits, Arabic month names, and RLM marks.
- `LocaleFormats`: How one language writes numbers and dates (an abridged CLDR locale).
- `date_format`: A date, or the local date of an aware datetime: `Oct 19, 2026`.
- `datetime_format`: An aware datetime in the current zone: `Oct 19, 2026, 3:04 PM`.
- `get_formats`: The formats of `language` (default: the active language).
- `number_format`: `value` with the language's digits and separators (`1,234.5` in English).
- `register_formats`: Write numbers and dates of `language` with `formats` from now on.
- `time_format`: A time, or the local time of an aware datetime: `3:04 PM`.

## `domainkit.i18n.lazy`

Texts translated later: marks, and strings translated when they are shown.

- `LazyString`: A translation made each time the string is used, in the language active then.
- `gettext_lazy`: `gettext` when the string is used.
- `gettext_noop`: Mark `message` for translators without translating it now.
- `ngettext_lazy`: `ngettext` when the string is used.
- `pgettext_lazy`: `pgettext` when the string is used.

## `domainkit.i18n.timezone`

Local time for display (Django's `django.utils.timezone`).

- `localdate`: The date `value` (default: now) falls on in `timezone`.
- `localtime`: `value` (default: now) in `timezone` (default: the current zone).
- `now`: The current time, aware, in UTC: what to store and compare.
- `override`: Show times in `timezone` (a name or a `tzinfo`) inside the block.

## `domainkit.keys`

Keys for envelope encryption: data keys wrapped by a key-encryption key.

- `DATA_KEY_BYTES`: The size of a data key: AES-256.
- `DataKey`: A new data key: its 32 bytes, to use now, and its wrapped form, to store.
- `KeyProvider`: Makes, unwraps, and rewraps data keys under a key-encryption key.
- `KeyProviderError`: The key service failed, or refused: it said so, or could not be reached.
- `LocalKeyProvider`: A KEK held in this process: for development and tests only.
- `UnknownKey`: A wrapped key this provider cannot unwrap: another's, damaged, or retired.

## `domainkit.keys.aws`

AWS KMS as a `KeyProvider`: data keys under a KMS key, signed with SigV4.

- `AwsCredentials`: An access key, its secret, and for temporary ones a session token.
- `AwsKmsKeyProvider`: Data keys under one AWS KMS key (see the module).

## `domainkit.keys.ring`

The data keys a process encrypts values with, and the envelope they make.

- `Keyring`: Data keys by id, the current one, and the subjects' keys (see the module).
- `KeysNotLoaded`: The ring's keys are not unwrapped, and cannot be here: `await ring.load()`.
- `StoredSubjectKey`: A subject's key as stored: wrapped under the data key `wrapping_key`.
- `SubjectErased`: A value was to be sealed for a subject whose keys an erasure destroyed.
- `SubjectKeyStore`: Where subjects' keys are kept, read on the transaction's own connection.
- `digest_matches`: Whether `digest` is `keyed_digest(value, purpose)` under one of the keys.
- `keyed_digest`: A keyed digest of `value` for `purpose`, for an event to carry (since 2.11).
- `keyring`: The process's ring.
- `use_keyring`: Seal and open with `ring` from now on; None forgets the ring.

## `domainkit.keys.vault`

HashiCorp Vault's transit engine as a `KeyProvider`.

- `VaultTransitKeyProvider`: Data keys under one key of Vault's transit engine (see the module).

## `domainkit.lifecycle`

Shutting a process down, in phases, within one budget (`SHUTDOWN_TIMEOUT`).

- `PHASE_ENDS`: The share of the budget, from the start of the shutdown, each phase ends at.
- `Budget`: A shutdown's time: when it began, on the loop's clock, and for how long.
- `Closer`: Closes one kind of thing for the running loop (`caches.close_all`).
- `Phase`: The steps of a shutdown, in order.
- `close_resources`: Finish the running loop's work and close what it opened, in budget.
- `closers`: The closers `phase` runs, as steps: each at once, the steps in turn.
- `register`: Call `close` for the running loop when it shuts down, in `phase`.
- `serving`: Start the installed domains; at the end, shut everything down in budget.
- `unregister`: Stop closing `name` at shutdown; an unknown name is ignored.

## `domainkit.log`

Structured logging: JSON for log pipelines, escaped text for terminals.

- `SECURITY_LOGGER`: The logger of rejected requests and other security events (`domainkit.security`).
- `WARNING_RESERVE`: Part of a logging queue only records at `WARNING` and above may fill.
- `BackgroundHandler`: Put records on a bounded queue for `BackgroundListener` to write.
- `BackgroundListener`: The logging thread: takes records off the queue and writes them.
- `ContextFilter`: Attach request and trace correlation fields to every record.
- `JsonFormatter`: Render one JSON object per line; control characters are always escaped.
- `TextFormatter`: Human-readable lines; CR/LF in messages are escaped to stop log forging.
- `ThrottledLog`: Warnings written once per event and key each `interval`, with a count.
- `aflush_logs`: `flush_logs` on a worker thread, for the lifespan's shutdown.
- `aflush_throttled`: `flush_throttled`, for the shutdown's last phase, before the logs'.
- `build_logging_config`: Return a `LOGGING` mapping for `text` or `json` output on stdout.
- `configure_logging`: Apply a `LOGGING` mapping with `logging.config.dictConfig`.
- `flush_logs`: Wait until every background handler has written what it queued.
- `flush_throttled`: Write the counts every live `ThrottledLog` still holds back.
- `log_enabled`: `logger.log(level, msg, *args, extra=extra)`, once `isEnabledFor` said yes.
- `reset_throttled`: Forget what every live `ThrottledLog` holds back, writing nothing.

## `domainkit.management`

Run management commands: `python manage.py <command>`.

- `ActionCommand`: A command whose first argument picks one of its `@action` methods.
- `BaseCommand`: One `manage.py` command, in `<package>.management.commands.<name>`.
- `CommandError`: Stop the command and print the message; the process exits with `returncode`.
- `Option`: One option of an action: `ArgumentParser.add_argument`'s arguments.
- `action`: Declare a method of an `ActionCommand` as one of its actions.
- `call_command`: Run command `name` from code; `options` override parsed defaults.
- `execute_from_command_line`: Dispatch `argv` (default `sys.argv`) to a command and exit on errors.
- `get_commands`: Map each command name to the package that provides it.
- `option`: An option of an action, as `parser.add_argument(*names, **settings)` takes it.

## `domainkit.management.actions`

Commands of several actions: `manage.py <command> <action> [options]`.

- `ActionCommand`: A command whose first argument picks one of its `@action` methods.
- `Option`: One option of an action: `ArgumentParser.add_argument`'s arguments.
- `action`: Declare a method of an `ActionCommand` as one of its actions.
- `option`: An option of an action, as `parser.add_argument(*names, **settings)` takes it.

## `domainkit.management.base`

Base class for management commands (`django.core.management.base`).

- `BaseCommand`: One `manage.py` command, in `<package>.management.commands.<name>`.
- `CommandError`: Stop the command and print the message; the process exits with `returncode`.
- `run_async`: Run `awaitable` in a new event loop, then close what it connected.

## `domainkit.management.generators`

What the code generators share: names, field types, and careful edits.

- `AggregateGenerator`: A generator that adds to an aggregate of a domain `startdomain` made.
- `FieldType`: How the generators write fields of one kind (`--field name:kind:options`).
- `Generator`: A scaffolding command: plan every change, then write them all.
- `register_field_type`: Let `--field x:<name>` generate fields of `kind`.

## `domainkit.reporting`

Send unexpected errors to error trackers (Sentry, Rollbar, ...).

- `Reporter`: An error reporter: `(exc, context) -> None` (`ERROR_REPORTERS`).
- `aflush_reports`: `flush_reports` on a worker thread, for the lifespan's shutdown.
- `flush_reports`: Wait until the reports made so far were sent; False after `timeout`.
- `report_error`: Hand `exc` to every reporter on the reporting thread; never waits.
- `reporters`: Return the configured reporters, failing fast on bad paths.

## `domainkit.signing`

Signed values: proof that this service made a value, and when (Django's `signing`).

- `BadSignature`: The value was not signed with this key and salt, or it was changed.
- `Key`: A secret key: text (as settings hold it) or bytes.
- `SignatureExpired`: The signature holds, but it is older than `max_age`.
- `Signer`: Signs text, and checks the signature: `value:signature`.
- `TimestampSigner`: Signs text with the time it was signed: `value:timestamp:signature`.
- `constant_time_compare`: Whether two values are equal, in a time that does not tell how close.
- `derive_key`: A key for `purpose` alone, derived from `key` (default: `SECRET_KEY`).
- `derive_keys`: `derive_key` for `SECRET_KEY` and each fallback, in that order.
- `dumps`: `obj` as signed, timestamped, URL-safe JSON (`loads` reads it).
- `loads`: The object `dumps` signed, if signed at most `max_age` ago.

## `domainkit.tasks`

Background tasks the framework starts: clean, kept, owned, and stopped.

- `Factory`: Makes one run of a supervised task (an `async def` called with no arguments).
- `adopt`: Own `task`, started some other way, so shutdown waits for it too.
- `clean_context`: Return a new, empty context, holding only the frozen clock if one is in use.
- `owned`: The running loop's `spawn`-ed tasks that have not finished.
- `spawn`: Run `coro` as a task of the running loop, in a clean context, owned.
- `supervise`: Keep `factory`'s work running: restart a run that crashes, until cancelled.

## `domainkit.testing`

pytest plugin for domainkit projects: test settings, databases, clients.

- `IN_MEMORY`: The URL of an in-memory SQLite database, for `migrated_database`.
- `AsyncClientFor`: The `async_client_for` fixture's type: awaited, it gives a client for a new user.
- `AsyncTestClient`: An `httpx2.AsyncClient` that serves an ASGI application in this task.
- `Authenticator`: One person's authenticator app: codes of its secret, never one step twice.
- `CapturedQueries`: The SQL statements run while it is entered; checked against a count.
- `ClientFor`: The `client_for` fixture's type: a client for a new user with permissions.
- `DatabaseBlocker`: Refuse the test databases, or allow them for a block.
- `Factory`: Make `T` objects for tests: `build` keeps them in memory, `create` stores.
- `FreezeTime`: The `freeze_time` fixture's type: freezes the clock, returning it.
- `FrozenClock`: A clock that stands at a moment, or ticks on from it, until moved.
- `LazyAttribute`: `LazyAttribute(lambda o: o.name.lower())`: computed from other fields.
- `LazyFunction`: `LazyFunction(uuid4)`: the function's result, called for each object.
- `LiveServer`: An ASGI application served by uvicorn in a thread, on a free port.
- `Maybe`: `Maybe("paid", yes, no)`: `yes` when the field `paid` is true, else `no`.
- `MoneyFactory`: Amounts of money: 1 USD, 2 USD, ..., in the currency each test gives.
- `RelatedFactory`: `RelatedFactory(LineFactory, "invoice")`: an object that points at this one.
- `SelfAttribute`: `SelfAttribute("customer.id")`: another field's value, or its attribute's.
- `Sequence`: `Sequence(lambda n: f"user-{n}")`: the object's number, from 0.
- `SettingsOverrides`: The `settings` fixture: settings changed until the test ends.
- `SubFactory`: `SubFactory(MoneyFactory, currency="EUR")`: another factory's object.
- `TestClient`: Starlette's `TestClient`; the application sees the caller's context.
- `Trait`: `shipped = Trait(status="shipped")` in `class Params`: defaults to turn on.
- `UnexpectedResponse`: A step of a flow was answered with another status than it expects.
- `approve_request`: Approve the approval request at `url` as `client`'s user; return it.
- `assert_max_queries`: Check that the `with` block runs at most `limit` SQL statements.
- `assert_num_queries`: Check that the `with` block runs exactly `expected` SQL statements.
- `authorize_act`: Ask for an authorization of the act at `url`, and confirm it; return it.
- `browser_session_for`: Return the headers of a browser signed in as `user`, a user stored already.
- `confirm_authorization`: Confirm the action authorization `authorization_id`; return `<id>.<code>`.
- `enrol_totp`: Turn on an authenticator app for `client`'s user; return the app.
- `freeze_time`: Return a clock frozen at `when` (default: now), for a `with` block.
- `migrated_database`: Make, migrate, and later drop the test databases; yield the default's URL.
- `post_generation`: Run the decorated method on each object made: `(made, create, extracted)`.
- `step_up`: Step `client`'s user up with a code of `app`.
- `token_for`: Return an access token for `user`, a user stored already.
- `totp_code`: The authenticator app's code for `secret` at `at` (default: the clock's now).
- `user_token`: Store a new user granted `permissions`; return an access token for them.

## `domainkit.testing.kms`

Key services in memory that speak their wire protocols: AWS KMS and Vault transit.

- `SECRETS`: Access keys `FakeKms` knows by default, and their secrets: AWS's example.
- `FakeKms`: KMS keys in memory, by id and alias; see the module.
- `FakeVault`: One Vault transit engine in memory; see the module.

## `domainkit.tracing`

OpenTelemetry spans and log correlation (`domainkit[tracing]`).

- `remote_parent`: Make the trace context in `headers` the parent of spans in the block.
- `span`: Run the block inside a span named `name` (a no-op without OpenTelemetry).
- `trace_headers`: The active span's W3C trace context, as headers; empty without one.

## `domainkit.utils.canonical`

One text per JSON value, for digests and signatures: RFC 8785's (JCS).

- `canonical_json`: `value` as RFC 8785 canonical JSON, in UTF-8.

## `domainkit.utils.decimals`

One text form for a `Decimal`: fixed point, never an exponent.

- `decimal_text`: `value` in fixed point (`"1000"` for `Decimal("1E+3")`), at its places.
- `jsonable`: `value` as JSON-ready data, each `Decimal` in it as `decimal_text`.

## `domainkit.utils.loops`

Event loops for the framework's own entry points: uvloop when it is there.

- `PerLoop`: One value per event loop, made on the loop's first use.
- `loop_factory`: The factory of `kind`'s loops; None stands for asyncio's own.

## `domainkit.utils.module_loading`

Import objects by dotted path (`django.utils.module_loading`).

- `backend_class`: The class `path` names, by dotted path or by name, checked to be a `base` (New in 2.9).
- `import_string`: Return the attribute named by `package.module.attr` or `package.module:attr`.
- `lazy_names`: A module `__getattr__` that imports `names` on first use: name to module.

## `domainkit.utils.rates`

Parse rates such as `"100/minute"`.

- `PERIODS`: The periods a rate may name, in seconds.
- `parse_rate`: Return `(count, period in seconds)`; raise ValueError when malformed.

## `domainkit.cloud.aws`

Calls to AWS's APIs: Signature Version 4, and the credential chain.

- `ALGORITHM`: SigV4's algorithm, as `Authorization` and presigned URLs name it.
- `AwsCredentials`: An access key, its secret, and for temporary ones a session token.
- `CredentialSource`: An async callable that gives the credentials to sign with, fresh ones when due.
- `container_credentials`: Credentials from the container's endpoint (ECS, EKS Pod Identity).
- `credential_source`: The key pair given, or the environment's credentials.
- `default_credentials`: The first source the environment sets up (see the module).
- `environment_credentials`: Credentials from the `AWS_*` variables (access key, secret, token).
- `sign`: `headers` with SigV4's: `X-Amz-Date`, the token, `Authorization`.
- `signed_request`: Send `body` to `url`, signed for `service` in `region`.
- `signing_key`: SigV4's key for one day, region, and service.
- `web_identity_credentials`: Credentials for `role_arn`, assumed with the token in `token_file`.

## `domainkit.keys.gcp`

Google Cloud KMS as a `KeyProvider`.

- `GcpKmsKeyProvider`: Data keys under one Cloud KMS key (see the module).

## `domainkit.keys.azure`

Azure Key Vault (or Managed HSM) as a `KeyProvider`.

- `AzureKeyVaultKeyProvider`: Data keys under one Key Vault key (see the module).

## `domainkit.keys.huawei`

Huawei Cloud KMS (Data Encryption Workshop) as a `KeyProvider`.

- `HuaweiKmsKeyProvider`: Data keys under one Huawei KMS master key (see the module).
- `sign`: `headers` with `X-Sdk-Date` and an `SDK-HMAC-SHA256` signature.

## `domainkit.keys.pkcs11`

A hardware security module, through PKCS#11, as a `KeyProvider`.

- `Pkcs11KeyProvider`: Data keys under an AES key inside an HSM (see the module).

## `domainkit.tenancy`

Multi-tenancy: a tenant per request; its rows, caches, limits, and database.

- `HasMemberPermissions`: Members holding every permission named, in the tenant being served.
- `InTenant`: Requests served as a tenant: `TenantMiddleware`'s, or a `PathTenant`'s.
- `PathTenant`: A FastAPI dependency: serve the route as the tenant its path names.
- `TenantMiddleware`: Serve each request as its tenant (see the module).
- `TenantMismatch`: An aggregate of another tenant was handed to this tenant's repository (403).
- `TenantOwned`: Mixin for aggregates each of which belongs to one tenant.
- `TenantRequired`: Tenant data was asked for with no tenant current (403).
- `all_tenants`: Read and change every tenant's rows inside the block, on purpose.
- `current_tenant`: The tenant being served, if any.
- `member_permissions`: The permission keys `user` holds as a member of the current tenant.
- `path_tenant`: The tenant a route's path named (`PathTenant`), if it is the one served.
- `row_tenant`: The tenant `TenantOwned` rows are scoped to; None inside `all_tenants`.
- `scoped_key`: `key`, the current tenant's own: caches and rate limits use it.
- `serve_no_tenant`: A FastAPI dependency: serve the route as no tenant, whatever was chosen.
- `tenant`: Serve `tenant_id` inside the block (work outside a request, tests).
- `tenant_schema`: The PostgreSQL schema of `tenant_id` (`TENANCY.SCHEMA`).
- `tenants_beyond`: The tenants where `user` holds what `actor` does not; None if unknown.
