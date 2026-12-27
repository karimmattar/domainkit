"""Signing up with optional fields: ``SIGNUP_OPTIONAL_FIELDS`` (since 2.13).

A signup may give any of them under ``fields``, beside the required ones;
each is typed and checked at once, kept with the pending signup, and set
on the account its code makes.
"""

from typing import Any

import pytest

from domainkit.contrib import mail
from domainkit.contrib.auth import AuthUnitOfWork, User
from domainkit.contrib.auth.apps import _user_model
from domainkit.contrib.auth.management.commands import createsuperuser
from domainkit.contrib.auth.models import NAME_MAX_LENGTH
from domainkit.exceptions import ImproperlyConfigured
from domainkit.management.base import run_async
from domainkit_tests.conftest import Api
from domainkit_tests.sample_domains.accounts.models import Account
from domainkit_tests.support.auth import create_user
from domainkit_tests.test_auth_recovery import outbox_payloads, run_worker
from domainkit_tests.test_auth_signup import code_to, confirm, pending, signup

NAMES = frozenset({"first_name", "last_name"})
ACCOUNT = "domainkit_tests.sample_domains.accounts.models.Account"


def made(username: str) -> User:
    """The account a signup made, by its username."""

    async def read() -> User:
        async with AuthUnitOfWork() as uow:
            found = await uow.users.get_by_natural_key(username)
        assert isinstance(found, User)
        return found

    return run_async(read())


def kept() -> dict[str, Any]:
    """Each pending signup's ``fields``, by its username."""
    return {row["username"]: row["fields"] for row in pending()}


@pytest.fixture
def optional(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default ``User``, its names optional at signup."""
    monkeypatch.setattr(User, "SIGNUP_OPTIONAL_FIELDS", NAMES)


@pytest.mark.usefixtures("optional")
def test_optional_fields_may_be_given_all_some_or_none(identity: Api) -> None:
    """Each is kept as given and set on the account; one left out keeps its default."""
    client = identity(SIGNUP_ENABLED=True)
    names = {"first_name": "Karim", "last_name": "Magdy"}

    every = signup(client, username="ann", email="ann@example.com", fields=names)
    some = signup(
        client, username="bo", email="bo@example.com", fields={"last_name": "Lee"}
    )
    none = signup(client, username="cy", email="cy@example.com")

    assert every.status_code == some.status_code == none.status_code == 202
    assert every.json() == some.json() == none.json()
    assert kept() == {"ann": names, "bo": {"last_name": "Lee"}, "cy": None}
    run_worker()
    for address in ("ann@example.com", "bo@example.com", "cy@example.com"):
        assert confirm(client, code_to(address)).status_code == 204
    ann, bo, cy = made("ann"), made("bo"), made("cy")
    assert (ann.first_name, ann.last_name) == ("Karim", "Magdy")
    assert (bo.first_name, bo.last_name) == ("", "Lee")
    assert (cy.first_name, cy.last_name) == ("", "")


@pytest.mark.usefixtures("optional")
def test_required_fields_stay_required_beside_optional_ones(
    identity: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An optional field given does not stand in for a required one left out."""
    monkeypatch.setattr(User, "REQUIRED_FIELDS", ("email", "first_name"))
    monkeypatch.setattr(User, "SIGNUP_OPTIONAL_FIELDS", frozenset({"last_name"}))
    client = identity(SIGNUP_ENABLED=True)

    missing = signup(client, fields={"last_name": "Lee"})
    both = signup(client, fields={"first_name": "Ann", "last_name": "Lee"})

    assert (missing.status_code, missing.json()["code"]) == (422, "invalid_user_field")
    assert "required: first_name" in missing.json()["detail"]
    assert both.status_code == 202
    assert kept() == {"alice": {"first_name": "Ann", "last_name": "Lee"}}


@pytest.mark.usefixtures("optional")
def test_other_fields_are_still_refused(identity: Api) -> None:
    """A name outside the optional and required ones is ``unknown_user_field``."""
    client = identity(SIGNUP_ENABLED=True)

    for extra in (
        {"first_name": "Ann", "is_staff": True},
        {"display_name": "Ann"},
        {"email": "eve@example.com"},
        {"mobile_number": "+33612345678"},
    ):
        refused = signup(client, fields=extra)
        assert (refused.status_code, refused.json()["code"]) == (
            422,
            "unknown_user_field",
        ), extra
    assert pending() == []
    assert outbox_payloads() == []


@pytest.mark.usefixtures("optional")
def test_a_bad_optional_value_is_refused_at_signup(identity: Api) -> None:
    """Typed, then held to the field's markers, at ``/signup``: nothing is kept."""
    client = identity(SIGNUP_ENABLED=True)

    mistyped = signup(client, fields={"first_name": 5})
    too_long = signup(client, fields={"last_name": "x" * (NAME_MAX_LENGTH + 1)})
    longest = signup(client, fields={"last_name": "x" * NAME_MAX_LENGTH})

    assert (mistyped.status_code, mistyped.json()["code"]) == (
        422,
        "invalid_user_field",
    )
    # A marker's refusal, as for a required field or an admin change.
    assert (too_long.status_code, too_long.json()["code"]) == (422, "invalid_field")
    assert too_long.json()["errors"][0]["loc"] == ["body", "last_name"]
    assert longest.status_code == 202
    assert kept() == {"alice": {"last_name": "x" * NAME_MAX_LENGTH}}


@pytest.mark.usefixtures("optional")
def test_optional_fields_tell_nothing_of_other_accounts(identity: Api) -> None:
    """A taken address answers as a free one, with or without them (ADR 0203)."""
    create_user("bob", email="bob@example.com")
    client = identity(SIGNUP_ENABLED=True)

    taken = signup(
        client, username="b2", email="bob@example.com", fields=dict.fromkeys(NAMES, "B")
    )
    free = signup(client, username="ann", email="ann@example.com")

    assert (taken.status_code, taken.json()) == (free.status_code, free.json())
    run_worker()
    assert sorted(message.to[0] for message in mail.outbox) == [
        "ann@example.com",
        "bob@example.com",
    ]


def test_by_default_no_field_is_optional(identity: Api) -> None:
    """Projects that do not opt in see 2.12's answers: a name is unknown."""
    client = identity(SIGNUP_ENABLED=True)

    refused = signup(client, fields={"first_name": "Ann"})

    assert frozenset() == User.SIGNUP_OPTIONAL_FIELDS
    assert User.signup_optional_fields() == frozenset()
    assert (refused.status_code, refused.json()["code"]) == (422, "unknown_user_field")
    assert "given here: first_name" in refused.json()["detail"]


def test_only_editable_fields_that_name_no_one_can_be_optional(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``signup_optional_fields()`` leaves out what startup refuses, all the same."""
    monkeypatch.setattr(
        Account,
        "SIGNUP_OPTIONAL_FIELDS",
        frozenset(
            {"first_name", "phone", "email", "mobile_number", "is_staff", "risk_flag"}
        ),
    )
    assert Account.signup_optional_fields() == {"first_name"}


@pytest.mark.parametrize(
    ("optional", "says"),
    [
        ({"nickname"}, "names fields .* lacks: nickname"),
        (
            {"risk_flag"},
            "names fields that are neither in editable_fields.*: risk_flag",
        ),
        (
            {"date_joined"},
            "names fields that are neither in editable_fields.*: date_joined",
        ),
        (
            {"is_superuser"},
            "names fields that are neither in editable_fields.*: is_superuser",
        ),
        ({"username"}, "names the username, the email, or identifiers.*: username"),
        ({"email"}, "names the username, the email, or identifiers.*: email"),
        (
            {"mobile_number"},
            "names the username, the email, or identifiers.*: mobile_number",
        ),
        ({"phone"}, "names REQUIRED_FIELDS of .*: phone"),
        (
            {"mobile_number_verified"},
            "names fields that are neither in editable_fields.*: mobile_number_verif",
        ),
    ],
)
def test_startup_refuses_a_field_a_stranger_must_not_set(
    monkeypatch: pytest.MonkeyPatch, optional: set[str], says: str
) -> None:
    """Only an editable field, not required, that names no one may be optional."""
    monkeypatch.setattr(Account, "SIGNUP_OPTIONAL_FIELDS", frozenset(optional))
    with pytest.raises(ImproperlyConfigured, match=f"SIGNUP_OPTIONAL_FIELDS {says}"):
        _user_model(ACCOUNT)


def test_startup_takes_editable_fields_that_name_no_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The names of ``AbstractUser`` may be optional at signup."""
    monkeypatch.setattr(Account, "SIGNUP_OPTIONAL_FIELDS", NAMES)
    assert _user_model(ACCOUNT).signup_optional_fields() == NAMES


@pytest.mark.usefixtures("optional")
def test_createsuperuser_asks_for_required_fields_alone(identity: Api) -> None:
    """Optional signup fields are not asked for."""
    identity()
    assert not NAMES & set(createsuperuser._fields())


def test_a_read_only_field_may_be_given_at_signup_and_never_changed(
    identity: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A field a signup gives and nobody changes after (since 2.16, user report A28).

    Before, it had to be editable, so staff could set the terms a person
    accepted for them. Read-only, staff see it, and ``update`` refuses it.
    """
    from domainkit.contrib.auth import UnknownUserField

    monkeypatch.setattr(User, "EDITABLE_FIELDS", User.EDITABLE_FIELDS - {"last_name"})
    monkeypatch.setattr(User, "READ_ONLY_FIELDS", User.READ_ONLY_FIELDS | {"last_name"})
    monkeypatch.setattr(User, "SIGNUP_OPTIONAL_FIELDS", frozenset({"last_name"}))
    client = identity(SIGNUP_ENABLED=True)

    assert User.signup_only_fields() == {"last_name"}
    assert User.signup_optional_fields() == {"last_name"}
    assert "last_name" in User.admin_fields()
    given = signup(
        client, username="ann", email="ann@example.com", fields={"last_name": "v3"}
    )
    assert given.status_code == 202
    run_worker()
    assert confirm(client, code_to("ann@example.com")).status_code == 204
    ann = made("ann")
    assert ann.last_name == "v3"
    with pytest.raises(UnknownUserField):
        ann.update(last_name="v4")
    assert ann.last_name == "v3"


def test_a_verified_flag_is_never_given_at_signup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Read-only or not, only a proof sets one."""
    monkeypatch.setattr(
        User,
        "SIGNUP_OPTIONAL_FIELDS",
        frozenset({"email_verified", "mobile_number_verified", "date_joined"}),
    )
    assert User.signup_only_fields() == frozenset()
    assert User.signup_optional_fields() == frozenset()
