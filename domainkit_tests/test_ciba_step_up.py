"""A signed-in web session asks the phone: a transaction (ADR 0129).

The step-up of the page's own words, deprecated in 2.4 (ADR 0144, user
report A6), is gone in 3.0: its routes answer 404. A session asks the
phone to confirm one act (``test_ciba_authorizations``).
"""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, update

from domainkit.conf import override_settings
from domainkit.contrib.auth._sca import consume_authorization, request_authorization
from domainkit.contrib.auth.authentication import Credentials
from domainkit.contrib.auth.integration import (
    ReauthenticationRequired,
    auth_settings,
    confirm_transaction_with,
    sca_transaction,
    utc_now,
)
from domainkit.contrib.auth.tables import sca_challenges
from domainkit.contrib.ciba.api import _session_of
from domainkit.db import connections
from domainkit.management.base import run_async
from domainkit.money import Money
from domainkit_tests.support.auth import bearer, create_user, login
from domainkit_tests.test_auth_sca import SCA_DEPRECATED
from domainkit_tests.test_ciba import PHONE, App, Phone, app
from domainkit_tests.test_devices_edges import http

__all__ = ["app"]  # The fixture the tests take.

IBAN = "DE89370400440532013000"


def web_of(client: TestClient, username: str = "alice") -> dict[str, str]:
    """A web session of ``username``: its headers."""
    return bearer(login(client, username)["access_token"])


def redeem(client: TestClient, headers: dict[str, str], handle: str, what: str) -> Any:  # noqa: ANN401 - a response.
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


def transaction_of(user_id: UUID, amount: str = "250.00") -> UUID:
    """A transfer of ``user_id`` waiting to be confirmed: its id."""
    challenge = run_async(
        request_authorization(
            user_id, Money.of(amount, "EUR"), IBAN, purpose="transfer"
        )
    )
    return challenge.id


def change_transaction(challenge_id: UUID, *, gone: bool = False) -> None:
    """Expire the transaction, or delete it."""

    async def change() -> None:
        async with connections.engine().begin() as connection:
            where = sca_challenges.c.id == challenge_id
            if gone:
                await connection.execute(delete(sca_challenges).where(where))
            else:
                expired = utc_now() - timedelta(seconds=1)
                await connection.execute(
                    update(sca_challenges).where(where).values(expires_at=expired)
                )

    run_async(change())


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


@SCA_DEPRECATED
def test_the_phone_confirms_a_transaction(app: App) -> None:
    """Shown the stored amount and payee; the authorization spends once."""
    phone = Phone(app(PHONE))
    web = app()
    headers = web_of(web)
    challenge_id = transaction_of(phone.user_id)

    started = web.post(
        f"/auth/app-sign-in/transactions/{challenge_id}", headers=headers
    )
    shown = approve_last(phone, started.json()["match_code"])
    answered = redeem(web, headers, started.json()["request"], "transactions")
    authorization = answered.json()["authorization"]
    spent = run_async(
        consume_authorization(
            authorization,
            user_id=phone.user_id,
            amount=Money.of("250.00", "EUR"),
            payee=IBAN,
            purpose="transfer",
        )
    )

    assert started.status_code == 200, started.json()
    assert shown["kind"] == "transaction"
    assert shown["transaction"] == {
        "amount": {"amount": "250.00", "currency": "EUR"},
        "payee": IBAN,
        "purpose": "transfer",
    }
    assert answered.status_code == 200, answered.json()
    assert authorization.startswith(f"{challenge_id}.")
    assert spent.amr == "hwk"


@SCA_DEPRECATED
def test_transactions_the_phone_cannot_confirm(app: App) -> None:
    """Another's or none: 404; closed: 409; the password asked too: 409."""
    phone = Phone(app(PHONE))
    web = app()
    headers = web_of(web)
    bob = create_user("bob")
    theirs = transaction_of(UUID(str(bob)))
    expired = transaction_of(phone.user_id)
    change_transaction(expired)
    confirmed = transaction_of(phone.user_id)
    challenge = run_async(sca_transaction(confirmed, phone.user_id))
    run_async(confirm_transaction_with(challenge, ["hwk"]))
    mine = transaction_of(phone.user_id)

    def start(challenge_id: UUID | str) -> Any:  # noqa: ANN401 - a response.
        return web.post(
            f"/auth/app-sign-in/transactions/{challenge_id}", headers=headers
        )

    sca = auth_settings().SCA.model_dump()
    with override_settings(
        AUTH={
            **auth_settings().model_dump(exclude_unset=True),
            "SCA": {**sca, "METHODS": ("pwd", "otp")},
        }
    ):
        with_password = start(mine)

    assert start(theirs).json()["code"] == "transaction_not_found"
    assert start(uuid4()).json()["code"] == "transaction_not_found"
    assert (start(expired).status_code, start(expired).json()["code"]) == (
        409,
        "transaction_closed",
    )
    assert start(confirmed).json()["code"] == "transaction_closed"
    assert (with_password.status_code, with_password.json()["code"]) == (
        409,
        "transaction_needs_other_factors",
    )


@SCA_DEPRECATED
def test_a_transaction_that_changed_while_the_phone_answered(app: App) -> None:
    """Expired, confirmed elsewhere, or gone: the answer says so."""
    phone = Phone(app(PHONE))
    web = app()
    headers = web_of(web)

    def approved() -> tuple[UUID, str]:
        challenge_id = transaction_of(phone.user_id)
        started = web.post(
            f"/auth/app-sign-in/transactions/{challenge_id}", headers=headers
        ).json()
        approve_last(phone, started["match_code"])
        return challenge_id, started["request"]

    expired, late = approved()
    change_transaction(expired)
    confirmed, twice = approved()
    challenge = run_async(sca_transaction(confirmed, phone.user_id))
    run_async(confirm_transaction_with(challenge, ["hwk"]))
    gone, missing = approved()

    change_transaction(gone, gone=True)
    listed = phone.waiting()

    assert redeem(web, headers, late, "transactions").json()["code"] == (
        "transaction_expired"
    )
    assert redeem(web, headers, twice, "transactions").json()["code"] == (
        "transaction_confirmed"
    )
    assert redeem(web, headers, missing, "transactions").json()["code"] == (
        "transaction_not_found"
    )
    assert listed == []  # Answered: nothing waits.


@SCA_DEPRECATED
def test_a_transaction_auth_no_longer_has_is_shown_as_none(app: App) -> None:
    """The phone still lists the request; it shows no transaction."""
    phone = Phone(app(PHONE))
    web = app()
    headers = web_of(web)
    challenge_id = transaction_of(phone.user_id)
    web.post(f"/auth/app-sign-in/transactions/{challenge_id}", headers=headers)
    change_transaction(challenge_id, gone=True)

    [shown] = phone.waiting()

    assert (shown["kind"], shown["transaction"]) == ("transaction", None)
