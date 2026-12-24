"""Approvals over HTTP: who may submit, approve, reject, and cancel; and step-up.

The project guards postings over 1000 dollars (two approvers holding
``accounting.add_entry``) and making superusers (one approver holding
``auth.change_user``), and asks every approver for fresh proof, as a
step-up rule would (``APPROVE_RULE``: the sample ``Proof``).
"""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any, Final
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.requests import HTTPConnection

from domainkit.clock import freeze_time
from domainkit.contrib.accounting import AccountingUnitOfWork
from domainkit.contrib.approvals import (
    InvalidArguments,
    Policy,
    guard,
    requires_approval,
    submit_command,
)
from domainkit.contrib.approvals.rules import REFUSED_BY, MayApprove
from domainkit.contrib.auth import AuthUnitOfWork, StepUp
from domainkit.contrib.messaging.testing import drain
from domainkit.ddd import Command
from domainkit.http import get_asgi_application
from domainkit.http.access import AnonymousPrincipal, BasePermission, open_routes
from domainkit.management.base import run_async
from domainkit_tests.conftest import (
    ALPHA,
    AUTH,
    CONTENTTYPES,
    FAST_HASHER,
    MIDDLEWARE,
    Migrated,
    Shape,
)
from domainkit_tests.sample_approval_routes import Never, OnlyPending
from domainkit_tests.support.auth import bearer, create_user, grant
from domainkit_tests.test_accounting_api import open_books, sale
from domainkit_tests.test_approvals import FAST, acting_guarded
from domainkit_tests.test_auth_admin import join, make_group, token_for
from domainkit_tests.test_auth_stepup import enrol, now_code

ROUTES: Final = "domainkit_tests.sample_approval_routes"
APPROVALS_API: Final = Shape(
    "approvals_api",
    "approvals",
    {
        "INSTALLED_DOMAINS": [
            CONTENTTYPES,
            AUTH,
            "domainkit.contrib.messaging",
            "domainkit.contrib.audit",
            "domainkit.contrib.accounting",
            "domainkit.contrib.approvals",
            ALPHA,
        ],
        "ROOT_ROUTER": f"{ROUTES}.router",
        "MIDDLEWARE": ["domainkit.http.locale.LocaleMiddleware", *MIDDLEWARE[:-1]],
        "AUTH": {"PASSWORD_HASHERS": [FAST_HASHER], "SECURITY_NOTICES": False},
        "ERROR_FORMAT": "problem+json",
        "MESSAGING": FAST,
        "APPROVALS": {
            "ENTRY_THRESHOLDS": {"USD": "1000.00"},
            "SUPERUSER_APPROVALS": 1,
            "APPROVE_RULE": f"{ROUTES}.Proof",
        },
    },
)
API: Final = "/approvals/requests"
PROOF: Final = {"X-Proof": "fresh"}
CLERK: Final = (
    "accounting.view_account",
    "accounting.add_account",
    "accounting.view_entry",
    "accounting.add_entry",
    "accounting.view_period",
    "accounting.add_period",
    "approvals.view_approvalrequest",
    "approvals.add_approvalrequest",
)
type Headers = dict[str, str]


@pytest.fixture
def client(migrated: Migrated) -> Iterator[TestClient]:
    """The project's API, migrated, behind token authentication."""
    with migrated(APPROVALS_API), TestClient(get_asgi_application()) as test_client:
        yield test_client


APPROVERS_API: Final = Shape(
    "approvals_api_approvers",
    "approvals",
    {
        **APPROVALS_API.settings,
        "APPROVALS": {
            **APPROVALS_API.settings["APPROVALS"],
            "SUPERUSER_APPROVERS": "auth.change_user",
        },
    },
)
"""The same project, where holders of ``auth.change_user`` approve superusers."""


@pytest.fixture
def approvers_client(migrated: Migrated) -> Iterator[TestClient]:
    """The API of ``APPROVERS_API``, migrated, behind token authentication."""
    with migrated(APPROVERS_API), TestClient(get_asgi_application()) as test_client:
        yield test_client


def user(name: str, *permissions: str) -> Headers:
    """A user granted ``permissions``; headers that authenticate them."""
    create_user(name)
    grant(name, *permissions)
    return token_for(name)


def problem(response: Any, status: int, code: str) -> None:  # noqa: ANN401 - a response.
    """``response`` is the problem ``code`` with ``status``."""
    assert response.status_code == status, response.json()
    assert response.json()["code"] == code, response.json()


def submit(client: TestClient, headers: Headers, action: str, arguments: Any) -> Any:  # noqa: ANN401 - JSON.
    """Submit ``action`` with ``arguments``; the response."""
    return client.post(
        API, json={"action": action, "arguments": arguments}, headers=headers
    )


def decide(
    client: TestClient,
    request: dict[str, Any],
    headers: Headers,
    verdict: str = "approve",
    **body: Any,  # noqa: ANN401 - JSON.
) -> Any:  # noqa: ANN401 - a response.
    """Approve (with its fingerprint and fresh proof) or reject ``request``."""
    if verdict == "approve":
        body.setdefault("fingerprint", request["fingerprint"])
        headers = {**PROOF, **headers}
    return client.post(f"{API}/{request['id']}/{verdict}", json=body, headers=headers)


def test_every_route_needs_a_rule(client: TestClient) -> None:
    """No route of approvals is open."""
    assert [r for r in open_routes(client.app) if f" {API}" in r] == []  # type: ignore[arg-type]


def test_a_large_entry_waits_for_two_people_then_posts_once(client: TestClient) -> None:
    """Refused when posted; submitted; approved by two others, once each; posted.

    The same approver through another token is the same person: refused.
    The maker, though they may approve postings, never approves their own.
    """
    clerk = user("clerk", *CLERK)
    ann = user("ann", *CLERK)
    ann_again = token_for("ann")
    bob = user("bob", *CLERK)
    books = open_books(client, clerk)
    large = sale(books, "big", "5000.00")
    problem(
        client.post("/accounting/entries", json=large, headers=clerk),
        403,
        "approval_required",
    )

    made = submit(client, clerk, "accounting.post_entry", large)
    assert made.status_code == 201, made.json()
    request = made.json()
    assert made.headers["Location"].endswith(f"{API}/{request['id']}")
    assert (request["status"], request["required"], request["approvals"]) == (
        "pending",
        2,
        0,
    )
    listed = client.get(API, params={"status": "pending"}, headers=ann).json()
    assert [each["id"] for each in listed["items"]] == [request["id"]]

    problem(decide(client, request, clerk), 403, "maker_cannot_decide")
    first = decide(client, request, ann)
    assert first.status_code == 200, first.json()
    assert first.json()["approvals"] == 1
    problem(decide(client, request, ann_again), 409, "already_decided")
    problem(
        decide(client, request, bob, fingerprint="0" * 64), 409, "fingerprint_mismatch"
    )
    second = decide(client, request, bob)
    assert second.json()["status"] == "approved"
    assert [each["approver"] for each in second.json()["decisions"]] == [
        str(each) for each in (_id("ann"), _id("bob"))
    ]

    run_async(drain())
    done = client.get(f"{API}/{request['id']}", headers=ann).json()
    assert done["status"] == "executed"
    assert done["decided_at"] is not None
    assert done["executed_at"] is not None
    posted = client.get(
        "/accounting/entries", params={"reference": "big"}, headers=clerk
    )
    assert len(posted.json()["items"]) == 1


def _id(username: str) -> UUID:
    """The id of the user ``username``."""

    async def find() -> UUID:
        async with AuthUnitOfWork() as uow:
            found = await uow.users.get_by_natural_key(username)
            assert found is not None
            return found.id

    return run_async(find())


def test_approvers_are_the_policys_and_prove_themselves_again(
    client: TestClient,
) -> None:
    """Without the policy's permission, or without fresh proof, no approval."""
    clerk = user("clerk", *CLERK)
    viewer = user("viewer", "approvals.view_approvalrequest")
    ann = user("ann", *CLERK)
    books = open_books(client, clerk)
    request = submit(
        client, clerk, "accounting.post_entry", sale(books, "b", "5000.00")
    ).json()

    problem(decide(client, request, viewer), 403, "permission_denied")
    assert decide(client, request, viewer).json()["detail"] == (
        "You are not one of the approvers of this request."
    )
    stale = client.post(
        f"{API}/{request['id']}/approve",
        json={"fingerprint": request["fingerprint"]},
        headers=ann,
    )
    problem(stale, 403, "permission_denied")
    assert stale.json()["detail"] == "You cannot approve this request now."
    problem(
        decide(client, request, viewer, "reject", reason="No."),
        403,
        "permission_denied",
    )
    anonymous = client.post(
        f"{API}/{request['id']}/approve", json={"fingerprint": request["fingerprint"]}
    )
    assert anonymous.status_code == 401


def test_rejections_and_cancellations(client: TestClient) -> None:
    """One rejection ends it, with its reason; only the maker cancels."""
    clerk = user("clerk", *CLERK)
    ann = user("ann", *CLERK)
    books = open_books(client, clerk)
    first = submit(
        client, clerk, "accounting.post_entry", sale(books, "r", "5000.00")
    ).json()
    second = submit(
        client, clerk, "accounting.post_entry", sale(books, "c", "5000.00")
    ).json()

    rejected = decide(client, first, ann, "reject", reason="Not ours.")
    assert (rejected.json()["status"], rejected.json()["reason"]) == (
        "rejected",
        "Not ours.",
    )
    problem(decide(client, first, user("bob", *CLERK)), 409, "request_not_pending")
    assert decide(client, second, ann, "reject").status_code == 422
    problem(
        client.post(f"{API}/{second['id']}/cancel", json={}, headers=ann),
        403,
        "not_the_maker",
    )
    cancelled = client.post(
        f"{API}/{second['id']}/cancel", json={"reason": "Typo."}, headers=clerk
    )
    assert cancelled.json()["status"] == "cancelled"


def test_submissions_need_the_makers_permission_and_a_command(
    client: TestClient,
) -> None:
    """The guard's permission, a known action, arguments that make the command."""
    clerk = user("clerk", *CLERK)
    outsider = user("outsider", "approvals.add_approvalrequest")
    books = open_books(client, clerk)
    large = sale(books, "s", "5000.00")

    problem(
        submit(client, outsider, "accounting.post_entry", large),
        403,
        "permission_denied",
    )
    problem(submit(client, clerk, "tests.nothing", {}), 404, "unknown_action")
    problem(
        submit(client, clerk, "accounting.post_entry", {"source": 1}),
        422,
        "invalid_arguments",
    )
    problem(
        submit(client, clerk, "accounting.post_entry", sale(books, "s", "10.00")),
        422,
        "approval_not_needed",
    )
    assert (
        submit(client, user("nobody"), "accounting.post_entry", large).status_code
        == 403
    )


def test_a_policy_of_a_group_and_its_own_approve_rule(client: TestClient) -> None:
    """Members approve, others do not, nor scoped credentials; a policy's rule wins."""
    guard(
        "tests.act",
        acting_guarded,
        unit_of_work=AccountingUnitOfWork,
        policies=[
            Policy(
                "tests.never",
                group="treasurers",
                approve_rule=Never,
                when=lambda c: c.kind == "never",
            ),
            Policy("tests.pending", group="treasurers", approve_rule=OnlyPending()),
        ],
        domain="alpha",
    )
    maker = user(
        "maker", "approvals.add_approvalrequest", "approvals.view_approvalrequest"
    )
    make_group("treasurers")
    member = user("member", "approvals.view_approvalrequest")
    join("member", "treasurers")
    outsider = user(
        "outsider", "approvals.view_approvalrequest", "accounting.add_account"
    )
    scoped = _scoped("member", frozenset({"approvals.view_approvalrequest"}))

    request = submit(client, maker, "tests.act", {"kind": "vault"}).json()
    never = submit(client, maker, "tests.act", {"kind": "never"}).json()
    assert request["policy"] == "tests.pending"
    problem(decide(client, request, outsider), 403, "permission_denied")
    problem(decide(client, request, scoped), 403, "permission_denied")
    problem(decide(client, never, member), 403, "permission_denied")
    assert decide(client, request, member).json()["status"] == "approved"
    run_async(drain())
    assert (
        client.get(f"{API}/{request['id']}", headers=member).json()["status"]
        == "executed"
    )


def _scoped(username: str, scopes: frozenset[str]) -> Headers:
    """Headers with a token of ``username``'s limited to ``scopes``."""

    async def issue() -> str:
        async with AuthUnitOfWork() as uow:
            found = await uow.users.get_by_natural_key(username)
            assert found is not None
            raw = await uow.tokens.issue(
                found.id, ttl=None, name="scoped", scopes=scopes
            )
            await uow.commit()
        return raw

    return bearer(run_async(issue()))


def test_making_a_superuser_takes_an_approved_request(client: TestClient) -> None:
    """The admin API refuses it; a superuser's approved request does it."""
    root = user("root")
    run_async(_superuser("root"))
    other = user("other")
    run_async(_superuser("other"))
    target = create_user("target")

    problem(
        client.patch(
            f"/admin/auth/users/{target}", json={"is_superuser": True}, headers=root
        ),
        403,
        "approval_required",
    )
    problem(
        client.post(
            "/admin/auth/users",
            json={"username": "new", "is_superuser": True},
            headers=root,
        ),
        403,
        "approval_required",
    )
    request = submit(
        client, root, "auth.grant_superuser", {"user_id": str(target)}
    ).json()
    assert decide(client, request, other).json()["status"] == "approved"
    run_async(drain())

    async def is_superuser() -> bool:
        async with AuthUnitOfWork() as uow:
            return (await uow.users.get(target)).is_superuser  # type: ignore[arg-type]

    assert run_async(is_superuser())
    unmade = client.patch(
        f"/admin/auth/users/{target}", json={"is_superuser": False}, headers=root
    )
    assert unmade.status_code == 200, unmade.json()


def _is_superuser(user_id: UUID) -> bool:
    """Whether the user ``user_id`` is a superuser now."""

    async def read() -> bool:
        async with AuthUnitOfWork() as uow:
            return (await uow.users.get(user_id)).is_superuser  # type: ignore[arg-type]

    return run_async(read())


def test_a_lone_superusers_grant_waits_for_a_superuser_the_operator_makes(
    client: TestClient,
) -> None:
    """With one superuser no one may approve; ``createsuperuser`` is the way out.

    The maker never decides their own request, and a staff member who may
    change users is no superuser. ``manage.py createsuperuser`` makes one
    without approvals, who approves (user report P3).
    """
    import io

    from domainkit.management import call_command

    root = user("root")
    run_async(_superuser("root"))
    staff = user("staff", "auth.change_user", "approvals.view_approvalrequest")
    target = create_user("target")
    request = submit(
        client, root, "auth.grant_superuser", {"user_id": str(target)}
    ).json()

    problem(decide(client, request, root), 403, "maker_cannot_decide")
    problem(decide(client, request, staff), 403, "permission_denied")
    call_command(
        "createsuperuser", "--noinput", "--username", "ops", stdout=io.StringIO()
    )
    approved = decide(client, request, token_for("ops"))
    run_async(drain())

    assert approved.json()["status"] == "approved", approved.json()
    assert _is_superuser(target)


async def _superuser(username: str) -> None:
    """Make ``username`` a superuser, as a test may."""
    async with AuthUnitOfWork() as uow:
        found = await uow.users.get_by_natural_key(username)
        assert found is not None
        found.set_superuser(True)
        found.set_staff(True)  # type: ignore[attr-defined]
        await uow.commit()


def test_a_policy_asks_its_approvers_to_step_up(client: TestClient) -> None:
    """``approve_rule=StepUp(...)``: ``401 step_up_required`` until they step up."""
    with freeze_time("2027-01-04T10:00:00Z") as clock:
        guard(
            "tests.act",
            acting_guarded,
            unit_of_work=AccountingUnitOfWork,
            policies=[
                Policy(
                    "tests.stepped",
                    group="treasurers",
                    approve_rule=StepUp(max_age=timedelta(minutes=5)),
                )
            ],
            domain="alpha",
        )
        maker = user(
            "maker", "approvals.add_approvalrequest", "approvals.view_approvalrequest"
        )
        make_group("treasurers")
        member = user("member", "approvals.view_approvalrequest")
        join("member", "treasurers")
        secret = enrol(client, member, clock)
        request = submit(client, maker, "tests.act", {"kind": "vault"}).json()

        refused = decide(client, request, member)
        stepped = client.post(
            "/auth/step-up", json={"code": now_code(secret, clock)}, headers=member
        )
        approved = decide(client, request, member)

    problem(refused, 401, "step_up_required")
    assert refused.headers["WWW-Authenticate"].endswith('max_age="300"')
    assert stepped.status_code == 200, stepped.json()
    assert approved.json()["status"] == "approved"


@pytest.mark.anyio
async def test_an_approval_refused_by_no_rule_names_no_refusal() -> None:
    """Asked before any rule refused, ``MayApprove`` leaves the 403 as it is."""
    request = HTTPConnection({"type": "http", "headers": []})

    assert await MayApprove().refusal(request, AnonymousPrincipal()) is None


def test_a_grant_runs_only_while_its_maker_is_a_superuser(client: TestClient) -> None:
    """Approved, then its maker unmade: the run refuses it (``maker_not_allowed``).

    Neither a staff member who may change users, nor the user promoted,
    approves it: only superusers do.
    """
    from domainkit.contrib.approvals import GrantSuperuser, MakerNotAllowed
    from domainkit.contrib.approvals.builtin import grant_superuser
    from domainkit.contrib.approvals.guards import running

    root = user("root")
    run_async(_superuser("root"))
    other = user("other")
    run_async(_superuser("other"))
    staff = user("staff", "auth.change_user", "approvals.view_approvalrequest")
    target = create_user("target")
    request = submit(
        client, root, "auth.grant_superuser", {"user_id": str(target)}
    ).json()
    problem(decide(client, request, staff), 403, "permission_denied")
    assert decide(client, request, other).json()["status"] == "approved"

    async def unmake() -> None:
        async with AuthUnitOfWork() as uow:
            found = await uow.users.get_by_natural_key("root")
            assert found is not None
            found.set_superuser(False)
            await uow.commit()

    run_async(unmake())
    run_async(drain())
    done = client.get(f"{API}/{request['id']}", headers=other).json()
    assert (done["status"], done["reason"]) == ("failed", "maker_not_allowed")

    async def granted_as(maker: str | None) -> None:
        command = GrantSuperuser(user_id=target)
        with running(uuid4(), "auth.grant_superuser", command, maker):
            await grant_superuser(command, AuthUnitOfWork())

    for maker in (None, "not-an-id", str(uuid4())):
        with pytest.raises(
            MakerNotAllowed, match=r"^Only a superuser may make a superuser\.$"
        ):
            run_async(granted_as(maker))


@pytest.mark.anyio
async def test_an_approval_refused_by_a_rule_passes_on_its_refusal() -> None:
    """The rule that refused is asked, with the request and the principal."""

    class Named(BasePermission):
        async def refusal(self, request: HTTPConnection, user: Any) -> Exception:  # noqa: ANN401
            return LookupError(request, user)

    request = HTTPConnection({"type": "http", "headers": [], REFUSED_BY: Named()})
    principal = AnonymousPrincipal()

    refusal = await MayApprove().refusal(request, principal)

    assert isinstance(refusal, LookupError)
    assert refusal.args == (request, principal)


def test_with_superuser_approvers_a_superuser_may_give_their_own_account_the_say(
    approvers_client: TestClient,
) -> None:
    """What the docs warn of: a second account of the maker approves (user report P3).

    With ``SUPERUSER_APPROVERS`` set, whoever holds that permission
    approves, and a superuser gives any permission: to an account they
    control, too. The approval then proves two accounts, not two people.
    """
    client = approvers_client
    root = user("root")
    run_async(_superuser("root"))
    target = create_user("target")
    second = create_user("second")

    given = client.put(
        f"/admin/auth/users/{second}/permissions",
        json={"permissions": ["auth.change_user", "approvals.view_approvalrequest"]},
        headers=root,
    )
    request = submit(
        client, root, "auth.grant_superuser", {"user_id": str(target)}
    ).json()
    approved = decide(client, request, token_for("second"))
    run_async(drain())

    assert given.status_code == 200, given.json()
    assert approved.json()["status"] == "approved", approved.json()
    assert _is_superuser(target)


class Invite(Command):
    """A sample command whose actor is one of its fields."""

    email: str
    invited_by: str


async def _invite(command: Invite, uow: AccountingUnitOfWork) -> None:
    """Nothing to do: the tests look at what was submitted."""


invite = requires_approval("tests.invite")(_invite)
invite_quietly = requires_approval("tests.invite_quietly")(_invite)


def test_the_maker_is_who_acts_whatever_the_arguments_say(client: TestClient) -> None:
    """``maker_fields`` are the maker's: a maker cannot name another actor.

    ``http=False`` keeps a command off the submit route altogether, and a
    command the project submits must name its maker there too.
    """
    for action, http in (("tests.invite", True), ("tests.invite_quietly", False)):
        guard(
            action,
            invite if http else invite_quietly,
            unit_of_work=AccountingUnitOfWork,
            policies=[Policy("tests.invites", permission="accounting.add_account")],
            maker_fields=["invited_by"],
            http=http,
            domain="alpha",
        )
    maker_id = str(create_user("maker"))
    grant("maker", "approvals.add_approvalrequest", "approvals.view_approvalrequest")
    maker = token_for("maker")
    someone = str(uuid4())

    made = submit(
        client, maker, "tests.invite", {"email": "x@example.com", "invited_by": someone}
    )
    quiet = submit(
        client,
        maker,
        "tests.invite_quietly",
        {"email": "x@example.com", "invited_by": maker_id},
    )

    assert made.status_code == 201, made.json()
    assert made.json()["arguments"] == {
        "email": "x@example.com",
        "invited_by": maker_id,
    }
    problem(quiet, 404, "unknown_action")
    with pytest.raises(InvalidArguments, match="other than its maker"):
        run_async(
            submit_command(
                "tests.invite",
                Invite(email="x@example.com", invited_by=someone),
                maker=maker_id,
            )
        )


def test_maker_fields_must_be_fields_of_the_command() -> None:
    """A typo in ``maker_fields`` is refused when the guard is made."""
    from domainkit.exceptions import ImproperlyConfigured

    with pytest.raises(ImproperlyConfigured, match="maker_fields names inviter"):
        guard(
            "tests.invite",
            invite,
            unit_of_work=AccountingUnitOfWork,
            policies=[Policy("tests.invites", permission="accounting.add_account")],
            maker_fields=["inviter"],
            domain="alpha",
        )


def test_a_run_refuses_a_command_naming_another_actor_than_its_maker(
    client: TestClient,
) -> None:
    """The run asks again whose the command is, as the guard now says.

    A request submitted before its guard named ``invited_by`` the maker's
    field holds someone else there. Approved, it fails as it is run, with
    ``invalid_arguments``, and its service never runs (A28-TEST-02).
    """
    ran: list[Invite] = []

    async def remember(command: Invite, uow: AccountingUnitOfWork) -> None:
        ran.append(command)

    registered = guard(
        "tests.invite_late",
        requires_approval("tests.invite_late")(remember),
        unit_of_work=AccountingUnitOfWork,
        policies=[Policy("tests.invites", permission="accounting.add_account")],
        domain="alpha",
    )
    maker = user("maker", *CLERK)
    someone = str(uuid4())
    made = submit(
        client,
        maker,
        "tests.invite_late",
        {"email": "x@example.com", "invited_by": someone},
    )
    assert made.status_code == 201, made.json()
    # The project names the actor's field in a later release: the run reads
    # the guard of the code that runs it. Guards are frozen; this one is the
    # test's own.
    object.__setattr__(registered, "maker_fields", ("invited_by",))
    approver = user("approver", *CLERK)
    assert decide(client, made.json(), approver).json()["status"] == "approved"

    run_async(drain())

    done = client.get(f"{API}/{made.json()['id']}", headers=approver).json()
    assert (done["status"], done["reason"]) == ("failed", "invalid_arguments")
    assert ran == []
