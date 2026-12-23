# Threat model

This page is for the teams that build services on domainkit, and for
their security reviewers. It says what a domainkit service has to
protect, where its trust boundaries are, what can go wrong at each
boundary, what domainkit does about it, and what is left to the project.
It describes the framework as released. It does not replace a project's
own threat model, which knows the project's data, users, and deployment.

**As of 1.0.0.** The model was first written for 0.9.2. 1.0 added moving
money and the key service. Later releases add their controls to the
tables where they belong.

On this page you learn:

- which assets a service protects, and where domainkit holds each one;
- the ten trust boundaries of a service;
- what can go wrong at each boundary, by STRIDE, and what remains;
- how a transfer of money crosses every boundary;
- the residual risks, and what a project must do itself.

**STRIDE** names six kinds of threat: **S**poofing (pretending to be
someone), **T**ampering (changing data), **R**epudiation (denying an
act), **I**nformation disclosure (reading what you may not),
**D**enial of service (stopping the service), and **E**levation of
privilege (doing more than you may). [security.md](security.md) turns
the model into a checklist.

To report a vulnerability, follow [SECURITY.md](../SECURITY.md).

## What a service protects

| Asset | What can go wrong | Where domainkit holds it |
| --- | --- | --- |
| Money | An amount changes in transit or rounding; two concurrent changes overwrite each other; a retried request pays twice; a payment's follow-up work is lost or done twice; an amount is mixed with another currency, or booked on one side only; a large or repeated movement goes through on one person's say. | Exact decimals end to end, written as fixed-point text ([databases.md](databases.md#exact-amounts)); optimistic versions on every aggregate ([databases.md](databases.md#versions)); row locks ([queries.md](queries.md)); idempotency keys ([contrib.md](contrib/idempotency.md#idempotency-safe-retries-of-unsafe-requests)); the outbox, committed with the change ([contrib.md](contrib/messaging.md#messaging-outbox-durable-handlers-background-tasks)); `Money`, an exact amount in its currency ([money.md](money.md)); double-entry books, append-only ([contrib/accounting.md](contrib/accounting.md)); maker-checker and limits ([contrib/approvals.md](contrib/approvals.md), [contrib/limits.md](contrib/limits.md)). |
| Keys | The KEK, the data keys, or a person's key is read, used by someone else, or lost; an erased person's key survives somewhere. | The KEK in AWS KMS or Vault; data keys wrapped by it and held in memory; subjects' keys wrapped by a data key, destroyed by erasure ([contrib/keys.md](contrib/keys.md)). |
| Credentials | Passwords, tokens, second factors, signing keys, and database and broker passwords are guessed, stolen, or logged. | Password hashing and throttles, opaque tokens kept as digests, second factors encrypted at rest ([auth.md](auth.md)); one `SECRET_KEY`, with fallbacks for rotation, from which each purpose's key is derived ([reference/signing.md](reference/signing.md)); secrets left out of reprs and logs. |
| The audit trail | Who did what is changed, deleted, or never written; an operator acts anonymously. | An append-only trail with a hash chain, sealed and anchored in a ledger ([contrib.md](contrib/audit.md#audit-who-did-what-when-from-where)); operators named and audited ([reference/commands.md](reference/commands.md#operators)); evidence in an immudb ledger, verified by the client ([contrib.md](contrib/evidence.md#evidence-records-that-provably-never-change)). |
| Personal data | A person's data is shown to someone else, kept longer than allowed, or cannot be exported or erased. | Deny-by-default route rules and object permissions ([auth.md](auth/routes.md#protecting-routes)); personal markers, pseudonyms in the trail, export, erasure, and retention ([privacy.md](privacy.md)); outbox messages blanked once sent ([mail.md](mail.md)). |

The service's availability matters to all of them. A service that is
down cannot pay, and one that is overloaded may fail half-way.

## Trust boundaries

```text
        clients (browsers, apps, other services)
             |  (1) the internet
     load balancer / reverse proxy  (TLS ends here)
             |  (2) the edge: proxy headers, Host, scheme
   +-------- application processes (one event loop per core) --------+
   |   middleware -> authentication -> route rule -> use case -> UoW |
   +--+-----------+--------------+--------------+------------+-------+
      | (3)       | (4)          | (5)          | (6)        | (7)
   SQL database  cache/Redis   broker/outbox   immudb      outside services
                               and workers     ledger      (webhooks, HTTP calls)

   operators: manage.py commands, the admin API    (8)
   source, CI, and the package on PyPI             (9)
   key service: AWS KMS or Vault                   (10)
```

1. **Client to edge.** Anyone on the internet. Nothing the client sends is
   trusted: body, headers, path, tokens, `Idempotency-Key`, `X-Request-ID`.
2. **Edge to application.** The proxy is trusted only as far as
   `TRUSTED_PROXIES` says: its `X-Forwarded-For` and scheme header name
   the client, and its `X-Request-ID` the request.
3. **Application to the SQL database.** The database holds the aggregates,
   the outbox, the audit trail, users and tokens. The application's role
   should read and write rows; the schema owner migrates.
4. **Application to the cache.** Shared caches, rate-limit counts, and
   revocation stamps. Failing open is a design choice
   ([ADR 0012](adr/0012-caches-json-values-fail-open.md)).
5. **Application to the broker and the workers.** Work leaves the request
   through the outbox; workers run it later, possibly twice.
6. **Application to the ledger.** immudb keeps evidence and the trail's
   anchors; the client verifies what it reads.
7. **Application to outside services.** Outgoing webhooks and HTTP calls go
   to addresses a user may choose; inbound webhooks are signed.
8. **Operators.** People with a shell, the admin API, or the database.
9. **Supply chain.** domainkit's source, its CI, the package on PyPI, and
   the dependencies it resolves.
10. **Application to the key service.** AWS KMS or Vault holds the
    key-encryption key; the application asks it to wrap and unwrap the
    data keys that seal encrypted fields, and nothing else.

## STRIDE per boundary

Each table lists, for each threat, what domainkit does and what
remains. "The project" is the team that builds and runs the service.

### 1-2. Clients and the edge

| Threat | What domainkit does | What remains |
| --- | --- | --- |
| **Spoofing** a user | Opaque tokens, JWTs, cookie sessions with CSRF, client certificates ([auth.md](auth/authentication.md#authenticating-requests)); password and code throttles that count only failures ([auth.md](auth/logging-in.md#logging-in-and-out)); second factors ([auth.md](auth/logging-in.md#two-factor-logins)). | Throttles are shared and fail closed where deployed: counted in each process, they are refused (`auth.E105`), and while Redis cannot count, password and code checks are refused, so an outage locks users out rather than letting guesses through. JWTs name their key: a key is replaced on a schedule through `AUTH.JWT.PREVIOUS_KEYS`, whose tokens are refused one token lifetime after it retires; a key that leaked is replaced without it, which refuses its tokens at once ([auth.md](auth/authentication.md#replacing-a-key)). There is no stored per-account lockout, on purpose: a client that logged in before is counted apart from guessers by its device proof ([ADR 0087](adr/0087-count-proven-devices-apart-and-bound-scopes-by-route.md)). |
| **Spoofing** an address or scheme | Proxy headers believed from `TRUSTED_PROXIES` only, walked from the right ([ADR 0072](adr/0072-walk-proxy-headers-from-the-right-and-trust-unix-sockets.md)); `ALLOWED_HOSTS` checked first. | The project must list its proxies, and make the server read no proxy header itself ([reference/http.md](reference/http.md#http)). |
| **Tampering** with requests | Bodies validated by pydantic; `If-Match` on changes ([resources.md](resources.md)); signed values ([reference/signing.md](reference/signing.md)). | Route schemas are the project's: a write schema should name the fields a client may set. |
| **Repudiation** | Request ids, from trusted proxies only ([ADR 0099](adr/0099-take-request-ids-from-trusted-proxies-only.md)), the access log, and audit rows with the actor and address ([contrib.md](contrib/audit.md#audit-who-did-what-when-from-where)); refused logins audited. | The proxy must set `X-Request-ID` over a client's or in a line after it, or `ACCEPT_REQUEST_ID = "never"` ([operations.md](operations.md#request-ids)). The project keeps logs and the trail as long as its regulator asks. |
| **Information disclosure** | Deny by default: a route says who may call it, or the service does not start ([auth.md](auth/routes.md#deny-by-default)); errors never echo input ([reference/responses.md](reference/responses.md#errors)); security headers, a Content-Security-Policy, and HSTS; API docs off when deployed, and loaded from the API's own origin; route templates, not paths, in logs; `/metrics` behind a token. | Object-level rules for multi-tenant data are the project's ([auth.md](auth/users.md#grants-on-single-objects)). |
| **Denial of service** | Request deadlines and load shedding ([runtime.md](runtime.md#request-deadlines), [runtime.md](runtime.md#load-shedding)); body size and time limits; rate limits ([cache.md](cache.md#shared-rate-limits)); bounded live connections ([live.md](live.md)); bounded hashing. | Volumetric attacks need the project's edge (CDN, WAF, provider limits). |
| **Elevation of privilege** | Model and object permissions; staff grant only what they hold; protected user fields ([auth.md](auth/routes.md#the-admin-api)); routes added late are checked at startup. | Permission design is the project's. |

### 3. The SQL database

| Threat | What domainkit does | What remains |
| --- | --- | --- |
| **Spoofing** the server | `SSLMODE = "verify-full"` required for network databases where deployed ([reference/checks.md](reference/checks.md)). | Certificates and their rotation. |
| **Tampering** with rows | Bound parameters only; optimistic versions refuse a lost update, and a table without `version` is refused ([databases.md](databases.md#versions)); `protect()` triggers keep the trail append-only ([contrib.md](contrib/audit.md#tamper-evidence)). | Who can connect as the schema owner; `migrate` makes the `protect()` triggers, and startup refuses a trail without them where deployed. |
| **Repudiation** | The trail is written in the transaction of the change. | Changes made outside the application (a `psql` session) are not audited. |
| **Information disclosure** | Bound values never logged where deployed (`LOG_PARAMETERS` refused); fields marked `Encrypted` sealed under keys the key service wraps, so the database, its replicas, backups, and dumps hold ciphertext ([contrib/keys.md](contrib/keys.md)); TOTP secrets encrypted; tokens stored as digests; audit pseudonyms. | Choosing which fields to encrypt; encryption at rest of the rest (disks, backups), and who reads backups; row-level security. |
| **Denial of service** | Statement, lock, idle, connect, and pool timeouts ([runtime.md](runtime.md#database-timeouts-and-pgbouncer)). | Pool sizing for the load ([performance.md](performance.md)). |
| **Elevation of privilege** | A row-level role for the application, a schema-owner URL for migrations only (`MIGRATION_URL`). | Granting those roles. |

### 4. The cache and rate-limit store

| Threat | What domainkit does | What remains |
| --- | --- | --- |
| **Spoofing** / **Tampering** | `rediss://` with a password or client certificate required where deployed; values are JSON, never pickle ([cache.md](cache.md#values-are-json)). | Network access to Redis. |
| **Information disclosure** | Keys namespaced per service; principals cached in process, not in Redis ([ADR 0058](adr/0058-cache-principals-and-stamp-revocations.md)). | What the project caches. |
| **Denial of service** | A failing cache is skipped for a cooldown; rate limits let requests through while Redis fails, and password and code checks are refused instead in staging and production (`AUTH.THROTTLE_FAIL_CLOSED`) ([reference/http.md](reference/http.md#http)). | While Redis is down, nobody logs in ([runbook.md](runbook.md#logins-are-refused-while-redis-is-down)); the request limit still fails open. |

### 5. The broker, the outbox, and the workers

| Threat | What domainkit does | What remains |
| --- | --- | --- |
| **Spoofing** / **Tampering** | `amqps://` and a user of its own required where deployed; the outbox row is the record, the broker only dispatches ([ADR 0014](adr/0014-outbox-as-record-broker-for-dispatch.md)). | Broker access control. |
| **Repudiation** | Operators who retry or cancel messages are named and audited. | |
| **Information disclosure** | Arguments blanked once a message is done, cancelled, or a sensitive task dies ([mail.md](mail.md)). | Arguments of tasks not marked `sensitive` stay in dead letters until retried. |
| **Denial of service** | Leases, retries with backoff, timeouts per task, a circuit breaker for the broker, bounded cleanup ([contrib.md](contrib/messaging.md#messaging-outbox-durable-handlers-background-tasks)). | Alerting on a growing outbox. |
| **Tampering** by running twice | Messages are delivered at least once; a handler under `@inbox` commits its effect once, its message's id written with its commit ([contrib/messaging.md](contrib/messaging.md), [ADR 0094](adr/0094-an-inbox-of-handled-messages-written-with-the-handlers-commit.md)). | A handler not under `@inbox`, or one whose effect is outside the inbox's database, must be idempotent itself. |

### 6. The ledger

| Threat | What domainkit does | What remains |
| --- | --- | --- |
| **Spoofing** / **Tampering** | TLS and the server's signing key required where deployed; every state checked against it ([databases.md](databases.md#ledgers-immudb)). | Running immudb, and keeping its signing key. |
| **Repudiation** | Evidence and audit anchors are write-once; anchors namespaced per project ([ADR 0069](adr/0069-namespace-audit-anchors-and-check-the-baseline.md)). | Verification by a third party needs the project's own process. |
| **Information disclosure** | Evidence subjects are keyed digests, not identities ([ADR 0018](adr/0018-evidence-subjects-are-internal-ids.md)). | |

### 7. Outside services

| Threat | What domainkit does | What remains |
| --- | --- | --- |
| **Spoofing** | Outgoing webhooks are signed; inbound ones are verified against a timestamp ([contrib.md](contrib/webhooks.md#webhooks-signed-events-for-other-services)). | Sharing secrets with receivers. |
| **Information disclosure** / **Elevation** (server-side request forgery) | Webhooks and guarded HTTP calls go only to checked public addresses, after DNS ([ADR 0036](adr/0036-webhooks-through-the-outbox.md), [runtime.md](runtime.md#outgoing-http-calls)). | Calls made with another client are not guarded. |
| **Denial of service** | Answers bounded in size as they arrive; deadlines, retries, and a circuit breaker per host; DNS lookups shared fairly between owners. | All of one owner's subscriptions share one quarter of the guard's lookup threads: whoever owns subscriptions to hosts whose DNS never answers holds that quarter for a round of lookups. |

### 8. Operators

| Threat | What domainkit does | What remains |
| --- | --- | --- |
| **Repudiation** | Data-changing commands run as `operator:<name>` and are audited ([ADR 0070](adr/0070-name-the-operator-of-data-changing-commands.md)); `loaddata` and `flush` record the tables they touched and the fixture's SHA-256, and need a name given on purpose where deployed; `shell`, `dbshell`, and `seed` run as their operator, and where deployed `shell` and `dbshell` are recorded as they open (`operator.shell`, `operator.dbshell`), before anything is typed; each `migrate --downgrade` is recorded (`operator.migrate.downgrade`) before it runs, so a downgrade that drops the trail's own tables is still on record; staff changes through the admin API are audited. | Other commands take the login name when none is given. What a `dbshell` client does, and direct database access, are not audited by domainkit. |
| **Tampering** | `migrate --downgrade` needs `--allow-data-loss` where deployed, a tenant's schema included; `dbshell` needs `--allow-production` in production; `loaddata` only adds rows unless `--replace`, and neither it nor `flush` touches users, grants, tokens, or second factors without `--include-guarded` ([ADR 0100](adr/0100-guard-credentials-and-grants-from-loaddata-and-flush.md)); the trail's seals show rewritten rows (`audit verify`). | Who holds production access. |
| **Information disclosure** | Secrets hidden in `diffsettings`, reprs, and dumps: `diffsettings` hides values typed as secrets, names that suggest one, URL passwords, the values of `password=` and `password:` pairs (`Authorization: Bearer ...` too), and all text that no type describes in a domain's settings ([diffsettings](reference/commands.md#diffsettings-show-the-settings)). | Shell access sees the environment. A secret in a typed text field of a project's own schema, under a name that suggests none, is shown: type it `SecretStr`. |

### 9. The supply chain

| Threat | What domainkit does | What remains |
| --- | --- | --- |
| **Tampering** with the package | Releases built in CI from `main`, approved, and published with trusted publishing and attestations; actions pinned to commit SHAs ([SECURITY.md](../SECURITY.md)); the build's tools installed from a lock, each file by its hash (`.github/requirements/build-tools.txt`), and the files uploaded as built, before anything else is installed or run in that job ([security.md](security.md#verifying-a-release)). | Verifying attestations when installing. |
| Vulnerable dependencies | pip-audit and a secret scan on every push; updates through Renovate. A new project's image and CI install `requirements.lock` by its hashes when the project keeps one, and its CI runs pip-audit ([deploying.md](deploying.md)). | The project's own lock file, its base image's digest, and their updates. |

### 10. The key service

| Threat | What domainkit does | What remains |
| --- | --- | --- |
| **Spoofing** the key service | Calls go over HTTPS to the KMS endpoint of `AWS_KMS.REGION` (or `AWS_KMS.ENDPOINT`), or to `VAULT.URL`, which staging and production refuse over plain HTTP (`keys.E002`); AWS container credentials are taken only from the endpoints the AWS SDKs allow ([contrib/keys.md](contrib/keys.md#providers)). | The service's certificates, and the network path to it. |
| **Tampering** with keys | Data keys are wrapped by the KEK, and every value sealed under a data key or a subject's key is authenticated (AES-256-GCM) and bound to its table, column, and row; AWS calls carry the encryption context `{"domainkit": "data-key"}` ([ADR 0119](adr/0119-wrap-data-keys-under-a-kms-key-through-a-port-and-name-the-key-in-every-sealed-value.md), [ADR 0120](adr/0120-seal-encrypted-fields-in-the-orm-bound-to-their-row-and-shred-a-person-by-destroying-their-key.md)). | Who may change the KEK's policy. |
| **Repudiation** | `keys reencrypt` and `dumpdata --decrypt` are audited with their operator. | The key service's own audit log (CloudTrail, Vault's audit device): who unwrapped what. |
| **Information disclosure** | The KEK never leaves the service; data keys are unwrapped once, at startup, and kept in memory only; the local KEK, derived from `SECRET_KEY`, is refused where deployed (`keys.E001`); a sealed value names its key, not its content. | Granting `kms:Decrypt` (or Vault's `decrypt`) to the application's role alone, best with the encryption context as a condition; keeping wrapped data keys with the configuration, not the data. |
| **Denial of service** | A process unwraps its data keys at startup and calls the service no more while it serves: an outage stops new processes from starting, not running ones; each call is bounded by `KEYS.TIMEOUT`. | The service's availability, and a runbook for its outage ([runbook.md](runbook.md#the-key-service-is-unreachable)). |
| **Elevation of privilege** | The role needs `GenerateDataKey`, `Decrypt`, and `ReEncrypt` on one key, or Vault's `datakey`, `decrypt`, and `rewrap` on one transit key. | Writing those policies, and rotating the KEK in the service. |

## Moving money

A transfer crosses every boundary above, so a bank reads it as one
flow. A customer asks for the transfer and confirms it. The transfer is
counted against the customer's limits. Past a threshold, it waits for
someone else to approve it. Each control is a page of its own.
`domainkit init --profile fintech` turns them all on, with a sample
transfer that goes through the customer's controls: step-up, dynamic
linking, idempotency, limits, and maker-checker. The sample books nothing
in the double-entry books, and records no evidence: wiring both in is
the project's work ([fintech.md](fintech.md)).

| Threat | What domainkit does | What remains |
| --- | --- | --- |
| **Spoofing** the customer who moves money | A second factor at login, and again for the act: `StepUp(max_age=...)` on routes that add a payee or approve, and an authorization the customer confirms with a code for one amount and one payee, spent once ([auth/step-up.md](auth/step-up.md), [auth/actions.md](auth/actions.md)). | Enrolling every customer in a second factor is the project's choice; a recovery code never steps up. |
| **Tampering** with the amount or the payee | The authorization covers a digest of the act's command, its amount, currency, and payee among its fields: another one is refused and voids it ([auth/actions.md](auth/actions.md), [ADR 0144](adr/0144-authorize-one-act-not-a-window-of-time.md); `auth.sca`'s transactions, deprecated in 2.15, bind the same values with an HMAC, [ADR 0122](adr/0122-step-up-in-a-rule-and-bind-authorizations-with-a-stored-row-and-a-code.md)); an approval states the fingerprint of the command it approves, and the worker runs only that command, under seals ([contrib/approvals.md](contrib/approvals.md)); amounts are exact `Money`, never floats ([money.md](money.md)). | Showing the customer the real amount and payee is the client's. |
| **Repudiation** of a transfer or an approval | Every change through a unit of work is an event the trail records with its actor, in the change's transaction, sealed and anchored ([contrib/audit.md](contrib/audit.md#tamper-evidence)): an entry with what each account moved, a statement imported, a reconciliation, a limit set, a request decided; makers and approvers are named by their principal's id. Operators of commands are named as they name themselves (`--operator`, `DOMAINKIT_OPERATOR`, or the login name), which nothing verifies ([reference/commands.md](reference/commands.md#operators)). | Tying an operator's name to a person: who may run commands where deployed. Keeping the trail and the ledger as long as the regulator asks: the PCI preset and the fintech profile keep the trail a year at least, and erasure is held while an account has money on it. |
| **Tampering** by running twice | `Idempotency-Key` replays a retried request's response and never runs a committed one again ([contrib/idempotency.md](contrib/idempotency.md)); approved commands run once, under the inbox; ledger entries are posted once per reference. | Keys are kept for days, not forever: refuse what must never happen twice with a unique column. |
| **Information disclosure** of card numbers | Fields marked `Encrypted` are sealed under data keys a KMS or Vault wraps, bound to their row; the database, replicas, backups, and dumps hold ciphertext; erasing a person destroys their key ([contrib/keys.md](contrib/keys.md)). | A blind index tells whoever holds the data keys whether a guessed value is stored; keep them in the key service. A backup taken before an erasure still holds the person's key: bound backup retention, and apply recorded erasures again after a restore ([keys.md](contrib/keys.md#backups-taken-before-an-erasure)). |
| **Denial of service** by draining an account | Limits per transaction and per window, per account, holder, or actor, counted under the subject's lock in the movement's transaction; a currency no limit of the subject names is refused ([contrib/limits.md](contrib/limits.md)). | Choosing the limits. |
| **Elevation of privilege** by one person | Maker-checker: guarded commands run only once others approve them, never their maker, each once, with a step-up, and only while their maker may still make them; large postings, captures, and reversals of them alike; a currency no threshold names always needs approval; making a superuser can be guarded the same way ([contrib/approvals.md](contrib/approvals.md)). | Who holds the approvers' permission or group; thresholds judge one command, so bound what each actor moves with limits. |

## Mitigations at a glance

Everything startup refuses where deployed is listed on
[reference/checks.md](reference/checks.md), with the weaker choices that
`check` warns about. [security.md](security.md) puts them in a checklist.
The production settings `init` writes start from the safe side: the API
documentation off, HSTS on, a rate limit, and the deployment checks.

## Residual risks

These are what domainkit does not do, as of 1.0. Each one is either
planned, or left to the project on purpose.

- **Login throttles hold a known username back on a new device.**
  `LOGIN_RATE` wrong passwords a minute for a username hold its user back
  with 429, from any address, but for a client with a device proof from an
  earlier login, which is counted apart (0.10). There is no stored lockout,
  on purpose ([ADR 0087](adr/0087-count-proven-devices-apart-and-bound-scopes-by-route.md)).
- **Cache computations are unbounded by default** (`COMPUTE_TIMEOUT =
  None`, as in 0.9.0); `check` warns where deployed (`caches.W001`), and
  the `init` template sets it.
- **Tamper evidence can be turned off.** Since 0.10 staging and production
  refuse to start without a ledger, a namespace, sealing, or the
  `protect()` triggers; `AUDIT.REQUIRE_BASELINE = False` turns that back
  into warnings, and so does `IDEMPOTENCY.REQUIRE_DEADLINE = False` for
  keyed requests without a deadline.
- **Concurrency under contention.** The default write path keeps its
  invariants with optimistic versions, but refuses most concurrent writers
  of one aggregate with 409, and runs nothing again. A rule kept across
  rows needs `Isolation.SERIALIZABLE` and `run` (or `retry=` on a command
  route); writers that contend need `get_for_update`,
  `get_many_for_update`, or `lock(name)`
  ([databases.md](databases.md#transactions)).
- **Handlers run at least once, unless they keep an inbox.** A crash
  between a handler's commit and its message's mark runs it again. Since
  0.11 a handler marked `@inbox` records the message in its own commit and
  is skipped when it comes again, so what it writes to the database is
  written once; what it does elsewhere (mail sent, a call made) may still
  happen twice.
- **A committed idempotency key runs again once its tombstone expires.**
  Since 0.11 it is kept, without its response, for
  `IDEMPOTENCY.TOMBSTONE_SECONDS` (7 days) past its TTL (1 day); keep the
  two above the time clients retry, and refuse what must never happen
  twice with a unique column of the domain's own.
- **Erasure reaches a backup only when applied to it.** A backup taken
  before an erasure holds the person's key, wrapped under a data key the
  service still holds. Bound backup retention, route the keys app to a
  database of its own with a shorter retention where a law asks, and
  apply the recorded erasures again after a restore
  ([contrib/keys.md](contrib/keys.md#backups-taken-before-an-erasure)).
- **A limit on a busy subject costs a sum over its window** (PERF-27):
  each movement adds the window's usage under the subject's lock.
- **Open findings of the audits.** [audit/0.9.0.md](audit/0.9.0.md)
  lists every one with its status; open security findings are listed by id
  and severity until they are fixed.

## What a project must do itself

- Terminate TLS, and set `TRUSTED_PROXIES` to its proxies only.
- Keep secrets out of the code: `SECRET_KEY`, database, broker, cache, and
  ledger credentials, `EVIDENCE.SUBJECT_KEY`, the JWT key, from the
  environment or files; rotate `SECRET_KEY` with `SECRET_KEY_FALLBACKS`.
- Give the application a row-level database role and migrate with the
  schema owner (`MIGRATION_URL`), which makes the audit trail's
  `protect()` triggers.
- Use Redis for `RATE_LIMIT_BACKEND` (staging and production refuse
  attempts counted in each process), and watch for the `503
  throttle_unavailable` answers that its outages cause.
- Replace the JWT key on a schedule through `AUTH.JWT.PREVIOUS_KEYS`,
  and remove the old key once its window ends; a key that leaked, at
  once, without listing it.
- Write a rule for every route, and object-level rules where users share
  tables; keep write schemas to the fields clients may set.
- Make durable handlers and outgoing calls idempotent; use
  `get_for_update` or `get_many_for_update` where writers contend, and a
  serializable unit of work, run with retries, for rules across rows.
- Mark personal data, and run retention (`privacy purge`) on a schedule.
- Run the key service: the KEK, its policy, its rotation, and its audit
  log; keep wrapped data keys with the configuration; replay recorded
  erasures after restoring a backup.
- Run sealing on a schedule, anchor in a ledger, and run `audit verify`.
- Keep logs, the audit trail, and backups for as long as its regulator
  asks, encrypted, with access controlled and itself audited.
- Watch the metrics: the outbox's backlog, refused requests, shed load,
  and deadlines.
- Name the operators who run commands in production, and keep that
  access narrow: an operator's name attributes an act, it does not
  authenticate anyone.
- Lock its dependencies by hash, and pin its base image by digest.
- Protect the edge from volumetric attacks, and test the service itself:
  this model covers the framework, not the project's code.
- Follow [docs/versioning.md](versioning.md#security-fixes-and-support):
  take patch releases as they come, and each 1.x minor while it is the
  latest.

## See also

- [Security](security.md): the hardening checklist.
- [Deployment checks](reference/checks.md): what startup refuses and
  `check` warns about.
- [Fintech](fintech.md): a bank's first review, answered.
- [Operations](operations.md): operators, backups, and observability.
