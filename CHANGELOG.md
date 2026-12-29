# Changelog

All notable changes to domainkit. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/); see `docs/versioning.md`.
Entries end with the ids of the review findings they answer, such as
`(FIN-77)`: [docs/audit/0.9.0.md](docs/audit/0.9.0.md) gives each a title
and a status. Ids that start with `A28-` name the 2.8 audit's findings,
listed on [docs/audit/2.8.0.md](docs/audit/2.8.0.md).

## [Unreleased]

### Added

- `domainkit.contrib.ciba.admin`: staff routes to see why a user's phone
  cannot be asked (`GET /users/{id}/phone`, what `phone_status` gives)
  and to lift a report made by mistake (`POST /users/{id}/phone/lift-report`
  `{"reason"}`), where only an operator's command could. The lift is a
  change of the admin API (`lift_report`): it passes the domains'
  `on_admin_change` checks, and with `AUTH.ADMIN_ACTION` on it is an act,
  confirmed, and spent with the lift in one transaction; it is audited
  as `ciba.report_lifted`, with the reason (user report A29). Other apps'
  admin routes change a user as the admin API does with
  `domainkit.contrib.auth.admin`'s new `staff_on_users`, `changing_users`,
  `admin_user`, `admin_user_change`, `ask_admin_user_change` and
  `admin_twin`.
- `Selection(leave_sealed=...)` loads aggregates without the `Encrypted`
  fields it names: not selected, not opened, no person's key read for
  them. Reading one raises, never gives None; `get` in the same unit of
  work gives the aggregate whole, and a change keeps what the row holds.
  A resource's list and export use it for the encrypted fields their
  schema never reads, where what it reads is known (`schema_for`'s, or
  a schema read field by field from the aggregate's attributes, and no
  `present` or `present_many`); `open_unshown_sealed=True` opens them
  all. A page of 50 sessions no longer opens each one's national ID and
  card that it never shows (user report U21).
- `fill_docx(..., linked={name: url})` (and `afill_docx`) writes each
  value it names as the shown text of a link, a `HYPERLINK` field in a
  run of its own, and `link_rectangles(pdf, prefix)` reads back where
  each link to a URL under `prefix` landed (`LinkArea`: its page, and
  fractions of the page as shown), so a signature's spot in flowing
  text is found once rendered. A linked placeholder in a link, a field
  or a tracked change is refused (user report U20).
- `domainkit.contrib.webhooks.verify(..., scheme=...)` checks a delivery
  received in another sender's scheme: a `Scheme` names its headers,
  what it signs (`"{timestamp}.{body}"`), hex or base64, and whether the
  secret's text or its `whsec_` base64 is the key. `GITHUB` and `STRIPE`
  are ready, checked against GitHub's published test values and Stripe's
  own library; Standard Webhooks' (`STANDARD_WEBHOOKS`) stays the default,
  unchanged. `sign` takes `scheme=` too. For a scheme that signs no id,
  `verify` returns `sha256:` and the body's digest: an id header no
  signature covers (GitHub's `X-GitHub-Delivery`) is not trusted (user
  report U22).
- `received(uow, delivery_id, sender=...)` takes a delivery a receiver
  checked in the unit of work of its work: `False` when one committed
  before took it, so its work is done once however often it comes. The
  receipt commits or rolls back with the work. One new table,
  `domainkit_webhook_receipts`: make and run the migration where the
  webhooks app is installed. Receipts go after
  `WEBHOOKS.RECEIPT_RETENTION_SECONDS` (30 days), by an hourly task of
  their own (user report U22).
- `mfa.second_factor_holds(..., recovery=False)` takes the
  authenticator's codes alone, for a step that proves the phone in hand,
  as a step-up does; a recovery code is wrong there and left unspent.
  `DeviceProof.as_evidence()` gives what a device signed for a request as
  the JSON `auth.action_authorized` keeps, and `evidence_holds` checks it
  again (user report U23).

- `domainkit.contrib.limits` counts acts that are not money: a `Budget`
  bounds how many one subject may do in a few rolling windows (codes
  texted to a user: 30 in any 24 hours, 300 in any 30 days), and
  `spend(uow, budget, subject, cost=1)` counts them in the use case's
  own transaction, under a lock of the budget's subject, so two at once
  never both pass a window only one fits, and an act rolled back is not
  counted. One a window has no room for raises `BudgetExceeded` (422,
  `budget_exceeded`), with the window and when it will have room
  (`retry_at`, `retry_after` for a `Retry-After`). `budget_use` reads
  what is left. Acts are kept as long as their budget's longest window,
  purged with the usage, and exported and erased with their subject. One
  new table, `domainkit_limits_acts`: make and run the migration where
  the limits app is installed (user report U16).

### Changed

- The `detail` of a 422 `invalid_field` answer for a marker's refusal
  says the problem alone, in the caller's language, as `errors[].msg`
  does (`Use 0 or more.`); 3.1 began it with the field's code
  (`stock: Use 0 or more.`), which an app showing the detail showed to
  the person. `loc` names the field; the exception's message, in logs,
  still does, and an `InvalidField` raised with a message of its own
  keeps it (user report A28).

## [3.1.0] - 2026-12-26

3.1.0 answers identityApp's notes on 3.0.1: links laid out by
right-to-left text are read as a screen shows them, PDF overlays and
Word fields are read as readers do, a marker's refusal is in the
caller's language, live streams say when they hear, and a value sealed
for a person once they are erased is refused. It changes no table and
no setting's default; a few checks refuse more than 3.0 did, and
[upgrading.md](docs/upgrading.md#30-to-31) lists what a client may read
differently. It includes 3.0.2's route fix for FastAPI 0.168.5. The
top-level domains are IANA's list of 2026-12-25, unchanged.

### Added

- `check` warns when the project's domains take a checked upload type
  whose library is not installed, where every such upload failed with
  500 at its first request: `uploads.W001` for `PDF`, `CHECKED_PDF` or
  a `PdfCheck` without pypdf (the `uploads` extra since 3.0), and
  `uploads.W002` for `DOCX`, `XLSX`, `PPTX`, `OFFICE` or an `OfficeCheck`
  without lxml (the `documents` extra). Each names the modules that take
  them. The domains' source is read for the names, as the layer rules
  read imports: nothing is imported.
- `MP4`, `WEBM` and `QUICKTIME` upload types, and `VIDEOS`, which is
  `(MP4, WEBM)`: read by their first bytes, as the images are. `MP4`
  takes an `ftyp` box whose major brand is an MP4 video's, not an
  image's (`heic`, `avif`), audio's or a 3GPP file's; `QUICKTIME` one
  whose major brand is `qt  `; `WEBM` an EBML header whose document type
  is `webm` (user report U19).
- `HttpClient(max_response_bytes=...)` bounds one client's answers in
  place of `HTTP_CLIENT`'s `MAX_RESPONSE_BYTES`, above or below it, and
  `request(..., max_bytes=...)` (and `get`, `post`, ...) one call's, up
  to 1 GiB, refused as the answer comes: a client that fetches videos no
  longer raises the bound of every other (user report U18).
- `SealedStorage.reseal(name)` seals a file sealed without a purpose
  again under the storage's purpose, keeping its name, under the key
  that sealed it, which it never makes anew: files stored before a
  project gave its storage a purpose can move onto it, where each had to
  be read and saved again, and a subject erased in between got a new key
  no erasure destroyed (user report U11).
- `live_events.stream` sends a comment, `: subscribed`, once it hears
  events, before any event: a client that reads its data again as the
  stream opens does it then and misses nothing, and a proxy that held
  the headers until the first bytes sends them at once. `EventSource`
  ignores it. A stream's source may yield a `Comment` of its own
  (`domainkit.http.sse`), and `live_events.subscribers(*types)` counts
  the subscriptions that hear now, for tests that wait for a client to
  listen (user report N3).
- `on_push` (`domainkit.contrib.devices.push`): a hook told of each push
  to a user as it is queued, `notify_user`'s and CIBA's own, with the
  user, its texts and data, how many apps it reached, and its unit of
  work, so a project keeps an inbox from one place (user report N1).
- `Retention(due=...)`: what else a row must hold to be purged, a SQL
  condition on the table, which a purge that keeps the row makes false
  (a blanked address), so the row is never selected again (user report
  U15).
- `F(name).holds(item)`: whether a tuple field (`tuple[str, ...]` and its
  kin, one JSON array) holds an item, in SQL on SQLite (`json_each`) and
  PostgreSQL (`@>`) and in memory; in code only, as `regex` is (user
  report U17).

### Fixed

- `PdfCheck` and `overlay_pdf` read a page's null `/Resources` as none,
  as ISO 32000-1 reads a null entry and as they read a null `/Contents`:
  such a page was refused, where one without the entry was taken.
  `overlay_pdf` gives it the resources its page tree holds, as a reader
  does, where pypdf gave it the overlay's alone (user report U12).
- `overlay_pdf` draws each overlay as a form XObject with its own
  resources, under a random name, where it merged the overlay's
  resources into the page's: a page whose content named a font it never
  defined (`/F1`, without resources) drew its text in the overlay's font,
  so the contract did not show the template as a reader shows it. Where
  the overlay lands, its clipping, and its links are as before (user
  report U12).
- `fill_docx(isolate=True)` and `afill_docx(isolate=True)` balance a
  value's own isolates before isolating it: a POP DIRECTIONAL ISOLATE
  the value does not open is left out, where it closed the value's
  isolate early and an override after it turned the rest of the
  paragraph around, so an Arabic contract showed words in an order the
  file does not hold; an isolate the value leaves open is closed at its
  end; and a paragraph separator in a value isolates each part alone.
  The value's other marks are kept (user report U13).

### Changed

- `Placeholders.unseen` (`placeholders`, `aplaceholders`) names a
  placeholder in a field too, in its code or its shown result (between
  `w:fldChar` `begin` and `end`, or in a `w:fldSimple`): a reader that
  updates the field shows its own result there, so the value was never
  seen. A project that refuses a template with `unseen` names refuses
  these too, where each had to parse the parts again (user report U14).
- A built-in marker's refusal (`MaxLength`, `MinLength`, `Pattern`,
  `Range`, `IPAddressFormat`, `Age`, `OneOf`) is in the caller's
  language, as every other refusal is: its words are in domainkit's
  catalogs, Arabic included, and made when the answer is. The error
  under the field (`errors[].msg`) says the problem alone, as
  pydantic's do: `Use 0 or more.`, where it was `stock: Use 0 or
  more.`; the detail still names the field first. `InvalidField` has
  a `problem`, the message without the field's name, and takes one.
  The problem is a `Refusal`, a `str` in English as before, so the
  domain reads it with no settings; the API puts it in the caller's
  language with `Refusal.in_language` (user report A28).

### Security

- `holds_link`, `shows_link` and `check_typed` read a text that holds a
  right-to-left letter or a mark of direction as a screen lays it out
  too, left to right and right to left, by the Unicode bidirectional
  algorithm (UAX #9, which domainkit now implements, conformance tests
  passed whole): `"\u202emoc.elpmaxe"`, stored reversed behind an
  override, is shown `example.com` and passed, and invisible
  right-to-left marks laid `evil.com` out of `com . evil`. Text without
  such a character is read as before, and a number to call is read as
  stored (user report A30).
- A value sealed for a subject an erasure left without keys is refused
  (`SubjectErased`, from `domainkit.keys.ring`): no key is made, and the
  transaction writes nothing. Work queued before an erasure and run
  after it, such as a task or a retry, made the subject a new key,
  which held what it wrote readable for good and which no erasure
  destroyed, backups included. The erasure's tombstone is kept for good
  (the subject's id and when; a day before), and `keys lift SUBJECT`
  (`lift_erasure`) forgets it, audited, when the same id is to hold
  data again (user report N2).

## [3.0.2] - 2026-12-26

A security patch for FastAPI 0.168.5, released 2026-12-25: nothing to
change but the upgrade. The top-level domains are unchanged.

### Security

- An application built with `get_asgi_application` serves the routes of
  included routers at their full paths, with the dependencies of every
  router they are included through, on FastAPI 0.168.5. That release
  works out a route's prefixes and dependencies only when a request
  matches it, and flattening (ADR 0060) served the route as its router
  declared it: a route included at `/admin` with a staff check answered
  at its own path, without the check. Flattening asks FastAPI for the
  route's state, as matching does, and a route whose state it cannot
  tell leaves its router included, as FastAPI serves it. Until upgraded,
  pin `fastapi<0.168.5`.

## [3.0.1] - 2026-12-25

A patch with nothing to change: `check` names the new path of an import
3.0 removed, no longer refuses `from domainkit import clock` in a domain
layer, and a worker whose run lost its lease no longer logs a retry or a
dead letter for a message another worker took over.

### Fixed

- `check` names the new path when code still imports one 3.0 removed:
  an import of `domainkit.http.client` (or `domainkit.http.guard`) is
  refused with "domainkit.http.client was removed in domainkit 3.0:
  import domainkit.outbound.client instead", or, in a layer that may not
  call out, says the new path is refused there too, where
  `architecture.E001` said only that the layer "must not use domainkit".
- `architecture.E001` no longer refuses the package a `from` import takes
  a module from when the module itself is allowed: `from domainkit import
  clock` in a domain layer, `from domainkit.i18n import lazy`, or `from
  domainkit.http import uploads` in an infrastructure layer. The package
  is still listed with a name taken from it that breaks a rule, and
  `from domainkit import *` still counts as all of it (DK-02).
- A worker whose run lost its lease, and then failed, logs that it lost
  its lease (outcome `superseded`) instead of "retrying" or
  "Dead-lettered", and reports no error: the worker that took the message
  over decides what becomes of it, and may have finished it. The same
  holds for a run held back by its task's `rate`, waiting for a deploy
  (`UNKNOWN_TARGET_GRACE`), or giving its message back with `RunLater`
  (DK-01).

## [3.0.0] - 2026-12-24

3.0.0 is a major release: it removes what 2.x deprecated, and makes
errors of the warnings 2.x said 3.0 refuses. Security notices are on by
default, `PDF` checks the whole file, uvicorn is an extra, and a commit
in doubt answers a code of its own. Each **Breaking:** entry below names
its fix, and [upgrading.md](docs/upgrading.md#217-to-30) says what to
do: reach 2.17 first, with its deprecations as errors. `makemigrations`
drops `auth.sca`'s table and ciba's `sca_challenge_id` column. 2.17 gets
fixes for critical and high severity vulnerabilities until 2027-12-24
([versioning.md](docs/versioning.md#security-fixes-and-support)). The
top-level domains are IANA's list of 2026-12-24, unchanged.

### Changed

- **Breaking:** a `ResourceRouter` route that asks `StepUp(for_=...)`
  and runs a service not decorated with `requires_authorization` of that
  act is refused when declared (`ImproperlyConfigured`, naming the
  route), as 2.5's warning said: the application stops at startup.
  Decorate the route's own service
  ([upgrading.md](docs/upgrading.md#a-route-that-asks-for-an-acts-authorization-runs-a-decorated-service),
  ADR 0161).
- **Breaking:** what `architecture.W001` warned of since 2.9 is
  `architecture.E001`: a name the infrastructure layer imports from
  `domainkit.http.uploads` that its `__all__` does not list, and
  `uploads.serve`
  ([upgrading.md](docs/upgrading.md#architecturew001-is-an-error),
  ADR 0188). `architecture.W001` is retired.
- **Breaking:** uvicorn is no longer installed with every install, as 2.4
  announced: only the `uvicorn` extra, `domainkit[uvicorn]`, brings it.
  `runserver`, `serve`, and `live_server` stop with a message naming the
  extra where they would start uvicorn and it is missing. Projects that
  `domainkit init` wrote for uvicorn since 2.10 name the extra already
  ([upgrading.md](docs/upgrading.md#uvicorn-is-an-extra)).
- **Breaking:** `AUTH.SECURITY_NOTICES` is on by default: the worker
  tells a user of a reset, a second factor turned on or removed, and a
  replaced address or number, as NIST SP 800-63B-4 and ASVS ask. A project
  without `contrib.mail` and `contrib.messaging` fails `check` with
  `auth.E113`, which names both fixes: install them, or set
  `"SECURITY_NOTICES": False`. `domainkit init` writes the second
  ([upgrading.md](docs/upgrading.md#security-notices-are-on)).
- Projects that `domainkit init` writes, fintech ones too, set
  `AUTH["STEP_FLOWS"]["ENABLED"]` (ADR 0204): once such a project mounts
  `account_router`'s signup or password reset routes, they answer in
  steps. `init` mounts neither, and installs no mail. The library's
  default stays off, so existing projects answer as before.
- **Breaking:** `domainkit.http.uploads.PDF` checks the whole file, as
  `CHECKED_PDF` did (ADR 0167): a route that lists it refuses encrypted
  PDFs, scripts, actions, embedded files, XFA forms, and PDFs a strict
  reader cannot read, before anything is stored. `CHECKED_PDF` stays, the
  same object. `UNCHECKED_PDF` reads the first bytes only, as `PDF` did.
  pypdf joins the `uploads` extra, which `PDF` needs
  ([upgrading.md](docs/upgrading.md#pdf-checks-the-whole-file)).
- **Breaking:** a request whose change may have been made, its deadline
  passed or its connection lost as it committed, answers 503
  `commit_in_doubt` instead of `deadline_exceeded` or
  `database_unavailable` (ADR 0186). The answer keeps no `Retry-After`,
  its detail, and `"in_doubt": true`; a batch item in doubt carries the
  code too
  ([upgrading.md](docs/upgrading.md#a-commit-in-doubt-has-a-code-of-its-own)).

### Deprecated

- `domainkit.architecture.layer_warnings`, which returns nothing since
  3.0 and warns: `check_domains` refuses what it listed. It is removed
  in 4.0.

### Removed

- **Breaking:** the outgoing client's 2.8 paths, `domainkit.http.client`
  and `domainkit.http.guard`, deprecated in 2.15, with the views behind
  them and the layer rules' exception for the old client path. Import
  from `domainkit.outbound.client` and `domainkit.outbound.guard`
  ([upgrading.md](docs/upgrading.md#the-outgoing-clients-28-paths-are-gone),
  ADR 0195). A project's layer rule that names an old path still covers
  the new one, and the client's logger keeps its name.
- **Breaking:** the phone's free-text step-up, `POST
  /auth/app-sign-in/step-up` and its `token` and `wait` routes,
  deprecated in 2.4: they answer 404. Ask for an action authorization of
  the act, and have the phone confirm it at
  `/auth/app-sign-in/authorizations/{id}`
  ([upgrading.md](docs/upgrading.md#the-phones-free-text-step-up-is-gone),
  ADR 0144). The kind `step_up` stays for `ask_signed_in`.
- **Breaking:** `auth.sca`, deprecated in 2.15 (and the rest of it in
  2.17): `domainkit.contrib.auth.sca`, its routes, the phone's
  `/app-sign-in/transactions/...` and the `transaction` object of its
  list, `AUTH["SCA"]` (now refused when the settings load),
  `domainkit.testing.confirm_sca`, `auth.integration`'s
  `confirm_transaction_with` and `sca_transaction`, `AuthUnitOfWork.sca`,
  ciba's `TransactionClosed` and `TransactionNeedsOtherFactors`, and
  `ask_signed_in`'s `sca_challenge_id` (`kind="transaction"` is refused).
  Declare each payment as an `Action`
  ([upgrading.md](docs/upgrading.md#authsca-is-gone), ADR 0144).
  `makemigrations` drops `domainkit_sca_challenges`, where auth keeps its
  tables, and ciba's `sca_challenge_id` column.
  `account_router(exclude=["sca"])` still works and does nothing.

## [2.17.1] - 2026-12-26

A security patch for FastAPI 0.168.5, released 2026-12-25: nothing to
change but the upgrade. The top-level domains are unchanged.

### Security

- An application built with `get_asgi_application` serves the routes of
  included routers at their full paths, with the dependencies of every
  router they are included through, on FastAPI 0.168.5. That release
  works out a route's prefixes and dependencies only when a request
  matches it, and flattening (ADR 0060) served the route as its router
  declared it: a route included at `/admin` with a staff check answered
  at its own path, without the check. Flattening asks FastAPI for the
  route's state, as matching does, and a route whose state it cannot
  tell leaves its router included, as FastAPI serves it. Until upgraded,
  pin `fastapi<0.168.5`.

## [2.17.0] - 2026-12-24

2.17.0 is the last 2.x minor, released from the new `2.x` maintenance
branch. It warns about the rest of `auth.sca`: four names 3.0 removes
with it that 2.16 did not warn about (below). It also adds
`UNCHECKED_PDF`, so a route can keep reading a PDF's first bytes only
once 3.0 makes `PDF` check the whole file. Nothing else changes: no
table, no setting's default, no behaviour.
[upgrading.md](docs/upgrading.md#216-to-217) says what to do. The
top-level domains are IANA's list of 2026-12-24, unchanged.

### Added

- `domainkit.http.uploads.UNCHECKED_PDF`, the same type as `PDF`: 3.0
  makes `PDF` check the whole file, as `CHECKED_PDF` does, and keeps the
  first-bytes type under this name. A route that should keep taking any
  PDF lists it now, and needs no change at 3.0
  ([upgrading.md](docs/upgrading.md#name-the-pdfs-30-will-not-check)).

### Deprecated

- The rest of `auth.sca`, which 3.0 removes with it but which did not warn
  on 2.16, now warns with `DomainkitDeprecationWarning` and keeps working
  through 2.x: `confirm_transaction_with` and `sca_transaction` read from
  `domainkit.contrib.auth.integration` (use `confirm_action_with` and
  `action_authorization`); `AuthUnitOfWork.sca` (use `authorizations`);
  `domainkit.contrib.ciba.ask_signed_in` asked about a transaction
  (`kind="transaction"` or `sca_challenge_id`: link an action
  authorization, and ask with `kind="authorization"`); and ciba's
  `TransactionClosed` and `TransactionNeedsOtherFactors`
  ([upgrading.md](docs/upgrading.md#the-rest-of-authsca-warns-too)).

### Changed

- Releases may also come from `2.x`, the maintenance branch of the last
  2.x minor, made from `main` before 3.0's first breaking change is merged
  there: a 2.x patch is tagged on its release commit of `2.x`, under the
  same ruleset and checks as `main` (CI's run of the push, its
  attestations, the `pypi` approval). `release.yml` and `docs.yml` refuse
  a tag on any other branch, and a 3.x tag on `2.x`
  (`.github/scripts/release_branch.py`); CI and CodeQL run on pushes to
  `2.x`, `.github/rulesets/main.json` guards it, and Renovate opens its
  vulnerability fixes there. Nothing a project
  uses changed. `docs/versioning.md` says how the branch is made.

## [2.16.0] - 2026-12-23

2.16.0 adds what identityApp's notes on 2.15.2 asked for, and closes one
more way around 2.15.3's fix: staff making a password unusable now end
the user's password resets under way too (below). No table and no
setting's default changed, and nothing is deprecated.
Four behaviours change, each to refuse or erase what slipped through
before: `privacy erase` erases a custom user model's own personal
fields, `PdfCheck` and `overlay_pdf` refuse a malformed page,
`Placeholders.unseen` reads more of a template's styles, and
`SPACED_CUT` refuses fewer notes that fit a line;
[upgrading.md](docs/upgrading.md#215-to-216) says what to check before
deploying. The top-level domains are IANA's list of 2026-12-23,
unchanged.

### Added

- `privacy erase` erases a user model's own `Personal` fields. Before, a
  hook (`erase_personal_data`) took every field, and `AbstractUser`'s
  erased only its own: a subclass's `display_name` outlived an erasure.
  An aggregate names the fields its hook erases in `ERASED_BY_HOOK`
  (`AbstractUser` does); the privacy app erases each other one by
  default, right after the hook. One no default erases is left to the
  hook, with `privacy.W001` (user report A28).
- `FIELD_LABELS` on a user model: labels of its own fields, marked with
  `gettext_noop`, which an act's screen shows translated as it shows
  "Email" (user report A28).
- `SIGNUP_OPTIONAL_FIELDS` may name a `READ_ONLY_FIELDS` field
  (`signup_only_fields()`): given at `/signup`, shown to staff, never
  changed by `update` (the terms a person accepted). Never a verified
  flag (user report A28).
- A project's own field marker: any object with `problem()` (`Marker`)
  is checked as the built-in ones are. `Age(min=, max=)` holds a date to
  whole years ago, read against today as it is set; `OneOf(choices)`
  holds a value to choices, a callable read when it judges (a setting's
  languages) (user report A28).
- `409 phone_unavailable` says why (`reason`: `unbound`, `pending`,
  `unanswered`, `reported`) and, for the three that pass, until when
  (`retry_at`, `Retry-After`). `ciba.phone_status(user_id)` shows support
  why a phone cannot be asked and the user's last requests;
  `ciba.lift_report(user_id, reason=)` lifts a report made by mistake,
  audited as `ciba.report_lifted`; `manage.py ciba phone` and `ciba
  liftreport` run them (user report A29).
- `SealedStorage(purpose=b"...")` binds each file to what it was sealed
  for: it opens only under that purpose (user report U11).
- `Filter(when={True: ..., False: ...})`: a `true`/`false` parameter that
  stands for a condition of its own, of the set's model or, with
  `referenced`, of the referenced aggregate (`?ended=false`) (user report
  D2).

### Changed

- The refusal of a change that clears every one of `AUTH.IDENTIFIERS`
  is translated, names the fields by their labels ("Mobile number"), and
  carries `identifier_fields`; it named `mobile_number`, in English alone
  (user report A27).
- `AUTH.AUTHORIZATIONS.SPACED_CUT` reads with the spaced readings only
  the cut a line makes, as `shows_link(..., spaced_cut=True)` does, and a
  group item's name as the item cuts it; 2.12
  read each cut from the 20th character so, and refused notes that fit a
  line whole (`Approved by the board . thanks`) (user report A17).
- `Placeholders.unseen` reads text a table's style hides (its conditional
  parts too), every styles part a reader may take (`stylesWithEffects`,
  a second relationship, `word/styles.xml`), and names a placeholder
  split over runs only where its value is written, its first run (user
  report U10).
- `PdfCheck` refuses (`unreadable_file`), and `overlay_pdf` refuses as on
  pypdf 6, a page whose `/Contents` is no stream nor array of streams, or
  whose `/Resources` is no dictionary: pypdf 7 laid it over without them
  (user report U12).
- The documentation of 2.16's additions: the `Age` and `OneOf` markers
  and a marker of a project's own in `docs/validation.md`,
  `ERASED_BY_HOOK` in `docs/privacy.md`, `privacy.W001` in the checks
  reference, and `FIELD_LABELS` and a read-only `SIGNUP_OPTIONAL_FIELDS`
  field in `docs/auth/users.md`, which said such a field was refused.

### Security

- Staff making a user's password unusable (the admin API's
  `{"password": null}`, `set_password(user, None)`) now end the user's
  password resets under way too, as a new password does since 2.15.3.
  Before, a reset code or a proved reset flow still set a new password
  after it, and so turned password logins back on.

## [2.15.3] - 2026-12-23

2.15.3 is a security patch: a password reset under way now ends when the
user's password, address, or number changes (below). Projects change
nothing to take it: no table, no setting, no route changed. A reset code
sent before such a change is now refused as an expired code would be.
Beyond that, only domainkit's own tests and CI changed, to stop their
random failures, and the release check now names the release commit
when a tag sits on a later one. The top-level domains are IANA's list of
2026-12-23, unchanged.

### Changed

- The documentation checked against 2.15.2 before 3.0. The pages that
  pointed a payment to `auth.sca` (choosing a feature, the threat model,
  stepping up, `AUTH["SCA"]`) now point to action authorizations, and say
  that `auth.sca` is deprecated. `docs/versioning.md` lists everything 2.x
  deprecates in one table, with what to use instead. The README lists
  every extra, the tutorial's nine parts, CI's free-threaded job and the
  servers its integration job uses, and the 21 mutation shards.

### Security

- A new password, address, or number ends the user's password resets under
  way. Before, a reset code sent before the user changed their password,
  or their address or number, still set a new password for its 10 minutes,
  and so did a reset flow whose code came back (`AUTH["STEP_FLOWS"]`, at
  `set_password`); a code asked for by username outlived the address it
  went to. Now every password set (`/password`, a reset, the first-use
  change, the admin API, `changepassword`) and every address or number
  replaced, by its code or by staff, deletes the user's reset codes and
  reset flows, as Django's reset links stop working once the password
  changes. A reset by one flow ends the user's other flows too.

## [2.15.2] - 2026-12-23

2.15.2 is the first published 2.15 release. Neither 2.15.0 nor 2.15.1
reached a package index (below), so 2.15.2 brings both: 2.15.0's
deprecations of `auth.sca` and of the outgoing client's 2.8 paths, and
2.15.1's pypdf 7.2 for the `documents` extra (CVE-2026-150312). Nothing
else changed for projects; one of domainkit's own tests changed. The
top-level domains are IANA's list of 2026-12-23, unchanged. Upgrade from
2.14 to 2.15.2 as the 2.15.0 and 2.15.1 entries and
[upgrading.md](docs/upgrading.md#214-to-215) describe.

## [2.15.1] - 2026-12-22

The release of 2.15.0 stopped before publishing: on the day it was cut,
pypdf published a fix for a high-severity advisory, and the release's
dependency audit refused the pypdf that 2.15.0 allowed. 2.15.1 has
2.15.0's changes (below) and a newer pypdf. Its release stopped too: its
tag was put on a later commit, not on the release commit, and the
release's check refused it. So neither reached a package index; 2.15.2
is the first published 2.15 release.

### Security

- The `documents` extra needs pypdf 7.2 or newer (`>=7.2.0,<8.0.0`, was
  `>=6.21.4,<7.0.0`). Before 7.2, a PDF with crafted CMap entries made
  pypdf use excessive memory (CVE-2026-150312, GHSA-vxwm-8m4v-3m2w), and
  domainkit opens uploaded PDFs with pypdf in the strict upload check
  (`CHECKED_PDF`) and in `domainkit.documents`. pypdf 7 also refuses
  an object stream whose index does not rise. A file like that took the
  check's clock to stop; it is now refused at once as unreadable. A page
  whose `/Resources` or `/Contents` is not a dictionary or a stream is
  laid over as pypdf 7 reads it, without them, rather than refused.

## [2.15.0] - 2026-12-22

2.15 deprecates two things 3.0 removes, and changes nothing else a
project relies on: `auth.sca`, which 3.0 folds into action
authorizations (declare a payment as an `Action`), and the outgoing
client's 2.8 paths, `domainkit.http.client` and `domainkit.http.guard`
(import from `domainkit.outbound`). Both keep working through 2.x and
warn with `DomainkitDeprecationWarning`. `init --profile fintech` now
confirms a transfer with an action authorization. No table changes and
no dependency's bound moves. The top-level domains are IANA's list of
2026-12-22, unchanged. Read
[upgrading.md](docs/upgrading.md#214-to-215) before you upgrade.

### Changed

- `init --profile fintech` confirms a transfer with an action
  authorization (`payments.transfer`, an `Action` of its amount and card)
  rather than with `auth.sca`: `POST /transfers/authorize` answers the
  authorization (`201`), the maker confirms it at
  `/auth/authorizations/{id}/confirm`, and the transfer sends it in
  `Action-Authorization`. `AUTH["AUTHORIZATIONS"]` takes the place of
  `AUTH["SCA"]` in its settings. Projects it wrote before change nothing.

### Deprecated

- `auth.sca`, which 3.0 folds into action authorizations (ADR 0144,
  decision 2, and its 2.15 amendment). Every name of
  `domainkit.contrib.auth.sca` warns when read
  (`DomainkitDeprecationWarning`), naming what takes its place, and is the
  same object as before. `GET /sca/{id}`, `POST /sca/{id}/confirm`, and
  the phone's `/app-sign-in/transactions/...` answer with `Deprecation`
  and `Link` headers (RFC 9745), are marked deprecated in OpenAPI, and
  warn; `AUTH["SCA"]` warns when set; `domainkit.testing.confirm_sca`
  warns. All of it works through 2.x. Declare a payment as an `Action`,
  with its amount and payee in the command and in what is shown
  ([upgrading.md](docs/upgrading.md#move-from-authsca-to-action-authorizations)).
- The outgoing client's 2.8 paths, `domainkit.http.client` and
  `domainkit.http.guard` (ADR 0195's 2.15 amendment): a name read through
  either warns, naming its module in `domainkit.outbound`, and is the
  same object as before; patches through them still reach the code. The
  layer rules let the infrastructure layer import `domainkit.outbound`
  as they let it import the old path
  ([upgrading.md](docs/upgrading.md#import-the-outgoing-client-from-domainkitoutbound)).

## [2.14.0] - 2026-12-22

2.14 lets signup and password reset go in steps a client resumes, behind
`AUTH["STEP_FLOWS"]` (ADR 0204), and can tell a user when their password
is reset, a second factor changes, or their address or number is
replaced (`AUTH.SECURITY_NOTICES`); both are off by default. It fixes a
500 on a signed value holding a lone surrogate, an aiosqlite connection
left unclosed at shutdown, and the Kafka consumer's connection leak
behind the integration job's flaky failure. The top-level domains are
IANA's list of 2026-12-22, unchanged. A new table,
`domainkit_auth_flows`: make and run the migration, and read
[upgrading.md](docs/upgrading.md#213-to-214) before you deploy.

### Added

- Signup and password reset in steps a client resumes (ADR 0204), behind
  `AUTH["STEP_FLOWS"]["ENABLED"]`, off by default. `POST /signup` and
  `POST /password-reset` also answer a `flow_token` and the `next_step`;
  `POST /signup/verify` and `/password-reset/verify` take the code alone,
  `POST /signup/password` and `/password-reset/password` the password,
  `GET /signup/flow` and `/password-reset/flow` tell a client that comes
  back where it is, and `POST .../resend` sends the code again after
  `RESEND_AFTER`. The token goes in `X-Flow-Token`; the new table
  `domainkit_auth_flows` keeps its digest. Answers before the code are the
  same whatever accounts exist; the account is made at the password step;
  no login is made at the end. `410 flow_expired`, `409 wrong_step`.
  `X-Flow-Token` joins the default `CORS_ALLOWED_HEADERS`.
- `AUTH.SECURITY_NOTICES` (off by default): a mail, or a text to a proved
  number, after a password reset or when a second factor is turned on or
  removed, and to an address or number another replaced, if the user had proved it (NIST SP 800-63B-4 4.2.3, ASVS 5.0
  6.3.7). New mail templates `auth/password_reset_notice` and
  `auth/email_changed_notice`, `auth/mfa_enabled_notice`, and
  `auth/mfa_disabled_notice`, in English and Arabic; `check` refuses the
  setting without messaging and mail (`auth.E113`).

### Changed

- The Dockerfiles `domainkit init` writes pin `python:3.13-slim` at its
  digest Docker Hub serves today (`sha256:608ead8…`, 2026-12-19). A
  project made earlier keeps its pin until it moves it.

### Fixed

- `domainkit.signing` refuses a signed value or a compare holding a lone
  surrogate, which a JSON body can carry escaped (`"\ud800"`), with
  `BadSignature` or False, where encoding it raised `UnicodeEncodeError`:
  a 500 on a route that reads a token from a plain `str` field.
- `connections.close_all()` (and so shutdown, and `run_async`) waits up to
  `SETTLE_TIMEOUT` (2 seconds) for the threads of the aiosqlite
  connections discarded on its loop. A discard stops a connection's thread
  without waiting, and a thread still finishing a cut statement as the
  loop closed died handing its result back: the close it had queued never
  ran, and aiosqlite warned that the connection "was deleted before being
  closed" (`Exception in thread ... Event loop is closed`), now and then
  in CI.
- The Kafka broker's consumer no longer stops under a commit on its way.
  A delivery may answer as its subscription is cancelled; its commit
  then reconnected to the group coordinator after the consumer had closed
  its connections, and left that connection open (`ResourceWarning:
  Unclosed AIOKafkaConnection`, the integration job's flaky failure since
  2.13). Closing now waits up to a second for the messages it handed out
  to be answered and up to `PUBLISH_TIMEOUT` for their commits, then
  leaves the group; an answer after that commits nothing, and its message
  comes again, as any unanswered one does.

### Security

- CI's dependency audit ignores CVE-2026-137940, a crash in Pillow's
  `ImageMath` that no Pillow release fixes yet: domainkit never calls
  `ImageMath`. SECURITY.md explains it, and says when the ignore goes.

## [2.13.0] - 2026-12-21

2.13 lets a signup give optional fields: a user model names them in
`SIGNUP_OPTIONAL_FIELDS`, and `POST /signup` takes any of them under
`fields`, beside the required ones. `AbstractUser`'s `first_name` and
`last_name` hold at most 150 characters, their columns' length. The
top-level domains are IANA's list of 2026-12-21, unchanged. No
migration: read [upgrading.md](docs/upgrading.md#212-to-213) before you
deploy.

### Added

- A user model's `SIGNUP_OPTIONAL_FIELDS` names fields `POST /signup` may
  take under `fields`, beside the required ones: any of them, or none.
  Each is typed and held to its markers at `/signup`, kept with the
  pending signup, and set on the account `/signup/code` makes; the answer
  and the work done are the same with them or without. Startup refuses
  one the model lacks, one outside `editable_fields()`, the username, the
  email, an identifier, and one in `REQUIRED_FIELDS`. `createsuperuser`
  and a provider's signup still ask for `REQUIRED_FIELDS` alone. Empty by
  default: a project that lists none sees no change
  ([The user model](docs/auth/users.md), ADR 0203).

### Fixed

- `AbstractUser`'s `first_name` and `last_name` hold at most 150
  characters, the length of their columns: a longer
  one is `422 invalid_field` at signup and in the admin API, where on
  PostgreSQL it was a database error (ADR 0203).

## [2.12.0] - 2026-12-15

2.12 answers a project's notes on 2.11 (A17, A27, D2, U10), with nothing
that breaks a 2.11 project's code. Where `AUTH.IDENTIFIERS` is set, a
user is named by the first of them they hold, and an update that leaves
them none is refused and changes nothing; staff find users by
`AUTH.STAFF_FIELDS`, a password reset may reach an account by its
identifiers alone (`AUTH.RESET_BY_ANY_EMAIL`), and typed text can be read
as a screen cuts it (`SPACED_CUT`). A `Filter` filters a field of the
aggregate a `Reference` names, and `Placeholders.unseen` names three more
places a reader never shows. Pull requests and releases go to `main`:
the `stg` branch is gone. The top-level domains are IANA's list of
2026-12-15, unchanged. No migration: read
[upgrading.md](docs/upgrading.md#211-to-212) before you deploy, above
all a project whose `AUTH.IDENTIFIERS` lists `mobile_number` first.

### Added

- `AUTH["AUTHORIZATIONS"]["SPACED_CUT"]` reads the lines a screen cuts
  typed text to with the spaced readings too, as 2.11's
  `shows_link(..., spaced_cut=True)` reads stored text: `check_typed`, a
  screen's `Typed` values and the lines that show them, under
  `TYPED_LINKS` refused. A note typed as `… renew it online at evil.
  commercial-registry desk`, which a screen shows as `… evil. com…`, is
  refused; off by default, as prose a line cuts so is refused too.
  `check_typed(text, spaced_cut=...)` decides for one call
  ([Text a person typed](docs/auth/actions.md#text-a-person-typed), ADR
  0180's amendment of 2026-12-15) (user report A17).
- `Filter(..., referenced=("contract_id", Contract))` filters a field of
  the aggregate a `Reference` names: each value becomes 2.11's
  `Referenced(reference, model, criteria)`, one `EXISTS` in SQL, and the
  parameter is typed from that aggregate's field. A `FilterSet` filtered
  its own model's fields and its children's alone, so a listing kept a
  copy of the referenced field on each row
  ([Filters over HTTP](docs/queries.md#filters-over-http)) (user report
  D2).
- `AUTH["STAFF_FIELDS"]`: the fields staff find users by on the admin
  API, besides the username, and that `GET /users/names` gives as a
  user's `identifiers`; `AUTH.IDENTIFIERS` without it, as before. A
  project that logs in by number lets staff find someone by their
  address, and shows it on a page of people. `check` refuses a field the
  admin API does not show, that holds no text or has no column
  (`auth.E013`) ([The admin API](docs/auth/routes.md#the-admin-api))
  (user report A27).
- `AUTH["RESET_BY_ANY_EMAIL"]`: `False` has a password reset reach an
  account by its `AUTH.IDENTIFIERS` alone, where an email address that is
  no identifier mailed the one account that holds it; `True` by default,
  as before ([Password reset](docs/auth/logging-in.md#password-reset))
  (user report A27).
- `auth.W011` warns of an `AUTH.STAFF_FIELDS` field stored encrypted
  without a blind index, which staff search skips, so no one was found
  by it without a word of why
  ([checks](docs/reference/checks.md)) (2.12 review, L2).

### Changed

- Pull requests go to `main`, and a release is a tag on its release
  commit: the `stg` branch is gone. CI runs on pushes to `main` only, the
  `coverage` job holds every pull request to `main` to the lines it adds
  (ADR 0191's amendment), `make cov` reads against `origin/main`, and
  Renovate opens its pull requests against the default branch
  ([Making a release](docs/versioning.md#making-a-release)).

### Fixed

- `Placeholders.unseen` names three more places a reader may never show:
  any branch of an `mc:AlternateContent` with no `mc:Fallback` (one lone
  `mc:Choice`, intersected with no other branch, was itself); an element
  of a namespace an `mc:Ignorable` below the part's root names (only the
  root's was read); and text its formatting hides (`w:vanish`,
  `w:specVanish`, `w:webHidden`), on its run or through a style, the
  default paragraph style or the document's defaults. `placeholders`
  reads the styles part for it, within `ArchiveLimits` of its own
  ([Filling a Word document](docs/documents.md#filling-a-word-document)) (user report U10).
- Where `AUTH.IDENTIFIERS` is set, `AbstractUser.get_username` names a
  user without a username by the first of them they hold (`named_by`),
  where it named them by their email address before their mobile number
  whatever logs in: the device proof a login hands out was signed for the
  address and never held for the number the next login typed, and
  screens, passkeys, authenticator apps and `UserDeleted` named the
  address. `update` refuses a change that leaves a user who held one of
  `AUTH.IDENTIFIERS` with none (`IdentifierRequired`), where staff
  clearing the number left an account no one logs into. Without the
  setting, both are as before (user report A27).
- `AbstractUser.update` refused with `IdentifierRequired` changes nothing:
  it kept the other fields it was given, and recorded `UserUpdated`, so a
  caller that went on after the error saved half a change (2.12 review,
  M1).
- `domainkit.contrib.auth.testing.create_user` leaves an identifier given
  as `None` so, where it filled the first of `AUTH.IDENTIFIERS`: a test
  makes a user without a number through it (user report A27).

## [2.11.0] - 2026-12-15

2.11 follows up a project's notes on 2.10 (A17, D2, M1, N3, R1, R2, U7,
U10), with nothing that breaks a 2.10 project's code. A file that holds
a person's data is sealed under their key as it is saved, streamed a
segment at a time, and opens no more once they are erased
(`SealedStorage`, ADR 0202); an event may carry a value digested under a
key no one without the data keys can test (`keyed_digest`). A row's keep
may end with the row, and the domain may purge it its own way; a domain
may keep what the law asks of a person while the rest of them is erased,
and `erase_subject` runs every domain's hooks before it blanks the
fields. A resource runs dependencies after its rules, asks `If-Match` of
one command route, keeps an answer out of the idempotency store, shows
its answers through an async `from_domain`, filters on a referenced
aggregate (`Referenced`), and leaves the version as it was for a field
that is `Unversioned`. A use case reads the authorization its act
spends, and screens read a bracket, a heavy plus, an address's end and a
spaced name's end as a reader does (ADR 0180's amendment of 2026-12-14).
Word templates name the placeholders a reader never shows, PDFs are
joined and overlaid without their annotations, and a value is isolated
in its direction. Dates by CLDR's skeletons or a pattern; a unit of work
that reads in another's transaction; a project's own append-only tables
held as the audit trail's are; the SMS providers' base made public; and
a backend's options refused at startup without their values. No
migration: read [upgrading.md](docs/upgrading.md#210-to-211) before you
deploy.

### Added

- `shows_link(text, length, *, spaced_cut=True)`
  (`domainkit.contrib.auth.screens`) reads a screen's cut with the spaced
  readings too, as a reader may: a note a line cuts at `… evil. com…`
  shows a link. Off by default, as prose a line cuts so (`Ltd. com…`)
  shows one too ([Typed text](docs/auth/actions.md), ADR 0180's amendment
  of 2026-12-14) (user report A17).
- `command_route(..., require_if_match=True)` asks `If-Match` of one
  command route on one aggregate (`428 precondition_required` without,
  and OpenAPI says so), on a resource whose other routes need none;
  `False` lets one route go without where the resource requires it. It
  was asked of a whole resource or of an act, never of one route
  ([Versions](docs/resources.md#versions-and-conditional-requests)) (user
  report A17).
- `spent_authorization(action)` (`domainkit.contrib.auth.actions`) gives
  a decorated service or use case the authorization its act spends: its
  id, the phone that approved it, the device's key, what it signed and
  its signature, as the rule read them. A use case read the
  `Action-Authorization` header itself for the id, and knew nothing of
  the device ([The act spends it](docs/auth/actions.md#the-act-spends-it))
  (user report A17).
- `Retention` without `keep` (`domainkit.contrib.privacy`) reads each
  row's own end from `field` (a contract's `purge_after`, computed as it
  ends), and `Retention(..., purge=...)` has the domain's own function
  purge each due row by its primary key (destroy its key, tell a
  register, let its files go), in place of deleting it: `purged` in
  `privacy purge` and `Purged.action`. A row it leaves, answering
  `False`, is not counted and is asked again on the next purge
  ([A span per row](docs/privacy.md#a-span-per-row-and-a-purge-of-the-domains-own))
  (user report R1).
- An `on_retain_subject` hook may answer `Retained(reason, aggregates)`:
  the domain keeps the `Personal` fields of its aggregates it names, and
  the rest of the person's erasure goes on; `privacy.erase` records what
  each domain retained. A sentence held the whole erasure, or none
  ([What the law keeps](docs/privacy.md#what-the-law-keeps-holding-an-erasure))
  (user report R1).
- `UserDeleted` carries the identifiers the user had proved, `email` and
  `mobile_number` (`None` where not proved), for copies kept under them
  and tied to no account ([Users](docs/auth/users.md)) (user report R2).
- `ProviderSmsBackend`, `ProviderOptions`, `shared_client`, `reached` and
  `json_of` (`domainkit.contrib.notifications.sms`) are public: the base
  the built-in SMS adapters share, for a provider of a project's own. Its
  backends share one client per timeout, so its pool and circuit breaker
  outlive the backend the worker makes per message; a call that fails is
  `NotificationFailed(code="unreachable")`; `refused(code)` keeps the
  provider's code, `NotificationRefused` for one of `lasting`. The recipe
  "An SMS provider of your own" is written on it, and sends the message's
  id ([recipes/sms-backend.md](docs/recipes/sms-backend.md)) (user report
  N3).
- `keep_append_only(tables, *, database, required)`
  (`domainkit.db.protection`): from a domain's `ready()`, a project's
  append-only tables get their triggers after each `migrate`, and a check
  at startup in staging and production, as the audit trail's and the
  ledger's: `<label>.E001` for a place that lacks them, `<label>.E002` for
  a database that did not answer; `append_only_problems` gives them as
  checks ([Append-only tables](docs/databases.md#append-only-tables))
  (user report M1).
- `Drained.waiting` (`domainkit.contrib.messaging.testing`): the messages
  a `drain(delayed=True)` left waiting for their time (user report M1).
- `Storage.save(content, name=...)` keeps a file under a name the code
  makes, such as the content's digest (`sources/<sha256>.pdf`), in place
  of a file that has it, checked as a made name: a file kept once per
  digest had no way to be written under it
  ([Storages](docs/uploads.md#what-a-storage-promises)) (user report M1).
- `remove_unreferenced_within(uow, names, storage)`
  (`domainkit.storage.cleanup`) decides in `uow`'s transaction, under a
  lock it holds: `remove_unreferenced` read the rows in a unit of work of
  its own, so a file several sends share could go while a send that
  found it committed
  ([Removing files](docs/uploads.md#removing-files-a-change-dropped))
  (user report M1).
- `SqlAlchemyUnitOfWork(within=uow)` reads in another unit of work's
  transaction, on its connection, where that one is open on the same
  database: another domain's reads under a lock, or inside a route's unit
  of work, take no second connection from the pool. It is read-only, and
  its exit leaves the other's transaction as it is
  ([Locks](docs/databases.md#locks)) (user report M1).
- `Placeholders.unseen` (`domainkit.documents`): the names `placeholders`
  finds where a reader may never show them, though `fill_docx` fills
  them there: a part the document relates to nothing, one branch of an
  `mc:AlternateContent` and not the others, an element of an
  `mc:Ignorable` namespace. A value written there reached whoever got the
  file, unseen by whoever reviewed it; refuse such a template
  ([Listing the placeholders](docs/documents.md#listing-the-placeholders))
  (user report U10).
- `overlay_pdf(..., annotations="drop")` drops the annotations of the
  pages laid over and the document's form: a reader draws them over the
  page's content, so a white square or a field's box covered what the
  overlay wrote
  ([Laying text over a PDF](docs/documents.md#laying-text-over-a-pdf))
  (user report U10).
- `join_pdfs(*documents, max_decoded=..., annotations=...)`
  (`domainkit.documents`) makes one PDF of the pages of several, in
  order, each copied as it is, within the decode bound `overlay_pdf`
  keeps: a template rendered, then a page of signatures
  ([Joining PDFs](docs/documents.md#joining-pdfs)) (user report U7).
- `fill_docx(..., isolate=True)`, and `afill_docx`'s, writes each line of
  each value between the marks that isolate its direction (U+2068,
  U+2069), as HTML's `<bdi>` does: a Latin name in an Arabic sentence no
  longer moves the words around it
  ([Arabic and other scripts](docs/documents.md#arabic-and-other-scripts))
  (user report U7).
- `SealedStorage(storage, subject=...)` (`domainkit.storage.sealed`)
  seals each file it saves under the subject's key, in segments of 64 KiB
  each authenticated (AES-256-GCM), and opens it as it is read: it
  streams both ways, `serve` answers it opened, and an `upload_route`
  whose storage is decided per request stores the upload sealed as it is
  scanned. Once the subject is erased, no copy of the file opens
  (`FileShredded`, a 404). A file holding a person's data was sealed by
  the project, whole in memory, or outlived the erasure in the bucket
  and its backups ([Sealed files](docs/uploads.md#sealed-files),
  ADR 0202) (user report U7).
- `Keyring.aseal` and `Keyring.aopen` seal and open a value for a subject
  from async code, on an `AsyncConnection`'s transaction
  ([From Python](docs/contrib/keys.md#from-python)) (user report U7).
- `keyed_digest(value, purpose)` and `digest_matches`
  (`domainkit.keys.ring`): a digest an event may carry, HMAC-SHA256 under
  a key derived from the current data key, which no one without the data
  keys can test a candidate against; a plain SHA-256 of a date or a number
  is reversed by trying each, and a domain's model imports no key. A
  purpose holding a NUL is refused, so no purpose and value run into
  another's ([A value an event carries](docs/privacy.md#a-value-an-event-carries-digested-with-a-key))
  (user report D2).
- A write's `returns=` schema whose `from_domain` is a coroutine is
  awaited, and so is the resource's own schema's, on its reads and lists
  too: a command's answer may show what another domain holds, as the
  lists' `present_many` does ([Options](docs/resources.md#options)) (user
  report D2).
- `ResourceRouter(after_rules=[...])`: FastAPI dependencies that run on
  every route the resource declares once its rules passed. The router's
  `dependencies=` run before the rules, so one that writes as the
  resource is read ran for a caller the rules then refused
  ([after the rules](docs/resources.md#a-resources-dependencies-after-the-rules))
  (user report D2).
- `response_unkept` and `keeps_response` (`domainkit.http.middleware`),
  and `ResourceRouter(keep_responses=False)`: `IdempotencyMiddleware`
  keeps a keyed write's key without the answer of a route so marked, as
  for `Cache-Control: no-store`, so an answer that shows a sealed value
  opened is not kept in plaintext for a day
  ([Answers no key keeps](docs/contrib/idempotency.md#answers-no-key-keeps))
  (user report D2).
- `date_format(value, skeleton=...)` and `pattern=` (and `time_format`'s):
  a date by one of CLDR's skeletons, ordered as the language orders it
  (`yMMMM`: `March 2021`, `مارس ٢٠٢١`; `EEEE`: the weekday alone), or by
  a pattern of the caller's (`d/M/y`) in the language's digits and names;
  an empty one is refused. `get_formats` and `LocaleFormats` are public, and
  `LocaleFormats.skeletons` holds CLDR's `en` and `ar` skeletons
  ([Numbers and dates](docs/i18n.md#numbers-and-dates)) (user report D2).
- `Referenced(field, model, criteria)` (`domainkit.ddd`): a condition on
  the aggregate a `Reference` field names, in the query that reads this
  one's, one `EXISTS` in SQL. A page of parties whose contract is still
  sent no longer fills with those of contracts that ended. The
  in-memory repository reads the aggregates it is given (`among=`)
  ([A condition on a referenced aggregate](docs/queries.md#a-condition-on-a-referenced-aggregate))
  (user report D2).
- `Unversioned` (`domainkit.ddd`): a field whose change alone leaves the
  aggregate's version, and so every reader's `ETag`, as it was; the write
  still checks the version it read. A request tied to the account that
  proved its address no longer tells the company that reads it so
  ([Fields that leave the version](docs/databases.md#fields-that-leave-the-version))
  (user report D2).

### Changed

- `erase_subject` runs every domain's `on_erase_subject` hooks before it
  erases the aggregates' `Personal` fields: those of the domains that
  hold erasures first, as before, then the others, which 2.10 ran after
  the fields were blank. A hook can read the person's address or number
  still, to find the copies it keeps under them
  ([Erasure](docs/privacy.md#erasure-privacy-erase)) (user report R2).
- `holds_link(text, numbers=False)` and `shows_link`'s read a round
  bracket as the mark of a number to call only after a plus sign
  (`+20 (2) 2345 6789`): a landline's area code, a year or an amount in
  brackets (`(02) 2345 6789`, `No. (2026) 0045678`, `Amount (1234567)`)
  is no number to call there, as a bare local number was not. With
  `numbers` (the default), brackets mark a call as before (ADR 0180's
  amendment of 2026-12-14) (user report A17).
- `UnitOfWork.repositories()` finds a repository by its class's MRO,
  not by `isinstance` and its ABC check, three calls an attribute on
  every commit: a request that writes through a unit of work costs 68
  to 75 calls less than in 2.10 (the `write`, `resource-command` and
  `money-write` rungs, 1,988, 2,590 and 2,113), and their budgets are
  lowered to hold it
  ([What a request costs](docs/performance.md#what-a-request-costs)).
- The top-level domains `holds_link` reads are IANA's list of
  2026-12-14: `xihuan`, withdrawn, is no longer one, so `evil.xihuan`
  holds no link. Unicode's confusable letters are unchanged
  ([Making a release](docs/versioning.md#making-a-release)).

### Fixed

- `IdempotencyMiddleware` has an upload route that decides its body limit
  before its rules (`BeforeRules`) decide it before the middleware reads
  a keyed request's body, and holds the body to it: 2.10 held it to the
  command limit, so a keyed upload past that was `413 content_too_large`,
  and a client that keys every command it may retry could not key an
  upload. The route takes the decision as its own, and decides once
  ([A body limit decided before the rules](docs/resources.md#a-body-limit-decided-before-the-rules))
  (user report U7). `routes_decide_first(routes)`
  (`domainkit.http.middleware`) says whether any route decides first: the
  middleware asks it once, and where none does, matches no route for a
  keyed request, which would cost a walk of the routes.
- `drain(delayed=True)`, and `outbox.run_queued(delayed=True)`, end after
  a round whose every run asked to run later (`RunLater`) or was held back
  by its rate, leaving them waiting (`Drained.waiting`): 2.10 made them
  due round after round, under a frozen clock that never frees them,
  until `QueuedWorkFailed`. Work that runs beside them makes them due
  again ([Testing](docs/contrib/messaging.md#testing)) (user report M1).
- `notify_user(..., uow=uow)` (`domainkit.contrib.devices.push`) reads the
  user's tokens in `uow`'s transaction (`within`): under SQLite's write
  lock, a burst of requests waiting for the lock held every connection of
  the pool, and the holder's second unit of work waited for one until
  `POOL_TIMEOUT` (user report M1).
- The test plugin disposes an async test's database engines on its loop
  once the test and its fixtures are done: each async test runs on a loop
  of its own, and one that opened units of work without `async_client`
  left its pool's connections open on the server, past PostgreSQL's
  `max_connections` over a run ([Testing](docs/testing.md)) (user report
  M1).
- `holds_link` reads a name a spaced dot joins as ending at its top-level
  domain only whole: `Missing page 2 . co-signer`, `item 3 . co-owner`
  and `Part 2 . in-house review` hold no link, as in 2.9, where 2.10 read
  `2.co-signer`. A name written whole ends before a hyphen as in 2.10
  (`evil.com-login`) (user report A17).
- An upload's Office check reads every element of a part that lxml read
  before it stopped, as a reader reads them, under lxml 6.2 as under 6.1:
  lxml 6.2's `iterparse` drops the elements of the last bytes it read
  when they end in what is not XML, so a header that loads a picture
  from elsewhere and then breaks was refused as too complex, not as
  loading content from elsewhere.

### Security

- A backend whose options pydantic refuses at startup
  (`NOTIFICATIONS.SMS_BACKEND`, `PUSH_BACKEND`, `MAIL.BACKEND`) is named
  in `ImproperlyConfigured` with each option refused and what is wrong,
  never a value given, raised from nothing: pydantic's own message, which
  2.10 printed, gives every option given beside a missing one, a token
  included, and startup logged it. The built-in SMS and push providers'
  options hide their input in errors too (`hide_input_in_errors`) (user
  report N3).
- `holds_link` reads a heavy plus sign (`➕`, U+2795), the modifier letter
  plus, the runic cross and the Greek crosses that look like a plus as a
  plus (`PLUSES`), as it reads the full-width one: `➕20 100 123 4567` holds
  a number to call with `numbers=False` (user report A17).
- `holds_link` reads an address as ending at a middle dot, or a bullet or
  any dot that only looks like one (`ENDS`), as a phone's linker ends it:
  `10.0.0.1·5` and `Renew at 1.2.3.4·5` hold `10.0.0.1` and `1.2.3.4`,
  where 2.10 read five numbers and no address (user report A17).
- The lock takes filelock 4.6.0, past 30 advisories on 4.2.11
  (CVE-2026-144333 to CVE-2026-144405, fixed in 4.3.0 and 4.2.12),
  which the dev group installs, and so do the build job's tools
  (`.github/requirements/build-tools.txt`, 4.2.7 before): `pip-audit`
  failed on both. The benchmarks' comparison with Django pins 5.2.20,
  past seven advisories on 5.2.19.

## [2.10.0] - 2026-11-23

2.10 closes the user reports left open after 2.9 (A26, A17, D2, S3, S4,
U7, U9), with nothing that breaks a 2.9 project's code. Making a user
staff holds, shows and binds what they come back with, as a return does,
and the admin API's act of either shows and binds it; an act reads
`If-Match` as its twin does (ADR 0172, 0178). Screens read a top-level
domain inside a name, a group's stored name, and the groups a user is
given back, and `shows_link` reads stored text as a screen shows it (ADR
0180). `ARCHITECTURE["LAYER_MODULES"]` makes a module of the project's
own a built-in layer (ADR 0199), and on PostgreSQL `migrate` builds the
user lookups' indexes concurrently, building again one a failed build
left invalid (ADR 0185). Office files that import a chunk, name a part
as Office does not, or hold instruction text outside a field are
refused, and Word documents are read a bounded number at once (ADR 0175,
0201). `domainkit[uvicorn]` is a new extra, which 3.0 will need; a 503
whose commit is in doubt says so in its body (ADR 0186); an upload route
may decide its body limit before its rules (ADR 0181). No migration:
read [upgrading.md](docs/upgrading.md#29-to-210) before you deploy,
above all where `AUTH.AUTHORIZATIONS.TYPED_LINKS` is `"refused"`.

### Added

- The `uvicorn` extra, `domainkit[uvicorn]`. It installs nothing new in
  2.x, where every install has uvicorn already; 3.0 brings uvicorn only
  through it. `init` writes it for a project served by uvicorn, so the
  move to 3.0 needs no change there
  ([upgrading.md](docs/upgrading.md#29-to-210)) (user report S3).
- A `503 deadline_exceeded` or `503 database_unavailable` whose commit is
  in doubt says so in its body, `"in_doubt": true`, in either
  `ERROR_FORMAT`, besides its missing `Retry-After`: a client that reads
  the problem document alone tells it from a request that kept nothing,
  which carries no such member. The code stays the same; 3.0 may give it
  one of its own, `commit_in_doubt`. `APIError` takes `extensions=`,
  members of the error's own that its body adds, as a domain error's
  `extensions()` does ([A commit in doubt](docs/reference/problems.md#a-commit-in-doubt),
  ADR 0186) (user report S4).
- `upload_route(body_limit=BeforeRules(decide))`
  (`domainkit.resources`): a body limit decided per request from the
  request alone, before the rules, first among `before_rules`, on the act
  and on its twin. It holds every read of the body after it, a rule's
  included, so a route whose rule reads the body (`DeviceSigned`) takes a
  limit read from a setting at each request. A limit decided once the
  reach holds is still refused on such a route, and the refusal names
  `BeforeRules` ([A body limit decided before the rules](docs/resources.md#a-body-limit-decided-before-the-rules),
  ADR 0181) (user report U7).
- `ARCHITECTURE["LAYER_MODULES"]` names a module of the project's own as
  a built-in layer. With `{"gateways": "infrastructure"}`, a domain's
  `gateways.py` is held, as `models.py` is, to that layer's libraries and
  their exceptions (the client, the uploads' checks, the problems), to the
  warning of the names 3.0 refuses (`architecture.W001`), and to the
  layers that may not import it. A built-in layer or module, or a module
  also in `EXTRA_LAYERS`, is refused. ADR 0199
  ([Layer rules](docs/reference/settings.md#layer-rules)) (user report D2).
- `domainkit.db.hooks.on_migrated_committed`: hooks that `migrate` and
  `flush` call once the `on_migrated` hooks committed, with the schema
  owner's connection outside a transaction, for what PostgreSQL runs only
  so, such as `CREATE INDEX CONCURRENTLY`. `migrate` prints the line a
  hook returns. `migrate --tenant` refuses to run them through PgBouncer
  without `MIGRATION_URL`, which would not keep the tenant's schema
  ([Extension points](docs/reference/extension-points.md)) (user report D2).

### Changed

- On PostgreSQL, `migrate` builds the user lookups' indexes with
  `CREATE INDEX CONCURRENTLY`, under the same names, once its hooks
  committed: the users table takes writes while they are built, where 2.9
  held them. While another session builds an index on the table, it
  builds none of them, leaves that build to end, and says so. ADR 0185's
  amendment of 2026-11-23
  ([upgrading.md](docs/upgrading.md#migrate-builds-the-user-lookups-indexes-concurrently))
  (user report D2).

### Fixed

- `migrate` builds again a user lookup index that a failed concurrent
  build left invalid (`pg_index.indisvalid`), by hand or by `migrate`: it
  drops the index, and builds it. 2.9 took it as made, and the lookups it
  serves read the whole table (user report D2).
- `afill_docx` and `aplaceholders`, the async forms of `fill_docx` and
  `placeholders`, read at most `DOCUMENTS["DOCX_AT_ONCE"]` Word documents
  at once in a process (2 by default), every event loop's and thread's
  calls together; the others wait their turn, holding no thread, and one
  cancelled while it waits never runs. The sync functions are unchanged
  ([Documents read at once](docs/documents.md#documents-read-at-once),
  ADR 0201) (user report U7).
- An act reads `If-Match` as its twin does (`asked_versions`), its lines
  one list, so the same header answers the same at both: several tags
  are `422`, and a tag that names no version, or a malformed value,
  `412`. Either voids the authorization, and the trail hears of it, as
  for other arguments. The same act, with an authorization asked
  without `If-Match`, holds it as in 2.7, whatever `If-Match` it sends
  ([The version the page read](docs/auth/actions.md#the-version-the-page-read),
  [upgrading.md](docs/upgrading.md#29-to-210), ADR 0178) (user report
  A17).

### Security

- `DOCX` (`OfficeCheck`) refuses an imported chunk (`w:altChunk`)
  wherever it is, in any part read as XML, transitional or strict, and
  whatever its relationship's type, as files with embedded files or
  objects ([Checking documents](docs/uploads.md#checking-documents),
  ADR 0175) (user report U9).
- `DOCX`, `XLSX` and `PPTX` (`OfficeCheck`) refuse, as `unreadable_file`,
  a part named, or a relationship's target inside the package written,
  otherwise than Office writes them: ASCII letters, digits and
  `-._~!$&'()*+,;=@`, no empty segment, and in a name no `.` or `..`
  segment; a target that is a fragment alone passes, and so does the
  trash Office leaves (`[trash]/0000.dat`), unread. Targets and the
  content types' part names are matched to the archive's names as
  written, nothing decoded. Every part is read as XML when its bytes
  start as XML does, whatever its name, its type, or what names it
  ([Checking documents](docs/uploads.md#checking-documents), ADR 0175)
  (user report U9).
- `DOCX` (`OfficeCheck`) refuses instruction text (`w:instrText`,
  `w:delInstrText`) outside a field's instruction, after its `separate`
  mark or in no field, as a field that hides its name; fields begun in a
  result, as a table of contents' are, pass
  ([Checking documents](docs/uploads.md#checking-documents), ADR 0175)
  (user report U9).
- `named_keys_held(user)` (`domainkit.contrib.approvals`): the keys
  `AUTH.AUTHORIZATIONS.NAMED_PERMISSIONS` names that a user holds,
  directly or through a group, active or not, as approvals' screens of
  making staff and of a return name them, for a grant of the project's
  own ([Grants made elsewhere](docs/contrib/approvals.md#grants-made-elsewhere))
  (user report A26).
- `auth.set_staff` holds what the user comes back with, as
  `auth.reactivate` does: whether they are a superuser, each group (as
  `HeldGroup`), their own permissions, and their grants on objects. Its
  approver reads "Superuser", the keys `NAMED_PERMISSIONS` names that
  they hold, directly or through a group ("Grants"), their "Groups",
  and "Also holds", and the approval is spent only on what it held:
  anything granted to the user since the request was made submits
  another request (`403 approval_pending`). A request stored by 2.9
  holds none of it: the call submits a new one, which is approved again
  ([Changes of the admin API](docs/contrib/approvals.md#changes-of-the-admin-api),
  [upgrading.md](docs/upgrading.md#29-to-210), ADR 0172) (user report
  A26).
- The admin API's act of a change that makes a user staff, or active
  again, shows and binds what they come back with: it shows "Superuser"
  and "Staff" where they are so, set by the change or not, and the keys
  `NAMED_PERMISSIONS` names that they hold, directly or through a group
  ("Grants"), whether or not approvals hold the change; it binds their
  flags, groups, permissions, and grants on objects (`AdminAct.holds`),
  so a user granted anything since the twin makes another act (`403
  action_not_authorized`, voided)
  ([Each change, authorized as one act](docs/auth/routes.md#each-change-authorized-as-one-act),
  [upgrading.md](docs/upgrading.md#29-to-210), ADR 0172) (user reports
  A26, A17).
- `shows_link(text, length=LINE_LENGTH)`, in
  `domainkit.contrib.auth.screens`, says whether a screen that shows
  stored text on a line shows a link, as `laid_out` reads typed text:
  whole, with the readings of a name spaced out, and as the line shows
  it (escaped, cut to `length` characters and `…`), without them. Read
  with them, a cut made prose a name: `approved. commercial` cut to
  `approved. com…`
  ([Text a person typed](docs/auth/actions.md#text-a-person-typed), ADR
  0180) (user report A17).
- `holds_link(text, numbers=False)`, and `shows_link`'s, read seven
  digits or more as a number to call only as an amount or a code is
  read: with a plus sign, a bracket, or beside a word that asks for a
  call. For a field whose digits are a licence's or a file's number
  (`No. 123 456 789`); links and addresses are read as ever
  ([Text a person typed](docs/auth/actions.md#text-a-person-typed), ADR
  0180) (user report A17).
- `group_item` marks a group's stored name typed, on approvals'
  `auth.set_groups`, the admin API's act of a change of groups, and a
  project's own screens; approvals' `auth.set_staff` and
  `auth.reactivate` mark each group they give back ("Groups") typed too
  (`list_item(name, typed=True)`), names alone whose line is read as any
  typed text's: the `on_typed_text` checks get the name, and with
  `AUTH.AUTHORIZATIONS.TYPED_LINKS` set to `"refused"`, a group whose
  name holds a link, whole, as a screen prints it, or as a line may cut
  it, is refused where it is granted (`422 link_not_shown`) until it is
  renamed, a name 2.9's check accepted with a top-level domain inside it
  too (`acme.finance.readers`). Its id and counts are not read. A
  request held before is still rejected or cancelled
  ([upgrading.md](docs/upgrading.md#29-to-210), ADR 0180) (user report
  A17).
- `holds_link` reads a top-level domain where a phone's linker ends a
  word: at a name's end, or before a dot, a middle dot, or a hyphen.
  `evil.com.xy`, `evil.com-login`, `evil.com·xy` and `foo.bar.baz` hold
  a link, in typed text and in what `shows_link` reads; so does a file
  named with a top-level domain before its extension
  (`report.final.docx`), which a phone links too
  ([upgrading.md](docs/upgrading.md#29-to-210), ADR 0180) (user report
  A17).
- `holds_link` reads an Arabic-Indic zero between two letters as a dot
  with white space on either side too, when it touches no digit: `evil
  ٠ com`, `evil٠ com` and `evil ٠com` hold a link; `٢٠٢٦`, `٠١٠٠` and
  `الرصيد ٠ جنيه` hold none (ADR 0180) (user report A17).
- `holds_link` reads `Com` after a dot spaced on both sides, or after a
  dot and white space, as `com`: `evil . Com` and `evil. Com` hold a link
  (ADR 0180) (user report A17).
- `check_typed` reads a name whole as a screen prints it too: a
  character it does not print shows escaped and ends a name before it,
  so `evil.com` followed by a word joiner, a soft hyphen, a zero-width
  space, or a bidirectional control is refused, however short the name
  ([upgrading.md](docs/upgrading.md#29-to-210), ADR 0180) (found in
  review).
- `holds_link` reads text in time that grows in step with its length,
  white space included, and a text longer than 10,000 characters, as
  given or as read, holds a link, unread: with `TYPED_LINKS = "refused"`
  it is refused, and `shows_link` says it shows one. `check_typed` reads
  the cuts a line can hold, to its sixty-third character
  ([upgrading.md](docs/upgrading.md#29-to-210), ADR 0180) (found in
  review).

## [2.9.0] - 2026-11-18

2.9 follows up the audit of 2.8: with 2.8.1 and 2.8.2, it fixes 58 of
the audit's 63 findings, and part of four of the other five
([docs/audit/2.8.0.md](docs/audit/2.8.0.md)). A request that committed
is answered as committed, a commit in doubt says so, and a database out
of reach answers 503; the probes are named once, in `PROBE_PATHS`, a new
setting (ADR 0186). The worker's heartbeat is its liveness and
`--ready-file` its readiness, a webhook delivery whose task ended is
marked failed, and providers share their clients and circuits (ADR
0187). Keyset pages start at their position, the user lookups are
indexed, and grants and exports read less (ADR 0185). The core's layers
are written down and held, append-only tables are protected one way, and
`check` warns of a web name a gateway imports, which 3.0 refuses (ADR
0188); the outgoing client moves to `domainkit.outbound` (ADR 0195);
rules asked outside a request get a call of their own, and backend
settings load one way (ADR 0196). The documentation site is
published (ADR 0189), three runnable examples are tested as their CI
runs them (ADR 0190), the tutorial gains three parts, and the contrib
routers that serve a project's records name their routes after their
app (ADR 0192). With `domainkit.contrib.approvals`
installed, one migration, an index; on PostgreSQL, `migrate` makes the
user table's lookup indexes: read
[upgrading.md](docs/upgrading.md#28-to-29) before you deploy.

### Added

- `--version` prints domainkit's version (`python manage.py --version`,
  `domainkit --version`), and `help <command>` prints the command's
  options, as `<command> --help` does
  ([Running a command](docs/reference/commands.md#running-a-command),
  [upgrading.md](docs/upgrading.md#28-to-29)) (audit A28-DX-12).

- [Choosing a feature](docs/choosing.md): which tool a need takes where
  two look alike (idempotency keys or the inbox, money limits or rate
  limits, a step-up, an authorization, or approvals, a balance field or
  the ledger, rows, databases, or schemas per tenant), and which to
  leave alone. Sixteen feature pages open with "When to use it, and when
  not to", and link the tool to use instead (audit A28-DX-05).

- Runbook entries for a write that ran past its deadline, a retry that
  finds the request ran (`409 idempotency_response_unavailable`), webhook
  deliveries that fail, codes and mail that do not arrive, and requests
  that fail during a rollout; the request flow, request deadlines, and
  the rollout checklist say what a deadline answer tells about a commit,
  and how a stopping process keeps serving
  ([Runbook](docs/runbook.md#find-the-entry)) (audit A28-REL-06).

- `examples/`: three runnable projects, each made by `domainkit init`,
  with a walkthrough that opens with the problem it solves, and tests.
  `payments-ledger` keeps wallets in double-entry books: payments under
  an `Idempotency-Key`, holds captured or released, refunds as
  reversals, and the trial balance. `maker-checker` holds large payouts
  for approval, the maker and the approver each confirming the act.
  `outbox-webhooks` sends transfers through a durable handler, with
  retries and dead letters, and signed webhooks to a receiver that
  verifies them. domainkit's tests play each one's CI workflow, on
  SQLite and on PostgreSQL, so a change that breaks one fails CI; the
  wheel and the sdist leave them out (ADR 0190). README.md and
  `docs/learning.md` link them (audit A28-DX-06).

- `Repository.count(criteria, at_most=n)`: a count that stops at `n`.
  SQL counts a subquery with `LIMIT n`, so a database reads no further
  matches; a repository of one's own counts all and stops
  (`_count_at_most`), as does a subclass that overrides `_count`. An
  export now counts at most `max_export + 1`: refusing one of 1,000,000
  rows took 35 to 57 ms, and now 1 to 7 ms. A repository that overrides
  `count` is asked as before, and counts every match (ADR 0185)
  (audit A28-PERF-08).

- `BaseBackend.object_grants_beyond(holder, permissions)`, and
  `object_grants(holder, beyond=...)`: a holder's grants on objects, less
  those of the permissions given. The default filters what
  `object_grants` answers; `ObjectPermissionBackend` leaves them out in
  its query. It is asked only of a class that defines both methods, or
  neither, so a backend that overrides `object_grants` alone keeps every
  grant it adds (ADR 0185) (audit A28-PERF-05).

- `runworker --ready-file PATH`: the worker's readiness. Each round of
  `--heartbeat-interval` rewrites the file while `/ready`'s checks and
  the broker's hold, and removes it when one fails; it goes when the
  worker stops. A fresh heartbeat without it is a degraded worker
  ([The worker](docs/operations.md#the-worker), ADR 0187) (audit
  A28-REL-02).

- `domainkit.http.client.reset_circuits()` and `CircuitBreaker.reset()`:
  close every client's circuits. The test plugin calls the first before
  each test, so a client that backends share carries no open circuit
  into the next test ([What each test starts from](docs/testing.md#what-each-test-starts-from))
  (audit A28-ARCH-02).

- `unfinished_arguments(target, argument)`
  (`domainkit.contrib.messaging.admin`): a query of one argument of each
  message of a task that has not finished (pending, running, or held),
  for a statement on another table of the outbox's database to tell
  whether a task still waits for one of its rows (audit A28-REL-05).

- `PROBE_PATHS` (`/health`, `/ready`, `/metrics`) names the probes and the
  metrics scrape once. The rate limit, the concurrency cap, the access
  log's quiet paths, authentication, and `TenantMiddleware` each exempt
  them, and their own lists add paths of the project's
  ([HTTP settings](docs/reference/http.md#probe-paths), ADR 0186) (audit
  A28-ARCH-01).

- `domainkit.deadlines.after_commit()` runs what follows a commit free of
  the deadlines, and `timeout(seconds, until_commit=True)` makes a
  deadline that a commit lifts for good, with every block it bounds, from
  whichever task commits, as `DeadlineMiddleware` does for each request
  ([Keeping to the deadline](docs/runtime.md#keeping-to-the-deadline))
  (audit A28-REL-01).

- `HandlerCancelled`, reported for in-process handlers that a cancellation
  of their work cut off, or kept from running (audit A28-REL-01).

- `UnitOfWork.in_doubt` counts commits that failed without the database's
  refusal, so they may have been applied: a lost connection, a timeout,
  or a cut as it committed. SQLAlchemy's own errors that come before a
  `COMMIT` is sent are refusals; its others, which a session's
  `after_commit` listener can raise once the `COMMIT` landed, are in
  doubt (audit A28-REL-04).

- `domainkit.ddd.mark_in_doubt(exc)` and `failed_in_doubt(exc)`, and
  `domainkit.db.refused_commit(exc)`, for a commit made outside a unit of
  work, as `enqueue`'s is: `refused_commit` says whether the database
  refused it; `mark_in_doubt` marks its error, and the work's deadlines,
  when it may have been applied; `failed_in_doubt` says so of an error,
  or of one raised from it (audit A28-REL-04).

- `apps.E003`: `check` refuses an optional app's middleware in
  `MIDDLEWARE` without the app in `INSTALLED_DOMAINS`, and names the app;
  staging and production refuse to start with it (audit A28-DX-04).

- `migrations.W001`: outside staging and production, `check` warns of each
  database that lacks revisions of its target, or whose revisions cannot
  be read, and `runserver` says so before it serves. Each database gets 2
  seconds at most to answer
  ([Deployment checks](docs/reference/checks.md#warnings)) (audit
  A28-DX-08).

- `probes.W001`: `check` warns of a list of exempt paths that names some of
  `PROBE_PATHS`, not all: the probes it leaves out are exempt from it
  since 2.9. The auth app warns so of `AUTH.AUTHENTICATION_EXEMPT_PATHS`,
  and an app of a list of its own with
  `domainkit.checks.probes_left_out(name, listed, probes)` (audit
  A28-ARCH-01).

- Three parts continue the tutorial's bank, each walked by
  `domainkit_tests/test_walkthroughs.py`: money that moves (a transfer
  under an `Idempotency-Key`, a locked row, a daily limit, and entries in
  double-entry books), four eyes (large transfers held for another
  clerk's approval, confirmed as one act with a code, and the audit
  trail), and telling others (each transfer sent as a signed webhook
  through the outbox, and a receiver that verifies it)
  ([the tutorial](docs/tutorial.md)) (audit A28-DX-07).

- Two recipes, walked by `domainkit_tests/test_recipes.py`:
  organizations in the path (`PathTenant`, `TenantOwned` rows, and
  members' permissions), and an upload with checks (a checked PDF or a
  picture, typed by its content, of 2 MB at most)
  ([recipes](docs/recipes.md)) (audit A28-DX-07).

- `.github/workflows/docs.yml` publishes the documentation site to GitHub
  Pages when a release tag is pushed: whatever tag starts it, the site
  of the newest final release, once `release.yml`'s tag checks pass that
  release with every tag of a newer version left out, pushed before the
  release or after (`release_check.py --as-pushed`): a tag that the other
  checks refuse publishes nothing. The workflow's one job that writes may
  write to Pages alone, and it reads no secret. The repository's owner
  turns Pages on once
  ([One-time setup](docs/versioning.md#one-time-setup), ADR 0189)
  (audit A28-DX-02).

- On PostgreSQL, `migrate` makes indexes on the user table, a project's
  own too, in its schema where it names one, where missing: `lower()` of
  the address and of the username, where each is text, and the field the
  admin API lists users by, then the id. It reads the table's indexes
  first and makes only those missing, so with none to make it takes no
  lock. Logins by address, signups, the checks for a taken address or
  username, and the admin API's list of users each read the whole table
  before (30 to 60 ms at 300,000 users, 0.01 ms now). Revisions leave
  them alone, by name; SQLite gets none (ADR 0185) (audit A28-PERF-02).

- [Webhook deliveries fail](docs/runbook.md#webhook-deliveries-fail)
  says to `ANALYZE` the deliveries and the outbox tables on PostgreSQL
  after `migrate` made them, a restore, or a bulk load: until autovacuum
  analyses them, the hourly check for abandoned deliveries may be
  planned as a nested loop, 15.7 s over 6,000 deliveries (found in
  review).

- `domainkit.db.protection`: one way to keep a table append-only on
  PostgreSQL, which the audit trail and the ledger's entries now share.
  `append_only_statements` writes the triggers of 2.8, the same function
  names and bodies, so triggers made then still count;
  `protect_append_only` makes them afresh after `migrate`;
  `missing_append_only` and `unprotected` check them, in a database's own
  schema and in each tenant's (`TENANCY.SCHEMA_DATABASES`). A table's
  name must be lowercase letters, digits, and underscores, of at most 42
  characters, with no schema of its own, or each refuses it with
  `ValueError`; `contrib.audit`'s `protect` and `unprotect`, which
  revisions call, take any table as in 2.8. A name that PostgreSQL 16
  reserves is quoted: SQLAlchemy's list, and `collation`, `concurrently`,
  `lateral`, `system_user`, and `tablesample`, which it lacks
  ([Append-only tables](docs/databases.md#append-only-tables), ADR 0188)
  (audit A28-ARCH-07).

- `domainkit.db.affected_rows(result)`: the rows an `UPDATE` or `DELETE`
  changed, without reading `rowcount` under `# type: ignore`; a
  `TypeError` for a result that counts none
  ([Units of work](docs/databases.md#units-of-work-and-their-repositories))
  (audit A28-ARCH-E4).

- `domainkit.utils.canonical.canonical_json(value)`: RFC 8785's canonical
  JSON, in UTF-8, for new digests and signatures. It refuses NaN, the
  infinities, integers past 2**53 - 1, lone surrogates, and keys that are
  not strings. The digests the framework already stores keep their own
  encoders ([Digests](docs/databases.md#digests), ADR 0188) (audit
  A28-ARCH-E7).

- Public names the contrib apps used before they were published:
  `domainkit.context` (`current_request`, `bind_request`,
  `RequestContext`, `SYSTEM_ACTOR`), `domainkit.utils.module_loading`
  (`import_string`, `lazy_names`), `domainkit.utils.rates` (`parse_rate`,
  `PERIODS`), `domainkit.utils.decimals.jsonable`,
  `domainkit.db.routing.DatabaseRouter`, and
  `domainkit.log.SECURITY_LOGGER`. `domainkit.http.errors` lists its
  public names in `__all__`: `APIError`, `FieldError`, `ErrorResponse`,
  `error_response`, `error_responses` (ADR 0188) (audit A28-ARCH-06,
  A28-ARCH-E10).

- `domainkit.contrib.mail.admins.reset_reports()` and
  `domainkit.contrib.flags.declared_kept()`: public resets of the admins'
  error reports and the declared dynamic settings, which the pytest
  plugin calls around each test, so neither reaches the next test
  ([What each test starts from](docs/testing.md#what-each-test-starts-from),
  ADR 0113) (audit A28-ARCH-14).

- `domainkit.outbound`: the outgoing HTTP client
  (`domainkit.outbound.client`) and its guard (`domainkit.outbound.guard`),
  in a package of their own below the adapters that call through them.
  The guard's checks are public, for an app that takes URLs from its
  users: `checked_url`, `checked_host`, `checked_address`, `lookups_for`,
  `tls_context`, `UnsafeURL`, `MAX_URL_LENGTH`, and the `Address`,
  `Network`, and `Resolver` types ([Outgoing calls](docs/api/outbound.md),
  ADR 0195) (audit A28-ARCH-04, A28-ARCH-06).

- Public names the contrib apps used before they were published:
  `domainkit.conf.DEPLOYED_ENVIRONMENTS`, `domainkit.http.CURSOR_PATTERN`,
  and `domainkit.context.client_group`, the address a caller is counted
  by (an IPv6 network for an IPv6 address), which rate limits, auth's
  throttles, and the guard's lookups share. It is the rate limit's, moved:
  `domainkit.http.ratelimit.client_group` is the same function (ADR 0195)
  (audit A28-ARCH-06).

- `domainkit.contrib.messaging.unregister_task(key)`, which forgets one
  task, as a test of a worker that does not know it needs, and
  `domainkit.contrib.notifications.push.reset_tokens()`, which forgets the
  push services' tokens and which the pytest plugin calls before each
  test ([What each test starts from](docs/testing.md#what-each-test-starts-from),
  ADR 0195) (audit A28-ARCH-14).

- `domainkit.http.access.OfflineContext(user, method=..., path=...,
  scopes=...)`: a call made outside any request, to ask access rules on,
  each of its own: no client, headers, query, or credentials, the user in
  its scope, and a `state` of its own. `RuleContext` is what a rule may
  read of both kinds of call (`scope`, `user`, `state`): `HTTPConnection`
  is one, and a rule that annotates its `request` with it answers offline
  as on a route; `scopes_of` takes one.
  `domainkit.http.errors.transient(exc)` says whether an error is one
  worth trying again after, read on the error and on what it was raised
  from: a connection that failed, a timeout, a host name that did not
  resolve, `ServiceBusy`, a cache, ledger, or broker out of reach, a 5xx
  answer, an `UpstreamError` that may succeed later (not one whose
  `retryable` is False, as an answer too large to read, nor one from a
  4xx answer but 408 and 429, or from a refusal), or a database busy or
  out of reach, a driver's own error of one included. An exception group
  is transient if an error it holds is; no error is read twice.
  `UpstreamError.retryable` says whether trying again may help
  ([Rules asked outside a request](docs/auth/routes.md#rules-asked-outside-a-request),
  ADR 0196) (audit A28-ARCH-08).

- `domainkit.conf.backends.BackendHandler`: the classes one setting
  names, imported by dotted path or by the name an installed package
  offers them by, checked to be of the setting's kind, and made once per
  settings object, which `override_settings` replaces.
  `domainkit.utils.module_loading.backend_class` is its import and check,
  which `utils.delivery.load_backend` uses too, and
  `domainkit.http.ratelimit.rate_limit_backend` is `RATE_LIMIT_BACKEND`'s.
  `RATE_LIMIT_BACKEND` and `AUTH`'s `BACKENDS`, `PASSWORD_HASHERS`,
  `AUTHENTICATION_CLASSES`, and `PASSWORD_VALIDATORS` take the names
  packages offer
  ([Backends from an installed package](docs/reference/extension-points.md#backends-from-an-installed-package),
  ADR 0196) (audit A28-ARCH-09).

### Changed

- In development and tests, each problem the application finds at its
  build or start (a route without an access rule, say) is logged as a
  warning of its own, on one line; 2.8 logged them in one record, which
  the log escaped onto one line with `\n` between them
  ([upgrading.md](docs/upgrading.md#28-to-29)) (audit A28-DX-12).

- `createsuperuser`'s note on a superuser that no code can reach says
  "no verification code can be sent to the superuser ... until its email
  address is verified" (audit A28-DX-12).

- PyPI's "Documentation" link opens the first page, `docs/index.md`, not
  `docs/reference.md` (audit A28-DX-02).

- The site's navigation keeps the pages for those who make domainkit
  (decisions, the style guide, the roadmap, the audits) under "Project",
  apart from the reference; their addresses do not change. The feature
  inventory says that it records the review of 1.5 (audit A28-DX-13).

- What follows a keyset position starts with a bound on the first field
  of the ordering (`>=` ascending, `<=` descending, a money field's
  currency), so a database reads an index from the position instead of
  from its first row. It selects the same rows. A middle page of 300,000
  rows took 13 to 20 ms on PostgreSQL, and now 0.03 to 0.1 ms. On a field
  that may be missing, a page whose position's group is followed by the
  other group (past a value ascending, past a missing one descending)
  reads the rest of its group, then the other one in a second statement
  while the page is not full, each from its own start; `explain` shows
  one plan per part. With an index in the ordering's directions, such a
  page of 300,000 rows took 12 to 39 ms on PostgreSQL and 10 to 22 ms on
  SQLite, and now 0.02 to 0.4 ms (ADR 0185) (audit A28-PERF-01).

- The admin API's bound on grants on objects reads only the grants that
  count: none for a superuser, and for staff none of a permission they
  hold on the whole model; their own are read only when some remain.
  `ObjectPermissionBackend` reads the grants' columns instead of loading
  them. An admin change, or an impersonated request, for a user of
  10,000 grants cost 117 to 138 ms of CPU, and now 0.5 to 17 ms; the
  refusal and its count are as before (ADR 0185) (audit A28-PERF-05).

- Flags' `GET /settings` reads every stored value in one statement, not
  one per declared setting: 100 settings took 76 ms, now 9 ms
  (audit A28-PERF-07).

- An approver's list of approval requests reads through an index of the
  tenant, the action, the policy, and the time submitted
  (`ix_domainkit_approval_requests_scope`). An approver of a rare policy
  read the whole table on every page: 29 ms a page at 300,000 requests on
  PostgreSQL, 0.08 ms with the index. Run `makemigrations` and `migrate`
  (audit A28-PERF-04).

- An approval screen reads the names of the groups a change holds in one
  statement, where it read one per group, up to 1,000 of them (audit
  A28-PERF-07).

- `runworker --heartbeat-file` is the worker's liveness: its event loop
  rewrites the file every `--heartbeat-interval` seconds, on a schedule
  no check holds up, whatever the checks find; a failing check, or one
  that raises, is logged. Before, the file aged
  while the broker, a database, or a cache was away, and the documented
  health check restarted the relaying workers that run the outbox during
  a broker outage (ADR 0142). To restart on a failing dependency, as
  before, check `--ready-file` instead. `heartbeat.beat` touches its path
  first and takes `ready`
  ([upgrading.md](docs/upgrading.md#28-to-29), ADR 0187) (audit
  A28-REL-02).

- The worker's log lines about a failing message name its id, as
  `messages list` shows it and `messages retry` takes it: a retry, a dead
  letter, an outcome that could not be written, a lost lease, a message
  that could not be given back, and one whose target no worker knows
  (audit A28-REL-08).

- Tests cover two refusals that none reached: an act's authorization
  spent a second time in code off auth's database, refused and told to
  the trail as `used`, and a relay's probe that finds the broker away,
  which opens the breaker again before any row is leased (audit
  A28-TEST-02).

- The routes of the ledger, approvals, limits, the webhooks admin and
  owner's API, the flags admin, the auth admin, and the audit trail's
  history are renamed: each new name is the 2.8 name with its app's
  prefix, `accounting_`, `approvals_`, `limits_`, `webhooks_`, `flags_`,
  `auth_admin_`, or `audit_` (`list_accounts` is
  `accounting_list_accounts`), and so is each operation id. Code that
  calls `url_path_for` with a 2.8 name, and a client generated from the
  OpenAPI document, use the new names. A project's resource named
  `accounts` beside the ledger failed `check` (`openapi.E001`), and its
  `Location` and links could name the ledger's routes; a resource named
  as a contrib app's now clashes with none of them
  ([upgrading.md](docs/upgrading.md#28-to-29), ADR 0192) (audit
  A28-DX-06).

- `RATE_LIMIT_EXEMPT_PATHS`, `CONCURRENCY_EXEMPT_PATHS`,
  `ACCESS_LOG_QUIET_PATHS`, and `AUTH.AUTHENTICATION_EXEMPT_PATHS` default
  to `()`, and add to `PROBE_PATHS`: they exempt what they did by default,
  and the paths a project listed stay exempt. A list that left a probe out
  no longer does: that probe is exempt from it too (a `/metrics` counted
  by the rate limit, say). To keep it out, take it out of `PROBE_PATHS`,
  and add it to each list that should still exempt it. Successful scrapes
  of `/metrics` are logged at DEBUG, as the probes are (audit
  A28-ARCH-01).

- The domains' after-commit hooks (`on_committed`,
  `on_transaction_committed`) run within `EVENT_HANDLER_TIMEOUT` each, now
  that the request's deadline does not bound them: one still running then
  is cut off, logged, and reported as `HandlerTimedOut` (audit
  A28-REL-01).

- `runserver` and `serve` run uvicorn with `lifespan="on"`: a lifespan
  that raises stops the server, which exits 3, where uvicorn logged it at
  INFO as unsupported and served every request a 500. Under Granian with
  `SERVE["EXIT_ON_FAILED_START"]`, such a lifespan is a failed start
  (audit A28-DX-04).

- `domainkit init --profile fintech`: the sample transfer is booked in
  the double-entry books once it commits, as a balanced entry posted by
  a durable handler (`domains/payments/application/handlers.py`), which
  opens the month's accounting period when none covers the date; and its
  facts are recorded as evidence (`defer_evidence`). A transfer whose
  entry the books would hold for their own approvals
  (`APPROVALS.ENTRY_THRESHOLDS`) is refused before anything moves, `422
  transfer_too_large`. Its tests prove each. `docs/learning.md` names the
  profile as a complete example
  ([fintech](docs/fintech.md)) (audit A28-DX-06).

- `diffsettings` shows each installed domain's settings (`AUTH`,
  `APPROVALS`, `LIMITS`, ...) as its schema validated them, defaults
  filled in, and marks those left at their defaults under `--all`; 2.8
  hid a domain's settings whole. It fails closed: values typed as
  secrets, names that suggest one (`sid`, `pin`, and `pwd` now among
  them), URL passwords and `password=` pairs, and all text in a mapping,
  a value typed `Any` (a provider's options), or a value that is not a
  model (a dataclass) stay hidden. A set's items print sorted, the same
  in every process
  ([diffsettings](docs/reference/commands.md#diffsettings-show-the-settings),
  [upgrading.md](docs/upgrading.md#28-to-29)) (audit A28-DX-10).

- `auth.E011` refuses an `AUTH.IDENTIFIERS` field that the user table has
  no column for, `groups` or `user_permissions`, which link tables keep.
  2.8 started with one, and failed later, at a login, a search, or a list
  of users that read it ([upgrading.md](docs/upgrading.md#28-to-29))
  (found in review).

- CI's `coverage` job fails a pull request to `stg` with a line it adds or
  changes under `src/` that ran in no job, or left a branch untaken
  (`.github/scripts/changed_coverage.py`); `make cov` checks the same
  against `origin/stg`. The package stays at 98%, as README.md and the
  Makefile now say, and Python processes the tests start are measured too
  (`patch = ["subprocess"]`); ADR 0191 records the gates (audit
  A28-TEST-05).

- ADR 0106, CONTRIBUTING.md, README.md and `docs/versioning.md` say that
  mutation testing runs on request: `mutation (changed)` and the weekly
  shards run while the repository variable `MUTATION` is `on`, which it
  has not been since 1.5.0. `unmutated-functions.txt`, a CI output
  committed by mistake, is removed, and git ignores what the mutation
  jobs write (audit A28-TEST-04).

- CI's integration job runs Kafka 4.4 and ElasticMQ 1.7, an SQS server,
  and the Kafka and SQS brokers' contract and redelivery run against them
  (`DOMAINKIT_TEST_KAFKA_URL`, `DOMAINKIT_TEST_SQS_URL`); `compose.yaml`
  and `make integration` start and name them too. The fakes stay for the
  failures (audit A28-TEST-03).

- CI's test and integration runs list their 30 slowest tests
  (`--durations=30`) (audit A28-TEST-07).

- The `postgresql (16)` job runs on Python 3.15, while `integration` runs
  on 3.13: each end of the Python range meets PostgreSQL (audit
  A28-TEST-11).

- CONTRIBUTING.md says where a new test goes: in its module's file, or
  `test_<module>_<topic>.py`, naming the finding it answers in its
  docstring rather than in the file's name. The key ring's and the
  storages' fixtures, copied between test files, live once in
  `domainkit_tests/support/` (audit A28-TEST-12).

- AWS's Signature Version 4 and credential chain live in
  `domainkit.cloud.aws`, which S3, SQS, SNS, SES, and KMS share, and are
  public there: `sign`, `signing_key`, `ALGORITHM`, `AwsCredentials`,
  `CredentialSource`, and the credential sources (`default_credentials`,
  `environment_credentials`, `web_identity_credentials`,
  `container_credentials`). `domainkit.keys.aws` still imports every
  name it held, the same objects, and the chain raises the same errors
  ([upgrading.md](docs/upgrading.md#28-to-29), ADR 0188) (audit
  A28-ARCH-11).

- `domainkit.contrib.objectpermissions` requires `domainkit.contrib.auth`:
  without it, `setup()` refuses to start (`apps.E001`) rather than the
  first grant failing ([What each app needs](docs/contrib.md#what-each-app-needs))
  (audit A28-ARCH-10).

- The ledger's startup check of its append-only triggers is the audit
  trail's: a trigger given arguments counts as changed
  (`accounting.E001`), and `migrate` makes it again (ADR 0188) (audit
  A28-ARCH-07).

- The framework's own guards: the core's packages import their own layer
  and those below, by five layers ADR 0188 writes down; contrib apps
  import no ring of apps of any length, and only the core names an
  `__all__` publishes, each from a list of what 2.8 had that may only
  shrink. CI's lint gates a function's complexity (ruff C901, over 15),
  arguments (PLR0913, over 10), and statements (PLR0915, over 50) (audit
  A28-ARCH-04, A28-ARCH-05, A28-ARCH-06, A28-ARCH-E1, A28-ARCH-E3).

- `domainkit.http.client` and `domainkit.http.guard` are views of
  `domainkit.outbound.client` and `domainkit.outbound.guard`: every name
  reads from the new module, the same object, with one set of clients,
  circuits, metrics, and lookup threads, and a name a test sets on an old
  path (`monkeypatch.setattr`, `mock.patch`) is set where the code reads
  it, and put back as the patch ends. The framework imports the new paths;
  the calls still log as `domainkit.http.client`. Shutdown closes the
  guard's lookup threads as one of the framework's kinds, `guard
  lookups`. The layer rules keep `domainkit.outbound` out of the
  application layer, let the infrastructure layer import it with no
  exception, and read a project's rule that names `domainkit.http`,
  `domainkit.http.client`, or `domainkit.http.guard` as naming the new
  path too ([upgrading.md](docs/upgrading.md#28-to-29), ADR 0195) (audit
  A28-ARCH-04).

- Loading the settings no longer imports the layer checker,
  `domainkit.architecture`: the four built-in layer names are the
  settings' own (`domainkit.conf.global_settings.LAYERS`), which
  `domainkit.architecture.LAYERS` imports, the same object (ADR 0195)
  (audit A28-ARCH-04).

- The framework's guards shrink: the core has 4 imports up its layers,
  from 21, and the apps use 90 unpublished core names, from 101.
  `domainkit_tests/test_module_state.py` fails on module state a test can
  leave behind that has no public reset, beside a list of 2.9's that may
  only shrink, and on a new module-level function behind a cache, beside
  another (ADR 0195) (audit A28-ARCH-04, A28-ARCH-06, A28-ARCH-14).

- `RATE_LIMIT_BACKEND` is checked before it counts: a value that is
  neither a dotted path nor a name is refused with the settings, and one
  that does not import, or names a class without `hit`, is refused by
  `check` and as the application starts where something counts with it
  (`backends.E001`: `RATE_LIMIT`, a route's `Throttle`, or auth's attempt
  throttles); 2.8 failed on the first request that counted. Where nothing
  counts with it, `check` warns (`backends.W001`). Each counter still
  makes its own backend: the global limit, an application's throttles,
  auth's counts, and the worker's task rates. A `PASSWORD_VALIDATORS`
  class, or the function that makes one, must give a rule with
  `validate` and `help_text`, or startup refuses it. Auth's backends,
  hashers, authentication classes, and validators are made once per
  settings object, and a class of them that refuses to be made is an
  `ImproperlyConfigured` naming its setting
  ([upgrading.md](docs/upgrading.md#28-to-29), ADR 0196) (audit
  A28-ARCH-09).

### Deprecated

- A name the infrastructure layer imports from `domainkit.http.client`
  or `domainkit.http.uploads` that their `__all__` does not list, such
  as Starlette's `UploadFile` or `StreamingResponse`, and
  `domainkit.http.uploads.serve`, which answers a request: `check` warns
  of each (`architecture.W001`, `domainkit.architecture.layer_warnings`),
  so `check --deploy` fails until the import changes or the warning is
  silenced. 3.0 refuses them ([Layer rules](docs/reference/settings.md#layer-rules),
  ADR 0188) (audit A28-ARCH-03).

### Fixed

- The tutorial and the recipes name the file each block makes or
  changes in the text above it, which GitHub shows; a block's title, the
  only place that named it, is shown by the site alone. `test_docs.py`
  fails on a titled block whose file the text does not name (audit
  A28-DX-01).

- The README's quick start makes the four-file domain that `startdomain`
  makes by default, and that the tutorial starts from, and describes
  `--layered` and `--minimal` as they are. It counts the tutorial's six
  parts, and says when a route answers 401, 403, or 404. The recipes
  that make a layered domain say why (audit A28-DX-03).

- The first example of [Authenticating requests](docs/auth/authentication.md#a-first-example)
  runs in a project made by `init`: it logs in by email address, and
  sends a host the local settings accept. `test_walkthroughs.py` runs it
  (audit A28-DX-09).

- The tutorial says that its commands need a POSIX shell, and to use WSL
  or Git Bash on Windows
  ([Before you start](docs/tutorial.md#before-you-start)) (audit
  A28-DX-11).

- [Free-threaded Python](docs/runtime.md#free-threaded-python) names
  the `documents` (`fill_docx`, `placeholders`) and `saml` extras, whose
  lxml turns the GIL back on for the rest of the process, beside
  `immudb` (audit A28-PERF-06).

- [What a request costs](docs/performance.md#what-a-request-costs) shows
  each rung's calls, round trips, and modules as `benchmarks/budgets.toml`
  holds them, and `test_docs.py` fails when the two differ (audit
  A28-PERF-09).

- A webhook delivery whose last attempt ends without an outcome is
  marked failed, where it stayed `pending` for good: listed by
  `webhooks deliveries --status failed`, replayed by `webhooks replay`,
  and purged. Its last attempt marks it, if the database lets it, and an
  hourly task of its own (`domainkit.contrib.webhooks.fail_abandoned`)
  marks each pending delivery whose task died, was cancelled, or was
  dropped (its worker killed, its time limit passed, or its outcome not
  written), those of earlier releases included. A task that finds its
  delivery no longer pending, such as a dead task retried with `messages
  retry`, logs that it sent nothing. A late duplicate run no longer
  overwrites a finished delivery's outcome
  ([How a delivery runs](docs/contrib/webhooks.md#how-a-delivery-runs),
  ADR 0187) (audit A28-REL-05).

- Text message providers, the search engines, identity providers, and
  captcha checks share one HTTP client each, as mail and push did, where
  each backend made per call had its own. A provider that is down opens
  its circuit after `HTTP_CLIENT.BREAKER_FAILURES` failures and is called
  no more until `BREAKER_COOLDOWN` has passed, connections are reused,
  and shutdown closes them. Their calls and circuits are counted as
  `notifications` (text messages and push), `identity`, and `captcha`,
  and mail's as `mail`, where they were `other` (ADR 0187) (audit
  A28-ARCH-02).

- A stopping relay that is still publishing to a broker that answers is
  cancelled after `HELPER_GRACE` (5 seconds), and its messages are given
  back. Only a relay running the outbox, its breaker open, waits for what
  is left of `DRAIN_TIMEOUT` first, even while it is still claiming;
  every relay did, so shutdown took up to 25 seconds (audit A28-TEST-07).

- A memory ledger (`memory://`) keeps what it holds when the ledgers
  close. `outbox.run_queued()` in a sync test, a command, and an
  application's shutdown close them, and the evidence a queued handler
  had recorded was gone when the test read it. `ledgers.reset()`, which
  the test plugin calls before each test, still empties them
  ([Ledgers](docs/databases.md#ledgers-immudb)) (audit A28-DX-06).

- What a person deciding an approval request is shown of an argument
  that is `Money`, or of a list's item that is, is its amount and
  currency, `1500.00 USD`, as `Money` writes itself; 2.8 showed its JSON,
  `{"amount":"1500.00","currency":"USD"}`. It holds for the approver's,
  the maker's, and the rejecting and cancelling screens of a guard
  without `show`
  ([Approving with an authorization](docs/contrib/approvals.md#approving-with-an-authorization))
  (audit A28-DX-06).

- A request that commits a unit of work is answered as committed: the
  commit lifts its deadline, from whichever of the request's tasks
  commits (`asyncio.gather`, a task group, a `BaseHTTPMiddleware`), and
  its in-process handlers all run, each within its own timeout. The
  deadline cut them off and answered `503 deadline_exceeded` with
  `Retry-After: 1` for a change that was made, and skipped the handlers
  after the slow one with nothing logged. A worker's task no longer
  counts its handlers against its timeout, so slow handlers do not fail a
  task that committed, and run it again; `TASK_TIMEOUT` then no longer
  bounds a run's whole time ([The request flow](docs/request-flow.md#8-commit),
  ADR 0186) (audit A28-REL-01).

- A request whose commit is in doubt (the deadline passed, or the
  connection was lost, as its `COMMIT` was sent) answers 503 without
  `Retry-After`, with a detail that says the change may have been made.
  A request cut off by its deadline while a task it started committed
  (a task group's, the one a `BaseHTTPMiddleware` serves the route in)
  answers so too (`Deadline.in_doubt`), and so does one whose `enqueue`
  was cut off as it committed. Only that commit's error is in doubt, not
  another equal to it ([The request flow](docs/request-flow.md#8-commit))
  (audit A28-REL-01, A28-REL-03, A28-REL-04).

- A database that cannot be reached, or cannot serve now (class `08`,
  `57P01` to `57P03`, `53300`, or a connection refused as the pool opens
  it), answers `503 database_unavailable` with `Retry-After: 5`, and is
  logged once per reason every 10 seconds, not reported as a bug. It
  answered `500 internal_error`, with a traceback and an error report per
  request. It is told from asyncpg's errors and SQLAlchemy's: through
  psycopg, a connection that cannot be opened may still answer 500
  ([Runbook](docs/runbook.md#the-database-is-unavailable)) (audit
  A28-REL-03).

- `upload_route` keeps a file whose request failed as it committed, when
  the commit may have been applied, and logs its name and storage. It
  deleted it, though the committed row named it (audit A28-REL-04).

- A stored upload that cannot be deleted is logged with its name and its
  storage (audit A28-REL-07).

- With `TENANCY` and `TenantMiddleware`, `/ready` and `/metrics` are
  served without a tenant; they answered `400 tenant_not_named`, so no
  replica became ready and the scrape went dark (audit A28-ARCH-01).

- An optional app's settings asked for without the app say which package
  to install: `No installed domain declares IdempotencySettings: install
  'domainkit.contrib.idempotency' in INSTALLED_DOMAINS.` (audit
  A28-DX-04).

- The first examples of approvals, action authorizations, messaging,
  keys, sign-in approvals, phones, and identity define the names they
  use, or say where each comes from and link the tutorial part that
  makes one (audit A28-DX-06).

- `diffsettings` reads a long text in a time that grows with its length.
  The pattern of `password=` pairs read each name again from every
  position within it, and that of a URL's password read the rest of a
  word again at each `://`: 10 KB of dotted names took over 100 s; 100 KB
  of any text now takes milliseconds (audit A28-DX-10).

- `SqsBroker.close()` closes its connections to SQS, which it left open
  (audit A28-TEST-03).

- The test plugin numbers a module-scoped or session-scoped fixture's
  factory objects from 0, whichever test runs first: it resets every
  factory before a test's fixtures, as well as before the test's own.
  `docs/testing.md`'s example of a module's rows passed or failed by the
  order of the tests (audit A28-TEST-08).

- The upload and PDF tests no longer time their checks with a stopwatch.
  Each says which limit stopped a check: the clock or a signal, from the
  log; the decoder's or the cross-reference reader's count; or a clock
  that moves a fixed step each time it is read. A slow runner failed
  them, and a limit firing in another's place passed them (audit
  A28-TEST-01).

- Refusals and destructive paths that no test ran have tests: an
  impersonation ends when its staff member loses the staff flag, or its
  user is gone; an approved command that names someone other than its
  maker fails as it is run; an act asked under a JSON Web Token is bound
  to that login; a malformed act subject is refused; a tenant's schema
  is downgraded alone, and a tenant database out of reach is named; a
  failed claim gives the messaging worker's slots back (audit
  A28-TEST-02).

- Tests that waited a fixed time, or raced a short timeout, wait for what
  they test. The waits of a sign-in or an act on the phone are approved
  once they wait, and only hearing of the approval ends them in time; the
  worker's due task, a sub-second drain, and a connection that does not
  settle are checked by what happened. Tests that wait for something
  share one bound of 30 seconds (`domainkit_tests/support/waiting.py`)
  (audit A28-TEST-06).

- The Redis and NATS servers the broker tests start are each the test's
  own: NATS picks its port and writes it to a file, and a Redis that fails
  to start, or a port another Redis answers on, is tried again on another
  port (audit A28-TEST-09).

- A docs test wrote its probe page into the repository's `docs/`, which
  other tests read at the same time; it writes it under a temporary
  directory of its own (audit A28-TEST-10).

- Approvals asks a guard's `maker_rule` and a policy's `approver_rule`
  on an `OfflineContext` when an approved command runs and in
  `approvers_of`: a complete request context, with an empty query, an
  application, and the user asked about. A rule written for routes, which
  reads the request's query, application, or user, answers there instead
  of raising. A rule that raises an error of its own refuses: it is
  logged by its class and its error's, and reported to the error
  reporters. An approved command whose maker rule makes such a mistake
  fails once (`maker_not_allowed`) instead of being run again until
  dead-lettered, and `approvers_of` leaves that rule's users out instead
  of raising for every caller. A transient error
  (`domainkit.http.errors.transient`: a connection or a backend out of
  reach, a timeout, an outgoing call that may succeed later, a database
  busy) is still raised, so the run is tried again, and a maker rule's
  `DomainError` still fails the request with its code
  ([upgrading.md](docs/upgrading.md#28-to-29), ADR 0196) (audit
  A28-ARCH-08).

### Security

- A failed approval request keeps the seal it had when that seal did not
  hold: failing makes the seal again only if it held, as an erasure's
  pseudonym does. The failed record of a request changed around the
  application, failed by its run (`request_tampered`) or by `privacy
  erase` (`maker_not_allowed`), still fails its seal
  ([Approvals](docs/contrib/approvals.md),
  [upgrading.md](docs/upgrading.md#28-to-29)) (found in review).

- `diffsettings` hides the value after a name like a secret's and `=` or
  `:`, spaced or not, the name quoted or not, in any text it prints:
  `password = ...` in a libpq connection string, `"private_key": "..."`
  in JSON, ODBC's `PWD=...`, and a header such as
  `Authorization: Bearer ...`, its scheme with it. 2.8 hid `password=...`
  alone, unquoted
  ([diffsettings](docs/reference/commands.md#diffsettings-show-the-settings),
  [upgrading.md](docs/upgrading.md#28-to-29)) (audit A28-DX-10).

## [2.8.2] - 2026-11-18

2.8.2 is a security release of 2.8. A unit of work cut off by a
cancellation gives its database connection back to the pool, with
asyncpg and aiosqlite, however it was cancelled. Approvals asks each
maker and approver rule on a request context of its own. No migration
and no setting: read [upgrading.md](docs/upgrading.md#281-to-282) before
you deploy.

### Security

- A unit of work cut off by a cancellation gives its database connection
  back to the pool as it closes, within `SETTLE_TIMEOUT` (2 seconds),
  with asyncpg and aiosqlite, however it was cancelled: once, by a
  deadline, or at every wait, by an anyio cancel scope, during its work
  or its close; with asyncpg, the statement it cut is cancelled on the
  server. A connection the pool discards on those drivers gives
  its slot back at once; an asyncpg one closes in a task of its own,
  within the same 2 seconds
  ([Request deadlines](docs/runtime.md#request-deadlines),
  [upgrading.md](docs/upgrading.md#281-to-282), ADR 0048) (audit
  A28-SEC-06).
- Approvals asks each maker and approver rule on a request context of its
  own when an approved command runs, so nothing a rule keeps on it
  reaches another call (audit A28-SEC-07).

## [2.8.1] - 2026-11-18

2.8.1 is a security release of 2.8. With `TENANCY`, live events and
approval requests keep to the tenant they were made in; the staff APIs,
the routes of the ledger and of limits, and approvals' guards of rows
every tenant shares count only the permissions a user holds everywhere
(ADR 0183). An impersonation keeps answers for each user it acts as, and
checks the staff member's right to change users, held everywhere, on
each request. The SAML ACS bounds a response before it checks its
signature (ADR 0181). Typed links spelled out are read as links, and a
CSV formula behind a character that shows nothing is guarded. With
`domainkit.contrib.approvals` installed, one migration: read
[upgrading.md](docs/upgrading.md#280-to-281) before you deploy.

### Added

- `per_tenant=False` on `live_events.stream`, `forward`, and
  `subscribe`: a route that serves every tenant on purpose, such as a
  back office's, hears every tenant's events, its rule alone deciding.
  By default a subscription hears the tenant it is served as
  ([Live committed events](docs/live.md#live-committed-events), ADR 0183)
  (audit A28-SEC-01).
- `everywhere=True` on `HasPermissions` (and `HasObjectPermissions`),
  `HasModelPermission`, `ModelActions`, and approvals' `guard()`
  (`Guard.everywhere`): only the permissions a user holds where no
  tenant is served count, never a member's role, for routes and guarded
  commands over rows every tenant shares. Unset, nothing changes
  ([Rows of no tenant](docs/tenancy.md#rows-of-no-tenant), ADR 0183)
  (audit A28-SEC-04).
- `tenancy.I001`: with `TENANCY` set, `check` names the installed apps
  whose rows every tenant shares, `domainkit.contrib.accounting` and
  `domainkit.contrib.limits`. It is an info, which `check --deploy` lists
  and never refuses
  ([Rows of no tenant](docs/tenancy.md#rows-of-no-tenant), ADR 0183)
  (audit A28-SEC-04).

### Security

- Live events are scoped to the tenant they were committed in: an event
  reaches only the connections served as that tenant, and one committed
  as no tenant only the connections served as none. With `LIVE_FANOUT`,
  the message between processes names the tenant too. Another tenant's
  events no longer count against a connection's buffers. A project
  without `TENANCY` sees no change
  ([upgrading.md](docs/upgrading.md#280-to-281), ADR 0183) (audit
  A28-SEC-01).
- Approval requests are scoped to the tenant they were submitted in:
  they are listed, read, approved, rejected, and cancelled where that
  tenant is served alone, by the routes and from code, and the approved
  command runs in that tenant, whichever tenant the message that runs it
  names. Expiry, erasure, and decisions made inside `all_tenants()`
  commit each request as its tenant alone, a maker's call spends a
  request of the tenant it is served as, and a run checks the seal
  before it serves the request's tenant. The requests table gains a
  nullable `tenant_id`, which the seal covers where it is set: run
  `makemigrations` and `migrate` before the new code serves. A request
  stored before has no tenant, keeps its seal, and is read where no
  tenant is served
  ([Requests and tenants](docs/contrib/approvals.md#requests-and-tenants),
  [upgrading.md](docs/upgrading.md#280-to-281), ADR 0183) (audit
  A28-SEC-02).
- Staff acting as a user (an impersonation) have pages cached per user
  (`cache_page(vary_on_user=True)`) and responses kept for an
  `Idempotency-Key` of their own for each user they act as, apart from
  their own and the user's. A response so kept is about the user too:
  `privacy erase` drops it, and the user's export lists it, withheld. The
  trail still names the staff member, and rate limits, throttles, and
  live connections still count them (audit A28-SEC-03).
- Each request of an impersonation checks the staff member's right to
  change users as they hold it everywhere, whatever tenant the request is
  served as: users belong to no tenant, so a member's role in one keeps no
  impersonation going (audit A28-SEC-04).
- The routes of `domainkit.contrib.limits` and
  `domainkit.contrib.accounting`, and approvals' guards of postings,
  captures, reversals, making superusers, and admin changes, count only
  the permissions a user holds everywhere: a member's role in the tenant
  served reaches none of their rows, nor reads those guards' requests
  through `approvals.view_every_approvalrequest`
  ([Rows of no tenant](docs/tenancy.md#rows-of-no-tenant),
  [upgrading.md](docs/upgrading.md#280-to-281), ADR 0183) (audit
  A28-SEC-04).
- The staff APIs count a staff member's permissions as they hold them
  everywhere: the admin API (users, groups, permissions), the staff APIs
  of `domainkit.contrib.flags` and `domainkit.contrib.webhooks`, the
  audit trail's history (`audit.view_history`), and the admin site's
  models that are not `TenantOwned`. A role in the tenant served opens
  none of them
  ([Rows of no tenant](docs/tenancy.md#rows-of-no-tenant),
  [upgrading.md](docs/upgrading.md#280-to-281), ADR 0183) (audit
  A28-SEC-04).
- `holds_link` reads a name spaced out or bracketed as the link it
  spells, so `TYPED_LINKS = "refused"` refuses it: `example . com`
  (but before a capital), `example (dot) com`, `example<dot>com`,
  `https : //`, white space and new lines around them, and, before `com`,
  `example .com`, `example. com`, `example (.) com` and `example dot
  com`. It reads these in the text as typed, not in the cuts a screen
  may show. Prose whose next word is a top-level domain (`vs. net`,
  `Done. Info sent`, `Rejected . No receipt`) holds none. The docs list
  what it still does not read (audit A28-SEC-05).
- The SAML ACS bounds a response before it checks its signature: 50,000
  nodes, counted on its bytes, no DTD or entity, 32 levels, 32 namespace
  declarations on the path to an element, each of a URI of 128 characters
  at most, and 32 attributes on it, and 32 elements and 16 KiB in a
  `SignedInfo`; it reads the XML as UTF-8. It parses each response in a
  thread of its own, which ends with it, never on the event loop's
  thread, and at most 4 at once on a loop;
  a response that waits more than 5 seconds for one is refused. The
  names lxml keeps for a thread go with it, and the loop serves other
  requests meanwhile. What lxml or signxml raise of a response refuses
  it (`saml_refused`) (audit A28-PERF-03).
- CSV exports guard a formula behind any character that shows nothing:
  white space, a control, a format character (a directional mark, a soft
  hyphen, the Arabic number sign), or another default ignorable code
  point (a variation selector, a tag). Screens, Office documents' checks,
  and CSV cells read one definition of what shows nothing
  (audit A28-ARCH-13).

## [2.8.0] - 2026-11-18

2.8 answers fourteen of a project's fifteen notes on 2.7 (the last,
uvicorn as an extra, waits for 3.0). An act binds the version its page
read: a twin holds `If-Match`, and the digest covers it (ADR 0178). The
admin API's act binds groups by id, a held authorization serves its own
request alone, and making staff and a user's return hold what else the
call changes (ADR 0179). Screens can refuse a link, an address, or a
number a person typed, read as the phone shows it, and a reason past a
line (ADR 0180). An upload route decides its body limit per request and
counts before its rules, its service is given the file as received, and
a Word document's XML is bounded before it is parsed (ADR 0181);
`OfficeCheck` reads a field's name as Word and LibreOffice do, and
checks SVG pictures and mail merges (ADR 0175). The infrastructure layer
may raise a route's problems, and a project chooses the fields users
are named by (ADR 0182). No migration: read
[upgrading.md](docs/upgrading.md#27-to-28) before you deploy.

### Added

- `domainkit.http.problems`: `APIError` and `FieldError`, the problems a
  route raises, in a module of their own that builds no response.
  `domainkit.http.errors` and `domainkit.http` re-export them, the same
  classes, and `domainkit.http.errors` still holds `DomainkitError`:
  every domainkit name 2.7 imported from either still imports (only the
  standard library's `Sequence` and `TYPE_CHECKING` left
  `domainkit.http.errors`). The infrastructure layer may import the
  module: a file gateway refuses a file with the status, code, and field
  error a route would, with no layer of its own
  ([Bytes and streams](docs/uploads.md#bytes-and-streams), ADR 0182)
  (user report D2).

- `AUTH.NAME_FIELDS` (unset): the fields the admin API's `GET
  /users/names` names a user by, as entries tried in order, each a field
  or fields joined by a space; the first that gives text is the name,
  as in `("display_name", ("first_name", "last_name"))`. Each field must
  be a text field `GET /users` shows, among a user's `fields` or as the
  username, or `check` refuses to start (`auth.E012`, a message for each
  case: no such field, never shown, not shown by the model, not text). A
  field that stops being shown, or a value that is not text, gives no
  name, and search still never matches a name. Unset, a user is named by
  `first_name` and `last_name`, as in 2.7
  ([The admin API](docs/auth/routes.md#the-admin-api), ADR 0182) (user
  report D2).

- `AUTH["AUTHORIZATIONS"]["NAMED_PERMISSIONS"]`: the permission keys a
  screen names wherever it would count them, by default
  `TENANCY.ALL_TENANTS_PERMISSION` where it is set. Approving
  `auth.set_groups` or `auth.reactivate`, and the admin API's act of a
  change of groups, show those among what the groups or the user grant
  on a line of their own ("Grants: companies.administer_company"), where
  "readers (…9abc) 3 perms" counted them; a list of keys shows them
  first, so a list cut and counted keeps them. A grant on a single object
  is counted, whatever its key. The line counts as any other under
  `WHOLE` ([What a screen shows](docs/auth/actions.md#what-a-screen-shows),
  ADR 0179) (user report A17).

- `AUTH["STAFF_REUSES_COUNT_AS_PASSWORD_CHECKS"]` (off): a staff
  member's reuses of a user's old passwords count against the user's
  own counts of wrong passwords too, so staff acting together share one
  count of that user's history. Off, as in 2.7, the user's wrong
  passwords never hold back a staff reset, and staff reuses never refuse
  the user's checks ([Each change, authorized as one act](docs/auth/routes.md#each-change-authorized-as-one-act))
  (user report A17).

- `held_groups(names)` (`domainkit.contrib.approvals`): the groups a
  project's own grant names, held as `auth.set_groups` holds them, by id
  with the keys they grant and their grants on objects (`HeldGroup`), to
  compare when the grant is made. `domainkit.contrib.auth.integration`
  names what the screens share (`group_item`, `list_item`,
  `field_label`, `named_permissions`, `named_first`, `grants_digest`),
  and `held_elsewhere` and `refuse_held_elsewhere` (`auth.actions`) let
  an app that holds acts keep a held authorization to its request ([Grants made elsewhere](docs/contrib/approvals.md#grants-made-elsewhere))
  (user report A17).

- `Action(require_if_match=True)` (off by default): asking for an
  authorization of the act, and the act, need `If-Match` naming the
  version the page read; without one, with `*`, or with an empty one,
  `428 precondition_required`, before anything is stored, and the act
  voids nothing. A collection route given such an action is refused
  when declared. `request_action_authorization(..., if_match=...)` lets
  a route of the project's own bind it, refused unless the unit of work
  it lends checked the version; `Action.digest_of(..., versions)`
  computes the digest; a rule's `ask_authorization(..., if_match=...)`
  is given the twin's header; `asked_versions` reads it as a twin does;
  and `authorize_act(..., if_match=...)` sends it to a twin in tests
  ([The version the page read](docs/auth/actions.md#the-version-the-page-read),
  ADR 0178) (user report A25).

- `AUTH["AUTHORIZATIONS"]["TYPED_LINKS"]` (`"shown"`): set to `"refused"`,
  the framework's acts refuse, when asked for, text a person typed that
  holds a link, an email address, or a number to call (`422
  link_not_shown`): an impersonation's reason, a group's new name, the
  text fields a change sets anew on a user but those that identify them
  (with the setting, one sent as stored is left off the screen), a
  rejection's or a cancellation's reason, and what a guard's `show` marks
  `Typed`, as typed and as the phone shows it, cut or escaped; when
  unsure, a number is one to call. A held impersonation whose reason holds one is refused when it
  is submitted, and approving a request whose typed text holds one is
  refused; the admin API refuses a group named so, with or without its
  act; rejecting and cancelling check their own reason only ([Text a
  person typed](docs/auth/actions.md#text-a-person-typed), ADR 0180) (user
  report A17).

- `domainkit.contrib.auth.screens`: `Typed` marks text a person typed for
  `laid_out` to check; `holds_link(text)` says whether text holds a link,
  an address, or a number, read as a person reads it (full-width and
  look-alike dots, characters drawn as nothing, `example[.]com`, letters
  of other scripts that read as Latin); `check_typed(text)` checks text
  where it is typed; a project's own checks register on `on_typed_text`;
  `typed_field` (`domainkit.contrib.auth.integration`) marks a user's
  field as another app's screen shows it.
  `.github/scripts/screen_data.py` refreshes the top-level domains and the
  letters from IANA and Unicode at each release, and the package's license
  reads `MIT AND Unicode-3.0` (user report A17).

- `command_route` and `upload_route` take `before_rules=`: FastAPI
  dependencies that run before the route's rules, on the act and on its
  twin, the requests the rules refuse included. On an upload route they
  count a request before a rule reads its body (`DeviceSigned` does); a
  command route's body is read by FastAPI before any dependency.
  `dependencies=` keep their place, after the rules, on the act alone
  ([Dependencies before the rules](docs/resources.md#dependencies-before-the-rules),
  ADR 0181) (user report U7).

- `upload_route(body_limit=...)` may be decided per request, a callable
  of the request and the aggregate as `max_size` is, decided before the
  body is read, on the act and on its twin: a bound that is a setting is
  read once, when the request comes. The body is held to it from its
  first read, and the file to it too; what reads the body before the
  route decides is held as on a command route without `body_limit`, and
  a probe for a disconnect made before the route decides takes no
  message and fixes no limit. A rule that reads the body
  says so with `reads_body = True` (`DeviceSigned` does), and such a
  route refuses it when it is declared (`ImproperlyConfigured`)
  ([Bounds decided per request](docs/resources.md#bounds-decided-per-request))
  (user report U7).

- An `upload_route`'s service that names a `received` parameter is given
  the file as received, a `ReceivedUpload` open at its start, to read
  what it holds without reading the storage again; the route closes it
  once the service is done, however it ends. `ReceivedUpload.store`
  takes `keep=True`, which leaves the temporary file open once stored
  ([The file received](docs/resources.md#the-file-received)) (user report
  U7).

### Changed

- The layer rules let the infrastructure layer import
  `domainkit.http.problems` (`domainkit.architecture.ALLOWED_MODULES`),
  but only the names its `__all__` lists: `from domainkit.http.problems
  import HTTPException` is refused. The rest of `domainkit.http.errors`
  stays forbidden there, the application and domain layers import
  neither, and `domainkit.http.client` and `domainkit.http.uploads` are
  held as in 2.7 (ADR 0003's amendment of 2026-11-17) (user report D2).

- `APIError` and `FieldError` are defined in `domainkit.http.problems`,
  so tracebacks, the body of the mail reporter's report
  (`domainkit.http.problems.APIError was raised at ...`), and tracing's
  `error.type` name that module, not `domainkit.http.errors`: a filter
  or an alert on the old name needs the new one
  ([upgrading.md](docs/upgrading.md#27-to-28)) (user report D2).

- `GET /users/names` strips the names it joins: a first or last name of
  white space alone no longer makes a name of spaces, and a padded one
  is answered without its padding (user report D2).

- The admin API's act of a change of groups shows each group added as
  approvals does, "Adds: readers (…9abc) 3 perms + 2 object grants",
  where it showed the names alone. With `WHOLE` on, fewer groups fit one
  act: add them in steps. A username, an address, or a number another
  user has is refused at the twin (`409`), before the staff member
  confirms the change (user report A17).

- Once one route decides its body limit per request,
  `RequestBodyLimitMiddleware` checks a declared length before routing
  against 1 GiB, the most a route may decide, and each route's own limit
  at the first read of its body: a request to a route that never reads
  its body is answered as the route answers (`200`), where a declared
  length past every route's limit was `413` before routing. Every body
  read is still held to its route's limit
  ([Bounds decided per request](docs/resources.md#bounds-decided-per-request))
  (user report U7).

### Fixed

- `OfficeCheck` reads an XML part with a comment or an instruction before
  its root, as a drawing program writes an SVG (`<!-- Generator: ... -->`
  first). 2.7 refused the document as `unreadable_file`
  ([Checking documents](docs/uploads.md#checking-documents)) (user report
  U8).

### Security

- `DOCX`, `XLSX` and `PPTX` (`OfficeCheck`) read a Word field's name as
  Word and LibreOffice read it, in a field's runs and in `w:fldSimple`:
  in any case, past white space, invisible marks (a zero-width space, a
  byte order mark, a soft hyphen, a directional mark), backslashes and
  quotes, straight or curly. `\INCLUDEPICTURE "http://..."` and
  `"INCLUDETEXT" "http://..."` passed, and LibreOffice 24.2 imports both
  as the field; a `HYPERLINK` so written is held to `http`, `https` and
  `mailto` too ([Checking documents](docs/uploads.md#checking-documents),
  ADR 0175) (user report U8).

- `OfficeCheck` reads an SVG picture whatever its name or type, by its
  bytes too, inflated if it is gzip, and refuses one that
  loads anything but a fragment of itself or a `data:` URL: an `href` or
  `xlink:href` (on any element, whatever its namespace), CSS's `url()`
  and `@import`, an `<?xml-stylesheet?>`, or a `data:` URL holding an SVG
  that does. LibreOffice 24.2 drew a local file an SVG's `href` named
  into the PDF it made of a document 2.7 took
  ([Checking documents](docs/uploads.md#checking-documents), ADR 0175)
  (user report U8).

- `OfficeCheck` refuses a Word mail merge that names its data source or a
  connection to one (`w:connectString`, `w:query`, `w:dataSource`,
  `w:headerSource`, `w:odso`'s `w:udl` and `w:src`), as it refuses a
  relationship to one: Word connects to it when the document opens, and
  2.7 took it with no relationship
  ([Checking documents](docs/uploads.md#checking-documents), ADR 0175)
  (user report U8).

- The admin API's act binds each group a change adds by its id, the keys
  it grants, and its grants on objects, and each it takes away by its
  id, as approvals' `auth.set_groups` does. It bound their names: with
  `AUTH.AUTHORIZATIONS.HELD_TTL`, a group renamed while the change
  waited, and another named so, was added with the confirmation kept
  for the first, though the phone had shown "Adds: readers". An
  authorization of a change of groups asked for under 2.7 is refused
  once; every other still binds ([upgrading.md](docs/upgrading.md#27-to-28),
  ADR 0179) (user report A17).

- An authorization held for approval serves its own request alone: a
  call whose command changed since (a user made active again who was put
  in a group meanwhile) is refused (`403 action_not_authorized`) where it
  would wait on or submit another request, and an approved request it is
  not kept for, or whose time is up, is passed over. It submitted one, and
  the authorization held for the first, which still waited, made it once
  approved (ADR 0179) (user report A17).

- `PATCH /users/{id}` and `POST /users` refuse a username, an address
  that identifies users, or a number another user has before the
  `on_admin_change` checks: the commit refused it after approvals' hold
  had spent the approval. A value the user holds already is not checked
  again; one taken between the check and the commit is still refused by
  the commit, the approval spent (ADR 0179) (user report A17).

- An act binds the version its page read, not only the record as its
  twin reads it. A reviewer opened file A, the company stored B under
  its name, and the twin bound B, which the phone showed in the same
  lines: B was approved. A twin of an act on one aggregate now holds
  `If-Match` as its act does: an aggregate at none of the versions it
  names is `412 precondition_failed`, after the rules and the reach
  check and before the phone is asked, and again where `show` and
  `binds` read. The digest covers those versions, so an act sent
  without the same `If-Match`, or with another, is refused (`403
  action_not_authorized`) and voids the authorization; a `binds` that
  loads the record at another version voids it too (`412`). A twin
  documents the header in OpenAPI, and takes one tag (`422` for
  several). Approvals' approve, reject, and cancel twins pass it on. An
  act whose unit of work is not held to the version its authorization
  holds is refused, never made on another. A twin asked without
  `If-Match` binds as in 2.7, and authorizations stored before hold
  ([upgrading.md](docs/upgrading.md#27-to-28),
  [The version the page read](docs/auth/actions.md#the-version-the-page-read),
  ADR 0178) (user report A25).

- `auth.set_staff` and `auth.reactivate` hold what else the call sets
  (`values`: an address, a number, a flag), but what the user holds
  already, which the approver sees and the approval binds; a text staff
  typed there is checked as typed text (ADR 0180). They held the grant
  alone, and the approval was spent by a call that also set a number no
  approver saw. A request of 2.7 is still found and spent by a call that
  sets nothing else (ADR 0179) (user report A17).

- With `AUTH["AUTHORIZATIONS"]["WHOLE"]` on, a rejection's or a
  cancellation's reason longer than a line is refused at its twin (`422
  too_much_to_show`), as an impersonation's reason is: the phone cut it,
  though the maker reads it whole. Off, it is cut, as in 2.7
  ([upgrading.md](docs/upgrading.md#27-to-28), ADR 0180) (user report
  A17).

- `placeholders` and `fill_docx` bound the XML they parse, and what
  `fill_docx` writes in it, in the process that calls them:
  `ArchiveLimits(max_xml_bytes=12 MiB, max_nodes=1_000_000)`, the
  content types and the parts filled in all, counted before anything is
  parsed, a paragraph's placeholders before they are read, and each
  value's bytes, and three nodes for each of its line breaks and tabs,
  before it is written. A Word document of 340 KB that `OfficeCheck`
  takes, holding 16 MiB of empty paragraphs, took 546 MiB of memory in
  `placeholders`; it is refused at once, and a call takes 340 MiB at
  most, measured on XML written to cost the most (66 MiB for a formatted
  document of LibreOffice's at the bound). Calls at once add up: the docs
  show a limiter that bounds them. Formatted text reaches the
  bounds at some 270 to 330 pages, plain text at some 2,100: a document
  past them, which 2.7 filled, is refused; give larger `ArchiveLimits`.
  Each call parses in a thread of its own, about 0.4 ms, so the names
  lxml keeps for a thread go with it, where a pool's thread grew by 700
  MiB over 80 documents of distinct names. The files not filled are
  inflated a piece at a time, and only as `fill_docx` writes them back,
  where 2.7 held them all, 256 MiB at most, for the whole call
  ([The XML parsed](docs/documents.md#the-xml-parsed), ADR 0181) (user
  report U7).

## [2.7.0] - 2026-11-17

2.7 answers thirteen of a project's fourteen notes on 2.6 (the last,
uvicorn as an extra, waits for 3.0). A confirmed or approved act now
does no more than the person saw: approval screens show everything an
act does, whole or counted, and name people (ADR 0173); an approved
group grant is bound to the group's id and grants, reactivation and a
group's permissions are held, and checks run before the hold (ADR 0172);
an act can bind the record it decides on, a held act keeps its
authorization, and each act may name its own methods (ADR 0174). PDFs
are decoded within a budget, through one policy shared by `overlay_pdf`
and `PdfCheck`, and `OfficeCheck` reads every part a reader follows
(ADRs 0175, 0176). Tenancy lets a key reach every tenant and names a
domain's own keys (ADR 0177). Auth's authorizations table gains three
nullable columns: read [upgrading.md](docs/upgrading.md#26-to-27) before
you deploy.

### Added

- `AUTH["AUTHORIZATIONS"]["WHOLE"]` (off): the framework's acts show what
  they do whole on a phone's screen, or are refused when asked for (`422
  too_much_to_show`): `auth.admin_change`, `approvals.submit`, and
  `approvals.approve`, never for the name of the user or group they are
  on. With `APPROVE_ACTION` on, a change of the admin API that approvals
  would hold is refused at its twin when the approver's screen could not
  show it whole (auth's new `on_admin_screen` hook), and a request whose
  approval could not be shown whole is refused when it is submitted, so
  none waits for an approval nobody could confirm. Rejecting and
  cancelling are never refused for what they show ([What a screen shows](docs/auth/actions.md#what-a-screen-shows),
  ADR 0173) (user reports A22, A23).

- `domainkit.contrib.auth.screens`: `laid_out(details)` lays out an act's
  labelled values on a screen's six lines, a list over as many lines as it
  takes ("Adds", "Adds (2)"), so that two different texts never show
  alike (a backslash doubled, a text item with a comma quoted), and
  refuses what does not fit whole (`TooMuchToShow`, `422
  too_much_to_show`), or with `whole=False` cuts it and counts it.
  `named(name, id)` shows what an act is on by its name, cut to fit, and
  the end of its id (user report A22).

- `guard(show=...)` (and `Guard.show`): what a person deciding a request
  is shown of its command, in place of its arguments by name, a plain or
  `async` function that may read the database. The holds of users
  (`auth.grant_superuser` and those `ADMIN_APPROVALS` names) show the user
  by name and id, read when shown and never stored with the request, and
  an impersonation's "Stated reason" (user report A23).
- A hook takes an order: `on_x(function, order=...)` runs it before
  (below 0) or after (above 0) the hooks registered without one,
  whatever their domains; those of one order keep `INSTALLED_DOMAINS`
  order ([extension-points.md](docs/reference/extension-points.md#lifecycle-readiness-and-checks),
  ADR 0172) (user report A19).
- `on_admin_group_change` (`domainkit.contrib.auth.gates`): the admin
  API's group routes and their twins call it with the staff member, the
  group, and a `GroupChange` (`group_create`, `group_rename`,
  `group_permissions`, `group_delete`; the name given, the permissions
  added and taken away), so a project can refuse a group's change as it
  refuses a user's ([the admin API](docs/auth/routes.md#staff-hand-out-only-what-they-have))
  (user report A19).
- `APPROVALS.ADMIN_APPROVALS` holds two more changes: `auth.reactivate`,
  making a user who holds access active again (staff, a superuser, a
  member of a group, or granted a permission, directly or on an object),
  whose request holds what they come back with, and
  `auth.set_group_permissions`, granting a group a permission, which the
  group's members do not decide. Hold the latter with `auth.set_groups`:
  `check` warns where it is held alone (`approvals.W001`, in staging and
  production). Grants made outside the admin API need guards of the
  project's own, as the page now says
  ([Changes of the admin API](docs/contrib/approvals.md#changes-of-the-admin-api))
  (user reports A20, A21).
- `AdminChange.last_check`: the admin API's own check that only the
  change makes (a password the user had before), run once, when the
  change will surely be made; approvals' hold runs it under the approved
  request's lock, before spending it (user report A19).
- What approving `auth.set_groups`, `auth.reactivate`, and
  `auth.set_group_permissions` shows says what each grants in words:
  each group added by name, the end of its id, and how many permissions
  and grants on objects it holds, as many on a line as fit; a user's
  return with its flags, groups, and counts; a group by its name now. A name too long is cut beside the
  id, never refused under `WHOLE`. `on_admin_group_screen`
  (`domainkit.contrib.auth.gates`) lets approvals refuse, at a group's
  twin, a held grant its approver could not see whole (user reports A21,
  A23).
- `ObjectGrant.expires_at`: when a grant on an object ends, which
  `domainkit.contrib.objectpermissions` gives; not compared.
  `ObjectGrant.lasting` keeps a grant held twice once, with its latest
  end, whatever the order, as `object_grants` now does (user report
  A21).

- `TENANCY.ALL_TENANTS_PERMISSION` names a permission key that reaches
  every tenant: staff who hold it everywhere change, and act as, through
  the admin API, members of companies they do not belong to who hold no
  key there they lack everywhere; under `MEMBERSHIP` alone, every member.
  Unset, as before, staff change only the members of tenants they belong
  to, and a back office needed a superuser. ADR 0177 (user report D3).

- `TENANCY.MEMBER_GRANTS`, a function of the user and a tenant id,
  answers what a member's roles grant there whatever the tenant's state.
  The admin API adds it to `MEMBER_PERMISSIONS`' answer, never in its
  place, so staff who hold a suspended company's looking keys no longer
  take over an owner who holds everything once it is reactivated.
  ADR 0177 (user report D3).

- `MemberActions(..., keys={"invite": "organizations.add_membership"})`
  names the key of an action of the domain's own whole, where the
  model's (`companies.invite_company`) names nothing; `ModelActions`
  takes `keys` too. Under `keys`, a route of an action it does not name,
  other than `view`, `add`, `change`, and `delete`, is refused when
  declared. ADR 0177 (user report D3).

- `check` names each `Throttle` on a route served as a tenant that says
  neither `per_tenant=True` nor `per_tenant=False` (`tenancy.W001`, in
  every environment): it counts per tenant, so moving routes under a
  tenant multiplied a person's limit by their tenants, unseen.
  `Throttle(per_tenant=None)`, the new default, counts as `True` did.
  ADR 0177 (user report D3).

- `EveryWord(finder)` (`domainkit.http`) asks a `search_through` finder
  with every word of a search at once too, where a word alone reached
  `max_reference_matches`: "ada lovelace" finds Ada Lovelace's rows
  though each word names more users than the bound, which asked per word
  missed. ADR 0177 (user report D2).

- The admin API's `GET /users/names` answers the page `GET /users` does,
  with each user's id, username, name, and identifiers only, not their
  groups, permissions, or other fields, and nothing `/users` hides.
  ADR 0177 (user report D2).

- `domainkit.http.uploads.Upload`, the type `save_upload` and
  `receive_upload` take, is public: a file gateway of the infrastructure
  layer takes its route's file as it is without naming Starlette's
  `UploadFile`, which the layer rules keep out. ADR 0177 (user report
  D2).

- `Action(binds=...)` binds an act to the record it decides on:
  `binds(command, uow)` reads it (an aggregate's `version`, the fields
  the act decides on) in the act's unit of work, where `show` reads when
  the authorization is asked for, and again when the act's service
  opens its unit of work: an act that binds reads and decides in one
  committed transaction, and a second block or commit is refused
  (`ImproperlyConfigured`). The digest the phone signs covers what it
  read; the act refuses a record that reads otherwise, `409
  action_record_changed` (`ActionRecordChanged`), and voids the
  authorization, as it does a record gone (`NotFound`). An approval
  confirmed for one file or one submission no longer decides on another
  stored under the same id. The authorizations table gains a nullable
  `bound` column: run `makemigrations` and `migrate`
  ([upgrading.md](docs/upgrading.md#26-to-27),
  [The record it decides on](docs/auth/actions.md#the-record-it-decides-on),
  ADR 0174) (user report A24).

- `AUTH.AUTHORIZATIONS.HELD_TTL` (off by default, 7 days at most) keeps a
  confirmed authorization while its act waits for approval
  (`approval_pending`, a guard `by_maker` such as `ADMIN_APPROVALS`'s),
  for that request, while it waits or is approved and not yet run: the
  maker's call once approved spends it, without a second confirmation,
  and a request rejected, withdrawn, or expired ends it.
  `hold_authorizations(until, held_for=...)` and the `on_held_act` hook
  do the same for code that holds an act of its own. The authorizations
  table gains nullable `held_until` and `held_for` columns
  ([Held for approval](docs/auth/actions.md#held-for-approval), ADR 0174)
  (user report A17).

- `AUTH.AUTHORIZATIONS.ACTIONS` gives each act, by its purpose, its own
  `METHODS` and `TTL`: the framework's (`auth.admin_change`,
  `approvals.approve`, ...), which took the settings every act takes,
  and the project's. `check` refuses a purpose no registered action has
  (`auth.E112`)
  ([Each act its own methods and lifetime](docs/auth/actions.md#each-act-its-own-methods-and-lifetime),
  ADR 0174) (user report A17).

- `GET /app-sign-in/requests?withdrawn=true` lists the asks a session
  withdrew unanswered, until `REQUEST_TTL` after they were asked, each
  `"withdrawn": true`: an app opened without the push reports them, as
  the push let it. The list without it is as before
  ([Withdrawing a request](docs/auth/ciba.md#withdrawing-a-request),
  ADR 0174) (user report A17).

- `placeholders(document)` (`domainkit.documents`) lists the
  placeholders of a Word document, each once in the order written, and
  the braces that make none, as `fill_docx` reads them: the same parts
  and grammar, within `ArchiveLimits` (`Placeholders`)
  ([Listing the placeholders](docs/documents.md#listing-the-placeholders),
  ADR 0176) (user report U2).

- `fill_docx` takes `allow_missing` and `allow_malformed`: a draft leaves
  a placeholder without a value, or braces that make none, as written,
  for a preview of what is left to fill or fix. The defaults stay strict
  ([Drafts](docs/documents.md#drafts),
  ADR 0176) (user report U5).

- `clean_html` keeps less when asked: `styles=False`, or a set of the
  properties it keeps; `images=False`; and `classes`, the class names
  kept by tag, for an editor that aligns by class. A style property
  beyond its own list is refused, never kept
  ([A narrower allowlist](docs/documents.md#a-narrower-allowlist),
  ADR 0176) (user report U2).
- `upload_route` decides its `types`, `max_size`, `storage` and
  `directory` per request: each may be a callable of the request and the
  aggregate the route reached (`None` on the collection), sync or async,
  run once the reach holds and before the body is read, on the act and
  its twin. A `max_size` so decided needs `body_limit`. `upload_route`
  takes `dependencies=` as `command_route` does, run on the act and never
  on its twin
  ([Bounds decided per request](docs/resources.md#bounds-decided-per-request),
  ADR 0175) (user report U3).
- `receive_upload(remember=...)` names who receives a file: a file its
  checks took under that name in the last 30 minutes, of the same content
  and checks, is not checked again. The verdict is kept in the default
  cache, signed with `SECRET_KEY`. The act of an `upload_route` whose
  rule asks for an authorization takes the verdict its twin's check gave
  the same caller: one check process per confirmed upload, not two
  ([uploads.md](docs/uploads.md#bytes-and-streams), ADR 0175) (user
  report U5).
- `DEVICES.CONTENT_DIGEST`: a signed request may say its body's SHA-256
  in `Content-Digest` (RFC 9530), and its signature is then checked
  before its body is read. `"required"` refuses a request that does not,
  its body unread; `"optional"`, the default, checks it as before
  ([The body, read last](docs/auth/devices.md#the-body-read-last),
  ADR 0175) (user report U5).

### Changed

- The `kafka` extra accepts aiokafka up to 0.15 (`>=0.12.0,<0.16.0`),
  tested with 0.15.0.

- The projects `init` writes take ruff `>=0.17.3,<0.18`, the range
  domainkit's own code is checked with.

- CI and the release build run Poetry 2.4.3 (`make install` asks for
  Poetry 2.4): 2.2.1 wrote a crafted wheel's files outside its target
  (CVE-2026-34591), and its dulwich had nine advisories. CI audits the
  build's hash-pinned tools too.

- `auth.admin_change`'s screen names flags and fields as a person reads
  them ("Superuser: yes", "Email", "Display name", not `is_superuser:
  true`), shows the user or group with its id, and puts a list of groups
  or permissions over as many lines as it takes ("Adds", "Adds (2)")
  before it counts what does not fit. An item that holds a comma is
  quoted, and a backslash is doubled ([upgrading.md](docs/upgrading.md#26-to-27))
  (user report A22).
- The admin API's twins run the `on_admin_change` checks (a group's
  twins, the `on_admin_group_change` checks) with `AdminChange.asking`
  true, so a change the project refuses is refused before the staff
  member confirms it; approvals' hold submits and spends nothing there.
  A check that writes should write nothing while `asking`
  ([upgrading.md](docs/upgrading.md#26-to-27)) (user report A17).

### Fixed

- Approvals' hold of an admin change runs after the project's
  `on_admin_change` checks (`HOLD_ORDER`, 100), whatever the domains'
  order, and compares a password with the user's history
  (`AUTH.PASSWORD_HISTORY`) once it finds the approved request, before
  spending it: a change refused there no longer spends the staff
  member's approval (user report A19).
- The admin API declares each route's staff rule among its route
  dependencies, so a check a project adds with `select_routes` runs after
  the admin API's rules, not for anyone before them; the page says where
  a rule taken as an endpoint's parameter runs
  ([Rules on the framework's routes](docs/auth/routes.md#rules-on-the-frameworks-routes))
  (user report A17).

- `renderer()` with no `DOCUMENTS["RENDERER"]` raises
  `RendererNotConfigured`, an `ImproperlyConfigured` as before and a
  `RendererUnavailable`: a request that needs a renderer where none is
  set is answered 503 `renderer_unavailable`, not 500. It is still
  logged as an error and sent to `ERROR_REPORTERS`, as the 500 was, once
  a process (and once in a process forked from it), at the first call:
  a missing setting is a deployment's mistake
  ([The renderer](docs/documents.md#the-renderer), ADR 0176)
  (user report U5).

- `fill_docx` reads a document's parts in a stable order, whatever order
  its content types list them in: the body, the headers, the footers,
  the footnotes, then the endnotes, each kind by part name. So
  `PlaceholderError.malformed` lists the braces in that order, as
  `placeholders` does (ADR 0176) (user report U2).
- `ReceivedUpload.store` drops its temporary file when `STORAGES` has no
  alias it is given; the file stayed open. An `upload_route` looks its
  storage up, and checks its directory, before it reads the body: both
  raised once the file was received and checked
  ([Bounds decided per request](docs/resources.md#bounds-decided-per-request))
  (user report U3).

### Security

- Approvals' screens no longer cut a list with no count. A grant of 30
  permission keys showed one line of JSON cut after three keys, and a
  user by id: a list now goes over the lines left, item by item, whatever
  its items (an object or a list as compact JSON), and its last line says
  how many more; the user a held change of the admin API is about shows
  by name and id. A new line and a backslash followed by `n` no longer
  show alike. With
  `AUTH["AUTHORIZATIONS"]["WHOLE"]` on, such a request is refused rather
  than counted (ADR 0173) (user report A23).
- An approved `auth.set_groups` request grants the groups it held, not
  their names. It held the names alone, and the call made once it was
  approved joined whatever group had the name then: a powerful group
  renamed to the approved name, or a group deleted and made again,
  passed the second person's check. `SetGroups` holds each group added
  by id with the permissions it grants and its grants on single objects
  (`groups`, `HeldGroup`); a group renamed, made again, or granted other
  permissions or objects since (or a grant renewed to another date)
  makes another request, which shows what it grants. A request of 2.6 approved and not yet made is approved
  again ([upgrading.md](docs/upgrading.md#26-to-27), ADR 0172) (user
  report A21).
- `auth.set_staff` holds making a deactivated staff member active again
  where `auth.reactivate` is not held: `{"is_active": true}` gave staff
  back with no approval. With both held, a call that makes a user staff
  and active again is refused (`403 approval_required`) (user report A21).
- A deactivated superuser made active again through the admin API is a
  superuser made: with `APPROVALS.SUPERUSER_APPROVALS`, it is refused
  (`403 approval_required`), and it passed with no approval (user report
  A21).
- The admin API compares a password with the user's history only when
  the change is about to be made, and a reuse costs a try. One
  confirmation tested guess after guess against the history at no rate.
  Now nothing is compared while a check refuses the change or its
  approval waits, and, where an approval is spent, only by the call that
  claims it, under its lock, so calls made at once on one approval are
  one guess; every other password gets the same answer. Once compared,
  a reuse is refused, spends the change's authorization
  (`AUTH.ADMIN_ACTION`), and counts against the staff member's guesses
  at that user's passwords (`AUTH.LOGIN_RATE`, `ACCOUNT_LOGIN_RATE`;
  `429 rate_limited` past them), apart from the user's own login counts.
  With `AUTH.ADMIN_ACTION`, such a call spends its authorization before
  anything is checked, so calls sent at once on one confirmation make one
  comparison and spend no approval they cannot use (user report A17).

- `overlay_pdf` and `page_sizes` (`domainkit.documents`) decode
  `max_decoded` bytes at most, in all, 32 MiB by default: the object
  streams of each PDF, and the content of each page laid over and of its
  overlay. Each is decoded before it is used, under pypdf's limits on
  deflate, LZW, run-length, and Brotli lowered to what is left, for the
  call only (pypdf keeps them per context), so a PDF that inflates past
  the budget is refused when it runs out, not decoded whole: a 170 KB PDF
  became 168 MB in one preview. pypdf bounds no other filter, and decodes
  LZW, run-length, ASCIIHex, and ASCII85 in Python, at up to 94 MiB of
  memory and 0.6 seconds a MiB they read: a stream's filters are read
  first, and it is refused unread unless its filters are those a page's
  content uses, one of those four at most, first, with no predictor
  (deflate then ASCII85 took a 31 KB PDF to 2.8 GB); and the streams
  decoded in Python store `max_decoded / 32` bytes in all, with LZW
  `max_decoded / 512` (64 small ones took 17 seconds a call, LZW clear
  codes 11 seconds a MiB). The cross-reference sections are counted where
  pypdf reads them, 32 at most (500 took pypdf 47 seconds); their streams
  list 65,536 entries at most, or one for each 512 bytes of
  `max_decoded`, each decoded to 8 bytes an entry, with `FlateDecode`
  only. A damaged file whose table pypdf would rebuild, decoding every
  object stream unchecked, is refused, as are an object stream held in
  another (31 KB took 2.9 GB), an object held in a stream the budget did
  not decode, a file that needs more than 32 searches for missing
  objects (20,000 took 406 seconds), and a stream that cannot be
  decoded. A page laid over is written back
  deflated. A PDF that decodes past 32 MiB, which 2.6 laid over, is
  refused: raise `max_decoded` for it
  ([What a PDF may decode](docs/documents.md#what-a-pdf-may-decode),
  ADR 0176) (user report U6).
- `CHECKED_PDF` (`PdfCheck`) decodes each page's content in the check's
  process and refuses a PDF whose pages' contents decode to more than
  `max_content` (64 MiB, new) in all, a stream drawn twice counted
  twice. A 170 KB file of twenty pages, each 8 MiB of spaces deflated,
  passed, and laying text over it made 168 MB. The check opens and
  decodes a PDF by the policy `overlay_pdf` decodes with, now in
  `domainkit.inspection` (`bounded_reader`, `DecodeBudget`,
  `filters_refused`; ADR 0176): a predictor (292 KB padded to 3.8 GB), a
  filter pypdf runs in Python but first or past its share (60 KB of
  deflate then ASCII85 made 5.7 GB; 2.5 KB of LZW took 11 s), an
  image's filter, and more than 32 cross-reference sections are refused,
  and the deadline is read after each stream. A PDF of more content,
  which 2.6 took, is
  refused: give `PdfCheck(max_content=...)` a bound of your own
  ([Checking documents](docs/uploads.md#checking-documents), ADR 0175)
  (user report U6).
- `DOCX`, `XLSX` and `PPTX` (`OfficeCheck`) refuse a Word field that
  pulls content in or runs a program when it never ends, or when its
  instruction, or part of it, is a tracked deletion (`w:delInstrText`),
  read with and without the deletion; a `HYPERLINK` field to a file or a
  share; a VML picture, fill or stroke whose `src`, `o:href` or
  `o:althref` names a source, or whose `o:relid` names a hyperlink's
  relationship; and any of these in a part a relationship names, whatever
  its content type says (a header named `header2.png`), when its bytes
  start as XML does. Each passed, and a converter may fetch it
  ([Checking documents](docs/uploads.md#checking-documents), ADR 0175)
  (user report U5).
- `DeviceSigned` looks the signing device up from the headers before it
  reads the body, and refuses a request that names no device of the
  caller's unread. It read the whole body first, up to the route's
  limit, for any session ([The body, read last](docs/auth/devices.md#the-body-read-last),
  ADR 0175) (user report U5).

## [2.6.0] - 2026-11-17

2.6 follows up 2.5. The project's own code can take an approval
request's steps without an action authorization, and a route of
approvals' rules that would take them with another request's
authorization is refused when it is declared (ADR 0163, amended). An
upload check's lazy refusal, and any `APIError`'s lazy detail, are
answered in the caller's language (ADR 0167, amended). A fork no longer
catches domainkit's logging thread in the middle of a write, nor
deadlocks against `dictConfig` (ADR 0051, amended). No table changes;
read [upgrading.md](docs/upgrading.md#25-to-26) for the one change a
route may meet.

### Added

- `record_submission`, `record_approval`, `record_rejection`, and
  `record_cancellation` (`domainkit.contrib.approvals`) are public: the
  project's own code (a periodic task, a management command, an event
  handler) submits, approves, rejects, and cancels with them, asking for
  no action authorization whatever `APPROVALS.SUBMIT_ACTION`,
  `APPROVE_ACTION`, `REJECT_ACTION`, and `CANCEL_ACTION` say. The routes,
  and the services they run, keep asking for one. The functions refuse
  all the services refuse but the authorization, and trust their caller
  for who acts, as every service of approvals does: never call them from
  a route a user reaches. A `ResourceRouter` route of approvals' rules
  (`RequestActions`, `ApproveAction`, `RejectAction`, `CancelAction`,
  `SubmitAction`) that runs one, or another step's service, is refused
  when it is declared: its rule takes any authorization of the act, and
  only the step's own service binds it to the request
  ([From the project's own code](docs/contrib/approvals.md#from-the-projects-own-code),
  ADR 0163) (follow-up of 2.5.0).
- `LazyString.source()` names the lookup that makes a lazy string
  (`"gettext"`, `"ngettext"` or `"pgettext"`) and its arguments, without
  reading the settings ([i18n.md](docs/i18n.md#your-own-messages)); it
  is None for a string of another function. An `APIError` takes a lazy
  string as its detail, and a `FileRefused` as its message (follow-up of
  2.5.0).

### Fixed

- An upload check that refuses a file with a lazy string
  (`gettext_lazy`, `ngettext_lazy`, `pgettext_lazy`) is answered 422 in
  the caller's language, as a domain error's lazy message is, and logged
  in English, as a plain refusal is
  ([uploads.md](docs/uploads.md#checks-of-your-own)). It was a 500 for
  every file it refused: the check's process has no settings to make the
  string text. The process now sends the lookup and its arguments, and
  the application makes the string again, as ADR 0167 now says
  (follow-up of 2.5.0).
- An `APIError` whose detail is a lazy string, `UploadRefused`
  included, is answered with its text in the caller's language, as a
  domain error's lazy message is since 2.5.0
  ([responses.md](docs/reference/responses.md#raising-an-error)). It was
  answered with its code in words, in every language (follow-up of
  2.5.0).
- An upload check's refusal that is not UTF-8 (the file's own text,
  decoded with `surrogateescape`) refuses the file as one that could not
  be read, 422 `unreadable_file`; it was a 500. A line break or another
  control character in a refusal becomes a space or is dropped, so that
  it is one line in the log (follow-up of 2.5.0).
- `ImproperlyConfigured` raised in an upload check's process (a missing
  library, or a check that reads the settings, as
  `gettext_lazy(...).format(...)` does) is raised as "A check of an
  upload, in its process: ...", and logged at `ERROR` with where the
  check raised it. It read "Set the DOMAINKIT_SETTINGS_MODULE
  environment variable.", as if the application had no settings, and
  nothing was logged (follow-up of 2.5.0).
- A process forked while domainkit's logging thread wrote to a buffered
  stream (standard output on a pipe, a file) no longer hangs. The child
  inherited the stream's lock held, by a thread it does not have, and
  waited forever at its first write; its own logging thread's lines were
  lost with `reentrant call` errors. `gunicorn --preload`,
  `multiprocessing`'s `fork` start method, and a project's own
  `os.fork` could all hit it. A fork now takes `logging`'s lock first,
  as Python's own hook does, waiting while it holds nothing, so a
  `dictConfig` under way finishes first. Then it waits for the writes in
  progress through the handlers behind a `BackgroundHandler`: it takes
  each handler's lock, which `logging` holds while the handler writes,
  and the logging thread starts no other record until the fork is done.
  These waits end `FLUSH_TIMEOUT` after the fork has `logging`'s lock; a
  write still going on then, on a stream that stays blocked, is left to
  it. Meanwhile other threads that need `logging`'s lock wait for the
  fork. The fork takes domainkit's own lock last, as `dictConfig` does: a
  fork while another thread configured logging could wait for it in a
  circle. The fork takes a handler's lock only if it is a thread's
  lock, which the child renews, one a handler makes itself included; a
  lock shared between processes (a `multiprocessing` one) is not taken,
  and keeps them apart as before
  ([runtime.md](docs/runtime.md#writing-logs-off-the-loop))
  (follow-up of 2.5.0).

## [2.5.0] - 2026-11-16

2.5 answers a third report from the project that runs an identity
service on domainkit. A use case can be an act, twins of one path name
their method, and the admin API's changes and an approval request's
steps can be acts (ADRs 0161 to 0163). A signed-in session can withdraw
what it asked the phone, its asks are counted per user, and each kind of
request is pushed with its own words (ADR 0164). An operator can prove a
superuser's address or promote a proved account, and a number given at
signup with an address is proved by its own code (ADRs 0165 and 0171).
A domain layer may mark its texts for translation (ADR 0166). Uploads are
checked whole before they are stored, and a resource can take a file
(ADR 0167). `domainkit.documents` renders, fills, and lays out documents
(ADR 0168). Granian keeps to the HTTP versions set, FCM's refusals are
told apart, write-once stores can be probed, clamd can be reached over
TLS, and dropped files are removed (ADR 0169). A resource's items can be
tenants, and lists can name what they refer to (ADR 0170). No table
changes. Deploy the workers before the web processes, and read
[upgrading.md](docs/upgrading.md#24-to-25) for what else a project
changes.

### Added

- A domain layer may import `domainkit.i18n.lazy`, and no other module of
  `domainkit.i18n`: `gettext_noop` marks a refusal the boundary
  translates, and `gettext_lazy`, `ngettext_lazy` and `pgettext_lazy`
  make labels translated when they are shown; a refusal with values is
  `gettext_lazy(...).format(...)`. Importing it loads no settings and no
  catalog. A project that allowed all of `domainkit.i18n` in
  `ARCHITECTURE["DOMAIN_ALLOWED"]` may drop it
  ([i18n.md](docs/i18n.md#messages-of-the-domain-layer), ADR 0166, user
  report I2).
- `makemessages` also reads the project's own modules: the package that
  holds the settings module, and the one that holds `ROOT_ROUTER`'s
  module, without the installed domains. What they mark is added to the
  catalogs of the first `LOCALE_PATHS` directory, which keep every entry
  they hold, the project's rewordings of others' messages too, and an
  obsolete (`#~`) entry of a message marked again comes back. Without
  `LOCALE_PATHS`, a run names on stderr those messages that no catalog
  translates already, and `--check` fails on them
  ([i18n.md](docs/i18n.md#the-projects-own-messages), ADR 0166, user
  report I6).
- Devices' mails, `devices/enrollment_code` and `devices/device_bound`,
  ship in Arabic. A test holds every mail template domainkit ships to
  have its files in each language its catalogs translate (user report
  I7).
- A `MAIL.TEMPLATE_DIRS` directory may hold a template's files in one
  language alone: readers of that language get them, and every other
  reader the template's own. A directory with the template's own text
  body still wins over a later directory's translation
  ([mail.md](docs/mail.md#templates-in-other-languages), ADR 0166, user
  report I8).
- `requires_authorization(ACTION)` takes a `@use_case`: it returns a
  copy whose `run`, and so its call, spends the act's authorization,
  and leaves the use case as it was, so a route that runs it without an
  act (the phone's) asks nothing. Give the copy to the route that asks
  (`ResourceRouter.use_case(..., rule=StepUp(for_=...))`), which gets
  its twin as a command route does. `Action(command=...)` takes the use
  case, for its command. A use case of another command than the
  action's is refused when guarded. A `ResourceRouter` route that asks
  `StepUp(for_=...)` and runs the use case itself, or another act's
  service, is refused when declared: it would run the act with
  arguments nobody confirmed, and `check` could not see it. It returned
  a plain function, which
  no route of a use case could take
  ([A use case as the act](docs/auth/actions.md#a-use-case-as-the-act),
  ADR 0161) (user report A13).
- An action's `show` may take the unit of work the act runs in,
  `show(command, uow)`, and read through its port: it is given it open,
  and left without a commit. A `ResourceRouter`'s twin lends its
  route's, and `request_action_authorization(..., unit_of_work=<its
  class>)` makes one. A `show` that commits is refused.
  So an action can live beside its use case in `controllers.py`, which
  may not import the unit of work on the database. A rule whose
  `ask_authorization` also takes `uow` is given the route's unit of
  work; a rule written for 2.4 is called as before (ADR 0161) (user
  report A13).
- The twin's `201` (`ActionAuthorizationOut`) carries `methods`, what
  confirming the authorization must prove, as `GET
  /auth/authorizations/{id}` answers it, so a page knows at once which
  ways to offer. Approvals' approve twin and the act the phone lists
  carry it too (user report A17).
- `domainkit.testing.authorize_act(client, url, app=None, *, json=None,
  password=None, prefix="/auth")` asks an act's twin for an
  authorization and confirms it; `confirm_authorization(client,
  authorization_id, app=None, ...)` confirms one asked elsewhere. Each
  returns `<id>.<code>`. With an `Authenticator`, a code confirms it
  through the routes, as `confirm_sca` does; without, auth confirms it
  in the test as proving what the act asks, the phone included, refused
  unless `ENVIRONMENT = "test"`. Asking still needs the user to have a
  way to confirm the act: an authenticator app, or a bound device
  ([Testing](docs/auth/actions.md#testing)) (user report A17).
- `…/authorizations/cancel` and `…/transactions/cancel` (under
  `/auth/app-sign-in`) withdraw what a signed-in session asked the
  phone, from that session alone, and `POST /auth/app-sign-in/cancel
  {"request"}` a page's QR sign-in no phone scanned yet. An unanswered
  request ends now: the phone no longer lists it nor can answer it, a
  session's ask no longer counts against `CIBA.MAX_PENDING`, nobody
  redeems it, and nothing is reported, so the user's pushes go on. A
  request the phone answered or scanned stays as it is; the phone
  approves an act and auth confirms it in one transaction
  (`confirm_action_with(..., uow=...)`). A page's push sign-in is never
  withdrawn: anyone who knows an identifier starts one, so it stays
  counted and reportable until it expires. A user's unanswered asks of
  the last `REQUEST_TTL`, withdrawn ones too, are at most twice
  `MAX_PENDING`, and the phone reports a withdrawn one from its push
  until then. `cancel(handle, ...)` (`domainkit.contrib.ciba`) does it
  without HTTP. A page could only let the request expire, or have the
  user deny it as "Not me", which stopped their pushes for
  `REPORT_COOLDOWN`. ADR 0164 (user report A16).
- A login a page redeems at `/auth/app-sign-in/token` or `/session`
  names the sign-in request in its origin, for login gates
  (`login_origin`) and `on_session_limits`:
  `LoginOrigin.sign_in_request_id`, and `binding_message`, what the
  page's `on_start` hook named it ("Sign in to the dashboard"). A route
  of your own notes them with `note_login_sign_in(request, request_id,
  binding_message)` (`auth.integration`). The login does not keep them.
  A gate read the redeem's `Origin` instead. ADR 0164 (user report A11).
- `AUTH.ADMIN_ACTION` (off by default): each change of the admin API asks
  for an authorization of its own, the action `auth.admin_change`, in
  place of a step-up window, so the phone confirms making staff, giving
  groups and permissions, setting a password, impersonating, deleting a
  user, and each change to a group, one at a time. The act binds the
  user or group and the change: its kind, what it sets (whether a user
  created is active included), adds, and takes away, and whether it
  leaves a usable password, never the password. The screen says which
  user or group, by name, and what changes: the flags `is_superuser`,
  `is_staff` and `is_active` first and always, and a list too long for a
  line with its count ("auditors, clerks and 4 more"). Each changing
  route has a twin, `POST <its path>/authorization` (where a `PATCH` and
  a `DELETE` share a path, `<path>/authorization/patch` and `.../delete`;
  `404` while the setting is off), that runs the route's own checks, the
  last active superuser's included, and stores the authorization. The
  route checks it binds the change before the `on_admin_change` checks,
  so a change held for approval (`APPROVALS.ADMIN_APPROVALS`) is refused
  before it waits if it does not, and spends it with the change's commit.
  While the setting is off, the admin API loads nothing of it
  ([Each change, authorized as one act](docs/auth/routes.md#each-change-authorized-as-one-act),
  ADR 0163) (user report A6).
- `on_create_staff` (`auth.gates`) registers a check of creating a user
  who is staff in the admin API, run with the creation's own checks and
  in its twin. Approvals refuses there, while `ADMIN_APPROVALS` holds
  making staff, what it refused in its `on_admin_change` check, so asking
  for an authorization of such a creation is refused too (ADR 0163)
  (user report A6).
- `APPROVALS.SUBMIT_ACTION`, `REJECT_ACTION`, and `CANCEL_ACTION` (each
  off by default), as `APPROVE_ACTION`: submitting at `POST /requests`,
  rejecting, and cancelling each ask for an authorization of their own,
  `approvals.submit`, `approvals.reject`, and `approvals.cancel`. A
  submission is bound to the action and its arguments, a rejection or a
  cancellation to the request and the reason; the screen shows the
  action, the reason, and the arguments. The twins are
  `POST /requests/authorization`, and `.../reject/authorization` and
  `.../cancel/authorization` under a request, `404` while off; asking is
  refused as the act would be. `SubmitAction`, `RejectAction`, and
  `CancelAction` are the routes' rules. With these and `ADMIN_ACTION`, a
  project needs the phone's free-text step-up, which 3.0 removes, for
  none of the framework's back-office acts
  ([Submitting, rejecting, and cancelling with an authorization](docs/contrib/approvals.md#submitting-rejecting-and-cancelling-with-an-authorization),
  ADR 0163) (user report A6).
- `SERVE["HTTP"]` (`"auto"`, `"1"`, `"2"`): the HTTP versions Granian
  speaks under `manage.py serve`. `"1"` keeps it to HTTP/1.1, as under
  uvicorn; `"auto"`, the default as in 2.4, also takes HTTP/2 without TLS
  (h2c) from a client that opens with it; `"2"`, h2c only, is refused
  under uvicorn and with `WEBSOCKETS` on
  ([HTTP versions](docs/reference/servers.md#http-versions), ADR 0169)
  (user report S1).
- `SERVE["EXIT_ON_FAILED_START"]`, off unless set: under Granian, a
  worker whose application cannot be imported, or whose startup fails,
  stops the server, and `serve` exits 3, as uvicorn and gunicorn do. A
  startup that took longer than Granian's 5.5 seconds to fail was
  started again for ever, the container up and serving nothing. A
  worker that dies once it served is still started again
  ([A worker that fails as it starts](docs/reference/servers.md#a-worker-that-fails-as-it-starts),
  ADR 0169) (user report S1).
- `S3Storage.probe_write_once()` writes a probe object twice with
  `If-None-Match: *` and raises `StorageError` unless the store refuses
  the second write; `S3Storage(check_write_once=True)` runs it before
  the first presigned upload, once, and refuses presigned uploads where
  the store would let their URL replace the file (`WriteOnceIgnored`,
  `503 direct_upload_unavailable`). Garage and Scality
  CloudServer ignore the header on `PutObject`, without an error. The
  docs name the stores that honour it, and no longer name MinIO first,
  which is no longer maintained
  ([A store that ignores create only](docs/uploads.md#a-store-that-ignores-create-only),
  ADR 0169) (user report U4).
- `ClamAVScanner` speaks TLS to a proxy in front of clamd (stunnel),
  which speaks none: `tls`, `tls_ca`, and a client certificate
  (`tls_cert`, `tls_key`, `tls_key_password`) for the proxy to require.
  Where deployed,
  `check` warns (`security.W007`) when `UPLOAD_SCANNER` reaches clamd on
  another host without TLS
  ([clamd on another host](docs/uploads.md#clamd-on-another-host),
  ADR 0169) (user report U5).
- `domainkit.storage.cleanup`: a use case defers
  `remove_unreferenced(names)` to remove the stored files a change
  dropped, once it commits; the worker deletes each name that no row of
  the columns declared with `keeps_files` holds, read on the primary,
  and refuses where none is declared. Messaging registers it as the task
  `domainkit.storage.remove_unreferenced`
  ([Removing files a change dropped](docs/uploads.md#removing-files-a-change-dropped),
  ADR 0169) (user report U5).
- `domainkit.documents` renders, fills, and lays out documents. A
  `Renderer` port turns HTML (Chromium) and Office documents
  (LibreOffice) into PDFs; `GotenbergRenderer` is it on Gotenberg 8.40
  or 9, through `domainkit.http.client`, with basic auth and TLS, the
  request's id as `Gotenberg-Trace`, and retries; `renderer()` makes the
  one `DOCUMENTS = {"RENDERER": {"URL": ...}}` names. A refusal is
  `RenderingRefused`, a renderer that cannot render is 503
  `renderer_unavailable`. `fill_docx(document, values)` fills `{{ name }}`
  placeholders in a Word document wherever Word split them into runs,
  in the body, tables, text boxes, headers, footers, and notes, each
  value in the formatting of the run its placeholder starts in; it
  refuses a placeholder without a value, a value without a placeholder,
  and a malformed placeholder, all at once. It reads the archive within
  `ArchiveLimits`, each file inflated no further than its stated size,
  stored or deflated, under a plain relative name (a zip bomb is refused
  uninflated), and the XML as UTF-8, refusing a DTD or an entity before
  parsing, so nothing outside the part is opened.
  `overlay_pdf(document, overlay)` lays rendered pages over a PDF's,
  rotated and cropped pages too, and `page_sizes` gives each page's size
  as shown. `clean_html` keeps rich text to an allowlist that loads and
  runs nothing, and keeps out the styles that most often lay text over
  text. Arabic is rendered by Chromium or LibreOffice, never drawn. They need the new `documents` extra
  (pypdf, lxml, nh3) and say so when it is missing. Guide:
  `docs/documents.md`; ADR 0168 (user report U2).
- Staging and production refuse a `DOCUMENTS["RENDERER"]` reached by
  plain `http://` on another host (`documents.E001`; `localhost` and
  `ALLOW_HTTP = True` may), and warn of one without a login
  (`documents.W001`). `check` says that Gotenberg's flags cannot be
  checked from the service (`documents.I001`), and names those to set,
  for Chromium and LibreOffice: `docs/documents.md`, "Hardening
  Gotenberg". ADR 0168 (user report U2).
- `ResourceRouter(tenant=PathTenant("company_id"))` serves each route
  whose path holds the parameter as that tenant, before the route's
  rules: a companies resource serves `/companies/{company_id}` and its
  commands as the company, and lists `/companies` as no tenant. A nested
  resource takes its parent's tenant, and may not name another. The
  parameter may be the resource's id, its parent's, or one of its
  prefix; one no route holds is refused, and so is a batch whose items
  name tenants. Where the resource's own id is the tenant, a project
  names the action of every command, use case, and batch on the
  collection (`action="add"` to create one; `TypeError` without), and
  keeps the resource at a prefix that names no parameter. Every other
  route of the resource (its collection's) is served as no tenant
  (`serve_no_tenant`, and `no_tenant()` for code), whatever
  `TenantMiddleware` named. A router included into it goes under the
  tenant's parameter (`prefix="/{company_id}/..."`); one included
  elsewhere, and Starlette routes, mounts, and hosts, on the resource or
  inside a router it includes, are refused. Its `PathTenant` is strict
  (`PathTenant(..., strict=True)`): `check` refuses a route under its
  path that does not take its tenant from it (`tenancy.E003`), such as
  one added to an included router after the include. `PathTenant(..., id_type=UUID)` (or `int`) reads the id as
  that type, so a UUID in capitals is the same tenant; a resource's
  tenant reads its id's type. On the router, `PathTenant` refused the
  list (`tenancy.E001`), and command routes take no `dependencies=`.
  ADR 0170 (user report D3).
- `HasMemberPermissions(*perms)` (`domainkit.tenancy`) and
  `MemberActions(model, *rules, outside=None)` (`domainkit.resources`)
  count the keys a caller holds as a member of the tenant served
  (`MEMBER_PERMISSIONS`), and nothing else: staff who are members act in
  a tenant with their role, not their staff permissions, which
  `HasPermissions` and `ModelActions` add. `outside` rules the routes
  that serve no tenant, such as a companies resource's list: a rule
  decides their `view` and `add` routes only, `Actions` each action;
  without it they are refused. With `outside`, a member's keys count
  only where the path named the tenant (`path_tenant()`), whatever
  tenant `TenantMiddleware` serves; under a rule as `outside`, the
  resource needs a `scope` (the tenants the caller belongs to), as no
  member rule narrows its list. `InTenant` allows requests served as a
  tenant.
  ADR 0170 (user report D3).
- `Throttle(..., per_tenant=False)` counts a caller once across tenants:
  a member of ten tenants gets the rate once, not ten times. The default
  stays one count per tenant. ADR 0170 (user report D3).
- The admin API's `GET /users` takes `id`, repeated, up to 200: a page of
  rows that refer to users names them in one request. ADR 0170 (user
  report D2).
- `ResourceRouter(present_many=...)`, an async function of an answer's
  aggregates and the request, shows them in one call, in `present`'s
  place: a page, an export's chunk, a query's items, or one aggregate.
  It can load what another domain holds for the whole page at once; an
  answer not in the aggregates' order fails the request.
  ADR 0170 (user report D2).
- `FilterSet.search_through = {"user_id": users_named}` searches what a
  field refers to: `users_named(word, limit)` returns the ids of at most
  `max_reference_matches` (100) rows each word names, once per word in
  any case and only for a query the set accepts, and a row matches when
  its field is one of them. A resource's members can be found by
  their user's name, wherever users are kept. ADR 0170 (user report D2).
- `command_route(dependencies=[...])`, and so `use_case(...,
  dependencies=...)`: FastAPI dependencies of a command route's own, run
  after its rules, such as `Depends(Throttle("50/day"))`. A request the
  rules refuse is not counted; one refused after them (`404`, `412`,
  `422`, or a rule on the aggregate) is. The route's twin (`POST
  <path>/authorization`) runs none of them, so a limit counts acts, not
  the asks before them. `asking_authorization(request)`, in
  `domainkit.resources`, tells a twin's request apart for code that runs
  on both: `provide`, rules, and the resource's dependencies. A limit had
  to go in `provide`, which the twin runs, and counted each act twice.
  ADR 0162 (user report A14).
- Routes of one path that ask for an authorization by several methods,
  such as a `PATCH` and a `DELETE` of one item, each get a twin, whose
  path names its route's method: `POST <path>/authorization/patch` and
  `POST <path>/authorization/delete`. A route alone on its path keeps
  `<path>/authorization`. The router refused the second route. ADR 0162
  (user report A17).
- `createsuperuser --verify` proves the new superuser's email address
  and mobile number: it mails, or texts, a code to each at once, not
  through the outbox, and asks for it at the prompt. `createsuperuser
  --promote IDENTIFIER` makes an existing user a superuser and staff,
  such as one that signed up in the application. It takes the user's
  username, its id, or an address or a number the user proved: a value
  nobody proved names no one, with or without `--verify`, so that a
  value Mallory put on her account unproved never names hers; only a
  superuser already is named by an unproved value, with `--verify`, to
  prove it. An address names the user that proved it as its address,
  never one whose username is written as it. The command shows the user
  and asks before it changes anything (`--noinput`: only a user named by
  its username, id, or a proved value). The change is audited with the
  operator as its actor, who must be named in staging and production.
  The command now says on stderr when it leaves a superuser that proved
  neither an address nor a number, and how to prove one: since 2.4 no
  code reaches it, so under `CIBA.APPROVE_LOGINS = "always"` it could
  never enroll a phone, nor log in. Nothing changes for a command that
  gives neither option. ADR 0165 (user report A12).
- Uploads can be checked whole before they are stored. A `FileType` takes
  an `inspect` hook, which `save_upload` runs on the upload, held in a
  temporary file, in a process of its own; a file it refuses is never
  stored (422 `unsafe_file` or `unreadable_file`, the detail translated).
  `CHECKED_PDF` reads a PDF strictly, as its tables declare it, and every
  object written in it; it refuses an encrypted PDF, scripts, actions run
  on opening or on an event, actions that launch, open other files or
  send data, links but `http`, `https` and `mailto`, embedded files, XFA,
  and more than 1,000 pages. `DOCX`, `XLSX`, `PPTX` (and `OFFICE`, the
  three) refuse macro-enabled documents, macros, OLE objects, ActiveX,
  imported chunks, linked pictures, outside relationships but
  hyperlinks, fields that pull content in or run a program, OLE objects
  in the XML, links to other workbooks, data connections, web-service,
  picture and DDE formulas anywhere in a sheet, and DTDs in any XML
  part, with the ZIP bounded by its directory and the upload's size
  before it is inflated. Each upload's check runs in a new process,
  which the system holds to `UPLOAD_CHECKS.MEMORY` (512 MiB, at least
  128 MiB) and `SECONDS` (15) of CPU, killed past `SECONDS` of wall
  clock: a check stopped by a limit, or ended by a signal (logged),
  refuses the file. The process gets none of the application's settings
  or environment but `PATH`, the locale and the temporary directory, and
  a session of its own; it is not a sandbox. A check that fails, or a
  process that ends without an answer, is a 500, logged with the end of
  what it wrote. At most `PROCESSES` (4) run at once; one more upload is
  503 `service_busy`, and a slot is freed only once its process has
  exited. A checked upload costs a process start, about a tenth of a
  second. A check must pickle, from a module other than `__main__`. The
  checks are `PdfCheck` and `OfficeCheck`
  of `domainkit.inspection`, and need the `documents` extra. `PDF` and
  `ZIP` still read the first bytes only
  ([ADR 0167](docs/adr/0167-check-an-upload-whole-and-let-a-resource-take-one.md))
  (user report U1).
- `save_upload` takes bytes, or an async iterable of bytes such as a
  request's body, with `filename=`, as well as an `UploadFile`.
  `receive_upload` receives and checks a file without storing it
  (`ReceivedUpload`). `StoredUpload` is public, in `domainkit.storage`,
  and carries the SHA-256 of what was stored (user report U3).
- `ResourceRouter.upload_route(...)` takes a file: the body itself, its
  name in `X-Filename`, which a phone can sign, or a form. It checks the
  reach and `If-Match` before it reads the body, as a command route
  checks them, stores the file before the service runs and deletes it if
  the request fails before its unit of work commits, and gives a command
  field the `StoredUpload` (and another its digest). A route whose rule
  asks for an authorization gets its twin, which stores nothing. An
  `Action` binds an uploaded file by its content, not by the name the
  storage gave it, wherever the command holds it (a list, a set, a
  mapping under any keys, a model), so the twin and the act agree on the
  file; a set's items are bound in a sorted order (user report U3).
- `HttpClient.request(files=...)` sends a `multipart/form-data` form,
  `data=` its other fields, within the client's deadlines and retries; a
  retry sends each file whole again (user report U5).
- `stub(handler, everywhere=True)` stubs every call of the process until
  its block ends, for a pytest fixture whose context the test does not
  share: an async fixture of a sync test, or a sync fixture after an
  async one (user report U5).

### Changed

- `import domainkit.i18n` imports none of its modules. Its names, and its
  modules (`domainkit.i18n.translation`, `formats`, ...), are imported
  when first read as its attributes, and are the same objects; `dir()`
  lists them all. A domain layer that imports `domainkit.i18n.lazy` so
  loads no settings (ADR 0166, user report I2).
- Each kind of request is pushed with its own words: "Approve sign-in?",
  "Approve an action?", "Approve a transaction?", and "Confirm it's
  you?" for a step-up, each with a body to match, in English and Arabic.
  `CIBA["PUSH_TEXTS"] = {kind: {"TITLE": ..., "BODY": ...}}` sets a
  kind's. `PUSH_TITLE` and `PUSH_BODY` now default to `None`; set, they
  still stand for every kind `PUSH_TEXTS` names none for. Every kind was
  pushed as "Approve sign-in?". ADR 0164 (user report I8).
- What a signed-in session asks the phone (an act, a transaction, the
  deprecated step-up) is counted against `CIBA.START_RATE` per user,
  from any address, and refused with "Too many requests were sent to
  your phone; try again later." (in Arabic too). It was counted per
  address with the pages' sign-ins, so an office's staff shared 10 a
  minute. `count_start(request, user=user)` counts a route of your own
  the same way; a page's sign-ins stay counted per address. ADR 0164
  (user report A15).
- An `on_approve` hook's refusal, `PermissionDenied` or an HTTP error of
  403, denies the request, unreported, before the phone is answered: the
  page's poll and wait answer `access_denied` at once. The request waited
  until it expired. A hook that denies it itself keeps working, and any
  other error (a conflict to retry, a throttle, the hook's own failure)
  still leaves it waiting. ADR 0164 (user report A17).
- A command field declared as a dataclass, such as a value object, or a
  tuple of one (a `@use_case`'s `tuple[Address, ...]`), gets the
  instances the body validated, where the body's field is typed as that
  same class (or a tuple of it), from a command route, a batch, or a
  twin. They came as dicts, as `model_dump()` gives them. Nothing is
  built again: pydantic builds them as it did, running their
  `__post_init__` and checking none of their markers (`MaxLength`, ...).
  A field the command declares as `dict`, `Any`, `Mapping`, or anything
  else, a `list[...]`, and every field a body gives in a shape of its own
  (a nested model) come as before. Schemas are unchanged. A service that
  rebuilt the instances from dicts stops
  ([upgrading.md](docs/upgrading.md#24-to-25)) (user report U5).
- A batch item whose service raises `RequestValidationError` answers that
  item's `422 validation_error`, as a request of its own would, and no
  longer `500` (user report U5).
- The layer rules let the infrastructure layer import
  `domainkit.http.uploads`, as they let it import `domainkit.http.client`:
  a file gateway checks and stores the bytes its route hands it.
  Starlette and `domainkit.http.errors` stay forbidden there (user report
  D2).

### Deprecated

- A `ResourceRouter` route that asks `StepUp(for_=...)` and runs a
  service not decorated with `requires_authorization` warns when it is
  declared (`DomainkitDeprecationWarning`); 3.0 refuses it. Such a
  service may call a decorated one, as in 2.4, but nothing checked that
  it spends the act's authorization, so a route could run the act with
  arguments nobody confirmed. Decorate the route's service itself
  ([upgrading.md](docs/upgrading.md#24-to-25)) (user report A13).

### Fixed

- An act whose command holds a set, such as a `frozenset` of roles, is
  digested with the set's items sorted, in every process. They came in
  their hashes' order, which differs from one process to the next: a
  twin answered by one process and the act run by another, or after a
  restart, disagreed, and the confirmed authorization was voided as
  changed.
- Under `manage.py serve`, Granian starts its worker processes by spawn on
  every Python, as it already did on 3.14. On 3.13 it forked them, and a
  worker forked while the main process's logging thread wrote to
  standard output inherited the stream's lock held: it never listened,
  and Granian, seeing it alive, never started another. A container that
  sets `PYTHONUNBUFFERED`, as the generated Dockerfiles do, was spared.
- A lazy string (`gettext_lazy`) given as a `DomainError`'s message, an
  `InvalidField`'s, or `error_response`'s detail is answered as its text
  in the caller's language. It made a `500`: the body refused anything
  but text (user report I2).
- `LocaleMiddleware` reads `LANGUAGE_CODE` and `LANGUAGES` per request,
  not when the application is built: a test that overrides them is
  served in the new ones (user report I5).
- `makemessages` extracts the texts marked with `gettext_noop`, as the
  docs said it did (user report I2).
- `check` refused a route that asks `StepUp(for_=...)` for an act that
  code spends with `spend_authorization`, as the docs offer for code that
  is not a service (`auth.E110`: "no service spends it"). Code says so
  once with `spent_in_code(action)`, and the check passes it; the admin
  API's `auth.admin_change` is declared so. A purpose nothing spends is
  still refused; one declared and never spent still fails its requests
  under `DEBUG` and in tests (`500 authorization_unspent`) (ADR 0163)
  (user report A6).
- `FcmPushBackend` no longer forgets a working token when FCM refuses a
  message as too big. FCM answers `INVALID_ARGUMENT` with no field both
  to that and to a token it never made; `send` now asks a dry run of the
  token alone, and forgets the token only if FCM refuses it too, else
  dead-letters the message. An answer of another shape, such as
  `{"error": {"details": 5}}`, is read without raising `TypeError`
  ([Text messages and push notifications](docs/mail.md#text-messages-and-push-notifications),
  ADR 0169) (user report N1).
- Under `manage.py serve`, Granian bounds a request's headers by
  `SERVE["MAX_HEADER_SIZE"]` over HTTP/2 too
  (`--http2-max-headers-size`), where its HTTP/2 took 16 MiB of headers
  from an h2c client ([HTTP versions](docs/reference/servers.md#http-versions))
  (user report S1).
- A resource whose prefix holds a path parameter of its own, such as
  `/companies/{company_id}/templates`, answered a create with `500`, and
  a listing with links too: `Location` and `links` were built from the
  resource's and its parent's ids only. They take the prefix's parameters
  from the request, and those of a router the resource is included in
  (`APIRouter(prefix="/orgs/{org}")`), which failed in 2.4 too, as the
  read route of that name declares them. Each value is percent-encoded,
  ids included (user report U5).
- The password rules' refusals and descriptions are in the shipped
  catalogs, in English and Arabic. `MinimumLengthValidator` and
  `UserAttributeSimilarityValidator` filled their value in before
  translating, so no catalog could hold their text; they translate
  `...at least {min_length} characters.` (with its singular) and `The
  password is too similar to the {label}.`, then fill the value in, the
  length written as the language writes numbers and the field's name
  translated in the `field` context. A project catalog that translated
  the filled English text (`...at least 12 characters.`) translates the
  text with its placeholder instead (user report I4).
- A request's `email` not shaped as an address (`/signup`,
  `/password-reset`, `/email-verification`) is refused as `Enter a
  valid email address.`, translated, not with the pattern that checks
  it. Its error's `type` is now `value_error`, as for an address with a
  name, not `string_pattern_mismatch`. OpenAPI still shows the pattern
  (user report I8).
- The `auth/signup_exists` mail, and the `409 signup_taken` of
  `/signup/code`, name what the signup gave (the username, the address,
  the number) and suggest another username only where the signup chose
  one, which `AUTH.IDENTIFIERS` allows; elsewhere they say to log in or
  reset the password. The template takes the sentence as `taken`, in the
  reader's language; a project's own template of it still works (user
  report I8).

### Security

- A signup that gives an address and a number proves each by a code of
  its own. The address's code proved the address alone, yet the signup
  took the number from an account that held it unproved (ending that
  account where the number was its only login: anyone with an address of
  their own could end a superuser made with `createsuperuser
  --mobile_number`), put it on the new account unproved, and chose the
  mail it sent the address by whether an account used the number, which
  told the asker. The signup's code now goes to the address, or to the
  number where neither the address nor a username given identifies
  users; the account is made with that value, and the other is held and
  sent a verification code of its own, which `/auth/mobile-verification/code`
  (or `/email-verification/code`) takes, as for a changed value. Holding
  counts against `AUTH.EMAIL_RATE` per value among signups, and the code
  then goes to that value only. What the signup's code proves is where
  it went, whatever `AUTH.IDENTIFIERS` says when it comes back. A `mobile_number` that
  `REQUIRED_FIELDS` names comes on its own, never under `fields`. A
  signup by a number alone is unchanged. See
  [upgrading.md](docs/upgrading.md#24-to-25). ADR 0171 (found in review
  of user report A12).
- Verification codes (`/email-verification`, `/mobile-verification`) are
  each user's own: a code another user asked for, for the same address
  or number, no longer replaces one's own. Asking again with no body
  counts against `AUTH.EMAIL_RATE` per the value the code goes to, a
  held one too, which re-asking had escaped since 2.4. Codes issued
  before the upgrade stop working (found in review of user report A12).
- `createsuperuser --promote` reads its value once NFKC folds look-alike
  characters, reads any form of an id as an id, and refuses digits that
  are no number in international form (`0612345678`, `0033…`): such
  values named a username Mallory could choose. A user model with no
  `mobile_number` refuses a number rather than crash. ADR 0165 (user
  report A12).

## [2.4.0] - 2026-11-16

2.4 answers a report from a project that runs an identity service on
domainkit, and the gaps an audit of it found. Codes that open an account
go only where it was proved, and a user's new address or number waits
for its code (ADRs 0141 and 0153). A step-up authorizes one act, which
the phone signs, not a window of time (ADR 0144). Gates see how a login
was made and may keep it shorter, events name who caused them, new
passwords can be checked against breaches, and codes and pushes are
written in their reader's language (ADRs 0146 to 0149). A route can take
its tenant from its path, where members hold permissions; object grants
expire and come in roles; admin changes can wait for approval (ADRs
0150, 0151 and 0154). While the broker is away, relaying workers run the
outbox; live events reach every process; replicas are read only within
their lag; a refusal that will come again is not retried (ADRs 0142,
0143, 0159 and 0156). Outgoing calls, statements, and requests are
counted and traced (ADR 0158), and `manage.py serve` runs the production
server from the settings (ADR 0160). Several apps gain tables or columns:
make and apply the migrations, and read
[upgrading.md](docs/upgrading.md#23-to-24) for what else a project
changes.

### Added

- `DEVICES["PUSH_TOKEN_CHECK"] = {"ENABLED": True}` asks a push token's
  service, when `POST /auth/devices/push-tokens` registers it, whether it
  knows the token, delivering nothing, and refuses one it does not with
  `422 push_token_refused`: FCM and Push Kit through their dry run
  (`validate_only`), APNs, which has none, by the token's form. A service
  that fails, or does not answer within `TIMEOUT` (3 seconds, at most
  10), lets the token in, with a warning: the check fails open.
  `PushBackend.check_token(token)` is the backends' part, and
  `check_push_token(token, platform, within=...)` the check. The refusal
  is in English and Arabic (ADR 0156, user report N2).
- A route can take its tenant from its path, once routed:
  `Depends(PathTenant("org_id"))` on a router prefixed `/orgs/{org_id}`
  serves each of its routes as that tenant, as `TenantMiddleware` serves
  one, and OpenAPI documents the parameter. A caller who does not belong
  gets the `404` of a route that does not exist, whether the tenant
  exists or not, so none is told apart; an anonymous one gets `401`.
  `MEMBERSHIP` or `MEMBER_PERMISSIONS` must say who belongs. `check`
  refuses a route whose path lacks the parameter (`tenancy.E001`), or
  that checks callers before `PathTenant` (`tenancy.E002`). Tenancy chose
  one tenant per request before routing, and answered strangers `403`.
  ADR 0150 (user report D2).
- `TENANCY.MEMBER_PERMISSIONS` names a function of the user and a tenant
  that returns the permission keys a member holds there, such as their
  role's, or None for one who is not a member; it replaces `MEMBERSHIP`.
  It is asked once per request, and `MembershipBackend`
  (`domainkit.contrib.auth.backends`) grants the keys in the tenant being
  served, so `HasPermissions` counts a member's role;
  `member_permissions(user)` returns them. The keys count toward no
  ceiling: `get_all_permissions` leaves out backends whose grants hold in
  one tenant (`BaseBackend.tenant_scoped`), so staff grant none of them
  through the admin API, nor on objects (`contrib.objectpermissions`),
  and no personal token or sign-in approval is scoped with them;
  `/auth/me` lists them. Staff change, log out, or act as a user only in
  tenants they belong to, holding there every key the user holds:
  `TENANCY.MEMBER_TENANTS` names the function that lists a user's
  tenants (`tenants_beyond`), and while `MEMBER_PERMISSIONS` is set
  without it only superusers change users (`auth.W010`). A project wrote
  memberships and a backend of its own for this. ADR 0150 (user report
  D2).
- `AUTH.BREACHED_PASSWORDS = {"ENABLED": True}` checks every new password
  (signup, change, reset, the admin API, a change at the first login or
  at enrollment, the commands) against Have I Been Pwned's Pwned
  Passwords range API, after `PASSWORD_VALIDATORS`, as NIST SP 800-63B
  and ASVS 6.2.12 ask. Only five characters of the password's SHA-1 are
  sent, padded (`Add-Padding: true`), through `domainkit.http.client`;
  `URL` names a mirror, `TIMEOUT` (2 seconds) and `MIN_COUNT` (1) bound
  it. An API that does not answer lets the password through with a
  warning, or, with `FAIL_CLOSED`, refuses it with `503
  breached_passwords_unavailable`. The refusal is in English and Arabic
  ([Breached passwords](docs/auth/users.md#breached-passwords), ADR 0148,
  user report A11).
- Password rules may be `async`: `await avalidate_password(password, user)`
  awaits them, and every route and command that sets a password calls
  it. Refusals and help texts are translated into the request's
  language as they are collected (ADR 0148, user report A11).
- `HttpClient(log_paths=False)` logs each call's origin alone, and names
  no path in `CallTimeout`'s message, for paths that carry what logs must
  not keep, such as the breached-password check's hash prefix (user
  report A11).
- Grants on single objects may expire, come in roles, and name a
  permission of another model. `grant_permission(..., expires_at=...)`
  ends a grant at that moment: from then on it counts nowhere (`has_perm`,
  `visible_scope`, the admin API's bounds, `grants_on`), each check
  reading the clock, and `manage.py cleargrants` (`clear_expired_grants`)
  deletes it. `ObjectRole("editor", [...])` with `grant_role` and
  `revoke_role` grants and takes back several permissions together, one
  grant each named after the role. `grantable_on(Company,
  "memberships.add_membership")` in a domain's `ready()` lets that
  permission be granted on a company; without it the grant is refused as
  before. The grants table gains `expires_at` and `role`: run
  `makemigrations`, then `migrate`
  ([Grants on single objects](docs/auth/users.md#grants-on-single-objects),
  [upgrading.md](docs/upgrading.md#23-to-24), ADR 0151) (user report D2).
- The self-service webhooks can be owned by something the caller
  administers, such as a company: `owned_router(resolver=...)` takes a
  FastAPI dependency that names the owner from the request, or answers
  None (403) for one the caller may not manage. Every route asks it, and
  another owner's subscriptions stay 404. The user stays the default
  owner
  ([Owners the caller administers](docs/contrib/webhooks.md#owners-the-caller-administers),
  ADR 0151) (user report D2).
- While the broker is away, relaying workers run the outbox themselves:
  each relay has a breaker, as commits do, and while it is open the
  worker claims and runs the due messages of its queues, as a worker
  without a broker does, until the broker answers again. A RabbitMQ
  outage stopped every code, notice, and job while the database that
  holds them was fine, and the relay leased, unlocked, and warned about
  each message every `POLL_INTERVAL` (ADR 0142, user report W3).
- Live events reach every process: `live_events.share(OrderShipped)` in
  a domain's `ready()`, and `LIVE_FANOUT = {"BACKEND": "postgres"}` (or
  `"redis"`), carry the committed events of those types from whichever
  process committed them, the worker included, to the subscribers of
  every process. Without it, a client saw only its own replica's events,
  and none the worker committed. `check` warns about shared types with
  no backend where deployed (`live.W003`). ADR 0143 (user report L1).
- `POST /auth/app-sign-in/wait` `{"request"}` holds until the phone
  answers, at most `CIBA.WAIT_SECONDS` (20), instead of polling: an
  approval reached the page up to `interval` seconds late, and a poll too
  soon slowed it down. It never redeems, nor counts as a poll;
  `/app-sign-in/step-up/wait` and `/app-sign-in/transactions/wait` do the
  same for a session's asks (user report L2).
- `check` lists infos (`<label>.I001`) a domain's `on_deployment_warnings`
  returns, and never refuses them, `--deploy` included (user report C4).
- `AUDIT.REQUIRE` names the parts of the tamper-evident baseline that
  staging and production refuse to start without: `"ledger"`,
  `"namespace"`, `"sealing"`, `"triggers"` (all, by default); the others
  only warn. `REQUIRE_BASELINE = False` made every part a warning, so a
  project without a ledger, a supported choice, stopped enforcing the
  append-only triggers too (user report C2).
- `on_admin_change(actor, target, change)` (`domainkit.contrib.auth.gates`)
  checks every change the admin API makes to a user, before it is made:
  an `AdminChange` says its kind (create, update, delete, password,
  logout, impersonate, groups, permissions), the fields it sets, and the
  groups or permissions it adds and removes; raise to refuse it.
  `may_grant` and `may_hold`, the admin's ceilings, are public. Only
  making a superuser had a hook, so "nobody edits their own account" or
  "making staff needs another permission" took a dependency that read
  the body (user report A9).
- A login gate sees how the login is made: `login_origin(request)`
  (`domainkit.contrib.auth.gates`) gives its `method`, what it proved
  (`amr`, RFC 8176's names: `pwd`, `otp`, `hwk`, `mfa`), when, and the
  bound device that signed it. Gates keep their two arguments; each
  login route of auth, devices, ciba and identity names its method and
  proof to `pass_login_gates`, which takes `method=`, `amr=` and
  `device_id=`. A request sees the same of its login in
  `request.auth.origin`, its age included; `issue_login` and
  `start_browser_session` take `amr=`, kept in a new nullable column of
  the tokens table. A project's gate guessed the method from the path
  and the `Origin` header. ADR 0146 (user report A11).
- `on_session_limits(limiter)` (`domainkit.contrib.auth.gates`) gives
  some logins shorter limits than the settings: an async function of the
  user and the `LoginOrigin` returns `SessionLimits(idle_timeout=...,
  lifetime=...)`, asked once when the login is made. The login keeps
  them: its token's, session cookie's or refresh tokens' expiry, and an
  idle timeout of its own, kept in a new nullable column, even where
  `IDLE_TIMEOUT` is `None`. The shortest of each limit holds, and none
  outlasts its setting. `IDLE_TIMEOUT`, `COOKIE.TTL` and `TOKEN_TTL`
  were one value for everyone, so staff sessions could not end sooner.
  ADR 0146 (user report A11).

- ciba's web pages have hooks: `on_start(request)` may refuse a push or
  QR start, or name it with a binding message, shown on both devices (a
  QR start took none); `on_approve(request, user, sign_in)` may refuse a
  phone's approval before it is recorded. `count_start` is public. A
  project re-implemented the start and the approval to name its
  dashboard and check who may use it (user report A8).
- A page's sign-ins can ask more, or less, of the phone than the
  settings do: an `on_start` hook returns a `SignInPolicy`
  (`domainkit.contrib.ciba.hooks`) with a `binding_message`,
  `number_matching`, and `same_network` (`"warn"` or `"require"`), and
  what it leaves None keeps `NUMBER_MATCHING`, `QR_NUMBER_MATCHING` or
  `QR_SAME_NETWORK`; of several hooks, the strictest wins. A QR sign-in
  can ask the page's number too: `QR_NUMBER_MATCHING` (off by default),
  or a page's policy, adds a `match_code` to `POST /app-sign-in/qr`'s
  answer, which the phone types once it scanned the code. A project
  could not ask the number and the same network of its dashboard and
  not of its shop. ciba's requests table gains `same_network`: run
  `makemigrations`, then `migrate`
  ([A policy per page](docs/auth/ciba.md#a-policy-per-page),
  [upgrading.md](docs/upgrading.md#23-to-24), ADR 0155) (user report A8).

- `@requires_approval(action)` guards a `@use_case`: its call and its
  `run`, which routes wire, are both refused until approved, and
  `guard()` takes the use case, its command included. Applied to one, it
  returned a plain function, and guarding `run` alone left the call open
  (user report P1).

- `SqlAlchemyUnitOfWork(readonly=True, replica=False)`, or `replica =
  False` on the class, keeps a read-only unit of work on the primary.
  `readonly=True` also meant "read from a replica", so a project that
  marks its permission checks read-only could not add one: they would
  read stale memberships (user report D1).
- `MAX_LAG`, on a read replica's `DATABASES` entry, bounds how many
  seconds behind its primary it may be and still be read (1 to 86400).
  Its lag is read in the background, at most about once a second per
  process while it is read: on PostgreSQL from
  `pg_last_xact_replay_timestamp()`, checked against the primary's WAL
  while the primary commits nothing. Past the bound, or out of reach,
  read-only work reads another replica within its own bound, or the
  primary, and comes back once the replica catches up. Each switch is a
  log line and counts in `db_replica_switches_total`; the last lag read is
  `db_replica_lag_seconds`. Without `MAX_LAG`, replicas are read as
  before ([lag and failover](docs/databases.md#lag-and-failover), ADR
  0159, user report D1).
- With `MAX_LAG`, a task that committed (a request) reads the primary
  until the replica has replayed its commit, and a unit of work entered
  again checks its replica again. `/ready` leaves out a replica with
  `MAX_LAG`, since the primary takes its reads: a replica down took
  every process out of rotation (ADR 0159, user report D1).
- Action authorizations (`domainkit.contrib.auth.actions`): an approval
  worth one act, with its arguments, once. An `Action` declares the act
  (its purpose, its command, what it is on, and what the user is shown);
  `StepUp(for_=...)` on its route asks for an authorization of it (`401
  authorization_required`, then `403 action_not_authorized`); the client
  asks for one, the user confirms it with a code (`POST
  /auth/authorizations/{id}/confirm`), and the service decorated
  `requires_authorization` spends it: with the act's first commit on
  auth's database, else just before the act. Other arguments void it, and
  one no service spent fails the request in tests. A new table,
  `domainkit_authorizations`, keeps each
  ([Authorizing one act](docs/auth/actions.md), ADR 0144) (user report A6).
- `AUTH.AUTHORIZATIONS`: `TTL` (5 minutes, 30 at most) and `METHODS`
  (`["otp"]`), which may name `phone`, a confirmation on a bound device's
  own screen that neither a code nor a passkey proves. `check` refuses an
  act no installed way confirms (`auth.E108`), a purpose no action has
  (`auth.E109`), an action no service spends (`auth.E110`), and
  `StepUp(for_=...)` on a WebSocket or an event stream (`auth.E111`)
  (user report A6).
- `auth.integration`: `register_action`, `on_action_confirmation`,
  `action_authorization`, `link_action_authorization`, and
  `confirm_action_with`, for an app that confirms an act its own way (the
  phone, a passkey). The confirming device's key and signature are kept
  with the authorization, and on the evidence ledger where installed
  (user report A6).
- `domainkit.ddd.fingerprint`: approvals' fingerprint of an action and its
  arguments, in the core, so that approvals and action authorizations
  compute it one way; `domainkit.contrib.approvals.fingerprint` is the
  same function (user report A6).
- `APPROVALS.APPROVE_ACTION` (off by default): each approval asks for an
  authorization of its own, the action `approvals.approve`, in place of
  the approver's step-up window. It is bound to the request and the
  fingerprint the approver states, and shows the request's action and
  arguments as stored. The approver asks for it at
  `POST /requests/{id}/approve/authorization` (`404` while the setting is
  off), confirms it, and approves with it once; the approval's commit
  spends it. Asking is refused as approving would be (the maker, another
  fingerprint), the other approve rules still apply, and `check` refuses
  a `StepUp` in one of them beside it (`approvals.E001`)
  ([Approving with an authorization](docs/contrib/approvals.md#approving-with-an-authorization),
  ADR 0144) (user report A6).
- A new phone shows a QR code, and the user's bound phone scans it and
  approves: `POST /app-sign-in/device` and `POST /app-sign-in/device/token`,
  each signed by the new phone's key. The new phone names no account and
  nothing is pushed: the old phone claims the code
  (`/app-sign-in/requests/claim`), sees the new one's name, address and
  network, and approves it as it approves a sign-in. Only the key that
  asked redeems it, and is then bound and logged in
  ([A new phone asks](docs/auth/ciba.md#a-new-phone-asks-to-be-bound),
  ADR 0137, which lists how others link a device).
- `DEVICES.BOUND_NOTICE` (on by default): a user is mailed when a device
  is bound to their account, from the template `devices/device_bound`.
  It needs `domainkit.contrib.messaging` and `domainkit.contrib.mail`
  ([The user is told](docs/auth/devices.md#the-user-is-told), ADR 0137).
- `account_router()` (`domainkit.contrib.auth.routing`): one router of
  the account routes of every installed app, where a project mounted up
  to eight by hand. `include` adds what is off by default (`signup`,
  `saml`), `exclude` leaves routes out, and an app adds its own with
  `on_account_routes` ([Sign-in approvals](docs/auth/ciba.md#a-first-example),
  ADR 0138).
- `phone_identity()` (`domainkit.contrib.presets`): the `AUTH`, `DEVICES`
  and `CIBA` settings that make a user's bound phone their identity, for
  a settings file ([The mobile app as identity](docs/auth/ciba.md#the-mobile-app-as-identity),
  ADR 0138).
- `mail_user` (`auth.integration`): mail a user at their address from a
  template. `proves_key`, `bind_key` and `mark_signed_by`
  (`devices.binding`): what an app needs to bind a key a request proved.
- CI serves the framework under load. `python -m benchmarks.load` serves
  rungs of the benchmark ladder with uvicorn and sends them requests
  over 32 connections. The `bench` job fails on an answer that is not
  the rung's, and on a rung whose requests a second or 99th percentile
  fall too far behind plain FastAPI's in the same run
  (`benchmarks/load.toml`). No time is gated. Its first runs measured
  what a pool costs past its size:
  [performance.md](docs/performance.md#what-the-pool-does-past-its-size)
  (ADR 0139, audit finding P5).
- `auth.integration.on_refusal` and `auth.gates.on_make_superuser`: hook
  points for what auth asked two apps by importing them. Audit registers
  the first, to record refused attempts; approvals the second, to hold a
  superuser for approval. Auth and those apps no longer import each
  other, a test keeps any two apps from it, and nothing changes for a
  project (ADR 0140, audit finding A2).
- `runworker --heartbeat-file PATH`: the worker's health signal. From its
  own event loop, every `--heartbeat-interval` seconds (15), it runs what
  `/ready` checks (domains, databases, ledgers, caches) and checks its
  broker; while all hold it rewrites the file, which a container's health
  check reads. `--metrics-port` answered from a thread however stuck the
  loop was. `domainkit.http.health.readiness_failures` runs `/ready`'s
  checks for any process (user report W2).
- `messages drop ID|all [--blanked]` deletes dead letters, audited with
  its operator, and `MESSAGING.DEAD_RETENTION_SECONDS` lets cleanup
  delete those that died that long ago (default `None`: kept, as
  before). The dead letters of mail, texts, and pushes keep no
  arguments, so `retry` could not run them and `cancel` refused them:
  they stayed for ever, and an alert on the `dead` gauge never cleared.
  `admin.drop_dead` does the same for your own tools (user report W4).
- Durable handlers take a name: `@handles(Event, durable=True,
  name="billing.notify")`, or `subscribe(..., name=...)`. Their messages
  carried `module.QualName`, so renaming or moving one, or making it
  in-process, left its queued messages to die. `formerly=` lists the keys
  a handler had before, whose messages workers still run with it.
  `check` warns about durable handlers without a name in staging and
  production (`messaging.W002`), `addevent` writes one, and webhooks'
  handler is `domainkit.contrib.webhooks.fan_out`, formerly its path. Two
  handlers under one key, or one handler under two, are refused
  (user report W5).
- `raise RunLater(after=timedelta(minutes=1))` from a task or durable
  handler runs it again then, and is not a failure: no attempt spent,
  one INFO line, no report, never a dead letter, counted as the outcome
  `later`. A task polling a provider that had not decided raised an
  error instead: a warning and a traceback per check, and a dead letter
  past `max_attempts` (user report W6).
- Push refusals are read as FCM's, Apple's, and Huawei's references
  have them. FCM's `INVALID_ARGUMENT` for the token itself (its own
  error, no field, or `message.token` alone) is a token gone, as
  `UNREGISTERED` is: it was tried five times, dead-lettered, and kept. A
  message a service will refuse again raises the new
  `NotificationRefused`, which the text and push tasks dead-letter at
  once instead of retrying. Errors keep the service's `code` and the
  `fields` it named, never their values. Each push backend reads its
  answer in `refusal(response)`, a `Refusal`, which a subclass can
  override for one case without copying `send` (user reports N1, N2).
- `check` warns, in every environment, about a `start` or `stop`
  coroutine method of a `DomainConfig` that no hook point holds
  (`apps.W001`): only registered functions run, so a startup check
  written as domainkit's own apps write theirs, and never registered,
  never ran (user report C1).
- `check` warns, where deployed, about a network database whose pool
  holds fewer connections than `MESSAGING.CONCURRENCY` + 1
  (`messaging.W003`): the worker's running messages waited for one up to
  `POOL_TIMEOUT`, then failed (user report W9).
- `READINESS_BROKERS = True` makes `/ready` check each broker of
  `BROKERS` too, as `broker:<alias>`; it is off by default, since a
  process serves while its broker is away (user report W9).
- Outgoing HTTP calls are counted and timed, with `domainkit[metrics]`:
  `http_client_requests_total{client, method, outcome}` and
  `http_client_request_duration_seconds{client, method}` (retries
  included), and `http_client_retries_total{client}`. `outcome` is the
  answer's status, or `timeout`, `deadline_exceeded`, `circuit_open`,
  `too_large`, `unsafe_url`, `cancelled`, or `error`. `client` is the new
  `HttpClient(name=...)`, by default the host of `base_url`, else
  `other`; never a URL. Circuits are counted as they open, let a trial
  through, and close (`http_client_circuit_transitions_total{client,
  state}`), and those open now at each scrape
  (`http_client_circuits_open{client}`)
  ([Outgoing calls](docs/reference/observability.md#outgoing-calls),
  ADR 0158) (user report W9).
- `rate_limit_fallbacks_total{fallback}` counts each rate limit decision
  `RedisBackend` makes while Redis is down: `let_through`, or counted in
  the `process` (`RATE_LIMIT_FALLBACK_REPLICAS`) (ADR 0158) (user report
  W9).
- `METRICS_STATEMENTS = True` times each SQL statement of the pools,
  failed ones included, in `db_statement_duration_seconds{database,
  operation}`: the alias (`<alias>:reads` for its `Reads.STATEMENTS`
  pool) and the first keyword (`SELECT`, `INSERT`, `UPDATE`, `DELETE`,
  `OTHER`), never the text. Off by default: it costs 13 Python calls a
  statement
  ([Rate limits and statements](docs/reference/observability.md#rate-limits-and-statements),
  ADR 0158) (user report W9).
- `domainkit.http.tracing.TracingMiddleware`, listed right after
  `ProxyHeadersMiddleware`, runs each HTTP request in a server span of
  its own, named by its route's template (`GET /accounts/{account_id}`),
  with OpenTelemetry's HTTP attributes: never the query string, and the
  path as sent only with `ACCESS_LOG_PATH = "raw"`. The request's
  commits, the messages it queues, its calls, and its log lines belong
  to its trace, and the worker continues it. `ACCEPT_TRACE_CONTEXT` says
  whose `traceparent` a request continues: a trusted proxy's
  (`"proxies"`, the default), `"anyone"`'s, or `"never"`. FastAPI's own
  telemetry stays off ([Requests](docs/reference/observability.md#requests),
  ADR 0158) (user report W9).
- Task priorities count on RabbitMQ: each message carries its task's
  priority as its AMQP priority (0 as 4, 1 to 100 over 5 to 31, -100 to
  -1 over 0 to 3), and quorum queues hand out the messages waiting in
  them by it, strictly from RabbitMQ 4.3, two high for each normal one
  from 4.0. No queue argument changes. A broker adapter gains priorities
  with `Broker.priorities = True` and a `priority` argument to
  `publish`; one without is never given one
  ([Priorities on RabbitMQ](docs/contrib/messaging.md#priorities-on-rabbitmq),
  ADR 0157) (user report W9).
- `check` warns, where deployed, about tasks that name a priority under a
  broker that hands out messages in the order they came: Redis Streams,
  NATS JetStream, Kafka, SQS (`messaging.W004`). There a priority orders
  only what waits in the outbox (user report W9).
- `select_routes` and `route_names` (`domainkit.http.routers`): mount a
  copy of a router with only some of its routes (`only`), without some
  (`without`), and with dependencies of your own on the routes you name
  (`dependencies={"POST /devices/enroll/code": [Depends(...)]}`), which
  run after the route's own and show in OpenAPI. Routes are named
  `METHOD /path`, as the router declares them; a name that matches no
  route is refused, and the router copied is left as it is. See
  [Rules on the framework's routes](docs/auth/routes.md#rules-on-the-frameworks-routes)
  and ADR 0145 (user report A7).
- `403 approval_pending` names the approval request it submitted, as
  `approval_request_id`. Its body had only `request_id`, which is the
  HTTP request's. A `DomainError` adds such members through
  `extensions()`, in either error format, after the body's own, which
  they never replace; see
  [The fields of an error](docs/reference/responses.md#the-fields-of-an-error)
  (user report P3).
- `APPROVALS.ADMIN_APPROVALS` holds changes of the admin API for other
  people's approval: making staff (`auth.set_staff`), adding groups
  (`auth.set_groups`) or permissions (`auth.set_permissions`), setting a
  password (`auth.set_password`), impersonating (`auth.impersonate`),
  each with the approvals it needs. The call answers `403
  approval_pending` with the request's id; once approved, the same call
  by the same staff member makes the change, once, through the admin API
  and its checks. The request holds the change itself (the user, and what
  it adds and takes away), bound by its fingerprint; never a password.
  Superusers approve, or the holders of `ADMIN_APPROVERS`, never the
  user it is about; what only takes away waits for no one
  ([Changes of the admin API](docs/contrib/approvals.md#changes-of-the-admin-api),
  ADR 0154) (user report A9).
- `guard(..., by_maker=True)` leaves an approved command to its maker:
  approving queues nothing, and the maker's same call, made again, runs
  it as the approved request, once. A direct call submits it, or names
  the caller's request for it that waits already
  ([Run by its maker](docs/contrib/approvals.md#run-by-its-maker))
  (user report A9).
- `AdminChange.values` gives the values a change of the admin API sets
  (`{"is_staff": True}`, an impersonation's `reason`; never a password):
  a check of `on_admin_change` could not tell making staff from unmaking
  them (user report A9).
- `approvers_of(request)` gives the active users who may decide a request
  now (its permission's holders, its group's members, or the superusers
  and staff its approver rule lets through; never the maker, a party, or
  one who decided), and the docs give a durable handler of
  `RequestSubmitted` that mails them. Nobody was told that a request
  waited
  ([Telling the approvers](docs/contrib/approvals.md#telling-the-approvers))
  (user report P3).
- A guard's `parties` may be `async def`, to read the database; it is
  awaited at each decision and at the run (`Guard.aparties_of`). It was a
  plain function of the command (user report P3).
- The approvals page shows how to ask staff and a step-up on submitting,
  rejecting, and cancelling with `select_routes`, tested
  ([Rules of your own on the routes](docs/contrib/approvals.md#rules-of-your-own-on-the-routes))
  (user report P3).
- `table_for` stores a tuple of one kind of JSON scalar
  (`tuple[str, ...]`, and of `int`, `float`, `bool`) in the new
  `JSONTuple` column type (`domainkit.db`): a JSON array, read back as a
  tuple on SQLite and PostgreSQL. Such a field was a `TypeError`; a type
  a project registered for `tuple` still wins
  ([Tables from domain classes](docs/databases.md#tables-from-domain-classes))
  (user report D2).
- A `@use_case` parameter hinted `Annotated[str, Field(repr=False)]`
  (pydantic's `Field`) is a command field with `repr=False`, so a
  password can be a parameter: the command's `repr` and its log lines
  leave it out, as the derived body's `repr` does, and the body's
  validation errors leave the input out. Every other repr is unchanged
  ([Use cases](docs/resources.md#use-cases)) (user report D2).
- Granian's own lines go through `LOGGING`: `build_logging_config` routes
  `_granian` to the root handler and turns `granian.access` off, as it
  does uvicorn's. `manage.py logconfig` writes `LOGGING` as the JSON file
  `granian --log-config` reads, for Granian's main process, which never
  imports the application. `runserver --server granian` gives Granian a
  copy of `LOGGING`, which it no longer changes
  ([The server's own lines](docs/runtime.md#the-servers-own-lines))
  (user report S2).
- `RUNSERVER_SERVER` (`"uvicorn"` unless set): the server `runserver`
  starts when `--server` names none, so the development settings can
  choose Granian once (user report S3).
- `SERVER_HEADER`: the `Server` header of every HTTP answer, the 500 of
  an unhandled error included, which no middleware sees; `""` removes
  it. Granian writes `Server: granian` on an answer without one, and has
  no option against it
  ([The server header](docs/reference/http.md#the-server-header)) (user
  report S3).
- `init --server granian`: a project whose image serves with Granian,
  with the options of "Server limits" and `LOGGING` for Granian's main
  process (`manage.py serve`); it depends on the `granian` and `uvloop`
  extras. The notes the templates write link to the documentation of
  the release that wrote them, where they named a path of domainkit's
  repository ([Granian](docs/reference/servers.md#granian)) (user
  report S1).
- `manage.py serve`: the production server for `ASGI_APPLICATION`.
  Granian where the `granian` extra is installed, else uvicorn, started
  through its Python API with the options of "Server limits", read from
  a new setting, `SERVE` (`ServeConfig`): `SERVER`, `WORKERS`
  (`WEB_CONCURRENCY` unless set), `MAX_CONNECTIONS`, `BACKLOG`,
  `KEEP_ALIVE`, `GRACEFUL_TIMEOUT`, `MAX_HEADER_SIZE`, and `WEBSOCKETS`.
  It never reloads, reads no proxy header, writes no access log, gives
  the server `LOGGING` for its main process's lines as `logconfig`
  writes it, and listens on `0.0.0.0:8000` unless given an address or
  `--uds`. Granian's workers are killed `GRACEFUL_TIMEOUT` plus
  `SHUTDOWN_TIMEOUT` seconds after a stop, and a worker that dies is
  started again; uvicorn reads WebSocket messages up to
  `MAX_REQUEST_BODY_SIZE`. A deployed application started by `serve`
  logs `servers.W001` and `servers.W002` from `SERVE` and its command
  line, and `live.W003` counts its `WORKERS`
  ([The `serve` command](docs/reference/servers.md#the-serve-command),
  ADR 0160, user report S1).
- `PROXY_IDLE_TIMEOUT`: the seconds the proxy in front keeps an idle
  connection to the server open (`None` unless set). In staging and
  production, `check` warns (`servers.W003`) when the server's keep-alive
  is not longer, as the proxy would then answer some requests 502, with
  both numbers, and the value to set or, past Granian's 60 seconds, the
  proxy's to lower. The server's keep-alive comes from
  `UVICORN_TIMEOUT_KEEP_ALIVE`, `GRANIAN_HTTP1_HEADER_READ_TIMEOUT`, or
  gunicorn's `--keep-alive` where set, else from `SERVE`
  ([The proxy in front](docs/reference/servers.md#the-proxy-in-front),
  ADR 0160, user report S1).
- Every domain event names who caused it: `actor`, an `Actor`
  (`domainkit.ddd`), read from the request, job, or command it was made
  in. `actor.id` is the user's id, the staff member's in an
  impersonation (with `actor.impersonating`, the user's id),
  `operator:<name>` in a command, or `system`; `None` for an anonymous
  caller. `actor.is_self(user_id)` holds for the user's own acts only. A
  durable handler gets it with the event, and the outbox carries the
  impersonated user to the worker. Webhook bodies, live events, and audit
  details leave it out, as before. A handler could not tell a change
  staff made from the user's own
  ([Who acted](docs/resources.md#the-domain-behind-a-resource), ADR 0147)
  (user report A11).
- `EmailChanged` and `MobileNumberChanged`
  (`domainkit.contrib.auth.integration`): `update` records one after
  `UserUpdated` when the email address or the mobile number changes,
  with the one it replaced (`previous`, marked `Personal`) and whether
  the user had proved it, so that a handler can tell the old address.
  `UserUpdated` still names the fields only
  ([Telling the old address](docs/auth/users.md#telling-the-old-address),
  ADR 0147) (user report A11).
- A command route whose rules ask for an authorization of the act
  (`AsksAuthorization`, as `StepUp(for_=...)` does) gets a twin,
  `POST <the route's path>/authorization`. It builds the command as the
  route does, checks the route's other rules, the caller's reach, and the
  rules on the aggregate, and answers `201` with what the rule stored; it
  never runs the service. An asking rule inside `|` or `~`, or two on one
  route, is refused when the route is declared. A route that asks for
  nothing is unchanged. See
  [Authorizations for one act](docs/resources.md#authorizations-for-one-act)
  and ADR 0144 (user report A6).
- The user's phone confirms one act: `POST /app-sign-in/authorizations/{id}`
  asks it to confirm one of the session's action authorizations, counted
  and bounded as the phone's step-up is (`START_RATE`, `MAX_PENDING`,
  `NUMBER_MATCHING`, `409 phone_unavailable`). The phone lists the
  request with `kind` `authorization` and an `authorization` object (the
  purpose, the kept title and details, and the digest, read from auth's
  row), and approves it with `{"digest"}` in a request its device signs;
  another digest denies it (`409 authorization_changed`). The row keeps
  the device's key, the bytes it signed, and its signature.
  `POST /app-sign-in/authorizations/token` answers `<id>.<code>` to the
  session that asked. The phone is a way to confirm (`hwk`, `phone`) for
  users with a bound device, so `methods=["phone"]` passes `auth.E108`
  where ciba is installed. `linked_action_authorization` and
  `confirmed_action_authorization` (`auth.integration`) find an
  authorization by the phone's request, and hand over a confirmed one
  ([Confirming one act](docs/auth/ciba.md#confirming-one-act), ADR 0144)
  (user report A6).
- `POST /auth/app-sign-in/authorizations/wait` `{"request"}` holds until
  the phone answers the session's act, at most `CIBA.WAIT_SECONDS`, as
  `/app-sign-in/wait` does. A page that asked the phone to confirm a
  back-office change could only poll `/app-sign-in/authorizations/token`,
  and heard of the approval up to `interval` seconds late:
  `/app-sign-in/step-up/wait` is deprecated with the step-up. The wait
  never hands the authorization over, nor counts as a poll, and answers
  the session that asked only (user report L2).
- Devices confirm an act's authorization two ways, registered with auth
  when installed. The mobile app's own act: `POST
  /devices/authorizations/{id}` with the act's digest, signed by one of
  the user's bound devices, for an authorization its own login asked for;
  it proves `hwk` and `phone`, and the device's key, what it signed, and
  its signature are kept on the row (`device_proof`). A passkey: `POST
  /passkeys/authorizations/{id}/options` makes a challenge for that
  authorization alone, and `POST /passkeys/authorizations/{id}` takes the
  assertion; it proves `hwk` and `mfa`, never `phone`, for the session
  that asked only. A user with a bound device or a passkey can now ask
  for an authorization, and an act may ask `["phone"]` with devices alone
  ([Confirming one act](docs/auth/devices.md#confirming-one-act), ADR
  0144) (user report A6).
- Codes and sign-in pushes go out in their reader's language: auth's
  text messages and mails, the time a code works for, and ciba's
  `PUSH_TITLE` and `PUSH_BODY` are written in the user's language where
  the user model names its field (`LANGUAGE_FIELD`), else in the language
  of the request that asked, which the request hands to the task, else
  in `LANGUAGE_CODE`. domainkit's catalogs and auth's mail templates have
  them in Arabic; a project's own templates and push text are used as
  before. `language_of` and `language_argument` are in
  `auth.integration`. They were in English whatever `LANGUAGES` listed
  ([The language of codes](docs/auth/logging-in.md#the-language-of-codes),
  ADR 0149) (user report A11).
- Mail templates in other languages: `auth/password_reset_code.ar.txt`
  beside `auth/password_reset_code.txt`, with its own subject and HTML
  body, is what `render_mail` uses while Arabic is active; `pt` serves
  `pt-br`. A directory searched first with only the template's own files
  still wins, so a project's override is never replaced by a translation
  ([Templates in other languages](docs/mail.md#templates-in-other-languages))
  (user report A11).
- `domainkit docs docs/live.md` (or `python manage.py docs`) prints the
  link of a page that a docstring, a message, a `check` hint, or a
  generated note names, for the release installed, under its tag;
  `domainkit docs "ADR 0057"` links that release's index of decisions.
  The wheel holds no `docs/`, so from an installed package these names
  led nowhere. A test checks that every page and decision the code
  names is there
  ([`docs`](docs/reference/commands.md#docs-link-a-page-of-the-documentation),
  ADR 0152) (user report D2).
- A user changes their own email address or mobile number by proving the
  new one first. `POST /auth/email-verification` takes `{"email"}`, and
  `/mobile-verification` `{"mobile_number"}`: the value is held in a new
  table, `domainkit_pending_identifiers` (`uow.pending_identifiers`), the
  code goes to it, and the account keeps the one it has, which still logs
  in and receives codes. The code makes the swap
  (`AbstractUser.change_email`, `change_mobile_number`), and only then are
  `EmailChanged` or `MobileNumberChanged` recorded. A held value lasts as
  long as its last code (`AUTH.CODE_TTL`), reserves nothing (an account
  that proved it first keeps it, `409`; one that never did gives it up),
  and, in the phone modes, only a request the user's device signed holds
  one. Staff still set a value at once, unproved, which drops the one the
  user held. Run `makemigrations`, then `migrate`
  ([Changing an address or a number](docs/auth/users.md#changing-an-address-or-a-number),
  [upgrading.md](docs/upgrading.md#23-to-24), ADR 0153) (user report A2).

### Changed

- The admin API runs its own checks (the staff member's bounds, the
  fields, a password's validators) before the `on_admin_change` checks,
  which now see only changes the API would make (user report A9).
- `seed`, `privacy export`, and `privacy erase` start the domains first,
  as serving and `runworker` do (`needs_domains`): their `on_startup`
  hooks run before, and their `on_shutdown` hooks after. They run other
  domains' hooks, written for the started application: with a key
  service that is not `local`, a hook that looked up by an encrypted
  field's blind index raised `KeysNotLoaded`, as nothing had unwrapped
  the data keys. `@action(needs_domains=True)` marks one action of an
  `ActionCommand` so. The other built-in commands need nothing the
  startup gives, and still run without it; the commands reference says
  why for each ([Commands that start the domains](docs/reference/commands.md#commands-that-start-the-domains),
  ADR 0156, user report W1).
- A request reads a user's grants on one object once: within an HTTP
  request with credentials, `ObjectPermissionBackend` answers every
  permission of a user on an object with one query, however many rules
  and use cases ask, where each `has_perm` ran it again. A commit in the
  request drops what it kept, so a grant or a revocation is seen at once;
  WebSockets, event streams once they stream, and work outside a request
  keep nothing. `memoised(key, compute)` lets a project's backend do the
  same, and `memoised_permissions()` gives a task one for a block
  ([Checking permissions](docs/auth/users.md#checking-permissions)) (user
  report A11).
- `POLL_INTERVAL_IDLE` applies to the relay too while commits publish
  themselves to the broker (`PUBLISH_ON_COMMIT`): it polled the outbox
  every `POLL_INTERVAL` for what commits had already published (user
  report W9).
- `runworker --metrics-port` asks for `METRICS_TOKEN` when it is set, as
  the web's `/metrics` does; it served anyone who reached the port
  (user report W9).
- Kafka: a publish that fails because the cluster cannot take it now (a
  lost connection, a partition without a leader, too few replicas, a
  timeout) is `BrokerUnavailable`, which opens the publishing breaker; it
  was `BrokerRefused`, which kept it closed through an outage (user
  report W9).
- `live.W003` also warns, where deployed and with no `LIVE_FANOUT`, when
  live routes (WebSockets, event streams) are served and events are
  committed by more than one process: the server's worker processes
  (`--workers`, `WEB_CONCURRENCY`, `UVICORN_WORKERS`, `GRANIAN_WORKERS`,
  `GUNICORN_CMD_ARGS`), or the messaging worker. It warned only when
  domains shared types, so a project that shared none was never told
  that its clients miss what other processes commit. A deployed
  application logs it when it starts, too. `fanout_warnings(routes)`
  takes the routes to look at
  ([Every process's events](docs/live.md#every-processs-events), ADR
  0157) (user report L1).
- The pages say why the outbox and the audit trail are not partitioned
  by time (`partition_by_range` refuses them), and what keeps them small
  instead: the outbox's cleanup, and `audit prune` below a checkpoint
  ([Partitioning](docs/databases.md#partitioning), ADR 0157) (user report
  W9).
- FCM's `404` without `UNREGISTERED` is no longer a token gone: a wrong
  `PROJECT_ID` could answer so, and every token sent to would have been
  forgotten. It is tried again (user report N2).
- RabbitMQ's `check()` opens and closes a channel: a round trip. It only
  reached for the publishing channel, which aio-pika keeps while it
  reconnects, so `broker check`, and the worker's heartbeat, passed with
  the broker down (user report W7).
- A key rotation passes `check --deploy`: `KEYS.DATA_KEYS` keeping a
  retired key is `keys.I001`, an info, while `keys reencrypt` moves what
  it seals. It was `keys.W001`, a warning, which `check --deploy` refused
  for the whole rotation. `keys status --check` still fails (`keys.W001`)
  while anything is sealed under one (user report C4).
- A key service with no `DATA_KEYS` loads, so `keys generate` makes the
  first data key: the settings refused it, with the hint to run
  `keys generate`, which could not start for that reason. Nothing can be
  sealed or opened then, and startup and `check` refuse it (`keys.E003`)
  (user report C3).
- `domainkit.contrib.auth.repositories` is a package: its 1,852 lines
  are five modules, by what is stored (accounts, tokens, principals,
  factors, signups). Every name is still imported from
  `auth.repositories`, and no code changed (audit findings A1, A4).
- No module imports another module's underscore names. Auth's route
  modules took nine helpers from `auth.api` (`_errors`, `_no_store`,
  `_credentials`, `_throttle` and others): they are now in one internal
  module, `auth._http`, and 12 more such names across the apps got
  public names in the modules that own them. A test fails on any new
  import of that kind. Nothing a project imports changed (audit finding
  A1).
- The layer rules let the infrastructure layer import
  `domainkit.http.client`, the outgoing HTTP client, as an adapter that
  calls another service must; a project no longer needs a layer of its
  own for it. Every other `domainkit.http` module stays forbidden there,
  and the whole package in the application layer. A project that names
  the client in `ARCHITECTURE.FORBIDDEN_LIBRARIES` still forbids it
  (`ALLOWED_MODULES`, [Layer rules](docs/reference/settings.md#layer-rules),
  ADR 0003) (user report D2).
- The ledger docs say why PYSEC-2026-1325 (CVE-2024-23342, a timing
  attack on python-ecdsa's signing, which the `immudb` extra installs)
  does not apply: immudb's SDK only verifies the server's signed states
  with its public key, which the advisory leaves unaffected. A project
  ignores it with `pip-audit --ignore-vuln PYSEC-2026-1325`; a test keeps
  every advisory CI ignores explained
  ([Trust in the ledger](docs/databases.md#trust-in-the-ledger))
  (user report D2).
- `runserver` and the test plugin import uvicorn only when it serves:
  `runserver --server granian` runs where uvicorn is not installed
  (user report S3).
- "Server limits" gives Granian a section of its own, which translates
  uvicorn's options as checked with Granian 2.8.4. Its table said
  otherwise: an idle connection lives `--http1-header-read-timeout`, at
  most 60 seconds; `--backpressure` counts connections, idle ones
  included, and the next one waits unanswered; `--workers-kill-timeout`
  counts the application's shutdown too, which a killed worker skips.
  Its Granian command now keeps the header block to 16 KiB, and the
  connections open 60 seconds, as the proxy's idle timeout must be
  shorter ([Granian](docs/reference/servers.md#granian)) (user report
  S1).
- The image `init` writes runs `python manage.py serve`, which starts
  uvicorn there with the options its command line gave; its processes
  are still `WEB_CONCURRENCY`. A project's own `Dockerfile` keeps its
  command; `CMD ["python", "manage.py", "serve"]` replaces it
  ([The `serve` command](docs/reference/servers.md#the-serve-command))
  (user report S1).
- "Server limits" says that uvicorn's `--h11-max-incomplete-event-size`
  holds with its h11 parser only, for a header block still arriving:
  its httptools parser, which `uvicorn[standard]` installs and prefers,
  let a 100 KB header through, so the proxy must limit headers (user
  report S1).
- "Server limits" says that `check --deploy`, in a container of its own,
  sees the server's variables, never its arguments
  ([WebSocket message size](docs/reference/servers.md#websocket-message-size))
  (user report S3).
- The testing guide shows how to run one check as a deployed
  application, where `settings.ENVIRONMENT = "production"` validates the
  whole test settings as production's: load the production settings
  with `use_settings`, and the variables they read
  ([One check as deployed](docs/testing.md#one-check-as-deployed)) (user
  report T1).

### Deprecated

- uvicorn as a dependency of every install. It stays one in 2.x; 3.0
  moves it to an extra, `domainkit[uvicorn]`, which a project that serves
  with uvicorn, runs `runserver` with it, or uses `live_server` then
  installs ("Upgrading", 2.3 to 2.4) (user report S3).
- The phone's free-text step-up, `POST /app-sign-in/step-up` and its
  token and wait routes: the phone shows the page's words, and its
  approval opens a window for every guarded act. They work through 2.x,
  answer with `Deprecation` and `Link` headers (RFC 9745), and the asking
  route warns once a process (`DomainkitDeprecationWarning`); 3.0 removes
  them.
  Declare the act as an `Action` and have the phone confirm it
  (`/app-sign-in/authorizations/{id}`): see
  [upgrading.md](docs/upgrading.md#move-from-the-phones-free-text-step-up-to-action-authorizations)
  (user report A6).

### Fixed

- A refusal that will come again is no longer tried as an outage is, for
  text messages and mail too. Each SMS adapter lists the codes its
  provider documents for a message it will refuse again (`lasting`): an
  invalid or non-mobile number, a recipient who opted out or is barred, a
  region the account may not send to, a text it cannot take (Twilio,
  Vonage, SNS, Unifonic, Huawei Cloud), and raises `NotificationRefused`
  for them. Mail gets `MailRefused`, a `MailDeliveryFailed` the mail task
  no longer retries (`dont_retry_on`): SMTP's permanent `5xx` replies to
  the sender, every recipient (`550` mailbox unavailable; not `552`,
  which RFC 5321 makes temporary there), or the message, and the codes
  SES, SendGrid, Mailgun, and Postmark document for a message they will
  refuse again. Each is dead-lettered after one try, not five, and keeps
  the provider's code in `code` (ADR 0156, user report N2).
- The images `init` writes install the wheels a build offers
  (`--build-context wheels=<directory>`) before reading the package
  index. A wheel of the same version as a release, a fork's or a release
  candidate's, lost to the index's copy, and the image ran the release
  instead: CI's image smoke test ran the published domainkit, not the
  wheel it had just built (user report S1).
- A password rule with `async def validate` was accepted and never ran:
  nothing awaited it, so the password it should have refused was stored.
  The routes and commands now await it, and `validate_password`, which
  cannot, raises `ImproperlyConfigured` rather than skip it (ADR 0148,
  user report A11).
- `init`'s links to the documentation name a pre-release's tag
  (`v2.4.0rc1`), as its README's links do, not `main`. The fintech
  profile's last step prints the link of `fintech.md`, not a path the
  project does not have (user report D2).
- Enrolling a first device with a password staff set no longer spends the
  code before it asks for a new password: `403 password_change_required`,
  and `422 invalid_password` for a new one a rule refuses, are answered
  before the code is checked, and the user sends again with the same code
  instead of asking for a second message (`auth.integration.check_first_use`)
  (user report A10).
- A sign-in or step-up the phone approved answers the page's next poll at
  once, however soon it comes: an early poll (a second tab, a retry) got
  `slow_down`, five seconds more, after the phone had already answered.
  The interval still holds back polls of a request that waits (user
  report L2).
- `runworker` starts the installed domains, as serving the application
  does: their `on_startup` hooks run first and their `on_shutdown` hooks
  after. It ran without them, so with a key service other than `local`
  the worker never unwrapped the data keys, and every message that read
  an `Encrypted` field failed with `KeysNotLoaded`. Commands of your own
  opt in with `BaseCommand.needs_domains = True` (user report W1).
- `POST /auth/devices/push-tokens`: a token the user registered before
  keeps its `id` and `created_at`, and is seen again, so an app that
  registers on every start keeps one id. It was deleted and inserted
  with a new id each time. One upsert on the token's digest: two
  registrations of one token at once each succeed, where the second
  could break the unique digest on PostgreSQL. A token that moves to
  another user gets a new id there, as
  [Push tokens](docs/auth/devices.md#push-tokens) says (user report A11).
- `get_all_permissions(superuser, obj)` lists every permission, as
  `has_perm(superuser, perm, obj)` answers before any backend is asked,
  with whatever the backends add. It listed only what the backends
  granted on the object, so a "what may I do" route under-reported a
  superuser. Nothing else changed about what a superuser may do: no
  backend narrows one, as before; see
  [Checking permissions](docs/auth/users.md#checking-permissions)
  (user report A11).
- `APPROVALS.SUPERUSER_APPROVERS=""`, what an unset variable gives in a
  compose file, is read as `None`: superusers approve. The permission's
  pattern refused it, so the project did not start (user report P3).
- The approvals page says what a project with one superuser does:
  `auth.grant_superuser` has no possible approver, and
  `manage.py createsuperuser` is the way out. It also says that with
  `SUPERUSER_APPROVERS` set, a superuser can give that permission to an
  account they control, which then approves; see
  [Making superusers](docs/contrib/approvals.md#making-superusers)
  (user report P3).
- On SQLite, a unit of work that writes, opened inside a read-only one of
  another domain, failed with "database is locked" after 5 seconds: the
  read-only one holds SQLite's read lock until it ends, and in SQLite's
  default journal no other connection commits meanwhile. The test
  plugin's SQLite databases are in write-ahead-log mode now, where it
  commits, as on PostgreSQL
  ([Reads beside writes on SQLite](docs/testing.md#reads-beside-writes-on-sqlite))
  (user report T1).
- The test clients' `another()`, and the clients `authenticated()` and
  the others make through it, sent Starlette's `testclient` address,
  whatever address the client was given (`client=`). They keep it now, so
  a test of a limit per address can give one, a trusted proxy's say
  ([A caller's address](docs/testing.md#a-callers-address)) (user report
  T1).
- On SQLite, a unit of work whose commit is refused as busy ("database
  is locked": a reader's lock outlasted the busy timeout, in the default
  journal) no longer leaves its transaction open on the pooled
  connection. SQLite keeps it open so that the `COMMIT` may be tried
  again, and SQLAlchemy sent no `ROLLBACK`: the next unit of work handed
  that connection read the rows that failed to commit, or could not
  begin, and its own commit wrote them. The pool now rolls back what is
  left open as a connection comes back. PostgreSQL ends the transaction
  itself and was not affected.

### Security

- **Breaking:** `GET /requests` and `GET /requests/{id}` of approvals
  show a caller with `approvals.view_approvalrequest` the requests they
  made and those they may decide, by the request's policy; others are
  `404`. Every viewer read every request's command: amounts, accounts,
  and the users staff act for. The new permission
  `approvals.view_every_approvalrequest` shows every request, as before:
  give it to auditors ([upgrading.md](docs/upgrading.md#23-to-24),
  [Who reads which requests](docs/contrib/approvals.md#who-reads-which-requests),
  ADR 0154) (user report P3).
- When staff change an address or a number through the admin API, the
  codes sent to the old one stop working. A reset or enrollment code
  mailed there before the change still opened the account until it
  expired (ADR 0153) (user report A2).
- `POST /devices/enroll/code` is counted per recipient too, against
  `AUTH.EMAIL_RATE`, as every other request that sends a code is. It was
  counted per client address only, so callers from many addresses could
  have one number texted without end, at the service's cost (SMS
  pumping). The ways of writing one number share its count (user report
  A1).
- Signups refuse a `username` where usernames identify no one
  (`422 unknown_user_field`), and the commands that name a user try
  `AUTH.IDENTIFIERS` first. Before, someone could sign up as
  `{"email": "mallory@...", "username": "victim@example.com"}`: when
  support then ran `unbinddevices victim@example.com` for the victim's
  stolen phone, the command acted on Mallory's account, and said it had
  succeeded. A value that is an address or a number now never finds a
  user by username there, and each command says on stderr whom it found,
  and by which field (`BaseCommand.note`; `uow.users.match_for_staff`)
  (user report A3).
- Password-reset and enrollment codes go only to an address or a number
  its user proved (`email_verified`, `mobile_number_verified`). Someone
  could put the victim's number on their own account, unproved, and have
  the service text it on request; a victim who typed the code set the
  password of that account, and proved their number on it.
  `AUTH.CODES_TO_UNPROVED = True` sends as before, and a reset code that
  reached an address then still proves it
  ([ADR 0141](docs/adr/0141-codes-that-open-an-account-go-only-where-it-was-proved.md),
  amending 0133; user report A2).
- A rule's own refusal is audited, as a 403 is, with its code: `StepUp`'s
  `401 step_up_required`, `DeviceSigned`'s `401 device_signature_refused`,
  and a project rule's coded 403 (`identity_verification_required`) left
  no row, so a stolen session probing routes behind a step-up was
  invisible in the trail. Sampled as 403s are: once per actor and route a
  minute (`record_denial(..., code=)`) (user report A5).
- With `CIBA.APPROVE_LOGINS = "always"`, a password login no bound device
  signed is refused before the password is checked, with one answer for
  every account (`403 phone_approval_required`). It could never log anyone
  in, yet it confirmed a guessed password, told whether a phone was bound,
  and let strangers spend the account's daily count. Gates of that kind
  register with `auth.gates.on_password_login`. In every mode, a password
  staff set is changed on first use only after the login gates passed: a
  refused login replaced it, and ended every login, before (user report
  A4).
- The captcha compares what it was told with what it checks:
  `captcha("signin")`, an action none of `AUTH.CAPTCHA.ON` could name, is
  refused when the route is defined (it never asked for a token);
  `CAPTCHA.HOSTNAMES` refuses a token solved on another site's page, with
  `auth.W008` where deployed while it is empty; `CAPTCHA.CHECK_ACTION`
  refuses one solved for another form (user report A11).
- An approval request's maker can no longer name someone else as the one
  who acts. `POST /approvals/requests` took every field of the command
  from the client, so a command with an `invited_by` or `granted_by` ran
  as if another person had made it. `guard(..., maker_fields=["invited_by"])`
  sets those fields to the maker at submit and checks them at run;
  `guard(..., http=False)` keeps a command off the submit route (user
  report P2).
- `check` warns, where deployed, when messaging may send auth's codes
  after they expired: a code whose worker died mid-send runs again after
  `MESSAGING.VISIBILITY_TIMEOUT` (300 s), and one a broker lost after
  `REPUBLISH_AFTER` (an hour), while codes last `AUTH.CODE_TTL`. Either
  more than half of it is `auth.W009` (user report W8).
- The `tracing` extra's floor is opentelemetry-api 1.45.2, past
  CVE-2026-126360, and the lock takes 1.45.2 (the dev group's
  opentelemetry-sdk with it): `pip-audit` failed on 1.45.1.

## [2.3.0] - 2026-11-11

2.3 hardens the phone modes (`CIBA.APPROVE_LOGINS`), from an audit of
2.2.1. A web session whose thief knew the password could bind a device of
its own, which then counted as the user's phone and signed the real one
out: a user who bound a device now binds another, keeps or removes a push
token, makes a personal token, and links an identity only by a request
one of their devices signs (ADR 0134). That check is now declared on each
route, and a test refuses a route that declares nothing (ADR 0136). A
device's signed requests pass in whatever order they arrive, each once
(ADR 0135). Make and apply the devices' migration; see
[upgrading.md](docs/upgrading.md#22-to-23) for what an app that sends
those requests unsigned changes.

### Security

- In the phone modes (`CIBA.APPROVE_LOGINS`), a web session whose thief
  knew the password could bind a device of its own (`POST /devices`).
  That device counted as the user's phone: it listed the logins, ended
  them, and signed the real phone out. A user who bound a device now
  binds another only by a request one of their devices signs
  (`403 phone_required` otherwise): the old phone sends the new one's
  public key ([Binding another device](docs/auth/devices.md#binding-another-device),
  ADR 0134).
- In the phone modes, the same check now guards registering and removing
  push tokens, making a personal token, and linking or unlinking an
  identity provider's account: a stolen web session could read or stop
  the sign-in pushes, or keep a way in that outlasts the phone ending
  the other logins. See [upgrading.md](docs/upgrading.md#in-the-phone-modes-more-requests-are-signed)
  if your app sends those unsigned.

### Added

- `MANAGES_LOGINS` (`auth.gates`, `auth.integration`): a route dependency
  that runs the `on_manage_logins` checks before the body is read. The
  auth apps' routes that add or remove a way into an account declare it,
  and a test refuses a new one that declares nothing; declare it on your
  own such routes ([Who manages logins](docs/auth/logging-in.md#who-manages-logins),
  ADR 0136).
- `check` warns (`ciba.W001`) when `CIBA.APPROVE_LOGINS` is on and
  `AUTH.CREDENTIAL_CHANGE_DEVICE_LOGINS` is `"end"`: a password change or
  reset would sign the phone out.
- `attach_login_device` and `end_device_logins` (`auth.integration`) take
  `uow=`, to write in the caller's unit of work.
- `DEVICES.SIGNATURE_STORE`: `"database"` (the default) keeps each signed
  request in a table; `"cache"` keeps it in the default cache, so a
  signed request writes to no database. The cache must be shared by
  every process, and signed requests are refused while it is down
  ([Bound devices](docs/auth/devices.md#bound-devices), ADR 0135).

### Changed

- Signed requests of a bound device pass in whatever order they arrive.
  Each had to be later than the device's last, so the earlier of two
  requests an app sent together was refused
  (`401 device_signature_refused`). Each request is now kept while its
  time is within `DEVICES.SIGNATURE_WINDOW`, and works once. The devices
  app gains a table: run `makemigrations`, then `migrate`
  ([upgrading.md](docs/upgrading.md#22-to-23), ADR 0135).
- A device's `last_used_at` is written at most once a minute, not with
  every signed request.

### Removed

- `DeviceStore.advance`: `use` and `touch` replace it.

### Fixed

- Unbinding a device removed it and ended its logins in two transactions,
  and binding one wrote the device and the mark on its login in two. A
  failure between them left a login for a device that was gone. Each is
  one transaction now.
- Two devices bound at once could both pass `DEVICES.MAX_DEVICES`: binds
  now take the user's lock.
- A bind that another device signed marked the signer's login as the new
  device's, where that login had no device yet.

## [2.2.1] - 2026-11-10

A fix for signups: an address or a mobile number that another account
holds, but never proved, no longer stops its owner from signing up with
it. The signup that proves it takes it, and the account that held it
loses it (ADR 0133). Usernames, and addresses and numbers an account
proved, still stop a signup. Nothing to migrate; a project that overrides
the `auth/signup_code` mail template may override the new
`auth/signup_code_held` too.

### Fixed

- A signup with an address or a mobile number that another account holds
  but never proved was refused, so the address's owner could never sign
  up with it. Such an account no longer stops a signup:
  - The code goes out, and the signup that uses it takes the address or
    the number, verified. The holder loses it, recorded as
    `auth.email_released` or `auth.mobile_number_released`, and its codes
    sent there stop working.
  - A holder left with nothing it logs in by is ended as an erased
    account is: deactivated, its password unusable, its tokens deleted.
  - The code's mail (`auth/signup_code_held`) warns that an account holds
    the address unproved, and that logging in or resetting the password
    keeps it.
  - A password reset whose code was sent to the address or the number now
    proves it.

  A username, and an address or a number an account proved, still stop a
  signup ([Signing up](docs/auth/logging-in.md#signing-up), ADR 0133).

## [2.2.0] - 2026-11-10

2.2 lets the user's phone see and end their web sessions, and keeps a
stolen web session from turning against the phone. Each login now records
how it signed in, and from which browser and address. In the phone modes,
only the phone lists and ends logins, unbinds devices, and manages the
second factors. A project chooses whether a password change, a reset, or
turning the second factor on signs the phone out too
(`AUTH.CREDENTIAL_CHANGE_DEVICE_LOGINS`; ADRs 0130 to 0132). Make and apply
the tokens' migration; see [upgrading.md](docs/upgrading.md#21-to-22) for
what changes in the phone modes.

### Added

- Each login records where it came from: how it signed in (`method`:
  `password`, `passkey`, `device`, `push`, `qr`, `provider`, or
  `impersonation`), the browser or app (`agent`), the address (`ip`), and
  the bound device that logged in (`device_id`). `GET /auth/tokens`
  answers them with each token, so a user can tell one login from
  another ([Where each login came from](docs/auth/logging-in.md#where-each-login-came-from),
  ADR 0130). The tokens table gains four nullable columns: run
  `makemigrations`, then `migrate`.
- `POST /auth/logout` with `{"others": true}` ends every other login of
  the user and keeps the one asking. Personal tokens stay.
- Auth's `on_manage_logins` hook (`domainkit.contrib.auth.gates`): checks
  that run before a user's logins are listed, before one that is not the
  request's own ends, and before `everywhere` or `others`.
- With `CIBA.APPROVE_LOGINS` set, only the user's bound phone manages
  their logins: those requests must be signed by the device, else
  `403 phone_required`. The phone lists the web sessions and ends one,
  all but itself, or all ([Managing logins from the
  phone](docs/auth/ciba.md#managing-logins-from-the-phone)).
- `issue_login` and `start_browser_session` take `method=` and
  `device_id=`; `LoginMethod` is in `auth.integration`.
- `privacy export` lists the user's tokens under `copies.auth`: their
  kind, name, dates, and origin, never their value.
- `AUTH.CREDENTIAL_CHANGE_DEVICE_LOGINS` chooses what the user's password
  change or reset, or turning the second factor on, does to the logins of
  their bound devices: `"end"` (the
  default, as before), `"keep"`, or `"ask"`, where the request's
  `keep_device_logins` decides, and asking to end them is checked as
  managing logins (`403 phone_required` in the phone modes). Every other
  login ends in each case ([Credential changes and the phone](docs/auth/logging-in.md#credential-changes-and-the-phone), ADR 0131, ADR 0132).
- A login whose request a bound device signed, and the login a device was
  bound with, record the device's id.

### Changed

- Unbinding a device (`DELETE /devices/{id}`) ends its logins, and in the
  phone modes needs a request one of the user's devices signs
  (`403 phone_required`): a stolen web session could unbind the phone.
- In the phone modes, the second factors are the phone's to manage: turning
  the authenticator app on or off, new recovery codes, and adding or
  removing a passkey need a request one of the user's devices signs
  (`403 phone_required`). A stolen web session whose thief knew the
  password could add a factor of its own and step up without the phone
  (ADR 0132).

## [2.1.2] - 2026-11-09

A fix for projects whose users log in by email address or mobile number
(`AUTH.IDENTIFIERS`): staff can find those users again, in the admin API
and from the command line. Without `AUTH.IDENTIFIERS`, nothing changes.

### Fixed

- Users known by an email address or a mobile number alone (1.8's
  `AUTH.IDENTIFIERS`, with no username) could not be found by staff:
  - The admin API's `GET /admin/auth/users?search=` matched the username
    alone, so it never found them. It now matches part of the username,
    the email address, or the mobile number, those of `AUTH.IDENTIFIERS`,
    in any case; a mobile number also in any form that normalizes to it
    (`+20 100 123 4567`). An encrypted field matches only its whole
    value, through its blind index. The users are listed by the first
    field of `AUTH.IDENTIFIERS` (by username without the setting, as
    before), and every page reaches them.
  - `changepassword`, `createtoken`, `cleartokens --user`, `resetmfa`,
    `addcertificate`, and `unbinddevices` took the username alone, and
    answered `User '...' does not exist.` for them. They take the email
    address or the mobile number too, where `AUTH.IDENTIFIERS` names
    them; a username still names its user.
  - `uow.users.page(search=...)` searches the same fields.

## [2.1.1] - 2026-11-09

The release of 2.1.0 stopped before publishing: its tag was put on a later
commit, not on the release commit, and the release's check refused it. So
2.1.0 reached no package index, and 2.1.1 is the first published release
with 2.1.0's changes (below). Upgrade from 2.0 to 2.1.1 as the 2.1.0
entries and [upgrading.md](docs/upgrading.md#20-to-21) describe. Nothing
else changed for projects.

## [2.1.0] - 2026-11-08

2.1 makes the user's phone their identity: web sign-ins, step-ups and
payments approved from the mobile app, and OpenID Connect CIBA for other
clients. It breaks nothing a 2.0 project relies on. One route was renamed
to end a clash that kept two apps from running together; if your clients
call the identity providers' login by its operation id, see
[upgrading.md](docs/upgrading.md#20-to-21).

### Added

- `domainkit.contrib.ciba`: sign-ins approved from the user's phone
  ([Sign-in approvals](docs/auth/ciba.md), ADR 0128).
  - **Web pages:** `/app-sign-in/push` (the user's apps get a push; the page
    shows two digits the phone types) or `/app-sign-in/qr` (a single-use
    QR code the phone scans), then poll `/app-sign-in/token` or
    `/app-sign-in/session` for a login.
  - **The phone:** lists, claims, approves, denies or reports sign-ins with
    requests its bound key signs.
  - **OIDC clients:** the OpenID Provider's CIBA routes (`/bc-authorize`,
    the `/qr-authorize` extension, the token endpoint with the CIBA grant,
    discovery, JWKS) give registered clients a scoped access token and an
    ID token signed with `AUTH.JWT`'s asymmetric key. Clients authenticate
    with a hashed secret or `private_key_jwt`, and are managed with the
    `ciba` command.
  - **Defences:** decoys for users who are unknown or cannot be asked, no
    `unknown_user_id`, at most `MAX_PENDING` pushes, a cooldown after a
    report, `slow_down`, and handles that work once.
- `CIBA.APPROVE_LOGINS` makes the mobile app the user's identity: a user
  with a bound device logs in only from it, or once approved from it
  (`403 phone_approval_required`).
- Auth's login gates (`domainkit.contrib.auth.gates`): checks every login
  passes. `/login`, `/session`, `/mfa/login`, `/session/mfa`, the passkey
  and device logins, and the identity providers' logins run them, and a
  login that skips them fails closed (`LoginNotGated`).
- `DEVICES.DEVICE_LOGIN` adds `POST /devices/login`: a bound device logs
  its user in by its signature alone.
- `unbinddevices` unbinds a user's devices and ends their sessions, for
  one who lost their phone.
- `auth.integration` exports what apps built on auth use for these:
  `start_browser_session`, `check_origin`, `CsrfOut`, `attempt`,
  `address_key`, `audit_refusal`, `auth_settings`, `UserLoggedOut`, and
  the login gates.
- The phone as identity, completed (ADR 0129):
  - **Enrollment:** `DEVICES.ENROLLMENT` adds `POST /devices/enroll/code`
    and `POST /devices/enroll`. A user with no bound device binds the
    first one with a code sent to the account, the password, and the new
    key's signature, and is logged in. A user with a second factor sends
    its code too (`otp`), and a password staff set is changed first
    (`new_password`). A user with a bound device enrolls no other
    (`409 device_already_bound`). A lost phone is recovered through
    support only (`unbinddevices`).
  - **Strict mode:** `CIBA.APPROVE_LOGINS = "always"` refuses users with
    no bound device too (`403 phone_enrollment_required`). Every login
    is signed by a bound device, approved from one, or the enrollment.
    `ciba.E005` refuses it without `DEVICES.ENROLLMENT`.
  - **Step-ups from the phone:** a signed-in web session asks the phone
    to approve an action (`/app-sign-in/step-up`). Once approved, the
    session steps up with `amr` `["hwk"]`, and `StepUp` rules let it
    through.
  - **Transactions from the phone:** `/app-sign-in/transactions/{id}`
    asks the phone to confirm an `auth.sca` transaction. The phone is
    shown its amount and payee, and the answer is its authorization.
  - Each request has a `kind` and is bound to the session that asked: a
    step-up never redeems as a login.
  - `auth.integration` adds `send_code`, `target_of`, `account_key`,
    `needs_second_factor`, `second_factor_holds`, `first_use_after_code`,
    `sca_transaction` and `confirm_transaction_with`.

### Changed

- The identity providers' login route (`POST /auth/identity/{name}/login`)
  is named `start_provider_login`, which is its OpenAPI operation id:
  `start_login` was the passkey login's name too, so a project that
  mounted both apps failed `check` (`openapi.E001`) and could not start
  in staging or production. Its path, method and answers are unchanged; a
  client generated from the schema calls it by the new name
  ([upgrading.md](docs/upgrading.md#20-to-21)).

### Fixed

- `domainkit.contrib.devices` (and `ciba`, which uses it) needed
  `cryptography`, which no extra named: a plain install failed with a
  `ModuleNotFoundError`, while its page said nothing was needed. The new
  `devices` extra installs it, and an app of domainkit's that misses its
  extra names it.
- `dbshell` passes a port given in the URL's query (`?host=/run/pg&port=5433`)
  and `host:port` pairs to `psql`, as asyncpg reads them; it connected to
  5432 before.
- A `private_key_jwt` assertion that expires past year 9999 is
  `invalid_client`, not a 500.
- CIBA's step-up and transaction routes have names of their own; one was
  the passkey step-up's. A test now mounts every router the apps ship and
  requires their names to differ.

## [2.0.0] - 2026-11-05

2.0 removes what 1.x deprecated: verification links are gone, and codes
are the only way. Each breaking change is marked **Breaking:** below, and
[upgrading.md](docs/upgrading.md#18-to-20) says what to do for each.

### Changed

- **Breaking:** an app's home database cannot keep a schema per tenant: `AUDIT.DATABASE`,
  `MESSAGING.DATABASE`, `IDEMPOTENCY.DATABASE`, and the database that
  `DATABASE_ROUTING` gives a shared app (such as `auth` or `flags`) refuse
  one of `TENANCY.SCHEMA_DATABASES`, as they refuse a shard group. Its own
  schema holds no tables, so the records made outside a tenant (operator
  commands, refused logins, ledger states, periodic tasks) failed. Name
  another alias for these settings, and run plain `migrate` for it.
- On asyncpg outside PgBouncer, `POOL_PRE_PING` tests only a connection
  that rested in the pool for a second or more. One the server closed is
  still replaced as it leaves the pool: asyncpg sees that without a round
  trip. A busy process sends no pings: one fewer round trip for each
  connection a request takes, two for an authenticated read (ADR 0127).
- A read-only session no longer parses the database's URL each time it
  opens: a `Reads.STATEMENTS` read costs about a tenth less.

### Removed

- **Breaking:** the links of password resets, email verification, and
  signups, deprecated in 1.8 (ADR 0126). Codes are the only way: the
  routes `POST /password-reset/confirm`, `/email-verification/confirm`,
  and `/signup/confirm`, the tasks `send_password_reset` and
  `send_signup_link`, the templates `auth/password_reset`,
  `auth/email_verification`, and `auth/signup_confirm`, and the check
  `auth.E006` are gone. The settings `AUTH.VERIFICATION`,
  `PASSWORD_RESET_URL`, `PASSWORD_RESET_TIMEOUT`,
  `EMAIL_VERIFICATION_URL`, `EMAIL_VERIFICATION_TIMEOUT`, and
  `SIGNUP_URL` are refused, each named, with what to do
  ([upgrading.md](docs/upgrading.md#18-to-20)).
- **Breaking:** `domainkit.contrib.webhooks.guard` no longer passes on the
  names of `domainkit.http.guard` (`MAX_URL_LENGTH`, `METADATA_ADDRESSES`,
  `METADATA_HOSTS`, `NAT64`, `judged`, `refusal`), internals since 1.0:
  import them from `domainkit.http.guard`. `apps.E002` stays.

### Fixed

- `AUDIT.DATABASE` and `MESSAGING.DATABASE` on an alias where no domain
  lives had no tables: `migrate` left them out. `migrate` makes them now,
  and `runworker` and the publisher work the home outbox there.
- A signup by code for an address that has an account deleted the
  pending signup before mailing the address: when that mail failed, the
  worker's retry told nothing. The mail now goes first, as it did for
  links.
- Two codes issued at once for one address or number (two signups with
  one address, run by two workers) broke the codes table's unique key on
  PostgreSQL: one task failed, and its code went out only on a retry. A
  code is issued with one upsert now, and the later one is the code that
  works.
- In staging and production, a project whose audited database keeps a
  schema per tenant (`TENANCY.SCHEMA_DATABASES`) refused to start: the
  startup check asked the database's own schema for the trail's triggers,
  and plain `migrate` never makes that trail. It is no longer asked there.
- `audit prune`, `audit verify --export`, and the startup check of the
  triggers covered the database's own schema only, not each tenant's
  trail. They cover each tenant's trail now: a prune's checkpoint and
  ledger key name the trail (`default/tenant_acme`), the prune is recorded
  in the trail it pruned, and the startup check asks every tenant schema
  for its triggers in one query (audit A6-4, its leftovers).

### Security

- A read-only unit of work with `reads=Reads.STATEMENTS`, run as a tenant
  on a database of `TENANCY.SCHEMA_DATABASES`, read the database's own
  schema, not the tenant's: `SET LOCAL search_path` sets nothing outside a
  transaction, and those reads run without one. It reads in a transaction
  there now, as `Reads.TRANSACTION` does.
- A new project's `Dockerfile` pins its base image by digest, and `init`
  writes `.github/dependabot.yml`, so Dependabot proposes the new digest,
  the lock's updates, and the workflow's actions each week (audit A7-2,
  its leftover).

## [1.8.0] - 2026-11-05

### Added

- The built-in `User` has a `mobile_number` (E.164, unique when set) and
  a `mobile_number_verified` flag, and its `username` is optional (unique
  when set). A user needs at least one of a username, an email address,
  or a mobile number (`422 identifier_required`). `get_username()`
  returns the first one that is set. Run `makemigrations` and `migrate`
  once (ADR 0126).
- `AUTH.IDENTIFIERS` names the user fields that identify a user, in the
  order a login tries them, such as `("email", "mobile_number")`. Its
  default is the user model's `USERNAME_FIELD` alone, as before. A field
  the user model does not have, or one named twice, stops startup
  (`auth.E011`).
- `AUTH.VERIFICATION` (`"link"` or `"code"`), `AUTH.CODE_TTL`, and
  `AUTH.CODE_ATTEMPTS`, for verification by code (ADR 0126).
- `POST /auth/login` and `POST /auth/session` take an `identifier`: an
  email address, a mobile number, or a username, by the fields of
  `AUTH.IDENTIFIERS`. `username`, its old name, still works, and
  backends get the value under both names. Wrong logins count against
  one account however its number is written.
- Where `email` is in `AUTH.IDENTIFIERS`, a second user with an address
  that another has, in any case, is refused (`409 email_taken`), under a
  lock on the address on PostgreSQL.
- `UserRepository.find_by_identifier`, and `create_user` with no
  username.
- Email verification by code: with `AUTH.VERIFICATION` set to `"code"`,
  `POST /auth/email-verification` mails 6 digits, and
  `POST /auth/email-verification/code` takes them (`400
  invalid_verification_code` when wrong, spent, or expired). Codes live
  in the new table `domainkit_auth_codes`, as HMACs only; run
  `makemigrations` and `migrate`.
- Password reset by code: `POST /auth/password-reset` takes an
  `identifier` and sends a code by mail, or by text message for a mobile
  number; `POST /auth/password-reset/code` takes the identifier, the
  code, and the new password.
- Mobile number verification: `POST /auth/mobile-verification` texts a
  code, and `POST /auth/mobile-verification/code` takes it.
- `auth.E107`: the reset or signup routes send codes to numbers, and
  `domainkit.contrib.notifications` is not installed.
- Signup by code: `POST /auth/signup` takes an optional `username`, and,
  where numbers identify users, a `mobile_number` alone; the code goes by
  mail or text message, and `POST /auth/signup/code` makes the account.
  `domainkit_pending_signups` gets a `mobile_number`, and its `username`
  and `email` may be empty; `domainkit_auth_codes` keeps the `signup_id`.
- `normalize_mobile_number`, and the problems `invalid_mobile_number`,
  `mobile_number_taken`, `email_taken`, and `identifier_required`
  (`domainkit.contrib.auth`).

### Changed

- `init` writes `AUTH.IDENTIFIERS = ("email", "mobile_number")` and
  `AUTH.VERIFICATION = "code"` for new projects: people log in with an
  email address or a mobile number, and the username is optional.
  `startdomain` prints the login by email address.
- A new user needs one of the fields that `AUTH.IDENTIFIERS` names
  (`422 identifier_required`); by default that is the username, as
  before. The admin API's `POST /admin/auth/users`, `createsuperuser`,
  and the test helpers (`create_user`, `client.authenticated()`) take no
  username where it does not identify users. `createsuperuser` has an
  option for each identifier, such as `--mobile_number`.

### Deprecated

- Links for email verification, password resets, and signups
  (`AUTH.VERIFICATION = "link"`, the default in 1.x). They go in 2.0; use
  codes ("Upgrading", 1.7 to 1.8).

### Fixed

- `contrib.phones` took digits of any script (`\d`) in a phone number,
  such as Arabic-Indic digits. It now takes ASCII digits only, as E.164
  says.

## [1.7.1] - 2026-11-04

### Fixed

- `domainkit init NAME .` refused any directory that was not empty, so
  it failed in a fresh clone of the repository the project was meant for
  (its `.git`, `README.md`, or `.github`). `init` now writes into an
  existing directory, next to the files there, and refuses only when a
  file it would write is already there, naming those files. Its next
  steps leave out `cd` when the project is in the current directory.

## [1.7.0] - 2026-11-04

### Changed

- Guarded routes serve requests without resolving `access.bearer`, the
  dependency that only puts the bearer token in OpenAPI: about
  98 calls less on every authenticated route (a write 2,054, a resource
  command 2,726, a posting 8,049). OpenAPI still documents the token, and
  the authentication middleware checks it as before. Only the dependency
  `Require` and `authenticated_user` name for OpenAPI
  (`access.documenting_bearer`) is left out: a project's own
  `Depends(access.bearer)` still reads the header.
- `init`'s next steps install the project's dev group (`pip install
  --group dev`), whose ruff formats what the generators write; without it
  the new project failed its own lint step. The warning a generator gives
  without ruff names that command, and says the code runs as it is.

### Security

- **Breaking:** `LDAPBackend` took any certificate over `ldaps://` and
  `START_TLS` (ldap3 checks none by default), so anyone on the path to the
  directory could read the reader's password and every password a login
  sent, or answer "bound" for any password with any groups. The
  certificate and its name are checked now, against the system's
  certificates or `IDENTITY.LDAP.CA_CERTIFICATES`; staging and production
  refuse `ldap://` without `START_TLS` (`security.E020`) (audit A2-3).
- On Linux and macOS every login that reached `LDAPBackend` answered 500,
  and its refusal was not audited: ldap3 cannot pack a fractional
  `TIMEOUT`. It is rounded up to whole seconds, and any failure of the
  directory now refuses the password (A2-4).
- **Breaking:** a provider's answer (OAuth 2's `state`, SAML's
  `RelayState` and its ticket) was finished in whichever browser sent it,
  so an attacker's own flow, finished in a victim's browser, logged the
  victim into the attacker's account or linked the victim's identity to
  it. A flow is finished only in the browser that started it: the OAuth 2
  start answers a `binding` the callback must send back, and SAML's start
  sets a cookie that the ACS and the ticket's redemption read (A2-2).
- **Breaking:** linking an identity at a provider needed only an access
  token, worked while staff acted as the user, and was not audited:
  whoever held a stolen token could link their own identity and keep the
  account. A link now asks for the password or a step-up in the last ten
  minutes, as adding a passkey does, never as an impersonation; linking
  and unlinking are audited (`identity.identity_linked`,
  `identity.identity_unlinked`) (A2-1). `POST /auth/identity/{name}/link`
  takes `{"password"}`.
- **Breaking:** one staff member could make an approval request and
  approve it twice, by impersonating the maker and then another approver.
  Approval requests are submitted, approved, rejected, and cancelled in
  one's own name only (A3-1).
- Under multi-tenancy, login and password throttles were counted apart per
  tenant, so naming another tenant (a header, a subdomain) started an
  account's daily count afresh; principals' stamps written while a tenant
  was served were never read by authentication, which runs before the
  tenant is known, so a revoked token or a deactivated user was served in
  other processes until the principal cache's `TTL`; and a flag changed in
  one tenant reached the others only once their entries expired. These are
  every tenant's now (`shared_keys()`, new in `domainkit.ddd.tenancy`)
  (A5-1, A5-2).
- An `Idempotency-Key` sent to two tenants replayed the first tenant's
  answer in the second, whose request never ran. A key is the tenant's own
  now (A3-2).
- A generic `PATCH` (`crud=True` with `writable=ALL_FIELDS`) could set a
  tenant's row's `tenant_id`, moving it into another tenant. A tenant's
  aggregate's `tenant_id` is now generated, as its id and version are: no
  write schema takes it, `writable` refuses it, and `update_rows` cannot
  set it (A5-3).
- An impersonation token kept acting as its user for the rest of
  `AUTH.IMPERSONATION_TTL` after its staff member was deactivated,
  deleted, or lost the right to change users. Each request of such a
  token now checks its staff member again, as the admin API did when it
  was issued (audit A1-1).
- An impersonation token could impersonate in turn: the new token named
  the impersonated staff member, so the trail credited the wrong person,
  each hop began a new TTL, and two superusers could loop back to
  themselves. Impersonating is refused to an impersonation (A1-2).

- CI's build job installed poetry's dependencies at their newest releases,
  without hashes, and ran the built wheel's smoke tests (third-party code)
  before uploading `dist/`: a compromised upstream release could have
  changed the files the attest job signed. The build's tools are installed
  from `.github/requirements/build-tools.txt`, pinned with hashes, and
  `dist/` is uploaded as soon as it is built (A7-1).
- On `TENANCY.SCHEMA_DATABASES`, erasing a person (`shred_subject`, which
  `privacy erase` calls) destroyed their keys in the default schema only:
  their keys in each tenant's schema survived and their values still
  opened, while the erasure reported success (or failed, the default
  schema holding no keys table). `keys status` and `keys reencrypt`
  missed the tenants' schemas the same way. All three visit each tenant's
  schema now (A4-1).
- **Breaking:** deferred evidence (`defer_evidence`) waited in the outbox
  in the clear, where the application's database role could rewrite its
  facts before the worker wrote them, and the ledger then held them as
  intact. The record is signed now, and the worker refuses one whose
  signature does not hold, unsigned ones included: let the queue drain
  before upgrading (A6-2).
- `privacy erase` and `privacy export` never reached the numbers
  `contrib.phones` keeps, the provider accounts of `contrib.identity`
  (with their email), or the passkeys, devices, and push tokens of
  `contrib.devices`: only deleting the user removed them. Each app now
  answers for its own (A6-1).
- `migrate` left `domainkit_audit_checkpoints` and
  `domainkit_ledger_states` without triggers, so the application's role
  could delete a signed checkpoint, or roll a ledger's saved state back
  and so reset the rollback detection it exists for. Checkpoints are
  append-only now, and a ledger's state may only move forward (A6-7).
- **Breaking:** `migrate --tenant NAME --downgrade` dropped a tenant's
  tables in staging and production without `--allow-data-loss`, and no
  downgrade was recorded anywhere. Both need the consent now, and there
  each downgrade is recorded in the audit trail before it runs
  (`operator.migrate.downgrade`, with `--operator`): a record that cannot
  be written stops it (A6-3).
- `shell` and `seed` wrote as `system`, so what an operator changed there
  named nobody, and `dbshell` left no trace. All three take `--operator`
  and run as that operator; `seed` is recorded (`operator.seed`), and in
  staging and production `shell` and `dbshell` are recorded as they open.
  An operator command stopped part way (Ctrl-C) is recorded as a failure,
  not left out: what it did may have been committed (A6-5).
- A ledger read on immudb took the server's answer as it came. The SDK
  proves the value of a key in its transaction, but not an answer
  through a reference, nor the revision's number. A read now refuses a
  reference, another key, and another revision than the one asked for
  (`LedgerTampered`); the latest revision's number stays the server's word
  (A6-6).
- A new project's image and CI installed the newest releases its
  `pyproject.toml` allowed, without hashes, and `.dockerignore` kept any
  lock out. Both now install `requirements.lock` by its hashes when the
  project keeps one, and say how to write it; [deploying.md](docs/deploying.md)
  asks for it, and for the base image by digest, before the first
  deployment (A7-2).
- A presigned upload's URL could replace its file until it expired, after
  the application had checked it. It now only creates the name: S3's
  `If-None-Match: *` and GCS's `x-goog-if-generation-match: 0` are signed,
  and Azure's SAS grants create only. [uploads.md](docs/uploads.md) says
  that such files are neither sniffed nor scanned (A5-4).
- A row sealed for a person with a key they already had, written while
  `shred_subject` erased them, kept its blind index: the erasure's
  clearing could not see the row before it was committed, so a guess of
  the erased value still matched it. The writer now checks, as it
  commits and under the person's lock, that each key it sealed with is
  still there, and clears that person's indexes if not (A4-2).
- On a database that keeps a schema per tenant, each tenant's audit trail
  was left without triggers, and `audit seal`, `audit verify`, and
  `audit forget` never saw it: its rows could be changed unnoticed, and
  `privacy erase` left a person's pseudonym keys there. `migrate --tenant`
  now protects it (the `on_migrated` hooks run in the tenant's schema), and
  `audit seal`, `audit verify`, and `audit forget` cover each tenant's
  trail, under the ledger key `<alias>/<schema>` (A6-4).
- **Breaking:** `AUTH.CAPTCHA` with `login` in `ON` covered `POST
  /auth/login` only: a browser login, `POST /auth/session`, checked the
  same password with no captcha, so a bot could guess passwords there. It
  asks for the same captcha now.
- `create_user` (used by the admin API and `createsuperuser`) compared
  usernames exactly, so `Alice` could be created next to `alice`, while
  signup, the identity providers, and the login throttle took them as one
  name. It refuses a name another user has in any case now.
- An impersonation token, checked again on each request since A1-1, was
  checked for the staff member's right to change users only, not for the
  rule it was issued under: the staff member holds every permission the
  user holds. A user granted more afterwards stayed in reach until the
  token expired. Each request checks that rule too now.

### Fixed

- A body refused by its length before routing was logged with the global
  limit (`MAX_REQUEST_BODY_SIZE`), though a route's larger limit was the
  one it broke. The log names that limit now.

- `diffsettings` failed in every project `init` makes (`Unable to serialize
  unknown type`): `LOGGING` holds classes. It shows them by their dotted
  path now.

- A transaction's keys of subjects and its keys by id were kept under one
  name space, so a subject written as `#` and another key's id would have
  been sealed under that key (audit A4-3).
- An amount written in another script's digits (Arabic-Indic, say) passed
  the ledger's and the limits' schemas, whose `\d` takes any digit, and
  then failed in `Money`: a 500, not a 422. Amounts are ASCII digits
  (audit A3-3).
- A new project's CI built its image under the project's name as typed,
  and Docker refuses capitals (`bankAPI`): the image is now named in lower
  case, in CI and in the Dockerfile's examples.

## [1.6.0] - 2026-11-03

### Added

- Backends from installed packages: a package offers them by name in the
  `domainkit.backends` entry points, and a setting names one without its
  module path (`"BACKEND": "sqlite-queue"`), for caches, brokers, storage,
  search, upload scanning, mail, text messages, and push. Only the named
  backend is loaded; an unknown name suggests the nearest, and one two
  packages offer differently is refused.
- The benchmark ladder gates each rung's peak memory (MiB, within a
  tenth of its budget) and reports the time its process took to start.
- Fuzz tests of every parser of untrusted input (`test_fuzz.py`): query
  strings through a filter set, entity tags, trace headers, signed values,
  WebAuthn data, `Accept`, and `Accept-Language` answer or refuse anything,
  never with a 500; the weekly run tries fifty times the examples.
- OpenSSF Scorecard checks the repository's practices on pushes to `main`
  and weekly (`.github/workflows/scorecard.yml`); its findings go to code
  scanning, and its score to the README's badge.
- The tutorial starts with part 0: a project, one public route, a request,
  and its test, before any word of domain-driven design; part 1 starts
  from it with the bank's accounts.
- Mistakes name the fix: a settings key no model declares names the
  one it is near (`CACHES.default.URl: Extra inputs are not permitted
  (did you mean URL?)`), in a project's settings, an override, and a
  domain's settings; so do an unknown filter (`Unknown filter: nmae (did
  you mean name?).`) and a field or relationship a query names that the
  table does not map.
- The feature inventory's last partial rows: `before_save()` on aggregates
  (`pre_save`); `DatabaseDefault` and `Generated` columns (`db_default`,
  `GeneratedField`); `ObjectRef` references to an aggregate of any model
  (`GenericForeignKey`); `mail_admins` and `report_to_admins` error mails
  to `MAIL["ADMINS"]`; `api_version(request)`; and data migrations with
  `makemigrations --empty`, documented.
- `CACHES` and `BROKERS` entries take a `BACKEND`: a `Store` or a `Broker`
  of the project's own, made from the entry, its `URL` of a scheme of its
  choosing. Three recipes walk the extension points left: an SMS provider,
  a cache store in a SQLite file, and a `PullBroker` over a SQLite file.
- Phone verification: `domainkit.contrib.phones` sends a code by text
  message through the outbox, keeps only an HMAC of it keyed from
  `SECRET_KEY`, refuses it after `CODE_TTL` or `MAX_ATTEMPTS` wrong tries,
  limits sends per number and per user (`429 rate_limited` with
  `Retry-After`), and keeps the number as verified (`PhoneVerified`).
- The tutorial builds a four-file domain; `test_proof.py` measures the
  guide's shop on both layouts (C8: 371 lines against 131).
- Search and places (A8): `F("body").search("late fee")` finds rows
  holding every word (PostgreSQL full-text search; word pieces on SQLite
  and in memory). `domainkit.search` keeps documents in a search engine
  (`SEARCH`: Meilisearch, OpenSearch, or `MemorySearchBackend` for tests).
  `domainkit.ddd.places.Point` is a value object an aggregate can hold:
  PostGIS's `geography(Point, 4326)` on PostgreSQL, JSON elsewhere, and
  `F("location").within(point, meters)` finds those near a place
  (`ST_DWithin`). A `FilterSet` offers `search`, not `within`.
- Multi-tenancy (A7): `TENANCY` and `domainkit.tenancy.TenantMiddleware`
  give each request its tenant (subdomain, header, or a resolver, with a
  membership check). `TenantOwned` aggregates are scoped by their
  repositories: reads and bulk changes see the tenant's rows only, adds
  set it, another's is refused, and no tenant reads nothing unless
  `all_tenants()`. A shard group takes the tenant's database; a
  `SCHEMA_DATABASES` alias works in the tenant's PostgreSQL schema
  (`migrate --tenant`). Cache keys and rate-limit counts are each
  tenant's own; logs name it; queued tasks run as it.
- Brokers beside RabbitMQ (A6), chosen by `BROKERS` URL: Redis Streams
  (`redis(s)://`), NATS JetStream (`nats(+tls)://`, the `nats` extra),
  Kafka (`kafka(+ssl)://`, the `kafka` extra), and Amazon SQS
  (`sqs://<region>`, no SDK). They share one pump (`domainkit.broker.pull`)
  that asks for as many messages as the prefetch has room for and backs
  off while a broker is down. `REDELIVER_AFTER`, `PARTITIONS`, and
  `REPLICAS` are new `BROKERS` keys; `security.E013` takes any TLS scheme.
- Key providers (A5) for `domainkit.contrib.keys`: Google Cloud KMS,
  Azure Key Vault (or a Managed HSM), Huawei Cloud KMS, and an HSM
  through PKCS#11 (the `pkcs11` extra, tested against SoftHSM), each a
  `KEYS.PROVIDER` with its settings; `custom` names a project's own
  `KeyProvider`, made by its `from_options`. Wrapped keys name their
  provider and, where the service versions keys, the version.
- Notification providers (A4), through `domainkit.http.client` with no
  SDK: text messages by Twilio, Vonage, Amazon SNS, Unifonic, and Huawei
  Cloud (`notifications.sms`); push by FCM, APNs over HTTP/2, and Huawei
  Push Kit (`notifications.push`), a backend per platform
  (`PUSH_BACKENDS`); mail by Amazon SES, SendGrid, Mailgun, and Postmark
  (`mail.providers`). Providers read `SMS_OPTIONS`, `PUSH_OPTIONS`, and
  `MAIL.OPTIONS`, checked at startup. A push token its service forgot is
  not tried again (`PushTokenGone`, `PushTokenExpired`). Users' push
  tokens live in `domainkit.contrib.devices` (`notify_user`).
  `HttpClient(http2=True)` speaks HTTP/2; the `push` extra installs `h2`.
- `domainkit.contrib.devices` (A3): passkeys (WebAuthn), checked with
  `cryptography` alone: registered once the user authenticated again,
  logging in with no password and no second factor, and stepping up;
  challenges used once, counters that go back refused. Devices a mobile
  application binds sign requests with a key they never let out
  (`DeviceSigned`): each signature works once, whichever process reads
  it. A passkey's step-up (`mfa`) satisfies any `StepUp`; a device's
  (`hwk`) stands for the authenticator's code.
- `domainkit.contrib.identity` (A2): logging in through OpenID Connect
  and OAuth 2 providers (Google, Microsoft Entra ID, Apple, GitHub, and
  any issuer by discovery), with PKCE, a one-time state and nonce, and ID
  tokens verified against the provider's keys; linking several identities
  to one user, by subject and never by email; signing up through a
  provider that verified an email no account has (`IDENTITY.SIGNUP`).
  SAML 2.0 single sign-on as a service provider (the `saml` extra),
  believing only what the provider signed, for this request, and handing
  the browser a one-time ticket instead of tokens. `LDAPBackend` (the
  `ldap` extra) checks passwords against LDAP or Active Directory and
  keeps mapped groups in step.
- `AUTH.CAPTCHA`: Turnstile, reCAPTCHA, or hCaptcha on login, signup, and
  password reset, checked before anything else and failing closed.
- Impersonation by support staff: `POST /admin/auth/users/{id}/impersonate`
  with a reason, off until `AUTH.IMPERSONATION_TTL` is set. Audited as
  `auth.user_impersonated`; the token's requests are recorded as the staff
  member's, and it reaches no step-up.
- Object storage (A1): `domainkit.storage.s3.S3Storage` (AWS S3, and
  MinIO, Cloudflare R2, Huawei OBS, Alibaba OSS through `endpoint`),
  `domainkit.storage.gcs.GCSStorage`, and
  `domainkit.storage.azure.AzureBlobStorage`, through
  `domainkit.http.client` with no cloud SDK: files of up to 8 MiB in one
  request, larger ones in parts aborted if the content fails, read 4 MiB
  at a time. `presigned_url` and `presigned_upload` let clients fetch and
  send files themselves, an upload's size and type signed on S3 and GCS.
  `domainkit.cloud` holds the credentials they share: Google service
  accounts and Entra ID applications or managed identities. The `cloud`
  extra installs them.
- `UPLOAD_SCANNER`: `save_upload` streams each upload through a virus
  scanner (`ClamAVScanner`, clamd's `INSTREAM`) as it is stored; an
  infected file is never kept (422 `infected_file`), and an unreachable
  scanner refuses the upload (503 `scanner_unavailable`).
- `domainkit.storage.images.thumbnail` (the `images` extra, Pillow): a
  scaled copy of a stored image, decompression bombs refused from the
  header.
- Recipes, walked end to end like the others: service accounts with API
  keys (an authentication class, and settings of the project's own
  through `SETTINGS_CLASS`), and a permission rule of your own.
- Signup takes the user model's other `REQUIRED_FIELDS` under `fields`
  (`AbstractBaseUser.signup_fields()`): each converted to its type and
  checked by its markers at once, kept with the pending signup, and set on
  the account it makes. Startup refuses `REQUIRED_FIELDS` that name a field
  the model lacks or one that changes through its own methods. Pending
  signups gain a nullable `fields` column: run `makemigrations`.
- `Meta.checks` on an aggregate (Django's `CheckConstraint`): named
  criteria such as `{"stock_not_negative": F("stock") >= 0}`. A unit of
  work refuses to commit an aggregate that breaks one with `CheckFailed`
  (422 `check_violation`), in memory as in SQL; `table_for` writes each
  as a check constraint `ck_<table>_<name>`, and `makemigrations` adds one
  declared on a table that exists.
- `addquery` grows a four-file domain: the query and its handler in
  `controllers.py`, its `query_route` in `routes.py`, and a test on
  `in_memory(...)`. With `addcommand` and `addevent`, every generator now
  grows both layouts.
- `@handles(Event, durable=..., timeout=...)` (`domainkit.ddd`, Django's
  `@receiver`): marks a handler; a four-file domain's default
  `DomainConfig` subscribes the handlers its `controllers.py` defines and
  marks when it is ready, so it needs no `apps.py`. `addevent` grows a
  four-file domain with it: the event in `domain.py`, the handler in
  `controllers.py`, and its test.
- `addcommand` grows a four-file domain: the aggregate's method and its
  event in `domain.py`, a `@use_case` in `controllers.py`, its route in
  `routes.py`, and a test on `in_memory(...)`. The generated code passes
  its tests, ruff, and mypy `--strict`. `addquery` and `addevent` say a
  four-file domain is grown by hand or by `addcommand`.
- `repository.values(query, *fields)` (Django's `values()`): the fields
  of the aggregates a query selects, as dicts, in one statement that names
  only their columns; nothing is loaded or tracked. Fields of the
  aggregate itself, not children or encrypted ones.
- `domainkit.http.compression.GZipMiddleware` (Django's): compresses
  responses of `GZIP_MINIMUM_SIZE` bytes or more (500) at `GZIP_LEVEL` (6)
  for clients that accept gzip. Not listed by default; see BREACH in its
  docs.
- `ResourceRouter(..., last_modified="updated_at")`: reading one aggregate
  sends `Last-Modified`, and `If-Modified-Since` answers `304` while it is
  current; `If-None-Match` decides when both are sent. Routes without it
  read no more headers than before.
- `Meta.ordering` on an aggregate (Django's): `filter`, `first`,
  `paginate`, `stream`, and resource lists that name no ordering follow
  it, then the id. It is checked once per class.
- `Email`, `URL`, `Slug`, and `IPAddress` field types (`domainkit.ddd`),
  Django's `EmailField`, `URLField`, `SlugField`, and
  `GenericIPAddressField`: `Annotated[str, ...]` of the markers, so the
  object, the request, OpenAPI, and the column all hold them. The new
  `IPAddressFormat(version=...)` marker checks an address with Python's
  `ipaddress`.
- `inspectdb`: prints aggregates for an existing database's tables, to
  start from: a field per column with its hint (`MaxLength` for sized
  text, `Digits` for decimals, `| None` when nullable), required fields
  first, and the `table_for` call; a table without a single `id` key says
  what it needs. Nothing is written to the database.
- `update_rows` computes a value from each row's own (Django's `F()` in
  an update): `stock=F("stock") - 1` subtracts in the database, in one
  statement. `+`, `-`, and `*` take an `int` or a `Decimal`, on number
  fields; text, flags, money, and encrypted fields are refused.
- `F(...).year(2026)`, `.month(2026, 3)`, and `.on(day)` (Django's
  `__year`, `__month`, and `__date`): a period on a date or datetime
  field, compiled to a range an index answers, in UTC.
- `F(...).regex(pattern)` and `.iregex(pattern)` (Django's `regex` and
  `iregex`): `~` and `~*` on PostgreSQL, Python's `re` on SQLite and in
  memory. A pattern that does not compile is an `InvalidQuery`, and a
  `FilterSet` refuses to offer them: a caller's pattern can take
  exponential time.
- `makemessages`: finds the messages each domain's code marks for
  translation (`gettext`, `_`, `ngettext`, `pgettext`, `npgettext`, and
  their `_lazy` forms, read with `ast`, nothing imported) and updates
  `<domain>/locale/<locale>/LC_MESSAGES/messages.po`: new messages
  untranslated, translations and fuzzy flags kept, unused ones kept as
  obsolete entries. `--all` updates every locale a domain has; `--check`
  fails in CI when a catalog is behind its code.
- `Unique()` and `Indexed()` field markers, and `Meta.unique` and
  `Meta.indexes` on an aggregate (`domainkit.ddd`): `table_for` makes each
  a constraint or an index named after its table and fields, cut to 63
  characters with a digest (Django's `unique=True`, `db_index=True`, and
  `Meta`). A duplicate is the usual 409 `duplicate_value`, naming the
  fields.
- `TextChoices` and `IntegerChoices` (`domainkit.ddd`): enums whose
  members carry a label, given (`PAID = "paid", gettext_lazy("Paid")`) or
  made from the name; `Status.PAID.label`, `Status.choices()`, and
  `Status.labels()` (Django's choices and `get_FOO_display()`).
- `repository.aggregate(criteria, **measures)` with `Count`, `Sum`, `Avg`,
  `Min`, and `Max` (`domainkit.ddd`): measures over the aggregates
  selected, in one statement, nothing loaded (Django's `aggregate()`).
  Exact on SQLite: a mean is a total over a count, and a `Decimal` field's
  stays a `Decimal`.
- `repository.get_or_create(criteria, create)` and
  `update_or_create(criteria, update, create)`: the one aggregate the
  criteria select, or a new one stored at once in a savepoint; when
  another transaction stored a matching one first, the unique constraint
  refuses this one and the stored one is answered. More than one match is
  `MultipleFound`, a 409 `multiple_found`.
- `repository.get_many(ids)`: the aggregates that exist, in one statement
  (Django's `in_bulk`).
- `repository.stream(query, batch=500)`: everything a query selects, read
  a batch at a time by keyset, each batch one statement (Django's
  `iterator()`).
- `repository.explain(query, analyze=False)` on SQL repositories: the
  database's plan for what `filter` would run, values still bound
  (Django's `explain()`).
- `docs/request-flow.md`: the path a command takes, from the middleware to
  the answer and the worker after it, what can refuse it at each stage,
  and what each stage costs on the benchmark ladder.
- `ActionCommand`, `@action`, and `option` (`domainkit.management`): one
  shape for every command of several actions, `manage.py <command>
  <action> [options]`, each action a method with its own options and
  help; `@action(operator=True)` marks one that changes data, which takes
  `--operator` and runs as that operator, and `common_options` are taken
  by every action. An operator's run is recorded
  with its action (`audit forget`), not only its command (DSGN-30).

### Changed

- A repository's `filter` keeps one statement per shape of query and binds
  its values as parameters: a resource read costs 2,088 calls
  instead of 2,359, a command 2,829 instead of 3,083, and a page 2,865
  instead of 3,025. Exact, `in`, and comparison lookups on a table's own
  columns take part; money, encrypted, related, and text lookups compile
  as before.
- A ledger posting under limits costs 8,148 calls instead of 11,973:
  it books the entry it checked, and the statements limits and the ledger
  run on every posting are made once, so SQLAlchemy neither builds them
  nor walks them for a cache key per request.
- A resource route reads `If-Match` and `If-None-Match` from the request
  rather than as FastAPI parameters: 255 fewer calls a command and 235 a
  read, on the benchmark ladder, whose budgets now hold it. The headers
  keep their 4,096-character bound (422) and their OpenAPI entries; the
  422s they can answer are documented with domainkit's error schema.
- The benchmark ladder has a `resource-list` rung, a `ResourceRouter` page
  of 20 items, budgeted at 3,025 calls in one statement: a list page now
  has a budget, as a read and a write have.
- `settings` keeps a value once read, so later reads are an attribute
  lookup, not a call; replacing the settings (`override_settings`, a
  reload) drops what was kept, under a lock, and a value read while they
  change is never kept: 13 to 17 fewer calls a request.
- A unit of work finds the domain that owns it, and so its database, once
  per module while the installed domains stay the same, not by walking
  every installed domain on each request; `DATABASE_ROUTING` is still read
  each time. `clock.now()` and `clock.monotonic()` take one lookup when no
  clock is frozen: about 17 fewer calls a request. The ladder's budgets
  hold the new counts (a command 3,083 calls, a read 2,359, a list page
  3,025).
- **Breaking:** with signup on and a user model whose `REQUIRED_FIELDS`
  name more than the username and the email, `POST /signup` requires them
  under `fields` (422 `invalid_user_field` without them); it used to leave
  them at their defaults ([upgrading](docs/upgrading.md)).
- **Breaking:** the five audit commands are one, `audit`: `auditlog` is
  `audit log` (and, with `--target` or `--aggregate`, `audit history`),
  `auditseal` is `audit seal`, `auditverify` is `audit verify` (and, with
  `--check-export`, `audit check-export FILE`), `auditprune` is
  `audit prune`, and `auditforget` is `audit forget`. Only `prune` and
  `forget` take `--operator`.
- **Breaking:** `messages` takes an action: `messages status` (the counts
  and lag `messages` printed), `messages list pending|held|locked|dead`,
  `messages retry ID|all`, `messages cancel ID`, and `messages release`,
  each with `--database` after it. Only `retry`, `cancel`, and `release`
  take `--operator`.
- **Breaking:** `evidence --subject S` is `evidence list S`, and
  `evidence --verify KEY` is `evidence verify KEY`. `webhooks`' actions
  take only their own options, and only `replay` takes `--operator`.
- **Breaking:** every command of several actions (`keys`, `flags`,
  `limits`, `privacy`, `approvals`, `accounting`, `cache`, `broker`, and
  those above) is an `ActionCommand`: `--operator` comes after the action
  (`privacy purge --operator alice`), and only the actions that change data
  take it; their listings and checks (`flags list`, `accounting verify`,
  `approvals list`) no longer do.
- The refusals of a deployment by `contrib.mail`, `contrib.notifications`,
  and `contrib.evidence` carry check ids, as the core's do: `deploy.E004`
  (a development mail backend), `deploy.E005` and `deploy.E006` (a
  development SMS or push backend), and `security.E019` (no evidence
  subject key), each with its hint (DSGN-32).

### Removed

- **Breaking:** the names 1.0 renamed and deprecated, so each name has one
  home (DSGN-29): `domainkit.apps.hooks.on_check` (`on_ready`),
  `DomainConfig.RETENTION` (`retention`), `MESSAGING.SHUTDOWN_TIMEOUT`
  (`DRAIN_TIMEOUT`), `domainkit.contrib.messaging.dbclock`
  (`domainkit.db.dbclock`), the model names of `contrib.contenttypes`
  (`domainkit.db.models`'), `contrib.webhooks.WebhookSettings`
  (`WebhooksSettings`), and `Credentials.session` (`login`).

### Fixed

- The cache-store and broker recipes close their SQLite file under the
  lock their calls hold: a call still running on its thread when the store
  or the broker closed could crash the process.
- Generated code says "an account", "An order", never "a account"; and a
  command's new event joins the other events in a four-file `domain.py`,
  above the aggregate's heading, not under it.
- A reconciliation cancelled while its matching rule fails no longer has
  that failure reported as unhandled on Python 3.14.6, which logs an
  exception of a shielded task once its waiter was cancelled: the run
  waits for the rule's thread with `asyncio.wait`.

## [1.5.0] - 2026-11-02

Making domainkit simpler to learn and to start with, from building a first
application on 1.0 ([docs/roadmap.md](docs/roadmap.md) has the plan this
release starts).

### Added

- `startdomain` writes a domain in four files by default, one per layer:
  `domain.py` (the aggregate, its rules, errors, events, and ports),
  `controllers.py` (commands and use cases), `models.py` (the table, the
  repository, and the unit of work), and `routes.py` (the HTTP API), with
  tests of the use cases and the API. `check` holds each file to its layer
  as it holds packages (`domainkit.architecture.LAYER_MODULES`), and other
  domains use one only through its `controllers.py`. A domain without
  `apps.py` has its `models.py` imported and its `start_mappers()` called
  by the default `DomainConfig`.
- `startdomain <name> --user` writes the project's own user model
  (`models.py`: a `User` subclassing `AbstractUser`, and its table),
  installs the domain, and names both in `AUTH`.
- `@use_case` (`domainkit.ddd`): a use case is one async function,
  `async def restock(uow, product_id: UUID, quantity: Annotated[int,
  Range(min=1)]) -> Product`. Its `Command` is made from the parameters
  after the unit of work (`restock.command`, with their limits); calling it
  (`await restock(uow, product_id=..., quantity=...)`) opens the unit of
  work, runs the function, and commits, or rolls back if it raises; and
  `restock.run(command, uow)` is the `service(command, uow)` that routes,
  tasks, and tests call. `ResourceRouter.use_case(restock, path=...)`
  declares its route: the body is made from the parameters the path and
  `provide` do not give, the route is named after the function, and one
  declared `-> None` answers `204`. The four-file domain's
  `controllers.py` is written with it.
- Storage is declared: a unit of work's repository annotations
  (`products: ProductRepository`, or `Repository[Product, ProductId]`) are
  enough. `SqlAlchemyUnitOfWork.create_repositories` makes a SQL repository
  for each by default, and `in_memory(CatalogUnitOfWork)`
  (`domainkit.ddd`) is the unit of work tests use, without a fake class.
  `UnitOfWork.committed` counts commits. The four-file domain's
  `models.py` is its table, a one-line unit of work, and `start_mappers`.
- One validation path: entities and aggregates check their fields'
  markers (`MaxLength`, `MinLength`, `Pattern`, `Range`) whenever one is
  set; value objects, commands, and events when they are made. A refusal
  is `InvalidField` (`domainkit.ddd`), 422 `invalid_field` with the field
  named. `Entity.clean()` checks rules across fields when the entity is
  made and on every aggregate a unit of work saw before it commits.
  Loading from the database checks nothing ([docs/validation.md](docs/validation.md)).
- Field markers beside `MaxLength`: `MinLength(n)`, `Pattern(regex)`, and
  `Range(min=..., max=...)` (`domainkit.ddd`). Request schemas check them
  before a use case runs, and OpenAPI shows them; a single-field value
  object's markers are its field's.
- `domainkit.contrib.auth.tables.abstract_user_columns` and
  `abstract_base_user_columns` are public: the columns a custom user table
  starts with.

### Changed

- **Breaking:** `startdomain` without flags writes the four-file layout.
  `startdomain --layered` writes the package per layer of 1.0 (the
  tutorial's), which `addcommand`, `addquery`, and `addevent` grow;
  `--minimal` implies `--layered`.
- Projects made by `init` start with `AUTH = {}` in the base settings, and
  their test settings extend it (`AUTH = {**AUTH, ...}`) instead of
  replacing it, so a custom user model holds in the tests too.
- The docs place a custom user model in `models.py` (or `infrastructure/`):
  in `domain/`, as 1.0's docs showed, `check` refused it.

## [1.0.0] - 2026-11-01

The first release since 0.12.1, and the first with a stable public API:
from 1.0, a name, setting, command, route, or format that
[docs/versioning.md](docs/versioning.md) calls public is removed or
changed only in 2.0. 0.13, 0.14 and 0.15 were milestones of `main` that
were never published, so this release gathers them: 0.13's removals of
what 0.12 deprecated, 0.14's money, 0.15's fintech controls, the fixes of
the 0.15 audit, and the freeze of the API.

- **Money** (`domainkit.money`): exact amounts in their currency, in
  tables, queries, schemas and the generators; a double-entry ledger with
  holds, periods, reports and reconciliation (`domainkit.contrib.accounting`).
- **A bank's controls**: encrypted fields under AWS KMS or Vault, with
  crypto-shredding (`domainkit.contrib.keys`, the `keys` extra);
  maker-checker (`domainkit.contrib.approvals`); limits per transaction and
  per window (`domainkit.contrib.limits`); step-up and transactions
  authorized for one amount and payee; a PCI DSS preset; and
  `domainkit init --profile fintech`, a project with them all on
  ([docs/fintech.md](docs/fintech.md)).
- **Messaging**: ordering keys, which run one key's messages one at a
  time in commit order; unknown tasks wait for the deploy that brings
  them.
- **The freeze** ([ADR 0125](docs/adr/0125-freeze-the-public-api-for-1-0-renaming-what-was-never-published.md)):
  names that 0.13 to 0.15 added were renamed freely; names of 0.12 that
  changed keep a deprecated alias until 2.0; about 45 internals left the
  public API; errors are RFC 9457 problem details by default, with every
  code listed ([docs/reference/problems.md](docs/reference/problems.md)).
- **Support**: Python 3.13 to 3.15, PostgreSQL 16 to 18, and a support
  statement for 1.x ([docs/versioning.md](docs/versioning.md#security-fixes-and-support)).

Upgrade from 0.12.1, the last published release, with
[docs/upgrading.md](docs/upgrading.md#012-to-10): it lists every
**Breaking:** entry below in the order to apply them. Breaking entries
about a feature this release adds (the ledger, approvals, limits, keys,
step-up) matter only to projects that ran 0.13 to 0.15 from source.

### Added

- `accounting verify` compares each entry with the `EntryPosted` the audit
  trail recorded for it, when audit is installed: its digest, of the
  stored date, description, and postings, and its source and reference
  (`entry_differs`, naming the account whose amounts differ, or an entry
  the trail has and the books lack). A rewrite of both postings and both
  balances, which still balances, is found (SEC-16b-6).
- `MovementOutOfRange` (`domainkit.contrib.limits`, 422
  `amount_out_of_range`): a movement, the sum of an entry's postings for
  one subject, larger than usage keeps (SEC-16b-5).
- The limits table `domainkit_limits_kept` marks reversals counted as
  movements (booked under an approved request), purged with the usage
  (SEC-16b-9).
- `live_server` in the pytest plugin: the project's application served by
  uvicorn on a port of the test process, for browsers and other
  processes, on the `db` databases, with `127.0.0.1` in `ALLOWED_HOSTS`.
  It starts for the test and stops after it (about 2 ms and 0.14 s), so
  each test's application has its own settings and nothing it served
  reaches the next; its thread carries the test's context, a frozen clock
  too. `LiveServer(app)` serves any ASGI application in a `with` block
  (`docs/testing.md`) (TEST-08).
- factory_boy's `Trait`, `post_generation`, `RelatedFactory`,
  `SelfAttribute`, `Maybe`, and `stub()` / `stub_batch()` for
  `domainkit.testing.Factory`. Parameters and traits go in `class Params`
  and never reach the model; `post_generation` methods and related
  factories run after `create` adds the object and before the unit of
  work commits, so what they change, the events they record, and the
  objects they add are committed with it. A declaration given as an
  argument is computed (`currency=SelfAttribute("..currency")`). No
  `Faker`: it would be a new dependency (TEST-08).
- `client.browser_session_as(user)`, `await
  async_client.browser_session_as(user)`, and `await
  browser_session_for(user)`: a test client signed in with a browser
  session, its cookies and CSRF token, without posting to
  `/auth/session`, as Litestar's `set_session_data`. Auth starts it
  (`AuthConfig.issue_test_session`, through the new `BrowserSessionIssuer`
  protocol) as the route does, and refuses unless `ENVIRONMENT = "test"`,
  as the test tokens do (TEST-08, SEC-12a-2).
- `database_blocker` and `DatabaseBlocker`: `with
  database_blocker.unblock():` lets a fixture wider than one test reach
  the test databases, as pytest-django's `django_db_blocker`;
  `ConnectionHandler.refuse(reason)` and `allow()` underneath, which raise
  `domainkit.db.DatabaseAccessRefused` (ADR 0112) (TEST-08).
- Public resets for what a test can leave behind:
  `domainkit.log.reset_throttled()` and `ThrottledLog.reset()`,
  `EventBus.subscriptions_kept()`, `domainkit.contrib.messaging.tasks_kept()`,
  and `domainkit.http.metrics.refreshers_kept()`. The plugin calls them:
  before each test the throttled logs and the principal cache forget what
  they hold, and once the domains are loaded the subscriptions, tasks, and
  metric refreshers a test adds are dropped after it, where 0.12 left them
  for every later test. `docs/testing.md` lists what each test starts
  from, and the reset behind each line (ADR 0113) (TEST-05).
- `domainkit.apps.hooks.on_retain_subject`: a domain says why a person's
  data must be kept for now (`async def check(subject, reason) -> str |
  None`). `privacy erase` asks every check before any hook erases: one
  reason holds the whole erasure, nothing is erased, `privacy.erase` is
  recorded as denied with the reasons, and `ErasureHeld`
  (`erasure_held`, in `domainkit.contrib.privacy`) is raised. The
  contract of `on_erase_subject` says so: a domain refuses there, never
  part-way (FIN-94).
- The ledger records statement imports and reconciliations as events,
  `StatementImported` (its digest, the lines imported and skipped) and
  `AccountReconciled` (the run, the matches by rule, the breaks left), so
  the audit trail names who imported and reconciled, over HTTP as from
  `manage.py accounting` (FIN-90, FIN-100).
- `EntryAmount`, and `EntryPosted.amounts` and `digest`: what an entry
  moved on each account, per currency, and the SHA-256 of its lines (its
  `fingerprint`), so the sealed and anchored trail vouches for every
  posting (FIN-96).
- `contrib.approvals.REVERSE_ENTRY` (`accounting.reverse_entry`, policy
  `accounting.large_reversal`): a reversal over `ENTRY_THRESHOLDS` waits
  for `ENTRY_APPROVALS` approvals, as the entry it undoes did; its makers
  need `accounting.reverse_entry`. `current_run` is public: the approved
  command being run here, if any (FIN-88).
- `"*"` in `APPROVALS.ENTRY_THRESHOLDS`, `Threshold`, and a default of
  `LIMITS.DEFAULTS` (`"currency": "*"`): an amount for every currency the
  others do not name, read in each one's own units (FIN-89).
- `EarlierPeriodOpen` (`earlier_period_open`), `CurrencyNotLimited`
  (`currency_not_limited`, a `LimitExceeded`), and
  `contrib.audit.settings.min_retention` (FIN-87, FIN-89, FIN-95).
- Testing money-moving flows (`domainkit.testing`): `totp_code(secret,
  at=None)` (RFC 6238 as auth checks it), `enrol_totp(client, password)`
  returning an `Authenticator` whose `code()` never gives a step twice (it
  moves a frozen clock to the next step), `step_up(client, app)`,
  `confirm_sca(client, challenge, app)`, `approve_request(client, url)`,
  each through the application's own routes, raising
  `UnexpectedResponse` when a step is refused;
  `domainkit.contrib.audit.testing.audit_entries()` reads the trail as
  `RecordedEntry` records; `domainkit.testing.kms` gives `FakeKms` and
  `FakeVault` for `KEYS` providers without the service. The fintech
  profile's tests use them instead of a hand-written TOTP (TEST-21).
- `domainkit.apps.hooks.hooks_kept()`: every hook point's registrations
  put back when the block ends; the test plugin keeps each test in it, so
  a hook a test registers (`on_guard(check, domain="payments")`) no
  longer stays for every later test (TEST-14).
- PostgreSQL 16 to 18 are supported (`docs/databases.md`,
  `docs/versioning.md`); a required `postgresql (16)` check runs the
  PostgreSQL tests on the oldest, beside `integration` on 18. The fintech
  profile's test settings read `<PREFIX>TEST_DATABASE_URL` and
  `<PREFIX>TEST_DATABASE_OWNER_URL`, and CI runs that project's tests on
  PostgreSQL as a row-level role (TEST-18).
- `domainkit.money`: `Money`, an amount with exactly its currency's
  places and the currency, immutable and exact: `Money.of("10.5", "USD")`
  is 10.50, more places are refused (`InexactAmount`) and never rounded,
  and floats are refused everywhere. `+`, `-`, comparisons, and
  `Money.sum` take one currency and raise `CurrencyMismatch` for two;
  `from_minor` and `minor` count in minor units. `Currency` and
  `currency("KWD")` know the 165 active ISO 4217 currencies with minor
  units (SIX's list of 2026-09-17, kept as data in the package; JPY 0, KWD
  and BHD 3, CLF and UYW 4); `register_currency` adds a project's own,
  such as a token, and the test plugin drops each test's
  (`currencies_kept()`). A domain layer may import it. Conversion between
  currencies is left to the project, with a rate source it trusts
  (`docs/money.md`) (FIN-01).
- Money in tables, queries, and HTTP: a field hinted `Money` is two
  columns, `<name>` (`ExactDecimal`, 18 digits and 4 places unless
  `Digits` says) and `<name>_currency` (`CurrencyCode`), with a check that
  a missing amount has no currency; `MoneyColumns` makes them for a
  hand-written table, `map_imperatively` maps them to the one attribute,
  and `makemigrations` writes them. Queries compare money within its
  currency (`F("total") >= Money.of("10", "USD")`) and name its parts
  (`F("total.currency")`, `F("total.amount")`); it orders by currency,
  then amount, with keyset pages and `update_rows` too. JSON is
  `{"amount": "10.50", "currency": "USD"}`, one `Money` schema in OpenAPI;
  a write schema refuses an amount its columns cannot hold
  (`money_digits`); a `FilterSet` filter of a money field takes its
  amount with a `<name>_currency` parameter
  (`?total__gte=10.00&total_currency=USD`); a `MoneyError` is a 422 with
  its code. `MoneyFactory` in `domainkit.testing`; `dumpdata` and
  `loaddata` write and check both columns; audit details, task arguments,
  and exports write money as its JSON. The storage was chosen by
  measurement over minor units in an integer
  ([ADR 0115](docs/adr/0115-store-money-as-an-exact-amount-and-a-currency-code.md))
  (FIN-01).
- Named rounding: `Rounding.HALF_EVEN`, `HALF_UP`, `DOWN`, `UP`,
  `CEILING`, `FLOOR` (the `decimal` constants). `amount.multiply(factor,
  rounding=...)` is exact, and refuses a product that needs rounding
  unless one is named; `Money.of(..., rounding=...)` rounds a computed
  amount as named (FIN-02).
- `amount.allocate(ratios)` splits an amount in proportion by largest
  remainder: the parts always sum to it, none loses or gains more than one
  minor unit of its share, and a ratio of 0 gets nothing; property tests
  check it for every currency (FIN-03).
- `startaggregate --field balance:money` (and `addcommand --field
  amount:money`): a money field, and for one that may not be None a
  transfer between two aggregates as `docs/databases.md` writes one:
  `transfer_balance` and `receive_balance`, which refuse an overdraft and
  another currency, `TransferWalletBalance`, whose use case locks both
  rows by ascending id and runs again on a lost race (`uow.run(...,
  retry=Retry(...))`), `POST /wallets/{wallet_id}/transfer-balance`, and
  their tests. The payment recipe holds its amounts in `Money` (FIN-01).
- `domainkit.contrib.accounting`: double-entry books. A chart of accounts
  (a code, a type and its normal balance, one currency, open or closed, a
  holder), journal entries whose postings must balance per currency, and
  balances moved in the posting's own transaction. A posting locks its
  accounts by ascending id inside the unit of work and runs again when it
  loses a race (`ACCOUNTING.MAX_ATTEMPTS`), so 50 transfers at once
  between overlapping pairs of accounts neither deadlock nor lose an
  update; locked in the order of their lines, 33 to 41 of the 50
  deadlocked. An entry is posted once per `source` and `reference`, so a
  retried request books once, and entries posted from messages
  (`defer_entry`) run under the inbox, so a message delivered twice books
  once. Entries never change: corrections are reversals
  (`reverse_entry`), and on PostgreSQL triggers that `migrate` makes
  refuse updates, deletes, and truncation of entries and postings, checked
  at startup in staging and production (`accounting.E001`,
  `accounting.E002`, `ACCOUNTING.REQUIRE_PROTECTION`). Holds reserve an
  amount (available = balance − holds) until captured into an entry,
  released, or expired; accounting periods close, and an entry dated in a
  closed one is refused; a period's trial balance and general ledger come
  as CSV or stable JSON, and each nets to zero per currency.
  `verify_ledger` checks the books. Reconciliation imports statement
  lines through a port (`StatementSource`, with `CsvStatement`; amounts
  exact), matches them to postings by reference, amount, currency, and a
  date window, by rules a project extends (`ACCOUNTING.MATCHING_RULES`),
  and records matches and breaks. `domainkit.contrib.accounting.api`
  serves all of it as `ResourceRouter`s, each route guarded by a model
  permission; `manage.py accounting` writes the reports, checks the books,
  expires holds, and reconciles. See
  [docs/contrib/accounting.md](docs/contrib/accounting.md), and ADRs
  [0116](docs/adr/0116-keep-double-entry-books-locked-in-id-order-and-append-only.md)
  and [0117](docs/adr/0117-reconcile-statements-through-a-port-with-rules-in-order-and-record-breaks.md).
  (FIN-07, FIN-08, FIN-10, FIN-11)
- Ordering keys for messaging: messages that share a key run one at a
  time, in the order their commits happened, across every worker and
  replica, while other keys run beside them. `uow.defer(...,
  ordering_key=...)` and `enqueue(..., ordering_key=...)` give one;
  `@ordered("name")` or `@ordered(function)` declares how a task or a
  durable handler derives it from its arguments or its event. A failing
  message holds its key while it is retried, as does a worker that died
  until its lease ends; a dead-lettered one lets the key go on, and
  `messages --retry` puts it back in its place. The outbox holds a key's
  later messages back (`held`), so the claim and its index are unchanged
  (0.12 ms where a check in the claim took 515 ms behind 50,000 waiting
  messages of one key), and through RabbitMQ only each key's first is
  published, the next by the consumer that finished it. Writers of a key
  take turns on its row in `domainkit_ordering_keys`; under `REPEATABLE
  READ` a stale snapshot fails and `run` retries it. `messages --held`
  lists the held messages (`docs/contrib/messaging.md`, ADR 0118) (FIN-19).
- `check` warns (`blocking.W002`) about event handlers and messaging tasks
  written as `def`: awaited on the event loop, they hold every request and
  message of the process while they work, then fail. `EventBus.subscriptions()`
  lists every subscription (FIN-19).
- `domainkit.keys`: envelope encryption. A `KeyProvider` makes data keys
  and wraps them under a key-encryption key it never hands out:
  `LocalKeyProvider` (derived from `SECRET_KEY`, for development and
  tests), `domainkit.keys.aws.AwsKmsKeyProvider` (AWS KMS, signed with
  SigV4 here, with credentials from the `AWS_*` variables, a web identity,
  or the container's endpoint: no AWS SDK) and
  `domainkit.keys.vault.VaultTransitKeyProvider` (Vault's transit engine),
  both through `domainkit.http.client`, logging no key. A `Keyring` holds
  the data keys by id, unwrapped once at startup, and seals values as
  `dk1:k.<key id>:...`, naming the key (ADR 0119) (FIN-23, FIN-38).
- Encrypted fields: `Annotated[str | None, Encrypted()]` (`domainkit.ddd`)
  is stored sealed (AES-256-GCM) in an `EncryptedType` column, bound to its
  table, column, and primary key, so a value copied to another row or
  column does not open; `map_imperatively` seals as rows are written and
  opens as they load, so a database read, a replica, a backup, or a dump
  shows no card number. `Encrypted(blind_index=True)` adds a
  `<name>_index` column of HMACs, so `F("number") == value` and `in_` find
  rows; other lookups and ordering are refused (`InvalidQuery`). Its
  leakage is documented (`docs/contrib/keys.md`, ADR 0120) (FIN-23).
- `domainkit.contrib.keys`: `KEYS` (`PROVIDER`, `AWS_KMS`, `VAULT`,
  `DATA_KEYS`, `CURRENT_KEY`), `manage.py keys generate`, `rewrap`,
  `status [--check]`, and `reencrypt [--batch-size]`, which moves values,
  blind indexes, and subjects' keys from retired data keys to the current
  one in batches, audited. `check` refuses the local KEK in staging and
  production unless `KEYS.ALLOW_LOCAL_KEK` (`keys.E001`), and warns while
  `DATA_KEYS` keeps retired keys (`keys.W001`) (FIN-23, FIN-38).
- Crypto-shredding: a field marked `Encrypted(subject="customer_id")`, or
  also `Personal`, is sealed under that person's own random key
  (`domainkit_keys_subject_keys`); `erase_subject` destroys it in every
  hosting database, with the blind indexes of their values, and their
  values read as None from then on, in every copy. What remains is listed
  in `docs/contrib/keys.md` (ADR 0120) (FIN-24).
- `dumpdata --decrypt` writes encrypted columns' values
  (`{"plaintext": ...}`), audited, with a named operator where deployed;
  without it a dump holds them sealed. `loaddata` seals plaintext values
  for the rows it writes (FIN-23).
- Evidence's subject keys are a ring: `EVIDENCE.SUBJECT_KEYS` by id and
  `SUBJECT_KEY_ID`; new records' keys use the current one, `for_subject`
  finds records under every key, and receipts keep verifying across a
  rotation (`SUBJECT_KEY` alone works as before) (FIN-38).
- `StepUp(max_age=...)`, an access rule of `domainkit.contrib.auth`: it
  allows credentials that authenticated again, with a code of the user's
  authenticator (and the password, with `AUTH.STEP_UP.METHODS = ["pwd",
  "otp"]`), within `max_age` (a day at most), on routes, `ResourceRouter`
  actions, WebSockets, and wherever another app takes a rule. Refused, it
  answers `401 step_up_required` with RFC 9470's `WWW-Authenticate`
  (`error="insufficient_user_authentication"`, `max_age`). `POST
  /step-up` (`auth.stepup.router`) steps up: a login token or a browser
  session keeps its last step-up in `domainkit_step_ups`, read only on
  the routes that ask; a JSON Web Token login gets a new access token
  with the `auth_time` and `amr` claims. A login is not a step-up, nor is
  a recovery code; wrong codes and passwords count against `MFA.RATE` and
  `LOGIN_RATE` with the user's other checks, and step-ups and refusals
  go to the audit trail. The core's `BasePermission` gains `refusal()`,
  so a rule may answer with an error a client can act on in place of the
  `403` ([ADR 0122](docs/adr/0122-step-up-in-a-rule-and-bind-authorizations-with-a-stored-row-and-a-code.md))
  (FIN-30).
- Transactions authorized for one amount and one payee, as PSD2's
  dynamic linking asks (`domainkit.contrib.auth.sca`):
  `request_authorization(user_id, amount, payee, purpose=...)` stores the
  transaction, `GET /sca/{id}` shows it, `POST /sca/{id}/confirm` takes a
  code and returns the authorization, and `consume_authorization(...)`
  spends it on the transaction its use case is about to make. It holds
  for that user, the exact amount and currency (`Money`), payee, and
  purpose, once, within `AUTH.SCA.TTL` (5 minutes); anything else is
  `403 transaction_not_authorized`, and a substituted amount or payee
  voids it. The binding is a stored row and an HMAC over a canonical
  encoding of its values, chosen by a proof of concept where a signed
  token alone was replayed and a row alone was spent on an edited amount
  (ADR 0122) (FIN-29).
- `AUTH.PRESET = "pci-dss-4"`: PCI DSS v4.0's passwords, opt-in.
  It sets the validators (12 characters, and the new
  `LettersAndDigitsValidator`), `PASSWORD_HISTORY` (new: the user's last
  passwords a new one may not repeat; 4), `PASSWORD_CHANGE_ON_FIRST_USE`
  (new: a password staff set logs in only with `new_password`, which
  replaces it; `403 password_change_required` otherwise), `LOGIN_RATE`
  `"10/hour"`, and `IDLE_TIMEOUT` 13 minutes, where `AUTH` leaves them
  unset, and refuses to start where a setting contradicts it
  (`auth.E010`). `docs/auth/pci-dss.md` maps each requirement to its
  setting, 8.3.4's lockout to device proofs (ADR 0087) (FIN-42).
- `domainkit.contrib.approvals`: maker-checker. A use case decorated
  `@requires_approval(action)` and registered with `guard(...)` in
  `ready()` refuses a direct call whose command a `Policy` applies to
  (`approval_required`), or submits it (`submit=True`). A maker submits it
  as a request holding the command read back as JSON, its fingerprint,
  and seals (HMACs under `SECRET_KEY`); approvers named by a permission or
  a group, never the maker and each person once (unique in the database,
  across sessions and tokens), approve that fingerprint, within
  `APPROVALS.EXPIRES_AFTER`, or reject it with a reason, or the maker
  cancels it. The approval that completes it queues the command through
  the outbox, and the worker runs it once, under the inbox, after checking
  the seals, the fingerprint, and that the arguments still make the
  command; on the requests' database the request is marked executed in
  the use case's own commit. Each change takes the request's lock: twenty
  approvals at once count exactly, and run the command once (ADR 0121).
  Postings over `ENTRY_THRESHOLDS` (per currency, through the ledger's new
  `accounting.hooks.on_post_entry`) and making superusers in the auth admin
  API (`SUPERUSER_APPROVALS`) are guarded on request. The approve route
  takes any access rule (`APPROVE_RULE`, or a policy's `approve_rule`),
  such as `StepUp(max_age=...)`, whose refusal it answers with (`401
  step_up_required`) rather than its own 403. `api.router` (submit, list, approve, reject,
  cancel), `manage.py approvals`, audit events for every change, privacy
  export and erasure, and Arabic messages (`docs/contrib/approvals.md`)
  (FIN-36).
- `domainkit.contrib.limits`: limits on money movements. A limit bounds
  one kind of subject (`account`, `holder`, `actor`, or a kind of the
  project's) in one currency and direction: the most one movement may be
  (`per_transaction`), and the sum and number of movements in a calendar
  day or month, in its time zone, or the last 24 hours or 30 days, by the
  database's clock. A limit for one subject replaces the one for every
  subject; `LIMITS.DEFAULTS` gives limits in the settings, which stored
  ones replace. A use case counts what it moves in its own unit of work
  (`consume(uow, Movement(amount, {"holder": ...}), key=...)`), under a
  lock of the subject's row: of fifty payments at once against a limit
  that forty fit, exactly forty pass on PostgreSQL, where summing the
  postings under the ledger's account locks let up to 14% more through
  ([ADR 0123](docs/adr/0123-count-movements-against-limits-under-the-subjects-row-in-the-movements-transaction.md)).
  A breach is 422 `limit_exceeded` or `transaction_limit_exceeded`;
  `check_movements` counts nothing, `release(uow, key)` gives a refund's usage back.
  Limits are rows, changed through a `ResourceRouter` by model
  permission (`limits.api.router`) or `manage.py limits set`, each change
  audited; `manage.py limits list`, `usage`, and `purge`; the usage of a
  subject over HTTP (`GET /usage`); a periodic purge with messaging, and
  `limits.W001` without it; `limits.E001` and `limits.E002` in `setup()`;
  privacy export and erasure (`docs/contrib/limits.md`) (FIN-47).
- `contrib.accounting.hooks.on_stage_entry`: a hook point other apps register on in
  `ready()`, called for every entry as the ledger books it (posted,
  reversed, or captured) in its transaction, after its accounts are locked
  and their balances moved; raising refuses the entry. It is apart from
  `accounting.hooks.on_post_entry`, which checks a command before
  `post_entry` takes any lock. With `contrib.limits`
  installed, every entry is counted against the limits of its accounts,
  their holders, and the actor, and a reversal gives back what its entry
  counted (FIN-47).
- `domainkit init NAME --profile fintech`: a project with a bank's
  controls on and wired. Every control app installed and configured: auth
  with `PRESET = "pci-dss-4"`, second factors, step-up, and SCA
  routes; the audit trail, sealed by the worker and anchored on immudb
  where deployed, made append-only in PostgreSQL after each `migrate`;
  evidence; idempotency, last in the middleware, with the key required
  where money moves; messaging; keys, local in development and tests and
  `aws-kms` or `vault` in production (`keys.E001` refuses the local KEK
  there); accounting, with postings over 10,000.00 approved by two;
  approvals, with `StepUp` as the approve rule and superusers made by
  two; limits per customer; privacy. A sample `payments` domain registers
  a card after a step-up, its number encrypted with a blind index, and
  makes a transfer in `Money` that its maker confirms for its amount and
  card, that counts against the maker's limit in its own transaction, and
  that waits, over 1,000.00, for another person's approval; with its
  tests. The project passes its tests, ruff, and `mypy --strict` (its CI
  runs all three), and its production settings pass `check --deploy`
  once the secrets they list are set. `docs/fintech.md` answers a bank's
  first-review list (threat model, provenance, KMS, maker-checker with
  step-up, verifiable audit with operator identity, written idempotency
  semantics, a card-number column unreadable in a dump) and the fintech
  audit's other items, each with its page, setting or command, and the
  test that proves it; a test checks that each test it names exists. The
  threat model gains a section on moving money
  ([ADR 0124](docs/adr/0124-write-a-banks-controls-on-and-wired-as-a-profile-over-the-project-template.md))
  (FIN-74).
- `MESSAGING.UNKNOWN_TARGET_GRACE` (an hour by default): a message naming
  a task or durable handler the worker does not know waits for a worker
  that does, given back with a delay that doubles, its attempt not spent
  and its ordering key's place kept, and is dead-lettered once the grace
  has passed since a worker first found it unknown (outcome `unknown` in
  `messaging_messages_total`). The test plugin's `drain` still
  dead-letters it at once. `check` warns (`messaging.W001`, in staging
  and production) about tasks without `name=`, whose name follows their
  module's path; the messaging guide gives the deploy order
  ([ADR 0005](docs/adr/0005-transactional-outbox.md), amended) (CONC-15).
- `docs/reference/problems.md` lists every problem `code` the framework
  answers with, its status, and what answers it; `test_problem_codes`
  fails when the framework and the page differ. Every error class of
  domainkit's own sets its code, and `DomainError` refuses one of
  domainkit's that sets none, so a rename never changes a code (DSGN-20,
  WEB-25).
- `CORS_EXPOSE_HEADERS` (`ETag`, `Location`, `Retry-After`, the
  `RateLimit-*` quota, `Idempotent-Replayed`, the deprecation headers,
  `X-Request-ID`) and `CORS_MAX_AGE` (600): a script on an allowed origin
  can read what resources answer. `CORS_ALLOWED_HEADERS` adds `If-Match`,
  `If-None-Match`, and `Idempotency-Key` by default (WEB-19).
- `domainkit.exceptions.UpstreamError`: an outgoing call that failed.
  `domainkit.http.client`'s `CircuitOpen` is 503 `upstream_unavailable`
  with `Retry-After` the cooldown left, `CallTimeout` 504
  `upstream_timeout`, and `ResponseTooLarge` 502
  `upstream_response_too_large`; none is reported to `ERROR_REPORTERS`, and
  the detail names no host (WEB-23).
- `live.W002`: `check` warns where deployed about a route with an access
  rule whose `LiveLimits(reauth_interval=None)` keeps revoked logins
  connected (WEB-24).

### Changed

- The ledger's movements are counted against limits as the posting
  commits (`count_staged`, an `on_stage` hook), under a shared lock of
  each ledger kind that `count_earlier` takes alone on PostgreSQL; a
  limit set while a posting is in flight counts that posting, or is read
  by it (SEC-16b-2). One statement more a posting on PostgreSQL.
- A held erasure is checked again as the ledger erases, with the
  accounts locked, and the domains that may hold erasures erase first
  (SEC-16b-4).
- A hold's default expiry counts from the database's clock, and a given
  one is checked against it (the SEC-16b review).
- A reconciliation cancelled while its matching rule runs waits for the
  rule's thread before it lets go of the account (the SEC-16b review).
- The docs say that the ledger's and approvals' erasure is
  pseudonymisation, not anonymisation, how to settle a held erasure, and
  that a default added by a deploy starts with an empty window (the
  SEC-16b review, SEC-16b-3).
- **Breaking:** the pytest plugin refuses the test databases to a test
  that did not request `db` (or a fixture that does: `client`,
  `async_client`, `live_server`, ...), as pytest-django does: it raises
  `DatabaseAccessRefused`, naming the fixture to request. Until now such
  a test saw whatever the test before it left, and when it ran first it
  reached the databases the test settings name. **Fix:** request `db`;
  in a fixture wider than one test, use `database_blocker.unblock()`.
  **To keep the old behaviour:** mark a test or a module
  `@pytest.mark.allow_database`, or set `domainkit_allow_database = true`
  in the pytest settings. It costs a test nothing measurable (ADR 0112)
  (TEST-08).
- The reference is a page for each area, under `docs/reference/`:
  settings, databases and the other backends, HTTP, server limits,
  deployment checks, errors and responses, signing, observability, the
  test plugin, commands, and extension points; the public API is a page
  for each part of the package, under `docs/api/`. `docs/reference.md`
  and `docs/api.md` list the pages, and each section keeps its name and
  its anchor on its new page; a link into `reference.md#<section>` from
  before opens the list. The comments `init` writes, and the error
  `SECRET_KEY` unset raises, name the new pages (DOCS-05; ADR 0114).
- The weekly mutation run maps a function behind a cache to every test
  that reaches it, not only the first: the tests empty domainkit's caches
  before each test of mutmut's stats run. The longest tests that checked
  several behaviours are split into one test each, and the survivors of
  the run on 0.12.0 that pointed at missing tests are killed; the audit
  page lists, by module, what is left (TEST-06, TEST-07; ADR 0106).
- Python 3.15 is tested: `test (3.15)` runs the suite and is a required
  check, the `newest` job runs on 3.15, and the classifiers name it;
  `requires-python` already admitted it (INFRA-17).
- The support statement is final: the latest minor of the current major
  gets every fix, as patch releases; once 2.0 ships, the last 1.x minor
  gets fixes for critical and high severity vulnerabilities for 12 months;
  other minors, and every 0.x release, get nothing. The supported Python
  versions are those `requires-python` admits (`SECURITY.md`,
  `docs/versioning.md`) (INFRA-18).
- Extras (`domainkit[postgres]`, ...) and the `domainkit` command are
  public API: `docs/versioning.md` lists them, and an extra is deprecated
  before it is removed (INFRA-19).
- The workflow `domainkit init` writes audits the installed packages with
  pip-audit, after installing them, and new projects' dev group has
  `pip-audit`; the fintech profile's ignores the ecdsa advisory that does
  not apply to the `immudb` extra (INFRA-21).
- The PyPI page's links to this repository's files name the release's tag
  instead of `main`: CI's build job points the README's and the project
  URLs' links at `vX.Y.Z` before building (INFRA-22).
- **Breaking:** errors are RFC 9457 problem details by default:
  `ERROR_FORMAT` defaults to `"problem+json"`, a body that keeps
  `detail`, `code`, `request_id`, and `errors` and adds `type`, `title`,
  `status`, and `instance`, as `application/problem+json`;
  `ERROR_FORMAT = "domainkit"` keeps the old one (DSGN-26).
- **Breaking:** `OPENAPI_OPERATION_IDS` defaults to `"route_name"`, which
  every generated project set; `"fastapi"` keeps FastAPI's ids. The
  templates no longer set it (DSGN-26).
- **Breaking:** internals no page told anyone to use left the public API:
  `domainkit.http.routing` and `domainkit.contrib.webhooks.guard` have no
  `__all__`, and `BuiltJSONResponse`, `http.CURSOR_PATTERN`,
  `http.middleware.request_path`, `db.create_engine`,
  `db.mapper_registry`, `conf.describe_errors`, `conf.unwrap_settings`,
  `storage.check_name`, `storage.new_name`, `lifecycle.shutdown_timeout`,
  `debug.statement_shape`, five names of `architecture`, the
  device-proof helpers of `contrib.auth.devices`, five of
  `contrib.audit.checkpoints`, three of `keys.ring`, and five of
  `keys.aws` left their `__all__`. They import unchanged until 2.0
  (DSGN-22).
- **Breaking:** `Worker`'s mechanics are private: `claim`, `relay`,
  `relay_ids`, `take_over`, `process`, `schedule_periodic`, and
  `relay_promoted` start with `_` (DSGN-22).
- **Breaking:** `Credentials` takes `login=` for a JWT login's family,
  where it took `session=` (DSGN-28).
- Names 0.13 to 0.15 added were renamed before any release had them
  (DSGN-23, DSGN-28): the ledger's hook points are
  `accounting.hooks.on_post_entry` and `on_stage_entry`, both in
  `accounting.hooks` only (were `on_posting` and `on_booking`), and
  erasure's refusal phase is `apps.hooks.on_retain_subject` (was
  `on_erase_check`); accounting's sources are `CAPTURE_SOURCE` and
  `REVERSAL_SOURCE`, and approvals' actions `POST_ENTRY`, `CAPTURE_HOLD`,
  `REVERSE_ENTRY`, and `GRANT_SUPERUSER`, so the two `CAPTURES` no
  longer mean two things; `AccountNotOpen`, `PeriodNotOpen`,
  `EntryNotReversible` (`entry_not_reversible`), and `PolicyRemoved`
  (`policy_removed`); `limits.check_movements`;
  `ACCOUNTING.MAX_ATTEMPTS`; and `AUTH.PRESET`. Hook points are named
  `accounting.post_entry`, `accounting.stage_entry`, `approvals.guard`,
  `ready`, and `retain_subject` in errors. `approvals.on_guard` is no
  longer public: `guard()` registers.
- The public API is frozen for 1.0
  ([ADR 0125](docs/adr/0125-freeze-the-public-api-for-1-0-renaming-what-was-never-published.md)):
  settings stay flat (DSGN-08 closed); the module singletons stay, with
  no application container in 1.x (DSGN-07 closed); `apps.E002` refuses
  a removed hook method until 2.0. `domainkit.http.health.router`, which
  every generated project mounts, is public, and the templates import
  only public names, which `test_api` now checks (DSGN-16);
  `conf.HttpClientConfig`, `DebugToolbarConfig`, and
  `ArchitectureConfig` are public (DSGN-24); `conf.UNSET` and
  `ddd.UNSET` are one object (DSGN-29); `deprecation.renamed` answers
  for a renamed name as `moved` does for a moved one.
- A `keys` extra installs what encrypted fields and their key services
  need (`cryptography`, and `httpx2` with `httpcore2`); the fintech
  profile depends on it, and the keys app's messages name it (INFRA-19,
  DSGN-31).
- **Breaking:** an account may not go negative unless it is opened so:
  `may_go_negative` defaults to `False` in `Account.open`, `OpenAccount`,
  and `POST /accounts`. An account opened without it refuses what would
  leave less than nothing available (`insufficient_funds`) (FIN-97).
- **Breaking:** a currency an approval threshold or a limit does not name
  fails closed. With `ENTRY_THRESHOLDS` set, an entry in a currency it
  does not name needs approval, unless `"*"` gives an amount for all;
  a subject bounded by limits in some currency is refused a movement in
  another (`currency_not_limited`), unless a default for every currency
  (`"*"`) bounds it. `--profile fintech`'s transfer takes only the
  currencies its limits and threshold name, USD and EUR (FIN-89).
- **Breaking:** the books are closed up to the end of the latest closed
  period: an entry dated on or before it is refused (`period_closed`), in
  a period or in a gap between them, with or without `REQUIRE_PERIOD`; a
  period that starts on or before it is not opened; and periods close in
  date order (`earlier_period_open`). A closed period's figures never
  change afterwards (FIN-87).
- **Breaking:** a reversal of an entry over `ENTRY_THRESHOLDS` needs
  approval (`approval_required`; submit `accounting.reverse_entry`), and,
  run as an approved request, limits count it as a movement and free
  nothing; a reversal on one person's say still releases what its entry
  counted (FIN-88).
- **Breaking:** limits keep the movements of the subjects a window
  bounds only, not of every subject of every posting (SEC-15b-5's model).
  A limit set, changed, or enabled partway through its window counts the
  ledger's postings since the window began, for accounts and holders; an
  actor's, and those `consume` counted outside the ledger, count from
  when a window bounds them. ADR 0123 is amended (PERF-26).
- **Breaking:** `EntryPosted` has two new fields, `amounts` and `digest`,
  required: code that builds one passes them (FIN-96).
- **Breaking:** `privacy erase` keeps the ledger's and approvals' records
  pseudonymised: an erased holder's accounts name one `erased:` holder
  instead of none, and erasure is held while one of them has money on it
  or held; the commands of an erased person's requests are kept and their
  seals made again, an approved request of theirs not run yet fails
  (`maker_not_allowed`), and only the reasons they wrote are blanked
  (FIN-94).
- An approved request whose policy asked at least `ENTRY_APPROVALS`
  approvals passes the ledger's thresholds for the entries its command
  books: a project's guarded payout, approved, posts its entry without a
  second request. A run of the ledger's own guards books only what it
  approved (FIN-92).
- An approved command runs only while its maker, a user, is active and
  holds the guard's maker permission; otherwise it fails
  (`maker_not_allowed`) (FIN-93).
- Every `Guard`, however it is registered (`guard()` or `on_guard`),
  must have a service decorated `@requires_approval` for its action; the
  ledger's guards run decorated services of their own (DSGN-18).
- Under `AUTH.PRESET = "pci-dss-4"`, `auditprune` keeps a year of
  the trail at least, whatever `AUDIT.MIN_RETENTION` says, and
  `--profile fintech` sets `MIN_RETENTION` to 365 days (PCI DSS v4.0
  10.5.1); the default stays 30 days (FIN-95).
- Holds expire by the database's clock on PostgreSQL, as leases and
  limits' windows do (FIN-99).
- `verify_ledger` compares in the database and streams what differs; the
  general ledger is read in pieces of `CHUNK` postings, each in a short
  transaction, so a slow reader holds no connection (PERF-28).
- **Breaking:** a message naming a task or durable handler the worker does
  not know is no longer dead-lettered at once: it waits up to
  `MESSAGING.UNKNOWN_TARGET_GRACE` (an hour) for a worker that knows it.
  A rolling deploy's older workers dead-lettered every message for what
  the new code added, and a dead letter let its ordering key's later
  messages run first; a task moved to another module did the same to the
  messages queued under its old name. `UNKNOWN_TARGET_GRACE = 0` keeps
  the old behaviour (CONC-15).
- **Breaking:** `@task` and `@periodic` refuse a name longer than 255
  characters, the outbox's column: PostgreSQL refused its messages at
  every commit. A scheduled run's key hashes a name too long to leave
  room for the slot's number. `event_bus.subscribe(..., durable=True)`
  refuses a handler whose `module.QualName` is longer, with `ValueError`:
  it is its messages' key and its inbox rows', and PostgreSQL refused
  every commit that published its event (CONC-16).
- **Breaking:** a `CancelledError` a handler or task raises while its
  worker is not stopping it (it awaited something that was cancelled) is
  a failed run, `HandlerCancelled`, retried with backoff and counted. The
  worker took it for its own stop: the message went back at once, its
  attempt refunded, and ran again and again, never dead-lettered, holding
  its ordering key and, through a broker, a consumer's slot (CONC-17).
- **Breaking (tests):** the `settings` fixture reads settings read-only:
  `settings.CACHES["x"] = ...` raises `TypeError`, where it changed the
  session's settings, unvalidated, for every later test. Assign the whole
  setting (`settings.CACHES = {**settings.CACHES, "x": ...}`) (TEST-19).
- `mutation (changed)` counts lines deleted inside a function and modules
  moved and edited, and lists the changed decorated functions mutmut never
  mutates apart instead of naming them, which stopped `mutmut run`; ADR
  0106's 0.15 amendment and `CONTRIBUTING.md` say what the mutation runs
  do not measure: decorated functions, code only a server reaches, flaky
  tests counted as kills, and no whole run since 0.12.0 (TEST-16,
  TEST-17).
- **Breaking:** SQLite checks foreign keys, as PostgreSQL does: every
  connection the framework opens runs `PRAGMA foreign_keys = ON`, so a row
  naming no parent is refused and `ON DELETE CASCADE` cascades (also for
  `delete_rows`, `flush`, and `loaddata`). Migrations turn the check off
  while revisions run, as batch mode recreates tables, and `migrate` then
  checks every row, refusing with `ForeignKeyViolation`, by table, rows
  stored while nothing was checked (DATA-18).
- **Breaking:** derived schemas leave `Encrypted` fields out unless
  `include` names them: `schema_for(Card)`, `crud=True` with
  `writable=ALL_FIELDS`, and the admin no longer serve a card number in
  clear by default; `schema_for(Card, include=[..., "number"])` or
  `writable=[..., "number"]` serves it on purpose (DSGN-19).
- **Breaking:** `makemigrations` renders revisions in batch mode on every
  database, so a revision written against PostgreSQL applies on the SQLite
  test database (on PostgreSQL batch mode is plain `ALTER`). Revisions
  written before are unchanged (DATA-13).
- **Breaking:** `makemigrations` adds the both-or-neither check of a
  nullable money pair whenever the database table lacks it: a field made
  optional (`Money` to `Money | None`) gets it, and a pair added before
  0.14's check gets it in the next revision (DATA-20).
- `domainkit.db.types.MAX_DIGITS` is `STORED_DIGITS`: 18, what an
  `ExactDecimal` holds in all, fewer than `domainkit.money.MAX_DIGITS`
  (38), which bounds money in memory and in JSON; both say how they relate
  (DATA-21).
- The key ring follows the settings: `KEYS` (and `SECRET_KEY`, which the
  development key derives from) changed by `override_settings` or the
  `settings` fixture seals and opens with the ring it describes, made
  once per value (`SettingsKeyring`); `use_keyring` takes a function
  giving the ring. Approvals' guard of entries reads `ENTRY_THRESHOLDS`
  of the settings it runs under (TEST-15).
- `SubjectKeyStore` has `find_many`: a query's rows sealed for subjects
  read their keys in one statement once the query has loaded
  (`Keyring.subject_keys_by_id`), as does `dumpdata --decrypt`, so a page
  of N people costs one statement for their keys, not N (PERF-22). The
  blind index's key is derived once per data key, and `keys reencrypt`
  locks each batch's rows and writes them back in one statement per kind
  of change (PERF-33).
- The docs no longer promise that crypto-shredding reaches a backup taken
  before the erasure, which holds the person's key: `docs/contrib/keys.md`
  ("Backups taken before an erasure") and `docs/operations.md` say to bound
  backup retention and to apply recorded erasures (`privacy.erase` in the
  audit trail) again after a restore; ADR 0120 is amended (DOCS-14).
- **Breaking:** a route whose only dependency on the user is
  `CurrentUser` no longer declares who may call it: `CurrentUser` lets
  anyone in, an anonymous caller as `AnonymousUser`, so `open_routes`
  lists such a route, `check` fails with it, and staging and production
  refuse to start (`security.E101`). Add `dependencies=[Public]` where
  anonymous callers are meant, or take `AuthenticatedUser`
  ([ADR 0017](docs/adr/0017-deny-by-default-and-admin-api.md)'s
  amendment) (DSGN-17).
- **Breaking:** `POST /auth/tokens` asks the user to authenticate again:
  a step-up within 5 minutes where they have a second factor (`401
  step_up_required`), the `password` in the body where they do not (`400
  password_required`, `wrong_password`). A token works
  `AUTH.PERSONAL_TOKEN_MAX_AGE` at most, a new setting, 90 days by
  default: `expires_in_days` beyond it, or `null`, is `422
  token_lifetime_too_long` unless the setting is `None`. A token may not
  be named `login`, the name of logins' tokens, which made it one
  (`createtoken --name login` is refused too) (AUTH-16).
- **Breaking:** wrong passwords at one account are bounded over the day
  too: `AUTH.ACCOUNT_LOGIN_RATE`, a new setting, `"100/day"` by default,
  as NIST SP 800-63B 5.2.2 asks; `LOGIN_RATE` (10 a minute) let 14,400 a
  day through. Clients with a device proof for the account count apart
  at the same rate, which strangers cannot use up. `check` warns where
  deployed of `None` or more than 100 a day (`auth.W006`)
  ([ADR 0087](docs/adr/0087-count-proven-devices-apart-and-bound-scopes-by-route.md)'s
  amendment) (AUTH-19).
- **Breaking:** under `require_if_match=True`, `If-Match: *` is answered
  as no `If-Match`, `428 precondition_required`: it names no version, so
  it passed the requirement and wrote over whatever was stored (WEB-22).
- **Breaking:** turning a second factor on (`POST /auth/mfa/totp/confirm`)
  ends every other login and token of the user, personal tokens and
  certificates included, as a new password does: what logged in with the
  password alone may not be the user's. The request's own login stays
  (AUTH-20).
- **Breaking:** auth has three new tables, `domainkit_step_ups`,
  `domainkit_sca_challenges`, and `domainkit_password_history`. Only the
  new features use them, but deleting or erasing a user deletes the
  user's rows there, and the hourly purge and `cleartokens` clear old
  ones: run `makemigrations` and `migrate` before deploying (FIN-29,
  FIN-30, FIN-42).
- **Breaking:** messaging's outbox has two new columns, `ordering_key` and
  `sequence`, a `held` status, and an index, and messaging a new table,
  `domainkit_ordering_keys`: run `makemigrations` and `migrate` before
  deploying, as workers claim through the new columns. `messages` counts
  `held` messages on a line of its own (FIN-19).
- `uow.defer`'s `dedupe_key` drops a task while a message with that key is
  in the outbox, as it always did, not if one "was ever queued": finished
  messages are deleted after `RETENTION_SECONDS`, and their keys with them
  (FIN-18).
- The modules money touches (`db.types`, `ddd`, `contrib.idempotency`,
  `contrib.messaging`, `db.uow`, `db.repository`) were mutated whole at
  the 0.13 milestone: 209 of the mutants that lived are killed by tests of behaviour
  none pinned, 75 die on PostgreSQL, 176 are equivalent and 84 reach only
  a server's code; the audit page lists, by module, the 15 left and why,
  and the 682 not checked (TEST-07).
- **Breaking:** an amount (`ExactDecimal`, money's amount column)
  multiplied or divided by another amount (`price * cost`, or a parameter
  or literal typed as an amount) raises `TypeError` as the expression is
  built, on both databases. On SQLite both sides counted in minor units,
  so 9.95 times a typed 2 was 1990.00, where PostgreSQL gave 19.90. Give
  the factor as a plain `Decimal`, an untyped `bindparam`, or an integer
  or numeric column; `+` and `-` between amounts are unchanged (TEST-11).
- The 499 mutants 0.14's changed functions left (476 alive, 23 that no
  test reached) are settled: 219 are killed by new tests (20 of
  them on PostgreSQL, where the triggers, `NOTIFY` and the database's
  clock run), 156 die on PostgreSQL already, 106 are equivalent, and
  12 run only at import; the audit page lists, by module, the 6 left
  and why (TEST-11).
- The new list endpoints read their default order through an index: the
  ledger's entries (`posted_at`) and holds (`placed_at`), and approval
  requests (`submitted_at`); each page scanned and sorted the table
  before (107 ms a page at 500,000 entries). Run `makemigrations` and
  `migrate` (PERF-29).
- `AUDIT.HISTORY_FIELDS`: the fields of `details` a project reads
  histories by (`history(aggregate=(field, id))`, `GET /history?field=`).
  On PostgreSQL, `migrate` keeps an index of each,
  `ix_domainkit_audit_log_history_<field>`, and drops those of fields no
  longer named; revisions leave them alone. Without one a history by
  aggregate scans the whole trail (555 ms a page at 500,000 rows). The
  query writes the field into the SQL there, so prepared statements use
  the index (PERF-29).
- Fewer index writes on the books: postings lose their own index of
  `entry_id` (the unique `(entry_id, line)` serves it), the limits'
  subjects lose the index of `touched_at`, so the lock each movement
  takes is a HOT update, and usage's `key` index is a hash on PostgreSQL
  (40 MB instead of 111 MB at 1.5 million rows), renamed
  `ix_domainkit_limits_usage_key_hash`. Run `makemigrations` and
  `migrate` (PERF-30).
- A process that encrypts no field and handles no money no longer
  imports the key ring or `csv`: `domainkit.db.encrypted` loads the ring
  on first use, and money `csv` when it first reads its currencies, four
  modules fewer in every process (`bare` 786 to 782). `domainkit.money`,
  `domainkit.db.money` and `domainkit.db.encrypted` stay on the import
  path, about 5 ms (`docs/performance.md`) (PERF-31).
- The benchmark ladder measures money: `money-write`, `posting` (a
  posting counted against a limit), `encrypted-read`, and `step-up`
  rungs, with budgets. CI's `bench` job runs on Python 3.13.16, the
  release its budgets were written on, as the counts moved between 3.13
  patch releases; the bench project keeps principals for the run, so a
  counted pass no longer reads one again now and then; the JSON-log rungs
  are budgeted at the highest of three runs. `docs/performance.md`'s
  table is this release's (ADR 0064's amendment) (PERF-32).
- The 642 mutants 0.15's changed functions left (605 alive, 37 that no
  test reached) are settled: 303 are killed by new tests (13 of them
  on PostgreSQL, where the database's clock and the erasure race run),
  69 die on PostgreSQL already, 233 are equivalent, and 25 run only at
  import; the audit page lists, by module, the 12 left and why
  (TEST-12).
- **Breaking:** every 429 answers the code `rate_limited`: a route's
  `Throttle` and auth's code, link, and signup throttles answered
  `throttled`, and its login and password throttles `login_throttled`
  (WEB-25).
- **Breaking:** `WEBSOCKET_MAX_LIFETIME`, `SSE_MAX_LIFETIME`, and a
  route's `LiveLimits(max_lifetime=...)` are at most 86,400 seconds, a
  day (WEB-24).
- OpenAPI declares `If-Match` required on the writes of a resource with
  `require_if_match` (they answer 428 without it, as before), documents
  `ETag` (and `Location` on a 201) on the answers that carry it, 408 on
  routes that take a body, and 503 on every route (WEB-18).
- A batch without `atomic` whose item raises a bug after earlier items ran
  answers 207: that item 500 `internal_error`, logged and reported, the
  rest 424 `not_applied`. A bug in the first item still fails the request
  (WEB-17).
- Translated messages find their catalogs in one lookup while the domains
  and the settings stay the same, whatever the number of installed
  domains (PERF-24).
- The documentation for 1.0: `docs/upgrading.md` takes a project from
  0.12.1 to 1.0 in one section, in the order to apply it, with the
  revision to make before the tests and the order to deploy workers in;
  `docs/versioning.md` says what is public (names, settings and their
  defaults, commands, check ids, problem codes, routes, table schemas,
  wire and storage formats, extras), what a 1.x minor and patch release
  may change, and that what 1.x deprecates goes in 2.0; `apps.E002` stays
  until 2.0; the pages say which release they describe; the threat model
  is no longer a draft and has the key service as a boundary; the runbook
  has stalled ordering keys, the key service, the ledger, and restores;
  the tutorial's balance is `Money`; and the README, the docs' index, and
  the API's pages list what 0.14 and 0.15 added, with the `keys` and
  `audit` extras (DOCS-13, DOCS-15, DOCS-16, DOCS-17, DOCS-18, DOCS-19,
  DOCS-20, DOCS-21, DOCS-22, DOCS-23, DOCS-24, DSGN-21, INFRA-20).

### Deprecated

- Names of 0.12 renamed for 1.0 work through 1.x with a
  `DomainkitDeprecationWarning`, and 2.0 removes them (DSGN-23, DSGN-24,
  DSGN-29): `apps.hooks.on_check` is `on_ready`, the readiness probe,
  apart from `manage.py check`'s points; `DomainConfig.RETENTION` is
  `retention`; `MESSAGING.SHUTDOWN_TIMEOUT` is `MESSAGING.DRAIN_TIMEOUT`;
  `contrib.messaging.dbclock` is `domainkit.db.dbclock`;
  `contrib.contenttypes`' copies of `db.models`' names
  (`content_type_key` is `model_key`); `WebhookSettings` is
  `WebhooksSettings`; `Credentials.session` is `Credentials.login`.

### Removed

- **Breaking:** the hook methods of `DomainConfig` that 0.12 deprecated:
  `startup`, `shutdown`, `check`, `seed`, `erase_subject`,
  `export_subject`, `check_application`, `deployment_warnings`, `stage`,
  `committed`, `stage_transaction`, `transaction_committed`, and
  `migrated`, with their warnings and the path that called an override.
  `setup()` refuses a domain that still defines one of these names, on
  its class, a base, or the instance, set in the class body or later,
  since nothing would call it (an `erase_subject` left behind would keep
  a person's data through an erasure that reports success). One check
  `apps.E002` per name says the domain, the class, and the point to
  register on. **To change:** register the function in `ready()`,
  `on_erase_subject(erase_copies)`, under a name of its own. The refusal
  stays until 1.0. `HookPoint` no longer takes `method=` (DSGN-03;
  ADR 0111).
- **Breaking:** `domainkit.ddd.preconditions.expect_version`, and the
  context-wide expectation every repository load and commit read. Importing
  it raises `ImportError`. **To change:** `with uow.expect(Order, order_id,
  versions):` on the unit of work the service changes the aggregate
  through. An expectation is still checked again in each transaction of
  the unit of work (SEC-12a-6) (DSGN-14; ADR 0102).

### Fixed

- A single-field value object around another (`Code(sku: Sku)`) did not
  survive `dumpdata` then `loaddata`: the dump held the inner object,
  `{"value": "LAMP-1"}`, which the load refused. A fixture holds such a
  column as the database does, its innermost value, and the load makes
  each object from the inside out, so each checks what it holds. Fixtures
  written by 0.11 and 0.12 load (DATA-12).
- `makemigrations` wrote a revision that failed with `NameError` for a
  single-field value object around another (0.12.1 fixed one around a
  `Decimal` or a `datetime`): Alembic rendered the column type as
  `domainkit.db.derive.ValueObjectType(...)`, naming classes the revision
  does not import. It renders the type the column stores, as for a plain
  column (`sa.String(length=20)`, `sa.Numeric(precision=12, scale=2)`)
  (DATA-12).
- `release.yml` refused a tag whose CI run had passed every required
  check when the advisory `stress (3.14t)` job, which runs on the push and
  crashes now and then inside SQLAlchemy on 3.14t, failed: it judged the
  run by its own conclusion. It now requires each check the `main` ruleset
  names, and `attest` (`.github/scripts/required_jobs.py`). The required
  `test (3.14t)` leaves the three tests that make engines on several
  threads at once (`engines_on_threads`) to the stress job: on a 4-core
  machine 13 of 28 runs of the file crashed or hung with them, and 12 of 12
  passed without (INFRA-14).
- `release.yml` accepted any tag matching `pyproject.toml`'s version: `main`
  kept `0.13.0` through two untagged milestones, so `v0.13.0` would have
  published 0.15's code. A tag now needs the release commit (the version
  or its changelog section changed in it), a dated changelog section that
  is the newest, an empty **Unreleased**, and a version newer than every
  tag of its line (`.github/scripts/release_check.py`) (INFRA-16).
- CI gaps: the required `build` job smoke-tested the wheel on whatever
  upstream had released that day, and now uses the locked versions
  (`.github/scripts/lock_constraints.py`); a release also audits what its
  published ranges resolve to, not only the lock; CodeQL is a required
  check, and the ruleset refuses a pull request with a new high or
  critical alert; each tag gets a release run of its own, where a third
  tag pushed while one waited for approval cancelled the second (INFRA-21).
- The release refuses a CI run holding two jobs of a required check's
  name, where the last one listed decided, and `test_ci.py` checks that the
  tagged `main.json` the release reads names every check CI gates a push
  on; the owner imports `main.json` again when it changes (INFRA-14).

- A trial balance of more than 32,767 accounts that moved, and a
  reconciliation that matched as many lines, failed on PostgreSQL: the
  chart is joined in the report's statement, and lines are marked in
  batches (PERF-23).
- Reconciliation by amount and date compared every line with every
  posting, on the event loop: postings are found by amount, and the rules
  run on a thread (PERF-25).
- An amount or a balance past the ledger's `NUMERIC(18, 4)` failed at the
  flush as a server error (500); it is refused as `amount_out_of_range`
  (422), and a deferred posting dead-letters it (FIN-91).
- `docs/fintech.md`, the threat model, and the approvals guide claimed
  what the code did not do: a sample transfer said to go "through all"
  the controls that posts nothing to the books, an operator identity that
  is self-asserted, an inbox said not to exist, and reversals the limits
  were said to count (FIN-101).
- A periodic task whose interval is longer than `RETENTION_SECONDS` ran
  again at every worker start once cleanup had deleted the slot's
  finished run, the only record that it was queued: a 30-day task, or a
  daily one with an hour's retention, ran after each deploy or restart.
  Cleanup now keeps the run of such a task until its slot ends (CONC-13).
- A claim, or a consumer's take-over, cut off by a cancellation as it
  committed (a second signal, the code running the worker cancelling it)
  is given back, as the relay's lease already was: its messages stayed
  locked for `VISIBILITY_TIMEOUT` with an attempt spent, and one on its
  last attempt was dead-lettered without running (CONC-14).
- Queueing the periodic tasks no longer holds up claiming: a failure to
  queue them is logged and tried again after a pause that doubles, up to
  a minute, while due messages still run, through a broker too. One
  that kept failing (a name too long for the outbox's key) stopped the
  home outbox's worker for good, logged as an outage (CONC-16).
- The queue-lag gauge (`admin.queue_lag`, `messages`, metrics) measures
  the wait on PostgreSQL by the database's clock, which wrote the times:
  a host whose clock ran ahead reported lag that was not there (CONC-18).
- The transaction that finishes a keyed message takes its key's turn
  before it updates the message, as every writer of the key does (ADR
  0118): it took it after, and could deadlock with `messages --cancel` of
  a message whose run outlived its lease (CONC-19).
- The test plugin grants the application's role (`URL`) `SELECT`,
  `INSERT`, `UPDATE`, `DELETE` on the test database's tables and the use
  of its sequences when `MIGRATION_URL` names another role, so the
  two-role setup `docs/deploying.md` asks for runs its tests on
  PostgreSQL; before, every test failed with "permission denied" (TEST-13).
- Timing-coupled tests: the ordering tests' SQLite waits 30 s for a
  writer's lock (a write that waited past 5 s under load lost its outcome
  behind a 60 s lock), a cache's one-second window is bounded by the
  write, and hypothesis has no deadline in CI; assertion-free and
  status-only tests now check the state or the problem code (TEST-20,
  TEST-23).
- `dumpdata` reads every table in one snapshot (`REPEATABLE READ`, read
  only, on PostgreSQL; a transaction begun before the first read on
  SQLite): a parent and child committed while it ran were in the dump as
  the child alone (DATA-14).
- On SQLite, a plain-number server default of an amount column
  (`server_default="1.50"`) is written in minor units, where it read back
  as 0.015, and a check written as SQL compares amounts in their own units
  (`CHECK (cap <= 100)` capped the column at 1.00); as tables are created,
  and in revisions, which declare the column as plain `NUMERIC` (DATA-15).
- The in-memory unit of work rolls back: a block that leaves without
  `commit()`, or raises, puts its in-memory repositories back as they were
  when it began or last committed, as the database does (DATA-16).
- `Money.of(..., rounding=...)` and `multiply` refuse an amount that
  rounding carries past `MAX_DIGITS` (`MoneyError`), where they made money
  that could not be copied, pickled, or read back (DATA-17).
- After `uow.rollback()`, the aggregates the SQL unit of work loaded are
  read again, as stored; reading one raised `MissingGreenlet` (DATA-19).
- An erasure forgets old tombstones (`domainkit_keys_erasures`) by the
  clock that dated them, PostgreSQL's: with the host's clock more than a
  day ahead of the database, it deleted the tombstone it had just left,
  and a subject's first key made meanwhile survived the erasure, undoing
  SEC-15a-2 (DATA-22).
- `ModelActions` checks the scopes of credentials limited to them (it asks
  `HasPermissions`) and now says so (`bounds_scopes`), so a personal
  token scoped to `shop.view_gadget` lists and reads a `ResourceRouter`
  guarded by `ModelActions(Gadget)`, the generated domains' rule, where
  it got `403` under `SCOPED_CREDENTIALS = "refuse"` (WEB-15).
- The password chosen at signup is kept in the password history
  (`AUTH.PASSWORD_HISTORY`), so the user cannot change back to it at once
  (PCI DSS v4.0 8.3.7) (AUTH-15).
- `createsuperuser` offers to keep a password the validators refuse only
  without `AUTH.PRESET`, and outside staging and production. With
  `AUTH.PASSWORD_CHANGE_ON_FIRST_USE`, a password it reads from the
  environment (`--noinput`), which whoever deploys holds too, is to change
  at the first login, unless `--no-temporary` (8.3.5, 8.3.6) (AUTH-18).
- A TOTP secret that no key held opens (`SECRET_KEY` replaced, and the
  old key dropped from `SECRET_KEY_FALLBACKS` before its user logged in)
  answered `500` at every code check. It is `409
  second_factor_unreadable` now, audited and logged; recovery codes still
  work. `manage.py resealmfa` encrypts every secret still under a fallback
  again under `SECRET_KEY`, so the fallback can be dropped, and
  `resealmfa --check` fails while one is (AUTH-17).
- `GET /auth/tokens` documents `certificate` among the kinds it lists, and
  the API reference describes `UserId`, `GroupId`, and
  `ObjectPermissionId` (AUTH-20).
- `migrate` makes the audit trail append-only on PostgreSQL itself:
  `domainkit.contrib.audit` registers `protect_migrated` on
  `on_migrated`, which makes the triggers of `domainkit_audit_log` and
  `domainkit_audit_seals` and their functions afresh after every run, as
  accounting's are made, so one dropped, disabled, or changed is put back.
  Where deployed, `audit.E004` and `audit.E005` refused to start unless a
  revision of the project's called `protect(op)` and `protect(op,
  audit_seals)`; such a revision still applies, as `protect()` now
  replaces what is there. The refusal says to run `migrate`. The fintech
  profile's `domains.controls`, which did this in the project, is gone
  (FIN-74).
- Revisions `makemigrations` writes on SQLite apply on PostgreSQL: the
  boolean server defaults of `domainkit_users.email_verified`,
  `domainkit_audit_seals.late`, and `domainkit_idempotency_keys.pinned`
  and `.tombstone` were `false()`, written `sa.text('0')` on SQLite, which
  PostgreSQL refuses for a boolean column; they are `text("false")`, which
  both accept. A test renders every contrib server default as SQLite
  writes it and applies it on the database at hand. Existing revisions
  are unchanged and need no new one (FIN-74).
- A lost optimistic race flushed before the commit (by a query, an
  explicit `flush()`, a savepoint, or an `on_stage` hook such as the
  audit trail's) raised SQLAlchemy's `StaleDataError`, so
  `uow.run(retry=Retry(retry_on=(ConcurrentUpdate,)))` did not run it
  again and the HTTP boundary answered 500. The SQL unit of work raises
  `ConcurrentUpdate` (409) wherever the race surfaces, and its new
  `model` names the aggregate's class (ADR 0092's amendment) (FIN-78).
- `messages --dead` lists a dead letter without a recorded error, where it
  raised `IndexError` (TEST-07).
- **Breaking:** an amount (`ExactDecimal`, money's amount column)
  multiplied or divided by a bound parameter was counted as an amount on
  SQLite: `amount * bindparam("r")` with 0.1 gave 9950.0000 for 9.95, and
  `amount / bindparam("r")` was as wrong. A bound parameter or a value is
  now a factor, sent to SQLite as exact billionths, so `amount * 0.1` of
  three cents is 0.003, not 0.0030000000000000004; an integer column
  divides as a real number, not by integer division. A factor has at most
  9 places: one with more is refused rather than rounded (TEST-07).
- Money added to past what its column holds was a 500 when the session
  flushed it: a mapped money attribute now refuses an amount its amount
  column cannot hold (more digits before the point, or more places) as it
  is set, `AmountOutOfRange`, a 422 `amount_out_of_range`, and keeps its
  value. The transfer tests `startaggregate` writes for a money field of
  fewer than two places move amounts its column holds (FIN-01).
- `cursor_length` counted a money field's amount at its column's places,
  while a cursor holds it at its currency's, which may be more (1.500 KWD
  in a column of two places): such a cursor was a few characters over the
  bound `FilterSet` checks. The bound now counts the most places a
  currency has (FIN-01).
- Generic `PATCH` and `DELETE` (`crud=True`), and atomic batches, ask
  rules that look at the object before the write's transaction, in a unit
  of work of their own, as commands do: an object permission backend's
  query no longer waits for a second connection while the request holds
  one, which, with as many writes at once as the pool holds, failed them
  all with 503. A generic write whose aggregate changed after the rule saw
  it is 409 `concurrent_update` (WEB-16).
- A `MoneyError` raised by a batch item is that item's 422, with its code,
  as a request's is; it answered the whole request 422 after earlier
  items committed (WEB-17).
- A command's or a batch's answer with another schema (`returns=`) leaves
  out the fields the resource's `FieldPolicy` hides from the caller, as
  reads do (WEB-20).
- An `Idempotency-Key` replay carries the answer's `ETag`,
  `Cache-Control`, `Vary`, and deprecation headers, besides
  `Content-Type`, `Location`, and `Content-Language` (WEB-21).

The findings below were in features and tools this release adds, found
by the security reviews of the 0.13, 0.14 and 0.15 milestones before any
release had them; each entry says what the feature does now, and its ids
lead to the finding on [docs/audit/0.9.0.md](docs/audit/0.9.0.md).

- On SQLite, a check written as SQL around amounts compares them as
  integers of minor units: each comparison naming an amount is counted in
  the largest scale it names, smaller ones multiplied up and numbers
  written in it, where DATA-15's fix divided each amount into a float, so
  `CHECK (subtotal + tax = total)` refused 0.10 + 0.20 = 0.30, and past
  2**53 minor units `refunded <= paid` let one minor unit over through. A
  number with more places than that unit, another column, or `*`, `/`,
  `%` beside an amount is refused as the table is made (`CompileError`)
  (SEC-16c-1).
- A `FilterSet` may filter an `Encrypted` field only where the resource's
  schema shows it: a filter of a field with a blind index answers whether
  a guessed value is stored, an oracle on what the derived schema now
  hides (DSGN-19).
- A message's first sighting as an unknown target (CONC-15's grace)
  outlived the stay it was about: a chain's next step inherited it, and a
  dead letter kept it through `messages --retry`, so either was
  dead-lettered at once by an older worker, with no grace, and its
  ordering key went on without it. The sighting is dropped once the
  message runs, fails or dies another way, and is never copied into a
  chain's next step. The grace is measured by the time of the claim, on
  the clock that decides on the outbox (PostgreSQL's), not the worker
  host's, so a host whose clock runs ahead no longer ends it early
  (SEC-16c-2).
- `POST /accounts` opened an account that may go negative unless told
  otherwise: `AccountIn.may_go_negative` defaults to `False`, as
  `OpenAccount` does (SEC-16b-1).
- Removing a limit (an exemption, say) gave the limit that then applies
  an empty window; it counts the window's postings back (SEC-16b-3).
- Money that landed between an erasure's check and the ledger's erasure
  was left on an open account owed to `erased:…`: the erasure is held
  then, and it closes the person's open accounts, empty, so none takes
  money for an erased holder (SEC-16b-4).
- An entry whose movement for one subject passed usage's columns failed
  as a 500 (and was retried from `defer_entry`); it is refused,
  `amount_out_of_range` (SEC-16b-5).
- An approved request ran for a maker who no longer passed the guard's
  `maker_rule` (a member of staff demoted after submitting); the run
  checks it, on the maker as a user (SEC-16b-7).
- A limit for every subject could not be set or changed once more than
  6,553 subjects had moved in its window (asyncpg's 32,767 parameters);
  counting back writes and reads the subjects 1,000 at a time
  (SEC-16b-8).
- A limit set after an approved reversal counted neither it nor the
  payout it undid, freeing the payout to be drawn again; both count, as
  `enforce` counted them (SEC-16b-9).
- A command on one aggregate and an atomic batch hold the aggregate to the
  version their object rules saw: since WEB-16 the rules are asked
  outside the write's transaction, and an aggregate changed in between
  (given to another owner, frozen) was written past them. Such a write is
  now 409 `concurrent_update` (412 with `If-Match`), as a generic write's
  is; a batch holds each aggregate at the first item that acts on it. The
  rules still run with no connection of the request held (SEC-16a-1).
- `live.W002` names live routes guarded the way `open_routes` counts a
  rule, `AuthenticatedUser` included, not only those with `Require`
  (SEC-16a-3).
- A command's or a batch's `returns=` schema leaves out a field read from
  a hidden attribute under another name (`validation_alias`, an alias
  path or choices), as it leaves out one of the same name (WEB-20).

- `live_server` no longer leaves `127.0.0.1` in `ALLOWED_HOSTS` after a
  test that also changed a setting through the `settings` fixture: the
  host now goes through that fixture's own changes, which are undone in
  reverse order. Before, every later test, and its application, accepted
  `Host: 127.0.0.1` (SEC-13b-1).
- The test of the upgrade guide reads every **Breaking:** entry of a
  release, under `Removed` and `Security` too, not only under `Changed`:
  a breaking removal with no line in `docs/upgrading.md` fails it, where
  it passed (SEC-13c-1).
- `contrib.approvals`: with `SUPERUSER_APPROVALS`, a user who held
  `auth.change_user` could submit `auth.grant_superuser` for themselves
  and have another such user approve it. Only a superuser submits one
  now, the run checks that the maker is still an active superuser
  (`maker_not_allowed`), the approvers are superusers unless
  `SUPERUSER_APPROVERS` names a permission (its default is now `None`),
  and the user promoted never decides it (`interested_party`); a guard's
  `maker_rule` and `parties`, and a policy's `approver_rule`, say so for
  any use case (SEC-15b-1).
- `contrib.approvals`: a hold, placed unguarded, captured over
  `ENTRY_THRESHOLDS` booked the whole amount unapproved. Captures are
  guarded as `accounting.capture_hold`, and every entry posted or
  captured is checked against the thresholds as it is booked (the
  ledger's `on_stage_entry`), so only the approved request being run books
  one over them (SEC-15b-2).
- `contrib.approvals`: a request's seal now covers its policy, approvers,
  expiry, status, and a one-time run token, made again with each change
  of its state, and the message that runs it carries the token, which
  the run spends. A status set back to `approved`, or a message queued
  again, runs nothing; a row changed without the key is neither decided
  nor run (`request_tampered`). Seals cannot tell a whole row restored
  from an earlier copy, which the guide says (SEC-15b-4).
- `contrib.accounting`: `PostEntry` keeps its `lines` as a tuple. Given
  a generator, the ledger read it before the `on_post_entry` hooks, which
  saw no lines, so an entry over `APPROVALS.ENTRY_THRESHOLDS` posted
  unapproved (SEC-15b-6).
- `contrib.approvals`: an approved command runs as its maker (the request
  context's actor), not as its last approver, so actor limits and the
  audit trail charge the person who asked; `RequestExecuted` lists the
  approvers. A request whose guard or policy no longer exists is neither
  decided nor run (`policy_removed`), where it fell back to
  `APPROVE_RULE` or no rule. The guide states what maker-checker does
  not stop: a second account made by someone who may create users and
  grant the approvers' permission, and amounts split under a threshold
  (SEC-15b-1).
- `changepassword <user>` sets a password the user changes at the first
  login, with `AUTH.PASSWORD_CHANGE_ON_FIRST_USE`, as the admin API's
  does; `--no-temporary` keeps it, `--temporary` asks it of one's own
  (SEC-15c-3).
- With a second factor, a password staff set is changed only with the
  code: `/login` answers the challenge and changes nothing, and
  `new_password` goes to `/mfa/login` or `/session/mfa`. Whoever held the
  temporary password could set a lasting one without the factor
  (SEC-15c-4).
- `StepUp` is asked on every re-check of an open connection, which closes
  once its step-up is older than `max_age`, and about objects too
  (`check_object_permissions`); an open WebSocket kept its step-up for
  good, and a `StepUp` given to `check_object_permissions` alone checked
  nothing (SEC-15c-5).
- A plain refusal answers before one a rule names: `StepUp(...) &
  HasPermissions(...)`, and `Require` given both, answer a user without
  the permission with the `403`, recorded as a denial, never `401
  step_up_required` (SEC-15c-6).
- The password history skips a kept hash no hasher of
  `AUTH.PASSWORD_HASHERS` reads, with a security log line, where it was
  skipped silently (SEC-15c-7).
- `AUTH.PASSWORD_CHECKS_COUNT_AS_LOGINS` (the PCI preset sets it, and
  `auth.E010` asks it there): wrong passwords of signed-in users
  (`/auth/password`, a step-up, the second factor's changes) count against
  the account's wrong logins too, so `LOGIN_RATE` bounds every guess; they
  counted apart, doubling the guesses (SEC-15c-8).
- `auth.E106`: a route whose `StepUp(methods=...)` asks for methods
  `AUTH.STEP_UP.METHODS` never proves, so it refuses everyone (SEC-15c-9).
- A money condition through child entities is one condition on one
  child: `F("lines.price") >= Money.of("100", "USD")` holds for an order
  with a line priced in USD at 100 or more, in memory and in one SQL
  `EXISTS`, `in_` and `range` too, and so does a `FilterSet` filter of
  `lines.price` with its amounts and `<name>_currency`. Its currency and
  its amount went through the lines each on its own, so an order of 1 USD
  and 1000 EUR matched (SEC-14a-1).
- The money attribute `map_imperatively` maps compares as money in
  SQLAlchemy's own queries: `Wallet.balance < Money.of("100", "USD")` is
  the currency equal and the amount less, `==` both columns, `!=` its
  negation (true of no money), and `== None` a missing amount; anything
  but money is a `TypeError`. It compared each column on its own, so `<
  100 USD` found 10 EUR (SEC-14a-2).
- `makemigrations` writes the both-or-neither check of a nullable money
  field added to a table that exists (in batch mode on SQLite), and
  `table_for` derives it when only the amount column is given
  (`money_check`). A row holding half a pair all the same fails to load
  with `IncompleteMoney`, not a `TypeError` (SEC-14a-3).
- Money is immutable against a second `__init__`, as `Currency` is; a
  `Currency` made by hand is checked against the known one of its code,
  so `Money` and `CurrencyCode` refuse one with other units
  (`UnknownCurrency`); an amount past 38 digits, a product's too, is a
  `MoneyError` (422), not a `ValueError` (500); and the test plugin drops
  the currencies a test registers before any domain is loaded. The
  transfer `startaggregate` writes, and `docs/databases.md`, say what a
  project adds to it: idempotency, and a rule on who may move the money.
  The security review's notes on money (FIN-01).
- `contrib.accounting`: the sources that start with `accounting.` are the
  ledger's own, and `post_entry` (`POST /entries`, `defer_entry`) refuses
  them (`invalid_entry`). A caller who could post entries could take a
  reversal's or a capture's source and reference first: `reverse_entry`
  then returned that entry as the reversal, and the hold could never be
  captured (a unique violation, 500 on SQLite). A reversal is now only an
  entry that reverses the one asked, and a capture takes the entry's lock
  and looks first, as every posting does; an entry already there is
  refused (`reference_reused`). A posting from a message that lost its
  race `MAX_ATTEMPTS` times is retried by the worker, not dead-lettered
  (SEC-14b-1).
- `contrib.accounting`: `accounting.E001` counts an append-only trigger
  only as `migrate` makes it: enabled, of its type, with no `WHEN` and no
  column list, running the table's own function with its body. A trigger
  that never fired, or that ran another function, passed the check and
  let entries and postings change. `migrate` makes the triggers and their
  functions afresh each time (SEC-14b-2).
- `contrib.accounting`: a statement with a field over 128 KiB is refused
  (`invalid_statement`), and a hold's `expires_at` must have a time zone
  and be at most 366 days away (`invalid_entry`; a time without a zone is
  a 422 over HTTP); both answered 500. `verify_ledger` also checks that
  each account's `held` is the sum of its active holds, and `check` warns
  where deployed without messaging, as no worker then releases expired
  holds (`accounting.W003`) (SEC-14b-3).
- `contrib.accounting`: a statement line's id, reference, and description
  with control characters are refused (`invalid_statement`), as an
  entry's reference is, whatever the `StatementSource`: `manage.py
  accounting unmatched` wrote them to the operator's terminal. A line
  imported again under its id with another date, amount, reference, or
  description is refused, where it was skipped, and a matching rule that
  pairs a line or posting it was not given (another account's) fails the
  reconciliation (SEC-14b-4).
- The accounting guide opened a wallet under `code=f"2100-{user.id}"`,
  which erasure leaves in place (and which a UUID makes too long for a
  code): the example takes an opaque code, with the person in `holder`
  alone. `docs/privacy.md` says what erasure keeps: codes, names,
  references, descriptions, and memos as written (SEC-14b-5).
- A key left with held messages and none pending is released. Only the
  transaction that finishes a key's message made the next one pending, so
  a worker of an older release that finished a keyed message during a
  rolling deploy left the rest of its key, and every later message of it,
  waiting for good. Each cleanup round (`prune_keys`) now makes the first held message
  of such a key pending, under the key's turn, through the ordering index,
  and logs it; `messages --release` (`admin.release_stalled`) does it at
  once. The upgrade guide says to stop the 0.12 workers before 1.0
  processes write keyed messages (SEC-14c-3).
- `messages --retry` puts a dead letter of a key back where the docs said:
  before the key's pending message too, while no worker has started it and
  no relay holds it for the broker, which is held again behind it. It
  went after any pending message, so a message promoted when the older
  one died ran first (SEC-14c-1).
- `@ordered("name")` on a task must name one of the task's arguments (or
  the task takes `**kwargs`): `@task` and `@periodic` refuse it with
  `ImproperlyConfigured`, before or after `@ordered`. A misspelt name left
  every message without a key, unordered, and nothing said so
  (SEC-14c-2).
- `messages --cancel`, the listings and the lag judge a lease by the
  earlier of the process's clock and, on PostgreSQL, the database's, which
  locks it: a host whose clock ran ahead could cancel a running message
  and start the next of its key beside it. `--retry` makes messages due by
  the database's clock (SEC-14c-4).
- An ordering key no outbox can store, longer than 255 characters or
  holding a NUL character, is refused with `ValueError` where it is given
  (`uow.defer`, `enqueue`, `DeferredTask`), not by the database at commit;
  the docs say to namespace keys, never to take them raw from a request,
  and to keep personal data out of them, as erasure and export do not
  reach them (SEC-14c-2).
- The ledger refuses to reverse a reversal (`EntryNotReversible`, 422
  `entry_not_reversible`). Reversing one booked the entry it undid
  again, as a reversal, which limits do not count and approvals do not
  guard: a payment reversed, then its reversal reversed, left the account
  again with nothing counted, as often as it held money, and an approved
  large entry was booked again without approval. Post the entry again
  instead (SEC-15b-3).
- Limits count every movement, whether a window bounds its subject or
  not: a limit set partway through its window, a limit that gains a
  window, and an exemption lifted count what moved earlier in the window,
  where they missed it (a daily 1,000 set at 11:00 let another 900
  through after 900 at 10:00). A posting costs two statements more
  without limits, one more with them (ADR 0123's amendment). A holder or
  actor that is not a valid subject (a control character, more than 255
  characters) is counted under its `sha256:` digest, where it refused
  every posting to its accounts (SEC-15b-5).
- Encrypted fields stay sealed for their row and subject however they are
  written: `update_rows` that sets an encrypted field, or the field naming
  its subject, writes through the ORM, so a value moved to another person
  is sealed under their key and a value set to None loses its blind index;
  an ORM `update()` that sets them is refused (`InvalidQuery`); and a
  value not loaded (`load_only`) is read from its row and sealed again when
  its subject changes. An entity's `repr` shows `<encrypted>` for them
  (SEC-15a-1).
- A person's first key, made by a transaction still open while they are
  erased, no longer survives the erasure: `shred_subject` leaves a
  tombstone (`domainkit_keys_erasures`, kept a day) under the subject's
  lock, and the transaction destroys the key, and the blind indexes it
  wrote for them, as it commits (SEC-15a-2).
- AWS container credentials are taken only from the endpoints the AWS
  SDKs allow: `AWS_CONTAINER_CREDENTIALS_RELATIVE_URI` must be a path on
  ECS's agent, and `AWS_CONTAINER_CREDENTIALS_FULL_URI` must use https, or
  http to a loopback address or an agent's, so the pod's token goes
  nowhere else (SEC-15a-3).
- The development data key `dev` is derived from `SECRET_KEY` and each of
  `SECRET_KEY_FALLBACKS`, so rotating `SECRET_KEY` no longer makes what it
  sealed unreadable; once `KEYS.DATA_KEYS` is set it stays in the ring,
  retired (`KEYS.KEEP_DEVELOPMENT_KEY`), so `keys.W001` warns and
  `keys reencrypt` moves its values (SEC-15a-4).
- A sealed value's associated data encodes the primary key's parts as a
  JSON array, so two rows of a composite key whose parts hold `\x1f` no
  longer share it (SEC-15a-5).
- Staging and production refuse `KEYS.VAULT.URL` over plain HTTP
  (`keys.E002`); `AWS_KMS.ENDPOINT` given with a trailing `/` signs the
  path `/` (SEC-15a-6).

### Security

- A login, a refresh, or a personal token checked before the user's
  password changed, or before a second factor was turned on, and issued
  after, outlived "every other login ends": the revocation deleted only
  the rows already stored. Ending a user's tokens (`revoke_user`,
  `revoke_family`) and issuing one now hold the user's credentials lock
  (their row, `FOR UPDATE`, on PostgreSQL; the write lock on SQLite), and
  the issue checks under it that what it checked still holds: the
  password hash, no factor turned on since a login found none, the
  request's own credentials for a personal token, the refresh token
  itself. A login so refused answers `401` and is audited as
  `credentials_changed` (SEC-16a-6).
- `AUTH.ACCOUNT_LOGIN_RATE` was a bucket that refills: `"100/day"` let a
  burst of 100 and then one every 14.4 minutes, 199 wrong passwords
  within 24 hours. It is counted in fixed windows now (`throttling.Window`),
  each UTC day for `"100/day"` (SEC-16a-2).
- One copied device proof filled the account's daily count of proven
  attempts and kept every browser of the owner out. Each device has a
  daily count of its own at `ACCOUNT_LOGIN_RATE`, under a ceiling of twice
  it for the account's proven attempts together (SEC-16a-7).
- A signed-in user's password checks (`/auth/password`, a step-up,
  `POST /auth/tokens`) were bounded by `LOGIN_RATE` alone unless
  `PASSWORD_CHECKS_COUNT_AS_LOGINS`: 14,400 guesses a day from one
  session. They count at `ACCOUNT_LOGIN_RATE` per user too (SEC-16a-4).
- **Breaking:** a backend that grants on objects without listing them
  (`object_grants` left as `BaseBackend`'s) counted as granting nothing,
  so staff with `auth.change_user` took over its grants' holders. While a
  backend of `AUTH.BACKENDS` other than `ModelBackend` leaves it so, only
  superusers change users and groups through the admin API, and `check`
  warns (`auth.W007`); `backends.backends_without_object_grants` lists
  them. A refusal says how many grants on objects the staff member lacks,
  no longer on which objects (SEC-16a-5).
- A `PasswordHash` in a model's own field, or inside another value object
  (`Credential(hash: PasswordHash)`, an API client's secret), loaded any
  text shaped like a hash through `loaddata`, `plaintext$hunter2` included:
  the check that the configured `AUTH.PASSWORD_HASHERS` would make it
  (SEC-12a-3) held only the users table's `password`. `contrib.auth`
  registers its column type for `PasswordHash`, so every such column gets
  the same check. Its storage is the `Text` it always derived: no
  migration (SEC-13a-1).
- The first test whose fixtures load the domains (a client, `db`) no
  longer keeps the handlers and tasks its body registers for every later
  test: the plugin keeps the registrations from the start of the test's
  call. What `ready()` registered stays (SEC-13b-2).
- Memory ledgers (`memory://`) and memory storages start empty in every
  test, through the new `LedgerHandler.reset()` and `storages.reset()`;
  a later test's `customer:1` met an earlier test's evidence, as the
  databases' ids start again after `db`. `LiveServer`'s thread is a
  daemon, and stopping cancels requests still open after `stop_seconds`
  (SEC-13b-3).
- The `immudb` extra's protobuf floor is 6.33.5, past PYSEC-2026-1805
  (CVE-2026-0994) and PYSEC-2026-1806 (CVE-2025-4565), which 5.27.0, the
  floor before, had; the `oldest` job now runs pip-audit over the floors
  it installs (INFRA-15).
- The admin API bounded staff by model permissions alone: a staff member
  with `auth.change_user` set the password, or the address, of a user
  holding grants on single objects (`contrib.objectpermissions`) they
  lacked, and became that user, or joined a group holding such grants.
  Backends now say what they grant on objects
  (`BaseBackend.object_grants`, `ObjectGrant`, `backends.object_grants`;
  `ObjectPermissionBackend` reads every database's grants), and staff
  change no user or group, and add no one to a group, holding a grant they
  lack through its permission on the model or the same grant on the
  object (`403`, naming each) ([ADR 0017](docs/adr/0017-deny-by-default-and-admin-api.md)'s
  amendment) (AUTH-14).
- The PCI preset bounds a JSON Web Token login's idleness: `auth.E010`
  refuses `AUTH.JWT.ACCESS_TOKEN_TTL` plus `LEEWAY` above 15 minutes, and
  with `AUTH.IDLE_TIMEOUT` any access token issued longer ago than the
  timeout is refused (`401`, "Session ended after inactivity"): a JSON Web
  Token login's use is its refreshes. An access token living an hour let
  a login idle an hour under the preset (SEC-15c-1).
- An open WebSocket or event stream no longer keeps its login alive: its
  re-checks (`LIVE_REAUTH_INTERVAL`) write no last use, so with
  `AUTH.IDLE_TIMEOUT` a connection nobody uses closes once its login
  idles out. A live page left open kept a login from ever idling
  (SEC-15c-2).

## [0.12.1] - 2026-10-29

A patch release: fixes on SQLite (savepoints and `lock()`), in the
messaging relay's shutdown, in `loaddata` and `makemigrations` for value
objects, and in the generators' English; CI's mutation check of a pull
request finishes on a large one. Nothing a project relies on changes.

### Fixed

- On SQLite, a unit of work whose first statement is a savepoint (an
  atomic `batch_route`, or a service that opens `uow.savepoint()` before
  anything else) now begins its transaction first. Before, the
  savepoint's release committed it: an atomic batch that lost a race at
  its commit had written already, and wrote again when it ran again, and
  work left uncommitted kept what the savepoint had written. PostgreSQL
  was not affected (FIN-78).
- A publisher or relay cancelled as its lease of messages commits (a
  shutdown) now gives that lease back. The driver could commit it after
  the relay was cut off, and the messages then stayed locked until the
  lease ran out, past the shutdown that was to unlock them (CONC-05).
- `makemigrations` wrote a revision that failed with `NameError` when it
  ran, for a table with a one-field value object around a `Decimal` or a
  `datetime` (`Code(value: Annotated[Decimal, Digits(6, 3)])`): it named
  `domainkit.db.derive.ValueObjectType(Code, ExactDecimal(...))`, which the
  revision never imports. Such a column is now written as what it stores
  (`sa.Numeric(precision=6, scale=3)`, `sa.DateTime(timezone=True)`), as
  `docs/databases.md` says. A revision already written by hand is not
  changed.
- `loaddata` dropped a column from every row of a table after the first,
  when the first row left it out, and said it loaded them: `{"id": 1}`
  then `{"id": 2, "day": "2026-10-29"}` stored the second row's `day` as
  null. The other way round, a first row naming a column a later row
  leaves out, failed the load with SQLAlchemy's `InvalidRequestError`.
  `dumpdata` writes every column, so only hand-written fixtures met it.
  Each row is now written with the columns it names, rows in order; a
  fixture whose rows all name the same columns is written in as many
  statements as before (ADR 0100's amendment).
- `docs/auth/authentication.md` said a request's cached user keeps the
  password hash while `request.user.password` is deprecated. It was
  removed in 0.10, and nothing keeps the hash.
- `addcommand` named an event with `-ed` added to the verb, whatever the
  verb: `PayOrder` recorded `OrderPayed`, `ShipOrder` `OrderShiped`, and
  `CheckInGuest` `GuestCheckIned`. It uses the verb's past participle: the
  common irregular verbs (`OrderPaid`, `OrderSent`, `OrderSold`), with a
  prefix too (`OrderResent`); a last consonant doubled where English
  doubles it (`OrderShipped`, `OrderSubmitted`); a phrasal verb's particle
  kept last (`GuestCheckedIn`). A regular verb's event keeps its name
  (`ProductPublished`, `OrderCanceled`); `--event` still names any other.
- CI's `mutation (changed)` check could not finish a release-size pull
  request: on 0.12's (3,247 mutants) it stopped at its 45-minute limit
  with 1,311 mutants never reached. It runs what it can in 40 minutes, as
  before, and a typical pull request still finishes there; what is left
  goes to shards (`mutation (changed, N)`), balanced by the time of their
  tests, which reuse its saved stats instead of running the whole suite
  again, and `mutation (changed, summary)` fails when a mutant lived or
  was never checked, and lists them. None is a required check. A
  mutation run that fails before its mutants, as the weekly `auth-4`
  shard did once, said only "failed to collect stats": mutmut runs the
  suite in a child whose output it never shows. Every mutation job now
  prints the test that was running and what failed (TEST-02; ADR 0106).
- The generators pluralized a plural again: `startdomain notes` wrote the
  aggregate `Notes`, its repository `noteses`, and the table
  `notes_noteses`. A domain named in the plural gets its aggregate in the
  singular (`Note`, `notes`, `notes_notes`; `order_lines` gets
  `OrderLine`), and an aggregate named in the plural (`startaggregate shop
  Notes`) is refused, naming the fix, where it wrote `noteses`. Every other
  name is unchanged, and `--aggregate` and `--plural` still name them. A
  resource's default plural, in its operation ids and the admin's paths,
  is unchanged.

### Security

- On SQLite, `uow.lock(name)` inside a savepoint, or after one rolled
  back, took no write lock: it returned at once, so two units of work
  could both go past the same lock, and do twice what it guarded outside
  the database. The transaction a first savepoint begins now takes the
  write lock (`BEGIN IMMEDIATE`), so the lock is held. Work that starts
  with a savepoint now runs one at a time with other writers, and one
  that reads, then writes, waits for another writer instead of failing
  with "database is locked". PostgreSQL was not affected (SEC-121-1).

## [0.12.0] - 2026-10-28

A minor release: a domain's hooks become typed registrations, checked when
they register, and `If-Match` is held by the unit of work that changes the
aggregate (the old ways still work, warned, until 0.13); a process imports
what it uses on first use, and keyed bodies spill to disk; tools for a
project's tests; a smaller first domain, and an image and CI for new
projects. Some changes break: `docs/upgrading.md` lists each with its fix.
No migration is added.

### Added

- `domainkit.apps.hooks` declares the rest of a domain's hooks as points
  it registers on in `ready()`, as 0.10 did for commits: `on_startup`,
  `on_shutdown`, `on_check` (readiness), `on_seed`, `on_erase_subject`,
  `on_export_subject`, `on_check_application`, and
  `on_deployment_warnings`. Only the domains that registered are called:
  a round of `/ready` checks of 22 domains, 21 without a check, takes 4
  Python calls instead of 1,736, and the domains' lifespan 315 instead of
  2,484. A domain's several hooks of a kind keep one label: its readiness
  checks run in turn, its erasures are audited as one record
  (DSGN-03; ADR 0101).
- A hook point checks a function when it registers: a hook that cannot
  take the point's arguments, or is a plain function where the point
  awaits it (or the reverse), fails `setup()`, naming the domain, the
  point, and the function, where 0.11 failed every commit or readiness
  probe that called it. `HookPoint(name, arguments=..., awaited=...)` does
  the same for a project's own points; `point.hooks(registry)` and
  `point.of(label, registry)` read a `DomainRegistry` of one's own
  (DSGN-03; ADR 0101).
- `UnitOfWork.expect(model, id, versions)`: hold an aggregate to the
  versions a client read, on the unit of work that changes it. Its
  repositories check the aggregate when they first load it, and its
  `commit` refuses before they did; it yields the `Expectation`
  (`domainkit.ddd.preconditions`), whose `checked` says whether the block
  loaded it. The resource routes use it: another unit of work a service
  opens in a checked request (an audit record written first) commits as
  it would, where 0.11 refused it until the aggregate was loaded
  (DSGN-14; ADR 0102).
- `ResourceRouter.batch_route(..., retry=Retry(...))` runs work that lost
  a race again, as `command_route(retry=)` does: without `atomic`, the
  item that lost, its reach check and `If-Match` made again; with
  `atomic`, the whole batch, in a new transaction. Once the runs are
  spent the item answers `503 database_busy`, as without `retry`.
  Batches retry only when they say so; the isolation level stays the
  unit of work's (FIN-78; ADR 0092).
- `IDEMPOTENCY.SPOOL_BYTES` (default 1 MiB, at most 1 GiB): how much of a
  keyed request's body, and of a response being kept, the idempotency
  middleware holds in memory; past it, the rest goes to a temporary file,
  unlinked from the start and closed when the request ends. With
  `MAX_REQUEST_BODY_SIZE` and `MAX_RESPONSE_BYTES` at their defaults,
  nothing reaches the disk (PERF-11; ADR 0105).
- `Cache.refresh(key, factory, ttl=...)` computes a value now and stores it
  in place of the cached one, as `get_or_set` stores it: callers are
  served the old value until it lands, so none of them misses, in any
  process sharing the cache. A computation already running for the key is
  not joined (PERF-17).
- `startdomain <name> --minimal` writes a smaller domain, in the same four
  layers: an aggregate with a name that must not be blank, commands to
  create and rename it, its table, its resource, fakes, and two tests. A
  newcomer meets 18 files and 18 names from domainkit, where the full
  domain has 21 and 36. `startaggregate`, `addcommand`, `addquery`, and
  `addevent` grow it, starting `domain/events.py` and
  `application/handlers.py` when the domain has none. The default stays
  the full domain, which the tutorial builds on; the README's quick start
  uses `--minimal` (DSGN-11; ADR 0108).
- `init` writes a `Dockerfile` (dependencies in a build stage, the code
  owned by root, run as uid 10001 with uvicorn and the limits of "Server
  limits"), a `.dockerignore` that lets in only what the application
  runs, and
  `.github/workflows/ci.yml` (ruff, `check`, migrations checked, the
  tests, and the image built), its actions pinned as domainkit's CI pins
  them. CI's build job builds and runs a new project's image with the
  wheel. `docs/deploying.md` is the checklist from a project that passes
  to one in production; it says that probes must send a `Host` of
  `ALLOWED_HOSTS`, or are answered 400 (INFRA-09; ADR 0108).
- In staging and production `check` says what it cannot check: HTTPS
  ends in front of the application, and a request's scheme comes from the
  `PROXY_SCHEME_HEADER` of `TRUSTED_PROXIES`, or from the connection
  alone, where every request counts as plain HTTP (`security.I001`,
  information: it never fails `check --deploy`) (INFRA-08).
- How-to recipes (`docs/recipes.md`), each run as written by the tests: a
  payment that runs again when it loses a race (`uow.run`, `Retry`,
  `SERIALIZABLE`, `get_many_for_update`), work that commits once per
  message (`@inbox`), replacing the JSON Web Token key (`PREVIOUS_KEYS`),
  running behind a proxy (`TRUSTED_PROXIES`, request ids), and reading
  from a replica (DOCS-05).
- `docs/from-django.md` maps what a Django or Django REST framework user
  reaches for to its name here, and its page (DOCS-12, DOCS-10).
- `domainkit.contrib.auth.testing`: `await create_user(*permissions,
  password=None, groups=(), superuser=False, **fields)` and `await
  create_group(*permissions, name=None)` store users and groups for tests
  as the application does, through `AuthUnitOfWork`, so their events are
  published (`docs/testing.md`; ADR 0107) (TEST-08).
- `client.authenticated_as(user)` and `await
  async_client.authenticated_as(user)` sign a test client in as a user
  stored already (one a test made, or a factory stored), as DRF's
  `force_authenticate` does; `await token_for(user)` returns the token.
  Until now a test could sign in only as a new user `client_for` made.
  Another provider of users implements the new protocol
  `StoredUserTokenIssuer` to take part (TEST-08).
- `TestClient.run(function, *args, **kwargs)` awaits async setup in the
  sync client's event loop, with the caller's context (TEST-08).
- A `settings` fixture in the pytest plugin, as pytest-django's:
  `settings.DEBUG = True` changes a setting, validated, until the test
  ends (TEST-08).
- `docs/testing.md` compares the plugin with pytest-django, DRF's test
  tools, Litestar's, and factory_boy: what each gives, what domainkit
  gives, and what it does not yet (TEST-08).
- `dumpdata --include-guarded` and `--operator`: a dump with guarded
  tables is recorded as `operator.dumpdata` (its tables, their row counts,
  and the SHA-256 of what was written), and in staging and production
  needs a named operator (DATA-12; ADR 0100).
- CI's `mutation (changed)` job runs, on each pull request that changes
  code, the mutants of the functions and methods it changed, and fails
  when one lives; not a required check (ADR 0106) (TEST-02, TEST-07).

### Changed

- A service that changes the aggregate an `If-Match` request names
  through another unit of work than the one the route gave it is no
  longer held to `If-Match`: the request still fails with the
  `RuntimeError` it did, but that write stands, where 0.11 refused it.
  Change aggregates through the unit of work the route passes (DSGN-14;
  ADR 0102).
- The mail and notification backends share one base for what they share:
  sending a batch, `deployable`, the memory and console backends, and
  loading the class a setting names. `BaseEmailBackend`, `SmsBackend`,
  `PushBackend`, and their memory, console, and SMTP backends keep their
  names, import paths, output, and errors (DSGN-10).
- **Breaking:** a function registered on a point of `domainkit.db.hooks`
  with the wrong arguments, or not `async`, fails `setup()`. **Fix:**
  give it the point's arguments; `docs/upgrading.md` lists them (DSGN-03).
- `import domainkit.http` loads 57 modules, not 679: its names, messaging's
  worker names, and `domainkit.__version__` are imported when first read,
  from the same paths. A served project no longer loads the ledgers, the
  brokers, or messaging's worker and dispatcher unless it uses them: the
  `init` project's `config.asgi` imports 806 modules, not 824 (PERF-15;
  ADR 0104).
- A keyed request's body is fingerprinted as it arrives when
  `Content-Length` gives its length, and a body or kept response past
  `IDEMPOTENCY.SPOOL_BYTES` is kept in a temporary file: an 8 MiB keyed
  body held 16 MiB in the middleware, and holds 1.1 MiB; 32 MiB each way
  held 96 MiB, and holds 32. Fingerprints, replays, leases and tombstones
  are as before. A body held in memory reaches the application in one
  message, as before; one from a file comes in 64 KiB parts, as a server
  sends a large body. Without a writable temporary directory the body
  stays in memory, with a warning (PERF-11; ADR 0105).
- A change of a flag or dynamic setting replaces the flags' cache entry,
  loaded again by the process that made it, instead of deleting it: with a
  Redis cache, 20 replicas reading as a change lands read the database
  once, not 20 times, and every process still sees the change at once.
  Changes that race each other are counted in the cache
  (`domainkit.flags.version`), so neither is lost (PERF-17; ADR 0033's
  amendment).
- The benchmark ladder counts the modules each rung's process holds, and
  CI gates them (`benchmarks/budgets.toml`, within 2); its `bench` job
  installs every extra, as `make install` does, so the budgets hold for
  both (PERF-15; ADR 0104).
- CI's `newest` job runs the proof of settling cut-off connections
  (`test_db_cut_off.py`, `test_sec11b_2_cut_off_session_lock.py`) against
  PostgreSQL on the newest asyncpg and SQLAlchemy, with settling on for
  releases `_PROVEN` does not name yet; the suite then says whether to
  widen `_PROVEN` (CONC-08; ADR 0048's amendment).
- **Breaking:** `dumpdata` leaves guarded tables (users and their password
  hashes, groups, permissions, content types, object grants, dynamic
  settings) out of a dump of every table, and says so on standard error,
  and refuses a guarded table named, alone or by its domain. **To keep the
  old behaviour:** `dumpdata --include-guarded` (DATA-12).
- A fixture holds a single-field value object's column (`ValueObjectType`:
  a password hash, a project's `ProductName`) as its field, not as
  `{"value": ...}`, and `loaddata` makes the object from it, so the
  object's checks apply: a raw password in place of a hash is refused.
  Fixtures written by 0.11 load as before. `PasswordHashType` is a
  `ValueObjectType`, with the same constructor and repr, so migrations
  naming it are unchanged (DATA-12).
- A change of a flag or dynamic setting replaces the flags' cache entry,
  loaded again by the process that made it, instead of deleting it: with a
  Redis cache, 20 replicas reading as a change lands read the database
  once, not 20 times, and every process still sees the change at once.
  The entry is kept under the count of changes (`domainkit.flags.version`),
  which a change moves only once the new entry is there, so changes that
  race each other are both kept (PERF-17; ADR 0033's amendments).

### Deprecated

- Overriding a hook method of `DomainConfig`: `startup`, `shutdown`,
  `check`, `seed`, `erase_subject`, `export_subject`,
  `check_application`, `deployment_warnings`, and the SQL ones 0.10
  moved (`stage`, `committed`, `stage_transaction`,
  `transaction_committed`, `migrated`). An override is still called, and
  loading the domain warns `DomainkitDeprecationWarning` once, at the
  method's line, naming the domain and the point to register on
  (`on_startup`, ...). 0.13 removes them. `databases` and `holds_table`
  stay (DSGN-03; ADR 0101).
- `domainkit.ddd.preconditions.expect_version`, which held every unit of
  work and repository of the context to the expected versions. Use
  `uow.expect(model, id, versions)`; it still works, warning
  `DomainkitDeprecationWarning`, and 0.13 removes it (DSGN-14; ADR 0102).

### Fixed

- Connections a WebSocket middleware shared by loops on several threads
  (3.14t) accepted at once took their message-counter keys from a shared
  `itertools.count` without a lock. CPython 3.14.6t gave no duplicates in
  1.6 million draws on 8 threads, but nothing documents that, and two
  connections with one key would share one count; the key is taken under
  a lock (CONC-09).
- `migrate`, `makemigrations`, and `showmigrations` printed the driver's
  traceback when a database could not be reached (174 lines for a refused
  connection), naming no database. They say it on one line, and exit
  with status 1: `Database 'default' cannot be reached at
  postgresql+asyncpg://db/app (ConnectionRefusedError: ...)`: the
  database's driver, host, port, and name, never its credentials, and the
  driver's own reason (INFRA-08).
- A user dumped by `dumpdata` could not be loaded again, even with
  `--include-guarded`: the password hash was refused. It loads back as it
  was (DATA-12).
- `loaddata --replace` recorded the counts its plan read before the load's
  transaction, so a row stored in between was recorded as added, not
  replaced. The load holds its tables' write lock (`SHARE ROW EXCLUSIVE` on
  PostgreSQL, `BEGIN IMMEDIATE` on SQLite) while it counts and writes, and
  `operator.loaddata` holds what it wrote (DATA-12).
- The weekly mutation run stopped in every shard before its first mutant:
  four tests that read domainkit's source text or the frames of its calls
  failed on mutmut's rewritten copy, and three generated projects started
  under mutmut's own variable. Those tests carry the marker
  `reads_own_source`, which mutation runs leave out, and the projects
  start without the variable (TEST-02, TEST-07).
- Tests that failed under load now pass at any load, each for the reason
  it failed: the rate limiter and the middleware read different clocks
  (`test_held_addresses_are_let_go`), a task timed out at 0.2 s while the
  test waited (`test_stopping_waits_for_every_running_delivery`), and the
  walkthroughs and the generated-code test held dozens of commands to one
  test's two minutes, now each command to its own (TEST-01, TEST-02).
- The blocking detector's nested test sessions, most of the time the
  plugin's own tests took, sleep 0.15 s where 0.25 s was, still half again
  what the detector reports (TEST-09).

### Security

- The image of a project `init` made copied in an env file kept next to
  its `Dockerfile`, such as the `production.env` its own comment ran it
  with, holding `SECRET_KEY` and the database and Redis passwords:
  `.dockerignore` kept out only `.env`. It now lets in only `manage.py`,
  `pyproject.toml`, `src/`, and `migrations/`, and keeps `.env*`, `*.env`,
  `secrets/`, and SQLite files out even there; the comment names an env
  file outside the project, and `.gitignore` lists them too. A project
  made with 0.12's earlier builds copies the new `.dockerignore` and
  `.gitignore` from a new project, and checks no image it pushed holds
  such a file (`docker run --rm <image> find /app -name '*.env*'`)
  (SEC-12c-2).
- The one line of `migrate`, `makemigrations`, and `showmigrations` for a
  database out of reach printed a password given in the URL's query
  (`?password=`, which asyncpg uses), and the end of a password whose `@`
  was not encoded. It names the driver, host, port, and database alone,
  and hides a host that holds an `@`, saying to encode it as `%40`
  (SEC-12c-1).
- **Breaking:** the test tokens (`user_token`, `token_for`, the clients'
  `authenticated` and `authenticated_as`, and so `client_for` and
  `admin_client`) are refused with `ImproperlyConfigured` unless
  `ENVIRONMENT = "test"`, as the database fixtures are. They sign a user
  in without a password, a second factor, or a login record, and in a
  deployed process `token_for` gave a full access token for any user id,
  a superuser's included, to any code that called it. **Fix:** run tests
  with test settings (`ENVIRONMENT = "test"`, which `domainkit init`'s
  `config.settings.test` has) (SEC-12a-2).
- **Breaking:** `loaddata` refuses a user whose password hash no hasher of
  `AUTH.PASSWORD_HASHERS` made, or one it would make again more strongly:
  a password kept in clear (`plaintext$...`) or a test database's
  single-iteration hash loaded into production was a login a copy of the
  table gives up at once. Unusable passwords load as before. **Fix:** load
  users where the hashers that made their hashes are configured, or give
  them unusable passwords in the fixture and reset them (SEC-12a-3).
- **Breaking:** in staging and production, `dumpdata` of a table whose
  model has fields marked `Personal` needs an operator named by
  `--operator` or `DOMAINKIT_OPERATOR`, and is recorded as
  `operator.dumpdata` with those tables (`personal_tables`), as a dump of
  guarded tables is; no `--include-guarded` is needed. It copied every
  person's data out with no one named and nothing recorded, where
  `privacy export` of one person is recorded. **Fix:** set
  `DOMAINKIT_OPERATOR` where it runs (SEC-12a-7).
- A domain hook registered with `domain=` before the domains load (at the
  top of an `apps` module), or for a label that is not installed, was
  accepted and then forgotten without a word: an erasure hook registered
  so was never called, and `privacy erase` reported success while the
  copies stayed. Such a registration now fails with `ImproperlyConfigured`;
  register in the domain's `ready()` (SEC-12a-1).
- A deprecated hook method that the domain also registered
  (`on_startup(self.startup)`) ran twice: two starts, two erasures audited
  as twice the copies, two outbox or audit rows per commit. It runs once
  now, and the warning says to register the function under a name of its
  own (SEC-12a-4).
- A subject's export kept only the last of a domain's hooks that named the
  same kind, while erasure summed them all: the export left out copies
  the erasure removed. A kind named twice now lists every hook's copies
  (SEC-12a-5).
- `If-Match` held only the first transaction of the unit of work that
  checked it: a service that read in one block and wrote in a later one
  wrote over a change another client stored in between. Each transaction
  checks the aggregate again the first time it loads it, and accepts only
  the client's versions and those the unit of work's own commits produced;
  a stale one is `412 precondition_failed` (SEC-12a-6).
- A flag or dynamic setting changed through the store could be served as
  it was before the change, by every process sharing a Redis cache, for a
  whole `FLAGS.CACHE_TTL` (30 seconds by default): a process that missed
  the entry and read the tables just before the change stored what it
  read after the change's reload, over it. A kill switch turned off stayed
  on. The entry is now kept under the count of changes, which readers
  read first and a change moves once its entry is loaded: a load that
  read before a change stores under an earlier count, which no one reads.
  A flag read costs two cache reads where it cost one (SEC-12b-1; ADR
  0033's amendment).
- A keyed response marked `Cache-Control: no-store` (new tokens, an export
  of someone's data), which is never kept, was still held, and past
  `IDEMPOTENCY.SPOOL_BYTES` written to a temporary file. Whether a
  response can be kept is now decided as it starts: one marked `no-store`
  is neither held nor written, and one that grows past
  `MAX_RESPONSE_BYTES`, or is sent by path, is let go at once
  (SEC-12b-2; ADR 0105's amendment).

## [0.11.2] - 2026-10-28

A patch release: one fix of savepoints in the SQL unit of work. Nothing a
project relies on changes. Never tagged nor published: 0.12.0 was the
first release with its fix.

### Fixed

- A failed `savepoint()` in a SQL unit of work kept the events of an
  aggregate it first loaded. Its changes were undone, but while the caller
  still held the aggregate, the session gave the same object back when it
  was loaded again after the savepoint (to record what happened instead,
  say), with those events, and the commit published them: events for
  changes that never happened. A failed savepoint now drops them, as the
  in-memory repositories did and `docs/queries.md` says.

## [0.11.1] - 2026-10-28

A patch release: one fix of reads on their own, and the contributors'
coverage command. Nothing a project relies on changes. Never tagged nor
published: 0.12.0 was the first release with its fix.

### Fixed

- A transaction begun in SQL text (`BEGIN`, `START TRANSACTION`) on a
  connection of `Reads.STATEMENTS`, which runs each statement on its own,
  outlived the read: the connection went back to the pool idle in it,
  holding its locks, and the next caller ran inside it, under `REPEATABLE
  READ` on its snapshot, missing what was written since. In an aborted
  one, the reset itself failed and the pool closed the connection. The
  reset a connection gets on its way back to the pool now rolls such a
  transaction back first, in the same round trip.
- `make cov` reported the integration run alone: `coverage combine` skips
  its own output file, `.coverage`, which `make test` wrote. `make test`
  writes `.coverage.test` now. CI's coverage job names its files apart and
  was right.
- `docs/threat-model.md` promised for 0.10 a stored lockout (ADR 0087
  decided against one), an owner's share of webhook lookups (0.10 gave
  it), and a bounded cache default (still `None`, warned of by `check`),
  and said handlers have no inbox (`@inbox`, 0.11). It says what is so, as
  of 0.11; so do the cache pages.

## [0.11.0] - 2026-10-28

A minor release: what 0.10 deprecated is removed or refused, two defaults
it announced take effect, and some changes break. `docs/upgrading.md`
lists each with its fix. Messaging and idempotency have a new table and a
new column: run `makemigrations` and `migrate` before the new version
serves requests, and `check --deploy` after upgrading.

### Added

- `ACCEPT_REQUEST_ID` (`"proxies"`, `"anyone"`, or `"never"`; default
  `"proxies"`): whose `X-Request-ID` names a request (WEB-13; ADR 0099).
- `loaddata --replace` and `--include-guarded`, and `flush
  --include-guarded`; `info={"guarded": True}` marks a project's own table
  of credentials or grants as guarded (DATA-12; ADR 0100).
- `UnitOfWork.run(work, retry=Retry(...))` runs work that lost a race with
  another transaction again, whole: PostgreSQL's serialization failures
  (`40001`) and deadlocks (`40P01`), and the errors in `retry_on`. The work
  is a function that enters the unit of work itself, never part of an
  `async with` block; what a failed run wrote (outbox messages, audit
  entries, the `Idempotency-Key`'s mark) went with its transaction, and
  events are published once, after the commit that succeeds. Waits are
  bounded and jittered (`Retry(attempts=3, backoff=0.02, max_backoff=1.0)`),
  never past the request's deadline; work that committed is never run
  again, and the last failure is raised as it was, with a note
  (`docs/databases.md`, ADR 0092) (FIN-78).
- `ResourceRouter.command_route(..., retry=Retry())` runs a command's
  service that way, with the reach check and `If-Match` made again in each
  run. Routes retry only when they say so; without it a lost race answers
  503 `database_busy`, as before (FIN-78).
- `SqlAlchemyUnitOfWork(isolation=...)`, or `isolation = Isolation.SERIALIZABLE`
  on the class: `READ_COMMITTED`, `REPEATABLE_READ`, or `SERIALIZABLE`,
  set in the transaction's `BEGIN` on PostgreSQL, with no round trip more.
  On SQLite the two stricter levels begin with `BEGIN IMMEDIATE`, so such
  units of work run one at a time. The default stays the database's own
  (FIN-78).
- `Repository.get_many_for_update(ids)` locks several rows in one
  statement, by ascending id whatever the order asked, so transfers that
  lock the same rows cannot deadlock; `nowait` and `skip_locked` as for
  one row (FIN-78).
- `UnitOfWork.lock(name, nowait=False)` holds a lock by name until the
  transaction ends, for work with no row to lock:
  `pg_advisory_xact_lock` on a stable 64-bit hash of the name
  (`domainkit.db.lock_key`) on PostgreSQL, the database's write lock on
  SQLite, and a process-wide lock in memory (FIN-78).
- `domainkit.contrib.messaging.inbox`: mark a durable handler or a task
  `@inbox`, and its database work commits once per message, however often
  the message is delivered. The run's first commit writes `(target,
  message id)` to the new `domainkit_inbox` table, in its own transaction,
  on the database it commits to; a later run of the message (a retry, a
  redelivery after a crash, RabbitMQ handing it out again) is skipped, or
  its commit refused with `AlreadyHandled`, and the message is recorded as
  done (outcome `handled`). Opt-in: handlers not marked stay at least once.
  In a chain only the last step may use it. A row lives as long as its
  message may run: workers delete it with finished messages
  (`Worker.prune_inbox`) once the message is done or cancelled, never while
  it is pending or dead, however long a rate, a broker, a paused queue, or
  an operator keeps it there; an earlier draft forgot rows after a fixed
  retention, which a rate-limited task could outlast (SEC-11b-1). The inbox
  holds no personal data. Projects with messaging run `makemigrations` and
  `migrate` for the table (FIN-80, SEC-11b-1; ADR 0094).

### Changed

- A release no longer creates the GitHub Release for its tag: the
  maintainer makes it by hand, before approving the `pypi` environment,
  and the workflow's `github-release` job failed on the one already
  there. The job and `.github/scripts/release_notes.py` are removed;
  `docs/versioning.md` says when to make the release.
- **Breaking:** `loaddata` only adds rows: a row whose primary key is
  stored refuses the fixture, before anything is written, and the dry run
  says `N already stored`. **To keep the old behaviour:** `loaddata
  --replace` (DATA-12).
- **Breaking:** `loaddata` refuses a fixture that writes a guarded table
  (users, the `AUTH.USER_TABLE`, groups, permissions and their links,
  content types, object grants, dynamic settings), and `flush` keeps the
  guarded tables, tokens, TOTP authenticators, and recovery codes
  included, with the tables they reference, listed as `kept (guarded)`.
  The object grants on the rows it deletes still go with them, so an
  object given a flushed one's id starts without them. **To keep the old
  behaviour:** `--include-guarded` on either command (DATA-12).
- **Breaking:** in staging and production, `loaddata` and `flush` need
  an operator named by `--operator` or `DOMAINKIT_OPERATOR`, beside
  `--force`; the login name is refused. **Fix:** set
  `DOMAINKIT_OPERATOR` where they run (DATA-12; ADR 0070).
- **Breaking:** a request's id is the `X-Request-ID` of a trusted proxy
  (`TRUSTED_PROXIES`, `"unix"` for a unix socket's peer), the last line
  when there are several, else a new one; a caller's own header is
  dropped. **Fix:** have the proxy set the header (nginx:
  `proxy_set_header X-Request-ID $request_id;`; HAProxy:
  `unique-id-header X-Request-ID`). **To keep the old behaviour:**
  `ACCEPT_REQUEST_ID = "anyone"` (WEB-13).
- `operator.loaddata` names each table with its rows and replaced rows,
  the SHA-256 of the fixture as read, and whether `--replace` and
  `--include-guarded` were given; `operator.flush` each table it emptied,
  with its rows, the tables it kept, and the rows of kept tables it
  deleted with their objects (`about`: object grants) (DATA-12).
- **Breaking:** with `domainkit.contrib.auth` and an attempt rate set
  (`LOGIN_RATE`, `EMAIL_RATE`, `MFA.RATE`, `MFA.ADDRESS_RATE`), staging and
  production refuse to start, and `check` fails, while
  `RATE_LIMIT_BACKEND` counts in each process (`MemoryBackend`, the
  default): it is the error `auth.E105`, which `SILENCED_CHECKS` cannot
  name, where 0.10 warned (`auth.W004`). Workers and commands still start.
  **Fix:** `RATE_LIMIT_BACKEND = "domainkit.http.ratelimit.RedisBackend"`,
  shared by every process. To keep the old behaviour, for a deployment of
  one process, set `AUTH = {"REQUIRE_SHARED_THROTTLES": False}`, which
  warns (`auth.W004`) (AUTH-09; ADR 0098).
- **Breaking:** in staging and production, while `RATE_LIMIT_BACKEND`
  cannot count (Redis down), password and code checks, and requests that
  send mail, are refused with `503 throttle_unavailable` and
  `Retry-After`, and so are the attempts the local fallback
  (`RATE_LIMIT_FALLBACK_REPLICAS`) counted in one process:
  `AUTH.THROTTLE_FAIL_CLOSED` defaults to `None`, which is `True` there and
  `False` elsewhere. Other requests are served. To keep the old behaviour,
  set `AUTH = {"THROTTLE_FAIL_CLOSED": False}` (AUTH-09; ADR 0098).
- The production settings `init` writes count requests, wrong passwords,
  and codes in Redis (`RedisBackend` on a `shared` cache), from
  `<PREFIX>REDIS_URL`, which they require; new projects depend on the
  `redis` extra (AUTH-09).
- **Breaking:** an `Idempotency-Key` whose request committed, or pinned it
  for a commit on another database, is no longer forgotten once
  `IDEMPOTENCY.TTL_SECONDS` passes. Its response is dropped, but the key is
  kept as a tombstone for `IDEMPOTENCY.TOMBSTONE_SECONDS` more (new: 7 days
  by default, at most 90), and a retry with the same key and request gets
  409 `idempotency_response_unavailable` instead of running again: it used
  to make a second payment where the first had committed. Another request
  with the key gets 422 `idempotency_key_reused`, as within the TTL. A key
  nothing committed is forgotten at the TTL, as before. The keys table has
  a new `tombstone` column: run `makemigrations` and `migrate`. The keyed
  write makes the same statements as before; without messaging, a sweep
  that is due makes one more, once a minute. ADR 0096 records the choice.
  **To keep the old behaviour:** `IDEMPOTENCY = {"TOMBSTONE_SECONDS": 0}`
  (FIN-84).
- **Breaking:** `SCOPED_CREDENTIALS` defaults to `"refuse"`: credentials
  limited to scopes, on a route that declares no rule that checks scopes,
  get `403 permission_denied` ("Credentials limited to scopes cannot call
  this route"), where 0.10 served them with a warning. Add
  `HasScope(...)`, a permission rule, or `AllowScoped()` to the route. To
  keep 0.10's behaviour, set `SCOPED_CREDENTIALS = "warn"`: such requests
  are served, with the line on the `domainkit.security` logger, and no
  longer with a `DomainkitDeprecationWarning`, as nothing is to be removed
  (AUTH-01).
- **Breaking:** `IDEMPOTENCY.ANONYMOUS` defaults to `"refuse"`: an
  `Idempotency-Key` sent with no actor and none of `CREDENTIAL_HEADERS` is
  answered 400 `idempotency_key_needs_caller`, and the request does not
  run. 0.10 scoped it to the caller's address, which every caller behind
  one NAT or proxy shares. To keep 0.10's behaviour, set `IDEMPOTENCY =
  {"ANONYMOUS": "per-address"}`. `check` no longer warns
  `idempotency.W002`, which asked deployments to choose while the default
  was the unsafe one; an `idempotency.W002` in `SILENCED_CHECKS` silences
  nothing now, and may go (DATA-09).
- **Breaking:** `ResourceRouter(crud=True)` without `writable=`, or without
  both `create=` and `update=`, is refused when the router is built, with a
  `TypeError` that says what to pass: `writable=[...]` naming the fields
  the writes take, `writable=ALL_FIELDS`, or both schemas. 0.10 made every
  plain field writable, with a warning, so a field added to the aggregate
  later was settable by any caller allowed to write. To keep 0.10's
  behaviour, pass `writable=ALL_FIELDS` (WEB-09).
- **Breaking:** a unit of work that a durable handler or task commits on
  its outbox's database renews the run's lease in the same transaction,
  and fails with `LeaseLost`, rolled back, when another worker took the
  message over because the run outlived its lease (a blocked event loop, a
  paused process, an ignored cancellation). Before, both runs committed.
  Such a run, and one that finishes after losing its lease, ends as
  `superseded` (logged, and counted in `messaging_messages_total`); the
  worker holding the message runs it. Each such commit runs one more
  statement (FIN-80; ADR 0095).

### Removed

- The access rules' old names in `domainkit.contrib.auth` and
  `domainkit.contrib.auth.access`, deprecated in 0.10: `AllowAny`,
  `BasePermission`, `HasObjectPermissions`, `HasPermissions`, `HasScope`,
  `IsAuthenticated`, `IsAuthenticatedOrReadOnly`, `IsUnscoped`,
  `ModelPermissions`, `NotAuthenticated`, `Public`, `Require`,
  `check_object_permissions`, `mark_public`, and `open_routes`, and, from
  `.access`, `AllOf`, `AnyOf`, `Not`, `Rule`, `SAFE_METHODS`,
  `MODEL_ACTIONS`, `bearer`, `public`, `scopes_of`, `routes_need_users`,
  and `unguarded_routes`. Import them from `domainkit.http.access`: an old
  import raises `ImportError`, and type checkers report it. `IsAdminUser`,
  `IsSuperuser`, `AuthenticatedUser`, `CurrentUser`, and `current_user`
  stay in `domainkit.contrib.auth` (DSGN-02).
- `AUTH.REQUIRE_ROUTE_RULES`, deprecated in 0.10: settings that still set
  it are refused when they load, naming `REQUIRE_ROUTE_RULES`, the setting
  to use instead (DSGN-02).
- `Query` from `domainkit.ddd.query`, `Selection`'s name before 0.9.2,
  deprecated in 0.10: use `domainkit.ddd.Selection`. `domainkit.ddd.Query`,
  the base of CQRS query messages, stays (DSGN-09).
- `domainkit.contrib.evidence.model`, deprecated in 0.10: import from
  `domainkit.contrib.evidence`, or its `models` (DSGN-09).

### Fixed

- A request cut off at its deadline in the middle of a statement no longer
  costs its database connection, with asyncpg outside PgBouncer: the
  connection is kept once it has settled, within 2 seconds, where it was
  closed and the next request opened another. Settling waits for asyncpg
  to finish the cancelled exchange, rolls the transaction back at once
  (its locks go with it), and clears asyncpg's and SQLAlchemy's record of
  it, so a deadline that lands while `BEGIN` is answered cannot leave the
  kept connection in a transaction nothing tracks, which would lose the
  next unit of work's write. Code that goes on after the cut gets
  `PendingRollbackError` until it rolls back, as before. Ten requests cut
  off at a 1 s deadline opened and discarded ten connections; they now
  open and discard none. A connection that does not settle in time, one
  cut off under an anyio cancel scope, and those of other drivers are
  closed, as before; with `POOL_PRE_PING = False`, the request after an
  anyio scope's cut no longer gets the connection it closed ("connection
  is closed") (CONC-08, SEC-10b-1).
- The outbox messages of a commit that failed were handed to the
  publisher, and to watchers such as the `outbox` fixture, with the next
  commit of the same unit of work, though they were never stored. A unit
  of work run again by `run` now hands on only what its last run
  committed (FIN-78).
- In memory, a failed savepoint keeps the events an aggregate it first
  loaded recorded inside it no more: they are dropped, as for aggregates
  loaded before it (FIN-78).
- A request cut off at its deadline in the middle of a statement no longer
  costs its database connection, with asyncpg outside PgBouncer: the
  connection is kept once it has settled, within 2 seconds, where it was
  closed and the next request opened another. Settling waits for asyncpg
  to finish the cancelled exchange, rolls the transaction back at once
  (its locks go with it), undoes in the same round trip what the cut
  statement may have left in the session that a rollback does not end
  (session advisory locks, cursors, temporary tables, `LISTEN`: the
  statement may have finished before the cancel arrived), and clears
  asyncpg's and SQLAlchemy's record of the transaction, so a deadline
  that lands while `BEGIN` is answered cannot leave the
  kept connection in a transaction nothing tracks, which would lose the
  next unit of work's write. Code that goes on after the cut gets
  `PendingRollbackError` until it rolls back, as before. Ten requests cut
  off at a 1 s deadline opened and discarded ten connections; they now
  open and discard none. A connection that does not settle in time, one
  cut off under an anyio cancel scope, and those of other drivers are
  closed, as before; with `POOL_PRE_PING = False`, the request after an
  anyio scope's cut no longer gets the connection it closed ("connection
  is closed") (CONC-08, SEC-10b-1).

### Security

- `loaddata` and `flush` wrote the tables behind the aggregates, the auth
  tables included. A fixture of link rows gave a user every permission,
  or a new group with them, and any row whose primary key was stored was
  replaced, with no event, version check, or audit row naming the tables;
  `flush` emptied users, tokens, authenticators, and recovery codes with
  the data, turning every second factor off. Loads now only add rows
  unless `--replace`; guarded tables (credentials, grants, second
  factors, content types, dynamic settings) are written or emptied only
  with `--include-guarded`, though a flush deletes the object grants on
  the rows it deletes, which a later object with the same id would
  otherwise inherit; staging and production need a named operator; and
  the audit row names the tables, their counts, and the fixture's
  SHA-256 (DATA-12, SEC-11a-4).
- Any caller chose its request's id with `X-Request-ID`: the id its log
  lines, error reports, audit rows, queued work, and outgoing calls
  carry. A client could take another request's id, or give one id to
  many requests. The header is now read only from trusted proxies, in
  the same bounded format (up to 128 letters, digits, `.`, `_`, `:`,
  `-`), and of several lines the last, the nearest proxy's: a proxy that
  adds its own line (HAProxy, Apache, Caddy) leaves a client's in front
  of it. A caller's own is dropped and the request gets a new id, which
  its answer returns (WEB-13, SEC-11c-1).
- JSON Web Tokens named no key, so `AUTH.JWT.SIGNING_KEY` could not be
  replaced without refusing every outstanding access token at once, and
  nothing could keep the old key to verify what it signed, for a while or
  for good. Every token now names its key in its header (`kid`: a keyed
  hash of an HMAC secret, the RFC 7638 thumbprint of a public key; neither
  shows the key), and `AUTH.JWT.PREVIOUS_KEYS` keeps up to three keys that
  signed before, each with the time it retired (`RETIRED_AT`) and its
  `ALGORITHM`: their tokens verify until `RETIRED_AT` plus
  `ACCESS_TOKEN_TTL` and `LEEWAY`, then are refused. The `kid` picks the
  key and the one algorithm checked; one that names no key held is
  refused without trying another, a token minted elsewhere with the same
  key included. Tokens without `kid`, as 0.10 issued, are checked with the
  signing key alone, so upgrading logs nobody out. Startup refuses a
  previous key that is the signing key or is listed twice (`auth.E008`),
  and one that retires more than a day ahead (`auth.E009`). Keys are
  loaded once, not from PEM for every token (AUTH-10; ADR 0097).
- Wrong passwords and codes were counted in each process by default, with
  a warning, so a deployment of N processes checked N times `LOGIN_RATE`;
  and while Redis could not count them they were let through, unless
  `AUTH.THROTTLE_FAIL_CLOSED` was set. In staging and production, attempts
  counted in each process now refuse to start (`auth.E105`), and attempts
  that cannot be counted are refused with `503 throttle_unavailable`; both
  are under **Changed**, with how to keep the old behaviour (AUTH-09; ADR
  0098).
- Live events read the principal for their rule from `scope["user"]`, so
  credentials limited to scopes were not held to the route's rules there.
  On a route anyone may open (`Public`) whose rule sends each user the
  events about them, a token limited to `shop.view_product`, which
  `current_user` refuses on that route, was streamed its user's events,
  over Server-Sent Events and WebSockets. `live_events` now reads the
  principal as `current_user` does: on a route that declares no rule that
  checks scopes, `stream` answers `403`, and `forward` and `subscribe`
  refuse the WebSocket or the subscription, audited, before any event
  (AUTH-01, SEC-11a-3).
- Behind a proxy on a unix socket served by Granian (`granian --uds`),
  `TRUSTED_PROXIES = ["unix"]` trusted nobody: Granian reports the
  socket's peer with an empty host (`("", "0")`), where uvicorn reports
  none, and only a missing peer was taken for the socket. `X-Forwarded-For`
  was never read, so every caller was the client `""`: one rate-limit key
  and one hold on refused passwords for all of them, and one anonymous
  caller spent everyone's `RATE_LIMIT` and held back everyone's logins,
  as before 0.9.1. The proxy's `X-Request-ID` was dropped too. An empty
  host is now the unix socket's peer, trusted with `"unix"`, as uvicorn's
  is; without a trusted proxy, rate limits, auth's throttles, the outgoing
  call guard and idempotency count it as an unknown address, and audit
  rows record no address for it (WEB-02, SEC-11c-2).
- With `IDEMPOTENCY.ANONYMOUS = "refuse"`, any value in one of
  `CREDENTIAL_HEADERS` named the caller of an `Idempotency-Key`, even one
  that authenticated nobody: `Authorization: Bearer null`, which
  logged-out browser applications send, or a gateway's fixed `X-API-Key`.
  Two logged-out callers behind one address shared keys, and the second
  was replayed the first's response. Once an authentication middleware
  has found no one in the request (its principal in `scope["user"]` is not
  authenticated), a credential header names no caller, and such a key is
  answered 400 `idempotency_key_needs_caller`; the cookies of
  `SESSION_COOKIES` still name one. A layer of a project's own that
  authenticates by a header names the caller by binding the actor, or by
  putting an authenticated principal in `scope["user"]` (DATA-09,
  SEC-11a-1).
- Idempotency keys were scoped to the actor whatever credentials the
  request carried, and a retry is answered before the route's rules run.
  A personal token limited to scopes that sent a key its user's login had
  used was replayed that response, on a route that refuses the token
  (`SCOPED_CREDENTIALS = "refuse"` answers it 403), or told that the key
  was taken. Credentials limited to scopes are now a caller apart, one for
  each set of scopes; a login and a refreshed token, which carry no limit,
  share the user's keys as before. Kept responses still name the user, so
  erasure and exports find them, and tombstones are scoped as their keys.
  A retry, after the upgrade, of a keyed request that such a token sent
  before it is a new request, and runs (AUTH-01, SEC-11a-2).

## [0.10.1] - 2026-10-26

The release of 0.10.0 failed before publishing (below), so 0.10.0 reached
no package index: 0.10.1 is the first published release with 0.10.0's
changes. Upgrade from 0.9.x to 0.10.1 as the 0.10.0 entries describe.

### Fixed

- A push to `main` now attests the wheel and sdist it builds. CI's
  `attest` job ran only on pushes, by a condition with no status
  function, which GitHub reads as `success() && ...`; `success()` fails
  when any job above was skipped, and `changes` is skipped on a push, so
  `attest` was skipped too, and the release of 0.10.0 refused to publish
  files nothing had attested. The condition now starts with
  `!cancelled() && !failure()`, as `build` and `sbom` do, and
  `test_ci.py` reads a skipped job anywhere above as GitHub does.

## [0.10.0] - 2026-10-26

A minor release: some changes break, and some names are deprecated, to be
removed in 0.11. `docs/upgrading.md` lists each with its fix; run `check
--deploy` after upgrading.

### Added

- `domainkit.http.access`: the access rules, for any authentication. The
  algebra (`BasePermission`, `Require`, `Public`, `AllOf`, `AnyOf`, `Not`,
  `check_object_permissions`, `mark_public`, `open_routes`), the rules that
  read only what any principal has (`IsAuthenticated`, `HasPermissions`,
  `ModelPermissions`, `HasObjectPermissions`, `HasScope`, `IsUnscoped`, ...),
  `current_user` and `CurrentUser`, and `Principal`: the protocol the rules
  read (`id`, `is_authenticated`, `is_active`, `ahas_perms`), with
  `AnonymousPrincipal` and `reads_principal` for a provider's own
  dependencies. A project whose middleware puts its own principal in
  `scope["user"]` (an OpenID Connect middleware, a gateway's header) serves
  `ResourceRouter`s, field policies, and deny by default without
  `domainkit.contrib.auth`, its tables, or content types; a principal's
  `challenge()` names the `WWW-Authenticate` of its 401. Auth's users answer
  `ahas_perms` through `AUTH.BACKENDS`, as `has_perms` did (DSGN-02; ADR 0080).
- `REQUIRE_ROUTE_RULES` (default `True`): deny by default is the core's,
  checked when the application is built and when it starts, with or
  without `domainkit.contrib.auth` (DSGN-02; ADR 0080).
- `domainkit.db.models`: which classes are installed models, their keys
  (`model_key`, `billing.invoice`), and their `Meta` options; permissions
  and generic writes name models without content types.
  `domainkit.contrib.contenttypes` keeps its names, the same objects
  (`content_type_key` is `model_key`) (DSGN-02).
- `domainkit.ddd.Sensitive`: a type whose values no derived schema shows or
  takes; `schema_for` refuses a field of such a type, as it refused auth's
  `PasswordHash`, which is one (DSGN-02).
- `domainkit.deprecation.moved`: a module `__getattr__` that keeps names
  that moved importable from their old module, warning (DSGN-02).
- `domainkit.http.responses.BuiltJSONResponse`, public: JSON bodies built of
  JSON's own values (`model_dump(mode="json")`), rendered without the check
  `JSONResponse` makes (DSGN-01).
- The core asks installed apps through protocols, never imports them:
  `OperatorRecorder` (`domainkit.contrib.audit` records operators' actions),
  `QueueDeclarer` (messaging names the queues `broker declare` creates),
  and `TokenIssuer` (auth issues `user_token`'s and the clients' tokens).
  `test_framework_layers.py` fails on any core module that imports a
  contrib app, at import, in a function, or by name: 12 did in 0.9.2
  (DSGN-02; ADR 0080).
- The `resource-read` and `resource-command` rungs of the benchmark ladder:
  a `ResourceRouter` read and a scoped command, through the template stack
  (DSGN-01).
- Body limits per route: `domainkit.http.middleware.body_limit(size)` on an
  endpoint, `body_limits=` per kind on a `ResourceRouter` (`create`,
  `update`, `command`, `batch`), and `body_limit=` on `command_route` and
  `batch_route`, from 1 byte to 1 GiB, above or below
  `MAX_REQUEST_BODY_SIZE`. `RequestBodyLimitMiddleware` applies the route's
  limit as the body arrives: a declared length over it is refused before a
  byte is read, a 20 MiB upload to a 100 kB route is read only to the limit
  and one chunk more (it was read and spooled whole, then refused), and
  middleware that reads bodies before routing meets the route's limit too.
  Without route limits, nothing changes (WEB-05).
- `ResourceRouter(crud=True, writable=[...])` names the fields the generic
  writes take; `writable=ALL_FIELDS` takes every plain one (WEB-09).
- `RedisBackend(fallback=..., replicas=...)` and
  `RATE_LIMIT_FALLBACK_REPLICAS` (default `None`, 1 to 1024): while Redis is
  down or skipped, callers are counted in each process at `RATE_LIMIT`
  divided by the replicas, by a `MemoryBackend` of at most 10,000 callers
  (`FALLBACK_KEYS`), instead of let through. Its decisions are marked not
  counted, so `AUTH.THROTTLE_FAIL_CLOSED` still refuses the attempts they
  let through (WEB-14).
- `SECURE_CONTENT_SECURITY_POLICY`, `SECURE_PERMISSIONS_POLICY`, and
  `SECURE_CROSS_ORIGIN_OPENER_POLICY`: printable ASCII on one line, at most
  4096 characters (COOP: its three values), `None` to leave a header out
  (WEB-08).
- `ACCESS_LOG_PATH` (`"template"`, or `"raw"` for the path as sent)
  (WEB-10).
- A getting-started path in five parts (`docs/tutorial.md`): a first
  resource; an aggregate with rules written by hand and the migration they
  need; users and permissions; a durable event run by the worker; and tests
  and the checks production runs. Every command and code change on the
  pages is run as written by `test_walkthroughs.py`, which now applies the
  pages' edits as a reader would (DOCS-05).
- `docs/operations.md` (processes, configuration, sizing, migrations in a
  rollout, the worker, sealing, backups and restores, what to alert on),
  `docs/runbook.md` (symptom, check, and action for each alarm the
  framework raises), `docs/security.md` (the hardening checklist, each item
  marked refused or warned by the deployment checks), and
  `docs/upgrading.md` (every breaking change and deprecation of a minor,
  with its fix; a test keeps it complete) (DOCS-04).
- A documentation site (`mkdocs.yml`, Material for MkDocs) with search, and
  an API reference generated at build time from the docstrings of exactly
  the names `docs/api.md` lists. CI's `docs-site` job builds it with every
  link and anchor checked, from a new `docs` dependency group, beside the
  tests (DOCS-03; ADR 0089).
- `compose.yaml` runs the servers of CI's integration job on a laptop, at
  the same images and ports, with throwaway certificates; a `Makefile`
  holds the commands contributors run (`make lint` is CI's lint job,
  `make integration` its integration job); `CONTRIBUTING.md`, issue forms,
  and a pull request template. `test_ci.py` keeps them equal to CI
  (INFRA-10).
- CI audits the workflows with zizmor, and scans the package with CodeQL's
  security queries (`codeql.yml`); a release makes its GitHub Release, with
  the CHANGELOG's section as notes and the files, the bill of materials,
  and their SHA-256 sums as assets; and the `newest` job runs pip-audit
  over what `pip install domainkit[...]` resolves (INFRA-11).
- `domainkit.http.routing.RouteIndex` and `index_routes`: the
  application's router tries only the routes a request's first path segment
  can reach, and those that may match any path, in order, and serves what
  trying every route serves, however the routes change after the build
  (SEC-10a-6). `get_asgi_application` installs it with
  `FLATTEN_ROUTERS`. One GET behind 10, 100, and 1,000 routes now costs 329
  calls each, where it cost 409, 1,129, and 8,329 (PERF-05; ADR 0060).
- `domainkit.utils.loops.PerLoop`: one value per event loop, kept under a
  lock and dropping closed loops, for code that serves loops on several
  threads. The shedding middleware's slots and `HttpClient`'s pools use it
  (CONC-10).
- `check` warns, in staging and production, when a network database's
  pool holds fewer than a quarter of `MAX_CONCURRENT_REQUESTS` connections:
  past about four requests per connection, requests wait for one, unseen
  by the shedding queue, up to `POOL_TIMEOUT`, then fail with 503.
  `docs/reference.md` has the sizing formula. The defaults stay: lower ones
  would refuse requests they serve (PERF-14).
- `auth_principal_cache_total` counts `coalesced` (a request served by
  another's read), `refresh`, and `refresh_failed` events (PERF-04).
- A `stress (3.14t)` CI job runs the free-threading tests 30 times on
  3.14t, each in a new random order, on every push and pull request. It is
  not required yet: on 3.14.6t some runs crash inside SQLAlchemy's compiled
  extensions when loops on threads make engines at once, at 0.9.2 too
  (CONC-12, ASYNC-R11).
- `domainkit.exceptions.DomainkitError`, the root of every exception the
  framework defines, beside the base each had: `except DomainkitError`
  catches domainkit once, and `except ValueError`, `TimeoutError`, or
  `HTTPException` still catch what they did. `domainkit.exceptions` is
  public, with `ServiceBusy`, an error below the HTTP layer that it answers
  with 503 and `Retry-After` (DSGN-06; ADR 0084).
- Typed hooks: a domain registers `on_stage`, `on_committed`,
  `on_stage_transaction`, `on_transaction_committed`, or `on_migrated`
  (`domainkit.db.hooks`) in `ready()`, typed on `SqlAlchemyUnitOfWork`, and
  only the domains that registered are called. `domainkit.apps.hooks.HookPoint`
  lets an app offer points of its own. An empty commit with every contrib
  app installed takes 226 Python calls instead of 248, and a project domain
  without hooks costs a commit nothing (268 with ten of them on 0.9.2)
  (DSGN-03; ADR 0085).
- `domainkit.checks`: every finding of `check` and startup has an id, such
  as `security.E001` (the letter is the level), and a hint where its
  message does not say how to fix it. `check --deploy`, in staging and
  production, fails on warnings too, for a deployment pipeline to gate on.
  `SILENCED_CHECKS` (at most 64 ids) silences warnings a project has
  judged; it refuses an error's id (DSGN-08, INFRA-08; ADR 0079).
- Warnings where deployed: `*` in `CORS_ALLOWED_ORIGINS`
  (`security.W006`), a network database without `POOL_SIZE`, so each
  process may open 15 connections whatever the server allows
  (`deploy.W004`), and SQLite (`deploy.W005`) (INFRA-08).
- `management.generators.Generator` and `AggregateGenerator`: the base of
  `startdomain`, `startaggregate`, `addcommand`, `addquery`, and `addevent`,
  which plan every change, then write it; a project's own generators can
  use them. What the commands write is unchanged, byte for byte (DSGN-10).
- ADRs 0084 (the exception root), 0085 (typed hooks), and 0090 (module-level
  singletons, overridden per test); 0046 records how closers are
  registered, 0079 the checks, and 0025 why the flags and webhooks admin
  APIs keep routers of their own. No decision is left without a record
  (DSGN-07, DSGN-13, DSGN-15).
- `SCOPED_CREDENTIALS`, `AllowScoped`, and `check_scopes_bounded`
  (`domainkit.http.access`): a route reached with credentials limited to
  scopes must declare a rule that checks scopes (`HasScope`, a permission
  rule, `IsUnscoped`, `AllowScoped`, or a rule with `bounds_scopes`), on
  itself or a router. It is decided once a request wherever the
  principal is first read: `Require`, `CurrentUser`, `AuthenticatedUser`,
  and `current_user`, so `Public` routes and readers of a project's own
  are held too. In 0.10 a route that declares none still serves them,
  with a `DomainkitDeprecationWarning` and a security log line;
  `SCOPED_CREDENTIALS = "refuse"` answers 403, as 0.11 will by default.
  `HasObjectPermissions` checks the scopes on the request, not only on
  each object, and `ModelPermissions` asks scoped credentials for `view`
  on `OPTIONS`. Auth's `/logout` and `/me` say `AllowScoped` (AUTH-01;
  ADR 0087).
- Refusals of known principals are audited: `auth.access`, outcome
  `denied`, with the actor, the route's method and template, and the
  rule's class, once per actor and route a minute, through
  `DenialRecorder`, which `domainkit.contrib.audit` implements. A recorder
  that fails is logged; the 403 stands (AUTH-11).
- Device proofs (`domainkit.contrib.auth.devices`): a login that works,
  second factor included, hands its client an HttpOnly cookie,
  `__Host-dk_device`, naming a device stored with the user's tokens for
  `AUTH.DEVICE_TTL` (30 days, an hour to 400), 20 at most per user.
  Logins that send it count against `LOGIN_RATE` per device and against
  the account's ceiling of proven attempts (twice `LOGIN_RATE`), not the
  account's own count or the address's, so wrong passwords from
  strangers, or from others behind the same address, no longer keep the
  user out on a client they logged in from before. Guessing an account
  stays bounded: `LOGIN_RATE` without proofs plus twice that with them,
  however many proofs one holds; a password change or reset, or logging
  out everywhere, ends every device. A client without one is counted as
  before (SEC-r1-2; ADR 0087).
- `AUTH.IDLE_TIMEOUT` (off by default; 5 minutes to 30 days): a login token
  or a browser session unused that long is refused, and a JSON Web Token
  login not refreshed that long cannot refresh; never before the timeout,
  and within a tenth of it after, since last uses are then written a tenth
  as often; planned with AUTH-08 (AUTH-08).
- `DomainConfig.erase_subject(subject, reason)` and
  `DomainConfig.export_subject(subject)`: what a domain keeps about a
  person outside its aggregates (copies in deliveries, kept responses,
  queues, a search index of your own), erased and exported by `privacy
  erase` and `privacy export` on every installed domain. The erasure hook
  answers counts by kind, recorded as `privacy.copies_erased` (anything
  but lower-case kinds and whole numbers is refused, since it would go
  into the trail); the export's answer goes under `copies` (DATA-02).
  A copy may hold others' personal data, so the export gives what it holds
  about the subject alone: a webhook body's and an outbox message's fields
  whose `Personal(of=...)` names them (a body `expose(payload=...)`
  picked is withheld), and a kept response's body only if they were its
  caller (else withheld); `domainkit.ddd.fields_about` picks
  them (SEC-10b-4).
- Webhook subscriptions can have an owner, and a self-service API lets a
  user manage its own: `domainkit.contrib.webhooks.owned.router` (mount
  it next to your users' routes) lists, creates, reads, changes, rotates,
  and deletes the authenticated user's subscriptions, and lists their
  deliveries; another owner's, or staff's, are 404. Their `owner` is the
  user's id, or what `owned_router(owner=...)` names (a tenant). An owned
  subscription receives only the events `expose(..., owner=...)` gives
  its owner, never one exposed without an owner; staff's subscriptions,
  which have none, still receive every event they want. An owner may have
  `WEBHOOKS.MAX_SUBSCRIPTIONS_PER_OWNER` (10; 1 to 1000; counted after
  the insert under a lock of the owner, so concurrent creates cannot
  pass it together: SEC-10b-6), erasing an
  owner deletes theirs, and the admin API shows each one's `owner`. The
  subscriptions table has a new `owner` column: run `makemigrations` and
  `migrate` (DATA-11).
- `IDEMPOTENCY.ANONYMOUS` (`"per-address"`, or `"refuse"`): what happens
  to an `Idempotency-Key` sent with no actor and none of the
  `CREDENTIAL_HEADERS`. Such a key can only be scoped to the client's
  address, so two callers behind one NAT or proxy share it: the second to
  send the same key and body is replayed the first's response, and a
  different body learns the key is taken. `"refuse"` answers it 400
  `idempotency_key_needs_caller` and runs nothing; the default keeps the
  behaviour of 0.9 (DATA-09). For `"refuse"`, a `Cookie` names a caller
  only if it carries one of the new `IDEMPOTENCY.SESSION_COOKIES` (none by
  default: auth's sessions set the actor), so a consent or locale cookie
  many callers send alike is refused too (SEC-10b-7).
- Retention that keeps the audit chain: `auditprune --keep-days DAYS`
  deletes the rows sealed before then (with `AUDIT.LEDGER`, below the
  newest anchored seal), never within the new `AUDIT.MIN_RETENTION`
  (default 30 days), below a checkpoint signed with the new
  `AUDIT.CHECKPOINT_KEY` (an Ed25519 key in PEM, read by `auditprune` and
  `auditverify --export` alone; the new `audit` extra installs
  cryptography) and recorded on the ledger, once the chain up to it
  verifies, and `auditverify` starts the chain from the checkpoint,
  checked with the new `AUDIT.CHECKPOINT_PUBLIC_KEY`: a pruned trail
  still verifies, and one tampered with, or a checkpoint stored to cover
  a deletion, still fails. Only a checkpoint signed for pruning covers a
  gap (an export's head checkpoint says `"kind": "export"`), one that
  follows the checkpoint before it, made `MIN_RETENTION` after its seal
  and, with a ledger, recorded there and its seal anchored that long
  before (SEC-10b-2, SEC-10b-3). On PostgreSQL it runs as the tables' owner
  (`MIGRATION_URL`), the `protect()` triggers off for one batch of 1,000
  at a time. `auditverify --export FILE` writes signed checkpoints of
  every trail that verifies, and `--check-export FILE --public-key PEM`
  checks such a file offline, with the public key alone. The checkpoint
  and export formats are fixed by ADR 0082. The new
  `domainkit_audit_checkpoints` table needs `makemigrations` and
  `migrate` (N6, N4, DATA-05; ADR 0082).
- `domainkit.ledger.trust`: the state an immudb ledger last proved to a
  client (`TrustedState`), kept in a `StateStore` (`use_states` registers
  one; `MemoryStateStore`), and `LedgerRolledBack`, also exported by
  `domainkit.ledger`. With `domainkit.contrib.audit` installed, ledgers
  keep it in `AUDIT.DATABASE` (`domainkit_ledger_states`: run
  `makemigrations` and `migrate`); staging and production warn when
  evidence is installed without audit (DATA-05). Replicas share it: the
  readiness probe reads it again, and a save is a compare-and-set
  (`StateStore.save(..., expected=...)`) over the state the ledger last
  read or saved there; a later one another replica saved is proven to lie
  on one chain with its own first, so a replica writing on a rolled-back
  or forked server is refused instead of saving the fork (SEC-10b-5).
  The `immudb` extra now declares `protobuf` (from 5.27.0, the first
  that imports on Python 3.13 without a warning), which reading the
  server's state imports.

### Changed

- **Breaking:** the audit trail's baseline refuses by default, as 0.9
  announced: `AUDIT.REQUIRE_BASELINE` is `True`, so with
  `domainkit.contrib.audit` installed staging and production refuse to
  start without a ledger, a namespace, a sealing schedule, and the
  `protect()` triggers, and `check` fails. Each missing part is an error
  (`audit.E001` to `audit.E005`) that `SILENCED_CHECKS` cannot name; in
  0.10's first merge they were warnings it could silence. To keep the old
  behaviour, set `AUDIT = {"REQUIRE_BASELINE": False}` (DATA-04,
  SEC-10b-8).
- **Breaking:** with `domainkit.contrib.idempotency` installed, staging and
  production refuse to start when requests have no deadline (no
  `REQUEST_TIMEOUT`, or no `DeadlineMiddleware`), as 0.9.1 announced;
  `check` fails with `idempotency.E002`, which `SILENCED_CHECKS` cannot
  name. Workers and commands still start. To keep the old behaviour, set
  `IDEMPOTENCY = {"REQUIRE_DEADLINE": False}`, which warns
  (`idempotency.W001`) (SEC-r2-4, SEC-10b-8).
- **Breaking:** projects without `domainkit.contrib.auth` now have deny by
  default: a route that declares no rule (`Require`, `CurrentUser`, a
  `reads_principal` dependency, or `Public`) is listed by `check`, and
  staging and production refuse to start, as they did with auth. To keep
  the old behaviour, set `REQUIRE_ROUTE_RULES = False` (DSGN-02).
- `domainkit.resources.routing` is a package: the `ResourceRouter` facade,
  its constructor and every `*_route` signature unchanged, over one class
  per kind of route (`listing`, `reading`, `commands`, `batching`,
  `queries`, `crud`) that answers from a frozen, typed `RouteContext`
  instead of a dict of values; `reach` and `presenting` hold what they
  share. Answers, headers, error bodies, and OpenAPI documents are the same
  (DSGN-01; ADR 0025).
- A command or a query on one aggregate whose resource has a scope or a
  parent checks the aggregate and runs the service's first `async with uow:`
  block in the same transaction (a later block gets one of its own, and
  every exit rolls back what its block did not commit, SEC-10a-2): one
  transaction and one
  connection instead of two, and the service finds the aggregate the check
  read (`resource-command`: 4,546 calls and 2/2/2/2 round trips, now 3,766
  and 1/1/1/1). With a rule that looks at the aggregate, the check keeps a
  transaction of its own, closed before the rule runs (DSGN-01).
- A rule's `has_permission` and `has_object_permission` take the principal
  typed `Any`, so rules written for auth's `AnyUser` keep their annotation;
  the core's own rules read a `Principal` (DSGN-02).
- **Breaking:** `API_DOCS` defaults to `None`, which follows `DEBUG`: a
  deployment (`DEBUG = False`) no longer serves `/docs`, `/redoc`, or
  `/openapi.json`. To keep them, set `API_DOCS = True` (the project
  template's production settings read `API_DOCS` from the environment)
  (WEB-08; ADR 0086).
- **Breaking:** every response that sets none gets `Content-Security-Policy:
  default-src 'none'; frame-ancestors 'none'`, a `Permissions-Policy` that
  turns powerful browser features off, and `Cross-Origin-Opener-Policy:
  same-origin`. A route that answers HTML a browser should run sets its own
  policy, or the project sets `SECURE_CONTENT_SECURITY_POLICY = None` to
  keep the old headers (WEB-08; ADR 0086).
- `/docs` and `/redoc` load Swagger UI 5.33.1 and ReDoc 2.5.4 from copies
  in the package (`/docs/assets/`, `domainkit.http.apidocs`), not from
  jsdelivr, Google Fonts, and Redocly's CDN, under page policies that allow
  scripts from the origin only and no inline script. In headless Chromium,
  `/docs` renders and runs "Try it out" with no violation; ReDoc renders
  and searches, and only its footer's Redocly logo is refused. The wheel
  grows from 1.01 MB to 1.82 MB (2.9 MB of files installed) (WEB-08;
  ADR 0086).
- **Breaking:** the access log, the request middleware's error lines, error
  reports, and the request context show the matched route's template
  (`/accounts/{account_id}`), or `unmatched`, instead of the path as sent,
  so ids, tokens, and emails in paths stay out of logs. Problem details'
  `instance` still names the path as sent. To keep the old lines, set
  `ACCESS_LOG_PATH = "raw"`. Binding the context costs fewer calls than
  before: the default stack makes 591 calls a request instead of 598
  (WEB-10; ADR 0086).
- The guard's resolver stays on its threads, measured against the loop's
  `getaddrinfo` and aiodns (c-ares) with a DNS server that never answers:
  with 16 lookups hung by one owner, the guard held 4 threads (the owner's
  share) and another owner's lookup succeeded in 0.5 ms; the loop's
  resolver took all 8 threads of the default executor and the other
  lookup failed after 5 s; aiodns held none, but answered in 164 to 293 µs
  where the threads answered in 116 to 148 µs, and needs a compiled
  dependency (WEB-04).
- The pre-commit hooks run CI's lint commands as CI does: `ruff check`
  without `--fix`, `ruff format --check`, and `poetry check --lock`; they
  report, and `make fix` fixes. The remote hooks are pinned to commits
  (INFRA-10).
- Tests that passed as long as nothing raised now assert what they
  promise, and property tests in CI print the blob that replays a failing
  example (TEST-06).
- **Breaking:** `BackgroundHandler` formats a record's exception on the
  caller, into `exc_text`, as the standard library's `QueueHandler` does,
  and the queued copy keeps no `exc_info`: a traceback in the queue kept
  the frames that raised, and their requests, alive until the thread wrote
  it (2,000 queued errors kept 103 MB, now 1.7 MB). Every formatter writes
  the same text. A handler that needs the exception object rather than its
  text: attach it to the logger itself, not behind the queue; error
  trackers take exceptions from `ERROR_REPORTERS`, as before (CONC-04; ADR
  0051).
- A kept principal builds the request's groups and permissions when the
  request first reads them, as new objects of its own, and `has_perm`,
  `get_all_permissions`, and the rules answer from permission keys worked
  out once per principal until then: a user with 220 permissions costs a
  `ModelPermissions` request 12 µs, where building them all cost 2,580.
  `inspect(request.user).unloaded` lists `groups` and `user_permissions`
  until they are read (PERF-03; ADR 0059).
- Requests of one credential that miss the principal cache at once read it
  once (ten credentials with twenty requests each: 400 `SELECT`s, now 20),
  and in the last fifth of the `TTL` one request reads a kept principal
  again while the others are served it, never past the `TTL`; a
  revocation committed before a request arrived is never hidden from it by
  an older read; with `STAMPS`, a request joining another's read first
  checks the shared stamps, so one stamped by another process is not
  either (PERF-04, SEC-10a-1; ADR 0058).
- `HttpClient` builds its TLS context on a thread the first time a loop
  calls, instead of on the loop: the first call held it 20 to 39 ms, now 6
  to 8 (CONC-06).
- auth imports `domainkit.contrib.mail` where it checks an address or sends
  mail, not when it is imported: a process that serves the template loads
  11 modules and 1 MB fewer (PERF-15).
- The suite runs on every core with pytest-xdist (`pytest -n auto --dist
  worksteal`), now in the dev group, locally and in CI's test,
  integration, newest and oldest jobs; a plain `pytest` still works. On
  four cores the whole suite takes 2 to 2.5 minutes on SQLite and 4.5 to
  5.5 against PostgreSQL, from 8 and 14.5 in one process (without
  coverage); coverage still combines across workers. Four places assumed one process: Granian's test
  took a port found free and closed again, which another worker could
  take first, and now serves on a unix socket of its own; the SMTP refusal
  test reused a closed port, and now holds a bound one that never listens;
  the nested pytest sessions of the plugin's tests named their databases
  after the outer worker (`test_x_gw1`), and no longer inherit it; and the
  OpenTelemetry tests now name a provider installed before theirs instead
  of failing on an empty exporter. Tests that change `TZ` share one
  fixture that always puts it back (TEST-04).
- `auth_project`, `api` and `identity`, the suite's project fixtures, no
  longer generate and apply their revisions in every test: each settings
  shape is migrated once per run (and worker) into a template, and every
  test gets a copy of it, `CREATE DATABASE ... TEMPLATE` on PostgreSQL and
  a copy of the file on SQLite, still a database of its own that starts
  from what `migrate` left. The 621 tests of the `test_auth*` files take
  75 seconds instead of 158 on SQLite, and 165 instead of 294 on
  PostgreSQL. Generating the revisions once and migrating per test took
  111 and 208; restoring the plugin's snapshot into one shared database
  per shape took 83 on SQLite and failed on PostgreSQL after 350 tests,
  out of connections: dropping each test's database `WITH (FORCE)` is
  what ends the connections a test leaves open. `test_conftest.py` checks
  that a test's rows and ids are gone in the next (TEST-03).
- A release no longer runs the CI workflow again on the tagged commit: it
  finds the CI run of that commit's push to `main`, waits for it, requires
  it green, and publishes the `dist` and `sbom` it built (kept 90 days);
  only pip-audit and gitleaks run again. That run attests the files it
  built (its new `attest` job, on pushes only), so their provenance still
  names the run that built them, and the release checks both
  attestations of each file before publishing. Pushes to `main`
  are never cancelled, so each commit keeps its run (INFRA-06; ADR 0007,
  amended).
- A pull request that changes only `docs/**` and the Markdown files at the
  top of the repository skips the suite, the integration, benchmark,
  build and dependency-range jobs: the new `changes` job decides, and the
  new `docs` job runs the four test modules that read the docs. A file
  moved or copied into `docs/` counts by both its paths, with git's
  rename detection off, so moving code there still runs the suite. Both
  are required checks; the skipped jobs still report, and the test matrix
  skips its steps, since a matrix skipped whole would report under its
  unexpanded name and leave `test (3.13)` pending (INFRA-06).
- Staging and production report every breach of the deployment baseline
  at once, each with its id, instead of the first: settings with five
  breaches are refused once, naming all five. AUTH's refusals are reported
  together the same way, and `check` lists the application's problems,
  the layer rules, and the migration heads in one report, where the
  build's refusal used to end it. What is refused is unchanged; messages
  start with the check's id (DSGN-08, INFRA-08).
- `check` prints each warning with its id (`Warning: security.W001: ...`)
  and counts the silenced ones; `setup()` names each missing requirement
  as `apps.E001` under one heading (DSGN-08).
- `PasswordChecksBusy` is a `ServiceBusy`, no longer an `HTTPException`:
  the hashers no longer raise HTTP errors, and the HTTP layer answers it
  with the same 503, body, and `Retry-After`. Code that caught it as an
  `HTTPException` catches it by name (DSGN-06).
- The contrib apps join commits and migrations through the typed hooks
  instead of overriding `DomainConfig.stage`, `committed`,
  `stage_transaction`, `transaction_committed`, and `migrated`; those
  methods still work in a project's own configurations (DSGN-03).
- **Breaking:** a login from a browser ends the session its cookie held,
  whoever logs in: the browser replaces the cookie, so a copy of the old
  one used to work on, unseen, for 14 days. To keep it, set
  `AUTH.COOKIE.END_PREVIOUS_SESSION = False` (AUTH-05).
- **Breaking:** a user holds at most `AUTH.MAX_LOGINS` (100) logins at once:
  login tokens, browser sessions, and JSON Web Token logins. A new one past
  it ends the oldest, where logins used to pile up, a row each for 14 days.
  Personal tokens neither count nor end. To keep the old behaviour, set
  `MAX_LOGINS` to 10,000 (AUTH-08).
- **Breaking:** login responses (`/login`, `/session`) set the device-proof
  cookie, and a client that sends it is no longer held back by its
  address's count. To keep the old behaviour, set `AUTH.DEVICE_TTL = None`
  (SEC-r1-2).
- A wrong password against an outdated hash takes as long as a right one:
  a hash of another hasher costs a hash with the preferred one, as a right
  password is hashed again, and a preferred hasher without
  `harden_runtime` (Argon2, scrypt) does the same for its own older hashes.
  With PBKDF2 preferred, a wrong password used to answer in 0.006 s against
  a migrated `pbkdf2_sha1` hash and in 0.56 s against a current one, so
  login times told which accounts carry weak hashes (AUTH-07).
- Argon2 hashes of another variant (`argon2i`, `argon2d`), version, or
  length, or with a salt of fewer than 128 bits, are hashed again as
  `argon2id` at the next login; costs alone used to decide (AUTH-07).
- Last uses of tokens are written a tenth of `AUTH.IDLE_TIMEOUT` apart when
  that is shorter than 5 minutes; principals carry a token's name and
  creation time, two more columns of the read that finds a credential
  (AUTH-08).
- **Breaking:** an immudb ledger whose state is behind the one a client
  last verified (rolled back to an older copy) is refused with
  `LedgerRolledBack`, and one with another digest at the same transaction
  (forked) with `LedgerTampered`, by every call and by `/ready`, after
  reconnects and restarts too. Until now each client kept the trusted
  state itself and lost it on every reconnect, restart, and in the
  readiness probe, whose `currentState` call made the server's
  unverified state the trusted one: each new client trusted whatever the
  server showed it. Both clients of a ledger now verify against one state,
  saved at each advance; the probe checks the server's signed state
  without trusting it. To use a ledger restored from a backup on purpose,
  delete its row from `domainkit_ledger_states` (DATA-05; ADR 0011
  amended).
- Evidence is `intact` by a verified read of its key's latest revision,
  and `ImmudbLedger.revision_count` is that revision's number, instead of
  the SDK's `history`, which nothing verifies: a server could answer one
  revision for a key written twice. A key written once is read once
  (DATA-05).
- The audit rows of `privacy export` carry `copies`, the domains whose
  copies the export holds (DATA-02).

### Deprecated

- The rule names of `domainkit.contrib.auth` and
  `domainkit.contrib.auth.access` that moved to `domainkit.http.access`:
  `AllowAny`, `BasePermission`, `HasObjectPermissions`, `HasPermissions`,
  `HasScope`, `IsAuthenticated`, `IsAuthenticatedOrReadOnly`, `IsUnscoped`,
  `ModelPermissions`, `NotAuthenticated`, `Public`, `Require`,
  `check_object_permissions`, `mark_public`, and `open_routes` (and, from
  `.access` only, `AllOf`, `AnyOf`, `Not`, `Rule`, `SAFE_METHODS`,
  `MODEL_ACTIONS`, `scopes_of`, ...). They still import, the same objects,
  with a `DomainkitDeprecationWarning` naming the new place, and are removed
  in 0.11. `IsAdminUser`, `IsSuperuser`, `AuthenticatedUser`, `CurrentUser`,
  and `current_user` stay in auth (DSGN-02).
- `AUTH.REQUIRE_ROUTE_RULES`: set `REQUIRE_ROUTE_RULES`. `False` still
  turns the check off, with a warning, until 0.11 (DSGN-02).
- `ResourceRouter(crud=True)` without `writable=`, or without both
  `create=` and `update=`: every plain field of the aggregate is writable,
  so a field added later is settable by any caller allowed to write. It
  still works, with a `DomainkitDeprecationWarning`, and is refused in
  0.11; name the fields with `writable=[...]`, or `writable=ALL_FIELDS` to
  keep every one (WEB-09).
- `Query` from `domainkit.ddd.query`, `Selection`'s name before 0.9.2: use
  `domainkit.ddd.Selection`. It still works, the same class, with a
  `DomainkitDeprecationWarning`, and is removed in 0.11. The domain
  template's tests use `Selection` (DSGN-09).
- Credentials limited to scopes on a route that declares no rule that
  checks scopes: served in 0.10 with a `DomainkitDeprecationWarning`
  naming the route, refused in 0.11. Add `HasScope(...)`, a permission
  rule, or `AllowScoped()` to the route, or set
  `SCOPED_CREDENTIALS = "refuse"` now (AUTH-01).
- `IDEMPOTENCY.ANONYMOUS` left unset, so `"per-address"`: 0.11 defaults
  to `"refuse"`. Staging and production warn (`idempotency.W002`, which
  names the leak: anonymous callers behind one address share keys) until
  it is set: `"per-address"` keeps today's behaviour, `"refuse"` takes
  0.11's now. Flipping the default in 0.10 made every anonymous keyed
  flow a 400 (63 failures and 8 errors in the 1,306 idempotency tests),
  service-to-service calls behind a gateway or mTLS among them (DATA-09).
- `domainkit.contrib.evidence.model`, the old name of the evidence models
  module, warns with `DomainkitDeprecationWarning` for each name taken from
  it; import them from `domainkit.contrib.evidence` (or its `models`).
  Removed in 0.11 (DSGN-09).

### Removed

- `request.user.password`, deprecated in 0.9.0 and due in 0.10: a request's
  user holds no password hash, and the statement that reads it no longer
  selects one, only whether it is usable (`has_usable_password()` works).
  Reading it raises `AttributeError`, naming `password_holds` and
  `uow.users.password_hash` (ADR 0059).

### Fixed

- `assert_num_queries` and `assert_max_queries` no longer fail a statement
  that another thread runs as a block starts or ends ("deque mutated
  during iteration"): each block added and removed its own listener on
  SQLAlchemy's `Engine` class, whose lists SQLAlchemy reads without a
  lock. One listener now stays, put on when `domainkit.testing` is
  imported, before any test starts a thread, and blocks only come and go
  from the list it reads. Threads running
  statements while blocks came and went failed 3 runs of 3 before, and
  none after. The suite's own counters do the same
  (`domainkit_tests/engine_events.py`) (TEST-04).
- A messaging worker stopped just as it took a slot of its budget stops at
  once, instead of after waiting `POLL_INTERVAL`: it cleared its wake-up
  after taking the slot, wiping the one the stop had set, and waited a
  whole poll before seeing the stop. Every shutdown that landed there took
  up to `POLL_INTERVAL` longer (the 0.9.3 release's CI timed out on it).
  Neither the worker's poll loop nor the brokered relay's waits for a poll
  once stopped.

### Security

- `privacy erase` reaches the copies three apps keep. Until now each kept
  the person's data after an erasure: up to 30 days in webhook delivery
  bodies, readable by staff and resent by `replay`; 24 hours in responses
  kept for `Idempotency-Key` retries; for good in dead outbox messages.
  Webhooks now blank the body of every delivery about the subject (by
  the `Personal` markers of its event), cancel the pending ones, and
  `replay` skips them; idempotency drops the responses kept for the
  subject's own requests and for requests that committed an event about
  them, keeping the key, so a retry gets 409
  `idempotency_response_unavailable` and never runs again; messaging
  blanks dead messages about the subject (by the markers of their event,
  or of their task's parameters), so `messages --retry` refuses them, and
  counts the pending ones, which run as planned: the erasure logs them,
  to be erased again once they have run. `docs/privacy.md` lists what
  erasure reaches at once and what only expires. The webhook deliveries
  and idempotency keys tables have a new `subjects` column: run
  `makemigrations` and `migrate` (DATA-02).
- An owned webhook subscription's deliveries look host names up as its
  owner's (`webhook-owner:<owner>`), so all of one owner's subscriptions
  share one quarter of the guard's lookup threads. Until now the share was
  per subscription, and whoever could make eight subscriptions to hosts
  whose DNS never answers held all 16 threads for a first round of
  lookups; now eight of one owner's hold 4 (WEB-04, DATA-11).
- A request that ran past its deadline was logged with the path it was
  sent to, and so were the debug toolbar's likely N+1 queries: a token in
  a path reached the logs that 0.10 keeps paths out of. Both now show the
  route's template, as the access log does, or the path as sent with
  `ACCESS_LOG_PATH = "raw"` (WEB-10).
- While Redis was down, the rate limit's fallback forgot its
  longest-unseen caller once 10,000 others had come, so a flood of other
  keys gave a throttled one its full quota back. It now never forgets a
  caller who still owes requests, and refuses new callers while every
  place holds one (`MemoryBackend(full="refuse")`; the default backend
  keeps forgetting the oldest) (WEB-14).
- A body read before routing (`IdempotencyMiddleware`) to a route of a
  mounted application, or of a router kept included, was held to
  `MAX_REQUEST_BODY_SIZE` instead of the route's own limit. The route is
  now matched into mounts and routers; where none of a mount's routes can
  be told yet, its strictest limit holds (WEB-05).
- `SECURE_REFERRER_POLICY` took any text, line breaks included, and sent
  it as a header; it now takes `Referrer-Policy`'s own policies. The
  origins, methods, and header names of `CORS_*` are checked too: an
  origin is a scheme and host, a method or header name an HTTP token
  (WEB-08).

## [0.9.3] - 2026-10-26

The release of 0.9.2 failed before publishing (below), so 0.9.2 reached no
package index: 0.9.3 is the first published release with 0.9.2's changes.
Upgrade from 0.9.1 to 0.9.3 as the 0.9.2 entries describe.

### Fixed

- The weekly mutation run failed in every shard before testing a mutant:
  mutmut runs the suite in a copy of the repository, and the docs and API
  tests 0.9.2 added read `README.md`, `CHANGELOG.md`, `SECURITY.md` and
  `renovate.json`, and follow the README's link to `LICENSE`, which the
  copy left out. They are copied now, and `test_ci.py` fails when a test
  reads a file, or a page links to one, that the copy lacks (INFRA-01).
- A release could not publish: CI wrote its bill of materials with
  `--output-reproducible`, which leaves out the `serialNumber` that
  `actions/attest` requires of a CycloneDX document, so the release's
  attestation of it failed and `v0.9.2` reached no package index. The
  bill of materials now has its serial number (FIN-85).

## [0.9.2] - 2026-10-26

### Added

- CI writes a CycloneDX bill of materials for the wheel it builds (the
  `sbom` job): the wheel, and every package the lock resolves for it with
  all its extras, without the dev group. A release attests it with the
  wheel, and attests SLSA build provenance for the wheel and the sdist,
  through GitHub (`gh attestation verify`), before publishing (FIN-85).
- CI runs Semgrep's Python and OWASP Top 10 rules over `src` and the
  workflows on every push and pull request, and weekly (the `semgrep`
  job); the five findings of today were reviewed and each carries a
  `nosemgrep` comment and its reason (FIN-85).
- A `newest` CI job installs the wheel with the newest releases the
  dependency ranges allow, instead of the lock's, and runs the suite, on
  pull requests and weekly; it is not required for a merge or a release.
  It found that httpx2 2.16 broke a test of the macOS and Windows trust
  stores, which now holds on both. An `oldest` job does the same with
  every dependency and extra at the floor of its range, so the floors are
  tested too; it found that the `immudb` extra's new grpcio floor,
  1.62.1, cannot install on Python 3.13 (no wheel, and its source build
  fails), and the floor is now 1.66.2 (INFRA-07; ADR 0075).
- `.github/rulesets/` holds the branch and tag rulesets to import into
  GitHub, and `docs/versioning.md` says how: `main` only through pull
  requests that pass every check, with admins able to bypass only while
  merging one; release tags created by admins and never moved or deleted.
  `test (3.14t)`, `bench`, `sbom` and `semgrep` join the required checks,
  and `test_ci.py` checks that the list is every job a pull request
  runs but `newest` and `oldest` (INFRA-02).
- `ARCHITECTURE` extends the layer rules `check` enforces, and only
  extends them: `DOMAIN_ALLOWED` (packages a domain layer may import, such
  as a shared kernel), `FORBIDDEN_LIBRARIES` and `FORBIDDEN_LAYERS` by
  layer, `EXTRA_LAYERS` (layers of the project's own), and
  `PUBLIC_SURFACE`. Every layer named must be known, the domain layer stays
  an allowlist, and each list is bounded. Empty by default: the rules are
  today's. `check_domain` and `check_domains` take `rules=`
  (`domainkit.architecture.LayerRules`) and otherwise apply the settings'
  (DSGN-12; ADR 0003).
- `DomainConfig.requires` lists the domain packages a domain cannot work
  without, as names or `domainkit.apps.Requirement(name, reason)`;
  `setup()` refuses a missing one before any domain's `ready()` runs, with
  one error naming every one missing. Every contrib app declares it
  (DSGN-04; ADR 0077).
- `docs/api.md`, the public API by module, one line a name: every name in
  an `__all__`, and only those. `docs/versioning.md` now calls exactly these
  public. Modules whose names the pages use got an `__all__`: the
  middleware, `domainkit.http.application`, `.ratelimit`, `.sse`,
  `.uploads`, `.versioning`, `domainkit.clock`, `.deadlines`, `.tasks`,
  `.log`, `.lifecycle`, `.signing`, `.encryption`, the contrib apps'
  routers, backends, and hashers: 66 modules in all; `domainkit.conf` adds
  `Env`, and `domainkit` itself `setup`. A test keeps the page and the code
  in step, and fails when a page tells users to import a name not listed
  (DSGN-05; ADR 0076).
- `domainkit.ddd.Selection`: the aggregate query of `filter` and `first`,
  so far `domainkit.ddd.query.Query`, a name that still works and the same
  class. It no longer shares its name with the CQRS message
  `domainkit.ddd.Query`. `docs/queries.md` uses the new name (DSGN-09).
- `docs/tutorial.md`: from `pip install` to an authenticated resource with
  one aggregate, created, changed, and refused by its rules over HTTP. Its
  commands, and the README quick start's, are run as written by the tests
  (`test_walkthroughs.py`): every command up to `runserver` in a new
  directory, then every `curl` line against the generated application
  (DOCS-05).
- `python -m domainkit` runs the `domainkit` program, for an interpreter
  whose scripts are not on the `PATH`; it answered "No module named
  domainkit.__main__" (DOCS-06).
- `docs/audit/0.9.0.md` gives every review id the CHANGELOG cites, such as
  `(FIN-77)` or `(R22)`, a title and a status; the preamble links it. Open
  security findings are listed by id and severity only (DOCS-11).
- `docs/threat-model.md`, a first draft: what a service protects, its
  trust boundaries, the threats at each and what domainkit does about
  them, the risks left for 0.10, and what a project must do itself
  (FIN-85, DOCS-04).
- `docs/versioning.md` drafts which releases get security fixes and for
  how long, for the owner to confirm; until then `SECURITY.md`'s "latest
  minor only" holds (FIN-85).
- ADRs 0078 (events delivered in process after commit, or durably through
  the outbox) and 0079 (every setting validated at startup by a model),
  for decisions taken in 0.1.0; the ADR index lists those still without a
  record (DSGN-15).

- `MESSAGING.POLL_INTERVAL_IDLE` (`None`, or `POLL_INTERVAL` to an hour):
  a worker or relay whose listener hears commits (PostgreSQL, `NOTIFY`)
  doubles its wait after each poll that finds nothing, up to this, and
  starts again from `POLL_INTERVAL` on work or a commit. With `30`, an
  idle worker claims once every 30 seconds instead of every second (7
  claims instead of 61 in its first idle minute). What no commit
  announces (a retry, a delay, an expired lock, a lost notification)
  waits up to this long; without a listener every wait is
  `POLL_INTERVAL`, as it is by default (PERF-08; ADR 0043).
- `domainkit.log.log_enabled(logger, level, msg, *args, extra=...)`:
  `logger.log` for a caller that has already asked `isEnabledFor`, making
  the same record with less work. `DomainRegistry.generation` counts the
  changes `populate` and `clear` make, for caches of what the installed
  domains decide. `domainkit.contrib.idempotency.statements` holds the
  keys' statements, built once (PERF-01, PERF-12, PERF-18).

### Changed

- Dependency ranges reach the next major version: FastAPI, uvicorn,
  asyncpg, aiosqlite, prometheus-client, python-multipart and uvloop
  `<1.0.0`, immudb-py `<2.0.0`, and Granian `<3.0.0`, instead of one minor
  or an exact version (`granian ==2.8.4`, `uvloop ==0.23.0`). Floors stay;
  SQLAlchemy stays `<2.2`. The suite and the benchmark ladder pass with
  FastAPI 0.162.0 and Granian 2.8.5; projects may now take upstream fixes
  without waiting for domainkit (INFRA-07; ADR 0075, which supersedes ADR
  0065's FastAPI cap).
- Renovate widens the ranges in `[project]` instead of moving them (its
  rule named dependency types the poetry manager never uses), updates the
  images CI starts with `docker run` and the tools it installs, now
  pinned and visible to it, and leaves the runners alone (INFRA-03).
- `test_ci.py` reads the workflows as YAML (PyYAML, in the dev group)
  instead of matching one layout with regular expressions, and checks
  more: which jobs each event starts, the concurrency groups, the
  rulesets, actions pinned to commits, write permissions, and attested
  releases (INFRA-12).
- Shutdown closers come from one table: the framework's own kinds are
  declared in it with their phase and step, next to the closers
  `lifecycle.register` adds, and the new `lifecycle.closers(phase)` lists
  what a phase closes, in the steps it runs them. Order, shares, and
  behaviour are unchanged; `register` stays the way to add one (DSGN-13).
- The contrib apps' checks for the apps they need moved from each app's
  `ready()` to their `requires`, so they run before any app is wired. The
  messages keep their form, except privacy's, which now reads
  "domainkit.contrib.privacy needs 'domainkit.contrib.audit' in
  INSTALLED_DOMAINS: it records every operation in the audit trail."
  A test fails on any new import of another app's internal modules, or of
  the core into one; the 30 that exist are listed for 0.10 (DSGN-04).
- `domainkit.contrib.evidence.model` is now `models`, as in every other
  app; the old module re-exports the same names (DSGN-09).
- `startdomain`'s next steps end with a login and a first `curl` of the
  new resource, at `/api/v1/<name>/<plural>`, and the README quick start
  creates its superuser, logs in, and lists the invoices. The password is
  typed at a `read -s` prompt and sent to `curl` on its standard input, so
  it is in no command line and no shell history (DOCS-02).
- Each ADR's status names what amended it (a later record, dated sections
  at its end, or earlier corrections in place), the index is in order and
  repeats each status, and the rule for amending is written down: append a
  dated section, or supersede with a new record (DOCS-08).
- The settings tables state every limit their models enforce, and
  `test_docs.py` checks each row's default and limits against the models,
  not only that the name is on the page; mail.md's tables are headed
  `MAIL` and `NOTIFICATIONS` (DOCS-09).
- `test_docs.py` checks every relative link and anchor in `docs/`, the
  README, `SECURITY.md`, and the CHANGELOG, and the middleware table's
  order against the template's and `DEFAULT_MIDDLEWARE` (DOCS-07).

- The outbox has a new index for its cleanup, on `finished_at` of done and
  cancelled messages: run `makemigrations` and `migrate` in projects that
  install messaging. The revision builds it in the migration's
  transaction, which blocks writes to the outbox while it runs (about
  half a second per million rows); `docs/contrib.md` shows the revision
  that builds it `CONCURRENTLY` instead, for large outboxes. A cleanup
  that has caught up no longer reads the whole outbox: 1.7 ms instead of
  460 ms at 2 million rows. The cleanup's statement writes its statuses,
  retention and batch size into the SQL, so a prepared statement's
  generic plan uses the index too (PERF-02; ADR 0043).
- Without messaging, keyed requests sweep expired idempotency keys once a
  minute per process, and on each request while a sweep finds a whole
  batch, instead of on every keyed request: one statement less on almost
  all of them, and a backlog still drains 100 keys a request (PERF-10;
  ADR 0062).
- A `ModelPermissions` rule finds its model's content type in one lookup:
  `content_type_key` works every class's key out once, and again only
  after `registry.populate` or `clear`, a class mapped, or a table added
  to or removed from the project's metadata. It worked them all out on
  every request, which cost a permission-guarded read about 170 Python
  calls with the benchmark's six mapped classes, and ten times that with
  sixty (PERF-01).
- `registry.settings()`, and with it `auth_settings()` and each contrib
  app's `get_settings()`, finds a domain's validated settings in one
  lookup while the settings object is the one they were validated from.
  `override_settings`, `use_settings`, `configure` and `reset_settings`
  each put another in its place, and `registry.populate` and `clear`
  forget them, so the values are as before (PERF-06). With content types,
  a permission-guarded read makes 2,261 Python calls instead of 2,439, and
  a write 2,595 instead of 2,815.
- A read-only session binds to an engine with its options made once per
  event loop's engine, one for `Reads.TRANSACTION` and one for
  `Reads.SNAPSHOT`, instead of a new `OptionEngine` for each session: 212
  fewer Python calls for a read-only unit of work on PostgreSQL, 100 on
  SQLite. `close_all()` drops them with their engine.
  `connections.autocommit()` still sets `AUTOCOMMIT` on its connection:
  an engine made once with it measured 26 more calls a use (PERF-07).
- `IdempotencyMiddleware` runs statements built once per dialect and
  clock, with each request's values bound, instead of building them for
  each request. They send the same SQL text with the same parameters, and
  a keyed write still makes 4 statements, 3 transactions and 3 checkouts;
  it makes 4,044 Python calls instead of 5,890 (PERF-12).
- The access line's record is made without walking the stack for its
  caller, and its level is asked once: 15 fewer Python calls a line, and
  the same record, field for field, so every formatter writes the same
  bytes (PERF-18).

### Fixed

- The weekly mutation run can finish: it has a concurrency group of its
  own, where a push to `main` cancelled it before (it never completed),
  and the jobs that check a change no longer run with it. Its 17 shards,
  where there were 8, are balanced by the time their mutants' tests take
  (the largest old shards needed up to 830 minutes of a 240-minute job;
  each new one at most about 210, in a job of 355). Each shard stops
  mutmut before GitHub's six-hour limit, and writes its score and the
  mutants no test caught to the job summary and to an artifact, even when
  it ran out of time, in which case it fails (INFRA-01, TEST-07).
- Every package domainkit imports is declared, so that pip knows what it
  needs: `anyio` and `pydantic-core` in the dependencies, `aiormq` in the
  `rabbitmq` extra, `httpcore2` in `httpclient`, and `grpcio` and `ecdsa`
  in `immudb`. Starlette, pydantic, aio-pika, httpx2, and immudb-py
  already installed each of them, and still do at the same versions:
  nothing new is installed. The `testing` extra needs anyio 4.12 or
  later, the first whose pytest plugin runs `@pytest.mark.anyio` tests
  only on the event loops installed; with 4.10 or 4.11, a new project's
  async test failed on trio. CI's lint job runs deptry so that an
  undeclared import fails it (INFRA-04).
- A project `init` creates passes its own `ruff check` and
  `ruff format --check` as written: the templates sorted `domainkit` as a
  first-party package, as the framework's repository does, so a project
  without ruff where `init` ran failed on its own lint. The project's dev
  group now installs ruff, in the range the templates are checked with,
  so that the generators (`startdomain`, `startaggregate`, `addcommand`,
  `addquery`, `addevent`) and `makemigrations` format what they write;
  without ruff they log a warning saying how instead of nothing (INFRA-05).
- `makemigrations` with no changes no longer reformats every Python file
  in the working directory when ruff is installed: ruff, given no paths,
  formatted all of them (INFRA-05).
- The first request a newcomer made after the quick start, to the
  `/api/v1/invoices` that `startdomain` said it mounted, answered 404: the
  resource is `/invoices` within that router (DOCS-02).
- The README listed `docs/runtime.md` three times and 14 of the 17 extras
  (DOCS-06).
- `docs/reference.md` called its middleware table the template's order,
  which installs eleven of them, `LocaleMiddleware` before
  `SecurityHeadersMiddleware` where the table had it after; the
  `flags` row left out `set`'s options; `docs/privacy.md` linked a heading
  that does not exist; `DEBUG_TOOLBAR` had no row (DOCS-07, DOCS-09).

- A second audit sealer on PostgreSQL (`auditseal` while the worker
  seals, or two outboxes' workers sealing one database) no longer waits
  for the first and fails with SQLSTATE 55P03 after `LOCK_TIMEOUT`: each
  batch tries the advisory lock, and a sealer that finds it taken stops,
  logs it, and leaves the first the rest. Two sealers still never seal at
  once. A run that gives way still counts what waits
  (`audit_unsealed_rows`) and warns past `AUDIT.SEAL_BACKLOG_WARNING`,
  and warns once the oldest row waiting is older than `SEAL_EVERY` and
  `SEAL_LATE_WINDOW` together, so a lock held by something that does not
  seal is reported, not just logged at INFO (PERF-09, SEC-a-1; ADR 0047).

### Security

- The ranges domainkit declares for anyio and ecdsa (new in this release)
  start past their published advisories: anyio from 4.14.2
  (PYSEC-2026-4024 and -4025, a TLS hostname check the guarded HTTP client
  relies on) and ecdsa from 0.19.2 (PYSEC-2026-2467). The lock already
  pinned fixed versions; this keeps a project's own resolver from choosing
  older ones (SEC-a-2).
- The `jwt` extra needs PyJWT 2.15.0 or later, where it accepted 2.10.1:
  2.10.1 to 2.14 have published advisories (among them PYSEC-2026-120,
  an unenforced `crit` header, and -4149, a DER key accepted as an HMAC
  secret). domainkit's own decoding, with one allowed algorithm and a
  configured key, was not exposed; a project calling PyJWT itself could
  be. The lock already pinned 2.15.1 (SEC-a-3).
- The README quick start, the tutorial, and `startdomain`'s next steps
  `unset PASSWORD` once it is used, so that `runserver`, `pytest`, and
  every other process started later from that shell do not inherit the
  superuser's password in their environment (DOCS-02).

## [0.9.1] - 2026-10-25

### Added

- `GUARD_LOOKUP_THREADS` (16, 1 to 256), `PROXY_SCHEME_HEADER`
  (`"X-Forwarded-Proto"`, or `None`), and `"unix"` in `TRUSTED_PROXIES`
  (WEB-02, WEB-04, WEB-06).
- `domainkit.log.ThrottledLog`: warnings written once per event and
  caller each 10 seconds, with a count of those held back; `flush()`, and
  `domainkit.log.flush_throttled()` for every live one, write the counts
  still held (WEB-11).
- Rate-limit backends (`domainkit.http.ratelimit.Backend`) may give a counted request back
  (`refund(key, limit, period)`, `RefundingBackend`); `MemoryBackend` and
  `RedisBackend` do. `Decision.counted` is `False` for a request a backend
  let through without counting it (AUTH-02, AUTH-09).
- In staging and production, `check` warns when the audit trail is not
  tamper-evident: no `AUDIT.LEDGER`, no `AUDIT.NAMESPACE` on it, or
  nothing sealing on a schedule (no messaging, and no new
  `AUDIT.SEALED_EXTERNALLY`); and the application, when it starts, logs
  each audited PostgreSQL database whose `protect()` triggers are missing,
  disabled, or changed: a trigger counts only as `protect()` makes it,
  firing for the application's sessions (not `ENABLE REPLICA`), on the
  same events, with no `WHEN` or column list, and running the function
  `protect()` writes, its body the same but for whitespace.
  `AUDIT.REQUIRE_BASELINE = True` refuses to start instead; 0.10 makes
  that the default (N5, DATA-04, SEC-r2-3; ADR 0069).
- `@task(sensitive=True)` blanks a task's arguments when it dies, as
  every message's are once done or cancelled, for arguments that hold
  secrets or personal data; `admin.blanked_dead_letters` counts them
  (DATA-01).
- `domainkit.ddd.Counted`: a field marked `Annotated[..., Counted()]` is
  audited as its number of items (DATA-10).
- `domainkit.tasks.spawn(..., deadline=...)` runs a task under its
  caller's deadline, and `domainkit.tasks.adopt(task)` makes a task
  started some other way owned, so the shutdown waits for it (CONC-02,
  CONC-05).
- `CACHES[...]["COMPUTE_TIMEOUT"]` (at most an hour; `None`, unbounded,
  by default, as in 0.9.0) bounds a shared `get_or_set` computation:
  setting it is recommended, for example to `REQUEST_TIMEOUT`'s value,
  and 0.10 plans a bounded default. `get_or_set(..., borrows=True)` binds
  a computation to the caller whose resources its factory uses, and
  `@cache_page(borrows=False)` detaches a page that uses none (CONC-02;
  ADR 0071).

### Changed

- The framework's own tests no longer race the wall clock: the eleven that
  depended on how fast a loaded machine runs a few lines between two
  sub-second deadlines now move a clock of their own, or leave ten times
  the time they need, and none asserts on elapsed time (TEST-01).
- Each of the framework's tests has two minutes (`pytest-timeout`, a new
  development dependency): a test that hangs ends the run with every
  thread's stack, its own among them, instead of running into the CI
  job's limit. CI's `test` and `integration` jobs have 30 minutes instead
  of 20, and `integration` keeps its JUnit report and log when the suite
  fails (TEST-01, TEST-02).
- The `domainkit.testing` plugin empties the memory backends' outboxes
  (`mail.outbox`, `sms_outbox`, `push_outbox`) before every test, as
  Django's runner empties `mail.outbox`, and every `Factory` numbers its
  objects from 0 again: a project's tests see the same messages and
  `Sequence` values in any order. What a module- or session-scoped fixture
  sends is gone by the time a test runs; send it from the test, or from a
  function-scoped fixture (TEST-05).
- `map_imperatively` refuses an aggregate whose table has no `version`
  column, with `ImproperlyConfigured` at startup naming the class, the
  table, and the fix. Such a table got no optimistic locking at all, so
  concurrent changes overwrote each other with no error: in the audit, 50
  concurrent withdrawals from one account all answered 201 and 48 were
  lost. Add `Column("version", Integer, nullable=False)` (with
  `server_default="0"` in the migration, for existing rows), or pass
  `versioned=False` to map the aggregate without optimistic locking on
  purpose. This is a breaking change in a patch release, made because the
  failure is silent; tables from `table_for`, the generators, and
  domainkit's own apps all have the column (`docs/databases.md`,
  "Versions"; ADR 0004) (FIN-77).
- `IDEMPOTENCY.LEASE_SECONDS` must be above `REQUEST_TIMEOUT`, or startup
  fails naming both: a request still within its deadline could lose its
  key to a retry, which ran it again while its own commit failed with 409
  `idempotency_key_taken_over`. `check` reports a `POST` or `PATCH` route
  whose own `RequestTimeout` reaches the lease, or removes the deadline,
  and staging and production do not start with one. This bounds a keyed
  request until its response starts, and only where there is a deadline:
  with none at all (`REQUEST_TIMEOUT = None`, or no `DeadlineMiddleware`),
  `check` now warns in staging and production that keyed requests can
  outlive the lease, and 0.10 refuses to start; a streamed response is
  held by the lease alone while it streams. What runs after the response
  is covered by the next entry (ADR 0062) (FIN-79, SEC-r2-4).
- A keyed response that the key keeps is stored just before its last part
  is sent, so before the route's `BackgroundTasks` run, instead of once
  the application returned. A client that retries the moment it has the
  whole response gets the replay, never a 409 for a key still in
  progress; if the store fails, the last part is not sent and the client
  retries. The deadline is lifted when the response starts,
  so a provider call made after it could outlive the lease, and a retry
  then took the key over and called the provider again; a background task
  that raised released the key the same way. A retry now gets the stored
  response however long that work runs. A response the key does not keep
  is still settled once the application returns, and a keyed request
  makes no more round trips. If the work after the response raises, the
  key is settled again as before 0.9.1: released when nothing committed,
  so a retry runs the work that failed instead of being told for a day
  that it was accepted, or else kept with its status, a 409. A retry that
  arrives while the work still runs gets the stored response, which says
  nothing of how the work ends (FIN-79, SEC-r2-1, SEC-r2-7).
- Security-log lines of refusals (a rejected `Host` header, a body too
  large or too slow, refused credentials, a refused live connection) are
  written once per caller every 10 seconds, with a count of those held
  back, instead of one per request: a flood no longer fills the logging
  queue and crowds out the lines that matter. Each caller's first line is
  still written. The count is written with the caller's next line or, if
  none comes, by the next security line of any caller once its 10 seconds
  have passed, and at the latest when the process shuts down, so a burst
  that stops still shows its size. An address held back for refused
  credentials is logged when the hold starts, and the requests the hold
  refuses unread are counted the same way (WEB-11, SEC-r1-3).
- `privacy` takes `--operator` before its action (`privacy --operator
  alice purge`); its exports, erasures, and purges are audited as that
  operator rather than `system` (DATA-07).
- Audit rows of `SettingChanged` carry `"secret": false` beside the value,
  and those of `FlagChanged` the number of users instead of their ids
  (DATA-10).

### Fixed

- Work a keyed request queues with `messaging.enqueue`, which commits on
  its own, now holds the `Idempotency-Key` as a unit of work's commit
  does: a request that queued a task and then failed (a background task
  that raised after a `202`, say) keeps its key, and a retry gets 409
  `idempotency_response_unavailable` instead of queueing the task a
  second time. New `DomainConfig` hooks, `stage_transaction` and
  `transaction_committed`, let installed domains join such a commit.
  Writes through `connections.autocommit()` or a raw `engine.begin()`
  stay outside the key. Mail, text messages, push notifications and the
  auth reset and verification links are queued this way, so a keyed
  request that sends one and then fails now keeps its key too: a retry
  gets the 409 rather than sending it again (ADR 0062) (SEC-r2-9).
- A keyed response whose body is sent by path or by file descriptor
  (`FileResponse` on a server with the ASGI `http.response.pathsend`
  extension, or `http.response.zerocopysend`) is no longer stored as an
  empty body and replayed as an empty `200`: the middleware never sees
  that body, so the key does not keep it, and a retry runs the request
  again, or gets 409 `idempotency_response_unavailable` after a commit
  (SEC-r2-8).
- `TestClient` works with Starlette 1.9 and 1.10, which a fresh
  `pip install domainkit` resolves: a project made by `domainkit init`
  passes its own tests again instead of failing every test that uses a
  client with `'CarryingPortal' object has no attribute 'start_task_soon'`.
  The client now carries the caller's context (a frozen clock) through
  every method of the AnyIO portal Starlette starts the application's work
  with, not only the two Starlette 1.8 used (DOCS-01).
- Idempotency leases and key expiry follow the keys' database's clock on
  PostgreSQL, as the outbox and the audit sealer already did: a host whose
  clock runs ahead no longer takes a key from a request still running,
  runs a committed key's request again before its TTL ends, or purges keys
  that have not expired, and a host running behind no longer leaves a dead
  request's key held. The comparisons sit in the claim's own statements,
  so a keyed request makes no more round trips. SQLite, and tests under
  `freeze_time`, read `domainkit.clock` as before. `domainkit.db.dbclock`
  is the outbox's clock, now shared (ADR 0062) (FIN-79).
- `domainkit.contrib.webhooks.signing.verify` reads the time from
  `domainkit.clock`, as the rest of the framework does: under
  `freeze_time`, a receiver's test checks a delivery's timestamp against
  the frozen clock instead of the wall clock (FIN-83).
- An amount has one text wherever domainkit writes it: fixed point, at the
  value's own places, with no sign on zero
  (`domainkit.utils.decimals.decimal_text`). `Decimal("1E+3")` was
  `"1E+3"` in API responses of `schema_for` schemas, CSV and NDJSON
  exports, outbox events and task arguments,
  webhook payloads, audit details, privacy exports, `dumpdata`, dynamic
  settings, and the admin API's user fields, but `"1000"` in evidence; it
  is `"1000"` everywhere, `Decimal("0E-8")` is `"0.00000000"`, and
  `Decimal("-0.00")` is `"0.00"`, in evidence and cursors too. Personal
  amounts in the audit trail are pseudonymized from that text, so
  `pseudonym_of` finds `Decimal("1E+3")` as it finds `Decimal("1000")`; a
  pseudonym stored earlier of an amount written with an exponent is found
  with that text (`"1E+3"`). JSON strings stay strings, Python-mode dumps still give `Decimal`, and a value past
  100 digits on either side of the point is written as `str()` does, so
  its text stays short (`docs/databases.md`, "Exact amounts"; ADR 0066)
  (FIN-82).
- `RATE_LIMIT_EXEMPT_PATHS`, `AUTHENTICATION_EXEMPT_PATHS`, and
  `ACCESS_LOG_QUIET_PATHS` hold behind `--root-path`, as
  `CONCURRENCY_EXEMPT_PATHS` did: probes under `/api/ready` are no longer
  rate limited or asked for credentials. Every list of paths is compared
  with `domainkit.http.middleware.request_path` (WEB-07).
- A readiness check that raises, instead of reporting a failure, is a
  503 kept for `READINESS_CACHE_SECONDS` under its group's name
  (`domains`, `databases`, `ledgers`, `caches`), logged with its
  traceback, rather than a 500 and a new round for every probe (WEB-12).
- The admin API tidies a new user's `fields` with the model's
  `clean_field`, as it does a change (AUTH-13).
- A `@cache_page` endpoint no longer leaks a pooled connection when its
  request is cut off during a miss, however it reaches the request's unit
  of work (its dependencies, its route's, router's, or application's,
  `request.state`, a context variable): pages borrow their request by
  default, so the computation is cancelled with the request, which goes on
  only once the endpoint has stopped. `@cache_page(borrows=False)` detaches
  a page that holds nothing of the request, so it fills the cache after a
  cut-off request; it refuses dependencies written with `yield`, as
  FastAPI finds them, also behind `functools.partial` or `functools.wraps`
  (SEC-r3-7). A
  `get_or_set` factory that uses its caller's session says so with
  `borrows=True` and gets the same. Callers still waiting on such a
  computation share one of their own, and never get an error its owner's
  deadline caused; the factory's own timeout still reaches them all, once
  (SEC-r3-5, SEC-r3-6). Other computations go on when their callers stop
  waiting, as in 0.9.0, so a factory slower than one request still fills
  the cache, and no caller's deadline reaches them; the cache's new
  `COMPUTE_TIMEOUT` bounds them when set (unbounded by default, as in
  0.9.0), and their statements and outgoing calls then keep to it.
  `docs/cache.md` says what a factory may use (CONC-02; ADR 0071).
- The login attempt counter (`AUTH` throttling) is made once per
  application when event loops on several threads see their first
  attempts at once, so a memory counter sees every attempt (SEC-r3-3).
- Event loops on several threads (free-threaded Python, a loop per
  thread) looking up a memory cache for the first time at once get one
  store per alias, and an application's throttle backend is made once:
  a loop could keep a private store that never saw the others' writes,
  invalidations, or `caches.reset()`, and a second memory throttle
  backend let each route's limit through twice (CONC-01).
- Messaging tasks and durable handlers run under a deadline of their
  timeout, as the `deadlines` module said: on PostgreSQL their
  transactions lower `statement_timeout` to the time left, and their
  calls through `domainkit.http.client` are bounded by it. A run past its
  timeout still raises `TimeoutError` (CONC-03).
- Shutdown waits, in its `tasks` phase, for a relay's give-back cut short
  by the drain phase, and for closes cancelled at the end of their phase,
  before the resources phase closes the database they write through: the
  leases of a slow broker's last round go back instead of expiring
  (CONC-05).
- A request whose deadline passes while it waits for a slot is counted
  and logged as shed (`http_requests_shed_total{reason="queue_timeout"}`),
  besides its 503 `deadline_exceeded`; the queue's wait keeps to a
  deadline no timer enforces too. Queueing, refusing a request, and
  leaving the queue no longer cost time in proportion to
  `MAX_QUEUED_REQUESTS` (CONC-11, CONC-07).

### Security

- A caller can no longer put itself in its proxy's rate limit, credential
  hold, live-connection budget, and audit address by sending a malformed
  `X-Forwarded-For` hop of its own: the header is walked from the right,
  through trusted proxies only, and nothing left of the client's hop is
  read. A hop that is no address where the client's should be (a proxy's
  `unknown`) counts the client as the last proxy passed, as before, and is
  now logged on `domainkit.security`, throttled (WEB-01; ADR 0072).
- Behind a proxy on a unix socket, callers are no longer all one anonymous
  caller: `"unix"` in `TRUSTED_PROXIES` believes the proxy on the socket,
  so each caller gets its own rate limit and credential hold, and the audit
  trail its address. Before, one flood of bad tokens held every token user
  back. `check` warns where deployed when the server listens on a unix
  socket without it, and a deployed application logs it at start
  (WEB-02; ADR 0072).
- `PROXY_SCHEME_HEADER` (`"X-Forwarded-Proto"`) names the header the
  trusted proxies set to the client's scheme; `None` takes the scheme from
  none, for proxies that do not set it and would pass a client's own line
  through (it chose whether its cookies were `Secure`). With fewer values
  than proxies, the nearest proxy's is taken, never the left-most, which
  a client may have written. uvicorn sets the scheme itself unless run
  with `--no-proxy-headers`, before domainkit sees the request, so `None`
  holds there only with that flag (WEB-06; ADR 0072).
- Outgoing calls bound an answer as it comes as well as decompressed, so
  bytes that inflate to nothing are not read without end, and guarded
  clients refuse (`httpx2.DecodingError`) an answer compressed in a way
  they did not ask for, before inflating any of it. httpx2 already
  inflated in pieces of at most 1 MiB, each counted before the next: a
  65 KB gzip answer costs the limit and a piece, not the 64 MiB reported
  (WEB-03).
- Hosts that never answer DNS no longer stop every guarded call and
  webhook in the process: the guard looks up on `GUARD_LOOKUP_THREADS`
  (16, was 4) threads, and one owner may hold a quarter of them: the
  request's user or address, the owner `guard.lookups_for` names, and for
  a webhook delivery its subscription (`webhook:<id>`), not the actor of
  the event it carries. Before, every delivery of an event shared that
  actor's share (often `ip:unknown` or `system`), so one subscriber's four
  hung hosts failed every other subscriber's delivery with `EAI_AGAIN`. A
  host whose lookup failed after 5 seconds or more fails at once for a
  minute rather than 5 seconds, so retries do not take the threads again.
  A lookup that succeeds after 5 seconds or more is not held against its
  host, since that is what one name server down looks like: its answer
  is kept for that minute instead (at most 1,024 hosts), so a host whose
  DNS answers slowly does not take the threads again on every retry
  either; callers check the kept addresses as they check fresh ones.
  What still holds: a host whose DNS fails in under 5 seconds takes a
  thread on each new lookup (at most 2 at once). The share is per
  subscription, not per tenant, and one subscription holds at most 2
  threads (its host's bound): whoever may create eight subscriptions can
  still hold all 16 for a first round of slow lookups, until 0.10 gives
  subscriptions an owner (WEB-04, SEC-r1-1, SEC-r1-4, SEC-r1-5).
- Only failed attempts use up the login and second-factor counts. A login,
  a password change, or a code that works is given back to its counts, so
  a service account that logs in often, or an office or carrier behind one
  address, is never throttled by its own logins. Failures still use the
  counts up whoever sends them, and a full count refuses a right password
  too: `LOGIN_RATE` wrong passwords a minute for a username, from any
  addresses, keep its user out with 429, and as many from one address keep
  everyone behind it out, as in 0.9.0; a stored per-account lockout is
  planned for 0.10 (`docs/auth.md`, "Logging in and out"). Wrong codes
  count against `AUTH.MFA.RATE` per user and, at `/mfa/login`, against the
  new `AUTH.MFA.ADDRESS_RATE` (60 an hour) per client address, only once the
  challenge holds: `MFA.RATE` used to count every check per address, so
  one address had ten second-factor logins an hour in all. Challenges and
  reset, verification, and signup links that do not hold count against
  `LOGIN_RATE` per address after they are checked, so forged ones never
  hold a valid one back (AUTH-02, SEC-r1-2).
- An address held for refused tokens no longer refuses its session cookies
  and client certificates: four bad bearer tokens from a shared address
  used to log every browser user behind it out. Requests with an
  `Authorization` header are still refused unread, and a class of your own
  keeps today's hold unless it sets `guessable = False` (AUTH-03).
- Deleting a user (`DELETE /admin/auth/users/{id}`, or
  `UserRepository.remove`) deletes their TOTP secret, recovery codes, and
  tokens in the same transaction, as privacy erasure does, and with
  `domainkit.contrib.objectpermissions` the object permissions they held.
  They used to stay in the database. A user model that is `SoftDeletable`
  keeps the row: deleting such a user now forgets its credentials too and
  deactivates it, where before its tokens kept working and its password
  still checked; restoring it leaves it inactive (AUTH-04).
- `check` warns in staging and production when the login, code, link, and
  mail throttles count in a backend each process keeps alone
  (`MemoryBackend`): with several processes each allowed the rates on its
  own. `AUTH.THROTTLE_FAIL_CLOSED = True` refuses password and code checks
  and requests for mail with `503 throttle_unavailable` while
  `RATE_LIMIT_BACKEND` cannot count
  (Redis failing), instead of letting them through uncounted; off by
  default (AUTH-09).
- Routes included after `get_asgi_application` returned (in `asgi.py`, or by
  a domain's startup) are checked when the application starts serving:
  staging and production refuse to start with a route that declares no
  access rule, as they refuse to build; development and tests log it. They
  used to escape deny by default (AUTH-06).
- A custom user model can no longer narrow `PROTECTED_FIELDS` to let staff
  set status flags through the admin API's `fields`: `PROTECTED_FLOOR`
  stays protected, and startup refuses `EDITABLE_FIELDS` that name it
  (AUTH-12).
- A user's `repr` shows its id and status flags, and `request.auth`'s the
  user's id, the scheme, and the scopes: names, email addresses, and token
  digests no longer reach a log that formats them. The tokens, codes,
  passwords, secrets, and hashes that logging in, refreshing, second
  factors, links, signup, personal tokens, CSRF, and the admin API take or
  return (`IssuedTokens`, `TokenOut`, `MfaChallengeOut`, `LoginIn`,
  `EnrolmentOut`, `NewToken`, `PasswordCheck`, and the others) are left
  out of their `repr` too, and so is the password of an immudb ledger's
  parsed address (AUTH-13, SEC-r1-6).
- Mail, text messages, and push notifications no longer stay in the outbox
  once they are sent. The worker blanks a message's arguments (`payload`)
  in the statement that marks it done, and `messages --cancel` when it
  cancels it; for 7 days (`RETENTION_SECONDS`) the row kept the recipients,
  and any reset link or one-time code, in clear. The mail and
  notifications tasks are now `sensitive`: when one dies, its arguments
  are blanked too, its error kept, and `messages --retry` refuses it
  instead of keeping an address or a code for good. Every other task's
  finished messages are blanked the same way; their dead letters keep
  their arguments, to be retried, except a chain's steps after a
  sensitive one, which are handed its arguments or its result and are
  blanked as it is. `docs/mail.md` says what the outbox keeps, and for
  how long (DATA-01, SEC-r2-5; ADR 0029 amended).
- Audit anchors can be kept apart on a shared ledger: `AUDIT.NAMESPACE`
  writes them under `domainkit/audit/<namespace>/<alias>`, so another
  project or environment on the same immudb no longer holds yours back or
  shows as rewritten anchors in `auditverify`. A trail anchored before
  stays verified: `verify` also reads the heads under the old key while
  `AUDIT.PREVIOUS_ANCHORS` is on (N11, DATA-03; ADR 0069).
- `EvidenceStore.get` and `verify` read only evidence keys under
  `EVIDENCE.NAMESPACE` or one of the new `EVIDENCE.PREVIOUS_NAMESPACES`;
  any other key, another project's on a shared ledger or an audit anchor,
  is `EvidenceNotFound`. A project that changed `NAMESPACE` lists the old
  one there to keep reading its receipts (DATA-08).
- The commands that change or erase stored data as an operator,
  `messages --retry` and `--cancel`, `auditforget`, `loaddata`, `flush`,
  `partitions --prune`, and `privacy`, now know who runs them
  (`--operator`, else `DOMAINKIT_OPERATOR`, else the login name
  `getpass.getuser()` reports, from `LOGNAME` or `USER` before the
  process's user id), run as the actor `operator:<name>` instead of
  `system`, and record each action in the audit trail as
  `operator.<command>` with its outcome and counts. So do the commands
  that change credentials and settings: `resetmfa`, `createtoken`,
  `changepassword`, `createsuperuser`, `addcertificate`, `cleartokens`,
  `flags`, and `webhooks`. Their audit rows (`auth.mfa_disabled`,
  `auth.token_created`, `flags.flag_changed`, ...) name the operator
  instead of `system`, and `webhooks replay` is recorded as
  `operator.webhooks.replay`; their listings record nothing. Every one of
  these commands still runs unattended where 0.9.0 ran it: a process
  whose user has no name, or none an operator may have (a container under
  an arbitrary uid, from cron or an entrypoint; a Windows domain account),
  runs as `operator:uid-<n>`, its user id, recorded with the source
  `system`. Only a bad `--operator` or `DOMAINKIT_OPERATOR` is refused.
  0.10 may require a name in staging and production (N8, DATA-07,
  SEC-r2-2; ADR 0070).
- Changing a webhook subscription's URL is audited with the new host and
  the one before (`SubscriptionChanged.host`, `previous_host`), never the
  path or query: a subscription pointed elsewhere can now be traced in the
  trail (DATA-06).
- A dynamic setting declared `secret=True` is audited as changed, without
  its value, and the staff API and `flags settings` show no value; a
  flag's users are audited as a count. Until now both went into the
  append-only trail in clear, for good. A stored setting's `repr`
  (`DynamicSetting`) leaves its value out, so a traceback or a `%r` does
  not write a secret one either (DATA-10, SEC-r2-6).

## [0.9.0] - 2026-10-22

### Added

- The benchmark ladder: `python -m benchmarks` measures what a request
  costs on thirteen rungs, from a bare ASGI application through the
  `init` template's stack to an authenticated read, a keyed write, and a
  429, in Python calls and database round trips (statements,
  transactions, checkouts, pings) and CPU time. CI's new `bench` job fails
  a change that makes a rung's requests cost more calls (by over 2%) or any
  more round trips than `benchmarks/budgets.toml` allows, and shows CPU
  time beside the base branch's; time is never gated (PERF-09, ASYNC-R17;
  ADR 0064). `--baseline` measures any other commit with the same harness.
  Each run makes a PostgreSQL schema of its own (a random suffix), drops
  only that one, masks the database's password in what it prints, and
  gives its bench user a token that expires within the hour and no
  password.
- `docs/performance.md`: what each rung costs, how to run the ladder and
  update its budgets, the cores 500 million requests a day need, and what
  makes requests cheaper. The README says to serve one worker per core.
- `domainkit.http.JSONResponse`: Starlette's `JSONResponse` encoded by
  pydantic's Rust encoder where the content is JSON's own values, with the
  same bytes and the same errors. It checks the content first; anything
  else goes to `json.dumps` and fails as in Starlette: a pydantic model
  passed by mistake, a dataclass, a `Decimal`, a `datetime`, bytes, or a
  set is a 500 that writes none of their fields, and an integer past
  Python's digit limit is refused before it is written. A body of
  `{"status": "ok"}` takes 9,489 instructions instead of 21,723, a page of
  50 resources 8% fewer, and 200 orders of eight lines a quarter more: the
  check costs about what the encoding saves. Give it to routes without a response model
  (`response_class=JSONResponse`); routes with one keep FastAPI's default,
  which encodes them with pydantic already. domainkit's own bodies,
  built JSON-native (resource pages, items, and batches, and their ETags,
  error bodies, readiness answers), skip the check: a page of 50 resources
  encodes in half the instructions (69 µs instead of 179) (PERF-08; ADR
  0063).
- `ACCESS_LOG_SAMPLE_RATE` (1.0) and `ACCESS_LOG_SLOW_DURATION` (1 second):
  write a share of the access lines of successful and redirected requests,
  each drawn on its own. Every response from 400 up (the 404 of what is out
  of the caller's reach and the 401, 403, and 429 of refusals among them),
  every request without a response, and requests that take the slow
  duration or longer are always written, and `domainkit.security` and the
  audit trail are never sampled. At 0.1 the
  JSON access line costs about 18,000 instructions a request instead of
  154,000 (PERF-02; ADR 0063). The production settings `init` writes read
  the rate from the environment.
- `domainkit.http.routing.flatten_routes(router)` puts the routes of each
  router included in `router` in its place, as `get_asgi_application` now
  does for `ROOT_ROUTER` (ADR 0060). `FLATTEN_ROUTERS = False` keeps
  FastAPI's nesting.
- Read-only units of work choose how they read with `reads=`, which also
  makes them read-only (`docs/queries.md`; ADR 0061).
  - `Reads.STATEMENTS` runs each statement on its own, without `BEGIN` and
    `ROLLBACK`: a read by id on PostgreSQL takes 1 round trip instead of 6.
    It reads on a pool of its own per alias, `<alias>:reads`, sized like
    the alias's, whose connections PostgreSQL holds read-only, so a write
    is refused however it is sent.
  - `Reads.SNAPSHOT` reads one snapshot, in a `REPEATABLE READ`, `READ
    ONLY` transaction.
  - Both sessions refuse to flush, and refuse write and DDL statements,
    with `ReadOnlyError`.
  - `STATEMENTS` bounds each statement by the deadline. A connection the
    driver knows the server closed is replaced before a statement is sent
    on it; a statement whose connection closes while it runs fails, and is
    never run again, since it may have had effects outside its
    transaction. Through psycopg, which notices only when it next sends,
    the pool pings.
  - A `STATEMENTS` connection is reset (`RESET ALL`, `RESET ROLE`,
    `UNLISTEN *`, advisory locks, cursors, temporary tables) before the
    next caller gets it, so nothing one unit of work sets in the session,
    `default_transaction_read_only` included, reaches another. A unit of
    work that ran only plain `SELECT` statements needs no reset; one that
    ran SQL text or called a function takes one more round trip. A new
    connection that is not read-only, because a pooler dropped the
    startup setting, is refused, and readiness checks the pool as
    `database:<alias>:reads`. `SET LOCAL` and transaction-scoped advisory
    locks end with each statement.
  - Through PgBouncer and on SQLite it reads in the `READ ONLY`
    transaction.
  - `readonly=True` alone keeps its `READ ONLY` transaction, as before
    (PERF-03).
- `connections.autocommit()`: a connection whose statements commit as they
  run, for short writes that stand alone; through PgBouncer, a transaction.
- `deadlines.enforced()`: whether a timer of the running task already cuts
  it off at its deadline.
- `domainkit.contrib.auth.principals.invalidate(...)`, `invalidate_all()`,
  and `invalidate_everywhere(...)` (with the stamps) drop principals that SQL
  outside the ORM changed;
  `UserRepository.password_hash(user_id)` and
  `domainkit.contrib.auth.api.password_holds(user, password)` read and
  check a password hash afresh.
- The principal cache (`AUTH.PRINCIPAL_CACHE`; ADR 0058): who a credential
  names, with their groups and permissions, is kept per process for `TTL`
  (5 seconds; 5 minutes at most), at most `MAX_ENTRIES` (10,000) of them.
  A request whose principal is kept makes no query to authenticate (was
  4 or 5 `SELECT`s, a `BEGIN`, a `ROLLBACK`, and a pre-ping), and a 429
  for a valid token none either (PERF-01, ASYNC-R13, N8). Opaque tokens,
  personal tokens, browser sessions, JSON Web Tokens, and client
  certificates are all kept; expiry, CSRF, and signatures are checked on
  every request. A change committed in the process (logging out, a
  revoked token, a password change, a deactivated or deleted user, a
  group joined or left, a permission given or taken, a group changed)
  drops what it affects at once, as does a bulk statement a session runs
  on the tables principals are read from (`update_rows`, `delete_rows`,
  Core `UPDATE` and `DELETE`); other processes see it within `TTL`, or at
  once with `STAMPS`, a Redis cache every process shares, stamped before
  and after each commit. A cache that fails, or loses its stamps, is
  never trusted: the database answers. Principals share their grants: an
  entry costs a few kilobytes whatever the user's role holds. `check`
  warns about a `TTL` above 5 seconds without `STAMPS` in staging and
  production; `auth_principal_cache_total` counts hits, misses,
  invalidations, and evictions by authentication class (`docs/auth.md`).
- `AUTH.MAX_LIVE_TOKENS` (100): a user holding that many live access
  tokens cannot make another personal token (`409 too_many_tokens`).

### Changed

- The weekly mutation run is split into eight shards that run side by side,
  each within its own time limit: the whole package no longer fits in one
  job. A test checks that every module falls in exactly one shard.
- domainkit requires FastAPI 0.143.1 (`<0.144`), SQLAlchemy 2.1.4
  (`<2.2`), and asyncpg 0.32.0 (`<0.33`, the `postgres` extra), and lists
  Starlette 1.8.0 (`<2`) itself, which FastAPI allows down to 0.46
  (ASYNC-R18, FX-18; ADR 0065). Requests run the same statements as
  before; each makes 15 more Python calls (FastAPI's telemetry hooks), and
  those that reach the database 5–14% fewer (SQLAlchemy's compiled paths).
  What projects meet:
  - FastAPI now depends on `opentelemetry-api` and traces requests itself
    when an OpenTelemetry SDK is configured. `get_asgi_application` turns
    that off, as it was, in its application and in every FastAPI
    application mounted in it: its spans record query strings and its logs
    exception messages. Trace requests with `opentelemetry-instrument`.
  - SQLAlchemy 2.1, in a project's own code: `Result.tuples()` is
    deprecated (rows unpack as they are); statements are typed by column
    (`Select[int, str]`); a session flushes before Core statements such as
    `text()` too; `Computed()` without `persisted=True` makes a VIRTUAL
    column on PostgreSQL 18 and warns on older servers; and a
    `postgresql://` URL without a driver now means psycopg 3, so keep
    writing `postgresql+asyncpg://`. SQLAlchemy's "What's New in 2.1" has
    the rest.
- `JsonFormatter` writes the same lines, byte for byte, with 35% fewer
  instructions, and `BackgroundHandler` copies a record for its queue with
  39% fewer: the JSON access line costs about 154,000 instructions a
  request instead of 181,000. An access line the logger's level drops is no
  longer built at all (PERF-02).
- The routes of the routers that `ROOT_ROUTER` includes are served from the
  top of the application (PERF-04, N5, FX-18; ADR 0060). FastAPI keeps each
  `include_router` call nested: it matched a request again at each level,
  and built the route's handler again for each request. Every route keeps
  its full path, access rules and other dependencies, tags, responses,
  response and route classes, and callbacks, and the OpenAPI document is
  the same byte for byte, on FastAPI 0.141, 0.143, and 0.158. In the
  project template's routes, a request makes 434 Python calls instead of
  1,638 before any middleware (500 instead of 1,674 on 0.143). `app.routes` now lists the routes, with their
  full paths, and `request.scope["route"].path` is the full template. A
  route added to an included router after the application is built is not
  served, and a router with frontend routes stays included. So does a
  router whose class has its own `matches`, `handle`, or other method that
  serves requests (an IP gate, a host rule, a tenant's context), at any
  depth, with the prefixes and rules of the routers above it; the routers
  around it are flattened.
- Each request does its work once (PERF-05, PERF-06, N1, FX-16). The client
  address is parsed once per request, for the refused-credential hold and
  the rate limit together, and the rate-limit groups and the proxy's trust
  of the latest 4,096 addresses are remembered (an IPv6 group took about
  25 µs to work out). Security headers are added in one append, request
  ids come from `os.urandom` (still 32 lowercase hex digits, at a quarter
  of the cost of `uuid4()`), and `MetricsMiddleware` keeps the handle of
  each series, for at most 4,096. With the template's eleven middleware a
  request makes 711 Python calls instead of 2,019, and with
  `DEFAULT_MIDDLEWARE` 314 instead of 476 (`docs/performance.md`).
- `MetricsMiddleware` labels a Starlette route or a mount inside an
  included router as it would one at the top: `unmatched`, or the mounted
  application's route. Nesting gave them an empty `route` label.
- Testing a pooled asyncpg connection (`POOL_PRE_PING`, still on by
  default) is SQLAlchemy's prepared `;` outside any transaction, where it
  was wrapped in `BEGIN` and `ROLLBACK`. Every checkout saves two round
  trips, and a read through a unit of work takes 4 instead of 6. Through
  PgBouncer, whose transaction pooling needs the transaction, the test is
  as before (PERF-03; ADR 0061).
- A request with an `Idempotency-Key` claims its key with one upsert that
  also replaces an expired key. It stores its response with one more
  statement, and both commit as they run (N3, FX-17; ADR 0062).
  - A first keyed request makes 2 transactions and 4 pool checkouts
    instead of 5 and 5: 16 round trips instead of 34 on PostgreSQL, with
    the cheaper ping.
  - A replay makes 2 checkouts instead of 4: 10 round trips instead of
    27.
  - Every guarantee holds as before. A committed operation never runs
    twice, a pinned key is never released, a cancelled request settles
    its key, and of requests racing with one key one runs.
  - Without messaging, a claim deletes expired keys after its upsert, so
    two claims through PgBouncer, whose statements share a transaction,
    never deadlock on each other's sweep. The pin before a commit on
    another database and the mark after it keep to the deadline in a task
    that only shares it.
- The audit trail makes a new subject's key with an insert that returns
  it: an audited commit about a new person costs 2 statements for the keys
  instead of 3. A transaction reads each subject's key once, and `forget`
  drops the keys that open transactions of the process hold (N4).
- A principal that is not kept is read in two queries: the token, then the
  user with every group and permission in one statement (was 4 or 5; N6,
  ADR 0059).
- `AuthenticationMiddleware` looks at the client address only while an
  address is held for refused credentials, and `TokenAuthentication` and
  `CookieAuthentication` read no settings for a request without their
  credentials (FX-16).
- Each request gets a user of its own, built as a query builds it. A
  user's `repr` leaves out its password.

### Deprecated

- `request.user.password` (and the password of any user authentication
  builds): check a password with `password_holds(user, password)`
  (`domainkit.contrib.auth.api`), or read the hash in a unit of work with
  `await uow.users.password_hash(user.id)`. It still returns the stored
  hash, warns with `DomainkitDeprecationWarning` the first time each
  request reads it, and is removed in 0.10. `has_usable_password()` keeps
  working, without the hash and without a warning.

### Removed

- `timeout`, `command_timeout`, and `connect_timeout` in a database's
  `CONNECT_ARGS`, deprecated in 0.8.0: they are refused when the
  application is built, as every argument the settings derive is. Set
  `CONNECT_TIMEOUT` and `COMMAND_TIMEOUT` instead. A `command_timeout`
  still applies when neither `COMMAND_TIMEOUT` nor `STATEMENT_TIMEOUT` is
  set, since nothing derives one then.

### Fixed

- Engines made and dropped on several threads at once (an event loop per
  thread) no longer race in SQLAlchemy's listener registry, which is not
  thread-safe and keys listeners by the ids of the target and the function.
  domainkit's listeners were one function shared by every engine, so a
  freed pool's reused id repeated a key: the registry's weakref callback
  raised `KeyError` ("Exception ignored", and an error under pytest's
  `filterwarnings = error`) and left stale entries. Each engine now listens
  with callables of its own.
- With `LOG_PARAMETERS` off, a value the driver cannot send no longer shows
  in the error: asyncpg's `invalid input for query argument $1: '4111...'`
  reads `$1: <hidden>`, with the reason kept, in the message, its `repr`,
  and logged tracebacks. A value PostgreSQL cannot read, which it quotes
  (`invalid input syntax for type integer: "<hidden>"`, how psycopg's
  untyped values are refused), is hidden too, and so is the `CONTEXT` it
  adds (`JSON data, line 1: ...`). A `DETAIL` that spans lines is dropped
  whole.
- On SQLite, a read-only unit of work begins its transaction before it
  reads, so DDL or a `WITH ... INSERT` sent as SQL text is rolled back with
  it. They committed at once, since SQLite's driver begins a transaction
  only before `INSERT`, `UPDATE`, `DELETE` or `REPLACE`. The reader now
  holds SQLite's read lock until it ends.
- `IDEMPOTENCY` with `TTL_SECONDS` below `LEASE_SECONDS` is refused at
  startup. A key that expired while its request still held it could be
  claimed by a retry, which ran the request a second time.
- `forget` no longer misses a subject's first key while a writer is making
  it: on PostgreSQL the key is made under a transaction advisory lock of
  the subject, which `forget` takes too, so it waits for the writer and
  deletes the key. It returned 0, and the key was committed after it.
  Known subjects take no lock; a new one costs one more statement. A key
  a lookup read before `forget` began is no longer kept for the rest of
  its transaction.
- `loaddata` reads a fixture's numbers with a fraction as decimals, so a
  money column gets every digit: `1234567890123456.78` was loaded as
  `1234567890123456.80`, through a float that `ExactDecimal` would have
  refused. Other columns get the same floats as before.

## [0.8.0] - 2026-10-21

### Added

- `domainkit.tasks`: `spawn(coro, name=...)` starts a background task in a
  clean context, keeps it, logs its failure once (`tasks_failed_total`),
  and stops it at shutdown; `supervise(factory, name=...)` restarts work
  that crashes, after a jittered backoff, until shutdown
  (`tasks_restarted_total`). Each event loop owns its tasks, and a closed
  loop is never kept alive by them (`docs/runtime.md`; ADR 0045).
- `SHUTDOWN_TIMEOUT` (15 s): one budget for the whole shutdown, split into
  phases (domain hooks, work in flight, background tasks, connections, and
  a final flush), each with a share no other phase can take.
  `lifecycle.register(name, close, phase=...)` adds closers, and
  management commands run them too (R22, N13; ADR 0046).
- `EVENT_HANDLER_TIMEOUT` (10 s), and `event_bus.subscribe(..., timeout=...)`
  per handler: an in-process handler still running then is cancelled,
  logged, and reported as `HandlerTimedOut`, and the request goes on
  (ASYNC-26).
- `AUDIT.SEAL_LATE_WINDOW`, `AUDIT.SEAL_BATCHES`, and
  `AUDIT.SEAL_BACKLOG_WARNING`, and the `audit_unsealed_rows` gauge: a
  sealing run is bounded, and a backlog is counted and logged (N6).
- `AUTH.HASHING_RESERVED` (1): places of the hashing queue kept for
  signed-in users changing their password and staff setting one, so a
  flood of logins cannot lock them out; `acheck_password`, `amake_password`,
  and `UserRepository.set_password` take `priority=True` (N7).
- `docs/runtime.md`: how domainkit runs async work.
- `WebSocketLimitsMiddleware` bounds every WebSocket (R08; `docs/live.md`;
  ADR 0055): `LIVE_MAX_CONNECTIONS` open connections per process and
  `LIVE_MAX_CONNECTIONS_PER_CALLER` per user or address (one more gets 503
  with `Retry-After`, or a 1013 close where the server cannot answer a
  handshake with a status); a send queue of `LIVE_SEND_QUEUE` messages, a
  client slower than `LIVE_SEND_TIMEOUT` closed with 1013;
  `WEBSOCKET_MESSAGE_RATE` messages per connection, closed with 1008 past
  it; and `WEBSOCKET_IDLE_TIMEOUT` and `WEBSOCKET_MAX_LIFETIME`, closed with
  1001. Each close says why, and cancels the handler, so none outlives its
  connection. `LiveLimits` sets a route's own limits.
- Open WebSockets and event streams are re-authorized every
  `LIVE_REAUTH_INTERVAL` seconds (N9; ADR 0056): the handshake's
  credentials are checked again and the route's `Require` rules re-run with
  the user loaded afresh, so a revoked or expired token, a deactivated
  user, or a removed permission closes the connection with 1008. A check
  that fails or hangs closes it with 1013.
- `domainkit.http.sse`: `EventSourceResponse` streams Server-Sent Events,
  with `ServerSentEvent` (`id`, `event`, `retry`, data on several lines,
  `ServerSentEvent.json`), `last_event_id(request)` for clients that
  resume, keep-alive comments after `SSE_KEEPALIVE` seconds, an end as soon
  as the client leaves, and the caps, queue, re-checks, and
  `SSE_MAX_LIFETIME` above.
- `domainkit.http.live_events`: domains stream their committed events to
  the clients that may see them, over an event stream
  (`live_events.stream`) or a WebSocket (`live_events.forward`). Each event
  passes the subscription's access rule on its own, goes out without its
  `Personal` fields unless `render` says otherwise, and a client that falls
  more than `LIVE_SEND_QUEUE` events behind is closed as too slow. Events
  reach the connections of the process that committed them (ADR 0057).
- `check` warns, in staging and production, when the application serves
  WebSockets without `WebSocketLimitsMiddleware`, and when
  `LIVE_REAUTH_INTERVAL` is `None`.
- `runserver` and management commands with an `async` handle, `runworker`
  among them, run on uvloop when the new `uvloop` extra is installed.
  `EVENT_LOOP` (`auto`, `asyncio`, `uvloop`) chooses, and
  `domainkit.utils.loops.loop_factory` gives other entry points the same
  loop (ASYNC-25).
- `domainkit.log.BackgroundHandler` and `BackgroundListener`: log records
  go on a bounded queue and a thread writes them, so a blocked stdout,
  file, or socket never stops the event loop. A full queue drops records
  and counts them, and says how many once there is room. `flush_logs()`
  waits for what is queued (ASYNC-10; ADR 0051).
- `domainkit.reporting.flush_reports()` waits for error reports still
  waiting for the reporting thread, as tests do before checking what a
  reporter received; the pytest plugin calls it, and `flush_logs()`,
  after every test.
- Blocking code is found before production (ASYNC-14, R07;
  `docs/runtime.md`, "Finding blocking code"):
  - with `DEBUG`, the application's loop runs in asyncio's debug mode and
    logs every step that holds it for `SLOW_CALLBACK_DURATION` (0.1 s);
  - `pytest --detect-blocking` fails a test that holds its loop that long
    (`--blocking-seconds` to raise the bar);
  - `check` warns about route handlers and dependencies of the installed
    domains written as `def`, which FastAPI runs on its thread pool;
    `domainkit.http.blocking.allow_sync` marks one that must stay sync;
  - projects made by `init` turn on Ruff's `ASYNC` rules.
- `Ledger.append(key, value, unchanged_since=...)` writes only if no
  revision of the key came after the one read, in one step in the ledger
  (immudb's `keyNotModifiedAfterTX` precondition), and raises the new
  `LedgerChanged` otherwise.
- Granian as a supported server: the new `granian` extra, `runserver
  --server granian`, and production commands and limits for uvicorn and
  Granian side by side in `docs/reference.md` ("Server limits"), with
  `--timeout-graceful-shutdown` and keep-alive (ASYNC-27, R12).
- In staging and production, `check` warns when an application that serves
  WebSockets runs under a server that reads messages larger than
  `MAX_REQUEST_BODY_SIZE` before the application can refuse them: uvicorn without a small enough `--ws-max-size`, or Granian
  with WebSockets on. It reads the server's `UVICORN_*` and `GRANIAN_*`
  variables, and a deployed application logs the same warning from the
  server's command line when it starts.
- CI runs the tests of state shared between threads, and of the
  framework's own threads, on free-threaded Python 3.14 (3.14t), with the
  GIL off throughout (R11). The whole suite crashes the 3.14.6t interpreter
  now and then, already at 0.7.0, so it is not run there yet.
- `domainkit.contrib.auth.acurrent_user`, the dependency behind
  `CurrentUser`, which FastAPI awaits instead of calling on its thread
  pool (ASYNC-09). `current_user` stays a plain function.
- `MESSAGING.BREAKER_FAILURES` (5) and `MESSAGING.BREAKER_COOLDOWN` (30 s):
  a broker that keeps failing trips the publisher's circuit breaker, and
  commits leave their messages to the relays, touching neither the
  database nor the broker, until a probe finds the broker answering again.
  It is logged once when it opens and once when it closes;
  `messaging_publisher_breaker_open` shows it, and
  `messaging_left_to_relay_total` counts the messages commits left to the
  relays, by reason (FX-12, N5; ADR 0042).
- `MESSAGING.NOTIFY`: on PostgreSQL, a commit wakes idle workers through
  `LISTEN`/`NOTIFY`, so a message starts right after its commit instead of
  on the next poll, and `POLL_INTERVAL` can be longer. Polling stays as the
  fallback (R20; ADR 0043).
- `MESSAGING.CLEANUP_BATCH_SIZE` (1,000) and `MESSAGING.METRICS_TTL`
  (15 s), below.
- `domainkit.contrib.messaging.Budget`, the concurrency budget `Worker` and
  `BrokerWorkers` share through `budget=`.
- `docs/runtime.md`, "Workers and the outbox".
- Request deadlines (ASYNC-11, R04; `docs/runtime.md`; ADR 0048): each
  HTTP request gets `REQUEST_TIMEOUT` seconds (30) until its response
  starts, through the new `DeadlineMiddleware`. Past them the work is
  cancelled, its unit of work rolled back and its idempotency key
  released, and the request is answered 503 `deadline_exceeded` with
  `Retry-After`, logged once. A route sets its own with
  `Depends(RequestTimeout(seconds))`, or none with `RequestTimeout(None)`;
  streamed responses, background tasks, and WebSockets are not cut off.
- `domainkit.deadlines`, to keep to the deadline anywhere: `remaining()`,
  `within(awaitable, seconds)`, and `async with timeout(seconds)`, bounded
  by the smaller of their seconds and the time left. PostgreSQL
  transactions lower `statement_timeout` to the time left (`SET LOCAL`),
  which `assert_num_queries` does not count.
- Load shedding (`docs/runtime.md`; ADR 0049): `ConcurrencyLimitMiddleware`
  lets each process work on `MAX_CONCURRENT_REQUESTS` requests at once
  (1000); the next wait up to `REQUEST_QUEUE_TIMEOUT` (1 second) behind at
  most `MAX_QUEUED_REQUESTS` (100), then get 503 `overloaded` with
  `Retry-After`. Health and readiness probes and `/metrics` are never
  refused (`CONCURRENCY_EXEMPT_PATHS`). New metrics:
  `http_requests_admitted`, `http_requests_queued`,
  `http_requests_shed_total`, and `http_request_deadlines_exceeded_total`.
- Client-side database timeouts (ASYNC-12): `DATABASES` entries take
  `CONNECT_TIMEOUT` (10 seconds, where asyncpg waited 60) and
  `COMMAND_TIMEOUT` (`STATEMENT_TIMEOUT` plus 5 seconds).
- `PGBOUNCER = True` for databases behind PgBouncer's transaction pooling:
  no statement cache, a unique name for each prepared statement, and the
  timeouts set in each transaction instead of the session. `check` warns
  in staging and production about a database that seems to go through
  PgBouncer without it.
- `domainkit.http.client`, outgoing HTTP calls (R09; the new `httpclient`
  extra; ADR 0050): pooled `HttpClient`s closed with the application,
  each call bounded by a timeout and by the request's deadline, retried
  with jittered backoff only when that is safe, a circuit breaker per
  host, the request id and trace context sent along, answers read up to
  `HTTP_CLIENT.MAX_RESPONSE_BYTES`, and logs without query strings or
  headers. A client made with `guard=True` calls only public addresses,
  checked as each connection opens; `stub(handler)` stubs every call in
  tests.
- `auditseal --late` (and `seal(..., late=True)` and `seal_all(late=True)`)
  seals the audit rows that committed later than `AUDIT.SEAL_LATE_WINDOW`,
  which no run could reach, into the chain, each seal flagged `late`;
  `auditverify` counts them. It reads the whole trail, so the worker never
  runs it on its own (ADR 0047).

### Changed

- Background work runs in a clean context: a `get_or_set` (or `@cached`)
  computation, a readiness round, and settling an `Idempotency-Key` no
  longer carry the first caller's request, actor, language, span, or key
  (FX-03, N2). A cached factory that read `current_request()` or the active
  language must now take them as arguments, in the key. `@cache_page` still
  runs the endpoint as the caller, whose user and language its key holds.
- Resource kinds, and the items of each kind, close at once at shutdown, so
  one that hangs keeps no other open; domain shutdown hooks run within a
  share of the budget, and one that overruns is cut off with a
  `TimeoutError` naming it. `DomainRegistry.lifespan` takes `stop_within`.
- `/ready` checks domains, databases, ledgers, and caches at once: a round
  takes one `READINESS_TIMEOUT` at worst, not four (ASYNC-16).
- Audit sealing looks for late rows `AUDIT.SEAL_LATE_WINDOW` (15 minutes)
  before the newest sealed row instead of a day, so its cost follows what
  is new, not how long the trail is: sealing 10 rows after 320k sealed over
  a day went from 493 to 15 ms on SQLite (FX-04, N6; ADR 0047). A row that
  commits later than the window stays unsealed, and `auditverify` reports
  it; raise the window if your transactions run that long. The chain and
  `auditverify` are unchanged.
- A refused password check's `Retry-After` is the time the hashing queue
  takes to drain, jittered, from 1 to 60 seconds, instead of always 1.
- `DEFAULT_MIDDLEWARE` and the project template list
  `WebSocketLimitsMiddleware`, so WebSockets of projects that set no
  `MIDDLEWARE` get the limits above. List it in an older project's
  `MIDDLEWARE`, after `RateLimitMiddleware`; with `domainkit.contrib.auth`
  installed, listing it before `AuthenticationMiddleware` is refused at
  startup, as it would count addresses rather than users.
- `build_logging_config` writes through `BackgroundHandler`, with a queue
  of 10,000 records (`queue_size`; `None` keeps writing on the caller's
  thread), and the settings `init` writes now configure logging with it:
  text lines, JSON lines in production, at `<PREFIX>LOG_LEVEL`. Lines are
  written a moment after the call; shutdown waits up to 5 seconds for
  them.
- Error reporters run on a reporting thread, in a copy of the caller's
  context, instead of inside the request: `report_error` returns at once,
  and at most 100 reports wait (more are dropped and counted). Shutdown
  waits up to 5 seconds for them. Tests that check a reporter call
  `flush_reports()` first (ASYNC-10).
- `CurrentUser`, a `ResourceRouter`'s unit of work and `FilterSet`, and the
  auth admin's user and group listings no longer hop to FastAPI's thread
  pool on every request: they are awaited, or built, on the loop.
  Domains made by `startdomain` declare `get_unit_of_work` and `caller` as
  `async def`; existing ones keep working, and `check` names them.
- The in-memory rate limiter, `AuthenticationMiddleware`'s
  refused-credential holds, and the password hashing pool's count take a
  lock, so event loops on several threads, as free-threaded Python runs
  them, share them safely (ASYNC-23).
- immudb ledgers answer readiness probes on a thread and a client of their
  own, so a probe no longer waits behind a slow write and reports the
  ledger unready; `close()` waits at most `TIMEOUT` for a busy client,
  which closes when its call returns, and no longer leaves a thread open
  when shutdown cuts it short. Audit anchors are written with
  `unchanged_since`, so a retried anchor, or one that landed after its
  caller gave up, is written at most once (ASYNC-13; ADR 0052).
- TLS contexts are built once per process for each set of TLS settings,
  never on the event loop while it serves: databases' when the application
  is built, RabbitMQ's and Redis's on a worker thread at the first
  connection. Redis connections share one context instead of building
  their own at each connect (ASYNC-21; `docs/runtime.md`, "TLS contexts").
  A process uses renewed certificate files after a restart.
- Relationships given to `map_imperatively` that leave `lazy` at
  SQLAlchemy's default (`"select"`), and the backrefs they make, now raise
  on an unloaded access (`lazy="raise"`) instead of trying a lazy load,
  which async sessions cannot do and which failed later with
  `MissingGreenlet` (ASYNC-22, R19; ADR 0054). `children`, `child`, and
  every relationship that names its `lazy` are unchanged. To upgrade, load
  such a relationship in the query (`selectinload`), pass
  `lazy="selectin"`, or keep lazy loading on purpose with `lazy=True`
  (for `AsyncAttrs.awaitable_attrs` or `run_sync`).
- ADR 0053 records why domainkit stays on FastAPI and Starlette rather
  than Litestar or plain Starlette, with what each costs a request, and
  what would change the decision (R16).
- **`MESSAGING.CONCURRENCY` is one budget for the whole worker process.**
  Every outbox's worker, `runworker --once`, and the deliveries of every
  queue a broker hands over draw from it, so a process runs at most
  `CONCURRENCY` messages at once. A process serving several outboxes or
  queues ran several times as many before; raise `CONCURRENCY` if it
  needs them (R23, ASYNC-19, IND-A4, IND-A5; ADR 0044).
- Relays and the publisher lock what they publish for a short lease, the
  broker's `CONNECT_TIMEOUT` plus `PUBLISH_TIMEOUT` and five seconds, and
  for `REPUBLISH_AFTER` only once the broker confirms. Whatever it did not
  confirm is unlocked at once, also when the publication is cancelled
  (FX-02; ADR 0042).
- At shutdown the publisher gets the time the drain phase always has, a
  fifth of `SHUTDOWN_TIMEOUT` (3 s by default), instead of a fixed five
  seconds. Its flush ends early enough (`RELEASE_TIMEOUT`, or half that
  time if less) for a publication it cuts short to be unlocked before the
  phase ends (ADR 0042).
- Committed messages are published `BATCH_SIZE` at a time, never a whole
  backlog in one statement (N11), and a relay logs one line per round
  instead of one per message.
- The publisher's task is supervised (`domainkit.tasks.supervise`): it runs
  in a clean context instead of the first committing request's, starts
  again after a crash, and ends when idle. Shutdown's drain phase closes
  the publishers, in management commands too; `MessagingConfig` no longer
  closes them in its `shutdown` hook (N12, R22).
- On PostgreSQL the outbox's clock decides what is due and when locks
  expire (`statement_timestamp()`), so workers on hosts whose clocks
  disagree neither run a message twice nor leave it waiting. Under
  `freeze_time` the frozen clock still decides (ASYNC-18; ADR 0043).
- Cleanup runs in a task of each polling or relaying worker, never in the
  claim loop, and deletes `CLEANUP_BATCH_SIZE` rows per statement; a batch
  that fails halves the next, so statement timeouts slow cleanup down but
  never stop it (FX-15, ASYNC-07; ADR 0043).
- Every RabbitMQ call has a deadline: `CONNECT_TIMEOUT` for opening
  channels, declaring, binding, setting the prefetch, and starting or
  stopping consumers, as for connecting (N4).
- The outbox gauges count the table at most once per `METRICS_TTL` in each
  process, and concurrent scrapes share one count (ASYNC-17).
- Workers run their tasks in `asyncio.TaskGroup`s: a failure in a worker's
  own task (a relay, cleanup) ends the worker with the error instead of
  being lost (R15).
- `DEFAULT_MIDDLEWARE`, and the settings `init` writes, list
  `DeadlineMiddleware` and `ConcurrencyLimitMiddleware` right after
  `RequestContextMiddleware`. Projects with a `MIDDLEWARE` of their own add
  them there; until they do, `check` warns in staging and production.
- The SSRF guard of `domainkit.contrib.webhooks` is now
  `domainkit.http.guard`, shared with the HTTP client;
  `domainkit.contrib.webhooks.guard` keeps its names, messages, and codes.
- The uvicorn example in `docs/reference.md` sets `--limit-concurrency
  1200`, above the default cap and queue, so the application refuses
  first and never refuses its probes.
- The idempotency keys table has a new `pinned` column: run
  `makemigrations` and `migrate` in projects that install idempotency. A
  commit on a database other than `IDEMPOTENCY.DATABASE` that raises now
  keeps its key even if nothing was saved, and retries get 409
  `idempotency_response_unavailable` instead of running again (ADR 0020).
- The audit seals table has a new `late` column: run `makemigrations` and
  `migrate` in projects that install audit. On PostgreSQL, seals are dated
  by the database's clock rather than the sealer's.
- Settings that had no upper bound have a generous one, and larger values
  are refused at startup: in `MESSAGING`, `TASK_TIMEOUT` (a day),
  `VISIBILITY_TIMEOUT` (two days), `POLL_INTERVAL` (an hour), `BATCH_SIZE`
  (10,000), `CONCURRENCY` (65,535, the largest prefetch RabbitMQ takes),
  `SHUTDOWN_TIMEOUT` (an hour), `REPUBLISH_AFTER` (a week),
  `RETENTION_SECONDS` (a year), and `CLEANUP_INTERVAL` (a day); in
  `IDEMPOTENCY`, `TTL_SECONDS` (30 days) and `LEASE_SECONDS` (a day); in
  `AUTH`, `HASHING_THREADS` (1,024) and `HASHING_QUEUE` (10,000); and
  `READINESS_TIMEOUT` (60 seconds). Defaults are unchanged.
- `LIVE_REAUTH_INTERVAL` and `LiveLimits(reauth_interval=...)` are at most
  3,600 seconds: a longer interval, which left a revoked token its
  connection for hours, is refused when the settings load or the route is
  defined. `None` still turns re-checks off. `docs/live.md` says what
  re-checks cannot do: a route that opts out keeps revoked tokens,
  single-use credentials fail the first re-check, and blocking work on a
  thread is not cut off at the 10-second bound.
- The logging queue keeps its last tenth for records at `WARNING` and
  above: while a stalled stream drops access lines, security events and
  errors still find room (`domainkit.log.WARNING_RESERVE`; ADR 0051). The
  drop notice counts by level: `Dropped 52 log records (50 INFO, 2
  WARNING): the logging queue was full`.
- `HttpClient(breaker=False)` keeps no circuits. A client's circuits are
  shared by all its callers, so one user's failing URLs on a host opened
  the circuit for every user of a shared guarded client: make one client
  per trust domain, and give one that calls URLs your users chose
  `breaker=False`.
- `HttpClient(guard=True, transport=...)` is refused with `ValueError`: the
  transport would skip the address checks. Tests use `stub()`. A client's
  or a call's `timeout` must be finite.
- Limits have upper bounds, well above their defaults, and settings past
  them fail at startup: `MAX_CONCURRENT_REQUESTS` and `MAX_QUEUED_REQUESTS`
  100,000; `REQUEST_TIMEOUT`, `REQUEST_BODY_TIMEOUT`, and `HTTP_CLIENT`'s
  `TIMEOUT` and `BREAKER_COOLDOWN` an hour; `MAX_BACKOFF` ten minutes;
  `MAX_RESPONSE_BYTES` 1 GiB; and a database's `STATEMENT_TIMEOUT`,
  `LOCK_TIMEOUT`, `IDLE_IN_TRANSACTION_TIMEOUT`, `CONNECT_TIMEOUT`, and
  `COMMAND_TIMEOUT` 2147483.647 seconds, the longest PostgreSQL takes.
- `deadlines.timeout`, `within`, and `Deadline` refuse seconds that are not
  a finite number (NaN, infinity) with `ValueError`; `None` is how to ask
  for no bound. Zero and less still raise `TimeoutError` on entry.
- The SSRF guard always refuses AWS EKS Pod Identity (`169.254.170.23`,
  `fd00:ec2::23`) and the AWS DNS resolver (`169.254.169.253`,
  `fd00:ec2::253`) as cloud metadata addresses, whatever networks are
  allowed.
- `MAX_CONCURRENT_REQUESTS` is documented as what it always was, a cap per
  event loop: a process serving on one loop admits the cap, one running a
  loop per thread admits it on each (ADR 0049).

### Deprecated

- `timeout`, `command_timeout`, and `connect_timeout` in a database's
  `CONNECT_ARGS`: set `CONNECT_TIMEOUT` and `COMMAND_TIMEOUT`. They still
  apply, with a `DomainkitDeprecationWarning`, and are refused from 0.9.

### Fixed

- A keyed request cancelled by a cancel scope (anyio's level-triggered
  cancellation) or a deadline kept its `Idempotency-Key` until the lease
  ran out, since its release was cancelled too. The response is now stored,
  or the key released, in a task of its own, within 5 seconds (R03).
- Without messaging, concurrent claims of new idempotency keys queued on one
  another's purge of the same expired keys; the purge now skips keys
  another request is deleting (`SKIP LOCKED` on PostgreSQL) (N14).
- At midnight UTC, every anonymous audited request waited for the first
  one's insert of the new day's pseudonym key. Sealing now makes the keys
  of today and tomorrow ahead of time, in a transaction of its own (N10).
- A password check whose caller was cancelled freed its place in the
  hashing pool while its thread still hashed, so the work in flight could
  exceed `HASHING_THREADS + HASHING_QUEUE`; a call now keeps its place
  until its hash is done (N7).
- After a lull, the in-memory rate limiter forgot every idle caller in one
  request: 100,000 of them cost that request 32 ms. It forgets at most 64
  per request now (IND-RL).
- The WebSocket message size check no longer copies a text message to
  measure it: ASCII is counted by its length, other text a chunk at a
  time (N9).
- A publication cut short at shutdown no longer leaves its messages locked
  for an hour (`REPUBLISH_AFTER`) while the log says the relay sends them
  (N1).
- A brokered worker whose broker was lost or stalls at shutdown no longer
  skips its running messages' grace period or hangs: stopping the
  consumers has five seconds, and the drain always runs (FX-05, N3,
  ASYNC-06). A delivery that arrives while stopping is given back instead
  of run.
- The in-memory broker's empty queues no longer hold the slots of busy ones
  (IND-A9).
- Publishers and brokers of event loops closed without a shutdown no longer
  keep those loops alive.
- A timeout under half a millisecond (`STATEMENT_TIMEOUT = 0.0004`) no
  longer reaches PostgreSQL as 0, which means no timeout at all.
- A keyed request whose changes committed on a database other than
  `IDEMPOTENCY.DATABASE`, but whose commit raised (its reply lost, or the
  request cancelled while it waited for it), released its
  `Idempotency-Key`, so a retry ran the changes again: a second payment,
  since 0.7.0. A key pinned for such a commit is never released now.
- A brokered worker whose acknowledgement of one message failed with
  aio-pika's own error, as it does once the delivery's channel closed,
  ended, cancelling its other running messages. RabbitMQ's answers that
  fail now raise `BrokerUnavailable`, and the worker logs any answer that
  fails and leaves the message for RabbitMQ to hand out again.
- An audit sealer whose clock ran ahead moved the high-water mark past the
  rows other hosts committed afterwards, which then stayed unsealed, open
  to change unnoticed. On PostgreSQL the mark is now capped by the
  database's clock (ADR 0047).
- A domain shutdown hook that ignored cancellation (a flush behind
  `asyncio.shield`, a retry loop that catches everything) held shutdown
  for good, since it ran inline. Each hook now runs as a task, and one cut
  off at its share is cancelled and left behind, so the hooks and phases
  after it still run.
- Event loops on several threads (free-threaded Python, a loop per thread)
  raced as each new one dropped the closed loops from the registries of
  background tasks, commit publishers, and brokers: a loop could fail with
  a `KeyError`, and on 3.14t the interpreter could crash. Those registries
  take a lock now.
- On PostgreSQL, a periodic slot that every worker queues, and that all
  but one insert skip for its dedupe key, sent a notification per worker,
  each waking every idle worker. Only rows the inserts return notify now.
- `brokers.close_all()`, which shutdown runs, closed no broker since 0.6:
  it called the base class's `close`, which does nothing, rather than each
  broker's own. RabbitMQ connections are closed at shutdown now.
- `ledgers.close_all()` had the same fault: immudb clients and their
  threads were left open at shutdown. Each ledger's own `close` runs now.
- Live events a client may not see no longer fill its buffer: one user's
  commit of more than `LIVE_SEND_QUEUE` events closed every other client
  subscribed to that type with 1013, and told them a burst had happened.
  Too slow now counts only the events the client's rule allows; the others
  wait for the rule in a buffer of their own, 16 times as large. Publishing
  lets the event loop run after each event, so a client that keeps up
  takes a large commit one event at a time.
- The caps on open WebSockets and event streams are counted under a lock.
  With event loops on several threads (free-threaded Python, or a server
  with a loop per thread), slots leaked until the process refused every
  connection, and closing one could raise `KeyError`. Loops that open an
  application's first connections at once now share one count.
- `EventBus.subscribe` checks for a repeat and adds the handler under a
  lock, as do `unsubscribe` and `clear`. Live events subscribed from loops
  on several threads at once could hook themselves onto the bus twice, and
  then sent every committed event to each client twice.
- A `UVICORN_WS_MAX_SIZE` (or `--ws-max-size`) of superscript digits, or of
  more than 4,300 digits, no longer stops a deployed application from
  starting, or `check` from running, with a `ValueError`: a value that
  cannot be read is unknown, and a failure to tell the server is logged.
- `check`'s warning about WebSocket messages the server reads past
  `MAX_REQUEST_BODY_SIZE` now covers uvicorn started by gunicorn
  (`-k uvicorn.workers.UvicornWorker`, or `uvicorn_worker.UvicornWorker`,
  read from the command line or `GUNICORN_CMD_ARGS`) and by `fastapi run`,
  which both read up to 16 MiB whatever `UVICORN_WS_MAX_SIZE` says; it
  says how to set the limit under each. Hypercorn is still not recognised
  (`docs/reference.md`, "Server limits").
- A process forked while another thread was adding a logging handler, or
  flushing the logs, could hang in its child before running anything: the
  child waited for a lock only the parent's thread could let go. The lock
  is now held across the fork, and the child makes a new one (ADR 0051).
- On a stuck log stream, exit took 15 seconds, not the 5 of
  `FLUSH_TIMEOUT`: Python's logging shutdown calls the handler's `flush()`
  and then `close()`, and every wait inside them had its own 5 seconds.
  They now share one deadline, and `close()` does not wait at all once the
  flush has given up.
- A few connections that sent their headers, then their body slowly or
  never, held every slot of `ConcurrencyLimitMiddleware` until
  `REQUEST_TIMEOUT`, so every other request was answered 503, without any
  credentials. A request now lends its slot to the next one while the
  application waits for a chunk of its body, and takes one back through
  the queue when the chunk arrives (503 `overloaded` if none frees in
  time). `RequestBodyLimitMiddleware` answers 408 `request_timeout`, and
  closes the connection, once the body has taken `REQUEST_BODY_TIMEOUT`
  (10 seconds) in all (ADR 0049).
- httpx2 and httpcore2 logged every outgoing call's full URL, query string
  and the secrets in it included, at INFO, a guarded client's too.
  `build_logging_config` sets their loggers to WARNING.
- The guard looked host names up on the event loop's default executor,
  and a lookup went on after the guard gave up on it: names whose DNS never
  answers held up `asyncio.to_thread` and new database connections for as
  long as the system's resolver tried. Lookups now run on 4 threads of the
  guard's own, at most 2 of one host; one past those bounds, or of a host
  whose lookup failed in the last 5 seconds, fails at once, as a
  connection error (ADR 0050). The threads stop at shutdown.
- With `STATEMENT_TIMEOUT = None`, a deadline over 24.8 days failed every
  PostgreSQL transaction (`statement_timeout` out of range), and an
  infinite one raised `OverflowError`: a transaction asks for at most
  2147483647 milliseconds.
- On Linux, guarded clients and webhooks trusted the CAs `SSL_CERT_FILE`
  and `SSL_CERT_DIR` name, though they ignore proxies from the
  environment. They trust `CA_BUNDLE`, or the system's CAs, only.
- `base_url` kept calls on its origin but not under its path: a relative
  URL such as `../admin` or `%2e%2e/admin` reached another path of the
  host. A `.` or `..` segment, spelled out or percent-encoded, now raises
  `UnsafeURL`.
- On free-threaded Python, a client's circuit breaker could let two trial
  calls through at once, or fail with `KeyError`, and the shedding warning
  lost counts: both change only under a lock now.
- Behind `--root-path`, the probes in `CONCURRENCY_EXEMPT_PATHS` were
  counted against the cap and could be refused; paths are compared
  without the root path.

## [0.7.0] - 2026-10-20

### Added

- `SECRET_KEY` and `SECRET_KEY_FALLBACKS`, and `domainkit.signing`, Django's
  `signing`: `Signer`, `TimestampSigner`, and `dumps`/`loads` for compact,
  URL-safe, signed JSON, with HMAC-SHA256 under a key derived for each salt
  and constant-time checks. A new key signs while the old ones still verify,
  so a key can be replaced without logging anyone out. `derive_key` gives
  other uses a key of their own (`docs/reference.md`, "Signing"; ADR 0028).
- `domainkit.contrib.mail`, Django's `django.core.mail` through the outbox:
  `send_mail` and `EmailMessage(...).send(uow)` queue a task with the
  change, so a message goes out if and only if it commits, and the worker
  sends it, retrying up to `MAIL.MAX_ATTEMPTS`. Backends send over SMTP
  (STARTTLS or TLS, with the certificate checked, and timeouts), to the
  console, or to `mail.outbox` for tests. Messages refuse header injection
  and are bounded (DJ-48; `docs/mail.md`; ADR 0029).
- Mail templates: `render_mail("billing/invoice", context, to=[...])` reads a
  subject, a text body, and an optional HTML body from `templates/mail/` in
  domain packages or `MAIL.TEMPLATE_DIRS`, and escapes values in the HTML
  (DJ-49).
- `domainkit.contrib.notifications`: text messages and push notifications
  queued the same way, with `SmsBackend` and `PushBackend` ports for a
  project's provider, and console and memory backends (DJ-50).
- Password reset, email verification, and signing up (DJ-38;
  `docs/auth.md`, "Password reset"), with `domainkit.contrib.auth.recovery`
  and `domainkit.contrib.auth.signup` routers to mount:
  - `POST /auth/password-reset` always answers 202, in the same time,
    whether or not an account uses the address; the worker mails a link
    whose token is signed, expires (`AUTH.PASSWORD_RESET_TIMEOUT`), and
    ends once used or once the user logs in. Confirming it ends every
    session.
  - `AbstractUser.email_verified`, set by a mailed link and cleared when
    the address changes. Run `makemigrations` and `migrate` for the new
    column.
  - `POST /auth/signup`, off until `AUTH.SIGNUP_ENABLED`, takes a username
    and an address, no password, checks them at once, then answers 202
    and mails the address a link (`AUTH.SIGNUP_URL`), or word that the
    username or address is taken. `POST /auth/signup/confirm` with the
    link's token and a password, checked by the validators, makes the
    account, its address verified: until then no account exists, so no
    one but the address's owner learns whether it has one, and whoever
    reads the mail chooses the password, so asking with someone else's
    address gains nothing. A pending signup reserves no username; pending
    signups wait in the new `domainkit_pending_signups` table (run
    `makemigrations` and `migrate`), never in fixtures, and expired ones
    are purged hourly.
  - Requests that send mail count against the new `AUTH.EMAIL_RATE`, and
    token checks against `AUTH.LOGIN_RATE`; resets, verifications,
    signups, and refusals are audited.
- Browser sessions in cookies (DJ-43): `CookieAuthentication` reads an
  opaque token from an HttpOnly, Secure, SameSite cookie that
  `POST /auth/session` sets and `DELETE /auth/session` clears. The
  session and CSRF cookies are named `__Host-dk_session` and
  `__Host-dk_csrf` wherever the prefix holds, so a sibling subdomain
  cannot plant either; names a project sets are kept, and `check` warns
  in staging and production about one without the prefix. Unsafe
  requests it authenticates must come from a trusted origin (their own,
  `ALLOWED_HOSTS`, or `AUTH.CSRF_TRUSTED_ORIGINS`) and send a CSRF token
  signed for the session (`X-CSRF-Token`); others get `403 csrf_failed`,
  which never counts against `RATE_LIMIT` as refused credentials do, so
  another site cannot hold a browser's address. Header-token clients are
  unaffected.
- Two-factor logins (DJ-41; `docs/auth.md`, "Two-factor logins"; the `mfa`
  extra): an authenticator app (TOTP) and single-use recovery codes, from
  `domainkit.contrib.auth.mfa`. Once on, `/login` and `/auth/session`
  answer 202 with a signed challenge that `/auth/mfa/login` (or
  `/auth/session/mfa`) takes with a code. Codes work once, checks are
  throttled per user, turning it off needs the password and a code, and
  secrets are stored encrypted with AES-GCM under a key derived from
  `SECRET_KEY` (ADR 0030). `resetmfa` turns it off for a user who lost it.
  Run `makemigrations` and `migrate` for the new tables. Their tables are
  never in fixtures.
- `domainkit.encryption.SecretBox(purpose)`: AES-256-GCM under a key
  derived from `SECRET_KEY` for each purpose, bound to the value's owner,
  for secrets the database must give back (`docs/reference.md`,
  "Encryption"; the `mfa` extra). Values under a fallback key still
  decrypt, and say so, to be encrypted again.
- Privacy covers users (`docs/auth.md`, "Users' personal data"):
  `AbstractUser`'s username, email, and names are marked `Personal`, so
  `privacy export` and `privacy erase` reach them. Erasing a user also
  deactivates the account, makes its password unusable, deletes its tokens
  and second factor, and keeps its username taken: the name becomes a keyed
  digest that creating a user or signing up checks.
- Scoped personal tokens (DJ-33): `domainkit.contrib.auth.personal_tokens`
  lets users list, create, and revoke their own tokens at `/auth/tokens`,
  shown once (marked `no-store`, so no idempotency key replays one) and
  limited to scopes (permission keys they hold) if they wish. Permission
  rules allow a scoped token only what both its user and its scopes
  allow; `HasScope` and `IsUnscoped` are new rules, and
  `createtoken --scope` makes scoped tokens. Tokens record when they were
  last used, at most every five minutes. Run `makemigrations` and
  `migrate` for the tokens' new columns.
- Client certificates (DJ-44): `ClientCertificateAuthentication` logs in
  the user a certificate names, by its SHA-256 (`addcertificate`) or by its
  subject's common name. The certificate comes from the ASGI TLS extension,
  or from `AUTH.CLIENT_CERT.HEADER`, believed only from the addresses in
  `AUTH.CLIENT_CERT.PROXIES`, never from all of `TRUSTED_PROXIES`; staging
  and production take single addresses there (`docs/auth.md`, "Client
  certificates", has an nginx example).
  `ProxyHeadersMiddleware` keeps the proxy's address in
  `scope["domainkit.peer"]` for this.
- Migration tooling (`docs/reference.md`, "Commands"):
  `makemigrations --empty` writes a revision to fill in by hand, for data
  migrations; `migrate --plan` lists what would run, `--sql` prints it as
  SQL, rendered offline by Alembic, and `--fake` records a revision without
  running it; `squashmigrations` replaces a run of revisions with one that
  keeps the newest id and both directions, and refuses runs it cannot copy
  correctly (branches, helper code, irreversible downgrades) or that a
  database is in the middle of.
- `dumpdata`, `loaddata`, and `flush`, with JSON fixtures written table by
  table, parents first. State never goes in a fixture (the audit trail,
  tokens, the outbox, idempotency keys, webhook subscriptions with their
  signing secrets, and deliveries), `flush` keeps the audit trail,
  and both `loaddata` and `flush` say what they will replace or delete,
  and refuse in staging and production without `--force`. `seed` runs the
  new `DomainConfig.seed()` hook of each installed domain.
- `dbshell` opens `psql` or `sqlite3` on an alias, with the password in
  `PGPASSWORD`, never on the command line, and refuses production without
  `--allow-production`. `diffsettings` lists the settings that differ from
  the defaults, secrets hidden.
- `openapi` prints or writes the OpenAPI schema, and `openapi --diff
  OLD.json` lists the changes that break clients (removed operations or
  success statuses, new required parameters or fields, narrower request
  values, removed or wider response fields) and exits 1 if there are any. With
  `OPENAPI_OPERATION_IDS = "route_name"`, which new projects set, operation
  ids are route names, stable when routers move (ADR 0031).
- API versions and deprecations (`domainkit.http.versioning`):
  `versioned_router("v1")`, and `Deprecation(since=..., sunset=...,
  link=...)` for routers and routes, which sends `Deprecation`, `Sunset`,
  and `Link` headers (RFC 9745, RFC 8594) on every response of those
  routes and marks them deprecated in OpenAPI.
- `ERROR_FORMAT = "problem+json"` answers every error as RFC 9457 problem
  details, with `code`, `request_id`, and `errors` kept as extension
  members, and documents it in OpenAPI (ADR 0032). The default body is
  unchanged.
- `domainkit.debug.DebugToolbarMiddleware`, for development: each response
  gets `Server-Timing` with its SQL time and count, a statement repeated
  `DEBUG_TOOLBAR.REPEATED_QUERIES` times in one request is logged as a
  likely N+1 (its shape only, never values), and a request sent with
  `X-Debug-Profile: 1` can leave a cProfile file. Staging and production
  refuse to start with it; new projects list it in their local settings.
- `domainkit.contrib.flags`: feature flags on for everyone, no one, listed
  users or groups, or a stable percentage of users, and typed dynamic
  settings, stored in the database and cached (ADR 0033). Check them with
  `flag_enabled` or `RequireFlag`, and change them with `manage.py flags`
  or a staff API guarded by permissions; every change is audited.
- Records' history from the audit trail (`docs/contrib.md`, "History"):
  `history(target=...)` or `history(aggregate=("product_id", id))`, with
  each entry's field changes; `auditlog --target` and `--aggregate`; and
  `GET /history` for staff with the new `audit.view_history` permission.
  Personal values stay pseudonyms, also for people who were forgotten.
- Cron schedules: `@periodic(cron="0 3 * * 1-5", tz="Africa/Cairo")` runs
  a task at wall-clock times in a time zone, with a parser of our own
  (lists, ranges, steps, names, macros). Daylight saving time never runs a
  time twice or skips one: a skipped time runs at the end of the gap, a
  repeated one once (ADR 0034). On Windows, install `domainkit[tzdata]`.
- Tasks set their own `timeout`, `max_attempts`, `backoff` (`Backoff`,
  exponential or fixed, capped, with jitter), `retry_on`, and
  `dont_retry_on`, over `MESSAGING`'s (DJ-52). `current_attempt()` tells a
  task which run it is.
- Task `priority` (-100 to 100, higher first, as in Django's tasks),
  `chain(a, b)` to run a task after another succeeds with its result, and
  a per-task `rate` ("10/minute") counted by `RATE_LIMIT_BACKEND` (ADR
  0035).
- `messages --pending`, `--locked`, and `--queue` list waiting, running,
  and published messages; `messages --cancel ID` cancels one no worker
  runs; `messages` shows each queue's lag, and so does the new
  `messaging_outbox_lag_seconds` gauge (DJ-53).
- Outbox messages carry the W3C trace context of their commit, and the
  worker's span continues it; malformed `traceparent` and `tracestate`
  values are dropped (`domainkit.tracing.trace_headers`, `remote_parent`).
- `domainkit.contrib.messaging.testing`, a pytest plugin with
  `captured_events`, `outbox` (`assert_queued`, `run_queued` and
  `arun_queued`), and `execute_deferred`, for sync and async tests.
- `domainkit.contrib.webhooks` sends exposed domain events to subscribed
  URLs through the outbox, so only committed changes are sent. Deliveries
  are signed as Standard Webhooks, retried with backoff, logged per
  attempt, and replayable (`webhooks replay`). URLs must be https and
  resolve only to public addresses, and the checked address is the one
  connected to. Staff manage subscriptions through an admin API; secrets
  are shown once, in answers marked `no-store` that neither caches nor
  idempotency keys keep, never in reprs (nor are URLs, which may hold
  tokens), and stored encrypted under a key derived from
  `SECRET_KEY`, which webhooks require (ADR 0036). Install
  `domainkit[webhooks]`, which brings httpx2 and cryptography.
- `domainkit.http.ratelimit.Throttle`, a FastAPI dependency that limits one
  route, or the routes of one scope, per user, per address, or per key a
  function returns, apart from `RATE_LIMIT` and with the same backends. Over
  the rate, the route answers 429 `throttled` with `Retry-After` (DJ-25;
  `docs/cache.md`, "Throttles for one route").
- `@cache_page` caches what a GET endpoint returns, keyed by path, query,
  language, and the headers it lists, with an `ETag` and 304s for
  `If-None-Match`. Callers with credentials are never served shared
  answers; `vary_on_user=True` keeps an entry per user. Cached pages
  replace the `no-store` default with `Cache-Control` of their own
  (DJ-57; `docs/cache.md`, "Caching whole responses").
- Caches and rate limits on a Redis Sentinel group
  (`redis+sentinel://host-1,host-2/mymaster/0`) or a Redis Cluster
  (`redis+cluster://node-1,node-2`), `rediss+` for TLS, with
  `SENTINEL_PASSWORD` for Sentinels that ask for one. The deployment checks
  hold them to the rules for one server (DJ-58; `docs/cache.md`).
- Error details and validation messages in the caller's language
  (DJ-59; `docs/i18n.md`, ADR 0039): `LocaleMiddleware` picks a language of
  `LANGUAGES` from `Accept-Language` and answers with `Content-Language`;
  domainkit ships English and Arabic. Projects mark their own text with
  `gettext`, `ngettext`, `pgettext`, and their lazy variants
  (`domainkit.i18n`), keep catalogs per domain or in `LOCALE_PATHS`, and
  compile them with `manage.py compilemessages`, which needs no GNU tools
  and checks them (`--check` in CI). New projects install the middleware.
- File storage and uploads (DJ-27; `docs/uploads.md`, ADR 0040):
  `domainkit.storage`, with `FileSystemStorage` and `MemoryStorage`
  configured in `STORAGES`, stores files under random names it makes,
  writes them atomically, and never follows symbolic links.
  `domainkit.http.uploads.save_upload` stores a FastAPI `UploadFile` only
  if its first bytes are of a type the route accepts, stops it at
  `max_size` while it streams, and cleans the client's file name;
  `serve` streams a stored file from a guarded route as a sandboxed
  download. FastAPI's form parser comes with the new `uploads` extra.
- `TIME_ZONE`, with `localtime()`, `localdate()`, and `timezone.override()`
  to show stored UTC times where the business is, and `number_format`,
  `date_format`, `time_format`, and `datetime_format` that write numbers
  and dates as English and Arabic do (DJ-60; `docs/i18n.md`).
- `domainkit.contrib.privacy` (DJ-69; `docs/privacy.md`, ADR 0041) answers
  privacy requests across every installed domain from `Personal` markers
  on aggregate fields: `manage.py privacy export` writes what is held about
  a subject, `privacy erase` erases it through units of work, with a
  `PersonalDataErased` event, and forgets the subject in the audit trail,
  and `privacy purge` applies the retention policies domains declare in
  `DomainConfig.RETENTION`, never on append-only tables. Every operation is
  audited.
- Repositories answer queries (`docs/queries.md`, ADR 0022):
  `filter`, `first`, `count`, `exists`, and `paginate` take criteria built
  from fields, `(F("status") == "open") & (F("total") >= 10)`, with
  Django's lookups, orderings, and named `Specification`s. In-memory fakes
  evaluate them exactly as SQL does (missing values, NULL ordering, the id
  as tie-breaker, exact amounts), and unknown fields or ill-typed values
  fail before any SQL runs (DJ-11).
- `Pagination` and `PageRequest` page any repository over HTTP with
  versioned, typed cursors, or with bounded offsets, and optional counts;
  a tampered cursor is a 422 `invalid_cursor` (DJ-21, ADR 0023).
- `FilterSet` turns `?status=open&total__gte=10&ordering=-placed_at&search=acme`
  into a query, with lookups allowed per field, typed and documented in
  OpenAPI, and bounded; anything else is a 422 `invalid_filter` (DJ-20).
- `add_all` and `remove_all` on repositories, and `update_rows` and
  `delete_rows` on the SQL adapter for changes that deliberately bypass
  aggregates and their events (DJ-14).
- Soft delete: aggregates that inherit `SoftDeletable` are marked deleted by
  `remove`, left out of reads unless `include_deleted=True`, and brought
  back with `restore` (DJ-15).
- `get_for_update(id, nowait=..., skip_locked=...)` and `RowLock` lock rows
  until the commit (`FOR UPDATE` on PostgreSQL, emulated by in-memory
  repositories), and `UnitOfWork.savepoint()` undoes part of a unit of work
  that fails (DJ-18).
- Read replicas: a `DATABASES` entry names its `REPLICAS`, and read-only
  units of work (`readonly=True`) read from them while writes stay on the
  primary (DJ-17, ADR 0024).
- `table_for` derives a table from an aggregate's fields and type hints,
  with `MaxLength` and `Digits` for lengths and amounts, enums stored by
  value, and single-field value objects stored as what they wrap; `children`
  and `child` map the child entities an aggregate owns (DJ-10, DJ-12).
- `AsyncTestClient`, which serves the application in the test's own event
  loop, with its lifespan, and the `async_client`, `async_client_for`, and
  `async_admin_client` fixtures, for async tests (DJ-62). New projects'
  tests show one.
- Factories for aggregates in `domainkit.testing` (DJ-63): `Factory`, with
  `Sequence`, `LazyFunction`, `LazyAttribute`, `SubFactory`, and
  overrides (`price__amount=`). `build()` makes an object in memory;
  `await create()` stores it through a unit of work, in memory or SQL, and
  commits.
- `domainkit.clock` (DJ-64, ADR 0037): `now()`, `today()`, and
  `monotonic()`, the one clock the framework reads, and `freeze_time`, a
  context manager and fixture that stops it or moves it. Token expiry (JWTs
  included), idempotency leases, rate windows counted in the process,
  memory cache lifetimes, and the timestamps of audit entries, events,
  messages, and evidence all follow it. Domain code may import it. The
  database's own `now()` is not frozen.
- `assert_num_queries` and `assert_max_queries` (DJ-65), context managers
  and fixtures that count the SQL statements a block runs, and list them
  when the count is wrong.
- PostgreSQL test databases of their own (N-02, ADR 0038): the plugin
  creates `test_<name>` (or the entry's new `TEST_NAME`), migrates it,
  and drops it after the run; `--keepdb` keeps it for the next one, and
  each pytest-xdist worker gets its own (`test_<name>_gw0`).
- `docs/testing.md`, on the plugin and everything above.
- Resources (DJ-19, ADR 0025; `docs/resources.md`): `ResourceRouter`
  lists an aggregate (with a `FilterSet` and `Pagination`) and reads one,
  and `command_route(Command, service=..., body=...)` runs a command
  through an application service, answering `201` with `Location` when it
  creates one. Resources nest (`parent=`; the path gives a nested
  aggregate's parent, which no `crud` write changes), narrow what each
  caller reaches (`scope=`), and, for reference data only, offer generic
  create, change, and delete (`crud=True`), which record `RecordCreated`, `RecordChanged`,
  and `RecordDeleted`. `ModelActions(Model)` asks for the model permission
  of each route's action, so a command needs `change`, not `add`. A
  resource without a rule fails the deny-by-default check.
- `schema_for(Aggregate, include=, exclude=, name=, write=, partial=)`
  derives request and response schemas from the domain class, with
  `from_domain` (DJ-22): value objects become what they wrap, ids and
  `Reference[XId]` their id type, children nest.
- Partial changes (DJ-23): `PatchModel` fields default to `UNSET`, so a
  field left out differs from one set to null, and `PATCH` routes take
  `application/merge-patch+json`. Commands take `UNSET` for what was not
  sent.
- ETags and conditional requests (DJ-24, N-05): an aggregate's answer has
  `ETag: W/"<version>-<digest>"`, `If-None-Match` answers `304`, and a
  write whose `If-Match` names another version is `412
  precondition_failed`, checked in the transaction that makes the change.
  A resource may require `If-Match` (`428 precondition_required`).
- Field policies (DJ-31): `FieldPolicy(read_only=, visible=, editable=)`
  shows a field, or lets a partial change set it, only for callers granted
  its permission, and OpenAPI says so.
- `Reference[CustomerId]`, an id-only reference to another aggregate:
  `table_for` indexes its column, and `schema_for` describes it.
- `domainkit.http.error_responses(*codes)`, the OpenAPI entries of the
  errors a route answers with.
- `query_route(Query, handler=..., path=...)` serves a CQRS query on a
  resource: its fields from the query string (bounded, unknown parameters
  refused), one aggregate or `{"items": [...]}` back, and what the caller
  may not reach or see left out.
- Batches (DJ-35, ADR 0027): `batch_route(Command, service=...)` serves
  `POST /<plural>/batch` for up to `max_items` items, answering `207` with
  each item's result; `"atomic": true` runs them in one transaction and
  undoes them all if one fails.
- Exports (DJ-34): `ResourceRouter(..., exports=("csv", "ndjson"))` answers
  listings as CSV or NDJSON by `Accept` (`406` when nothing fits), every
  match streamed up to `max_export`; CSV cells that could run as formulas
  are neutralised.
- `domainkit.contrib.objectpermissions` (DJ-30, ADR 0026; `docs/auth.md`,
  "Grants on single objects"): grants of one permission on one object to a
  user or a group, as audited events; `ObjectPermissionBackend` for
  `has_perm(user, perm, obj)` and `HasObjectPermissions`; `grant_permission`
  and `revoke_permission` within what the actor holds; and `VisibleTo`,
  criteria the SQL repositories compile to `EXISTS` and in-memory ones
  read from the grants they are given, with `visible_scope` for resources.
- `domainkit.db.query.register_compiler` compiles criteria of your own.
- `domainkit.contrib.admin` (DJ-46; `docs/resources.md`, "The generic
  admin"): `admin.register(Product, ..., list_display=, filters=, search=,
  commands=[admin.command(...)])` serves a model under the admin's prefix,
  for staff with its model permissions: lists, reads with tags, commands
  run by application services (never raw field edits), queries, and each
  item's history from the audit trail. `GET /admin/meta` describes the
  models, fields, filters, and commands the caller may use, as JSON
  Schema. Users, groups, and permissions keep their own admin.
- `ResourceRouter` takes `list_fields=` (lists show only those fields) and
  `name_prefix=` (route names, hence operation ids), records its
  `operations`, and offers `fetch()` for routes of your own.
- Generators (DJ-01; `docs/resources.md`, "Generators"): `startaggregate`
  adds an aggregate to a domain, every layer and its tests, with fields
  from a registry of kinds (`--field price:decimal:10:2`, `--field
  parent:ref:Category?`; `register_field_type` adds kinds); `addcommand`
  adds a task command (method, event, use case, route, tests), `addquery`
  a query by fields (handler, route, tests), and `addevent` an event with a
  durable handler. Names are checked, files are edited where their syntax
  tree says, and nothing is written unless every edit fits. What they
  generate passes ruff, `mypy --strict`, and its own tests.

### Changed

- **Staging and production need `SECRET_KEY`** (DJ-37): startup fails
  without one, or with one shorter than 50 characters, with fewer than 5
  different ones, or starting with `domainkit-insecure-` or
  `django-insecure-`. Fallbacks are held to the same rules, and the errors
  never quote a key. The production settings that `init` creates read it
  from `<PREFIX>SECRET_KEY`; set it before upgrading a deployment.
- `/auth/me` and the admin API show `email_verified`.
- `IsAdminUser` and `IsSuperuser` refuse credentials limited to scopes,
  and the admin API, `/auth/password`, and `/auth/logout` with
  `everywhere` refuse them altogether: what staff grant is bounded by
  their permissions, never by a token's scopes, and a scoped key must not
  change or lock its account.
- Integrity errors other than a taken value no longer answer 500: a broken
  foreign key is 409 `referenced`, a NULL in a NOT NULL column 422
  `missing_value`, and a refused CHECK constraint 422 `check_violation`,
  on PostgreSQL and on SQLite. A taken value outside a unit of work is a
  409 too. Fields are named, values never are.
- A `DuplicateValue` answers with one `errors` entry per field
  (`loc: ["body", "<field>"]`), and its `fields` are the names the API
  uses: a column's `info={"field": ...}`, else the attribute a mapped class
  keeps it in, else the column's name.
- `shell` is an asyncio console where `await` works at the top level, and
  it imports each installed domain's models, repositories, and units of
  work; `-c` runs code and exits.
- The audit trail gained an index on `target`, for histories. Run
  `makemigrations` and `migrate` in projects that install audit.
- `check` and startup report operation ids that two routes share.
- The outbox has `priority` and `started_at` columns, an index, and a
  `cancelled` status: run `makemigrations` and `migrate` in projects that
  install messaging before deploying.
- `MESSAGING.RETRY_BASE_SECONDS` and `RETRY_MAX_SECONDS` are at most a
  year, and a retry delay no longer overflows after a thousand attempts.
- `messages` prints a `cancelled` count and each queue's lag after the
  counts by status.
- The auth admin's `/users` and `/groups` listings use the new paginator:
  cursors issued before the upgrade are refused once with
  `invalid_cursor`, and the client starts again.
- **On PostgreSQL, the test fixtures no longer use the database the test
  settings name**: they create `test_<name>` on the same server and drop it
  after the run, so the test role needs `CREATEDB`. A role without it can
  create the database once and run with `--keepdb`. SQLite is unchanged.
- The `client` fixture is a `domainkit.testing.TestClient`, a subclass of
  Starlette's whose requests see the caller's context variables, so a
  frozen clock reaches the application.
- JWTs' `exp`, `iat`, and `nbf` are checked by domainkit, on
  `domainkit.clock`, as PyJWT checked them on the host's clock.
- Repositories check the version a request expects (`If-Match`) when they
  hand out an aggregate; outside a resource's route nothing is expected,
  so nothing changes.
- The auth admin's user and group listings and reads are resources: reads
  answer with an `ETag` and `304` for `If-None-Match`. Their bodies are
  unchanged.
- `startdomain` generates a domain on the resource kit (DJ-12): 15 files
  instead of 24, and an API layer of about 90 lines instead of 210. The
  aggregate has a child-entity collection (notes, with `children()`) and an
  id-only reference to its owner (`Reference[OwnerId]`); its tables come
  from `table_for`; its resource pages, filters, and searches the listing,
  tags reads, and takes `PATCH` (a merge patch), `DELETE`, and commands
  that answer with `Location` and honour `If-Match`. The example management
  command and domain settings are gone. In a project laid out as `init`
  makes it, `startdomain` also adds the domain to `INSTALLED_DOMAINS` and
  mounts its router (`--manual` prints the steps instead).
- **Startup refuses `AuthenticationMiddleware` without
  `RequestContextMiddleware`** listed before it, as it already refused the
  two in the wrong order: without a request context no actor is bound, and
  rate limits, idempotency keys, the audit trail, and `@cache_page` could
  not tell users apart. Add `domainkit.http.middleware.RequestContextMiddleware`
  ahead of it (projects from `init` have it).
- **`FilterSet` refuses orderings whose cursors could be too long**, when
  declared: each field of `ordering_fields` and `default_ordering` needs a
  bound (`Annotated[str, MaxLength(n)]` on text, `Digits` on amounts), and
  the default ordering, and the `max_ordering` fields that take most room,
  must fit in `MAX_CURSOR_LENGTH`. The error says what to declare. The cap
  is now 4,096 characters (from 2,048): three text fields of
  `MaxLength(150)`, in any script. `cursor_length(ordering, model)` gives
  the bound of any ordering (ADR 0023).
- **Email addresses are checked** wherever one is taken: creating a user
  (the admin API, `create_user`, `createsuperuser`), changing one, signing
  up, and asking for a reset. An address is one plain ASCII address,
  `user@example.com`, without a display name, comment, or list; anything
  else is refused with `422 invalid_email` (`InvalidEmail`), so mail goes
  to exactly the address an account shows. Addresses compare by their
  ASCII letters alone: on PostgreSQL, a look-alike (the KELVIN SIGN, which
  `lower()` makes a `k`) no longer takes another's signup or reset, and a
  reset skips, and logs by user id, a stored address that cannot take mail
  rather than failing for every account of it. Addresses stored before
  stay as they are.
- `check` also lists warnings that installed domains return from the new
  `DomainConfig.deployment_warnings()`, in staging and production.
- Usernames that start with `erased-`, in any case, are kept for accounts
  privacy erased: signing up, the admin API, `createsuperuser`, and
  `create_user` with any user model refuse them (`422 invalid_username`),
  and erasing a user whose name only starts with `erased-` erases it too.
- `/auth/me` with a token limited to scopes lists only the permissions
  both its user and its scopes allow, and `/auth/email-verification`
  refuses scoped tokens (403).
- Staging and production refuse `AUTH.PASSWORD_RESET_URL`,
  `EMAIL_VERIFICATION_URL`, and `SIGNUP_URL` over `http://`, and `check`
  warns there when `AUTH.LOGIN_RATE` or `AUTH.MFA.RATE` is `None`.

### Fixed

- The in-memory rate limiter lets exactly its limit through at one clock
  reading (a frozen clock). It added seconds to the reading, which rounded
  with the reading's magnitude and with `period / limit`: 8 of 9 a second
  passed, or 1 of 2 where the reading was near a power of two. It now
  counts what a caller owes in requests. A frozen `monotonic()` count also
  starts at a whole second, so ticks of whole seconds add exactly.
- Autogenerated revisions keep SQLAlchemy's own `Interval` and `PickleType`
  columns as they are. An `Interval` was written as `DateTime`, a timestamp
  on PostgreSQL instead of an `INTERVAL`.
- `client_for` and `admin_client` work in async tests. They called
  `asyncio.run`, which fails inside a running event loop (N-01).
- Clients from `client_for` and `admin_client` run on the `client`
  fixture's event loop. Each of their requests started an event loop of its
  own, with a database engine nothing closed (ASYNC-24).
- `privacy export` and `privacy erase` (and `export_subject`,
  `erase_subject`) refuse an id spelled otherwise than it prints where
  domains name people by UUID or integer: an upper-case or braced UUID, one
  without dashes or with `urn:uuid:`, or `042`, `+42`, ` 42`. Such a subject
  matched the person's UUID or integer columns but not the same id in text
  columns or audit keys, and the erasure still reported success. The
  message gives the form to use.
- `@cache_page` keys entries by the scheme and host too, as Django's
  `cache_page` keys absolute URLs. A page whose answer depends on the host
  (a tenant chosen by `Host`, a link built with `url_for`) was served to
  every host and scheme from the entry the first request filled.
- `@cache_page` counts the credentials an authentication middleware
  accepted (`request.auth`) even when no actor is bound. A user logged in
  by a cookie or a client certificate, behind `AuthenticationMiddleware`
  without `RequestContextMiddleware`, sent no `Authorization` header and
  had no actor, so a page without `vary_on_user` stored their answer as
  public and served it to everyone.
- A page always answers with its cursor. One sort value longer than about
  1,500 bytes (an 800-letter Arabic title) made `encode_position` refuse
  the cursor, so every page that ended on it was a 500. Cursors going out
  are no longer refused; `FilterSet` bounds them when declared instead
  (see Changed), and one that is still too long, from a value longer than
  its field declares, is logged and refused when it comes back.
- Amounts in cursors are written in plain notation. Amounts of seven or
  more places, such as zero at eight (`0E-8`), were written with an
  exponent, which decoding refused, so the page after one was a 422
  `invalid_cursor`.
- `dumpdata --output` writes a new file only its owner can read (mode
  `0600`), and refuses a path that exists, a symbolic link too, as
  `privacy export --output` does. It wrote with the umask's mode (`0644`
  usually) a fixture that can hold personal data and password hashes, and
  followed a link planted where it would go. Delete an old fixture before
  dumping again.
- `FilterSet` bounds amounts by their field's `Digits` (40 digits either
  side of the point without), so an amount out of range is a 422
  `validation_error`. `?price__gte=1e999999999` reached the database
  driver, which could not send it to PostgreSQL: a 500.
- `FilterSet` leaves `<name>__<lookup>` alone for every name it does not
  filter, as it leaves other parameters. A field of the model it did not
  filter was a 422 naming the field, and an unknown name passed, so a
  client could list the model's fields (`password`, `deleted_at`) one
  guess at a time.
- A route's own `rule=` that looks at objects (`HasObjectPermissions`, a
  rule with `has_object_permission`) is asked about the aggregate, on
  command, batch, and query routes and the admin's commands and queries.
  It was asked only whether the request may proceed, so any logged-in
  user ran the command on any object. A query answering several
  aggregates leaves out those the rule refuses.
- `visible_scope` (and `visible_to(..., request=)`) matches nothing for
  credentials whose scopes leave the permission out. A token scoped to
  something else saw every object its user may see.
- `crud=True` creates keep to the `FieldPolicy`: `read_only` fields are
  not in the body, and fields in `editable` need their permission, as in
  a `PATCH`. A caller allowed to add set protected fields.
- `crud=True` creates and changes stay in the caller's `scope`: one that
  would put the aggregate out of the caller's reach (another tenant's) is
  `403 permission_denied`, and the transaction rolls back.
- Fields hidden from a caller by `visible` are not theirs to set, by
  `PATCH`, a `PatchModel` command, or a generic create (`403
  field_not_editable`); they could overwrite what they could not see.
- A use case that commits without loading the aggregate `If-Match` names
  writes nothing: the unit of work refuses the commit. The request failed
  after the commit, with the stale write stored.
- The generic admin refuses any user model (a subclass of
  `AbstractBaseUser`), `Group`, and `Permission`, whatever the `label=`,
  and a `label=` that names another model than the class's. A swapped
  user model registered and showed its password hash and permissions.
  `schema_for` refuses fields holding a password hash unless excluded.
- CSV exports guard formulas behind spaces of any kind, line breaks, and
  invisible characters, and in full-width and small forms (`＝`, `﹣`).
  NDJSON escapes U+0085, U+2028, and U+2029, which split a line for some
  readers.
- Deleting an object's row deletes the grants on it, so an object stored
  later with the same id does not inherit them. `delete_rows` still
  leaves them (docs/auth.md).
- `/admin/meta` leaves out the nested schemas only hidden fields used.

## [0.6.2] - 2026-10-19

### Added

- `domainkit.contrib.auth.mark_public`, which marks a mounted application
  (a `StaticFiles`) or a Starlette endpoint public on purpose, as `Public`
  does for FastAPI routes.

### Changed

- Run uvicorn with `--no-proxy-headers` (`docs/reference.md`, "Server
  limits"), so `TRUSTED_PROXIES` alone decides whom `X-Forwarded-For` is
  believed from: uvicorn reads it itself otherwise, and its
  `FORWARDED_ALLOW_IPS="*"` lets any client choose its address. The
  documented command also adds `--no-server-header`.
- `docs/auth.md` says what the per-account login limit costs (anyone can
  hold one user's logins back), and that a WebSocket handshake counts as a
  `GET` for `IsAuthenticatedOrReadOnly` and `ModelPermissions`.

### Fixed

- Deny by default covers every route (ADR 0021). Mounted applications and
  Starlette's own `Route` and `WebSocketRoute` were skipped, so a mounted
  FastAPI application, or a `StaticFiles`, was served to anyone without
  being listed. Applications mounted with routes are now checked route by
  route, and what takes no dependencies is listed (`MOUNT /static`) unless
  marked with `mark_public`. **This may stop an application from starting
  in staging and production** until such mounts are marked or guarded:
  there is no safe way to tell which were meant to be public.
- An address held back for refused credentials could still find out which
  guess was right when a project's own class reads them from another
  header than `Authorization` (an `X-API-Key`): wrong guesses got 429, and
  the right one was served. Such credentials now get the same 429 while the
  address is held, even when they hold.
- Two staff demoting, deactivating, or deleting the last two active
  superusers at once could both succeed, leaving none: each counted two.
  The count now locks the superusers' rows until the commit, so the second
  waits for the first and sees one (PostgreSQL).
- `IdempotencyMiddleware` stores and replays header values as the Latin-1
  bytes ASGI defines them as. A stored header that was not UTF-8 (a
  `Location` with an accented letter) raised once the response had gone
  out, and the key was never answered.

## [0.6.1] - 2026-10-19

### Fixed

- The audit trail's seals (`docs/contrib.md`):
  - A row holding a lone surrogate (which JSON can escape) no longer stops
    sealing for good, and such a value in a personal field no longer fails
    the transaction that records it. Digests of every other row, and every
    other pseudonym, are unchanged. Evidence refuses such facts as not
    plain JSON.
  - A host whose clock runs ahead no longer stops anchoring for good (one
    anchor dated in the future held every later one back) or leaves the
    rows written before a future-dated row unsealable.
  - `auditverify` fails when anchoring stopped: seals that no anchor covers
    a day past `AUDIT.ANCHOR_EVERY` (`Report.unanchored`, and `verify`'s
    new `every`).
- Clients behind trusted proxies can no longer choose their address, and
  so their rate limit, login throttle, and the address the audit trail
  records: every line of `X-Forwarded-For` now counts, not only the first,
  which the client sends itself when a proxy adds a line of its own
  (HAProxy's `option forwardfor`). `X-Forwarded-Proto` is read at the
  client's place, not from its left, which the client could set. Hops with
  a port (`203.0.113.9:4711`, `[2001:db8::1]:443`) and IPv4 addresses
  mapped into IPv6 (`::ffff:10.0.0.2`) are understood, where they used to
  put every caller in the proxy's count.
- The production settings `init` creates ask for `TRUSTED_PROXIES`, so
  callers behind a load balancer are no longer all counted, and throttled,
  as one. Staging and production refuse a network that holds every address
  (`0.0.0.0/0`, `::/0`), and `check` warns about a rate limit without
  trusted proxies.
- `Require(HasObjectPermissions(...))` no longer lets anyone in, anonymous
  callers included, where a route never checked an object. The rule now
  needs an active user who logged in, as it says; each object is still
  checked with `check_object_permissions`. The deny-by-default check
  counted such routes as guarded.
- `Require(...)` and `AuthenticatedUser` work on WebSocket routes. They
  failed every handshake with an internal error (close code 1011), even
  for users they allow; a refused handshake now gets the same 401 or 403
  response as a request.
- Refused tokens are rate limited: they were answered before
  `RateLimitMiddleware` counted anything, so one address could try tokens
  without limit, each one a database lookup (2,400 a second in the stress
  test). They now count per address against `RATE_LIMIT`; past it the
  address gets 429, and its credentials are refused unread until
  `Retry-After`. Opaque tokens not of the issued form are refused without
  a lookup.
- The per-username login limit counts the account: look-alike names that
  find the same account under NFKC (full-width or mathematical letters)
  each had a count of their own. Password changes have their own count per
  user, so someone else's failed logins no longer stop a user changing
  their password.
- Throttled logins are audited once per count and period, not each time:
  a flood of attempts wrote a row per attempt to the append-only trail.
- Logging in as a user without a usable password (created without one, or
  with a hash no configured hasher reads) costs one hash, like a wrong
  password, so response times no longer tell such accounts apart.
- Idempotency kept working tokens: a login or refresh sent with an
  `Idempotency-Key` stored its response, tokens and all, in
  `domainkit_idempotency_keys` for a day (for good without messaging),
  against "the table never holds a working token". `/auth/login` and
  `/auth/refresh` now answer `Cache-Control: no-store` (as OAuth 2 asks),
  and such responses are never stored: a retry gets 409
  `idempotency_response_unavailable`.
- Callers without an actor who authenticate with another header than
  `Authorization` or `Cookie` (an `X-API-Key`) shared keys behind one
  address, so one could be replayed another's response. Their keys are
  apart now, by the new `IDEMPOTENCY.CREDENTIAL_HEADERS`. Keys sent
  without an actor before the upgrade are not found after it.
- A refusal (a 4xx) that committed nothing is no longer stored, so a retry
  runs again once the caller has logged in or the conflict is gone, and
  keyed requests to paths that do not exist store nothing. Without
  messaging, which purges expired keys hourly, each new key now deletes up
  to 100 expired ones; they used to stay until their key came back.
- Database errors that are not bugs no longer answer 500 nor go to the
  error reporters:
  - A request that waits past `POOL_TIMEOUT` for a connection, or whose
    statement `STATEMENT_TIMEOUT` or `LOCK_TIMEOUT` cancels, or that loses
    to a deadlock or a serialization failure, gets 503 `database_busy`
    with `Retry-After: 1`.
  - A value the database refuses (a NUL character, which anyone could send
    to `/auth/login`; text too long; a number out of range) gets 422
    `invalid_value`.
  - Network databases wait 10 s for a pooled connection, not 30, unless
    `POOL_TIMEOUT` says otherwise.
- With `LOG_PARAMETERS` off, the `DETAIL` PostgreSQL adds to constraint
  errors (`Failing row contains (...)`) is dropped: it repeated the row's
  values, personal data included, in logs and error reports.
- A flood of `/ready` probes runs one round of checks at a time: each
  probe that missed the cache ran every check itself (500 probes, 500
  rounds; behind a busy pool, failing probes took replicas out of
  rotation). A result is now reused for `READINESS_CACHE_SECONDS` from
  when its round ended, not began.
- `RedisBackend` lets requests through when Redis refuses the count (out of
  memory, a read-only replica after a failover), as it does when Redis is
  down: every request got a 500. Redis is then skipped for the cache's
  `FAILURE_COOLDOWN`.
- `http_requests_total` and the other request metrics count methods
  other than the nine standard ones as `OTHER`: servers that let any
  method through let callers make a label each.
- The admin API counts what every backend in `AUTH.BACKENDS` grants when
  staff change a user, and what the change itself would grant. Staff with
  `change_user` could take over a user whose permissions came from another
  backend (a role or directory backend) by setting their password. While
  other backends are configured, only superusers change inactive users.
- Deactivating a user deletes their tokens: reactivating them used to bring
  back every session, including a stolen one.
- The last active superuser can no longer be demoted, deactivated, or
  deleted (`409 last_superuser`).
- A JWT refresh token used twice, the sign of a stolen one, is logged as a
  security warning and audited (`RefreshTokenReused`), besides ending its
  login as before.
- Logins that upgrade the same password's hash at once no longer refuse
  each other with 409 `concurrent_update`: the new hash is stored without
  the user's version, and only over the hash that was checked, so a
  password changed meanwhile stays.
- The pytest plugin's database fixtures, and `restore_snapshot`, refuse
  settings whose `ENVIRONMENT` is not `"test"`. Without `domainkit_settings`
  they used to migrate the development database down to base and delete
  every row.
- Snapshots connect as the schema owner (`MIGRATION_URL` when set), as
  emptying append-only tables needs, and quote table names properly: a
  name holding `"` broke the statement that turns triggers off. An
  in-memory `MIGRATION_URL` becomes the same test file as `URL`.
- Personal data in the audit trail (`docs/contrib.md`):
  - A `Personal` marker on an optional field (`Annotated[str, Personal(...)]
    | None`) was ignored, and the value stored in clear; such fields are
    now pseudonyms. A marker inside a field (in a `list[...]`, or on a value
    object's own fields) raises `TypeError` instead of being ignored.
  - The worker no longer keeps, logs, or reports the values a pydantic
    validation error quotes: such errors become `InvalidData`, naming fields
    and rules only. A task's refused arguments used to be stored in
    `last_error` for as long as the dead letter was kept.
  - Work no request queued (periodic tasks, messages from commands) is
    audited as `system`, not `anonymous`.
- Settings keep their secrets:
  - `repr(settings)` and its dumps hide domain settings (`AUTH`, `EVIDENCE`,
    ...), whose keys (`JWT.SIGNING_KEY`, `SUBJECT_KEY`) they showed in clear.
  - `Env` errors no longer quote the value, which may come from a `_FILE`
    secret, nor chain the error that did.
  - A URL whose password holds `/` is refused without quoting it; the port
    Python read was part of the password.
- Infinity and NaN are refused in every setting and by `Env.float`:
  `STATEMENT_TIMEOUT=inf` failed at the first connection, and an infinite
  `MESSAGING.SHUTDOWN_TIMEOUT` never ended a shutdown.
- `CONNECT_ARGS` cannot turn a timeout off by spelling it differently
  (`STATEMENT_TIMEOUT`, `-c lock-timeout=0`, `--lock-timeout=0`): PostgreSQL
  reads setting names in any case, and `-` as `_`.
- `startdomain` refuses a plural that would name an existing command
  (`startdomain partition`, `startdomain message`, `--plural check`): the
  generated command silently replaced it.
- `makemigrations` refuses a message that could end the revision's
  docstring (triple quotes, a backslash, more than one line).
- `ExactDecimal` (`docs/databases.md`):
  - A value with more places or digits than the column holds is compared
    exactly (`where(price > Decimal("9.995"))`, `in_`, `between`) instead
    of failing the query with a 500, on every database.
  - On SQLite, an amount added to, subtracted from, or compared with an
    amount of another scale, or an integer column, is counted in the same
    units: `price > rate` compared cents with ten-thousandths, and
    `price + quantity` added a count to cents.
- Evidence: a record read under a key that does not end with its own id,
  or listed by `for_subject` under a prefix while about another subject, is
  `EvidenceTampered`. Anyone with the ledger's write credentials could
  copy a real record under another key or subject, and it read as intact.
  Keys from an earlier `NAMESPACE` or `SUBJECT_KEY` still read.
- The worker runs a durable handler only for the event types it is
  subscribed to; an outbox row pairing it with another event is
  dead-lettered instead of handing it an event it does not expect.
- A WebSocket message over `MAX_REQUEST_BODY_SIZE` closes the connection
  with 1009 (message too big) and is logged as a security event: messages
  were limited only by the server (16 MiB for uvicorn). The application is
  told the client left.
- Releases run one at a time and are never cancelled halfway
  (`release.yml` concurrency).

## [0.6.0] - 2026-10-18

### Added

- Routes deny by default (ADR 0017, `docs/auth.md`): with auth installed,
  every route must say who may call it, with `Require(...)`, a
  `CurrentUser` or `AuthenticatedUser` parameter, or the new `Public`.
  `check` lists the routes that do not; development and tests log them,
  and staging and production refuse to start. `AUTH.REQUIRE_ROUTE_RULES =
  False` turns this off. Routes that read the user also need
  `AuthenticationMiddleware`, and startup reports them while it is missing.
- `DomainConfig.check_application(app)`, a hook that reports problems with
  the built application, as above.
- The admin API, `domainkit.contrib.auth.admin.router`: staff list, create,
  change, and delete users and groups, set passwords, end sessions, and
  grant groups and permissions. Each endpoint needs staff (or a superuser)
  and its model permission. Only superusers make or change superusers, and
  other staff grant only the permissions they hold and cannot change users
  or groups that hold more. Changes are audited (`UserUpdated`,
  `UserDeleted`, `GroupDeleted` are new events). Custom user models work:
  staff see only the fields a model lists in `EDITABLE_FIELDS` and
  `READ_ONLY_FIELDS` and change only the first, so a new field such as a
  `risk_flag` stays out of the admin API until listed. Values are checked
  against their type annotations, and `clean_field()` tidies them.
- `client_for` and `admin_client` in `domainkit.testing`: clients that
  authenticate as new users with chosen permissions, or as a superuser.

- Requests are authenticated (ADR 0016, `docs/auth.md`):
  `AuthenticationMiddleware` sets `request.user` and makes the user the
  request's actor, so rate limits, idempotency keys, logs, and the audit
  trail are per user. Authentication classes (`AUTH.AUTHENTICATION_CLASSES`):
  opaque tokens by default, stored as digests and revocable at once, and
  JSON Web Tokens with rotating refresh tokens through the new `jwt` extra.
- `domainkit.contrib.auth.api.router`: log in (throttled by `AUTH.LOGIN_RATE`,
  refusals audited), refresh, log out (here or everywhere), `/me`, and
  password changes that end the user's other sessions.
- Route rules modelled on Django REST framework's permission classes:
  `IsAuthenticated`, `IsAdminUser`, `HasPermissions`, `ModelPermissions`,
  `HasObjectPermissions`, and more, combined with `&`, `|`, `~`, and checked
  by the FastAPI dependency `Require`; `CurrentUser` and `AuthenticatedUser`.
- The `createtoken` and `cleartokens` commands, and an hourly purge of
  expired tokens with messaging.

- `domainkit.contrib.auth` and `domainkit.contrib.contenttypes`, Django's
  users, groups, and permissions for REST APIs (ADR 0015, `docs/auth.md`):
  permissions per content type (`<domain>.<action>_<model>`, and those a
  class declares in `Meta`) created by `migrate`; groups; superusers;
  backends with object permissions; a swappable user model
  (`AUTH.USER_MODEL`, `AUTH.USER_TABLE`), including users who log in with
  their email; and the `createsuperuser` and `changepassword` commands.
- Password hashing with Django's hashers and formats (PBKDF2 by default,
  scrypt, and Argon2 through the new `argon2` extra), re-hashed on login
  when settings change and run off the event loop, and Django's four
  password validators, with its list of 20,000 common passwords.
- `DomainConfig.migrated(connection, database)`, a hook `migrate` calls
  after upgrading each database (Django's `post_migrate`), and
  `DomainConfig.holds_table(table)`, which keeps tables a domain no longer
  uses out of migrations.
- `domainkit.management.base.run_async`, for sync commands that reach the
  database between prompts.

### Changed

- The `Ledger` port has a new abstract method, `create(key, value)`: write
  revision 1 of a new key, or raise the new `LedgerKeyExists`. Custom ledger
  adapters must implement it.
- New projects (`domainkit init`) install content types and auth, list
  `AuthenticationMiddleware`, and mount `/auth` and `/admin/auth`; their
  test settings use the fast password hasher.
- Domains generated by `startdomain` guard every route with its model
  permission (`<domain>.view_<model>`, `add_`, `change_`), and their tests
  call as a superuser (`admin_client`) and check 401 and 403. Projects
  generated earlier need auth installed to use them.
- The login and refresh endpoints are marked `Public`.
- `changepassword` ends every token of the user.
- Run `makemigrations` and `migrate` in projects that install auth: tokens
  have a table, `domainkit_tokens`.
- Evidence (ADR 0018): staging and production need the new
  `EVIDENCE.SUBJECT_KEY`, a secret of 32 characters or more kept for as
  long as the evidence. `subject_digest`, `evidence_key`, and
  `LedgerEvidenceStore` take the subject key.

### Fixed

- The audit trail was not tamper-evident: the tables' owner could drop the
  append-only triggers, rewrite rows, and restore them unnoticed. Rows are
  now sealed into a hash chain (`domainkit_audit_seals`, by the worker every
  `AUDIT.SEAL_EVERY` or by `auditseal`), each chain's head is anchored on a
  ledger (`AUDIT.LEDGER`, immudb) at most once per `AUDIT.ANCHOR_EVERY`, and
  `auditverify` reports changed or missing rows, broken links, rewritten
  anchors, and rows never sealed. `protect(op, audit_seals)` makes the seals
  append-only too. Run `makemigrations` and `migrate` for the new table
  (`docs/contrib.md`, "Tamper evidence").
- The audit trail kept personal data forever: usernames and clients'
  addresses went into an append-only table, which an erasure request cannot
  touch. They are now pseudonyms (an HMAC with a random key of the person
  they are about), and forgetting a person deletes their key, so their
  pseudonyms can no longer be linked to them: `auditforget <user id>`, or
  `forget()`. Anonymous callers' addresses belong to one key per day, which
  `auditforget --anonymous-days N` drops. Event fields are classified with
  the new `domainkit.ddd.Personal` marker, and `record()` takes `personal`
  details. Run `makemigrations` and `migrate` for the new
  `domainkit_audit_keys` table (`docs/contrib.md`, "Personal data").
- SQLite lost digits of amounts: it keeps `NUMERIC` as a float, so
  `12345678901234567.89` came back as `12345678901234568.00`, silently, in
  the default development and test database. The new
  `domainkit.db.ExactDecimal(precision, scale)` column is `NUMERIC` on
  PostgreSQL and whole minor units on SQLite, and gives the same results on
  both for comparisons, ordering, sums, and arithmetic with plain numbers.
  It refuses floats and values it would have to round (`docs/databases.md`,
  "Exact amounts").
- Tests saw what earlier tests committed: the `domainkit.testing` plugin
  migrated the database once per session and never emptied it, so results
  depended on test order, and the tests `startdomain` generates had to
  filter rows and raise limits. The new `db` fixture puts every database
  back as `migrate` left it before each test (the rows `migrate` wrote, such
  as permissions, stay), and `client`, `client_for`, and `admin_client` use
  it. On PostgreSQL this works with the audit trail's append-only triggers.
- Work done over a WebSocket was audited as `"system"`: request context was
  bound for HTTP only, so the authenticated user never became the actor of
  the audit trail, logs, or outbox headers, and connections had no request
  id or access log line. WebSocket connections now run in a request context
  (method `WS`), the request id is sent with the accept, and each connection
  is logged when it ends. An error before the accept closes it with 1011
  rather than reaching the server. WebSocket handshakes were not rate
  limited either: each now counts as a request, and one over the limit gets
  the 429 as a denial response, or a 1013 close where the server cannot
  send one.
- Evidence refused `Decimal` amounts and accepted floats, the wrong way
  round for money: `facts={"amount": Decimal("10.00")}` raised, while
  `{"amount": 1e21}` was hashed into the receipt as `1e+21`. A `Decimal` is
  now written as a fixed-point string (`"10.00"`), and floats are refused
  anywhere in the facts, with a `ValueError` naming where; non-finite
  decimals are refused too. Records written with floats before still read
  and verify, and evidence read from a record writes those same bytes, so a
  record already queued in the outbox is recorded unchanged.
- A value that broke a unique constraint answered 500 `internal_error`:
  only lost optimistic-locking races were translated, so two requests that
  both checked a username before either committed failed the second with an
  unhandled `IntegrityError`. A unique or primary key violation, at commit
  or at an earlier flush in the unit of work, now raises `DuplicateValue`
  (`domainkit.ddd`), a 409 with the code `duplicate_value` that names the
  constraint and fields but never the values. A constraint, or its column,
  can name its own subclass with `info={"duplicate": ...}` for a code of its
  own; auth's usernames and group names raise `UsernameTaken` and
  `GroupNameTaken`, which are now `DuplicateValue` subclasses.
- Stopping a worker could leave messages locked for minutes. `SIGTERM` waited
  for running messages with no deadline (`TASK_TIMEOUT` is 240 seconds), so
  platforms killed the worker first, and a cancelled worker skipped the wait
  altogether: either way the messages stayed hidden until
  `VISIBILITY_TIMEOUT` and the attempt counted. Running messages now get
  `MESSAGING.SHUTDOWN_TIMEOUT` (20 seconds); then, or on a second signal,
  they are cancelled and go back to the outbox, due at once and with the
  attempt given back. Brokered workers do the same with their deliveries.
- Shutdown stopped at the first resource that failed to close: an error
  disposing one database left the others, the caches, and the brokers open,
  and a hung close stalled the rest. Every cache, database, ledger, and
  broker is now closed even when another fails, each kind within five
  seconds, and failures are logged. Management commands close ledgers too.
- A cache outage multiplied the load on the database: while a cache failed,
  `get_or_set` and `@cached` called the factory once per caller, so a
  stampede on a hot key ran the query once for every request. Concurrent
  callers now share one computation while the cache fails too, and its
  value is not written back after a failed read.
- Closing a cache left its computations running, writing to a closed store
  after shutdown. `close()` now cancels them before closing the store, and
  callers still waiting compute their own value. Caches also close before
  databases, ledgers, and brokers, which their computations use.
- With a broker, every write waited on it: publishing a commit's messages
  ran inside the request, after the commit, so a slow or stopped RabbitMQ
  added up to its connect and publish timeouts to each write. Each commit
  also built a new worker, which declared the exchange and queues again.
  Commits now hand their messages to a background publisher per event loop
  and return. It keeps one worker per outbox, so queues are declared once,
  and stops taking messages past 10,000 waiting, leaving them to the
  relays. The messaging app's shutdown gives it five seconds to finish.
- RabbitMQ brokers used for the first time by several requests at once
  opened a connection and a publishing channel for each, and kept only the
  last. A lock now makes them share one.
- `CONNECT_ARGS` could turn database TLS and timeouts off unseen. It
  replaced the driver arguments derived from the settings, so a deployment
  with `SSLMODE = "verify-full"` passed the deployment checks while
  `CONNECT_ARGS = {"ssl": False}` connected in plain text, and adding any
  `server_settings` (asyncpg) or `options` (psycopg) dropped the statement,
  lock, and idle timeouts. `CONNECT_ARGS` is now added to the derived
  arguments: `server_settings` and `options` are merged with the timeouts,
  and setting what `SSLMODE`, the TLS files, or a timeout already set is
  refused with an `ImproperlyConfigured` naming the setting to change. The
  check runs when the application is built, before any query.
- Recording the same evidence twice at once could look like tampering:
  `record` read the key, then appended, so concurrent writers both saw it
  missing and both appended. The key had two revisions, and `verify()`
  raised `EvidenceTampered`. The ledger now writes the key only if it is
  new (`Ledger.create`, a `keyMustNotExist` precondition on immudb), so one
  writer creates it and the others get its receipt, or an
  `EvidenceConflict` if their record differs.
- A keyed request whose client disconnected mid-upload ran on the part of
  the body that had arrived, as if it were all of it, and the result was
  stored under the key, so the client's retry with the whole body got 422.
  `IdempotencyMiddleware` now stops at the disconnect: no key is claimed
  and nothing runs.
- A crash left an idempotency key in progress for a day (ADR 0020): every
  retry got 409 until the key expired. Keys are now leased for
  `IDEMPOTENCY.LEASE_SECONDS` (60 by default) under a random token. Once
  the lease ends, a retry takes over a key whose request died before
  committing, and gets 409 `idempotency_response_unavailable` if it
  committed. A request that ran past its lease and lost its key cannot
  commit: its unit of work fails with 409 `idempotency_key_taken_over`.
  The idempotency table has new `token` and `locked_until` columns: run
  `makemigrations` and `migrate`.
- An idempotency key could run a request twice (ADR 0019): the key was
  released whenever the response was not stored (a 5xx, an exception, or a
  body over `MAX_RESPONSE_BYTES`), even after the request had committed its
  changes, so the retry made them again. A SQL unit of work that commits
  during a keyed request now marks the key committed in the same
  transaction (right after it, on another database), and a committed key is
  never released. A retry whose response could not be kept gets 409
  `idempotency_response_unavailable`. The idempotency table has a new
  `committed_at` column: run `makemigrations` and `migrate`.
- Evidence could keep personal data forever (L4): any subject was stored
  as written, and keys used a plain SHA-256 of it, so a guessed email
  address found its records. Subjects must now be internal ids (letters,
  digits, and `_ . : / -`), which refuses email addresses, names, and
  phone numbers with a `+`. Keys use an HMAC-SHA-256 of the subject under
  `EVIDENCE.SUBJECT_KEY`.
- A release could be published from any `v*` tag after only the unit tests
  (L3). `release.yml` now refuses tags on commits that are not on `main`,
  runs the whole CI workflow on the tagged commit (lint, types,
  integration, coverage, build, pip-audit, gitleaks), and publishes the
  wheel and sdist that CI built and smoke-tested. The `pypi` environment's
  reviewer and the `v*` tag ruleset remain GitHub settings; see
  `docs/versioning.md`.
- The production settings made by `init` published the API docs, sent no
  HSTS header, and had no rate limit (L2). They now turn the docs off
  (`API_DOCS`), send HSTS for a year (`SECURE_HSTS_SECONDS`), and allow each
  caller 300 requests a minute (`RATE_LIMIT`), each changed by an environment
  variable; the base settings list `RateLimitMiddleware`, which does nothing
  until `RATE_LIMIT` is set. In staging and production, `check` now warns
  about each of the three when it is weak.
- `ALLOWED_HOSTS` wildcards accepted malformed `Host` values (L1): with
  `*.example.com`, `evil.com/.example.com` (or with `?`, `#`, `@`) passed,
  because only the end of the value was compared. As in Django, a `Host`
  must now be a name, an IPv4 address, or a bracketed IPv6 address, with an
  optional numeric port; anything else is refused with `400 invalid_host`.
- A short database outage stopped `runworker`, and could leave broker
  messages stuck (M5). The polling worker and the relay ended on the first
  failed query, cancelling the work in hand; with RabbitMQ, a delivery whose
  outcome could not be written was never answered and kept a consumer slot,
  so after `CONCURRENCY` such errors the consumer took no more work. Workers
  now log outages, wait longer after each failure in a row (up to a minute),
  and carry on; every delivery is acknowledged or requeued; and a message
  whose outcome could not be written runs again once its lock expires. A
  periodic task whose queueing failed is no longer skipped for its interval.
- The in-memory rate limiter could slow every request and grow without
  bound (M4): past 100,000 callers it rescanned them all on each request,
  about 11 ms each, and kept those still counting. It now keeps callers in
  the order they were last seen, forgets idle ones as it goes, and keeps at
  most 100,000: about 0.01 ms per request. IPv6 clients are counted per /64
  (`RATE_LIMIT_IPV6_PREFIX`), by the rate limit and the login throttle, so
  changing address within one customer's network no longer escapes them.
- Rate limits and idempotency keys were per client address even for
  logged-in users, so users behind one address shared a limit, and one could
  be replayed another's response (M3). With `AuthenticationMiddleware` they
  are per user; without an actor, idempotency keys are also scoped by a hash
  of the request's `Authorization` and `Cookie` headers.
- A streamed body over `MAX_REQUEST_BODY_SIZE` sent with an
  `Idempotency-Key` got a 500 and was reported as an unhandled error;
  `RequestBodyLimitMiddleware` now answers 413 for middleware that reads
  bodies outside FastAPI.

## [0.5.0] - 2026-10-14

### Added

- Workers on RabbitMQ (ADR 0014): `BROKERS` by alias (`amqp://`,
  `amqps://`, or `memory://`, through the new `rabbitmq` extra) and
  `MESSAGING.BROKER`. Commits publish their messages at once
  (`PUBLISH_ON_COMMIT`), workers relay the rest and run what the broker
  delivers, and `runworker --no-relay` workers only consume. The outbox
  stays the record of every message, so retries, delays, dead letters, and
  `messages` work as before.
- `DomainConfig.committed(uow)`: a hook that runs after each SQL unit of
  work commits; its failures are reported and never fail the commit.
- Queues: `@task(queue=...)` and `@periodic(..., queue=...)`, and
  `runworker --queue` to run only some queues, with or without a broker.
- `domainkit.broker`: the `Broker` port, `MemoryBroker`, and the RabbitMQ
  adapter (durable direct exchange, quorum queues, persistent mandatory
  messages, publisher confirms).
- The `broker` command: `check` connects, `declare` creates the queues.
- `MESSAGING.REPUBLISH_AFTER`, deployment checks for brokers (TLS,
  certificate checks, a user other than `guest`, no `memory://`), and the
  metrics `messaging_relayed_total` and `messaging_deliveries_skipped_total`.

### Changed

- The outbox has a `queue` column. Run `makemigrations` and `migrate` in
  projects that install messaging.

### Fixed

- A message whose worker died during its last attempt was claimed again
  forever; it is now dead-lettered after `max_attempts`.

## [0.4.0] - 2026-10-14

### Added

- Caches (ADR 0012): `CACHES` by alias, with `memory://` (per process,
  least recently used first out), `redis://` and `rediss://` (Redis or
  Valkey, through the new `redis` extra), and `dummy://`. `default` is a
  memory cache unless set.
- `domainkit.cache.caches[alias]`: `get` and `set` with typed reads, `add`,
  `get_many`, `set_many`, `delete_many`, `incr`, `touch`, `clear` (its own
  namespace only), and `get_or_set`. Values are JSON, never pickled; an
  entry that no longer fits its type reads as a miss.
- `get_or_set` and `@cached` share one computation among concurrent misses,
  refresh hot entries early (XFetch, `EARLY_RECOMPUTE`), and compute values
  when the cache fails. A failed cache is skipped for `FAILURE_COOLDOWN`.
- `invalidate_on(Event, keys)` deletes entries when a domain event is
  published after commit.
- `domainkit.http.ratelimit.RedisBackend` (ADR 0013): rate limits shared by
  every replica, run as GCRA in Redis on the server's clock, in the cache
  named by the new `RATE_LIMIT_CACHE`. Requests pass if Redis fails.
- The `cache` command: `check` pings caches, `clear` empties them.
- Deployment checks: a Redis cache on another host needs `rediss://`,
  certificate checks, and a password or client certificate.
- `/ready` checks caches whose `READINESS` is on; metrics
  `cache_lookups_total` and `cache_errors_total`.
- The testing plugin empties memory caches before every test.

### Changed

- The layer rules forbid `redis` in the application layer, as they forbid
  the other database libraries. Use `domainkit.cache` there.

## [0.3.0] - 2026-10-14

### Added

- Several databases of two kinds (ADR 0008): SQL databases in `DATABASES`
  (PostgreSQL, SQLite), and ledgers in the new `LEDGERS` setting
  (`immudb://`, `memory://`).
- `DATABASE_ROUTING` sends each domain's tables and units of work to a
  target. Each target keeps its own migration history in
  `MIGRATIONS_DIR/<target>`, and `makemigrations`, `migrate`, and `check`
  cover every target (`--database` picks one).
- Sharding (ADR 0009): `SHARDS` groups of SQL databases sharing a schema,
  split by shard key over fixed hash buckets, with optional bucket `RANGES`
  and `PINNED` keys. `SqlAlchemyUnitOfWork(shard_key=...)`,
  `domainkit.db.routing.router`, `bucket_for`, and `for_each_shard`.
- PostgreSQL range partitioning (ADR 0010):
  `domainkit.db.partitioning.partition_by_range`, partitions created by
  `migrate` and by the new `partitions` command (`--prune` drops old ones),
  and ignored by `makemigrations`.
- Ledgers (ADR 0011): the `domainkit.ledger` port with `ImmudbLedger`
  (verified operations, TLS, signed states; the new `immudb` extra) and
  `MemoryLedger`. `/ready` checks ledgers.
- `domainkit.contrib.evidence`: canonical, receipted evidence records on a
  ledger, idempotent by id, with tampering detection, durable recording
  through the outbox (`defer_evidence`), and the `evidence` command.
- `runworker --database`, `messages --database`, and `auditlog --database`.
- `DomainConfig.databases(router)`: where an app keeps its tables.

### Changed

- The outbox and the audit trail are created in every database that hosts a
  domain. Units of work on any database can defer tasks, and their events are
  audited there; before, other databases were refused (messaging) or skipped
  (audit).
- `runworker` runs one worker per outbox, every hosting database by default.
- `startdomain` tags generated tables with `info={"domain": ...}`, so
  routing moves them with their domain.
- `SqlAlchemyUnitOfWork.database` defaults to `None`: follow
  `DATABASE_ROUTING` for the domain that defines the subclass. The resolved
  alias is `uow.alias`.

### Fixed

- The audit protection docstring said the table owner was exempt from the
  triggers; they refuse every role, as `docs/contrib.md` says.

## [0.2.0] - 2026-10-14

### Added

- `domainkit init <name> [directory]` creates a project that passes `check`
  and its tests as it is: base, local, test, and production settings, the
  root router, the ASGI application, `manage.py`, `.env`, and a first test.
  The package now installs a `domainkit` command to run it.

## [0.1.1] - 2026-10-14

### Fixed

- `domainkit.testing` needed pytest and httpx2 without declaring them, so
  the quick start's `pytest` step failed on a fresh install. They now come
  with the new `testing` extra: `pip install "domainkit[testing]"`.

## [0.1.0] - 2026-10-14

First version, extracted from a production service template.

### Added

- Django-style project structure: settings modules validated at startup,
  `INSTALLED_DOMAINS` with `DomainConfig`, `ROOT_ROUTER`, `MIDDLEWARE`, and
  `manage.py` commands (`check`, `startdomain`, `makemigrations`, `migrate`,
  `showmigrations`, `runserver`, `shell`).
- Environment variables prefixed from the project name, `.env` files, and
  `<NAME>_FILE` secrets.
- DDD building blocks: `ValueObject`, `Entity`, `AggregateRoot`,
  `DomainEvent`, `Command`, `Query`, `Repository`, `UnitOfWork`, `Page`, and
  business errors mapped to HTTP statuses.
- Layer rules between and within domains, enforced by `check`.
- Async SQLAlchemy persistence: one engine per alias and event loop,
  imperative mapping, optimistic locking with `version` columns, UTC
  timestamps, hidden bound values, libpq TLS options, server-side timeouts.
- Migrations configured from settings: per-domain tables, `--check`,
  `--merge` for parallel branches, reversible-revision testing, and refused
  downgrades in staging and production without `--allow-data-loss`.
- HTTP: one error format, request ids, access logs without query strings,
  security headers, CORS, allowed hosts, body size limits, trusted proxy
  headers, rate limiting (GCRA), health and readiness probes, and keyset
  pagination with opaque cursors.
- Observability: JSON logs with trace ids, Prometheus metrics labelled by
  route template, OpenTelemetry spans, and `ERROR_REPORTERS`.
- `domainkit.contrib.messaging`: transactional outbox, durable event
  handlers, background and periodic tasks, and a worker with retries,
  dead letters, and metrics.
- `domainkit.contrib.audit`: audit trail of committed events and explicit
  records, with database triggers that make it append-only on PostgreSQL.
- `domainkit.contrib.idempotency`: `Idempotency-Key` replay for unsafe
  requests.
- `domainkit.deprecation.DomainkitDeprecationWarning` and the deprecation
  policy.
- `domainkit.testing`: a pytest plugin with migrated `database` and `client`
  fixtures, used by the tests `startdomain` generates.

[Unreleased]: https://github.com/karimmattar/domainkit/compare/v3.1.0...HEAD
[3.1.0]: https://github.com/karimmattar/domainkit/compare/v3.0.2...v3.1.0
[3.0.2]: https://github.com/karimmattar/domainkit/compare/v3.0.1...v3.0.2
[3.0.1]: https://github.com/karimmattar/domainkit/compare/v3.0.0...v3.0.1
[3.0.0]: https://github.com/karimmattar/domainkit/compare/v2.17.0...v3.0.0
[2.17.1]: https://github.com/karimmattar/domainkit/compare/v2.17.0...v2.17.1
[2.17.0]: https://github.com/karimmattar/domainkit/compare/v2.16.0...v2.17.0
[2.16.0]: https://github.com/karimmattar/domainkit/compare/v2.15.3...v2.16.0
[2.15.3]: https://github.com/karimmattar/domainkit/compare/v2.15.2...v2.15.3
[2.15.2]: https://github.com/karimmattar/domainkit/compare/v2.14.0...v2.15.2
[2.15.1]: https://github.com/karimmattar/domainkit/commit/6f5e933d87655a0ab25d3dfcf92f1e124fc13d6a
[2.15.0]: https://github.com/karimmattar/domainkit/commit/9a8ee0e3b793c5d941639d361da8ee39b468a045
[2.14.0]: https://github.com/karimmattar/domainkit/compare/v2.13.0...v2.14.0
[2.13.0]: https://github.com/karimmattar/domainkit/compare/v2.12.0...v2.13.0
[2.12.0]: https://github.com/karimmattar/domainkit/compare/v2.11.0...v2.12.0
[2.11.0]: https://github.com/karimmattar/domainkit/compare/v2.10.0...v2.11.0
[2.10.0]: https://github.com/karimmattar/domainkit/compare/v2.9.0...v2.10.0
[2.9.0]: https://github.com/karimmattar/domainkit/compare/v2.8.2...v2.9.0
[2.8.2]: https://github.com/karimmattar/domainkit/compare/v2.8.1...v2.8.2
[2.8.1]: https://github.com/karimmattar/domainkit/compare/v2.8.0...v2.8.1
[2.8.0]: https://github.com/karimmattar/domainkit/compare/v2.7.0...v2.8.0
[2.7.0]: https://github.com/karimmattar/domainkit/compare/v2.6.0...v2.7.0
[2.6.0]: https://github.com/karimmattar/domainkit/compare/v2.5.0...v2.6.0
[2.5.0]: https://github.com/karimmattar/domainkit/compare/v2.4.0...v2.5.0
[2.4.0]: https://github.com/karimmattar/domainkit/compare/v2.3.0...v2.4.0
[2.3.0]: https://github.com/karimmattar/domainkit/compare/v2.2.1...v2.3.0
[2.2.1]: https://github.com/karimmattar/domainkit/compare/v2.2.0...v2.2.1
[2.2.0]: https://github.com/karimmattar/domainkit/compare/v2.1.2...v2.2.0
[2.1.2]: https://github.com/karimmattar/domainkit/compare/v2.1.1...v2.1.2
[2.1.1]: https://github.com/karimmattar/domainkit/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/karimmattar/domainkit/compare/v2.0.0...v2.1.0
[2.0.0]: https://github.com/karimmattar/domainkit/compare/v1.8.0...v2.0.0
[1.8.0]: https://github.com/karimmattar/domainkit/compare/v1.7.1...v1.8.0
[1.7.1]: https://github.com/karimmattar/domainkit/compare/v1.7.0...v1.7.1
[1.7.0]: https://github.com/karimmattar/domainkit/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/karimmattar/domainkit/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/karimmattar/domainkit/compare/v1.0.0...v1.5.0
[1.0.0]: https://github.com/karimmattar/domainkit/compare/v0.12.1...v1.0.0
[0.12.1]: https://github.com/karimmattar/domainkit/compare/v0.12.0...v0.12.1
[0.12.0]: https://github.com/karimmattar/domainkit/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/karimmattar/domainkit/compare/v0.10.1...v0.11.0
[0.10.1]: https://github.com/karimmattar/domainkit/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/karimmattar/domainkit/compare/v0.9.3...v0.10.0
[0.9.3]: https://github.com/karimmattar/domainkit/compare/v0.9.2...v0.9.3
[0.9.2]: https://github.com/karimmattar/domainkit/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/karimmattar/domainkit/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/karimmattar/domainkit/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/karimmattar/domainkit/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/karimmattar/domainkit/compare/v0.6.2...v0.7.0
[0.6.2]: https://github.com/karimmattar/domainkit/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/karimmattar/domainkit/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/karimmattar/domainkit/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/karimmattar/domainkit/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/karimmattar/domainkit/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/karimmattar/domainkit/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/karimmattar/domainkit/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/karimmattar/domainkit/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/karimmattar/domainkit/releases/tag/v0.1.0
