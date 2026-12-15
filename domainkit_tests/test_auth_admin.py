"""The admin API: staff manage users, groups, and permissions over REST."""

import asyncio
import io
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine

from domainkit import setup
from domainkit.apps import registry
from domainkit.conf import override_settings
from domainkit.contrib.audit import pseudonym_of
from domainkit.contrib.auth import (
    AbstractBaseUser,
    AnyUser,
    AuthUnitOfWork,
    BaseBackend,
    Group,
    Permission,
    User,
    UserId,
    admin,
    get_user_model,
)
from domainkit.contrib.auth.backends import ObjectGrant
from domainkit.contrib.auth.tables import mfa_devices, recovery_codes
from domainkit.db import connections
from domainkit.ddd import PermissionDenied, SoftDeletable
from domainkit.http import ErrorResponse, encode_cursor, get_asgi_application
from domainkit.http.routers import route_names, select_routes
from domainkit.management import call_command
from domainkit.management.base import run_async
from domainkit_tests.conftest import (
    ALPHA,
    API,
    AUTH,
    CONTENTTYPES,
    FAST_HASHER,
    MIDDLEWARE,
    SHOP,
    Api,
    Migrated,
    UseAuth,
    domain_warnings,
)
from domainkit_tests.engine_events import watching
from domainkit_tests.support.auth import (
    PASSWORD,
    audited,
    bearer,
    create_user,
    grant,
    login,
    stored_tokens,
)
from domainkit_tests.test_auth_access import request, user

ADMIN = "/admin/auth"
NEW_PASSWORD = "Zq8!wL-d4#Kp7v"
ADMIN_PERMISSIONS = (
    "auth.view_user",
    "auth.add_user",
    "auth.change_user",
    "auth.delete_user",
    "auth.view_group",
    "auth.add_group",
    "auth.change_group",
    "auth.delete_group",
    "auth.view_permission",
)
LACK_DELETE = "you lack shop.delete_product."

type Headers = dict[str, str]


def token_for(username: str) -> Headers:
    """Headers that authenticate ``username``, without logging in."""

    async def issue() -> str:
        async with AuthUnitOfWork() as uow:
            user = await uow.users.get_by_natural_key(username)
            assert user is not None
            raw = await uow.tokens.issue(user.id, ttl=None, name="test")
            await uow.commit()
        return raw

    return bearer(run_async(issue()))


def staff(
    username: str,
    *permissions: str,
    is_staff: bool | None = True,
    **fields: Any,  # noqa: ANN401 - user fields.
) -> Headers:
    """A staff user with ``permissions``; their headers.

    ``is_staff=None`` leaves the flag out, for models without one.
    """
    if is_staff is not None:
        fields["is_staff"] = is_staff
    create_user(username, **fields)
    grant(username, *permissions)
    return token_for(username)


def make_group(name: str, *permissions: str) -> UUID:
    """Store a group with ``permissions``; return its id."""

    async def create() -> UUID:
        async with AuthUnitOfWork() as uow:
            group = await uow.groups.create(name)
            group.grant(*await uow.permissions.get_many(permissions))
            await uow.commit()
        return group.id

    return run_async(create())


def join(username: str, *groups: str) -> None:
    """Put ``username`` in ``groups``."""

    async def add() -> None:
        async with AuthUnitOfWork() as uow:
            user = await uow.users.get_by_natural_key(username)
            assert user is not None
            for group in await uow.groups.get_many_by_name(groups):
                user.join(group)
            await uow.commit()

    run_async(add())


def error(response: Any, status: int) -> tuple[str, str]:  # noqa: ANN401 - a response.
    """The ``code`` and ``detail`` of an error response with ``status``."""
    assert response.status_code == status, response.json()
    body = response.json()
    return body["code"], body["detail"]


def details(action: str) -> list[dict[str, Any]]:
    """The details of every audited ``action``, oldest first."""
    return [row["details"] for row in audited(action)]


def test_every_endpoint_needs_staff_and_its_model_permission(api: Api) -> None:
    """``is_staff`` (or a superuser) and the action's model permission."""
    client = api()
    target = str(create_user("target"))
    crew = str(make_group("crew"))
    endpoints: list[tuple[str, str, str, dict[str, Any] | None, int]] = [
        ("GET", "/users", "auth.view_user", None, 200),
        ("POST", "/users", "auth.add_user", {"username": "made"}, 201),
        ("GET", f"/users/{target}", "auth.view_user", None, 200),
        ("PATCH", f"/users/{target}", "auth.change_user", {}, 200),
        (
            "POST",
            f"/users/{target}/password",
            "auth.change_user",
            {"password": None},
            204,
        ),
        ("POST", f"/users/{target}/logout", "auth.change_user", None, 204),
        ("PUT", f"/users/{target}/groups", "auth.change_user", {"groups": []}, 200),
        (
            "PUT",
            f"/users/{target}/permissions",
            "auth.change_user",
            {"permissions": []},
            200,
        ),
        ("GET", "/groups", "auth.view_group", None, 200),
        ("POST", "/groups", "auth.add_group", {"name": "made"}, 201),
        ("GET", f"/groups/{crew}", "auth.view_group", None, 200),
        ("PATCH", f"/groups/{crew}", "auth.change_group", {"name": "crew"}, 200),
        (
            "PUT",
            f"/groups/{crew}/permissions",
            "auth.change_group",
            {"permissions": []},
            200,
        ),
        ("GET", "/permissions", "auth.view_permission", None, 200),
        ("DELETE", f"/groups/{crew}", "auth.delete_group", None, 204),
        ("DELETE", f"/users/{target}", "auth.delete_user", None, 204),
    ]
    plain = staff("plain", *ADMIN_PERMISSIONS, is_staff=False)
    for number, (method, path, permission, body, success) in enumerate(endpoints):
        others = [each for each in ADMIN_PERMISSIONS if each != permission]
        lacking = staff(f"lacking{number}", *others)
        allowed = staff(f"allowed{number}", permission)
        url = ADMIN + path

        statuses = [
            client.request(method, url, json=body, headers=headers).status_code
            for headers in (None, plain, lacking, allowed)
        ]
        assert statuses == [401, 403, 403, success], (method, path)

    refused = client.get(f"{ADMIN}/users", headers=plain)
    assert error(refused, 403)[0] == "permission_denied"
    root = staff("root", is_staff=False, is_superuser=True)
    assert client.get(f"{ADMIN}/users", headers=root).status_code == 200


def test_users_are_listed_by_username_in_pages(api: Api) -> None:
    """Keyset pages of at most ``limit`` users, and a cursor to go on."""
    client = api()
    headers = staff("admin", "auth.view_user")
    for name in ("carol", "bob", "erin", "dave"):
        create_user(name, email=f"{name}@example.com")
    url = f"{ADMIN}/users"

    first = client.get(url, params={"limit": 3}, headers=headers).json()
    assert [user["username"] for user in first["items"]] == ["admin", "bob", "carol"]
    bob = first["items"][1]
    assert set(bob) == {
        "id",
        "username",
        "is_active",
        "is_staff",
        "is_superuser",
        "last_login",
        "groups",
        "permissions",
        "fields",
    }
    assert bob["fields"].pop("date_joined")
    assert bob["fields"] == {
        "email": "bob@example.com",
        "email_verified": False,
        "mobile_number": None,
        "mobile_number_verified": False,
        "first_name": "",
        "last_name": "",
    }
    assert (bob["is_active"], bob["is_staff"], bob["is_superuser"]) == (
        True,
        False,
        False,
    )
    assert first["items"][0]["permissions"] == ["auth.view_user"]
    assert (bob["last_login"], first["items"][2]["last_login"]) == (None, None)
    login(client, "bob")
    bob_again = client.get(f"{url}/{bob['id']}", headers=headers).json()
    assert bob_again["last_login"] is not None
    second = client.get(
        url, params={"limit": 3, "cursor": first["next_cursor"]}, headers=headers
    ).json()
    assert [user["username"] for user in second["items"]] == ["dave", "erin"]
    assert second["next_cursor"] is None
    exact = client.get(url, params={"limit": 5}, headers=headers).json()
    assert len(exact["items"]) == 5
    assert exact["next_cursor"] is None
    default = client.get(url, headers=headers).json()
    assert len(default["items"]) == 5

    for params in ({"limit": 0}, {"limit": 201}, {"cursor": "?"}):
        assert client.get(url, params=params, headers=headers).status_code == 422
    assert client.get(url, params={"limit": 200}, headers=headers).status_code == 200
    for cursor in (encode_cursor(["bob", "carol"]), encode_cursor([])):
        refused = client.get(url, params={"cursor": cursor}, headers=headers)
        assert error(refused, 422)[0] == "invalid_cursor"


def test_users_are_found_by_part_of_their_name(api: Api) -> None:
    """``search`` ignores case, and matches ``_`` literally."""
    client = api()
    headers = staff("admin", "auth.view_user")
    for name in ("Dan_X", "danax", "bob"):
        create_user(name)

    def found(search: str) -> set[str]:
        response = client.get(
            f"{ADMIN}/users", params={"search": search}, headers=headers
        )
        return {user["username"] for user in response.json()["items"]}

    assert found("AN_") == {"Dan_X"}
    assert found("DAN") == {"Dan_X", "danax"}
    assert found("") == {"Dan_X", "danax", "bob", "admin"}
    assert found("zz") == set()


def test_users_known_by_an_address_or_a_number_are_found_and_listed(
    api: Api,
) -> None:
    """Since 1.8 a user may have no username (``AUTH.IDENTIFIERS``).

    ``search`` matches the email address and the mobile number too, the
    number however it is written; users are listed by the first
    identifier, and every one is reached through the pages, those whose
    value is missing included.
    """
    client = api(IDENTIFIERS=("email", "mobile_number"))
    headers = staff("admin", "auth.view_user", email="admin@example.com")
    create_user(None, email="nina.ali@example.com")
    create_user(None, email="omar@example.org")
    create_user(None, mobile_number="+201001234567")
    create_user("zed", email="zed@example.com")
    url = f"{ADMIN}/users"

    def found(search: str) -> set[str]:
        response = client.get(url, params={"search": search}, headers=headers)
        return {user["username"] for user in response.json()["items"]}

    def every(limit: int) -> list[str]:
        names: list[str] = []
        params: dict[str, Any] = {"limit": limit}
        while True:
            page = client.get(url, params=params, headers=headers).json()
            names += [user["username"] for user in page["items"]]
            if page["next_cursor"] is None:
                return names
            params["cursor"] = page["next_cursor"]

    assert found("NINA") == {"nina.ali@example.com"}
    assert found("example.org") == {"omar@example.org"}
    assert found("1001234") == {"+201001234567"}
    assert found("+20 100 123 4567") == {"+201001234567"}
    assert found("zed") == {"zed"}
    assert found("ghost") == set()
    assert every(2) == [
        "+201001234567",
        "admin",
        "nina.ali@example.com",
        "omar@example.org",
        "zed",
    ]
    api(IDENTIFIERS=("mobile_number", "email"))
    by_number = every(2)
    assert by_number[0] == "+201001234567"
    assert sorted(by_number) == sorted(every(5))
    assert len(set(by_number)) == 5


def test_staff_find_users_by_the_fields_staff_fields_names(api: Api) -> None:
    """``AUTH.STAFF_FIELDS``: searched, and given as ``identifiers``.

    User report A27.

    A project that logs in by number found no one by their address, which
    support is often given, and ``/users/names`` gave the number alone.
    """
    client = api(IDENTIFIERS=("mobile_number",))
    headers = staff("admin", "auth.view_user", mobile_number="+201000000001")
    create_user(None, mobile_number="+201001234567", email="nina@example.com")
    url = f"{ADMIN}/users"

    def found(search: str) -> list[Any]:
        response = client.get(
            f"{url}/names", params={"search": search}, headers=headers
        )
        assert response.status_code == 200, response.text
        return [each["identifiers"] for each in response.json()["items"]]

    assert found("nina") == []
    assert found("1001234") == [{"mobile_number": "+201001234567"}]

    client = api(
        IDENTIFIERS=("mobile_number",), STAFF_FIELDS=("mobile_number", "email")
    )
    assert found("NINA") == [
        {"mobile_number": "+201001234567", "email": "nina@example.com"}
    ]
    assert found("+20 100 123 4567") == found("nina")
    listed = client.get(url, params={"search": "nina"}, headers=headers).json()
    assert [each["username"] for each in listed["items"]] == ["+201001234567"]


def test_encrypted_identifiers_are_searched_by_whole_value_or_not_at_all(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A blind index finds the whole value; no index, no search; never a 500.

    The users are listed by the first identifier that is not encrypted, as
    an encrypted column cannot be ordered, else by the username.
    """
    from sqlalchemy import Column, MetaData, String, Table

    from domainkit.contrib.auth import admin
    from domainkit.contrib.auth.repositories import accounts, user_search
    from domainkit.db.encrypted import EncryptedType
    from domainkit.ddd import F

    def users(**kinds: Any) -> Table:  # noqa: ANN401 - column types.
        names = ("username", "email", "mobile_number")
        return Table(
            "users",
            MetaData(),
            *(Column(name, kinds.get(name, String())) for name in names),
        )

    def use(table: Table) -> None:
        monkeypatch.setattr(accounts, "get_user_table", lambda: table)
        monkeypatch.setattr(admin, "get_user_table", lambda: table)

    indexed = EncryptedType(subject="id", blind_index="email_index")
    sealed = EncryptedType(subject="id")
    api(IDENTIFIERS=("email", "mobile_number"))
    use(users(email=indexed, mobile_number=sealed))
    assert user_search(User, "Nina@x.org") == (
        F("username").icontains("Nina@x.org") | (F("email") == "Nina@x.org")
    )
    assert admin._ordered_by(User) == "username"
    use(users(email=indexed))
    assert user_search(User, "+20 100 123 4567") == (
        F("username").icontains("+20 100 123 4567")
        | (F("email") == "+20 100 123 4567")
        | F("mobile_number").icontains("+20 100 123 4567")
        | (F("mobile_number") == "+201001234567")
    )
    assert admin._ordered_by(User) == "mobile_number"
    use(users(username=sealed, email=sealed, mobile_number=sealed))
    assert user_search(User, "nina") == F("id").in_(())


def test_staff_create_users(api: Api) -> None:
    """A new user has the fields given, logs in, and is audited as the actor's."""
    client = api()
    headers = staff("admin", "auth.add_user", "auth.view_user")
    admin_id = audited("auth.user_created")[0]["details"]["user_id"]

    response = client.post(
        f"{ADMIN}/users",
        json={
            "username": "newbie",
            "password": PASSWORD,
            "fields": {"email": "New@EXAMPLE.com", "first_name": "New"},
        },
        headers=headers,
    )

    assert response.status_code == 201, response.json()
    made = response.json()
    assert made["fields"].pop("date_joined")
    assert made == {
        "id": made["id"],
        "username": "newbie",
        "is_active": True,
        "is_staff": False,
        "is_superuser": False,
        "last_login": None,
        "groups": [],
        "permissions": [],
        "fields": {
            "email": "New@example.com",
            "email_verified": False,
            "mobile_number": None,
            "mobile_number_verified": False,
            "first_name": "New",
            "last_name": "",
        },
    }
    assert login(client, "newbie")["access_token"]
    created = audited("auth.user_created")[-1]
    assert created["actor"] == admin_id
    assert created["details"] == {
        "user_id": made["id"],
        "username": run_async(pseudonym_of(made["id"], "username", "newbie")),
    }


def test_staff_create_users_inactive_or_staff(api: Api) -> None:
    """The flags given are kept; an inactive user cannot log in."""
    client = api()
    headers = staff("admin", "auth.add_user")
    flags = {"username": "keeper", "is_active": False, "is_staff": True}

    kept = client.post(f"{ADMIN}/users", json=flags, headers=headers).json()

    assert (kept["is_active"], kept["is_staff"], kept["is_superuser"]) == (
        False,
        True,
        False,
    )
    refused = client.post(
        "/auth/login", json={"username": "keeper", "password": PASSWORD}
    )
    assert refused.status_code == 401


type Refusal = Callable[[dict[str, Any], int], tuple[str, str]]


def creating(client: TestClient, headers: Headers) -> Refusal:
    """A function that posts a new user and returns the error's code and detail."""

    def refused_with(body: dict[str, Any], status: int) -> tuple[str, str]:
        return error(client.post(f"{ADMIN}/users", json=body, headers=headers), status)

    return refused_with


def usernames(client: TestClient) -> set[str]:
    """Every stored user's name but the lister's own, who is made to list them."""
    root = staff("lister", "auth.view_user")
    items = client.get(f"{ADMIN}/users", headers=root).json()["items"]
    return {user["username"] for user in items} - {"lister"}


def test_a_new_users_password_must_pass_the_validators(api: Api) -> None:
    """Too short, like the username, or like a name given: refused, none stored."""
    client = api()
    refused_with = creating(client, staff("admin", "auth.add_user"))
    named = {
        "username": "x",
        "password": "Monalisa-Gherardini",
        "fields": {"first_name": "Monalisa Gherardini"},
    }

    assert refused_with({"username": "nopass", "password": "short"}, 422)[0] == (
        "invalid_password"
    )
    similar = {"username": "kamalbasha", "password": "kamalbasha1"}
    assert refused_with(similar, 422)[0] == "invalid_password"
    assert refused_with(named, 422)[0] == "invalid_password"
    assert usernames(client) == {"admin"}


def test_a_new_username_must_be_free_and_not_an_erased_accounts(api: Api) -> None:
    """A name taken answers 409; one starting ``erased-`` is kept back."""
    client = api()
    refused_with = creating(client, staff("admin", "auth.add_user"))
    create_user("newbie")

    assert refused_with({"username": "newbie"}, 409)[0] == "username_taken"
    assert refused_with({"username": "erased-newbie"}, 422) == (
        "invalid_username",
        "Usernames that start with erased- are kept for erased accounts.",
    )
    assert usernames(client) == {"admin", "newbie"}


def test_a_new_users_fields_must_be_known_and_valid(api: Api) -> None:
    """Fields the model lacks or keeps to itself, and wrong values, are refused."""
    client = api()
    headers = staff("admin", "auth.add_user")
    refused_with = creating(client, headers)

    assert refused_with({"username": "x", "fields": {"password": "x"}}, 422) == (
        "unknown_user_field",
        "These user fields cannot be changed here: password.",
    )
    assert refused_with(
        {"username": "x", "fields": {"is_superuser": True, "nope": 1}}, 422
    ) == (
        "unknown_user_field",
        "These user fields cannot be changed here: is_superuser, nope.",
    )
    assert refused_with({"username": "x", "fields": {"first_name": 5}}, 422) == (
        "invalid_user_field",
        "first_name: Input should be a valid string.",
    )
    extra = client.post(
        f"{ADMIN}/users", json={"username": "x", "extra": 1}, headers=headers
    )
    assert extra.status_code == 422
    assert usernames(client) == {"admin"}


def test_only_superusers_make_superusers(api: Api) -> None:
    """Staff are refused ``is_superuser``; a superuser may give it."""
    client = api()
    refused_with = creating(client, staff("admin", "auth.add_user"))
    root = staff("root", is_superuser=True)

    assert refused_with({"username": "x", "is_superuser": True}, 403) == (
        "permission_denied",
        "Only superusers may make superusers.",
    )
    boss = client.post(
        f"{ADMIN}/users", json={"username": "boss", "is_superuser": True}, headers=root
    )
    assert boss.json()["is_superuser"] is True
    assert usernames(client) == {"admin", "root", "boss"}


def test_staff_change_users(api: Api) -> None:
    """Flags and fields change, and each change is audited as the actor's."""
    client = api()
    headers = staff("admin", "auth.change_user", "auth.view_user")
    admin_id = audited("auth.user_created")[0]["details"]["user_id"]
    bob = create_user("bob")

    response = client.patch(
        f"{ADMIN}/users/{bob}",
        json={
            "is_active": False,
            "fields": {"email": "Bob@EXAMPLE.com", "last_name": "B", "first_name": ""},
        },
        headers=headers,
    )

    assert response.status_code == 200, response.json()
    assert response.json()["is_active"] is False
    assert response.json()["fields"]["email"] == "Bob@example.com"
    assert response.json()["fields"]["last_name"] == "B"
    assert details("auth.user_updated") == [
        {"user_id": str(bob), "fields": ["email", "last_name"]}
    ]
    assert details("auth.user_status_changed") == [
        {"user_id": str(bob), "field": "is_active", "value": False}
    ]
    assert audited("auth.user_updated")[0]["actor"] == admin_id


def test_a_change_to_what_a_user_has_records_nothing(api: Api) -> None:
    """Flags already held, or nothing at all: 200, the user as it was, no record."""
    client = api()
    headers = staff("admin", "auth.change_user", "auth.view_user")
    url = f"{ADMIN}/users/{create_user('bob')}"
    staffed = client.patch(
        url, json={"is_staff": True, "is_active": True}, headers=headers
    )

    same = client.patch(url, json={"is_superuser": False}, headers=headers)
    empty = client.patch(url, json={}, headers=headers)

    assert (staffed.json()["is_staff"], staffed.json()["is_active"]) == (True, True)
    assert (same.status_code, empty.status_code) == (200, 200)
    assert audited("auth.user_updated") == []
    assert client.get(url, headers=headers).json() == staffed.json()


def test_a_users_fields_change_only_to_valid_values(api: Api) -> None:
    """Fields kept to the model, values of another type, and addresses with a name."""
    client = api()
    headers = staff("admin", "auth.change_user", "auth.view_user")
    adder = staff("adder", "auth.add_user")
    url = f"{ADMIN}/users/{create_user('bob', email='bob@example.com')}"

    def refused_with(body: dict[str, Any], status: int) -> tuple[str, str]:
        return error(client.patch(url, json=body, headers=headers), status)

    assert refused_with({"fields": {"username": "robert"}}, 422) == (
        "unknown_user_field",
        "These user fields cannot be changed here: username.",
    )
    for value in (None, 7, True):
        assert refused_with({"fields": {"email": value}}, 422) == (
            "invalid_user_field",
            "email: Input should be a valid string.",
        )
    for address in ("Bob <bob@example.com>", "\u212aelly@corp.example"):
        assert refused_with({"fields": {"email": address}}, 422) == (
            "invalid_email",
            "Enter one email address, such as user@example.com, without a name.",
        )
        created = client.post(
            f"{ADMIN}/users",
            json={"username": "carol", "fields": {"email": address}},
            headers=adder,
        )
        assert error(created, 422)[0] == "invalid_email"
    assert client.get(url, headers=headers).json()["fields"]["email"] == (
        "bob@example.com"
    )
    assert usernames(client) == {"admin", "adder", "bob"}


def test_only_superusers_change_superusers(api: Api) -> None:
    """Staff can neither give ``is_superuser`` nor change a superuser; one can."""
    client = api()
    headers = staff("admin", "auth.change_user")
    bob = f"{ADMIN}/users/{create_user('bob')}"
    root_id = create_user("root", is_superuser=True)
    root = token_for("root")

    assert error(
        client.patch(bob, json={"is_superuser": True}, headers=headers), 403
    ) == (
        "permission_denied",
        "Only superusers may make or unmake superusers.",
    )
    changed = client.patch(f"{ADMIN}/users/{root_id}", json={}, headers=headers)
    assert error(changed, 403) == (
        "permission_denied",
        "Only superusers may change superusers.",
    )
    promoted = client.patch(bob, json={"is_superuser": True}, headers=root)
    assert promoted.json()["is_superuser"] is True
    demoted = client.patch(
        f"{ADMIN}/users/{root_id}", json={"is_active": False}, headers=root
    )
    assert demoted.json()["is_active"] is False


def test_a_user_who_is_not_there_is_not_found(api: Api) -> None:
    """Reading or changing an unknown id answers 404 ``user_not_found``."""
    client = api()
    headers = staff("admin", "auth.change_user", "auth.view_user")
    url = f"{ADMIN}/users/{uuid4()}"

    assert error(client.patch(url, json={}, headers=headers), 404) == (
        "user_not_found",
        "No such user.",
    )
    assert error(client.get(url, headers=headers), 404) == (
        "user_not_found",
        "No such user.",
    )


def test_staff_only_change_users_who_hold_less(api: Api) -> None:
    """Setting a password is as good as becoming the user."""
    client = api()
    headers = staff("admin", *ADMIN_PERMISSIONS, "shop.view_product")
    make_group("leads", "shop.delete_product")
    boss = create_user("boss")
    grant("boss", "shop.delete_product")
    lead = create_user("lead")
    join("lead", "leads")
    idle = create_user("idle", is_active=False)
    grant("idle", "shop.delete_product")
    peer = create_user("peer")
    grant("peer", "shop.view_product")

    changes: list[tuple[str, str, dict[str, Any] | None]] = [
        ("PATCH", "", {"is_active": False}),
        ("POST", "/password", {"password": NEW_PASSWORD}),
        ("POST", "/logout", None),
        ("PUT", "/groups", {"groups": []}),
        ("PUT", "/permissions", {"permissions": []}),
        ("DELETE", "", None),
    ]
    for target in (boss, lead, idle):
        for method, path, body in changes:
            response = client.request(
                method, f"{ADMIN}/users/{target}{path}", json=body, headers=headers
            )
            assert error(response, 403) == (
                "permission_denied",
                f"You can only change users whose permissions you have; {LACK_DELETE}",
            )
    assert login(client, "boss")["access_token"]
    response = client.patch(
        f"{ADMIN}/users/{peer}", json={"is_active": False}, headers=headers
    )
    assert response.status_code == 200
    assert client.get(f"{ADMIN}/users/{lead}", headers=headers).json()["groups"] == [
        "leads"
    ]

    root = staff("root", is_superuser=True)
    response = client.post(
        f"{ADMIN}/users/{boss}/password", json={"password": NEW_PASSWORD}, headers=root
    )
    assert response.status_code == 204


class RoleBackend(BaseBackend):
    """Grants from outside the user table: staff named ``boss...`` may delete."""

    async def get_all_permissions(
        self, user: AnyUser, obj: object | None = None
    ) -> frozenset[str]:
        """``shop.delete_product`` for active staff whose name starts ``boss``."""
        boss = user.get_username().startswith("boss")
        if obj is None and user.is_active and getattr(user, "is_staff", False) and boss:
            return frozenset({"shop.delete_product"})
        return frozenset()

    async def object_grants(
        self, holder: AbstractBaseUser | Group
    ) -> frozenset[ObjectGrant]:
        """None: it grants on no object (and so says, SEC-16a-5)."""
        return frozenset()


BACKENDS = [
    "domainkit.contrib.auth.backends.ModelBackend",
    f"{__name__}.RoleBackend",
]


def test_staff_only_change_users_other_backends_grant_less(api: Api) -> None:
    """Every backend's grants count; while one is configured, inactive users wait."""
    client = api(BACKENDS=BACKENDS)
    headers = staff("helpdesk", *ADMIN_PERMISSIONS)
    cfo = create_user("boss-cfo", is_staff=True)
    intern = create_user("boss-intern")
    idle = create_user("idle", is_active=False)

    taken = client.post(
        f"{ADMIN}/users/{cfo}/password",
        json={"password": NEW_PASSWORD},
        headers=headers,
    )
    promoted = client.patch(
        f"{ADMIN}/users/{intern}", json={"is_staff": True}, headers=headers
    )
    woken = client.patch(
        f"{ADMIN}/users/{idle}", json={"is_active": True}, headers=headers
    )

    lacking = f"You can only change users whose permissions you have; {LACK_DELETE}"
    assert error(taken, 403) == ("permission_denied", lacking)
    assert error(promoted, 403) == ("permission_denied", lacking)  # Into a boss.
    inactive = (
        "Only superusers may change inactive users while other backends grant "
        "permissions."
    )
    assert error(woken, 403) == ("permission_denied", inactive)
    intern_now = client.get(f"{ADMIN}/users/{intern}", headers=headers).json()
    assert intern_now["is_staff"] is False  # Refused before the commit.
    root = staff("root", is_superuser=True)
    for path, body in ((f"{cfo}/password", {"password": NEW_PASSWORD}),):
        assert client.post(f"{ADMIN}/users/{path}", json=body, headers=root).is_success
    assert client.patch(
        f"{ADMIN}/users/{idle}", json={"is_active": True}, headers=root
    ).is_success


class DirectoryBackend(BaseBackend):
    """Grants from a directory alone: ``helpdesk`` administers users."""

    async def get_all_permissions(
        self, user: AnyUser, obj: object | None = None
    ) -> frozenset[str]:
        """Every admin permission for ``helpdesk``, nothing for anyone else."""
        if obj is None and user.is_active and user.get_username() == "helpdesk":
            return frozenset(ADMIN_PERMISSIONS)
        return frozenset()

    async def object_grants(
        self, holder: AbstractBaseUser | Group
    ) -> frozenset[ObjectGrant]:
        """None: it grants on no object (and so says, SEC-16a-5)."""
        return frozenset()


def test_stored_grants_count_while_no_backend_reads_them(api: Api) -> None:
    """Without ModelBackend a user's own grants are idle, but they still count.

    Configuring ModelBackend again would bring them back.
    """
    client = api(BACKENDS=[f"{__name__}.DirectoryBackend"])
    headers = staff("helpdesk")
    plain = create_user("plain")
    clerk = create_user("clerk")
    grant("clerk", "shop.delete_product")

    allowed = client.post(
        f"{ADMIN}/users/{plain}/password",
        json={"password": NEW_PASSWORD},
        headers=headers,
    )
    taken = client.post(
        f"{ADMIN}/users/{clerk}/password",
        json={"password": NEW_PASSWORD},
        headers=headers,
    )

    assert allowed.status_code == 204
    lacking = f"You can only change users whose permissions you have; {LACK_DELETE}"
    assert error(taken, 403) == ("permission_denied", lacking)


def test_deactivating_a_user_ends_their_sessions(api: Api) -> None:
    """Tokens do not come back to life when the user is active again."""
    client = api()
    headers = staff("admin", *ADMIN_PERMISSIONS)
    worker = create_user("worker")
    token = bearer(login(client, "worker")["access_token"])

    for active in (False, True):
        response = client.patch(
            f"{ADMIN}/users/{worker}", json={"is_active": active}, headers=headers
        )
        assert response.status_code == 200
    again = client.patch(
        f"{ADMIN}/users/{worker}", json={"is_active": True}, headers=headers
    )

    assert again.status_code == 200
    assert client.get("/whoami", headers=token).status_code == 401
    assert stored_tokens(worker) == []


def test_the_last_active_superuser_stays(api: Api) -> None:
    """Demoting, deactivating, or deleting the last one is refused, not done."""
    client = api()
    root_id = create_user("root", is_superuser=True)
    root = token_for("root")
    refusal = (
        "last_superuser",
        "This is the last active superuser; make another one first.",
    )
    staff("dormant", is_superuser=True, is_active=False)  # Inactive: no help.
    create_user("clerk")  # Active, but no superuser: no help either.

    assert (
        error(
            client.patch(
                f"{ADMIN}/users/{root_id}", json={"is_superuser": False}, headers=root
            ),
            409,
        )
        == refusal
    )
    assert (
        error(
            client.patch(
                f"{ADMIN}/users/{root_id}", json={"is_active": False}, headers=root
            ),
            409,
        )
        == refusal
    )
    assert (
        error(client.delete(f"{ADMIN}/users/{root_id}", headers=root), 409) == refusal
    )
    assert client.patch(
        f"{ADMIN}/users/{root_id}", json={"is_superuser": True}, headers=root
    ).is_success  # Not a demotion.

    staff("second", is_superuser=True)
    demoted = client.patch(
        f"{ADMIN}/users/{root_id}", json={"is_superuser": False}, headers=root
    )
    assert (demoted.status_code, demoted.json()["is_superuser"]) == (200, False)


def test_staff_set_passwords_and_end_sessions(api: Api) -> None:
    """New passwords end the user's sessions; so does ``/logout``."""
    client = api()
    headers = staff("admin", "auth.change_user")
    admin_id = audited("auth.user_created")[0]["details"]["user_id"]
    bob = create_user("bob")
    url = f"{ADMIN}/users/{bob}"
    session = bearer(login(client, "bob")["access_token"])

    response = client.post(
        f"{url}/password", json={"password": NEW_PASSWORD}, headers=headers
    )
    assert response.status_code == 204
    assert client.get("/auth/me", headers=session).status_code == 401
    assert stored_tokens(bob) == []
    assert login(client, "bob", NEW_PASSWORD)["access_token"]
    changed = audited("auth.password_changed")[-1]
    assert (changed["actor"], changed["details"]) == (admin_id, {"user_id": str(bob)})

    assert (
        client.post(
            f"{url}/password", json={"password": None}, headers=headers
        ).status_code
        == 204
    )
    refused = client.post(
        "/auth/login", json={"username": "bob", "password": NEW_PASSWORD}
    )
    assert refused.status_code == 401
    similar = create_user("bartholomew")
    weak = client.post(
        f"{ADMIN}/users/{similar}/password",
        json={"password": "bartholomew1"},
        headers=headers,
    )
    assert error(weak, 422)[0] == "invalid_password"
    for body in ({}, {"password": ""}, {"password": "x", "extra": 1}):
        assert (
            client.post(f"{url}/password", json=body, headers=headers).status_code
            == 422
        )
    missing = client.post(
        f"{ADMIN}/users/{uuid4()}/password", json={"password": None}, headers=headers
    )
    assert error(missing, 404)[0] == "user_not_found"

    client.post(f"{url}/password", json={"password": PASSWORD}, headers=headers)
    first, second = login(client, "bob"), login(client, "bob")
    assert client.post(f"{url}/logout", headers=headers).status_code == 204
    for ended in (first, second):
        me = client.get("/auth/me", headers=bearer(ended["access_token"]))
        assert me.status_code == 401
    logged_out = audited("auth.user_logged_out")[-1]
    assert (logged_out["actor"], logged_out["details"]) == (
        admin_id,
        {"user_id": str(bob), "everywhere": True, "others": False},
    )
    missing = client.post(f"{ADMIN}/users/{uuid4()}/logout", headers=headers)
    assert error(missing, 404)[0] == "user_not_found"


def test_staff_delete_users(api: Api) -> None:
    """With their tokens, memberships, and grants."""
    client = api()
    headers = staff("admin", "auth.delete_user", "auth.view_user", "shop.view_product")
    make_group("crew", "shop.view_product")
    bob = create_user("bob")
    join("bob", "crew")
    grant("bob", "shop.view_product")
    login(client, "bob")
    url = f"{ADMIN}/users/{bob}"

    assert client.delete(url, headers=headers).status_code == 204
    assert error(client.get(url, headers=headers), 404)[0] == "user_not_found"
    assert error(client.delete(url, headers=headers), 404)[0] == "user_not_found"
    assert stored_tokens(bob) == []
    assert details("auth.user_deleted") == [
        {
            "user_id": str(bob),
            "username": run_async(pseudonym_of(str(bob), "username", "bob")),
            "email": None,  # Never proved (since 2.11: the proved one, as a pseudonym).
            "mobile_number": None,
        }
    ]
    assert create_user("bob") != bob

    root = create_user("root", is_superuser=True)
    refused = client.delete(f"{ADMIN}/users/{root}", headers=headers)
    assert error(refused, 403)[1] == "Only superusers may change superusers."


def second_factor_rows() -> tuple[list[UUID], list[UUID]]:
    """The users of the stored authenticators, and of the recovery codes."""

    async def read() -> tuple[list[UUID], list[UUID]]:
        async with connections.engine().connect() as connection:
            devices = await connection.scalars(select(mfa_devices.c.user_id))
            codes = await connection.scalars(select(recovery_codes.c.user_id))
            return sorted(devices), sorted(codes)

    return run_async(read())


def with_second_factor(user_id: UUID) -> None:
    """Store a confirmed authenticator and two recovery codes for ``user_id``."""

    async def enrol() -> None:
        async with AuthUnitOfWork() as uow:
            device = await uow.mfa.start(user_id, b"\x01" + bytes(40))
            await uow.mfa.confirm(device, 1)
            digests = [user_id.hex * 2, user_id.hex[::-1] * 2]
            await uow.mfa.replace_codes(user_id, digests)
            await uow.commit()

    run_async(enrol())


def test_deleting_a_user_deletes_their_second_factor(api: Api) -> None:
    """Their TOTP secret and recovery codes go with them, and their tokens.

    They used to stay in the database, with no one to use them (AUTH-04).
    Deleting a user from project code (``UserRepository.remove``) does the
    same.
    """
    client = api()
    headers = staff("admin", "auth.delete_user", "auth.view_user")
    bob, carol, dan = create_user("bob"), create_user("carol"), create_user("dan")
    token = bearer(login(client, "bob")["access_token"])
    for each in (bob, carol, dan):
        with_second_factor(each)
    assert client.get("/private", headers=token).status_code == 200

    deleted = client.delete(f"{ADMIN}/users/{bob}", headers=headers)

    async def remove(username: str) -> None:
        async with AuthUnitOfWork() as uow:
            found = await uow.users.get_by_natural_key(username)
            assert found is not None
            await uow.users.remove(found)
            await uow.commit()

    run_async(remove("carol"))

    assert deleted.status_code == 204
    assert client.get("/private", headers=token).status_code == 401
    assert stored_tokens(bob) == []
    assert second_factor_rows() == ([dan], [dan, dan])
    assert audited("auth.user_status_changed") == []  # Deleted, not deactivated.


def setting(client: TestClient, user: UUID, headers: Headers) -> Any:  # noqa: ANN401 - a function.
    """A function that PUTs one of ``user``'s lists, by default as ``headers``."""

    def put(path: str, body: dict[str, Any], by: Headers = headers) -> Any:  # noqa: ANN401 - a response.
        return client.put(f"{ADMIN}/users/{user}{path}", json=body, headers=by)

    return put


def test_staff_set_a_users_groups(api: Api) -> None:
    """Exactly the groups given, each once, by name; each join and leave audited."""
    client = api()
    headers = staff("admin", "auth.change_user", "shop.view_product")
    make_group("crew", "shop.view_product")
    make_group("empty")
    put = setting(client, create_user("bob"), headers)

    joined = put("/groups", {"groups": ["empty", "crew", "crew"]})
    assert joined.json()["groups"] == ["crew", "empty"]
    assert [each["group"] for each in details("auth.user_joined_group")] == [
        "empty",
        "crew",
    ]
    assert put("/groups", {"groups": ["crew"]}).json()["groups"] == ["crew"]
    assert [each["group"] for each in details("auth.user_left_group")] == ["empty"]
    assert put("/groups", {"groups": []}).json()["groups"] == []


def test_a_user_joins_no_group_that_grants_more_or_is_not_there(api: Api) -> None:
    """A group with a permission the actor lacks: 403; unknown names: 404."""
    client = api()
    headers = staff("admin", "auth.change_user", "auth.view_user", "shop.view_product")
    make_group("crew", "shop.view_product")
    make_group("leads", "shop.delete_product")
    bob = create_user("bob")
    put = setting(client, bob, headers)

    assert error(put("/groups", {"groups": ["crew", "leads"]}), 403) == (
        "permission_denied",
        f"You can only grant permissions you have; {LACK_DELETE}",
    )
    assert error(put("/groups", {"groups": ["ghost", "crew", "nobody"]}), 404) == (
        "unknown_group",
        "No such group: ghost, nobody.",
    )
    shown = client.get(f"{ADMIN}/users/{bob}", headers=headers).json()
    assert shown["groups"] == []
    assert audited("auth.user_joined_group") == []


def test_staff_set_a_users_permissions(api: Api) -> None:
    """Exactly the permissions given, sorted; each one taken away is audited."""
    client = api()
    headers = staff(
        "admin", "auth.change_user", "shop.view_product", "shop.add_product"
    )
    bob = create_user("bob")
    put = setting(client, bob, headers)

    granted = put(
        "/permissions", {"permissions": ["shop.view_product", "shop.add_product"]}
    )
    assert granted.json()["permissions"] == ["shop.add_product", "shop.view_product"]
    assert put("/permissions", {"permissions": ["shop.add_product"]}).json()[
        "permissions"
    ] == ["shop.add_product"]
    assert details("auth.user_permission_revoked") == [
        {"user_id": str(bob), "permission": "shop.view_product"}
    ]
    assert client.get(
        f"{ADMIN}/users/{bob}", headers=staff("viewer", "auth.view_user")
    ).json()["permissions"] == ["shop.add_product"]


def test_a_user_is_granted_no_permission_the_actor_lacks_or_none_there_is(
    api: Api,
) -> None:
    """403 naming every permission the actor lacks, sorted; 404 for unknown ones."""
    client = api()
    headers = staff("admin", "auth.change_user", "auth.view_user", "shop.add_product")
    bob = create_user("bob")
    put = setting(client, bob, headers)

    assert error(put("/permissions", {"permissions": ["shop.delete_product"]}), 403)[
        1
    ] == (f"You can only grant permissions you have; {LACK_DELETE}")
    lacking = put(
        "/permissions", {"permissions": ["shop.delete_product", "shop.change_product"]}
    )
    assert error(lacking, 403)[1] == (
        "You can only grant permissions you have; "
        "you lack shop.change_product, shop.delete_product."
    )
    assert error(put("/permissions", {"permissions": ["nope.nothing"]}), 404) == (
        "unknown_permission",
        "No such permission: nope.nothing.",
    )
    shown = client.get(f"{ADMIN}/users/{bob}", headers=headers).json()
    assert shown["permissions"] == []


def test_staff_cannot_take_away_what_they_could_not_give(api: Api) -> None:
    """A superuser's grants beyond the actor's stay: emptying either list is 403."""
    client = api()
    headers = staff("admin", "auth.change_user", "shop.view_product")
    make_group("leads", "shop.delete_product")
    put = setting(client, create_user("bob"), headers)
    root = staff("root", is_superuser=True)

    assert put("/groups", {"groups": ["leads"]}, root).json()["groups"] == ["leads"]
    assert (
        put("/permissions", {"permissions": ["shop.delete_product"]}, root).status_code
        == 200
    )
    assert put("/groups", {"groups": []}).status_code == 403
    assert put("/permissions", {"permissions": []}).status_code == 403


GROUP_STAFF = (
    "auth.view_group",
    "auth.add_group",
    "auth.change_group",
    "auth.delete_group",
    "shop.view_product",
    "shop.add_product",
)


def test_staff_create_groups(api: Api) -> None:
    """A group with the permissions given; its creation and grants audited."""
    client = api()
    headers = staff("admin", *GROUP_STAFF)

    response = client.post(
        f"{ADMIN}/groups",
        json={"name": "crew", "permissions": ["shop.view_product"]},
        headers=headers,
    )

    assert response.status_code == 201, response.json()
    crew = response.json()
    assert crew == {
        "id": crew["id"],
        "name": "crew",
        "permissions": ["shop.view_product"],
    }
    assert details("auth.group_created") == [{"group_id": crew["id"], "name": "crew"}]
    assert details("auth.group_permission_granted") == [
        {"group_id": crew["id"], "permission": "shop.view_product"}
    ]
    assert client.get(f"{ADMIN}/groups/{crew['id']}", headers=headers).json() == crew


def test_groups_are_listed_by_name_in_pages(api: Api) -> None:
    """Keyset pages by name, a cursor to go on, and none from elsewhere."""
    client = api()
    headers = staff("admin", "auth.view_group")
    crew = make_group("crew", "shop.view_product")
    for name in ("delta", "bravo", "alpha"):
        make_group(name)
    url = f"{ADMIN}/groups"

    first = client.get(url, params={"limit": 2}, headers=headers).json()
    assert [group["name"] for group in first["items"]] == ["alpha", "bravo"]
    second = client.get(
        url, params={"cursor": first["next_cursor"]}, headers=headers
    ).json()
    assert [group["name"] for group in second["items"]] == ["crew", "delta"]
    assert second["next_cursor"] is None
    assert second["items"][0] == {
        "id": str(crew),
        "name": "crew",
        "permissions": ["shop.view_product"],
    }
    bad = client.get(url, params={"cursor": encode_cursor(["a", "b"])}, headers=headers)
    assert error(bad, 422)[0] == "invalid_cursor"


def test_a_new_group_needs_a_free_name_and_permissions_the_actor_has(
    api: Api,
) -> None:
    """A name taken or blank, a permission the actor lacks or none has: refused."""
    client = api()
    headers = staff("admin", *GROUP_STAFF)
    make_group("crew")

    def refused_with(body: dict[str, Any], status: int) -> tuple[str, str]:
        return error(client.post(f"{ADMIN}/groups", json=body, headers=headers), status)

    assert refused_with({"name": "crew"}, 409) == (
        "group_name_taken",
        "A group called 'crew' exists.",
    )
    assert refused_with({"name": "  "}, 422)[0] == "invalid_group_name"
    assert refused_with({"name": "x", "permissions": ["shop.delete_product"]}, 403)[
        1
    ] == (f"You can only grant permissions you have; {LACK_DELETE}")
    assert refused_with({"name": "x", "permissions": ["nope.x"]}, 404)[0] == (
        "unknown_permission"
    )
    listed = client.get(f"{ADMIN}/groups", headers=headers).json()["items"]
    assert [group["name"] for group in listed] == ["crew"]
    assert [row["actor"] for row in audited("auth.group_created")] == ["system"]


def test_staff_rename_groups(api: Api) -> None:
    """A free name, stripped; the same name again changes nothing; a taken one 409."""
    client = api()
    headers = staff("admin", *GROUP_STAFF)
    crew = make_group("crew")
    make_group("alpha")
    one = f"{ADMIN}/groups/{crew}"

    renamed = client.patch(one, json={"name": " squad "}, headers=headers)
    assert renamed.json()["name"] == "squad"
    assert details("auth.group_renamed") == [{"group_id": str(crew), "name": "squad"}]
    assert client.patch(one, json={"name": "squad"}, headers=headers).status_code == 200
    taken = client.patch(one, json={"name": "alpha"}, headers=headers)
    assert error(taken, 409) == ("group_name_taken", "A group called 'alpha' exists.")
    assert client.get(one, headers=headers).json()["name"] == "squad"
    assert len(audited("auth.group_renamed")) == 1


def test_staff_set_a_groups_permissions_they_have(api: Api) -> None:
    """Exactly those given, each one taken away audited; none the actor lacks."""
    client = api()
    headers = staff("admin", *GROUP_STAFF)
    crew = make_group("crew", "shop.view_product")
    url = f"{ADMIN}/groups/{crew}/permissions"

    granted = client.put(
        url, json={"permissions": ["shop.add_product"]}, headers=headers
    )
    assert granted.json()["permissions"] == ["shop.add_product"]
    assert details("auth.group_permission_revoked") == [
        {"group_id": str(crew), "permission": "shop.view_product"}
    ]
    lacking = client.put(
        url,
        json={"permissions": ["shop.add_product", "shop.delete_product"]},
        headers=headers,
    )
    assert (
        error(lacking, 403)[1]
        == f"You can only grant permissions you have; {LACK_DELETE}"
    )
    shown = client.get(f"{ADMIN}/groups/{crew}", headers=headers).json()
    assert shown["permissions"] == ["shop.add_product"]


def test_a_deleted_group_is_gone_and_leaves_its_members(api: Api) -> None:
    """Deletion is audited; the group answers 404 after; its members are in none."""
    client = api()
    headers = staff("admin", *GROUP_STAFF)
    crew = make_group("squad")
    create_user("bob")
    join("bob", "squad")
    one = f"{ADMIN}/groups/{crew}"

    assert client.delete(one, headers=headers).status_code == 204
    assert details("auth.group_deleted") == [{"group_id": str(crew), "name": "squad"}]
    for method in ("GET", "PATCH", "DELETE"):
        response = client.request(method, one, json={"name": "x"}, headers=headers)
        assert error(response, 404) == ("group_not_found", "No such group.")
    missing = client.put(
        f"{one}/permissions", json={"permissions": []}, headers=headers
    )
    assert error(missing, 404)[0] == "group_not_found"
    viewer = staff("viewer", "auth.view_user")
    bob = client.get(f"{ADMIN}/users", params={"search": "bob"}, headers=viewer)
    assert bob.json()["items"][0]["groups"] == []


def test_staff_only_change_groups_that_grant_less(api: Api) -> None:
    """A group that grants what the actor lacks is out of reach."""
    client = api()
    headers = staff(
        "admin", "auth.change_group", "auth.delete_group", "shop.view_product"
    )
    leads = make_group("leads", "shop.delete_product", "shop.view_product")
    one = f"{ADMIN}/groups/{leads}"
    message = f"You can only change groups whose permissions you have; {LACK_DELETE}"

    for method, path, body in (
        ("PATCH", "", {"name": "bosses"}),
        ("PUT", "/permissions", {"permissions": ["shop.view_product"]}),
        ("DELETE", "", None),
    ):
        response = client.request(method, f"{one}{path}", json=body, headers=headers)
        assert error(response, 403) == ("permission_denied", message)

    root = staff("root", is_superuser=True)
    assert client.delete(one, headers=root).status_code == 204


def test_staff_list_permissions(api: Api) -> None:
    """Every permission with its content type."""
    client = api()
    headers = staff("admin", "auth.view_permission")

    listed = client.get(f"{ADMIN}/permissions", headers=headers).json()
    keys = [permission["key"] for permission in listed]
    assert "auth.add_user" in keys
    assert "shop.view_product" in keys
    assert len(keys) == len(set(keys))
    product = next(each for each in listed if each["key"] == "shop.view_product")
    assert product == {
        "key": "shop.view_product",
        "name": "Can view product",
        "content_type": "shop.product",
    }


@pytest.fixture
def swapped(
    database_url: str, tmp_path: Path, request: pytest.FixtureRequest
) -> Iterator[TestClient]:
    """A project whose own user model (``request.param``) replaces the default."""
    domain, model, table = request.param
    registry.clear()
    with override_settings(
        INSTALLED_DOMAINS=[
            CONTENTTYPES,
            AUTH,
            "domainkit.contrib.audit",
            f"domainkit_tests.sample_domains.{domain}",
            SHOP,
            ALPHA,
        ],
        DATABASES={"default": {"URL": database_url}},
        MIGRATIONS_DIR=tmp_path / "migrations",
        ROOT_ROUTER="domainkit_tests.sample_auth_routes.router",
        MIDDLEWARE=[each for each in MIDDLEWARE if "idempotency" not in each],
        AUTH={
            "PASSWORD_HASHERS": [FAST_HASHER],
            "USER_MODEL": f"domainkit_tests.sample_domains.{domain}.models.{model}",
            "USER_TABLE": f"domainkit_tests.sample_domains.{domain}.tables.{table}",
        },
    ):
        setup()
        call_command("makemigrations", "-m", domain, stdout=io.StringIO())
        call_command("migrate", stdout=io.StringIO())
        with TestClient(get_asgi_application()) as client:
            yield client
    registry.clear()


MEMBERS = ("members", "Member", "members")
ACCOUNTS = ("accounts", "Account", "accounts")


@pytest.mark.parametrize("swapped", [MEMBERS], indirect=True)
def test_users_without_a_staff_flag(swapped: TestClient) -> None:
    """Superusers manage them; asking for a staff flag is refused."""
    client = swapped
    root = staff("root@example.org", is_staff=None, is_superuser=True)
    url = f"{ADMIN}/users"

    made = client.post(
        url, json={"username": "Ann@Example.org", "password": PASSWORD}, headers=root
    )
    assert made.status_code == 201, made.json()
    ann = made.json()
    assert (ann["username"], ann["is_staff"], ann["fields"]) == (
        "Ann@Example.org",
        False,
        {},
    )
    for response in (
        client.post(
            url, json={"username": "x@example.org", "is_staff": True}, headers=root
        ),
        client.patch(f"{url}/{ann['id']}", json={"is_staff": True}, headers=root),
    ):
        assert error(response, 422) == (
            "unknown_user_field",
            "This user model has no staff flag.",
        )
    unchanged = client.patch(
        f"{url}/{ann['id']}", json={"is_staff": False}, headers=root
    )
    assert error(unchanged, 422)[0] == "unknown_user_field"
    found = client.get(url, params={"search": "ANN@"}, headers=root).json()["items"]
    assert [user["id"] for user in found] == [ann["id"]]
    email = client.patch(
        f"{url}/{ann['id']}", json={"fields": {"email": "b@x.org"}}, headers=root
    )
    assert error(email, 422)[1] == "These user fields cannot be changed here: email."


@pytest.mark.parametrize("swapped", [ACCOUNTS], indirect=True)
def test_custom_user_fields(swapped: TestClient) -> None:
    """A custom model's listed fields are shown and changed; others never are."""
    client = swapped
    root = staff("root", is_superuser=True)
    url = f"{ADMIN}/users"

    made = client.post(
        url, json={"username": "carol", "fields": {"phone": "+20 100"}}, headers=root
    ).json()
    assert made["fields"]["phone"] == "+20 100"
    assert set(made["fields"]) == {
        "email",
        "email_verified",
        "mobile_number",
        "mobile_number_verified",
        "first_name",
        "last_name",
        "date_joined",
        "phone",
    }
    for response in (
        client.post(
            url, json={"username": "dan", "fields": {"risk_flag": True}}, headers=root
        ),
        client.patch(
            f"{url}/{made['id']}", json={"fields": {"risk_flag": True}}, headers=root
        ),
    ):
        assert error(response, 422) == (
            "unknown_user_field",
            "These user fields cannot be changed here: risk_flag.",
        )
    changed = client.patch(
        f"{url}/{made['id']}", json={"fields": {"phone": "+20 111"}}, headers=root
    )
    assert changed.json()["fields"]["phone"] == "+20 111"
    refused = client.patch(
        f"{url}/{made['id']}", json={"fields": {"phone": None}}, headers=root
    )
    assert error(refused, 422) == (
        "invalid_user_field",
        "phone: Input should be a valid string.",
    )


@pytest.mark.parametrize("swapped", [ACCOUNTS], indirect=True)
def test_custom_fields_are_cleaned_when_users_are_made_too(
    swapped: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``clean_field`` tidies ``fields`` on creation, as on a change (AUTH-13)."""
    from domainkit_tests.sample_domains.accounts.models import Account

    def clean_field(self: Account, name: str, value: object) -> object:
        return str(value).replace(" ", "") if name == "phone" else value

    monkeypatch.setattr(Account, "clean_field", clean_field)
    client = swapped
    root = staff("root", is_superuser=True)
    url = f"{ADMIN}/users"

    made = client.post(
        url, json={"username": "carol", "fields": {"phone": "+20 100"}}, headers=root
    ).json()
    stored = client.get(f"{url}/{made['id']}", headers=root).json()
    changed = client.patch(
        f"{url}/{made['id']}", json={"fields": {"phone": "+20 111"}}, headers=root
    )

    assert made["fields"]["phone"] == stored["fields"]["phone"] == "+20100"
    assert changed.json()["fields"]["phone"] == "+20111"


def test_admin_rules_need_staff_and_the_model_permission(use_auth: UseAuth) -> None:
    """Called directly: the dependencies the endpoints declare at import."""
    use_auth()

    def allowed(dependency: Any, who: User) -> bool:  # noqa: ANN401 - Depends.
        try:
            asyncio.run(dependency.dependency(request("GET", who), None))
        except PermissionDenied:
            return False
        return True

    viewer = user("auth.view_user", is_staff=True)
    assert allowed(admin._users("view"), viewer)
    assert not allowed(admin._users("change"), viewer)
    assert not allowed(admin._users("view"), user("auth.view_user"))
    assert allowed(admin._users("delete"), user(is_superuser=True))
    assert allowed(admin._groups("change"), user("auth.change_group", is_staff=True))
    assert not allowed(admin._groups("change"), user("auth.change_user", is_staff=True))
    lister = user("auth.view_permission", is_staff=True)
    assert allowed(admin.staff("view", lambda: Permission), lister)
    assert not allowed(admin.staff("add", lambda: Permission), lister)

    rule = admin.HasModelPermission("delete", get_user_model)
    assert (rule.action, rule.model) == ("delete", get_user_model)
    assert admin._errors(401, 404) == {
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    }


def test_pages_read_one_row_more_and_track_what_they_load(auth_project: str) -> None:
    """``limit + 1`` rows tell whether more follow; changes to them commit."""
    for name in ("amy", "bob", "cat"):
        create_user(name)
        make_group(name)
    limits: list[tuple[object, ...]] = []

    def record(*args: Any) -> None:  # noqa: ANN401 - SQLAlchemy's arguments.
        if "LIMIT" in args[2]:
            limits.append(tuple(args[3]))

    async def scenario() -> list[object]:
        async with AuthUnitOfWork() as uow:
            users = await uow.users.page(limit=2)
            groups = await uow.groups.page(limit=2, after="amy")
            assert [each.get_username() for each in users.items] == ["amy", "bob"]
            assert [each.name for each in groups.items] == ["bob", "cat"]
            users.items[0].set_active(False)
            groups.items[0].rename("bea")
            await uow.commit()
        async with AuthUnitOfWork() as uow:
            amy = await uow.users.get_by_natural_key("amy")
            bea = await uow.groups.get_by_name("bea")
        return [*users.items[0].pull_events(), amy and amy.is_active, bea is None]

    with watching(Engine, "before_cursor_execute", record):
        assert run_async(scenario()) == [False, False]
    assert len(limits) == 2
    assert all(3 in each and 4 not in each for each in limits)


def test_pages_continue_after_a_name_and_search(auth_project: str) -> None:
    """``after`` and ``search`` narrow the users; groups page from the start."""
    for name in ("amy", "bob", "cat"):
        create_user(name)
        make_group(name)

    async def scenario() -> tuple[list[str], list[str], bool]:
        async with AuthUnitOfWork() as uow:
            users = await uow.users.page(limit=5, after="amy", search="B")
            groups = await uow.groups.page(limit=2)
        return (
            [user.get_username() for user in users.items],
            [group.name for group in groups.items],
            groups.has_more,
        )

    assert run_async(scenario()) == (["bob"], ["amy", "bob"], True)


ARCHIVES = ("archives", "ArchivedUser", "archived_users")


@pytest.mark.parametrize("swapped", [ARCHIVES], indirect=True)
def test_a_soft_deleted_user_logs_in_no_more(swapped: TestClient) -> None:
    """A ``SoftDeletable`` user model keeps the row, and nothing of the access.

    Deleting such a user used to mark it deleted and leave its tokens, its
    second factor, and ``is_active``: its old token still worked, and its
    password still checked (the login then failed with a 404, which told a
    guesser the password was right). It is now deactivated and its
    credentials forgotten, from the admin API and from project code alike;
    restoring it leaves it inactive.
    """
    client = swapped
    root = staff("root", is_superuser=True)
    bob, carol = create_user("bob"), create_user("carol")
    token = bearer(login(client, "bob")["access_token"])
    for each in (bob, carol):
        with_second_factor(each)

    deleted = client.delete(f"{ADMIN}/users/{bob}", headers=root)

    async def remove_and_restore(username: str) -> tuple[bool, bool]:
        async with AuthUnitOfWork() as uow:
            found = await uow.users.get_by_natural_key(username)
            assert found is not None
            await uow.users.remove(found)
            await uow.commit()
        async with AuthUnitOfWork() as uow:
            restored = await uow.users.restore(UserId(found.id))
            await uow.commit()
        assert isinstance(restored, SoftDeletable)
        return restored.is_active, restored.is_deleted

    restored = run_async(remove_and_restore("carol"))
    again = client.post("/auth/login", json={"username": "bob", "password": PASSWORD})
    dan = create_user("dan")
    with_second_factor(dan)

    async def remove_for_good() -> bool:
        async with AuthUnitOfWork() as uow:
            found = await uow.users.get_by_natural_key("dan")
            assert found is not None
            await uow.users.remove(found, hard=True)
            await uow.commit()
        async with AuthUnitOfWork() as uow:
            return await uow.users.find(UserId(dan), include_deleted=True) is None

    gone = run_async(remove_for_good())

    assert deleted.status_code == 204
    assert client.get("/private", headers=token).status_code == 401
    assert again.status_code == 401
    assert stored_tokens(bob) == []
    assert second_factor_rows() == ([], [])
    assert restored == (False, False)
    assert gone  # hard=True deletes the row, its second factor too (below).
    assert [row["details"] for row in audited("auth.user_status_changed")] == [
        {"user_id": str(bob), "field": "is_active", "value": False},
        {"user_id": str(carol), "field": "is_active", "value": False},
    ]


class SilentBackend(BaseBackend):
    """Grants on objects, but does not say which (no ``object_grants``)."""

    async def has_perm(
        self, user: AnyUser, perm: str, obj: object | None = None
    ) -> bool:
        """Owners change their own objects."""
        return obj is not None and getattr(obj, "owner_id", None) == user.id


class QuietBackend(SilentBackend):
    """Another backend that does not list its grants."""


def test_a_backend_that_lists_no_object_grants_leaves_users_to_superusers(
    api: Api,
) -> None:
    """Only superusers change users and groups then, and ``check`` warns (SEC-16a-5)."""
    silent = f"{__name__}.SilentBackend"
    quiet = f"{__name__}.QuietBackend"
    client = api(
        BACKENDS=["domainkit.contrib.auth.backends.ModelBackend", silent, quiet]
    )
    headers = staff("helpdesk", *ADMIN_PERMISSIONS)
    plain = create_user("plain")
    crew = make_group("crew")
    root = staff("root", is_superuser=True)

    refused = client.post(
        f"{ADMIN}/users/{plain}/password", json={"password": None}, headers=headers
    )
    renamed = client.patch(
        f"{ADMIN}/groups/{crew}", json={"name": "crew"}, headers=headers
    )
    allowed = client.post(
        f"{ADMIN}/users/{plain}/password", json={"password": None}, headers=root
    )

    only = (
        "Only superusers may change users and groups while a backend does not "
        f"list its grants on objects (object_grants): {silent}, {quiet}."
    )
    assert error(refused, 403) == ("permission_denied", only)
    assert error(renamed, 403) == ("permission_denied", only)
    assert allowed.status_code == 204
    assert [str(warning) for warning in domain_warnings("auth")] == [
        (
            f"AUTH.BACKENDS {backend} does not list its grants on objects "
            "(object_grants), so only superusers change users and groups "
            "through the admin API; override object_grants, with an empty set "
            "if it grants on no object."
        )
        for backend in (silent, quiet)
    ]


# Checks of the project's own (user report A9) ---------------------------------------


def test_the_project_checks_every_admin_change(api: Api) -> None:
    """``on_admin_change`` sees the actor, the user, and the change; it may refuse.

    A project could not say "nobody edits their own account here" or
    "making staff needs another permission" without reading the body.
    """
    from domainkit.contrib.auth.gates import AdminChange, on_admin_change

    client = api()
    headers = staff("admin", *ADMIN_PERMISSIONS, "shop.view_product")
    bob = create_user("bob")
    make_group("viewers", "shop.view_product")
    seen: list[tuple[str | None, AdminChange]] = []

    async def recorded(actor: Any, target: Any, change: AdminChange) -> None:  # noqa: ANN401
        seen.append((None if target is None else target.username, change))

    async def no_new_staff(actor: Any, target: Any, change: AdminChange) -> None:  # noqa: ANN401
        if "is_staff" in change.fields:
            raise PermissionDenied("Making staff needs an owner here.")

    on_admin_change(recorded, domain="auth")
    on_admin_change(no_new_staff, domain="auth")

    made = client.patch(
        f"{ADMIN}/users/{bob}", json={"is_staff": True}, headers=headers
    )
    assert error(made, 403) == (
        "permission_denied",
        "Making staff needs an owner here.",
    )
    changed = client.patch(
        f"{ADMIN}/users/{bob}", json={"fields": {"last_name": "B"}}, headers=headers
    )
    assert changed.status_code == 200, changed.json()
    joined = client.put(
        f"{ADMIN}/users/{bob}/groups", json={"groups": ["viewers"]}, headers=headers
    )
    assert joined.status_code == 200, joined.json()
    out = client.post(f"{ADMIN}/users/{bob}/logout", headers=headers)
    assert out.status_code == 204

    assert seen == [
        (
            "bob",
            AdminChange("update", frozenset({"is_staff"}), values={"is_staff": True}),
        ),
        (
            "bob",
            AdminChange("update", frozenset({"last_name"}), values={"last_name": "B"}),
        ),
        ("bob", AdminChange("groups", added=frozenset({"viewers"}))),
        ("bob", AdminChange("logout")),
    ]


def test_the_project_checks_every_group_change(api: Api) -> None:
    """``on_admin_group_change`` sees each change of a group; it may refuse.

    Before 2.7 the group routes called no check (user report A19): a
    project's check of a group's change could only be a dependency of its
    route, and approvals could hold none of them.
    """
    from domainkit.contrib.auth.gates import GroupChange, on_admin_group_change

    client = api()
    headers = staff(
        "admin", *ADMIN_PERMISSIONS, "shop.view_product", "shop.change_product"
    )
    seen: list[tuple[str | None, GroupChange]] = []

    async def recorded(actor: Any, group: Any, change: GroupChange) -> None:  # noqa: ANN401
        seen.append((None if group is None else group.name, change))

    async def no_admins(actor: Any, group: Any, change: GroupChange) -> None:  # noqa: ANN401
        if change.name == "admins":
            raise PermissionDenied("No group is called admins here.")

    on_admin_group_change(recorded, domain="auth")
    on_admin_group_change(no_admins, domain="auth")

    created = client.post(
        f"{ADMIN}/groups",
        json={"name": "viewers", "permissions": ["shop.view_product"]},
        headers=headers,
    )
    group = created.json()["id"]
    refused = client.patch(
        f"{ADMIN}/groups/{group}", json={"name": "admins"}, headers=headers
    )
    renamed = client.patch(
        f"{ADMIN}/groups/{group}", json={"name": "readers"}, headers=headers
    )
    granted = client.put(
        f"{ADMIN}/groups/{group}/permissions",
        json={"permissions": ["shop.change_product"]},
        headers=headers,
    )
    deleted = client.delete(f"{ADMIN}/groups/{group}", headers=headers)

    assert created.status_code == 201, created.json()
    assert error(refused, 403) == (
        "permission_denied",
        "No group is called admins here.",
    )
    assert renamed.json()["name"] == "readers"
    assert granted.json()["permissions"] == ["shop.change_product"]
    assert deleted.status_code == 204
    assert seen == [
        (
            None,
            GroupChange(
                "group_create", name="viewers", added=frozenset({"shop.view_product"})
            ),
        ),
        ("viewers", GroupChange("group_rename", name="admins")),
        ("viewers", GroupChange("group_rename", name="readers")),
        (
            "readers",
            GroupChange(
                "group_permissions",
                added=frozenset({"shop.change_product"}),
                removed=frozenset({"shop.view_product"}),
            ),
        ),
        ("readers", GroupChange("group_delete")),
    ]


def test_a_changed_groups_ids_and_permissions_reach_the_checks(api: Api) -> None:
    """``AdminChange.groups`` holds each group added: its id and its permissions.

    A check, approvals' hold among them, can bind the groups a change adds,
    not their names, which a rename gives another group (user report A21).
    """
    from domainkit.contrib.auth.gates import AddedGroup, AdminChange, on_admin_change

    client = api()
    headers = staff("admin", *ADMIN_PERMISSIONS, "shop.view_product")
    bob = create_user("bob")
    viewers = make_group("viewers", "shop.view_product")
    empty = make_group("empty")
    seen: list[AdminChange] = []

    async def recorded(actor: Any, target: Any, change: AdminChange) -> None:  # noqa: ANN401
        seen.append(change)

    on_admin_change(recorded, domain="auth")
    joined = client.put(
        f"{ADMIN}/users/{bob}/groups",
        json={"groups": ["viewers", "empty"]},
        headers=headers,
    )

    assert joined.status_code == 200, joined.json()
    assert [change.groups for change in seen] == [
        (
            AddedGroup(empty, "empty", frozenset()),
            AddedGroup(viewers, "viewers", frozenset({"shop.view_product"})),
        )
    ]


CHECKED: list[str] = []
"""What ``counted_check`` saw, in order."""


async def counted_check() -> None:
    """A project's check of a route of the admin API, added with ``select_routes``."""
    CHECKED.append("checked")


selected = APIRouter()
selected.include_router(
    select_routes(
        admin.router,
        dependencies={
            "PATCH /users/{user_id}": [Depends(counted_check)],
            "PUT /groups/{group_id}/permissions": [Depends(counted_check)],
        },
    ),
    prefix=ADMIN,
)
"""The admin API with a check of the project's on two routes."""


def test_a_check_added_with_select_routes_runs_after_the_admin_rules(
    migrated: Migrated,
) -> None:
    """The admin API's rules are its routes' dependencies, so they answer first.

    Before 2.7 they were its endpoints' parameters, which FastAPI solves
    after a route's dependencies: a project's check added with
    ``select_routes`` ran for anyone, signed in or not, staff or not, before
    the admin API refused them (user report A17).
    """
    CHECKED.clear()
    with (
        migrated(API),
        override_settings(ROOT_ROUTER=f"{__name__}.selected"),
        TestClient(get_asgi_application()) as client,
    ):
        bob = create_user("bob")
        group = make_group("viewers")
        plain = staff("plain", is_staff=False)
        lacking = staff("lacking")
        allowed = staff("admin", *ADMIN_PERMISSIONS)
        user_path = f"{ADMIN}/users/{bob}"
        group_path = f"{ADMIN}/groups/{group}/permissions"
        body = {"fields": {"last_name": "B"}}
        refused = [
            client.patch(user_path, json=body),
            client.patch(user_path, json=body, headers=plain),
            client.patch(user_path, json=body, headers=lacking),
            client.put(group_path, json={"permissions": []}, headers=lacking),
        ]
        before = list(CHECKED)
        made = client.patch(user_path, json=body, headers=allowed)
        granted = client.put(group_path, json={"permissions": []}, headers=allowed)

    assert [each.status_code for each in refused] == [401, 403, 403, 403]
    assert before == []
    assert made.status_code == 200, made.json()
    assert granted.status_code == 200, granted.json()
    assert CHECKED == ["checked", "checked"]


def test_a_reused_password_counts_as_a_wrong_one(api: Api) -> None:
    """Each reuse refused is a guess at the user's history: ``LOGIN_RATE`` bounds it.

    Counted for the staff member and the user together; a password that is
    not reused gives its count back. Before 2.7 the refusals counted
    nowhere: staff could test the user's old passwords at no rate (user
    report A17).
    """
    client = api(PASSWORD_HISTORY=2, LOGIN_RATE="3/minute")
    headers = staff("admin", *ADMIN_PERMISSIONS)
    bob = create_user("bob")
    path = f"{ADMIN}/users/{bob}/password"

    first = client.post(path, json={"password": NEW_PASSWORD}, headers=headers)
    reused = [
        client.post(path, json={"password": NEW_PASSWORD}, headers=headers)
        for _ in range(3)
    ]
    throttled = client.post(
        path, json={"password": NEW_PASSWORD + "!"}, headers=headers
    )

    assert first.status_code == 204, first.json()
    assert [error(each, 422)[0] for each in reused] == ["invalid_password"] * 3
    assert error(throttled, 429)[0] == "rate_limited"


def test_the_users_counts_and_a_staff_members_reuses_hold_neither_back(
    api: Api,
) -> None:
    """A staff member's reuses are counted apart from the user's wrong passwords.

    The user's own wrong checks (a hijacked session), or a stranger's
    failed logins (``PASSWORD_CHECKS_COUNT_AS_LOGINS``), never keep staff
    from setting a new password; staff sending a password the user had
    never keeps the user from logging in (found in review of user report
    A17).
    """
    client = api(
        PASSWORD_HISTORY=2,
        LOGIN_RATE="3/minute",
        PASSWORD_CHECKS_COUNT_AS_LOGINS=True,
    )
    headers = staff("admin", *ADMIN_PERMISSIONS)
    bob = create_user("bob", password=NEW_PASSWORD)
    carol = create_user("carol", password=NEW_PASSWORD)
    hijacked = token_for("bob")
    wrong = {
        "old_password": "nope-nope-1",
        "new_password": "Another-pass-77",
    }

    checks = [
        client.post("/auth/password", json=wrong, headers=hijacked).status_code
        for _ in range(4)
    ]
    stranger = api(client=("198.51.100.7", 50000))  # Another address.
    strangers = [
        stranger.post(
            "/auth/login", json={"username": "carol", "password": "wrong-pass-1"}
        ).status_code
        for _ in range(4)
    ]
    reset = [
        client.post(
            f"{ADMIN}/users/{user}/password",
            json={"password": "Brand-new-pass-99"},
            headers=headers,
        ).status_code
        for user in (bob, carol)
    ]
    dave = create_user("dave", password=NEW_PASSWORD)
    reused = [
        client.post(
            f"{ADMIN}/users/{dave}/password",
            json={"password": NEW_PASSWORD},
            headers=headers,
        ).status_code
        for _ in range(4)
    ]
    logged_in = client.post(
        "/auth/login", json={"username": "dave", "password": NEW_PASSWORD}
    )

    assert checks[-1] == 429
    assert strangers[-1] == 429
    assert reset == [204, 204]
    assert reused == [422, 422, 422, 429]
    assert logged_in.status_code == 200, logged_in.json()


def test_staff_reuses_can_count_against_the_users_own_checks(api: Api) -> None:
    """``STAFF_REUSES_COUNT_AS_PASSWORD_CHECKS``: one count per user, both ways.

    Opted in, a staff member's reuses of Dave's old passwords count against
    Dave's own count of wrong passwords too: two staff members acting
    together share it, past it Dave's own checks wait, and Dave's own wrong
    checks hold back a staff reset of his password. His login, counted
    apart (no ``PASSWORD_CHECKS_COUNT_AS_LOGINS``), is not refused (user
    report A17).
    """
    client = api(
        PASSWORD_HISTORY=2,
        LOGIN_RATE="3/minute",
        STAFF_REUSES_COUNT_AS_PASSWORD_CHECKS=True,
    )
    ann = staff("ann", *ADMIN_PERMISSIONS)
    bea = staff("bea", *ADMIN_PERMISSIONS)
    dave = create_user("dave", password=NEW_PASSWORD)
    bob = create_user("bob", password=NEW_PASSWORD)
    hijacked = token_for("bob")
    own = {"old_password": NEW_PASSWORD, "new_password": "Another-pass-77"}
    wrong = {"old_password": "nope-nope-1", "new_password": "Another-pass-77"}

    def reuse(headers: Headers, user: UUID) -> int:
        return client.post(
            f"{ADMIN}/users/{user}/password",
            json={"password": NEW_PASSWORD},
            headers=headers,
        ).status_code

    together = [reuse(ann, dave), reuse(bea, dave), reuse(ann, dave), reuse(bea, dave)]
    held_back = client.post("/auth/password", json=own, headers=token_for("dave"))
    logged_in = client.post(
        "/auth/login", json={"username": "dave", "password": NEW_PASSWORD}
    )
    checks = [
        client.post("/auth/password", json=wrong, headers=hijacked).status_code
        for _ in range(3)
    ]
    reset = client.post(
        f"{ADMIN}/users/{bob}/password",
        json={"password": "Brand-new-pass-99"},
        headers=ann,
    )

    assert together == [422, 422, 422, 429]
    assert error(held_back, 429)[0] == "rate_limited"
    assert logged_in.status_code == 200, logged_in.json()
    assert checks == [400, 400, 400]
    assert error(reset, 429)[0] == "rate_limited"


def test_a_value_another_user_has_is_refused_before_the_checks(api: Api) -> None:
    """A taken username, address, or number: ``409`` before ``on_admin_change``.

    The checks may hold the change for approval and spend it (approvals'
    hold); a value the commit then refused spent the approval for nothing
    (user report A17). The address counts in any case, where it identifies
    users; one that does not identify users may be shared, as before.
    """
    from domainkit.contrib.auth.gates import AdminChange, on_admin_change

    client = api(IDENTIFIERS=("username", "email", "mobile_number"))
    headers = staff("admin", *ADMIN_PERMISSIONS)
    create_user("carol", email="carol@example.com", mobile_number="+447700900123")
    bob = create_user("bob")
    checked: list[str] = []

    async def recorded(actor: Any, target: Any, change: AdminChange) -> None:  # noqa: ANN401
        checked.append(change.kind)

    on_admin_change(recorded, domain="auth")
    path = f"{ADMIN}/users/{bob}"
    refused = [
        client.patch(path, json={"fields": fields}, headers=headers)
        for fields in (
            {"email": "Carol@Example.com"},
            {"mobile_number": "+44 7700 900123"},
        )
    ]
    created = [
        client.post(f"{ADMIN}/users", json=body, headers=headers)
        for body in (
            {"username": "CAROL"},
            {"username": "dan", "fields": {"email": "carol@example.com"}},
        )
    ]
    own = client.patch(
        path, json={"fields": {"email": "bob@example.com"}}, headers=headers
    )
    again = client.patch(
        path, json={"fields": {"email": "bob@example.com"}}, headers=headers
    )

    assert [error(each, 409)[0] for each in refused] == [
        "email_taken",
        "mobile_number_taken",
    ]
    assert [error(each, 409)[0] for each in created] == [
        "username_taken",
        "email_taken",
    ]
    assert own.status_code == 200, own.json()
    assert again.status_code == 200, again.json()
    assert checked == ["update", "update"]


def test_an_unchanged_address_shared_from_before_is_sent_again(api: Api) -> None:
    """A form sent whole keeps the address Bob shares with Carol, in any case.

    Their accounts were made before the address identified users; changing
    Bob's first name re-sends his address, which is not checked again, as
    at the commit (found in review of user report A17).
    """
    api()
    headers = staff("admin", *ADMIN_PERMISSIONS)
    create_user("carol", email="shared@example.com")
    bob = create_user("bob", email="shared@example.com", mobile_number="+447700900123")
    client = api(IDENTIFIERS=("username", "email"))

    edited = client.patch(
        f"{ADMIN}/users/{bob}",
        json={
            "fields": {
                "email": "Shared@example.com",
                "mobile_number": "+44 7700 900123",
                "first_name": "Bob",
            }
        },
        headers=headers,
    )

    assert edited.status_code == 200, edited.json()
    assert edited.json()["fields"]["first_name"] == "Bob"


def test_an_address_that_identifies_no_one_may_be_shared(api: Api) -> None:
    """Without ``email`` among ``AUTH.IDENTIFIERS``, staff set a shared address."""
    client = api()
    headers = staff("admin", *ADMIN_PERMISSIONS)
    create_user("carol", email="carol@example.com")
    bob = create_user("bob")

    shared = client.patch(
        f"{ADMIN}/users/{bob}",
        json={"fields": {"email": "carol@example.com", "first_name": ""}},
        headers=headers,
    )

    assert shared.status_code == 200, shared.json()


def test_nothing_is_compared_while_a_check_refuses_the_change(api: Api) -> None:
    """A change the project refuses answers the same whatever the password.

    The history is compared only when the change is about to be made; a
    comparison before the checks answered a guess even where the change
    was refused (found in review of user report A17).
    """
    from domainkit.contrib.auth.gates import AdminChange, on_admin_change

    client = api(PASSWORD_HISTORY=2)
    headers = staff("admin", *ADMIN_PERMISSIONS)
    bob = create_user("bob", password=NEW_PASSWORD)
    seen: list[bool] = []

    async def hr_only(actor: Any, user: Any, change: AdminChange) -> None:  # noqa: ANN401
        seen.append(change.last_check is not None)
        if change.kind == "password":
            raise PermissionDenied("Only HR sets passwords here.")

    on_admin_change(hr_only, domain="auth")
    path = f"{ADMIN}/users/{bob}/password"
    miss = client.post(path, json={"password": "Some-other-pass-1"}, headers=headers)
    hit = client.post(path, json={"password": NEW_PASSWORD}, headers=headers)

    assert error(miss, 403) == error(hit, 403)
    assert error(hit, 403)[0] == "permission_denied"
    assert seen == [True, True]


ROUTES_EVERYWHERE = APIRouter()
ROUTES_EVERYWHERE.include_router(
    select_routes(
        admin.router,
        dependencies={
            name: [Depends(counted_check)] for name in route_names(admin.router)
        },
    ),
    prefix=ADMIN,
)
"""The admin API with a check of the project's on every route."""


def test_no_check_added_with_select_routes_runs_for_a_caller_refused(
    migrated: Migrated,
) -> None:
    """On every route of the admin API, its rules answer before a project's check."""
    CHECKED.clear()
    with (
        migrated(API),
        override_settings(ROOT_ROUTER=f"{__name__}.ROUTES_EVERYWHERE"),
        TestClient(get_asgi_application()) as client,
    ):
        bob = create_user("bob")
        group = make_group("viewers")
        callers = [{}, staff("plain", is_staff=False), staff("lacking")]
        statuses = set()
        for name in route_names(admin.router):
            method, path = name.split(" ", 1)
            path = path.replace("{user_id}", str(bob)).replace("{group_id}", str(group))
            for headers in callers:
                answer = client.request(method, ADMIN + path, json={}, headers=headers)
                statuses.add(answer.status_code)

    assert CHECKED == []
    assert statuses == {401, 403}
