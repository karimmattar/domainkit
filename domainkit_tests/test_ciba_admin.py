"""Staff see why a phone is not asked, and lift a report, over REST (user report A29).

2.16 gave support ``phone_status`` and ``lift_report``, and their
commands, but no route: a dashboard could neither show why a user's phone
was not asked nor lift a report made by mistake, outside a shell and
outside the act every staff change is. ``domainkit.contrib.ciba.admin``
serves both (since 3.2); the lift is a change of the admin API, an act
under ``AUTH.ADMIN_ACTION`` as ending a user's sessions is.
"""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any, Final

import pytest
from fastapi.testclient import TestClient

from domainkit.clock import FrozenClock, freeze_time
from domainkit.conf import override_settings
from domainkit.contrib.ciba import phone_status
from domainkit.ddd import fingerprint
from domainkit.management.base import run_async
from domainkit_tests.conftest import ExitStackClients, Migrated
from domainkit_tests.support.auth import audited, create_user, grant
from domainkit_tests.test_admin_actions import row
from domainkit_tests.test_auth_admin import token_for
from domainkit_tests.test_auth_stepup import enrol, now_code
from domainkit_tests.test_ciba import (
    CIBA,
    LAPTOP,
    PHONE,
    SITE,
    Phone,
    sign_in_pushes,
    start_push,
)

ROUTES: Final = "domainkit_tests.sample_ciba_admin_routes.router"
ADMIN: Final = "/admin/ciba"
START: Final = "2027-01-04T10:00:00Z"
type Headers = dict[str, str]


@pytest.fixture
def frozen() -> Iterator[FrozenClock]:
    """The clock, frozen: an authenticator's codes, and the report's cooldown."""
    with freeze_time(START) as clock:
        yield clock


@pytest.fixture
def clients(migrated: Migrated, frozen: FrozenClock) -> Iterator[Any]:
    """``clients(address, **AUTH)``: the project with both admin APIs mounted."""
    auth = CIBA.settings["AUTH"]
    with (
        migrated(CIBA),
        override_settings(
            ROOT_ROUTER=ROUTES, CIBA={"REPORT_COOLDOWN": timedelta(hours=1)}
        ),
        ExitStackClients() as made,
    ):

        def make(address: tuple[str, int] = LAPTOP, **options: Any) -> TestClient:  # noqa: ANN401
            if options:
                made.enter(override_settings(AUTH={**auth, **options}))
            client = made.client(address)
            return TestClient(client.app, base_url=SITE, client=address)

        yield make


def reported(clients: Any) -> tuple[TestClient, Phone]:  # noqa: ANN401 - the fixture.
    """A web client, and alice's phone, which reported a sign-in: pushes held back."""
    web = clients()
    phone = Phone(clients(PHONE))
    start_push(web)
    pushed = sign_in_pushes()[-1]["data"]["request_id"]
    assert phone.deny(pushed, report=True).status_code == 204
    return web, phone


def staff(name: str, *permissions: str) -> Headers:
    """A staff member's headers, holding ``permissions``."""
    create_user(name, is_staff=True)
    grant(name, *permissions)
    return token_for(name)


def test_staff_see_why_a_phone_is_not_asked(clients: Any) -> None:  # noqa: ANN401
    """The hold, its counts, and the last requests: no address, agent, or code."""
    web, phone = reported(clients)
    viewer = staff("viewer", "auth.view_user")

    seen = web.get(f"{ADMIN}/users/{phone.user_id}/phone", headers=viewer)

    assert seen.status_code == 200, seen.json()
    assert seen.headers["Cache-Control"] == "no-store"
    body = seen.json()
    assert body["user_id"] == str(phone.user_id)
    assert body["bound_devices"] == 1
    assert body["hold"]["reason"] == "reported"
    assert body["hold"]["until"] is not None
    assert body["reported_at"] is not None
    (last,) = body["recent"]
    assert (last["state"], last["reported"], last["kind"]) == (
        "denied",
        True,
        "sign_in",
    )
    assert set(last) == {
        "id",
        "kind",
        "channel",
        "state",
        "reported",
        "created_at",
        "expires_at",
    }


def test_only_staff_who_may_see_users_see_a_phone(clients: Any) -> None:  # noqa: ANN401
    """Without ``view_user``, 403; no such user, 404; not signed in, 401."""
    web, phone = reported(clients)
    clerk = staff("clerk")
    viewer = staff("viewer", "auth.view_user")
    path = f"{ADMIN}/users/{phone.user_id}/phone"

    assert web.get(path).status_code == 401
    assert web.get(path, headers=clerk).status_code == 403
    nobody = web.get(f"{ADMIN}/users/{viewer_id()}/phone", headers=viewer)
    assert (nobody.status_code, nobody.json()["code"]) == (404, "user_not_found")


def viewer_id() -> str:
    """An id no user has."""
    return "00000000-0000-4000-8000-000000000000"


def test_staff_lift_a_report_and_the_phone_is_asked_again(clients: Any) -> None:  # noqa: ANN401
    """Lifted, audited with the reason, as the staff member's; again, nothing."""
    web, phone = reported(clients)
    support = staff("support", "auth.view_user", "auth.change_user")
    path = f"{ADMIN}/users/{phone.user_id}/phone/lift-report"

    lifted = web.post(path, json={"reason": "tapped by mistake"}, headers=support)
    again = web.post(path, json={"reason": "again"}, headers=support)
    status = run_async(phone_status(phone.user_id))

    assert lifted.status_code == 200, lifted.json()
    assert lifted.json() == {"lifted": 1}
    assert again.json() == {"lifted": 0}
    assert status.hold is None
    assert status.recent[0].state == "denied"  # The denial stays.
    (record,) = audited("ciba.report_lifted")
    assert record["details"]["reason"] == "tapped by mistake"
    assert record["details"]["lifted"] == 1
    seen = web.get(f"{ADMIN}/users/{phone.user_id}/phone", headers=support)
    assert seen.json()["hold"] is None
    start_push(web)  # The phone is asked again.
    assert len(sign_in_pushes()) == 2


def test_without_a_cooldown_there_is_nothing_to_lift(clients: Any) -> None:  # noqa: ANN401
    """``REPORT_COOLDOWN`` 0: a report holds nothing back, and none is lifted."""
    web, phone = reported(clients)
    support = staff("support", "auth.change_user")

    with override_settings(CIBA={"REPORT_COOLDOWN": timedelta(0)}):
        lifted = web.post(
            f"{ADMIN}/users/{phone.user_id}/phone/lift-report",
            json={"reason": "tapped by mistake"},
            headers=support,
        )

    assert lifted.json() == {"lifted": 0}
    assert audited("ciba.report_lifted") == []


def test_only_staff_who_may_change_the_user_lift_a_report(clients: Any) -> None:  # noqa: ANN401
    """Without ``change_user``, or for a user who holds more, 403; blank, 422."""
    web, phone = reported(clients)
    viewer = staff("viewer", "auth.view_user")
    support = staff("support", "auth.change_user")
    boss = create_user("boss", is_superuser=True)
    path = f"{ADMIN}/users/{{}}/phone/lift-report"
    body = {"reason": "tapped by mistake"}

    assert web.post(path.format(phone.user_id), json=body).status_code == 401
    assert (
        web.post(path.format(phone.user_id), json=body, headers=viewer).status_code
        == 403
    )
    superior = web.post(path.format(boss), json=body, headers=support)
    blank = web.post(path.format(phone.user_id), json={"reason": "  "}, headers=support)
    nobody = web.post(path.format(viewer_id()), json=body, headers=support)

    assert superior.status_code == 403
    assert (blank.status_code, blank.json()["code"]) == (422, "validation_error")
    assert (nobody.status_code, nobody.json()["code"]) == (404, "user_not_found")
    assert audited("ciba.report_lifted") == []
    assert run_async(phone_status(phone.user_id)).hold is not None


def test_the_twin_is_not_there_while_no_change_is_an_act(clients: Any) -> None:  # noqa: ANN401
    """``ADMIN_ACTION`` off (the default): the lift asks no authorization."""
    web, phone = reported(clients)
    support = staff("support", "auth.change_user")

    asked = web.post(
        f"{ADMIN}/users/{phone.user_id}/phone/lift-report/authorization",
        json={"reason": "tapped by mistake"},
        headers=support,
    )

    assert asked.status_code == 404


def test_with_admin_action_the_lift_is_an_act(
    clients: Any,  # noqa: ANN401
    frozen: FrozenClock,
) -> None:
    """Asked, shown with its reason, confirmed, and spent with the lift, once."""
    _, phone = reported(clients)
    acting = clients(ADMIN_ACTION=True)
    headers = staff("ann", "auth.change_user")
    secret = enrol(acting, headers, frozen)

    def confirm(authorization_id: str) -> str:
        confirmed = acting.post(
            f"/auth/authorizations/{authorization_id}/confirm",
            json={"code": now_code(secret, frozen)},
            headers=headers,
        )
        assert confirmed.status_code == 200, confirmed.json()
        return str(confirmed.json()["authorization"])

    path = f"/users/{phone.user_id}/phone/lift-report"
    body = {"reason": "tapped by mistake"}

    unasked = acting.post(ADMIN + path, json=body, headers=headers)
    asked = acting.post(f"{ADMIN}{path}/authorization", json=body, headers=headers)
    authorization = confirm(asked.json()["id"])
    other = acting.post(
        ADMIN + path,
        json={"reason": "another reason"},
        headers={**headers, "Action-Authorization": authorization},
    )
    held = run_async(phone_status(phone.user_id)).hold
    asked = acting.post(f"{ADMIN}{path}/authorization", json=body, headers=headers)
    authorization = confirm(asked.json()["id"])
    lifted = acting.post(
        ADMIN + path,
        json=body,
        headers={**headers, "Action-Authorization": authorization},
    )

    assert unasked.status_code == 401, unasked.json()
    assert asked.status_code == 201, asked.json()
    assert asked.json()["shown"]["title"] == "Lift a report from a user's phone"
    details = {
        each["label"]: each["value"] for each in asked.json()["shown"]["details"]
    }
    assert details["User"].startswith("alice (")
    assert details["Reason"] == "tapped by mistake"
    assert other.status_code == 403, other.json()  # Another reason: another act.
    assert held is not None  # Nothing lifted.
    assert lifted.json() == {"lifted": 1}
    stored = row(authorization)
    assert stored["subject"] == f"auth.user:{phone.user_id}"
    assert stored["consumed_at"] is not None
    assert stored["digest"] == fingerprint(
        "auth.admin_change",
        {
            "kind": "lift_report",
            "user_id": str(phone.user_id),
            "group_id": None,
            "name": None,
            "values": {"reason": "tapped by mistake"},
            "added": [],
            "removed": [],
            "password": None,
        },
    )
