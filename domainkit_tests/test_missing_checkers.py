"""``check`` warns where a checked upload type's library is missing (New in 3.1).

``PDF`` needs pypdf (the ``uploads`` extra since 3.0) and the Office types
need lxml (``documents``): without it every such upload fails with 500,
which ``uploads.W001`` and ``uploads.W002`` say before a request does.
"""

import io
import sys

import pytest

from domainkit.architecture import iter_names
from domainkit.conf import UNSET, override_settings
from domainkit.management import call_command
from domainkit.management.commands import check as check_command
from domainkit.management.commands.check import _installed, missing_checkers
from domainkit_tests.conftest import MakePackage


@pytest.fixture
def no_pypdf(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without pypdf installed."""
    monkeypatch.setitem(sys.modules, "pypdf", None)


@pytest.fixture
def no_lxml(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without lxml installed."""
    monkeypatch.setitem(sys.modules, "lxml", None)
    monkeypatch.setitem(sys.modules, "lxml.etree", None)


def test_names_are_read_from_imports_aliases_and_attributes(
    make_package: MakePackage,
) -> None:
    """Each way to name ``PDF`` is seen, relative imports resolved, star included."""
    make_package(
        "namings",
        {
            "plain.py": "from domainkit.http.uploads import PDF\n",
            "aliased.py": "from domainkit.http.uploads import CHECKED_PDF as DOC\n",
            "module.py": (
                "from domainkit.http import uploads\n"
                "def accepted():\n"
                "    return (uploads.PDF, uploads.PNG)\n"
            ),
            "dotted.py": (
                "import domainkit.http.uploads\nTYPES = domainkit.http.uploads.OFFICE\n"
            ),
            "renamed.py": (
                "import domainkit.inspection as checks\n"
                "CHECK = checks.PdfCheck(max_pages=5)\n"
            ),
            "starred.py": (
                "from domainkit.http.uploads import *\nTYPES = (PDF, IMAGES)\n"
            ),
            "relative.py": "from .plain import PDF\n",
            "unbound.py": (
                "def accepted(uploads):\n"
                "    return uploads.PDF, open('x').PDF, (uploads).OFFICE\n"
            ),
        },
    )

    names = set(iter_names("namings"))

    assert {
        ("namings.plain", "domainkit.http.uploads.PDF"),
        ("namings.aliased", "domainkit.http.uploads.CHECKED_PDF"),
        ("namings.module", "domainkit.http.uploads.PDF"),
        ("namings.module", "domainkit.http.uploads.PNG"),
        ("namings.dotted", "domainkit.http.uploads.OFFICE"),
        ("namings.renamed", "domainkit.inspection.PdfCheck"),
        ("namings.starred", "domainkit.http.uploads.PDF"),
        ("namings.starred", "domainkit.http.uploads.IMAGES"),
        ("namings.relative", "namings.plain.PDF"),
    } <= names
    assert ("namings.aliased", "domainkit.http.uploads.DOC") not in names
    assert [name for module, name in names if module == "namings.unbound"] == []


@pytest.mark.usefixtures("no_pypdf", "no_lxml")
def test_each_missing_library_is_named_with_the_modules_that_need_it(
    make_package: MakePackage,
) -> None:
    """One warning per library, listing every module that takes its types."""
    make_package(
        "papers",
        {
            "routes.py": "from domainkit.http.uploads import IMAGES, PDF\n",
            "gateway.py": (
                "from domainkit.http import uploads\n"
                "from domainkit.http.uploads import PdfCheck\n"
                "OWN = uploads.FileType('application/pdf', '.pdf', "
                "uploads.PDF.matches, PdfCheck(max_pages=5))\n"
            ),
            "office.py": "from domainkit.http.uploads import OFFICE\n",
        },
    )

    pdf, office = missing_checkers(["papers"])

    assert pdf.id == "uploads.W001"
    assert pdf.message == (
        "PDF uploads are checked whole with pypdf, and pypdf is not installed: "
        "every one that papers.gateway, papers.routes accepts fails with 500 "
        "instead of being checked."
    )
    assert "domainkit[uploads]" in pdf.hint
    assert "UNCHECKED_PDF" in pdf.hint
    assert office.id == "uploads.W002"
    assert "lxml is not installed" in office.message
    assert "papers.office accepts" in office.message
    assert "domainkit[documents]" in office.hint


@pytest.mark.usefixtures("no_pypdf", "no_lxml")
def test_types_read_by_their_first_bytes_need_nothing(
    make_package: MakePackage,
) -> None:
    """``UNCHECKED_PDF``, ``ZIP`` and images need no library."""
    make_package(
        "loose",
        {
            "routes.py": (
                "from domainkit.http.uploads import IMAGES, UNCHECKED_PDF, ZIP\n"
            ),
        },
    )

    assert missing_checkers(["loose"]) == []


def test_nothing_is_read_where_the_libraries_are_installed(
    make_package: MakePackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With pypdf and lxml (the suite has both), no source is read at all."""
    make_package(
        "equipped", {"routes.py": "from domainkit.http.uploads import OFFICE, PDF\n"}
    )
    read: list[str] = []
    monkeypatch.setattr(check_command, "iter_names", read.append)

    assert missing_checkers(["equipped"]) == []
    assert read == []


@pytest.mark.usefixtures("no_pypdf")
def test_check_warns_and_the_warning_can_be_silenced(
    make_package: MakePackage,
) -> None:
    """``check`` lists ``uploads.W001``; ``SILENCED_CHECKS`` takes it."""
    make_package(
        "claims",
        {
            "routes.py": """
                from fastapi import APIRouter

                from domainkit.http.access import Public
                from domainkit.http.uploads import PDF

                router = APIRouter(dependencies=[Public])
                ACCEPTED = (PDF,)
            """,
        },
    )
    settings = {
        "INSTALLED_DOMAINS": ["claims", "domainkit.contrib.contenttypes"],
        "ROOT_ROUTER": "claims.routes.router",
        "ALPHA": UNSET,
    }
    output = io.StringIO()
    with override_settings(**settings):
        call_command("check", stdout=output)

    assert output.getvalue() == (
        "System check identified no issues and 1 warning. "
        "Domains: claims, contenttypes.\n"
        "  Warning: uploads.W001: PDF uploads are checked whole with pypdf, "
        "and pypdf is not installed: every one that claims.routes accepts "
        "fails with 500 instead of being checked.\n"
        '    Hint: Install the uploads extra, pip install "domainkit[uploads]", '
        "or take UNCHECKED_PDF where reading the first bytes is enough "
        "(docs/uploads.md, 'Checking documents').\n"
    )

    output = io.StringIO()
    with override_settings(**settings, SILENCED_CHECKS=["uploads.W001"]):
        call_command("check", stdout=output)

    assert output.getvalue() == (
        "System check identified no issues (1 silenced). "
        "Domains: claims, contenttypes.\n"
    )


@pytest.mark.usefixtures("no_pypdf")
def test_a_module_is_named_once_and_only_domainkits_names_count(
    make_package: MakePackage,
) -> None:
    """A module naming ``PDF`` twice is listed once; another library's is not."""
    make_package(
        "mixed",
        {
            "twice.py": (
                "from domainkit.http import uploads\n"
                "from domainkit.http.uploads import PDF\n"
                "TYPES = (PDF, uploads.PDF)\n"
            ),
            "other.py": (
                "import reportlab\nfrom fpdf import PDF\nKIND = reportlab.PDF\n"
            ),
        },
    )

    (pdf,) = missing_checkers(["mixed"])

    assert "every one that mixed.twice accepts" in pdf.message


def test_a_library_whose_package_is_missing_is_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``lxml.etree`` with no ``lxml`` at all: looking for it raises, which means no."""
    monkeypatch.setitem(sys.modules, "lxml", None)
    monkeypatch.delitem(sys.modules, "lxml.etree", raising=False)

    assert not _installed("lxml.etree")
    assert not _installed("domainkit_no_such_library")
    assert _installed("pypdf")
