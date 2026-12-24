# Problem codes

Every error body carries a `code`: a short, machine-readable name of the
error, such as `not_found` or `insufficient_funds`. Clients switch on it,
so it is public. This page lists every code that domainkit answers with,
its HTTP status, and the class or module that answers it.

On this page you find:

- what a code promises, and what may change;
- how a 503 says that its change may have been made;
- how your own errors get their codes;
- every code of the framework and its apps, from A to Z.

## What a code promises

A code listed here keeps its meaning and its status across releases, as
a public name does ([versioning.md](../versioning.md#what-is-public)).
With `ERROR_FORMAT = "problem+json"`, the `type` of the error ends in the
code too. The `detail` is for people: it is in the request's language,
and it may change.

```json
{"type": "about:blank", "title": "Not Found", "status": 404, "detail": "Not Found", "instance": "/nowhere", "code": "not_found", "request_id": "9d319f0bc63345f5fdcf152e7013bd03"}
```

`domainkit_tests/test_problem_codes.py` fails when the framework can
answer a code that this page does not list, or when this page lists a
code that the framework no longer answers (DSGN-20).

Every 429 is `rate_limited`, whichever limit refused: `RATE_LIMIT`, a
route's `Throttle`, or a login, code, or link throttle of
`domainkit.contrib.auth` (0.12 answered `throttled` and `login_throttled`
too). `Retry-After` says when to try again.

How each status is reached, and which fields a body holds, is in
[responses.md](responses.md#errors).

## A commit in doubt

*New in 2.10.* A request whose `COMMIT` was cut off by its deadline, or
lost with its connection, may have made its change. It answers `503
commit_in_doubt` (*since 3.0*; 2.x answered `deadline_exceeded` or
`database_unavailable`, as a request that kept nothing does), and its
body says so with a member of its own, `in_doubt`:

```json
{"type": "about:blank", "title": "Service Unavailable", "status": 503, "detail": "The request ran out of time as the change was committed, so it may have been made; check before you send it again.", "instance": "/payments", "code": "commit_in_doubt", "request_id": "6f1c7e6a7d4b4c559f0e1f2a3b4c5d6e", "in_doubt": true}
```

- `"in_doubt": true`: the change may have been made. Look it up before
  you send it again; a request sent with an `Idempotency-Key` may be
  sent again with the same key. The answer has no `Retry-After`, as in
  2.9.
- No `in_doubt`: nothing was sent to commit, and the answer has
  `Retry-After`. The member is never `false`: a client reads it as
  `body.get("in_doubt") is True`, and a server before 2.10, which sends
  none, is read by its missing `Retry-After`.
- The member is in both formats, after the body's own
  ([responses.md](responses.md#the-fields-of-an-error)). A client that
  keeps the body and drops the headers (a log, a queue) still tells the
  two apart.
- A batch item whose commit is in doubt (`batch_route` without
  `atomic`) carries no `in_doubt`: its result (`BatchError`) holds its
  code, `commit_in_doubt` since 3.0, and its detail, which says to check
  before sending it again.
- A client tells "try again" from "check first" by the code alone, as
  FoundationDB and CockroachDB do (ADR 0186). The member stays, so a
  client that reads it keeps working; one that switched on
  `deadline_exceeded` or `database_unavailable` and read `in_doubt`
  handles `commit_in_doubt` as it handled those with the member.

## Codes of your own

Every class that domainkit defines sets its code itself, so renaming a
class never changes it; `DomainError` refuses a class of domainkit's own
that sets none. A project's `DomainError` without a `code` still gets one
from its name: `ProductNotFound` is `product_not_found`. Set `code` on the
class to keep it whatever the class is renamed to:

```python
from domainkit.ddd import BusinessRuleViolation, NotFound


class ProductNotFound(NotFound):
    """No product has that id."""


class OutOfStock(BusinessRuleViolation):
    code = "out_of_stock"


print(ProductNotFound.code)
print(OutOfStock.code)
```

```text
product_not_found
out_of_stock
```

`ProductNotFound` answers 404, and `OutOfStock` 422, as their base
classes do ([Statuses and codes](responses.md#statuses-and-codes)). A
unique constraint may name its own code
([databases.md](../databases.md#unique-values)).

## Every code

| Code | Status | Answered by |
| --- | --- | --- |
| `access_denied` | 400 | `AccessDenied` (contrib.ciba.exceptions): The phone denied the sign-in. |
| `account_closed` | 422 | `AccountNotOpen` (contrib.accounting.exceptions): A posting or a hold on an account that is closed. |
| `account_code_taken` | 409 | `AccountCodeTaken` (contrib.accounting.exceptions): Another account has that code. |
| `account_not_empty` | 422 | `AccountNotEmpty` (contrib.accounting.exceptions): Closing an account that still has a balance, or holds. |
| `account_not_found` | 404 | `AccountNotFound` (contrib.accounting.exceptions): No account has that id or code. |
| `action_not_authorized` | 403 | `ActionNotAuthorized` (contrib.auth.actions): This act is not authorized: ask for an authorization of it, confirm it, then try again. |
| `action_record_changed` | 409 | `ActionRecordChanged` (contrib.auth.actions): What this act decides on changed since you were shown it: ask for a new authorization. |
| `already_decided` | 409 | `AlreadyDecided` (contrib.approvals.exceptions): This person approved or rejected the request already (409). |
| `amount_out_of_range` | 422 | `AmountOutOfRange` (money): An amount where it is kept cannot hold it: too many digits, or places. Also `MovementOutOfRange` (contrib.limits.exceptions): a movement, the sum of an entry's postings for a subject, larger than limits keep. |
| `approval_not_needed` | 422 | `ApprovalNotNeeded` (contrib.approvals.exceptions): No policy asks for approval of this command: call it directly. |
| `approval_pending` | 403 | `ApprovalPending` (contrib.approvals.exceptions): A guarded command called directly was submitted for approval instead (403). |
| `approval_request_not_found` | 404 | `RequestNotFound` (contrib.approvals.exceptions): No approval request has that id. |
| `approval_required` | 403 | `ApprovalRequired` (contrib.approvals.exceptions): A guarded command was called directly: it runs only once approved (403). |
| `authentication_failed` | 401 | `AuthenticationFailed` (contrib.auth.authentication): Credentials were presented and do not hold. |
| `authorization_changed` | 409 | `AuthorizationChanged` (contrib.auth.actions): This act is not the one you were shown. |
| `authorization_confirmed` | 409 | contrib.auth.actions: This authorization was confirmed already, or ended. |
| `authorization_expired` | 409 | contrib.auth.actions: This authorization can no longer be confirmed; ask for a new one. |
| `authorization_needs_other_factors` | 409 | `AuthorizationNeedsOtherFactors` (contrib.auth.actions): This act must be confirmed another way. |
| `authorization_not_found` | 404 | `AuthorizationNotFound` (contrib.auth.actions): No authorization of the user's, or of the login's, has that id. |
| `authorization_pending` | 400 | `AuthorizationPending` (contrib.ciba.exceptions): The phone has not answered yet: poll again after the interval. |
| `authorization_required` | 401 | `AuthorizationRequired` (contrib.auth.actions): Authorize this act first: ask for an authorization of it, confirm it, and send it in the Action-Authorization header. |
| `authorization_unspent` | 500 | contrib.auth.actions: A rule accepted an authorization that no service spent: decorate the act's service with requires_authorization. |
| `bad_request` | 400 | Starlette or FastAPI. |
| `breached_passwords_unavailable` | 503 | `BreachedPasswordsUnavailable` (contrib.auth.validators): The breached-password check could not answer, and fails closed: 503. |
| `business_rule_violation` | 422 | `BusinessRuleViolation` (ddd.exceptions): The request is well-formed but breaks an invariant of the model. |
| `captcha_failed` | 400 | contrib.auth.captcha: The captcha was missing or not solved. |
| `captcha_unavailable` | 503 | `CaptchaUnavailable` (contrib.auth.captcha): The captcha provider could not check the token: 503. |
| `check_violation` | 422 | http.errors: A value breaks a rule of the data: it is out of the range or set the database accepts. |
| `code_expired` | 422 | `CodeExpired` (contrib.phones.exceptions): No code works for this number: none sent, too old, or tried too often. |
| `commit_in_doubt` | 503 | http.deadlines, http.errors: The request's change may have been made: its deadline passed, or its connection was lost, as it was committed; check before you send it again. No `Retry-After`; the body says `"in_doubt": true` ([a commit in doubt](#a-commit-in-doubt)). *New in 3.0*: `deadline_exceeded` or `database_unavailable` before. |
| `concurrent_update` | 409 | `ConcurrentUpdate` (ddd.exceptions): Someone else changed the aggregate first; reload it and try again. |
| `conflict` | 409 | `Conflict` (ddd.exceptions): The operation clashes with the current state, such as a duplicate. |
| `content_too_large` | 413 | http.middleware: Request body too large. |
| `csrf_failed` | 403 | contrib.auth.cookies: a cookie session's unsafe request from an untrusted origin, or without its CSRF token. |
| `currency_mismatch` | 422 | `CurrencyMismatch` (money): Amounts of two currencies were added, subtracted, or compared. |
| `currency_not_limited` | 422 | `CurrencyNotLimited` (contrib.limits.exceptions): A movement in a currency none of its subject's limits names (FIN-89). |
| `database_busy` | 503 | http.errors: The database is busy; try again shortly. |
| `database_unavailable` | 503 | http.errors: The database is unavailable; try again shortly. It cannot be reached, or cannot serve now (a restart, a failover), with `Retry-After: 5`. Told from asyncpg's errors and SQLAlchemy's; through psycopg, a connection that cannot be opened may still answer 500. A connection lost as a change was committed answers `commit_in_doubt` since 3.0 (from 2.10 to 2.x, this code with `"in_doubt": true`) ([a commit in doubt](#a-commit-in-doubt), [runbook](../runbook.md#the-database-is-unavailable)). *New in 2.9* |
| `deadline_exceeded` | 503 | http.deadlines: The request took too long; try again shortly. With `Retry-After: 1`. A deadline that passed as a change was committed answers `commit_in_doubt` since 3.0 (from 2.10 to 2.x, this code with `"in_doubt": true`, [a commit in doubt](#a-commit-in-doubt)). |
| `device_already_bound` | 409 | `DeviceAlreadyBound` (contrib.devices.exceptions): The user has a bound device: approve the new one from it. |
| `device_login_off` | 404 | `DeviceLoginOff` (contrib.devices.exceptions): `DEVICES.DEVICE_LOGIN` is off: devices do not log in here. |
| `device_logins_not_asked` | 422 | contrib.auth.api: This server decides what this change does to your devices' logins: leave keep_device_logins out. |
| `device_not_found` | 404 | `DeviceNotFound` (contrib.devices.exceptions): The user has no device with that id. |
| `device_signature_refused` | 401 | `DeviceSignatureRefused` (contrib.devices.exceptions): The request is not signed by a device of the user, now, once. |
| `different_network` | 403 | `DifferentNetwork` (contrib.ciba.exceptions): The phone is not on the address of the page (`QR_SAME_NETWORK`). |
| `direct_upload_unavailable` | 503 | `WriteOnceIgnored` (storage.s3): The S3 store ignores `If-None-Match: *`: presigned uploads are refused. |
| `digest_required` | 422 | `DigestRequired` (contrib.ciba.exceptions): Approving an act needs the digest the phone was shown. |
| `domain_error` | 400 | `DomainError` (ddd.exceptions): A business rule refused the operation; the message is safe to show. |
| `duplicate_value` | 409 | `DuplicateValue` (ddd.exceptions): A value that must be unique is taken (a unique constraint refused it). |
| `earlier_period_open` | 422 | `EarlierPeriodOpen` (contrib.accounting.exceptions): Closing a period while one before it is still open. |
| `email_taken` | 409 | `EmailTaken` (contrib.auth.exceptions): Another user has that email address, and it identifies users. |
| `empty_file` | 400 | http.uploads: The file is empty. |
| `enrollment_off` | 404 | `EnrollmentOff` (contrib.devices.exceptions): `DEVICES.ENROLLMENT` is off: devices do not enroll here. |
| `enrollment_refused` | 401 | `EnrollmentRefused` (contrib.devices.exceptions): The code, the password, or the key's signature does not hold. |
| `entry_not_found` | 404 | `EntryNotFound` (contrib.accounting.exceptions): No journal entry has that id. |
| `entry_not_reversible` | 422 | `EntryNotReversible` (contrib.accounting.exceptions): Reversing a reversal: it would move the money of the entry it undid again. |
| `erasure_held` | 422 | `ErasureHeld` (contrib.privacy.operations): A person's data must be kept for now: nothing of it was erased (FIN-94). |
| `evidence_conflict` | 409 | `EvidenceConflict` (contrib.evidence.models): A different record already uses that evidence id. |
| `evidence_not_found` | 404 | `EvidenceNotFound` (contrib.evidence.models): No evidence is stored under that key. |
| `expired_token` | 400 | `SignInExpired` (contrib.ciba.exceptions): The request's time is up before the phone approved it. |
| `export_too_large` | 422 | resources.renderers: This export would be too large; narrow it with filters. |
| `field_not_editable` | 403 | `FieldNotEditable` (resources.policies): A partial change sets a field the caller may not change. |
| `file_not_found` | 404 | `FileMissing` (storage.base): No file has the name (a malformed name names none): 404 over HTTP. |
| `file_too_large` | 413 | http.uploads: The file is too large. |
| `fingerprint_mismatch` | 409 | `FingerprintMismatch` (contrib.approvals.exceptions): What was approved is not what the request holds. |
| `flag_not_found` | 404 | `FlagNotFound` (contrib.flags.exceptions): No flag has that name. |
| `flow_expired` | 410 | contrib.auth.flows: The flow token names no signup or reset flow that can be resumed: ended, expired, of another kind, or never issued; start again (since 2.14, ADR 0204). |
| `group_name_taken` | 409 | `GroupNameTaken` (contrib.auth.exceptions): Another group has that name. |
| `group_not_found` | 404 | `GroupNotFound` (contrib.auth.exceptions): No group has that id. |
| `hold_not_active` | 409 | `HoldNotActive` (contrib.accounting.exceptions): Capturing or releasing a hold that was captured, released, or has expired. |
| `hold_not_found` | 404 | `HoldNotFound` (contrib.accounting.exceptions): No hold has that id. |
| `idempotency_key_in_use` | 409 | contrib.idempotency.middleware: A request with this Idempotency-Key is still in progress. |
| `idempotency_key_needs_caller` | 400 | contrib.idempotency.middleware: An Idempotency-Key needs a caller this service knows: authenticate, or send the request without the key. |
| `idempotency_key_reused` | 422 | contrib.idempotency.middleware: This Idempotency-Key was used for a different request. |
| `idempotency_key_taken_over` | 409 | `KeyTakenOver` (contrib.idempotency.operations): A retry took the key over after this request's lease ran out. |
| `idempotency_response_unavailable` | 409 | contrib.idempotency.middleware: The request with this Idempotency-Key already ran, and its response is no longer kept; look up the result instead of retrying. contrib.idempotency.middleware. |
| `identifier_required` | 422 | `IdentifierRequired` (contrib.auth.exceptions): A user needs at least one identifier: a username, an email, or a number. |
| `identity_email_taken` | 409 | `EmailTaken` (contrib.identity.exceptions): An account has the identity's email: log in to it, then link the identity. |
| `identity_last_way_in` | 422 | `LastWayIn` (contrib.identity.exceptions): Unlinking would leave the user no way to log in. |
| `identity_not_linked` | 422 | `NoAccount` (contrib.identity.exceptions): The identity is linked to no account, and none may be made for it. |
| `identity_provider_error` | 502 | `ProviderError` (contrib.identity.exceptions): The provider refused, could not be reached, or answered what does not hold. |
| `identity_taken` | 409 | `IdentityTaken` (contrib.identity.exceptions): The identity is linked to another account already. |
| `inexact_amount` | 422 | `InexactAmount` (money): An amount with more places than its currency has; nothing is rounded. |
| `infected_file` | 422 | http.uploads: The virus scan refused the file. |
| `insufficient_funds` | 422 | `InsufficientFunds` (contrib.accounting.exceptions): A change that would take an account that may not go negative below zero. |
| `interested_party` | 403 | `InterestedParty` (contrib.approvals.exceptions): Whoever the command is about may not approve or reject it. |
| `internal_error` | 500 | http.middleware: Internal server error. resources.batches: Internal server error. |
| `invalid_amount` | 422 | `InvalidAmount` (contrib.accounting.exceptions): An amount the ledger cannot hold: not positive, or of more than four places. |
| `invalid_arguments` | 422 | `InvalidArguments` (contrib.approvals.exceptions): A command's arguments do not make the command, or are too large. |
| `invalid_code` | 401 | contrib.auth.mfa: The code is wrong, or was used already. |
| `invalid_content_length` | 400 | http.middleware: Invalid Content-Length header. |
| `invalid_credentials` | 401 | contrib.auth.api: Unable to log in with the given credentials. |
| `invalid_cursor` | 422 | http.pagination: The cursor is invalid; start again without one. |
| `invalid_email` | 422 | `InvalidEmail` (contrib.auth.exceptions): The email address is not one plain address mail can go to. |
| `invalid_entry` | 422 | `InvalidEntry` (contrib.accounting.exceptions): An entry that cannot be posted as written: its lines, or its accounts. |
| `invalid_field` | 422 | `InvalidField` (ddd.exceptions): A field was given a value its markers rule out (`MaxLength`, `Range`, ...). |
| `invalid_filter` | 422 | http.filters: a filter, lookup, ordering, or search a `FilterSet` does not offer, or over its bounds. |
| `invalid_flag` | 422 | `InvalidFlag` (contrib.flags.models): A flag's rules are out of range. |
| `invalid_grant` | 422 | `InvalidGrant` (contrib.objectpermissions.services): A grant names a permission of another model, or no one or two at once. |
| `invalid_group_name` | 422 | `InvalidGroupName` (contrib.auth.exceptions): The group name is empty or too long. |
| `invalid_history_query` | 422 | contrib.audit.api: Name a target, or an aggregate's field and id. |
| `invalid_host` | 400 | http.middleware: Invalid host header. |
| `invalid_idempotency_key` | 400 | contrib.idempotency.middleware: Idempotency-Key must be 1 to 255 printable ASCII characters. |
| `invalid_limit` | 422 | `InvalidLimit` (contrib.limits.exceptions): A limit, or a movement checked against limits, that cannot be as written. |
| `invalid_mobile_number` | 422 | `InvalidMobileNumber` (contrib.auth.exceptions): The mobile number is not one in international form (E.164). |
| `invalid_money` | 422 | `MoneyError` (money): An amount or a currency that money cannot hold; the HTTP layer answers 422. |
| `invalid_password` | 422 | `InvalidPassword` (contrib.auth.exceptions): The password breaks the configured rules (``PASSWORD_VALIDATORS``). |
| `invalid_phone` | 422 | `InvalidPhone` (contrib.phones.exceptions): Not a phone number in international form, such as `+33612345678`. |
| `invalid_setting_value` | 422 | `InvalidSettingValue` (contrib.flags.exceptions): The value does not fit the dynamic setting's type. |
| `invalid_statement` | 422 | `InvalidStatement` (contrib.accounting.exceptions): A statement that cannot be imported: its format, or one of its lines. |
| `invalid_tenant` | 400 | domainkit.tenancy: The tenant the request names is not a tenant id. |
| `invalid_token` | 400 | contrib.auth.mfa: The login has expired; log in again. |
| `invalid_transaction` | 422 | `InvalidTransaction` (contrib.auth.sca): The amount, payee, or purpose cannot be authorized as given. |
| `invalid_user_field` | 422 | `InvalidUserField` (contrib.auth.exceptions): A value does not fit the type of the user field it is for. |
| `invalid_username` | 422 | `InvalidUsername` (contrib.auth.exceptions): The username is empty, too long, or uses characters it may not. |
| `invalid_value` | 422 | http.errors: A value cannot be stored: it is too long, out of range, or holds a character the database refuses. |
| `invalid_verification_code` | 400 | contrib.auth.recovery: The code is wrong or has expired; ask for a new one. |
| `invalid_webhook_event_types` | 422 | `InvalidEventTypes` (contrib.webhooks.models): A subscription's event types are missing or malformed. |
| `last_superuser` | 409 | `LastSuperuser` (contrib.auth.exceptions): The step would leave no active superuser to run the system. |
| `limit_exceeded` | 422 | `LimitExceeded` (contrib.limits.exceptions): A movement over what a limit allows in its window: an amount, or a count. |
| `limit_not_found` | 404 | `LimitNotFound` (contrib.limits.exceptions): No limit has that id. |
| `limit_taken` | 409 | `LimitTaken` (contrib.limits.exceptions): Another limit has the same code, kind, direction, currency, and subject. |
| `link_not_shown` | 422 | `LinkNotShown` (contrib.auth.screens): Text typed for the act holds a link, an email address, or a number to call (422). |
| `lock_not_available` | 409 | `LockNotAvailable` (ddd.repository): Another transaction holds the row's lock, and the caller would not wait. |
| `maker_cannot_decide` | 403 | `MakerCannotDecide` (contrib.approvals.exceptions): Whoever submitted a request may not approve or reject it. |
| `maker_not_allowed` | 403 | `MakerNotAllowed` (contrib.approvals.exceptions): Whoever submitted the command may not make it (any more). |
| `method_not_allowed` | 405 | Starlette or FastAPI. |
| `metrics_disabled` | 403 | http.metrics: Set METRICS_TOKEN to expose metrics in staging and production. |
| `mfa_enabled` | 409 | contrib.auth.mfa: A second factor is on; turn it off first. |
| `missing_value` | 422 | http.errors: A required value is missing. |
| `mobile_number_taken` | 409 | `MobileNumberTaken` (contrib.auth.exceptions): Another user has that mobile number. |
| `multiple_found` | 409 | `MultipleFound` (ddd.exceptions): A lookup that expects one aggregate met several (`get_or_create`). |
| `no_enrolment` | 400 | contrib.auth.mfa: No enrolment is waiting for a code; start one first. |
| `no_open_period` | 422 | `NoOpenPeriod` (contrib.accounting.exceptions): No accounting period covers the entry's date (``REQUIRE_PERIOD``). |
| `no_second_factor` | 409 | contrib.auth.stepup: Turn on a second factor first: confirming it is you needs one. |
| `no_session` | 400 | contrib.auth.cookies: This request has no browser session. |
| `not_a_member` | 403 | domainkit.tenancy: `TENANCY.MEMBERSHIP` (or `MEMBER_PERMISSIONS`) says the caller does not belong to the tenant `TenantMiddleware` serves. |
| `not_acceptable` | 406 | resources.renderers: This resource cannot answer in a media type the request accepts. |
| `not_applied` | 424 | resources.batches: Another item of the batch failed, so nothing was applied. |
| `not_authenticated` | 401 | http.access: Authentication credentials were not provided. |
| `not_found` | 404 | `NotFound` (ddd.exceptions): The requested aggregate does not exist. contrib.auth.signup: Not Found. contrib.flags.dependencies: Not found. domainkit.tenancy: `PathTenant`, to a caller who does not belong to the path's tenant, as to a route that does not exist. Starlette or FastAPI. |
| `not_the_maker` | 403 | `NotTheMaker` (contrib.approvals.exceptions): Only whoever submitted a request may cancel it. |
| `overloaded` | 503 | http.shedding: The server is busy; try again shortly. |
| `passkey_not_found` | 404 | `PasskeyNotFound` (contrib.devices.exceptions): The user has no passkey with that id. |
| `passkey_refused` | 401 | `PasskeyRefused` (contrib.devices.exceptions): A passkey's answer does not hold; the reason is logged, not sent. |
| `passkeys_off` | 404 | `PasskeysOff` (contrib.devices.exceptions): `DEVICES.RP_ID` is not set: no passkeys here. |
| `password_change_required` | 403 | contrib.auth.api: This password was set for you: choose a new one to log in. |
| `password_checks_busy` | 503 | `PasswordChecksBusy` (contrib.auth.hashers): Every hashing thread is busy and the queue is full. |
| `password_required` | 400 | contrib.auth.stepup: Enter your password as well. |
| `period_closed` | 422 | `PeriodNotOpen` (contrib.accounting.exceptions): An entry, or a new period, dated on or before the end of a closed period. |
| `period_name_taken` | 409 | `PeriodNameTaken` (contrib.accounting.exceptions): Another period has that name. |
| `period_not_found` | 404 | `PeriodNotFound` (contrib.accounting.exceptions): No accounting period has that id. |
| `periods_overlap` | 422 | `PeriodsOverlap` (contrib.accounting.exceptions): A new period whose dates another period covers, or that ends before it starts. |
| `permission_denied` | 403 | `PermissionDenied` (ddd.exceptions): The actor may not perform the operation. |
| `phone_already_verified` | 409 | `PhoneAlreadyVerified` (contrib.phones.exceptions): The user verified this number already. |
| `phone_approval_required` | 403 | `PhoneApprovalRequired` (contrib.ciba.exceptions): This login must be approved from the user's mobile app (`CIBA.APPROVE_LOGINS`). |
| `phone_enrollment_required` | 403 | `PhoneEnrollmentRequired` (contrib.ciba.exceptions): The user has no bound device, and every login comes from one (`CIBA.APPROVE_LOGINS = "always"`). |
| `phone_not_found` | 404 | `PhoneNotFound` (contrib.phones.exceptions): The user has no verified number with that id. |
| `phone_required` | 403 | `PhoneRequired` (contrib.ciba.exceptions): Only the user's mobile app manages their logins and the ways into the account (`CIBA.APPROVE_LOGINS`, ADR 0130, ADR 0134). |
| `phone_unavailable` | 409 | `PhoneUnavailable` (contrib.ciba.exceptions): No phone of the signed-in user can be asked now: none is bound, `MAX_PENDING` requests wait, or the user reported one within `REPORT_COOLDOWN`. |
| `policy_removed` | 409 | `PolicyRemoved` (contrib.approvals.exceptions): The request's guard or policy no longer exists: it is neither decided nor run. |
| `push_token_refused` | 422 | `PushTokenRefused` (contrib.devices.exceptions): The push service does not know the token (`DEVICES.PUSH_TOKEN_CHECK`). |
| `precondition_failed` | 412 | `PreconditionFailed` (ddd.exceptions): The caller expected another version of the aggregate than the stored one. |
| `precondition_required` | 428 | resources.conditional: Send If-Match with the ETag of the version you are changing. |
| `qr_code_expired` | 422 | `QrCodeExpired` (contrib.ciba.exceptions): The QR code is unknown, was claimed, or expired. |
| `rate_limited` | 429 | http.ratelimit: `RATE_LIMIT` or a route's `Throttle`; contrib.auth: login, password, code, link, and signup throttles, and a flow's resend before `AUTH.STEP_FLOWS.RESEND_AFTER`. |
| `reauthentication_required` | 401 | `ReauthenticationRequired` (contrib.auth.stepup): A change to how one logs in needs the password, or a recent step-up. |
| `reference_reused` | 409 | `ReferenceReused` (contrib.accounting.exceptions): A source and reference that name an entry or a hold made otherwise. |
| `referenced` | 409 | http.errors: a foreign key refused the change. |
| `refresh_not_supported` | 400 | contrib.auth.authentication: Tokens are not refreshed here; log in again. |
| `renderer_unavailable` | 503 | `RendererUnavailable` (documents): The renderer could not render now: unreachable, failing, or refusing the login; `RendererNotConfigured`: no renderer is set. |
| `request_not_pending` | 409 | `RequestNotPending` (contrib.approvals.exceptions): The request was approved, rejected, cancelled, or has expired. |
| `request_tampered` | 409 | `RequestTampered` (contrib.approvals.exceptions): The request was changed outside the application: its seal does not hold. |
| `request_timeout` | 408 | http.middleware: The request body took too long to arrive. |
| `scanner_unavailable` | 503 | `ScannerUnavailable` (storage.scanning): The virus scanner could not scan the upload: 503, nothing kept. |
| `scope_not_held` | 403 | contrib.auth.personal_tokens: a token asked for a scope its owner does not hold. |
| `second_factor_required` | 401 | `SecondFactorRequired` (contrib.devices.exceptions): The user has a second factor: enrollment needs its code too. |
| `second_factor_unreadable` | 409 | `SecondFactorUnreadable` (contrib.auth.mfa): No key held opens the user's TOTP secret: `SECRET_KEY` changed without it in `SECRET_KEY_FALLBACKS` (`resealmfa`, `resetmfa`). |
| `service_busy` | 503 | `ServiceBusy` (exceptions): Something the operation needs is busy now; trying again later may work. |
| `sign_in_not_found` | 404 | `SignInNotFound` (contrib.ciba.exceptions): The user has no sign-in request with that id that waits for an answer. |
| `sign_in_unknown` | 400 | `SignInUnknown` (contrib.ciba.exceptions): No request has that handle, or it was redeemed, or is another client's. |
| `signup_taken` | 409 | contrib.auth.signup: An account already uses this address or this number, or the username the signup chose; log in, or reset the password. Another username is suggested only to a signup that chose one (since 2.5). |
| `slow_down` | 400 | `SlowDown` (contrib.ciba.exceptions): A poll came before the interval: wait 5 seconds more from now on. |
| `step_up_required` | 401 | contrib.auth.access: Confirm it is you: authenticate again to do this. |
| `step_up_unsupported` | 400 | contrib.auth.stepup: These credentials cannot step up: log in, then step up. |
| `tenant_mismatch` | 403 | `TenantMismatch` (ddd.tenancy): An aggregate of another tenant was handed to this tenant's repository. |
| `tenant_not_named` | 400 | domainkit.tenancy: The request names no tenant, where `TENANCY.REQUIRED`. |
| `tenant_required` | 403 | `TenantRequired` (ddd.tenancy): Tenant data was asked for with no tenant current. |
| `throttle_unavailable` | 503 | contrib.auth.throttling: Attempts cannot be counted right now; try again later. |
| `token_lifetime_too_long` | 422 | contrib.auth.personal_tokens: A personal token asked for longer than `AUTH.PERSONAL_TOKEN_MAX_AGE`, or for no end. |
| `token_not_found` | 404 | contrib.auth.personal_tokens: No such token. |
| `too_many_connections` | 503 | http.live: `LIVE_MAX_CONNECTIONS` or `LIVE_MAX_CONNECTIONS_PER_CALLER` is reached. |
| `too_many_keys` | 409 | `TooManyKeys` (contrib.devices.exceptions): The user has `MAX_PASSKEYS` (or `MAX_DEVICES`) already. |
| `too_many_phones` | 409 | `TooManyPhones` (contrib.phones.exceptions): The user holds `PHONES.MAX_PHONES` numbers already. |
| `too_many_tokens` | 409 | contrib.auth.personal_tokens: the user holds the most personal tokens allowed. |
| `too_much_to_show` | 422 | `TooMuchToShow` (contrib.auth.screens): The act cannot be shown whole on one screen: make it in smaller steps (422). |
| `transaction_closed` | 409 | `TransactionClosed` (contrib.ciba.exceptions): The transaction was confirmed or used already, or expired. |
| `transaction_confirmed` | 409 | contrib.auth.sca: This transaction was confirmed already. |
| `transaction_expired` | 409 | contrib.auth.sca: This transaction can no longer be confirmed; start it again. |
| `transaction_limit_exceeded` | 422 | `TransactionLimitExceeded` (contrib.limits.exceptions): A movement over the most one movement may be (``per_transaction``). |
| `transaction_needs_other_factors` | 409 | `TransactionNeedsOtherFactors` (contrib.ciba.exceptions): `AUTH.SCA.METHODS` asks for more than the phone's key proves: confirm with `/sca/{id}/confirm`. |
| `transaction_not_authorized` | 403 | `TransactionNotAuthorized` (contrib.auth.sca): No authorization holds for this transaction: get one, then try again (403). |
| `transaction_not_found` | 404 | `TransactionNotFound` (contrib.auth.sca): No transaction of the user waits under that id (404). |
| `unauthorized` | 401 | http.metrics: A valid metrics token is required. |
| `unbalanced_entry` | 422 | `UnbalancedEntry` (contrib.accounting.exceptions): An entry whose debits and credits differ in some currency. |
| `unknown_action` | 404 | `UnknownAction` (contrib.approvals.exceptions): No guarded command has that name. |
| `unknown_currency` | 422 | `UnknownCurrency` (money): A code that is neither an ISO 4217 currency nor a registered one. |
| `unknown_group` | 404 | `UnknownGroup` (contrib.auth.exceptions): No group has that name. |
| `unknown_identity_provider` | 404 | `UnknownProvider` (contrib.identity.exceptions): No identity provider has that name. |
| `unknown_permission` | 404 | `UnknownPermission` (contrib.auth.exceptions): No permission has that key (``<domain>.<codename>``). |
| `unknown_setting` | 404 | `UnknownSetting` (contrib.flags.exceptions): No dynamic setting is declared with that key. |
| `unknown_user_field` | 422 | `UnknownUserField` (contrib.auth.exceptions): The user model has no such field, or it changes another way. |
| `unreadable_file` | 422 | `FileRefused` (inspection), through http.uploads: The file's type's check could not read it (a damaged PDF or ZIP, XML that is not), or its process took more time or memory than `UPLOAD_CHECKS` gives it. |
| `unsafe_file` | 422 | `FileRefused` (inspection), through http.uploads: The file's type's check refused what it holds (scripts, actions, macros, embedded objects, outside links, a DTD, a password, too many pages or parts). |
| `unsafe_url` | 422 | `UnsafeURL` (outbound.guard): A URL that may not be called; the message never quotes it. |
| `unsafe_webhook_url` | 422 | `UnsafeTarget` (contrib.webhooks.guard): A webhook URL that may not be called; the message never quotes it. |
| `unsupported_device_key` | 422 | `UnsupportedKey` (contrib.devices.exceptions): Not a P-256 or Ed25519 public key. |
| `unsupported_file_type` | 415 | http.uploads: This type of file is not accepted. |
| `upstream_error` | 502 | `UpstreamError` (exceptions): A service this one called failed it: unavailable, too slow, or too large. |
| `upstream_response_too_large` | 502 | `ResponseTooLarge` (http.client): An answer was longer than ``MAX_RESPONSE_BYTES``, as sent or decompressed. |
| `upstream_timeout` | 504 | `CallTimeout` (http.client): A call took longer than its ``timeout``, retries included. |
| `upstream_unavailable` | 503 | `CircuitOpen` (http.client): Calls to a host fail at once while its circuit is open. |
| `user_not_found` | 404 | `UserNotFound` (contrib.auth.exceptions): No user has that id. |
| `username_taken` | 409 | `UsernameTaken` (contrib.auth.exceptions): Another user has that username. |
| `validation_error` | 422 | http.errors: The request is invalid. |
| `webhook_delivery_not_found` | 404 | `DeliveryNotFound` (contrib.webhooks.admin): No webhook delivery has that id. |
| `webhook_subscription_limit` | 422 | `SubscriptionLimitReached` (contrib.webhooks.owned): The owner has ``WEBHOOKS.MAX_SUBSCRIPTIONS_PER_OWNER`` subscriptions. |
| `webhook_subscription_not_found` | 404 | `SubscriptionNotFound` (contrib.webhooks.models): No webhook subscription has that id. |
| `wrong_code` | 422 | `WrongCode` (contrib.phones.exceptions): The code is not the one sent; a few more tries are left. |
| `wrong_match_code` | 422 | `WrongMatchCode` (contrib.ciba.exceptions): The number typed is not the page's: the sign-in is denied. |
| `wrong_password` | 400 | contrib.auth.api: Your old password was entered incorrectly. contrib.auth.mfa: Your password was entered incorrectly. contrib.auth.stepup: Your password was entered incorrectly. |
| `wrong_step` | 409 | contrib.auth.flows: The flow is not at this step; `GET` its flow to see its `next_step` (since 2.14, ADR 0204). |

## See also

- [Errors and responses](responses.md#errors): the error body, and which
  exception gives which status.
- [Validation](../validation.md): the errors of refused values.
- [Versioning](../versioning.md#what-is-public): why codes never change.
