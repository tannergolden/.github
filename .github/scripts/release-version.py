"""Check a version tag against Releases & Versioning before its release is drafted.

The release workflow runs this on each version tag pushed to the repository that calls it. It
reads the repository's version tags and their commits from the checkout, and from the API which
tags have a GitHub release, whether the tag is signed, and the 'semver:' label of the pull request
that merged each commit since the previous release. It then fails with the reason when the tag
breaks a rule, or writes the version, the previous release and the step between them to the step's
outputs.

A tag with a release, draft or published, has passed this check. A tag without one was refused,
or its release was deleted: it sets no version to follow, but its number stays taken while the tag
exists, so the next tag moves past it, as a wrong tag is answered with the next version.
"""

import json
import os
import re
import subprocess
import sys
from typing import NamedTuple

SEMVER = re.compile(
    r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)
CANDIDATE = re.compile(r"^rc\.([1-9]\d*)$")
RANK = {"none": 0, "patch": 1, "minor": 2, "major": 3}
FIRST = ((0, 1, 0), (1, 0, 0))
HEADER = re.compile(r"^(?P<type>[a-z]+)(?:\([^()]*\))?(?P<bang>!)?: ")
BREAKING = re.compile(r"^BREAKING[ -]CHANGE: ", re.M)
# The title types that change nothing that ships, as Pull Request Triage's default sets.
NO_RELEASE = ("docs", "test", "ci")


class Refused(Exception):
    """The tag breaks a rule; the message says which and what to do."""


class Change(NamedTuple):
    """One commit since the previous release, and the labels of the pull request that merged it,
    or None when no pull request did."""

    message: str
    labels: tuple | None = None


class Version(NamedTuple):
    major: int
    minor: int
    patch: int
    pre: str | None

    @property
    def core(self):
        return (self.major, self.minor, self.patch)

    @property
    def candidate(self):
        """The N of an -rc.N pre-release, or None."""
        match = CANDIDATE.match(self.pre or "")
        return int(match.group(1)) if match else None


def parse(name):
    match = SEMVER.match(name)
    if not match:
        return None
    return Version(int(match.group(1)), int(match.group(2)), int(match.group(3)), match.group(4))


def precedence(version):
    # SemVer 2.0.0 section 11: a pre-release ranks below its release, and its dot-separated
    # identifiers compare numerically when numeric, otherwise in ASCII order.
    if version.pre is None:
        return version.core + ((1,),)
    ids = tuple((0, int(i), "") if i.isdigit() else (1, 0, i) for i in version.pre.split("."))
    return version.core + ((0,) + ids,)


def text(core):
    return ".".join(map(str, core))


def step(old, new):
    """The one step from core old to core new, or None when new is not one step after old."""
    if new == (old[0] + 1, 0, 0):
        return "major"
    if new == (old[0], old[1] + 1, 0):
        return "minor"
    if new == (old[0], old[1], old[2] + 1):
        return "patch"
    return None


def change(old, new):
    """How far core new moved from core old: the largest number that changed."""
    if new[0] != old[0]:
        return "major"
    if new[1] != old[1]:
        return "minor"
    return "patch"


def bump_of(change):
    """The step one change calls for: its pull request's 'semver:' label, which Pull Request
    Triage sets by the bump table in Releases & Versioning and which also counts a deprecation, or
    without one, its title by the same table. Returns the step and what it was read from."""
    labelled = [
        label.removeprefix("semver: ")
        for label in change.labels or ()
        if label.removeprefix("semver: ") in RANK and label.startswith("semver: ")
    ]
    if labelled:
        return max(labelled, key=RANK.get), "label"
    message = change.message.strip()
    match = HEADER.match(message.split("\n", 1)[0])
    if not match:
        return "patch", "title"
    if match.group("bang") or BREAKING.search(message):
        return "major", "title"
    if match.group("type") == "feat":
        return "minor", "title"
    if match.group("type") in NO_RELEASE:
        return "none", "title"
    return "patch", "title"


def required_bump(changes, base):
    """The smallest step the changes since release base call for, with breaking changes and
    features one step smaller before 1.0.0, as Releases & Versioning sets."""
    required = max((bump_of(change)[0] for change in changes), key=RANK.get, default="none")
    if base.major == 0:
        # Until 1.0.0, a breaking change bumps MINOR and anything else bumps PATCH.
        required = {"major": "minor", "minor": "patch"}.get(required, required)
    return required


def verify(
    tag,
    tags,
    released,
    *,
    allow_prerelease=True,
    hotfix=False,
    missing_hotfixes=(),
    same_tree=lambda name: True,
    changes_since=lambda name: [],
):
    """Check tag against every other version tag in the repository.

    tags maps each other tag's name to its Version; released holds the names with a GitHub
    release. hotfix says the tag's commit has a single parent on the release branch, the squash
    commit of a hotfix rather than the merge of a promotion. missing_hotfixes lists the commits on
    the release branch that a pre-release's commit lacks. same_tree(name) says whether the tag's
    tree matches tag name's, and changes_since(name) gives the Changes from tag name to the tag.
    Returns the outputs, or raises Refused."""
    current = parse(tag)
    if current is None:
        raise Refused(
            f"{tag} is not 'v' followed by a Semantic Versioning 2.0.0 version, such as v1.4.0."
        )
    if current.pre is not None:
        if not allow_prerelease:
            raise Refused(f"{tag} is a pre-release, and this repository does not release them.")
        if current.candidate is None:
            raise Refused(
                f"{tag} is not a release candidate: a pre-release is -rc.N, such as "
                f"v{text(current.core)}-rc.1."
            )
        if missing_hotfixes:
            raise Refused(
                f"{tag} lacks {len(missing_hotfixes)} hotfix commit(s) on the release branch, "
                f"such as '{missing_hotfixes[0]}'. Merge the release branch back into the "
                "development branch and promote it, then tag a new candidate."
            )

    others = {name: version for name, version in tags.items() if name != tag}
    for name in sorted(others, key=lambda n: precedence(others[n])):
        # A stable release may sit below a later version's candidate: a hotfix ships while the
        # next minor is still a candidate.
        if current.pre is None and others[name].pre is not None:
            continue
        if name in released and precedence(others[name]) >= precedence(current):
            raise Refused(
                f"{tag} is not above {name}, which is released already. "
                "A version only grows, and is never reused."
            )

    stable = {n: v for n, v in others.items() if v.pre is None}
    anchor = max(stable, key=lambda n: precedence(stable[n]), default=None)
    if anchor is None:
        if current.core not in FIRST:
            raise Refused(
                f"{tag} would be the first release, which is v0.1.0, or v1.0.0 when others "
                "already run it in production or build on its public API."
            )
    else:
        moved = step(stable[anchor].core, current.core)
        if moved is None:
            raise Refused(
                f"{tag} does not follow {anchor} by one step: raise one number by one and reset "
                "the numbers after it to 0."
            )
        if hotfix and current.pre is None and moved != "patch":
            raise Refused(
                f"{tag} is on a hotfix, which is a patch release: tag "
                f"v{text(step_from(stable[anchor].core, 'patch'))}."
            )

    if current.pre is not None:
        numbers = [v.candidate for v in others.values() if v.core == current.core and v.candidate]
        expected = max(numbers, default=0) + 1
        if current.candidate != expected:
            raise Refused(
                f"{tag} is not the next candidate for {text(current.core)}: tag "
                f"v{text(current.core)}-rc.{expected}."
            )
    else:
        candidates = [
            n for n, v in others.items() if v.core == current.core and v.candidate and n in released
        ]
        if candidates:
            last = max(candidates, key=lambda n: others[n].candidate)
            if not same_tree(last):
                raise Refused(
                    f"{tag} does not hold the code {last} was validated with. Tag a new "
                    "candidate from the pre-release branch, and release that."
                )

    base = max(
        (n for n in stable if n in released), key=lambda n: precedence(stable[n]), default=None
    )
    outputs = {"version": tag[1:], "previous-tag": base or "", "bump": "first"}
    if base is None:
        outputs["notice"] = f"{tag} is the first release, so no earlier release constrains it."
        return outputs

    changes = changes_since(base)
    required = required_bump(changes, stable[base])
    if required == "none":
        raise Refused(
            f"Nothing since {base} changes what ships ({len(changes)} commit(s), each docs, test "
            "or ci, or labelled 'semver: none'), so there is nothing to release."
        )
    actual = change(stable[base].core, current.core)
    if RANK[actual] < RANK[required]:
        raise Refused(
            f"The commits since {base} call for a {required} release, but {tag} is a {actual} one."
        )
    outputs["bump"] = actual
    unlabelled = sum(1 for c in changes if bump_of(c)[1] == "title")
    read = f", {unlabelled} of them read from the title for want of a label" if unlabelled else ""
    outputs["notice"] = (
        f"{tag} is a {actual} release after {base}; its {len(changes)} commit(s) call for at "
        f"least a {required} release{read}."
    )
    return outputs


def step_from(core, kind):
    if kind == "major":
        return (core[0] + 1, 0, 0)
    if kind == "minor":
        return (core[0], core[1] + 1, 0)
    return (core[0], core[1], core[2] + 1)


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def api(path):
    """One GET from the REST API through gh, every page of a list joined into one."""
    out = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", path], check=True, capture_output=True, text=True
    ).stdout
    pages = json.loads(out)
    if all(isinstance(page, list) for page in pages):
        return [item for page in pages for item in page]
    return pages[0]


def main():
    tag = os.environ["TAG"]
    repo = os.environ["REPOSITORY"]
    release_branch = os.environ["RELEASE_BRANCH"]
    prerelease_branch = os.environ["PRERELEASE_BRANCH"]

    def fail(message):
        print(f"::error title=Release::{message}")
        sys.exit(1)

    current = parse(tag)
    if current is not None and os.environ.get("REQUIRE_SIGNED") == "true":
        ref = api(f"repos/{repo}/git/ref/tags/{tag}")
        if ref["object"]["type"] != "tag":
            fail(f"{tag} is a lightweight tag. Release tags are annotated and signed: git tag -s.")
        verification = api(f"repos/{repo}/git/tags/{ref['object']['sha']}").get("verification")
        if not (verification or {}).get("verified"):
            reason = (verification or {}).get("reason", "unknown")
            fail(f"GitHub does not show {tag} as Verified ({reason}).")

    commit = git("rev-parse", f"{tag}^{{commit}}").strip()
    branch = prerelease_branch if current is not None and current.pre else release_branch
    on_branch = subprocess.run(
        ["git", "merge-base", "--is-ancestor", commit, f"refs/remotes/origin/{branch}"]
    )
    if on_branch.returncode:
        fail(f"{tag} is not on {branch}, the branch a tag like it must sit on.")

    tags = {}
    for name in git("tag", "--list", "v*").split():
        version = parse(name)
        if version is not None and name != tag:
            tags[name] = version
    released = {release["tag_name"] for release in api(f"repos/{repo}/releases?per_page=100")}
    parents = git("rev-list", "--parents", "-n", "1", commit).split()[1:]
    missing = []
    if current is not None and current.pre:
        missing = git(
            "log", "--no-merges", "--format=%s", f"{commit}..refs/remotes/origin/{release_branch}"
        ).splitlines()

    def same_tree(name):
        return git("rev-parse", f"{tag}^{{tree}}") == git("rev-parse", f"{name}^{{tree}}")

    def changes_since(name):
        changes = []
        for sha in git("log", "--no-merges", "--format=%H", f"{name}..{commit}").split():
            # A topic pull request is squash-merged, so its pull request is the one whose merge
            # commit this is. Promotions that carried the commit list it too, but merged it as
            # part of a merge commit of their own.
            merged = [
                pull
                for pull in api(f"repos/{repo}/commits/{sha}/pulls?per_page=100")
                if pull.get("merge_commit_sha") == sha
            ]
            labels = tuple(label["name"] for label in merged[0]["labels"]) if merged else None
            changes.append(Change(git("log", "-1", "--format=%B", sha), labels))
        return changes

    try:
        outputs = verify(
            tag,
            tags,
            released,
            allow_prerelease=os.environ.get("ALLOW_PRERELEASE") == "true",
            # A single parent marks a hotfix only where promotions merge a separate pre-release
            # branch in; on one branch every squash commit has a single parent.
            hotfix=len(parents) == 1 and release_branch != prerelease_branch,
            missing_hotfixes=missing,
            same_tree=same_tree,
            changes_since=changes_since,
        )
    except Refused as refusal:
        fail(str(refusal))
    print(outputs.pop("notice"))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        for name, value in outputs.items():
            out.write(f"{name}={value}\n")


if __name__ == "__main__":
    main()
