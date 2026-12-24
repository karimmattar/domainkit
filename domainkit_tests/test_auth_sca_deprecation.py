"""``auth.sca`` is deprecated in 2.15, and 3.0 removes it (ADR 0144's amendment).

Every name of ``domainkit.contrib.auth.sca`` warns, naming what takes its
place, and is the same object as before; its routes, and the phone's
transactions routes, answer with ``Deprecation`` and ``Link`` headers and
warn; ``AUTH["SCA"]`` warns when a project sets it; ``confirm_sca`` warns.
2.17 warns of the rest 3.0 removes with it: ``auth.integration``'s
``confirm_transaction_with`` and ``sca_transaction``, ``AuthUnitOfWork.sca``,
``ciba.ask_signed_in`` asked about a transaction, and ciba's
``TransactionClosed`` and ``TransactionNeedsOtherFactors``. Auth's and
ciba's own code reads the implementation unwarned, so a project that uses
none of it sees nothing.
"""

import warnings
from collections.abc import Iterator
from importlib import import_module
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncSession

from domainkit.contrib.auth import _sca, sca
from domainkit.contrib.auth.settings import AuthSettings
from domainkit.contrib.auth.uow import AuthUnitOfWork
from domainkit.contrib.ciba import api as ciba_api
from domainkit.deprecation import DomainkitDeprecationWarning
from domainkit.testing import Authenticator, confirm_sca
from domainkit.utils.module_loading import import_string
from domainkit_tests.test_auth_sca import SCA_DEPRECATED, Alice
from domainkit_tests.test_auth_sca import alice as alice
from domainkit_tests.test_auth_sca import frozen as frozen

LINK = (
    "<https://github.com/karimmattar/domainkit/blob/main/docs/upgrading.md"
    '#move-from-authsca-to-action-authorizations>; rel="deprecation"'
)


@pytest.fixture
def caught() -> Iterator[list[warnings.WarningMessage]]:
    """Every warning of the test, shown each time."""
    with warnings.catch_warnings(record=True) as found:
        warnings.simplefilter("always")
        yield found


@pytest.mark.parametrize("name", sca.__all__)
def test_each_public_name_warns_and_is_the_same_object(
    name: str, caught: list[warnings.WarningMessage]
) -> None:
    """Deprecated, never changed: the object is the implementation's own."""
    found = getattr(sca, name)

    assert found is getattr(_sca, name)
    [warning] = caught
    assert warning.category is DomainkitDeprecationWarning
    assert warning.filename == __file__
    message = str(warning.message)
    assert message.startswith(f"domainkit.contrib.auth.sca.{name} is deprecated: ")
    assert sca.INSTEAD[name] in message
    assert "auth.sca is removed in domainkit 3.0." in message


def test_every_public_name_says_what_takes_its_place() -> None:
    """No name falls back to the general hint; each hint names a real name."""
    from domainkit.contrib.auth import actions

    assert set(sca.INSTEAD) == set(sca.__all__)
    named = {
        word.removeprefix(f"{sca.ACTIONS}.")
        for hint in sca.INSTEAD.values()
        for word in hint.split()
        if word.startswith(f"{sca.ACTIONS}.")
    }
    assert named <= set(actions.__all__)


def test_an_import_from_the_public_path_warns_at_the_importer(
    caught: list[warnings.WarningMessage],
) -> None:
    """``from ... import`` points the warning at the line that imports."""
    from domainkit.contrib.auth.sca import consume_authorization  # noqa: F401

    assert [each.filename for each in caught] == [__file__]


def test_its_dunders_and_missing_names_do_not_warn() -> None:
    """Tools read ``__path__`` and the like; a missing name is an AttributeError."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert not hasattr(sca, "__wrapped__")
        assert sca.__getattr__("__doc__") is _sca.__doc__  # The implementation's.
        assert "router" in sca.__all__
        with pytest.raises(AttributeError):
            _ = sca.nothing_here


def test_auth_mounts_and_calls_it_unwarned() -> None:
    """``account_router`` names the routes by the implementation's path."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert import_string("domainkit.contrib.auth._sca.router") is _sca.router
        from domainkit.contrib import ciba
        from domainkit.contrib.auth import integration
        from domainkit.contrib.ciba import exceptions

        assert "sca_transaction" in integration.__all__
        assert "TransactionClosed" in ciba.__all__
        assert "TransactionClosed" in exceptions.__all__
        with pytest.raises(AttributeError):
            _ = integration.nothing_here
        with pytest.raises(AttributeError):
            _ = ciba.nothing_here


@pytest.mark.parametrize(
    ("name", "instead"),
    [
        ("sca_transaction", "action_authorization"),
        ("confirm_transaction_with", "confirm_action_with"),
    ],
)
def test_integration_s_sca_names_warn(name: str, instead: str) -> None:
    """2.17: auth.integration's names of auth.sca warn, and are the same object."""
    from domainkit.contrib.auth import integration

    with pytest.warns(DomainkitDeprecationWarning) as caught:
        value = getattr(integration, name)

    assert value is getattr(_sca, name)
    message = str(caught[0].message)
    assert message.startswith(
        f"domainkit.contrib.auth.integration.{name} is deprecated with auth.sca: "
    )
    assert f"domainkit.contrib.auth.integration.{instead}" in message
    assert message.endswith("It is removed in domainkit 3.0.")
    assert caught[0].filename == __file__


@pytest.mark.parametrize("name", ["TransactionClosed", "TransactionNeedsOtherFactors"])
@pytest.mark.parametrize(
    "module", ["domainkit.contrib.ciba", "domainkit.contrib.ciba.exceptions"]
)
def test_ciba_s_transaction_refusals_warn(module: str, name: str) -> None:
    """2.17: ciba's refusals of transactions warn once an import, the same class."""
    from domainkit.contrib.ciba import _sca_errors

    with pytest.warns(DomainkitDeprecationWarning) as caught:
        value = getattr(import_module(module), name)
    with pytest.warns(DomainkitDeprecationWarning) as imported:
        exec(f"from {module} import {name}", {})  # noqa: S102 - a fixed import.

    assert value is getattr(_sca_errors, name)
    assert len(caught) == 1
    assert len(imported) == 1  # Not the import system's own look too.
    assert str(caught[0].message).startswith(
        f"{module}.{name} is deprecated with auth.sca: "
    )
    assert caught[0].filename == __file__


def _paths(router: Any, prefix: str) -> dict[str, list[Any]]:  # noqa: ANN401
    """Each route under ``prefix``: the calls of its dependencies."""
    return {
        route.path: [each.call for each in route.dependant.dependencies]
        for route in router.routes
        if isinstance(route, APIRoute) and route.path.startswith(prefix)
    }


def test_the_routes_are_marked_deprecated() -> None:
    """``Deprecation`` and ``Link`` headers, and ``deprecated`` in OpenAPI."""
    routes = _paths(_sca.router, "/sca/")
    phone = _paths(ciba_api.router, "/app-sign-in/transactions/")

    assert sorted(routes) == ["/sca/{challenge_id}", "/sca/{challenge_id}/confirm"]
    assert all(_sca.DEPRECATED in calls for calls in routes.values())
    assert len(phone) == 4
    assert all(ciba_api.PHONE_TRANSACTIONS in calls for calls in phone.values())
    assert _sca.DEPRECATED.link == ciba_api.PHONE_TRANSACTIONS.link


@SCA_DEPRECATED
def test_a_route_answers_with_the_headers(alice: Alice) -> None:
    """The answer says it is deprecated, and where to read what to do."""
    challenge = alice.ask()
    shown = alice.client.get(f"/auth/sca/{challenge}", headers=alice.headers)
    confirmed = alice.confirm(challenge)

    for answer in (shown, confirmed):
        assert answer.headers["Deprecation"].startswith("@")
        assert answer.headers["Link"] == LINK


def test_a_route_warns_at_each_use(alice: Alice) -> None:
    """A project's tests that turn the warning into an error fail at each use."""
    challenge = alice.ask()
    with pytest.warns(DomainkitDeprecationWarning, match="The auth.sca routes"):
        alice.client.get(f"/auth/sca/{challenge}", headers=alice.headers)
    with pytest.warns(DomainkitDeprecationWarning, match="The auth.sca routes"):
        alice.confirm(challenge)


def test_setting_auth_sca_warns_and_leaving_it_out_does_not() -> None:
    """``AUTH["SCA"]`` is read as before, with a warning; without it, silence."""
    with pytest.warns(DomainkitDeprecationWarning, match=r'AUTH\["SCA"\] is depr'):
        found = AuthSettings.model_validate({"SCA": {"METHODS": ["pwd", "otp"]}})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        default = AuthSettings.model_validate({"PRESET": "pci-dss-4"})

    assert found.SCA.METHODS == ("pwd", "otp")
    assert default.SCA.METHODS == ("otp",)


def test_confirm_sca_warns() -> None:
    """The test helper goes with the routes it calls."""
    with (
        pytest.warns(DomainkitDeprecationWarning, match="confirm_sca is deprecated"),
        pytest.raises(AttributeError),
    ):
        confirm_sca(None, "c", Authenticator(b"0" * 20))  # type: ignore[arg-type]


def test_the_unit_of_work_s_sca_warns(alice: Alice) -> None:
    """2.17: ``AuthUnitOfWork.sca`` warns, naming ``authorizations``."""
    uow = AuthUnitOfWork()
    uow.create_repositories(cast("AsyncSession", None))

    with pytest.warns(DomainkitDeprecationWarning, match="authorizations") as caught:
        store = uow.sca

    assert store is uow._sca
    assert caught[0].filename == __file__


@pytest.mark.anyio
@pytest.mark.parametrize(
    "asked",
    [
        {"kind": "transaction"},
        {"kind": "authorization", "sca_challenge_id": UUID(int=1)},
    ],
)
async def test_asking_the_phone_about_a_transaction_warns(
    monkeypatch: pytest.MonkeyPatch, asked: dict[str, Any]
) -> None:
    """2.17: ``ask_signed_in`` about an auth.sca transaction warns; it asks still."""
    from domainkit.contrib.ciba import services

    class Asked(Exception):
        """Raised where the asking starts, after any warning."""

    def asking() -> None:
        raise Asked

    monkeypatch.setattr(services, "ciba_settings", asking)
    given: Any = object()
    with (
        pytest.warns(DomainkitDeprecationWarning, match="request_id") as caught,
        pytest.raises(Asked),
    ):
        await services.ask_signed_in(
            given, given, credential_digest="d", requester=given, **asked
        )
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        unwarned = services.ask_signed_in(
            given,
            given,
            kind="authorization",
            credential_digest="d",
            requester=given,
            request_id=UUID(int=2),
        )
        with pytest.raises(Asked):
            await unwarned

    assert caught[0].filename == __file__
