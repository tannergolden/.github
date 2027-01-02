"""Release version: counts the version a promotion or a hotfix leads to from the 'semver:' labels
of the pull requests it holds, so nobody chooses a version.

The count starts at the last release, the highest vX.Y.Z tag the release branch holds, or at v0.0.0
before a first one. It goes through the pull requests merged since, in the order they merged:

- 'semver: minor' raises the middle number and sets the last to 0, and 'semver: patch' raises the
  last. They mean the same before v1.0.0 as after it.
- 'semver: major' makes it X.0.0. One release moves the major once, whatever else it holds.
- 'semver: none' moves nothing. A release that only holds such changes is none.

A promotion into the pre-release branch leads to a candidate, vX.Y.Z-rc.N, whose version never goes
below an earlier candidate's. Its N counts the candidates of one minor version, so a patch raises
both, and a minor or a full release starts N at 1 again. A promotion into the release branch leads
to the version of the candidate it holds, and a hotfix to the next free patch.

A pull request with no label yet counts by the rules of semver-label.py, as does a commit no pull
request merged. The label an administrator chose counts, whoever changed it since, and a major
counts only where one chose it. The summary names each other label those rules disagree with.

A note on the pull request gives the version, and the note follows each change to a label that
counts."""

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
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
# The comment this job keeps on each promotion and hotfix, as the account of GITHUB_TOKEN.
MARKER = "<!-- next-version -->"
BOT = "github-actions[bot]"
# The step the release's issue names, which release-suggestion.py writes there. It ends in "closed"
# once a person closed the issue and the job has seen to it.
STEP = re.compile(r"<!-- release-suggestion: ([a-z-]+) (\S+)( closed)? -->")


class Refused(Exception):
    """A rule the promotion or hotfix breaks: which one, and what to do. Each {} in the text takes
    one of the names, which come from outside."""

    def __init__(self, text, *names):
        super().__init__(text.format(*names))
        self.marked = text.format(*map(code, names))


class Tag(NamedTuple):
    """A version tag: its three numbers, and the N of a candidate's -rc.N, 0 for a release."""

    core: tuple
    candidate: int


class Change(NamedTuple):
    """One pull request the version counts, or one commit no pull request merged, with number None:
    its title, the last word of its label, how that was found, a note for a person or None, what
    GitHub's API gives of the pull request, or None, and the commit it left."""

    number: int | None
    title: str
    label: str
    found: str
    note: str | None
    pull: dict | None = None
    commit: str = ""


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
            "The count leads to {}, but a tag of that name is already there, and the release "
            "branch does not hold it. Merge what it holds back, or remove the tag.",
            named(core),
        )
    # The candidates so far of the minor version this is one of, since the last release.
    line = [tag.candidate for tag in tags if tag.core > base and tag.core[:2] == core[:2]]
    return Tag(core, 1 + max(line, default=0))


def next_patch(base, tags):
    """The version a hotfix leads to: the next patch no tag has taken, a candidate's included."""
    taken = {tag.core for tag in tags}
    major, minor, patch = base
    while (major, minor, patch + 1) in taken:
        patch += 1
    return Tag((major, minor, patch + 1), 0)


def last_release(tip, settings, without="", below=None):
    """The numbers of the last release the release branch holds at TIP, and the tag's name, None
    before a first release. A tag on the commit WITHOUT is no release yet, and only a version lower
    than BELOW counts where it is given."""
    barred = ["--no-contains", without] if without else []
    names = git("tag", "--merged", tip, *barred).decode().split()
    releases = {name: parse(name) for name in names}
    if below:
        releases = {name: tag for name, tag in releases.items() if not tag or tag.core < below}
        names = list(releases)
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
            "The last release is {}, which is no version such as v1.4.0, so there is none to count "
            "from. Set start-from in {} to the version it stands for.",
            last,
            semver.SETTINGS,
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


def counts_as(repo, pull, commit, released, settings):
    """What a merged pull request counts as: the last word of a label, how that was found, and a
    note for a person or None."""
    labels = [name["name"] for name in pull["labels"] if name["name"] in semver.LABELS]
    said, problem = rules_say(commit, pull, released, settings)
    label, how, note = said, "its files, since it has no label", problem
    if labels:
        label, how = max(labels, key=semver.LABELS.index).split()[1], "its label"
    # Others can change a label after the merge, so an administrator's choice is looked up
    # wherever there may be one: GitHub's events tell who set what. A change marked as breaking
    # may have had one too.
    marked = semver.wi.declared(pull["title"], pull.get("body") or "")
    if not labels or label != said or marked:
        chosen = semver.set_by_admin(repo, pull["number"])
        if chosen:
            label, how, note = chosen.split()[1], "its label, set by an administrator", None
        elif label == "major":
            label, how = said, "its files"
            note = "its major label does not count, since no administrator set it"
        elif labels and label != said and not problem:
            note = f"its files call for {said}"
    return label, how, note


def hotfix_label(repo, pull, commit, settings):
    """What the hotfix that left COMMIT counts as. With no label, as where a fork's merged before
    the scheduled run, or with no pull request, it goes by its files, and is a patch at most."""
    _, last = last_release(commit, settings, commit)
    released = last and semver.what_it_held(last, f"refs/tags/{last}")
    if pull is None:
        label = rules_say(commit, {"title": subject(commit)}, released, settings)[0]
    else:
        label = counts_as(repo, pull, commit, released, settings)[0]
        if any(name["name"] in semver.LABELS for name in pull["labels"]):
            return label
    return "none" if label == "none" else "patch"


def subject(commit):
    return git("log", "-1", "--format=%s", commit).decode(errors="replace").strip()


def holds(commits, last, sha):
    """Whether the changes counted from, or the last release, hold this commit."""
    if sha in commits or not last or not sha:
        return sha in commits
    try:
        git("merge-base", "--is-ancestor", sha, f"refs/tags/{last}")
    except subprocess.CalledProcessError:
        return False  # not held, or a commit no branch has any more
    return True


def changes_since(repo, last, head, long_lived, settings):
    """The changes HEAD holds and the last release does not, in the order they merged."""
    span = [head, *([f"^refs/tags/{last}"] if last else [])]
    commits = {}
    for line in git("log", "--topo-order", "--format=%H %ct %P", *span).decode().splitlines():
        commit, when, *parents = line.split()
        commits[commit] = (int(when), parents)
    if not commits:
        return []
    # Git lists a commit before its parents, which settles the order of two in the same second.
    order = {commit: -place for place, commit in enumerate(commits)}
    released = last and semver.what_it_held(last, f"refs/tags/{last}")
    # GitHub's clock makes both dates, and a day more costs one page of the list at most.
    oldest = min(when for when, _ in commits.values()) - 24 * 60 * 60
    held, found, merged = set(), [], {}
    for pull in semver.merged_after(repo, date(oldest)):
        commit = pull["merge_commit_sha"]
        if commit not in commits or pull["base"]["ref"] not in long_lived:
            continue
        if semver.carries(repo, pull, long_lived) and (
            len(commits[commit][1]) > 1 or holds(commits, last, pull["head"]["sha"])
        ):
            # Its changes count by themselves. One squashed by mistake lost them, so it counts as a
            # change of its own, until a merge commit has brought them after all.
            held.add(commit)
        else:
            merged[pull["number"]] = pull
    for number, pull in merged.items():
        commit = pull["merge_commit_sha"]
        parents = commits[commit][1]
        held.add(commit)
        if len(parents) > 1:
            held |= set(git("rev-list", f"{parents[0]}..{commit}").decode().split())
        if semver.carries(repo, pull, long_lived):
            label, note = rules_say(commit, pull, released, settings)
            how = "its files, since a squash lost the changes it carried"
        else:
            label, how, note = counts_as(repo, pull, commit, released, settings)
        found.append(
            (
                pull["merged_at"],
                order[commit],
                Change(number, pull["title"], label, how, note, pull, commit),
            )
        )
    for commit, (when, parents) in commits.items():
        # A merge brings nothing of its own, and the first commit of a repository is no change.
        if commit in held or len(parents) != 1:
            continue
        pulls = json.loads(gh(f"repos/{repo}/commits/{commit}/pulls?per_page=100"))
        ours = [merged[pull["number"]] for pull in pulls if pull["number"] in merged]
        if any(not semver.carries(repo, pull, long_lived) for pull in ours):
            continue  # one of the commits a rebase merged
        title = subject(commit)
        label, note = rules_say(commit, {"title": title}, released, settings)
        how = "its files, since no pull request merged it"
        change = Change(None, title, label, how, note, None, commit)
        found.append((date(when), order[commit], change))
    return [change for _, _, change in sorted(found, key=lambda item: item[:2])]


def latest_into(repo, branch):
    """The pull requests into a branch that closed last, the latest first."""
    query = {"state": "closed", "base": branch, "sort": "updated", "direction": "desc"}
    query = urllib.parse.urlencode({**query, "per_page": 100})
    return json.loads(gh(f"repos/{repo}/pulls?{query}"))


def lacks(repo, branch, tip, head, long_lived):
    """The changes the release branch holds at TIP and HEAD lacks, by title: hotfixes not merged
    back. A promotion squashed by mistake is none, since HEAD holds what it brought."""
    lines = git("log", "--no-merges", "--format=%H %s", f"{head}..{tip}")
    lines = lines.decode(errors="replace").splitlines()
    pulls = latest_into(repo, branch) if lines else []
    squashed = {p["merge_commit_sha"] for p in pulls if semver.carries(repo, p, long_lived)}
    found = [line.partition(" ") for line in lines]
    return [title for commit, _, title in found if commit not in squashed]


def unreleased(base, last, tip):
    """The candidate of a promotion the release branch holds at TIP, where its full release never
    went out, or None."""
    span = [tip, *([f"^refs/tags/{last}"] if last else [])]
    merges = git("log", "--first-parent", "--merges", "--format=%P", *span).decode().splitlines()
    held = [
        parse(name)
        for merge in merges
        for name in git("tag", "--points-at", merge.split()[1]).decode().split()
    ]
    return max((tag for tag in held if tag and tag.candidate and tag.core > base), default=None)


def fix(repo, pull, long_lived, settings, base, last, tags, tip):
    """What a hotfix leads to, on the release branch as it is at TIP without it: the Tag or None,
    and the changes there that no release holds yet. A release that failed is passed over, and the
    next one takes its changes along."""
    first = unreleased(base, last, tip)
    if last is None and first is None:
        raise Refused("Nothing is released yet, so {} holds nothing to fix.", pull.base)
    if pull.label not in ("none", "patch"):
        raise Refused(
            "A hotfix is a patch, and this one is labeled {}. Make the change on the "
            "development branch, and release it with the next promotion.",
            f"semver: {pull.label}",
        )
    waiting = changes_since(repo, last, tip, long_lived, settings)
    since = changes_since(repo, named(*first), tip, long_lived, settings) if first else waiting
    if pull.label == "patch" or any(change.label != "none" for change in since):
        return next_patch(first.core if first else base, tags), waiting
    # With nothing added that ships, what goes out is what the candidate was.
    return (Tag(first.core, 0) if first else None), waiting


def lead_to(repo, pull, branches, settings):
    """What a promotion or a hotfix leads to: the Tag or None, the name of the last release's tag
    or None, and the changes. PULL holds its base, head and commit. Raises Refused."""
    prerelease, release, long_lived = branches
    found = git("branch", "--remotes", "--format=%(refname:lstrip=3)").decode().split()
    if release not in found:
        raise Refused("There is no branch {} here, and a release is made on it.", release)
    # Once merged, the release branch counts as it stood then, whatever has landed on it since.
    tip = pull.at or f"refs/remotes/origin/{release}"
    base, last = last_release(tip, settings, pull.at)
    tags = {tag for tag in map(parse, git("tag").decode().split()) if tag}
    if pull.base == release and pull.head not in long_lived:
        before = f"{pull.at}^1" if pull.at else tip
        tag, waiting = fix(repo, pull, long_lived, settings, base, last, tags, before)
        return tag, last, waiting
    missing = lacks(repo, release, tip, pull.commit, long_lived)
    if missing:
        more = f" and {len(missing) - 1} more" if len(missing) > 1 else ""
        raise Refused(
            f"It lacks a hotfix {{}} holds: {{}}{more}. Merge {{}} back into the development "
            "branch with a merge commit, then promote that, so no release loses it.",
            release,
            missing[0],
            release,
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
            "The latest commit of {} is no release candidate, so nobody has tried what this would "
            "release. Wait until its candidate is published.",
            prerelease,
        )
    tag = max(candidates)
    if gh(f"repos/{repo}/releases/tags/{named(*tag)}", absent=True) is None:
        raise Refused("{} is not published yet. Wait until it is.", named(*tag))
    return Tag(tag.core, 0), last, changes


class Pull(NamedTuple):
    number: str
    base: str
    head: str
    commit: str
    label: str
    # The commit the merge left on the release branch, once it is merged.
    at: str = ""


class Counted(NamedTuple):
    """What a pull request leads to: the Tag, or None for no release, the tag of the last release
    and the changes, or the Refused that says why it cannot be released as it is."""

    tag: Tag | None = None
    last: str | None = None
    changes: list = []
    refused: Refused | None = None

    @property
    def outcome(self):
        if self.refused:
            return "not yet"
        return code(named(*self.tag)) if self.tag else "nothing to release"

    @property
    def wrong(self):
        """The changes a person should look at."""
        return [change for change in self.changes if change.note]


def suggested(repo, state):
    """The issues Release Suggestion opened, the latest first, each with the step it names."""
    query = urllib.parse.urlencode({"state": state, "creator": BOT, "per_page": 100})
    found = json.loads(gh(f"repos/{repo}/issues?{query}"))
    named_in = [(issue, STEP.match(issue.get("body") or "")) for issue in found]
    return [(issue, step) for issue, step in named_in if step and "pull_request" not in issue]


def not_skipped(repo, tag):
    """Raises Refused where a person skipped the full release of this candidate."""
    if json.loads(gh(f"repos/{repo}")).get("has_issues", True) is False:
        return
    for issue, step in suggested(repo, "closed"):
        if step.groups() == ("release", tag, " closed"):
            raise Refused(
                "The full release of {} was skipped, by closing its issue. Reopen "
                f"#{issue['number']} to release it, or promote a later candidate.",
                tag,
            )


def counted(repo, pull, branches):
    """What the pull request leads to. What stops the count, such as settings nobody can read, ends
    the job."""
    try:
        found = Counted(*lead_to(repo, pull, branches, semver.read_settings(pull.commit)))
        if found.tag and pull.base == branches[1] and pull.head in branches[2]:
            for name in git("tag", "--points-at", pull.commit).decode().split():
                not_skipped(repo, name)
        return found
    except Refused as refused:
        return Counted(refused=refused)
    except semver.Unreadable as e:
        path, reason = e.args
        semver.stop(
            f"{path} cannot be read, so no version was counted: {reason}",
            f"{code(path)} cannot be read, so no version was counted: {code(reason)}",
        )
    except subprocess.CalledProcessError as e:
        semver.stop_at(e)


def table(changes):
    """The changes and what each counts as, in Markdown."""
    if not changes:
        return []
    rows = [
        f"| {f'#{c.number} ' if c.number else ''}{cell(code(c.title[:200]))} | "
        f"{code(c.label)}, by {c.found}{f'; {cell(code(c.note))}' if c.note else ''} |"
        for c in changes[-100:]
    ]
    if len(changes) > 100:
        rows += ["", f"…after {len(changes) - 100} earlier ones, listed in the log."]
    return ["| Change | Counts as |", "| --- | --- |", *rows]


def note(pull, found, branches):
    """The comment that tells a promotion's or a hotfix's readers what merging it leads to."""
    icon = "⏸️" if found.refused else "🏷️" if found.tag else "➖"
    lines = [MARKER, f"### {icon} Next version: {found.outcome}", ""]
    if found.refused:
        return "\n".join([*lines, found.refused.marked]) + "\n"
    hotfix = pull.base == branches[1] and pull.head not in branches[2]
    since = code(found.last) if found.last else "the first commit"
    if found.tag is None:
        lines += [f"Nothing it holds since {since} changes what ships, so it leads to no release."]
    elif hotfix:
        lead = f"The next free patch after {since}."
        if found.changes:
            lead = (
                f"It also releases what {code(pull.base)} holds and no release does yet, counted "
                f"since {since}."
            )
        lines += [f"{lead} Merge it with **Squash and merge**."]
    else:
        lines += [
            f"Counted from the `semver:` labels of what merged since {since}. Merge it with "
            "**Create a merge commit**: a squash would lose the commits the count goes by."
        ]
    if found.wrong:
        lines += [
            "",
            f"**To check before it merges:** {len(found.wrong)} of the changes may have the wrong "
            "label. Correct one on its own pull request, and this note follows.",
            "",
            *table(found.wrong),
        ]
    if found.changes:
        changes = "change" if len(found.changes) == 1 else "changes"
        lines += ["", f"<details><summary>{len(found.changes)} {changes} counted</summary>", ""]
        lines += [*table(found.changes), "", "</details>"]
    return "\n".join(lines) + "\n"


def post(repo, number, body, add=True):
    """Adds the note to a pull request, or brings the one there up to date, and says which. With
    ADD false, a pull request with no note stays without one."""
    pages = json.loads(
        gh("--paginate", "--slurp", f"repos/{repo}/issues/{number}/comments?per_page=100")
    )
    # Anyone may quote the marker, so only this job's own account counts.
    ours = [
        comment
        for page in pages
        for comment in page
        if (comment["body"] or "").startswith(MARKER)
        and (comment["user"] or {}).get("login") == BOT
    ]
    if not ours and not add:
        return "none to change"
    if ours and ours[0]["body"].replace("\r\n", "\n").strip() == body.strip():
        return "already right"
    method, path = (
        ("PATCH", f"comments/{ours[0]['id']}") if ours else ("POST", f"{number}/comments")
    )
    r = subprocess.run(
        ["gh", "api", "-X", method, f"repos/{repo}/issues/{path}", "--input", "-", "--silent"],
        input=json.dumps({"body": body}),
        capture_output=True,
        text=True,
    )
    if not r.returncode:
        return "updated" if ours else "added"
    # The version stands without its note, as on a pull request whose conversation is locked.
    error = r.stderr.strip() or f"exit code {r.returncode}"
    said = semver.escaped(f"#{number}: the note could not be written: {error}")
    print(f"::warning title={semver.JOB}::{said}")
    return f"not written: {code(error)}"


def report(changes):
    """The changes for the log, which holds them all."""
    semver.logged(
        [
            f"{f'#{c.number}' if c.number else 'commit'} {c.title}: {c.label}, by {c.found}"
            + (f"; {c.note}" if c.note else "")
            for c in changes
        ]
    )


def label_of(names):
    """The last word of the furthest semver label among NAMES, or patch where there is none."""
    ours = [name for name in names if name in semver.LABELS]
    return max(ours, key=semver.LABELS.index, default="semver: patch").split()[1]


def refresh(repo, branches):
    """Brings the note of every open promotion and hotfix up to date."""
    rows = []
    if json.loads(gh(f"repos/{repo}")).get("has_pull_requests", True) is False:
        none = "This repository has pull requests turned off, so there is no note to keep."
        semver.summary("➖", "pull requests turned off", none)
        return
    for base in dict.fromkeys(branches[:2]):
        query = urllib.parse.urlencode({"state": "open", "base": base, "per_page": 100})
        for each in json.loads(gh(f"repos/{repo}/pulls?{query}")):
            if (each["head"]["repo"] or {}).get("full_name") != repo:
                continue
            number, head = each["number"], each["head"]
            link = f"[#{number}]({semver.SERVER}/{repo}/pull/{number})"
            try:
                git("cat-file", "-e", f"{head['sha']}^{{commit}}")
            except subprocess.CalledProcessError:
                # It was pushed after the checkout, and the push started a run of its own.
                rows.append(f"| {link} | left to its own run | |")
                continue
            label = label_of(name["name"] for name in each["labels"])
            pull = Pull(number, base, head["ref"], head["sha"], label)
            found = counted(repo, pull, branches)
            report(found.changes)
            done = post(repo, number, note(pull, found, branches))
            print(f"#{number}: {found.outcome}; the note is {done}.")
            rows.append(f"| {link} | {found.outcome} | {cell(done)} |")
    if not rows:
        none = "No promotion or hotfix is open, so there is no note to keep."
        print(none)
        semver.summary("➖", "none open", none)
        return
    head = ["| Pull request | Leads to | Note |", "| --- | --- | --- |"]
    lead = "Counted the version of each open promotion and hotfix again."
    semver.summary("✅", f"checked {len(rows)}", lead, table=[*head, *rows])


def main():
    env = os.environ
    repo, number = env["REPOSITORY"], env["NUMBER"]
    long_lived = {branch.strip() for branch in env["LONG_LIVED"].split(",") if branch.strip()}
    branches = (env["PRERELEASE_BRANCH"], env["RELEASE_BRANCH"], long_lived)
    if env["STATE"] != "open":
        refresh(repo, branches)
        return
    link = f"[#{number}]({semver.SERVER}/{repo}/pull/{number})"
    if env["BASE_REF"] not in branches[:2]:
        base = code(env["BASE_REF"])
        gone = f"This pull request merges into {base} now, so it leads to no release."
        body = f"{MARKER}\n### ➖ Next version: none\n\n{gone}\n"
        facts = [("Note", post(repo, number, body, add=False))]
        lead = f"{link} merges into {base} now, so it leads to no release."
        semver.summary("➖", "none", lead, facts)
        return
    labels = json.loads(gh(f"repos/{repo}/issues/{number}/labels?per_page=100"))
    label = label_of(each["name"] for each in labels)
    pull = Pull(number, env["BASE_REF"], env["HEAD_REF"], env["HEAD_SHA"], label)
    found = counted(repo, pull, branches)
    facts = [("Pull request", link), ("Note", post(repo, number, note(pull, found, branches)))]
    if found.refused:
        print(f"::error title={semver.JOB}::{semver.escaped(found.refused)}")
        facts.append(("Problem", found.refused.marked))
        semver.summary("❌", found.outcome, f"{link} cannot be released as it is.", facts)
        sys.exit(1)
    last = code(found.last) if found.last else "none yet, so the count starts at v0.0.0"
    facts.append(("Last release", last))
    report(found.changes)
    if found.changes:
        facts.append(("Changes", f"{len(found.changes)}, in the order they merged"))
    if found.wrong:
        facts.append(("To check", f"{len(found.wrong)}, as the table says"))
        look = f"{len(found.wrong)} of the changes may have the wrong label. The summary says why."
        print(f"::warning title={semver.JOB}::{look}")
    if found.tag is None:
        lead = f"Nothing {link} holds changes what ships, so it leads to no release."
    else:
        lead = f"{link} leads to {found.outcome}."
        print(f"Leads to {named(*found.tag)}.")
    icon = "🏷️" if found.tag else "➖"
    semver.summary(icon, found.outcome, lead, facts, table=table(found.changes))


if __name__ == "__main__":
    main()
