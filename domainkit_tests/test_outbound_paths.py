"""The outgoing client and its guard live in ``domainkit.outbound`` alone.

ADR 0195 moved them below the adapters that call through them (audit
A28-ARCH-04), and left views at their 2.8 paths, ``domainkit.http.client``
and ``domainkit.http.guard``. 2.15 deprecated the views, and 3.0 removed
them: the old paths import nothing, and a project's layer rule that names
one still names the new home.
"""

import importlib
import sys
from pathlib import Path

import httpx2
import pytest

from domainkit import architecture, lifecycle
from domainkit.conf import settings
from domainkit.outbound import client, guard
from domainkit_tests.conftest import MakePackage

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("old", ["domainkit.http.client", "domainkit.http.guard"])
def test_the_paths_of_2_8_are_gone(old: str) -> None:
    """3.0 removes the views 2.15 deprecated; ``domainkit.outbound`` holds both."""
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(old)
    assert old not in sys.modules
    http = Path(client.__file__).parent.parent / "http"
    assert not (http / "_moved.py").exists()


def test_the_client_still_logs_under_its_logger_name() -> None:
    """Logging settings name ``domainkit.http.client``: the logger keeps its name."""
    assert client.LOGGER == "domainkit.http.client"


async def test_shutdown_closes_the_pools_of_the_process_clients() -> None:
    """The adapters import ``domainkit.outbound.client``; the lifespan looks there."""
    api = client.HttpClient(
        transport=httpx2.MockTransport(lambda _: httpx2.Response(200))
    )
    pool = await api._pool(settings.HTTP_CLIENT)

    await lifecycle.close_http_clients()

    assert pool.is_closed
    await api.aclose()


def test_infrastructure_uses_the_client_without_a_problem(
    make_package: MakePackage,
) -> None:
    """``domainkit.outbound`` passes the layer rules, under a project's rule too.

    Every public name of the client, and the guard, from a gateway: no
    error and no warning, under the default rules and under a project's
    rule on ``domainkit.http``, which names neither (ADR 0195).
    """
    make_package(
        "movedgw.identity",
        {
            "domain.py": "",
            "infrastructure/__init__.py": "",
            "infrastructure/sms.py": f"""
                from domainkit.outbound.client import {", ".join(client.__all__)}
                from domainkit.outbound.guard import checked_url
                from domainkit.outbound import client as outbound_client
            """,
        },
    )
    assert callable(guard.checked_url)
    rules = architecture.LayerRules()
    strict = rules.extend(forbidden_libraries={"infrastructure": ["domainkit.http"]})
    assert architecture.check_domain("movedgw.identity", rules=strict) == []
    assert architecture.layer_warnings(["movedgw.identity"], rules=strict) == []
    assert architecture.check_domain("movedgw.identity", rules=rules) == []
    assert architecture.layer_warnings(["movedgw.identity"], rules=rules) == []
