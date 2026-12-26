# Versions, compatibility, and deprecations

This page says what a domainkit release may change, and what it keeps. It
lists what counts as public, how a public name is deprecated and then
removed, which releases get security fixes, and which Python and
PostgreSQL versions each release supports. The last section is for
maintainers: how a release is made.

On this page you find:

- what a patch, a minor, and a major release may contain;
- what is public, and what may change in any release;
- how deprecations work, and how to find the deprecated code you use;
- which releases get fixes, and for how long;
- the Python, dependency, and PostgreSQL versions supported;
- the steps of a release.

## Version numbers

domainkit follows [Semantic Versioning](https://semver.org/) from 1.0.0.
A version number has three parts: `MAJOR.MINOR.PATCH`.

| Release | May contain | May not contain |
| --- | --- | --- |
| `3.x.Y` (patch) | Bug and security fixes; documentation. Always safe to take. | A new feature, setting, or deprecation; any change a project relies on, except the security exception below. |
| `3.X.0` (minor) | New features, settings, commands, routes, and checks; new problem codes; deprecations, each with its replacement; a new optional table or column, with its migration; a raised dependency floor, or a dropped Python or PostgreSQL version that its maintainers stopped fixing. | Removing or renaming anything public; changing a default; changing what a public name, setting, route, or format means; a new error or deployment check that refuses what 3.0 accepted. |
| `4.0.0` (major) | Removing what 3.x deprecated, and changes to defaults and formats. 3.0.0 was this for 2.x ([upgrading.md](upgrading.md#217-to-30)), and 2.0.0 for 1.x ([upgrading.md](upgrading.md#18-to-20)). | |

Before 1.0, the minor number played the role of the major one: 0.x minor
releases changed defaults and broke behaviours, each listed in
[upgrading.md](upgrading.md).

A project pins a compatible range: from the release it was made with, up
to the next major release. The `pyproject.toml` that `domainkit init`
writes with 3.0.0 has:

```toml
[project]
dependencies = ["domainkit[postgres,redis,sqlite,uvicorn]>=3.0.0,<4"]
```

A project made with 2.x pins `<3`: it moves to 3.0 on purpose, with
[upgrading.md](upgrading.md#217-to-30), as one made with 1.x moved to 2.0
([upgrading.md](upgrading.md#18-to-20)).

## What is public

Public is everything that a project, its clients, or its operators can
build on, and nothing else. From 1.0, each part below is removed or
changed only in a major release (2.0, 3.0):

- **Names**: those listed in [api.md](api.md), and every name that a
  package or module puts in its `__all__` (`domainkit.ddd.Selection`,
  `domainkit.http.middleware.CORSMiddleware`, ...), with their
  signatures and the exceptions they document. A test keeps the pages and
  the code in step, and fails when another page tells users to import a
  name that is not listed.
- **Settings**: every setting documented in the
  [reference](reference/settings.md) and on the apps' pages, with its
  default and its bounds; and the environment variables that domainkit
  reads itself (`<PREFIX>_SETTINGS_MODULE`, `DOMAINKIT_OPERATOR`, and the
  `<NAME>_FILE` form of a secret).
- **Commands**: management commands, their arguments and options, and
  their exit statuses ([reference/commands.md](reference/commands.md)). A
  command's printed lines are for people, unless its page says that a
  script may read them.
- **Check ids**: `auth.E105` keeps its meaning. A minor release may add a
  check only as a warning ([reference/checks.md](reference/checks.md)).
- **Problem codes**: every code that
  [reference/problems.md](reference/problems.md) lists, with its status.
- **Routes**: the paths, methods, bodies, and answers of the contrib
  apps' routers (`/auth`, `/admin`, and the ledger's, approvals', and
  limits'), and the headers that domainkit reads and writes
  (`Idempotency-Key`, `If-Match`, `ETag`, `X-Request-ID`, `Retry-After`).
- **Table schemas** of the contrib apps, which change only with a
  migration in the release.
- **Wire and storage formats** that outlive a process: sealed values
  (`dk1:`) and blind indexes, wrapped data keys, signed values
  (`domainkit.signing`), tokens and cursors, webhook signatures (Standard
  Webhooks' `v1`), the audit chain, its seals, checkpoints, and exports,
  and the outbox's messages. So a worker runs what another release of its
  major version wrote, and a value written by one release is read by every
  later one. 2.0 changed none of these formats: it reads what 1.x wrote.
- **The extras** (`domainkit[postgres]`, `domainkit[keys]`, ...) and what
  each one makes work. Removing or renaming an extra breaks a project
  without a clear error: pip only warns about an extra it does not know,
  and installs without its packages, so the project fails at import, in
  production. An extra is deprecated like a name: kept, and announced,
  until the next major release (INFRA-19).
- **The generated project and domain layout** (`init`, `startdomain`),
  which imports public names only, and the `domainkit` command.

**Internal**, and free to change in any release:

- names that start with `_`;
- modules without `__all__`, and names that a module does not list in its
  `__all__`;
- the exact wording of log lines, and of `detail` and other messages for
  people;
- how anything is done, as long as what it does holds.

Metric and span names and labels
([reference/observability.md](reference/observability.md)) are kept
within a major version where possible; a change to one gets a changelog entry of its
own.

Until 0.9.2 the rule named only what a package's `__init__` exported.
That left out most of what the pages told users to use, such as the
middleware; those names are listed now
([ADR 0076](adr/0076-public-api-is-docs-api-md.md), and its 1.0
amendment by [ADR 0125](adr/0125-freeze-the-public-api-for-1-0-renaming-what-was-never-published.md)).

## Deprecating

A public API is never removed without warning:

1. The minor release that deprecates it keeps it working, and warns with
   `domainkit.deprecation.DomainkitDeprecationWarning`. The warning names
   the replacement and the release that removes it:

   ```python
   @warnings.deprecated(
       "Use Page.items; removed in domainkit 2.0.",
       category=DomainkitDeprecationWarning,
   )
   ```

2. The changelog lists it under **Deprecated**, with the replacement, and
   [upgrading.md](upgrading.md) says what to write instead.
3. From 1.0, it is removed only in the next major release (2.0 removed
   what 1.x deprecated; 3.0 removed what 2.x deprecated), and the
   changelog lists it under **Removed**. Before
   1.0, the next minor release could remove it.

A security fix may break compatibility in a patch release, when there is
no safe alternative. Its changelog entry starts with **Breaking:**, says
so, and has its line in [upgrading.md](upgrading.md).

A patch release deprecates nothing: a new warning would fail the projects
that make deprecations errors, as shown below. When a patch adds a better
name, the old one stays without a warning, and the next minor release
deprecates it.

### Finding deprecated code you use

Before you upgrade, make the warning an error in the project's pytest
settings. Each test that reaches deprecated code then fails, and names
the replacement:

```toml
[tool.pytest.ini_options]
filterwarnings = ["error::domainkit.deprecation.DomainkitDeprecationWarning"]
```

### Deprecated in 2.x

What 2.x deprecated, each still working through 2.x (2.17 is its last
minor). 3.0 removed each of them, as the steps above say:
[2.17 to 3.0](upgrading.md#217-to-30) says what fails without it, and the
links below say what to write instead.

| Deprecated | Since | Use instead |
| --- | --- | --- |
| uvicorn as a dependency of every install | 2.4 | The `uvicorn` extra, `domainkit[uvicorn]`, where a project serves with uvicorn, runs `runserver` with it, or uses `live_server` ([upgrading.md](upgrading.md#uvicorn-becomes-an-extra-in-30)) |
| The phone's free-text step-up, `POST /auth/app-sign-in/step-up` and its `token` and `wait` routes | 2.4 | An `Action` the phone confirms at `/auth/app-sign-in/authorizations/{id}` ([upgrading.md](upgrading.md#move-from-the-phones-free-text-step-up-to-action-authorizations)) |
| A `ResourceRouter` route that asks `StepUp(for_=...)` and runs a service not decorated with `requires_authorization` | 2.5 | Decorate the route's service itself ([upgrading.md](upgrading.md#decorate-the-service-of-a-route-that-asks-for-an-acts-authorization)) |
| A name the infrastructure layer imports from `domainkit.http.client` or `domainkit.http.uploads` that their `__all__` does not list, and `domainkit.http.uploads.serve` (`architecture.W001`) | 2.9 | The names their `__all__` lists ([Layer rules](reference/settings.md#layer-rules)) |
| `auth.sca`: `domainkit.contrib.auth.sca`, its routes, the phone's `/auth/app-sign-in/transactions/...`, `AUTH["SCA"]`, and `domainkit.testing.confirm_sca` | 2.15 | Action authorizations ([upgrading.md](upgrading.md#move-from-authsca-to-action-authorizations)) |
| The rest of `auth.sca`: `auth.integration`'s `confirm_transaction_with` and `sca_transaction`, `AuthUnitOfWork.sca`, `ciba.ask_signed_in` asked about a transaction, and ciba's `TransactionClosed` and `TransactionNeedsOtherFactors` | 2.17 | Action authorizations ([upgrading.md](upgrading.md#the-rest-of-authsca-warns-too)) |
| The outgoing client's 2.8 paths, `domainkit.http.client` and `domainkit.http.guard` | 2.15 | `domainkit.outbound.client` and `domainkit.outbound.guard` ([upgrading.md](upgrading.md#import-the-outgoing-client-from-domainkitoutbound)) |

### Deprecated in 3.x

What 3.x deprecates, each still working through 3.x. The next major
release, 4.0, removes it.

| Deprecated | Since | Use instead |
| --- | --- | --- |
| `domainkit.architecture.layer_warnings`, which returns nothing and warns | 3.0 | `check_domains`, which refuses what it listed ([upgrading.md](upgrading.md#architecturew001-is-an-error)) |

### Deprecations planned for 0.11

All done: 0.11 removed the names and the setting that 0.10 deprecated,
refuses `crud=True` without the fields it writes, and makes `"refuse"`
the default of `SCOPED_CREDENTIALS` and `IDEMPOTENCY.ANONYMOUS`.
[upgrading.md](upgrading.md#010-to-011) lists each, with its replacement
and the setting that keeps a default's old behaviour.

### Deprecations planned for 0.13

All done: 0.13 removed what 0.12 deprecated, and 1.0, the first release
since 0.12.1, is the first published without it.
[upgrading.md](upgrading.md#012-to-10) lists each, with what to write
instead.

| Deprecated in 0.12 | Use instead | What 0.13 did |
| --- | --- | --- |
| The hook methods of `DomainConfig` (`startup`, `shutdown`, `check`, `seed`, `erase_subject`, `export_subject`, `check_application`, `deployment_warnings`, `stage`, `committed`, `stage_transaction`, `transaction_committed`, `migrated`), overridden | The points `on_<method>` of `domainkit.apps.hooks` and `domainkit.db.hooks`, registered in `ready()` | Removed them; `setup()` refuses a configuration that still defines one (`apps.E002`), in 2.0 too |
| `domainkit.ddd.preconditions.expect_version` | `UnitOfWork.expect(model, id, versions)` | Removed it, and the context-wide expectation |

### Removed after 1.5

1.0 renamed these names of 0.12, and froze the rest
([ADR 0125](adr/0125-freeze-the-public-api-for-1-0-renaming-what-was-never-published.md)).
With no project left on the old names, 1.6.0, the release after 1.5,
removed them, so each name has one home (DSGN-29). This was announced as
**Breaking** in the changelog;
[upgrading.md](upgrading.md#deprecated-removed-in-20) says what to write
instead.

| Removed | Use instead |
| --- | --- |
| `on_check` of `domainkit.apps.hooks` | `domainkit.apps.hooks.on_ready` |
| `DomainConfig.RETENTION` | `DomainConfig.retention` |
| `MESSAGING.SHUTDOWN_TIMEOUT` | `MESSAGING.DRAIN_TIMEOUT` |
| `domainkit.contrib.messaging.dbclock` | `domainkit.db.dbclock` |
| `contrib.contenttypes`'s `DEFAULT_PERMISSIONS`, `InstalledModel`, `ModelOptions`, `installed_models`, `model_options`, `content_type_key` | The same names of `domainkit.db.models` (`model_key` for `content_type_key`) |
| `contrib.webhooks.WebhookSettings` | `WebhooksSettings` |
| `Credentials.session` | `Credentials.login` |

Names that left `__all__` in 1.0 (internals that no page used) imported,
unchanged and without a warning, through 1.x. 2.0 makes them no promise:
`domainkit.contrib.webhooks.guard` no longer passes on the names of
`domainkit.http.guard`, and the others may change in any release.

## Security fixes and support

[SECURITY.md](../SECURITY.md) says how to report a vulnerability, and how
fast each step is answered. Since 2.0.0 (2026-11-05), these release
lines get fixes (INFRA-18):

| Release line | Gets | For how long |
| --- | --- | --- |
| The latest minor of the current major (`3.X`) | Every fix, of bugs and of vulnerabilities of every severity, as patch releases (`3.X.Y`) | Until the next minor is released |
| 1.8, the last 1.x minor | Fixes for critical and high severity vulnerabilities, as patch releases (`1.8.Y`) | Until 2027-11-05, 12 months from the release of 2.0.0 |
| 2.17, the last 2.x minor | Fixes for critical and high severity vulnerabilities, as patch releases (`2.17.Y`) | Until 2027-12-24, 12 months from the release of 3.0.0 |
| Every other 1.x and 2.x minor | Nothing: upgrade to the latest minor of its major, which breaks nothing | |
| Every 0.x release | Nothing: upgrade to 1.8, then to 2.0 ([upgrading.md](upgrading.md)) | |

- The severity is the one that `SECURITY.md`'s steps confirm. Each fix is
  published as a GitHub security advisory, which names the patch releases
  that carry it.
- A fix that cannot be backported to 1.8 without a breaking change is not
  backported: the advisory says so, and says what to upgrade to.
- Only the newest patch release of a supported line is supported. Upgrade
  within a line as soon as a patch is out.
- The Python versions a release supports are the ones its
  `requires-python` admits; CI tests every one of them (below). A Python
  version that its maintainers stop fixing is dropped in the next minor
  release.
- Fixes for 1.8 are made on a `1.x` maintenance branch, made from the
  `v1.8.0` tag when the first one is needed. `release.yml` and the
  rulesets, which release only commits of `main`, `2.x` and `3.0.x`,
  gain that branch then.
- Fixes for the last 2.x minor are made on the `2.x` maintenance branch,
  made from `main` before 3.0's first breaking change is merged there
  (below). A fix goes to `2.x` as a pull request, under the same ruleset
  and checks as `main`; its release pull request sets the version and the
  changelog there, and the tag goes on that release commit of `2.x`, as on
  `main`. The fix is then brought to `main` in a pull request of its own.
  `release.yml` publishes a tag on `2.x` only for a 2.x version
  (`.github/scripts/release_branch.py`), and no tag on any other branch
  but `main` and `3.0.x`.
- 3.0.2, a security patch of 3.0 released once `main` held 3.1's work,
  is made on the `3.0.x` maintenance branch, made from the `v3.0.1` tag
  and guarded by the same ruleset. `release.yml` publishes a tag on
  `3.0.x` only for a 3.0.x version. Once 3.1.0 is released, 3.0 gets no
  more fixes (the latest minor does), and `3.0.x` stays as it is.

## Supported Python and dependencies

**Python.** Each release supports the Python versions in
`requires-python` (currently 3.13 and later). CI tests each Python
release that `requires-python` admits: `test (3.13)`, `test (3.14)`, and
`test (3.15)` run the suite on the locked set, and the classifiers name
the same three. A new Python is added to the matrix, the ruleset, and the
classifiers once it is released; otherwise `requires-python` stops before
it (INFRA-17). Free-threaded 3.14t runs the tests of the state that
threads share (`test (3.14t)`), without the `immudb` extra, whose grpcio
and protobuf ship no wheels for it.

**Dependencies.** Each release declares compatible ranges for FastAPI,
Pydantic, SQLAlchemy, Alembic, and the database drivers. Raising a
minimum version is a minor-release change, and appears in the changelog.
The ranges follow one rule (ADR 0075):

- from the oldest version that CI tests, up to the dependency's next
  major version (`<1.0.0` for one still at 0.x);
- SQLAlchemy stops before its next minor (`<2.2`), because its second
  number marks API changes;
- `tzdata`, being data, has no top;
- nothing is pinned with `==`.

The lock file pins the set that CI's jobs test, the wheel's smoke test in
`build` included. The `newest` job installs the wheel with the newest
releases the ranges allow, and runs the suite on the newest Python. The
`oldest` job does the same at every range's floor, on the oldest Python.
Both run on every pull request and weekly, and both run pip-audit over
what they installed: a floor is past every advisory known for it, and a
floor that an advisory overtakes is raised (INFRA-15). When an upstream
release breaks the newest set, the next patch release fixes domainkit or
lowers that range's top. Renovate widens a range when a new major
appears, once CI passes with it.

**PostgreSQL.** Each release supports PostgreSQL 16 to 18 (TEST-18). CI
runs the suite against the newest (`integration`, on 18, with Python 3.13)
and the oldest (`postgresql (16)`, with Python 3.15), so each end of the
Python range meets PostgreSQL; both are required checks. Dropping a version is a
minor-release change, and appears in the changelog; a new major is added
once both jobs pass with it. SQLite is for development and tests.

**Declared imports.** Every package that the code imports is declared,
even one that another dependency already installs (anyio through
Starlette, pydantic-core through pydantic): in the dependencies when the
core imports it, otherwise in the extra of the feature that does
(`aiormq` in `rabbitmq`, `httpcore2` in `httpclient`, `grpcio`, `ecdsa`,
and `protobuf` in `immudb`). CI's lint job checks it with deptry
(`[tool.deptry]` in `pyproject.toml`).

## Making a release

This section is for maintainers.

Changes gather on `main`, where every pull request goes. A release is a
pull request to `main` that makes the release commit (steps 1 and 2
below); squash-merge it once CI passes, and step 4 tags that commit.

Before the release commit, refresh the data the package copies from
others, in a pull request of its own: `python3 .github/scripts/screen_data.py`
downloads IANA's list of top-level domains and Unicode's confusables, and
rewrites `src/domainkit/contrib/auth/tlds-alpha-by-domain.txt` and
`confusable-letters.txt`, which `holds_link` reads
([ADR 0180](adr/0180-refuse-links-a-person-typed-for-a-screen-and-a-reason-past-a-line.md)).
Review the diff (a domain added, a letter mapped anew), and note it in
the changelog if it changes what is refused.

1. Move the changelog's **Unreleased** entries under the new version and
   date (`## [X.Y.Z] - YYYY-MM-DD`), and leave **Unreleased** empty.
2. Update `version` in `pyproject.toml`. Steps 1 and 2 make the release
   commit; the tag goes on it, and on no other commit.
3. Squash-merge the release's pull request once CI passes. The push to `main` runs the whole CI
   workflow on the merged commit: lint, types, tests on every Python,
   integration against real servers, coverage, the benchmark ladder, the
   wheel's smoke test and bill of materials, Semgrep, pip-audit, and
   gitleaks.
   - Its build job points the README's and the project URLs' links to
     this repository at the tag `vX.Y.Z` before it builds, so the PyPI
     page links to the documents of the release, not to `main`
     (INFRA-22).
   - That run then attests the wheel and the sdist it built, with SLSA
     build provenance naming it, and the wheel's CycloneDX bill of
     materials, signed through GitHub. Check one with
     `gh attestation verify domainkit-X.Y.Z-py3-none-any.whl --repo karimmattar/domainkit --signer-workflow karimmattar/domainkit/.github/workflows/ci.yml`.
4. Tag that commit `vX.Y.Z`, and push the tag.
   `.github/workflows/release.yml` then:
   - checks that the tag matches the version, and is on a commit of
     `main`, so only changes that passed CI in a pull request are
     released;
   - checks that the commit is the release (`.github/scripts/release_check.py`,
     INFRA-16): the version is `X.Y.Z` or a pre-release (`aN`, `bN`,
     `rcN`); the changelog's newest section is the version's, dated, and
     **Unreleased** is empty; the version changed in that commit, or its
     changelog section was added in it (a tag on a later commit is
     refused, and the refusal prints the release commit's hash: delete
     the tag and put it there); and the version is newer than every tag
     of its line (`X.Y`), and a new line's first release newer than every
     tag;
   - finds the CI run of that commit's push to `main`, waits for it if it
     is still running, and stops unless each check that the `main`
     ruleset requires, and `attest`, succeeded in it
     (`.github/scripts/required_jobs.py`). The run's own conclusion is not
     used: it counts the advisory jobs, and `stress (3.14t)` crashes now
     and then inside SQLAlchemy on 3.14t (INFRA-14). Nothing is run twice
     (ADR [0007](adr/0007-own-repository-released-to-pypi.md#amendment-2026-10-26-010-a-release-reuses-mains-ci-run));
   - runs pip-audit and gitleaks again, because an advisory can appear
     after that run, and runs pip-audit over what the published ranges
     resolve to today, every extra included (INFRA-21);
   - checks that run's attestations of every file it publishes: signed by
     `ci.yml` on `main` at the tagged commit, on GitHub's runners;
   - waits for a reviewer to approve the `pypi` environment;
   - publishes the wheel and the sdist that CI built to PyPI, with their
     attestations.

   Before approving, the maintainer creates the GitHub Release for the
   tag by hand (Releases, Draft a new release), with the changelog's
   section for the version as its notes; the workflow makes none.

   The same tag runs `.github/workflows/docs.yml`, which publishes the
   documentation site to GitHub Pages
   ([ADR 0189](adr/0189-publish-the-documentation-site-from-the-newest-releases-tag.md)).
   Whatever tag starts it, it publishes the newest final release
   (`.github/scripts/newest_release.py`), so a pre-release, or a patch
   of an older line, leaves the site on that release. It first makes
   release.yml's three tag checks on that release, with every tag of a
   newer version left out (`release_check.py --as-pushed`), whether it
   was pushed before the release or after: a newer tag, such as a later
   line's pre-release, never refuses the release here, even one that
   refused it in release.yml. A tag that the other checks refuse
   publishes nothing. The site is built as CI's `docs-site` job builds
   it.

   CI keeps a run's `dist` and `sbom` for 90 days. To release an older
   commit, run its CI run again first (`gh run rerun <id>`). Each tag
   gets a release run of its own, never cancelled: push one tag per
   release.

### One-time setup

Before the first release:

- On PyPI, add a trusted publisher for the `domainkit` project: this
  repository, the workflow `release.yml`, and the environment `pypi`.
- On GitHub, create the `pypi` environment, and require a reviewer for
  it, so a pushed tag cannot publish without approval. Limit its
  deployments to `v*` tags. The workflow cannot check these settings:
  without them, a tag that passes CI publishes at once.
- Import the three rulesets in `.github/rulesets/` (Settings, Rules,
  Rulesets, New ruleset, Import a ruleset), and delete the ones they
  replace. With the GitHub CLI,
  `gh api --method POST repos/OWNER/REPO/rulesets --input .github/rulesets/main.json`
  creates one, and `--method PUT repos/OWNER/REPO/rulesets/ID` replaces
  one. Import `main.json` again whenever a change edits it (a check
  added, renamed, or removed). The release judges main's CI run by the
  `main.json` of the tagged commit, because its token cannot read the
  live ruleset; so a ruleset left behind gates pull requests on other
  checks than the release requires. `test_ci.py`, in the required test
  jobs, checks that the file names every check that CI gates a push on,
  and that a run with two jobs of a required check's name is refused.
  - `main.json`: changes reach `main` only as squash-merged pull
    requests, up to date with it, with these checks from GitHub Actions
    passing: `changes`, `docs`, `lint`, `test (3.13)`, `test (3.14)`,
    `test (3.15)`, `test (3.14t)`, `integration`, `postgresql (16)`,
    `bench`, `coverage`, `build`, `sbom`, `semgrep`, `docs-site`,
    `audit`, and `codeql` (from `codeql.yml`); and with no new CodeQL
    alert of high or critical security severity, or of error severity
    (its code scanning rule, INFRA-21).
  - A pull request that changes only `docs/**` and the Markdown at the
    top of the repository runs `docs` (the tests that read the docs),
    `docs-site`, `lint`, `semgrep`, `audit`, and `codeql`. The others are
    skipped, which reports success, and the test matrix skips its steps.
    Any other pull request runs them all, and skips `docs`.
  - Nobody pushes to `main` or rewrites it. An admin may bypass the rules
    only when merging a pull request, a choice that GitHub records.
  - These jobs run on pull requests but are not required:
    - `newest` and `oldest`: what upstream releases is not the change's
      doing;
    - `stress (3.14t)`, which runs the free-threading tests 30 times on
      3.14t. On 3.14.6t, the tests that make engines on several threads
      at once (marked `engines_on_threads`) crash the interpreter in some
      runs, inside SQLAlchemy's compiled extensions, at 0.9.2 too.
      `test (3.14t)` leaves those tests out, and a release ignores
      `stress (3.14t)` (INFRA-14);
    - `mutation (changed)` (0.12), which runs the mutants of the
      functions that a pull request changes, and fails when one lives,
      while the repository variable `MUTATION` is `on` (off since 1.5.0). An
      equivalent mutant can live, which the author explains rather than
      kills ([ADR 0106](adr/0106-mutate-what-a-pull-request-changes.md));
      and the shards it hands a large change's mutants to,
      `mutation (changed, N)`, and `mutation (changed, summary)`, which
      judges them (0.12.1).

    `domainkit_tests/test_ci.py` checks that this list is every other job
    a pull request runs, and is this one.
  - `release-tags.json`: nobody, admins included, moves or deletes a
    `v*` tag.
  - `release-tag-creation.json`: only admins create `v*` tags.
- Before 3.0's first breaking change is merged to `main`, make the `2.x`
  maintenance branch from `main`'s newest commit, and import `main.json`
  again, which now guards `2.x` too (its `ref_name` includes
  `refs/heads/2.x`). Make the branch first, before the ruleset targets
  it:
  1. Make the branch, at a commit of `main` whose CI run passed: on the
     repository's page, the branch menu (it shows `main`), type `2.x`,
     and choose "Create branch 2.x from main". With the GitHub CLI:
     `gh api repos/OWNER/REPO/git/refs -f ref=refs/heads/2.x -f sha=SHA`.
  2. Right after, since `2.x` has no protection until then: Settings,
     Rules, Rulesets, `main`, Target branches, Add target, Include by
     pattern, `2.x`, Add inclusion, Save changes. Or replace the ruleset
     with the file, as above (`--method PUT`). Then
     `gh api repos/OWNER/REPO/rules/branches/2.x` lists the rules that
     hold the branch: those of `main`.

  Renovate opens pull requests on `2.x` for vulnerabilities only
  (`renovate.json`, `baseBranchPatterns`).

  The `pypi` environment's rule, `v*` tags, already covers a tag on
  `2.x`, and still waits for its reviewer.
- The `main` ruleset requires no approving review while there is one
  maintainer. GitHub does not let authors approve their own pull
  requests, so requiring one would make every merge a bypass, which skips
  the checks too. With a second maintainer, set
  `required_approving_review_count` to 1, and `require_code_owner_review`
  and `require_last_push_approval` to `true` in `main.json`, and import
  it again.
- Renovate proposes dependency updates (`renovate.json`). Turn off
  Dependabot's security update pull requests (Settings, Advanced
  Security), but keep its alerts and the dependency graph, so that one
  bot proposes changes.
- Turn on private vulnerability reporting, which `SECURITY.md` asks
  reporters to use.
- Turn on GitHub Pages with GitHub Actions as its source (Settings,
  Pages, Build and deployment, Source). Pages makes the `github-pages`
  environment, which deploys from the default branch only: add a rule
  for the tags `v*` to it (Settings, Environments, `github-pages`,
  Deployment branches and tags). Until both are done, the deploy job of
  `docs.yml` fails on each tag, and nothing else does. The site is then
  at `https://karimmattar.github.io/domainkit/`.

## See also

- [Upgrading](upgrading.md): what to change, release by release.
- [The public API](api.md): every public name.
- [SECURITY.md](../SECURITY.md): reporting a vulnerability.
