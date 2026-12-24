"""A signed-in web session asks the phone for a step-up (ADR 0129).

The step-up of the page's own words is deprecated in 2.4 (ADR 0144, user
report A6): it warns once a process. The tests that ask it ignore that
warning (``FREE_TEXT_STEP_UP``); ``test_ciba_authorizations`` tests it.
"""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from domainkit.contrib.auth.authentication import Credentials
from domainkit.contrib.auth.integration import (
    ReauthenticationRequired,
)
from domainkit.contrib.ciba.api import _session_of
from domainkit.contrib.ciba.services import ask_signed_in
from domainkit.management.base import run_async
from domainkit_tests.support.auth import bearer, create_user, login
from domainkit_tests.test_ciba import PHONE, App, Phone, app
from domainkit_tests.test_devices_edges import http

__all__ = ["app"]  # The fixture the tests take.

IBAN = "DE89370400440532013000"
MESSAGE = "Add payee DE89 3704 0044"
FREE_TEXT_STEP_UP = pytest.mark.filterwarnings(
    "ignore:POST /app-sign-in/step-up is deprecated"
    ":domainkit.deprecation.DomainkitDeprecationWarning"
)
"""Ask the deprecated step-up without its warning failing the test."""


def web_of(client: TestClient, username: str = "alice") -> dict[str, str]:
    """A web session of ``username``: its headers."""
    return bearer(login(client, username)["access_token"])


def ask(client: TestClient, headers: dict[str, str], message: str = MESSAGE) -> Any:  # noqa: ANN401
    """``POST /app-sign-in/step-up``: the response."""
    return client.post(
        "/auth/app-sign-in/step-up", json={"message": message}, headers=headers
    )


def redeem(
    client: TestClient, headers: dict[str, str], handle: str, what: str = "step-up"
) -> Any:  # noqa: ANN401 - a response.
    """``POST /app-sign-in/{what}/token``: the response."""
    return client.post(
        f"/auth/app-sign-in/{what}/token", json={"request": handle}, headers=headers
    )


def approve_last(phone: Phone, match_code: str | None) -> dict[str, Any]:
    """Approve what the phone lists last; what it was shown."""
    shown = phone.waiting()[-1]
    approved = phone.approve(shown["id"], match_code=match_code)
    assert approved.status_code == 204, approved.json()
    return shown


@FREE_TEXT_STEP_UP
def test_the_phone_steps_the_web_session_up(app: App) -> None:
    """Asked, shown the message, approved with the number: the session holds hwk."""
    phone = Phone(app(PHONE))
    web = app()
    headers = web_of(web)
    before = web.post("/payees", headers=headers)

    unanswered = ask(web, headers).json()["request"]
    pending = redeem(web, headers, unanswered)
    started = ask(web, headers)
    shown = approve_last(phone, started.json()["match_code"])
    stepped = redeem(web, headers, started.json()["request"])
    after = web.post("/payees", headers=headers)
    again = redeem(web, headers, started.json()["request"])

    assert before.status_code == 401
    assert started.status_code == 200, started.json()
    assert started.headers["Cache-Control"] == "no-store"
    assert pending.json()["code"] == "authorization_pending"
    assert (shown["kind"], shown["binding_message"]) == ("step_up", MESSAGE)
    assert "transaction" not in shown
    assert stepped.status_code == 200, stepped.json()
    assert stepped.json()["amr"] == ["hwk"]
    assert after.status_code == 204
    assert again.json()["code"] == "sign_in_unknown"  # Once.


@FREE_TEXT_STEP_UP
def test_a_step_up_is_only_its_sessions_and_never_a_login(app: App) -> None:
    """Another session, and the sign-in routes: unknown."""
    phone = Phone(app(PHONE))
    web = app()
    headers = web_of(web)
    started = ask(web, headers).json()
    approve_last(phone, started["match_code"])

    other = redeem(web, web_of(web), started["request"])
    as_login = web.post("/auth/app-sign-in/token", json={"request": started["request"]})
    still = redeem(web, headers, started["request"])

    for refused in (other, as_login):
        assert refused.json()["code"] == "sign_in_unknown"
    assert still.status_code == 200, still.json()  # None of those spent it.


@FREE_TEXT_STEP_UP
def test_a_step_up_needs_a_phone_to_ask(app: App) -> None:
    """No bound device: 409; a message the phone cannot show whole: 422."""
    web = app()
    create_user("bob")
    headers = web_of(web, "bob")

    unbound = ask(web, headers)
    long = ask(web, headers, "x" * 65)
    control = ask(web, headers, "Pay‮evil")
    blank = ask(web, headers, "   ")
    anonymous = web.post("/auth/app-sign-in/step-up", json={"message": MESSAGE})

    assert (unbound.status_code, unbound.json()["code"]) == (409, "phone_unavailable")
    assert unbound.json()["reason"] == "unbound"  # Since 2.16 (user report A29).
    assert "retry_at" not in unbound.json()
    for refused in (long, control, blank):
        assert refused.status_code == 422
    assert anonymous.status_code == 401


def test_staff_acting_as_the_user_ask_no_phone() -> None:
    """An impersonation never asks the user's phone."""
    user: Any = object()
    request = http(auth=Credentials(user, "token", "digest", impersonator=uuid4()))

    with pytest.raises(ReauthenticationRequired):
        _session_of(request)


def test_sessions_are_told_apart_by_their_credentials() -> None:
    """Two tokens, or two logins of JSON Web Tokens: two digests."""
    user: Any = object()
    login_id = uuid4()

    def digest(credentials: Credentials) -> str:
        return _session_of(http(auth=credentials))[1]

    tokens = {
        digest(Credentials(user, "token", "one")),
        digest(Credentials(user, "token", "two")),
        digest(Credentials(user, "jwt", login=login_id)),
        digest(Credentials(user, "jwt", login=uuid4())),
    }
    assert len(tokens) == 4
    assert digest(Credentials(user, "jwt", login=login_id)) in tokens


@pytest.mark.parametrize(
    "path",
    [
        "/auth/app-sign-in/transactions/00000000-0000-0000-0000-000000000001",
        "/auth/app-sign-in/transactions/token",
        "/auth/app-sign-in/transactions/wait",
        "/auth/app-sign-in/transactions/cancel",
    ],
)
def test_the_phone_s_transactions_routes_are_gone(app: App, path: str) -> None:
    """3.0 removed them with auth.sca: a payment is an Action the phone confirms."""
    Phone(app(PHONE))
    web = app()

    answered = web.post(path, json={"request": "x"}, headers=web_of(web))

    assert answered.status_code in {404, 405}


def test_the_phone_is_asked_about_no_transaction() -> None:
    """``ask_signed_in(kind="transaction")`` is refused, naming what to do instead."""
    given: Any = object()

    with pytest.raises(ValueError, match=r"removed in 3\.0 with auth\.sca"):
        run_async(
            ask_signed_in(
                given,
                given,
                kind="transaction",
                credential_digest="d",
                requester=given,
            )
        )
