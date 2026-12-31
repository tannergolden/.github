"""Release version: counts the version a promotion or a hotfix leads to from the 'semver:' labels
of the pull requests it holds, so nobody chooses a version.

The count starts at the last release, the highest vX.Y.Z tag the release branch holds, or at v0.0.0
before a first one. It goes through the pull requests merged since, in the order they merged:

- 'semver: minor' raises the middle number and sets the last to 0, and 'semver: patch' raises the
  last. They mean the same before v1.0.0 as after it.
- 'semver: major' makes it X.0.0. One release moves the major once, whatever else it holds.
- 'semver: none' moves nothing. A release that only holds such changes is none.

A promotion into the pre-release branch leads to a candidate, vX.Y.Z-rc.N, whose number never goes
below an earlier candidate's. One into the release branch leads to the version of the candidate it
holds. A hotfix leads to the next free patch.

A pull request with no label yet counts by the rules of semver-label.py, as does a commit no pull
request merged. The summary names each label those rules disagree with, unless an administrator set
it."""

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple

spec = importlib.util.spec_from_file_location(
    "semver_label", Path(__file__).with_name("semver-label.py")
)
semver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(semver)
semver.JOB = "Next version"
code, cell, gh, git = semver.code, semver.cell, semver.gh, semver.git

VERSION = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-rc\.([1-9]\d*))?")
FIRST = (0, 0, 0)


class Refused(Exception):
    """A rule the promotion or hotfix breaks: which one, and what to do."""


class Tag(NamedTuple):
    """A version tag: its three numbers, and the N of a candidate's -rc.N, 0 for a release."""

    core: tuple
    candidate: int


class Change(NamedTuple):
    """One pull request the version counts, or one commit no pull request merged, with number None:
    its title, the last word of its label, how that was found, and a note for a person or None."""

    number: int | None
    title: str
    label: str
    found: str
    note: str | None


def parse(name):
    """The Tag a name stands for, or None for one of any other style."""
    match = VERSION.fullmatch(name)
    return match and Tag(tuple(int(part) for part in match.groups()[:3]), int(match[4] or 0))


def named(core, candidate=0):
    return "v" + ".".join(map(str, core)) + (f"-rc.{candidate}" if candidate else "")


def count(base, labels):
    """The version these labels lead to from BASE, in the order their pull requests merged."""
    major, minor, patch = base
    if "major" in labels:
        return (major + 1, 0, 0)
    for label in labels:
        if label == "minor":
            minor, patch = minor + 1, 0
        elif label == "patch":
            patch += 1
    return (major, minor, patch)


def next_candidate(base, labels, tags):
    """The candidate a promotion into the pre-release branch leads to, or None where nothing it
    holds counts."""
    core = count(base, labels)
    if core == base:
        return None
    # A label changed since the last candidate may give a lower count, and its number stands.
    core = max([core, *(tag.core for tag in tags if tag.candidate and tag.core > base)])
    if Tag(core, 0) in tags:
        raise Refused(
            f"The count leads to {named(core)}, but a tag of that name is already there, and the "
            "release branch does not hold it. Merge what it holds back, or remove the tag."
        )
    return Tag(core, 1 + max((tag.candidate for tag in tags if tag.core == core), default=0))


def next_patch(base, tags):
    """The version a hotfix leads to: the next patch no tag has taken, a candidate's included."""
    taken = {tag.core for tag in tags}
    major, minor, patch = base
    while (major, minor, patch + 1) in taken:
        patch += 1
    return Tag((major, minor, patch + 1), 0)


def last_release(branch, settings):
    """The numbers of the last release, the tag that holds them, and the tag's name for the
    summary, for the release branch as origin has it. The tag is None before a first release."""
    names = git("tag", "--merged", f"refs/remotes/origin/{branch}").decode().split()
    releases = {name: parse(name) for name in names}
    stable = [name for name, tag in releases.items() if tag and not tag.candidate]
    if stable:
        last = max(stable, key=releases.get)
        return releases[last].core, last
    # A tag such as 2026.12.1 or pkg-a@3.1.0 is a release too, but gives no number to count from.
    if not [name for name in names if not re.match(r"v\d+\.\d+\.\d+-", name)]:
        return FIRST, None
    newest = git("for-each-ref", "--sort=-creatordate", "--format=%(refname:lstrip=2)", "refs/tags")
    last = next(name for name in newest.decode().split() if name in releases)
    start = parse(str(settings.get("start-from", "")))
    if start is None or start.candidate:
        raise Refused(
            f"The last release is {last}, which is no version such as v1.4.0, so there is none to "
            f"count from. Set start-from in {semver.SETTINGS} to the version it stands for."
        )
    return start.core, last


def date(seconds):
    """A time in seconds as GitHub writes one."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def rules_say(commit, pull, released, latest):
    """The label semver-label.py's rules give a commit's change, by the settings the commit holds,
    or by LATEST where it holds none, and why they could not judge it, or None."""
    try:
        settings = semver.read_settings(commit) or latest
        files, title = semver.changed_files(f"{commit}^1", commit), pull["title"]
        by_bot = (pull.get("user") or {}).get("type") == "Bot"
        change = semver.judge_breaks(settings, files, released, title, pull.get("body"), by_bot)
        return semver.work_out(settings, files, title, change)[0].split()[1], None
    except semver.Unreadable as e:
        # What cannot be read counts, as any doubt does.
        return "patch", f"{e.args[0]} cannot be read"


def changes_since(repo, last, head, long_lived, settings):
    """The changes HEAD holds and the last release does not, in the order they merged."""
    span = [head, *([f"^refs/tags/{last}"] if last else [])]
    commits = {}
    for line in git("log", "--format=%H %ct %P", *span).decode().splitlines():
        commit, when, *parents = line.split()
        commits[commit] = (int(when), parents)
    if not commits:
        return []
    released = last and semver.what_it_held(last, f"refs/tags/{last}")
    # GitHub's clock makes both dates, and a day more costs one page of the list at most.
    oldest = min(when for when, _ in commits.values()) - 24 * 60 * 60
    merged = {
        pull["number"]: pull
        for pull in semver.merged_after(repo, date(oldest))
        if pull["merge_commit_sha"] in commits
        and pull["base"]["ref"] in long_lived
        and not semver.carries(repo, pull, long_lived)
    }
    held, found = set(), []
    for number, pull in merged.items():
        commit = pull["merge_commit_sha"]
        parents = commits[commit][1]
        held.add(commit)
        if len(parents) > 1:
            held |= set(git("rev-list", f"{parents[0]}..{commit}").decode().split())
        labels = [name["name"] for name in pull["labels"] if name["name"] in semver.LABELS]
        said, problem = rules_say(commit, pull, released, settings)
        label, how, note = said, "its files, since it has no label", problem
        if labels:
            label, how = max(labels, key=semver.LABELS.index).split()[1], "its label"
            if label != said and not problem:
                chosen = semver.set_by_admin(repo, number)
                note = None if chosen else f"its files call for {said}"
                how = "its label, set by an administrator" if chosen else how
        found.append((pull["merged_at"], number, Change(number, pull["title"], label, how, note)))
    for commit, (when, parents) in commits.items():
        # A merge brings nothing of its own, and the first commit of a repository is no change.
        if commit in held or len(parents) != 1:
            continue
        pulls = json.loads(gh(f"repos/{repo}/commits/{commit}/pulls?per_page=100"))
        if any(pull["number"] in merged for pull in pulls):
            continue  # one of the commits a rebase merged
        title = git("log", "-1", "--format=%s", commit).decode(errors="replace").strip()
        label, note = rules_say(commit, {"title": title}, released, settings)
        how = "its files, since no pull request merged it"
        found.append((date(when), 0, Change(None, title, label, how, note)))
    return [change for _, _, change in sorted(found, key=lambda item: item[:2])]


def lacks(branch, head):
    """The changes of the release branch that HEAD lacks, by title: hotfixes not merged back."""
    subjects = git("log", "--no-merges", "--format=%s", f"{head}..refs/remotes/origin/{branch}")
    return subjects.decode(errors="replace").splitlines()


def lead_to(repo, pull, branches, settings):
    """What a promotion or a hotfix leads to: the Tag or None, the name of the last release's tag
    or None, and the changes. PULL holds its base, head and commit. Raises Refused."""
    prerelease, release, long_lived = branches
    found = git("branch", "--remotes", "--format=%(refname:lstrip=3)").decode().split()
    if release not in found:
        raise Refused(f"There is no branch {release} here, and a release is made on it.")
    base, last = last_release(release, settings)
    tags = {tag for tag in map(parse, git("tag").decode().split()) if tag}
    if pull.base == release and pull.head not in long_lived:
        label = pull.label
        if last is None:
            raise Refused(f"Nothing is released yet, so {release} holds nothing to fix.")
        if label == "none":
            return None, last, []
        if label != "patch":
            raise Refused(
                f"A hotfix is a patch, and this one is labeled semver: {label}. Make the change on "
                "the development branch, and release it with the next promotion."
            )
        return next_patch(base, tags), last, []
    missing = lacks(release, pull.commit)
    if missing:
        more = f" and {len(missing) - 1} more" if len(missing) > 1 else ""
        raise Refused(
            f"It lacks a hotfix {release} holds: {missing[0]}{more}. Merge {release} back into the "
            "development branch with a merge commit, then promote that, so no release loses it."
        )
    changes = changes_since(repo, last, pull.commit, long_lived, settings)
    if pull.base == prerelease:
        return next_candidate(base, [change.label for change in changes], tags), last, changes
    here = [parse(name) for name in git("tag", "--points-at", pull.commit).decode().split()]
    candidates = [tag for tag in here if tag and tag.candidate and tag.core > base]
    if not candidates:
        if count(base, [change.label for change in changes]) == base:
            return None, last, changes
        raise Refused(
            f"The latest commit of {prerelease} is no release candidate, so nobody has tried what "
            "this would release. Wait until its candidate is published."
        )
    tag = max(candidates)
    if gh(f"repos/{repo}/releases/tags/{named(*tag)}", absent=True) is None:
        raise Refused(f"{named(*tag)} is not published yet. Wait until it is.")
    return Tag(tag.core, 0), last, changes


class Pull(NamedTuple):
    base: str
    head: str
    commit: str
    label: str


def main():
    env = os.environ
    repo, number = env["REPOSITORY"], env["NUMBER"]
    long_lived = {branch.strip() for branch in env["LONG_LIVED"].split(",") if branch.strip()}
    branches = (env["PRERELEASE_BRANCH"], env["RELEASE_BRANCH"], long_lived)
    link = f"[#{number}]({semver.SERVER}/{repo}/pull/{number})"
    facts = [("Pull request", link)]
    try:
        settings = semver.read_settings(env["HEAD_SHA"])
        labels = json.loads(gh(f"repos/{repo}/issues/{number}/labels?per_page=100"))
        labels = [label["name"] for label in labels if label["name"] in semver.LABELS]
        label = max(labels, key=semver.LABELS.index, default="semver: patch").split()[1]
        pull = Pull(env["BASE_REF"], env["HEAD_REF"], env["HEAD_SHA"], label)
        tag, last, changes = lead_to(repo, pull, branches, settings)
    except Refused as refusal:
        print(f"::error title={semver.JOB}::{semver.escaped(refusal)}")
        semver.summary(
            "❌",
            "not yet",
            f"{link} cannot be released as it is.",
            [*facts, ("Problem", code(refusal))],
        )
        sys.exit(1)
    except semver.Unreadable as e:
        path, reason = e.args
        semver.stop(
            f"{path} cannot be read, so no version was counted: {reason}",
            f"{code(path)} cannot be read, so no version was counted: {code(reason)}",
        )
    except subprocess.CalledProcessError as e:
        semver.stop_at(e)
    facts.append(
        ("Last release", code(last) if last else "none yet, so the count starts at v0.0.0")
    )
    rows = [
        f"| {f'#{c.number} ' if c.number else ''}{cell(code(c.title[:200]))} | "
        f"{code(c.label)}, by {c.found}{f'; {cell(code(c.note))}' if c.note else ''} |"
        for c in changes
    ]
    semver.logged(
        [
            f"{f'#{c.number}' if c.number else 'commit'} {c.title}: {c.label}, by {c.found}"
            + (f"; {c.note}" if c.note else "")
            for c in changes
        ]
    )
    noted = sum(change.note is not None for change in changes)
    if changes:
        facts.append(("Changes", f"{len(changes)}, in the order they merged"))
    if noted:
        facts.append(("To check", f"{noted}, as the table says"))
        look = f"{noted} of the changes may have the wrong label. The summary says why."
        print(f"::warning title={semver.JOB}::{look}")
    table = ["| Change | Counts as |", "| --- | --- |", *rows[-100:]] if rows else []
    if len(rows) > 100:
        table += ["", f"…after {len(rows) - 100} earlier ones, listed in the log."]
    if tag is None:
        lead = f"Nothing {link} holds changes what ships, so it leads to no release."
        semver.summary("➖", "nothing to release", lead, facts, table=table)
        return
    name = named(*tag)
    lead = f"{link} leads to {code(name)}."
    print(f"Leads to {name}.")
    semver.summary("🏷️", code(name), lead, facts, table=table)


if __name__ == "__main__":
    main()
