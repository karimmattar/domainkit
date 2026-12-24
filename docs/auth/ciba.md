# Sign-in approvals

`domainkit.contrib.ciba` lets the user's phone approve sign-ins. A web
page, or another service, starts a sign-in request; the phone the user
bound shows who asks and from where; the user approves or denies it; the
page polls until then and gets a login. For other services it is an
OpenID Provider for CIBA (OpenID Connect's Client-Initiated Backchannel
Authentication). With one setting, the mobile app becomes the user's
identity: a web login works only once the phone approved it.

On this page you learn how to:

- install the domain and mount its routes;
- sign in on the web by push or by QR code;
- answer from the phone;
- confirm one act from the phone, for a signed-in session;
- make the mobile app the user's identity;
- let other services ask the phone, as OIDC clients;
- know what is limited, and what is stored.

ADR [0128](../adr/0128-approve-sign-ins-from-the-users-mobile-app.md)
records why it works this way.

## A first example

Install the `devices` extra, which the bound devices need, and `push`
for the push backends (FCM and APNs):

```bash
pip install "domainkit[devices,push]"
```

Install the domain after auth, messaging, notifications, and devices, run
`makemigrations` and `migrate`, and mount its routes:

```python
INSTALLED_DOMAINS = [
    "domainkit.contrib.contenttypes",
    "domainkit.contrib.auth",
    "domainkit.contrib.messaging",
    "domainkit.contrib.notifications",
    "domainkit.contrib.devices",
    "domainkit.contrib.ciba",
]
NOTIFICATIONS = {"PUSH_BACKEND": "..."}  # FCM, APNs: see Mail and notifications
CIBA = {"APPROVE_LOGINS": True}  # every key is optional
```

The routes go in `src/config/urls.py`, on the project's `router`, as
[part 0 of the tutorial](../tutorial/0-first-route.md#step-3-add-a-first-route)
mounts its first route:

```python
from domainkit.contrib.ciba.api import router as sign_in_router
from domainkit.contrib.devices.api import router as devices_router

router.include_router(devices_router, prefix="/auth")
router.include_router(sign_in_router, prefix="/auth")
```

Or mount every account route of the installed apps with one call (since
2.4, [ADR 0138](../adr/0138-mount-an-accounts-routes-with-one-call.md)):

```python
from domainkit.contrib.auth.routing import account_router

router.include_router(account_router(), prefix="/auth")
```

The app has bound the phone (`POST /auth/devices`) and registered its
push token (`POST /auth/devices/push-tokens`), as
[Passkeys and bound devices](devices.md) shows. The web page starts a
sign-in by push:

```http
POST /auth/app-sign-in/push
{"identifier": "ann@example.com"}
```

```json
{"request": "kq3D1...", "expires_in": 120, "interval": 5, "match_code": "47"}
```

The page shows `47`, keeps `request`, and polls every `interval` seconds:

```http
POST /auth/app-sign-in/token
{"request": "kq3D1..."}
```

```json
{"code": "authorization_pending", "detail": "The sign-in waits for the phone; ask again later."}
```

The phone gets a push that names the request and nobody. It lists what
waits, with requests signed by its bound key:

```http
GET /auth/app-sign-in/requests
X-Device-Id: 7b1c...
X-Device-Time: 1767225600123
X-Device-Signature: MEUCIQ...
```

```json
[{"id": "0b6f...", "kind": "sign_in", "channel": "push", "client": null, "binding_message": null, "address": "203.0.113.7", "browser": "Mozilla/5.0 ...", "same_network": false, "match_required": true, "transaction": null, "authorization": null, "created_at": "...", "expires_at": "..."}]
```

The user types the number the page shows, and approves:

```http
POST /auth/app-sign-in/requests/0b6f.../approve
{"match_code": "47"}
```

The page's next poll gets tokens, as `/login` gives them. `POST
/auth/app-sign-in/session` gives a browser session in cookies instead, as
`/session` does.

Instead of polling, the page may wait: `POST /auth/app-sign-in/wait
{"request"}` holds the response until the phone answers, at most
`WAIT_SECONDS` (20), and answers `{"status": "approved"}` as soon as it
does, or `{"status": "pending"}` at the end, to wait again. Denied,
expired, and unknown answer as a poll does. A wait never redeems the
request, nor counts as a poll, so a page that waits is never slowed
down: it redeems an approved request with `/token` or `/session`. The
wait reads the request every second, and at once when the approval
commits in its own process. `/app-sign-in/authorizations/wait`,
`/app-sign-in/transactions/wait` and `/app-sign-in/step-up/wait` do the
same for a session's asks, from that session only.

## How a sign-in works

A sign-in request starts on one of two channels:

- **Push.** The initiator names the user (`/app-sign-in/push`, or a CIBA
  client's `login_hint`). Each app of the user that gave a push token
  gets a notification. Its data is `{"type": "domainkit.sign_in",
  "request_id": "..."}`. It holds no personal data, since it goes
  through Apple's or Google's servers: the app fetches the details
  itself. Its text says what kind of request asks
  ([Push texts](#push-texts)), translated on the server (*new in 2.4*),
  into the user's language where the user model names it
  (`LANGUAGE_FIELD`), else the language of the request that started the
  sign-in, else `LANGUAGE_CODE`
  ([The language of codes](logging-in.md#the-language-of-codes)). The
  push holds no localization keys (FCM's `title_loc_key`, APNs's
  `title-loc-key`), so the app needs no strings of its own for it.
- **QR code.** The initiator names nobody (`/app-sign-in/qr`). Its page
  renders `qr` as a QR code. The phone that scans it sends it to
  `/app-sign-in/requests/claim`, and the request becomes its user's. A
  code works once, and can be scanned for `QR_TTL` (60 seconds,
  `qr_expires_in`); the page shows a new one if no phone scanned it.
  Once scanned, the phone has `REQUEST_TTL` to answer, as for a push:
  `expires_in` covers both, so keep polling after the code is scanned.
  Under `QR_NUMBER_MATCHING`, or [a page's policy](#a-policy-per-page),
  the page shows `match_code` beside the code too, and the phone types it
  once it scanned the code, as for a push.

Then the phone approves or denies, and the initiator polls with the
handle it got (`request`, or CIBA's `auth_req_id`). The poll answers:

| Answer | Meaning |
| --- | --- |
| tokens | Approved. The handle is spent: a second poll gets `sign_in_unknown`. |
| `authorization_pending` | Not answered yet. Poll again after `interval`. |
| `slow_down` | The phone has not answered, and this poll came before `interval` was up. The interval grows by 5 seconds, from now on. A request the phone approved or denied answers at once, however soon it is polled. |
| `access_denied` | The phone denied it. |
| `expired_token` | Its time is up: `REQUEST_TTL` (2 minutes) to answer a push or a scanned QR code, or `QR_TTL` for a QR code no phone scanned. Or its initiator withdrew it unanswered ([below](#withdrawing-a-request)). |
| `sign_in_unknown` | No request has the handle, or it was redeemed, or it is another initiator's. |

### Push texts

Each kind of request has its own words (since 2.5,
[ADR 0164](../adr/0164-let-the-asker-withdraw-a-phone-request-count-sessions-per-user-and-word-each-kind.md)),
so the user knows what asks before opening the app:

| Kind | Title | Body |
| --- | --- | --- |
| `sign_in` | Approve sign-in? | Open the app to approve or deny it. |
| `authorization` (an act) | Approve an action? | Open the app to see what it is, and approve or deny it. |
| `transaction` | Approve a transaction? | Open the app to see its amount and payee, and approve or deny it. |
| `step_up` (deprecated) | Confirm it's you? | Open the app to see what for, and approve or deny it. |

domainkit's catalogs have them in Arabic (`هل توافق على تسجيل الدخول؟`,
`هل توافق على الإجراء؟`, ...). `PUSH_TEXTS` gives a kind words of your
own, and `PUSH_TITLE` and `PUSH_BODY` give every kind `PUSH_TEXTS`
names none for; each field falls back on its own:

```python
CIBA = {
    "PUSH_TEXTS": {
        "authorization": {"TITLE": "Confirm a change?"},
        "transaction": {"TITLE": "Pay?", "BODY": "Open the app to check it."},
    },
}
```

Words of your own go out as you set them, unless your catalogs translate
them. Keep personal data out of them. Before 2.5 every kind was pushed
as a sign-in; a `PUSH_TITLE` or `PUSH_BODY` set then still reaches every
kind: unset it to give each kind its own.

## The phone's routes

Each route needs the user's credentials without scopes, and a request
signed by one of their bound devices (`DeviceSigned`): a stolen token
alone approves nothing. A refused signature is `401
device_signature_refused`.

| Route | Body | Answer |
| --- | --- | --- |
| `GET /auth/app-sign-in/requests` | | The requests waiting for an answer, oldest first. `?withdrawn=true` lists the asks their session withdrew too, to report ([below](#withdrawing-a-request)). |
| `POST /auth/app-sign-in/requests/claim` | `{"code"}`: what the QR code holds | The request, now the user's. |
| `POST /auth/app-sign-in/requests/{id}/approve` | `{"match_code"?}`, and an act's `"digest"` | `204`. |
| `POST /auth/app-sign-in/requests/{id}/deny` | `{"report"?}` | `204`. |

A request shows:

- `kind`: `sign_in`, `authorization` (one act of a signed-in session),
  `transaction`, `step_up` ([below](#asking-the-phone-from-a-signed-in-session)),
  or `device` ([A new phone asks to be bound](#a-new-phone-asks-to-be-bound));
- `client`: the name of the service that asks, or `null` for your own
  pages;
- `binding_message`: the text that service shows too, or what a step-up
  is for;
- `transaction`: a transaction's `amount`, `payee`, and `purpose`, read
  from auth's record; `null` for the other kinds;
- `authorization`: an act's `purpose`, the `shown` title and details, and
  its `digest`, read from auth's record; `null` for the other kinds;
- `address` and `browser`: where the sign-in was started;
- `same_network`: whether the phone is on that address now;
- `match_required`: whether approving needs the page's number;
- `withdrawn`: with `?withdrawn=true` only, whether its session withdrew
  it unanswered: the phone may report it, and nothing else (*new in
  2.7*).

Show all of it, and make "Deny" as easy to reach as "Approve".

`report: true` says the user did not start the sign-in: someone who knows
their identifier did. Every request of the user still waiting is denied,
`SignInReported` goes to the audit trail, and no push reaches the user
for `REPORT_COOLDOWN` (15 minutes). Without it, "Deny" ends that request
alone, and reports nothing: offer both, and keep "Not me" for what the
user did not start.

## Web sign-in routes

These routes are public. The two that start a sign-in take the login
captcha (`AUTH.CAPTCHA`), and are limited to `START_RATE` per client
address (`429 rate_limited`).

| Route | Body | Answer |
| --- | --- | --- |
| `POST /auth/app-sign-in/push` | `{"identifier"}` | `request`, `expires_in`, `interval`, and `match_code` under `NUMBER_MATCHING`. |
| `POST /auth/app-sign-in/qr` | | `request`, `expires_in`, `interval`, `qr`, `qr_expires_in`, and `match_code` under `QR_NUMBER_MATCHING`. |
| `POST /auth/app-sign-in/token` | `{"request"}` | Tokens, or a poll's answer. |
| `POST /auth/app-sign-in/session` | `{"request"}` | A browser session (cookies and `csrf_token`), or a poll's answer. |
| `POST /auth/app-sign-in/wait` | `{"request"}` | `{"status": "approved"}` once the phone approves, or `"pending"` after `WAIT_SECONDS`; never redeems. |
| `POST /auth/app-sign-in/cancel` | `{"request"}` | `204`: a QR sign-in no phone scanned withdrawn ([below](#withdrawing-a-request)); a push sign-in's handle gets `400 sign_in_unknown`. |

Keep `request` in the page's memory: never in the QR code, a URL, or
storage another page reads. Whoever holds it gets the login once the
phone approves.

The answer to `/push` is the same whoever the identifier names. The page
cannot tell a user who exists from one who does not, or who cannot be
asked now (see [What holds](#what-holds)).

### Withdrawing a request

A page that no longer wants the answer, its dialog closed, withdraws the
request with the handle it polls with (since 2.5,
[ADR 0164](../adr/0164-let-the-asker-withdraw-a-phone-request-count-sessions-per-user-and-word-each-kind.md)):
`POST /auth/app-sign-in/cancel {"request"}` for a QR sign-in no phone
scanned yet, and `…/authorizations/cancel` or `…/transactions/cancel`
for what a signed-in session asked, from that session alone.

- **An unanswered request ends now.** No phone can claim its QR code any
  more; the phone no longer lists it, and approving it is `404
  sign_in_not_found`; a poll answers `expired_token`. A session's act or
  transaction no longer counts against `MAX_PENDING`, so the page can
  ask again at once.
- **An answered or scanned one stays as it is.** Approved, the page can
  still redeem it: an act's authorization is confirmed already, and is
  not asked of the phone again. The phone approves an act and auth
  confirms it in one transaction, so a withdrawal never leaves one
  without the other. Denied, it stays denied. A QR code a phone scanned
  stays for that phone to answer, or report: a page that relayed it
  cannot take it back. The route answers `204` all the same.
- **A session's asks stay bounded.** Withdrawn or waiting, the asks the
  phone has not answered within `REQUEST_TTL` are at most twice
  `MAX_PENDING` (6): past it, asking is `409 phone_unavailable`,
  whatever `START_RATE` says. Closing a dialog or two asks again at
  once; a session that asks and withdraws in a loop stops.
- **A push sign-in is never withdrawn.** Whoever knows an identifier can
  start one, so it stays on the user's phone, counted against
  `MAX_PENDING` and open to a report, until it expires: were it
  withdrawn, a stranger could push in a loop, and each push would vanish
  before the user could report it. Its handle gets `400
  sign_in_unknown`.
- **Nothing is reported, and the user still can.** The user's pushes go
  on, and the audit trail records nothing. A withdrawn act or
  transaction leaves the phone's list, but its push names it: the phone
  reports it, `POST /auth/app-sign-in/requests/{id}/deny {"report":
  true}`, until `REQUEST_TTL` after it was asked, which starts
  `REPORT_COOLDOWN` as for any report. Its plain "Deny" is `404`: there
  is nothing left to deny.
- **An app opened without the push lists it** (since 2.7): `GET
  /auth/app-sign-in/requests?withdrawn=true` lists, among those waiting,
  the asks their session withdrew unanswered, until `REQUEST_TTL` after
  they were asked, each `"withdrawn": true`, with what it asked (an
  act's `authorization`, a transaction's `transaction`). Offer "Not me"
  alone: approving it and a plain "Deny" are `404`. Its `expires_at` is
  when it was withdrawn. Without the parameter the list is as in 2.6, so
  an app that does not know the mark never offers to approve one.
- **Only the initiator.** The handle names the request, and a session's
  request also names the credentials that asked: another login of the
  user, or another kind's route, gets `400 sign_in_unknown`, as for an
  unknown or redeemed handle.
- **What it asked about stays.** A withdrawn act's authorization, or a
  transaction, still waits to be confirmed: ask the phone again, or
  confirm it another way. The push already shown stays in the phone's
  notifications; the app finds the request gone.

### Hooks of the web pages

A domain can name what its pages start, refuse a start, or refuse an
approval, without its own routes. It registers on two hook points of
`domainkit.contrib.ciba.hooks` in `ready()`:

- `on_start(hook)`: `async def hook(request) -> str | SignInPolicy | None`,
  when the project's page starts a push or a QR sign-in. It returns a
  binding message, shown on the page and on the phone ("Sign in to the
  dashboard"; 1 to 64 printable characters), a `SignInPolicy`
  ([below](#a-policy-per-page)), or None; it raises to refuse the start,
  as any route's error. The first message given is kept; every hook
  runs.
- `on_approve(hook)`: `async def hook(request, user, sign_in) -> None`,
  before a phone's approval of the user's own request is recorded; it
  raises `PermissionDenied`, or an HTTP error of 403, to refuse it, and
  nothing is approved. The refusal denies the request, as the phone's
  "Deny" would, reporting nothing: the page's poll and wait answer
  `access_denied` at once (since 2.5). A hook that denies it itself
  first keeps working. Any other error is no refusal, and leaves the
  request waiting for the phone to try again: a conflict to retry
  (`ConcurrentUpdate`), a throttle (429), a rule of another kind (422),
  the hook's own failure (5xx).

`domainkit.contrib.ciba.api.count_start(request)` counts a start of a
project's own route against `START_RATE`, with the built-in ones;
`count_start(request, user=user)` counts what a signed-in session asks
that user's phone, per user.

### A policy per page

A hook can ask more, or less, of one page's sign-ins than the settings
do (since 2.4,
[ADR 0155](../adr/0155-choose-number-matching-and-the-same-network-per-page.md)).
It returns a `SignInPolicy` in place of a message; each field it leaves
None keeps the setting:

| Field | Setting it stands for | Meaning |
| --- | --- | --- |
| `binding_message` | | As a message returned alone. |
| `number_matching` | `NUMBER_MATCHING` for a push, `QR_NUMBER_MATCHING` for a QR code | Whether the phone types the two digits the page shows. |
| `same_network` | `QR_SAME_NETWORK` | `"warn"` or `"require"`: what a phone on another address than the page gets when it claims the page's QR code. A push has no code to claim. |

```python
from domainkit.contrib.ciba.hooks import SignInPolicy, on_start

DASHBOARD = "https://admin.example.com"


async def per_page(request: Request) -> SignInPolicy:
    if request.headers.get("origin") == DASHBOARD:
        return SignInPolicy(
            binding_message="Sign in to the dashboard",
            number_matching=True,
            same_network="require",
        )
    return SignInPolicy(number_matching=False)  # the shop


class AccountsConfig(DomainConfig):
    def ready(self) -> None:
        on_start(per_page)
```

The dashboard's QR codes then come with a `match_code` the page shows;
the phone that scanned one lists it with `match_required` true, and
types the number to approve (a wrong number denies the request, as for a
push). A phone on another network cannot claim them (`403
different_network`). The shop's pushes ask no number. The policy is
decided from the start's request alone, so the answer says nothing of
the user, and it stays with the request until it is answered: a setting
changed meanwhile reaches only the requests whose page gave none. When
several hooks answer, the first message is kept, the number is asked if
one asks it, and the same network is required if one requires it: a
hook relaxes a setting only where no other asks more. A value the start
cannot apply is the project's mistake, a `500`, and nothing is stored.

Asking the phone from a signed-in session (an act, a transaction) starts
from no page: those requests follow `NUMBER_MATCHING`.

**Anyone can start from any page.** The policy follows what the request
says of its page (an `Origin`, a path, a header), and whoever starts a
sign-in chooses that. A push started as the shop's, with no number,
reaches whichever user it names, and its login is a login like any
other. So let a page ask less only where that is safe for every user,
or keep the stronger policy for those who need it in `on_approve`, which
sees the request, its `match_code` set when the number was asked:

```python
async def staff_need_the_number(request, user, sign_in) -> None:
    if user.is_staff and sign_in.kind == "sign_in" and sign_in.match_code is None:
        raise PermissionDenied("Sign in from a page that shows a number.")


on_approve(staff_need_the_number)
```

A number on a QR code does not stop a relayed code: whoever shows the
user someone else's code shows its number too. It makes the user read
the page that started the sign-in, which a code that reached them as a
picture, or as a link they tapped (`QR_FORMAT`), does not need.

## Asking the phone from a signed-in session

A web session that is signed in already can ask the user's phone to
confirm one act, or one transaction. The routes need credentials without
scopes, and only the session that asked redeems the answer: the request
is bound to its credentials.

| Route | Body | Answer |
| --- | --- | --- |
| `POST /auth/app-sign-in/authorizations/{id}` | | `request`, `expires_in`, `interval`, `match_code`. |
| `POST /auth/app-sign-in/authorizations/token` | `{"request"}` | `{"authorization", "expires_at"}`, as `/auth/authorizations/{id}/confirm` answers; or a poll's answer. |
| `POST /auth/app-sign-in/authorizations/wait` | `{"request"}` | As `/app-sign-in/wait`, for this session's act. |
| `POST /auth/app-sign-in/authorizations/cancel` | `{"request"}` | `204`: this session's act withdrawn ([Withdrawing a request](#withdrawing-a-request)). |
| `POST /auth/app-sign-in/transactions/{challenge_id}` | | Deprecated in 2.15 ([Transactions](#transactions)): `request`, `expires_in`, `interval`, `match_code`. |
| `POST /auth/app-sign-in/transactions/token` | `{"request"}` | `{"authorization", "expires_at"}`, as `/auth/sca/{id}/confirm` answers; or a poll's answer. |
| `POST /auth/app-sign-in/transactions/wait` | `{"request"}` | As `/app-sign-in/wait`, for this session's transaction. |
| `POST /auth/app-sign-in/transactions/cancel` | `{"request"}` | `204`: this session's transaction withdrawn. |
| `POST /auth/app-sign-in/step-up` | `{"message"}` | Deprecated ([below](#the-pages-words-and-a-window-deprecated)): `request`, `expires_in`, `interval`, `match_code`. |
| `POST /auth/app-sign-in/step-up/token` | `{"request"}` | Deprecated: the step-up, `amr` `["hwk"]`, as `/auth/step-up` answers it; or a poll's answer. |
| `POST /auth/app-sign-in/step-up/wait` | `{"request"}` | Deprecated: as `/app-sign-in/wait`, for this session's step-up. |

A handle redeems only as what it was asked for: an act's or a step-up's
is never a login, and a login request never steps a session up. Staff acting as the
user cannot ask their phone (`401 reauthentication_required`). A user
whose phone cannot be asked now (none bound, `MAX_PENDING` waiting, twice
as many unanswered asks within `REQUEST_TTL`, withdrawn ones too, or a
recent report) gets `409 phone_unavailable`. Since 2.16 its body says
which (`reason`: `unbound`, `pending`, `unanswered`, or `reported`) and,
for the three that pass by themselves, when (`retry_at`, and a
`Retry-After` header), so a page tells the user what to do:

```json
{"detail": "Your mobile app cannot be asked now: bind it, or answer what waits.",
 "code": "phone_unavailable", "reason": "reported",
 "retry_at": "2026-12-23T11:42:07+00:00"}
```

Support sees why a user's phone cannot be asked, and their last
requests, with `phone_status(user_id)` (or `manage.py ciba phone
USER_ID`), and lifts a report made by mistake ("Not me" on one's own
request) with `lift_report(user_id, reason=...)` (or `manage.py ciba
liftreport USER_ID --reason ... --operator ...`): the requests stay
denied, and the lift is audited as `ciba.report_lifted`, with the reason.
Mount them behind your own staff routes and permissions; the admin API
does not serve them yet. Each request is counted
against `START_RATE` per user, from any address, so an office's staff
behind one address each have the rate (since 2.5; per address before,
with the page's sign-ins). A refusal says `Too many requests were sent
to your phone`. Each request shows the page's number under
`NUMBER_MATCHING`.

### Confirming one act

An act declared as an `Action` asks for an authorization of its own
([Authorizing one act](actions.md)), and the phone confirms it (since
2.4, [ADR 0144](../adr/0144-authorize-one-act-not-a-window-of-time.md)).
The page asks for the authorization, then asks the phone, and polls (or
waits, `POST /auth/app-sign-in/authorizations/wait {"request"}`):

```http
DELETE /organizations/7/memberships/42                     401 authorization_required
POST   /organizations/7/memberships/42/authorization       201 {"id": "9f0c...", "shown": {...}, "methods": ["phone"]}
POST   /auth/app-sign-in/authorizations/9f0c...            200 {"request": "kq3D1...", "expires_in": 120,
                                                                "interval": 5, "match_code": "47"}
POST   /auth/app-sign-in/authorizations/token {"request"}  200 {"authorization": "9f0c....mYd3...", "expires_at": "..."}
DELETE /organizations/7/memberships/42
       Action-Authorization: 9f0c....mYd3...               204
```

The phone gets the sign-in's push, which names the request and nothing
of the act. It lists the request with `kind` `authorization` and an
`authorization` object, read from auth's record: the words the server
built when the page asked, never words the page sent.

```json
{"id": "0b6f...", "kind": "authorization", "binding_message": null, "match_required": true,
 "authorization": {"id": "9f0c...", "purpose": "organizations.end_membership",
                   "shown": {"title": "End a membership",
                             "details": [{"label": "Member", "value": "Alice Smith"},
                                         {"label": "Organization", "value": "Acme"}]},
                   "expires_at": "...", "methods": ["phone"], "digest": "5d41..."},
 "address": "203.0.113.7", "browser": "Mozilla/5.0 ...", "...": "..."}
```

Show the title and every detail. The phone approves with the page's
number and the act's digest, in a request its device signs, as it signs
every other:

```http
POST /auth/app-sign-in/requests/0b6f.../approve
X-Device-Id: 7b1c...
X-Device-Time: 1767225600123
X-Device-Signature: MEUCIQ...
{"match_code": "47", "digest": "5d41..."}
```

- **The signature covers the digest.** It covers the request's body,
  which holds the digest the phone was shown. Auth keeps the device, its
  public key, the bytes it signed, its signature, and when, with the
  authorization: the approval can be checked again once the device is
  unbound, and with the evidence ledger installed it outlives the row.
- **Another digest denies the request**: `409 authorization_changed`.
  Without one, `422 digest_required`, and the request still waits. A
  wrong number denies it, as for a sign-in.
- **The phone proves `hwk` and `phone`.** An act whose methods are
  `["phone"]` takes the phone's approval, and refuses a code. An act that
  asks for the password (`pwd`) is not the phone's to confirm: asking the
  phone is `409 authorization_needs_other_factors`.
- **Only the session that asked.** Another login of the user, even its
  phone's, gets `404 authorization_not_found` when it asks the phone,
  and `sign_in_unknown` when it polls.

The app registers the phone as a way to confirm action authorizations,
for every user with a bound device: asking for an authorization needs no
authenticator app then (`409 no_second_factor` otherwise), and `check`
takes an act that asks the phone alone (`auth.E108` refuses it where
this app is not installed).

### Transactions

*Deprecated in 2.15, with `auth.sca`; 3.0 removes these routes.* The
four `/app-sign-in/transactions/...` routes answer with a `Deprecation`
header (RFC 9745) and a `Link` to the guide, and asking warns
(`DomainkitDeprecationWarning`). Declare the payment as an `Action`, and
have the phone confirm it as any act
([Confirming one act](#confirming-one-act);
[upgrading.md](../upgrading.md#move-from-authsca-to-action-authorizations)).

A transaction is one of the user's `auth.sca` transactions
([Transactions authorized for one amount and payee](step-up.md#transactions-authorized-for-one-amount-and-payee)).
The phone lists it with `kind` `transaction` and a `transaction` object:
the amount, payee, and purpose read from auth's record, never text the
page sent. Once approved, the authorization is spent as any other: on
that amount and payee, once. A transaction whose `AUTH.SCA.METHODS` asks
for the password too is refused with `409 transaction_needs_other_factors`:
a key in the phone proves possession, not what the user knows.

### The page's words, and a window: deprecated

`POST /app-sign-in/step-up` takes words the page chose (`{"message"}`, at
most 64 printable characters, such as `"Add payee DE89 3704 0044"`), and
the phone lists the request with `kind` `step_up` and the message in
`binding_message`. Once approved, with the page's number under
`NUMBER_MATCHING`, `POST /app-sign-in/step-up/token` steps the session
up: it proves `hwk`, which stands for an authenticator's code, so every
route behind `StepUp(max_age=...)` lets it through, as after
`/auth/step-up`, with any arguments, until `max_age` passes.

```python
from datetime import timedelta

from fastapi import Depends

from domainkit.contrib.auth import StepUp
from domainkit.http.access import Require


@router.post("/payees", dependencies=[Depends(Require(StepUp(timedelta(minutes=5))))])
async def add_payee(payee: PayeeIn) -> PayeeOut: ...
```

Nothing ties the page's words to what the session does next. The phone
says "Add payee DE89...", and the server allows every guarded change for
five minutes; a copy of the session that asks in words of its own needs
only the user's tap and the page's number.

Both routes are deprecated in 2.4, and 3.0 removes them. Through 2.x they
work as before, answer with `Deprecation: @1794700800` (RFC 9745) and a
`Link` to this section (`rel="deprecation"`), and the asking route warns
once a process (`DomainkitDeprecationWarning`). Declare the act as an
`Action` instead, put `StepUp(for_=...)` on its route, and have the phone
confirm it ([above](#confirming-one-act)): the phone then shows the
server's words, and its approval is worth that act, with its arguments,
once ([Upgrading](../upgrading.md#move-from-the-phones-free-text-step-up-to-action-authorizations)).
The framework's own back-office acts have built-in actions for this
(since 2.5): the admin API's changes (`AUTH["ADMIN_ACTION"]`) and a
request's steps (`APPROVALS["SUBMIT_ACTION"]`, `APPROVE_ACTION`,
`REJECT_ACTION`, `CANCEL_ACTION`); turn them on, and the window is no
longer needed there
([The framework's own acts](actions.md#the-frameworks-own-acts-the-admin-api-and-approvals)).

## The mobile app as identity

With `CIBA = {"APPROVE_LOGINS": True}`, a user who bound a device logs in
only:

- from that device, which signs the login request (`/login`, `/session`,
  `/mfa/login`, the passkey login, an identity provider's login);
- or once approved from it, through `/app-sign-in`.

`phone_identity()` gives the settings of the three apps that go together
for this (since 2.4): the mode, enrollment and login by the device's key,
and a credential change that keeps the phone logged in. Your own keys win:

```python
from domainkit.contrib.presets import phone_identity

AUTH, DEVICES, CIBA = phone_identity(auth={"IDENTIFIERS": ("email",)})
```

`phone_identity(strict=True)` sets [the strict mode](#strict-mode-every-login-from-the-phone).

Any other login of that user is `403 phone_approval_required` ("Approve
this sign-in from your mobile app."). A user with no bound device logs in
as before: the app's first login has to bind it. So the cycle runs from
the phone: sign up and verify there ([Signing up](logging-in.md)), log
in, bind the device, and approve every web sign-in afterwards.

The app's own logins sign their request with the device key, like any
other request:

```http
POST /auth/login
X-Device-Id: 7b1c...
X-Device-Time: 1767225600123
X-Device-Signature: MEUCIQ...
{"identifier": "ann@example.com", "password": "..."}
```

`DEVICES = {"DEVICE_LOGIN": True}` adds `POST /auth/devices/login`: the
signature alone logs the device's user in, with no password. The app
keeps the key behind the phone's biometrics, so unlocking it is the
login, as banking apps do. Refused signatures count against
`AUTH.LOGIN_RATE` per address.

A user who lost every bound phone cannot log in anywhere, and recovers
through support only: no code and password alone move an account to a
new phone. Staff check who is asking, then run `unbinddevices`:

```bash
python manage.py unbinddevices ann
```

Every device and push token of the user goes, and every session ends.
The user logs in with their other factors, and binds the new phone; in
[strict mode](#strict-mode-every-login-from-the-phone) the new phone
enrolls.

A user who moves to a new phone signs the new app in as the web does:
the new app starts `/app-sign-in/push` (the old phone gets the push) or
shows `/app-sign-in/qr` (the old phone scans it), and binds itself once
approved. Only a user who lost every bound phone needs `unbinddevices`.

Logins issued before you turn the setting on stay valid. To end them,
log users out everywhere.

A sign-in approved from the phone runs every login gate too, as `/login`
does: the approval stands for the device's signature in this app's gate,
and the gates of your own domains still judge it.

### Strict mode: every login from the phone

With `CIBA = {"APPROVE_LOGINS": "always"}`, a user with no bound device
does not log in either: `403 phone_enrollment_required`. Every login is
then one of these:

- signed by a bound device;
- approved from one, through `/app-sign-in`;
- the enrollment of the user's first device (`POST /devices/enroll`,
  [Enrolling a first device](devices.md#enrolling-a-first-device)).

No web page logs in with a password: `/login` and `/session` refuse
every request no bound device of the account signed, before they look
at the password, with one answer for every account and none (`403
phone_approval_required`, since 2.4). Such a request could never log
anyone in, so it confirms no guessed password, says nothing of the
account's devices, and spends none of its count of wrong passwords. An
app without a key enrolls first. A user signs up and verifies
(`/signup`, a code), enrolls the phone, and from then on the phone is the
only way in: its signed logins, or `DEVICE_LOGIN` behind the phone's
biometrics. Turn enrollment on with it:

```python
CIBA = {"APPROVE_LOGINS": "always"}
DEVICES = {"ENROLLMENT": True, "DEVICE_LOGIN": True}
```

`ciba.E005` refuses `"always"` without `DEVICES.ENROLLMENT`: nobody could
log in at all. Users who logged in before you turned it on keep their
logins until they end.

The first superuser needs a proved address or number too: enrollment
codes go nowhere else
([ADR 0141](../adr/0141-codes-that-open-an-account-go-only-where-it-was-proved.md)).
Make it with `createsuperuser --verify`, which mails a code to its
address (or texts its number) and asks for it, or sign up in the app,
enroll the phone, and run `createsuperuser --promote` with the address
([commands](../reference/commands.md#createsuperuser-make-a-user-who-may-do-everything),
*new in 2.5*). A superuser made without either could never enroll, and
so never log in; the command says so when it makes one. `createsuperuser
--promote <its username> --verify` proves the address of one made before.

### Managing logins from the phone

In both modes, the phone is where a user sees and ends their logins
(since 2.2). The app calls auth's routes, signed by its device key like
its other requests:

| Request | Answer |
| --- | --- |
| `GET /auth/tokens` | Each login, with how it signed in (`push`, `qr`, `password`, ...), its browser or app, its address, and `current` for the phone's own ([Where each login came from](logging-in.md#where-each-login-came-from)). |
| `DELETE /auth/tokens/{id}` | `204`: that login ends, wherever it is used. |
| `POST /auth/logout` with `{"others": true}` | `204`: every login but the phone's ends. Personal tokens stay. |
| `POST /auth/logout` with `{"everywhere": true}` | `204`: every token of the user ends, the phone's too. |

```http
GET /auth/tokens
Authorization: Bearer dkt_...
X-Device-Id: 7b1c...
X-Device-Time: 1767225600123
X-Device-Signature: MEUCIQ...
```

For a user with a bound device, the same requests unsigned, from a web
session or anything else, are `403 phone_required` ("Manage your logins
from your mobile app."). A stolen web session cannot list the logins or
end the phone's, and the phone sees it and ends it. A web page can still
log itself out (`POST /auth/logout` without a body, or `DELETE` of its
own token). A user with no bound device manages their logins as before.

The check is auth's `on_manage_logins` hook
([Who manages logins](logging-in.md#who-manages-logins)); the app
registers it when it starts.

The same check guards every way into the account, and every way to reach
the phone (since 2.3,
[ADR 0134](../adr/0134-bind-another-device-from-a-bound-one.md)):

| Request | Why it is the phone's |
| --- | --- |
| `POST /auth/devices` | A second device counts as the user's phone ([Binding another device](devices.md#binding-another-device)). |
| `DELETE /auth/devices/{id}` | It ends the device's logins with it. |
| `POST /auth/devices/push-tokens`, `DELETE /auth/devices/push-tokens/{id}` | Sign-in pushes go to those tokens. |
| `POST /auth/tokens` | A personal token outlasts `others`. |
| `POST /auth/identity/{name}/link`, `DELETE /auth/identity/linked/{name}` | A linked identity logs the user in. |

It guards the second factors too: turning the authenticator app
on or off, new recovery codes, and adding or removing a passkey are the
phone's to do, so a stolen web session cannot add a factor of its own and
step up without the phone. And choose what a password change does to the phone's login:
`AUTH.CREDENTIAL_CHANGE_DEVICE_LOGINS = "keep"` (or `"ask"`), so a thief
who knows the password cannot sign the phone out ([Credential changes and the phone](logging-in.md#credential-changes-and-the-phone)):

```python
CIBA = {"APPROVE_LOGINS": True}
AUTH = {**AUTH, "CREDENTIAL_CHANGE_DEVICE_LOGINS": "keep"}
```

### A new phone asks to be bound

A user who has a bound phone binds another only from it. The new phone
shows a QR code, and the old one scans it and approves (since 2.4,
[ADR 0137](../adr/0137-a-new-phone-asks-and-the-bound-one-approves.md)).
Nothing reaches the user's phone unless they scan a code themselves: this
is how Signal and WhatsApp link a device
([Signal](https://signal.org/blog/a-synchronized-start-for-linked-devices/),
[WhatsApp](https://www.techadvisor.com/article/743525/how-to-use-whatsapp-on-two-phones.html)).

| Endpoint | Who | Answer |
| --- | --- | --- |
| `POST /app-sign-in/device` | anyone, signed by the new key | `{"name", "public_key"}`: `200` with `request`, `expires_in`, `interval`, `qr` and `qr_expires_in`. |
| `POST /app-sign-in/requests/claim` | the old phone (`DeviceSigned`) | `{"code"}`: the request, now its user's, as `GET /app-sign-in/requests` lists one. |
| `POST /app-sign-in/device/token` | anyone, signed by the new key | `{"request", "public_key"}`: `201` with the tokens of a login and the `device`, once approved; until then `400 authorization_pending`. |

1. The new phone makes its key and asks for a code. Both of its requests
   carry `X-Device-Time` and `X-Device-Signature`, made with the new key,
   and no device id yet. It names no account.
2. It shows `qr` as a QR code. The user opens the app on their bound
   phone and scans it, within `qr_expires_in` seconds.
3. The old phone is shown the request: its `kind` is `device`,
   `binding_message` is the name the new phone gave, `address` where it
   asked from, and `same_network` whether the two phones share one. Show
   them all, and warn when `same_network` is false: a code a stranger
   shows the user, from far away, binds the stranger's phone. The old
   phone approves or denies it, with no number to type.
4. The new phone polls `/app-sign-in/device/token` every `interval`
   seconds. Once approved, its key is bound and it is logged in, and the
   user is mailed ([The user is told](devices.md#the-user-is-told)).

Only the key that asked redeems the request: the handle alone binds
nothing. `401 device_signature_refused` means the key did not sign the
request; `422 qr_code_expired` that the code was scanned already, or too
late; `403 different_network` that `QR_SAME_NETWORK = "require"` refused a
phone on another network; `409 too_many_keys` that the user holds
`DEVICES.MAX_DEVICES`. A user with no bound phone enrolls instead
([Enrolling a first device](devices.md#enrolling-a-first-device)).

The new phone does not name the account, and no push is sent: a request
a stranger could aim at a user's phone is how WhatsApp accounts were
taken over in the *GhostPairing* campaign
([Gen Digital](https://www.gendigital.com/blog/insights/research/ghostpairing-whatsapp-attack)),
and unasked-for pushes get approved
([number matching alone is not enough](https://authsignal.com/blog/articles/push-authentication-best-practices-and-why-number-matching-alone-is-not-enough)).
[ADR 0137](../adr/0137-a-new-phone-asks-and-the-bound-one-approves.md#references)
lists the sources.

### Login gates

The setting works through auth's login gates
(`domainkit.contrib.auth.gates`). Every auth route that issues a login
runs the gates on its request and user first. A gate refuses by raising.
A domain registers one in `ready()`:

```python
from domainkit.contrib.auth.gates import on_login_gate


async def office_hours(request: Request, user: AbstractBaseUser) -> None:
    if not open_now():
        raise PermissionDenied("Logins open at 8.")


class OfficeConfig(DomainConfig):
    def ready(self) -> None:
        on_login_gate(office_hours)
```

Gates fail closed. While one is registered, a login issued without
passing them raises `LoginNotGated`, so a route that forgets them cannot
issue. A login route of your own calls them before it issues:

```python
from domainkit.contrib.auth.integration import issue_login, pass_login_gates


@router.post("/kiosk/login", dependencies=[Public])
async def kiosk_login(body: KioskIn, request: Request) -> TokenOut:
    user = await check_kiosk_card(body)
    await pass_login_gates(request, user)
    issued = await issue_login(user)
    ...
```

Code that issues a login on the server side, with no request to judge,
wraps it in `gates_passed(user.id)`.

A gate sees how the login is made with `login_origin(request)` (since
2.4, [ADR 0146](../adr/0146-show-gates-how-a-login-was-made-and-let-a-login-keep-shorter-limits.md)):
its `method`, what it proved (`amr`, in RFC 8176's names: `pwd`, `otp`,
`hwk`, `mfa`), `at`, and the bound device that signed the request
(`device_id`). Each auth, devices, ciba and identity login route names
them ([How a login was made](logging-in.md#how-a-login-was-made)). A
login a page redeems at `/app-sign-in/token` or `/session` also names
the sign-in request (`sign_in_request_id`) and its `binding_message`,
what the page's `on_start` hook named it (since 2.5,
[ADR 0164](../adr/0164-let-the-asker-withdraw-a-phone-request-count-sessions-per-user-and-word-each-kind.md));
`on_session_limits` sees them too. A gate decides by them, not by the
path or the `Origin` of the redeem:

```python
from domainkit.contrib.auth.gates import login_origin


async def staff_need_a_second_factor(request: Request, user: AbstractBaseUser) -> None:
    origin = login_origin(request)
    if user.is_staff and (origin is None or not {"otp", "mfa"} & origin.amr):
        raise PermissionDenied("Staff log in with a code or a passkey.")
    if user.is_staff and origin is not None and origin.device_id is not None:
        raise PermissionDenied("Staff log in from the dashboard, not the app.")


async def dashboard_is_for_staff(request: Request, user: AbstractBaseUser) -> None:
    origin = login_origin(request)
    if origin is not None and origin.binding_message == "Sign in to the dashboard":
        if not user.is_staff:
            raise PermissionDenied("Only staff sign in to the dashboard.")
```

Whoever starts a sign-in chooses its page
([A policy per page](#a-policy-per-page)): let a message make a gate
stricter, never looser.

The device is known once the devices app checked the request's
signature. With `CIBA.APPROVE_LOGINS`, ciba's gate does; a gate that runs
before it, or a project without it, calls
`signing_device(request, user)` (`domainkit.contrib.devices.binding`)
first. A login route of your own passes them on:
`pass_login_gates(request, user, method=LoginMethod.PASSWORD,
amr={"pwd"})`.

A gate that needs no password registers with `on_password_login` instead:
it runs before `/login` and `/session` check the password, given the
request and the identifier, and must answer the same whatever account the
identifier names. What it refuses is never checked, counted, or audited
as a wrong password. Strict mode's `signed_password_login` is one. The
login gates still run once the password held, and a password staff set
is changed on first use only after they all passed: a refused login
replaces no password, and ends no login.

## OIDC clients

Other services (a call centre, a point of sale, a partner's site) ask the
phone through the OpenID Provider's routes. Mount them, and their
metadata at the root:

```python
from domainkit.contrib.ciba.oidc import router as ciba_router
from domainkit.contrib.ciba.oidc import well_known

router.include_router(ciba_router, prefix="/oauth")
router.include_router(well_known)
```

The ID tokens are signed with `AUTH.JWT`'s key, which must be asymmetric,
with an `ISSUER` (`ciba.E002` refuses to start otherwise):

```python
AUTH = {
    "JWT": {
        "ALGORITHM": "ES256",
        "SIGNING_KEY": env("JWT_PRIVATE_KEY"),
        "VERIFYING_KEY": env("JWT_PUBLIC_KEY"),
        "ISSUER": "https://id.example.com",
    },
}
```

Register each client with the `ciba` command. Generate its secret, and
pipe it in: the command reads it from the standard input, never prints
it, and keeps only its SHA-256. Hand the secret to the client yourself.

```bash
openssl rand -base64 32 > acme.secret
python manage.py ciba add "Acme Bank" --scope payments.add_payment < acme.secret
```

```text
client_id: ciba_2kQ...
```

A client proves itself one of three ways:

- `client_secret_basic` (the default) or `client_secret_post`: a secret of
  at least 32 characters, kept as its SHA-256.
- `private_key_jwt` (`--method private_key_jwt --jwks file.json`), as
  FAPI asks: the client signs an assertion (RFC 7523) with one of its
  public keys. It must use an asymmetric algorithm, and name the client
  in `iss` and `sub`. Its `aud` is the issuer or the endpoint's URL, its
  `exp` at most `ASSERTION_MAX_AGE` (5 minutes) away. Its `jti` works
  once. It needs PyJWT (`domainkit[jwt]`).

The client asks for a sign-in:

```http
POST /oauth/bc-authorize
Authorization: Basic Y2liYV8ya1E...
Content-Type: application/x-www-form-urlencoded

scope=openid%20payments.add_payment&login_hint=ann%40example.com&binding_message=TX-7731
```

```json
{"auth_req_id": "f4M...", "expires_in": 120, "interval": 5}
```

The phone shows "Acme Bank" and "TX-7731", which the client shows too.
The client polls the token endpoint:

```http
POST /oauth/token
Authorization: Basic Y2liYV8ya1E...
Content-Type: application/x-www-form-urlencoded

grant_type=urn:openid:params:grant-type:ciba&auth_req_id=f4M...
```

```json
{"access_token": "Ws1...", "token_type": "Bearer", "expires_in": 600, "scope": "openid payments.add_payment", "id_token": "eyJ..."}
```

| Route | What it does |
| --- | --- |
| `POST /oauth/bc-authorize` | CIBA's authentication request: `scope` with `openid`, exactly one `login_hint` (an identifier) or `id_token_hint` (an ID token this provider gave the client), and a `binding_message` of at most 64 printable characters. `requested_expiry` is accepted, not honoured. |
| `POST /oauth/qr-authorize` | This framework's extension: the same without a hint. Answers `qr` too, for the client's page to show. |
| `POST /oauth/token` | The CIBA grant: polls, then the tokens. |
| `GET /.well-known/openid-configuration` | The provider's metadata: the endpoints, `poll` as the only delivery mode, the client authentication methods. |
| `GET /.well-known/jwks.json` | The public keys of the ID tokens: the current one and `AUTH.JWT.PREVIOUS_KEYS`. |

The access token is opaque. It carries the scopes asked, narrowed to
those the client may have (`--scope`) and the user holds: it never
carries more than the user may do. It works for `ACCESS_TOKEN_TTL` (10
minutes), comes with no refresh token, and shows in the user's token
list as `ciba:<client_id>`.

The ID token carries `iss`, `sub` (the user's id), `aud` (the client),
`iat`, `exp` (`ID_TOKEN_TTL`), `auth_time`, `amr` (`["hwk"]`, a key held
in hardware), and `at_hash`.

The endpoints take form bodies, each parameter once, and answer errors in
OAuth's format (`{"error", "error_description"}`), never cached. A client
that does not prove itself is `401 invalid_client`. The token endpoint
answers a poll's refusals by CIBA's names (`invalid_grant` for an unknown
handle). Each client starts at most `CLIENT_RATE` requests
(`429 rate_limited`). An unknown `login_hint` gets a request like any
other, not `unknown_user_id`.

## Settings

`CIBA = {...}`; every key is optional.

| Key | Default | Meaning |
| --- | --- | --- |
| `APPROVE_LOGINS` | `False` | Make the mobile app the user's identity ([above](#the-mobile-app-as-identity)); `"always"` refuses users with no bound device too ([strict mode](#strict-mode-every-login-from-the-phone)). |
| `REQUEST_TTL` | 2 minutes (at most 10) | How long a push request waits for the phone. |
| `QR_TTL` | 60 seconds (at most 5 minutes) | How long a QR code can be scanned; once scanned, `REQUEST_TTL` to answer it. |
| `INTERVAL` | 5 (1 to 60) | Seconds between polls; sooner gets `slow_down` while the phone has not answered. |
| `WAIT_SECONDS` | 20 (1 to 55) | Seconds a `…/wait` holds at most, within the request's deadline (`REQUEST_TIMEOUT`) less a second. |
| `MAX_PENDING` | 3 (1 to 20) | Push requests a user may have waiting; past it, no push is sent. |
| `REPORT_COOLDOWN` | 15 minutes (at most 1 day) | How long no push reaches a user who reported a request. |
| `NUMBER_MATCHING` | `True` | Web push sign-ins show two digits the phone must type; [a page's policy](#a-policy-per-page) may ask otherwise. |
| `QR_NUMBER_MATCHING` | `False` | Web QR sign-ins show two digits too, which the phone types once it scanned the code; a page's policy may ask otherwise (since 2.4). |
| `REQUIRE_BINDING_MESSAGE` | `True` | CIBA clients must send a `binding_message`. |
| `QR_SAME_NETWORK` | `"warn"` | When the phone claiming a QR code is on another address than the page: tell the app (`same_network: false`), or refuse (`"require"`, `403 different_network`); a page's policy may ask otherwise. |
| `QR_FORMAT` | `"{code}"` | What a QR code holds, at most 300 characters; `{code}` once, such as `"https://id.example.com/qr#{code}"` for a universal link. |
| `START_RATE` | `"10/minute"` | Sign-ins the public routes start per client address; and, per user, what a user's signed-in sessions ask their phone (since 2.5; per address before). `None` for none. |
| `CLIENT_RATE` | `"60/minute"` | Requests each CIBA client starts; `None` for none. |
| `ACCESS_TOKEN_TTL` | 10 minutes (at most 1 hour) | How long a CIBA client's access token works. |
| `ID_TOKEN_TTL` | 5 minutes (at most 1 hour) | How long its ID token works. |
| `ASSERTION_MAX_AGE` | 5 minutes (at most 1 hour) | The furthest a `private_key_jwt` assertion may expire. |
| `PUSH_TITLE`, `PUSH_BODY` | `None` | Set, the notification's title (at most 100 characters) or body (at most 200) for every kind `PUSH_TEXTS` names none for; `None`: each kind's own ([Push texts](#push-texts); `"Approve sign-in?"` for every kind before 2.5). Translated by the catalogs into the user's or the request's language. Keep personal data out of it. |
| `PUSH_TEXTS` | `{}` | A kind's notification (`sign_in`, `authorization`, `transaction`, `step_up`): `{"TITLE", "BODY"}`, each optional, not empty, and at most 100 and 200 characters (since 2.5). |

`DEVICES.DEVICE_LOGIN` and `DEVICES.ENROLLMENT` (both `False`) are the
devices app's ([above](#the-mobile-app-as-identity)).

## What holds

- **The poll handle is the initiator's alone.** It is 256 random bits,
  kept as its SHA-256, and never in the QR code or the push. Whoever
  scans or sees the code cannot poll. It is redeemed once, by one
  guarded update.
- **A QR code is separate, and works once.** It is 256 random bits, made
  by the server, kept as its SHA-256, cleared when claimed, and valid for
  `QR_TTL`.
- **The phone never names a user.** The request becomes the user's whose
  credentials and device signature the phone sent.
- **Every answer is one guarded update.** Two phones, two polls, or a
  phone and a poll racing never both win: the loser is refused.
- **Push bombing is bounded.** A user gets at most `MAX_PENDING` pushes
  waiting, none for `REPORT_COOLDOWN` after a report, and a web page
  needs the number it shows, unless its policy turns it off. A wrong
  number denies the request: guessing gets one try. A push sign-in
  stays until it is answered or expires: its page cannot withdraw it.
  What a signed-in session asks it can withdraw, but its unanswered
  asks of `REQUEST_TTL`, withdrawn ones too, are at most twice
  `MAX_PENDING`, and the user can report a withdrawn one from its push
  until then ([Withdrawing a request](#withdrawing-a-request)).
- **Nothing tells who exists.** A push to an unknown identifier, an
  inactive user, a user with no bound device, one at `MAX_PENDING`, or
  one in the cooldown is a decoy. It answers like any request, and nobody
  can approve it.
- **What the phone sees, and what the page sees.** The phone sees where
  the sign-in started; the page sees only states and tokens, never who
  the user is.
- **Pushes can be crowded out.** Someone who knows a user's identifier can
  keep `MAX_PENDING` push requests waiting for them, so the user's own
  push sign-ins become decoys until those expire or are denied. Its page
  cannot withdraw a push sign-in to free the place sooner, nor hide it
  from a report ([Withdrawing a request](#withdrawing-a-request)). QR
  codes still work, and a report pauses the pushes. Lower `START_RATE`
  if this is abused.
- **A relayed QR code is caught, not prevented.** An attacker can show
  their own page's code to a victim. The phone shows the page's address
  and browser, and warns when it is not on the same network, or refuses
  it where the page requires that. A number on the code does not help:
  it is relayed with the code. Passkeys'
  own cross-device flow (the browser's QR code, with Bluetooth proving
  proximity) is the phishing-resistant choice where it fits.

The sign-in requests live on auth's database (the application refuses to
start otherwise). An hourly task forgets them a day after they end, and
assertion ids once expired. Deleting a user forgets their requests, and
`privacy export` and `privacy erase` cover them: each keeps the address
and browser that started it.

## Without HTTP

The routes call functions that a use case may call too, in a
`CibaUnitOfWork` that it commits:

```python
from domainkit.contrib.ciba import CibaUnitOfWork, Requester, poll, start_push

async with CibaUnitOfWork() as uow:
    user = await uow.users.find_by_identifier("ann@example.com")
    started = await start_push(uow, user, requester=Requester(None, None))
    await uow.commit()  # the push leaves with the commit

approved = await poll(started.handle, client_id=None)  # commits itself
```

| Function | What it does |
| --- | --- |
| `start_push(uow, user, *, requester, client_id=None, scope="", binding_message=None, match=False)` | A push request; a decoy when `user` is None or cannot be asked. Returns `Started` (`handle`, `request_id`, `expires_in`, `interval`, `match_code`). |
| `start_qr(uow, *, requester, client_id=None, scope="", binding_message=None, kind="sign_in", credential_digest=None, match=False, same_network=None)` | A QR request; `Started.qr` holds the code, and `Started.match_code` the number with `match`. `same_network` (`"warn"` or `"require"`) stands for `QR_SAME_NETWORK` at its claim. `kind="device"`, with the SHA-256 of a key as `credential_digest`, is a new phone's request to be bound: only that key redeems it. |
| `claim(uow, user_id, code, *, address)` | The QR request, now the user's. Raises `QrCodeExpired` or `DifferentNetwork`. |
| `approve(uow, user_id, request_id, device_id, *, match_code=None)` | The approved request, or `None` for a wrong number (commit, then raise `WrongMatchCode`). Raises `SignInNotFound`. |
| `deny(uow, user_id, request_id, *, report=False)` | Denies, and with `report` every other waiting request; a report also takes a push its session withdrew, until `REQUEST_TTL` after it was asked (since 2.5). Raises `SignInNotFound`. |
| `poll(handle, *, client_id)` | The approved request, redeemed; else a `PollRefused`. |
| `cancel(handle, *, client_id, kind="sign_in", credential_digest=None)` | Withdraws the request, if unanswered and unscanned: it ends now, reported to no one. Another stays as it is. Raises `SignInUnknown` as `poll` does, and for a push sign-in, which is never withdrawn. Commits itself (since 2.5). |

`CibaUnitOfWork` is a `DevicesUnitOfWork` with `requests`, `clients`, and
`assertions`. `register(...)` and `rotate_secret(...)` in
`domainkit.contrib.ciba.clients` do what the `ciba` command does.

## Errors and refusals

| Exception | Status and code | When |
| --- | --- | --- |
| `PhoneApprovalRequired` | `403 phone_approval_required` | `APPROVE_LOGINS`: a web login of a user with a bound device. |
| `PhoneEnrollmentRequired` | `403 phone_enrollment_required` | `APPROVE_LOGINS = "always"`: a login of a user with no bound device that no password route makes (a password login gets `phone_approval_required`, before its password is checked). |
| `PhoneRequired` | `403 phone_required` | `APPROVE_LOGINS`: listing a user's logins, ending one but the request's own, unbinding a device, changing a second factor, or asking a credential change to end the devices' logins, unsigned by their bound device. |
| `SignInNotFound` | `404 sign_in_not_found` | The phone answers a request that is not its user's, was answered, or expired. |
| `QrCodeExpired` | `422 qr_code_expired` | The QR code is unknown, was claimed, or expired. |
| `DifferentNetwork` | `403 different_network` | `QR_SAME_NETWORK = "require"`, or the page's policy, and the phone is elsewhere. |
| `WrongMatchCode` | `422 wrong_match_code` | Not the page's number: the request is denied. |
| `AuthorizationPending`, `SlowDown`, `SignInExpired`, `AccessDenied`, `SignInUnknown` | `400 authorization_pending`, `slow_down`, `expired_token`, `access_denied`, `sign_in_unknown` | A poll's answers ([above](#how-a-sign-in-works)). |
| `DeviceLoginOff` | `404 device_login_off` | `POST /devices/login` without `DEVICES.DEVICE_LOGIN`. |
| `PhoneUnavailable` | `409 phone_unavailable` | An act, a transaction, or a step-up asked of a user whose phone cannot be asked now. |
| `DigestRequired` | `422 digest_required` | The phone approves an act without its digest. |
| `TransactionClosed` | `409 transaction_closed` | A transaction confirmed or used already, or expired. Deprecated with `auth.sca` (reading the name warns since 2.17). |
| `TransactionNeedsOtherFactors` | `409 transaction_needs_other_factors` | `AUTH.SCA.METHODS` asks for the password too. Deprecated with `auth.sca` (reading the name warns since 2.17). |

## Common mistakes

- **Putting the poll handle in the QR code or a URL.** Whoever scans or
  sees it gets the login. Keep it in the page; the QR code is `qr`.
- **Approving from the push alone.** The push names a request id, and no
  one. Fetch the request, show its client, message, act, address, and
  browser, then let the user choose.
- **Turning `NUMBER_MATCHING` off for web push sign-ins.** The user then
  approves whatever arrives, and an attacker who knows an identifier gets
  in on a tired tap. Turning it off for one page does the same for every
  user: anyone can start from that page
  ([A policy per page](#a-policy-per-page)).
- **A shared-secret `AUTH.JWT` with the OIDC routes.** Clients cannot
  verify HS256 ID tokens without your secret; `ciba.E002` refuses it.
- **`APPROVE_LOGINS` without a support path.** A user who lost their only
  phone needs `unbinddevices`, after you check who is asking.
- **A first superuser that proved nothing, in strict mode.** It can
  never enroll a phone, so never log in. Make it with `createsuperuser
  --verify`, or promote an account that signed up (`--promote`).

## See also

- [Passkeys and bound devices](devices.md): binding the phone, signed
  requests, push tokens.
- [Logging in](logging-in.md): the routes the login gates guard.
- [Mail and notifications](../mail.md#text-messages-and-push-notifications):
  the push backends.
- [ADR 0128](../adr/0128-approve-sign-ins-from-the-users-mobile-app.md):
  the research and the decisions.
