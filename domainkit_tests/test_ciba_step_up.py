"""A signed-in web session asks the phone (ADR 0129).

The step-up of the page's own words, deprecated in 2.4 (ADR 0144, user
report A6), is gone in 3.0: its routes answer 404. A session asks the
phone to confirm one act (``test_ciba_authorizations``).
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
from domainkit_tests.support.auth import bearer, login
from domainkit_tests.test_ciba import PHONE, App, Phone, app
from domainkit_tests.test_devices_edges import http

__all__ = ["app"]  # The fixture the tests take.


def web_of(client: TestClient, username: str = "alice") -> dict[str, str]:
    """A web session of ``username``: its headers."""
    return bearer(login(client, username)["access_token"])


def test_the_free_text_step_up_is_gone(app: App) -> None:
    """3.0 removed ``/app-sign-in/step-up``, its token and its wait: 404."""
    Phone(app(PHONE))
    web = app()
    headers = web_of(web)

    for route in ("step-up", "step-up/token", "step-up/wait"):
        answer = web.post(
            f"/auth/app-sign-in/{route}", json={"message": "Pay"}, headers=headers
        )
        assert answer.status_code == 404, route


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
