# Public API: the other optional apps

Every `domainkit.contrib` app but auth: accounting, admin, approvals, audit,
content types, evidence, flags, idempotency, limits, mail, messaging,
notifications, object permissions, privacy, and webhooks ([contrib.md](../contrib.md)). Part of
the [public API](../api.md), under its compatibility policy.

## `domainkit.contrib.accounting`

A double-entry ledger: accounts, journal entries, holds, periods, reconciliation.

- `CAPTURE_SOURCE`: The source of the entries captures post; each one's reference is the hold's id.
- `REVERSAL_SOURCE`: The source of reversing entries; each one's reference is the reversed entry's id.
- `Account`: An account of the chart: one currency, one type, open or closed.
- `AccountClosed`: An account was closed: it takes no more postings or holds.
- `AccountCodeTaken`: Another account has that code.
- `AccountId`: An account's id (a `UUID`).
- `AccountNotEmpty`: Closing an account that still has a balance, or holds.
- `AccountNotFound`: No account has that id or code.
- `AccountNotOpen`: A posting or a hold on an account that is closed.
- `AccountOpened`: An account was opened.
- `AccountReconciled`: An account's statement lines were matched to its postings (FIN-90).
- `AccountStatus`: Whether an account takes postings.
- `AccountType`: What an account counts, which decides its normal balance.
- `AccountingSettings`: How the ledger posts, holds, and reconciles; every key is optional.
- `AccountingUnitOfWork`: One transaction on the ledger, wherever `accounting` is routed.
- `CaptureHold`: Post the hold's amount (or `amount`, less) out of its account into another.
- `CloseAccount`: Close an account with nothing on it.
- `ClosePeriod`: Close a period: no entry may be dated in it afterwards.
- `EarlierPeriodOpen`: Closing a period while one before it is still open.
- `Entry`: A posted journal entry: balanced lines, never changed once posted.
- `EntryAmount`: What one entry moved on one account: its debits and its credits there.
- `EntryId`: A journal entry's id (a `UUID`).
- `EntryNotFound`: No journal entry has that id.
- `EntryNotReversible`: Reversing a reversal: it would move the money of the entry it undid again.
- `EntryPosted`: A journal entry was posted; `reverses` names the entry it undoes.
- `Hold`: An amount reserved on an account until it is captured, released, or expires.
- `HoldFinished`: A hold was captured into an entry, released, or expired (`status`).
- `HoldId`: A hold's id (a `UUID`).
- `HoldNotActive`: Capturing or releasing a hold that was captured, released, or has expired.
- `HoldNotFound`: No hold has that id.
- `HoldPlaced`: An amount was reserved on an account.
- `HoldStatus`: Where a hold is: reserving, or finished one of three ways.
- `InsufficientFunds`: A change that would take an account that may not go negative below zero.
- `InvalidAmount`: An amount that is not one of its currency: unknown, inexact, or not positive.
- `InvalidEntry`: An entry that cannot be posted as written: its lines, or its accounts.
- `InvalidStatement`: A statement that cannot be imported: its format, or one of its lines.
- `Line`: One line of an entry to post: an amount on one side of one account.
- `NoOpenPeriod`: No accounting period covers the entry's date (`REQUIRE_PERIOD`).
- `OpenAccount`: Open an account of the chart.
- `OpenPeriod`: Open an accounting period from `starts_on` to `ends_on`, both included.
- `Period`: Dates entries may be booked on, from `starts_on` to `ends_on` included.
- `PeriodClosed`: An accounting period was closed: no entry may be dated in it any more.
- `PeriodId`: An accounting period's id (a `UUID`).
- `PeriodNameTaken`: Another period has that name.
- `PeriodNotFound`: No accounting period has that id.
- `PeriodNotOpen`: An entry, or a new period, dated on or before the end of a closed period.
- `PeriodOpened`: An accounting period was opened.
- `PeriodStatus`: Whether a period takes entries.
- `PeriodsOverlap`: A new period whose dates another period covers, or that ends before it starts.
- `PlaceHold`: Reserve `amount` on an account, once per `source` and `reference`.
- `PostEntry`: Post a journal entry, once per `source` and `reference`.
- `Posting`: One line of a posted entry: an amount on one side of one account.
- `ReferenceReused`: A source and reference that name an entry or a hold made otherwise.
- `ReleaseHold`: Make a hold's amount available again, without posting anything.
- `ReverseEntry`: Post the entry that undoes another, dated `booked_on` (default: today).
- `Side`: A posting's side.
- `StatementImported`: A statement's lines were imported for an account (FIN-90).
- `TrialBalance`: Every account with a balance or movements in a period, and the totals.
- `UnbalancedEntry`: An entry whose debits and credits differ in some currency.
- `capture_hold`: Capture a hold into an entry; capturing it again returns it as captured.
- `close_account`: Close an account whose balance is zero and that holds nothing.
- `close_period`: Close a period, once the postings dated in it so far have committed.
- `defer_entry`: Post `command`'s entry once `uow` commits, through the outbox, once.
- `expire_holds`: Release every active hold whose time is up, each in its own transaction.
- `general_ledger`: The postings dated in a period, streamed as CSV or JSON, with totals.
- `open_account`: Open an account; another with the same code is `account_code_taken`.
- `open_period`: Open a period; one whose dates another covers is refused.
- `place_hold`: Reserve an amount on an account, or return the hold placed under its reference.
- `post_entry`: Post a balanced entry, or return the one posted under its reference before.
- `release_hold`: Release a hold; one released or expired already is returned as it is.
- `reverse_entry`: Post the reversal of an entry: each of its postings on the other side.
- `trial_balance`: The trial balance of a period: every account with a balance or movements.
- `verify_ledger`: Check the books: entries balance, balances and held amounts add up.

## `domainkit.contrib.accounting.api`

The ledger over HTTP: accounts, entries, holds, periods, reports, reconciliation.

- `accounts`: The chart of accounts: list, read, open, close, and reconcile.
- `entries`: Journal entries: list, read, post, and reverse; never change or delete.
- `holds`: Holds: list, read, place, capture, and release.
- `periods`: Accounting periods: list, read, open, close, and their reports.
- `router`: Every route of the ledger, to mount under a prefix of the project's.

## `domainkit.contrib.accounting.hooks`

Hook points the ledger offers other apps (ADR 0101).

- `on_post_entry`: Check an entry before `post_entry` posts it: `(command)`; raising refuses it.
- `on_stage_entry`: See every entry as it is booked: `(uow, entry, accounts)`; raise to refuse it.

## `domainkit.contrib.accounting.reconciliation`

Reconciliation: external statements matched to the ledger's postings.

- `Break`: Something a reconciliation left unmatched.
- `ByAmountAndDate`: A line and a posting of the same amount and currency, near in date, alone.
- `ByReference`: A line and a posting with the same reference, amount, and currency, near in date.
- `CsvStatement`: A statement as CSV text, with a header row.
- `Imported`: What `import_statement` did: lines stored, and lines it had already.
- `MatchingRule`: A way to pair statement lines with postings (`ACCOUNTING.MATCHING_RULES`).
- `PostingItem`: An unmatched posting on the account, as rules see it.
- `Reconciled`: What `reconcile` did: matches by rule, and the breaks left.
- `StatementItem`: An unmatched statement line, as rules see it.
- `StatementLine`: One line of an external statement, as a source reads it.
- `StatementSource`: Where statement lines come from: a file, a bank's API.
- `breaks_of`: The breaks the account's last reconciliation left, by date.
- `import_statement`: Store `source`'s lines for an account; a line stored before is skipped.
- `reconcile`: Match an account's statement lines to its postings; record matches and breaks.

## `domainkit.contrib.accounting.reports`

Reports of a period: the trial balance and the general ledger, as CSV and JSON.

- `GENERAL_LEDGER_FORMAT`: What a general ledger's JSON says it is (`format`).
- `TRIAL_BALANCE_FORMAT`: What a trial balance's JSON says it is (`format`).
- `CurrencyTotal`: What one currency's rows add up to: zero `net`, in balanced books.
- `LedgerProblem`: Something `verify_ledger` found wrong with the books.
- `PeriodSummary`: The period a report is of.
- `TrialBalance`: Every account with a balance or movements in a period, and the totals.
- `TrialBalanceRow`: One account's line: its balance before the period, its movements, and after.
- `general_ledger`: The postings dated in a period, streamed as CSV or JSON, with totals.
- `trial_balance`: The trial balance of a period: every account with a balance or movements.
- `verify_ledger`: Check the books: entries balance, balances and held amounts add up.
## `domainkit.contrib.approvals`

Maker-checker: commands that run only once other people approve them.

- `CAPTURE_HOLD`: The guarded action of a hold's capture over its currency's threshold.
- `GRANT_SUPERUSER`: The guarded action of making a user a superuser.
- `HOLD_ORDER`: The `order` approvals' checks of admin changes register with (since 2.7).
- `IMPERSONATE`: The guarded action of acting as a user in the admin API.
- `POST_ENTRY`: The guarded action of postings over their currency's threshold.
- `REACTIVATE`: The guarded action of making a user who holds access active again (since 2.7).
- `REVERSE_ENTRY`: The guarded action of a reversal over its currency's threshold.
- `SET_GROUPS`: The guarded action of adding a user to groups in the admin API.
- `SET_GROUP_PERMISSIONS`: The guarded action of granting a group permissions in the admin API (since 2.7).
- `SET_PASSWORD`: The guarded action of setting a user's password in the admin API.
- `SET_PERMISSIONS`: The guarded action of granting a user permissions in the admin API.
- `SET_STAFF`: The guarded action of making a user staff in the admin API.
- `AlreadyDecided`: This person approved or rejected the request already (409).
- `ApprovalGiven`: One person approved a request; `approvals` of `required` so far.
- `ApprovalNotNeeded`: No policy asks for approval of this command: call it directly.
- `ApprovalPending`: A guarded command called directly was submitted for approval instead (403).
- `ApprovalRequest`: A command that runs only once enough people other than its maker approve it.
- `ApprovalRequired`: A guarded command was called directly: it runs only once approved (403).
- `ApprovalsSettings`: How requests wait, who approves them, what is guarded; every key optional.
- `ApprovalsUnitOfWork`: One transaction on the requests, wherever `approvals` is routed.
- `ApproveRequest`: Approve a request, as `approver`, holding the `fingerprint` they saw.
- `CancelRequest`: Withdraw a request, as its `maker`.
- `Decision`: One person's approval or rejection of a request, and what they saw.
- `FingerprintMismatch`: What was approved is not what the request holds.
- `GrantSuperuser`: Make a user a superuser: they hold every permission.
- `Guard`: A guarded use case: its command, its service, and its policies.
- `HeldGroup`: A group a `SetGroups` adds, as it was when the change was asked.
- `Impersonate`: Act as a user, for `reason`, in the admin API.
- `InterestedParty`: Whoever the command is about may not approve or reject it.
- `InvalidArguments`: A command's arguments do not make the command, or are too large.
- `MakerCannotDecide`: Whoever submitted a request may not approve or reject it.
- `MakerNotAllowed`: Whoever submitted the command may not make it (any more).
- `NotTheMaker`: Only whoever submitted a request may cancel it.
- `Policy`: Who approves a command, how many of them, and for how long it waits.
- `PolicyRemoved`: The request's guard or policy no longer exists: it is neither decided nor run.
- `Reactivate`: Make a user who holds access active again, in the admin API (since 2.7).
- `RejectRequest`: Reject a request, as `approver`, for `reason`.
- `RequestApproved`: A request has its approvals; its command is queued to run.
- `RequestCancelled`: The maker withdrew a request.
- `RequestExecuted`: An approved command ran.
- `RequestExpired`: A request's time ran out before its approvals came.
- `RequestFailed`: An approved command was refused when it ran; `error` is the refusal's code.
- `RequestId`: A request's id (a `UUID`).
- `RequestNotFound`: No approval request has that id.
- `RequestNotPending`: The request was approved, rejected, cancelled, or has expired.
- `RequestRejected`: One person rejected a request, with a reason (kept on the request).
- `RequestStatus`: Where a request is: waiting, decided, or run.
- `RequestSubmitted`: A maker submitted a command for approval.
- `RequestTampered`: The request was changed outside the application: its seal does not hold.
- `SetGroupPermissions`: Grant a group permissions, and take others away, in the admin API.
- `SetGroups`: Add a user to groups, and take them out of others, in the admin API.
- `SetPassword`: Set a user's password, or make it unusable, in the admin API.
- `SetPermissions`: Grant a user permissions, and take others away, in the admin API.
- `SetStaff`: Make a user staff, in the admin API (`PATCH /users/{id}`).
- `SubmitRequest`: Submit a guarded command for approval: its action, its arguments, its maker.
- `Threshold`: Amounts, one per currency, over which a policy applies.
- `UnknownAction`: No guarded command has that name.
- `Verdict`: What one person decided about a request.
- `approve_request`: Approve a request; the approval that completes it queues its command.
- `approved`: Whether `command` is the approved command of `action` being run.
- `approvers_of`: The active users who may decide `request` now: whom to tell of it.
- `cancel_request`: Withdraw a pending request, as its maker.
- `current_run`: The approved command being run here, if any.
- `execute_request`: Run an approved request's command, once (the task `EXECUTE`).
- `expire_requests`: Expire the pending requests whose time is up; how many there were.
- `fingerprint`: SHA-256 of the action and the arguments, as canonical JSON (64 hex digits).
- `guard`: Register the guard of a use case decorated `requires_approval(action)`.
- `guards`: Every registered guard, by action.
- `held_groups`: The groups `names` names, as a command holds them: by id, with their grants.
- `named_keys_held`: The keys `NAMED_PERMISSIONS` names that `user` holds, directly or by group.
- `record_approval`: Approve a request, asking for no authorization: for the project's own code.
- `record_cancellation`: Withdraw a request, asking for no authorization: for the project's own code.
- `record_rejection`: Reject a request, asking for no authorization: for the project's own code.
- `record_submission`: Submit a command, asking for no authorization: for the project's own code.
- `refuse_if_guarded`: Refuse `action` done outside approvals, if a guard is registered for it.
- `reject_request`: Reject a request for a reason; one rejection ends it.
- `requires_approval`: Guard a use case: called directly, it needs no approval, or is refused.
- `submit_command`: Store `command` of the guard `action` as a pending request of `maker`'s.
- `submit_request`: Store a guarded command, given as JSON arguments, as a pending request.

## `domainkit.contrib.approvals.api`

Approval requests over HTTP: submit, list, read, approve, reject, cancel.

- `requests`: Approval requests: list, read, approve, reject, and cancel.
- `router`: Every route of the requests, to mount under a prefix of the project's.

## `domainkit.contrib.approvals.rules`

Who may decide a request: its policy's approvers, and the rule approving asks.

- `ApproveAction`: With `APPROVALS.APPROVE_ACTION` on: the approval holds its own authorization.
- `CancelAction`: With `APPROVALS.CANCEL_ACTION` on: the withdrawal holds its own authorization.
- `IsApprover`: One of the people a request's policy lets decide it.
- `MayApprove`: The rule approving a request asks for besides its approvers: a step-up, say.
- `RejectAction`: With `APPROVALS.REJECT_ACTION` on: the rejection holds its own authorization.
- `RequestActions`: The rules of each route of the requests (`ModelActions`' protocol).
- `SubmitAction`: With `APPROVALS.SUBMIT_ACTION` on: the submission holds its own authorization.
- `configured_rule`: `APPROVALS.APPROVE_RULE`, imported: a rule instance, or None.

## `domainkit.contrib.admin`

A generic admin over REST: Django's `admin.site.register`, without HTML.

- `AdminCommand`: A command the admin runs on a model, through its application service.
- `AdminMeta`: What the admin serves, for a generic client.
- `AdminQuery`: A query the admin answers, through its handler (`query_route`).
- `AdminSite`: Registered models, served under one prefix with `GET /meta`.
- `ModelAdmin`: One registered model: how the admin lists, reads, and changes it.
- `command`: An admin action: `command` run by `service` (see `command_route`).
- `query`: An admin query: `query` answered by `handler` (see `query_route`).
- `register`: Serve `model` in the admin; see the package for the options.
- `site`: The default site; `register` registers with it.

## `domainkit.contrib.audit`

An append-only audit trail: who did what, when, from where.

- `AuditSettings`: What to record; every key is optional.
- `Outcome`: Result of an audited action.
- `action_for`: Name an event's action `<domain label>.<event in snake case>`.
- `forget`: Delete the keys of `subjects` in every audited database.
- `forget_anonymous`: Delete the keys of anonymous callers' days before `before`.
- `pseudonym_of`: The pseudonym `value` of `field` has in the trail for `subject`.
- `record`: Record an action in its own transaction (denials, failures, reads).
- `recorded`: The details of each row of `action` in the trail, `per` rows at a time.
- `seal`: Seal the rows of `database`'s trail not sealed yet; count them.
- `seal_all`: Seal, then anchor, every audited database; what each one got.
- `verify`: Check `database`'s chain against its rows, and against `ledger`.

## `domainkit.contrib.audit.api`

Records' history over HTTP, for staff (Django admin's "History").

- `router`: The routes: records' history over HTTP, for staff (Django admin's "History").

## `domainkit.contrib.audit.checkpoints`

Signed checkpoints of the audit chain: where it may be pruned, what is exported.

- `Checkpoint`: The chain of `database` had `link` at seal `seq`, as signed.
- `CheckpointInvalid`: A checkpoint, or an export, that does not verify: never trust it.
- `check_export`: Check an export offline, with the public key alone; its checkpoints by database.

## `domainkit.contrib.audit.history`

A record's history: the audit rows about one target or one aggregate.

- `history`: The newest `limit` entries about `target`, or about `aggregate`.

## `domainkit.contrib.audit.ledgerstates`

Ledger states kept in `AUDIT.DATABASE`, for every process and host to start from.

- `DatabaseStateStore`: Trusted ledger states, in `domainkit_ledger_states` on alias `database`.

## `domainkit.contrib.audit.protection`

Make the audit trail append-only in the database itself (PostgreSQL).

- `protect`: Refuse UPDATE, DELETE, and TRUNCATE on `table` (the audit trail).
- `protect_migrated`: After `migrate`: protect the trail and its seals afresh (`on_migrated`).
- `unprotect`: Remove the protection (downgrades, retention jobs run as the owner).

## `domainkit.contrib.audit.pruning`

Retention that keeps the chain: prune below a signed checkpoint; export checkpoints.

- `ExportRefused`: A trail does not verify: no checkpoint of it is signed.
- `PruneRefused`: The trail cannot be pruned as asked; nothing was deleted.
- `Pruned`: What `prune` did to one database's trail.
- `export`: Every audited database's checkpoints, and one of its head, signed.
- `prune`: Prune `database`'s trail below a checkpoint of its last seal before `before`.

## `domainkit.contrib.audit.testing`

The audit trail as tests read it: its rows, as records.

- `RecordedEntry`: One row of the audit trail, as it was written.
- `audit_entries`: The trail's entries, oldest first, those matching every filter given.

## `domainkit.contrib.audit.tables`

The audit trail: append-only, one row per recorded action, sealed in a chain.

- `audit_seals`: Each row's place in the hash chain (see `seals`); append-only too.

## `domainkit.contrib.contenttypes`

Content types: one row per kind of stored object (Django's `contenttypes`).

- `ContentType`: A kind of stored object: its domain label and lower-case class name.
- `sync_content_types`: Insert a row for every installed model; return ids by `(domain, model)`.

## `domainkit.contrib.evidence`

Evidence: facts kept on a ledger, provably unchanged (see ADR 0011).

- `Evidence`: What happened, about whom, and the digests that back it up.
- `EvidenceConflict`: A different record already uses that evidence id.
- `EvidenceNotFound`: No evidence is stored under that key.
- `EvidenceReceipt`: Proof of where a record is and what it says; keep it with your data.
- `EvidenceSettings`: Where evidence is kept, how large a record may be, how keys hide subjects.
- `EvidenceStore`: Record evidence once; read it back verified (the application's port).
- `EvidenceTampered`: The ledger copy does not match its receipt, or was written again.
- `LedgerEvidenceStore`: Evidence on a `Ledger`: immudb in deployments, `MemoryLedger` in tests.
- `RecordedEvidence`: Evidence read back from the ledger, with its receipt.
- `evidence_key`: `<namespace>/<subject digest>/<evidence id>`.
- `evidence_store`: The configured store, on the ledger `EVIDENCE.LEDGER` names.
- `sha256`: `sha256:<hex>` of `data`: how evidence refers to artifacts and records.
- `subject_digest`: The key part for `subject`, so keys never show it.

## `domainkit.contrib.evidence.tasks`

Durable evidence: recorded by the messaging worker once the change commits.

- `defer_evidence`: Record `evidence` after `uow` commits, at least once; return its key.

## `domainkit.contrib.flags`

Feature flags and dynamic settings, stored in the database and cached.

- `DynamicSetting`: The stored value of a dynamic setting; `id` is its key.
- `DynamicSettingDefinition`: A setting changed at runtime, declared with `dynamic_setting`.
- `Flag`: A feature switched on for everyone, no one, or some users; `id` is its name.
- `FlagChanged`: A flag was created, or its rules changed.
- `FlagDeleted`: A flag was deleted; it is off for everyone again.
- `FlagNotFound`: No flag has that name.
- `FlagsSettings`: Where flags are cached, and for how long; every key is optional.
- `FlagsUnitOfWork`: One transaction on the flags tables, wherever `flags` is routed.
- `InvalidFlag`: A flag's rules are out of range.
- `InvalidSettingValue`: The value does not fit the dynamic setting's type.
- `RequireFlag`: A FastAPI dependency: 404 unless flag `name` is on for the caller.
- `SettingChanged`: A dynamic setting got a new value (JSON).
- `SettingReset`: A dynamic setting went back to its default.
- `UnknownSetting`: No dynamic setting is declared with that key.
- `declared_kept`: Put the declared dynamic settings back as they were when the block ends.
- `declared_settings`: Every declared dynamic setting, by key.
- `dynamic_setting`: Declare a setting staff can change at runtime, typed and validated.
- `flag_enabled`: Whether flag `name` is on for `user` (anyone without one).

## `domainkit.contrib.flags.admin`

Flags and dynamic settings over REST, for staff.

- `router`: The routes: flags and dynamic settings over REST, for staff.

## `domainkit.contrib.idempotency`

Replay-safe unsafe requests with the `Idempotency-Key` header.

- `IdempotencySettings`: How long keys live and which requests may carry one.

## `domainkit.contrib.idempotency.middleware`

`Idempotency-Key`: run a POST once, replay its response on retries.

- `IdempotencyMiddleware`: Store and replay responses of requests carrying `Idempotency-Key`.

## `domainkit.contrib.keys`

Keys for encrypted fields: data keys under a KMS, and per-person keys.

- `AwsKmsSettings`: `KEYS["AWS_KMS"]`: the KMS key data keys are wrapped under.
- `ColumnStatus`: Which keys seal the values of one encrypted column of one database.
- `KeyStatus`: What `key_status` found.
- `KeyStoreConflict`: A subject's key could not be stored: their keys were erased meanwhile.
- `KeysSettings`: Where the key-encryption key is, and the data keys it wraps.
- `Reencrypted`: What `reencrypt` moved to the current key.
- `TableSubjectKeyStore`: Reads and adds subjects' keys in the connection's own transaction.
- `VaultSettings`: `KEYS["VAULT"]`: the transit key data keys are wrapped under.
- `key_status`: Count, in every hosting database, what each data key seals.
- `lift_erasure`: Let `subject`, erased before, have a key again; in how many places.
- `reencrypt`: Move everything still under a retired key to the current one.
- `ring_for`: The ring `KEYS` describes, its subjects' keys in their table.
- `shred_subject`: Destroy `subject`'s keys everywhere; return how many there were.

## `domainkit.contrib.keys.tables`

The subjects' keys: one per person, wrapped under a data key.

- `erasures`: When each subject's keys were last destroyed, kept for good (a day before 3.1).
- `subject_keys`: Subjects' keys: the 32-byte key under `wrapping_key`, nonce first (60 bytes).
## `domainkit.contrib.limits`

Limits on money movements: per transaction, per window, per subject, per currency.

- `ACCOUNT`: The kind of subject that is a ledger's account, by its id.
- `ACTOR`: The kind of subject that is who acts: the request's actor.
- `HOLDER`: The kind of subject that is the holder an account is kept for.
- `Budget`: How many acts one subject may do in each of a few rolling windows.
- `BudgetExceeded`: An act a budget has no room for in one of its windows (`acts.spend`).
- `BudgetUse`: What one subject used of one window of a budget, now.
- `ChangeLimit`: Set a limit's bounds, all of them: one left out is None (no bound).
- `CurrencyNotLimited`: A movement in a currency none of its subject's limits names (FIN-89).
- `Direction`: Which movements of a subject a limit counts.
- `InvalidLimit`: A limit, or a movement checked against limits, that cannot be as written.
- `Limit`: What one kind of subject may move in one currency and direction.
- `LimitDefault`: A limit the settings give, unless a stored limit of the same key replaces it.
- `LimitExceeded`: A movement over what a limit allows in its window: an amount, or a count.
- `LimitId`: A limit's id (a `UUID`).
- `LimitNotFound`: No limit has that id.
- `LimitRemoved`: A limit was removed: a default of the settings may apply again.
- `LimitSet`: A limit was made or changed: what it allows, as it now stands.
- `LimitTaken`: Another limit has the same code, kind, direction, currency, and subject.
- `LimitsSettings`: Default limits, and how long usage is kept; every key is optional.
- `LimitsUnitOfWork`: One transaction on the limits, wherever `limits` is routed.
- `Movement`: An amount of money moving, and the subjects whose limits it counts against.
- `MovementOutOfRange`: A movement larger than usage keeps: `NUMERIC(18, 4)` (SEC-16b-5).
- `RemoveLimit`: Remove a limit: a default of the settings with its key applies again.
- `SetLimit`: Make the limit of this key, or set the bounds of the one there is.
- `TransactionLimitExceeded`: A movement over the most one movement may be (`per_transaction`).
- `Usage`: What one subject used of one limit in its current window.
- `Window`: The time a limit's sum and count are taken over.
- `budget_use`: What `subject` used of each window of `budget`, now; counting nothing.
- `change_limit`: Set a limit's bounds.
- `check_movements`: Refuse `movements` as `consume` would now, counting nothing.
- `consume`: Count `movements` against their subjects' limits, or refuse them.
- `define_limit`: Make a limit; another of its key is `limit_taken` (409).
- `purge_acts`: Delete the acts no window of their budget reaches any more; how many.
- `purge_usage`: Delete usage older than `LIMITS.KEEP_USAGE`, and subjects idle as long.
- `release`: Give back what was counted under `key`; how many movements it gave back.
- `remove_limit`: Remove a limit.
- `set_limit`: Make the limit of the command's key, or set the bounds of the one there is.
- `spend`: Count `cost` acts of `subject` against `budget`, or refuse them.
- `usage_of`: What `subject` of `kind` used of each limit that bounds it, now.

## `domainkit.contrib.limits.api`

Limits over HTTP: list, read, make, change, and remove them; read usage.

- `limits`: The limits: list, read, make, change, and remove.
- `router`: Every route of the limits (see the module).

## `domainkit.contrib.mail`

Email through the outbox (Django's `django.core.mail`).

- `BaseEmailBackend`: Sends messages somewhere; subclasses say where.
- `ConsoleBackend`: Writes each message to standard output, for development.
- `EmailMessage`: An email: a plain-text body, and an HTML one if it has one.
- `MailDeliveryFailed`: The server did not take a message; the worker tries again later.
- `MailRefused`: The server will not take this message as it is: it is not tried again.
- `MailSettings`: Where mail goes, who sends it, and how often sending is retried.
- `MemoryBackend`: Keeps messages in `outbox`, for tests: nothing leaves the process.
- `SmtpBackend`: Hands messages to an SMTP server (`MAIL.SMTP`) on a worker thread.
- `SmtpSettings`: `MAIL["SMTP"]`: the server `SmtpBackend` hands messages to.
- `TemplateDoesNotExist`: No directory holds the template.
- `TemplateError`: A template cannot be rendered: bad syntax, or a value it lacks.
- `deliver`: Send `messages` now, through the backend; return how many were sent.
- `get_backend`: A new instance of `MAIL.BACKEND`.
- `outbox`: Messages `MemoryBackend` sent, oldest first (Django's `mail.outbox`).
- `render_mail`: A message from the template `template`, for `to`.
- `send`: Queue `message`; return it with its sender and id.
- `send_mail`: Queue one message to `recipient_list` (Django's `send_mail`).

## `domainkit.contrib.mail.backends`

Where mail goes: an SMTP server, the console, or a list for tests.

- `BaseEmailBackend`: Sends messages somewhere; subclasses say where.
- `ConsoleBackend`: Writes each message to standard output, for development.
- `MailDeliveryFailed`: The server did not take a message; the worker tries again later.
- `MailRefused`: The server will not take this message as it is: it is not tried again.
- `MemoryBackend`: Keeps messages in `outbox`, for tests: nothing leaves the process.
- `SmtpBackend`: Hands messages to an SMTP server (`MAIL.SMTP`) on a worker thread.
- `outbox`: Messages `MemoryBackend` sent, oldest first (Django's `mail.outbox`).

## `domainkit.contrib.messaging`

Transactional outbox, durable event handlers, and background tasks.

- `AlreadyHandled`: The inbox holds this message: an earlier run committed its work.
- `Attempt`: The run a worker is making of a message, as its task sees it.
- `Backoff`: Seconds to wait before running a failed message again.
- `Budget`: Slots for the messages a worker process runs at once.
- `Chain`: Tasks that run one after another, each once the one before succeeds.
- `LeaseLost`: Another worker took the message over; this run's commit is refused.
- `MessagingSettings`: Delivery, retry, and worker options; every key is optional.
- `RunLater`: Run this message again once `after` has passed: not a failure.
- `Worker`: Run outbox messages of one database.
- `chain`: Run `first`, then each task of `then` once the one before succeeds.
- `current_attempt`: The run of the message being processed, or None outside the worker.
- `enqueue`: Queue `function(**kwargs)` now, in its own transaction.
- `inbox`: Commit a handler's or task's database work once per message.
- `ordered`: Run a task's or durable handler's messages one at a time per key, in order.
- `periodic`: Register an argument-free task that runs on a schedule, cluster-wide.
- `task`: Register an async function as a background task (`uow.defer(task)`).
- `tasks_kept`: Put the registered tasks back as they were when the block ends.
- `unregister_task`: Forget the task registered as `key`; an unknown key is ignored (*new in 2.9*).

## `domainkit.contrib.messaging.admin`

Operator queries: queue depth, lag, listings, retries, cancelling, dropping.

- `blanked_dead_letters`: Count dead messages (one, or all) whose arguments were blanked.
- `cancel`: Cancel a pending message that no worker is running; report whether it was.
- `drop_dead`: Delete dead messages (one, or all); return how many went.
- `list_messages`: List messages in `state`, most urgent (or, for dead ones, newest) first.
- `queue_counts`: Count messages by status in alias `database` (default: the home outbox).
- `queue_lag`: Seconds the oldest due message of each queue has waited to start.
- `release_stalled`: Make the next message of each stalled ordering key pending; how many.
- `retry_dead`: Return dead messages (one, or all) to the queue with fresh attempts.
- `unfinished_arguments`: A query of `argument` in each unfinished message of `target` (New in 2.9).

## `domainkit.contrib.messaging.heartbeat`

The worker's health signals: a file it touches while it lives, one while it is ready.

- `beat`: Touch `path`, then run the checks: touch `ready` if all hold, else remove it.
- `failures`: What fails now: `/ready`'s checks, and `broker` (`broker:<alias>`).
- `heartbeat`: Touch `path` and check every `interval` seconds until `stop`.

## `domainkit.contrib.messaging.testing`

pytest fixtures for code that publishes events and queues background work.

- `CapturedEvents`: Domain events published after commits, in order.
- `DeferredExecutor`: Runs committed messages right after each commit, in the committing loop.
- `Drained`: What one `drain` ran.
- `Outbox`: Messages committed during a test, and a way to run them.
- `QueuedMessage`: A message committed to an outbox during a test.
- `QueuedWorkFailed`: Queued work failed, or kept queueing more, while a test ran it.
- `drain`: Run every due message of every outbox here, until none is left.

## `domainkit.contrib.notifications`

Text messages and push notifications through the outbox.

- `ConsolePushBackend`: Writes push notifications to standard output, for development.
- `ConsoleSmsBackend`: Writes text messages to standard output, for development.
- `MemoryPushBackend`: Keeps notifications in `push_outbox`, for tests.
- `MemorySmsBackend`: Keeps text messages in `sms_outbox`, for tests.
- `NotificationFailed`: The provider did not take a message; the worker tries again later.
- `NotificationRefused`: The provider will not take this message as it is: it is not tried again.
- `NotificationsSettings`: Where text messages and push notifications go, and how often to retry.
- `PushBackend`: Sends push notifications through a provider.
- `PushMessage`: A push notification to one device, by the token its platform gave it.
- `SmsBackend`: Sends text messages through a provider.
- `SmsMessage`: A text message to a phone number in E.164 form (`+33612345678`).
- `check_push_token`: Whether the push service of `platform` may know `token`.
- `deliver_push`: Send push notifications now, skipping the outbox (from the worker).
- `deliver_sms`: Send text messages now, skipping the outbox (from the worker).
- `get_push_backend`: A new instance of `NOTIFICATIONS.PUSH_BACKEND`.
- `get_sms_backend`: A new instance of `NOTIFICATIONS.SMS_BACKEND`.
- `push_outbox`: Notifications `MemoryPushBackend` sent, oldest first.
- `send_push`: Queue a push notification to the device `token` names.
- `send_sms`: Queue a text message to `to` (E.164: `+33612345678`).
- `sms_outbox`: Text messages `MemorySmsBackend` sent, oldest first.

## `domainkit.contrib.notifications.backends`

Ports for text messages and push notifications, with development adapters.

- `ConsolePushBackend`: Writes push notifications to standard output, for development.
- `ConsoleSmsBackend`: Writes text messages to standard output, for development.
- `MemoryPushBackend`: Keeps notifications in `push_outbox`, for tests.
- `MemorySmsBackend`: Keeps text messages in `sms_outbox`, for tests.
- `NotificationFailed`: The provider did not take a message; the worker tries again later.
- `NotificationRefused`: The provider will not take this message as it is: it is not tried again.
- `PushBackend`: Sends push notifications through a provider.
- `PushTokenGone`: The push service no longer knows the token: the app was removed.
- `SmsBackend`: Sends text messages through a provider.
- `push_outbox`: Notifications `MemoryPushBackend` sent, oldest first.
- `sms_outbox`: Text messages `MemorySmsBackend` sent, oldest first.

## `domainkit.contrib.objectpermissions`

Permissions on single objects (django-guardian's grants), for users or groups.

- `Grants`: What `VisibleTo` reads in memory (`InMemoryObjectPermissions`).
- `InMemoryObjectPermissions`: Grants in a dictionary, for tests; `VisibleTo(grants=...)` reads it.
- `InvalidGrant`: A grant names a permission of another model, or no one or two at once.
- `ObjectPermission`: `permission` on one object, for one user or one group.
- `ObjectPermissionBackend`: Permissions granted on an object to a user or to one of their groups.
- `ObjectPermissionGranted`: A user or a group may now do something to one object.
- `ObjectPermissionId`: A grant's id: a UUID typed apart from other ids.
- `ObjectPermissionRepository`: Grants: find them with `about(...)`.
- `ObjectPermissionRevoked`: A grant on one object was taken back.
- `ObjectPermissionsUnitOfWork`: One transaction on the grants of one database (the objects').
- `ObjectRole`: A named set of permissions on objects, granted and revoked together.
- `VisibleTo`: Objects on which `permission` is granted to a user or their groups.
- `clear_expired_grants`: Delete the grants past their expiry, in every database; how many.
- `grant_permission`: Let `user` (or the members of `group`) have `permission` on `obj`.
- `grant_role`: Grant every permission of `role` on `obj` together; the grants.
- `grantable_on`: Let `permissions` of other models be granted on objects of `model`.
- `grants_on`: Every grant in force on `obj`; who may see them is the caller's to check.
- `revoke_permission`: Take back `permission` on `obj` from `user` or `group`; how many.
- `revoke_role`: Take back what `role` granted on `obj` to `user` or `group`; how many.
- `visible_scope`: A resource's `scope`: what the caller may see by `permission`.
- `visible_to`: What `user` may see of `model`: None (everything), or `VisibleTo`.

## `domainkit.contrib.privacy`

Privacy requests and retention across installed domains (GDPR's rights).

- `ErasureHeld`: A person's data must be kept for now: nothing of it was erased (FIN-94).
- `PersonalDataErased`: An aggregate's personal fields were erased, at a request or by retention.
- `PersonalModel`: An aggregate of an installed domain with fields marked `Personal`.
- `Policy`: A domain's `Retention`, resolved to a table and its dating column.
- `Purged`: What `purge` did to one table on one database.
- `Retained`: What of a person a domain keeps, while the rest of their data is erased.
- `Retention`: How long rows of one table, or one aggregate's personal data, are kept.
- `check_reason`: Return `reason` if it can go into the audit trail: one line, 1 to 255.
- `check_subject`: Return `subject` if it can name someone, written as its id prints.
- `erase_subject`: Erase every field marked `Personal` about `subject`; return how many changed.
- `export_subject`: Every field marked `Personal` about `subject`, as JSON-ready data.
- `personal_models`: Every installed aggregate with personal fields.
- `problems`: What keeps privacy requests or retention from working, as sentences.
- `purge`: Apply every domain's `retention`, on every database it uses.
- `retention_policies`: Every installed domain's `retention`, resolved.

## `domainkit.contrib.webhooks`

Outgoing webhooks: committed events, signed and delivered to subscribed URLs.

- `GITHUB`: GitHub's: `sha256=<hex>` over the body, no timestamp, the delivery's id in `X-GitHub-Delivery`.
- `STANDARD_WEBHOOKS`: Standard Webhooks' scheme: the one this app signs its deliveries in.
- `STRIPE`: Stripe's: `t=<timestamp>,v1=<hex>` over `<timestamp>.<body>`, keyed with the secret's text.
- `InvalidSignature`: A delivery that is not signed with the secret, or is stale.
- `Scheme`: How a sender signs its deliveries: HMAC-SHA256, always.
- `UnsafeTarget`: A webhook URL that may not be called; the message never quotes it.
- `WebhooksSettings`: Where deliveries run, how often they are tried, and what they may reach.
- `expose`: Send committed `event_type` events to the subscribers of `name`.
- `new_secret`: Return a new random secret, `whsec_` and 32 bytes in base64.
- `queue_deliveries`: Queue a delivery of one event to each subscriber; return how many.
- `received`: Take the delivery `delivery_id` of `sender` in `uow`; whether it is new.
- `sign`: Return the signature of `body` sent as `message_id` at `timestamp`.
- `verify`: Check a delivery as a receiver would; return its id.

## `domainkit.contrib.webhooks.admin`

The webhooks admin API: subscriptions and their deliveries, for staff.

- `router`: The routes: the webhooks admin API: subscriptions and their deliveries, for staff.

## `domainkit.contrib.webhooks.owned`

The self-service webhooks API: a subject manages its own subscriptions only.

- `SubscriptionLimitReached`: The owner has `WEBHOOKS.MAX_SUBSCRIPTIONS_PER_OWNER` subscriptions.
- `owned_router`: The self-service routes, with `owner` naming whose subscriptions are whose.
- `router`: The self-service routes, for subscriptions owned by the user's id.
- `user_owner`: The owner of a user's subscriptions: the user's id, as text.

## `domainkit.contrib.webhooks.receiving`

Deliveries a receiver took: each one's work done once, however often it comes.

- `received`: Take the delivery `delivery_id` of `sender` in `uow`; whether it is new.

## `domainkit.contrib.webhooks.signing`

Webhook signatures: Standard Webhooks' scheme, and the schemes of other senders.

- `GITHUB`: GitHub's: `sha256=<hex>` over the body, no timestamp, the delivery's id in `X-GitHub-Delivery`.
- `STANDARD_WEBHOOKS`: Standard Webhooks' scheme: the one this app signs its deliveries in.
- `STRIPE`: Stripe's: `t=<timestamp>,v1=<hex>` over `<timestamp>.<body>`, keyed with the secret's text.
- `InvalidSignature`: A delivery that is not signed with the secret, or is stale.
- `Scheme`: How a sender signs its deliveries: HMAC-SHA256, always.
- `sign`: Return the signature of `body` sent as `message_id` at `timestamp`.
- `verify`: Check a delivery as a receiver would; return its id.

## `domainkit.contrib.notifications.events`

What the worker learns of the tokens it sends to.

- `PushTokenExpired`: A push service no longer knows a token: forget it (by its digest).
- `token_digest`: A push token's SHA-256, in hex: what `PushTokenExpired` names.

## `domainkit.contrib.notifications.sms`

Text message providers: Twilio, Vonage, Amazon SNS, Unifonic, Huawei Cloud.

- `HuaweiSmsBackend`: Huawei Cloud's Message & SMS service (`batchSendSms`), WSSE-signed.
- `ProviderOptions`: What every provider's options share: `TIMEOUT`, in seconds (10).
- `ProviderSmsBackend`: A provider's HTTP API: `SMS_OPTIONS` read into `options` (public since 2.11).
- `SnsSmsBackend`: Amazon SNS's Publish, to a phone number, signed with SigV4.
- `TwilioSmsBackend`: Twilio's Messages API.
- `UnifonicSmsBackend`: Unifonic's SMS API.
- `VonageSmsBackend`: Vonage's SMS API (formerly Nexmo).
- `json_of`: The answer's JSON, or None where it holds none.
- `reached`: Turn a call that failed, or a token refused, into `NotificationFailed`.
- `shared_client`: One client per timeout, shared by every backend made: its pool is kept.

## `domainkit.contrib.notifications.push`

Push providers: Firebase Cloud Messaging, Apple's APNs, Huawei Push Kit.

- `ApnsPushBackend`: Apple's push service (APNs), over HTTP/2, with a provider token.
- `FcmPushBackend`: Firebase Cloud Messaging's HTTP v1 API (Android, iOS, the web).
- `HuaweiPushBackend`: Huawei Push Kit's HTTP API, for devices without Google's services.
- `Refusal`: How a push service refused a notification, read from its answer.
- `reset_tokens`: Forget the services' tokens kept between sends (*new in 2.9*).

## `domainkit.contrib.mail.providers`

Mail by API: Amazon SES, SendGrid, Mailgun, Postmark.

- `MailgunBackend`: Mailgun's Messages API.
- `PostmarkBackend`: Postmark's Email API.
- `SendGridBackend`: SendGrid's v3 Mail Send API.
- `SesBackend`: Amazon SES's v2 API: the message as MIME, signed with SigV4.

## `domainkit.contrib.mail.admins`

Mail the site's admins (Django's `mail_admins`), and tell them of errors.

- `mail_admins`: Queue a mail to `MAIL["ADMINS"]`, with `uow`'s commit or at once.
- `report_to_admins`: Mail `exc` to the admins, unless one like it went out lately.
- `reset_reports`: Forget which reports went out lately: the next of each type goes at once.
