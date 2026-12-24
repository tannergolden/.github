"""Check a version tag against Releases & Versioning before its release is drafted.

The release workflow runs this on each version tag pushed to the repository that calls it. It
reads the repository's version tags and their commits from the checkout, and from the API which
tags have a GitHub release, whether the tag is signed, and the 'semver:' label of the pull request
that merged each commit since the previous release. It then fails with the reason when the tag
breaks a rule, or writes the version, the previous release and the step between them to the step's
outputs.

A tag with a published release, or a draft with notes, has passed this check: the release job
writes notes into each draft it makes or fills in, and a build's draft has none until the job fills
it in. Any other tag was refused, or its release was deleted: it sets no version to follow, but its
number stays taken while the tag exists, so the next tag moves past it, as a wrong tag is answered
with the next version. The check cannot tell who wrote a draft's notes, so a draft given notes by
hand counts too.
"""

import fnmatch
import json
import os
import re
import secrets
import subprocess
import sys
import time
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
# An @ that can start a mention. GitHub starts none after a letter or a digit, as in an email
# address.
MENTION = re.compile(r"(?<![A-Za-z0-9])@(?=\S)")
# The title types that change nothing that ships where NO_RELEASE is not set, the default of the
# no-release-types input of Pull Request Triage and of Release.
NO_RELEASE = "docs, test, ci"


def no_release_types():
    """The title types that change nothing that ships: the comma-separated NO_RELEASE, which the
    caller's no-release-types input sets, in order and each once. Empty, it names none."""
    listed = os.environ.get("NO_RELEASE", NO_RELEASE).split(",")
    return tuple(dict.fromkeys(kind.strip() for kind in listed if kind.strip()))


def either(words):
    """The words as one choice: 'a', 'a or b', or 'a, b or c'."""
    words = list(words)
    return ", ".join(words[:-1]) + " or " + words[-1] if len(words) > 1 else "".join(words)


class Refused(Exception):
    """The tag breaks a rule; the message says which and what to do."""


class Change(NamedTuple):
    """One commit since the previous release, and the labels of the pull request that merged it,
    or None when no pull request did. ships says whether a commit no pull request merged changes
    a file 'shipped-paths' names."""

    message: str
    labels: tuple | None = None
    number: int | None = None
    ships: bool = False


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
    without one, its title by the same table. A commit no pull request merged that changes a
    shipped file takes at least a patch, as Pull Request Triage labels a pull request that does.
    Returns the step and what it was read from, in words that follow 'by its'."""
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
    if match.group("type") in no_release_types() and change.ships:
        return "patch", f"title, but it changes a file {code('shipped-paths')} names"
    if match.group("type") in no_release_types():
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
    # Build metadata is valid Semantic Versioning, but a tag holds nothing but the version.
    if "+" in tag:
        raise Refused(
            f"{tag} holds build metadata, the part from its +, but a tag is the version alone, "
            f"such as {tag.split('+', 1)[0]}."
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
    holds=lambda name: True,
    upstream=lambda: True,
    squashed=lambda: None,
    changes_since=lambda name: [],
):
    """Check tag against every other version tag in the repository.

    tags maps each other tag's name to its Version; released holds the names with a GitHub
    release. hotfix says the tag's commit has a single parent on the release branch, the squash
    commit of a hotfix rather than the merge of a promotion. missing_hotfixes lists the commits on
    the release branch that a pre-release's commit lacks. same_tree(name) says whether the tag's
    tree matches tag name's, holds(name) whether the tag's commit holds the commit tag name sits
    on, upstream() whether the pre-release branch, or the default branch where it is not the
    release branch, holds the tag's commit, squashed() the number of the pull request from the
    pre-release branch that left the tag's commit when it was squashed or rebased, or None, and
    changes_since(name) gives the Changes from tag name to the tag. Returns the outputs, or raises
    Refused."""
    current = check_name(tag, allow_prerelease)
    if current.pre is not None:
        if missing_hotfixes:
            raise Refused(
                f"{tag} lacks {len(missing_hotfixes)} hotfix commit(s) on the release branch, "
                f"such as '{missing_hotfixes[0]}'. Merge the release branch back into the "
                "development branch with a merge commit, not a squash, and promote it, then tag a "
                "new candidate."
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

    # A release holds its version's last released candidate: its code, and its commit, as a
    # promotion's merge commit does. A squash or a rebase copies the code alone, onto a commit
    # with a single parent, as a hotfix's is, so the commit is checked before the rule for
    # hotfixes, whose advice would pass the squash. A hotfix changes the code, so the code is
    # checked after that rule.
    candidates = [
        n
        for n, v in others.items()
        if current.pre is None and v.core == current.core and v.candidate and n in released
    ]
    last = max(candidates, key=lambda n: others[n].candidate, default=None)
    first = min(candidates, key=lambda n: others[n].candidate, default=None)
    has_code = last is not None and same_tree(last)
    if has_code and not holds(last):
        raise Refused(
            f"{tag} does not hold the commit {last} was tagged on, as when its promotion was "
            "squashed or rebased. Promote with a merge commit, and tag that merge commit."
        )
    # With no stable release yet there is no release to hotfix, so a release on a commit with a
    # single parent came from the pre-release branch or the default branch, which then holds it.
    # A refused stable tag left in place has no release, so the next tag is still the first.
    if base is None and current.pre is None and hotfix and not upstream():
        raise Refused(
            f"{tag} would be the first release, but its commit has a single parent, as a squashed "
            "or rebased promotion leaves. Promote with a merge commit, and tag that merge commit."
        )
    # A squashed or rebased promotion also leaves a commit with a single parent, as a hotfix does,
    # but with the pre-release branch's code, which no candidate need hold once the branch has
    # moved past its last one. The pull request that left the commit tells the two apart, before
    # the rules for the version's step would take the squash for a hotfix.
    if hotfix and current.pre is None:
        number = squashed()
        if number is not None:
            raise Refused(
                f"{tag} is on the commit promotion #{number} left when it was squashed or "
                "rebased. Promote with a merge commit, and tag that merge commit."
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
        # A hotfix takes the next free patch, past any whose released candidate it changes. It
        # patches a release, so before any stable version has one, a single parent marks none:
        # the rule for a first release above has checked where the commit came from.
        fixes = hotfix and current.pre is None and base is not None
        nearest = step_from(stable[anchor].core, "patch")
        patch = free_patch(nearest, others, released, same_tree) if fixes else None
        if moved is None and not (fixes and current.core == patch):
            raise Refused(
                f"{tag} does not follow {anchor} by one step: raise one number by one and reset "
                "the numbers after it to 0."
            )
        if fixes and current.core != patch:
            taken = (
                f" A candidate of v{text(nearest)} is released already, so v{text(nearest)} must "
                "ship that candidate's code."
                if patch != nearest
                else ""
            )
            raise Refused(
                f"{tag} is on a hotfix, which is a patch release: tag v{text(patch)}.{taken}"
            )

    if current.pre is not None:
        numbers = [v.candidate for v in others.values() if v.core == current.core and v.candidate]
        expected = max(numbers, default=0) + 1
        if current.candidate != expected:
            raise Refused(
                f"{tag} is not the next candidate for {text(current.core)}: tag "
                f"v{text(current.core)}-rc.{expected}."
            )
    elif last is not None and not has_code:
        raise Refused(
            f"{tag} does not hold the code {last} was validated with. Tag a new "
            "candidate from the pre-release branch, and release that."
        )

    # The notes start at the previous release. With none, GitHub chooses, and may start a
    # release's notes at its last candidate, which holds the same code, so they would list
    # nothing: they start at the version's first released candidate instead. When that is its last
    # too, it would list nothing either, so none is named.
    outputs = {
        "version": tag[1:],
        "previous-tag": base or "",
        "bump": "first",
        "notes-start": base or (first if first != last else None) or "",
    }
    if base is None:
        outputs["notice"] = f"{tag} follows no stable release, so no change is counted."
        return outputs

    changes = changes_since(base)
    required = required_bump(changes, stable[base])
    if not changes:
        raise Refused(
            f"{tag} holds no commit since {base}, merges aside, so there is nothing to release."
        )
    if required == "none":
        types = either(no_release_types())
        each = f"{types}, or labeled" if types else "labeled"
        raise Refused(
            f"Nothing since {base} changes what ships ({len(changes)} commit(s), each {each} "
            "'semver: none'), so there is nothing to release."
        )
    actual = change(stable[base].core, current.core)
    if RANK[actual] < RANK[required]:
        raise Refused(
            f"The commits since {base} call for a {required} release, but {tag} is a {actual} one."
        )
    outputs["bump"] = actual
    unlabelled = sum(1 for c in changes if bump_of(c)[1] != "label")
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


def free_patch(core, tags, released, same_tree=lambda name: False):
    """The first patch from core on that a hotfix may take. A version with a released candidate
    must ship the code of the last one, so a hotfix, which changes the code, passes over it, as
    Releases & Versioning sets: with v1.0.0 and v1.0.1-rc.1 released, it is v1.0.2. A commit with
    that candidate's code changes none of it, so the version stays open to it. verify() refuses a
    promotion's squash or rebase by the pull request that left it, but a commit that reached the
    release branch with no such pull request, as by a fast-forward or a pushed squash, has only
    its code to tell: it keeps its version, and cannot pass as the next patch to get around the
    commit check. same_tree(name) says whether the commit holds tag name's code."""
    while True:
        held = [n for n in released if n in tags and tags[n].core == core and tags[n].candidate]
        if not held or same_tree(max(held, key=lambda n: tags[n].candidate)):
            return core
        core = step_from(core, "patch")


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
    with the previous release, the changes that set the step, the first versions open, the
    highest stable tag in 'unpublished' when released lacks it, the highest version tag in 'top',
    and in 'waits' the tag with no release the version waits on."""
    stable, anchor, base = ladder(tags, released)
    proposal = {
        "kind": kind,
        "base": base,
        "tag": None,
        "required": None,
        "changes": [],
        "hold": None,
        "problem": None,
        # A tag whose release is a draft with notes, which the release check counts, or a tag the
        # check refused, with no release or a build's draft with none: Release preview's token
        # lists no draft, so it cannot tell the two apart.
        "unpublished": anchor if anchor is not None and anchor not in released else None,
        "top": max(tags, key=lambda n: precedence(tags[n]), default=None),
        "waits": None,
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
        if core != FIRST[0]:
            lifted = [n for n in released if n in tags and tags[n].core == floor]
            proposal["above"] = max(lifted, key=lambda n: tags[n].candidate or 0)
    elif kind == "hotfix":
        core = free_patch(step_from(stable[anchor].core, "patch"), tags, released, same_tree)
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
    if proposal["problem"] is None:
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
    # The check counts a draft with notes, which the preview cannot see, so the version waits while
    # one of these tags has no release the preview can see. Released, the highest version tag,
    # candidates aside, is the previous release the changes are measured from, and the highest of
    # all is one a release must reach and a candidate must rise above. A candidate that ranks
    # above it rises above it whatever its release, so for a candidate it counts only when it
    # ranks at or above it. A release holds the code of its version's last released candidate,
    # and a hotfix passes over a version with one, so the latest candidate of its version counts
    # too. A hotfix, a patch to the last release, rises above no later candidate. Whether any
    # other tag's release is a draft changes nothing the check decides about the version the note
    # gives.
    watched = [anchor]
    top = proposal["top"]
    if kind == "candidate":
        if top is not None and precedence(tags[top]) >= precedence(parse(tag)):
            watched.append(top)
    elif kind != "hotfix" or anchor is None:
        watched.append(top)
    if kind != "candidate":
        own = [n for n, v in tags.items() if v.core == core and v.candidate]
        watched.append(max(own, key=lambda n: tags[n].candidate, default=None))
    unseen = [name for name in watched if name is not None and name not in released]
    if unseen:
        waits = max(unseen, key=lambda n: precedence(tags[n]))
        if waits == proposal["top"]:
            role = "the highest version tag"
        elif waits == anchor:
            role = "the highest version tag, candidates aside"
        else:
            role = f"the latest candidate of v{text(core)}"
        # The version the note would give were the tag refused, named when it steps past the tag
        # and no other tag with no release the preview can see ranks above the previous release,
        # or, with no previous release, when there is no other such tag: a draft with notes among
        # them could still refuse it.
        doubt = [n for n in tags if n != waits and n not in released]
        alone = all(
            base is not None and precedence(tags[n]) < precedence(tags[base]) for n in doubt
        )
        past = (
            alone
            and proposal["problem"] is None
            and precedence(parse(tag)) > precedence(tags[waits])
        )
        proposal["waits"] = waits
        proposal["problem"] = waiting(waits, role, tag if past else None)
        return proposal
    if proposal["problem"] is None:
        proposal["tag"] = tag
    return proposal


def waiting(waits, role, past):
    """Why there is no version yet while waits, a tag whose release the release check may count,
    has no release the preview can see, and what to do. role says which tag it is, and past is
    the version the note would give were waits refused, when that steps past it and no other tag
    with no release the preview can see could still refuse it."""
    # Dependabot offers a tag once its cooldown passes, whether or not it has a release, so a
    # refused tag stays only where no other repository would be offered it.
    keep = (
        f", or, where no other repository pins this one's tags, keep it and tag {past}, the next "
        "version past it"
        if past
        else ""
    )
    return (
        f"{waits} is {role}, but it has no published release. Release Tag counts a draft "
        "release once it has notes, as each draft it makes or fills in has, and the job that "
        "writes this note cannot see drafts, so it cannot tell which version Release Tag would "
        f"accept. If the release of {waits} is a draft with notes, publish it. If {waits} was "
        "tagged before this repository had Release Tag, publish a release for it. If Release Tag "
        f"refused {waits}, delete the tag{keep}. The next run then brings this note up to date."
    )


MARKER = "<!-- release-version-note -->"
# Who writes the note: the job's GITHUB_TOKEN comments as this app.
BOT = "github-actions[bot]"
WHAT = {
    "candidate": "This promotion makes a release candidate",
    "release": "This promotion makes a release",
    "hotfix": "This hotfix makes a patch release",
}


def cell(value):
    return value.replace("|", "\\|").replace("\n", " ")


def code(value):
    """Untrusted text as inline code: one line, fenced by more backticks than it holds."""
    value = " ".join(str(value).split()) or " "
    fence = "`" * (max((len(r) for r in re.findall(r"`+", value)), default=0) + 1)
    pad = " " if value[0] == "`" or value[-1] == "`" else ""
    return f"{fence}{pad}{value}{pad}{fence}"


def plain(value):
    """Untrusted text as plain words: one line, every Markdown and HTML character escaped. The
    run summaries call this text(), a name this script already gives to a version's numbers."""
    return re.sub(r"([\\`*_{}\[\]()<>#+\-.!|~@&]|:(?=//))", r"\\\1", " ".join(str(value).split()))


def unmentioned(value):
    """value with a zero-width space after each @ that can start a mention, so the mention links
    and notifies nobody. GitHub finds mentions in a comment as it renders, once Markdown has
    dropped any backslash before the @, so escaping the @ alone is not enough. discussion-posts.py
    holds the same, since each script stands alone."""
    return MENTION.sub("@\u200b", value)


def logged(*lines):
    """Lines that hold outside text, such as a commit's subject, for the log. The runner reads a
    line that starts with :: as a workflow command, and ##[ anywhere in a line too, so commands
    stay stopped while they print, under a random token none can hold. Each control character
    shows as its code, so each line stays one line."""
    token = secrets.token_hex(16)
    print(f"::stop-commands::{token}")
    for line in lines:
        print(re.sub(r"[\x00-\x1f\x7f]", lambda m: f"\\x{ord(m[0]):02x}", str(line)))
    print(f"::{token}::")


def note(proposal, branches):
    """The version note for a promotion or hotfix pull request, in Markdown. branches names the
    'development', 'prerelease' and 'release' branches."""
    kind = proposal["kind"]
    target = branches["prerelease"] if kind == "candidate" else branches["release"]
    lines = [MARKER]
    if proposal["hold"]:
        # A commit's subject is outside text: as inline code, it adds no link, image, mention or
        # HTML comment.
        first = proposal["hold"][0]
        # A squash brings the hotfix's code back without its commit, so the hold would stay.
        lines += [
            "### ⏸️ Hold: merge the hotfix back first",
            "",
            f"`{branches['release']}` has {len(proposal['hold'])} commit(s) this pull request "
            f"lacks, such as {code(first)}. Merge `{branches['release']}` back into "
            f"`{branches['development']}` by pull request, from a branch cut from "
            f"`{branches['development']}`, and land it with a merge commit: choose Create a merge "
            "commit from the merge button's menu. A squash leaves this hold in place. Then "
            "promote it, so no release loses the fix.",
        ]
        return "\n".join(lines) + "\n"
    if proposal["tag"]:
        tag = proposal["tag"]
        # A squash or a rebase leaves the release branch without the commits the candidates sit
        # on, and Release Tag refuses a release that does not hold its last candidate's.
        how = (
            " Merge it with a merge commit: choose Create a merge commit from the merge "
            "button's menu."
            if kind == "release"
            else ""
        )
        lines += [
            f"### 🏷️ Next version: `{tag}`",
            "",
            f"{WHAT[kind]}.{how} Once it merges, tag the commit it leaves on `{target}` and push "
            "the tag; 🏷️ Release Tag checks it and drafts the release.",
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
        types = either(code(kind) for kind in no_release_types())
        titled = f"has a {types} title, or " if types else ""
        lines += [
            "### 🏷️ Nothing to release",
            "",
            f"Every change since `{proposal['base']}` {titled}is labeled `semver: none`, so this "
            "can merge without a tag.",
        ]
    else:
        lines += ["### ⚠️ No version yet", "", proposal["problem"]]

    lines.append("")
    if proposal["base"] is None and proposal["unpublished"]:
        # Stable tags, none with a release the preview can see, though a candidate's may be: the
        # next version steps past the highest, so it is no first version.
        lines.append(
            "No version tag, candidates aside, has a published release yet, so no change is "
            f"counted. The next version steps past `{proposal['unpublished']}`, the highest of "
            "them."
        )
    elif proposal["base"] is None and proposal["waits"]:
        # Only candidates, one with no release the preview can see: which version comes first
        # turns on it.
        lines.append(
            "Only candidates are tagged yet, so no change is counted. The first version waits on "
            f"`{proposal['waits']}`, which has no published release."
        )
    elif proposal["base"] is None and proposal["first"] == [FIRST[-1]]:
        lines.append(
            "No version is tagged yet, candidates aside, so no change is counted. The first "
            "release is `v1.0.0`, since a candidate of it is released already."
        )
    elif proposal["base"] is None:
        lines.append(
            "No version is tagged yet, candidates aside, so no change is counted. The first "
            "release is `v0.1.0`, or `v1.0.0` once others run it in production or build on its "
            "public API."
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
            # As plain words, with each mention broken, the subject adds no link, image, mention
            # or HTML comment, and stays in its cell.
            lines.append(f"| {number}{plain(unmentioned(title))} | {size}, by its {source} |")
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
    """One GET from the REST API through gh, every page of a list joined into one. A 4xx would
    answer the same again, so it fails at once. Any other failure, such as a 5xx in a brief
    outage or a dropped connection, is tried again after 10 and then 30 seconds. What gh says
    about a failure that lasts goes to the log. The version is named, since a later one, which gh
    may come to ask for, leaves out the merge_commit_sha that ties a commit to its pull request."""
    version = "X-GitHub-Api-Version: 2022-11-28"
    command = ["gh", "api", "-H", version, "--paginate", "--slurp", path]
    for wait in (10, 30, None):
        done = subprocess.run(command, capture_output=True, text=True)
        if not done.returncode:
            break
        if wait is None or re.search(r"HTTP 4\d\d", done.stderr):
            said = done.stderr.strip().splitlines() or [f"exit code {done.returncode}"]
            logged(f"gh api {path} failed: {said[0]}", *said[1:])
            raise subprocess.CalledProcessError(done.returncode, command, done.stdout, done.stderr)
        time.sleep(wait)
    pages = json.loads(done.stdout)
    if all(isinstance(page, list) for page in pages):
        return [item for page in pages for item in page]
    return pages[0]


def api_write(method, path, fields):
    """One write to the REST API through gh. Returns GitHub's answer, such as the comment made."""
    out = subprocess.run(
        ["gh", "api", "-X", method, path, "--input", "-"],
        input=json.dumps(fields),
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    try:
        return json.loads(out)
    except ValueError:
        # The write needs no answer, so one that is not JSON, or none, is no failure.
        return {}


class History:
    """The repository's version tags, releases and commits, from the checkout and the API."""

    def __init__(self, repo, release_branch, shipped=()):
        self.repo = repo
        self.release_branch = release_branch
        self.shipped = shipped

    def tags(self, leave_out=None):
        found = {}
        for name in git("tag", "--list", "v*").split():
            version = parse(name)
            if version is not None and name != leave_out:
                found[name] = version
        return found

    def released(self):
        """The tags whose release counts: a published one, or a draft with notes, as each draft
        the release job makes or fills in has. A build's draft has none until the job fills it in,
        so one left by a refused tag counts as no release."""
        return {
            r["tag_name"]
            for r in api(f"repos/{self.repo}/releases?per_page=100")
            if not r.get("draft") or r.get("body")
        }

    def same_tree(self, rev, other):
        return git("rev-parse", f"{rev}^{{tree}}") == git("rev-parse", f"{other}^{{tree}}")

    def holds(self, commit, name):
        """Whether commit holds the commit tag name sits on. git exits 1 for one it does not hold,
        and any other failure is raised as git() raises it."""
        command = ["git", "merge-base", "--is-ancestor", f"{name}^{{commit}}", commit]
        found = subprocess.run(command, capture_output=True, text=True)
        if found.returncode not in (0, 1):
            raise subprocess.CalledProcessError(
                found.returncode, command, found.stdout, found.stderr
            )
        return found.returncode == 0

    def on_branch(self, commit, branch):
        """Whether branch, as the remote has it, holds commit. A branch the remote lacks holds
        nothing. git exits 1 for a ref it cannot find and for a commit the branch does not hold,
        and any other failure is raised as git() raises it."""
        ref = f"refs/remotes/origin/{branch}"
        for command in (
            ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
            ["git", "merge-base", "--is-ancestor", commit, ref],
        ):
            found = subprocess.run(command, capture_output=True, text=True)
            if found.returncode not in (0, 1):
                raise subprocess.CalledProcessError(
                    found.returncode, command, found.stdout, found.stderr
                )
            if found.returncode:
                return False
        return True

    def has_release_branch(self):
        """Whether the release branch exists, which a repository makes no earlier than its first
        release."""
        return self.has_branch(self.release_branch)

    def has_branch(self, branch):
        """Whether the checkout holds the branch. git exits 1 for a ref it cannot find, and any
        other failure, such as a checkout git cannot read, is raised as git() raises it."""
        ref = f"refs/remotes/origin/{branch}^{{commit}}"
        command = ["git", "rev-parse", "--verify", "--quiet", ref]
        found = subprocess.run(command, capture_output=True, text=True)
        if found.returncode not in (0, 1):
            raise subprocess.CalledProcessError(
                found.returncode, command, found.stdout, found.stderr
            )
        return found.returncode == 0

    def missing_hotfixes(self, commit):
        """The release branch's commits that commit lacks, by subject: none while the release
        branch does not exist."""
        if not self.has_release_branch():
            return []
        return git(
            "log",
            "--no-merges",
            "--format=%s",
            f"{commit}..refs/remotes/origin/{self.release_branch}",
        ).splitlines()

    def squashed(self, commit, branch):
        """The number of the pull request from branch, in this repository, whose squash or rebase
        left commit, or None. GitHub gives a merged pull request's merge_commit_sha as its merge
        commit, its squash commit, or the commit a rebase moved the base to, so for a commit with
        a single parent it names a squash or a rebase. REST API version 2026-03-10 drops the
        field, so a pull request without it is raised as an error, not read as no squash."""
        for pull in api(f"repos/{self.repo}/commits/{commit}/pulls?per_page=100"):
            if "merge_commit_sha" not in pull:
                raise RuntimeError(
                    f"GitHub gave pull request #{pull.get('number')} of {commit} with no "
                    "merge_commit_sha, so a squashed promotion cannot be told from a hotfix."
                )
            if pull["merge_commit_sha"] != commit:
                continue
            head = pull["head"]
            if head["ref"] == branch and (head.get("repo") or {}).get("full_name") == self.repo:
                return pull["number"]
        return None

    def changes(self, base, commit):
        changes = []
        for sha in git("log", "--no-merges", "--format=%H", f"{base}..{commit}").split():
            # A topic pull request is squash-merged, so its pull request is the one whose merge
            # commit this is. Promotions that carried the commit list it too, but merged it as
            # part of a merge commit of their own. With no such pull request, a topic one may have
            # landed with a merge commit too. It is the merged one with a semver label, which a
            # promotion does not take. Where several list the commit, every label counts, so the
            # order GitHub lists them in decides nothing, and the one with the largest is named.
            pulls = api(f"repos/{self.repo}/commits/{sha}/pulls?per_page=100")
            for pull in pulls:
                if "merge_commit_sha" not in pull:
                    raise RuntimeError(
                        f"GitHub gave pull request #{pull.get('number')} of {sha} with no "
                        "merge_commit_sha, so the label its change counts by cannot be told."
                    )
            merged = [pull for pull in pulls if pull["merge_commit_sha"] == sha] or [
                pull
                for pull in pulls
                if pull.get("merged_at")
                and any(label["name"].startswith("semver: ") for label in pull["labels"])
            ]
            named = {p["number"]: tuple(label["name"] for label in p["labels"]) for p in merged}
            labels = tuple(name for names in named.values() for name in names) if merged else None
            number = max(named, key=lambda n: RANK[bump_of(Change("", named[n]))[0]], default=None)
            ships = not merged and self.ships(sha)
            changes.append(Change(git("log", "-1", "--format=%B", sha), labels, number, ships))
        return changes

    def ships(self, sha):
        """Whether the commit changes a file the repository ships, as Pull Request Triage reads a
        pull request's files: a pattern's * also matches across folders, and a renamed file counts
        by its old path too."""
        if not self.shipped:
            return False
        listed = git(
            "diff-tree", "--no-commit-id", "--root", "-r", "-z", "--name-only", "--no-renames", sha
        )
        paths = {path for path in listed.split("\0") if path}
        return any(fnmatch.fnmatchcase(path, pattern) for path in paths for pattern in self.shipped)


def shipped_paths():
    """The patterns of the shipped-paths input, one a line."""
    return [line.strip() for line in os.environ.get("SHIPPED", "").splitlines() if line.strip()]


def check_tag():
    """Release Tag: check the pushed tag, write its outputs, and on every outcome leave the check's
    part of the run summary for the job's summary step."""
    seen = {"tag": os.environ["TAG"]}
    try:
        verify_tag(seen)
    except Exception as error:
        record_check(seen, "failed", failure(error))
        raise


def verify_tag(seen):
    """The checks of check_tag(), keeping in seen what each found, for the summary."""
    tag = os.environ["TAG"]
    repo = os.environ["REPOSITORY"]
    release_branch = os.environ["RELEASE_BRANCH"]
    prerelease_branch = os.environ["PRERELEASE_BRANCH"]
    default_branch = os.environ.get("DEFAULT_BRANCH", "")
    shipped = shipped_paths()
    # Each line is one pattern, so a comma most likely joins two, which as one line match no
    # file. A line holds no line break, and a workflow command's message turns %25 back into %,
    # so only that is escaped. Release Preview reads the same input in Pull Request Triage, whose
    # labels job warns of it in the same run, so only the tag check warns here.
    for pattern in shipped:
        if "," in pattern:
            shown = pattern.replace("%", "%25")
            print(
                f"::warning title=Release::The shipped-paths line '{shown}' holds a comma, but "
                "each line is one pattern. Write one pattern a line."
            )
    history = History(repo, release_branch, shipped)
    seen["release_branch"] = release_branch

    def fail(message):
        # A refusal can quote a commit's subject or the no-release-types input. A workflow
        # command's message ends at a line break and turns %25 back into %, so both are escaped.
        shown = " ".join(message.split()).replace("%", "%25")
        print(f"::error title=Release::{shown}")
        record_check(seen, "refused", plain(message[:1000]))
        sys.exit(1)

    # The name first, so a tag pushed again on the right branch, or signed, has the right name too.
    allow_prerelease = os.environ.get("ALLOW_PRERELEASE") == "true"
    try:
        current = check_name(tag, allow_prerelease)
    except Refused as refusal:
        fail(str(refusal))
    seen["prerelease"] = current.pre is not None
    if os.environ.get("REQUIRE_SIGNED") == "true":
        ref = api(f"repos/{repo}/git/ref/tags/{tag}")
        if ref["object"]["type"] != "tag":
            seen["signed"] = "no: it is a lightweight tag"
            fail(f"{tag} is a lightweight tag. Release tags are annotated and signed: git tag -s.")
        verification = api(f"repos/{repo}/git/tags/{ref['object']['sha']}").get("verification")
        if not (verification or {}).get("verified"):
            reason = (verification or {}).get("reason", "unknown")
            seen["signed"] = f"no: GitHub does not show it as Verified ({code(reason)})"
            fail(f"GitHub does not show {tag} as Verified ({reason}).")
        seen["signed"] = "yes, and Verified by GitHub"
    else:
        seen["signed"] = f"not checked, since {code('require-signed-tag')} is off"

    commit = git("rev-parse", f"{tag}^{{commit}}").strip()
    branch = prerelease_branch if current.pre else release_branch
    seen.update(commit=commit, branch=branch)
    # git cannot read a branch the checkout lacks, which would read as a tag off it, as where a
    # repository that tags on its default branch alone keeps the Release and Preview defaults.
    if not history.has_branch(branch):
        seen.update(on_branch=False, branch_missing=True)
        fail(
            f"{tag} must sit on {branch}, but the repository has no such branch. Pass the branches "
            "it tags on as release-branch and prerelease-branch, or both empty for its default "
            "branch."
        )
    on_branch = subprocess.run(
        ["git", "merge-base", "--is-ancestor", commit, f"refs/remotes/origin/{branch}"]
    )
    seen["on_branch"] = not on_branch.returncode
    if on_branch.returncode:
        fail(f"{tag} is not on {branch}, the branch a tag like it must sit on.")

    parents = git("rev-list", "--parents", "-n", "1", commit).split()[1:]
    # A single parent marks a hotfix only where promotions merge a separate pre-release branch in;
    # on one branch every squash commit has a single parent. Where the pre-release branch does not
    # exist, as in a repository that tags on Release alone and keeps the Preview default, nothing
    # is promoted either. A candidate's branch exists by now, so for one, only the names count.
    separate = release_branch != prerelease_branch and history.has_branch(prerelease_branch)
    single = len(parents) == 1
    hotfix = single and separate
    tags, released = history.tags(leave_out=tag), history.released()
    # Where candidates and releases share one branch, its later commits are no hotfixes, so a
    # candidate behind its tip lacks none.
    missing = history.missing_hotfixes(commit) if current.pre and separate else ()
    # The release branch holds every tag on it, so where it is the default branch, that branch
    # shows nothing of where a release came from.
    sources = [
        name
        for name in dict.fromkeys((prerelease_branch, default_branch))
        if name and name != release_branch
    ]
    # Before any stable version has a release, a single parent asks only where the commit came
    # from, so the summary names the branches that may hold it.
    first_release = ladder(tags, released)[2] is None
    seen.update(hotfix=hotfix, missing=list(missing), sources=sources, first_release=first_release)
    if current.pre and not separate:
        seen["one_branch"] = True
    elif current.pre and not history.has_release_branch():
        seen["no_release_branch"] = True
    elif not current.pre and single and not separate and release_branch != prerelease_branch:
        # A merge commit is no hotfix on any branches, so only a single parent needs the reason.
        seen["no_prerelease_branch"] = prerelease_branch

    def changes_since(name):
        # verify() reads the changes once; the summary lists the same ones.
        seen["base"], seen["changes"] = name, history.changes(name, commit)
        return seen["changes"]

    def squashed():
        # The summary names the promotion, so a squash the check refuses reads as no hotfix. A read
        # that fails leaves squash_unread, so the summary does not call the tag a hotfix either.
        seen["squash_unread"] = True
        seen["squashed"] = history.squashed(commit, prerelease_branch)
        del seen["squash_unread"]
        return seen["squashed"]

    try:
        outputs = verify(
            tag,
            tags,
            released,
            allow_prerelease=allow_prerelease,
            hotfix=hotfix,
            missing_hotfixes=missing,
            same_tree=lambda name: history.same_tree(tag, name),
            holds=lambda name: history.holds(commit, name),
            upstream=lambda: any(history.on_branch(commit, name) for name in sources),
            squashed=squashed,
            changes_since=changes_since,
        )
    except Refused as refusal:
        fail(str(refusal))
    notice = outputs.pop("notice")
    print(notice)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        for name, value in outputs.items():
            out.write(f"{name}={value}\n")
    seen["outputs"] = outputs
    record_check(seen, "passed", plain(notice))


def failure(error):
    """What stopped a run, as its summary says it: the command that failed and what it said."""
    if isinstance(error, subprocess.CalledProcessError):
        command = " ".join(map(str, error.cmd)) if isinstance(error.cmd, list) else str(error.cmd)
        said = error.stderr.decode() if isinstance(error.stderr, bytes) else error.stderr or ""
        said = said.strip() or f"exit code {error.returncode}"
        return f"The command {code(command[:1000])} failed: {code(said[:1000])}"
    return f"It stopped on an error: {code(f'{type(error).__name__}: {error}'[:1000])}"


def count(number, noun):
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def pull_link(repo, number):
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    return f"[#{number}]({server}/{repo}/pull/{number})"


def changes_table(repo, changes, heading, columns):
    """The changes as table rows, 50 at most and the rest in the log. columns is 'labels' to show
    each change's pull request labels."""
    lines = [
        "",
        heading,
        "",
        "| Change | Pull request |" + (" Labels |" if columns == "labels" else "") + " Counts as |",
        "| --- | --- |" + (" --- |" if columns == "labels" else "") + " --- |",
    ]
    for item in changes[:50]:
        size, source = bump_of(item)
        subject = item.message.strip().split("\n", 1)[0]
        number = pull_link(repo, item.number) if item.number else "none"
        labels = f" {', '.join(cell(code(label)) for label in item.labels or ()) or 'none'} |"
        lines.append(
            f"| {plain(subject[:200])} | {number} |{labels if columns == 'labels' else ''}"
            f" {size}, by its {source} |"
        )
    if len(changes) > 50:
        lines += ["", f"…and {len(changes) - 50} more, listed in the log."]
        listed = []
        for item in changes:
            subject = item.message.strip().split("\n", 1)[0]
            number = f"#{item.number}" if item.number else "no pull request"
            listed.append(f"Change: {subject} ({number})")
        logged(*listed)
    return lines


def shifted(base):
    """The note on a smaller step before 1.0.0, for a previous release base."""
    if base and base.startswith("v0."):
        return " (before 1.0.0, a breaking change counts as a minor and a feature as a patch)"
    return ""


def no_release_branch(branch):
    """The hotfixes fact of a candidate while the release branch does not exist."""
    return f"none to hold, since {code(branch)} does not exist yet"


def check_part(seen, outcome):
    """The version check's part of the release run's summary, in Markdown lines."""
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repo = os.environ.get("REPOSITORY", "")
    tag, base = seen["tag"], seen.get("base")
    if outcome == "passed":
        previous = seen["outputs"]["previous-tag"]
        if previous:
            words = f"a {seen['outputs']['bump']} release after {code(previous)}"
        else:
            # A candidate is no release, and the first release is still to come.
            words = (
                "a candidate before the first release"
                if seen.get("prerelease")
                else "the first release"
            )
        lines = [f"#### ✅ Version check: {words}", ""]
    else:
        lines = [
            f"#### ❌ Version check: {'refused' if outcome == 'refused' else 'could not finish'}",
            "",
        ]
    kind = "a release candidate" if seen.get("prerelease") else "a release"
    shown = code(tag) + (f", {kind}" if "prerelease" in seen else "")
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", seen.get("commit", "")):
        shown += f", at [`{seen['commit'][:12]}`]({server}/{repo}/commit/{seen['commit']})"
    facts = [("Tag", shown)]
    if "signed" in seen:
        facts.append(("Signed", seen["signed"]))
    if "on_branch" in seen:
        where = "" if seen["on_branch"] else "not "
        why = ", since the repository has no such branch" if seen.get("branch_missing") else ""
        facts.append(("Branch", f"{where}on {code(seen['branch'])}, where {kind} must sit{why}"))
    if "hotfix" in seen and not seen.get("prerelease"):
        absent = seen.get("no_prerelease_branch")
        # Said as the check held the tag: a squash it found, a first release's origin, or the
        # next free patch. A read of the squash's pull request that failed leaves it unknown.
        if seen.get("squash_unread"):
            hotfix = "not known, since the pull request that left its commit could not be read"
        elif seen["hotfix"] and seen.get("squashed") is not None:
            hotfix = (
                "no: its commit has a single parent, but promotion "
                f"{pull_link(repo, seen['squashed'])} left it when squashed or rebased"
            )
        elif seen["hotfix"] and seen.get("first_release"):
            where = " or ".join(code(name) for name in seen["sources"])
            hotfix = (
                "not counted, since no stable version has a release yet: its commit has a single "
                f"parent, so {where} must hold it"
            )
        elif seen["hotfix"]:
            hotfix = "yes: its commit has a single parent, so it takes the next free patch"
        elif absent:
            hotfix = f"not counted, since the repository has no {code(absent)}"
        else:
            hotfix = "no"
        facts.append(("Hotfix", hotfix))
    if "missing" in seen and seen.get("prerelease"):
        missing, branch = seen["missing"], code(seen["release_branch"])
        if seen.get("no_release_branch"):
            held = no_release_branch(seen["release_branch"])
        elif seen.get("one_branch"):
            held = f"none to hold, since candidates and releases share {branch}"
        elif not missing:
            held = f"it holds every commit on {branch}"
        else:
            held = (
                f"it lacks {count(len(missing), 'commit')} on {branch}, such as "
                f"{plain(missing[0][:200])}"
            )
        facts.append(("Hotfixes", held))
    if base is not None or outcome == "passed":
        facts.append(
            ("Previous release", code(base) if base else "none: it follows no stable release")
        )
    if "changes" in seen:
        changes = seen["changes"]
        required = required_bump(changes, parse(base))
        read, smaller = f"{count(len(changes), 'change')} since {code(base)}", shifted(base)
        if outcome == "passed":
            bump, verb = seen["outputs"]["bump"], "calls" if len(changes) == 1 else "call"
            facts.append(
                (
                    "Step",
                    f"{bump}, where its {read} {verb} for at least a {required} release{smaller}",
                )
            )
        else:
            facts.append(("Required step", f"{required}{smaller}, from its {read}"))
    lines += [f"- **{name}:** {value}" for name, value in facts]
    if seen.get("changes"):
        lines += changes_table(
            repo, seen["changes"], f"The changes it read since {code(base)}:", "labels"
        )
    return lines


def record_check(seen, outcome, lead):
    """Leaves the version check's part of the summary under RUNNER_TEMP, for the summary step
    that writes the job's one heading: passed, refused or failed, a lead in Markdown, and the
    part itself."""
    temp = os.environ.get("RUNNER_TEMP")
    if not temp:
        return
    part = {"outcome": outcome, "lead": lead, "markdown": "\n".join(check_part(seen, outcome))}
    with open(os.path.join(temp, "release-check.json"), "w", encoding="utf-8") as out:
        json.dump(part, out)


# The note each post_note() call left or found, by pull request number: its comment's id, and the
# error of a write that failed, so the run summary can link the note and say what went wrong.
NOTED = {}


def retired(pull, repo, absent=None):
    """The note of a pull request that no longer leads to a release, as after its base changed."""
    return (
        f"{MARKER}\n### ➖ No version note\n\nThis pull request no longer leads to a release: "
        f"{why_no_note(pull, repo, absent)}. The version this note gave before no longer applies.\n"
    )


def post_note(repo, number, body, add=True):
    """Add the note to the pull request, or bring the one already there up to date. With add
    false, only a note already there changes: the outcome is None where there is none."""
    comments = api(f"repos/{repo}/issues/{number}/comments?per_page=100")
    # The note is this job's own: GITHUB_TOKEN writes as github-actions[bot], and another app's
    # comment that quotes the marker is not one to edit.
    ours = [
        c
        for c in comments
        if MARKER in (c.get("body") or "") and (c.get("user") or {}).get("login") == BOT
    ]
    NOTED[number] = {"id": ours[0]["id"]} if ours else {}
    try:
        if not ours:
            if not add:
                return None
            made = api_write("POST", f"repos/{repo}/issues/{number}/comments", {"body": body})
            NOTED[number] = {"id": (made or {}).get("id")}
            return "added"
        if ours[0]["body"] == body:
            return "already up to date"
        api_write("PATCH", f"repos/{repo}/issues/comments/{ours[0]['id']}", {"body": body})
        return "updated"
    except subprocess.CalledProcessError as error:
        reason = error.stderr.strip() or str(error)
        NOTED[number]["error"] = reason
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
    """Release Preview: put the version note on each promotion and hotfix pull request, and say in
    the run summary, on every outcome, what each note proposes and what became of it."""
    NOTED.clear()
    report = {
        "repo": os.environ["REPOSITORY"],
        "branches": None,
        "notes": [],
        "others": [],
        "retired": [],
    }
    try:
        put_notes(report)
    except Exception as error:
        write_summary(preview_summary(report, error))
        raise
    write_summary(preview_summary(report))


def put_notes(report):
    """Puts the notes, keeping in report what the summary needs: the branches, each promotion and
    hotfix pull request with its proposal and what became of its note, and the other pull
    requests."""
    repo = report["repo"]
    development = os.environ.get("DEVELOPMENT_BRANCH") or api(f"repos/{repo}")["default_branch"]
    branches = {
        "development": development,
        "prerelease": os.environ.get("PRERELEASE_BRANCH", ""),
        "release": os.environ.get("RELEASE_BRANCH", ""),
    }
    report["branches"] = branches
    if not (branches["prerelease"] and branches["release"]):
        print("No pre-release or release branch is set, so no pull request gets a version note.")
        return
    history = History(repo, branches["release"], shipped_paths())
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
        absent = None
        if kind == "hotfix" and not history.has_branch(branches["prerelease"]):
            # The checkout holds every branch. Nothing is promoted from a pre-release branch it
            # lacks, so, as on one branch, a topic pull request is no hotfix, and the tag check
            # counts none there either.
            kind, absent = None, branches["prerelease"]
            report["no_prerelease_branch"] = absent
        if kind is None or pull["state"] != "open":
            print(f"#{number} is no open promotion or hotfix, so it gets no version note.")
            report["others"].append(pull)
            ours = (pull["head"].get("repo") or {}).get("full_name") == repo
            if pull["state"] == "open" and ours:
                # An open pull request of this repository leads to no version here, as when its
                # base changed: a note it had says so, and none is added. A closed one keeps it.
                outcome = post_note(repo, number, retired(pull, repo, absent), add=False)
                if outcome:
                    report["retired"].append(
                        {"pull": pull, "outcome": outcome, "noted": NOTED.get(number, {})}
                    )
                    print(f"#{number}: its note no longer applies, and is {outcome}.")
            continue
        entry = {"pull": pull, "kind": kind}
        report["notes"].append(entry)
        if tags is None:
            tags, released = history.tags(), history.released()
        head = pull["head"]["sha"]
        if subprocess.run(["git", "cat-file", "-e", f"{head}^{{commit}}"]).returncode:
            # The branch moved after the checkout, which keeps no credentials: gh lends the fetch
            # the job's token, as Size label's fetches, which a private repository needs.
            helper = "credential.helper=!gh auth git-credential"
            fetch = ["git", "-c", "credential.helper=", "-c", helper, "fetch", "--quiet", "origin"]
            if subprocess.run([*fetch, head], capture_output=True).returncode:
                print(f"::notice title=Release preview::#{number}: its head could not be fetched.")
                entry["unfetched"] = True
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
        entry["proposal"] = proposal
        if kind == "candidate" and not history.has_release_branch():
            entry["no_release_branch"] = True
        outcome = post_note(repo, number, note(proposal, branches))
        entry.update(outcome=outcome, noted=NOTED.get(number, {}))
        found = proposal["tag"] or ("a hold" if proposal["hold"] else "no version")
        print(f"#{number}: {found}; the note is {outcome}.")


def write_summary(lines):
    """Adds the lines to the step's run summary, where the step has one."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as out:
            out.write("\n".join(lines) + "\n")


LEADS_TO = {"candidate": "a release candidate", "release": "a release", "hotfix": "a patch release"}


def outcome_of(entry):
    """A note's outcome in a few words: the version it proposes, or why there is none."""
    proposal = entry.get("proposal")
    if entry.get("unfetched"):
        return "head not fetched"
    if proposal is None:
        return "not worked out"
    if proposal["tag"]:
        return code(proposal["tag"])
    if proposal["hold"]:
        return "on hold"
    return "nothing to release" if proposal["required"] == "none" else "no version yet"


def needs_look(entry):
    """Whether a person must act on the pull request or its note."""
    proposal = entry.get("proposal")
    if entry.get("unfetched") or proposal is None or proposal["hold"] or proposal["problem"]:
        return True
    return entry.get("outcome") not in ("added", "updated", "already up to date")


def note_words(entry, repo):
    """What became of the note, linked where it is."""
    noted, outcome = entry.get("noted") or {}, entry.get("outcome")
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    number = entry["pull"]["number"]
    url = ""
    if isinstance(noted.get("id"), int):
        url = f"{server}/{repo}/pull/{number}#issuecomment-{noted['id']}"
    if noted.get("error") or (outcome or "").startswith("not written"):
        # Why it was not written, as the step decided: a token that may not comment, or another
        # failure. Its error says more.
        words = outcome if (outcome or "").startswith("not written") else "not written"
        stays = f"; the [note there]({url}) stays as it was" if url else ""
        error = noted.get("error") or "no error given"
        return f"{words}: {code(error[:1000])}{stays}"
    words = {"already up to date": "up to date"}.get(outcome, outcome or "not written")
    return f"[{words}]({url})" if url else words


def entry_facts(entry, repo, branches):
    """The facts of one promotion or hotfix pull request's note, as summary lines."""
    pull, kind, proposal = entry["pull"], entry["kind"], entry.get("proposal")
    via = "it is a hotfix from" if kind == "hotfix" else "it promotes"
    head, base_branch = code(pull["head"]["ref"]), code(pull["base"]["ref"])
    facts = [("Leads to", f"{LEADS_TO[kind]}, since {via} {head} into {base_branch}")]
    if entry.get("unfetched"):
        sha = code(pull["head"]["sha"][:12])
        facts.append(
            ("Proposes", f"nothing: its head {sha} could not be fetched, so it got no note")
        )
    elif proposal is None:
        facts.append(("Proposes", "nothing: the run stopped before it was worked out"))
    else:
        base, hold = proposal["base"], proposal["hold"]
        if proposal["tag"]:
            proposes = code(proposal["tag"])
        elif hold:
            release = code(branches["release"])
            proposes = (
                f"nothing yet, on hold: {release} has {count(len(hold), 'commit')} this pull "
                f"request lacks, such as {plain(hold[0][:200])}. Merge {release} back into "
                f"{code(branches['development'])} first, with a merge commit"
            )
        elif proposal["required"] == "none":
            proposes = "nothing: no change in it changes what ships"
        else:
            proposes = f"nothing yet: {plain(proposal['problem'][:1000])}"
        facts += [
            ("Proposes", proposes),
            ("Base release", code(base) if base else first_release(proposal)),
        ]
        if proposal["required"] is not None:
            read = f"{count(len(proposal['changes']), 'change')} since {code(base)}"
            facts.append(("Required step", f"{proposal['required']}{shifted(base)}, from {read}"))
        if entry.get("no_release_branch"):
            facts.append(("Hotfixes", no_release_branch(branches["release"])))
        facts.append(("Note", note_words(entry, repo)))
    lines = [f"- **{name}:** {value}" for name, value in facts]
    if proposal and proposal["changes"]:
        # The changes whose own step is the largest set the step the release needs.
        top = max((bump_of(change)[0] for change in proposal["changes"]), key=RANK.get)
        if top != "none":
            setters = [change for change in proposal["changes"] if bump_of(change)[0] == top]
            lines += changes_table(
                repo, setters, f"Changes that set the step ({len(setters)}):", "plain"
            )
    return lines


def why_no_note(pull, repo, absent=None):
    """Why the pull request gets no note. absent names the missing pre-release branch that keeps
    a topic pull request into the release branch from counting as a hotfix."""
    head = pull.get("head") or {}
    if (head.get("repo") or {}).get("full_name") != repo:
        return "it comes from a fork, so it is a topic pull request"
    if pull.get("state") != "open":
        return "it is not open"
    base = (pull.get("base") or {}).get("ref", "")
    merges = f"it merges {code(head.get('ref', ''))} into {code(base)}"
    if absent:
        return f"{merges}, which is no hotfix, since the repository has no {code(absent)}"
    return f"{merges}, which is no promotion or hotfix"


def retired_facts(retired, repo, single):
    """A fact for each note the run found no longer applies, and what became of it, linked where
    it is."""
    lines = []
    for entry in retired[:50]:
        where = "" if single else f" on {pull_link(repo, entry['pull']['number'])}"
        words = note_words(entry, repo)
        if entry["outcome"] == "updated":
            words += " to say it no longer applies"
        elif entry["outcome"] == "already up to date":
            words += ": it says it no longer applies"
        lines.append(f"- **Earlier note{where}:** {words}")
    return lines


def first_release(proposal):
    """The base release fact with no previous release: none, and any released candidate the
    first release rises above, or the tag with no published release it steps past or waits on."""
    if proposal.get("unpublished"):
        return (
            f"none published: the next version steps past {code(proposal['unpublished'])}, which "
            "has no published release"
        )
    if proposal.get("waits"):
        return (
            f"none published: the first version waits on {code(proposal['waits'])}, which has no "
            "published release"
        )
    above = proposal.get("above")
    if above:
        return (
            "none yet: no version is tagged, candidates aside, and the first release rises "
            f"above {code(above)}, a candidate already released"
        )
    return "none yet: no version is tagged, candidates aside"


def preview_summary(report, error=None):
    """The Release preview job's run summary, in Markdown lines: each promotion and hotfix pull
    request's version or why it has none, the release and changes behind it, and its note."""
    repo, branches, entries = report["repo"], report["branches"], report["notes"]
    single = bool(os.environ.get("NUMBER"))
    # An earlier note that no longer applies, but could not be changed, is one to look at.
    retired = report.get("retired") or []
    stale = any(entry["outcome"].startswith("not written") for entry in retired)

    def heading(icon, outcome, lead):
        return [f"### {icon} Release preview: {outcome}", "", lead]

    if error is None and not entries:
        if branches and not (branches["prerelease"] and branches["release"]):
            return heading(
                "➖",
                "version notes off",
                "No pre-release or release branch is set, so no pull request gets a version note.",
            )
        if single and report["others"]:
            pull = report["others"][0]
            number = pull["number"]
            why = why_no_note(pull, repo, report.get("no_prerelease_branch"))
            lines = heading(
                "⚠️" if stale else "➖",
                f"no note for #{number}",
                f"{pull_link(repo, number)} gets no version note: {why}.",
            )
            return lines + ([""] + retired_facts(retired, repo, single) if retired else [])
        lines = heading(
            "⚠️" if stale else "➖",
            "no open promotion or hotfix",
            f"No open pull request into {code(branches['prerelease'])} or "
            f"{code(branches['release'])} is a promotion or a hotfix, so none gets a version note.",
        )
    elif error is not None:
        lines = heading("❌", "could not finish", failure(error))
    elif single and len(entries) == 1:
        entry = entries[0]
        number = entry["pull"]["number"]
        lines = heading(
            "⚠️" if needs_look(entry) else "✅",
            f"{outcome_of(entry)} for #{number}",
            f"Worked out the version {pull_link(repo, number)} leads to once it merges, with the "
            "release workflow's own checks, and put it in a note on the pull request.",
        )
        return (
            lines
            + ["", f"- **Pull request:** {pull_link(repo, number)}"]
            + entry_facts(entry, repo, branches)
        )
    else:
        look = sum(1 for entry in entries if needs_look(entry))
        lines = heading(
            "⚠️" if look or stale else "✅",
            count(len(entries), "version note") + (f", {look} to look at" if look else ""),
            "Worked out the version each open promotion and hotfix leads to once it merges, with "
            "the release workflow's own checks, and brought its note up to date.",
        )
    if report["others"]:
        others = report["others"]
        shown = ", ".join(pull_link(repo, pull["number"]) for pull in others[:50])
        more = f" and {len(others) - 50} more" if len(others) > 50 else ""
        lines += ["", f"- **No note:** {shown}{more}, since none is an open promotion or hotfix"]
        if report.get("no_prerelease_branch"):
            absent = code(report["no_prerelease_branch"])
            lines.append(f"- **Hotfixes:** not counted, since the repository has no {absent}")
        lines += retired_facts(retired, repo, single)
    for entry in entries[:50]:
        icon = "⚠️" if needs_look(entry) else "✅"
        link = pull_link(repo, entry["pull"]["number"])
        lines += ["", f"#### {icon} {link}: {outcome_of(entry)}", ""]
        lines += entry_facts(entry, repo, branches)
    if len(entries) > 50:
        lines += ["", f"…and {len(entries) - 50} more, listed in the log."]
    return lines


if __name__ == "__main__":
    preview() if os.environ.get("MODE") == "preview" else check_tag()
