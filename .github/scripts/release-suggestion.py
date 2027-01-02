"""Release suggestion: keeps one issue that names the next step of the release under way, with a
link that opens its pull request, title and description filled in.

release-version.py counts the version, and Git says how far each change has come. So the step is
worked out again on each run, from the branches and the tags, and the issue follows them. Nothing is
offered before the first promotion into the pre-release branch is opened, since the owner decides
what a first release holds.

An administrator who closes the issue puts its step off, and it is not offered again as it was. On a
candidate, that skips its full release: the check on its promotion fails until the issue is open
again or a later candidate takes its place. Anyone else's close is undone.

A candidate, a hotfix or a skip can change what the check on an open promotion would say, and GitHub
runs it again only on a push. So this job starts it again wherever its answer has changed."""

import importlib.util
import json
import os
import re
import subprocess
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

spec = importlib.util.spec_from_file_location(
    "release_version", Path(__file__).with_name("release-version.py")
)
version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(version)
semver = version.semver
semver.JOB = "Release suggestion"
code, gh, git, named = semver.code, semver.gh, semver.git, version.named

# What this job adds to a candidate's notes, so it can take it out again.
NOTE = re.compile(r"<!-- release-suggestion -->.*?<!-- /release-suggestion -->\n*", re.S)
ENOUGH = 5  # changes that ship and wait, for an ordinary release to be offered
BACK = "five more changes that ship wait, or a security fix"
LONG = 4 * 7 * 24 * 60 * 60  # how long one may wait before fewer are enough
RUN = 2 * 60 * 60  # how long a release run may take before it counts as failed
PAGE = "https://github.com/tannergolden/.github/blob/HEAD/docs/distribution/Release-Suggestion.md"


class Step(NamedTuple):
    """The next step of a release: what to do, and the tag it is about."""

    kind: str  # promote, release, back-merge, failed-candidate or failed-release
    tag: str
    changes: list = []  # what the release would hold
    later: list = []  # what waits in the development branch, and is not promoted yet
    why: str = ""  # what offers a promotion at once, whatever the count
    soon: bool = False  # whether a security fix waits
    beyond: str = ""  # the candidate that promoting what waits would lead to
    since: float = 0  # when what it holds was promoted

    @property
    def release(self):
        """The full release it leads to."""
        return self.tag.split("-")[0]


class Standing(NamedTuple):
    """Where the branches stand: the last full release's tag, and each step open now, the first
    first. RUNNING says a release is on its way, so nothing is certain yet."""

    last: str | None = None
    steps: list = []
    running: bool = False
    behind: bool = False  # whether the development branch lacks a hotfix
    coming: str = ""  # the candidate a run is about to publish


class Issue(NamedTuple):
    number: int
    kind: str
    tag: str
    title: str
    body: str
    closed: float
    seen: bool  # whether the job has seen to a person's closing it


def ships(changes):
    return [change for change in changes if change.label != "none"]


def merged_at(commit):
    return int(git("show", "-s", "--format=%ct", commit))


def stand(repo, branches, development, ended, now):
    """The Standing of the repository. ENDED is the commit whose release run has just ended, if one
    has: a merge after it has a run of its own. Raises Refused where no version can be counted."""
    prerelease, release, long_lived = branches
    tips = {
        branch: git("rev-parse", f"refs/remotes/origin/{branch}^{{commit}}").decode().strip()
        for branch in (development, prerelease, release)
    }

    def running(branch):
        return tips[branch] != ended and now - merged_at(tips[branch]) < RUN

    settings = semver.read_settings(tips[development])
    base, last = version.last_release(tips[release], settings)
    tags = {tag for tag in map(version.parse, git("tag").decode().split()) if tag}
    landed = version.changes_since(repo, last, tips[release], long_lived, settings)
    if ships(landed):
        if running(release):
            return Standing(last, running=True)
        first = version.unreleased(base, last, tips[release])
        tag = version.Tag(first.core, 0) if first else version.next_patch(base, tags)
        return Standing(last, [Step("failed-release", named(*tag), landed)])
    if version.lacks(repo, release, tips[release], tips[development], long_lived):
        return Standing(last, [Step("back-merge", last)] if last else [], behind=True)

    changes = version.changes_since(repo, last, tips[development], long_lived, settings)
    span = f"{tips[prerelease]}..{tips[development]}"
    ahead = set(git("rev-list", span).decode().split())
    later = [change for change in changes if change.commit in ahead]
    tried = [change for change in changes if change.commit not in ahead]
    tag = version.next_candidate(base, [change.label for change in changes], tags)
    here = git("tag", "--points-at", tips[prerelease]).decode().split()
    here = [one for one in map(version.parse, here) if one and one.candidate and one.core > base]
    here = [one for one in here if gh(f"repos/{repo}/releases/tags/{named(*one)}", absent=True)]
    steps, why = [], ""
    if here:
        waiting = named(*max(here))
        if version.lacks(repo, release, tips[release], tips[prerelease], long_lived):
            why = f"{code(waiting)} lacks the hotfix in {code(last)}, so it cannot be released"
        else:
            beyond = named(*tag) if tag else ""
            since = merged_at(tips[prerelease])
            steps.append(Step("release", waiting, tried, later, beyond=beyond, since=since))
    elif ships(tried):
        if running(prerelease):
            return Standing(last, running=True, coming=named(*tag))
        why = f"The last promotion into {code(prerelease)} published no candidate"
        if not ahead:
            return Standing(last, [Step("failed-candidate", named(*tag), tried)])
    if tag and ahead and (why or ships(later)):
        soon = any("type: security" in labels_of(change) for change in later)
        steps.append(Step("promote", named(*tag), changes, later, why, soon))
    return Standing(last, steps)


def labels_of(change):
    return [label["name"] for label in (change.pull or {}).get("labels", [])]


def due(step, now, weekly, since=0, off=False):
    """Whether a promotion into the pre-release branch is worth offering: at once where something
    presses, and otherwise in the weekly run, where enough waits or has waited long enough. After a
    person put one off, only what merged SINCE counts. OFF says it was this very one."""
    fresh = [change for change in step.later if merged_at(change.commit) > since]
    if step.why:
        return bool(fresh) or not off
    if any("type: security" in labels_of(change) for change in fresh):
        return True
    waiting = ships(fresh)
    if not weekly or not waiting:
        return False
    oldest = min(merged_at(change.commit) for change in waiting)
    return len(waiting) >= ENOUGH or (not since and now - oldest >= LONG)


def choose(standing, issue, closed, now, weekly):
    """The step to offer, or None. ISSUE is the open issue, and CLOSED the ones closed before."""
    off = {(each.kind, each.tag) for each in closed}
    for step in standing.steps:
        if step.kind != "promote":
            if (step.kind, step.tag) not in off:
                return step
        elif issue and issue.kind == "promote":
            return step
        else:
            since = max((each.closed for each in closed if each.kind == "promote"), default=0)
            if due(step, now, weekly or bool(issue), since, (step.kind, step.tag) in off):
                return step
    return None


def link(repo, base, head, title, body, owner):
    """A link that opens the page for a pull request, with everything filled in."""
    filled = {"quick_pull": 1, "title": title, "body": body}
    if owner:
        filled["assignees"] = owner
    query = urllib.parse.urlencode(filled, quote_via=urllib.parse.quote)
    base, head = (urllib.parse.quote(branch, safe="") for branch in (base, head))
    return f"{semver.SERVER}/{repo}/compare/{base}...{head}?{query}"


def numbers(changes):
    """The pull requests of the changes, by number, as text a link still has room for."""
    found = [f"#{change.number}" for change in changes if change.number]
    more = f" and {len(found) - 150} more" if len(found) > 150 else ""
    return ", ".join(found[:150]) + more or "none, since each landed without a pull request"


def described(why, tested, unsure, reach, undo, number):
    """A pull request's description, in the sections of the template."""
    return f"""## 📝 Summary

{why}

Left out: nothing.

## 🔗 Linked Work

{f"#{number} names each step of this release." if number else "None: no issue tracks it."}

## ✅ Validation

{tested}- Pending: the checks of this pull request, which start once it is open

Not verified: {unsure}

## 💥 Risk & Rollback

- **Reaches:** {reach}
- **To undo:** {undo}
"""


def count_of(changes):
    return f"{len(changes)} {'change' if len(changes) == 1 else 'changes'}"


class Writer(NamedTuple):
    """What the texts name: the repository, its branches and its owner, and the last release."""

    repo: str
    development: str
    prerelease: str
    published: str
    owner: str
    last: str | None

    def waiting(self, step):
        return count_of(step.later) if step.later else f"the hotfix in {code(self.last)}"

    def into_prerelease(self, step, number):
        why = (
            f"{code(self.development)} holds {self.waiting(step)} that {code(self.prerelease)} "
            f"does not. This promotion publishes the candidate {code(step.tag)}, so it can be "
            f"tried before {code(step.release)} reaches everyone."
        )
        if step.later:
            why += f" Its pull requests: {numbers(step.later)}."
        title = f"chore(promotion): 🚀 promote {self.development} to {self.prerelease}"
        body = described(
            why,
            "",
            "how the changes work together, which the candidate is there to show.",
            f"whoever tries a pre-release. {code(step.release)} follows only from a promotion of "
            "its own.",
            f"correct it in {code(self.development)}, and promote that. The next candidate takes "
            "this one's place.",
            number,
        )
        return link(self.repo, self.prerelease, self.development, title, body, self.owner)

    def into_release(self, step, number):
        since = code(self.last) if self.last else "the first commit"
        why = (
            f"{code(step.tag)} is published, and waits in {code(self.prerelease)}. This promotion "
            f"releases it as {code(step.release)}, with the {count_of(step.changes)} merged since "
            f"{since}. Its pull requests: {numbers(step.changes)}."
        )
        commit = git("rev-parse", f"refs/tags/{step.tag}^{{commit}}").decode()[:7]
        before = f", and {code(self.last)} stays available" if self.last else ""
        title = f"chore(promotion): 🚀 promote {self.prerelease} to {self.published}"
        body = described(
            why,
            f"- Pass on `{commit}`: the candidate {code(step.tag)}, built, tagged and published\n",
            "nothing beyond the checks above. Say here what you tried of the candidate.",
            "everyone who uses the latest release.",
            f"release a hotfix{before}.",
            number,
        )
        return link(self.repo, self.published, self.prerelease, title, body, self.owner)

    def page(self, *path):
        return "/".join((semver.SERVER, self.repo, *path))

    def merge(self, base):
        return (
            "Merge it with **Create a merge commit** once its checks pass. A squash loses the "
            f"commits {code(base)} is counted from."
        )

    def promote(self, step, number):
        dev, pre = code(self.development), code(self.prerelease)
        wait = "waits" if len(step.later) == 1 else "wait"
        what = [f"{step.why}."] if step.why else []
        if step.soon:
            what.append(f"A security fix waits in {dev}, and nobody has it until it is released.")
        held = f"{count_of(step.later)} in {dev} {wait} for a release. " if step.later else ""
        what.append(f"{held}The next release is {code(step.release)}, counted from their labels.")
        what = "\n\n".join(what)
        steps = [
            f"[Open the promotion of {dev} into {pre}]({self.into_prerelease(step, number)}). Its "
            "title and description are filled in.",
            self.merge(self.prerelease),
            f"{code(step.tag)} is then built, tagged and published by itself, and this issue names "
            "the next step.",
        ]
        title = f"Release {code(step.release)}: {self.waiting(step)} waits in {dev}"
        if step.later:
            title = f"Release {code(step.release)}: {count_of(step.later)} {wait} in {dev}"
        off = f"It comes back once {BACK}."
        return title, what, steps, step.later, off

    def release(self, step, number):
        pre, out = code(self.prerelease), code(self.published)
        tag = f"[{code(step.tag)}]({self.page('releases', 'tag', step.tag)})"
        what = f"{tag} is published as a pre-release, and nobody gets it as {code(step.release)} "
        what += f"until it is promoted into {out}."
        steps = [
            f"Try {tag} the way you use the project.",
            f"[Open the promotion of {pre} into {out}]({self.into_release(step, number)}). Its "
            "title and description are filled in.",
            self.merge(self.published),
            f"{code(step.release)} is then tagged and published by itself, and this issue closes.",
        ]
        if ships(step.later):
            next_one = step._replace(tag=step.beyond)
            steps.append(
                f"**Or take {count_of(step.later)} more along first:** [promote "
                f"{code(self.development)}]({self.into_prerelease(next_one, number)}). Its "
                f"candidate replaces {code(step.tag)}, which is never released."
            )
        title = f"Release {code(step.release)}: {code(step.tag)} waits in {pre}"
        off = f"{code(step.tag)} stays a pre-release, and its changes go into the next one."
        return title, what, steps, step.changes, off

    def back_merge(self, step, number):
        dev, out, tag = code(self.development), code(self.published), code(step.tag)
        branch = "chore/back-merge-" + step.tag[1:].replace(".", "-")
        title = f"chore(back-merge): 🪢 merge the {step.tag} hotfix back"
        why = (
            f"The hotfix in {tag} went into {out} alone. This merge brings it into {dev}, so no "
            "later release loses it. One commit: the merge."
        )
        body = described(
            why,
            "",
            "nothing beyond these checks.",
            f"{dev}, which the next release is made from.",
            "revert the merge commit, and the next promotion is refused until the fix is back.",
            number,
        )
        page = link(self.repo, self.development, branch, title, body, self.owner)
        steps = [
            f"""In a clone of this repository, merge {out} into a branch cut from {dev}:

   ```bash
   git fetch origin
   git switch --no-track -c {branch} origin/{self.development}
   git merge --no-ff --signoff -m "{title}" \\
     -m "No later release may lose the fix." origin/{self.published}
   git push -u origin {branch}
   ```
""",
            "Where Git stops on a conflict, correct the files it names, add them, run "
            "`git commit --signoff --no-edit` and push.",
            f"[Open its pull request]({page}). Its title and description are filled in.",
            self.merge(self.development),
        ]
        what = f"{tag} went out as a hotfix, from {out} alone, and {dev} lacks what it fixed.\n\n"
        what += "The next release would bring the defect back, so no promotion passes until then."
        off = f"The promotions still wait until {dev} holds the hotfix."
        return f"Bring {tag} back into {dev}", what, steps, [], off

    def failed(self, step, number):
        candidate = step.kind == "failed-candidate"
        branch = self.prerelease if candidate else self.published
        runs = self.page("actions") + "?query=" + urllib.parse.quote(f"branch:{branch}")
        fix = f"in {code(self.development)}. This issue then offers its promotion at once"
        if not candidate:
            fix = f"with a hotfix into {code(branch)}. It takes this release's changes out too"
        steps = [
            f"[Open the runs on {code(branch)}]({runs}), and read the log of the job that failed. "
            "A run that waits for your approval needs only that.",
            "Where the cause has passed, such as an outage, run the failed jobs again. This issue "
            "then follows by itself.",
            f"Where the project has to change, correct it {fix}.",
        ]
        what = f"{code(step.tag)} is merged into {code(branch)}, and no run has published it, so "
        what += "nobody can try it." if candidate else "nobody has it yet."
        off = "It comes back only with something that has changed."
        return f"Publish {code(step.tag)}, which no run has yet", what, steps, step.changes, off

    def issue(self, step, number):
        """The issue's title and text: the Feature Request form, with what a run can answer. Each
        line is short enough for GitHub to show it on one line in a desktop window."""
        write = {"promote": self.promote, "release": self.release, "back-merge": self.back_merge}
        title, what, steps, changes, off = write.get(step.kind, self.failed)(step, number)
        put_off = "skip this release" if step.kind == "release" else "set this aside"
        reach = {
            "promote": "Only whoever tries a pre-release, until a later step releases it in full.",
            "release": "Everyone who uses the latest release.",
            "back-merge": f"{code(self.development)} alone, and nothing is released.",
            "failed-candidate": f"Whoever waits to try {code(step.tag)}.",
            "failed-release": f"Everyone who waits for {code(step.tag)}.",
        }
        answers = {
            "🎯 What Problem Would This Solve?": "\n".join([what, "", *version.table(changes)]),
            "🚦 How Much Would It Matter To You?": "I can't use it for my purpose without this"
            if step.soon
            else "It would save me real time or effort",
            "💡 What Should Change?": "\n".join(f"{n}. {said}" for n, said in enumerate(steps, 1)),
            "🏁 How Would You Know It Works?": "This issue closes by itself once "
            f"{code(step.release)} "
            f"is on the [releases page]({self.page('releases')})."
            if step.kind != "back-merge"
            else f"This issue moves on or closes by itself once {code(self.development)} holds it.",
            "⚠️ What Could It Affect?": reach[step.kind],
            "🔖 Which Version Are You Using?": f"{code(self.last)}, the latest release"
            if self.last
            else "None yet, since this is the first release",
            "💬 Anything Else?": f"- **To {put_off}, close the issue.** {off}\n"
            "- **Only an administrator's close counts.** Reopening the issue undoes it.\n"
            f"- **How it works:** [Release Suggestion]({PAGE}) says when a release is offered, and "
            "what each step does.",
        }
        text = "\n\n".join(f"### {field}\n\n{said.strip()}" for field, said in answers.items())
        return f"✨ {title}", f"<!-- release-suggestion: {step.kind} {step.tag} -->\n\n{text}\n"


# What a comment says as the issue moves on, since an edit tells nobody.
NEWS = {
    "promote": "{tag} can be made now. The steps above are up to date.",
    "release": "{tag} is published. Try it, then promote it: the steps above are up to date.",
    "back-merge": "{tag} went out as a hotfix, and has to go back first. The steps above say how.",
    "failed-candidate": "No run has published {tag}. The steps above say what to do.",
    "failed-release": "No run has published {tag}. The steps above say what to do.",
}


def seconds(date):
    return datetime.fromisoformat(date.replace("Z", "+00:00")).timestamp() if date else 0


def issues(repo, state):
    """The issues this job opened, the latest first."""
    return [
        Issue(
            i["number"], *m.groups()[:2], i["title"], i["body"], seconds(i["closed_at"]), bool(m[3])
        )
        for i, m in version.suggested(repo, state)
    ]


def say(repo, number, text):
    gh("-X", "POST", f"repos/{repo}/issues/{number}/comments", "-f", f"body={text}")


def close(repo, issue, why, reason="completed"):
    """Closes the issue with a word on why. Its marker then says a run closed it, not a person."""
    say(repo, issue.number, why)
    body = version.STEP.sub(f"<!-- release-suggestion: done {issue.tag} -->", issue.body, count=1)
    done = ("-f", "state=closed", "-f", f"state_reason={reason}", "-f", f"body={body}")
    gh("-X", "PATCH", f"repos/{repo}/issues/{issue.number}", *done)


def annotate(repo, tag, text=""):
    """Puts a word at the top of a candidate's notes, or takes it out again. The issue is what
    counts, so a release GitHub will not let a workflow edit is only reported."""
    release = json.loads(gh(f"repos/{repo}/releases/tags/{tag}", absent=True) or "null")
    if release is None:
        return
    body = NOTE.sub("", release["body"] or "")
    if text:
        note = f"> [!NOTE]\n> {text}"
        body = f"<!-- release-suggestion -->\n\n{note}\n\n<!-- /release-suggestion -->\n\n{body}"
    if body == release["body"]:
        return
    edit = ["gh", "api", "-X", "PATCH", f"repos/{repo}/releases/{release['id']}", "-f"]
    r = subprocess.run([*edit, f"body={body}"], capture_output=True, text=True)
    if r.returncode:
        said = semver.escaped(f"The notes of {tag} could not be changed: {r.stderr.strip()}")
        print(f"::warning title={semver.JOB}::{said}")


CLOSER = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { issue(number: $number) {
    timelineItems(last: 1, itemTypes: [CLOSED_EVENT]) { nodes { ... on ClosedEvent {
      closer { __typename ... on PullRequest { number } } } } } } } }"""


def why_not(repo, number, who):
    """Why a close does not count, in words, or None where an administrator closed the issue by
    hand."""
    owner, name = repo.split("/")
    asked = ("-f", f"owner={owner}", "-f", f"name={name}", "-F", f"number={number}")
    answer = json.loads(gh("graphql", "-f", f"query={CLOSER}", *asked))
    events = answer["data"]["repository"]["issue"]["timelineItems"]["nodes"]
    closer = events[-1]["closer"] if events else None
    if closer:
        by = f"#{closer['number']}" if closer.get("number") else "A commit"
        return f"{by} closed this as it merged, and only a person can put a release off."
    role = (
        None
        if not who or who.endswith("[bot]")
        else gh(f"repos/{repo}/collaborators/{who}/permission", absent=True)
    )
    if role is None or json.loads(role)["permission"] != "admin":
        return f"{code(who)} closed this, and only an administrator can put a release off."
    return None


def settle(repo, writer, issue, standing):
    """Sees to an issue a person closed: opens it again where the close does not count, and
    otherwise records what it means. Returns the issue as it is then, and what was done."""
    one = f"repos/{repo}/issues/{issue.number}"
    who = (json.loads(gh(one)).get("closed_by") or {}).get("login") or ""
    no = why_not(repo, issue.number, who)
    if no:
        gh("-X", "PATCH", one, "-f", "state=open")
        if gh(f"repos/{repo}/labels/{urllib.parse.quote('status: ready')}", absent=True):
            gh("-X", "POST", f"{one}/labels", "-f", "labels[]=status: ready")
        say(repo, issue.number, f"{no} So this issue is open again.")
        return issue._replace(closed=0), "opened again"
    kind, tag = issue.kind, issue.tag
    if kind == "promote":
        # Closed once its promotion had merged, it speaks of the candidate that came of it.
        out = next((step for step in standing.steps if step.kind == "release"), None)
        coming = standing.coming or (out.tag if out and issue.closed > out.since else "")
        kind, tag = ("release", coming) if coming else (kind, tag)
    full = code(tag.split("-")[0])
    said = f"{code(who)} set this step aside, so it is not offered again as it was."
    if kind == "promote":
        said = f"{code(who)} put this release off. It comes back once {BACK}."
    if kind == "release":
        stays = f"{code(tag)} stays a pre-release, and is never released as {full}"
        said = (
            f"{code(who)} skipped this release. {stays}.\n\nIts changes go into the next "
            "candidate, which gets an issue of its own. Reopen this one to undo it."
        )
        when = datetime.fromtimestamp(issue.closed, timezone.utc).strftime("%-d %B %Y")
        at = f"[#{issue.number}]({writer.page('issues', str(issue.number))})"
        annotate(repo, tag, f"Skipped by {code(who)} on {when}: {stays}. See {at}.")
    body = version.STEP.sub(
        f"<!-- release-suggestion: {kind} {tag} closed -->", issue.body, count=1
    )
    done = ("-f", "state=closed", "-f", "state_reason=not_planned", "-f", f"body={body}")
    gh("-X", "PATCH", one, *done)
    say(repo, issue.number, said)
    return issue._replace(kind=kind, tag=tag, body=body, seen=True), "set aside"


def settled(repo, writer, standing, facts):
    """The open issues and the closed ones, once each one a person closed is seen to."""
    opened, closed = issues(repo, "open"), []
    for issue in issues(repo, "closed"):
        if issue.kind != "done" and not issue.seen:
            issue, done = settle(repo, writer, issue, standing)
            facts.append(("Closed by hand", f"#{issue.number}, {done}"))
        (closed if issue.closed else opened).append(issue)
    return opened, closed


def the_one(repo, opened, standing, facts):
    """The one issue to keep, or None. One a person opened again counts, where its step is still
    there to take. Any other closes, so two are never open at once."""
    steps = {(step.kind, step.tag) for step in standing.steps}
    again = [issue for issue in opened if issue.seen and (issue.kind, issue.tag) in steps]
    issue = next(iter([*again, *sorted(opened, reverse=True)]), None)
    for each in opened:
        if each != issue:
            close(repo, each, f"#{issue.number} names the next step now.", "not_planned")
            facts.append(("Closed", f"#{each.number}, since #{issue.number} names the next step"))
    if issue and issue.seen and issue.kind == "release":
        annotate(repo, issue.tag)
    return issue


def keep(repo, writer, step, issue):
    """Brings the open issue up to the step, or opens one. Returns its number and what it did."""
    if issue:
        title, body = writer.issue(step, issue.number)
        if (title, body.strip()) == (issue.title, issue.body.replace("\r\n", "\n").strip()):
            return issue.number, "up to date already"
        gh(
            *("-X", "PATCH", f"repos/{repo}/issues/{issue.number}"),
            *("-f", f"title={title}", "-f", f"body={body}"),
        )
        if (issue.kind, issue.tag) != (step.kind, step.tag) and (
            step.kind != "promote" or issue.kind != "promote"
        ):
            news = NEWS[step.kind].format(tag=code(step.tag))
            if issue.kind == step.kind == "release":
                news += f"\n\nIt takes the place of {code(issue.tag)}, which is never released."
                annotate(repo, issue.tag, f"{code(step.tag)} takes its place.")
            say(repo, issue.number, news)
            return issue.number, "moved on to this step"
        return issue.number, "brought up to date"
    title, body = writer.issue(step, None)
    fields = ["-f", f"title={title}", "-f", f"body={body}"]
    for label in ("priority: high" if step.soon else "priority: medium", "status: ready"):
        # GitHub would create a label that does not exist.
        if gh(f"repos/{repo}/labels/{urllib.parse.quote(label, safe='')}", absent=True):
            fields += ["-f", f"labels[]={label}"]
    if writer.owner:
        fields += ["-f", f"assignees[]={writer.owner}"]
    types = json.loads(gh(f"repos/{repo}/issue-types", absent=True) or "[]")
    if any(each["name"] == "Feature" for each in types):
        fields += ["-f", "type=Feature"]
    number = json.loads(gh("-X", "POST", f"repos/{repo}/issues", *fields))["number"]
    # The pull requests its links open name the issue, whose number is known only now.
    body = writer.issue(step, number)[1]
    gh("-X", "PATCH", f"repos/{repo}/issues/{number}", "-f", f"body={body}")
    return number, "opened"


def check_again(repo, branches):
    """Starts Next version again on each open promotion and hotfix whose check says something else
    than it would now. Returns the numbers of those it started."""
    started = []
    for base in branches[:2]:
        query = urllib.parse.urlencode({"state": "open", "base": base, "per_page": 100})
        for each in json.loads(gh(f"repos/{repo}/pulls?{query}")):
            number, head = each["number"], each["head"]
            if (head["repo"] or {}).get("full_name") != repo:
                continue
            try:
                git("cat-file", "-e", f"{head['sha']}^{{commit}}")
            except subprocess.CalledProcessError:
                continue  # pushed since the checkout, so a run of its own is on its way
            label = version.label_of(name["name"] for name in each["labels"])
            pull = version.Pull(number, base, head["ref"], head["sha"], label)
            wanted = "failure" if version.counted(repo, pull, branches).refused else "success"
            runs = json.loads(gh(f"repos/{repo}/commits/{head['sha']}/check-runs?per_page=100"))
            for check in runs["check_runs"]:
                ours = check["app"]["slug"] == "github-actions"
                ours = ours and check["name"].split(" / ")[-1] == "Next version"
                # One still running reads what holds now by itself.
                if not ours or check["conclusion"] not in ("success", "failure"):
                    continue
                if check["conclusion"] == wanted:
                    continue
                again = [
                    "gh",
                    "api",
                    "-X",
                    "POST",
                    f"repos/{repo}/actions/jobs/{check['id']}/rerun",
                ]
                r = subprocess.run(again, capture_output=True, text=True)
                if r.returncode:
                    said = semver.escaped(f"Next version on #{number}: {r.stderr.strip()}")
                    print(f"::warning title={semver.JOB}::Could not start {said}")
                else:
                    started.append(f"#{number}")
    return started


def begun(repo, branches, development, standing):
    """Whether the owner has ever opened a promotion into the pre-release branch, which says that
    the repository holds what its first release should."""
    if standing.last or any(map(version.parse, git("tag").decode().split())):
        return True
    query = {"state": "all", "base": branches[0], "head": f"{repo.split('/')[0]}:{development}"}
    return bool(json.loads(gh(f"repos/{repo}/pulls?{urllib.parse.urlencode(query)}&per_page=1")))


def main():
    env = os.environ
    repo, now = env["REPOSITORY"], int(env["NOW"])
    event, development = env["EVENT"], env["DEVELOPMENT_BRANCH"]
    long_lived = {branch.strip() for branch in env["LONG_LIVED"].split(",") if branch.strip()}
    branches = (env["PRERELEASE_BRANCH"], env["RELEASE_BRANCH"], long_lived)
    ended = env["COMMIT"] if event == "push" and env["BRANCH"] in branches[:2] else ""
    monday = datetime.fromtimestamp(now, timezone.utc).weekday() == 0
    weekly = event == "workflow_dispatch" or (event == "schedule" and monday)

    try:
        standing = stand(repo, branches, development, ended, now)
    except version.Refused as refused:
        print(f"No step can be named yet: {refused}")
        semver.summary("⏸️", "cannot tell", f"No step can be named yet. {refused.marked}")
        return
    except semver.Unreadable as error:
        path, reason = error.args
        semver.stop(
            f"{path} cannot be read, so no version was counted: {reason}",
            f"{code(path)} cannot be read, so no version was counted: {code(reason)}",
        )
    except subprocess.CalledProcessError as error:
        semver.stop_at(error)
    about = json.loads(gh(f"repos/{repo}"))
    owner = about["owner"]["login"] if about["owner"]["type"] == "User" else ""
    writer = Writer(repo, development, *branches[:2], owner, standing.last)
    last = f"[{code(standing.last)}]({writer.page('releases', 'tag', standing.last or '')})"
    facts = [("Last release", last if standing.last else "none yet")]
    tracked = about.get("has_issues", True) is not False
    opened, closed = settled(repo, writer, standing, facts) if tracked else ([], [])
    started = check_again(repo, branches)
    if started:
        facts.append(("Checked again", f"{', '.join(started)}, since the answer has changed"))
    if standing.running:
        on_its_way = "A release is on its way, so the next step is named once its run ends."
        semver.summary("⏸️", "a release is on its way", on_its_way, facts)
        return
    if not begun(repo, branches, development, standing):
        first = f"Nothing is offered before the first promotion into {code(branches[0])} is opened."
        semver.summary("➖", "not started", first)
        return

    if not tracked:
        step = choose(standing, None, [], now, True)
        if step is None:
            semver.summary("➖", "nothing to offer", "No release has a step to take now.", facts)
            return
        title, body = writer.issue(step, None)
        off = "This repository has issues turned off, so its next step is here instead."
        semver.summary("✅", title.removeprefix("✨ "), off, facts, table=body.splitlines())
        return

    issue = the_one(repo, opened, standing, facts)
    if issue and issue.kind != "back-merge" and standing.last:
        if version.parse(issue.tag).core <= version.parse(standing.last).core:
            close(repo, issue, f"{last} is published, and holds what this issue was for.")
            facts.append(("Closed", f"#{issue.number}, since {last} is out"))
            issue = None
    step = choose(standing, issue, closed, now, weekly)
    if step:
        number, done = keep(repo, writer, step, issue)
        at = f"[#{number}]({semver.SERVER}/{repo}/issues/{number})"
        print(f"#{number}, {done}: {step.kind} {step.tag}")
        facts.append(("Issue", f"{at}, {done}"))
        title = writer.issue(step, number)[0].removeprefix("✨ ")
        semver.summary("✅", title, f"{at} names the next step, with a link to take it.", facts)
        return
    if issue and issue.kind == "back-merge" and not standing.behind:
        close(repo, issue, f"{code(development)} holds {code(issue.tag)} again.")
        facts.append(("Closed", f"#{issue.number}, since the hotfix is back"))
    elif issue:
        close(repo, issue, "Nothing that ships waits here any more.", "not_planned")
        facts.append(("Closed", f"#{issue.number}, since nothing waits"))
    print("No step to offer.")
    semver.summary("➖", "nothing to offer", "No release has a step to take now.", facts)


if __name__ == "__main__":
    main()
