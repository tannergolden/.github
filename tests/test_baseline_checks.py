"""Baseline Checks: the secret scan's choice of commits, run as the workflow runs it on SHA-256
fixture repositories, with a stand-in for Gitleaks that runs the git log Gitleaks runs."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fake_api import needs_yq
from fake_gh import run, step

ZERO = "0" * 64
MARKER = "LEAK-FOR-TEST"

# Runs the git log Gitleaks 8.30.1 runs: its --log-opts split on spaces, or else its defaults. Like
# Gitleaks, it reports nothing when that git log fails. It logs how many commits it read, and
# reports each added line that holds MARKER as a leak, exiting 2 as --exit-code 2 asks.
FAKE_GITLEAKS = """
import json, os, re, subprocess, sys

args = sys.argv[1:]
opts = [a.split("=", 1)[1].split(" ") for a in args if a.startswith("--log-opts=")]
log = ["git", "-C", args[-1], "log", "-p", "-U0"]
log += opts[0] if opts else ["--full-history", "--all", "--diff-filter=tuxdb"]
out = subprocess.run(log, capture_output=True, text=True)
commits, findings, commit, path, line = 0, [], "", "", 0
for text in out.stdout.splitlines() if out.returncode == 0 else []:
    if text.startswith("commit "):
        commits, commit = commits + 1, text.split()[1]
    elif text.startswith("+++ "):
        path = text[4:].removeprefix("b/")
    elif text.startswith("@@ "):
        line = int(re.search(r"\\+(\\d+)", text).group(1))
    elif text.startswith("+"):
        if MARKER in text:
            findings.append({"RuleID": "test", "File": path, "StartLine": line, "Commit": commit})
        line += 1
with open(os.environ["FAKE_GITLEAKS_LOG"], "a", encoding="utf-8") as scanned:
    scanned.write(f"{commits}\\n")
if findings:
    with open(args[args.index("--report-path") + 1], "w", encoding="utf-8") as report:
        json.dump(findings, report)
    sys.exit(2)
""".replace("MARKER", repr(MARKER))

ENV = {
    "CONFIG_PATH": "",
    "FULL_HISTORY": "false",
    "EVENT": "push",
    "REF_NAME": "feat/x",
    "REF_TYPE": "branch",
    "BASE_SHA": "",
    "HEAD_SHA": "",
    "HEAD_REF": "feat/x",
    "HEAD_REPOSITORY": "owner/repo",
    "REPOSITORY": "owner/repo",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
    "BEFORE": ZERO,
    "AFTER": ZERO,
}


class Fixture:
    """A SHA-256 repository standing in for the one on GitHub, and the clone a runner's checkout
    makes of it, with each of its branches as origin/<branch> and no origin/HEAD."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.upstream = self.folder / "upstream"
        self.upstream.mkdir()
        self.git("init", "-q", "--object-format=sha256", "-b", "main")

    def git(self, *args, cwd=None, check=True):
        env = {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "PATH": os.environ["PATH"],
            "HOME": str(self.folder),
        }
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.upstream,
            env=env,
            check=check,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(self, message, files=None):
        for name, text in (files or {}).items():
            (self.upstream / name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def checkout(self):
        work = Path(tempfile.mkdtemp(dir=self.folder)) / "work"
        self.git("clone", "-q", str(self.upstream), str(work), cwd=self.folder)
        self.git("remote", "set-head", "origin", "-d", cwd=work)
        return work


@needs_yq
class SecretScanRange(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("baseline-checks.yml", "secret-scan", "Scan the commits")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.repo = Fixture(self.folder)
        bin_dir = self.folder / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "gitleaks"
        fake.write_text(f"#!{sys.executable}\n{FAKE_GITLEAKS}", encoding="utf-8")
        fake.chmod(0o755)
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
        self.scanned_log = self.folder / "scanned"

    def scan(self, **env):
        """Runs the step in a fresh checkout; returns the run and the commits Gitleaks read, or
        None when it never ran."""
        work = self.repo.checkout()
        self.scanned_log.write_text("", encoding="utf-8")
        result = run(
            self.script,
            {
                **ENV,
                "GITHUB_WORKSPACE": str(work),
                "PATH": self.path,
                "FAKE_GITLEAKS_LOG": str(self.scanned_log),
                **env,
            },
            cwd=work,
        )
        scanned = self.scanned_log.read_text(encoding="utf-8").split()
        return result, int(scanned[0]) if scanned else None

    def test_a_branch_s_first_push_and_a_force_push_scan_the_branch_s_own_commits(self):
        self.repo.commit("base", {"base.txt": "base\n"})
        self.repo.git("switch", "-q", "-c", "feat/x")
        self.repo.commit("one", {"one.txt": "one\n"})
        after = self.repo.commit("two", {"two.txt": "two\n"})
        for case, before in (("first push", ZERO), ("force-push", "b" * 64)):
            with self.subTest(case):
                result, scanned = self.scan(BEFORE=before, AFTER=after)
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(scanned, 2)
                self.assertIn("### Secret scan: no leaks found in 2 commits", result.summary)

    def test_a_range_git_cannot_list_fails_before_gitleaks_runs(self):
        head = self.repo.commit("base", {"base.txt": "base\n"})
        result, scanned = self.scan(EVENT="pull_request", BASE_SHA="f" * 64, HEAD_SHA=head)
        self.assertEqual(result.code, 1, result.log)
        self.assertIsNone(scanned)
        self.assertIn(
            "::error title=Secret scan::Git cannot list the commits to scan (", result.log
        )
        self.assertIn(f"{'f' * 64}..{head}), so none were scanned.", result.log)
        self.assertNotIn("no leaks found", result.summary)


if __name__ == "__main__":
    unittest.main()
