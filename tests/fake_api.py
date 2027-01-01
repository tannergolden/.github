"""A fake GitHub API for the settings script's tests, so they run with no network and no token.

The script reads its settings from the environment, and its repositories input from an event file,
when it is imported, so each test loads a fresh copy of it with the environment and event it needs,
then puts the environment back.
"""

import base64
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import urllib.parse
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "repository-settings.py"
OWNER = "tannergolden"
DOT_GITHUB = f"{OWNER}/.github"
# The default branch of every repository here, as repo() gives it.
DEFAULT_BRANCH = "Development"


def load(apply=False, repositories="", remove=False, key=""):
    """A fresh copy of the script, imported with this run's inputs. The repositories input comes in
    an event file, as a run started by hand gets it."""
    with tempfile.TemporaryDirectory() as folder:
        event = os.path.join(folder, "event.json")
        with open(event, "w", encoding="utf-8") as f:
            json.dump({"inputs": {"repositories": repositories}}, f)
        env = {
            "OWNER": OWNER,
            "DOT_GITHUB_REPOSITORY": DOT_GITHUB,
            "APPLY": "true" if apply else "false",
            "REMOVE_RULESETS": "true" if remove else "false",
            "RELEASE_SIGNING_KEY": key,
            "GITHUB_EVENT_PATH": event,
        }
        with mock.patch.dict(os.environ, env):
            # A step summary from the environment, as in CI, would collect the tests' output.
            os.environ.pop("GITHUB_STEP_SUMMARY", None)
            spec = importlib.util.spec_from_file_location("repository_settings", SCRIPT)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
    module.SUMMARY = os.devnull
    return module


def base_routes():
    """GitHub's answers for a repository whose settings are all in line."""
    return {
        "actions/permissions": (
            200,
            {"enabled": True, "allowed_actions": "selected", "sha_pinning_required": True},
        ),
        "actions/permissions/selected-actions": (
            200,
            {
                "github_owned_allowed": True,
                "verified_allowed": False,
                "patterns_allowed": [f"{OWNER}/*"],
            },
        ),
        "actions/permissions/workflow": (
            200,
            {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": False},
        ),
        "actions/permissions/fork-pr-contributor-approval": (
            200,
            {"approval_policy": "all_external_contributors"},
        ),
        "actions/permissions/artifact-and-log-retention": (
            200,
            {"days": 90, "maximum_allowed_days": 90},
        ),
        "actions/policies": (200, {"total_count": 0, "policies": []}),
        "code-scanning/default-setup": (200, {"state": "configured", "languages": ["python"]}),
        "vulnerability-alerts": (204, None),
        "automated-security-fixes": (200, {"enabled": True}),
        # Off. GitHub's docs give 404 for that, but it answers 200 with enabled false.
        "immutable-releases": (200, {"enabled": False}),
        "private-vulnerability-reporting": (200, {"enabled": True}),
        "rulesets": (200, in_line_rulesets()),
        "branches": (200, []),
        "collaborators": (200, [{"type": "User", "permissions": {"push": True}}]),
        "labels": (200, in_line_labels()),
        "environments/major-release": (
            200,
            {
                "deployment_branch_policy": {
                    "protected_branches": False,
                    "custom_branch_policies": True,
                },
                "protection_rules": [{"type": "required_reviewers", "reviewers": []}],
            },
        ),
        "environments/major-release/deployment-branch-policies": (
            200,
            {"branch_policies": [{"name": "Preview"}, {"name": "Release"}]},
        ),
        "contents/.github/workflows": (404, {"message": "Not Found"}),
    }


# The Shared Labels of Repository Labels, as name, color and description, with the two changes the
# run makes to GitHub's own: question described by what adding it does, and accessibility darkened.
# They are written out here, not taken from the script, so a change to a label the run sets in every
# repository fails a test.
SHARED_LABELS = [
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
    ("semver: patch", "ce98f3", "🩹 Bug Fix. Backward-compatible fix. Bumps PATCH version."),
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
    ("risk: low", "fbbae1", "🌤️ Minimal risk. Unlikely to cause regressions or side effects."),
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
    ("status: ready", "8eeda5", "✅ Triaged and specified; ready for someone to pick up."),
    (
        "status: needs info",
        "f6ea6e",
        "🗣️ Waiting on the author for details; a reply un-sticks it, silence lets it go stale.",
    ),
    ("status: in progress", "72b3f3", "🏗️ A contributor is actively working on this task."),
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
    ("type: security", "5a0219", "🔒 Security fixes, patches, or vulnerability resolution."),
    ("type: tests", "107e46", "🧪 Adding, updating, or fixing unit/integration/E2E tests."),
    ("type: documentation", "097e9f", "📚 Improvements or additions to documentation/READMEs."),
    ("type: chore", "b8873d", "🔧 Routine maintenance, dependency updates, or build scripts."),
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
    ("type: accessibility", "c21c7a", "♿ Fixes or features to ensure A11y compliance."),
    ("type: bug", "d73a4a", "🐛 An unexpected problem or unintended behavior in the code."),
    ("type: feature", "0d5bff", "✨ A request for new functionality or capability."),
    ("type: build", "6a740e", "🏗️ Build system, packaging, or external dependency changes."),
    ("type: ci", "032763", "⚙️ CI configuration, workflows, or pipeline changes."),
    ("type: style", "f57cea", "🎨 Formatting and whitespace only; no change to behaviour."),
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
    ("area: frontend", "d2f9f9", "🌐 Client-side code, web interface, or browser logic."),
    ("area: backend", "acd7b8", "⚙️ Server-side logic, databases, or API endpoints."),
    ("area: mobile", "ede9d4", "📱 iOS or Android code, native or cross-platform."),
    ("area: ui/ux", "f6ccd8", "🎨 Visual design, CSS styling, or user experience flows."),
    ("area: database", "feec7c", "🗄️ SQL queries, schema changes, or migrations."),
    ("area: api", "cef8a8", "📡 REST or GraphQL interface definitions."),
    ("area: analytics", "f7b0ff", "📈 Tracking, data logging, or business intelligence."),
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
    ("upstream", "5319e7", "⬆️ The cause is in a dependency; tracked here, fixed there."),
    ("pinned", "1d76db", "📌 Never marked stale or closed for inactivity."),
]


def in_line_labels():
    """The shared labels as a repository holds them once the run has set them."""
    return [{"name": n, "color": c, "description": d} for n, c, d in SHARED_LABELS]


# The repository admin role, set to always allow: the whole bypass list of the integration and
# release tags rulesets.
ADMIN = {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}


# What the run says to do about classic branch protection, after the branches it holds.
CLASSIC = (
    "once an apply has made the rulesets, move any demand of the repository's own into them and "
    "delete it on each branch they hold, and convert it to a ruleset only on another branch "
    "(Branch Protection)"
)


def branch_protection(checks=(), maintainers=1, codeql=True):
    """Branch Protection's five rulesets, as the run sends them to a repository whose workflows
    report CHECKS on pull requests, where MAINTAINERS people can push, and, where CODEQL, CodeQL
    analyses each pull request. They are written out here, not taken from the script, so a change
    to what the run writes to every repository fails a test."""
    many = maintainers > 1

    def pull_request(*methods):
        # Zero approvals while one maintainer works alone. From a second on, one approval, from a
        # code owner other than the last person to push. A new commit dismisses an approval.
        return {
            "type": "pull_request",
            "parameters": {
                "allowed_merge_methods": list(methods),
                "dismiss_stale_reviews_on_push": True,
                "require_code_owner_review": many,
                "require_last_push_approval": many,
                "required_approving_review_count": 1 if many else 0,
                "required_review_thread_resolution": False,
            },
        }

    def status_checks():
        # Each check from GitHub Actions, and no branch required to be up to date. A branch can be
        # created without them. A repository whose workflows report no check gets no such rule.
        if not checks:
            return []
        return [
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": False,
                    "do_not_enforce_on_create": True,
                    "required_status_checks": [
                        {"context": check, "integration_id": 15368} for check in checks
                    ],
                },
            }
        ]

    def code_scanning():
        # CodeQL's security alerts of high or higher, and no other alert.
        if not codeql:
            return []
        return [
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
            }
        ]

    def held():
        # Signed commits, and no force push or deletion.
        return [{"type": "required_signatures"}, {"type": "non_fast_forward"}, {"type": "deletion"}]

    def branches(*include):
        return {"ref_name": {"include": list(include), "exclude": []}}

    return [
        {
            "name": "Integration",
            "target": "branch",
            "enforcement": "active",
            "bypass_actors": [dict(ADMIN)],
            "conditions": branches(
                "~DEFAULT_BRANCH", "refs/heads/Development", "refs/heads/Experimental"
            ),
            "rules": [
                pull_request("squash", "merge"),
                *status_checks(),
                *code_scanning(),
                *held(),
            ],
        },
        {
            "name": "Preview",
            "target": "branch",
            "enforcement": "active",
            "bypass_actors": [],
            "conditions": branches("refs/heads/Preview"),
            "rules": [pull_request("merge"), *status_checks(), *held()],
        },
        {
            "name": "Release",
            "target": "branch",
            "enforcement": "active",
            "bypass_actors": [],
            "conditions": branches("refs/heads/Release"),
            "rules": [pull_request("merge", "squash"), *status_checks(), *held()],
        },
        {
            "name": "Experimental",
            "target": "branch",
            "enforcement": "active",
            "bypass_actors": [],
            "conditions": branches("refs/heads/Experimental"),
            "rules": [{"type": "deletion"}],
        },
        {
            "name": "Release tags",
            "target": "tag",
            "enforcement": "active",
            "bypass_actors": [dict(ADMIN)],
            "conditions": {"ref_name": {"include": ["refs/tags/v*.*.*"], "exclude": []}},
            "rules": [{"type": "update"}, {"type": "deletion"}, {"type": "non_fast_forward"}],
        },
    ]


def in_line_rulesets(checks=(), maintainers=1, codeql=True):
    """Branch Protection's five rulesets as GitHub returns them once saved: with ids, and with a
    parameter GitHub adds that the script does not set, which a comparison must ignore."""
    saved = []
    for number, ruleset in enumerate(branch_protection(checks, maintainers, codeql), start=1):
        ruleset.update(id=number, source=f"{OWNER}/x", node_id=f"RRS_{number}")
        for rule in ruleset["rules"]:
            if rule["type"] == "pull_request":
                rule["parameters"]["require_extra_approval_for_unattributed_changes"] = True
        saved.append(ruleset)
    return saved


# What the run says of a required check that no job reports, after the checks' names.
STALE = (
    "which no workflow on the default branch reports, so a pull request from the default branch "
    "waits on it: after a rename, swap the name in each ruleset right before the pull request that "
    "brings the rename into its branch merges, and remove it only where its job is gone and no "
    "other app reports it (Branch Protection)"
)

# What the run says of a job whose checks it cannot name, after the job and why.
UNNAMED = (
    "so the run cannot name its checks and requires none of them: list them in the rulesets by "
    "hand, as pull requests name them (Branch Protection)"
)

# Repository Settings' Merging & Commits, as the run sets them on every repository: squash merges
# and merge commits, each with the pull request's title and no message, and no rebase merges, no
# suggestion to update a branch, auto-merge on, head branches deleted once merged, and a sign-off on
# commits made in the browser. They are written out here, not taken from the script, so a change to
# any of them fails a test.
MERGE_OPTIONS = {
    "allow_squash_merge": True,
    "squash_merge_commit_title": "PR_TITLE",
    "squash_merge_commit_message": "BLANK",
    "allow_merge_commit": True,
    "merge_commit_title": "PR_TITLE",
    "merge_commit_message": "BLANK",
    "allow_rebase_merge": False,
    "allow_update_branch": False,
    "allow_auto_merge": True,
    "delete_branch_on_merge": True,
    "web_commit_signoff_required": True,
}


def repo(public=True, open_pull_requests=False, default=DEFAULT_BRANCH, **extra):
    """A repository as GET repos/{owner}/{repo} returns it, in line with the standards."""
    data = {
        "full_name": f"{OWNER}/x",
        "name": "x",
        "id": 1,
        "private": not public,
        "default_branch": default,
        "node_id": "R_1",
        "archived": False,
        "fork": False,
        "owner": {"login": OWNER, "id": 42},
        "has_issues": True,
        "has_pull_requests": True,
        "has_wiki": False,
        "has_projects": False,
        "has_discussions": True,
        "pull_request_creation_policy": "all" if open_pull_requests else "collaborators_only",
    }
    data.update(MERGE_OPTIONS)
    if public:
        data["security_and_analysis"] = {
            "secret_scanning": {"status": "enabled"},
            "secret_scanning_push_protection": {"status": "enabled"},
        }
    data.update(extra)
    return data


def files(**workflows):
    """The Fake's files for a repository whose default branch holds these workflows, by name."""
    return {
        f"{OWNER}/x/.github/workflows/{name}.yml@{DEFAULT_BRANCH}": text
        for name, text in workflows.items()
    }


class Fake:
    """Answers the script's calls and records every call it makes.

    Routes are keyed by the path after repos/{owner}/{repo}/, without its query. Files are keyed
    by repository, path and ref, written owner/repo/path@ref, so a read finds a file only in the
    repository and at the ref it names, or on DEFAULT_BRANCH when it names none, as GitHub reads
    the default branch. A file's text comes back only to a read that asks for the raw media type,
    and a read of a folder lists the files directly in it. GraphQL answers are
    keyed by a piece of the query they answer. A write answers 200 unless WRITE_FAILURES holds a
    (method, path piece) that matches it.
    """

    def __init__(self, routes=None, files=None, graphql=None, write_failures=None):
        self.routes = base_routes() if routes is None else routes
        self.files = files or {}
        self.graphql_answers = graphql or {}
        self.write_failures = write_failures or {}
        self.calls = []
        self.secrets = []  # each secret saved, as its repository, environment, name and value

    def call(self, method, path, body=None, accept=None):
        self.calls.append((method, path, body))
        if path == "graphql":
            return self._graphql(body["query"])
        if method != "GET":
            for (fail_method, piece), answer in self.write_failures.items():
                if method == fail_method and piece in path:
                    return answer
            return (204, None) if method == "DELETE" else (200, {})
        status, data = self._read(path)
        if status == 200 and isinstance(data, str) and accept != "application/vnd.github.raw+json":
            # Without the raw media type, GitHub gives a file as JSON, with its text in base64.
            text = base64.b64encode(data.encode()).decode()
            data = {"type": "file", "encoding": "base64", "content": text}
        return status, data

    def _read(self, path):
        plain, _, query = path.partition("?")
        rest = (
            plain.split("/", 3)[3]
            if plain.startswith("repos/") and plain.count("/") >= 3
            else plain
        )
        if rest.startswith("contents/"):
            repository = "/".join(plain.split("/")[1:3])
            wanted = urllib.parse.unquote(rest[len("contents/") :])
            found = self._contents(repository, wanted, query)
            if found:
                return found
        if rest.startswith("rulesets/"):
            wanted = int(rest.split("/")[1])
            for ruleset in self.routes["rulesets"][1]:
                if ruleset["id"] == wanted:
                    return 200, ruleset
            return 404, {"message": "Not Found"}
        if rest in self.routes:
            return self.routes[rest]
        return 404, {"message": "Not Found"}

    def _contents(self, repository, wanted, query):
        """A file, or the files directly in a folder, as REPOSITORY holds them at the ref the
        query names, or None for nothing there."""
        ref = urllib.parse.parse_qs(query).get("ref", [DEFAULT_BRANCH])[0]
        text = self.files.get(f"{repository}/{wanted}@{ref}")
        if text is not None:
            return 200, text
        listing = []
        for key in self.files:
            where, _, at = key.rpartition("@")
            folder, _, name = where.rpartition("/")
            if at == ref and folder == f"{repository}/{wanted}":
                listing.append({"type": "file", "name": name, "path": f"{wanted}/{name}"})
        return (200, listing) if listing else None

    def _graphql(self, query):
        if "mutation" in query:
            return self.graphql_answers.get("mutation", (200, {"data": {}}))
        for piece, answer in self.graphql_answers.items():
            if piece in query:
                return answer
        if "issueCreationPolicy" in query:
            return 200, {"data": {"repository": {"issueCreationPolicy": "COLLABORATORS_ONLY"}}}
        return 200, {"data": {"repository": {"projectsV2": {"totalCount": 0}}}}

    def get(self, path, accept=None):
        return self.call("GET", path, accept=accept)

    def pages(self, path):
        status, data = self.get(path)
        if status != 200:
            raise RuntimeError(f"listing failed with {status}: {data['message']}")
        return data

    def graphql(self, query, **variables):
        status, data = self.call("POST", "graphql", {"query": query, "variables": variables})
        if status != 200 or data.get("errors"):
            why = data.get("message") or data["errors"][0]["message"]
            raise RuntimeError(f"GraphQL failed with {status}: {why}")
        return data["data"]

    def set_secret(self, repository, environment, name, value):
        self.calls.append(("SECRET", f"{repository}/{environment}/{name}", None))
        self.secrets.append((repository, environment, name, value))

    def writes(self):
        """The REST calls that would change something."""
        return [
            (method, path)
            for method, path, _ in self.calls
            if method != "GET" and path != "graphql"
        ]

    def mutations(self):
        return [
            body["query"]
            for method, path, body in self.calls
            if path == "graphql" and "mutation" in body["query"]
        ]


def area(module, fake, data, *names):
    """Run some of a repository's areas, or every one, and return the run."""
    run = module.Repository(fake, data, data["full_name"])
    if names:
        for name in names:
            getattr(run, name)()
    else:
        run.run()
    return run


class Account:
    """The account main() lists: one Fake answers every repository, by name."""

    def __init__(
        self,
        names=("b", "a", "p"),
        private=("p",),
        failing=(),
        differing=(),
        skipped=None,
        unlisted=None,
        routes=None,
    ):
        self.names, self.private, self.failing = names, set(private), set(failing)
        self.differing = set(differing)  # those with a setting that is not as the standards set
        self.skipped = skipped or {}
        self.unlisted = unlisted  # why GitHub does not list the repositories, where it does not
        self.fake = Fake(routes)

    def listing(self):
        return [
            {
                "full_name": f"{OWNER}/{name}",
                "name": name,
                "private": name in self.private,
                "id": number,
                "archived": self.skipped.get(name) == "archived",
                "fork": self.skipped.get(name) == "fork",
                "owner": {"login": OWNER, "id": 42},
            }
            for number, name in enumerate(self.names, start=1)
        ]

    def api(self):
        account = self

        class Api:
            def call(self, method, path, body=None, accept=None):
                return account.fake.call(method, path, body, accept)

            def get(self, path, accept=None):
                if path.startswith(f"repos/{OWNER}/") and path.count("/") == 2:
                    account.fake.calls.append(("GET", path, None))
                    name = path.rsplit("/", 1)[1]
                    if name in account.failing:
                        raise RuntimeError(f'Get "https://api.github.com/{path}": unexpected EOF')
                    return 200, repo(
                        public=name not in account.private,
                        full_name=f"{OWNER}/{name}",
                        name=name,
                        delete_branch_on_merge=name not in account.differing,
                    )
                return account.fake.get(path, accept)

            def set_secret(self, *secret):
                account.fake.set_secret(*secret)

            def pages(self, path):
                if path.startswith("user/repos"):
                    if account.unlisted:
                        raise RuntimeError(account.unlisted)
                    return account.listing()
                return account.fake.pages(path)

            def graphql(self, query, **variables):
                return account.fake.graphql(query, **variables)

        return Api


def run_main(module, account, token="not-a-real-token"):
    """Run main() against ACCOUNT and return its exit code, summary and log."""
    module.Api = account.api()
    out = io.StringIO()
    with tempfile.TemporaryDirectory() as folder:
        module.SUMMARY = os.path.join(folder, "summary.md")
        env = {"GH_TOKEN": token} if token else {}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
            if not token:
                os.environ.pop("GH_TOKEN", None)
            try:
                module.main()
                code = 0
            except SystemExit as exit_:
                code = exit_.code
        summary = (
            Path(module.SUMMARY).read_text(encoding="utf-8")
            if os.path.exists(module.SUMMARY)
            else ""
        )
    return code, summary, out.getvalue()
