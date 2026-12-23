"""Why a phone is not asked, and how staff see and lift it (user report A29).

``409 phone_unavailable`` said neither which of its four reasons held nor
until when, and staff had no way to see a user's requests or lift a
report's hold but a console and SQL.
"""

import io
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from domainkit import clock
from domainkit.contrib.ciba import (
    PhoneUnavailable,
    lift_report,
    phone_status,
)
from domainkit.ddd import NotFound
from domainkit.management import call_command
from domainkit.management.base import CommandError, run_async
from domainkit_tests.support.auth import audited, create_user
from domainkit_tests.test_ciba import PHONE, App, Phone, app, sign_in_pushes
from domainkit_tests.test_ciba_authorizations import Session, acting, code_of, later
from domainkit_tests.test_ciba_cancel import cancel

__all__ = ["acting", "app"]  # The fixtures the tests take.


def at(response: Any) -> datetime:  # noqa: ANN401 - a response.
    """The ``retry_at`` a refusal names."""
    return datetime.fromisoformat(response.json()["retry_at"])


def test_an_unbound_user_is_told_to_bind_a_phone(app: App) -> None:
    """``unbound``, with no time: it never passes by itself.

    Over HTTP: ``test_ciba_step_up``.
    """
    app()
    bob = create_user("bob")

    status = run_async(phone_status(bob))

    assert status.bound_devices == 0
    assert status.hold is not None
    assert (status.hold.reason, status.hold.until) == ("unbound", None)
    assert status.recent == ()


def test_a_report_says_until_when_and_staff_lift_it(acting: App) -> None:
    """``reported``, until the cooldown passes; lifted, the phone is asked again.

    The production case: a staff member tapped "Not me" on their own
    request, and every act answered 409 for the cooldown.
    """
    phone = Phone(acting(PHONE))
    web = acting(REPORT_COOLDOWN=timedelta(hours=1))
    session = Session(web)
    asked = session.asked()
    session.ask_phone(asked["id"])
    reported_at = clock.now()
    pushed = sign_in_pushes()[-1]["data"]["request_id"]
    assert phone.deny(pushed, report=True).status_code == 204

    with later(60):
        refused = session.ask_phone(asked["id"])
        status = run_async(phone_status(phone.user_id))
    lifted = run_async(lift_report(phone.user_id, reason="tapped by mistake"))
    again = session.ask_phone(asked["id"])
    status_after = run_async(phone_status(phone.user_id))

    assert code_of(refused) == (409, "phone_unavailable")
    assert refused.json()["reason"] == "reported"
    until = at(refused)
    assert abs(until - (reported_at + timedelta(hours=1))) < timedelta(seconds=2)
    assert 3530 <= int(refused.headers["retry-after"]) <= 3541
    assert status.hold is not None
    assert status.hold.reason == "reported"
    assert status.reported_at is not None
    assert [each.reported for each in status.recent][:1] == [True]
    assert lifted == 1
    assert again.status_code == 200, again.json()
    assert status_after.reported_at is None
    assert status_after.recent[1].state == "denied"  # The denial stays.
    (record,) = audited("ciba.report_lifted")
    assert record["details"]["reason"] == "tapped by mistake"
    assert record["details"]["lifted"] == 1
    assert run_async(lift_report(phone.user_id, reason="again")) == 0
    assert len(audited("ciba.report_lifted")) == 1  # Nothing lifted: nothing recorded.


def test_waiting_requests_say_when_the_first_runs_out(app: App) -> None:
    """``pending``: ``MAX_PENDING`` pushes wait; the first expires at ``retry_at``."""
    from domainkit_tests.test_ciba import start_push as push_from

    web = app()
    phone = Phone(app(PHONE))
    for _ in range(3):
        push_from(web)

    status = run_async(phone_status(phone.user_id))

    assert len(sign_in_pushes()) == 3
    assert status.hold is not None
    assert status.hold.reason == "pending"
    assert status.live_pushes == status.max_pending == 3
    assert status.hold.until == min(each.expires_at for each in status.recent)


def test_asks_left_unanswered_say_when_one_more_is_let_in(acting: App) -> None:
    """``unanswered``: twice ``MAX_PENDING`` asks within ``REQUEST_TTL``."""
    Phone(acting(PHONE))
    web = acting()
    session = Session(web)
    asked = session.asked()
    first = clock.now()
    for step in range(6):
        with later(step):
            started = session.ask_phone(asked["id"])
            cancel(
                web, started.json()["request"], "authorizations/cancel", session.headers
            )

    with later(10):
        refused = session.ask_phone(asked["id"])

    assert refused.json()["reason"] == "unanswered"
    assert abs(at(refused) - (first + timedelta(seconds=120))) < timedelta(seconds=2)
    with clock.freeze_time(at(refused) + timedelta(seconds=1)):
        assert session.ask_phone(asked["id"]).status_code == 200


def test_the_command_shows_the_phone_and_lifts_a_report(acting: App) -> None:
    """``ciba phone`` and ``ciba liftreport``, recorded as the operator's."""
    phone = Phone(acting(PHONE))
    web = acting()
    session = Session(web)
    session.ask_phone(session.asked()["id"])
    phone.deny(sign_in_pushes()[-1]["data"]["request_id"], report=True)

    shown = io.StringIO()
    call_command("ciba", "phone", str(phone.user_id), stdout=shown)
    lifted = io.StringIO()
    call_command(
        "ciba",
        "liftreport",
        str(phone.user_id),
        "--reason",
        "support case 1",
        "--operator",
        "ops@example.com",
        stdout=lifted,
    )

    assert shown.getvalue().startswith("Cannot be asked: reported, until ")
    assert "Bound devices: 1" in shown.getvalue()
    assert "  reported" in shown.getvalue()
    assert lifted.getvalue() == f"Lifted 1 report(s) of {phone.user_id}.\n"
    (operator,) = audited("operator.ciba.liftreport")
    assert operator["details"]["lifted"] == 1
    with pytest.raises(CommandError, match="Say why"):
        call_command(
            "ciba",
            "liftreport",
            str(phone.user_id),
            "--reason",
            " ",
            "--operator",
            "ops@example.com",
            stdout=io.StringIO(),
        )


def test_an_unknown_user_has_no_phone_status(app: App) -> None:
    """``NotFound``, for the service and the command alike."""
    from uuid import uuid4

    app()
    nobody = uuid4()
    with pytest.raises(NotFound):
        run_async(phone_status(nobody))
    with pytest.raises(CommandError, match="No user has id"):
        call_command("ciba", "phone", str(nobody), stdout=io.StringIO())
    with pytest.raises(CommandError, match="No user has id"):
        call_command(
            "ciba",
            "liftreport",
            str(nobody),
            "--reason",
            "support case 2",
            "--operator",
            "ops@example.com",
            stdout=io.StringIO(),
        )


def test_no_cooldown_holds_nothing_back_after_a_report(acting: App) -> None:
    """``REPORT_COOLDOWN`` of zero: a report never holds the pushes back."""
    phone = Phone(acting(PHONE))
    web = acting(REPORT_COOLDOWN=timedelta(0))
    session = Session(web)
    session.ask_phone(session.asked()["id"])
    phone.deny(sign_in_pushes()[-1]["data"]["request_id"], report=True)

    status = run_async(phone_status(phone.user_id))

    assert status.bound_devices == 1
    assert status.hold is None


def test_the_refusal_carries_nothing_without_a_reason() -> None:
    """Raised as before 2.16, it says what it said."""
    plain = PhoneUnavailable()
    assert dict(plain.extensions()) == {}
    assert not plain.headers
    told = PhoneUnavailable("pending")
    assert dict(told.extensions()) == {"reason": "pending"}
    assert not told.headers
    until = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    dated = PhoneUnavailable("reported", retry_at=until)
    assert dict(dated.extensions()) == {
        "reason": "reported",
        "retry_at": until.isoformat(),
    }
    assert not dated.headers  # No ``now``: no ``Retry-After`` to count.
