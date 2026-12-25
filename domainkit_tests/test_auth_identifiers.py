"""Users identified by the fields a project chooses (ADR 0126)."""

from typing import Any

import pytest

from domainkit.apps import registry
from domainkit.checks import CheckFailed
from domainkit.conf import override_settings
from domainkit.contrib.auth import (
    IdentifierRequired,
    InvalidMobileNumber,
    PasswordHash,
    User,
    normalize_mobile_number,
)
from domainkit.contrib.auth.events import MobileNumberVerified
from domainkit.contrib.auth.settings import configured_identifiers, identifier_fields
from domainkit.contrib.auth.testing import fill_identifier
from domainkit.exceptions import ImproperlyConfigured
from domainkit_tests.conftest import UseAuth

HASH = PasswordHash("pbkdf2_sha256$1$salt$hash")


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("+33612345678", "+33612345678"),
        ("+33 6 12 34 56 78", "+33612345678"),
        ("+1 (415) 555-0100", "+14155550100"),
        ("+44.20.7946.0958", "+442079460958"),
    ],
)
def test_a_mobile_number_is_kept_in_international_form(text: str, number: str) -> None:
    """Spaces, dots, dashes, and brackets are dropped."""
    assert normalize_mobile_number(text) == number


@pytest.mark.parametrize(
    "text",
    [
        "0612345678",
        "+0612345678",
        "+12345",
        "+1234567890123456",
        "+٣٣٦١٢٣٤٥٦٧٨",
        "+33612345678x",
    ],
)
def test_a_mobile_number_that_is_not_international_is_refused(text: str) -> None:
    """No country code, too short or long, or digits that are not ASCII."""
    with pytest.raises(InvalidMobileNumber) as refused:
        normalize_mobile_number(text)
    assert refused.value.message == (
        "Give the number in international form, such as +33612345678."
    )
    assert refused.value.code == "invalid_mobile_number"


def test_a_user_needs_no_username() -> None:
    """An email address or a mobile number is enough, and names the user."""
    by_number = User.create(password=HASH, mobile_number="+33 6 12 34 56 78")
    by_email = User.create(password=HASH, email="Ann@Example.com", username="")

    assert (by_number.username, by_number.mobile_number) == (None, "+33612345678")
    assert by_number.get_username() == "+33612345678"
    assert (by_email.username, by_email.get_username()) == (None, "Ann@example.com")
    assert (
        User.create(password=HASH, username="ann", email="a@x.example").get_username()
        == "ann"
    )


def test_a_user_with_no_identifier_names_none() -> None:
    """``get_username()`` is empty, never None."""
    user = User.create(password=HASH, username="ann")
    user.username = None

    assert user.get_username() == ""


def test_a_mobile_number_is_verified_once() -> None:
    """A second verification records nothing."""
    user = User.create(password=HASH, mobile_number="+33612345678")
    user.verify_mobile_number()
    user.verify_mobile_number()

    assert user.mobile_number_verified
    assert [type(event) for event in user.pull_events()].count(
        MobileNumberVerified
    ) == 1


def test_a_new_number_or_address_is_not_verified_yet() -> None:
    """Changing one resets its flag only."""
    user = User.create(password=HASH, email="a@x.example", mobile_number="+33612345678")
    user.verify_email()
    user.verify_mobile_number()

    user.update(first_name="Ann")
    assert (user.email_verified, user.mobile_number_verified) == (True, True)

    user.update(mobile_number="+33 6 00 00 00 00")
    assert user.mobile_number == "+33600000000"
    assert (user.email_verified, user.mobile_number_verified) == (True, False)

    user.update(email="b@x.example")
    assert user.email_verified is False


def test_an_update_keeps_one_identifier() -> None:
    """Removing the last one is refused, and changes nothing."""
    user = User.create(password=HASH, email="a@x.example", mobile_number="+33612345678")
    user.update(mobile_number="")
    assert user.mobile_number is None

    with pytest.raises(IdentifierRequired) as refused:
        user.update(email="")
    assert refused.value.message == (
        "Keep a username, an email address, or a mobile number."
    )
    assert (user.email, user.mobile_number) == ("a@x.example", None)


def test_identifiers_default_to_the_username_field(use_auth: UseAuth) -> None:
    """None: ``USERNAME_FIELD`` alone, as before 1.8."""
    use_auth()
    assert identifier_fields(User) == ("username",)

    use_auth(IDENTIFIERS=("email", "mobile_number"))
    assert identifier_fields(User) == ("email", "mobile_number")


def test_identifiers_name_fields_of_the_user_model(use_auth: UseAuth) -> None:
    """``auth.E011`` names each unknown field."""
    with pytest.raises(CheckFailed) as refused:
        use_auth(IDENTIFIERS=("email", "phone", "nickname"))

    [problem] = refused.value.messages
    assert getattr(problem, "id", None) == "auth.E011"
    assert str(problem).startswith(
        "AUTH.IDENTIFIERS names 'phone', 'nickname', which User has no field for"
    )


def test_identifiers_name_fields_the_user_table_stores(use_auth: UseAuth) -> None:
    """``auth.E011`` names each field kept in a link table, with no column.

    Users are found by a column, and listed by the first identifier, whose
    lookup indexes are worked out at the start: ``groups`` stopped it with
    a ``KeyError`` (found in review).
    """
    with pytest.raises(CheckFailed) as refused:
        use_auth(IDENTIFIERS=("groups", "email", "user_permissions"))

    [problem] = refused.value.messages
    assert getattr(problem, "id", None) == "auth.E011"
    assert str(problem).startswith(
        "AUTH.IDENTIFIERS names 'groups', 'user_permissions', which the user "
        "table 'domainkit_users' has no column for; name fields that it stores"
    )


def test_identifiers_name_each_field_once(use_auth: UseAuth) -> None:
    """``auth.E011`` refuses a field named twice."""
    with pytest.raises(CheckFailed) as refused:
        use_auth(IDENTIFIERS=("email", "email"))

    [problem] = refused.value.messages
    assert getattr(problem, "id", None) == "auth.E011"
    assert "AUTH.IDENTIFIERS names a field twice: name each once." in str(problem)


def test_test_users_get_an_identifier_the_project_names(use_auth: UseAuth) -> None:
    """``fill_identifier``: the first of ``AUTH.IDENTIFIERS``, unless one is given."""
    named: dict[str, object] = {}
    use_auth()
    fill_identifier(User, "user-1", named)
    assert named == {}  # The username identifies users.

    use_auth(IDENTIFIERS=("email", "mobile_number"))
    by_email: dict[str, object] = {}
    fill_identifier(User, "user-1", by_email)
    given: dict[str, object] = {"mobile_number": "+33612345678"}
    fill_identifier(User, "user-1", given)
    assert by_email == {"email": "user-1@example.com"}
    assert given == {"mobile_number": "+33612345678"}

    use_auth(IDENTIFIERS=("mobile_number",))
    by_number: dict[str, object] = {}
    fill_identifier(User, "user-1", by_number)
    assert normalize_mobile_number(str(by_number["mobile_number"])).startswith("+1555")

    use_auth(IDENTIFIERS=("first_name",))
    by_name: dict[str, object] = {}
    fill_identifier(User, "user-1", by_name)
    assert by_name == {"first_name": "user-1"}


def test_staff_fields_name_text_the_admin_api_shows(use_auth: UseAuth) -> None:
    """``auth.E013``: a field staff cannot search, or one named twice.

    User report A27.
    """
    use_auth(STAFF_FIELDS=("mobile_number", "email"))
    with pytest.raises(CheckFailed) as refused:
        use_auth(STAFF_FIELDS=("email", "nickname", "password", "is_staff", "groups"))
    with pytest.raises(CheckFailed) as twice:
        use_auth(STAFF_FIELDS=("email", "email"))

    [problem] = refused.value.messages
    assert getattr(problem, "id", None) == "auth.E013"
    assert str(problem).startswith(
        "AUTH.STAFF_FIELDS names 'nickname', 'password', 'is_staff', 'groups', "
        "which staff cannot search"
    )
    [problem] = twice.value.messages
    assert getattr(problem, "id", None) == "auth.E013"
    assert "names a field twice" in str(problem)


def test_a_staff_field_search_skips_is_warned_of(
    use_auth: UseAuth, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``auth.W011``: a staff field stored encrypted without a blind index.

    Staff search skips it, so no one is ever found by it (2.12 review, L2).
    """
    from sqlalchemy import Column, MetaData, String, Table

    from domainkit.contrib.auth.apps import AuthConfig
    from domainkit.db.encrypted import EncryptedType

    use_auth(STAFF_FIELDS=("mobile_number", "email"))
    config = registry.get_domain_config("auth")
    assert isinstance(config, AuthConfig)

    def stored(**kinds: Any) -> Table:  # noqa: ANN401 - column types.
        names = ("username", "email", "mobile_number")
        return Table(
            "users",
            MetaData(),
            *(Column(name, kinds.get(name, String())) for name in names),
        )

    assert not [w for w in config.weak_settings() if "STAFF_FIELDS" in w]
    indexed = EncryptedType(subject="id", blind_index="email_index")
    monkeypatch.setattr(config, "user_table", stored(email=indexed))
    assert not [w for w in config.weak_settings() if "STAFF_FIELDS" in w]
    monkeypatch.setattr(config, "user_table", stored(email=EncryptedType(subject="id")))
    [warning] = [w for w in config.weak_settings() if "STAFF_FIELDS" in w]
    assert getattr(warning, "id", None) == "auth.W011"
    assert str(warning).startswith("AUTH.STAFF_FIELDS names 'email', stored encrypted")


def test_a_user_is_named_by_the_identifier_they_log_in_with(
    use_auth: UseAuth,
) -> None:
    """``AUTH.IDENTIFIERS`` after the username, then the others (user report A27).

    A user who logs in by number and has an address was named by the
    address: the device proof a login hands out was signed for it, and
    never held for the number the next login typed.
    """
    both = User.create(password=HASH, mobile_number="+33612345678", email="a@b.example")
    named = User.create(
        password=HASH, username="ann", mobile_number="+33612345679", email="c@d.example"
    )
    use_auth()
    assert both.get_username() == "a@b.example"
    assert User.named_by() == User.IDENTIFIER_FIELDS

    use_auth(IDENTIFIERS=("mobile_number",))
    assert both.get_username() == "+33612345678"
    assert str(both) == "+33612345678"
    assert named.get_username() == "ann"
    assert User.named_by() == ("username", "mobile_number", "email")


def test_an_update_keeps_an_identifier_a_user_logs_in_with(
    use_auth: UseAuth,
) -> None:
    """Clearing the number of a user who logs in by it is refused (user report A27).

    They kept an address, which logs no one in: the account was neither
    ended nor refused. Without ``AUTH.IDENTIFIERS``, or for a user who held
    none of them, any one of the three is kept, as before.
    """
    use_auth()  # First: a user made before the models are set up is not mapped.
    user = User.create(password=HASH, mobile_number="+33612345678", email="a@b.example")
    legacy = User.create(password=HASH, email="e@f.example")
    user.update(mobile_number=None)
    assert user.mobile_number is None

    use_auth(IDENTIFIERS=("mobile_number",))
    user = User.create(password=HASH, mobile_number="+33612345678", email="a@b.example")
    with pytest.raises(
        IdentifierRequired,
        match="Keep one of these, which the user logs in with: Mobile number",
    ):
        user.update(mobile_number=None, email="x@y.example")
    assert (user.mobile_number, user.email) == ("+33612345678", "a@b.example")
    user.update(mobile_number="+33612345670", email="")
    assert user.mobile_number == "+33612345670"
    legacy.update(email="g@h.example")
    assert legacy.email == "g@h.example"


def test_a_refused_update_changes_nothing(use_auth: UseAuth) -> None:
    """An update ``IdentifierRequired`` refuses sets no field and records nothing.

    It kept the other fields it changed, and its ``UserUpdated``: a caller
    that went on after the error saved them (2.12 review, M1).
    """
    use_auth(IDENTIFIERS=("mobile_number",))
    user = User.create(
        password=HASH,
        mobile_number="+33612345678",
        email="a@b.example",
        first_name="Ann",
    )
    user.pull_events()
    with pytest.raises(
        IdentifierRequired,
        match="Keep one of these, which the user logs in with: Mobile number",
    ):
        user.update(mobile_number=None, first_name="Bob")
    with pytest.raises(IdentifierRequired, match="Keep a username"):
        user.update(mobile_number=None, email="", first_name="Bob")
    assert (user.mobile_number, user.email, user.first_name) == (
        "+33612345678",
        "a@b.example",
        "Ann",
    )
    assert user.pull_events() == []


def test_a_test_user_given_none_for_an_identifier_keeps_none(
    use_auth: UseAuth,
) -> None:
    """``create_user(mobile_number=None)`` makes a user without one.

    User report A27.
    """
    use_auth(IDENTIFIERS=("mobile_number",))
    given: dict[str, object] = {"mobile_number": None}
    fill_identifier(User, "user-1", given)
    assert given == {"mobile_number": None}


def test_a_user_is_named_without_the_auth_domain_installed(
    use_auth: UseAuth,
) -> None:
    """A model used alone reads no setting; ``AUTH`` invalid is refused.

    User report A27.

    ``get_username`` reads ``AUTH.IDENTIFIERS``, which needs the domain:
    a project's test of its own models may not install it.
    """
    user = User.create(password=HASH, mobile_number="+33612345678", email="a@b.example")
    registry.clear()
    assert configured_identifiers() == ()
    assert user.get_username() == "a@b.example"

    use_auth()
    with (
        override_settings(AUTH={"IDENTIFIERS": []}),
        pytest.raises(ImproperlyConfigured, match="Invalid AUTH settings"),
    ):
        user.get_username()


def test_the_identifier_to_keep_is_named_in_the_requests_language(
    use_auth: UseAuth, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By its label, translated, and by its name beside it (user report A27).

    It named the field (``mobile_number``), in English alone: staff on an
    Arabic dashboard read neither.
    """
    from domainkit.i18n import override

    use_auth(IDENTIFIERS=("mobile_number",))
    user = User.create(password=HASH, mobile_number="+33612345678", email="a@b.example")
    with pytest.raises(IdentifierRequired) as refused:
        user.update(mobile_number=None)

    assert refused.value.fields == ("mobile_number",)
    assert refused.value.extensions() == {"identifier_fields": ["mobile_number"]}
    with override("ar"):
        assert str(refused.value.message) == (
            "احتفظ بواحد مما يلي، فبه يسجّل المستخدم دخوله: رقم الجوال."
        )
    monkeypatch.setattr(User, "FIELD_LABELS", {"mobile_number": "Phone"})
    assert str(refused.value.message) == (
        "Keep one of these, which the user logs in with: Phone."
    )
