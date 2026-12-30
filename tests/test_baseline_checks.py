"""Baseline Checks: the secret scan's choice of commits, run as the workflow runs it on SHA-256
fixture repositories and a SHA-1 one, with a stand-in for Gitleaks that runs the git log Gitleaks
runs."""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fake_gh import needs_yq, run, step

ZERO = "0" * 64

MARKER = "LEAK-FOR-TEST"

# Runs the git log Gitleaks 8.30.1 runs: its --log-opts split on spaces, or else its defaults. Like
# Gitleaks, it reports nothing when that git log fails. It logs how many commits it read, and
# reports each added line that holds MARKER as a leak, exiting 2 as --exit-code 2 asks. Like
# Gitleaks' patch parser, it reads a file's diff --git header up to the first line it does not
# know, such as the remerge CONFLICT line git log --remerge-diff puts there for a file with a
# conflict in a merge, and then reads the ---/+++ lines below as a plain patch's, keeping their b/.
# Each leak's fingerprint is Gitleaks': commit:file:rule:line. Like Gitleaks, it leaves out a leak
# whose fingerprint, or the same without its commit, a line of the .gitleaksignore in the
# --gitleaks-ignore-path folder gives, past blank lines and comments.
FAKE_GITLEAKS = """
import json, os, re, subprocess, sys

KNOWN = ("--- ", "+++ ", "old mode ", "new mode ", "deleted file mode ", "new file mode ",
         "copy from ", "copy to ", "rename ", "similarity index ", "dissimilarity index ", "index ")
args = sys.argv[1:]
opts = [a.split("=", 1)[1].split(" ") for a in args if a.startswith("--log-opts=")]
log = ["git", "-C", args[-1], "log", "-p", "-U0"]
log += opts[0] if opts else ["--full-history", "--all", "--diff-filter=tuxdb"]
out = subprocess.run(log, capture_output=True, text=True)
commits, findings, commit, path, line, git = 0, [], "", "", 0, False
for text in out.stdout.splitlines() if out.returncode == 0 else []:
    if text.startswith("commit "):
        commits, commit = commits + 1, text.split()[1]
    elif text.startswith("diff --git "):
        git = True
    elif text.startswith("+++ "):
        path = text[4:].removeprefix("b/") if git else text[4:]
    elif text.startswith("@@ "):
        line = int(re.search(r"\\+(\\d+)", text).group(1))
    elif text.startswith("+"):
        if MARKER in text:
            findings.append({"RuleID": "test", "File": path, "StartLine": line, "Commit": commit,
                             "Fingerprint": f"{commit}:{path}:test:{line}"})
        line += 1
    elif not text.startswith(KNOWN):
        git = False
ignore = os.path.join(args[args.index("--gitleaks-ignore-path") + 1], ".gitleaksignore")
if os.path.exists(ignore):
    with open(ignore, encoding="utf-8") as entries:
        listed = {e.strip() for e in entries if e.strip() and not e.strip().startswith("#")}
    findings = [f for f in findings if f["Fingerprint"] not in listed
                and f"{f['File']}:{f['RuleID']}:{f['StartLine']}" not in listed]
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
    """A repository standing in for the one on GitHub, SHA-256 unless a test asks for SHA-1, and
    the clone a runner's checkout makes of it, with each of its branches as origin/<branch> and no
    origin/HEAD."""

    def __init__(self, folder, object_format="sha256"):
        self.folder = Path(folder)
        self.upstream = self.folder / "upstream"
        self.upstream.mkdir()
        self.git("init", "-q", f"--object-format={object_format}", "-b", "main")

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
                self.assertIn("### ✅ Gitleaks: no leaks in 2 commits", result.summary)

    def test_a_sha1_repository_is_scanned_in_every_scope(self):
        # Its IDs are 40 characters, and the null ID of a ref a push creates or deletes is 40
        # zeros, so each scope takes the path a SHA-256 repository takes.
        folder = self.folder / "sha1"
        folder.mkdir()
        self.repo = Fixture(folder, object_format="sha1")
        base = self.repo.commit("base", {"base.txt": "base\n"})
        self.repo.git("switch", "-q", "-c", "feat/x")
        leaked = self.repo.commit("one", {"one.txt": f"key = {MARKER}\n"})
        head = self.repo.commit("two", {"two.txt": "two\n"})
        zero = "0" * 40
        cases = {
            "pull request": (dict(EVENT="pull_request", BASE_SHA=base, HEAD_SHA=head), 2),
            "push": (dict(BEFORE=base, AFTER=head), 2),
            "first push": (dict(BEFORE=zero, AFTER=head), 2),
            "force-push": (dict(BEFORE="b" * 40, AFTER=head), 2),
            "full history": (dict(EVENT="schedule"), 3),
        }
        for case, (env, commits) in cases.items():
            with self.subTest(case):
                result, scanned = self.scan(**env)
                self.assertEqual(result.code, 1, result.log)
                self.assertEqual(scanned, commits)
                self.assertIn(
                    f"file=one.txt,line=1,title=Secret scan::test in commit {leaked[:7]}.",
                    result.log,
                )
        with self.subTest("deleted branch"):
            result, scanned = self.scan(BEFORE=head, AFTER=zero)
            self.assertEqual(result.code, 0, result.log)
            self.assertIsNone(scanned)
            self.assertEqual(result.outputs, "leaks-found=0\n")

    def test_a_range_git_cannot_list_fails_before_gitleaks_runs(self):
        head = self.repo.commit("base", {"base.txt": "base\n"})
        result, scanned = self.scan(EVENT="pull_request", BASE_SHA="f" * 64, HEAD_SHA=head)
        self.assertEqual(result.code, 1, result.log)
        self.assertIsNone(scanned)
        self.assertIn(
            "::error title=Secret scan::Git cannot list the commits to scan (", result.log
        )
        self.assertIn(f"{'f' * 64}..{head}), so none were scanned.", result.log)
        self.assertNotIn("no leaks", result.summary)

    def test_a_change_made_only_in_a_merge_is_scanned_in_every_scope(self):
        self.repo.commit("base", {"config.txt": "value = a\n"})
        self.repo.git("switch", "-q", "-c", "side")
        self.repo.commit("side", {"config.txt": "value = b\n"})
        self.repo.git("switch", "-q", "main")
        before = self.repo.commit("main", {"config.txt": "value = c\n"})
        self.repo.git("switch", "-q", "-c", "feat/x")
        self.repo.git("merge", "-q", "side", check=False)
        # The conflict's resolution brings a line neither side had.
        merge = self.repo.commit("merge", {"config.txt": f"value = {MARKER}\n"})
        cases = {
            "pull request": dict(EVENT="pull_request", BASE_SHA=before, HEAD_SHA=merge),
            "push": dict(BEFORE=before, AFTER=merge),
            "full history": dict(EVENT="schedule"),
        }
        for case, env in cases.items():
            with self.subTest(case):
                result, _ = self.scan(**env)
                self.assertEqual(result.code, 1, result.log)
                self.assertIn("leaks-found=1", result.outputs)
                self.assertIn(
                    f"file=config.txt,line=1,title=Secret scan::test in commit {merge[:7]}.",
                    result.log,
                )

    def test_a_leak_in_a_file_with_a_conflict_is_annotated_at_that_file(self):
        # Gitleaks names config.txt b/config.txt, and b/settings.txt b/b/settings.txt, since both
        # conflict in the merge. b/notes.txt is a file of its own under b/.
        (self.repo.upstream / "b").mkdir()
        self.repo.commit("base", {"config.txt": "value = a\n", "b/settings.txt": "x = a\n"})
        self.repo.git("switch", "-q", "-c", "side")
        self.repo.commit("side", {"config.txt": "value = b\n", "b/settings.txt": "x = b\n"})
        self.repo.git("switch", "-q", "main")
        before = self.repo.commit(
            "main", {"config.txt": "value = c\n", "b/settings.txt": "x = c\n"}
        )
        self.repo.git("merge", "-q", "side", check=False)
        merge = self.repo.commit(
            "merge", {"config.txt": f"value = {MARKER}\n", "b/settings.txt": f"x = {MARKER}\n"}
        )
        after = self.repo.commit("notes", {"b/notes.txt": f"note = {MARKER}\n"})
        result, _ = self.scan(BEFORE=before, AFTER=after)
        self.assertEqual(result.code, 1, result.log)
        found = re.findall(
            r"::error file=([^,]+),line=1,title=Secret scan::test in commit (\w+)", result.log
        )
        self.assertEqual(
            sorted(found),
            [
                ("b/notes.txt", after[:7]),
                ("b/settings.txt", merge[:7]),
                ("config.txt", merge[:7]),
            ],
        )

    def test_the_annotation_gives_the_entry_gitleaksignore_matches_without_the_commit(self):
        # Gitleaks matches .gitleaksignore against its own fingerprint, or the same without its
        # commit, and both keep the b/ it puts before a file with a conflict, so the annotation
        # gives the fingerprint without its commit, escaped.
        self.repo.commit("base", {"config.txt": "value = a\n"})
        self.repo.git("switch", "-q", "-c", "side")
        self.repo.commit("side", {"config.txt": "value = b\n"})
        self.repo.git("switch", "-q", "main")
        before = self.repo.commit("main", {"config.txt": "value = c\n"})
        self.repo.git("merge", "-q", "side", check=False)
        merge = self.repo.commit("merge", {"config.txt": f"value = {MARKER}\n"})
        after = self.repo.commit("rates", {"100%.txt": f"rate = {MARKER}\n"})
        result, _ = self.scan(BEFORE=before, AFTER=after)
        self.assertEqual(result.code, 1, result.log)
        found = re.findall(
            r"^::error file=([^,]+),.*::test in commit (\w+)\. .* If it is not a credential, "
            r"add (\S+) to \.gitleaksignore;",
            result.log,
            re.M,
        )
        self.assertEqual(
            sorted(found),
            [
                ("100%25.txt", after[:7], "100%25.txt:test:1"),
                ("config.txt", merge[:7], "b/config.txt:test:1"),
            ],
        )

    def test_the_entry_the_annotation_gives_still_matches_after_a_squash_merge(self):
        # A topic pull request reads .gitleaksignore from its base commit, so the entry merges
        # first. A squash merge then gives the change a new commit, which the push's scan reads,
        # so an entry that named the pull request's commit would stop matching once it merged.
        self.repo.commit("base", {"base.txt": "base\n"})
        self.repo.git("switch", "-q", "-c", "feat/x")
        self.repo.commit("one", {"k.txt": f"one\nkey = {MARKER}\n"})
        head = self.repo.commit("two", {"two.txt": "two\n"})
        self.repo.git("switch", "-q", "main")
        base = self.repo.git("rev-parse", "HEAD")
        result, _ = self.scan(EVENT="pull_request", BASE_SHA=base, HEAD_SHA=head)
        self.assertEqual(result.code, 1, result.log)
        entry = re.search(r"If it is not a credential, add (\S+) to \.gitleaksignore\b", result.log)
        base = self.repo.commit("ignore", {".gitleaksignore": f"{entry[1]}\n"})
        self.repo.git("merge", "-q", "--squash", "feat/x")
        squash = self.repo.commit("squash")
        cases = {
            "the pull request": (dict(EVENT="pull_request", BASE_SHA=base, HEAD_SHA=head), 2),
            "the push of its squash merge": (dict(REF_NAME="main", BEFORE=base, AFTER=squash), 1),
        }
        for case, (env, commits) in cases.items():
            with self.subTest(case):
                result, scanned = self.scan(**env)
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(scanned, commits)
                self.assertEqual(result.outputs, "leaks-found=0\n")

    def test_the_whole_entry_clears_a_revoked_credential_in_the_history_and_no_live_one(self):
        # A revoked credential stays in a long-lived branch's history, so every full scan finds it
        # until .gitleaksignore holds the entry that names its commit. The entry without the commit
        # would also pass a live credential that takes the same line later.
        leaked = self.repo.commit("one", {"k.txt": f"key = {MARKER}\n"})
        self.repo.commit("remove", {"k.txt": "key = none\n"})
        result, _ = self.scan(EVENT="schedule")
        self.assertEqual(result.code, 1, result.log)
        entry = re.search(
            r"On a long-lived branch it stays in the history, so add (\S+) to \.gitleaksignore\.",
            result.log,
        )
        self.assertEqual(entry[1], f"{leaked}:k.txt:test:1")
        self.repo.commit("ignore", {".gitleaksignore": f"{entry[1]}\n"})
        result, _ = self.scan(EVENT="schedule")
        self.assertEqual(result.code, 0, result.log)
        live = self.repo.commit("live", {"k.txt": f"key = {MARKER}\n"})
        result, _ = self.scan(EVENT="schedule")
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(result.outputs, "leaks-found=1\n")
        self.assertIn(f"::test in commit {live[:7]}.", result.log)


if __name__ == "__main__":
    unittest.main()
