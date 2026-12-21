# 0203. Let a signup give optional fields a model names

- Status: Accepted
- Date: 2026-12-21

## Context

`POST /signup` takes a user model's fields under `fields`. Until 2.13 it
took exactly `signup_fields()`: the model's `REQUIRED_FIELDS` other than
the username and the email (and a `mobile_number` that identifies
users, which comes on its own, [ADR 0171](0171-prove-a-number-given-at-signup-by-its-own-code.md)),
every one of them required. Any other name was `422 unknown_user_field`.

A project wanted new users to give their names (`first_name`,
`last_name`, a `display_name` of its own) when they sign up, while
keeping them optional. The only way was to list them in
`REQUIRED_FIELDS`, which makes them mandatory for every signup, makes
`createsuperuser` ask for them, makes a provider's signup refuse
("This account needs fields a provider does not give"), and turns away,
with a 422, every client that sends an identifier alone.

`REQUIRED_FIELDS` means what Django's does: what `createsuperuser` asks
for. Overloading it with "may be given" would change that for every
project. The options were:

- **Take any field of `EDITABLE_FIELDS` at signup.** No new name, but a
  project that lets staff change a field (a `risk_flag` it lists to edit)
  would let a stranger set it on their own account the moment it opens.
  What staff may change and what a stranger may choose are not the same.
- **A new `ClassVar` naming the fields a signup may give**, empty by
  default, beside `REQUIRED_FIELDS`, `EDITABLE_FIELDS` and the rest.
- **A setting** (`AUTH.SIGNUP_FIELDS`). The user model already says which
  of its fields do what; a setting would split that across two places,
  and has to be checked against the model anyway.

## Decision

`AbstractBaseUser.SIGNUP_OPTIONAL_FIELDS: ClassVar[frozenset[str]]`,
empty by default, names the fields `POST /signup` may take under
`fields`, beside `signup_fields()`. `signup_optional_fields()` returns
them, less anything a stranger must not set.

- **Under `fields`, any subset.** The required ones stay required; any
  other name is still `422 unknown_user_field`. No new key and no alias.
- **Checked as the required ones are.** Each value is converted to its
  field's type (`typed_fields`), then held to the field's markers when
  `/signup` builds the candidate user, so a bad one is refused at
  `/signup`, not at `/signup/code`.
- **Kept with the pending signup** in its `fields` JSON column, and set
  on the account `/signup/code` makes. No table changes.
- **Startup refuses** a name that is not a field of the model; one
  outside `editable_fields()` (credentials, status, grants,
  `PROTECTED_FIELDS`, `PROTECTED_FLOOR`, `READ_ONLY_FIELDS`); the
  username, the email, an `IDENTIFIER_FIELDS` or an `AUTH.IDENTIFIERS`
  (they come under keys of their own and are proved by codes, ADR 0171);
  and one `REQUIRED_FIELDS` names already. `signup_optional_fields()`
  leaves those out as well, so a model never checked at startup cannot
  open them either.
- **Nothing else asks for them.** `createsuperuser` asks for
  `REQUIRED_FIELDS` alone, and a provider's signup
  (`domainkit.contrib.identity`) looks only at `signup_fields()`.

The answer and the work done are the same whether optional fields are
given or not, and whatever accounts exist: they are checked before the
signup is kept, as the required ones are, and say nothing of other
accounts.

`AbstractUser`'s `first_name` and `last_name` get `MaxLength(150)`, the
length of their columns: a name too long is a 422 that names it, at
signup and in the admin API, not a database error at `/signup/code`.

## Consequences

- Projects that do not set it see 2.12's behaviour, byte for byte.
- A field a project makes optional is one a stranger sets on their own
  new account, unproved. Only fields staff may already change qualify,
  and identifiers never do, but a project must still not list a field
  whose value it trusts (a referral code that grants credit, say) without
  checking it elsewhere.
- What a signup gives is personal data kept in `domainkit_pending_signups`
  until the signup is used or purged, as the required fields already
  were.
