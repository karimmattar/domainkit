"""The branch a pushed tag releases from: ``main``, or a maintenance branch.

release.yml publishes only commits of a branch whose pushes CI ran and
attested, under the same ruleset as ``main`` (``.github/rulesets/main.json``
targets both). Once 3.0's breaking changes reach ``main``, the last 2.x
minor gets its fixes on ``2.x``, made from ``main`` before the first of
them (docs/versioning.md, "Security fixes and support"). So the tagged
commit must be on one of these branches:

- ``main``, for any version: checked first, so a commit both branches
  hold is ``main``'s, whose CI run and attestations it has;
- ``2.x``, for a 2.x version only: a 3.0 tag there is refused;
- ``3.0.x``, for a 3.0.x version only, made from ``v3.0.1`` for a patch
  of 3.0 once ``main`` held 3.1's work: a 3.1 tag there is refused.

No other branch releases, whatever its name. Prints the branch, which
release.yml then reads CI's run and the attestations of; or prints why
the tag is refused to standard error and exits 1.

Usage: ``python3 .github/scripts/release_branch.py vX.Y.Z``, in the
repository, with its remote branches fetched (``fetch-depth: 0``).
"""

import subprocess
import sys
from collections.abc import Callable
from types import MappingProxyType
from typing import Final

from release_check import key

BRANCHES: Final = MappingProxyType({"main": None, "2.x": (2,), "3.0.x": (3, 0)})
"""The branches a release may come from, by the versions each releases.

None: any version; else the version's first numbers (``(3, 0)``: 3.0.Y).
In this order: ``main`` first.
"""


def _holds(branch: str) -> bool:
    """Whether the remote ``branch`` exists and holds the checked-out commit."""
    ref = f"refs/remotes/origin/{branch}"
    found = subprocess.run(  # noqa: S603 - git, fixed arguments and a ref of BRANCHES.
        ["git", "rev-parse", "--verify", "--quiet", ref],  # noqa: S607 - git from PATH.
        capture_output=True,
        check=False,
    )
    if found.returncode != 0:
        return False
    done = subprocess.run(  # noqa: S603 - git, fixed arguments and a ref of BRANCHES.
        ["git", "merge-base", "--is-ancestor", "HEAD", ref],  # noqa: S607 - git from PATH.
        check=False,
    )
    return done.returncode == 0


def branch(version: str, holds: Callable[[str], bool] = _holds) -> str | None:
    """The branch ``version``'s tagged commit releases from, or None.

    ``holds(branch)`` says whether a branch holds the commit.
    """
    parsed = key(version)
    if parsed is None:
        return None
    for name, line in BRANCHES.items():
        if (line is None or parsed[: len(line)] == line) and holds(name):
            return name
    return None


def main(argv: list[str]) -> int:
    """Print the branch of the tag ``argv[0]``; exit 1 if it has none."""
    [tag] = argv
    found = branch(tag.removeprefix("v"))
    if found is None:
        allowed = ", ".join(
            name if line is None else f"{name} (for {name} versions)"
            for name, line in BRANCHES.items()
        )
        print(  # noqa: T201 - the release's log.
            f"Tag {tag} is not on a commit of a release branch: {allowed}",
            file=sys.stderr,
        )
        return 1
    print(found)  # noqa: T201 - read by release.yml.
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
