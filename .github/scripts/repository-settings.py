"""Bring every repository the account owns in line with the settings standards.

Repository Settings, Branch Protection and Repository Labels in tannergolden/standards set what
every repository carries; this script reads each repository's settings, rulesets and labels, reports
what differs, and, when APPLY is true, changes it. The workflow's repositories input limits a run to
the repositories it names, and REMOVE_RULESETS deletes the rulesets it creates, except Release tags,
instead. An apply also copies the release key to each repository. Run by the Settings workflow.

Private repositories are named in the log and the summary only by a number, since the logs are
public, and their lines count the workflows, branches, checks and outside actions they would name. A
private repository's number takes the place of its name wherever GitHub's words in a note or an
error repeat it. Its full name, owner/name, is also masked. Its name alone is not: the runner hides
a masked value wherever it appears, even inside other words, so a short name masked alone would
leave gaps across the whole log that show what it is. The repositories input comes from the event
file, not the step's env: block, which the runner prints before anything is masked, and a private
repository named there by its own name stops the run.
"""

import base64
import html
import itertools
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse


def dispatch_input(name):
    """An input of the run, from the event file GITHUB_EVENT_PATH names, or empty without one. A
    step's env: block would carry it too, but the runner prints that block in the public log before
    the script can mask anything."""
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        return ""
    with open(path, encoding="utf-8") as event:
        return str((json.load(event).get("inputs") or {}).get(name) or "")


OWNER = os.environ["OWNER"]
DOT_GITHUB_REPOSITORY = os.environ["DOT_GITHUB_REPOSITORY"]
APPLY = os.environ.get("APPLY") == "true"
# Delete the rulesets the run creates, and read or change nothing else.
REMOVE_RULESETS = os.environ.get("REMOVE_RULESETS") == "true"
# The key a release's tag is signed with. Taken out of the environment, so no command the run starts
# is handed it but the one that saves it.
RELEASE_KEY = os.environ.pop("RELEASE_SIGNING_KEY", "").replace("\r", "").strip()
ACTIONS_APP = 15368  # GitHub Actions, the source every required check must name
ADMIN_ROLE = 5  # the repository admin role, the bypass of the integration and tag rulesets
RETENTION_DAYS = 90  # GitHub's default window for checks, runs, statuses, artifacts and logs
# Only these repositories: a public one by its name, alone or after its owner's, and a private one
# only by the summary's "private repository N", since the log is public. Empty is every one.
REPOSITORIES = [
    entry.strip() for entry in re.split(r"[,\n]", dispatch_input("repositories")) if entry.strip()
]
SUMMARY = os.environ.get("GITHUB_STEP_SUMMARY", os.devnull)

# The shared checks a ruleset requires, as each shared workflow's jobs: every one that judges a
# change, none that only labels it, since one workflow can hold both.
CHECK_JOBS = {
    "baseline-checks": {"secret-scan", "workflow-lint", "hygiene"},
    "content-checks": {"prose-lint", "license-check"},
    "dependency-review": {"review"},
    "pull-request-checks": {"sign-off", "conventional-commits", "branch-flow"},
}
OWN_CHECKS = {"lint", "test", "build"}  # a repository's own checks a ruleset requires
# The events whose workflow runs GitHub counts for a pull request's required check. A job's check
# from a run on any other, such as schedule or workflow_dispatch, never meets one.
COUNTED_EVENTS = {
    "push",
    "pull_request",
    "pull_request_review",
    "pull_request_target",
    "deployment",
    "deployment_status",
}
# Rules Branch Protection rules out, which a run removes even where a repository added them:
# linear history refuses promotions' merge commits, a missing analysis would hold a promotion or a
# hotfix, and the experimental ruleset only guards against deletion, since Integration holds the
# branch to pull requests.
RULED_OUT = {
    "Integration": {"required_linear_history"},
    "Preview": {"required_linear_history", "code_scanning"},
    "Release": {"required_linear_history", "code_scanning"},
    "Experimental": None,  # deletion is its one rule
}
# The rulesets the owner disables before archiving, which a run leaves as they are once Archived
# is the default branch.
ARCHIVE_DISABLED = {"Preview", "Release", "Experimental"}
# The last ruleset a run makes, and the one a removal leaves, since it guards only version tags.
# It shows a later run that an earlier one set the repository up, so that run keeps an opening the
# owner made by hand.
SET_UP_MARKER = "Release tags"

# Where each repository keeps the release key: a secret of an environment that only runs on these
# branches may use. This repository's repository-settings environment holds the one the run copies.
RELEASE_ENVIRONMENT = "release-signing"
RELEASE_BRANCHES = ("Preview", "Release")
RELEASE_KEY_NAME = "RELEASE_SIGNING_KEY"
# Runs that use this one wait until the owner approves them, which a release does before the first
# candidate of a major version.
MAJOR_ENVIRONMENT = "major-release"
# The repositories whose releases the owner signs by hand, so they get no key. The installer in
# intelligence trusts only the owner's own.
SIGNED_BY_HAND = {"intelligence"}

# Repository Settings: Merging & Commits, and the features every repository turns on.
MERGE = {
    "allow_squash_merge": True,
    "squash_merge_commit_title": "PR_TITLE",
    "squash_merge_commit_message": "BLANK",
    "allow_merge_commit": True,
    "merge_commit_title": "PR_TITLE",
    "merge_commit_message": "BLANK",
    "allow_rebase_merge": False,
    # No suggestion to update a branch: its button's "Merge branch ..." commit fails Conventional
    # commits, so a branch is brought up to date by a signed rebase instead.
    "allow_update_branch": False,
    "allow_auto_merge": True,
    "delete_branch_on_merge": True,
    "web_commit_signoff_required": True,
}
# The default messages, set after the merge methods they belong to, each title with its message.
MERGE_MESSAGES = (
    "squash_merge_commit_title",
    "squash_merge_commit_message",
    "merge_commit_title",
    "merge_commit_message",
)

# Repository Labels: The Shared Labels, as name, color and description. The darker a priority, risk,
# semver or size label, the more it weighs.
LABELS = [
    (
        "priority: critical",
        "94021d",
        "🚨 Urgent. Production outage, severe crash, or security breach. "
        "Must be fixed immediately.",
    ),
    (
        "priority: high",
        "d14400",
        "🛑 Blocking. Blocks a release or significant functionality. Needs attention very soon.",
    ),
    (
        "priority: medium",
        "f8a73f",
        "📅 Normal. Standard scheduled work. Important but does not block a release.",
    ),
    (
        "priority: low",
        "fbdcaa",
        "🪶 Optional. Nice-to-have features or cosmetic tweaks. Pick up when time permits.",
    ),
    (
        "semver: major",
        "201374",
        "💥 Breaking Change. Incompatible API changes. Bumps MAJOR version.",
    ),
    (
        "semver: minor",
        "624cd5",
        "🎉 New Feature. Backward-compatible functionality. Bumps MINOR version.",
    ),
    (
        "semver: patch",
        "ce98f3",
        "🩹 Bug Fix. Backward-compatible fix. Bumps PATCH version.",
    ),
    (
        "semver: none",
        "f1dfff",
        "👻 Internal. Changes to tests, CI, or docs that do not require a version bump.",
    ),
    (
        "risk: critical",
        "64034a",
        "☢️ Extremely high risk. Likely to cause outages or break core functionality.",
    ),
    (
        "risk: high",
        "a43f84",
        "🔥 High chance of side effects. Requires extensive regression testing.",
    ),
    (
        "risk: medium",
        "fc79ac",
        "🌩️ Moderate risk. Changes logic that could impact other components.",
    ),
    (
        "risk: low",
        "fbbae1",
        "🌤️ Minimal risk. Unlikely to cause regressions or side effects.",
    ),
    (
        "risk: none",
        "feedf5",
        "🏳️ Zero risk. Changes to documentation, comments, or formatting only.",
    ),
    (
        "status: needs triage",
        "f8af72",
        "🔍 New issue waiting for a maintainer to validate and categorize it.",
    ),
    (
        "status: ready",
        "8eeda5",
        "✅ Triaged and specified; ready for someone to pick up.",
    ),
    (
        "status: needs info",
        "f6ea6e",
        "🗣️ Waiting on the author for details; a reply un-sticks it, silence lets it go stale.",
    ),
    (
        "status: in progress",
        "72b3f3",
        "🏗️ A contributor is actively working on this task.",
    ),
    (
        "status: needs review",
        "71e4f1",
        "👀 Code is written and the Pull Request is waiting for peer review.",
    ),
    (
        "status: blocked",
        "f48c81",
        "⛔ Work cannot proceed due to external factors or dependencies.",
    ),
    ("status: on hold", "9c7e4f", "⏸️ Intentionally paused; work is deferred for now."),
    (
        "status: conflict",
        "f056b0",
        "🔀 The pull request has merge conflicts that must be resolved.",
    ),
    (
        "status: stale",
        "95a7a0",
        "🕸️ Inactive for a long period; will be closed if no further activity occurs.",
    ),
    (
        "status: awaiting release",
        "8c5ccc",
        "🚢 Merged and waiting for the next release; the fix exists but is not published yet.",
    ),
    ("ci: failure", "b60205", "🚨 A core workflow is failing on a long-lived branch."),
    (
        "size: extra small",
        "f6f8f9",
        "🐜 Tiny change. Fewer than 50 changed lines, such as a typo or a one-line fix.",
    ),
    ("size: small", "b4b9bb", "🐇 Small change. 50 to 99 changed lines."),
    ("size: medium", "79909b", "🐎 Medium change. 100 to 249 changed lines."),
    ("size: large", "5f6371", "🐘 Large change. 250 to 499 changed lines."),
    (
        "size: extra large",
        "17212d",
        "🦕 Very large change. 500 or more changed lines; split it past about 1,000.",
    ),
    (
        "type: security",
        "5a0219",
        "🔒 Security fixes, patches, or vulnerability resolution.",
    ),
    (
        "type: tests",
        "107e46",
        "🧪 Adding, updating, or fixing unit/integration/E2E tests.",
    ),
    (
        "type: documentation",
        "097e9f",
        "📚 Improvements or additions to documentation/READMEs.",
    ),
    (
        "type: chore",
        "b8873d",
        "🔧 Routine maintenance, dependency updates, or build scripts.",
    ),
    (
        "type: refactor",
        "0f9d9e",
        "♻️ Code changes that improve structure or quality without changing behavior.",
    ),
    (
        "type: performance",
        "fbd51b",
        "⚡ Improvements to speed, memory usage, or resource optimization.",
    ),
    (
        "type: release",
        "5319e7",
        "🚀 Tasks specifically related to shipping a new version or deploying.",
    ),
    (
        "type: pre-release",
        "9c72f9",
        "🚧 A promotion into Preview, to try its release candidate before the full release.",
    ),
    (
        "type: accessibility",
        "c21c7a",
        "♿ Fixes or features to ensure A11y compliance.",
    ),
    (
        "type: bug",
        "d73a4a",
        "🐛 An unexpected problem or unintended behavior in the code.",
    ),
    ("type: feature", "0d5bff", "✨ A request for new functionality or capability."),
    (
        "type: build",
        "6a740e",
        "🏗️ Build system, packaging, or external dependency changes.",
    ),
    ("type: ci", "032763", "⚙️ CI configuration, workflows, or pipeline changes."),
    (
        "type: style",
        "f57cea",
        "🎨 Formatting and whitespace only; no change to behaviour.",
    ),
    (
        "type: revert",
        "892e0b",
        "⏪ Reverts an earlier change; the commit undone is named in the body.",
    ),
    (
        "type: deprecation",
        "ff8c21",
        "⚠️ Still works today, scheduled for removal in a future major; the warning before the "
        "break.",
    ),
    (
        "area: infrastructure",
        "9bc2d4",
        "🧱 Core infrastructure, cloud resources, CI/CD pipelines, or hosting.",
    ),
    (
        "area: dx",
        "d7e2fe",
        "💻 Developer Experience: Tooling, scripts, and workflows to improve productivity.",
    ),
    (
        "area: governance",
        "aa9efa",
        "⚖️ Licenses, code of conduct, security policies, and contribution guidelines.",
    ),
    (
        "area: frontend",
        "d2f9f9",
        "🌐 Client-side code, web interface, or browser logic.",
    ),
    ("area: backend", "acd7b8", "⚙️ Server-side logic, databases, or API endpoints."),
    ("area: mobile", "ede9d4", "📱 iOS or Android code, native or cross-platform."),
    (
        "area: ui/ux",
        "f6ccd8",
        "🎨 Visual design, CSS styling, or user experience flows.",
    ),
    ("area: database", "feec7c", "🗄️ SQL queries, schema changes, or migrations."),
    ("area: api", "cef8a8", "📡 REST or GraphQL interface definitions."),
    (
        "area: analytics",
        "f7b0ff",
        "📈 Tracking, data logging, or business intelligence.",
    ),
    ("area: i18n", "ffab8f", "🌍 Internationalization, translations, or localization."),
    ("accessibility", "c21c7a", "Barrier affecting people with disabilities"),
    ("bug", "d73a4a", "Something isn't working"),
    ("documentation", "0075ca", "Improvements or additions to documentation"),
    ("duplicate", "cfd3d7", "This issue or pull request already exists"),
    ("enhancement", "a2eeef", "New feature or request"),
    ("good first issue", "7057ff", "Good for newcomers"),
    ("help wanted", "008672", "Extra attention is needed"),
    ("invalid", "e4e669", "This doesn't seem right"),
    ("question", "d876e3", "Asks rather than reports; points to Q&A and closes"),
    ("wontfix", "ffffff", "This will not be worked on"),
    ("dependencies", "0366d6", "Pull requests that update a dependency file"),
    (
        "regression",
        "b60205",
        "📉 Worked in an earlier release and does not now; a fix should add a test.",
    ),
    (
        "upstream",
        "5319e7",
        "⬆️ The cause is in a dependency; tracked here, fixed there.",
    ),
    ("pinned", "1d76db", "📌 Never marked stale or closed for inactivity."),
]

# What the settings workflow leaves to the owner: GitHub offers no API for most of it.
BY_HAND = [
    "Dependabot malware alerts: Settings > Advanced Security > Dependabot malware alerts, in "
    "every repository.",
    "GitHub's preset Dependabot rule 'Dismiss package malware alerts': "
    "Settings > Advanced Security > Dependabot > Dependabot rules, kept off in every repository "
    "(Dependency Management).",
    "The account's Code security settings: dependency graph, Dependabot alerts and security "
    "updates for new repositories.",
    "The default branch, which moves with the repository's phase (Branching Strategy & Workflow).",
    "Each repository's About box: description, website, topics and social preview.",
    "Each public repository's Sponsorships switch: Settings > General > Features > Sponsorships, "
    "on where it should show the Sponsor button (Community Health Files).",
    "Each repository's Discussions category Show and tell, deleted: no form serves it.",
    "Push protection for your own account: Settings > Code security > Push protection, kept on "
    "(Security & Secrets).",
]


class Api:
    """Calls the REST and GraphQL APIs through gh, which reads GH_TOKEN."""

    @staticmethod
    def call(method, path, body=None, accept=None):
        args = ["gh", "api", "--method", method, "--include", path]
        if accept:
            args += ["--header", f"Accept: {accept}"]
        if body is not None:
            args += ["--input", "-"]
        r = subprocess.run(
            args,
            input=None if body is None else json.dumps(body),
            capture_output=True,
            text=True,
        )
        # --include prints the status line and headers, a blank line, then the body.
        head, payload = (re.split(r"\r?\n\r?\n", r.stdout, maxsplit=1) + [""])[:2]
        match = re.match(r"HTTP/\S+ (\d{3})", head)
        status = int(match.group(1)) if match else 0
        try:
            data = json.loads(payload) if payload.strip() else None
        except ValueError:
            data = payload
        # gh exits 1 on an answer of 300 or more, which the caller reads from the status line.
        # After a success it exits 1 where the body is cut off, or GraphQL answers with errors, so
        # the call fails rather than give a part of the body as the whole. gh gives each error on
        # a line of its own, and the log would run one that starts with :: as a workflow command,
        # so they join on one.
        if r.returncode and status < 300:
            raise RuntimeError(" ".join(r.stderr.split()) or "gh failed with no response")
        return status, data

    def get(self, path, accept=None):
        return self.call("GET", path, accept=accept)

    def pages(self, path):
        """Every item of a list endpoint, a page of 100 at a time."""
        items, page = [], 1
        sep = "&" if "?" in path else "?"
        while True:
            status, data = self.get(f"{path}{sep}per_page=100&page={page}")
            if status != 200:
                raise RuntimeError(f"listing failed with {status}: {message(data)}")
            items += data
            if len(data) < 100:
                return items
            page += 1

    @staticmethod
    def set_secret(repository, environment, name, value):
        """Save VALUE as the secret NAME of a repository's ENVIRONMENT. gh encrypts it, and reads it
        from its input, so no list of running commands shows it."""
        r = subprocess.run(
            ["gh", "secret", "set", name, "--repo", repository, "--env", environment],
            input=value,
            capture_output=True,
            text=True,
        )
        if r.returncode:
            raise RuntimeError(" ".join(r.stderr.split()) or "gh failed with no response")

    def graphql(self, query, **variables):
        body = {"query": query, "variables": variables}
        status, data = self.call("POST", "graphql", body)
        if status != 200 or not isinstance(data, dict) or data.get("errors"):
            raise RuntimeError(f"GraphQL failed with {status}: {message(data)}")
        return data["data"]


# What redact() leaves whole, or puts in place, in an error: the script's own words before GitHub's,
# and the address gh quotes where a call got no answer, whose path can name a file or a branch.
KEPT_WORDS = re.compile(
    r"(?<![\w./-])((?:listing|GraphQL) failed with|gh failed with no response|yq exited with"
    r"|yq is missing from the runner, so the workflows cannot be read)"
    r'|"https?://[^"]*"?'
)


def message(data):
    """GitHub's reason for an answer, with the detail a 422 gives under 'errors' beside its bare
    'Validation Failed'. It comes on one line: the log would run a line of it that starts with :: as
    a workflow command."""
    if not isinstance(data, dict):
        return " ".join(str(data).split())[:300]
    details = []
    for error in data.get("errors") or []:
        if isinstance(error, dict):
            detail = error.get("message") or " ".join(
                str(error[k]) for k in ("field", "code") if error.get(k)
            )
        else:
            detail = str(error)
        if detail:
            details.append(detail)
    text = data.get("message") or ""
    if details:
        text = f"{text}: {'; '.join(details)}" if text else "; ".join(details)
    return " ".join((text or json.dumps(data)).split())[:300]


class Repository:
    """One repository's run: what it reads, what differs, and what changed."""

    # Whether the token has read a private repository's wiki earlier in the run, which shows that
    # it reads private wikis.
    reads_private_wikis = False
    # When the release key the run copies was saved, once main() has checked that key.
    key_saved = None

    def __init__(self, api, repo, label):
        self.api, self.repo, self.label = api, repo, label
        self.path = f"repos/{repo['full_name']}"
        self.public = not repo["private"]
        # Its name, alone or after its owner's, in any case and as a whole word, for redact().
        owner, _, name = repo["full_name"].partition("/")
        self.own_name = re.compile(
            rf"(?<!\w)(?:{re.escape(owner)}/)?{re.escape(name)}(?!\w)", re.IGNORECASE
        )
        self.changes, self.notes, self.errors = [], [], []
        self.workflows = None  # the default branch's workflows, once read
        self.workflows_read = False
        self.composites = []  # the repository's own actions its workflows use, read with them
        self.set_up = None  # whether an earlier run set the repository up
        self.ruleset_answer = None  # GitHub's answer to the list of rulesets, once asked
        self.reviews_unknown = False  # whether the maintainers could not be counted
        self.actions_on = None  # whether Actions is on, once the Actions area has run
        # Pull requests open to everyone take them from anyone's fork.
        self.open_pull_requests = repo.get("pull_request_creation_policy") == "all"

    # -- reporting -------------------------------------------------------------------------------

    def change(self, what, method, path, body=None, ok=(200, 201, 202, 204)):
        """Record a difference and, when applying, make the call that fixes it."""
        if not APPLY:
            self.changes.append(f"Would {what}")
            return True
        status, data = self.api.call(method, path, body)
        if status in ok:
            self.changes.append(f"Did {what}")
            return True
        self.error(f"{what}: {status} {self.redact(message(data))}")
        return False

    def note(self, text):
        self.notes.append(text)

    def error(self, text):
        self.errors.append(text)

    def redact(self, text):
        """TEXT, GitHub's own words, as the public log may show them. In a private repository, its
        label stands in for its name. Only the name as a whole word is replaced, so a longer word
        that holds it stays as it is. The script's own words, KEPT_WORDS among them, are never
        cleaned: anyone can read them, so a gap in one would give away a name that is a common
        word."""
        if self.public:
            return text
        shown, start = "", 0
        for kept in KEPT_WORDS.finditer(text):
            shown += self.own_name.sub(lambda _: self.label, text[start : kept.start()])
            shown += kept[1] or "an address on GitHub"
            start = kept.end()
        return shown + self.own_name.sub(lambda _: self.label, text[start:])

    def named(self, names, one, many):
        """NAMES joined for a public repository. A private repository's file, branch, check and
        outside action names are its own, so for one only how many there are, as '1 file' or
        '2 files'."""
        if self.public:
            return ", ".join(names)
        return f"{len(names)} {one if len(names) == 1 else many}"

    # -- reading ---------------------------------------------------------------------------------

    def enabled(self, path):
        """Whether a toggle endpoint reads as on: 200 with enabled, or 204, is on; 404 is off."""
        status, data = self.api.get(f"{self.path}/{path}")
        if status == 204:
            return True
        if status == 200:
            return bool(data.get("enabled", True)) if isinstance(data, dict) else True
        if status == 404:
            return False
        return None

    def default_branch_workflows(self):
        """Each workflow file on the default branch, parsed, as (path, workflow), or None when they
        cannot all be read. Only a 404 for the folder means the branch has none. Any other failure,
        to list the folder or to fetch or parse a file in it, is one error, and what the workflows
        decide stays as it is, since the files read so far can leave out an outside action, a check
        or a CodeQL workflow that the rest hold. The composite actions they use are read with them,
        and a failure there counts the same."""
        if self.workflows_read:
            return self.workflows
        self.workflows_read = True
        ref = urllib.parse.quote(self.repo["default_branch"], safe="")
        status, listing = self.api.get(f"{self.path}/contents/.github/workflows?ref={ref}")
        if status == 404:
            self.workflows = []
            return self.workflows
        unread = "so the allowed actions, CodeQL default setup and the rulesets stay as they are"
        if status != 200 or not isinstance(listing, list):
            self.error(
                f"could not read the default branch's workflows, {unread}: {status} "
                f"{self.redact(message(listing))}"
            )
            return None
        found = []
        for item in listing:
            if item.get("type") == "file" and item["name"].endswith((".yml", ".yaml")):
                # A private repository's workflow files are its own, so its error names none.
                workflow = item["path"] if self.public else "a workflow"
                try:
                    path = urllib.parse.quote(item["path"])
                    parsed = read_yaml(self.api, f"{self.path}/contents/{path}?ref={ref}")
                except RuntimeError as error:
                    self.error(
                        f"could not read {workflow} on the default branch, {unread}: "
                        f"{self.redact(str(error))}"
                    )
                    return None
                except ValueError as error:
                    # yq's error can quote the file, so a private repository's leaves it out.
                    detail = f": {self.redact(str(error))}" if self.public else ""
                    self.error(f"could not read {workflow} on the default branch, {unread}{detail}")
                    return None
                if isinstance(parsed, dict):
                    found.append((item["path"], parsed))
        composites = self.own_actions([wf for _, wf in found], ref, unread)
        if composites is None:
            return None
        self.workflows, self.composites = found, composites
        return self.workflows

    def own_actions(self, workflows, ref, unread):
        """The composite actions the repository holds that its WORKFLOWS use, at any depth, as
        (path, what it runs).
        GitHub checks what one calls against the allowed actions too. A 404 is a folder a run makes
        or checks out, so it is skipped. Any other failure is one error, and None."""
        found, seen = [], set()
        waiting = [uses for wf in workflows for job in jobs_of(wf) for uses in uses_of(job)]
        while waiting:
            uses = waiting.pop(0)
            # A path to a file is a workflow the job calls, whose own steps are read with it.
            folder = posixpath.normpath(uses[2:].strip("/") or ".")
            here = uses.startswith(("./", "$/")) and not folder.startswith("..")
            if not here or folder in seen or folder.endswith((".yml", ".yaml")):
                continue
            seen.add(folder)
            for name in ("action.yml", "action.yaml"):
                file = posixpath.join(folder, name).removeprefix("./")
                path = f"{self.path}/contents/{urllib.parse.quote(file)}?ref={ref}"
                # A private repository's files are its own, so its error names none.
                action = file if self.public else "an action of its own"
                try:
                    parsed = read_yaml(self.api, path)
                except RuntimeError as error:
                    if str(error).startswith("404 "):
                        continue
                    self.error(
                        f"could not read {action} on the default branch, {unread}: "
                        f"{self.redact(str(error))}"
                    )
                    return None
                except ValueError as error:
                    # yq's error can quote the file, so a private repository's leaves it out.
                    detail = f": {error}" if self.public else ""
                    self.error(f"could not read {action} on the default branch, {unread}{detail}")
                    return None
                runs = parsed.get("runs") if isinstance(parsed, dict) else None
                if isinstance(runs, dict):
                    found.append((file, runs))
                    waiting += uses_of(runs)
                break
        return found

    # -- each area -------------------------------------------------------------------------------

    def features_and_merging(self):
        repo, want = self.repo, dict(MERGE)
        want["has_issues"] = True
        want["has_pull_requests"] = True
        # Only collaborators open pull requests, unless the owner opened them to everyone by hand.
        if not (self.open_pull_requests and self.keep_open("pull requests")):
            want["pull_request_creation_policy"] = "collaborators_only"
            self.open_pull_requests = False
        uses = self.uses_features()
        if uses.get("wiki") is not None:
            want["has_wiki"] = uses["wiki"]
        if uses.get("projects") is not None:
            want["has_projects"] = uses["projects"]
        if self.public:
            want["security_and_analysis"] = {
                "secret_scanning": {"status": "enabled"},
                "secret_scanning_push_protection": {"status": "enabled"},
            }
        diff = {}
        for key, value in want.items():
            if key == "security_and_analysis":
                have = repo.get(key) or {}
                wrong = {
                    k: v
                    for k, v in value.items()
                    if (have.get(k) or {}).get("status") != v["status"]
                }
                if wrong:
                    diff[key] = wrong
            elif key not in repo:
                self.note(
                    f"GitHub did not return '{key}', so the run sets it without comparing; the "
                    "token may lack Contents: write"
                )
                diff[key] = value
            elif repo[key] != value:
                diff[key] = value
        # The default messages follow in a call of their own, once the merge methods are on. GitHub
        # checks a title and its message as a pair from the call alone, and refuses a message sent
        # without its title even where the title already matches, so each pair goes whole.
        messages = {k: diff.pop(k) for k in MERGE_MESSAGES if k in diff}
        for title, text in (MERGE_MESSAGES[:2], MERGE_MESSAGES[2:]):
            if title in messages or text in messages:
                messages[title], messages[text] = want[title], want[text]
        for body in (diff, messages):
            if body:
                shown = ", ".join(
                    f"{name} = {value}"
                    for k, v in body.items()
                    for name, value in (
                        [(n, state["status"]) for n, state in v.items()]
                        if isinstance(v, dict)
                        else [(k, json.dumps(v))]
                    )
                )
                self.change(f"set {shown}", "PATCH", self.path, body)
        self.discussions()
        self.issue_creation()

    def listed_rulesets(self):
        """GitHub's answer to the list of the repository's own rulesets, as status and body, asked
        once, so set_up_before() and rulesets() decide from the same answer."""
        if self.ruleset_answer is None:
            self.ruleset_answer = self.api.get(
                f"{self.path}/rulesets?includes_parents=false&per_page=100"
            )
        return self.ruleset_answer

    def set_up_before(self):
        """Whether an earlier run set the repository up, told by the last ruleset it makes, Release
        tags, which a removal leaves; None when the list cannot be read, which rulesets() reports.
        The other names are ones a repository can have given a ruleset of its own."""
        if self.set_up is None:
            status, listed = self.listed_rulesets()
            if status != 200 or not isinstance(listed, list):
                return None
            self.set_up = any(item.get("name") == SET_UP_MARKER for item in listed)
        return self.set_up

    def keep_open(self, what):
        """Whether to leave WHAT open to everyone. The first run on a repository limits it to
        collaborators; once a run has set the repository up, an opening is the owner's, made by
        hand."""
        set_up = self.set_up_before()
        if set_up is False:
            return False
        if set_up:
            self.note(
                f"lets everyone open {what}, which the run takes as set by hand and leaves: limit "
                "it by hand if it was not (Repository Settings)"
            )
        else:
            self.note(
                f"lets everyone open {what}, and without its rulesets the run cannot tell whether "
                "that was set by hand, so it stays"
            )
        return True

    def uses_features(self):
        """Whether the repository uses its wiki and projects; None where unknown. Projects read
        only as used or unknown, since the token may not see a project that is linked."""
        found = {}
        owner, name = self.repo["full_name"].split("/", 1)
        try:
            data = self.api.graphql(
                """query($owner: String!, $name: String!) {
                  repository(owner: $owner, name: $name) { projectsV2 { totalCount } } }""",
                owner=owner,
                name=name,
            )["repository"]
            linked = data["projectsV2"]["totalCount"] > 0
        except (RuntimeError, KeyError, TypeError) as error:
            self.note(
                "could not count its projects, so the setting stays as it is: "
                f"{self.redact(str(error))}"
            )
        else:
            # Every repository here is a personal account's, and a fine-grained token cannot see the
            # projects such an account owns, so a count of 0 can leave out a linked project. Only a
            # project the token sees changes the setting.
            if linked:
                found["projects"] = True
            elif self.repo.get("has_projects"):
                self.note(
                    "projects stay on, since the token cannot see the projects the account owns: "
                    "turn them off by hand if none is linked (Repository Settings)"
                )
        if self.repo.get("has_wiki"):
            # A wiki with no pages has no Git repository behind it.
            url = f"https://github.com/{self.repo['full_name']}.wiki.git"
            basic = base64.b64encode(
                f"x-access-token:{os.environ.get('GH_TOKEN', '')}".encode()
            ).decode()
            # The token goes to git through its environment, never its arguments, which any process
            # can read.
            env = dict(
                os.environ,
                GIT_TERMINAL_PROMPT="0",
                GIT_CONFIG_COUNT="1",
                GIT_CONFIG_KEY_0="http.extraHeader",
                GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {basic}",
            )
            r = subprocess.run(
                ["git", "ls-remote", "--heads", url],
                capture_output=True,
                text=True,
                env=env,
            )
            if r.returncode == 0:
                found["wiki"] = bool(r.stdout.strip())
                if not self.public:
                    Repository.reads_private_wikis = True
            elif "not found" in r.stderr.lower():
                # git answers so for a wiki with no pages, and also for a private wiki the token
                # cannot read. Anyone can read a public wiki, and the token reaches every repository
                # alike, so once it has read one private wiki, the answer means no pages.
                if self.public or Repository.reads_private_wikis:
                    found["wiki"] = False
                else:
                    self.note(
                        "the wiki stays on, since git answers 'not found' both for a wiki with no "
                        "pages and for one the token cannot read: turn it off by hand if it has no "
                        "pages (Repository Settings)"
                    )
            else:
                self.note("could not read its wiki, so the wiki setting stays as it is")
        else:
            found["wiki"] = False
        return found

    def discussions(self):
        # Every repository runs its own forum, where each of its releases starts a discussion.
        want = True
        if self.repo.get("has_discussions") == want:
            return
        what = f"set has_discussions = {json.dumps(want)}"
        if not APPLY:
            self.changes.append(f"Would {what}")
            return
        try:
            self.api.graphql(
                """mutation($id: ID!, $on: Boolean!) {
                  updateRepository(input: {repositoryId: $id, hasDiscussionsEnabled: $on}) {
                    clientMutationId } }""",
                id=self.repo["node_id"],
                on=want,
            )
            self.changes.append(f"Did {what}")
        except RuntimeError as error:
            self.error(f"{what}: {self.redact(str(error))}")

    def issue_creation(self):
        # Only collaborators open issues, unless the owner opened them to everyone by hand.
        owner, name = self.repo["full_name"].split("/", 1)
        try:
            data = self.api.graphql(
                """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) {
                  issueCreationPolicy } }""",
                owner=owner,
                name=name,
            )
        except RuntimeError as error:
            self.note(
                "could not read who may open issues, so it stays as it is: "
                f"{self.redact(str(error))}"
            )
            return
        policy = data["repository"]["issueCreationPolicy"]
        if policy == "COLLABORATORS_ONLY" or (policy == "ALL" and self.keep_open("issues")):
            return
        what = "let only collaborators open issues"
        if not APPLY:
            self.changes.append(f"Would {what}")
            return
        try:
            self.api.graphql(
                """mutation($id: ID!) {
                  updateRepository(
                    input: {repositoryId: $id, issueCreationPolicy: COLLABORATORS_ONLY}
                  ) { clientMutationId } }""",
                id=self.repo["node_id"],
            )
            self.changes.append(f"Did {what}")
        except RuntimeError as error:
            self.error(f"{what}: {self.redact(str(error))}")

    def actions(self):
        status, perms = self.api.get(f"{self.path}/actions/permissions")
        if status != 200:
            self.error(
                f"could not read the Actions permissions: {status} {self.redact(message(perms))}"
            )
            return
        want = {
            "enabled": True,
            "allowed_actions": "selected",
            "sha_pinning_required": True,
        }
        self.actions_on = bool(perms.get("enabled"))
        # The permissions call allows selected actions only, which blocks each outside action the
        # list leaves out, and the list names those the default branch's workflows use. So while
        # the workflows cannot be read, neither call is made.
        if self.default_branch_workflows() is not None:
            narrowed = False
            if any(perms.get(k) != v for k, v in want.items()):
                turn_on = "" if self.actions_on else "turn Actions on, and "
                # From there, a list of selected actions allows more, not less.
                local = perms.get("allowed_actions") == "local_only"
                which = ", not the repository's own actions only" if local else " only"
                if self.change(
                    f"{turn_on}allow selected actions{which}, pinned by full commit SHA",
                    "PUT",
                    f"{self.path}/actions/permissions",
                    want,
                ):
                    self.actions_on = True
                    narrowed = APPLY and perms.get("allowed_actions") != "selected"
            listed = False
            try:
                listed = self.selected_actions(perms.get("allowed_actions") == "selected")
            finally:
                # The list can only follow the policy, so a failure between the two blocks every
                # outside action the workflows use, until a run sets the list.
                if narrowed and not listed:
                    self.error(
                        "now allows selected actions only, but the list of them was not set, so "
                        "its workflows' outside actions are blocked: run Apply the settings again"
                    )
        status, flow = self.api.get(f"{self.path}/actions/permissions/workflow")
        want = {
            "default_workflow_permissions": "read",
            "can_approve_pull_request_reviews": False,
        }
        if status != 200:
            self.note(
                f"could not read the workflow token's permissions: {status} "
                f"{self.redact(message(flow))}"
            )
        elif any(flow.get(k) != v for k, v in want.items()):
            self.change(
                "give the workflow token read access, never opening or approving pull requests",
                "PUT",
                f"{self.path}/actions/permissions/workflow",
                want,
            )
        if self.public:
            path = f"{self.path}/actions/permissions/fork-pr-contributor-approval"
            status, fork = self.api.get(path)
            want = {"approval_policy": "all_external_contributors"}
            if status != 200:
                self.note(
                    f"could not read who needs approval to run workflows: {status} "
                    f"{self.redact(message(fork))}"
                )
            elif fork.get("approval_policy") != want["approval_policy"]:
                self.change(
                    "require approval for every outside contributor's run",
                    "PUT",
                    path,
                    want,
                )
            self.event_policies()
        self.retention()

    def retention(self):
        # GitHub's default; a shorter window deletes older pull requests' checks with their logs.
        path = f"{self.path}/actions/permissions/artifact-and-log-retention"
        status, have = self.api.get(path)
        if status != 200:
            self.note(f"could not read the retention window: {status} {self.redact(message(have))}")
        elif have.get("days") != RETENTION_DAYS:
            self.change(
                "keep checks, runs, statuses, artifacts and logs for GitHub's default "
                f"{RETENTION_DAYS} days",
                "PUT",
                path,
                {"days": RETENTION_DAYS},
            )

    def selected_actions(self, was_selected):
        status, have = (
            self.api.get(f"{self.path}/actions/permissions/selected-actions")
            if was_selected
            else (200, {})
        )
        if status != 200:
            # Writing now would replace the patterns already set with only the computed ones.
            self.error(
                f"could not read the allowed actions, so they stay as they are: {status} "
                f"{self.redact(message(have))}"
            )
            return
        patterns = set(have.get("patterns_allowed") or [])
        wanted, images = {f"{OWNER}/*"}, []
        # Every outside action and reusable workflow the default branch already runs was chosen in
        # review: name each one, by its whole path, which GitHub compares.
        workflows = self.default_branch_workflows()
        used = [(path, [u for job in jobs_of(wf) for u in uses_of(job)]) for path, wf in workflows]
        used += [(path, uses_of(runs)) for path, runs in self.composites]
        called = []
        for path, uses in used:
            if any(u.startswith("docker://") for u in uses):
                images.append(path)
            called += uses
        for uses in called:
            action = uses.split("@", 1)[0]
            if "@" in uses and not uses.startswith(("./", "$/", "docker://")):
                if action.split("/", 1)[0].lower() not in ("actions", "github", OWNER.lower()):
                    wanted.add(action + "@*")
        if images:
            self.note(
                "GitHub refuses a docker:// step under these settings, so a workflow that runs "
                f"one fails: in {self.named(images, 'file', 'files')}, run the image "
                "with docker run in a run: step instead (Repository Settings)"
            )
        missing = sorted(p for p in wanted if p not in patterns)
        want = {
            "github_owned_allowed": True,
            "verified_allowed": False,
            "patterns_allowed": sorted(patterns | wanted),
        }
        if (
            missing
            or have.get("github_owned_allowed") is not True
            or have.get("verified_allowed") is not False
        ):
            # In backticks, or Markdown would take a pattern's asterisk for emphasis.
            plus = ", ".join(f"`{p}`" for p in missing)
            if not self.public:
                # A private repository's outside actions and reusable workflows are its own, so its
                # line counts them. The account's own pattern names nothing private.
                outside = [p for p in missing if p != f"{OWNER}/*"]
                parts = [f"`{p}`" for p in missing if p not in outside]
                if outside:
                    parts.append(self.named(outside, "outside action", "outside actions"))
                plus = " and ".join(parts)
            return self.change(
                f"allow GitHub's actions, plus {plus or 'the list as it is'}"
                + (", and stop allowing verified creators" if have.get("verified_allowed") else ""),
                "PUT",
                f"{self.path}/actions/permissions/selected-actions",
                want,
            )
        return True

    def event_policies(self):
        # GitHub's default rule blocks pull_request_target; only an active policy can allow it.
        items, page = [], 1
        while True:
            status, data = self.api.get(f"{self.path}/actions/policies?per_page=100&page={page}")
            if status != 200:
                self.note(
                    f"could not read the Actions policies, so pull_request_target was not checked: "
                    f"{status} {self.redact(message(data))}"
                )
                return
            batch = data if isinstance(data, list) else (data or {}).get("policies", [])
            items += batch
            if len(batch) < 100:
                break
            page += 1
        for policy in items:
            if policy.get(
                "enforcement", "active"
            ) == "active" and "pull_request_target" in json.dumps(policy.get("rules", [])):
                self.note(
                    f"Actions policy '{policy.get('name')}' allows pull_request_target: check that "
                    "one "
                    "workflow truly needs it (Repository Settings)"
                )

    def security(self):
        toggles = [
            ("Dependabot alerts and the dependency graph", "vulnerability-alerts"),
            ("Dependabot security updates", "automated-security-fixes"),
        ]
        if self.public:
            toggles.append(("private vulnerability reporting", "private-vulnerability-reporting"))
        for what, path in toggles:
            on = self.enabled(path)
            if on is None:
                self.note(f"could not read {what}")
            elif not on:
                self.change(f"turn on {what}", "PUT", f"{self.path}/{path}")
        # Release immutability stays off: GitHub never lets a deleted immutable release's tag be
        # used again, so a release published by mistake would keep its number for good.
        immutable = self.enabled("immutable-releases")
        if immutable is None:
            self.note("could not read release immutability")
        elif immutable:
            self.change(
                "turn off release immutability", "DELETE", f"{self.path}/immutable-releases"
            )
        if self.public:
            self.code_scanning()

    def advanced_codeql(self):
        """The default branch's workflows that run CodeQL's own analysis: advanced setup. None when
        the workflows cannot be read."""
        workflows = self.default_branch_workflows()
        if workflows is None:
            return None
        # Uploading another tool's results is not CodeQL's analysis.
        return [
            path
            for path, wf in workflows
            if re.search(r"github/codeql-action/(init|analyze)@", json.dumps(wf))
        ]

    def disabled(self, path):
        """Whether GitHub says the workflow file PATH is disabled, or None where it gives no
        state."""
        name = urllib.parse.quote(path.rsplit("/", 1)[-1], safe="")
        status, workflow = self.api.get(f"{self.path}/actions/workflows/{name}")
        state = workflow.get("state") if status == 200 else None
        return str(state).startswith("disabled") if state else None

    def code_scanning(self):
        if self.actions_on is False:
            # GitHub turns CodeQL default setup on only where Actions is on.
            self.note(
                "Actions is off, so CodeQL default setup stays as it is until a run turns Actions "
                "on"
            )
            return
        status, setup = self.api.get(f"{self.path}/code-scanning/default-setup")
        if status != 200:
            self.note(
                f"could not read CodeQL default setup: {status} {self.redact(message(setup))}"
            )
            return
        configured = setup.get("state") == "configured"
        advanced = self.advanced_codeql()
        if advanced is None:
            return  # whether a workflow runs CodeQL is unknown, and an error says why
        if advanced:
            # The two never run side by side, and the workflow is the choice someone made. Turning
            # default setup on disables the workflow, though, and turning it off does not enable
            # it again, so beside a disabled workflow default setup stays as it is.
            states = [self.disabled(path) for path in advanced]
            if all(states):
                self.note(
                    f"{', '.join(advanced)} runs CodeQL but is disabled, so CodeQL default setup "
                    f"stays {'on' if configured else 'off, and nothing scans the repository'}: "
                    "enable the workflow on the Actions tab, or delete its file to use default "
                    "setup"
                )
            elif configured:
                # One that is on is enough. Where none is known to be, the line says so.
                unread = "" if False in states else ", though GitHub did not say whether it is on"
                self.change(
                    f"turn off CodeQL default setup, since {', '.join(advanced)} runs CodeQL "
                    f"itself{unread}",
                    "PATCH",
                    f"{self.path}/code-scanning/default-setup",
                    {"state": "not-configured"},
                )
            return
        if self.open_pull_requests:
            self.note(
                "accepts pull requests from forks, which CodeQL default setup skips: add a CodeQL "
                "workflow (advanced setup), as Security & Secrets sets out"
            )
        if not configured:
            self.change(
                "turn on CodeQL default setup",
                "PATCH",
                f"{self.path}/code-scanning/default-setup",
                {"state": "configured"},
            )

    def labels(self):
        try:
            have = {label["name"].lower(): label for label in self.api.pages(f"{self.path}/labels")}
        except RuntimeError as error:
            self.error(f"could not read the labels: {self.redact(str(error))}")
            return
        for name, color, description in LABELS:
            label = have.get(name.lower())
            if label is None:
                self.change(
                    f"create label '{name}'",
                    "POST",
                    f"{self.path}/labels",
                    {"name": name, "color": color, "description": description},
                )
            elif (
                label["name"],
                label["color"].lower(),
                label.get("description") or "",
            ) != (
                name,
                color,
                description,
            ):
                quoted = urllib.parse.quote(label["name"], safe="")
                self.change(
                    f"update label '{name}'",
                    "PATCH",
                    f"{self.path}/labels/{quoted}",
                    {"new_name": name, "color": color, "description": description},
                )

    def maintainers(self):
        """How many people can push, and so review each other's changes. Where GitHub refuses the
        list with 403 or 404, the count is unknown: a ruleset the run creates gets one maintainer's
        reviews, an existing one keeps its own, and a note says so. Any other failure is an error,
        and None, so the rulesets stay as they are."""
        people, page = [], 1
        while True:
            status, data = self.api.get(
                f"{self.path}/collaborators?affiliation=all&per_page=100&page={page}"
            )
            if status in (403, 404):
                self.reviews_unknown = True
                self.note(
                    f"could not count maintainers ({status} {self.redact(message(data))}), so a "
                    "ruleset the run creates gets one maintainer's reviews and the existing ones "
                    "keep theirs"
                )
                return 1
            if status != 200 or not isinstance(data, list):
                self.error(
                    "could not count maintainers, so the rulesets stay as they are: "
                    f"{status} {self.redact(message(data))}"
                )
                return None
            people += data
            if len(data) < 100:
                break
            page += 1
        return sum(
            1
            for p in people
            if p.get("type") == "User" and (p.get("permissions") or {}).get("push")
        )

    def note_unnamed_matrix(self, key, path, part="has a matrix", cure=None, halves=()):
        """Note that the job KEY in PATH has a matrix, or the PART given, whose checks the run
        cannot name, with a CURE where naming the job another way is one, and the HALVES of their
        names it knows. A private repository's workflow files, jobs and checks are its own, so its
        note names none."""
        which = f"the job {key} in {path}" if self.public else "a job"
        cure = f"{cure}, or " if cure else ""
        left_out = f" ({self.named(halves, 'check', 'checks')})" if halves else ""
        self.note(
            f"{which} {part}, so the run cannot name its checks and requires none of "
            f"them{left_out}: {cure}list them in the rulesets by hand, as pull requests name them "
            "(Branch Protection)"
        )

    def judges(self, workflow):
        """Whether WORKFLOW holds a job whose check the run requires where it runs on every pull
        request: a lint, test or build job, or a call to a shared workflow in CHECK_JOBS."""
        for key, job in (workflow.get("jobs") or {}).items():
            job = job if isinstance(job, dict) else {}
            called = SHARED_CALL.match(str(job.get("uses") or ""))
            if called and called.group(1) in CHECK_JOBS:
                return True
            if not job.get("uses") and own_check(key, str(job.get("name") or key)):
                return True
        return False

    def reports(self, name, job, unread=False):
        """Keep a pattern for the check JOB reports under NAME or, where UNREAD, for each check of
        a workflow the run does not read, called under NAME. An expression left in NAME is a part
        of a job's name the run cannot fill in, so an apply then removes no check: the run cannot
        tell for certain that no job reports one. The first such JOB is kept to say so."""
        if EXPRESSION.search(name):
            self.names_known = False
            self.unnamed = self.unnamed or job
        self.reported.append(check_pattern(name + " / ${{ job }}" if unread else name))

    def required_checks(self):
        """The checks the rulesets require, named as the default branch's workflows that run on
        pull requests report them. None when the default branch's workflows, or a shared workflow
        one of them calls, cannot be read. On the way, self.reported gets a pattern for each check
        a job reports where GitHub counts it for a required check: a job of a workflow there that
        runs on one of COUNTED_EVENTS, a filtered one's too, since a run on a push to a pull
        request's branch, say, reports on its head commit as well. So a check a repository added
        to a ruleset itself is never taken for a stale one while such a job reports it. A workflow
        on other events alone is left out, as is one only other workflows call, whose jobs report
        under the calling job's name. For removing a stale check the run set, self.callers and
        self.shared_jobs get the halves of the names it gives a shared workflow's checks on pull
        requests, self.names_known says whether it could name every check a job reports, and
        self.unnamed says which job it could not."""
        workflows = self.default_branch_workflows()
        if workflows is None:
            return None
        checks, self.reported, noted = set(), [], set()
        self.callers, self.shared_jobs, self.names_known = set(), set(), True
        self.unnamed = None
        # The other checks of the repository's own that run on pull requests, a filtered workflow's
        # too, which has no note of its own then, and whether a lint, test or build job runs on
        # any, which the run requires or says why it does not.
        self.others, self.judged = [], False
        self.triggers = []  # each workflow's trigger, with its part of self.reported
        for path, wf in workflows:
            on = wf.get("on", wf.get(True))
            events = on if isinstance(on, (list, dict)) else [on]
            if not any(isinstance(event, str) and event in COUNTED_EVENTS for event in events):
                continue
            before = len(self.reported)
            pull_requests = "pull_request" in events
            trigger = on.get("pull_request") if isinstance(on, dict) else None
            filters = sorted(
                k
                for k in ("branches", "branches-ignore", "paths", "paths-ignore")
                if isinstance(trigger, dict) and k in trigger
            )
            # A run on neither a new pull request nor a push to one leaves its check waiting there.
            if leaves_out_types(trigger):
                filters.append("types")
            if filters and self.judges(wf):
                # A filtered workflow skips some pull requests, and its check then waits forever.
                # A private repository's workflow files are its own, so its note names none.
                workflow = path if self.public else "a workflow"
                self.note(
                    f"{workflow} filters its pull_request trigger by {', '.join(filters)}, so the "
                    "run requires none of its checks: every required check runs on every pull "
                    "request (Branch Protection)"
                )
            for key, job in (wf.get("jobs") or {}).items():
                if not isinstance(job, dict):
                    continue
                caller = str(job.get("name") or key)
                own = own_check(key, caller)
                self.judged = self.judged or (own and pull_requests)
                uses = str(job.get("uses") or "")
                called = SHARED_CALL.match(uses)
                # The run reads only a shared workflow whose checks a ruleset requires: a personal
                # account's private repository cannot run dependency review, and a call by local
                # path reaches the shared workflows only from .github.
                shared = called and called.group(1) in CHECK_JOBS and not filters
                unnamed = None  # why the run cannot name the call's checks, and how to cure it
                if shared and called.group(1) == "dependency-review" and not self.public:
                    shared = False
                if shared and uses.startswith("./"):
                    shared = self.repo["full_name"] == DOT_GITHUB_REPOSITORY
                if shared and matrix_of(job):
                    # GitHub writes the calling job's matrix into its half of each check's name, in
                    # a form its docs do not give.
                    unnamed = ("has a matrix", None)
                elif shared and EXPRESSION.search(caller):
                    # GitHub fills the expression in when the job runs, so no check of that name
                    # reports.
                    unnamed = ("has an expression in its name", "give it a plain name")
                where = f"the job {key} in {path}"
                if uses and (unnamed or not shared):
                    # The jobs of a workflow the run does not read report under the calling job's
                    # name, which stands for them all.
                    self.reports(unknown_name(caller, job), where, unread=True)
                    # The filter is not what leaves these out, so a filtered workflow gets it too.
                    if own and pull_requests and not unnamed:
                        self.note_unnamed_matrix(key, path, "calls a workflow")
                    if not (unnamed and pull_requests):
                        continue
                if shared:
                    ref = called.group(2) or self.repo["default_branch"]
                    called_path = f".github/workflows/{called.group(1)}.yml"
                    quoted_ref = urllib.parse.quote(ref, safe="")
                    shown_ref = re.sub(r"^([0-9a-f]{7})(?:[0-9a-f]{33}|[0-9a-f]{57})$", r"\1", ref)
                    source = (
                        f"repos/{DOT_GITHUB_REPOSITORY}/contents/{called_path}?ref={quoted_ref}"
                    )
                    unread = (
                        f"could not read {called_path} from {DOT_GITHUB_REPOSITORY} at "
                        f"{shown_ref}, so the rulesets stay as they are"
                    )
                    try:
                        hub_wf = read_yaml(self.api, source)
                    except (RuntimeError, ValueError) as error:
                        self.error(f"{unread}: {self.redact(str(error))}")
                        return None
                    hub_jobs = hub_wf.get("jobs") if isinstance(hub_wf, dict) else None
                    if not isinstance(hub_jobs, dict) or not hub_jobs:
                        # A shared workflow always holds jobs, so one read as holding none is a
                        # read gone wrong, never a workflow whose checks no job reports.
                        self.error(f"{unread}: it holds no jobs")
                        return None
                    if unnamed:
                        # The shared half of each check's name says which ones no ruleset requires.
                        halves = [
                            str((isinstance(hub_job, dict) and hub_job.get("name")) or hub_key)
                            for hub_key, hub_job in hub_jobs.items()
                            if hub_key in CHECK_JOBS[called.group(1)]
                        ]
                        self.note_unnamed_matrix(key, path, *unnamed, halves)
                        continue
                    if pull_requests:
                        self.callers.add(caller)
                    for hub_key, hub_job in hub_jobs.items():
                        hub_job = hub_job if isinstance(hub_job, dict) else {}
                        hub_name = str(hub_job.get("name") or hub_key)
                        hub_where = f"the job {hub_key} that {where} calls"
                        part = "calls a workflow" if hub_job.get("uses") else "has a matrix"
                        cure = None
                        if hub_job.get("uses"):
                            # A shared job that calls a workflow in turn reports each of its jobs
                            # under both jobs' names, which the run does not read.
                            nested = f"{caller} / {unknown_name(hub_name, hub_job)}"
                            self.reports(nested, hub_where, unread=True)
                            known = None
                        else:
                            # A shared job reports as any job does, after the calling job's name.
                            known = job_contexts(hub_name, hub_job)
                            names = [
                                f"{caller} / {name}"
                                for name in known or [unknown_name(hub_name, hub_job)]
                            ]
                            for name in names:
                                self.reports(name, hub_where)
                            if known and any(EXPRESSION.search(name) for name in known):
                                # As in a calling job's name, GitHub fills it in.
                                known, part = None, "has an expression in its name"
                                cure = "give it a plain name"
                        if not pull_requests or hub_key not in CHECK_JOBS[called.group(1)]:
                            continue
                        if known:
                            checks.update(names)
                            self.shared_jobs.update(known)
                        elif (source, hub_key) not in noted:
                            # It is required under no name, as a job of the repository's own is.
                            noted.add((source, hub_key))
                            self.note_unnamed_matrix(
                                hub_key,
                                f"{called_path} from {DOT_GITHUB_REPOSITORY} at {shown_ref}",
                                part,
                                cure,
                            )
                    continue
                names = job_contexts(caller, job)
                # Where the run cannot name them, the job's name stands for its checks.
                for name in names or [unknown_name(caller, job)]:
                    self.reports(name, where)
                    if pull_requests and not own:
                        self.others.append(name)
                if not pull_requests or filters or not own:
                    continue
                if names is None:
                    self.note_unnamed_matrix(key, path)
                    continue
                # A name that holds a matrix value is the check's whole name once filled in. Any
                # other is lint, test or build, with the matrix's values after it.
                required = [
                    name
                    for name in names
                    if (name if MATRIX_VALUE.search(caller) else caller) in OWN_CHECKS
                ]
                checks.update(required)
                if key in OWN_CHECKS and not required:
                    # A private repository's workflow files and check names are its own.
                    which = (
                        f"the job {key} in {path} reports as {', '.join(dict.fromkeys(names))}"
                        if self.public
                        else "a job whose ID is lint, test or build reports under another name"
                    )
                    # Without its name, the run could not name the checks of some matrices.
                    how = (
                        "name it after its ID, or drop its name"
                        if job_contexts(key, job)
                        else "list its checks in the rulesets by hand, as pull requests name them"
                    )
                    self.note(
                        f"{which}, so the run requires none of its checks: {how} (Branch "
                        "Protection)"
                    )
            self.triggers.append((on, self.reported[before:]))
        return sorted(checks)

    def rulesets(self):
        # A failed read is never taken for a missing ruleset, which the run would create again.
        # Only two answers mean something here, a private repository's 403 for the list and a 404
        # for one ruleset, and any other failure leaves every ruleset as it is.
        status, listed = self.listed_rulesets()
        if status == 403 and not self.public:
            # GitHub Free gives a personal account's private repository no rulesets.
            self.note(
                f"could not read rulesets ({status} {self.redact(message(listed))}); a private "
                "repository needs GitHub Pro for them, and follows Branch Protection without "
                "enforcement, so GitHub deletes Preview or Experimental when a promotion from it "
                "merges: restore the branch from its pull request"
            )
            return
        unread = "could not read rulesets, so they stay as they are"
        if status != 200 or not isinstance(listed, list):
            self.error(f"{unread}: {status} {self.redact(message(listed))}")
            return
        existing = {}
        for item in listed:
            status, full = self.api.get(f"{self.path}/rulesets/{item['id']}")
            if status == 200:
                existing[full["name"]] = full
            elif status != 404:  # a 404 is one deleted since the list, so missing
                # A private repository's own rulesets are its own, so its error names none.
                which = f"'{item.get('name')}'" if self.public else "one of them"
                self.error(f"{unread}: {status} {self.redact(message(full))} for {which}")
                return
        # GitHub lists a branch a ruleset covers as protected too, so ask each one for its classic
        # protection, which answers 404 where only rulesets hold it. Nothing is written from these
        # reads, so one that fails is a note, never taken for no classic protection.
        status, protected = self.api.get(f"{self.path}/branches?protected=true&per_page=100")
        if status != 200 or not isinstance(protected, list):
            self.note(
                f"could not check for classic branch protection ({status} "
                f"{self.redact(message(protected))})"
            )
            protected = []
        classic, unchecked, answer = [], [], None
        for branch in protected:
            quoted = urllib.parse.quote(branch["name"], safe="")
            held, data = self.api.get(f"{self.path}/branches/{quoted}/protection")
            if held == 200:
                classic.append(branch["name"])
            elif held != 404:
                unchecked.append(branch["name"])
                answer = answer or f"{held} {self.redact(message(data))}"
        if classic:
            self.note(
                "classic branch protection still holds "
                + self.named(classic, "branch", "branches")
                + ": once an apply has made the rulesets, move any demand of the repository's own "
                "into them and delete it on each branch they hold, and convert it to a ruleset "
                "only on another branch (Branch Protection)"
            )
        if unchecked:
            self.note(
                f"could not check {self.named(unchecked, 'branch', 'branches')} for classic branch "
                f"protection ({answer})"
            )
        maintainers = self.maintainers()
        if maintainers is None:
            return  # an error says the maintainers could not be counted
        checks = self.required_checks()
        if checks is None:
            return  # an error names the workflow that could not be read
        ours = {want["name"] for want in desired_rulesets([], 1, False)}
        if not checks and not any(
            rule["type"] == "required_status_checks"
            for name in ours & existing.keys()
            for rule in existing[name].get("rules", [])
        ):
            self.note(
                "no workflow on the default branch reports a required check, so the rulesets leave "
                "the status checks rule out"
            )
        codeql = self.public and self.codeql_languages()
        if codeql is None:
            return  # an error says CodeQL default setup could not be read
        archiving = self.repo["default_branch"] == "Archived"
        signatures_noted = unnamed_noted = False
        waits = set()
        branch_rulesets = [r for r in existing.values() if r.get("target") == "branch"]
        if checks and self.others and not self.judged:
            others = [check_pattern(name) for name in self.others]
            held = [c for ruleset in branch_rulesets for c in contexts(ruleset)]
            if not any(pattern.fullmatch(c) for pattern in others for c in held):
                names = sorted({EXPRESSION.sub("…", name) for name in self.others})
                self.note(
                    "the rulesets require no check of the repository's own, such as "
                    f"{self.named(names, 'check it reports', 'checks it reports')}: name a job "
                    "that runs on every pull request lint, test or build, or add its check to the "
                    "rulesets by hand (Branch Protection)"
                )
        desired = desired_rulesets(checks, maintainers, codeql)
        # The run knows its rulesets by name and by the branches or tags they name. GitHub applies
        # every active ruleset of a branch at once, so one the run did not make can still block a
        # branch the run's own hold. It stays, and a note says so on each run.
        ours = {want["name"] for want in desired}
        default = f"refs/heads/{self.repo['default_branch']}"
        guards = {want["name"]: named_refs(want, default) for want in desired}
        taken = {
            name
            for name, refs in guards.items()
            if name in existing and not named_refs(existing[name], default) & refs
        }
        held = {r for refs in guards.values() for r in refs if r.startswith("refs/heads/")}
        for name in sorted((existing.keys() - ours) | taken):
            other = existing[name]
            # One that holds only other branches, such as gh-pages or release/*, is no concern of
            # the run's.
            active = (other.get("target"), other.get("enforcement")) == ("branch", "active")
            beside = active and holds(other, held, default)
            if not beside and name not in taken:
                continue
            # A private repository's own rulesets are its own, so its note names none but one that
            # holds one of the run's names.
            which = f"ruleset '{name}'" if self.public or name in taken else "a ruleset of its own"
            said = []
            stale = stale_checks(other, self.reported) if beside else []
            if stale:
                said.append(
                    f"requires {self.named(stale, 'check', 'checks')}, which no workflow on the "
                    "default branch reports, so a pull request waits on it"
                )
            # One line gives one cure, so a ruleset under one of the run's names gets this alone.
            if name in taken:
                said.append(
                    "names none of the branches or tags the run's own of that name does, so the "
                    "run leaves it and makes none: rename it"
                    + (", or delete it where the run's would replace it" if beside else "")
                    + ", then run again"
                )
            else:
                said.append(
                    "applies beside the run's own on each branch both hold, the stricter rule "
                    "winning: delete it where the run's replace it"
                )
            self.note(f"{which} {', and '.join(said)}")
        for want in desired:
            have = existing.get(want["name"])
            if want["name"] in taken:
                continue  # the repository's own, under the run's name, as a note says
            if archiving and want["name"] in ARCHIVE_DISABLED:
                # Branch Protection's archive steps disable these before the default moves.
                if have is not None and have.get("enforcement") != "active":
                    self.note(
                        f"ruleset '{want['name']}' stays disabled while Archived is the default "
                        "branch"
                    )
                    continue
                if have is None:
                    continue
            if have is None:
                if not signatures_noted and any(
                    r["type"] == "required_signatures" for r in want["rules"]
                ):
                    signatures_noted = True
                    self.note(
                        "the new rulesets require signed commits: check that every bot opening "
                        "pull requests here makes Verified commits (Branch Protection)"
                    )
                if self.change(
                    f"create ruleset '{want['name']}'",
                    "POST",
                    f"{self.path}/rulesets",
                    want,
                ):
                    self.set_in(want["name"], {**want, "rules": []}, want, new=True)
                continue
            # An apply removes each check the run could have set that no job reports any more,
            # once it can name every check a job reports. No job that runs reports a name with
            # an expression as written, so one goes all the same.
            drop = removable_checks(have, self.reported, self.callers, self.shared_jobs)
            raw = [name for name in drop if "${{" in name]
            if drop != raw and not self.names_known:
                if not unnamed_noted:
                    unnamed_noted = True
                    # A private repository's workflow files and jobs are its own.
                    which = self.unnamed if self.public else "a job"
                    self.note(
                        f"{which} reports a check under a name the run cannot work out, so an "
                        f"apply removes none of the {'other ' if raw else ''}checks no job "
                        "reports: remove each by hand only where nothing else, such as another "
                        "app, reports it"
                    )
                drop = raw
            kept = without_checks(have, drop)
            merged = merge_ruleset(kept, want, keep_reviews=self.reviews_unknown)
            removed = sorted(
                {r["type"] for r in kept.get("rules", [])} - {r["type"] for r in merged["rules"]}
            )
            if want["name"] == "Integration" and "code_scanning" in removed:
                # Integration loses code scanning only where it is the run's own rule, for CodeQL
                # alone, and CodeQL analyses no pull request, as in any private repository.
                removed.remove("code_scanning")
                self.note(
                    "ruleset 'Integration' held code_scanning for CodeQL, which analyses none of "
                    "the repository's pull requests, so the run removes it"
                )
            if removed:
                self.note(
                    f"ruleset '{want['name']}' held {', '.join(removed)}, which Branch Protection "
                    "rules out, so the run removes it"
                )
            stale = stale_checks(kept, self.reported)
            if stale:
                self.note(
                    f"ruleset '{want['name']}' requires {self.named(stale, 'check', 'checks')}, "
                    "which no workflow on the default branch reports, so a pull request from "
                    "the default branch waits on it: after a rename, swap the name in each ruleset "
                    "right before the pull request that brings the rename into its branch merges, "
                    "and remove it only where its job is gone and no other app reports it (Branch "
                    "Protection)"
                )
            steady = [
                pattern
                for on, patterns in self.triggers
                if runs_on_all(on, guards[want["name"]])
                for pattern in patterns
            ]
            waits.update(c for c in stale_checks(kept, steady) if c not in stale)
            extra = sorted(
                {r["type"] for r in merged["rules"]}
                - {r["type"] for r in want["rules"]}
                - {"required_status_checks"}
            )
            if extra:
                self.note(
                    f"ruleset '{want['name']}' also holds {', '.join(extra)}, which the repository "
                    "added and the run keeps"
                )
            if normalize(have) != normalize(merged):
                updated = self.change(
                    f"update ruleset '{want['name']}'",
                    "PUT",
                    f"{self.path}/rulesets/{have['id']}",
                    merged,
                )
                if updated:
                    self.set_in(want["name"], kept, merged)
                if updated and drop:
                    # The update removes them, so a line names them, or counts a private
                    # repository's, which are its own.
                    self.changes.append(
                        f"{'Did' if APPLY else 'Would'} remove "
                        f"{self.named(drop, 'check', 'checks')} from ruleset '{want['name']}', "
                        "since no job on the default branch reports "
                        + ("it" if len(drop) == 1 else "them")
                        + " in a run that counts for a pull request"
                    )
        if waits:
            self.note(
                f"the rulesets require {self.named(sorted(waits), 'check', 'checks')}, which some "
                "pull requests never get, since each workflow that reports it filters its trigger: "
                "run it on every pull request, or take the check out of each ruleset"
            )

    def set_in(self, name, have, merged, new=False):
        """Add a line for what a write sets in the ruleset NAME, a phrase for each part normalize()
        compares: only the checks of a NEW ruleset, whose other parts Branch Protection gives. A
        private repository's checks and branches are its own, so its line counts them. A rule or
        check the write removes has a line of its own."""
        old, now = normalize(have), normalize(merged)
        said = [
            f"{part} {b}, not {a}"
            for part, a, b in zip(("target", "enforcement"), old, now, strict=False)
            if a != b
        ]
        ref = ("tag", "tags") if merged["target"] == "tag" else ("branch", "branches")
        for part, a, b in zip(("targets", "excludes"), old[2:], now[2:], strict=False):
            for sign, refs in (("no longer ", set(a) - set(b)), ("also ", set(b) - set(a))):
                if refs:
                    said.append(f"{sign}{part} {self.named(sorted(refs), *ref)}")
        if more := set(now[4]) - set(old[4]):
            said.append(f"adds {len(more)} to the bypass list")
        if less := set(old[4]) - set(now[4]):
            said.append(f"takes {len(less)} off the bypass list")
        held, wanted = ({k: json.loads(v) for k, v in rules} for rules in (old[5], now[5]))
        for kind, params in wanted.items():
            was = held.get(kind) or {}
            checks, had = (dict(p.pop("required_status_checks", [])) for p in (params, was))
            if added := [c for c in checks if c not in had]:
                said.append(f"requires {self.named(added, 'check', 'checks')}")
            if tied := [c for c in checks if c in had and checks[c] != had[c]]:
                said.append(f"takes {self.named(tied, 'check', 'checks')} from GitHub Actions only")
            if kind in held:
                said += [
                    f"{k} {json.dumps(v)}, not {json.dumps(was.get(k))}"
                    for k, v in params.items()
                    if was.get(k) != v
                ]
            elif not new:
                said.append(f"adds {kind}")
        if said:
            did = "Did" if APPLY else "Would"
            self.changes.append(f"{did} set in ruleset '{name}': {'; '.join(said)}")

    def release_key(self):
        """Give the repository the release key, in an environment that only runs on Preview and
        Release may use. The key goes in last, and only once nothing else can read it."""
        if not self.key_saved or self.repo["name"] in SIGNED_BY_HAND:
            return
        path = f"{self.path}/environments/{RELEASE_ENVIRONMENT}"
        if not self.release_environment(RELEASE_ENVIRONMENT, "no key was copied"):
            return
        status, copy = self.api.get(f"{path}/secrets/{RELEASE_KEY_NAME}")
        if status not in (200, 404):
            self.error(
                f"could not read whether the {RELEASE_ENVIRONMENT} environment holds the release "
                f"key, so it was not copied: {status} {self.redact(message(copy))}"
            )
            return
        # GitHub never gives a secret back, so its date says whether it is the key saved last.
        if status == 200 and copy["updated_at"] >= self.key_saved:
            return
        what = "replace the release key with the one saved since" if status == 200 else ""
        what = what or f"copy the release key into the {RELEASE_ENVIRONMENT} environment"
        if APPLY:
            self.api.set_secret(
                self.repo["full_name"], RELEASE_ENVIRONMENT, RELEASE_KEY_NAME, RELEASE_KEY
            )
        self.changes.append(f"{'Did' if APPLY else 'Would'} {what}")

    def major_approval(self):
        """Have the owner approve each major version, in an environment whose runs wait for it.
        GitHub gives a personal account's private repository no such approval."""
        if self.repo["private"] or self.repo["name"] in SIGNED_BY_HAND:
            return
        self.release_environment(MAJOR_ENVIRONMENT, "it stays as it is", self.repo["owner"]["id"])

    def release_environment(self, name, lost, reviewer=None):
        """Hold the environment of this name to RELEASE_BRANCHES, and with a REVIEWER to an
        approval, theirs where it names nobody else. Says whether it is, or would be once applied.
        LOST is what an environment nobody could read leaves undone."""
        path = f"{self.path}/environments/{name}"
        status, found = self.api.get(path)
        unread = f"could not read the {name} environment, so {lost}"
        if status not in (200, 404):
            self.error(f"{unread}: {status} {self.redact(message(found))}")
            return False
        found = found if status == 200 else {}
        policy = {"protected_branches": False, "custom_branch_policies": True}
        rules = found.get("protection_rules") or []
        allowed, limited = [], found.get("deployment_branch_policy") == policy
        unasked = reviewer and not any(rule["type"] == "required_reviewers" for rule in rules)
        if limited:
            status, answer = self.api.get(f"{path}/deployment-branch-policies?per_page=100")
            if status != 200:
                self.error(f"{unread}: {status} {self.redact(message(answer))}")
                return False
            allowed = answer["branch_policies"]
        if unasked or not limited:
            # The call sets every protection, so it repeats those the environment has.
            body = {"deployment_branch_policy": policy}
            if unasked:
                body["reviewers"] = [{"type": "User", "id": reviewer}]
            for rule in rules:
                if rule["type"] == "wait_timer":
                    body["wait_timer"] = rule["wait_timer"]
                elif rule["type"] == "required_reviewers":
                    body["prevent_self_review"] = bool(rule.get("prevent_self_review"))
                    body["reviewers"] = [
                        {"type": r["type"], "id": r["reviewer"]["id"]} for r in rule["reviewers"]
                    ]
            what = (
                f"have {OWNER} approve each run that uses the {name} environment"
                if limited
                else f"{'limit' if found else 'create'} the {name} environment, for runs on named "
                f"branches alone{f', which {OWNER} approves' if unasked else ''}"
            )
            if not self.change(what, "PUT", path, body):
                return False
        limited, named = True, set()
        for rule in allowed:
            if rule.get("type", "branch") == "branch" and rule["name"] in RELEASE_BRANCHES:
                named.add(rule["name"])
                continue
            what = self.named([rule["name"]], "branch or tag", "")
            limited &= self.change(
                f"keep {what} out of the {name} environment",
                "DELETE",
                f"{path}/deployment-branch-policies/{rule['id']}",
            )
        for branch in RELEASE_BRANCHES:
            if branch not in named:
                limited &= self.change(
                    f"let runs on {branch} use the {name} environment",
                    "POST",
                    f"{path}/deployment-branch-policies",
                    {"name": branch, "type": "branch"},
                )
        return limited

    def remove_rulesets(self):
        """Delete the rulesets the run creates, by name, and leave a repository's own ones, with a
        note on one that has such a name but guards only other branches. Release tags stays, so
        set_up_before() still finds it."""
        status, listed = self.api.get(f"{self.path}/rulesets?includes_parents=false&per_page=100")
        if status != 200:
            self.error(f"could not read rulesets: {status} {self.redact(message(listed))}")
            return
        default = f"refs/heads/{self.repo['default_branch']}"
        ours = {
            want["name"]: named_refs(want, default)
            for want in desired_rulesets([], 1, False)
            if want["name"] != SET_UP_MARKER
        }
        for item in listed:
            if item.get("name") in ours:
                status, full = self.api.get(f"{self.path}/rulesets/{item['id']}")
                if status not in (200, 404):
                    # Whether it is the run's own is unknown, so it stays.
                    self.error(
                        f"could not read ruleset '{item['name']}', so it stays: {status} "
                        f"{self.redact(message(full))}"
                    )
                if status != 200:
                    continue  # deleted since the list, where the answer is a 404
                if not named_refs(full, default) & ours[item["name"]]:
                    self.note(
                        f"ruleset '{item['name']}' names none of the branches or tags the run's "
                        "own of that name does, so a removal leaves it: delete it by hand if "
                        "nothing needs it"
                    )
                    continue
                self.change(
                    f"delete ruleset '{item['name']}'",
                    "DELETE",
                    f"{self.path}/rulesets/{item['id']}",
                )

    def codeql_languages(self):
        """Whether CodeQL analyses each pull request: a CodeQL workflow that runs on pull
        requests, or default setup once it has found a language. None when default setup cannot be
        read, which an error says."""
        advanced = self.advanced_codeql()
        for path, wf in self.default_branch_workflows():
            if path in advanced:
                on = wf.get("on", wf.get(True))
                if "pull_request" in (on if isinstance(on, (list, dict)) else [on]):
                    return True
        status, setup = self.api.get(f"{self.path}/code-scanning/default-setup")
        if status != 200:
            # Only a public repository asks, and there GitHub always gives default setup, so any
            # other answer leaves it unknown whether the integration ruleset should require code
            # scanning.
            self.error(
                "could not read CodeQL default setup, so the rulesets stay as they are: "
                f"{status} {self.redact(message(setup))}"
            )
            return None
        if setup.get("state") == "configured" and setup.get("languages"):
            return True
        if not advanced:
            # Default setup finds the languages in its first analysis, after this run, so only a
            # later run can add the rule.
            self.note(
                "CodeQL default setup has found no language yet, so Integration leaves out code "
                "scanning: start another run once CodeQL's first analysis has finished (Branch "
                "Protection)"
            )
        return False

    def run(self):
        # Actions comes before security, since CodeQL default setup needs Actions on.
        for area in (
            self.features_and_merging,
            self.actions,
            self.security,
            self.labels,
            self.rulesets,
            self.release_key,
            self.major_approval,
        ):
            try:
                area()
            except Exception as error:  # one area failing never stops the rest
                self.error(f"{area.__name__}: {self.redact(str(error))}")


def runs_on_all(on, refs):
    """Whether the trigger ON has an event whose runs report on every pull request into REFS, the
    branches a ruleset holds: one GitHub counts that names no branches, tags or paths, and no types
    that leave out a new pull request or a push to one. A pull request event may name branches, the
    ones pull requests go into, where they take in all of REFS."""
    for event in on if isinstance(on, (list, dict)) else [on]:
        if not isinstance(event, str) or event not in COUNTED_EVENTS:
            continue
        trigger = on.get(event) if isinstance(on, dict) else None
        trigger = trigger if isinstance(trigger, dict) else {}
        into = event in ("pull_request", "pull_request_target")
        if event.startswith("pull_request") and leaves_out_types(trigger):
            continue
        keys = (part + end for part in ("branches", "tags", "paths") for end in ("", "-ignore"))
        filters = [key for key in keys if key in trigger]
        if not filters or (
            into and filters == ["branches"] and takes_in(trigger["branches"], refs)
        ):
            return True
    return False


def takes_in(branches, refs):
    """Whether a trigger's BRANCHES, one or a list, take in each of REFS, by name or by a pattern of
    asterisks. A list that leaves some out with ! counts as taking in none."""
    names = [str(b) for b in (branches if isinstance(branches, list) else [branches])]
    if any(name.startswith("!") for name in names):
        return False
    patterns = [
        re.compile(re.escape(name).replace(r"\*\*", ".*").replace(r"\*", "[^/]*")) for name in names
    ]
    return all(any(p.fullmatch(r.removeprefix("refs/heads/")) for p in patterns) for r in refs)


def leaves_out_types(trigger):
    """Whether the types TRIGGER names, one or a list, leave out a new pull request or a push to
    one, as any one alone does. With no types, GitHub runs the workflow on both."""
    types = trigger.get("types") if isinstance(trigger, dict) else None
    return bool(types) and not {"opened", "synchronize"} <= set(types)


# A call to a workflow of the .github repository, by its owner or by local path.
SHARED_CALL = re.compile(
    rf"(?:{re.escape(OWNER)}/\.github/|\./)\.github/workflows/([\w.-]+)\.ya?ml(?:@(\S+))?$", re.I
)

# An expression in a check's name, which GitHub fills in when the job runs.
EXPRESSION = re.compile(r"\$\{\{.*?\}\}")

# A matrix value in a job's name, which GitHub fills in for each combination of the matrix.
MATRIX_VALUE = re.compile(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}")


def jobs_of(workflow):
    """The jobs of WORKFLOW."""
    return [job for job in (workflow.get("jobs") or {}).values() if isinstance(job, dict)]


def uses_of(holder):
    """What a job, or a composite action's runs:, uses: the workflow it calls, or its steps'
    actions."""
    steps = [s for s in holder.get("steps") or [] if isinstance(s, dict)]
    return [str(u["uses"]) for u in (holder, *steps) if u.get("uses")]


def matrix_of(job):
    """The job's matrix, or None where it has none."""
    strategy = job.get("strategy")
    return strategy.get("matrix") if isinstance(strategy, dict) else strategy


def job_contexts(name, job):
    """The names a job reports its checks under, or None where the run cannot work them out. A job
    with a matrix reports once for each combination of it: under its name with each matrix value
    it holds filled in, or, where it holds none, under its name with the combination's values after
    it in brackets, as 'test (3.12, ubuntu-24.04)'. GitHub does not say which values it writes
    there for an include entry, so such a name is unknown where the matrix has include entries."""
    matrix = matrix_of(job)
    if not matrix:
        return [name]
    found = combinations(matrix)
    if not found:
        return None
    if not MATRIX_VALUE.search(name):
        if "include" in matrix:
            return None
        return [f"{name} ({', '.join(shown(v) for v in c.values())})" for c in found]
    if any(key not in c for c in found for key in MATRIX_VALUE.findall(name)):
        return None
    return [MATRIX_VALUE.sub(lambda m, c=c: shown(c[m.group(1)]), name) for c in found]


def own_check(key, name):
    """Whether a job whose ID is KEY, reporting under NAME, counts as lint, test or build."""
    return key in OWN_CHECKS or name in OWN_CHECKS or bool(MATRIX_VALUE.fullmatch(name))


def unknown_name(name, job):
    """The name a job's checks report under where the run cannot work them out: a job with a matrix
    reports its values in brackets after a name that holds none of them, which ${{ matrix }} stands
    for."""
    if matrix_of(job) and not MATRIX_VALUE.search(name):
        return name + " (${{ matrix }})"
    return name


def combinations(matrix):
    """The combinations GitHub runs a matrix as, each the values of one job by key, or None where
    the matrix comes from an expression or holds anything but strings, numbers and booleans. Each
    exclude entry drops the combinations of the lists that hold all its values. Each include entry
    then joins every one of those it changes no value of, or stands as a combination of its own
    where it joins none."""
    if not isinstance(matrix, dict):
        return None
    lists = {k: v for k, v in matrix.items() if k not in ("include", "exclude")}
    include, exclude = (matrix.get(k) or [] for k in ("include", "exclude"))
    if not all(isinstance(v, list) and all(map(plain, v)) for v in lists.values()):
        return None
    for entries in (include, exclude):
        if not isinstance(entries, list) or not all(
            isinstance(e, dict) and all(map(plain, e.values())) for e in entries
        ):
            return None
    found = []  # a matrix of include entries alone has no combination of lists to join
    if lists:
        found = [dict(zip(lists, v, strict=True)) for v in itertools.product(*lists.values())]
        found = [c for c in found if not any(c.items() >= e.items() for e in exclude)]
    original = len(found)
    for entry in include:
        joined = [
            c for c in found[:original] if all(c[k] == v for k, v in entry.items() if k in lists)
        ]
        for c in joined:
            c.update(entry)
        if not joined:
            found.append(dict(entry))
    return found


def plain(value):
    """Whether a matrix value is a string, number or boolean, and no expression."""
    return isinstance(value, (str, int, float)) and "${{" not in str(value)


def shown(value):
    """A matrix value as GitHub writes it into a name: a boolean as true or false, and a number to
    15 significant digits, so 3.0 as 3."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return format(value, ".15g")
    return value


def read_yaml(api, path):
    """A YAML file from the contents API, parsed with the runner's yq. A file GitHub does not
    give raises RuntimeError with GitHub's answer, and one yq cannot parse raises ValueError with
    yq's."""
    status, text = api.get(path, accept="application/vnd.github.raw+json")
    if status != 200:
        raise RuntimeError(f"{status} {message(text)}")
    if not isinstance(text, str):
        # The API call decodes a file whose text is JSON, which is YAML too, as yq would parse it.
        return text
    if not shutil.which("yq"):
        raise RuntimeError("yq is missing from the runner, so the workflows cannot be read")
    r = subprocess.run(
        ["yq", "--output-format=json", "."], input=text, capture_output=True, text=True
    )
    if r.returncode:
        # The runner's yq refuses some valid YAML too, such as .inf or an integer beyond 64 bits,
        # and says why on stderr.
        said = " ".join(r.stderr.split())[:300]
        raise ValueError(f"yq exited with {r.returncode}" + (f": {said}" if said else ""))
    return json.loads(r.stdout)  # a ValueError too, where yq gives more than one document


def pull_request_rule(methods, maintainers):
    many = maintainers > 1
    return {
        "type": "pull_request",
        "parameters": {
            "allowed_merge_methods": methods,
            "dismiss_stale_reviews_on_push": True,
            "require_code_owner_review": many,
            "require_last_push_approval": many,
            "required_approving_review_count": 1 if many else 0,
            "required_review_thread_resolution": False,
        },
    }


def checks_rule(checks):
    return {
        "type": "required_status_checks",
        "parameters": {
            # No ruleset requires a branch to be up to date: the required checks judge only what a
            # pull request brings, and each push to a long-lived branch checks the merged result.
            "strict_required_status_checks_policy": False,
            # A branch can be created: its first push has no pull request whose checks could pass.
            "do_not_enforce_on_create": True,
            "required_status_checks": [
                {"context": c, "integration_id": ACTIONS_APP} for c in checks
            ],
        },
    }


def desired_rulesets(checks, maintainers, codeql):
    """Branch Protection's five rulesets for this repository."""

    def branch(name, include, rules, bypass=()):
        return {
            "name": name,
            "target": "branch",
            "enforcement": "active",
            "bypass_actors": list(bypass),
            "conditions": {"ref_name": {"include": include, "exclude": []}},
            "rules": rules,
        }

    def held(methods):
        rules = [pull_request_rule(methods, maintainers)]
        if checks:
            rules.append(checks_rule(checks))
        return rules + [
            {"type": "required_signatures"},
            {"type": "non_fast_forward"},
            {"type": "deletion"},
        ]

    integration = held(["squash", "merge"])
    if codeql:
        integration.insert(
            2,
            {
                "type": "code_scanning",
                "parameters": {
                    "code_scanning_tools": [
                        {
                            "tool": "CodeQL",
                            "security_alerts_threshold": "high_or_higher",
                            "alerts_threshold": "none",
                        }
                    ]
                },
            },
        )
    admin = {
        "actor_id": ADMIN_ROLE,
        "actor_type": "RepositoryRole",
        "bypass_mode": "always",
    }
    return [
        branch(
            "Integration",
            # Every branch topic branches merge into: Experimental takes spikes by pull request too.
            ["~DEFAULT_BRANCH", "refs/heads/Development", "refs/heads/Experimental"],
            integration,
            [admin],
        ),
        branch("Preview", ["refs/heads/Preview"], held(["merge"])),
        branch("Release", ["refs/heads/Release"], held(["merge", "squash"])),
        branch("Experimental", ["refs/heads/Experimental"], [{"type": "deletion"}]),
        {
            "name": "Release tags",
            "target": "tag",
            "enforcement": "active",
            # Only an admin can move or delete a version tag. With release immutability off, that
            # includes a published release's tag, so deleting a release and its tag frees the
            # number to be used again.
            "bypass_actors": [admin],
            "conditions": {"ref_name": {"include": ["refs/tags/v*.*.*"], "exclude": []}},
            "rules": [
                # GitHub saves this rule without its one parameter, which is false by default, so
                # sending it would differ from every saved copy.
                {"type": "update"},
                {"type": "deletion"},
                {"type": "non_fast_forward"},
            ],
        },
    ]


def named_refs(ruleset, default, part="include"):
    """The refs RULESET names, as it writes them, among those it includes or, by PART, excludes. The
    default branch comes as DEFAULT, its ref, by whichever of its two names the ruleset has it."""
    named = ((ruleset.get("conditions") or {}).get("ref_name") or {}).get(part) or []
    return {default if ref == "~DEFAULT_BRANCH" else ref for ref in named}


def holds(ruleset, refs, default):
    """Whether RULESET holds one of the branches REFS, where DEFAULT is the default branch."""

    def matched(ref, part):
        return any(
            pattern == "~ALL"
            # As GitHub's fnmatch reads a pattern: a * stops at a slash, and **/ stands for any
            # number of folders.
            or re.fullmatch(
                re.escape(pattern)
                .replace(r"\*\*/", "(?:.*/)?")
                .replace(r"\*", "[^/]*")
                .replace(r"\?", "[^/]"),
                ref,
            )
            for pattern in named_refs(ruleset, default, part)
        )

    return any(matched(ref, "include") and not matched(ref, "exclude") for ref in refs)


def merge_ruleset(have, want, keep_reviews=False):
    """The wanted ruleset, keeping what the repository added: extra required checks, a higher
    approval count where approvals are required, and rules Branch Protection does not rule out.
    A code scanning rule for CodeQL alone is the run's own, so it goes where the wanted ruleset
    has none. With KEEP_REVIEWS, where the maintainers could not be counted, the pull request rule
    keeps the review settings the count decides as they are."""
    merged = json.loads(json.dumps(want))
    have_rules = {r["type"]: r for r in have.get("rules", [])}
    rules = []
    for rule in merged["rules"]:
        old = have_rules.get(rule["type"])
        if rule["type"] == "required_status_checks" and old:
            names = {c["context"] for c in rule["parameters"]["required_status_checks"]}
            for c in old["parameters"].get("required_status_checks", []):
                if c["context"] not in names:
                    rule["parameters"]["required_status_checks"].append(c)
        if rule["type"] == "pull_request" and old and keep_reviews:
            kept = old.get("parameters") or {}
            for key in (
                "required_approving_review_count",
                "require_code_owner_review",
                "require_last_push_approval",
            ):
                if key in kept:
                    rule["parameters"][key] = kept[key]
        elif rule["type"] == "pull_request" and old:
            count = (old.get("parameters") or {}).get("required_approving_review_count") or 0
            if (
                rule["parameters"]["required_approving_review_count"]
                and count > rule["parameters"]["required_approving_review_count"]
            ):
                rule["parameters"]["required_approving_review_count"] = count
        rules.append(rule)
    wanted_types = {r["type"] for r in rules}
    ruled_out = RULED_OUT.get(want["name"], set())
    rules += [
        r
        for r in have.get("rules", [])
        if r["type"] not in wanted_types
        and ruled_out is not None
        and r["type"] not in ruled_out
        and not codeql_alone(r)
    ]
    merged["rules"] = rules
    return merged


def contexts(ruleset):
    """The checks RULESET requires."""
    for rule in ruleset.get("rules", []):
        if rule["type"] == "required_status_checks":
            return [c["context"] for c in rule["parameters"].get("required_status_checks", [])]
    return []


def check_pattern(name):
    """A pattern for the check NAME, in which each expression GitHub fills in matches anything."""
    return re.compile(".*".join(map(re.escape, EXPRESSION.split(name))))


def stale_checks(have, reported):
    """The checks the ruleset HAVE requires that no job reports: those that match none of the
    REPORTED patterns, and any that holds an expression as written, which no job that runs
    reports. One it takes from another app is never among them, since the run cannot see whether
    that app reports it."""
    for rule in have.get("rules", []):
        if rule["type"] == "required_status_checks":
            return sorted(
                c["context"]
                for c in rule["parameters"].get("required_status_checks", [])
                if c.get("integration_id") in (None, ACTIONS_APP)
                and (
                    "${{" in c["context"]
                    or not any(pattern.fullmatch(c["context"]) for pattern in reported)
                )
            )
    return []


# A name the run gives a repository's own check: lint, test or build, alone or with a matrix's
# values in brackets after it.
OWN_CHECK = re.compile(rf"(?:{'|'.join(sorted(OWN_CHECKS))})(?: \(.*\))?")


def removable_checks(have, reported, callers, shared_jobs):
    """The checks the ruleset HAVE requires that no job reports and the run could have set, which
    an apply removes. Each comes from GitHub Actions, under a name the run gives: lint, test or
    build, alone or with a matrix's values after it, '<calling job> / <job>' where CALLERS holds
    the calling job, which still calls a shared workflow, or SHARED_JOBS holds the job, one a
    ruleset requires from a shared workflow, or a name with an expression as written, which an
    earlier run took from a workflow. Any other check no job reports stays."""
    stale, found = set(stale_checks(have, reported)), set()
    for rule in have.get("rules", []):
        if rule["type"] != "required_status_checks":
            continue
        for c in rule["parameters"].get("required_status_checks", []):
            name = c["context"]
            if name not in stale or c.get("integration_id") != ACTIONS_APP:
                continue
            if (
                "${{" in name
                or OWN_CHECK.fullmatch(name)
                or any(name.startswith(f"{caller} / ") for caller in callers)
                or any(name.endswith(f" / {job}") for job in shared_jobs)
            ):
                found.add(name)
    return sorted(found)


def without_checks(ruleset, drop):
    """RULESET without the required checks from GitHub Actions that DROP names, and without its
    status checks rule where that then requires none."""
    if not drop:
        return ruleset
    ruleset = json.loads(json.dumps(ruleset))
    rules = []
    for rule in ruleset.get("rules", []):
        if rule["type"] == "required_status_checks":
            parameters = rule["parameters"]
            parameters["required_status_checks"] = [
                c
                for c in parameters.get("required_status_checks", [])
                if c["context"] not in drop or c.get("integration_id") != ACTIONS_APP
            ]
            if not parameters["required_status_checks"]:
                continue
        rules.append(rule)
    ruleset["rules"] = rules
    return ruleset


def codeql_alone(rule):
    """Whether RULE is code scanning by CodeQL alone, as the run sets it where CodeQL analyses
    each pull request."""
    tools = (rule.get("parameters") or {}).get("code_scanning_tools") or []
    return rule["type"] == "code_scanning" and [t.get("tool") for t in tools] == ["CodeQL"]


def normalize(ruleset):
    """The parts of a ruleset this script sets, in a stable order, for comparing."""

    def rule(r):
        params = dict(r.get("parameters") or {})
        if r["type"] == "required_status_checks":
            params["required_status_checks"] = sorted(
                (c["context"], c.get("integration_id"))
                for c in params.get("required_status_checks", [])
            )
        if r["type"] == "pull_request":
            params["allowed_merge_methods"] = sorted(params.get("allowed_merge_methods") or [])
            params = {
                k: params.get(k)
                for k in (
                    "allowed_merge_methods",
                    "dismiss_stale_reviews_on_push",
                    "require_code_owner_review",
                    "require_last_push_approval",
                    "required_approving_review_count",
                    "required_review_thread_resolution",
                )
            }
        return r["type"], json.dumps(params, sort_keys=True)

    ref = (ruleset.get("conditions") or {}).get("ref_name") or {}
    return (
        ruleset.get("target"),
        ruleset.get("enforcement"),
        sorted(ref.get("include") or []),
        sorted(ref.get("exclude") or []),
        sorted(
            (a.get("actor_id"), a.get("actor_type"), a.get("bypass_mode"))
            for a in ruleset.get("bypass_actors") or []
        ),
        sorted(rule(r) for r in ruleset.get("rules", [])),
    )


def release_key_saved(api):
    """When the release key was saved in this repository, or None where it holds none. A ValueError
    says why the run cannot copy the one it holds."""
    if not RELEASE_KEY:
        return None
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "key")
        with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "w", encoding="utf-8") as file:
            file.write(RELEASE_KEY + "\n")
        # With an empty passphrase given, a key that has one fails rather than asks for it.
        r = subprocess.run(
            ["ssh-keygen", "-y", "-P", "", "-f", path], capture_output=True, text=True
        )
    if r.returncode:
        raise ValueError(f"{RELEASE_KEY_NAME} is no private SSH key, or it has a passphrase")
    status, keys = api.get(f"users/{OWNER}/ssh_signing_keys?per_page=100")
    if status != 200:
        raise ValueError(f"could not read the account's signing keys: {status} {message(keys)}")
    if r.stdout.split()[:2] not in [key["key"].split()[:2] for key in keys]:
        raise ValueError(
            f"{RELEASE_KEY_NAME} is not one of the account's signing keys, so GitHub would not "
            "verify a tag it signs"
        )
    status, saved = api.get(
        f"repos/{DOT_GITHUB_REPOSITORY}/environments/repository-settings/secrets/{RELEASE_KEY_NAME}"
    )
    if status != 200:
        raise ValueError(f"could not read when it was saved: {status} {message(saved)}")
    return saved["updated_at"]


def main():
    if not os.environ.get("GH_TOKEN"):
        sys.exit(
            "::error title=Repository settings::The repository-settings environment holds no "
            "REPOSITORY_SETTINGS_TOKEN, so nothing can be read or changed."
        )
    api = Api()
    try:
        listed = api.pages("user/repos?affiliation=owner&visibility=all&sort=full_name")
    except RuntimeError as error:
        # Only a 401 is the token's own fault. Any other answer, or none, can pass on the next run.
        what = (
            "The token expired or was revoked: replace REPOSITORY_SETTINGS_TOKEN."
            if "failed with 401" in str(error)
            else "Run it again."
        )
        lost = (
            f"Could not list the account's repositories: {error}. {what} Nothing was read or "
            "changed."
        )
        with open(SUMMARY, "a", encoding="utf-8") as out:
            out.write(f"## Repository settings\n\n❌ {html.escape(lost, quote=False)}\n")
        sys.exit(f"::error title=Repository settings::{lost}".replace("%", "%25"))
    repos = [r for r in listed if r["owner"]["login"].lower() == OWNER.lower()]
    # Mask each private repository's full name before anything else is printed. Its name alone is
    # left unmasked: the runner would hide it inside every word that holds it, all through the log,
    # and the gaps would show it. Repository.redact keeps it out of the notes and errors instead.
    private_number = {}
    for repo in sorted((r for r in repos if r["private"]), key=lambda r: r["id"]):
        private_number[repo["id"]] = len(private_number) + 1
        print(f"::add-mask::{repo['full_name']}")

    def label(repo):
        return (
            f"private repository {private_number[repo['id']]}"
            if repo["private"]
            else repo["full_name"]
        )

    total = len(repos)
    if REPOSITORIES:
        wanted = {entry.lower() for entry in REPOSITORIES}
        # A private repository is named by its number, which keeps its name off the public log. One
        # named by its own name stops the run, and the error gives only its number.
        by_name = [
            label(r)
            for r in sorted(repos, key=lambda r: r["id"])
            if r["private"] and wanted & {r["full_name"].lower(), r["name"].lower()}
        ]
        if by_name:
            which = ", ".join(by_name)
            sys.exit(
                f"::error title=Repository settings::The repositories input names {which} by "
                "name, and the public log must never show a private repository's name. Write "
                f"{which} instead. Nothing was read or changed."
            )

        def names(repo):
            return {r.lower() for r in (repo["full_name"], repo["name"], label(repo))}

        # An entry that matches nothing is named by its place in the list: it can hold a private
        # repository's name, misspelled or run together with another.
        known = set().union(set(), *(names(r) for r in repos))
        unknown = [str(n) for n, e in enumerate(REPOSITORIES, 1) if e.lower() not in known]
        if unknown:
            sys.exit(
                "::error title=Repository settings::The repositories input names "
                f"{'entry' if len(unknown) == 1 else 'entries'} {', '.join(unknown)} of its list, "
                "which no repository of the account matches. Nothing was read or changed."
            )
        repos = [r for r in repos if names(r) & wanted]

    out = open(SUMMARY, "a", encoding="utf-8")
    mode = "Applied" if APPLY else "Dry run: nothing was changed"
    out.write(f"## Repository settings\n\n{mode}.\n\n")
    if REMOVE_RULESETS:
        out.write(
            f"Removing the rulesets this workflow creates, except {SET_UP_MARKER}, which shows the "
            "next run that the repository was set up: no other setting is read or changed.\n\n"
            "Without them, GitHub deletes Preview or Experimental when a promotion from it merges: "
            "first apply the settings again or turn off its automatic deletion, or restore the "
            "branch from its pull request.\n\n"
        )
    if REPOSITORIES:
        out.write(f"Only the repositories the run named: {len(repos)} of {total}.\n\n")
    failed = False
    if not REMOVE_RULESETS:
        try:
            Repository.key_saved = release_key_saved(api)
            if not Repository.key_saved:
                out.write(
                    f"No release key to copy: repository-settings holds no {RELEASE_KEY_NAME}.\n\n"
                )
        except (ValueError, RuntimeError) as error:
            failed = True
            lost = f"The release key was copied nowhere: {error}."
            out.write(f"❌ {html.escape(lost, quote=False)}\n\n")
            print(f"::error title=Repository settings::{lost}")
    for repo in repos:
        name = label(repo)
        if repo["archived"] or repo["fork"]:
            why = (
                "archived, so read-only"
                if repo["archived"]
                else "a fork, which keeps its own project's settings"
            )
            out.write(f"### {name}\n\nSkipped: {why}.\n\n")
            continue
        # The list omits settings only a single repository's answer carries, such as the merge
        # messages.
        try:
            status, full = api.get(f"repos/{repo['full_name']}")
        except RuntimeError as error:  # one repository failing never stops the rest
            status, full = 0, str(error)
        if status != 200:
            failed = True
            why = full if status == 0 else f"{status} {message(full)}"
            lost = f"could not read it ({Repository(api, repo, name).redact(why)})"
            out.write(f"### {name}\n\n- ❌ {html.escape(lost, quote=False)}\n\n")
            print(f"::error title=Repository settings::{name}: {lost}")
            continue
        run = Repository(api, full, name)
        if REMOVE_RULESETS:
            try:
                run.remove_rulesets()
            except Exception as error:  # one repository failing never stops the rest
                run.error(f"remove_rulesets: {run.redact(str(error))}")
        else:
            run.run()
        out.write(f"### {name}\n\n")
        for line in run.changes:
            out.write(f"- {line}\n")
        # A note or an error can hold GitHub's own words, such as an HTML error page, which Markdown
        # would render.
        for line in run.notes:
            out.write(f"- ⚠️ {html.escape(line, quote=False)}\n")
            print(f"::warning title=Repository settings::{name}: {line}")
        for line in run.errors:
            out.write(f"- ❌ {html.escape(line, quote=False)}\n")
            print(f"::error title=Repository settings::{name}: {line}")
        if not (run.changes or run.notes or run.errors):
            out.write(
                "- Holds none of these rulesets.\n" if REMOVE_RULESETS else "- Already in line.\n"
            )
        out.write("\n")
        failed = failed or bool(run.errors)
    if REMOVE_RULESETS:
        out.close()
        sys.exit(1 if failed else 0)
    out.write(
        "### Set by hand\n\nThe run leaves these to the owner: most have no API, and the default "
        "branch moves only when the repository's phase does:\n\n"
    )
    for line in BY_HAND:
        out.write(f"- {line}\n")
    out.close()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
