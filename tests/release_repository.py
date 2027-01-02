"""A made-up repository with the long-lived branches, for the tests of what a release holds: its
pull requests merge by squash or with a merge commit, as they do on GitHub."""

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from fake_gh import git, route

LONG_LIVED = "Experimental, Development, Preview, Release"
SETTINGS = {"not-shipped": ["docs/*", ".github/*"], "offers": ["forms/*"]}


def date(seconds):
    """A time in seconds as GitHub writes one."""
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Repository:
    """Mixed into a TestCase: self.origin is the repository, self.clone where a test may put a
    clone of it, and self.pulls holds what GitHub would give of each merged pull request."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.origin, self.clone = Path(folder.name, "origin"), Path(folder.name, "clone")
        self.origin.mkdir()
        self.pulls, self.events, self.published, self.clock = [], {}, set(), 0
        self.opened, self.comments = [], []
        self.git("init", "-q", "-b", "Development")
        self.commit("chore: 🌱 a", {".github/versioning.yml": json.dumps(SETTINGS)})
        for branch in ("Preview", "Release"):
            self.git("branch", branch)

    def git(self, *args):
        # Dates of their own keep the order the pull requests merged in.
        self.clock += 60
        return git(self.origin, *args, when=1_790_000_000 + self.clock)

    def commit(self, title, files):
        for path, text in files.items():
            (self.origin / path).parent.mkdir(parents=True, exist_ok=True)
            (self.origin / path).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", title)
        return self.git("rev-parse", "HEAD").strip()

    def merged(self, commit, title, label, base="Development", head="feat/x"):
        """Records the pull request that left this commit, and returns its number."""
        number = len(self.pulls) + 1
        sha = self.git("for-each-ref", "--format=%(objectname)", f"refs/heads/{head}").strip()
        when = int(self.git("log", "-1", "--format=%ct", commit))
        self.pulls.append(
            {
                "number": number,
                "title": title,
                "body": None,
                "user": {"login": "ada", "type": "User"},
                "base": {"ref": base},
                "head": {"ref": head, "sha": sha, "repo": {"full_name": "owner/repo"}},
                "labels": [{"name": f"semver: {label}"}] if label else [],
                "merge_commit_sha": commit,
                "merged_at": date(when),
                "updated_at": date(when),
            }
        )
        # Only an administrator can choose a major.
        self.events[number] = [("owner", "major")] if label == "major" else []
        return number

    def label_events(self):
        """What GitHub answers for who set which semver label, in turn. Owner administers."""
        for number, events in self.events.items():
            told = [
                {"event": "labeled", "actor": {"login": who}, "label": {"name": f"semver: {label}"}}
                for who, label in events
            ]
            yield route(rf"/issues/{number}/events", [told])
        yield route(r"/issues/\d+/events", [[]])
        yield route(r"/collaborators/owner/permission$", {"permission": "admin"})
        yield route(r"/collaborators/writer/permission$", {"permission": "write"})

    def topic(self, label, title="fix(x): 🐛 a", files=None, base="Development"):
        """Squash-merges a topic pull request, which changes a file that ships."""
        self.git("switch", "-q", base)
        files = files or {"src/a.js": str(self.clock)}
        return self.merged(self.commit(title, files), title, label, base)

    def merge(self, head, base):
        """Merges a promotion or a back-merge with a merge commit."""
        self.git("switch", "-q", base)
        self.git("merge", "-q", "--no-ff", "-X", "theirs", "-m", f"chore: {head}", head)
        commit = self.git("rev-parse", "HEAD").strip()
        self.merged(commit, "chore: 🚀 a", None, base, head)

    def tag(self, name, publish=True):
        self.git("tag", "-a", "-m", "a", name)
        if publish:
            self.published.add(name)
