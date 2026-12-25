"""Baseline Checks: the secret scan's choice of commits, run as the workflow runs it on SHA-256
fixture repositories and a SHA-1 one, with a stand-in for Gitleaks that runs the git log Gitleaks
runs, and the refs of the owner's repositories Workflow lint passes, with a stand-in for zizmor."""

import ast
import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fake_api import needs_yq
from fake_gh import run, step
from test_baseline_checks_summary import FAKE_ZIZMOR, finding, tools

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
                    f"file=one.txt,line=1,title=Secret scan::test in commit {leaked[:12]}.",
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
                    f"file=config.txt,line=1,title=Secret scan::test in commit {merge[:12]}.",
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
                ("b/notes.txt", after[:12]),
                ("b/settings.txt", merge[:12]),
                ("config.txt", merge[:12]),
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
                ("100%25.txt", after[:12], "100%25.txt:test:1"),
                ("config.txt", merge[:12], "b/config.txt:test:1"),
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
        self.assertIn(f"::test in commit {live[:12]}.", result.log)


@needs_yq
class HygieneStep(unittest.TestCase):
    def test_its_python_imports_only_what_it_uses(self):
        script, _ = step("baseline-checks.yml", "hygiene", "Check the repository")
        tree = ast.parse(re.search(r"<<'PY'\n(.*?)\nPY$", script, re.S).group(1))
        imported = {
            alias.asname or alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        self.assertEqual(imported - used, set())


# A commit ID of 64 characters, as .github's are, and one of 40.
SHA256 = "0e4662a3a529f90f808ede38dd0fc7dc47e41d9418e8b3a2c8566f34aa3b30c8"
SHA1 = "0e4662a3a529f90f808ede38dd0fc7dc47e41d94"
CALLER = ".github/workflows/caller.yml"
CALLED = "owner/.github/.github/workflows/baseline-checks.yml"
# What zizmor 1.33.1 says of a uses: not at a 40-character ID, with no configuration.
UNPINNED = "action is not pinned to a hash (required by blanket policy)"


def unpinned(line, uses):
    """zizmor 1.33.1's unpinned-uses error at LINE, which names the uses: value it is on, USES, as
    it is written: in quotes if it is quoted, and without a comment after it."""
    flaw = finding("unpinned-uses", CALLER, line - 1, UNPINNED, desc="unpinned action reference")
    flaw["locations"][0]["concrete"]["feature"] = uses
    return flaw


# Runs the script the zizmor step gives python3 -I - as python3 would, but denied what a folder's
# mode can deny: it cannot list a folder named locked, which lets no one in, or look up anything
# in a folder named unsearchable, which lets it be listed but not searched.
DENIED = """
    import os, sys

    assert sys.argv[1:3] == ["-I", "-"], sys.argv
    listed, looked_up = os.scandir, os.stat


    def scandir(path="."):
        if os.path.basename(os.path.normpath(path)) == "locked":
            raise PermissionError(13, "Permission denied", path)
        return listed(path)


    def stat(path, *args, **kwargs):
        if isinstance(path, str) and os.path.basename(os.path.dirname(path)) == "unsearchable":
            raise PermissionError(13, "Permission denied", path)
        return looked_up(path, *args, **kwargs)


    os.scandir, os.stat = scandir, stat
    sys.argv = sys.argv[2:]
    exec(compile(sys.stdin.read(), "<stdin>", "exec"), {"__name__": "__main__"})
"""


@needs_yq
class WorkflowLintPins(unittest.TestCase):
    """The zizmor step of Workflow lint on each uses: of the owner's repositories, run as the
    workflow runs it, with a stand-in for zizmor that gives zizmor 1.33.1's findings and exit
    code."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.repo = self.folder / "repo"
        Path(self.repo, CALLER).parent.mkdir(parents=True)
        self.path = tools(self.folder, zizmor=FAKE_ZIZMOR)
        self.script, _ = step("baseline-checks.yml", "workflow-lint", "Run zizmor")

    def calls(self, *uses):
        """Writes a caller with a job for each uses: value; returns the line each one is on."""
        lines = ["on: pull_request", "jobs:"]
        for n, value in enumerate(uses):
            lines += [f"  job{n}:", f"    uses: {value}"]
        Path(self.repo, CALLER).write_text("\n".join(lines) + "\n", encoding="utf-8")
        return [4 + 2 * n for n in range(len(uses))]

    def lint(self, flagged=(), others=(), output=None, status=None):
        """Runs the step on the caller, with zizmor reporting an unpinned-uses error on the uses: at
        each line in FLAGGED, as zizmor 1.33.1 reports a uses: not at a 40-character ID, and the
        findings in OTHERS, and exiting 11 to 14 by the highest severity; or else printing OUTPUT
        and exiting STATUS. Returns the run and the findings the step saves for the summary, and
        keeps all it saves in self.saved."""
        # zizmor counts lines at "\n" only.
        written = Path(self.repo, CALLER).read_bytes().decode("utf-8").split("\n")
        findings = [
            unpinned(line, re.search(r"uses:\s*(.*?)(?:\s+#.*)?\r?$", written[line - 1])[1])
            for line in flagged
        ] + list(others)
        codes = {"Informational": 11, "Low": 12, "Medium": 13, "High": 14}
        if status is None:
            status = max((codes[f["determinations"]["severity"]] for f in findings), default=0)
        if output is None:
            output = json.dumps(findings)
        Path(self.folder, "zizmor.out").write_text(output, encoding="utf-8")
        temp = tempfile.mkdtemp(dir=self.folder)
        env = {
            "PATH": self.path,
            "RUNNER_TEMP": temp,
            "GH_TOKEN": "",
            "ONLINE": "false",
            "PERSONA": "regular",
            "MIN_SEVERITY": "low",
            "OWNER": "owner",
            "FAKE_CALLS": str(self.folder / "calls"),
            "FAKE_ZIZMOR_OUT": str(self.folder / "zizmor.out"),
            "FAKE_ZIZMOR_STATUS": str(status),
            "FAKE_AUDITED": CALLER,
        }
        result = run(self.script, env, cwd=self.repo)
        saved = Path(temp, "workflow-lint", "zizmor.json").read_text(encoding="utf-8")
        self.saved = json.loads(saved)
        return result, self.saved["findings"]

    def test_a_full_commit_id_of_the_owner_s_dot_github_passes(self):
        # zizmor 1.33.1 counts only a 40-character ID as a pin. GitHub reads the owner and the
        # repository in any case, and the uses: may be quoted.
        lines = self.calls(
            f"{CALLED}@{SHA256} # v1.0.0",
            f"{CALLED}@{SHA1} # v1.0.0",
            f"Owner/.GitHub/.github/workflows/content-checks.yml@{SHA256}",
            f'"{CALLED}@{SHA256}" # v1.0.0',
        )
        result, kept = self.lint(flagged=[lines[0], lines[2], lines[3]])
        self.assertEqual(result.code, 0, result.log)
        self.assertNotIn("::error", result.log)
        self.assertEqual(kept, [])

    def test_a_release_tag_of_the_owner_s_dot_github_passes(self):
        # A release is v<major>.<minor>.<patch>, and a candidate adds -rc.<n>, as Releases &
        # Versioning sets and release-version.py checks.
        lines = self.calls(f"{CALLED}@v1.0.0", f"{CALLED}@v1.0.0-rc.4", f"{CALLED}@v10.20.300")
        result, kept = self.lint(flagged=lines)
        self.assertEqual(result.code, 0, result.log)
        self.assertNotIn("::error", result.log)
        self.assertEqual(kept, [])

    def test_a_workflow_in_another_repository_of_the_owner_s_passes_at_a_release(self):
        # The owner's other repositories offer workflows too, and only the owner moves their tags.
        workflow = "owner/tools/.github/workflows"
        lines = self.calls(
            f"{workflow}/draw.yml@v1.2.0",
            f"{workflow}/draw.yaml@v1.2.0-rc.1",
            "'Owner/Tools/.github/workflows/draw.yml@v1.2.0' # drawn nightly",
            f"{workflow}/draw.yml@{SHA256}",
            f"owner/tools/draw@{SHA256}",
        )
        result, kept = self.lint(flagged=lines)
        self.assertEqual(result.code, 0, result.log)
        self.assertNotIn("::error", result.log)
        self.assertEqual(kept, [])

    def test_any_other_ref_or_owner_keeps_zizmor_s_finding(self):
        # A moving tag, a branch or a short ID of the owner's can move, the Actions settings refuse
        # an action at a tag, and only the owner's own tags are the owner's to move.
        lines = self.calls(
            "owner/tools/.github/workflows/draw.yml@v1",
            "owner/tools/.github/workflows/draw.yml@Development",
            f"owner/tools/.github/workflows/draw.yml@{SHA256[:63]}",
            "owner/tools/draw@v1.2.0",
            "owner/tools@v1.2.0",
            "owner/tools/.github/workflows/nested/draw.yml@v1.2.0",
            "another/tools/.github/workflows/draw.yml@v1.2.0",
            "owner-two/tools/.github/workflows/draw.yml@v1.2.0",
            f"another/tools/draw@{SHA256}",
        )
        result, kept = self.lint(flagged=lines)
        self.assertEqual(result.code, 14, result.log)
        self.assertEqual([f["line"] for f in kept], lines)
        self.assertEqual({f["message"] for f in kept}, {f"unpinned action reference: {UNPINNED}"})

    def test_what_zizmor_lets_through_in_another_repository_of_the_owner_s_passes(self):
        # Only the owner's .github is refused at a branch whatever zizmor's configuration allows.
        self.calls("owner/tools/.github/workflows/draw.yml@Development")
        result, kept = self.lint()
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(kept, [])

    def test_a_tag_that_is_not_a_release_still_fails(self):
        refs = ["v1", "v1.0", "1.0.0", "V1.0.0", "v01.0.0", "v1.0.0-beta.1", "v1.0.0-rc.0"]
        lines = self.calls(*(f"{CALLED}@{ref}" for ref in refs))
        result, kept = self.lint(flagged=lines)
        self.assertEqual(result.code, 14, result.log)
        annotated = re.findall(
            r"^::error file=[^,]+,line=(\d+),title=unpinned-uses::", result.log, re.M
        )
        self.assertEqual(list(map(int, annotated)), lines)
        self.assertEqual([f["line"] for f in kept], lines)

    def test_a_branch_of_the_owner_s_dot_github_fails_whatever_zizmor_allows(self):
        # A ref-pin policy for .github, as the adoption guide once asked for, or an ignore comment,
        # keeps zizmor quiet on every ref of .github.
        lines = self.calls(
            f"{CALLED}@Development", "'Owner/.GitHub/.github/workflows/content-checks.yml@main'"
        )
        said = "{} is called at {}, not at a full commit ID or a release tag"
        messages = said.format("owner/.github", "Development"), said.format("Owner/.GitHub", "main")
        for case, flagged in (("zizmor flags them", lines), ("zizmor lets them through", [])):
            with self.subTest(case):
                result, kept = self.lint(flagged=flagged)
                self.assertEqual(result.code, 14, result.log)
                self.assertIn(
                    f"::error file={CALLER},line={lines[0]},title=unpinned-uses::caller.yml:"
                    f"{lines[0]}: {messages[0]}\n",
                    result.log,
                )
                self.assertEqual(
                    [(f["line"], f["rule"], f["severity"], f["message"]) for f in kept],
                    [(n, "unpinned-uses", "high", m) for n, m in zip(lines, messages, strict=True)],
                )

    def test_a_short_commit_id_of_the_owner_s_dot_github_fails(self):
        # A branch or a tag can take a short ID's name, so only a full one names a commit.
        lines = self.calls(f"{CALLED}@deadbeef", f"{CALLED}@{SHA1[:39]}", f"{CALLED}@{SHA256[:63]}")
        result, kept = self.lint(flagged=lines)
        self.assertEqual(result.code, 14, result.log)
        self.assertEqual([f["line"] for f in kept], lines)

    def test_a_branch_fails_in_a_yaml_file_and_after_a_folded_condition(self):
        # GitHub runs a .yaml workflow as it runs a .yml one, and a folded if: ends where the next
        # key of its job starts. zizmor lets both through here, as a ref-pin policy would.
        self.calls()
        path = ".github/workflows/other.yaml"
        Path(self.repo, path).write_text(
            "on: pull_request\n"
            "jobs:\n"
            "  plain:\n"
            f"    uses: {CALLED}@Development\n"
            "  folded:\n"
            "    if: >-\n"
            "      github.event.pull_request.state == 'open'\n"
            f"    uses: {CALLED}@Development\n",
            encoding="utf-8",
        )
        result, kept = self.lint()
        self.assertEqual(result.code, 14, result.log)
        self.assertEqual([(f["file"], f["line"]) for f in kept], [(path, 4), (path, 8)])

    def test_another_rule_s_finding_stays_on_a_call_that_passes(self):
        # Only an unpinned-uses finding gives way to the step's own judgment of the ref.
        line = self.calls(f"{CALLED}@{SHA256}")[0]
        inherit = finding("secrets-inherit", CALLER, line - 1, "inherits every secret", "Medium")
        inherit["locations"][0]["concrete"]["feature"] = f"{CALLED}@{SHA256}"
        result, kept = self.lint(flagged=[line], others=[inherit])
        self.assertEqual(result.code, 13, result.log)
        self.assertEqual([(f["line"], f["rule"]) for f in kept], [(line, "secrets-inherit")])

    def test_a_uses_line_in_a_block_of_text_is_not_read(self):
        # A run: script, or any other block scalar, can hold lines that read as a step's uses:.
        Path(self.repo, CALLER).write_text(
            "on: pull_request\n"
            "jobs:\n"
            "  job:\n"
            "    runs-on: ubuntu-24.04\n"
            "    steps:\n"
            "      - run: |\n"
            "          cat > .github/workflows/write.yml <<'EOF'\n"
            "\n"
            "          steps:\n"
            "            - uses: owner/.github/write@Development\n"
            "          EOF\n"
            "        shell: bash\n"
            "      - name: Write\n"
            "        with:\n"
            "          text: >-\n"
            "            steps:\n"
            "              - uses: owner/.github/write@Development\n"
            "        uses: owner/.github/write@Development\n",
            encoding="utf-8",
        )
        result, kept = self.lint()
        self.assertEqual(result.code, 14, result.log)
        self.assertEqual([f["line"] for f in kept], [18])

    def test_only_the_uses_of_a_job_or_a_step_is_read(self):
        Path(self.repo, CALLER).write_text(
            "on: pull_request\n"
            "jobs:\n"
            "  job:\n"
            "    runs-on: ubuntu-24.04\n"
            "    steps:\n"
            "    - name: Write\n"
            "      uses: owner/.github/write@Development\n"
            "      with:\n"
            "        uses: owner/.github/write@Development\n"
            "    - uses: owner/.github/write@Development\n"
            "  call:\n"
            f"    uses: {CALLED}@Development\n"
            "    with:\n"
            "      uses: owner/.github/write@Development\n",
            encoding="utf-8",
        )
        result, kept = self.lint()
        self.assertEqual(result.code, 14, result.log)
        self.assertEqual([f["line"] for f in kept], [7, 10, 12])

    def test_a_branch_fails_at_the_line_zizmor_gives_after_a_break_it_does_not_count(self):
        # zizmor counts lines at "\n" only, but Python's splitlines() also breaks at these, and so
        # does reading a file as text, at a lone "\r".
        said = "owner/.github is called at Development, not at a full commit ID or a release tag"
        for brk in ("\u2028", "\x85", "\u2029", "\r"):
            Path(self.repo, CALLER).write_bytes(
                f"# note:{brk}# more\n"
                "on: pull_request\n"
                "jobs:\n"
                "  job:\n"
                "    runs-on: ubuntu-24.04\n"
                "    steps:\n"
                "      - uses: owner/.github/write@Development\n".encode()
            )
            for case, flagged in (("zizmor flags it", [7]), ("zizmor lets it through", [])):
                with self.subTest(f"U+{ord(brk):04X}, {case}"):
                    result, kept = self.lint(flagged=flagged)
                    self.assertEqual(result.code, 14, result.log)
                    self.assertEqual([(f["line"], f["message"]) for f in kept], [(7, said)])

    def test_a_branch_fails_in_a_file_whose_lines_end_in_crlf(self):
        said = "owner/.github is called at Development, not at a full commit ID or a release tag"
        Path(self.repo, CALLER).write_bytes(
            b"on: pull_request\r\n"
            b"jobs:\r\n"
            b"  job:\r\n"
            b"    runs-on: ubuntu-24.04\r\n"
            b"    steps:\r\n"
            b"      - uses: owner/.github/write@Development\r\n"
        )
        for case, flagged in (("zizmor flags it", [6]), ("zizmor lets it through", [])):
            with self.subTest(case):
                result, kept = self.lint(flagged=flagged)
                self.assertEqual(result.code, 14, result.log)
                self.assertEqual([(f["line"], f["message"]) for f in kept], [(6, said)])

    def test_a_ref_ends_at_a_lone_carriage_return(self):
        # YAML also ends a line at a lone "\r", so zizmor's finding names the value before it, at
        # the line it counts at "\n" only.
        Path(self.repo, CALLER).write_bytes(
            "on: pull_request\n"
            "jobs:\n"
            "  pin:\n"
            f"    uses: {CALLED}@{SHA256}\r    with: {{}}\n"
            "  release:\n"
            f"    uses: {CALLED}@v1.0.0\r    with: {{}}\n"
            "  branch:\n"
            f"    uses: {CALLED}@Development\r    with: {{}}\n".encode()
        )
        flagged = [
            unpinned(4, f"{CALLED}@{SHA256}"),
            unpinned(6, f"{CALLED}@v1.0.0"),
            unpinned(8, f"{CALLED}@Development"),
        ]
        said = "owner/.github is called at Development, not at a full commit ID or a release tag"
        for case, others in (("zizmor flags them", flagged), ("zizmor lets them through", [])):
            with self.subTest(case):
                result, kept = self.lint(others=others)
                self.assertEqual(result.code, 14, result.log)
                self.assertEqual([(f["line"], f["message"]) for f in kept], [(8, said)])

    def test_a_key_after_a_lone_carriage_return_starts_a_line_of_its_own(self):
        # YAML also starts a line after a lone "\r", so a jobs:, steps: or uses: there is read as
        # the key it is, at the line zizmor counts at "\n" only.
        cases = {
            "jobs:": (f"on: pull_request\rjobs:\n  call:\n    uses: {CALLED}@Development\n", 3),
            "steps:": (
                "on: pull_request\n"
                "jobs:\n"
                "  job:\n"
                "    runs-on: ubuntu-24.04\r    steps:\n"
                "      - uses: owner/.github/write@Development\n",
                5,
            ),
            "uses:": (f"on: pull_request\njobs:\n  call:\r    uses: {CALLED}@Development\n", 3),
        }
        said = "owner/.github is called at Development, not at a full commit ID or a release tag"
        for key, (text, line) in cases.items():
            Path(self.repo, CALLER).write_bytes(text.encode())
            for case, flagged in (("zizmor flags it", [line]), ("zizmor lets it through", [])):
                with self.subTest(f"{key}, {case}"):
                    result, kept = self.lint(flagged=flagged)
                    self.assertEqual(result.code, 14, result.log)
                    self.assertEqual([(f["line"], f["message"]) for f in kept], [(line, said)])

    def test_a_branch_fails_with_a_tab_after_a_key_s_colon(self):
        # A tab can stand for the space after a colon, and after a block scalar's indicator.
        Path(self.repo, CALLER).write_text(
            "on: pull_request\n"
            "jobs:\t\n"
            "  call:\t\n"
            f"    uses:\t{CALLED}@Development\n"
            "  job:\n"
            "    runs-on: ubuntu-24.04\n"
            "    steps:\t\n"
            "      - uses:\towner/.github/write@Development\n"
            "      - run: |\t# A script\n"
            "          steps:\n"
            "            - uses: owner/.github/write@Development\n",
            encoding="utf-8",
        )
        said = "owner/.github is called at Development, not at a full commit ID or a release tag"
        for case, flagged in (("zizmor flags them", [4, 8]), ("zizmor lets them through", [])):
            with self.subTest(case):
                result, kept = self.lint(flagged=flagged)
                self.assertEqual(result.code, 14, result.log)
                self.assertEqual([(f["line"], f["message"]) for f in kept], [(4, said), (8, said)])

    def test_a_branch_fails_in_a_workflow_whose_keys_are_all_indented(self):
        # A workflow's own keys can sit at any column, so long as each sits at the first one's.
        Path(self.repo, CALLER).write_text(
            f"  on: pull_request\n  jobs:\n    call:\n      uses: {CALLED}@Development\n",
            encoding="utf-8",
        )
        said = "owner/.github is called at Development, not at a full commit ID or a release tag"
        for case, flagged in (("zizmor flags it", [4]), ("zizmor lets it through", [])):
            with self.subTest(case):
                result, kept = self.lint(flagged=flagged)
                self.assertEqual(result.code, 14, result.log)
                self.assertEqual([(f["line"], f["message"]) for f in kept], [(4, said)])

    def test_a_branch_fails_in_each_workflow_and_action_whatever_zizmor_s_log_names(self):
        # zizmor's log breaks a path that holds a line feed over two lines, and zizmor skips a
        # workflow that starts with a byte order mark, so the step lists the files itself.
        self.calls()
        files = {
            ".github/workflows/a\nb.yml": f"jobs:\n  call:\n    uses: {CALLED}@main\n",
            ".github/workflows/marked.yml": f"\ufeffjobs:\n  call:\n    uses: {CALLED}@main\n",
            ".github/actions/write/action.yml": (
                "runs:\n  using: composite\n  steps:\n    - uses: owner/.github/write@main\n"
            ),
        }
        for path, text in files.items():
            Path(self.repo, path).parent.mkdir(parents=True, exist_ok=True)
            Path(self.repo, path).write_text(text, encoding="utf-8")
        result, kept = self.lint()
        self.assertEqual(result.code, 14, result.log)
        self.assertEqual(
            [(f["file"], f["line"]) for f in kept],
            [
                (".github/actions/write/action.yml", 4),
                (".github/workflows/a\nb.yml", 3),
                (".github/workflows/marked.yml", 3),
            ],
        )

    def test_a_file_the_step_cannot_read_stops_the_step(self):
        # A workflow that is not UTF-8 could hold a branch that the step does not see.
        self.calls()
        Path(self.repo, ".github/workflows/latin-1.yml").write_bytes(
            b"# \xe9\non: pull_request\njobs:\n  call:\n    uses: owner/.github/a@main\n"
        )
        result, _ = self.lint()
        self.assertEqual(result.code, 1, result.log)
        self.assertNotIn("error", self.saved)
        error = "'utf-8' codec can't decode byte 0xe9 in position 2: invalid continuation byte"
        self.assertEqual(
            self.saved["unread"], [{"file": ".github/workflows/latin-1.yml", "error": error}]
        )
        self.assertIn(
            "::error file=.github/workflows/latin-1.yml,title=Workflow lint::The Run zizmor step "
            "could not read .github/workflows/latin-1.yml, so it could not check the calls to the "
            f"owner's .github in it: {error}\n",
            result.log,
        )

    def test_a_folder_the_step_cannot_list_stops_the_step(self):
        # A folder whose mode lets no one in could hold an action with a branch that the step does
        # not see.
        self.calls()
        Path(self.repo, ".github/actions/locked").mkdir(parents=True)
        Path(self.repo, ".github/actions/locked/action.yml").write_text(
            "runs:\n  using: composite\n  steps:\n    - uses: owner/.github/write@main\n",
            encoding="utf-8",
        )
        denied = tools(self.folder / "denied", python3=DENIED).split(os.pathsep)[0]
        self.path = f"{denied}{os.pathsep}{self.path}"
        result, _ = self.lint()
        self.assertEqual(result.code, 1, result.log)
        error = "[Errno 13] Permission denied: './.github/actions/locked'"
        self.assertEqual(self.saved["unread"], [{"file": ".github/actions/locked", "error": error}])
        self.assertIn(
            "::error file=.github/actions/locked,title=Workflow lint::The Run zizmor step could "
            "not read .github/actions/locked, so it could not check the calls to the owner's "
            f".github in it: {error}\n",
            result.log,
        )

    def test_a_file_the_step_cannot_look_up_stops_the_step(self):
        # A folder whose mode lets the step list it but not search it can hold an action with a
        # branch that the step does not see, and a file it fails to look up is no missing file.
        self.calls()
        path = ".github/actions/unsearchable/action.yml"
        Path(self.repo, path).parent.mkdir(parents=True)
        Path(self.repo, path).write_text(
            "runs:\n  using: composite\n  steps:\n    - uses: owner/.github/write@main\n",
            encoding="utf-8",
        )
        denied = tools(self.folder / "denied", python3=DENIED).split(os.pathsep)[0]
        self.path = f"{denied}{os.pathsep}{self.path}"
        result, _ = self.lint()
        self.assertEqual(result.code, 1, result.log)
        error = f"[Errno 13] Permission denied: '{path}'"
        self.assertEqual(self.saved["unread"], [{"file": path, "error": error}])
        self.assertIn(
            f"::error file={path},title=Workflow lint::The Run zizmor step could not read {path}, "
            f"so it could not check the calls to the owner's .github in it: {error}\n",
            result.log,
        )

    def test_a_link_to_nothing_and_an_entry_that_is_no_regular_file_are_skipped(self):
        # A link whose target is missing is no file to check, and neither is a socket, a device or
        # a folder, so the step skips each without an error.
        self.calls()
        workflows = Path(self.repo, ".github/workflows")
        Path(workflows, "gone.yml").symlink_to("missing.yml")
        Path(self.repo, ".github/actions/null").mkdir(parents=True)
        Path(self.repo, ".github/actions/null/action.yml").symlink_to(os.devnull)
        Path(workflows, "folder.yml").symlink_to("../actions")
        # Linux allows a socket's path 107 bytes, so it is bound by its name from inside the folder.
        with socket.socket(socket.AF_UNIX) as server, contextlib.chdir(workflows):
            server.bind("socket.yml")
        result, kept = self.lint()
        self.assertEqual(result.code, 0, result.log)
        self.assertNotIn("unread", self.saved)
        self.assertEqual(kept, [])

    def test_a_uses_the_step_does_not_read_is_judged_on_zizmor_s_finding(self):
        # The step reads no uses: in flow style, so a branch fails on zizmor's finding alone, and a
        # release tag passes, since zizmor's finding on it is dropped.
        Path(self.repo, CALLER).write_text(
            "on: pull_request\n"
            "jobs:\n"
            f"  branch: {{uses: {CALLED}@Development}}\n"
            f"  release: {{uses: {CALLED}@v1.0.0}}\n",
            encoding="utf-8",
        )
        flagged = [unpinned(3, f"{CALLED}@Development"), unpinned(4, f"{CALLED}@v1.0.0")]
        result, kept = self.lint(others=flagged)
        self.assertEqual(result.code, 14, result.log)
        self.assertEqual([(f["line"], f["rule"]) for f in kept], [(3, "unpinned-uses")])
        self.assertNotIn("is called at", result.log)

    def test_the_step_s_error_takes_the_place_only_of_zizmor_s_finding_on_the_same_uses(self):
        # Here the step reads the first uses: of the line as a step's, and not the second.
        Path(self.repo, CALLER).write_text(
            "on: pull_request\n"
            "jobs:\n"
            "  job:\n"
            "    runs-on: ubuntu-24.04\n"
            "    steps: [\n"
            "      {name: a,\n"
            '      uses: "owner/.github/a@Development"}, {uses: owner/.github/b@main}]\n',
            encoding="utf-8",
        )
        flagged = [
            unpinned(7, '"owner/.github/a@Development"'),
            unpinned(7, "owner/.github/b@main"),
        ]
        result, kept = self.lint(others=flagged)
        self.assertEqual(result.code, 14, result.log)
        said = "owner/.github is called at Development, not at a full commit ID or a release tag"
        self.assertEqual(
            [f["message"] for f in kept], [f"unpinned action reference: {UNPINNED}", said]
        )

    def test_another_owner_s_dot_github_keeps_zizmor_s_finding(self):
        lines = self.calls(f"someone/.github/.github/workflows/baseline-checks.yml@{SHA256}")
        result, kept = self.lint(flagged=lines)
        self.assertEqual(result.code, 14, result.log)
        self.assertIn(
            f"::error file={CALLER},line={lines[0]},title=unpinned-uses::caller.yml:{lines[0]}: "
            f"unpinned action reference: {UNPINNED}\n",
            result.log,
        )
        self.assertEqual([(f["line"], f["rule"]) for f in kept], [(lines[0], "unpinned-uses")])

    def test_another_owner_s_dot_github_at_a_branch_is_left_to_zizmor(self):
        lines = self.calls("someone/.github/.github/workflows/baseline-checks.yml@Development")
        cases = (("zizmor flags it", lines, 14), ("zizmor lets it through", [], 0))
        for case, flagged, code in cases:
            with self.subTest(case):
                result, kept = self.lint(flagged=flagged)
                self.assertEqual(result.code, code, result.log)
                self.assertEqual(
                    [f["message"] for f in kept],
                    [f"unpinned action reference: {UNPINNED}"] * len(flagged),
                )

    def test_the_step_ends_by_the_highest_severity_of_the_findings_left(self):
        lines = self.calls(f"{CALLED}@{SHA256}")
        artipacked = finding("artipacked", CALLER, 0, "no persist-credentials", severity="Medium")
        result, kept = self.lint(flagged=lines, others=[artipacked])
        self.assertEqual(result.code, 13, result.log)
        self.assertEqual([f["rule"] for f in kept], ["artipacked"])

    def test_another_action_s_finding_stays_on_the_line_of_a_call_that_passes(self):
        # In flow style, a uses: of another action can share a line with one of .github.
        Path(self.repo, CALLER).write_text(
            "on: pull_request\n"
            "jobs:\n"
            "  job:\n"
            "    runs-on: ubuntu-24.04\n"
            "    steps: [\n"
            "      {name: a,\n"
            f'      uses: "owner/.github/.github/actions/x@{SHA1}"}},'
            " {uses: evil/action@main}]\n",
            encoding="utf-8",
        )
        result, kept = self.lint(others=[unpinned(7, "evil/action@main")])
        self.assertEqual(result.code, 14, result.log)
        self.assertEqual([(f["line"], f["rule"]) for f in kept], [(7, "unpinned-uses")])

    def test_another_action_s_finding_stays_after_a_line_break_zizmor_does_not_count(self):
        # Python's splitlines() also breaks at U+2028 and U+0085, but zizmor counts only "\n".
        for brk in ("\u2028", "\x85"):
            with self.subTest(f"U+{ord(brk):04X}"):
                Path(self.repo, CALLER).write_text(
                    f"# note:{brk}\n"
                    "on: pull_request\n"
                    "jobs:\n"
                    "  job:\n"
                    "    runs-on: ubuntu-24.04\n"
                    "    steps:\n"
                    f"      - uses: owner/.github/.github/actions/x@{SHA1}\n"
                    "      - uses: evil/action@main\n",
                    encoding="utf-8",
                )
                result, kept = self.lint(flagged=[8])
                self.assertEqual(result.code, 14, result.log)
                self.assertEqual([(f["line"], f["rule"]) for f in kept], [(8, "unpinned-uses")])

    def test_the_step_fails_without_a_list_of_findings_that_fits_zizmor_s_exit_code(self):
        # zizmor prints its findings as a JSON list, and exits 11 to 14 only when it lists one.
        self.calls(f"{CALLED}@Development")
        for output, status in (("", 0), ("", 14), ("{}", 14), ("[]", 12), ("not JSON", 0)):
            with self.subTest(output=output, status=status):
                result, _ = self.lint(output=output, status=status)
                self.assertEqual(result.code, status or 1, result.log)
                said = f"exit code {status}, but no JSON list of findings to match it"
                self.assertEqual(self.saved["error"], said)


if __name__ == "__main__":
    unittest.main()
