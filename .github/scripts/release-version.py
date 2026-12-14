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
    number: int | None = None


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


def ladder(tags, released):
    """The stable version tags, the highest of them, which the next version steps from, and the
    highest with a release, which its changes are measured from."""
    stable = {n: v for n, v in tags.items() if v.pre is None}
    anchor = max(stable, key=lambda n: precedence(stable[n]), default=None)
    base = max(
        (n for n in stable if n in released), key=lambda n: precedence(stable[n]), default=None
    )
    return stable, anchor, base


def check_name(tag, allow_prerelease=True):
    """The checks the tag's name alone settles. Returns its Version, or raises Refused."""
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
    return current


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
    current = check_name(tag, allow_prerelease)
    if current.pre is not None:
        if missing_hotfixes:
            raise Refused(
                f"{tag} lacks {len(missing_hotfixes)} hotfix commit(s) on the release branch, "
                f"such as '{missing_hotfixes[0]}'. Merge the release branch back into the "
                "development branch and promote it, then tag a new candidate."
            )

    others = {name: version for name, version in tags.items() if name != tag}
    stable, anchor, base = ladder(others, released)
    for name in sorted(others, key=lambda n: precedence(others[n])):
        # A stable release may sit below a later version's candidate: a hotfix ships while the
        # next minor is still a candidate. A first release has no release to patch, so it rises
        # above every released candidate too.
        if current.pre is None and others[name].pre is not None and base is not None:
            continue
        if name in released and precedence(others[name]) >= precedence(current):
            raise Refused(
                f"{tag} is not above {name}, which is released already. "
                "A version only grows, and is never reused."
            )

    if anchor is None:
        if current.core not in FIRST:
            # A released 1.0.0 candidate leaves v0.1.0 below it.
            if any(others[n].core == FIRST[-1] for n in released if n in others):
                raise Refused(
                    f"{tag} would be the first release, which is v1.0.0, since a candidate of it "
                    "is released already."
                )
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


def propose(
    kind,
    tags,
    released,
    *,
    changes_since,
    same_tree=lambda name: True,
    missing_hotfixes=(),
):
    """The tag a promotion or hotfix pull request leads to, worked out from the same rules
    verify() holds it to.

    kind is 'candidate' for a promotion into the pre-release branch, 'release' for one into the
    release branch, and 'hotfix' for a hotfix into the release branch. changes_since(name) gives
    the Changes the pull request brings since release name, same_tree(name) says whether its head
    holds tag name's tree, and missing_hotfixes lists the release branch's commits its head lacks.
    Returns a dict: the tag, or why there is none in 'hold', 'problem' or a 'required' of none,
    with the previous release, the changes that set the step and the first versions open."""
    stable, anchor, base = ladder(tags, released)
    proposal = {
        "kind": kind,
        "base": base,
        "tag": None,
        "required": None,
        "changes": [],
        "hold": None,
        "problem": None,
    }
    if kind != "hotfix" and missing_hotfixes:
        proposal["hold"] = list(missing_hotfixes)
        return proposal
    if base is not None:
        changes = changes_since(base)
        required = required_bump(changes, stable[base])
        proposal.update(changes=changes, required=required)
        if required == "none":
            return proposal
        if kind == "hotfix" and required != "patch":
            proposal["problem"] = (
                f"A hotfix is a patch release, but this change calls for a {required} one. Make "
                "it on the development branch, and release it with the next promotion."
            )
            return proposal

    floor = max((tags[n].core for n in released if n in tags), default=None)
    # The first versions that reach any candidate already released: v1.0.0 alone after
    # v1.0.0-rc.1.
    proposal["first"] = [first for first in FIRST if floor is None or first >= floor]
    if anchor is None:
        # No stable tag yet: the smallest of them.
        core = next(iter(proposal["first"]), FIRST[-1])
    elif kind == "hotfix":
        core = step_from(stable[anchor].core, "patch")
    else:
        # The smallest step from the highest version tag that still moves far enough from the
        # previous release, and reaches any candidate already released past it.
        for size in ("patch", "minor", "major"):
            core = step_from(stable[anchor].core, size)
            far_enough = (
                base is None or RANK[change(stable[base].core, core)] >= RANK[proposal["required"]]
            )
            if far_enough and (floor is None or core >= floor):
                break
    numbers = [v.candidate for v in tags.values() if v.core == core and v.candidate]
    candidate = f"v{text(core)}-rc.{max(numbers, default=0) + 1}"
    tag = candidate if kind == "candidate" else f"v{text(core)}"
    if kind == "release":
        validated = [n for n, v in tags.items() if v.core == core and v.candidate and n in released]
        if validated:
            last = max(validated, key=lambda n: tags[n].candidate)
            if not same_tree(last):
                proposal["problem"] = (
                    f"The pre-release branch holds changes {last} was not validated with. Tag "
                    f"{candidate} on it and validate that before this merges."
                )
                return proposal
    try:
        verify(
            tag,
            tags,
            released,
            hotfix=kind == "hotfix",
            missing_hotfixes=missing_hotfixes if kind == "candidate" else (),
            same_tree=same_tree,
            changes_since=lambda name: proposal["changes"],
        )
    except Refused as refusal:
        proposal["problem"] = str(refusal)
        return proposal
    proposal["tag"] = tag
    return proposal


MARKER = "<!-- release-version-note -->"
WHAT = {
    "candidate": "This promotion makes a release candidate",
    "release": "This promotion makes a release",
    "hotfix": "This hotfix makes a patch release",
}


def cell(value):
    return value.replace("|", "\\|").replace("\n", " ")


def note(proposal, branches):
    """The version note for a promotion or hotfix pull request, in Markdown. branches names the
    'development', 'prerelease' and 'release' branches."""
    kind = proposal["kind"]
    target = branches["prerelease"] if kind == "candidate" else branches["release"]
    lines = [MARKER]
    if proposal["hold"]:
        first = proposal["hold"][0]
        lines += [
            "### ⏸️ Hold: merge the hotfix back first",
            "",
            f"`{branches['release']}` has {len(proposal['hold'])} commit(s) this pull request "
            f"lacks, such as `{first}`. Merge `{branches['release']}` back into "
            f"`{branches['development']}` by pull request, then promote it, so no release "
            "loses the fix.",
        ]
        return "\n".join(lines) + "\n"
    if proposal["tag"]:
        tag = proposal["tag"]
        lines += [
            f"### 🏷️ Next version: `{tag}`",
            "",
            f"{WHAT[kind]}. Once it merges, tag the commit it leaves on `{target}` and push the "
            "tag; 🏷️ Release Tag checks it and drafts the release.",
            "",
            "```bash",
            f"git switch {target}",
            "git pull --ff-only",
            f'git tag -s {tag} -m "Release {tag[1:]}"',
            f"git tag -v {tag}",
            f"git push origin tag {tag}",
            "```",
        ]
    elif proposal["required"] == "none":
        lines += [
            "### 🏷️ Nothing to release",
            "",
            f"Every change since `{proposal['base']}` is docs, tests or CI, or labeled "
            "`semver: none`, so this can merge without a tag.",
        ]
    else:
        lines += ["### ⚠️ No version yet", "", proposal["problem"]]

    lines.append("")
    if proposal["base"] is None and proposal["first"] == [FIRST[-1]]:
        lines.append(
            "This is the first release: `v1.0.0`, since a candidate of it is released already."
        )
    elif proposal["base"] is None:
        lines.append(
            "This is the first release: `v0.1.0`, or `v1.0.0` once others run it in production or "
            "build on its public API."
        )
    elif proposal["changes"]:
        required = proposal["required"]
        shifted = " (before 1.0.0, a breaking change is a minor and a feature a patch)"
        lines += [
            f"Since `{proposal['base']}`, {len(proposal['changes'])} change(s) call for a "
            f"{required} release{shifted if proposal['base'].startswith('v0.') else ''}:",
            "",
            "| Change | Counts as |",
            "| :-- | :-- |",
        ]
        for item in proposal["changes"]:
            size, source = bump_of(item)
            title = item.message.strip().split("\n", 1)[0]
            number = f"#{item.number} " if item.number else ""
            by = "its label" if source == "label" else "its title"
            lines.append(f"| {number}{cell(title)} | {size}, by {by} |")
    return "\n".join(lines) + "\n"


def kind_of(pull, repo, branches):
    """What a pull request leads to: 'candidate', 'release', 'hotfix', or None for a topic pull
    request or one from a fork."""
    if pull["head"].get("repo") is None or pull["head"]["repo"]["full_name"] != repo:
        return None
    base, head = pull["base"]["ref"], pull["head"]["ref"]
    if base == branches["prerelease"] and head == branches["development"]:
        return "candidate"
    if base == branches["release"] and head == branches["prerelease"]:
        return "release"
    if (
        base == branches["release"]
        and head not in branches.values()
        and branches["release"] != branches["prerelease"]
    ):
        # On one branch for both, every topic pull request lands where a hotfix would.
        return "hotfix"
    return None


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


def api_write(method, path, fields):
    subprocess.run(
        ["gh", "api", "-X", method, path, "--input", "-"],
        input=json.dumps(fields),
        check=True,
        capture_output=True,
        text=True,
    )


class History:
    """The repository's version tags, releases and commits, from the checkout and the API."""

    def __init__(self, repo, release_branch):
        self.repo = repo
        self.release_branch = release_branch

    def tags(self, leave_out=None):
        found = {}
        for name in git("tag", "--list", "v*").split():
            version = parse(name)
            if version is not None and name != leave_out:
                found[name] = version
        return found

    def released(self):
        return {r["tag_name"] for r in api(f"repos/{self.repo}/releases?per_page=100")}

    def same_tree(self, rev, other):
        return git("rev-parse", f"{rev}^{{tree}}") == git("rev-parse", f"{other}^{{tree}}")

    def missing_hotfixes(self, commit):
        """The release branch's commits that commit lacks, by subject."""
        return git(
            "log",
            "--no-merges",
            "--format=%s",
            f"{commit}..refs/remotes/origin/{self.release_branch}",
        ).splitlines()

    def changes(self, base, commit):
        changes = []
        for sha in git("log", "--no-merges", "--format=%H", f"{base}..{commit}").split():
            # A topic pull request is squash-merged, so its pull request is the one whose merge
            # commit this is. Promotions that carried the commit list it too, but merged it as
            # part of a merge commit of their own.
            merged = [
                pull
                for pull in api(f"repos/{self.repo}/commits/{sha}/pulls?per_page=100")
                if pull.get("merge_commit_sha") == sha
            ]
            labels = tuple(label["name"] for label in merged[0]["labels"]) if merged else None
            number = merged[0]["number"] if merged else None
            changes.append(Change(git("log", "-1", "--format=%B", sha), labels, number))
        return changes


def check_tag():
    """Release Tag: check the pushed tag, and write its outputs."""
    tag = os.environ["TAG"]
    repo = os.environ["REPOSITORY"]
    release_branch = os.environ["RELEASE_BRANCH"]
    prerelease_branch = os.environ["PRERELEASE_BRANCH"]
    history = History(repo, release_branch)

    def fail(message):
        print(f"::error title=Release::{message}")
        sys.exit(1)

    # The name first, so a tag pushed again on the right branch, or signed, has the right name too.
    allow_prerelease = os.environ.get("ALLOW_PRERELEASE") == "true"
    try:
        current = check_name(tag, allow_prerelease)
    except Refused as refusal:
        fail(str(refusal))
    if os.environ.get("REQUIRE_SIGNED") == "true":
        ref = api(f"repos/{repo}/git/ref/tags/{tag}")
        if ref["object"]["type"] != "tag":
            fail(f"{tag} is a lightweight tag. Release tags are annotated and signed: git tag -s.")
        verification = api(f"repos/{repo}/git/tags/{ref['object']['sha']}").get("verification")
        if not (verification or {}).get("verified"):
            reason = (verification or {}).get("reason", "unknown")
            fail(f"GitHub does not show {tag} as Verified ({reason}).")

    commit = git("rev-parse", f"{tag}^{{commit}}").strip()
    branch = prerelease_branch if current.pre else release_branch
    on_branch = subprocess.run(
        ["git", "merge-base", "--is-ancestor", commit, f"refs/remotes/origin/{branch}"]
    )
    if on_branch.returncode:
        fail(f"{tag} is not on {branch}, the branch a tag like it must sit on.")

    parents = git("rev-list", "--parents", "-n", "1", commit).split()[1:]
    try:
        outputs = verify(
            tag,
            history.tags(leave_out=tag),
            history.released(),
            allow_prerelease=allow_prerelease,
            # A single parent marks a hotfix only where promotions merge a separate pre-release
            # branch in; on one branch every squash commit has a single parent.
            hotfix=len(parents) == 1 and release_branch != prerelease_branch,
            missing_hotfixes=history.missing_hotfixes(commit) if current.pre else (),
            same_tree=lambda name: history.same_tree(tag, name),
            changes_since=lambda name: history.changes(name, commit),
        )
    except Refused as refusal:
        fail(str(refusal))
    print(outputs.pop("notice"))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        for name, value in outputs.items():
            out.write(f"{name}={value}\n")


def post_note(repo, number, body):
    """Add the note to the pull request, or bring the one already there up to date."""
    comments = api(f"repos/{repo}/issues/{number}/comments?per_page=100")
    ours = [c for c in comments if MARKER in (c.get("body") or "") and c["user"]["type"] == "Bot"]
    try:
        if not ours:
            api_write("POST", f"repos/{repo}/issues/{number}/comments", {"body": body})
            return "added"
        if ours[0]["body"] == body:
            return "already up to date"
        api_write("PATCH", f"repos/{repo}/issues/comments/{ours[0]['id']}", {"body": body})
        return "updated"
    except subprocess.CalledProcessError as error:
        reason = error.stderr.strip() or str(error)
        # A workflow command ends at a line break and decodes %, so those are escaped.
        shown = reason.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        if "HTTP 403" in reason and "rate limit" not in reason.lower():
            # Short of a rate limit, a 403 means the token may not comment here.
            print(f"::notice title=Release preview::#{number}: {shown}")
            return "not written, since the token cannot comment"
        # Any other failure, such as a server error, a rate limit or a note too long, is shown.
        print(f"::warning title=Release preview::#{number}: the note could not be written: {shown}")
        return "not written, since the write failed"


def preview():
    """Release Preview: put the version note on each promotion and hotfix pull request."""
    repo = os.environ["REPOSITORY"]
    development = os.environ.get("DEVELOPMENT_BRANCH") or api(f"repos/{repo}")["default_branch"]
    branches = {
        "development": development,
        "prerelease": os.environ.get("PRERELEASE_BRANCH", ""),
        "release": os.environ.get("RELEASE_BRANCH", ""),
    }
    if not (branches["prerelease"] and branches["release"]):
        print("No pre-release or release branch is set, so no pull request gets a version note.")
        return
    history = History(repo, branches["release"])
    if os.environ.get("NUMBER"):
        pulls = [api(f"repos/{repo}/pulls/{os.environ['NUMBER']}")]
    else:
        pulls = [
            pull
            for pull in api(f"repos/{repo}/pulls?state=open&per_page=100")
            if pull["base"]["ref"] in (branches["prerelease"], branches["release"])
        ]
    tags = released = None
    for pull in pulls:
        number = pull["number"]
        kind = kind_of(pull, repo, branches)
        if kind is None or pull["state"] != "open":
            print(f"#{number} is no open promotion or hotfix, so it gets no version note.")
            continue
        if tags is None:
            tags, released = history.tags(), history.released()
        head = pull["head"]["sha"]
        if subprocess.run(["git", "cat-file", "-e", f"{head}^{{commit}}"]).returncode:
            # The branch moved after the checkout.
            fetch = ["git", "fetch", "--quiet", "origin", head]
            if subprocess.run(fetch, capture_output=True).returncode:
                print(f"::notice title=Release preview::#{number}: its head could not be fetched.")
                continue
        if kind == "hotfix":
            # The hotfix is one change, counted by its own title and labels.
            message = f"{pull['title']}\n\n{pull.get('body') or ''}"
            labels = tuple(label["name"] for label in pull["labels"])
            hotfix = [Change(message, labels, number)]

            def changes_since(base, hotfix=hotfix):
                return hotfix
        else:

            def changes_since(base, head=head):
                return history.changes(base, head)

        def same_tree(name, head=head):
            return history.same_tree(head, name)

        proposal = propose(
            kind,
            tags,
            released,
            changes_since=changes_since,
            same_tree=same_tree,
            missing_hotfixes=history.missing_hotfixes(head),
        )
        outcome = post_note(repo, number, note(proposal, branches))
        found = proposal["tag"] or ("a hold" if proposal["hold"] else "no version")
        print(f"#{number}: {found}; the note is {outcome}.")


if __name__ == "__main__":
    preview() if os.environ.get("MODE") == "preview" else check_tag()
