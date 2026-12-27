"""One validation path: objects check their own fields' markers, and ``clean()``."""

import json
import os
import pickle
import subprocess
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Annotated
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from domainkit.ddd import (
    Age,
    AggregateRoot,
    BusinessRuleViolation,
    Command,
    DomainEvent,
    InvalidField,
    IPAddressFormat,
    MaxLength,
    MinLength,
    OneOf,
    Pattern,
    Range,
    Repository,
    UnitOfWork,
    ValueObject,
    in_memory,
)
from domainkit.ddd._validation import checks_of
from domainkit.ddd.markers import Marker, Refusal, age_on
from domainkit.http.errors import install_exception_handlers
from domainkit.http.locale import LocaleMiddleware
from domainkit.i18n import gettext, override
from domainkit.i18n.lazy import LazyString, gettext_lazy

if TYPE_CHECKING:
    from domainkit_tests.gadgets import Gadget

pytestmark = pytest.mark.anyio

SOURCE = Path(__file__).resolve().parents[1] / "src"

Code = Annotated[str, MinLength(2), MaxLength(4), Pattern("[A-Z]+")]


class Account(AggregateRoot[UUID]):
    """Fields with markers, one optional, one in a union, one without."""

    code: Code
    balance: Annotated[Decimal, Range(min=0)] = Decimal(0)
    nickname: Annotated[str, MaxLength(3)] | None = None
    either: Annotated[int, Range(max=1)] | str = 0
    note: str = ""

    def clean(self) -> None:
        """A rule across fields: a code of ``ZERO`` holds nothing."""
        if self.code == "ZERO" and self.balance:
            raise BusinessRuleViolation("ZERO accounts hold nothing.")


class Accounts(UnitOfWork):
    """The port of a unit of work over accounts."""

    accounts: Repository[Account, UUID]


class Code3(ValueObject):
    """A value object with a marker."""

    value: Annotated[str, MaxLength(3)]


class Label(ValueObject):
    """A value object whose marked field may be empty."""

    text: Annotated[str, MaxLength(3)] | None = None


class Traced(AggregateRoot[UUID]):
    """An entity that writes its own ``__setattr__``; the class keeps it."""

    code: Annotated[str, MaxLength(2)] = "a"

    def __setattr__(self, name: str, value: object) -> None:
        """Upper-case codes, then set as the base does."""
        if name == "code" and isinstance(value, str):
            value = value.upper()
        super().__setattr__(name, value)


class Deposit(Command):
    """A command with a marker."""

    amount: Annotated[int, Range(min=1)]


class Deposited(DomainEvent):
    """An event with a marker."""

    amount: Annotated[int, Range(min=1)]


class Later(AggregateRoot[UUID]):
    """A hint that names a class only type checkers import."""

    code: Annotated[str, MaxLength(2)] = "a"
    gadget: "Gadget | None" = None


def account(**fields: object) -> Account:
    """A valid account, with ``fields`` replaced."""
    return Account(**{"id": uuid4(), "code": "AB", **fields})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("fields", "field", "message"),
    [
        ({"code": "A"}, "code", "code: Use at least 2 characters."),
        ({"code": "ABCDE"}, "code", "code: Use at most 4 characters."),
        ({"code": "ab"}, "code", "code: Enter a value in the expected format."),
        ({"balance": Decimal(-1)}, "balance", "balance: Use 0 or more."),
        ({"nickname": "long"}, "nickname", "nickname: Use at most 3 characters."),
    ],
)
def test_an_entity_refuses_what_its_markers_rule_out_when_made(
    fields: dict[str, object], field: str, message: str
) -> None:
    """Each marker, on its own field, with the field named."""
    with pytest.raises(InvalidField) as caught:
        account(**fields)

    assert (caught.value.field, caught.value.message) == (field, message)
    assert caught.value.code == "invalid_field"


@pytest.mark.parametrize(
    ("marker", "value", "english", "arabic"),
    [
        (
            MaxLength(3),
            "long",
            "Use at most 3 characters.",
            "يجب ألا يزيد عدد الأحرف على 3.",
        ),
        (
            MinLength(2),
            "A",
            "Use at least 2 characters.",
            "يجب ألا يقل عدد الأحرف عن 2.",
        ),
        (
            Pattern(r"[A-Z]+"),
            "ab",
            "Enter a value in the expected format.",
            "أدخل قيمة بالصيغة المطلوبة.",
        ),
        (Range(min=0), -1, "Use 0 or more.", "استخدم 0 أو أكثر."),
        (Range(max=1), 2, "Use 1 or less.", "استخدم 1 أو أقل."),
        (IPAddressFormat(), "x", "Enter a valid IP address.", "أدخل عنوان IP صالحًا."),
        (
            IPAddressFormat(version=6),
            "10.0.0.1",
            "Enter a valid IPv6 address.",
            "أدخل عنوان IPv6 صالحًا.",
        ),
        (
            Age(min=14),
            date(2999, 1, 1),
            "Enter a date that has passed.",
            "أدخل تاريخًا قد مضى.",
        ),
        (
            Age(min=200),
            date(1900, 1, 1),
            "Enter a date at least 200 years ago.",
            "أدخل تاريخًا مضى عليه 200 سنة على الأقل.",
        ),
        (
            Age(max=120),
            date(1800, 1, 1),
            "Enter a date at most 120 years ago.",
            "أدخل تاريخًا مضى عليه 120 سنة على الأكثر.",
        ),
        (
            OneOf(["en", "ar"]),
            "fr",
            "Choose one of the values offered.",
            "اختر إحدى القيم المعروضة.",
        ),
    ],
)
def test_a_marker_says_what_is_wrong_in_english_and_in_the_caller_s_language(
    marker: Marker,
    value: object,
    english: str,
    arabic: str,
) -> None:
    """English text, as before 3.1, that the API says in Arabic (user report A28)."""
    problem = marker.problem(value)

    assert isinstance(problem, Refusal)
    assert problem == english
    assert type(json.loads(json.dumps(problem))) is str
    with override("ar"):
        assert problem == english
        assert problem.in_language(gettext) == arabic
        again = pickle.loads(pickle.dumps(problem))  # noqa: S301 - made here.
        assert again.in_language(gettext) == arabic


def test_a_refusal_whose_translation_names_other_values_stays_english() -> None:
    """A catalog's mistake shows the English text, not an error."""
    refusal = Refusal("Use {max} or less.", max=5)

    assert refusal.in_language(lambda _: "Use {most} or less.") == "Use 5 or less."


NO_SETTINGS = """
from typing import Annotated
from uuid import UUID, uuid4
from domainkit.ddd import AggregateRoot, InvalidField, Range
class Stock(AggregateRoot[UUID]):
    count: Annotated[int, Range(min=10)] = 10
try:
    Stock(id=uuid4(), count=3)
except InvalidField as refused:
    print(str(refused), "|", refused.problem == "Use 10 or more.")
"""


def test_a_refusal_reads_without_settings(tmp_path: Path) -> None:
    """A domain's test or script with no settings reads a marker's refusal.

    Found by the review of 3.1: the lazy problem first made needed settings.
    """
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.endswith("SETTINGS_MODULE")
    }
    done = subprocess.run(  # noqa: S603 - the test interpreter and a fixed script.
        [sys.executable, "-c", NO_SETTINGS],
        cwd=tmp_path,
        env={**environment, "PYTHONPATH": str(SOURCE)},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "count: Use 10 or more. | True"


def test_a_field_s_refusal_answers_in_the_caller_s_language() -> None:
    """The detail and the error under the field say the problem alone.

    Before 3.1 both were English, the field's name first; in 3.1 the
    detail still named the field by its code, which an app showed to the
    person (user report A28): ``loc`` names it.
    """
    app = FastAPI()
    install_exception_handlers(app)

    @app.get("/nickname")
    async def nickname() -> None:
        account(nickname="long")

    client = TestClient(LocaleMiddleware(app))
    english = client.get("/nickname").json()
    arabic = client.get("/nickname", headers={"Accept-Language": "ar"}).json()

    assert (english["code"], english["detail"]) == (
        "invalid_field",
        "Use at most 3 characters.",
    )
    assert english["errors"][0]["loc"] == ["body", "nickname"]
    assert english["errors"][0]["msg"] == "Use at most 3 characters."
    assert arabic["detail"] == "يجب ألا يزيد عدد الأحرف على 3."
    assert arabic["errors"][0]["msg"] == "يجب ألا يزيد عدد الأحرف على 3."


def test_a_field_s_own_refusal_is_its_problem_unless_told() -> None:
    """``InvalidField`` raised by a project says its message under the field."""
    assert InvalidField("Too long.", field="name").problem == "Too long."
    told = InvalidField("name: Too long.", field="name", problem="Too long.")
    assert (told.message, told.problem) == ("name: Too long.", "Too long.")


def test_an_entity_refuses_a_change_its_markers_rule_out() -> None:
    """Every later set is checked; the field keeps its value."""
    held = account()

    with pytest.raises(InvalidField, match="balance: Use 0 or more"):
        held.balance = Decimal("-0.01")
    held.balance = Decimal(5)
    held.nickname = None
    held.note = "x" * 1000

    assert (held.balance, held.nickname) == (Decimal(5), None)


def test_markers_check_only_values_of_their_kind() -> None:
    """None passes; a union of two types checks nothing; other kinds pass."""
    held = account(either="anything", nickname=None)

    held.either = 9  # The union has two parts, so no marker applies.

    assert checks_of(Account).keys() == {"code", "balance", "nickname"}
    assert Range(min=0).problem("text") is None
    assert MaxLength(1).problem(5) is None
    assert MinLength(2).problem(None) is None
    assert Pattern("[0-9]+").problem(3) is None
    assert Range(max=1).problem(True) is None
    assert Range(min=1, max=3).problem(2) is None
    assert Range(max=3).problem(Decimal("3.5")) == "Use 3 or less."


def test_a_load_is_not_checked() -> None:
    """Data set as an ORM sets it, past ``__setattr__``, is kept as stored."""
    held = account()

    held.__dict__["code"] = "toolong"

    assert held.code == "toolong"


def test_value_objects_commands_and_events_check_their_fields_once() -> None:
    """Frozen classes check after ``__init__``."""
    with pytest.raises(InvalidField, match="value: Use at most 3"):
        Code3("abcd")
    with pytest.raises(InvalidField, match="amount: Use 1 or more"):
        Deposit(amount=0)
    with pytest.raises(InvalidField, match="amount: Use 1 or more"):
        Deposited(amount=0)

    assert (Code3("abc").value, Deposit(amount=1).amount) == ("abc", 1)
    assert Label().text is None
    with pytest.raises(InvalidField, match="text: Use at most 3"):
        Label("abcd")


def test_an_entity_s_own_setattr_is_kept_and_still_checks() -> None:
    """The value given is checked before the class's own ``__setattr__`` sees it."""
    traced = Traced(id=uuid4(), code="ab")

    with pytest.raises(InvalidField, match="code: Use at most 2"):
        traced.code = "abc"

    assert traced.code == "AB"


def test_hints_not_resolved_yet_keep_the_markers_of_the_others() -> None:
    """A name only type checkers know does not lose the other fields' checks."""
    with pytest.raises(InvalidField, match="code: Use at most 2"):
        Later(id=uuid4(), code="abc")

    assert checks_of(Later).keys() == {"code"}


def test_clean_runs_when_an_entity_is_made() -> None:
    """Rules across fields hold from the start."""
    with pytest.raises(BusinessRuleViolation, match="ZERO accounts hold nothing"):
        account(code="ZERO", balance=Decimal(1))


async def _fund(uow: Accounts, account_id: UUID) -> None:
    """Give a ZERO account a balance, alone: fine for the field, not for clean()."""
    async with uow:
        changed = await uow.accounts.get(account_id)
        changed.balance = Decimal(1)
        await uow.commit()


async def test_clean_runs_before_every_commit_and_nothing_is_stored() -> None:
    """A change field by field may pass through a broken rule; a commit may not."""
    uow = in_memory(Accounts)
    held = account(code="ZERO")
    async with uow:
        await uow.accounts.add(held)
        await uow.commit()

    with pytest.raises(BusinessRuleViolation):
        await _fund(uow, held.id)
    async with uow:
        changed = await uow.accounts.get(held.id)
        changed.balance = Decimal(2)
        changed.code = "MAIN"  # Both changed: the rule holds at commit.
        await uow.commit()

    assert uow.committed == 2
    assert (await uow.accounts.get(held.id)).code == "MAIN"


class Article(AggregateRoot[UUID]):
    """An article whose slug follows its title (Django's ``pre_save``)."""

    title: Annotated[str, MaxLength(40)]
    slug: Annotated[str, MaxLength(5)] = ""

    def before_save(self) -> None:
        """The slug: the title, lower case, dashes for spaces."""
        self.slug = self.title.lower().replace(" ", "-")


class Articles(UnitOfWork):
    """Articles."""

    articles: Repository[Article, UUID]


async def test_before_save_derives_fields_then_clean_and_markers_hold() -> None:
    """Set before each commit; what it sets is checked as any field is."""
    uow = in_memory(Articles)
    article = Article(id=uuid4(), title="Hi Yo")
    async with uow:
        await uow.articles.add(article)
        await uow.commit()
        article.title = "Too long a title"
        with pytest.raises(InvalidField, match="slug: Use at most 5"):
            await uow.commit()

    assert article.slug == "hi-yo"
    assert uow.committed == 1


# A project's own markers, ages, and choices (since 2.16, user report A28) ------------


class Even:
    """A project's own marker: any object with ``problem``."""

    def problem(self, value: object) -> str | None:
        """Odd numbers are refused."""
        return "Use an even number." if isinstance(value, int) and value % 2 else None


LANGUAGES: list[str] = ["en", "ar"]


class Person(AggregateRoot[UUID]):
    """A date of birth from 14 to 120 years ago, a language of a list, a pair."""

    born: Annotated[date | None, Age(min=14, max=120)] = None
    language: Annotated[str, OneOf(lambda: LANGUAGES)] = "en"
    shoes: Annotated[int, Even()] = 0
    kind: Annotated[str, OneOf(["a", "b"])] = "a"


def test_a_projects_own_marker_is_checked_as_the_fields_are_set() -> None:
    """Before 2.16 only the built-in markers were: ``Even`` was never asked."""
    person = Person(id=uuid4(), shoes=2)
    with pytest.raises(InvalidField, match="shoes: Use an even number"):
        person.shoes = 3
    with pytest.raises(InvalidField, match="shoes"):
        Person(id=uuid4(), shoes=5)
    assert set(checks_of(Person)) == {"born", "language", "shoes", "kind"}


class Sized:
    """A project's own marker whose problem is translated when shown."""

    def problem(self, value: object) -> LazyString | None:
        """Text longer than 2 characters is refused, in the active language."""
        if isinstance(value, str) and len(value) > 2:
            return gettext_lazy("Enter a value in the expected format.")
        return None


class Badge(AggregateRoot[UUID]):
    """A field a project's lazy marker judges."""

    code: Annotated[str, Sized()] = ""


def test_a_projects_lazy_problem_is_made_when_it_is_shown() -> None:
    """The message names the field, each in the language active when shown."""
    with pytest.raises(InvalidField) as refused:
        Badge(id=uuid4(), code="long")

    assert str(refused.value) == "code: Enter a value in the expected format."
    assert isinstance(refused.value.problem, LazyString)
    with override("ar"):
        assert str(refused.value.message) == "code: أدخل قيمة بالصيغة المطلوبة."


def test_a_refusal_raised_with_a_message_of_its_own_keeps_it() -> None:
    """The detail is the project's; the error under the field is translated."""
    app = FastAPI()
    install_exception_handlers(app)

    @app.get("/stock")
    async def stock() -> None:
        raise InvalidField(
            "The stock cannot go below one.",
            field="stock",
            problem=Range(min=1).problem(0),
        )

    arabic = (
        TestClient(LocaleMiddleware(app))
        .get("/stock", headers={"Accept-Language": "ar"})
        .json()
    )

    assert arabic["detail"] == "The stock cannot go below one."
    assert arabic["errors"][0]["msg"] == "استخدم 1 أو أكثر."


def test_a_projects_marker_answers_its_problem_alone() -> None:
    """A project's marker's refusal, named by the field in logs, is the problem alone.

    The exception's message keeps the field's name; the detail, which an
    app shows to the person, does not (user report A28).
    """
    app = FastAPI()
    install_exception_handlers(app)

    @app.get("/badge")
    async def badge() -> None:
        Badge(id=uuid4(), code="long")

    client = TestClient(LocaleMiddleware(app))
    english = client.get("/badge").json()
    arabic = client.get("/badge", headers={"Accept-Language": "ar"}).json()

    assert english["detail"] == "Enter a value in the expected format."
    assert english["errors"][0]["loc"] == ["body", "code"]
    assert arabic["detail"] == "أدخل قيمة بالصيغة المطلوبة."
    assert arabic["errors"][0]["msg"] == arabic["detail"]


def test_a_date_is_judged_against_today_as_it_is_set() -> None:
    """14 to 120 years ago, from today's date; a row loaded is never judged."""
    from domainkit.clock import freeze_time

    with freeze_time("2026-12-23T12:00:00Z"):
        person = Person(id=uuid4(), born=date(2012, 12, 23))  # 14 today.
        with pytest.raises(InvalidField, match="at least 14 years ago"):
            person.born = date(2012, 12, 24)
        with pytest.raises(InvalidField, match="at most 120 years ago"):
            person.born = date(1905, 12, 22)
        with pytest.raises(InvalidField, match="has passed"):
            person.born = date(2027, 1, 1)
        person.born = date(1906, 12, 23)
        stored = Person.__new__(Person)
        stored.__dict__.update(id=uuid4(), born=date(1800, 1, 1))  # As an ORM loads.
        assert stored.born == date(1800, 1, 1)
    assert age_on(date(2008, 2, 29), date(2026, 2, 28)) == 17
    assert age_on(date(2008, 2, 29), date(2026, 3, 1)) == 18


def test_a_choice_a_callable_gives_is_read_each_time() -> None:
    """A language follows the list it is read from when judged."""
    person = Person(id=uuid4(), language="ar")
    with pytest.raises(InvalidField, match="language: Choose one"):
        person.language = "fr"
    LANGUAGES.append("fr")
    try:
        person.language = "fr"
    finally:
        LANGUAGES.remove("fr")
    with pytest.raises(InvalidField, match="kind"):
        person.kind = "c"


def test_age_leaves_what_is_not_a_date_to_its_type() -> None:
    """A string, or a datetime, is not judged as an age: its type refuses it."""
    adult = Age(min=18)

    assert adult.problem("2000-01-01") is None
    assert adult.problem(datetime(2020, 1, 1, tzinfo=UTC)) is None
    assert adult.problem(date(2020, 1, 1)) is not None


@pytest.mark.parametrize(
    ("make", "says"),
    [
        (lambda: Age(), "min, max, or both"),
        (lambda: Age(min=-1), "0 or more"),
        (lambda: Age(min=5, max=4), "above max"),
        (lambda: OneOf([]), "at least one choice"),
    ],
)
def test_markers_refuse_what_they_cannot_judge(make: object, says: str) -> None:
    """Bounds that hold no date, and no choice."""
    with pytest.raises(ValueError, match=says):
        make()  # type: ignore[operator]
