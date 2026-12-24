# 0204. Let signup and password reset go in steps a client resumes

- Status: Accepted; amended 2026-12-24 (at the end)
- Date: 2026-12-21

## Context

A project's mobile app signs people up in three screens: the mobile
number, the code texted to it, then the password. Its product owners
asked that an app closed between two screens, then opened again, be told
which screen comes next, and that the reset of a password go the same
way: the identifier, the code, the new password.

Until 2.14 both take two requests. `POST /signup` keeps a pending signup
and sends a code; `POST /signup/code` takes the identifier, the code, and
the password at once, and makes the account (ADR 0126, 0133, 0171).
`POST /password-reset` sends a code; `POST /password-reset/code` takes
the identifier, the code, and the new password. A client can split the
screens itself only by holding the code until the password is typed, and
nothing tells it, after a restart, whether its code still holds or the
pending signup still exists. The pending signup lives `CODE_TTL`
(10 minutes): a user who leaves for an hour starts again.

### What others do

| Service | Handle between steps | What the client is told | Expired handle |
| --- | --- | --- | --- |
| Ory Kratos | a flow id, per self-service flow | the flow's `state` and its UI nodes | `410 Gone`, `self_service_flow_expired` [1] |
| django-allauth (headless) | the session holds pending flows | `flows` with `is_pending` | 401/409 by stage |
| Okta Identity Engine | `stateHandle` | `remediation`: the next steps | `idx` error |
| Amazon Cognito | none: the username | `UserNotConfirmed`, then `ConfirmSignUp` | a new code |

All keep the state on the server and hand the client an opaque handle;
none makes the handle a login.

### What the standards ask

- NIST SP 800-63B-4 (2025): a code sent out of band is at least 6
  digits, used once, and works for a short time (10 minutes); attempts
  are limited (3.1.3, 3.2.2). Binding a new authenticator, or replacing a
  lost one, notifies the subscriber (4.1.2.1, 4.2.3, 4.6). Email is not an
  out-of-band authenticator, but may carry recovery codes.
- OWASP ASVS 5.0.0, V6: answers that do not tell which accounts exist
  (6.3.8); a notice after a password change or reset (6.3.7); codes
  bound to the request that made them, short-lived, used once (6.6.1 to
  6.6.3).
- OWASP Forgot Password Cheat Sheet: the same answer whether or not the
  account exists, the same time either way; do not log the user in after
  the reset; tell them it was reset.

## Decision

Behind `AUTH["STEP_FLOWS"]["ENABLED"]`, off by default:

1. **A flow token.** `POST /signup` and `POST /password-reset` answer,
   beside `detail`, a `flow_token` (`dkf_` and 256 random bits), the
   `next_step` (`verify_email` or `verify_mobile`), `expires_in`, and
   `resend_in`. Each later step takes it in `X-Flow-Token`: not
   `Authorization`, where a signed-in client's bearer goes; not
   `X-Request-ID`, which traces requests. The table
   `domainkit_auth_flows` keeps its SHA-256, the HMAC of where the code
   goes, and for a reset the identifier given (to resend), never in
   fixtures, erased with the user's credentials, purged hourly.
2. **Steps.** `POST /signup/verify` and `/password-reset/verify` take the
   code alone and move the flow to `set_password`; `POST
   /signup/password` and `/password-reset/password` take the password and
   end it with `next_step: login`. `GET /signup/flow` and
   `/password-reset/flow` tell a client that comes back where it is.
   `POST .../resend` sends the code again after `RESEND_AFTER` (60
   seconds), counted by `EMAIL_RATE` as the first request is.
3. **Nothing tells which accounts exist before the code.** A flow is
   made whatever accounts exist; the worker alone decides what to send,
   as before. The answers of `/flow` and `/resend` never read the pending
   signup's fate. A code checks only against its own flow's target, and a
   signup code only for that flow's pending signup: one sent for another
   signup is neither counted nor spent there, so the flow it was sent
   for still takes it. `X-Flow-Token` joins the default
   `CORS_ALLOWED_HEADERS`, so a single-page app on another origin can
   send it.
4. **The account is made at the password step**, as `/signup/code`
   makes it: same checks, same `409 signup_taken`. A flow left at a step
   leaves a pending signup, deleted with its flow, and no user. The
   pending signup lives `SIGNUP_TTL` (7 days) under step flows; once the
   code came back, the password waits `PROVED_TTL` (24 hours), never past
   the flow. A reset flow lives as long as a code, from its start, its
   last resend, or its code.
5. **No login after either.** The client logs in at `/login`, so that
   MFA, device proofs, captcha, throttles, and `on_login` hooks run on the
   one path that issues logins. Cognito logs in after signup; allauth and
   Kratos make it optional; OWASP advises against it after a reset.
6. **Each step at most once.** A step moves the flow with one statement
   guarded by the step it was at; the last step deletes it, so two
   requests at once make one account or set one password, and the other
   gets `410 flow_expired`. A step the flow is not at is `409 wrong_step`.
7. **Security notices**, behind `AUTH.SECURITY_NOTICES` (off): durable
   handlers of `PasswordReset`, `MfaEnabled`, `MfaDisabled`,
   `EmailChanged`, and `MobileNumberChanged` mail the user after a reset or
   a change of second factor (or text a proved number where no mail can
   go), and tell the address or number replaced, if it was proved
   (ADR 0141, 0147). The mail to an old address names neither the new
   one nor the username. `auth.E113` refuses them without messaging and
   mail.

Out of this record: a notice of a signed-in password change, since
`PasswordChanged` is recorded by resets, staff, first use, and releases
alike, and needs an event of its own first; a flow token for logins (the MFA challenge token
already carries that step), for device enrollment, and for a signed-in
user's new address or number, whose session is the handle that resumes
them (ADR 0153).

## Consequences

- The one-step routes answer as before, flows on or off, and finish a
  pending signup a flow started; that flow then answers `410`.
- With flows on, a pending signup holds an address or a number for up to
  `SIGNUP_TTL`, as personal data; it reserves nothing (ADR 0133).
- A leaked flow token before its code is worth what the identifier is:
  the code still goes to its owner. After the code, it sets the password
  for `PROVED_TTL` or `CODE_TTL`; clients keep it as they keep a refresh
  token (Keychain, Keystore), and it ends with its flow.
- `SECURITY_NOTICES` stays off by default, as new settings do; turning it
  on is what NIST and ASVS ask, and a later minor may change the default.


## Amendment (2026-12-24): security notices are on in 3.0

The last consequence left the default to a later release. 3.0 turns
`SECURITY_NOTICES` on, as NIST SP 800-63B-4 and ASVS 5.0 (6.3.7) ask: a
user learns of a reset, a factor turned on or removed, or an address or
number replaced, without the project choosing it.

- `auth.E113` keeps its rule and now names both fixes: install
  `contrib.messaging` and `contrib.mail`, with a worker, or set
  `SECURITY_NOTICES` to `False`. A project without mail fails `check`
  once, clearly, instead of sending nothing.
- `domainkit init` writes `"SECURITY_NOTICES": False`, with a comment,
  because its projects install no mail; the line goes once they do.
- A major changes defaults (versioning.md), so 2.x keeps them off.

[1]: https://docs.rs/crate/ory-client/1.6.2/source/docs/FrontendApi.md
