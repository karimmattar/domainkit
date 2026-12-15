"""Password resets and mobile numbers verified by code (ADR 0126)."""

import logging
import re
from collections.abc import Callable, Iterator
from datetime import timedelta
from typing import Any, Final, cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from domainkit.conf import override_settings
from domainkit.contrib import mail
from domainkit.contrib.auth import AuthUnitOfWork, User, UserId
from domainkit.contrib.auth.recovery import (
    describe,
    send_email_verification,
    send_mobile_verification,
)
from domainkit.contrib.notifications.backends import sms_outbox
from domainkit.http import get_asgi_application
from domainkit.http.application import application_problems
from domainkit.i18n import override
from domainkit.management.base import run_async
from domainkit_tests.conftest import (
    IDENTITY,
    IDENTITY_DOMAINS,
    MIDDLEWARE,
    Api,
    ExitStackClients,
    Migrated,
    Shape,
)
from domainkit_tests.support.auth import PASSWORD, audited, bearer, create_user, login
from domainkit_tests.test_auth_recovery import outbox_payloads, run_worker

NEW_PASSWORD = "an0ther-Strong-pass!"
NUMBER = "+33612345678"
CODES = {"IDENTIFIERS": ("email", "mobile_number")}
MAILED = {"IDENTIFIERS": ("email",)}
TEXTS = Shape(
    "texts",
    "texts",
    {
        **IDENTITY.settings,
        "INSTALLED_DOMAINS": [*IDENTITY_DOMAINS, "domainkit.contrib.notifications"],
        "NOTIFICATIONS": {
            "SMS_BACKEND": "domainkit.contrib.notifications.backends.MemorySmsBackend"
        },
    },
)
CODE = re.compile(r"\b[0-9]{6}\b")
WRONG = (400, "invalid_verification_code")

type App = Callable[..., TestClient]


@pytest.fixture
def texting(migrated: Migrated) -> Iterator[App]:
    """``texting(**AUTH)``: a client of the project with notifications too."""
    sms_outbox.clear()
    mail.outbox.clear()
    auth = TEXTS.settings["AUTH"]
    with migrated(TEXTS), ExitStackClients() as clients:

        def make(**options: Any) -> TestClient:  # noqa: ANN401 - AUTH keys.
            clients.enter(override_settings(AUTH={**auth, **options}))
            return clients.client(("testclient", 50000))

        yield make


def drain() -> None:
    """Run the worker until nothing is due: tasks, then the texts they queue."""
    while run_worker():
        pass


def code_in(text: str) -> str:
    """The 6 digits in ``text``."""
    found = CODE.search(text)
    assert found is not None, text
    return found[0]


def ask_reset(client: TestClient, **body: str) -> dict[str, Any]:
    """Ask for a reset; return the 202 body."""
    response = client.post("/auth/password-reset", json=body)
    assert response.status_code == 202, response.json()
    answer: dict[str, Any] = response.json()
    return answer


def reset(
    client: TestClient, identifier: str, code: str, password: str = NEW_PASSWORD
) -> tuple[int, Any]:
    """The status and problem code of resetting with ``code``."""
    response = client.post(
        "/auth/password-reset/code",
        json={"identifier": identifier, "code": code, "new_password": password},
    )
    problem = response.json().get("code") if response.content else None
    return response.status_code, problem


def logs_in(client: TestClient, identifier: str, password: str) -> bool:
    """Whether ``identifier`` and ``password`` log in."""
    response = client.post(
        "/auth/login", json={"identifier": identifier, "password": password}
    )
    return response.status_code == 200


def other(code: str) -> str:
    """A code that is not ``code``."""
    return "000000" if code != "000000" else "111111"


def test_a_mailed_code_sets_a_new_password(identity: Api) -> None:
    """A weak password keeps the code; a strong one spends it and ends sessions."""
    client = identity(**MAILED, CODES_TO_UNPROVED=True)  # As made before 2.4.
    ann = create_user(None, email="ann@example.com")
    old = bearer(login(client, "ann@example.com")["access_token"])

    answer = ask_reset(client, identifier="Ann@Example.com")
    assert answer == {"detail": "If an account uses it, a code is on its way."}
    run_worker()
    (message,) = mail.outbox
    assert (message.subject, message.to) == (
        "Your code to reset your password",
        ("ann@example.com",),
    )
    code = code_in(message.body)

    assert reset(client, "ann@example.com", other(code)) == WRONG
    assert reset(client, "ann@example.com", code, "short") == (422, "invalid_password")
    assert user_of(ann).email_verified is False
    assert reset(client, "ANN@example.com", code) == (204, None)
    assert user_of(ann).email_verified is True  # The code reached it (ADR 0133).
    assert reset(client, "ann@example.com", code) == WRONG
    assert logs_in(client, "ann@example.com", NEW_PASSWORD)
    assert not logs_in(client, "ann@example.com", PASSWORD)
    assert client.get("/auth/me", headers=old).status_code == 401
    (event,) = audited("auth.password_reset_requested")
    assert event["details"] == {"user_id": str(ann)}
    refusals = audited("auth.password_reset")
    assert {"reason": "invalid_verification_code"} in [r["details"] for r in refusals]


def test_the_email_field_asks_for_a_code_too(identity: Api) -> None:
    """``{"email": ...}``, as before 1.8, gets a code where codes are on."""
    create_user("bob", email="bob@example.com", proved=True)
    client = identity()

    ask_reset(client, email="bob@example.com")
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert reset(client, "bob@example.com", code) == (204, None)


def test_an_unknown_identifier_gets_the_same_answer_and_nothing(identity: Api) -> None:
    """No account, an inactive one, or one without a password: nothing is sent."""
    create_user("carol", email="carol@example.com", is_active=False)
    create_user("dave", None, email="dave@example.com")
    client = identity(**MAILED)

    for identifier in ("nobody@example.com", "carol@example.com", "dave@example.com"):
        answer = ask_reset(client, identifier=identifier)
        assert answer == {"detail": "If an account uses it, a code is on its way."}
    run_worker()
    assert mail.outbox == []
    assert reset(client, "nobody@example.com", "123456") == WRONG


def test_a_reset_needs_a_value(identity: Api) -> None:
    """An identifier, or an email address: one value names the account."""
    client = identity()

    response = client.post("/auth/password-reset", json={})
    assert (response.status_code, response.json()["code"]) == (422, "missing_value")


def test_a_texted_code_sets_a_new_password(texting: App) -> None:
    """A number gets a text message; it may be written any way."""
    client = texting(**CODES)
    erin = create_user(
        None,
        mobile_number=NUMBER,
        email="erin@example.com",
        mobile_number_verified=True,
    )

    ask_reset(client, identifier="+33 6 12 34 56 78")
    drain()
    (text,) = sms_outbox
    assert text.to == NUMBER
    assert "is your code to reset your password. It works for 10 minutes." in text.body
    assert mail.outbox == []
    code = code_in(text.body)

    assert reset(client, "+33 (6) 12-34-56-78", code) == (204, None)
    assert logs_in(client, NUMBER, NEW_PASSWORD)
    proved = user_of(erin)
    assert (proved.mobile_number_verified, proved.email_verified) == (True, False)


def test_reset_codes_go_only_where_their_user_proved_they_read(texting: App) -> None:
    """An address or a number its user never proved gets no reset code.

    Mallory put the victim's number on her account, unproved: a reset asked
    for with it texts the victim nothing, so the victim never sets Mallory's
    password, nor proves the number on her account. Mallory's proved
    address still gets its code; ``AUTH.CODES_TO_UNPROVED`` sends as 2.3 did.
    """
    client = texting(**CODES)
    create_user(
        "mallory",
        email="mallory@example.com",
        email_verified=True,
        mobile_number=NUMBER,
    )

    ask_reset(client, identifier=NUMBER)
    ask_reset(client, identifier="mallory@example.com")
    drain()
    assert sms_outbox == []
    (message,) = mail.outbox
    assert message.to == ("mallory@example.com",)

    legacy = texting(**CODES, CODES_TO_UNPROVED=True)
    ask_reset(legacy, identifier=NUMBER)
    drain()
    (text,) = sms_outbox
    assert text.to == NUMBER


def test_a_username_gets_its_code_by_mail(identity: Api) -> None:
    """An identifier that is neither an address nor a number: the address."""
    frank = create_user("frank", email="frank@example.com")
    client = identity(IDENTIFIERS=("username", "email"), CODES_TO_UNPROVED=True)

    ask_reset(client, identifier="frank")
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert reset(client, "frank", code) == (204, None)
    assert user_of(frank).email_verified is False  # It may have changed since.


def test_an_address_that_is_no_identifier_may_reset_nothing(identity: Api) -> None:
    """``RESET_BY_ANY_EMAIL=False``: a reset reaches identifiers alone.

    User report A27.

    By default an address names the one account that holds it, proved,
    even where addresses log no one in, as 1.x's links did.
    """
    create_user("hana", email="hana@example.com")
    client = identity(IDENTIFIERS=("username",), CODES_TO_UNPROVED=True)
    ask_reset(client, identifier="hana@example.com")
    run_worker()
    assert len(mail.outbox) == 1

    mail.outbox.clear()
    client = identity(
        IDENTIFIERS=("username",), CODES_TO_UNPROVED=True, RESET_BY_ANY_EMAIL=False
    )
    ask_reset(client, identifier="hana@example.com")
    run_worker()
    assert mail.outbox == []
    ask_reset(client, identifier="hana")
    run_worker()
    assert len(mail.outbox) == 1


def test_a_username_without_an_address_gets_nothing(identity: Api) -> None:
    """Nowhere to send the code: nothing is sent, nothing is kept."""
    create_user("jo")
    client = identity(IDENTIFIERS=("username",))

    ask_reset(client, identifier="jo")
    run_worker()
    assert mail.outbox == []
    run_async(send_mobile_verification(uuid4()))  # A user who is gone.


def test_a_number_without_notifications_gets_nothing(
    identity: Api, caplog: pytest.LogCaptureFixture
) -> None:
    """Texts need notifications; a warning names the user."""
    gina = create_user("gina", mobile_number=NUMBER)
    client = identity()
    headers = bearer(login(client, "gina")["access_token"])

    with caplog.at_level(logging.WARNING):
        client.post("/auth/mobile-verification", headers=headers)
        run_worker()
    assert f"User {gina} has a code to text" in caplog.text


def mobile_verified(user_id: UUID) -> bool:
    """Whether the stored user's number is verified."""

    async def read() -> bool:
        async with AuthUnitOfWork() as uow:
            user = await uow.users.get(UserId(user_id))
        return bool(cast(User, user).mobile_number_verified)

    return run_async(read())


def confirm_number(
    client: TestClient, headers: dict[str, str], code: str
) -> tuple[int, Any]:
    """The status and problem code of confirming a number with ``code``."""
    response = client.post(
        "/auth/mobile-verification/code", json={"code": code}, headers=headers
    )
    problem = response.json().get("code") if response.content else None
    return response.status_code, problem


def test_a_texted_code_verifies_the_number_once(texting: App) -> None:
    """Asked for, texted, typed back: the number is verified, once."""
    hal = create_user("hal", mobile_number=NUMBER)
    client = texting()
    headers = bearer(login(client, "hal")["access_token"])

    response = client.post("/auth/mobile-verification", headers=headers)
    assert response.json() == {"detail": "A code to verify your number is on its way."}
    drain()
    (text,) = sms_outbox
    code = code_in(text.body)
    assert "is your code to verify your number." in text.body

    assert confirm_number(client, headers, other(code)) == WRONG
    assert not mobile_verified(hal)
    assert confirm_number(client, headers, code) == (204, None)
    assert mobile_verified(hal)
    assert confirm_number(client, headers, code) == WRONG
    (event,) = audited("auth.mobile_number_verified")
    assert event["details"] == {"user_id": str(hal)}

    client.post("/auth/mobile-verification", headers=headers)
    drain()
    assert len(sms_outbox) == 1  # Verified already: nothing more is sent.


def test_a_user_without_a_number_gets_no_code(texting: App) -> None:
    """Nothing is texted, and any code is refused."""
    create_user("ian")
    client = texting()
    headers = bearer(login(client, "ian")["access_token"])

    client.post("/auth/mobile-verification", headers=headers)
    drain()
    assert list(sms_outbox) == []
    assert confirm_number(client, headers, "123456") == WRONG
    assert client.post("/auth/mobile-verification").status_code == 401


def test_texted_codes_need_notifications(identity: Api) -> None:
    """``auth.E107``: routes that text codes, without notifications."""
    identity()
    with override_settings(AUTH={**IDENTITY.settings["AUTH"], **CODES}):
        problems = application_problems(get_asgi_application())
    with override_settings(AUTH={**IDENTITY.settings["AUTH"], **MAILED}):
        mailed = application_problems(get_asgi_application())

    texts = (
        "send codes to mobile numbers by text message: add "
        "domainkit.contrib.notifications to INSTALLED_DOMAINS."
    )
    assert problems == [
        f"Routes of domainkit.contrib.auth.recovery {texts}",
        f"Routes of domainkit.contrib.auth.signup {texts}",
    ]
    assert mailed == []


def user_of(user_id: UUID) -> User:
    """The user ``user_id``, as stored."""

    async def read() -> User:
        async with AuthUnitOfWork() as uow:
            return cast(User, await uow.users.get(UserId(user_id)))

    return run_async(read())


# Their language (user report A11) ----------------------------------------------------


LOCALE: Final = "domainkit.http.locale.LocaleMiddleware"
ARABIC: Final = {"Accept-Language": "ar"}
OTHER_NUMBER: Final = "+33612345679"


def test_codes_go_out_in_the_language_of_the_request(texting: App) -> None:
    """A text and a mail in Arabic for a request in Arabic; English otherwise."""
    with override_settings(MIDDLEWARE=[LOCALE, *MIDDLEWARE]):
        client = texting(**CODES)
        create_user(
            None,
            mobile_number=NUMBER,
            email="erin@example.com",
            mobile_number_verified=True,
            email_verified=True,
        )
        client.post("/auth/password-reset", json={"identifier": NUMBER}, headers=ARABIC)
        reset_by_mail = {"identifier": "erin@example.com"}
        client.post("/auth/password-reset", json=reset_by_mail, headers=ARABIC)
        client.post("/auth/password-reset", json=reset_by_mail)
        payloads = outbox_payloads()
        drain()

    assert payloads == [
        {"identifier": NUMBER, "language": "ar"},
        {"identifier": "erin@example.com", "language": "ar"},
        {"identifier": "erin@example.com"},  # LANGUAGE_CODE's: as before.
    ]
    (text,) = sms_outbox
    code = code_in(text.body)
    assert text.body == (
        f"{code} هو رمزك لإعادة تعيين كلمة المرور. يعمل لمدة 10 دقائق. لا تُعطه لأحد."
    )
    english, arabic = sorted(mail.outbox, key=lambda message: message.subject)
    assert arabic.subject == "رمز إعادة تعيين كلمة المرور"
    assert "رمز اختيار كلمة مرور جديدة هو:" in arabic.body
    assert "يعمل لمدة 10 دقائق. لا تُعطه لأحد." in arabic.body
    assert english.subject == "Your code to reset your password"
    assert "It works for 10 minutes. Never give it to anyone." in english.body


def test_codes_go_out_in_the_users_own_language(
    texting: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``LANGUAGE_FIELD`` wins over the request's, when ``LANGUAGES`` lists it."""
    monkeypatch.setattr(User, "LANGUAGE_FIELD", "last_name")
    client = texting(**CODES, CODES_TO_UNPROVED=True)
    rana = create_user(
        None, mobile_number=NUMBER, email="rana@example.com", last_name="ar-EG"
    )
    create_user(None, mobile_number=OTHER_NUMBER, last_name="fr")

    ask_reset(client, identifier=NUMBER)  # A request in English.
    drain()
    run_async(send_mobile_verification(rana, language="en"))
    drain()
    ask_reset(client, identifier=OTHER_NUMBER)  # French: not one of LANGUAGES.
    drain()
    run_async(send_email_verification(rana))

    reset_text, verification, other_text = (text.body for text in sms_outbox)
    assert "هو رمزك لإعادة تعيين كلمة المرور." in reset_text
    assert "هو رمزك لتأكيد رقمك." in verification
    assert "is your code to reset your password." in other_text
    (verification_mail,) = mail.outbox
    assert verification_mail.subject == "رمز تأكيد عنوان بريدك الإلكتروني"


def test_durations_are_written_in_the_language() -> None:
    """Arabic's six plural forms; English's two."""
    with override("ar"):
        arabic = [describe(timedelta(days=days)) for days in (1, 2, 3, 11, 100)]
        arabic += [describe(timedelta(hours=1)), describe(timedelta(minutes=90))]

    assert arabic == [
        "يوم واحد",
        "يومان",
        "3 أيام",
        "11 يومًا",
        "100 يوم",
        "ساعة واحدة",
        "90 دقيقة",
    ]
    assert describe(timedelta(hours=2)) == "2 hours"
