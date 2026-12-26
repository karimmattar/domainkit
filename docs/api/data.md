# Public API: domains, data, and resources

The domain building blocks (`domainkit.ddd`), money (`domainkit.money`),
the database layer (`domainkit.db`), resources, ledgers, caches,
storages, and brokers. Part
of the [public API](../api.md), under its compatibility policy.

## `domainkit.broker`

Message brokers: durable work queues for the worker (RabbitMQ, or in memory).

- `Broker`: Durable work queues.
- `BrokerError`: Base class of broker errors.
- `BrokerHandler`: Create each configured broker on first use, per event loop.
- `BrokerRefused`: The broker refused a message (no queue took it, or it said no).
- `BrokerUnavailable`: The broker could not be reached, or did not confirm in time.
- `Delivery`: One message handed to a consumer; `ack` or `requeue` it exactly once.
- `Handler`: A consumer of deliveries: `async def handle(delivery) -> None`.
- `MemoryBroker`: Queues of this process: one consumer gets each message, as in RabbitMQ.
- `Subscription`: Deliveries flowing from queues to a handler.
- `brokers`: The process-wide brokers: `brokers["default"]`.

## `domainkit.cache`

Caches: in process memory, or in Redis or Valkey shared by every replica.

- `DEFAULT_TTL`: Use the cache's `TTL` setting.
- `TTL`: How long an entry lives: seconds or a `timedelta`; None keeps it.
- `Cache`: One configured cache; get it from `domainkit.cache.caches`.
- `CacheError`: Base class of cache errors.
- `CacheHandler`: Create each configured cache on first use, per event loop.
- `CacheUnavailable`: The cache could not be reached in time, or is skipped after a failure.
- `CachedFunction`: An async function whose results are cached by its arguments.
- `DummyStore`: Keep nothing: every read misses.
- `MemoryStore`: Entries in this process, evicted least recently used first.
- `Store`: Bytes under full keys; `ttl` is in milliseconds, None keeps the entry.
- `cache_page`: Cache what an async GET endpoint returns, for `ttl`, in `cache`.
- `cached`: Cache an async function's results, keyed by its arguments.
- `caches`: The process-wide caches: `caches["default"]`.
- `invalidate_on`: Delete the entries `keys(event)` names after each `event_type` event.

## `domainkit.db`

SQLAlchemy integration: connections, ORM metadata, repositories, migrations.

- `ConnectionHandler`: Lazily created engines and session factories per alias and event loop.
- `CurrencyCode`: A currency, stored as its code (`"USD"`) and read back as the `Currency`.
- `DatabaseAccessRefused`: The databases were reached while `ConnectionHandler.refuse` refuses them.
- `EncryptedColumns`: The column of an encrypted field, and its blind index if it has one.
- `EncryptedType`: Text holding a value sealed under the key ring (see the module).
- `EnumValue`: An `Enum` stored by its members' values, so order follows them.
- `ExactDecimal`: Fixed-point amounts that come back exactly as stored, also on SQLite.
- `Isolation`: The isolation level of a unit of work's transaction (`isolation=`).
- `JSONTuple`: A tuple of text, integers, floats, or booleans, stored as a JSON array.
- `MoneyColumns`: The two columns of a money field: `<name>` and `<name>_currency`.
- `Reads`: How a read-only session reads (`SqlAlchemyUnitOfWork(reads=...)`).
- `SqlAlchemyRepository`: Store one imperatively mapped aggregate type; set `model` in subclasses.
- `SqlAlchemyUnitOfWork`: Open a session on enter, commit on `commit()`, close on exit.
- `UTCDateTime`: Timezone-aware UTC timestamps, also on SQLite (which has no time zones).
- `ValueObjectType`: A single-field value object, stored as its field (`ProductName.value`).
- `affected_rows`: How many rows the `UPDATE` or `DELETE` that gave `result` changed.
- `child`: A relationship to the one child entity an aggregate owns, or None.
- `children`: A relationship to the child entities an aggregate owns (`list[Line]`).
- `connections`: Process-wide connection handler.
- `lock_key`: The 64-bit key `lock(name)` takes on PostgreSQL, signed, as `bigint`.
- `map_imperatively`: Map `class_` to `table` once; later calls are ignored.
- `metadata`: Every table of every domain; the target of `makemigrations`.
- `refused_commit`: Whether `exc`, raised as a transaction committed, says it stored nothing.
- `register_column_type`: Store fields of `cls` (and its subclasses) in `column_type`.
- `table_for`: The table that stores `cls`: one column per field (see the module).

## `domainkit.db.dbclock`

The database's clock, which decides when shared leases and keys expire: the outbox's work, idempotency keys, limits' windows.

- `Moment`: A time to compare or store: a value, or the database's clock in SQL.
- `at`: `seconds` from now (earlier when negative), on the database's clock.
- `now`: The current time as a database of `dialect` should see it.
- `uses_database`: Report whether the database's clock decides on `dialect` right now.

## `domainkit.db.encrypted`

Columns encrypted at rest: sealed by the ORM, bound to their row.

- `Ciphertext`: A sealed value, as an `EncryptedType` column holds it.
- `EncryptedColumns`: The column of an encrypted field, and its blind index if it has one.
- `EncryptedType`: Text holding a value sealed under the key ring (see the module).
- `Plaintext`: A value a fixture gives in clear (`{"plaintext": ...}`), sealed as it loads.
- `lookup`: The rows whose `column` equals one of `values`, through its blind index.

## `domainkit.db.hooks`

The SQL commit and migration hooks a domain registers (`domainkit.apps.hooks`).

- `on_committed`: Follow up after a SQL unit of work committed: `(uow)`.
- `on_migrated`: Fill a database `migrate` upgraded: `(owner_connection, alias)`.
- `on_migrated_committed`: Follow up once the `on_migrated` hooks committed: `(owner_connection, alias)`.
- `on_stage`: Add rows to a committing SQL unit of work: `(uow, events, tasks)`.
- `on_stage_transaction`: Join a transaction committed outside a unit of work: `(connection, alias)`.
- `on_transaction_committed`: Follow up after such a transaction committed: `(alias)`.

## `domainkit.db.models`

Installed models: the mapped classes of installed domains, and their `Meta`.

- `DEFAULT_PERMISSIONS`: Actions that get a permission for every model, unless `Meta` says.
- `InstalledModel`: A mapped class of an installed domain, and what it declares.
- `ModelOptions`: What a mapped class declares about itself (Django's `Meta`).
- `installed_models`: Every class mapped onto a table that an installed domain holds now.
- `model_key`: The `(domain, model)` of a mapped class.
- `model_options`: Read `cls.Meta`: `verbose_name`, `default_permissions`, `permissions`.

## `domainkit.db.money`

Money in tables: an amount column and a currency column, one attribute.

- `IncompleteMoney`: A row holds an amount without its currency, or a currency without its amount.
- `MoneyColumns`: The two columns of a money field: `<name>` and `<name>_currency`.
- `money_check`: The check that the money field `name`'s two columns are both set or neither.

## `domainkit.db.partitioning`

Range partitioning of large PostgreSQL tables, managed by the framework.

- `Interval`: The length of one partition.
- `partition_by_range`: Declare `table` range-partitioned by the timestamp `column`.

## `domainkit.db.protection`

Keep tables append-only in the database itself (PostgreSQL).

- `MAX_TABLE_NAME`: The longest table name whose triggers' names PostgreSQL keeps whole (63 bytes).
- `ROW_TRIGGER`: `pg_trigger.tgtype` of `BEFORE UPDATE OR DELETE ... FOR EACH ROW`.
- `TRUNCATE_TRIGGER`: `pg_trigger.tgtype` of `BEFORE TRUNCATE ... FOR EACH STATEMENT`.
- `append_only_body`: The body of the triggers' function for `table`: refuse, whatever the change.
- `append_only_problems`: What `unprotected` finds, as checks: `<label>.E001`, `E002` (since 2.11).
- `append_only_statements`: The statements that protect `table`, and those that undo them.
- `keep_append_only`: Keep `tables` append-only: made after `migrate`, checked at startup.
- `migrate_command`: The command that makes the triggers of a place `unprotected` names.
- `missing_append_only`: The triggers of `tables` the connection's schema lacks, disabled, or changed.
- `protect_append_only`: Make the triggers of each of `tables` there is, afresh; the tables protected.
- `trigger_names`: The triggers that protect `table`: of rows, and of truncation.
- `unprotected`: The triggers of `tables` that `database` lacks, by where it lacks them.

## `domainkit.db.query`

Compile domain queries (`domainkit.ddd.query`) to SQLAlchemy expressions.

- `register_compiler`: Compile criteria of `kind` (a `Criteria` of your own) with `compiler`.

## `domainkit.db.routing`

Where each domain's data lives: routing targets, aliases, and shards.

- `DatabaseRouter`: Answer where data lives, from `DATABASES`, `SHARDS`, and routing.
- `bucket_for`: The bucket of `key` among `buckets`; stable across processes and hosts.
- `for_each_shard`: Run `function(alias)` on every database of `group` at once.
- `router`: The process-wide router; it reads settings on every call.

## `domainkit.ddd`

Domain-driven design building blocks ("seedwork").

- `UNSET`: A field left out of a partial change (`PatchModel`, `UpdateX` commands).
- `URL`: An `http` or `https` address (Django's `URLField`): at most 2,048 characters.
- `Actor`: Who caused an event: a user, staff acting as one, an operator, or the system.
- `Age`: `Annotated` metadata: a date from `min` to `max` whole years ago, read as the field is set (*new in 2.16*).
- `AggregateRoot`: Entry point to a consistency boundary; records events as it changes.
- `Avg`: The mean of a number field: exact for a `Decimal` field.
- `BusinessRuleViolation`: The request is well-formed but breaks an invariant of the model.
- `CheckFailed`: An aggregate breaks one of its `Meta.checks` at commit.
- `Command`: Request to change state, named in the imperative.
- `ConcurrentUpdate`: Someone else changed the aggregate first; reload it and try again.
- `Conflict`: The operation clashes with the current state, such as a duplicate.
- `Count`: How many aggregates there are, or how many have the field set.
- `Counted`: `Annotated` metadata: the audit trail keeps how many items, not which.
- `Criteria`: A condition on aggregates; combine them with `&`, `|`, and `~`.
- `DatabaseDefault`: `Annotated` metadata: the database's default for the column (`db_default`).
- `DeferredTask`: Background work queued by `UnitOfWork.defer`.
- `Digits`: `Annotated` metadata: `precision` digits, `scale` of them decimal.
- `DomainError`: A business rule refused the operation; the message is safe to show.
- `DomainEvent`: Something that happened in the domain, named in the past tense.
- `DuplicateValue`: A value that must be unique is taken (a unique constraint refused it).
- `Email`: An email address (Django's `EmailField`): at most 254 characters.
- `Encrypted`: `Annotated` metadata: the field is stored encrypted, never in clear.
- `Entity`: Object with a lifecycle, equal to another only when the ids match.
- `EventBus`: Deliver events to handlers subscribed to their class or a base class.
- `EventHandler`: An event handler: `async def handle(event) -> None`.
- `F`: A field of an aggregate, by name, to build conditions and orderings.
- `Generated`: `Annotated` metadata: the database computes the column (`GeneratedField`).
- `HandlerCancelled`: In-process handlers did not finish: the work they ran in was cancelled.
- `HandlerKey`: A key a worker runs messages of: the handler, and the event type it takes.
- `HandlerTimedOut`: An in-process handler ran past its timeout and was cut off.
- `IPAddress`: An IPv4 or IPv6 address (Django's `GenericIPAddressField`).
- `IPAddressFormat`: `Annotated` metadata: an IPv4 or IPv6 address, as `ipaddress` reads it.
- `InMemoryRepository`: Dictionary-backed repository for unit tests and prototypes.
- `Indexed`: `Annotated` metadata: queries look the field up; give it an index.
- `IntegerChoices`: Whole-number values, each with a label: `HIGH = 3, "High"`.
- `InvalidField`: A field was given a value its markers rule out (`MaxLength`, `Range`, ...).
- `InvalidQuery`: A query names a field, lookup, or value its aggregate cannot take.
- `LockNotAvailable`: Another transaction holds the row's lock, and the caller would not wait.
- `Marker`: What makes `Annotated` metadata a marker: a `problem` method; a project's own is checked too (*new in 2.16*).
- `Max`: The largest value of a field whose values sort.
- `MaxLength`: `Annotated` metadata: text of at most `length` characters.
- `Measure`: What `repository.aggregate` works out over the aggregates selected.
- `Min`: The smallest value of a field whose values sort.
- `MinLength`: `Annotated` metadata: text of at least `length` characters.
- `MultipleFound`: A lookup that expects one aggregate met several (`get_or_create`).
- `NotFound`: The requested aggregate does not exist.
- `OneOf`: `Annotated` metadata: one of `choices`, or of what `choices()` gives when judged (*new in 2.16*).
- `Ordering`: Sort by one field of the aggregate itself.
- `Page`: Up to `limit` items and whether more follow the last one.
- `Pattern`: `Annotated` metadata: text that matches `regex` from end to end.
- `PermissionDenied`: The actor may not perform the operation.
- `Personal`: `Annotated` metadata: the field holds personal data about someone.
- `PreconditionFailed`: The caller expected another version of the aggregate than the stored one.
- `Query`: Request for data that changes nothing.
- `Range`: `Annotated` metadata: a number from `min` to `max`, both included.
- `ReadOnlyError`: A read-only unit of work was asked to commit.
- `Reference`: The id of another aggregate, which is referenced by id only (`Reference[XId]`).
- `Referenced`: The aggregate a `Reference` field names meets `criteria`.
- `Refusal`: A built-in marker's problem: English text that can be said in another language (*new in 3.1*).
- `Repository`: Load and store aggregates of one type; subclasses implement `_` methods.
- `Retry`: How `UnitOfWork.run` runs its work again when the transaction lost a race.
- `RowLock`: Lock the rows a query returns until the transaction ends (`FOR UPDATE`).
- `RowLocks`: Row locks for in-memory repositories, held until the unit of work ends.
- `Selection`: Which aggregates to load, in which order, and how many.
- `Sensitive`: A type whose values no schema shows or takes, such as a password hash.
- `Slug`: A slug (Django's `SlugField`): at most 50 characters.
- `SoftDeletable`: Mixin for aggregates that are marked deleted rather than removed.
- `Specification`: A named business rule about aggregates, for Python and for queries.
- `Sum`: The total of a number field.
- `TextChoices`: Text values, each with a label: `PAID = "paid", "Paid in full"`.
- `Unique`: `Annotated` metadata: no two aggregates hold the same value.
- `UnitOfWork`: Transaction boundary; subclasses expose repositories as attributes.
- `UnknownField`: A query names a field the class does not have.
- `Unset`: The type of `UNSET`: a field the request left out, as opposed to None.
- `Unversioned`: `Annotated` metadata: a change of the field alone leaves the version.
- `UseCase`: A use case: its command, and how to run it in a unit of work.
- `ValueObject`: Immutable value defined only by its attributes; equal values are equal.
- `event_bus`: Process-wide bus used by units of work unless they are given another.
- `failed_in_doubt`: Whether `exc` comes from a commit that may have been applied.
- `fields_about`: What `values` hold about `subject`, and about nobody else.
- `fingerprint`: SHA-256 of the action and the arguments, as canonical JSON (64 hex digits).
- `handles`: Mark a handler for `event_type` events (Django's `@receiver`).
- `in_memory`: A unit of work whose repositories, made from its annotations, keep everything in memory.
- `mark_in_doubt`: Mark `exc` as the error of a commit that may have been applied.
- `use_case`: Make an async function a use case: its command is made from its parameters.

## `domainkit.ddd.choices`

Enums whose members carry a label to show: Django's `TextChoices`.

- `IntegerChoices`: Whole-number values, each with a label: `HIGH = 3, "High"`.
- `TextChoices`: Text values, each with a label: `PAID = "paid", "Paid in full"`.

## `domainkit.ddd.preconditions`

Expected versions: change an aggregate only if it is still as the caller saw it.

- `Expectation`: The version an aggregate must have when a use case loads it.

## `domainkit.ddd.query`

Queries over aggregates: criteria, ordering, and specifications.

- `Arithmetic`: A field's value changed by a number, computed by the database.
- `Avg`: The mean of a number field: exact for a `Decimal` field.
- `Count`: How many aggregates there are, or how many have the field set.
- `Criteria`: A condition on aggregates; combine them with `&`, `|`, and `~`.
- `F`: A field of an aggregate, by name, to build conditions and orderings.
- `Max`: The largest value of a field whose values sort.
- `Measure`: What `repository.aggregate` works out over the aggregates selected.
- `Min`: The smallest value of a field whose values sort.
- `Ordering`: Sort by one field of the aggregate itself.
- `Referenced`: The aggregate a `Reference` field names meets `criteria`.
- `RowLock`: Lock the rows a query returns until the transaction ends (`FOR UPDATE`).
- `Selection`: Which aggregates to load, in which order, and how many.
- `Specification`: A named business rule about aggregates, for Python and for queries.
- `Sum`: The total of a number field.

## `domainkit.ledger`

Ledgers: write-once, read-many stores whose reads and writes are verified.

- `Ledger`: An append-only key-value store with verified reads and writes.
- `LedgerChanged`: `append(..., unchanged_since=...)` found a later revision of the key.
- `LedgerEntry`: One verified revision of a key.
- `LedgerError`: Base class of ledger errors.
- `LedgerHandler`: Create each configured ledger on first use and keep it for the process.
- `LedgerKeyExists`: `create` found the key already written.
- `LedgerKeyNotFound`: The key, or the requested revision of it, does not exist.
- `LedgerRolledBack`: The ledger shows an older state than one a client verified: refused.
- `LedgerTampered`: A proof or a server signature did not verify: do not trust the ledger.
- `LedgerUnavailable`: The ledger could not be reached in time.
- `LedgerWrite`: Where a verified write landed.
- `MemoryLedger`: Revisions in a dictionary, numbered by a transaction counter.
- `ledgers`: The process-wide ledgers: `ledgers["evidence"]`.

## `domainkit.ledger.trust`

The ledger state a client trusts, kept where a restart does not lose it.

- `LedgerRolledBack`: The ledger shows an older state than one a client verified: refused.
- `MemoryStateStore`: States in a dictionary: this process only (tests, and the default).
- `StateStore`: Where ledgers keep the newest state they verified, by ledger.
- `TrustedState`: A ledger state a client verified: where the ledger was, and its digest.
- `registered_states`: The store an installed app registered (`use_states`); None if none.
- `use_states`: Keep ledgers' trusted states in `store`, while these domains are installed.

## `domainkit.money`

Money: an amount in a currency, exact, with named rounding and allocation.

- `ISO_4217_PUBLISHED`: The date of the ISO 4217 list the known currencies come from (`iso4217.csv`).
- `MAX_DIGITS`: The most digits an amount has before its point, in memory and in JSON.
- `AmountOutOfRange`: An amount where it is kept cannot hold it: too many digits, or places.
- `Currency`: A currency: its code, its ISO 4217 numeric code, and its minor units.
- `CurrencyMismatch`: Amounts of two currencies were added, subtracted, or compared.
- `InexactAmount`: An amount with more places than its currency has; nothing is rounded.
- `Money`: An amount of money in one currency; immutable, and exact.
- `MoneyError`: An amount or a currency that money cannot hold; the HTTP layer answers 422.
- `Rounding`: How an amount that does not fit its currency's places is rounded.
- `UnknownCurrency`: A code that is neither an ISO 4217 currency nor a registered one.
- `currencies`: Every known currency, ISO 4217's and the registered ones, by code.
- `currencies_kept`: Put the registered currencies back as they were when the block ends.
- `currency`: The currency of `code` (`"KWD"`): ISO 4217's, or a registered one.
- `register_currency`: Make `code` a currency, such as a token or a unit of the project's own.

## `domainkit.resources`

REST resources over aggregates: routes, schemas, conditional writes, policies.

- `ALL_FIELDS`: `ResourceRouter(writable=ALL_FIELDS)`: `crud=True` writes every plain field.
- `MERGE_PATCH`: RFC 7396's media type; `PATCH` routes take it as well as JSON.
- `UNSET`: A field left out of a partial change (`PatchModel`, `UpdateX` commands).
- `Actions`: Rules that depend on a route's action (`view`, `add`, ...).
- `BatchAnswer`: One result per item, in order, and how many failed.
- `BatchError`: Why one item failed: the code and detail a request of its own would get.
- `BatchResult`: What became of one item.
- `BeforeRules`: An upload route's body limit, decided from the request alone, before its rules.
- `DomainSchema`: A read schema `schema_for` made; `from_domain` fills it from an object.
- `ExportTooLarge`: `422`: an export would hold more rows than the resource allows.
- `FieldNotEditable`: A partial change sets a field the caller may not change.
- `FieldPolicy`: Who sees and who changes each field of a resource (see the module).
- `HasMemberModelPermission`: Members granted `<domain>.<action>_<model>` in the tenant being served.
- `HasModelPermission`: Users granted `<domain>.<action>_<model>`, the model resolved per request.
- `MemberActions`: Members' permissions by each route's action, after any `rules` given.
- `ModelActions`: Model permissions by each route's action, after any `rules` given.
- `NotAcceptable`: `406`: the request accepts none of the media types offered.
- `Operation`: One route of a resource, as its rules and a generic client see it.
- `PatchModel`: A partial change: each field defaults to `UNSET`; unknown ones are refused.
- `PreconditionRequired`: The resource changes only with `If-Match`, and the request sent none.
- `RecordChanged`: Fields of an aggregate were changed through a generic route.
- `RecordCreated`: An aggregate was created through a generic route.
- `RecordDeleted`: An aggregate was deleted through a generic route.
- `ResourceRouter`: The routes of one aggregate type (see the module).
- `Unset`: The type of `UNSET`: a field the request left out, as opposed to None.
- `asked_versions`: The version a twin's `If-Match` names: the one its page read (ADR 0178).
- `asking_authorization`: Whether the request is to a twin: it asks for an authorization of an act.
- `entity_tag`: The weak tag of one aggregate at `version`, sent as `representation`.
- `expected_versions`: The versions an `If-Match` value accepts; None for `*` (any).
- `schema_for`: A pydantic schema of `model`'s fields (see the module).
- `to_domain`: A request's `value` as `field` holds it: value objects built, enums found.

## `domainkit.storage`

Files: a storage port, on the file system or in memory.

- `FileMissing`: No file has the name (a malformed name names none): 404 over HTTP.
- `FileSystemStorage`: Files under `location`, an absolute directory created on first save.
- `FileTooLarge`: The content went over the size limit while it was saved; nothing was kept.
- `MemoryStorage`: Files in this process's memory; gone when it ends.
- `Storage`: Files under names the storage chooses: save, open, delete, check, size.
- `StorageError`: A storage refused an operation.
- `StorageHandler`: Make each configured storage on first use; one per alias and process.
- `StoredFile`: A file open for reading; close it, or use it in `async with`.
- `StoredUpload`: A file a client sent, stored: what a command keeps of it.
- `storages`: The process-wide storages: `storages["default"]`.

## `domainkit.storage.azure`

`AzureBlobStorage`: files in an Azure Blob Storage container.

- `AzureBlobStorage`: Files in one container of an Azure Storage account.

## `domainkit.storage.cleanup`

Removing the stored files a committed change dropped, once no row keeps them.

- `REMOVE_TASK`: The name `domainkit.contrib.messaging` registers `remove_unreferenced` under.
- `forget_files`: Forget the columns declared for `storage`, or for every storage (tests).
- `keeps_files`: Declare that `columns` hold names of `storage`'s files, one per row.
- `remove_unreferenced`: Delete each of `names` from `storage` that no row keeps.
- `remove_unreferenced_within`: Delete each of `names` that no row keeps, read in `uow`'s transaction.

## `domainkit.storage.gcs`

`GCSStorage`: files in a Google Cloud Storage bucket (`domainkit[cloud]`).

- `GCSStorage`: Files in one Google Cloud Storage bucket.

## `domainkit.storage.images`

Thumbnails of stored images (`domainkit[images]`, Pillow).

- `NotAnImage`: The file is not an image Pillow reads, or is larger than `MAX_PIXELS`.
- `thumbnail`: Store a thumbnail of the image `name` that fits `size`; its name.

## `domainkit.storage.remote`

What object stores share: ranged reads, parts, presigned URLs.

- `ObjectStorage`: A storage in an object store; subclasses speak its protocol.
- `PresignedUpload`: Where a client sends a new file itself, and what it must send with it.

## `domainkit.storage.s3`

`S3Storage`: files in an S3 bucket, or any store that speaks S3's API.

- `S3Storage`: Files in one bucket of S3, or of a store that speaks its API.
- `WriteOnceIgnored`: The S3 store ignores `If-None-Match: *`: presigned uploads are refused.

## `domainkit.storage.sealed`

A storage that seals what it keeps under a person's key (crypto-shredding).

- `SEGMENT`: Bytes of the file sealed in each segment; the last holds what is left.
- `FileShredded`: The file's subject was erased: its key is gone, and it never opens again.
- `SealedStorage`: `storage`'s files, sealed under `subject`'s key as they are saved.

## `domainkit.storage.scanning`

Virus scanning of uploads, as they are stored.

- `ClamAVScanner`: clamd's `INSTREAM`: each chunk sent as it is stored, the verdict at the end.
- `Infected`: The scanner found something in the upload; nothing was kept.
- `Scanner`: Checks content as it streams past, and refuses it at the end.
- `ScannerUnavailable`: The virus scanner could not scan the upload: 503, nothing kept.
- `configured_scanner`: The `UPLOAD_SCANNER`, made once per configuration; None if unset.

## `domainkit.broker.pull`

What the brokers that are asked for messages share: Redis, NATS, Kafka, SQS.

- `Fetched`: A message a puller took: its queue, body, id, and the broker's handle.
- `PullBroker`: A broker that is asked for messages (see the module).
- `Puller`: Asks one broker for the messages of a subscription's queues.

## `domainkit.broker.redis_streams`

Redis Streams (`redis://`, `rediss://`) as a work queue (the `redis` extra).

- `RedisStreamsBroker`: Work queues on Redis Streams (see the module).

## `domainkit.broker.nats_jetstream`

NATS JetStream (`nats://`, `nats+tls://`) as a work queue (the `nats` extra).

- `NatsBroker`: Work queues on NATS JetStream (see the module).

## `domainkit.broker.kafka`

Apache Kafka (`kafka://`, `kafka+ssl://`) as a work queue (the `kafka` extra).

- `KafkaBroker`: Work queues on Kafka topics (see the module).

## `domainkit.broker.sqs`

Amazon SQS (`sqs://<region>`) as a work queue, through its JSON API.

- `SqsBroker`: Work queues on Amazon SQS (see the module).

## `domainkit.ddd.tenancy`

The tenant being served, and the aggregates that belong to one.

- `TenantMismatch`: An aggregate of another tenant was handed to this tenant's repository (403).
- `TenantOwned`: Mixin for aggregates each of which belongs to one tenant.
- `TenantRequired`: Tenant data was asked for with no tenant current (403).
- `all_tenants`: Read and change every tenant's rows inside the block, on purpose.
- `check_tenant_id`: `value` as a tenant id.
- `current_tenant`: The tenant being served, if any.
- `no_tenant`: Serve no tenant inside the block, whatever one is served outside it.
- `row_tenant`: The tenant `TenantOwned` rows are scoped to; None inside `all_tenants`.
- `scoped_key`: `key`, the current tenant's own: caches and rate limits use it.
- `shared_keys`: Cache and rate-limit keys inside the block are every tenant's.
- `tenant`: Serve `tenant_id` inside the block (work outside a request, tests).

## `domainkit.ddd.places`

Places on the Earth: a point, and how far two are apart.

- `EARTH_RADIUS`: The Earth's mean radius, in meters (IUGG): what distances are worked out on.
- `Point`: A place: latitude and longitude in degrees (WGS 84, as GPS gives them).

## `domainkit.db.places`

`Point` columns: PostGIS's `geography` on PostgreSQL, JSON elsewhere.

- `Geography`: PostGIS's `geography(Point, 4326)`.
- `PointType`: A `Point`: geography on PostgreSQL, `[lon, lat]` JSON text elsewhere.
- `within`: Whether `column` is within `meters` of `point`, in `dialect`'s SQL.

## `domainkit.search`

Search engines: documents indexed beside the database, found by words.

- `MemorySearchBackend`: Indexes in this process, for tests: every word of the query in a document.
- `SearchBackend`: An index of documents per name, each with an `id`, found by words.
- `SearchError`: The search engine refused, or could not be reached; never names a document.
- `SearchResult`: The documents a search found: their ids, best first, and about how many match.
- `search_backend`: A new instance of `SEARCH.BACKEND`, with `SEARCH.OPTIONS`.

## `domainkit.search.meilisearch`

Meilisearch as a `SearchBackend`.

- `MeilisearchBackend`: Indexes in a Meilisearch server (see the module).

## `domainkit.search.opensearch`

OpenSearch (or Elasticsearch) as a `SearchBackend`.

- `OpenSearchBackend`: Indexes in an OpenSearch cluster (see the module).

## `domainkit.ddd.refs`

A reference to an aggregate of any kind (Django's `GenericForeignKey`).

- `ObjectRef`: An aggregate of any installed model: its key, and its id as text.

## `domainkit.db.refs`

`ObjectRef` columns, and references to the aggregates they name.

- `ObjectRefType`: An `ObjectRef`, as `domain.model:id` text.
- `load`: The aggregate `ref` names, read in `uow`'s transaction; None if gone.
- `model_of`: The class `ref` names.
- `ref_to`: A reference to `aggregate`, an instance of an installed model.
