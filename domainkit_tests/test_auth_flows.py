"""Signup and password reset in steps a client resumes (ADR 0204)."""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any, Final
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from domainkit.clock import FrozenClock, freeze_time
from domainkit.contrib import mail
from domainkit.contrib.auth import AuthUnitOfWork, UserId
from domainkit.contrib.auth.apps import MAIL, MESSAGING, _notice_problems
from domainkit.contrib.auth.events import (
    EmailChanged,
    MfaDisabled,
    MfaEnabled,
    MobileNumberChanged,
    PasswordReset,
)
from domainkit.contrib.auth.flows import FLOW_HEADER, FLOW_TOKEN_PREFIX
from domainkit.contrib.auth.notices import (
    notify_email_changed,
    notify_mfa_disabled,
    notify_mfa_enabled,
    notify_number_changed,
    notify_password_reset,
    register_notices,
)
from domainkit.contrib.auth.repositories import StepFlow, StepFlowStore
from domainkit.contrib.auth.settings import AuthSettings, StepFlowSettings
from domainkit.contrib.auth.tables import auth_flows
from domainkit.contrib.auth.tokens import token_digest, utc_now
from domainkit.contrib.notifications.backends import sms_outbox
from domainkit.db import connections
from domainkit.ddd import event_bus
from domainkit.management.base import run_async
from domainkit_tests.conftest import ALPHA, AUTH, CONTENTTYPES, Api, UseAuth
from domainkit_tests.support.auth import PASSWORD, audited, bearer, create_user, login
from domainkit_tests.test_auth_recovery import run_worker
from domainkit_tests.test_auth_reset_codes import (
    CODES,
    NEW_PASSWORD,
    NUMBER,
    WRONG,
    App,
    code_in,
    drain,
    logs_in,
    other,
    texting,
)
from domainkit_tests.test_auth_signup import pending

__all__ = ["texting"]

STEPS: Final = {"STEP_FLOWS": {"ENABLED": True}, "IDENTIFIERS": ("email",)}
BY_MAIL: Final = {"SIGNUP_ENABLED": True, **STEPS}
BY_TEXT: Final = {"SIGNUP_ENABLED": True, **STEPS, **CODES}
EXPIRED: Final = (410, "flow_expired")
WRONG_STEP: Final = (409, "wrong_step")


def flows() -> list[dict[str, Any]]:
    """Every flow's row."""

    async def read() -> list[dict[str, Any]]:
        async with connections.engine().connect() as connection:
            rows = await connection.execute(select(auth_flows))
            return [dict(row._mapping) for row in rows]

    return run_async(read())


def step(
    client: TestClient, path: str, token: str, body: dict[str, Any] | None = None
) -> tuple[int, dict[str, Any]]:
    """POST a step of a flow; its status and body."""
    response = client.post(path, json=body or {}, headers={FLOW_HEADER: token})
    return response.status_code, response.json()


def look(client: TestClient, path: str, token: str) -> tuple[int, dict[str, Any]]:
    """GET where a flow is; its status and body."""
    response = client.get(path, headers={FLOW_HEADER: token})
    return response.status_code, response.json()


def problem(answer: tuple[int, dict[str, Any]]) -> tuple[int, Any]:
    """The status and problem code of an answer."""
    return answer[0], answer[1].get("code")


@pytest.fixture
def clock() -> Iterator[FrozenClock]:
    """A clock that stands still until a test moves it."""
    with freeze_time("2026-12-22T09:00:00Z") as frozen:
        yield frozen


# Off by default -----------------------------------------------------------------------


def test_without_step_flows_nothing_changes(identity: Api) -> None:
    """The one-step answers are as before; the step routes are 404."""
    client = identity(SIGNUP_ENABLED=True, IDENTIFIERS=("email",))

    asked = client.post("/auth/signup", json={"email": "ann@example.com"})
    assert asked.json() == {"detail": "Check your email to finish signing up."}
    reset = client.post("/auth/password-reset", json={"identifier": "a@example.com"})
    assert reset.json() == {"detail": "If an account uses it, a code is on its way."}
    (row,) = pending()
    assert row["expires_at"] - row["created_at"] == timedelta(minutes=10)
    assert flows() == []
    token = FLOW_TOKEN_PREFIX + "a" * 43
    for path, body in (
        ("/auth/signup/verify", {"code": "123456"}),
        ("/auth/signup/password", {"password": PASSWORD}),
        ("/auth/signup/resend", {}),
        ("/auth/password-reset/verify", {"code": "123456"}),
        ("/auth/password-reset/password", {"new_password": PASSWORD}),
        ("/auth/password-reset/resend", {}),
    ):
        assert step(client, path, token, body)[0] == 404, path
    for path in ("/auth/signup/flow", "/auth/password-reset/flow"):
        assert look(client, path, token)[0] == 404, path


def test_signup_steps_need_signup(identity: Api) -> None:
    """With signup off, its step routes are 404 too."""
    client = identity(STEP_FLOWS={"ENABLED": True})

    token = FLOW_TOKEN_PREFIX + "a" * 43
    assert look(client, "/auth/signup/flow", token)[0] == 404
    assert step(client, "/auth/signup/verify", token, {"code": "123456"})[0] == 404


def test_the_settings_are_bounded() -> None:
    """Each window has its limits."""
    assert StepFlowSettings() == StepFlowSettings(
        ENABLED=False,
        SIGNUP_TTL=timedelta(days=7),
        PROVED_TTL=timedelta(hours=24),
        RESEND_AFTER=timedelta(seconds=60),
    )
    assert AuthSettings().SECURITY_NOTICES is False
    for wrong in (
        {"SIGNUP_TTL": timedelta(minutes=59)},
        {"SIGNUP_TTL": timedelta(days=31)},
        {"PROVED_TTL": timedelta(minutes=9)},
        {"PROVED_TTL": timedelta(days=8)},
        {"RESEND_AFTER": timedelta(minutes=11)},
        {"RESEND_AFTER": timedelta(seconds=-1)},
        {"OTHER": True},
    ):
        with pytest.raises(
            ValueError, match=r"SIGNUP_TTL|PROVED_TTL|RESEND_AFTER|OTHER"
        ):
            StepFlowSettings(**wrong)


# Signup -------------------------------------------------------------------------------


def test_a_number_signs_up_in_three_steps(texting: App, clock: FrozenClock) -> None:
    """Number, code, password: each answer names the next step."""
    client = texting(**BY_TEXT)

    asked = client.post("/auth/signup", json={"mobile_number": "+33 6 12 34 56 78"})
    assert asked.status_code == 202
    assert asked.headers["Cache-Control"] == "no-store"  # It holds the token.
    started = asked.json()
    token = started.pop("flow_token")
    assert token.startswith(FLOW_TOKEN_PREFIX)
    assert started == {
        "detail": "Check your text messages to finish signing up.",
        "next_step": "verify_mobile",
        "expires_in": 7 * 86400,
        "resend_in": 60,
    }
    (row,) = pending()
    assert row["expires_at"] - row["created_at"] == timedelta(days=7)
    (flow,) = flows()
    assert flow["id"] == token_digest(token)
    assert token not in str(flow)
    assert NUMBER not in str(flow)
    assert (flow["kind"], flow["identifier"], flow["user_id"]) == ("signup", None, None)

    clock.tick(timedelta(hours=1))  # The app was closed, and opened again.
    assert look(client, "/auth/signup/flow", token) == (
        200,
        {"next_step": "verify_mobile", "expires_in": 7 * 86400 - 3600, "resend_in": 0},
    )
    assert (
        problem(step(client, "/auth/signup/password", token, {"password": PASSWORD}))
        == WRONG_STEP
    )
    drain()
    (text,) = sms_outbox
    code = code_in(text.body)
    assert (
        problem(step(client, "/auth/signup/verify", token, {"code": other(code)}))
        == WRONG
    )
    assert step(client, "/auth/signup/verify", token, {"code": code}) == (
        200,
        {"next_step": "set_password", "expires_in": 86400},
    )
    assert pending() != []  # No account yet.
    assert not logs_in(client, NUMBER, PASSWORD)
    assert (
        problem(step(client, "/auth/signup/verify", token, {"code": code}))
        == WRONG_STEP
    )
    assert problem(step(client, "/auth/signup/resend", token)) == WRONG_STEP

    clock.tick(timedelta(hours=2))
    assert look(client, "/auth/signup/flow", token) == (
        200,
        {"next_step": "set_password", "expires_in": 86400 - 7200},
    )
    weak = step(client, "/auth/signup/password", token, {"password": "short"})
    assert problem(weak) == (422, "invalid_password")
    assert step(client, "/auth/signup/password", token, {"password": PASSWORD}) == (
        200,
        {"next_step": "login"},
    )
    assert logs_in(client, NUMBER, PASSWORD)
    assert pending() == []
    assert flows() == []
    assert problem(look(client, "/auth/signup/flow", token)) == EXPIRED
    again = step(client, "/auth/signup/password", token, {"password": PASSWORD})
    assert problem(again) == EXPIRED
    (refused, *_) = audited("auth.signup")
    assert refused["details"] == {"reason": "invalid_verification_code"}


@pytest.mark.usefixtures("clock")  # Two flows' whole seconds, compared.
def test_an_address_taken_gets_the_same_answers(identity: Api) -> None:
    """Before the code, nothing differs: its reader alone learns of the account."""
    client = identity(**BY_MAIL)
    create_user(None, email="taken@example.com", proved=True)

    answers = []
    for address in ("taken@example.com", "free@example.com"):
        started = client.post("/auth/signup", json={"email": address}).json()
        token = started.pop("flow_token")
        answers.append((started, look(client, "/auth/signup/flow", token)))
    assert answers[0] == answers[1]
    assert answers[0][0]["next_step"] == "verify_email"
    run_worker()
    subjects = sorted((m.to[0], m.subject) for m in mail.outbox)
    assert subjects == [
        ("free@example.com", "Your code to finish signing up"),
        ("taken@example.com", "Your sign-up"),
    ]


def test_a_code_proves_its_own_flow_alone(identity: Api) -> None:
    """Two signups with one address: each flow takes only its own code.

    The newer code typed in the older flow is refused, and not spent: the
    newer flow still takes it.
    """
    client = identity(**BY_MAIL)

    first = client.post("/auth/signup", json={"email": "two@example.com"}).json()
    run_worker()
    second = client.post("/auth/signup", json={"email": "two@example.com"}).json()
    run_worker()
    latest = code_in(mail.outbox[-1].body)  # It replaced the first.

    code = {"code": latest}
    for _ in range(6):  # More than CODE_ATTEMPTS: none counts against it.
        answer = step(client, "/auth/signup/verify", first["flow_token"], code)
        assert problem(answer) == WRONG
    answer = step(client, "/auth/signup/verify", second["flow_token"], code)
    assert answer[1]["next_step"] == "set_password"


def test_the_one_step_route_ends_the_flow(identity: Api) -> None:
    """A code used at ``/signup/code`` makes the account; the flow then ends."""
    client = identity(**BY_MAIL)

    token = client.post("/auth/signup", json={"email": "uma@example.com"}).json()[
        "flow_token"
    ]
    run_worker()
    code = code_in(mail.outbox[0].body)
    finished = client.post(
        "/auth/signup/code",
        json={"identifier": "uma@example.com", "code": code, "password": PASSWORD},
    )
    assert finished.status_code == 204
    run_async(_move(token, "set_password"))
    answer = step(client, "/auth/signup/password", token, {"password": PASSWORD})
    assert problem(answer) == EXPIRED


def test_a_signup_flow_waits_for_its_password_no_longer_than_proved_ttl(
    identity: Api, clock: FrozenClock
) -> None:
    """``PROVED_TTL`` after the code, the flow is gone: start again."""
    client = identity(**BY_MAIL)

    token = client.post("/auth/signup", json={"email": "vic@example.com"}).json()[
        "flow_token"
    ]
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert step(client, "/auth/signup/verify", token, {"code": code})[0] == 200
    clock.tick(timedelta(hours=24))
    assert problem(look(client, "/auth/signup/flow", token)) == EXPIRED
    answer = step(client, "/auth/signup/password", token, {"password": PASSWORD})
    assert problem(answer) == EXPIRED


def test_the_proved_window_ends_with_the_flow(
    identity: Api, clock: FrozenClock
) -> None:
    """A code that comes back late leaves no more than the flow had."""
    client = identity(**BY_MAIL)

    token = client.post("/auth/signup", json={"email": "wes@example.com"}).json()[
        "flow_token"
    ]
    clock.tick(timedelta(days=7) - timedelta(hours=1))
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert step(client, "/auth/signup/verify", token, {"code": code}) == (
        200,
        {"next_step": "set_password", "expires_in": 3600},
    )


def test_a_taken_account_ends_the_flow_at_its_password(identity: Api) -> None:
    """Someone proved the address while the flow waited: 409, and it is over."""
    client = identity(**BY_MAIL)

    token = client.post("/auth/signup", json={"email": "xia@example.com"}).json()[
        "flow_token"
    ]
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert step(client, "/auth/signup/verify", token, {"code": code})[0] == 200
    create_user(None, email="xia@example.com", proved=True)
    answer = step(client, "/auth/signup/password", token, {"password": PASSWORD})
    assert problem(answer) == (409, "signup_taken")
    assert flows() == []
    assert pending() == []


def test_a_finished_flow_is_finished_once(
    identity: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two password steps at once make one account: the other gets 410."""
    client = identity(**BY_MAIL)

    token = client.post("/auth/signup", json={"email": "yan@example.com"}).json()[
        "flow_token"
    ]
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert step(client, "/auth/signup/verify", token, {"code": code})[0] == 200

    async def raced(self: StepFlowStore, flow: StepFlow, **kwargs: object) -> bool:
        return False

    monkeypatch.setattr(StepFlowStore, "finish", raced)
    answer = step(client, "/auth/signup/password", token, {"password": PASSWORD})
    assert problem(answer) == EXPIRED
    assert len(pending()) == 1


def test_a_code_spent_by_a_race_moves_the_flow_once(
    identity: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Moved by another request between the read and the write: refused."""
    client = identity(**BY_MAIL)

    token = client.post("/auth/signup", json={"email": "zed@example.com"}).json()[
        "flow_token"
    ]
    run_worker()
    code = code_in(mail.outbox[0].body)

    async def raced(self: StepFlowStore, flow: StepFlow, **kwargs: object) -> bool:
        return False

    monkeypatch.setattr(StepFlowStore, "advance", raced)
    assert problem(step(client, "/auth/signup/verify", token, {"code": code})) == WRONG


def test_a_token_names_one_flow_of_one_kind(identity: Api) -> None:
    """Another kind's token, a malformed one, or none at all."""
    client = identity(**BY_MAIL)

    reset = client.post("/auth/password-reset", json={"identifier": "a@example.com"})
    token = reset.json()["flow_token"]
    assert problem(look(client, "/auth/signup/flow", token)) == EXPIRED
    assert problem(look(client, "/auth/signup/flow", "dkf_short")) == EXPIRED
    assert problem(look(client, "/auth/signup/flow", "x" * 47)) == EXPIRED
    assert (
        problem(look(client, "/auth/signup/flow", FLOW_TOKEN_PREFIX + "b" * 43))
        == EXPIRED
    )
    assert client.get("/auth/signup/flow").status_code == 422


# Resending ----------------------------------------------------------------------------


def test_a_code_is_sent_again_after_resend_after(
    identity: Api, clock: FrozenClock
) -> None:
    """Too soon is 429 with ``Retry-After``; then a new code replaces the old."""
    client = identity(**BY_MAIL)

    token = client.post("/auth/signup", json={"email": "amy@example.com"}).json()[
        "flow_token"
    ]
    run_worker()
    first = code_in(mail.outbox[0].body)
    clock.tick(timedelta(seconds=20))
    soon = client.post("/auth/signup/resend", headers={FLOW_HEADER: token})
    assert (soon.status_code, soon.json()["code"]) == (429, "rate_limited")
    assert soon.headers["Retry-After"] == "40"
    clock.tick(timedelta(seconds=40))
    assert step(client, "/auth/signup/resend", token) == (
        202,
        {
            "detail": "Check your email to finish signing up.",
            "next_step": "verify_email",
            "expires_in": 7 * 86400 - 60,
            "resend_in": 60,
        },
    )
    run_worker()
    second = code_in(mail.outbox[1].body)
    if second != first:
        answer = step(client, "/auth/signup/verify", token, {"code": first})
        assert problem(answer) == WRONG
    assert step(client, "/auth/signup/verify", token, {"code": second})[0] == 200


def test_a_resend_for_a_signup_gone_sends_nothing(
    identity: Api, clock: FrozenClock
) -> None:
    """The address was taken: the answer is the same, and nothing goes out."""
    client = identity(**BY_MAIL)
    create_user(None, email="bea@example.com", proved=True)

    token = client.post("/auth/signup", json={"email": "bea@example.com"}).json()[
        "flow_token"
    ]
    run_worker()  # Tells the address, and deletes the pending signup.
    assert pending() == []
    clock.tick(timedelta(minutes=1))
    assert step(client, "/auth/signup/resend", token)[0] == 202
    run_worker()
    assert len(mail.outbox) == 1


def test_two_resends_at_once_send_once(
    identity: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one that lost the race is told to wait."""
    client = identity(**{**BY_MAIL, "STEP_FLOWS": {"ENABLED": True, "RESEND_AFTER": 0}})

    token = client.post("/auth/signup", json={"email": "cal@example.com"}).json()[
        "flow_token"
    ]
    reset = client.post("/auth/password-reset", json={"identifier": "c@example.com"})

    async def raced(self: StepFlowStore, flow: StepFlow, **kwargs: object) -> bool:
        return False

    monkeypatch.setattr(StepFlowStore, "sent", raced)
    lost = client.post("/auth/signup/resend", headers={FLOW_HEADER: token})
    assert (lost.status_code, lost.headers["Retry-After"]) == (429, "1")
    lost = client.post(
        "/auth/password-reset/resend", headers={FLOW_HEADER: reset.json()["flow_token"]}
    )
    assert lost.status_code == 429


# Password reset -----------------------------------------------------------------------


def test_a_password_is_reset_in_three_steps(identity: Api, clock: FrozenClock) -> None:
    """Identifier, code, password; sessions end, and no login is made."""
    client = identity(**STEPS)
    ann = create_user(None, email="ann@example.com", proved=True)
    old = bearer(login(client, "ann@example.com")["access_token"])

    asked = client.post("/auth/password-reset", json={"identifier": "Ann@Example.com"})
    started = asked.json()
    token = started.pop("flow_token")
    assert started == {
        "detail": "If an account uses it, a code is on its way.",
        "next_step": "verify_email",
        "expires_in": 600,
        "resend_in": 60,
    }
    (flow,) = flows()
    assert (flow["kind"], flow["identifier"]) == ("password_reset", "Ann@Example.com")
    run_worker()
    code = code_in(mail.outbox[0].body)
    weak = step(client, "/auth/password-reset/password", token, {"new_password": "x"})
    assert problem(weak) == WRONG_STEP
    bad = step(client, "/auth/password-reset/verify", token, {"code": other(code)})
    assert problem(bad) == WRONG
    clock.tick(timedelta(minutes=5))
    assert step(client, "/auth/password-reset/verify", token, {"code": code}) == (
        200,
        {"next_step": "set_password", "expires_in": 600},
    )
    assert flows()[0]["user_id"] == ann
    assert look(client, "/auth/password-reset/flow", token) == (
        200,
        {"next_step": "set_password", "expires_in": 600},
    )
    weak = step(client, "/auth/password-reset/password", token, {"new_password": "x"})
    assert problem(weak) == (422, "invalid_password")
    done = step(
        client, "/auth/password-reset/password", token, {"new_password": NEW_PASSWORD}
    )
    assert done == (200, {"next_step": "login"})
    assert logs_in(client, "ann@example.com", NEW_PASSWORD)
    assert not logs_in(client, "ann@example.com", PASSWORD)
    assert client.get("/auth/me", headers=old).status_code == 401
    assert flows() == []
    assert problem(look(client, "/auth/password-reset/flow", token)) == EXPIRED
    refusals = audited("auth.password_reset")
    assert {"reason": "invalid_verification_code"} in [r["details"] for r in refusals]


def test_a_texted_reset_proves_the_number(texting: App) -> None:
    """A number: ``verify_mobile``, a text, and the number proved by it."""
    client = texting(**{**STEPS, **CODES}, CODES_TO_UNPROVED=True)
    create_user(None, mobile_number=NUMBER)

    started = client.post("/auth/password-reset", json={"identifier": NUMBER}).json()
    assert started["next_step"] == "verify_mobile"
    token = started["flow_token"]
    drain()
    (text,) = sms_outbox
    assert (
        step(
            client, "/auth/password-reset/verify", token, {"code": code_in(text.body)}
        )[0]
        == 200
    )
    body = {"new_password": NEW_PASSWORD}
    assert step(client, "/auth/password-reset/password", token, body)[0] == 200

    async def proved() -> bool:
        async with AuthUnitOfWork() as uow:
            user = await uow.users.find_by_identifier(NUMBER)
        return bool(user and user.mobile_number_verified)  # type: ignore[attr-defined]

    assert run_async(proved())


@pytest.mark.usefixtures("clock")
def test_an_unknown_identifier_gets_the_same_flow(identity: Api) -> None:
    """No account: the same answers; no code ever holds.

    The clock stands still: ``expires_in`` and ``resend_in`` count whole
    seconds, and two flows started across a second's edge differ by one.
    """
    client = identity(**STEPS)
    create_user(None, email="dan@example.com", proved=True)

    answers = []
    for identifier in ("dan@example.com", "nobody@example.com"):
        started = client.post(
            "/auth/password-reset", json={"identifier": identifier}
        ).json()
        token = started.pop("flow_token")
        answers.append((started, look(client, "/auth/password-reset/flow", token)))
    assert answers[0] == answers[1]
    bad = step(client, "/auth/password-reset/verify", token, {"code": "123456"})
    assert problem(bad) == WRONG


def test_a_reset_flow_lasts_as_long_as_a_code(
    identity: Api, clock: FrozenClock
) -> None:
    """``CODE_TTL`` from its start, or its last resend."""
    client = identity(**STEPS)
    create_user(None, email="eve@example.com", proved=True)

    token = client.post(
        "/auth/password-reset", json={"identifier": "eve@example.com"}
    ).json()["flow_token"]
    run_worker()
    clock.tick(timedelta(minutes=9))
    resent = step(client, "/auth/password-reset/resend", token)
    assert resent[0] == 202
    assert resent[1]["expires_in"] == 600
    run_worker()
    assert len(mail.outbox) == 2
    clock.tick(timedelta(minutes=10))
    assert problem(look(client, "/auth/password-reset/flow", token)) == EXPIRED
    soon = step(client, "/auth/password-reset/resend", token)
    assert problem(soon) == EXPIRED


def test_a_resend_too_soon_is_refused(identity: Api) -> None:
    """``RESEND_AFTER`` holds for resets too."""
    client = identity(**STEPS)

    token = client.post(
        "/auth/password-reset", json={"identifier": "f@example.com"}
    ).json()["flow_token"]
    soon = client.post("/auth/password-reset/resend", headers={FLOW_HEADER: token})
    assert (soon.status_code, soon.headers["Retry-After"]) == (429, "60")


def test_a_user_deactivated_meanwhile_ends_the_flow(identity: Api) -> None:
    """At the password step, an inactive user: 410, nothing set."""
    client = identity(**STEPS)
    gus = create_user(None, email="gus@example.com", proved=True)

    token = client.post(
        "/auth/password-reset", json={"identifier": "gus@example.com"}
    ).json()["flow_token"]
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert step(client, "/auth/password-reset/verify", token, {"code": code})[0] == 200
    run_async(_deactivate(gus))
    body = {"new_password": NEW_PASSWORD}
    assert (
        problem(step(client, "/auth/password-reset/password", token, body)) == EXPIRED
    )


def test_a_reset_finished_by_another_request_is_refused(
    identity: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two password steps at once set one password: the other gets 410."""
    client = identity(**STEPS)
    create_user(None, email="hal@example.com", proved=True)

    token = client.post(
        "/auth/password-reset", json={"identifier": "hal@example.com"}
    ).json()["flow_token"]
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert step(client, "/auth/password-reset/verify", token, {"code": code})[0] == 200

    async def raced(self: StepFlowStore, flow: StepFlow, **kwargs: object) -> bool:
        return False

    monkeypatch.setattr(StepFlowStore, "finish", raced)
    body = {"new_password": NEW_PASSWORD}
    assert (
        problem(step(client, "/auth/password-reset/password", token, body)) == EXPIRED
    )
    assert logs_in(client, "hal@example.com", PASSWORD)


def test_ending_device_logins_runs_the_manage_logins_checks(identity: Api) -> None:
    """``keep_device_logins: false`` is managing logins, as at ``/code``."""
    client = identity(**STEPS, CREDENTIAL_CHANGE_DEVICE_LOGINS="ask")
    create_user(None, email="ian@example.com", proved=True)

    token = client.post(
        "/auth/password-reset", json={"identifier": "ian@example.com"}
    ).json()["flow_token"]
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert step(client, "/auth/password-reset/verify", token, {"code": code})[0] == 200
    body = {"new_password": NEW_PASSWORD, "keep_device_logins": False}
    assert step(client, "/auth/password-reset/password", token, body) == (
        200,
        {"next_step": "login"},
    )


def test_ending_device_logins_of_a_user_gone(identity: Api) -> None:
    """Deactivated before the password: no check to run, and 410."""
    client = identity(**STEPS, CREDENTIAL_CHANGE_DEVICE_LOGINS="ask")
    jo = create_user(None, email="jo@example.com", proved=True)

    token = client.post(
        "/auth/password-reset", json={"identifier": "jo@example.com"}
    ).json()["flow_token"]
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert step(client, "/auth/password-reset/verify", token, {"code": code})[0] == 200
    run_async(_deactivate(jo))
    body = {"new_password": NEW_PASSWORD, "keep_device_logins": False}
    assert (
        problem(step(client, "/auth/password-reset/password", token, body)) == EXPIRED
    )


# Storage ------------------------------------------------------------------------------


def test_flows_go_with_their_time_and_their_user(
    identity: Api, clock: FrozenClock
) -> None:
    """The hourly purge deletes expired flows; erasing a user, theirs."""
    client = identity(**STEPS)
    kim = create_user(None, email="kim@example.com", proved=True)

    token = client.post(
        "/auth/password-reset", json={"identifier": "kim@example.com"}
    ).json()["flow_token"]
    run_worker()
    code = code_in(mail.outbox[0].body)
    assert step(client, "/auth/password-reset/verify", token, {"code": code})[0] == 200
    client.post("/auth/password-reset", json={"identifier": "x@example.com"})
    assert len(flows()) == 2

    async def forget() -> None:
        async with AuthUnitOfWork() as uow:
            await uow.users.forget_credentials(UserId(kim))
            await uow.commit()

    run_async(forget())
    assert len(flows()) == 1
    clock.tick(timedelta(minutes=10))
    # Imported here: at collection, it would register its task outside setup.
    from domainkit.contrib.auth.tasks import clear_expired_tokens

    run_async(clear_expired_tokens())
    assert flows() == []
    assert auth_flows.info == {"domain": "auth", "fixtures": False}


def test_a_flow_repr_names_its_kind_and_step_alone() -> None:
    """No token digest, no target, no identifier."""
    now = utc_now()
    flow = StepFlow(
        id="d" * 64,
        kind="password_reset",
        next_step="verify_email",
        target="t" * 64,
        signup_id=None,
        user_id=uuid4(),
        identifier="ann@example.com",
        sent_at=now,
        created_at=now,
        expires_at=now,
    )
    assert repr(flow) == "StepFlow(kind='password_reset', next_step='verify_email')"
    assert flow.expired()


async def _move(token: str, next_step: str) -> None:
    """Put the flow of ``token`` at ``next_step``, as its verify step would."""
    async with AuthUnitOfWork() as uow:
        flow = await uow.step_flows.get(token_digest(token))
        assert flow is not None
        assert await uow.step_flows.advance(
            flow, next_step=next_step, expires_at=flow.expires_at
        )
        await uow.commit()


async def _deactivate(user_id: Any) -> None:  # noqa: ANN401 - a user's id.
    """Deactivate the user ``user_id``."""
    async with AuthUnitOfWork() as uow:
        user = await uow.users.get(UserId(user_id))
        user.set_active(False)
        await uow.commit()


# Security notices ---------------------------------------------------------------------


@pytest.fixture
def notices() -> Iterator[None]:
    """The notices' durable handlers, subscribed as ``AUTH.SECURITY_NOTICES`` does."""
    register_notices()
    yield
    _unsubscribe()


def test_a_reset_mails_a_notice(identity: Api, notices: None) -> None:
    """After the code, a notice: whoever reset it, the owner learns of it."""
    client = identity(**STEPS, SECURITY_NOTICES=True)
    create_user(None, email="lea@example.com", proved=True)

    client.post("/auth/password-reset", json={"identifier": "lea@example.com"})
    run_worker()
    code = code_in(mail.outbox[0].body)
    body = {"identifier": "lea@example.com", "code": code, "new_password": NEW_PASSWORD}
    assert client.post("/auth/password-reset/code", json=body).status_code == 204
    run_worker()
    notice = mail.outbox[1]
    assert (notice.subject, notice.to) == (
        "Your password was reset",
        ("lea@example.com",),
    )
    assert "If it was not you, reset your password again now" in notice.body
    assert code not in notice.body


def test_a_reset_texts_a_notice_without_an_address(texting: App, notices: None) -> None:
    """A user with a proved number alone gets a text."""
    client = texting(**{**STEPS, **CODES})
    create_user(None, mobile_number=NUMBER, proved=True)

    client.post("/auth/password-reset", json={"identifier": NUMBER})
    drain()
    code = code_in(sms_outbox[0].body)
    body = {"identifier": NUMBER, "code": code, "new_password": NEW_PASSWORD}
    assert client.post("/auth/password-reset/code", json=body).status_code == 204
    drain()
    assert [text.to for text in sms_outbox] == [NUMBER, NUMBER]
    assert sms_outbox[1].body.startswith("Your password was just reset.")


def test_nothing_goes_where_nobody_proved(identity: Api) -> None:
    """An address the user never proved, and no number: no notice."""
    identity(**STEPS)
    max_ = create_user(None, email="max@example.com")
    ola = create_user(None, email="ola@example.com", mobile_number=NUMBER)

    run_async(notify_password_reset(PasswordReset(user_id=max_)))
    run_async(notify_password_reset(PasswordReset(user_id=ola)))
    assert mail.outbox == []


def test_the_old_address_is_told_of_its_replacement(
    identity: Api, notices: None
) -> None:
    """A proved address replaced gets a mail; an unproved one, nothing."""
    identity(**STEPS)
    ned = create_user(None, email="old@example.com", proved=True)

    async def change(address: str) -> None:
        async with AuthUnitOfWork() as uow:
            user = await uow.users.get(UserId(ned))
            user.change_email(address)  # type: ignore[attr-defined]
            await uow.commit()

    run_async(change("new@example.com"))
    run_worker()
    (notice,) = mail.outbox
    assert (notice.subject, notice.to) == (
        "Your email address was changed",
        ("old@example.com",),
    )
    assert "new@example.com" not in notice.body  # Not told to the old one.
    mail.outbox.clear()
    run_async(
        notify_email_changed(
            EmailChanged(user_id=ned, previous="x@example.com", previous_verified=False)
        )
    )
    run_async(
        notify_email_changed(
            EmailChanged(
                user_id=uuid4(), previous="x@example.com", previous_verified=True
            )
        )
    )
    run_async(notify_password_reset(PasswordReset(user_id=uuid4())))
    assert mail.outbox == []


def test_the_old_number_is_texted(texting: App, notices: None) -> None:
    """A proved number replaced gets a text, in the user's language."""
    texting(**{**STEPS, **CODES})
    oz = create_user(None, mobile_number=NUMBER, proved=True)

    run_async(
        notify_number_changed(
            MobileNumberChanged(user_id=oz, previous=NUMBER, previous_verified=True)
        )
    )
    run_async(
        notify_number_changed(
            MobileNumberChanged(user_id=oz, previous=NUMBER, previous_verified=False)
        )
    )
    drain()
    (text,) = sms_outbox
    assert (text.to, text.body.split(":")[0]) == (
        NUMBER,
        "This number no longer receives your account's codes",
    )


def test_a_number_is_not_texted_without_notifications(
    identity: Api, caplog: pytest.LogCaptureFixture
) -> None:
    """No ``contrib.notifications``: a warning names the user, not the number."""
    identity(**STEPS)
    pia = create_user(None, email="pia@example.com", proved=True)

    run_async(
        notify_number_changed(
            MobileNumberChanged(user_id=pia, previous=NUMBER, previous_verified=True)
        )
    )
    assert f"User {pia} has a code to text" in caplog.text
    assert NUMBER not in caplog.text


def test_notices_need_messaging_and_mail(use_auth: UseAuth) -> None:
    """``auth.E113``: the notices would never leave."""
    use_auth(SECURITY_NOTICES=True)

    (problem_,) = _notice_problems()
    assert problem_.id == "auth.E113"  # type: ignore[attr-defined]
    assert "domainkit.contrib.messaging, domainkit.contrib.mail" in problem_
    use_auth()
    assert _notice_problems() == []


def test_notices_are_subscribed_with_messaging(use_auth: UseAuth) -> None:
    """``ready`` subscribes them, durable, under names of their own."""
    domains = [CONTENTTYPES, AUTH, ALPHA, MESSAGING, MAIL]
    try:
        use_auth(SECURITY_NOTICES=True, settings={"INSTALLED_DOMAINS": domains})
        assert _notice_problems() == []
        assert event_bus.durable_targets(PasswordReset) == [
            ("domainkit.auth.notify_password_reset", notify_password_reset)
        ]
    finally:
        _unsubscribe()


def test_a_second_factor_added_or_removed_is_told(texting: App) -> None:
    """By mail where the user proved an address; else by text."""
    texting(**{**STEPS, **CODES})
    ada = create_user(None, email="ada@example.com", proved=True)
    bo = create_user(None, mobile_number=NUMBER, proved=True)

    run_async(notify_mfa_enabled(MfaEnabled(user_id=ada)))
    run_async(notify_mfa_disabled(MfaDisabled(user_id=bo)))
    drain()
    (notice,) = mail.outbox
    assert (notice.subject, notice.to) == (
        "Two-factor login is on",
        ("ada@example.com",),
    )
    (text,) = sms_outbox
    assert text.body.startswith("The second factor of your account was removed")
    sms_outbox.clear()
    run_async(notify_mfa_enabled(MfaEnabled(user_id=bo)))
    drain()
    assert sms_outbox[0].body.startswith("A second factor now guards")


def _unsubscribe() -> None:
    """Take the notices' handlers off the bus again."""
    event_bus.unsubscribe(PasswordReset, notify_password_reset)
    event_bus.unsubscribe(MfaEnabled, notify_mfa_enabled)
    event_bus.unsubscribe(MfaDisabled, notify_mfa_disabled)
    event_bus.unsubscribe(EmailChanged, notify_email_changed)
    event_bus.unsubscribe(MobileNumberChanged, notify_number_changed)


def test_a_texted_code_is_texted_again(texting: App, clock: FrozenClock) -> None:
    """A number's flow resends by text, counted against that number."""
    client = texting(**BY_TEXT)

    token = client.post("/auth/signup", json={"mobile_number": NUMBER}).json()[
        "flow_token"
    ]
    drain()
    clock.tick(timedelta(minutes=1))
    resent = step(client, "/auth/signup/resend", token)
    assert resent[0] == 202
    assert resent[1]["detail"] == "Check your text messages to finish signing up."
    drain()
    assert [text.to for text in sms_outbox] == [NUMBER, NUMBER]
    code = code_in(sms_outbox[1].body)
    assert step(client, "/auth/signup/verify", token, {"code": code})[0] == 200
