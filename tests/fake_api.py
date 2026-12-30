"""A fake GitHub API for the settings script's tests, so they run with no network and no token.

The script reads its settings from the environment, and its repositories input from an event file,
when it is imported, so each test loads a fresh copy of it with the environment and event it needs,
then puts the environment back.
"""

import contextlib
import importlib.util
import io
import json
import os
import tempfile
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "repository-settings.py"
OWNER = "tannergolden"
# The default branch of every repository here, as repo() gives it.
DEFAULT_BRANCH = "Development"


def load(apply=False, repositories=""):
    """A fresh copy of the script, imported with this run's inputs. The repositories input comes in
    an event file, as a run started by hand gets it."""
    with tempfile.TemporaryDirectory() as folder:
        event = os.path.join(folder, "event.json")
        with open(event, "w", encoding="utf-8") as f:
            json.dump({"inputs": {"repositories": repositories}}, f)
        env = {
            "OWNER": OWNER,
            "APPLY": "true" if apply else "false",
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


def repo(public=True, **extra):
    """A repository as GET repos/{owner}/{repo} returns it, in line with the standards."""
    data = {
        "full_name": f"{OWNER}/x",
        "name": "x",
        "id": 1,
        "private": not public,
        "default_branch": DEFAULT_BRANCH,
        "archived": False,
        "fork": False,
        "owner": {"login": OWNER},
    }
    data.update(MERGE_OPTIONS)
    data.update(extra)
    return data


class Fake:
    """Answers the script's calls and records every call it makes.

    Routes are keyed by the path after repos/{owner}/{repo}/, without its query. A write answers 200
    unless WRITE_FAILURES holds a (method, path piece) that matches it.
    """

    def __init__(self, routes=None, write_failures=None):
        self.routes = routes or {}
        self.write_failures = write_failures or {}
        self.calls = []

    def call(self, method, path, body=None, accept=None):
        self.calls.append((method, path, body))
        if method != "GET":
            for (fail_method, piece), answer in self.write_failures.items():
                if method == fail_method and piece in path:
                    return answer
            return (204, None) if method == "DELETE" else (200, {})
        rest = path.partition("?")[0].split("/", 3)[-1]
        return self.routes.get(rest, (404, {"message": "Not Found"}))

    def get(self, path, accept=None):
        return self.call("GET", path, accept=accept)

    def writes(self):
        """The calls that would change something."""
        return [(method, path) for method, path, _ in self.calls if method != "GET"]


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
    ):
        self.names, self.private, self.failing = names, set(private), set(failing)
        self.differing = set(differing)  # those with a setting that is not as the standards set
        self.skipped = skipped or {}
        self.unlisted = unlisted  # why GitHub does not list the repositories, where it does not
        self.fake = Fake()

    def listing(self):
        return [
            {
                "full_name": f"{OWNER}/{name}",
                "name": name,
                "private": name in self.private,
                "id": number,
                "archived": self.skipped.get(name) == "archived",
                "fork": self.skipped.get(name) == "fork",
                "owner": {"login": OWNER},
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

            def pages(self, path):
                if path.startswith("user/repos"):
                    if account.unlisted:
                        raise RuntimeError(account.unlisted)
                    return account.listing()
                raise AssertionError(f"no list of {path} in this account")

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
