"""CI's workflows, read as YAML: what runs when, and what the rulesets require.

The weekly mutation run covers every module, each in exactly one shard, in
a concurrency group no push shares, and reports a score even when it runs
out of time; a hung test ends the suite well within its job's time; the
main branch ruleset requires every job that checks a pull request; actions
are pinned to commits and images to digests, and Renovate sees the images.
"""

import ast
import importlib
import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from fnmatch import fnmatchcase
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
RULESETS = ROOT / ".github" / "rulesets"
SOURCE = ROOT / "src"
SUMMARY = ROOT / ".github" / "scripts" / "mutation_summary.py"
FLOORS = ROOT / ".github" / "scripts" / "floors.py"
CHANGED = ROOT / ".github" / "scripts" / "changed.py"
CHANGED_MUTANTS = ROOT / ".github" / "scripts" / "changed_mutants.py"
SHARDS = ROOT / ".github" / "scripts" / "mutation_shards.py"
EVENTS = ("push", "pull_request", "schedule", "workflow_dispatch")
# GitHub Actions, the app whose checks the ruleset accepts.
ACTIONS_APP = 15368
# Jobs that run on pull requests but gate nothing: the newest and oldest
# releases the ranges allow are not this change's doing.
ADVISORY = {
    "newest",
    "oldest",
    "free-threaded-stress",
    "mutation-changed",
    "mutation-changed-shard",
    "mutation-changed-summary",
}
# GitHub stops a job after six hours.
JOB_LIMIT_MINUTES = 360


def workflow(name: str = "ci.yml") -> dict[str, Any]:
    """The workflow, as YAML reads it."""
    loaded: dict[str, Any] = yaml.safe_load((WORKFLOWS / name).read_text())
    return loaded


def jobs(name: str = "ci.yml") -> dict[str, dict[str, Any]]:
    """The workflow's jobs, by id."""
    found: dict[str, dict[str, Any]] = workflow(name)["jobs"]
    return found


type Value = bool | str
_TOKEN = re.compile(
    r"\s*(?:(?P<string>'[^']*')|(?P<op>&&|\|\||==|!=|!|\(|\))"
    r"|(?P<name>[A-Za-z_][\w.-]*(?:\(\))?))"
)
STATUS = {"cancelled()": False, "failure()": False, "always()": True, "success()": True}
"""Status functions, as they read when every earlier job succeeded."""


def evaluate(expression: str, values: dict[str, str]) -> Value:
    """The value of a GitHub expression of the kinds the workflows use.

    ``||``, ``&&``, ``!``, parentheses, ``==`` and ``!=`` between context
    values (``github.ref``, ``needs.changes.outputs.code``) and quoted
    strings, and the status functions, inside ``${{ }}`` or bare, as
    ``if:`` allows. ``||`` and ``&&`` give an operand, as GitHub's do
    (``github.head_ref || github.sha``). Other text is kept, so
    ``ci-${{ github.ref }}`` reads as a string. A context value not given
    reads as GitHub's missing value, an empty string.
    """
    whole = re.fullmatch(r"\s*\$\{\{(.*)\}\}\s*", expression, re.DOTALL)
    if whole is None and "${{" in expression:
        return re.sub(
            r"\$\{\{(.*?)\}\}",
            lambda match: str(evaluate(match.group(1), values)),
            expression,
        )
    tokens = _tokens(whole.group(1) if whole else expression)
    position = 0

    def peek() -> str | None:
        return tokens[position] if position < len(tokens) else None

    def take() -> str:
        nonlocal position
        position += 1
        return tokens[position - 1]

    def either() -> Value:
        value = both()
        while peek() == "||":
            take()
            other = both()
            value = value or other
        return value

    def both() -> Value:
        value = compared()
        while peek() == "&&":
            take()
            other = compared()
            value = value and other
        return value

    def compared() -> Value:
        value = negated()
        if peek() in {"==", "!="}:
            equal = take() == "=="
            return (value == negated()) is equal
        return value

    def negated() -> Value:
        if peek() == "!":
            take()
            return not negated()
        if peek() == "(":
            take()
            value = either()
            assert take() == ")", expression
            return value
        atom = take()
        if atom.startswith("'"):
            return atom.strip("'")
        if atom in STATUS:
            return STATUS[atom]
        return values.get(atom.removeprefix("github."), "")

    value = either()
    assert position == len(tokens), expression
    return value


def _tokens(text: str) -> list[str]:
    """Split an expression into strings, operators, and names."""
    found: list[str] = []
    position = 0
    while text[position:].strip():
        match = _TOKEN.match(text, position)
        assert match, text[position:]
        found.append(match.group(match.lastgroup or ""))
        position = match.end()
    return found


def context(
    event: str,
    *,
    code: str = "true",
    sha: str = "abc",
    number: int = 1,
    shards: str = "",
) -> dict[str, str]:
    """``github.*`` for a run of ``event`` on the main branch.

    A pull request (``number``) comes from a branch (``head_ref``) and, by
    its changes job, changes ``code`` (``"true"``) or docs alone
    (``"false"``); its changed functions' mutants finish in one job, or
    leave ``shards`` (``"[1,2]"``).
    """
    values = {"event_name": event, "ref": "refs/heads/main", "sha": sha}
    if event == "pull_request":
        values |= {
            "ref": f"refs/pull/{number}/merge",
            "head_ref": "feature",
            "needs.changes.outputs.code": code,
            "needs.mutation-changed.outputs.shards": shards,
        }
    return values


def runs(job: dict[str, Any], values: dict[str, str], needed_ran: bool) -> bool:
    """Whether ``job`` runs: its condition, and its ``needs`` unless it says.

    A job is skipped when a job it needs, or one those need in turn, did
    not run, unless its condition calls a status function
    (``!cancelled()``), as GitHub decides: a condition without one is read
    as ``success() && ...``, and ``success()`` looks up the whole chain.
    """
    condition = job.get("if")
    if condition is None:
        return needed_ran
    if not any(function in condition for function in STATUS) and not needed_ran:
        return False
    return evaluate(str(condition), values) is True


def needs(job: dict[str, Any]) -> set[str]:
    """The jobs ``job`` waits for: ``needs`` is one name or a list."""
    wanted = job.get("needs", [])
    return {wanted} if isinstance(wanted, str) else set(wanted)


def running(event: str, *, code: str = "true", shards: str = "") -> set[str]:
    """The jobs a run of ``event`` starts (for a pull request, by its changes)."""
    values = context(event, code=code, shards=shards)
    decided: dict[str, bool] = {}
    chain: dict[str, bool] = {}  # The job, and every job above it, ran.
    pending = jobs()
    while len(decided) < len(pending):
        for name, job in pending.items():
            if name in decided or not needs(job) <= set(decided):
                continue
            above = all(chain[need] for need in needs(job))
            decided[name] = runs(job, values, above)
            chain[name] = decided[name] and above
    return {name for name, ran in decided.items() if ran}


def check_names(name: str, job: dict[str, Any]) -> Iterator[str]:
    """The checks a job reports: its name, once per matrix entry."""
    label = job.get("name", name)
    matrix = job.get("strategy", {}).get("matrix", {})
    match = re.search(r"\$\{\{ matrix\.(\w+) \}\}", label)
    if match is None:
        yield label
        return
    for value in matrix[match.group(1)]:
        yield label.replace(match.group(0), str(value))


def shards() -> dict[str, list[str]]:
    """Each shard of the mutation job, and the mutant names it runs."""
    matrix = jobs()["mutation"]["strategy"]["matrix"]["shard"]
    return {shard["name"]: shard["mutants"].split() for shard in matrix}


def mutated_modules() -> list[str]:
    """Every module with a function or class mutmut can mutate."""
    modules = []
    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text())
        if not any(
            isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
            for node in tree.body
        ):
            continue
        parts = path.relative_to(SOURCE).with_suffix("").parts
        modules.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return modules


@pytest.mark.reads_own_source
def test_every_mutated_module_is_in_exactly_one_shard() -> None:
    """No module is left out of the weekly run, or mutated twice."""
    patterns = [
        (shard, pattern) for shard, names in shards().items() for pattern in names
    ]
    assert len(shards()) == len(jobs()["mutation"]["strategy"]["matrix"]["shard"])
    for module in mutated_modules():
        mutant = f"{module}.x_f__mutmut_1"  # How mutmut names a mutant.
        matching = [
            shard for shard, pattern in patterns if fnmatchcase(mutant, pattern)
        ]
        assert len(matching) == 1, (module, matching)


@pytest.mark.reads_own_source
def test_every_pattern_names_a_module() -> None:
    """A pattern that matches nothing is a typo, or a module that moved."""
    modules = mutated_modules()
    for shard, names in shards().items():
        assert names, shard
        for pattern in names:
            assert any(
                fnmatchcase(f"{module}.x_f__mutmut_1", pattern) for module in modules
            ), (shard, pattern)


def test_the_weekly_run_has_a_concurrency_group_no_push_shares() -> None:
    """Only a pull request's new push cancels a run; main's are each kept.

    A release reuses the run of its commit's push to main, so none is ever
    cancelled, nor left pending behind another commit's.
    """
    concurrency = workflow()["concurrency"]
    group = {event: evaluate(concurrency["group"], context(event)) for event in EVENTS}
    assert len(set(group.values())) == len(EVENTS), group
    cancels = {
        event: evaluate(concurrency["cancel-in-progress"], context(event))
        for event in EVENTS
    }
    assert cancels == {
        "push": False,
        "pull_request": True,
        "schedule": False,
        "workflow_dispatch": False,
    }
    pushes = {evaluate(concurrency["group"], context("push", sha=sha)) for sha in "ab"}
    assert len(pushes) == 2
    reviews = {
        evaluate(concurrency["group"], context("pull_request", sha=sha)) for sha in "ab"
    }
    assert len(reviews) == 1
    # Two pull requests from branches of the same name (forks' "main").
    others = {
        evaluate(concurrency["group"], context("pull_request", number=number))
        for number in (1, 2)
    }
    assert len(others) == 2


def test_the_expression_reader_reads_what_github_would() -> None:
    """Operands, not booleans, from ``||`` and ``&&``; precedence; ``!``."""
    values = {"event_name": "push", "sha": "abc", "head_ref": ""}
    assert evaluate("github.head_ref || github.sha", values) == "abc"
    assert evaluate("${{ github.event_name == 'push' && 'yes' }}", values) == "yes"
    assert evaluate("!cancelled() && (github.sha == 'x' || 'y' != 'z')", values)
    assert evaluate("${{ !failure() && github.sha != 'abc' }}", values) is False
    assert evaluate("needs.changes.outputs.code != 'false'", values) is True
    assert evaluate("a-${{ github.sha }}-b", values) == "a-abc-b"


def test_each_event_starts_the_jobs_it_needs() -> None:
    """The weekly run mutates and audits; the rest check changes.

    A pull request that changes docs alone runs the cheap jobs, the docs
    job, and the test matrix, which skips its steps. Every push to main
    runs the whole suite: a release reuses that run.
    """
    every = set(jobs())
    assert running("schedule") == {"audit", "semgrep", "newest", "oldest"}
    sharded = {"mutation-changed-shard", "mutation-changed-summary"}
    mutating = {"mutation", "mutation-changed"} | sharded
    assert running("pull_request") == every - {"docs", "attest"} - mutating
    assert "mutation-changed" not in running("pull_request")
    assert running("pull_request", shards="[1,2]") == running("pull_request") | sharded
    assert running("pull_request", code="false") == {
        "changes",
        "docs",
        "docs-site",
        "lint",
        "test",
        "audit",
        "semgrep",
    }
    assert running("push") == every - {
        "mutation",
        "mutation-changed",
        "mutation-changed-shard",
        "mutation-changed-summary",
        "newest",
        "oldest",
        "changes",
        "docs",
    }
    assert running("workflow_dispatch") == every - {
        "changes",
        "docs",
        "attest",
        "mutation-changed",
        "mutation-changed-shard",
        "mutation-changed-summary",
    }


def test_a_docs_change_skips_the_test_matrix_steps_not_the_matrix() -> None:
    """Each check the ruleset names reports, so none waits forever.

    A job skipped by its condition reports success, but a matrix skipped
    whole reports one check under its unexpanded name; so the matrix runs,
    and every step of it is skipped for a docs-only change.
    """
    for name in running("pull_request", code="false"):
        job = jobs()[name]
        if "matrix" in job.get("strategy", {}):
            for step in job["steps"]:
                condition = step["if"]
                for code in ("true", "false"):
                    values = context("pull_request", code=code)
                    assert evaluate(condition, values) is (code == "true"), step
    for name in running("pull_request") - running("pull_request", code="false"):
        job = jobs()[name]
        assert "matrix" not in job.get("strategy", {}), name
        assert "changes" in needs(job), name


@pytest.mark.parametrize(
    ("paths", "code"),
    [
        ("", "false"),
        ("docs/tutorial.md\nREADME.md\nCHANGELOG.md\n", "false"),
        ("docs/adr/0081-x.md\ndocs/img/a.svg\n", "false"),
        ("docs/tutorial.md\nsrc/domainkit/clock.py\n", "true"),
        ("src/domainkit/management/templates/project/README.md\n", "true"),
        (".github/workflows/ci.yml\n", "true"),
        ("pyproject.toml\n", "true"),
        ("domainkit_tests/notes.md\n", "true"),
        ("M\tdocs/tutorial.md\nA\tREADME.md\n", "false"),
        ("D\tsrc/domainkit/http/guard.py\nA\tdocs/guard.py\n", "true"),
        ("R100\tsrc/domainkit/http/guard.py\tdocs/guard.py\n", "true"),
        ("R087\tdomainkit_tests/test_http.py\tdocs/test_http.py\n", "true"),
        ("R100\tdocs/guide.md\tsrc/domainkit/guide.md\n", "true"),
        ("R100\tdocs/old.md\tdocs/new.md\nC090\tREADME.md\tdocs/x.md\n", "false"),
        ('M\t"docs/\\303\\274.md"\n', "true"),
    ],
)
def test_only_docs_and_top_level_markdown_count_as_docs(paths: str, code: str) -> None:
    """Markdown in a package or the tests is code: templates ship in the wheel.

    Both sides of a rename or copy count: code moved into ``docs/`` left
    the package (SEC-10c-3). A path git quoted counts as code.
    """
    done = subprocess.run(  # noqa: S603 - the test interpreter and the repository's script.
        [sys.executable, str(CHANGED)],
        input=paths,
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout == f"code={code}\n"
    [step] = [
        each
        for each in jobs()["changes"]["steps"]
        if "changed.py" in each.get("run", "")
    ]
    assert "git diff --no-renames --name-status HEAD^1 HEAD" in step["run"]


def git(cwd: Path, *args: str) -> str:
    """Run git in ``cwd``, as a throwaway committer; return what it prints."""
    done = subprocess.run(  # noqa: S603 - git, fixed arguments.
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],  # noqa: S607 - git from PATH.
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


@pytest.mark.parametrize(
    ("moved", "edit"),
    [
        ("src/domainkit/outbound/guard.py", False),
        ("src/domainkit/outbound/guard.py", True),
        ("domainkit_tests/test_http.py", False),
    ],
)
def test_moving_code_into_the_docs_is_not_a_docs_change(
    tmp_path: Path, moved: str, edit: bool
) -> None:
    """The changes job's own command, on a pull request's merge commit.

    ``git diff --name-only`` reported a moved file under its new path
    alone, ``docs/...``: a pull request that moved a module (edited or
    not) or a test file into ``docs/`` skipped every test job
    (SEC-10c-3). Each such move must read as code.
    """
    [step] = [
        each
        for each in jobs()["changes"]["steps"]
        if "changed.py" in each.get("run", "")
    ]
    command = (
        step["run"]
        .replace(
            "python3 .github/scripts/changed.py", f'"{sys.executable}" "{CHANGED}"'
        )
        .replace('"$GITHUB_OUTPUT"', '"$OUTPUT"')
    )
    (tmp_path / Path(moved).parent).mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / moved).write_text((ROOT / moved).read_text(encoding="utf-8"))
    (tmp_path / "docs" / "index.md").write_text("# Docs\n")
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "checkout", "-qb", "change")
    target = f"docs/{Path(moved).name}"
    git(tmp_path, "mv", moved, target)
    if edit:
        with (tmp_path / target).open("a") as file:
            file.write("# edited\n")
    git(tmp_path, "commit", "-qam", "move")
    git(tmp_path, "checkout", "-q", "main")
    git(tmp_path, "merge", "-q", "--no-ff", "-m", "merge", "change")
    assert "R" in git(tmp_path, "diff", "--name-status", "-M", "HEAD^1", "HEAD")

    output = tmp_path / "output"
    subprocess.run(  # noqa: S603 - bash, and the workflow's own command.
        ["bash", "-eo", "pipefail", "-c", command],  # noqa: S607 - bash from PATH.
        cwd=tmp_path,
        env={**os.environ, "OUTPUT": str(output)},
        check=True,
    )

    assert output.read_text() == "code=true\n"


def test_a_shard_reports_its_score_before_the_job_limit() -> None:
    """The run is interrupted in time to summarise and upload what it found."""
    job = jobs()["mutation"]
    assert job["timeout-minutes"] < JOB_LIMIT_MINUTES
    steps = {step.get("name", step.get("uses", "")): step for step in job["steps"]}
    run = steps["Run the shard's mutants"]["run"]
    match = re.search(r"timeout --signal=INT --kill-after=(\d+)m (\d+)m ", run)
    assert match, run
    kill_after, budget = int(match.group(1)), int(match.group(2))
    assert budget + kill_after + 15 <= job["timeout-minutes"]  # Setup and report.
    summary = steps["Summarise the shard"]
    assert summary["if"] == "${{ !cancelled() }}"
    assert ".github/scripts/mutation_summary.py" in summary["run"]
    assert "GITHUB_STEP_SUMMARY" in summary["run"]
    upload = next(
        step
        for step in job["steps"]
        if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    assert upload["if"] == "${{ !cancelled() }}"
    assert set(upload["with"]["path"].split()) == {
        "mutmut-results.txt",
        "mutation-summary.json",
    }


def test_mutmut_copies_every_file_the_tests_read() -> None:
    """Every file a test reads, or a page links to, is in mutmut's copy.

    mutmut runs the suite in that copy, which holds ``source_paths``,
    ``pyproject.toml`` and ``also_copy``. A test reading anything else from
    the repository's root fails mutmut's first run of the suite, and with it
    every shard.
    """
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["mutmut"]
    copied = {"pyproject.toml"} | {
        path.rstrip("/") for path in [*config["source_paths"], *config["also_copy"]]
    }
    read = {
        match[1]
        for path in (ROOT / "domainkit_tests").rglob("*.py")
        for match in re.finditer(
            r'(?:\bROOT|parents\[1\])\s*/\s*"([^"/]+)', path.read_text(encoding="utf-8")
        )
    }
    assert read, "the pattern no longer finds what the tests read"
    # test_docs.py follows the pages' links to the repository's files.
    pages = [*(ROOT / "docs").rglob("*.md"), *ROOT.glob("*.md")]
    linked = {
        match[1]
        for page in pages
        for match in re.finditer(
            r"karimmattar/domainkit/(?:blob|tree)/main/([^/#)\s]+)",
            page.read_text(encoding="utf-8"),
        )
    }
    assert "LICENSE" in linked, "the pattern no longer finds what the pages link to"
    read |= linked
    assert read <= copied, f"add to [tool.mutmut] also_copy: {sorted(read - copied)}"


def test_a_hung_test_ends_the_suite_well_within_its_jobs_time() -> None:
    """Two minutes a test; thirty a job, forty-five for a suite under coverage.

    The suites of test and integration run under coverage, which follows the
    processes the tests start. Integration keeps its results on failure.
    """
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    options = config["tool"]["pytest"]["ini_options"]
    assert (options["timeout"], options["timeout_method"]) == (120, "thread")
    dev = config["dependency-groups"]["dev"]
    assert any(each.startswith("pytest-timeout ") for each in dev)
    for name in ("newest", "oldest"):
        assert jobs()[name]["timeout-minutes"] == 30
    for name in ("test", "integration"):
        assert jobs()[name]["timeout-minutes"] == 45
    steps = jobs()["integration"]["steps"]
    assert any(
        "--cov -rs --junitxml=junit.xml" in step.get("run", "") for step in steps
    )
    kept = [
        step
        for step in steps
        if step.get("if") == "always()"
        and step.get("uses", "").startswith("actions/upload-artifact@")
    ]
    assert [step["with"]["name"] for step in kept] == ["test-results-integration"]
    assert "junit.xml" in kept[0]["with"]["path"].split()


def test_the_main_ruleset_requires_every_job_that_checks_a_pull_request() -> None:
    """Rename a job and the ruleset, and versioning.md, must follow."""
    ruleset = json.loads((RULESETS / "main.json").read_text())
    [rule] = [
        rule for rule in ruleset["rules"] if rule["type"] == "required_status_checks"
    ]
    required = rule["parameters"]["required_status_checks"]
    assert {check["integration_id"] for check in required} == {ACTIONS_APP}
    contexts = [check["context"] for check in required]
    reviewed = running("pull_request") | running("pull_request", code="false")
    checked = {
        check
        for name in reviewed - ADVISORY
        for check in check_names(name, jobs()[name])
    }
    # CodeQL's job, from its own workflow (INFRA-21).
    checked |= set(check_names("analyze", jobs("codeql.yml")["analyze"]))
    assert "codeql" in checked
    assert sorted(contexts) == sorted(checked)
    versioning = (ROOT / "docs" / "versioning.md").read_text()
    for check in contexts:
        assert f"`{check}`" in versioning, check


def test_the_rulesets_hold_without_an_everyday_bypass() -> None:
    """Admins bypass main only in a pull request; nobody moves a release tag.

    The maintenance branches 2.x and 3.0.x, which release as main does, are
    held to the same ruleset (release_branch.py).
    """
    main = json.loads((RULESETS / "main.json").read_text())
    assert {actor["bypass_mode"] for actor in main["bypass_actors"]} == {"pull_request"}
    assert main["conditions"]["ref_name"] == {
        "include": ["~DEFAULT_BRANCH", "refs/heads/2.x", "refs/heads/3.0.x"],
        "exclude": [],
    }
    assert {"deletion", "non_fast_forward", "pull_request"} <= {
        rule["type"] for rule in main["rules"]
    }
    # A new high or critical CodeQL alert, or an error, stops the merge.
    [scanning] = [rule for rule in main["rules"] if rule["type"] == "code_scanning"]
    assert scanning["parameters"]["code_scanning_tools"] == [
        {
            "tool": "CodeQL",
            "security_alerts_threshold": "high_or_higher",
            "alerts_threshold": "errors",
        }
    ]
    tags = json.loads((RULESETS / "release-tags.json").read_text())
    assert tags["bypass_actors"] == []
    assert tags["conditions"]["ref_name"]["include"] == ["refs/tags/v*"]
    assert {rule["type"] for rule in tags["rules"]} == {
        "update",
        "deletion",
        "non_fast_forward",
    }
    creation = json.loads((RULESETS / "release-tag-creation.json").read_text())
    assert creation["conditions"] == tags["conditions"]
    assert [rule["type"] for rule in creation["rules"]] == ["creation"]


@pytest.mark.parametrize("name", sorted(path.name for path in WORKFLOWS.glob("*.yml")))
def test_actions_are_pinned_to_commits_and_tokens_only_read(name: str) -> None:
    """Every action by a full commit SHA; write access only where it is used."""
    assert workflow(name)["permissions"] == {"contents": "read"}
    for job_name, job in jobs(name).items():
        for step in job.get("steps", []):
            uses = step.get("uses")
            if uses is not None:
                # owner/repo, or an action in a folder of it, at a commit.
                assert re.fullmatch(r"[\w.-]+/[\w.-]+(/[\w.-]+)*@[0-9a-f]{40}", uses), (
                    uses
                )
        if name == "ci.yml" and job_name != "attest":
            assert "permissions" not in job, job_name
    granted = {
        job_name: job["permissions"]
        for job_name, job in jobs(name).items()
        if "permissions" in job
    }
    if name == "release.yml":
        assert granted == {
            "ci": {"contents": "read", "actions": "read"},
            "publish": {
                "actions": "read",
                "attestations": "read",
                "id-token": "write",
            },
        }
    if name == "codeql.yml":
        assert granted == {"analyze": {"contents": "read", "security-events": "write"}}
    if name == "docs.yml":
        assert granted == {"deploy": {"pages": "write", "id-token": "write"}}
    if name == "scorecard.yml":
        assert granted == {
            "analysis": {
                "contents": "read",
                "actions": "read",
                "security-events": "write",
                "id-token": "write",
            }
        }


def test_the_run_that_builds_the_files_attests_them() -> None:
    """Provenance for the wheel and sdist, the bill of materials for the wheel.

    The run that built them attests them, so the provenance names it
    (ci.yml, on a push to main), not the release that only downloads them.
    Only that job, which checks out nothing, may mint an OIDC token or write
    attestations, and never for a pull request.
    """
    attest = jobs()["attest"]
    assert attest["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
    }
    assert set(attest["needs"]) == {"build", "sbom"}
    assert attest["if"] == (
        "${{ !cancelled() && !failure() && github.event_name == 'push' }}"
    )
    assert running("pull_request") & {"attest"} == set()
    assert not any("checkout" in step.get("uses", "") for step in attest["steps"])
    assert not any("run" in step for step in attest["steps"])
    attested = [
        step["with"]
        for step in attest["steps"]
        if step.get("uses", "").startswith("actions/attest@")
    ]
    assert attested == [
        {"subject-path": "dist/*"},
        {"subject-path": "dist/*.whl", "sbom-path": "sbom/sbom.cdx.json"},
    ]


def test_releases_publish_only_attested_files() -> None:
    """The release checks both attestations of every file before publishing.

    Signed by ci.yml on the tagged commit's release branch (main, or 2.x),
    at that commit; the release attests nothing itself.
    """
    release = jobs("release.yml")
    assert "attest" not in release
    assert set(release["publish"]["needs"]) == {"tag", "ci", "audit"}
    [check] = [
        step
        for step in release["publish"]["steps"]
        if "gh attestation verify" in step.get("run", "")
    ]
    publishing = [step.get("uses", "") for step in release["publish"]["steps"]]
    assert release["publish"]["steps"].index(check) < next(
        index
        for index, uses in enumerate(publishing)
        if uses.startswith("pypa/gh-action-pypi-publish@")
    )
    script = check["run"]
    assert script.count("gh attestation verify") == 2
    for option in (
        '--signer-workflow "$REPO/.github/workflows/ci.yml"',
        '--source-ref "refs/heads/$BRANCH"',
        '--source-digest "$SHA"',
        "--deny-self-hosted-runners",
        "--predicate-type https://cyclonedx.org/bom",
    ):
        assert option in script, option
    assert check["env"]["SHA"] == "${{ github.sha }}"
    assert check["env"]["BRANCH"] == "${{ needs.tag.outputs.branch }}"


def test_the_bill_of_materials_is_one_attest_takes() -> None:
    """A CycloneDX JSON document of the built wheel, uploaded as ``sbom``.

    actions/attest takes a CycloneDX document only with a bomFormat, a
    specVersion and a serialNumber, which --output-reproducible leaves out:
    v0.9.2's release failed there.
    """
    sbom = jobs()["sbom"]
    assert "build" in needs(sbom)
    written = next(
        step["run"] for step in sbom["steps"] if "cyclonedx-py" in step.get("run", "")
    )
    assert "--of JSON" in written
    assert "--output-reproducible" not in written
    upload = sbom["steps"][-1]
    assert upload["with"]["name"] == "sbom"
    assert upload["with"]["path"] == "sbom.cdx.json"


def test_releases_reuse_mains_green_run_of_the_tagged_commit() -> None:
    """Nothing runs twice: the tag's push-to-main run must have passed.

    Passed the checks the ruleset requires, and attest (required_jobs.py),
    not the run's own conclusion, which counts the advisory jobs (INFRA-14).
    Its dist and sbom artifacts, attested by that run, are what is
    published; only the audit runs again, as CI's audit job does, since an
    advisory can appear after main's run, and then over the published
    ranges (INFRA-21).
    """
    release = jobs("release.yml")
    assert "workflow_call" not in (WORKFLOWS / "ci.yml").read_text()
    assert all("uses" not in job for job in release.values())
    [checkout, find] = release["ci"]["steps"]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {
        "persist-credentials": False,
        "sparse-checkout": ".github",
    }
    script = find["run"]
    for option in (
        "--workflow ci.yml",
        '--branch "$BRANCH"',
        "--event push",
        '--commit "$SHA"',
    ):
        assert option in script, option
    assert find["env"]["SHA"] == "${{ github.sha }}"
    assert find["env"]["BRANCH"] == "${{ needs.tag.outputs.branch }}"
    assert release["ci"]["needs"] == "tag"
    assert release["tag"]["outputs"] == {"branch": "${{ steps.branch.outputs.branch }}"}
    [branch] = [step for step in release["tag"]["steps"] if step.get("id") == "branch"]
    assert branch["run"] == (
        'branch="$(python3 .github/scripts/release_branch.py "$TAG")"\n'
        'echo "branch=$branch" >> "$GITHUB_OUTPUT"\n'
    )
    assert "--json conclusion" not in script
    assert "--json status,jobs > run.json" in script
    assert (
        "python3 .github/scripts/required_jobs.py .github/rulesets/main.json < run.json"
    ) in script
    assert release["ci"]["outputs"] == {"run-id": "${{ steps.run.outputs.id }}"}
    downloads = [
        step["with"]
        for step in release["publish"]["steps"]
        if step.get("uses", "").startswith("actions/download-artifact@")
    ]
    assert [each["name"] for each in downloads] == ["dist"]
    for each in downloads:
        assert each["run-id"] == "${{ needs.ci.outputs.run-id }}"
        assert each["github-token"] == "${{ github.token }}"
    for name in ("dist", "sbom"):
        [upload] = [
            step["with"]
            for step in jobs()["build" if name == "dist" else "sbom"]["steps"]
            if step.get("uses", "").startswith("actions/upload-artifact@")
            and step["with"]["name"] == name
        ]
        assert upload["retention-days"] == 90
    audit = jobs()["audit"]["steps"]
    assert release["audit"]["steps"][: len(audit)] == audit
    [ranges] = release["audit"]["steps"][len(audit) :]
    assert ranges["name"] == "Audit what the published ranges resolve to today"
    assert (
        '.ranges/bin/python -m pip install "$(ls dist/*.whl)[$extras]"'
        in (ranges["run"])
    )
    assert "--path" in ranges["run"]
    assert "--group" not in ranges["run"]


def test_the_docs_job_runs_every_test_that_reads_the_docs() -> None:
    """A docs-only change runs each test module that opens a docs file.

    Those are the modules that join the repository's root to ``docs`` or a
    top-level Markdown file; a run with an audit hook on ``open`` found the
    same four (October 2026), 0.12 added the recipes' (DOCS-05), 0.13
    the upgrade guide's proof, which reads the changelog (SEC-13c-1),
    0.15 the fintech page's, which checks the tests it names (FIN-74),
    1.0 the problem codes' page's (DSGN-20), and 2.5 the testing page's
    example of an act authorized in a test (user report A17).
    """
    reading = re.compile(r'(?:ROOT|parents\[1\])\s*/\s*"(?:docs|[A-Za-z]+\.md)"')
    readers = {
        f"domainkit_tests/{path.name}"
        for path in (ROOT / "domainkit_tests").glob("test_*.py")
        if reading.search(path.read_text(encoding="utf-8"))
    }
    [command] = [
        step["run"]
        for step in jobs()["docs"]["steps"]
        if "pytest" in step.get("run", "")
    ]
    assert set(re.findall(r"domainkit_tests/\S+\.py", command)) == readers
    assert len(readers) == 11


def test_the_suite_runs_on_every_core() -> None:
    """pytest-xdist in the dev group; ``-n auto`` wherever the suite runs whole."""
    dev = tomllib.loads((ROOT / "pyproject.toml").read_text())["dependency-groups"][
        "dev"
    ]
    assert any(each.startswith("pytest-xdist ") for each in dev)
    for name in ("test", "integration", "newest", "oldest", "docs"):
        commands = [
            step["run"]
            for step in jobs()[name]["steps"]
            if "pytest" in step.get("run", "")
        ]
        assert commands, name
        assert all("pytest -n auto" in command for command in commands), name


def test_renovate_sees_every_image_ci_starts() -> None:
    """Each docker run image is pinned to a digest and matched by Renovate."""
    text = (WORKFLOWS / "ci.yml").read_text()
    services = {
        service["image"]
        for job in jobs().values()
        for service in job.get("services", {}).values()
    }
    pinned = re.findall(r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}", text)
    started = set(pinned) - services
    assert len(started) == 8, started
    config = json.loads((ROOT / "renovate.json").read_text())
    [manager] = [
        each
        for each in config["customManagers"]
        if each.get("depTypeTemplate") == "docker-run"
    ]
    [pattern] = manager["matchStrings"]
    found = {
        f"{m['depName']}:{m['currentValue']}@{m['currentDigest']}"
        for m in re.finditer(pattern.replace("(?<", "(?P<"), text)
    }
    assert found == started


def meta(directory: Path, exit_codes: dict[str, int | None]) -> None:
    """Write a mutmut meta file holding ``exit_codes``."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "module.py.meta").write_text(
        json.dumps(
            {
                "exit_code_by_key": exit_codes,
                "durations_by_key": {},
                "estimated_durations_by_key": {},
            }
        )
    )


def summarise(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run the mutation summary in ``cwd``."""
    return subprocess.run(  # noqa: S603 - the test interpreter and the repository's script.
        [sys.executable, str(SUMMARY), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_shard_summary_scores_only_its_own_mutants(tmp_path: Path) -> None:
    """Killed, timed out and type-caught count as caught; skipped are left out."""
    meta(
        tmp_path / "mutants" / "src" / "domainkit",
        {
            "domainkit.a.x_f__mutmut_1": 1,  # killed
            "domainkit.a.x_f__mutmut_2": 0,  # survived
            "domainkit.a.x_f__mutmut_3": 36,  # timeout
            "domainkit.a.x_f__mutmut_4": 37,  # caught by type check
            "domainkit.a.x_f__mutmut_5": 34,  # skipped
            "domainkit.a.x_f__mutmut_6": 33,  # no tests
            "domainkit.b.x_g__mutmut_1": None,  # another shard's, never run
        },
    )

    done = summarise(tmp_path, "a", "domainkit.a.*")

    assert done.returncode == 0, done.stderr
    result = json.loads((tmp_path / "mutation-summary.json").read_text())
    assert result == {
        "shard": "a",
        "mutants": 6,
        "counts": {
            "caught by type check": 1,
            "killed": 1,
            "no tests": 1,
            "skipped": 1,
            "survived": 1,
            "timeout": 1,
        },
        "score": 60.0,
        "complete": True,
    }
    assert (tmp_path / "mutmut-results.txt").read_text() == (
        "domainkit.a.x_f__mutmut_2: survived\ndomainkit.a.x_f__mutmut_6: no tests\n"
    )
    assert "### Mutation shard `a`" in done.stdout
    assert "6 mutants; score 60.0%" in done.stdout
    assert "| killed | 1 |" in done.stdout
    assert "2 mutants no test caught" in done.stdout
    assert "Incomplete" not in done.stdout


def test_a_shard_that_ran_out_of_time_fails_its_summary(tmp_path: Path) -> None:
    """Mutants never checked, or interrupted, mean no baseline: exit 1."""
    meta(
        tmp_path / "mutants",
        {
            "domainkit.a.x_f__mutmut_1": 1,
            "domainkit.a.x_f__mutmut_2": 2,  # interrupted
            "domainkit.a.x_f__mutmut_3": None,
        },
    )

    done = summarise(tmp_path, "a", "domainkit.a.*")

    assert done.returncode == 1
    result = json.loads((tmp_path / "mutation-summary.json").read_text())
    assert result["complete"] is False
    assert result["score"] == 100.0
    assert "**Incomplete:** 2 of 3 mutants were never checked" in done.stdout
    assert (tmp_path / "mutmut-results.txt").read_text() == ""


def test_a_shard_with_no_mutants_fails_its_summary(tmp_path: Path) -> None:
    """A pattern that matched nothing scores nothing, and says so."""
    (tmp_path / "mutants").mkdir()

    done = summarise(tmp_path, "a", "domainkit.a.*")

    assert done.returncode == 1
    assert "score n/a" in done.stdout
    assert summarise(tmp_path, "a").returncode == 2  # No pattern.
    assert summarise(tmp_path, "a", "--lived-fails").returncode == 2
    assert summarise(tmp_path).returncode == 2  # No shard.


def test_a_changed_functions_summary_fails_on_a_mutant_that_lived(
    tmp_path: Path,
) -> None:
    """``--lived-fails``: complete, but a mutant lived, is a failure too."""
    root = tmp_path / "mutants" / "src" / "domainkit"
    meta(root, {"domainkit.a.x_f__mutmut_1": 1, "domainkit.a.x_f__mutmut_2": 0})

    lived = summarise(tmp_path, "changed", "--lived-fails", "domainkit.a.*")
    weekly = summarise(tmp_path, "changed", "domainkit.a.*")
    meta(root, {"domainkit.a.x_f__mutmut_1": 1, "domainkit.a.x_f__mutmut_2": 36})
    caught = summarise(tmp_path, "changed", "--lived-fails", "domainkit.a.*")

    assert (lived.returncode, weekly.returncode, caught.returncode) == (1, 0, 0)
    assert "1 mutants no test caught" in lived.stdout
    assert "domainkit.a.x_f__mutmut_2: survived" in lived.stdout
    assert json.loads((tmp_path / "mutation-summary.json").read_text())["score"] == 100


def floors(cwd: Path, pyproject: str) -> subprocess.CompletedProcess[str]:
    """Run the floors script on ``pyproject`` written in ``cwd``."""
    (cwd / "pyproject.toml").write_text(pyproject)
    return subprocess.run(  # noqa: S603 - the test interpreter and the repository's script.
        [sys.executable, str(FLOORS)],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def test_every_range_has_a_floor_the_oldest_job_pins() -> None:
    """Each dependency and extra, once, at the version its range starts at."""
    done = subprocess.run(  # noqa: S603 - the test interpreter and the repository's script.
        [sys.executable, str(FLOORS), str(ROOT / "pyproject.toml")],
        capture_output=True,
        text=True,
        check=True,
    )
    pinned = dict(line.split("==") for line in done.stdout.splitlines())
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    declared = list(project["dependencies"])
    for extra in project["optional-dependencies"].values():
        declared += extra
    names = {re.split(r"[\s(\[;>=<]", each, maxsplit=1)[0].lower() for each in declared}
    assert set(pinned) == names
    assert pinned["fastapi"] == "0.143.1"
    assert pinned["grpcio"] == "1.66.2"  # The first with Python 3.13 wheels.
    assert "python .github/scripts/floors.py > floors.txt" in str(
        jobs()["oldest"]["steps"]
    )


def test_the_floors_script_reads_each_form_and_refuses_none(tmp_path: Path) -> None:
    """Poetry's parentheses, extras and markers; no floor, or two, is an error."""
    done = floors(
        tmp_path,
        "[project]\n"
        'dependencies = ["a[x] (>=1.2,<2)", "b>=0.3; python_version<\'4\'"]\n'
        '[project.optional-dependencies]\nc = ["c (>=5.0.0)", "b>=0.3"]\n',
    )
    assert (done.returncode, done.stdout) == (0, "a==1.2\nb==0.3\nc==5.0.0\n")
    done = floors(
        tmp_path,
        '[project]\ndependencies = ["a (<2)"]\n[project.optional-dependencies]\n',
    )
    assert done.returncode == 1
    assert "no >= floor in 'a (<2)'" in done.stderr
    done = floors(
        tmp_path,
        '[project]\ndependencies = ["a>=1"]\n'
        '[project.optional-dependencies]\nx = ["a>=2"]\n',
    )
    assert done.returncode == 1
    assert "a has two floors: 1 and 2" in done.stderr


def test_the_docs_site_builds_strictly_beside_the_tests() -> None:
    """Links and public names checked; the docs group only; nothing waits for it."""
    job = jobs()["docs-site"]
    runs = [step.get("run", "") for step in job["steps"]]
    assert "needs" not in job
    assert "poetry sync --only docs --no-root" in runs
    assert "poetry run mkdocs build --strict --site-dir site" in runs
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    docs = config["dependency-groups"]["docs"]
    assert sorted(re.split(r"[\s(]", each, maxsplit=1)[0] for each in docs) == [
        "mkdocs-material",
        "mkdocstrings-python",
    ]
    site = yaml.safe_load((ROOT / "mkdocs.yml").read_text())
    assert site["strict"] is True
    assert site["hooks"] == ["docs/hooks/site.py"]
    assert set(site["validation"].values()) == {"warn"}  # Failures, under --strict.


PAGES_URL = "https://karimmattar.github.io/domainkit/"


def test_the_docs_site_is_published_from_release_tags_only() -> None:
    """The newest final release, if release.yml's tag checks pass it, is published.

    Whatever tag started the run, it publishes the newest final release, so
    a run dropped while it waited leaves nothing out. Its tag job makes
    release.yml's checks of that tag, every tag of a newer version left
    out; the site is built as CI's docs-site job builds it; the deploy job
    deploys that artifact and nothing else, and no job reads a secret (ADR
    0189).
    """
    text = (WORKFLOWS / "docs.yml").read_text()
    docs: dict[object, Any] = yaml.safe_load(text)
    assert docs[True] == {"push": {"tags": ["v*"]}}  # YAML 1.1 reads "on" as True.
    assert docs["concurrency"] == {"group": "pages", "cancel-in-progress": False}
    assert "secrets." not in text
    found = docs["jobs"]
    assert list(found) == ["newest", "tag", "site", "deploy"]
    tag = "${{ needs.newest.outputs.tag }}"

    newest = found["newest"]
    assert newest["outputs"] == {"tag": "${{ steps.newest.outputs.tag }}"}
    [find] = [step["run"] for step in newest["steps"] if step.get("id") == "newest"]
    assert 'tag="$(python3 .github/scripts/newest_release.py)"' in find

    def checks(job: dict[str, Any]) -> dict[str, str]:
        return {
            step["name"]: step["run"]
            for step in job["steps"]
            if step.get("name", "").startswith("Check that the ")
        }

    judged = found["tag"]
    assert (judged["needs"], judged["if"]) == (
        "newest",
        "needs.newest.outputs.tag != ''",
    )
    released = checks(jobs("release.yml")["tag"])
    assert len(released) == 3
    release_check = 'python3 .github/scripts/release_check.py "$TAG"'
    [last] = [name for name, run in released.items() if run == release_check]
    [on_branch] = [name for name, run in released.items() if "release_branch" in run]
    # The same checks; this run's own scripts, release_check.py without
    # newer tags; the branch is judged, not read.
    assert checks(judged) == released | {
        on_branch: 'python3 "$RUNNER_TEMP/scripts/release_branch.py" "$TAG"',
        last: 'python3 "$RUNNER_TEMP/scripts/release_check.py" "$TAG" --as-pushed',
    }
    assert all(
        step["env"] == {"TAG": tag}
        for step in judged["steps"]
        if step.get("name", "").startswith("Check")
    )

    site = found["site"]
    assert site["needs"] == ["newest", "tag"]
    assert site["steps"][0]["with"]["ref"] == f"refs/tags/{tag}"
    built = [step["run"] for step in site["steps"] if "run" in step]
    reviewed = [step["run"] for step in jobs()["docs-site"]["steps"] if "run" in step]
    assert built == reviewed  # The docs group alone, and --strict.
    [upload] = [
        step for step in site["steps"] if "upload-pages" in step.get("uses", "")
    ]
    assert upload["with"] == {"path": "site/"}

    deploy = found["deploy"]
    assert deploy["needs"] == "site"
    assert deploy["environment"]["name"] == "github-pages"
    assert [step["uses"].split("@")[0] for step in deploy["steps"]] == [
        "actions/deploy-pages"
    ]
    site_config = yaml.safe_load((ROOT / "mkdocs.yml").read_text())
    assert site_config["site_url"] == PAGES_URL


def test_the_site_shows_the_newest_final_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pre-release does not count; nor does a name that is not a version."""
    script = load_script("newest_release", monkeypatch)
    tags = ["v2.8.0", "v2.8.1", "v2.9.0rc1", "notes", "v2.9", "v\u0663.0.0"]
    assert script.newest(tags) == "v2.8.1"  # 2.9 has no final yet.
    assert script.newest([*tags, "v2.9.0"]) == "v2.9.0"
    assert script.newest([*tags, "v2.9.0", "v2.8.2"]) == "v2.9.0"  # An older line.
    assert script.newest(["v2.9.0rc1", "notes"]) is None
    assert script.key("\u0663.0.0") is None  # ASCII digits only.


def test_the_newest_release_is_read_from_the_tags(tmp_path: Path) -> None:
    """The script prints the newest final release, or nothing."""
    git(tmp_path, "init", "-q")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "first")
    script = ROOT / ".github" / "scripts" / "newest_release.py"

    def printed() -> str:
        done = subprocess.run(  # noqa: S603 - the test interpreter and the script.
            [sys.executable, str(script)],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout

    git(tmp_path, "tag", "v1.0.0rc1")
    assert printed() == "\n"
    for name in ("v1.0.0", "v1.1.0", "v2.0.0rc1"):
        git(tmp_path, "tag", name)
    assert printed() == "v1.1.0\n"


def test_a_release_is_judged_again_without_the_newer_tags(tmp_path: Path) -> None:
    """A later line's pre-release refuses the release, unless ``--as-pushed``."""
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n')
    (tmp_path / "CHANGELOG.md").write_text(
        "## [Unreleased]\n\n## [1.0.0] - 2026-11-02\n"
    )
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "Release 1.0.0")
    for name in ("v1.0.0", "v2.0.0rc1", "notes"):
        git(tmp_path, "tag", name)

    def release(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - the test interpreter and the script.
            [sys.executable, str(RELEASE_CHECK), *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )

    pushed = release("v1.0.0")
    assert (pushed.returncode, pushed.stdout) == (
        1,
        "v2.0.0rc1 exists, and 1.0.0 is not newer\n",
    )
    assert release("v1.0.0", "--as-pushed").returncode == 0
    mismatched = release("v1.0.1", "--as-pushed")
    assert mismatched.stdout.startswith("v1.0.1 does not match version 1.0.0")


def released(tmp_path: Path, version: str) -> None:
    """Commit the release of ``version``, as docs/versioning.md makes one."""
    (tmp_path / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n')
    (tmp_path / "CHANGELOG.md").write_text(
        f"## [Unreleased]\n\n## [{version}] - 2026-11-02\n"
    )
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", f"Release {version}")


def scripted(tmp_path: Path, script: str, *args: str) -> tuple[int, str]:
    """Run ``.github/scripts/<script>`` in ``tmp_path``: its exit code and output."""
    done = subprocess.run(  # noqa: S603 - the test interpreter and the script.
        [sys.executable, str(ROOT / ".github" / "scripts" / script), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout


def flat(path: Path) -> str:
    """The text of ``path``, its words joined by one space, without ``#``."""
    return " ".join(path.read_text(encoding="utf-8").replace("#", " ").split())


ADR_0189 = next((ROOT / "docs" / "adr").glob("0189-*.md"))


def test_as_pushed_leaves_out_a_newer_tag_pushed_before_the_release(
    tmp_path: Path,
) -> None:
    """Every tag of a newer version is left out, whenever it was pushed.

    ``--as-pushed`` reads versions, not when a tag was pushed: a later
    line's pre-release tagged before the release refused it in release.yml,
    and passes it here. The workflow, ADR 0189, versioning.md, and the
    changelog say so, where they said "as when its tag was pushed" (audit
    A28-DX-02).
    """
    git(tmp_path, "init", "-q", "-b", "main")
    released(tmp_path, "1.0.0")
    for name in ("v2.0.0rc1", "v1.0.0"):  # The pre-release first.
        git(tmp_path, "tag", name)

    assert scripted(tmp_path, "release_check.py", "v1.0.0") == (
        1,
        "v2.0.0rc1 exists, and 1.0.0 is not newer\n",
    )
    assert scripted(tmp_path, "release_check.py", "v1.0.0", "--as-pushed") == (0, "")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    # The entry that added docs.yml, under [Unreleased] or the release since.
    [entry] = [
        each
        for each in re.split(r"^- ", changelog, flags=re.MULTILINE)
        if each.startswith("`.github/workflows/docs.yml` publishes")
    ]
    told = {
        "docs.yml": flat(WORKFLOWS / "docs.yml"),
        "ADR 0189": flat(ADR_0189),
        "versioning.md": flat(ROOT / "docs" / "versioning.md"),
        "CHANGELOG.md": " ".join(entry.split()),
        "release_check.py": flat(RELEASE_CHECK),
    }
    assert [name for name, text in told.items() if "when it was pushed" in text] == []
    assert [name for name, text in told.items() if "when its tag was" in text] == []
    said = "every tag of a newer version"
    assert [name for name, text in told.items() if said not in text] == []


def test_a_tag_releases_only_from_main_or_a_2x_version_on_2x(tmp_path: Path) -> None:
    """A tag on main releases any version, on 2.x a 2.x one, elsewhere none.

    Once 3.0's breaking changes reach main, the last 2.x minor's fixes are
    released from the 2.x maintenance branch (docs/versioning.md), whose
    CI run and attestations release.yml then reads.
    """
    git(tmp_path, "init", "-q", "-b", "main")
    released(tmp_path, "2.16.0")
    base = git(tmp_path, "rev-parse", "HEAD").strip()
    git(tmp_path, "tag", "v2.16.0")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", base)

    def judged(commit: str, tag: str) -> tuple[int, str]:
        git(tmp_path, "checkout", "-q", "--detach", commit)
        return scripted(tmp_path, "release_branch.py", tag)

    # No 2.x branch yet: main's commit is main's.
    assert judged(base, "v2.16.0") == (0, "main\n")
    git(tmp_path, "update-ref", "refs/remotes/origin/2.x", base)
    assert judged(base, "v2.16.0") == (0, "main\n")  # Both hold it: main.

    git(tmp_path, "checkout", "-q", "-b", "2.x", base)
    released(tmp_path, "2.16.1")
    patch = git(tmp_path, "rev-parse", "HEAD").strip()
    git(tmp_path, "update-ref", "refs/remotes/origin/2.x", patch)
    git(tmp_path, "checkout", "-q", "-b", "next", base)
    released(tmp_path, "3.0.0")
    major = git(tmp_path, "rev-parse", "HEAD").strip()
    git(tmp_path, "update-ref", "refs/remotes/origin/main", major)
    git(tmp_path, "tag", "v3.0.0", major)

    assert judged(major, "v3.0.0") == (0, "main\n")
    assert judged(patch, "v2.16.1") == (0, "2.x\n")
    # A patch of the older line may follow the newer line's tags.
    assert scripted(tmp_path, "release_check.py", "v2.16.1") == (0, "")
    # A 3.x version on 2.x is refused, and so is a commit no branch holds.
    git(tmp_path, "checkout", "-q", "-b", "wrong", patch)
    released(tmp_path, "3.0.1")
    wrong = git(tmp_path, "rev-parse", "HEAD").strip()
    git(tmp_path, "update-ref", "refs/remotes/origin/2.x", wrong)
    assert judged(wrong, "v3.0.1") == (1, "")
    git(tmp_path, "update-ref", "refs/remotes/origin/2.x", patch)
    git(tmp_path, "checkout", "-q", "-b", "stray", patch)
    released(tmp_path, "2.16.2")
    stray = git(tmp_path, "rev-parse", "HEAD").strip()
    assert judged(stray, "v2.16.2") == (1, "")
    git(tmp_path, "update-ref", "-d", "refs/remotes/origin/2.x")
    assert judged(patch, "v2.16.1") == (1, "")
    # A 3.0 patch on 3.0.x, once main moved on to 3.1; a 3.1 tag there is refused.
    git(tmp_path, "checkout", "-q", "-b", "3.0.x", major)
    released(tmp_path, "3.0.1")
    fix = git(tmp_path, "rev-parse", "HEAD").strip()
    git(tmp_path, "update-ref", "refs/remotes/origin/3.0.x", fix)
    assert judged(fix, "v3.0.1") == (0, "3.0.x\n")
    git(tmp_path, "checkout", "-q", "-b", "minor", fix)
    released(tmp_path, "3.1.0")
    minor = git(tmp_path, "rev-parse", "HEAD").strip()
    git(tmp_path, "update-ref", "refs/remotes/origin/3.0.x", minor)
    assert judged(minor, "v3.1.0") == (1, "")


def test_the_release_branches_are_main_2x_and_30x(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The branches: main first, for any version; 2.x for 2.x; 3.0.x for 3.0.x.

    CI and CodeQL run on pushes to each, as a release reuses that run;
    Renovate proposes only vulnerability fixes on the maintenance branches.
    """
    script = load_script("release_branch", monkeypatch)
    assert dict(script.BRANCHES) == {"main": None, "2.x": (2,), "3.0.x": (3, 0)}
    asked: list[str] = []

    def holds(*names: str) -> object:
        def held(name: str) -> bool:
            asked.append(name)
            return name in names

        return held

    assert script.branch("2.16.1", holds("main", "2.x")) == "main"
    assert asked == ["main"]
    assert script.branch("2.16.1", holds("2.x")) == "2.x"
    assert script.branch("2.17.0rc1", holds("2.x")) == "2.x"
    assert script.branch("3.0.0", holds("2.x")) is None
    assert script.branch("1.8.1", holds("2.x")) is None
    assert script.branch("2.16", holds("main")) is None  # Not a version.
    assert script.branch("3.0.2", holds("3.0.x")) == "3.0.x"
    assert script.branch("3.0.2", holds("main", "3.0.x")) == "main"
    assert script.branch("3.1.0", holds("3.0.x")) is None
    assert script.branch("2.17.1", holds("3.0.x")) is None
    assert script.branch("30.0.1", holds("3.0.x")) is None
    for workflow in ("ci.yml", "codeql.yml"):
        on: dict[str, Any] = yaml.safe_load((WORKFLOWS / workflow).read_text())[True]
        assert on["push"] == {"branches": ["main", "2.x", "3.0.x"]}, workflow
    # Renovate: vulnerability fixes only on 2.x, as the support table says.
    renovate = json.loads((ROOT / "renovate.json").read_text())
    assert renovate["baseBranchPatterns"] == ["main", "2.x", "3.0.x"]
    assert renovate["vulnerabilityAlerts"]["enabled"] is True
    assert renovate["packageRules"][-1] == {
        "description": renovate["packageRules"][-1]["description"],
        "matchBaseBranches": ["2.x", "3.0.x"],
        "enabled": False,
    }
    coverage = jobs()["coverage"]["steps"]
    [changed] = [
        step for step in coverage if "changed_coverage.py" in step.get("run", "")
    ]
    assert changed["if"] == (
        "github.event_name == 'pull_request' "
        "&& (github.base_ref == 'main' || github.base_ref == '2.x' "
        "|| github.base_ref == '3.0.x')"
    )


def test_a_stray_final_tag_freezes_the_site_as_it_blocks_releases(
    tmp_path: Path,
) -> None:
    """The site's release is the newest final tag, a release or not.

    A stray ``v9.0.0`` is taken for the newest release by every run of
    docs.yml, and its checks refuse it, so nothing is published until it is
    deleted; release.yml refuses each new minor release while it is there.
    ADR 0189 says so (audit A28-DX-02).
    """
    git(tmp_path, "init", "-q", "-b", "main")
    released(tmp_path, "1.0.0")
    for name in ("v1.0.0", "v9.0.0"):  # The second, by mistake.
        git(tmp_path, "tag", name)
    assert scripted(tmp_path, "newest_release.py") == (0, "v9.0.0\n")
    stray = scripted(tmp_path, "release_check.py", "v9.0.0", "--as-pushed")
    assert stray[0] == 1
    assert stray[1].startswith("v9.0.0 does not match version 1.0.0")

    released(tmp_path, "1.1.0")
    git(tmp_path, "tag", "v1.1.0")
    assert scripted(tmp_path, "newest_release.py") == (0, "v9.0.0\n")
    assert scripted(tmp_path, "release_check.py", "v1.1.0") == (
        1,
        "v9.0.0 exists, and 1.1.0 is not newer\n",
    )
    assert "A stray final `v*` tag, newer than every release, freezes the site" in (
        flat(ADR_0189)
    )


def test_the_workflows_are_audited_and_scanned() -> None:
    """Every workflow is audited by zizmor; CodeQL scans pull requests, weekly."""
    steps = [step.get("run", "") for step in jobs()["semgrep"]["steps"]]
    assert "zizmor --offline --format github .github/workflows" in steps
    # YAML 1.1 reads the key "on" as True.
    codeql: dict[object, Any] = yaml.safe_load((WORKFLOWS / "codeql.yml").read_text())
    assert set(codeql[True]) == {
        "push",
        "pull_request",
        "schedule",
        "workflow_dispatch",
    }
    uses = [step.get("uses", "") for step in codeql["jobs"]["analyze"]["steps"]]
    assert [each.split("@")[0] for each in uses] == [
        "actions/checkout",
        "github/codeql-action/init",
        "github/codeql-action/analyze",
    ]
    # OpenSSF Scorecard publishes only from main, with the steps it allows.
    scorecard: dict[object, Any] = yaml.safe_load(
        (WORKFLOWS / "scorecard.yml").read_text()
    )
    assert set(scorecard[True]) == {"push", "schedule", "branch_protection_rule"}
    assert scorecard[True]["push"] == {"branches": ["main"]}
    [job] = scorecard["jobs"].values()
    assert [step["uses"].split("@")[0] for step in job["steps"]] == [
        "actions/checkout",
        "ossf/scorecard-action",
        "github/codeql-action/upload-sarif",
    ]
    assert job["steps"][1]["with"]["publish_results"] is True


def test_the_newest_job_audits_what_pip_resolves() -> None:
    """pip-audit over what ``pip install domainkit[...]`` resolves, weekly too."""
    newest = [step.get("run", "") for step in jobs()["newest"]["steps"]]
    assert any(".newest/bin/python -m pip_audit" in each for each in newest)


def test_the_weekly_run_fuzzes_the_parsers_of_untrusted_input() -> None:
    """test_fuzz.py with the fuzz profile, on the schedule only."""
    [fuzz] = [
        step
        for step in jobs()["newest"]["steps"]
        if "--hypothesis-profile fuzz" in step.get("run", "")
    ]
    assert fuzz["if"] == "github.event_name == 'schedule'"
    assert "domainkit_tests/test_fuzz.py" in fuzz["run"]


def ci_images() -> set[str]:
    """Every image CI starts: services, and ``docker run`` lines."""
    text = (WORKFLOWS / "ci.yml").read_text()
    return set(re.findall(r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}", text))


def make_target(name: str) -> list[str]:
    """The recipe lines of the Makefile's target ``name``, variables named."""
    makefile = (ROOT / "Makefile").read_text()
    match = re.search(rf"^{name}:[^\n]*\n((?:\t[^\n]*\n)*)", makefile, re.MULTILINE)
    assert match, name
    return [line.strip() for line in match[1].splitlines()]


def test_compose_runs_the_servers_ci_runs() -> None:
    """A laptop's servers are CI's, image for image, digest for digest."""
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text())
    images = {service["image"] for service in compose["services"].values()}
    gitleaks = {image for image in ci_images() if "gitleaks" in image}

    assert images == ci_images() - gitleaks
    rabbitmq = compose["services"]["rabbitmq"]
    assert (
        "./.ci/rabbitmq/20-tls.conf:/etc/rabbitmq/conf.d/20-tls.conf:ro"
        in (rabbitmq["volumes"])
    )
    for service in ("immudb", "redis", "rabbitmq"):
        assert compose["services"][service]["depends_on"] == {
            "certs": {"condition": "service_completed_successfully"}
        }
    ports = [
        port for each in compose["services"].values() for port in each.get("ports", [])
    ]
    assert all(port.startswith("127.0.0.1:") for port in ports), ports


def test_make_cov_combines_both_runs() -> None:
    """``make cov`` reads the file ``make test`` writes, and the integration run's.

    ``coverage combine`` writes ``.coverage`` and skips it as an input, so a
    run that wrote ``.coverage`` itself would be dropped from the figure.
    """
    (written,) = re.findall(r"COVERAGE_FILE=(\S+)", " ".join(make_target("test")))
    inputs = make_target("cov")[0].split("--keep", 1)[1].split()

    assert inputs == [written, ".coverage.integration"]
    assert ".coverage" not in inputs


def test_the_contributor_commands_are_cis() -> None:
    """``make lint`` is the lint job; ``make integration`` sets its variables."""
    lint = [step["run"] for step in jobs()["lint"]["steps"] if "run" in step]
    commands = [
        line.replace("$(POETRY)", "poetry").replace("$(RUN)", "poetry run")
        for line in make_target("lint")
    ]
    assert commands == [
        each for each in lint if each.startswith("poetry ") and "sync" not in each
    ]
    makefile = (ROOT / "Makefile").read_text()
    block = makefile.split("INTEGRATION_ENV := \\\n", 1)[1].split("\n\n", 1)[0]
    variables = dict(
        line.strip().rstrip("\\").strip().split("=", 1) for line in block.splitlines()
    )
    assert variables == {
        name: str(value) for name, value in jobs()["integration"]["env"].items()
    }
    hooks = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())["repos"]
    local = [
        hook["entry"]
        for repo in hooks
        if repo["repo"] == "local"
        for hook in repo["hooks"]
    ]
    # Each hook runs a lint command, given the changed files instead of ".".
    assert [f"{entry} ." if f"{entry} ." in commands else entry for entry in local] == (
        commands
    )
    remote = [repo["rev"] for repo in hooks if repo["repo"] != "local"]
    assert all(re.fullmatch(r"[0-9a-f]{40}", rev) for rev in remote), remote


def test_a_change_mutates_only_the_functions_it_touched(tmp_path: Path) -> None:
    """Functions and methods whose lines changed, by mutmut's names; no others.

    A decorator's line counts as its function's; a class body's, a
    constant's, or a deleted function's lines name nothing.
    """
    source = tmp_path / "src" / "domainkit" / "shop"
    source.mkdir(parents=True)
    module = source / "orders.py"
    module.write_text(ORDERS, encoding="utf-8")
    (source / "__init__.py").write_text("def kept():\n    return 1\n", encoding="utf-8")
    (tmp_path / "src" / "notes.txt").write_text("before\n", encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "base")
    changed = (
        ORDERS.replace("return 1", "return 2")  # total, in a function
        .replace("    @staticmethod\n", "    @classmethod\n")  # Order.make's decorator
        .replace('LIMIT = "a"', 'LIMIT = "b"')  # a constant
        .replace("        self.n = n", "        self.n = n + 0")  # Order.__init__
        .replace("def gone():\n    pass\n", "")  # deleted
    )
    module.write_text(changed, encoding="utf-8")
    (tmp_path / "src" / "notes.txt").write_text("after\n", encoding="utf-8")
    (source / "new.py").write_text("async def fresh():\n    pass\n", encoding="utf-8")
    git(tmp_path, "add", ".")

    done = subprocess.run(  # noqa: S603 - this interpreter and the script.
        [sys.executable, str(CHANGED_MUTANTS), "HEAD"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    patterns = done.stdout.split()
    assert patterns == [
        "domainkit.shop.new.x_fresh__mutmut_*",
        "domainkit.shop.orders.x_total__mutmut_*",
        "domainkit.shop.orders.xǁOrderǁ__init____mutmut_*",
        "domainkit.shop.orders.xǁOrderǁmake__mutmut_*",
    ]
    assert (tmp_path / "changed-mutants.txt").read_text(encoding="utf-8") == "".join(
        f"{pattern}\n" for pattern in patterns
    )
    assert fnmatchcase("domainkit.shop.orders.x_total__mutmut_3", patterns[1])
    nothing = subprocess.run(  # noqa: S603 - this interpreter and the script.
        [sys.executable, str(CHANGED_MUTANTS), "HEAD"],
        cwd=tmp_path / "src",  # No src/ below: nothing changed there.
        capture_output=True,
        text=True,
        check=False,
    )
    assert (nothing.returncode, nothing.stdout) == (0, "\n")
    usage = subprocess.run(  # noqa: S603 - this interpreter and the script.
        [sys.executable, str(CHANGED_MUTANTS)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert usage.returncode == 2
    assert "Usage:" in usage.stderr


ORDERS = '''"""Orders."""

LIMIT = "a"


def total():
    return 1


def gone():
    pass


class Order:
    kind = "order"

    def __init__(self, n):
        self.n = n

    @staticmethod
    def make():
        return Order(1)

    def untouched(self):
        return self.n
'''


def test_the_pull_request_mutates_what_it_changed_within_its_time() -> None:
    """``mutation (changed)``: the changed functions' mutants, reported, advisory.

    It runs on pull requests that change code only, compares the merge
    commit with its base (``HEAD^1``), stops mutmut in time to report, and
    is not a check the ruleset requires (ADR 0106).
    """
    job = jobs()["mutation-changed"]
    assert job["name"] == "mutation (changed)"
    assert "mutation-changed" in ADVISORY
    checkout = job["steps"][0]
    assert checkout["with"] == {"persist-credentials": False, "fetch-depth": 2}
    steps = {step.get("name", step.get("uses", "")): step for step in job["steps"]}
    found = steps["Find the changed functions"]["run"]
    assert ".github/scripts/changed_mutants.py HEAD^1" in found
    run = steps["Run their mutants"]["run"]
    match = re.search(r"timeout --signal=INT --kill-after=(\d+)m (\d+)m ", run)
    assert match, run
    kill_after, budget = int(match.group(1)), int(match.group(2))
    assert budget + kill_after + 15 <= job["timeout-minutes"]
    summary = steps["Summarise the changed functions' mutants"]
    assert ".github/scripts/mutation_summary.py changed --lived-fails" in summary["run"]
    assert "GITHUB_STEP_SUMMARY" in summary["run"]
    assert (
        "mutation_shards.py plan $MUTANTS"
        in steps["Hand the mutants left to shards"]["run"]
    )
    assert job["outputs"]["shards"] == "${{ steps.plan.outputs.shards }}"
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]
    assert config["mutmut"]["pytest_add_cli_args"] == ["-m", "not reads_own_source"]
    assert any(
        marker.startswith("reads_own_source:")
        for marker in config["pytest"]["ini_options"]["markers"]
    )


def uploads(job: dict[str, Any]) -> dict[str, set[str]]:
    """The artifacts ``job`` uploads, by name, and the paths in each."""
    return {
        step["with"]["name"]: set(step["with"]["path"].split())
        for step in job["steps"]
        if step.get("uses", "").startswith("actions/upload-artifact@")
    }


def downloads(job: dict[str, Any]) -> list[dict[str, str]]:
    """What ``job`` downloads: each step's ``with``."""
    return [
        step["with"]
        for step in job["steps"]
        if step.get("uses", "").startswith("actions/download-artifact@")
    ]


def test_a_large_pull_requests_mutants_go_to_shards_that_reuse_the_stats() -> None:
    """``mutation (changed)`` hands what it left to shards; a summary judges all.

    0.12's pull request had about 3,700 changed mutants and stopped at its
    limit with 1,311 never reached (ADR 0106's amendment). The shards take
    the first job's stats and plan, so none runs the whole suite again;
    each runs within its job's time; the summary reads every run's results
    and fails as the single job did.
    """
    first, shard, summary = (
        jobs()[name]
        for name in (
            "mutation-changed",
            "mutation-changed-shard",
            "mutation-changed-summary",
        )
    )
    assert uploads(first) == {
        "mutmut-results-changed": {
            "changed-mutants.txt",
            "mutmut-results.txt",
            "mutation-summary.json",
            "mutants/**/*.meta",
        },
        "mutation-changed-plan": {"mutation-shards.json", "mutants/mutmut-stats.json"},
    }

    assert shard["name"] == "mutation (changed, ${{ matrix.shard }})"
    assert shard["needs"] == "mutation-changed"
    assert shard["strategy"] == {
        "fail-fast": False,
        "matrix": {"shard": "${{ fromJSON(needs.mutation-changed.outputs.shards) }}"},
    }
    assert downloads(shard) == [{"name": "mutation-changed-plan"}]
    steps = {step.get("name", ""): step for step in shard["steps"]}
    run = steps["Run the shard's mutants"]["run"]
    assert 'mutation_shards.py names "$SHARD"' in run
    match = re.search(r"timeout --signal=INT --kill-after=(\d+)m (\d+)m ", run)
    assert match, run
    assert int(match.group(1)) + int(match.group(2)) + 15 <= shard["timeout-minutes"]
    assert uploads(shard) == {
        "mutation-changed-shard-${{ matrix.shard }}": {"mutants/**/*.meta"}
    }

    assert set(summary["needs"]) == {"mutation-changed", "mutation-changed-shard"}
    assert summary["if"].startswith("${{ !cancelled()")
    assert downloads(summary) == [
        {"name": "mutmut-results-changed"},
        {"pattern": "mutation-changed-shard-*", "path": "mutants/shards"},
    ]
    judged = next(
        step["run"]
        for step in summary["steps"]
        if "run" in step and "mutation_summary" in step["run"]
    )
    assert (
        "mutation_summary.py changed --lived-fails $(cat changed-mutants.txt)" in judged
    )
    for job in (first, shard, summary):
        assert job["timeout-minutes"] < JOB_LIMIT_MINUTES


def plan_shards(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run the shards script in ``cwd``."""
    return subprocess.run(  # noqa: S603 - the test interpreter and the repository's script.
        [sys.executable, str(SHARDS), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def load_script(name: str, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import the CI script ``name``, as the job runs it: beside its siblings."""
    monkeypatch.syspath_prepend(str(SHARDS.parent))
    return importlib.import_module(name)


def test_the_mutants_left_are_split_by_their_tests_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unchecked and interrupted mutants only, the costliest first, evenly."""
    exit_codes: dict[str, int | None] = {
        "domainkit.a.x_slow__mutmut_1": None,
        "domainkit.a.x_slow__mutmut_2": 2,  # interrupted
        "domainkit.a.x_fast__mutmut_1": None,
        "domainkit.a.x_fast__mutmut_2": None,
        "domainkit.a.x_fast__mutmut_3": None,
        "domainkit.a.x_done__mutmut_1": 1,  # killed: not handed on
        "domainkit.b.x_other__mutmut_1": None,  # not this pull request's
    }
    meta(tmp_path / "mutants" / "src" / "domainkit", exit_codes)
    (tmp_path / "mutants" / "mutmut-stats.json").write_text(
        json.dumps(
            {
                "tests_by_mangled_function_name": {
                    "domainkit.a.x_slow": ["t1", "t2"],
                    "domainkit.a.x_fast": ["t3"],
                },
                "duration_by_test": {"t1": 30.0, "t2": 10.0, "t3": 1.0},
            }
        )
    )

    planned = plan_shards(tmp_path, "plan", "domainkit.a.*")

    assert planned.returncode == 0, planned.stderr
    assert planned.stdout == "shards=[1]\n"
    plan = json.loads((tmp_path / "mutation-shards.json").read_text())
    left = sorted(name for name, code in exit_codes.items() if code in {None, 2})[:-1]
    assert plan == {"shards": [sorted(left)]}

    split = load_script("mutation_shards", monkeypatch).split(
        {"a": 41.0, "b": 41.0, "c": 2.0, "d": 2.0, "e": 2.0}, 2
    )
    assert [set(shard) for shard in split] == [{"a", "c", "e"}, {"b", "d"}]

    named = plan_shards(tmp_path, "names", "1")
    assert (named.returncode, named.stdout) == (0, " ".join(sorted(left)) + "\n")


def test_many_mutants_left_make_several_shards_and_none_make_none(
    tmp_path: Path,
) -> None:
    """``SHARD`` seconds a shard, ``SHARDS`` at most; none left: no matrix."""
    root = tmp_path / "mutants"
    meta(root, {f"domainkit.a.x_f__mutmut_{n}": None for n in range(1, 2000)})
    (root / "mutmut-stats.json").write_text(
        json.dumps({"tests_by_mangled_function_name": {}, "duration_by_test": {}})
    )

    planned = plan_shards(tmp_path, "plan", "domainkit.a.*")

    # 1,999 mutants of 4 seconds with no test: 7,996 seconds, two shards.
    assert planned.stdout == "shards=[1, 2]\n"
    plan = json.loads((tmp_path / "mutation-shards.json").read_text())["shards"]
    # A function's mutants go a hundred together: 19 groups of 100, then 99.
    assert sorted(len(shard) for shard in plan) == [999, 1000]
    # Tests of 200 seconds: 74 seconds a mutant, 33 a group (half a shard).
    (root / "mutmut-stats.json").write_text(
        json.dumps(
            {
                "tests_by_mangled_function_name": {"domainkit.a.x_f": ["t"]},
                "duration_by_test": {"t": 200.0},
            }
        )
    )
    meta(root, {f"domainkit.a.x_f__mutmut_{n}": None for n in range(1, 100)})
    assert plan_shards(tmp_path, "plan", "domainkit.a.*").stdout == "shards=[1, 2]\n"
    plan = json.loads((tmp_path / "mutation-shards.json").read_text())["shards"]
    assert sorted(len(shard) for shard in plan) == [33, 66]
    meta(root, {f"domainkit.a.x_f__mutmut_{n}": None for n in range(1, 100_000)})
    assert plan_shards(tmp_path, "plan", "domainkit.a.*").stdout == (
        f"shards={list(range(1, 13))}\n"
    )
    meta(root, {"domainkit.a.x_f__mutmut_1": 1})
    assert plan_shards(tmp_path, "plan", "domainkit.a.*").stdout == "shards=\n"
    for wrong in ([], ["plan"], ["names", "0"], ["names", "x"], ["other"]):
        refused = plan_shards(tmp_path, *wrong)
        assert refused.returncode == 2, wrong
        assert "Usage" in refused.stderr


def test_a_summary_of_several_runs_takes_the_run_that_checked(tmp_path: Path) -> None:
    """The first job interrupted a mutant, its shard killed it: killed."""
    root = tmp_path / "mutants"
    meta(root / "src", {"domainkit.a.x_f__mutmut_1": 2, "domainkit.a.x_f__mutmut_2": 1})
    meta(
        root / "shards" / "1",
        {"domainkit.a.x_f__mutmut_1": 1, "domainkit.a.x_f__mutmut_2": None},
    )
    meta(root / "shards" / "2", {"domainkit.a.x_f__mutmut_1": None})

    done = summarise(tmp_path, "changed", "--lived-fails", "domainkit.a.*")

    assert done.returncode == 0, done.stdout
    result = json.loads((tmp_path / "mutation-summary.json").read_text())
    assert (result["counts"], result["complete"]) == ({"killed": 2}, True)


def test_a_mutation_run_that_stops_before_its_mutants_names_the_test() -> None:
    """The stats and clean runs' output is hidden: every job prints the file.

    conftest.py writes ``mutants/mutmut-failures.txt`` in those runs; a job
    prints it when mutmut fails, unless it ran out of time.
    """
    runs = [
        step["run"]
        for name in ("mutation", "mutation-changed", "mutation-changed-shard")
        for step in jobs()[name]["steps"]
        if "mutmut run" in step.get("run", "")
    ]
    assert len(runs) == 3
    for run in runs:
        assert (
            'elif [ "$status" -ne 0 ] && [ -f mutants/mutmut-failures.txt ]; then'
            in run
        )
        assert "cat mutants/mutmut-failures.txt" in run


def test_mutmut_s_own_runs_note_the_test_they_stopped_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the stats and clean runs only: the test running, then what failed."""
    from domainkit_tests import conftest

    monkeypatch.chdir(tmp_path)
    noted = tmp_path / conftest.MUTMUT_FAILURES
    failed = pytest.TestReport(
        "t.py::f", ("t.py", 1, "f"), {}, "failed", "boom", "call", []
    )
    passed = pytest.TestReport(
        "t.py::f", ("t.py", 1, "f"), {}, "passed", None, "call", []
    )

    for mutant in ("stats", ""):
        monkeypatch.setenv("MUTANT_UNDER_TEST", mutant)
        conftest.pytest_runtest_logstart("t.py::f", ("t.py", 1, "f"))
        conftest.pytest_runtest_logreport(passed)
        assert noted.read_text(encoding="utf-8") == "running t.py::f\n"
        conftest.pytest_runtest_logreport(failed)
        assert noted.read_text(encoding="utf-8") == (
            "running t.py::f\nfailed t.py::f (call)\nboom\n"
        )
    noted.unlink()
    monkeypatch.setenv("MUTANT_UNDER_TEST", "domainkit.a.x_f__mutmut_1")
    conftest.pytest_runtest_logstart("t.py::f", ("t.py", 1, "f"))
    conftest.pytest_runtest_logreport(failed)
    monkeypatch.delenv("MUTANT_UNDER_TEST")
    conftest.pytest_runtest_logstart("t.py::f", ("t.py", 1, "f"))
    assert not noted.exists()  # A mutant's run, or no mutation run: nothing.


REQUIRED_JOBS = ROOT / ".github" / "scripts" / "required_jobs.py"
RELEASE_CHECK = ROOT / ".github" / "scripts" / "release_check.py"
LOCK_CONSTRAINTS = ROOT / ".github" / "scripts" / "lock_constraints.py"


def push_run(status: str = "completed", **changed: str) -> dict[str, Any]:
    """A run of a push to main where each job ended as it should, but ``changed``."""
    found = jobs()  # Read once: YAML of the whole workflow, slow under coverage.
    concluded = {
        check: "success"
        for name in running("push")
        for check in check_names(name, found[name])
    }
    concluded |= {"changes": "skipped", "docs": "skipped"} | changed
    return {
        "status": status,
        "jobs": [
            {"name": name, "conclusion": conclusion}
            for name, conclusion in concluded.items()
            if conclusion != "absent"
        ],
    }


def judge(run: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    """The release's verdict on main's ``run``, by the ruleset."""
    return subprocess.run(  # noqa: S603 - the test interpreter and the repository's script.
        [sys.executable, str(REQUIRED_JOBS), str(RULESETS / "main.json")],
        input=json.dumps(run),
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_release_judges_mains_run_by_the_checks_the_ruleset_requires() -> None:
    """The advisory jobs may fail; each required check, and attest, may not.

    ``stress (3.14t)`` runs on the push a release reuses and crashes now
    and then inside SQLAlchemy on 3.14t; the run's own conclusion counted
    it (INFRA-14).
    """
    assert judge(push_run()).returncode == 0
    advisory = push_run(**{"stress (3.14t)": "failure"})
    assert judge(advisory).returncode == 0
    for check in ("test (3.14t)", "test (3.15)", "build", "sbom", "attest"):
        done = judge(push_run(**{check: "failure"}))
        assert done.returncode == 1
        assert done.stdout == f"{check}: failure, not success\n"
    ran = judge(push_run(docs="success"))
    assert (ran.returncode, ran.stdout) == (1, "docs: success, not skipped\n")
    missing = judge(push_run(attest="absent"))
    assert (missing.returncode, missing.stdout) == (1, "attest: not in the run\n")
    going = judge(push_run(status="in_progress"))
    assert going.stdout == "the run is in_progress, not completed\n"
    assert going.returncode == 1


def test_a_release_refuses_a_run_with_two_jobs_of_a_judged_name() -> None:
    """Two jobs of one name would leave the verdict to the last one read.

    A failed ``build`` listed before a passed one passed; the name's jobs
    are counted first, and an advisory job's name may repeat.
    """
    for first, second in (("failure", "success"), ("success", "success")):
        run = push_run(build=first)
        run["jobs"].append({"name": "build", "conclusion": second})
        done = judge(run)
        assert (done.returncode, done.stdout) == (1, "build: 2 jobs of that name\n")
    run = push_run()
    run["jobs"].append({"name": "stress (3.14t)", "conclusion": "failure"})
    assert judge(run).returncode == 0


def test_the_release_judges_every_check_ci_gates_a_push_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tagged main.json covers each required job a push to main runs.

    The release reads the ruleset from the tagged commit, not the live one,
    which its token cannot read; this test runs in the required test jobs,
    so a ruleset that drifted from the workflow fails CI before a release
    reuses that run. The owner imports main.json again when it changes
    (docs/versioning.md).
    """
    judging = load_script("required_jobs", monkeypatch)
    ruleset = json.loads((RULESETS / "main.json").read_text())
    judged = set(judging.required(ruleset))
    gated = {
        check
        for name in running("push") - ADVISORY
        for check in check_names(name, jobs()[name])
    }
    assert judged >= gated, sorted(gated - judged)
    assert judged - gated == {"changes", "docs"}  # Pull requests only: skipped.


def test_releases_get_a_run_of_their_own_per_tag() -> None:
    """No pending release is cancelled by a third tag (INFRA-21)."""
    release: dict[str, Any] = yaml.safe_load((WORKFLOWS / "release.yml").read_text())
    assert release["concurrency"] == {
        "group": "release-${{ github.ref }}",
        "cancel-in-progress": False,
    }
    steps = [step.get("run", "") for step in release["jobs"]["tag"]["steps"]]
    assert 'python3 .github/scripts/release_check.py "$TAG"' in steps


def test_a_release_version_is_ordered_as_pep_440_orders_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-releases before the release; anything but X.Y.Z[aN|bN|rcN] refused."""
    check = load_script("release_check", monkeypatch)
    ordered = ["0.12.1", "1.0.0a1", "1.0.0b2", "1.0.0rc1", "1.0.0", "1.0.1", "1.10.0"]
    keys = [check.key(version) for version in ordered]
    assert keys == sorted(keys)
    assert len(set(keys)) == len(keys)
    for version in ("1.0", "1.0.0.post1", "1.0.0-rc.1", "v1.0.0", "1.0.0rc"):
        assert check.key(version) is None, version


def test_a_release_follows_the_tags_of_its_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A new line is the newest; a patch is its line's newest (backports pass)."""
    check = load_script("release_check", monkeypatch)
    tags = ["v0.12.0", "v0.12.1", "v1.0.0rc1", "notes", "v1.0"]
    assert check.tag_problems("1.0.0", tags) == []
    assert check.tag_problems("1.0.0", [*tags, "v1.0.0"]) == []  # Itself.
    assert check.tag_problems("0.12.2", tags) == []  # A patch of its own line.
    assert check.tag_problems("0.12.1", [*tags, "v0.12.2"]) == [
        "v0.12.2 exists, and 0.12.1 is not newer"
    ]
    assert check.tag_problems("0.13.0", tags) == [
        "v1.0.0rc1 exists, and 0.13.0 is not newer"
    ]
    assert check.tag_problems("1.0.0rc1", [*tags, "v1.0.0rc2"]) == [
        "v1.0.0rc2 exists, and 1.0.0rc1 is not newer"
    ]
    later = ["v1.9.5", "v2.0.0"]
    assert check.tag_problems("1.9.6", later) == []  # The last 1.x minor's fix.
    assert check.tag_problems("1.9.5", ["v1.9.6"]) == [
        "v1.9.6 exists, and 1.9.5 is not newer"
    ]
    assert check.tag_problems("1.10.0", later) == [
        "v2.0.0 exists, and 1.10.0 is not newer"
    ]
    assert check.tag_problems("1.0", tags) == [
        "1.0 is not a release version (X.Y.Z, or aN, bN, rcN)"
    ]


def test_a_release_has_its_dated_changelog_section_and_nothing_unreleased(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Step 1 of docs/versioning.md's release: the entries moved, and dated."""
    check = load_script("release_check", monkeypatch)
    released = "# Changelog\n\n## [Unreleased]\n\n## [1.0.0] - 2026-11-02\n\n- a\n"
    assert check.changelog_problems(released, "1.0.0") == []
    assert (
        check.changelog_problems(released.replace("## [Unreleased]\n", ""), "1.0.0")
        == []
    )
    assert check.changelog_problems(
        released.replace("## [Unreleased]\n", "## [Unreleased]\n\n- b\n"), "1.0.0"
    ) == ["CHANGELOG.md: [Unreleased] still holds entries"]
    assert check.changelog_problems("## [Unreleased]\n\n- b\n", "1.0.0") == [
        "CHANGELOG.md: [Unreleased] still holds entries",
        "CHANGELOG.md: the newest release section is not [1.0.0]",
    ]
    assert check.changelog_problems(released, "1.0.1") == [
        "CHANGELOG.md: the newest release section is not [1.0.1]"
    ]
    assert check.changelog_problems(released.replace(" - 2026-11-02", ""), "1.0.0") == [
        "CHANGELOG.md: [1.0.0] has no date"
    ]


def test_a_release_is_tagged_on_the_commit_that_made_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The version changed in it, or its changelog section was added in it."""
    check = load_script("release_check", monkeypatch)
    pyproject = '[project]\nversion = "{}"\n'
    section = "## [Unreleased]\n\n## [1.0.0] - 2026-11-02\n"
    assert check.commit_problems("1.0.0", None, None) == []  # A root commit.
    assert check.commit_problems("1.0.0", pyproject.format("0.13.0"), section) == []
    assert check.commit_problems("1.0.0", pyproject.format("1.0.0"), "") == []
    assert check.commit_problems("1.0.0", pyproject.format("1.0.0"), None) == []
    assert check.commit_problems("1.0.0", pyproject.format("1.0.0"), section) == [
        (
            "the commit before this one already had version 1.0.0 and its "
            "changelog section: tag the release commit"
        )
    ]
    assert check.commit_problems("1.0.0", "[tool.x]\n", section) == []


def test_a_tag_on_a_commit_after_the_release_is_refused(tmp_path: Path) -> None:
    """The script on a repository: the release commit passes, the next does not."""
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "0.12.1"\n')
    (tmp_path / "CHANGELOG.md").write_text(
        "## [Unreleased]\n\n## [0.12.1] - 2026-10-29\n"
    )
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "0.12.1")
    git(tmp_path, "tag", "v0.12.1")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n')
    (tmp_path / "CHANGELOG.md").write_text(
        "## [Unreleased]\n\n## [1.0.0] - 2026-11-02\n\n## [0.12.1] - 2026-10-29\n"
    )
    git(tmp_path, "commit", "-q", "-am", "Release 1.0.0")

    def release(tag: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - the test interpreter and the repository's script.
            [sys.executable, str(RELEASE_CHECK), tag],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )

    assert release("v1.0.0").returncode == 0
    mismatched = release("v1.0.1")
    assert mismatched.returncode == 1
    assert (
        "v1.0.1 does not match version 1.0.0 in pyproject.toml\n" in mismatched.stdout
    )
    (tmp_path / "README.md").write_text("Later.\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "A later change")
    later = release("v1.0.0")
    made = git(tmp_path, "rev-parse", "HEAD^").strip()
    assert later.returncode == 1
    assert later.stdout == (
        "the commit before this one already had version 1.0.0 and its changelog"
        " section: tag the release commit\n"
        f"the release commit of 1.0.0: {made} Release 1.0.0\n"
    )


def test_the_build_job_smoke_tests_the_wheel_on_the_locked_set() -> None:
    """Upstream's new releases are newest's to try, not a required check's."""
    done = subprocess.run(  # noqa: S603 - the test interpreter and the repository's script.
        [sys.executable, str(LOCK_CONSTRAINTS), str(ROOT / "poetry.lock")],
        capture_output=True,
        text=True,
        check=True,
    )
    lock = tomllib.loads((ROOT / "poetry.lock").read_text())
    assert done.stdout.splitlines() == sorted(
        f"{package['name']}=={package['version']}" for package in lock["package"]
    )
    script = "\n".join(step.get("run", "") for step in jobs()["build"]["steps"])
    assert "python .github/scripts/lock_constraints.py > /tmp/constraints.txt" in script
    installs = re.findall(r"/clean/bin/pip install .*", script)
    assert len(installs) == 2
    assert all(each.endswith(" -c /tmp/constraints.txt") for each in installs)


def test_the_required_free_threaded_job_leaves_engines_on_threads_to_stress() -> None:
    """A known crash upstream fails the advisory stress job only (INFRA-14)."""
    required = " ".join(
        step.get("run", "") for step in jobs()["free-threaded"]["steps"]
    )
    stress = " ".join(
        step.get("run", "") for step in jobs()["free-threaded-stress"]["steps"]
    )
    assert '-m "not engines_on_threads"' in required
    assert "engines_on_threads" not in stress
    marked = re.findall(
        r"@pytest\.mark\.engines_on_threads\n(?:@.*\n)*def (\w+)",
        (ROOT / "domainkit_tests" / "test_free_threading.py").read_text(),
    )
    assert marked == [
        "test_loops_on_threads_get_their_own_engines",
        "test_loops_on_threads_keep_their_own_isolated_engines",
        "test_loops_on_threads_keep_their_own_read_only_binds",
    ]


def test_the_published_links_name_the_release_tag(tmp_path: Path) -> None:
    """The PyPI page's links to this repository name ``vX.Y.Z``, not main.

    The build job rewrites the README's and the project URLs' links before
    it builds the files a release publishes (INFRA-22).
    """
    steps = jobs()["build"]["steps"]
    names = [step.get("name") or step.get("run", "") for step in steps]
    point = names.index("Point the package's links at its release tag")
    assert names.index("poetry build") == point + 1
    for name in ("README.md", "pyproject.toml"):
        (tmp_path / name).write_text((ROOT / name).read_text())
    shim = tmp_path / "bin" / "poetry"
    shim.parent.mkdir()
    shim.write_text("#!/bin/sh\necho 1.2.3\n")
    shim.chmod(0o755)
    done = subprocess.run(  # noqa: S603 - bash, the workflow's own step.
        ["bash", "-e", "-c", steps[point]["run"]],  # noqa: S607 - bash from PATH.
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    readme = (tmp_path / "README.md").read_text()
    assert "/blob/main/" not in readme
    assert readme.count(f"{REPOSITORY_URL}blob/v1.2.3/docs/") >= 20
    urls = tomllib.loads((tmp_path / "pyproject.toml").read_text())["project"]["urls"]
    assert urls["Documentation"] == f"{REPOSITORY_URL}blob/v1.2.3/docs/index.md"
    assert urls["Changelog"] == f"{REPOSITORY_URL}blob/v1.2.3/CHANGELOG.md"
    assert urls["Homepage"] == REPOSITORY_URL.rstrip("/")


REPOSITORY_URL = "https://github.com/karimmattar/domainkit/"


@pytest.mark.parametrize(("shown", "status"), [("installed", 0), ("9.8.7", 1)])
def test_the_smoke_test_asks_the_installed_wheel_for_a_pages_link(
    tmp_path: Path, shown: str, status: int
) -> None:
    """``domainkit docs`` links a page under the tag the README's links name.

    The wheel holds no docs/: the pages its docstrings and messages name
    are links into the release's tag (ADR 0152, user report D2). The
    build job's smoke test runs it from the installed wheel, and fails on
    another version's tag.
    """
    from importlib.metadata import version
    from shlex import quote

    smoke = next(
        step["run"]
        for step in jobs()["build"]["steps"]
        if "domainkit init smokeAPI" in step.get("run", "")
    )
    (line,) = [each for each in smoke.splitlines() if "domainkit docs" in each]
    program = f"{quote(sys.executable)} -m domainkit"
    shim = tmp_path / "bin" / "poetry"
    shim.parent.mkdir()
    shown = version("domainkit") if shown == "installed" else shown
    shim.write_text(f"#!/bin/sh\necho {shown}\n")
    shim.chmod(0o755)
    done = subprocess.run(  # noqa: S603 - bash, the workflow's own line.
        [  # noqa: S607 - bash from PATH.
            "bash",
            "-e",
            "-c",
            re.sub(r"[\w/]*/clean/bin/domainkit\b", lambda _: program, line),
        ],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert f"{REPOSITORY_URL}blob/v$(poetry version --short)/docs/live.md" in line
    assert done.returncode == status, done.stderr


def test_the_build_runs_reviewed_tools_and_uploads_what_it_built() -> None:
    """dist/ is built by hash-pinned tools, and uploaded before anything else runs.

    The audit found poetry's dependencies resolved afresh in the job that
    builds the release, and the wheel's smoke tests (third-party code)
    running while dist/ was still writable, before its upload (A7-1).
    """
    steps = jobs()["build"]["steps"]
    runs = [step.get("run", "") for step in steps]
    tools = next(i for i, run in enumerate(runs) if "build-tools.txt" in run)
    assert "--require-hashes" in runs[tools]
    assert not any("pipx install" in run for run in runs)
    built = next(i for i, run in enumerate(runs) if run.strip() == "poetry build")
    upload = next(
        i
        for i, step in enumerate(steps)
        if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    installs = [i for i, run in enumerate(runs) if "pip install" in run]
    assert tools < built < upload < min(i for i in installs if i > tools)
    pinned = (ROOT / ".github" / "requirements" / "build-tools.txt").read_text()
    version = workflow()["env"]["POETRY_VERSION"]
    assert f"\npoetry=={version} \\" in f"\n{pinned}"
    pins = re.findall(
        r"^[a-z0-9._-]+==\S+ \\\n((?:\s+--hash=sha256:[0-9a-f]{64}.*\n)+)", pinned, re.M
    )
    assert len(pins) == len(re.findall(r"^[a-z0-9._-]+==", pinned, re.M)) > 1


def test_every_advisory_pip_audit_ignores_is_explained() -> None:
    """An ignored advisory is in SECURITY.md and on a docs page (user report D2).

    PYSEC-2026-1325 (python-ecdsa, through the ``immudb`` extra) is on the
    ledger page, which says why verifying alone is unaffected and how a
    project ignores it by its id. OpenSSF Scorecard's scan (osv-scanner,
    reading ``osv-scanner.toml``) ignores the same advisories, no others.
    """
    sources = [*WORKFLOWS.glob("*.yml"), ROOT / "Makefile"]
    ignored = {
        found
        for source in sources
        for found in re.findall(r"--ignore-vuln\s+(\S+)", source.read_text())
    }
    osv = tomllib.loads((ROOT / "osv-scanner.toml").read_text(encoding="utf-8"))
    assert {entry["id"] for entry in osv["IgnoredVulns"]} == ignored
    assert all("SECURITY.md" in entry["reason"] for entry in osv["IgnoredVulns"])
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    docs = [
        page.read_text(encoding="utf-8")
        for page in (ROOT / "docs").rglob("*.md")
        if "audit" not in page.parts
    ]
    ledgers = (ROOT / "docs" / "databases.md").read_text(encoding="utf-8")

    assert "PYSEC-2026-1325" in ignored
    for advisory in ignored:
        assert advisory in security
        assert any(f"--ignore-vuln {advisory}" in page for page in docs)
    assert "VerifyingKey.verify" in ledgers.split("## Ledgers (immudb)")[1]
