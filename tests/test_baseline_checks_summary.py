"""Baseline Checks: the summary each job writes for each outcome, from the job's steps run as the
workflow runs them, with fake tools that answer with output in each real tool's own format."""

import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from fake_api import needs_yq
from fake_gh import HOSTILE, WORKFLOWS as WORKFLOW_FOLDER, run, step

SERVER = "https://github.com"
# HOSTILE as a code span, alone and in a table cell, where a pipe would end the cell.
SHOWN = "`` x](https://evil.example)|<img src=x>@someone` ``"
SHOWN_CELL = SHOWN.replace("|", "\\|")


# Names that would run a warning from the log: a line break ends the line and the rest starts a
# workflow command, and the runner reads ##[ anywhere in a line as one.
INJECTED = "y\n::warning title=Injected::x"
FORGED = "y ##[warning]Injected"


def only_as_code(summary):
    """Whether the hostile text shows only inside code spans, which render no link, tag or
    mention: its words show nowhere else."""
    return summary.count("evil.example") == summary.count(SHOWN) + summary.count(SHOWN_CELL)


def commands(log):
    """The workflow commands a runner would run from a step's log, by name: a line that starts with
    :: once its leading space is trimmed, or one that holds ##[ anywhere. Once stop-commands runs,
    only the token it names runs, which resumes them."""
    ran, token = [], None
    for line in re.split(r"\r\n|\r|\n", log):
        line = line.lstrip()
        if line.startswith("::") and "::" in line[2:]:
            info, data = line[2:].split("::", 1)
        elif "##[" in line and "]" in line.split("##[", 1)[1]:
            info, data = line.split("##[", 1)[1].split("]", 1)
        else:
            continue
        name = info.split(" ", 1)[0]
        if token is None or name == token:
            ran.append(name)
            token = data if name == "stop-commands" else None
    return ran


def job_steps(job):
    """A job's steps by name, conditions and all, read with the yq GitHub's runners carry."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOW_FOLDER / "baseline-checks.yml")],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {s.get("name"): s for s in json.loads(out)["jobs"][job]["steps"]}


def tools(folder, **scripts):
    """A folder of fake tools, each a Python script, to put first on PATH."""
    bin_dir = Path(folder, "bin")
    bin_dir.mkdir(parents=True)
    for name, script in scripts.items():
        fake = bin_dir / name
        fake.write_text(f"#!{sys.executable}\n{textwrap.dedent(script)}", encoding="utf-8")
        fake.chmod(0o755)
    return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


class Repo:
    """A Git repository for a step to check, with commits made as a test needs them."""

    def __init__(self, path, object_format="sha256"):
        self.path = Path(path)
        self.path.mkdir()
        self.git("init", "-q", f"--object-format={object_format}", "-b", "Development")

    def git(self, *args):
        env = {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "PATH": os.environ["PATH"],
            "HOME": str(self.path),
        }
        return subprocess.run(
            ["git", *args], cwd=self.path, env=env, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, files):
        for name, content in files.items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content if isinstance(content, bytes) else content.encode())
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: change")
        return self.git("rev-parse", "HEAD")


# Gitleaks 8.30.1 answers "version" with its version, writes its JSON report where --report-path
# says, logs to stderr and exits 0 when clean, 2 (--exit-code 2) on leaks and 1 on an error.
FAKE_GITLEAKS = """
    import json, os, shutil, sys

    args = sys.argv[1:]
    if args == ["version"]:
        print("8.30.1")
        sys.exit(0)
    with open(os.environ["FAKE_CALLS"], "a", encoding="utf-8") as calls:
        calls.write(json.dumps(args) + "\\n")
    if os.environ.get("FAKE_REPORT"):
        shutil.copy(os.environ["FAKE_REPORT"], args[args.index("--report-path") + 1])
    sys.stderr.write(os.environ.get("FAKE_LOG", ""))
    sys.exit(int(os.environ.get("FAKE_STATUS", "0")))
"""


def logged(level, message):
    """A line of Gitleaks 8.30.1's log, colors and all, which it writes even into a file."""
    color = {"INF": 32, "FTL": 31}[level]
    return f"\x1b[90m3:15AM\x1b[0m \x1b[{color}m{level}\x1b[0m \x1b[1m{message}\x1b[0m\n"


FATAL = logged(
    "FTL",
    "unable to load gitleaks config, err: While parsing config: toml: expected character ]",
)


def leak(rule="test-marker", file="cfg.ini", line=1, commit="c" * 64):
    """A finding as Gitleaks 8.30.1 reports it with --redact."""
    return {
        "RuleID": rule,
        "Description": "A test marker",
        "StartLine": line,
        "EndLine": line,
        "StartColumn": 11,
        "EndColumn": 25,
        "Match": "REDACTED",
        "Secret": "REDACTED",
        "File": file,
        "SymlinkFile": "",
        "Commit": commit,
        "Entropy": 3.64,
        "Author": "Ada Example",
        "Email": "ada@example.com",
        "Date": "2026-12-14T03:15:00Z",
        "Message": "feat: add the settings",
        "Tags": [],
        "Fingerprint": f"{commit}:{file}:{rule}:{line}",
    }


@needs_yq
class Gitleaks(unittest.TestCase):
    """The scan step, which writes the job's summary, and the install step before it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.repo = Repo(self.folder / "repo")
        self.base = self.repo.commit({".gitleaks.toml": "[extend]\nuseDefault = true\n"})
        self.repo.commit({"a.txt": "a\n"})
        self.head = self.repo.commit({"b.txt": "b\n"})
        self.path = tools(self.folder, gitleaks=FAKE_GITLEAKS)
        self.calls = self.folder / "calls"
        self.script, _ = step("baseline-checks.yml", "secret-scan", "Scan the commits")

    def scan(self, leaks=None, status=0, log="", **env):
        """Runs the scan step as pull request 12 from feat/x into Development, unless env says
        otherwise, with Gitleaks finding these leaks."""
        report = ""
        if leaks is not None:
            report = self.folder / "report.json"
            report.write_text(json.dumps(leaks), encoding="utf-8")
        values = {
            "PATH": self.path,
            "GITHUB_WORKSPACE": str(self.repo.path),
            "CONFIG_PATH": "",
            "FULL_HISTORY": "false",
            "EVENT": "pull_request",
            "REF_NAME": "12/merge",
            "REF_TYPE": "branch",
            "BASE_SHA": self.base,
            "HEAD_SHA": self.head,
            "HEAD_REF": "feat/x",
            "HEAD_REPOSITORY": "owner/repo",
            "NUMBER": "12",
            "REPOSITORY": "owner/repo",
            "SERVER": SERVER,
            "LONG_LIVED": "Experimental, Development, Preview, Release",
            "BEFORE": "",
            "AFTER": "",
            "FAKE_CALLS": str(self.calls),
            "FAKE_REPORT": str(report),
            "FAKE_STATUS": str(status),
            "FAKE_LOG": log,
            **env,
        }
        return run(self.script, values, cwd=self.repo.path)

    def push(self, before, after, **env):
        return self.scan(
            **{"EVENT": "push", "REF_NAME": "Development", **env}, BEFORE=before, AFTER=after
        )

    def compared(self, base, head):
        return f"[`{base[:12]}...{head[:12]}`]({SERVER}/owner/repo/compare/{base}...{head})"

    def test_a_clean_pull_request_names_its_range_counts_configuration_and_version(self):
        result = self.scan(
            log=logged("INF", "2 commits scanned.") + logged("INF", "no leaks found")
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.outputs, "leaks-found=0\n")
        self.assertEqual(
            result.summary,
            "### ✅ Gitleaks: no leaks in 2 commits\n\n"
            f"Scanned the commits pull request [#12]({SERVER}/owner/repo/pull/12) adds, "
            "for credentials.\n\n"
            f"- **Range:** {self.compared(self.base, self.head)}\n"
            "- **Commits in range:** 2\n"
            "- **Commits scanned:** 2 by Gitleaks' count, which leaves out commits that add no "
            "lines, such as a merge that makes no change of its own\n"
            "- **Configuration:** `.gitleaks.toml` from the base commit\n"
            "- **Ignore file:** none\n"
            "- **Gitleaks:** 8.30.1\n",
        )

    def test_leaks_fail_with_a_table_that_leaves_out_the_author_and_the_secret(self):
        result = self.scan(leaks=[leak(), leak(file="app/.env", line=3)], status=2)
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(result.outputs, "leaks-found=2\n")
        self.assertTrue(result.summary.startswith("### ❌ Gitleaks: 2 leaks in 2 commits\n"))
        self.assertIn(
            "Revoke each credential first, then remove it from the history. If one is not a "
            "credential, add the fingerprint its annotation gives to `.gitleaksignore`.",
            result.summary,
        )
        commit = f"[`{'c' * 12}`]({SERVER}/owner/repo/commit/{'c' * 64})"
        self.assertIn(
            "#### Findings (2)\n\n| Rule | File | Line | Commit |\n| --- | --- | ---: | --- |\n"
            f"| `test-marker` | `cfg.ini` | 1 | {commit} |\n"
            f"| `test-marker` | `app/.env` | 3 | {commit} |\n",
            result.summary,
        )
        for private in ("Ada Example", "ada@example.com", "REDACTED", "feat: add the settings"):
            self.assertNotIn(private, result.summary)
        # The annotations stay as they were.
        self.assertIn(
            "::error file=app/.env,line=3,title=Secret scan::test-marker in commit cccccccccccc. "
            "Revoke the credential first, then remove it.",
            result.log,
        )

    def test_findings_past_fifty_are_counted_and_every_one_is_listed_in_the_log(self):
        result = self.scan(leaks=[leak(file=f"f{n}.ini") for n in range(55)], status=2)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn("#### Findings (55)", result.summary)
        self.assertEqual(result.summary.count("| `test-marker` |"), 50)
        self.assertIn("\n…and 5 more, listed in the log.\n", result.summary)
        self.assertIn("Findings:\n", result.log)
        self.assertIn("- test-marker in f54.ini, line 1, commit cccccccccccc\n", result.log)

    def test_the_findings_in_the_log_cannot_run_a_workflow_command(self):
        # A name can hold a line break, which the list escapes, and the runner also reads ##[
        # anywhere in a line as a command, so commands stay stopped while the list prints.
        leaks = [leak(file=f"f{n}.ini") for n in range(49)] + [
            leak(file=INJECTED),
            leak(file=FORGED),
        ]
        result = self.scan(leaks=leaks, status=2)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn("\n…and 1 more, listed in the log.\n", result.summary)
        for shown in ("y\\x0a::warning title=Injected::x", FORGED):
            self.assertIn(f"- test-marker in {shown}, line 1, commit cccccccccccc\n", result.log)
        # Gitleaks runs and the list prints with commands stopped, each under its own token, and
        # the annotations run between them.
        ran = commands(result.log)
        self.assertEqual(
            [ran[0], *ran[2:-1]], ["stop-commands", *["error"] * 51, "stop-commands"], ran
        )
        for token in (ran[1], ran[-1]):
            self.assertRegex(token, r"^[0-9a-f]{32}$")
        self.assertNotEqual(ran[1], ran[-1])

    def test_gitleaks_log_cannot_run_a_workflow_command(self):
        tokens = []
        for status, step_commands in ((0, []), (1, ["error"])):
            with self.subTest(status=status):
                result = self.scan(log=f"{INJECTED}\n{FORGED}\n", status=status)
                self.assertEqual(result.code, status, result.log)
                self.assertIn(f"{INJECTED}\n{FORGED}\n", result.log)
                # Only stop-commands, the token that resumes them, and the step's own error run.
                ran = commands(result.log)
                self.assertEqual([ran[0], *ran[2:]], ["stop-commands", *step_commands], ran)
                self.assertRegex(ran[1], r"^[0-9a-f]{32}$")
                tokens.append(ran[1])
        self.assertNotEqual(*tokens)

    def test_a_push_names_the_commits_it_added(self):
        result = self.push(self.base, self.head)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith("### ✅ Gitleaks: no leaks in 2 commits\n"))
        self.assertIn(
            "Scanned the commits this push added to `Development`, for credentials.", result.summary
        )
        self.assertIn(f"- **Range:** {self.compared(self.base, self.head)}\n", result.summary)
        self.assertIn(
            "- **Configuration:** `.gitleaks.toml` from the checked-out commit", result.summary
        )

    def test_a_range_with_no_commits_has_nothing_to_scan(self):
        # A force-push back to an earlier commit adds none.
        result = self.push(self.head, self.base)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith("### ➖ Gitleaks: nothing to scan\n"))
        self.assertIn(
            "The range below holds no commits, so there was nothing to scan.", result.summary
        )
        self.assertIn("- **Commits in range:** 0\n", result.summary)

    def test_a_branch_created_or_moved_from_a_commit_the_clone_lacks_counts_its_own_commits(self):
        # The clone holds the branch's own remote ref, as a checkout of it leaves, and the
        # range leaves that one out of the branches it subtracts.
        self.repo.git("update-ref", "refs/remotes/origin/Development", self.base)
        self.repo.git("update-ref", "refs/remotes/origin/feat/x", self.head)
        cases = {
            "This push created the branch `feat/x`": "0" * 64,
            "This push moved `feat/x` from `bbbbbbbbbbbb`, a commit the clone does not hold": "b"
            * 64,
        }
        for start, before in cases.items():
            with self.subTest(start):
                result = self.push(before, self.head, REF_NAME="feat/x")
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(
                    result.summary.startswith("### ✅ Gitleaks: no leaks in 2 commits\n")
                )
                self.assertIn(
                    f"{start}, so no earlier commit marks where its new commits start. Scanned "
                    "the commits on it that no other branch holds, for credentials.",
                    result.summary,
                )
                self.assertIn(
                    f"- **Range:** `{self.head} --not --exclude=origin/feat/x --remotes=origin`\n",
                    result.summary,
                )
                self.assertIn("- **Commits in range:** 2\n", result.summary)

    def test_a_new_tag_counts_the_commits_no_branch_holds(self):
        self.repo.git("update-ref", "refs/remotes/origin/Development", self.base)
        result = self.push("0" * 64, self.head, REF_NAME="v1.0.0", REF_TYPE="tag")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "This push created the tag `v1.0.0`, so no earlier commit marks where its new commits "
            "start. Scanned the commits in its history that no branch holds, for credentials.",
            result.summary,
        )
        self.assertIn(f"- **Range:** `{self.head} --not --remotes=origin`\n", result.summary)
        self.assertIn("- **Commits in range:** 2\n", result.summary)

    def test_a_deleted_ref_has_nothing_to_scan(self):
        result = self.push(self.head, "0" * 64)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.outputs, "leaks-found=0\n")
        self.assertEqual(
            result.summary,
            "### ➖ Gitleaks: nothing to scan\n\n"
            "This push deleted `Development`, so it added no commits to scan.\n",
        )
        self.assertFalse(self.calls.exists())

    def test_a_full_history_scan_says_why(self):
        cases = {
            "as every scheduled run does": dict(EVENT="schedule"),
            "as scan-full-history asks": dict(FULL_HISTORY="true"),
            "since a `workflow_dispatch` event names no range of new commits": dict(
                EVENT="workflow_dispatch"
            ),
        }
        for why, env in cases.items():
            with self.subTest(why):
                result = self.scan(**env)
                self.assertEqual(result.code, 0, result.log)
                self.assertIn(
                    f"Scanned every commit on every branch and tag for credentials, {why}.",
                    result.summary,
                )
                self.assertIn("- **Range:** the full history, `--all`", result.summary)
                self.assertIn("- **Commits in range:** 3", result.summary)

    def test_the_configuration_and_ignore_file_name_where_they_came_from(self):
        self.repo.commit({".gitleaksignore": "c" * 64 + ":cfg.ini:test-marker:1\n"})
        self.head = self.repo.git("rev-parse", "HEAD")
        cases = {
            "the base commit": dict(),
            "the checked-out merge, which this promotion carries": dict(HEAD_REF="Development"),
        }
        for place, env in cases.items():
            with self.subTest(place):
                result = self.scan(HEAD_SHA=self.head, **env)
                self.assertIn(f"- **Configuration:** `.gitleaks.toml` from {place}", result.summary)
        # The base commit holds no ignore file; the checked-out tree does.
        self.assertIn(
            "- **Ignore file:** `.gitleaksignore` from the checked-out merge", result.summary
        )

    def test_without_a_configuration_the_default_rules_are_named(self):
        self.repo.git("rm", "-q", ".gitleaks.toml")
        self.repo.git("commit", "-q", "-m", "chore: drop the configuration")
        result = self.push(self.head, self.repo.git("rev-parse", "HEAD"))
        self.assertIn(
            "- **Configuration:** Gitleaks' default rules, as the checked-out commit holds no "
            "`.gitleaks.toml`",
            result.summary,
        )

    def test_a_sha1_repository_is_refused_with_a_summary(self):
        self.repo = Repo(self.folder / "sha1", object_format="sha1")
        result = self.push(self.base, self.head)
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            result.summary,
            "### ❌ Gitleaks: not a SHA-256 repository\n\n"
            "This workflow scans SHA-256 repositories only, so it scanned nothing here.\n",
        )
        self.assertFalse(self.calls.exists())

    def test_a_named_configuration_that_is_missing_stops_the_scan_with_a_summary(self):
        result = self.scan(CONFIG_PATH="ci/gitleaks.toml")
        self.assertEqual(result.code, 1, result.log)
        base = f"[`{self.base[:12]}`]({SERVER}/owner/repo/commit/{self.base})"
        self.assertEqual(
            result.summary,
            "### ❌ Gitleaks: configuration not found\n\n"
            f"`ci/gitleaks.toml`, which config-path names, is not in the base commit {base}, "
            "so nothing was scanned.\n",
        )
        result = self.push(self.base, self.head, CONFIG_PATH="ci/gitleaks.toml")
        self.assertIn("is not in the checked-out commit, so nothing was scanned.", result.summary)

    def test_a_gitleaks_error_fails_and_quotes_what_stopped_it(self):
        result = self.scan(status=1, log=FATAL)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn("::error title=Secret scan::Gitleaks failed with exit code 1.", result.log)
        self.assertTrue(result.summary.startswith("### ❌ Gitleaks: could not finish\n"))
        self.assertIn(
            "Gitleaks stopped with exit code 1, so the scan did not finish: `unable to load "
            "gitleaks config, err: While parsing config: toml: expected character ]`",
            result.summary,
        )
        self.assertIn("- **Commits in range:** 2", result.summary)

    def test_a_range_git_cannot_list_fails_with_a_summary(self):
        result = self.scan(HEAD_SHA="d" * 64)
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            result.summary,
            "### ❌ Gitleaks: could not list the commits\n\n"
            "Git cannot list the commits in the range below, so none were scanned. The log of "
            "this step says why.\n\n"
            f"- **Range:** {self.compared(self.base, 'd' * 64)}\n"
            "- **Configuration:** `.gitleaks.toml` from the base commit\n"
            "- **Ignore file:** none\n",
        )
        self.assertFalse(self.calls.exists())

    def test_a_leak_gitleaks_names_under_b_is_shown_at_the_file_the_annotation_names(self):
        # Gitleaks keeps git's b/ on a file with a conflict in a merge, and the step takes it
        # off where only the path without it is in the commit: not from b/notes.txt.
        head = self.repo.commit({"b/notes.txt": "note\n"})
        leaks = [leak(file="b/a.txt", commit=head), leak(file="b/notes.txt", commit=head)]
        result = self.scan(leaks=leaks, status=2, HEAD_SHA=head)
        self.assertEqual(result.code, 1, result.log)
        commit = f"[`{head[:12]}`]({SERVER}/owner/repo/commit/{head})"
        self.assertIn(
            f"| `test-marker` | `a.txt` | 1 | {commit} |\n"
            f"| `test-marker` | `b/notes.txt` | 1 | {commit} |\n",
            result.summary,
        )
        self.assertIn("::error file=a.txt,line=1,title=Secret scan::", result.log)

    def test_a_step_that_stops_unexpectedly_still_leaves_a_summary(self):
        report = self.folder / "broken.json"
        report.write_text("not JSON", encoding="utf-8")
        result = self.scan(status=2, FAKE_REPORT=str(report))
        self.assertEqual(result.code, 1, result.log)
        self.assertTrue(result.summary.startswith("### ❌ Gitleaks: could not finish\n"))
        self.assertIn(
            "The step stopped with exit code 1 before the scan finished; its log says why.",
            result.summary,
        )

    def test_hostile_names_come_out_as_code(self):
        result = self.scan(leaks=[leak(rule=HOSTILE, file=HOSTILE)], status=2)
        self.assertIn(f"| {SHOWN_CELL} | {SHOWN_CELL} | 1 |", result.summary)
        self.assertTrue(only_as_code(result.summary), result.summary)
        result = self.push(self.base, self.head, REF_NAME=HOSTILE)
        self.assertIn(
            f"Scanned the commits this push added to {SHOWN}, for credentials.", result.summary
        )
        self.assertTrue(only_as_code(result.summary), result.summary)

    def test_a_step_before_the_scan_that_fails_leaves_a_summary(self):
        summarize = job_steps("secret-scan")["Summarize a scan that did not run"]
        # Without a status function in its condition, a step does not run after a failed one.
        self.assertEqual(summarize["if"], "${{ !cancelled() }}")
        for failed, checkout in (
            ("Check out the full history", "failure"),
            ("Install Gitleaks", "success"),
        ):
            with self.subTest(failed):
                result = run(summarize["run"], {"CHECKOUT": checkout, "SCAN": "skipped"})
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(
                    result.summary,
                    "### ❌ Gitleaks: could not finish\n\n"
                    f"{failed} failed, so no commit was scanned; its log says why.\n",
                )
        # A scan that ran wrote the summary itself.
        for scan in ("success", "failure"):
            with self.subTest(scan=scan):
                result = run(summarize["run"], {"CHECKOUT": "success", "SCAN": scan})
                self.assertEqual(result.summary, "")


if __name__ == "__main__":
    unittest.main()
