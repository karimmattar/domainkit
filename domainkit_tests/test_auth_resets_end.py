"""A new password, address, or number ends the password resets under way (2.15.3).

A reset code, or a reset flow its code moved to ``set_password``, proved
"may set a new password" for the account as it was. Once the password,
the address, or the number changes, that proof sets no password: as
Django's reset links stop working once the password changes.
"""

import dataclasses
from datetime import timedelta
from typing import Any, Final

from fastapi.testclient import TestClient

from domainkit.contrib import mail
from domainkit.contrib.auth import AuthUnitOfWork
from domainkit.contrib.auth.codes import PASSWORD_RESET, target_of
from domainkit.contrib.auth.flows import RESET_FLOW, SET_PASSWORD, new_flow
from domainkit.contrib.auth.models import UserId
from domainkit.contrib.auth.tables import auth_codes
from domainkit.contrib.auth.tokens import utc_now
from domainkit.management.base import run_async
from domainkit_tests.conftest import Api
from domainkit_tests.support.auth import PASSWORD, bearer, create_user, login
from domainkit_tests.test_auth_admin import ADMIN, staff
from domainkit_tests.test_auth_flows import STEPS, flows, step
from domainkit_tests.test_auth_pending_identifiers import rows
from domainkit_tests.test_auth_recovery import run_worker
from domainkit_tests.test_auth_reset_codes import NEW_PASSWORD, code_in, logs_in

ANN: Final = "ann@example.com"
CHOSEN: Final = "Chosen-by-ann-42!"
EXPIRED: Final = (410, "flow_expired")


def mailed_code() -> str:
    """Run the worker; the code in the last mail."""
    run_worker()
    return code_in(mail.outbox[-1].body)


def proved_flow(client: TestClient, identifier: str = ANN) -> str:
    """A reset flow whose code came back: at ``set_password``; its token."""
    asked = client.post("/auth/password-reset", json={"identifier": identifier})
    token: str = asked.json()["flow_token"]
    code = mailed_code()
    assert step(client, "/auth/password-reset/verify", token, {"code": code})[0] == 200
    return token


def change_password(client: TestClient) -> None:
    """Ann changes her password, signed in."""
    headers = bearer(login(client, ANN)["access_token"])
    body = {"old_password": PASSWORD, "new_password": CHOSEN}
    assert client.post("/auth/password", json=body, headers=headers).status_code == 204


def change_email(client: TestClient, identifier: str = ANN) -> None:
    """Ann moves to a new address, proved by its code."""
    headers = bearer(login(client, identifier)["access_token"])
    held = {"email": "new@example.com"}
    assert (
        client.post("/auth/email-verification", json=held, headers=headers).status_code
        == 202
    )
    proof = {"code": mailed_code()}
    answer = client.post("/auth/email-verification/code", json=proof, headers=headers)
    assert answer.status_code == 204


def reset_with(client: TestClient, identifier: str, code: str) -> int:
    """The status of a one-step reset with ``code``."""
    body: dict[str, Any] = {
        "identifier": identifier,
        "code": code,
        "new_password": NEW_PASSWORD,
    }
    return client.post("/auth/password-reset/code", json=body).status_code


def test_a_flow_proved_before_a_password_change_ends(identity: Api) -> None:
    """The flow at ``set_password`` is gone; the password Ann chose stays."""
    client = identity(**STEPS)
    create_user(None, email=ANN, proved=True)
    token = proved_flow(client)

    change_password(client)

    assert flows() == []
    password = {"new_password": NEW_PASSWORD}
    answer = step(client, "/auth/password-reset/password", token, password)
    assert (answer[0], answer[1]["code"]) == EXPIRED
    assert logs_in(client, ANN, CHOSEN)


def test_a_code_sent_before_a_password_change_stops_working(identity: Api) -> None:
    """The one-step reset with it is refused as a wrong code is."""
    client = identity(IDENTIFIERS=("email",))
    create_user(None, email=ANN, proved=True)
    client.post("/auth/password-reset", json={"identifier": ANN})
    code = mailed_code()

    change_password(client)

    assert reset_with(client, ANN, code) == 400
    assert logs_in(client, ANN, CHOSEN)


def test_a_flow_proved_before_an_address_change_ends(identity: Api) -> None:
    """The old address's reader proved it: once replaced, it sets nothing."""
    client = identity(**STEPS)
    create_user(None, email=ANN, proved=True)
    token = proved_flow(client)

    change_email(client)

    password = {"new_password": NEW_PASSWORD}
    answer = step(client, "/auth/password-reset/password", token, password)
    assert (answer[0], answer[1]["code"]) == EXPIRED
    assert logs_in(client, "new@example.com", PASSWORD)


def test_a_code_asked_by_username_ends_with_the_address(identity: Api) -> None:
    """It went to the old address, though its target is the username's."""
    client = identity(IDENTIFIERS=("username", "email"))
    create_user("ann", email=ANN, proved=True)
    client.post("/auth/password-reset", json={"identifier": "ann"})
    code = mailed_code()

    change_email(client, "ann")

    assert reset_with(client, "ann", code) == 400
    assert logs_in(client, "ann", PASSWORD)


def test_a_reset_ends_the_others_under_way(identity: Api) -> None:
    """A reset by one flow ends another one's, proved too."""
    client = identity(**STEPS)
    create_user(None, email=ANN, proved=True)
    first = proved_flow(client)
    second = proved_flow(client)

    password = {"new_password": NEW_PASSWORD}
    assert step(client, "/auth/password-reset/password", second, password)[0] == 200

    answer = step(client, "/auth/password-reset/password", first, password)
    assert (answer[0], answer[1]["code"]) == EXPIRED


def test_a_flow_kind_is_its_codes_purpose() -> None:
    """``end_password_resets`` finds flows by their codes' purpose."""
    assert RESET_FLOW == PASSWORD_RESET


def test_an_address_staff_replace_ends_the_resets(api: Api) -> None:
    """A code asked by username, and a proved flow, end with the staff change."""
    client = api()
    clerk = staff("clerk", "auth.change_user", "auth.view_user")
    alice = create_user("alice", email=ANN, proved=True)

    async def under_way() -> None:
        async with AuthUnitOfWork() as uow:
            await uow.verification_codes.issue(
                PASSWORD_RESET, target_of("alice"), user_id=alice
            )
            _, flow = new_flow(
                RESET_FLOW,
                SET_PASSWORD,
                target_of("alice"),
                expires_at=utc_now() + timedelta(minutes=10),
                now=utc_now(),
                identifier="alice",
            )
            await uow.step_flows.add(dataclasses.replace(flow, user_id=alice))
            await uow.commit()

    run_async(under_way())
    assert len(flows()) == 1

    changed = client.patch(
        f"{ADMIN}/users/{alice}",
        json={"fields": {"email": "ann@support.example"}},
        headers=clerk,
    )

    assert changed.status_code == 200, changed.json()
    assert rows(auth_codes) == []
    assert flows() == []


def test_a_password_staff_make_unusable_ends_the_resets(api: Api) -> None:
    """Staff turning password logins off leave no reset that turns them on."""
    client = api()
    clerk = staff("clerk", "auth.change_user", "auth.view_user")
    alice = create_user("alice", email=ANN, proved=True)

    async def under_way() -> None:
        async with AuthUnitOfWork() as uow:
            await uow.verification_codes.issue(
                PASSWORD_RESET, target_of("alice"), user_id=alice
            )
            _, flow = new_flow(
                RESET_FLOW,
                SET_PASSWORD,
                target_of("alice"),
                expires_at=utc_now() + timedelta(minutes=10),
                now=utc_now(),
                identifier="alice",
            )
            await uow.step_flows.add(dataclasses.replace(flow, user_id=alice))
            await uow.commit()

    run_async(under_way())
    assert len(flows()) == 1

    unusable = client.post(
        f"{ADMIN}/users/{alice}/password", json={"password": None}, headers=clerk
    )

    assert unusable.status_code == 204, unusable.json()
    assert rows(auth_codes) == []
    assert flows() == []


def test_a_code_sent_before_staff_make_the_password_unusable_stops(
    identity: Api,
) -> None:
    """The one-step reset with it is refused; no password logs in."""
    client = identity(IDENTIFIERS=("email",))
    ann = create_user(None, email=ANN, proved=True)
    client.post("/auth/password-reset", json={"identifier": ANN})
    code = mailed_code()

    async def turn_off() -> None:
        async with AuthUnitOfWork() as uow:
            user = await uow.users.find(UserId(ann))
            assert user is not None
            await uow.users.set_password(user, None)
            await uow.commit()

    run_async(turn_off())

    assert reset_with(client, ANN, code) == 400
    assert not logs_in(client, ANN, NEW_PASSWORD)
