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

from fake_gh import HOSTILE, WORKFLOWS as WORKFLOW_FOLDER, needs_yq, run, step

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
    """A job's steps by name, conditions and all, read with mikefarah's yq, the Go one
    GitHub's runners carry."""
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
# says, logs to stderr and exits 0 when clean, 2 (--exit-code 2) on leaks and 1 on an error. Like
# Gitleaks, it stops with a fatal line before it scans when its configuration does not load, here
# one that holds BROKEN, and quotes the configuration, as Gitleaks' panic over a regex does; "dir"
# scans a directory, which here holds nothing to find, and its SARIF report lists each rule it
# loaded: none unless the configuration has a rule or extends the default ones. Each scan's
# configuration goes to FAKE_CONFIGS.
FAKE_GITLEAKS = """
    import json, os, shutil, sys

    args = sys.argv[1:]
    if args == ["version"]:
        print("8.30.1")
        sys.exit(0)
    config = open(args[args.index("--config") + 1], encoding="utf-8").read()
    if "BROKEN" in config:
        sys.stderr.write("\\x1b[90m3:15AM\\x1b[0m \\x1b[31mFTL\\x1b[0m \\x1b[1munable to load"
                         " gitleaks config, err: While parsing config: toml: expected"
                         " character ]\\x1b[0m\\n")
        sys.stderr.write(config)
        sys.exit(1)
    if args[0] == "dir":
        if os.environ.get("FAKE_NO_RULES_REPORT"):
            sys.exit(0)
        held = "useDefault = true" in config or "[[rules]]" in config
        driver = {"name": "gitleaks", "rules": [{"id": "test-marker"}] if held else []}
        with open(args[args.index("--report-path") + 1], "w", encoding="utf-8") as report:
            json.dump({"runs": [{"tool": {"driver": driver}}]}, report)
        sys.exit(0)
    with open(os.environ["FAKE_CONFIGS"], "a", encoding="utf-8") as configs:
        configs.write(config)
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
        self.configs = self.folder / "configs"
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
            "FAKE_CONFIGS": str(self.configs),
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
        return f"[`{base[:7]}...{head[:7]}`]({SERVER}/owner/repo/compare/{base}...{head})"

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
            "Revoke each credential first, then rewrite a topic branch to drop it. On a long-lived "
            "branch it stays in the history, so add the entry that names its commit to "
            "`.gitleaksignore`. If one is not a credential, add the entry that names no commit, "
            "which can still match after a squash merge or a rebase. Each finding's error in the "
            "log gives both entries. For a value that recurs, add an allowlist to the Gitleaks "
            "configuration instead, starting it with `[extend]` and `useDefault = true`. A topic "
            "pull request reads both files from its base commit, so merge the change there in a "
            "pull request of its own, then push to this branch again: a re-run still reads the old "
            "base commit.\n",
            result.summary,
        )
        commit = f"[`{'c' * 7}`]({SERVER}/owner/repo/commit/{'c' * 64})"
        self.assertIn(
            "#### Findings (2)\n\n| Rule | File | Line | Commit |\n| --- | --- | ---: | --- |\n"
            f"| `test-marker` | `cfg.ini` | 1 | {commit} |\n"
            f"| `test-marker` | `app/.env` | 3 | {commit} |\n",
            result.summary,
        )
        for private in ("Ada Example", "ada@example.com", "REDACTED", "feat: add the settings"):
            self.assertNotIn(private, result.summary)
        # Each annotation gives the entry for a revoked credential, which names the commit, and
        # the one for what is no credential, which does not.
        self.assertIn(
            "::error file=app/.env,line=3,title=Secret scan::test-marker in commit ccccccc. "
            "If it is a credential, revoke it first, then rewrite a topic branch to drop it. On a "
            "long-lived branch it stays in the history, so add "
            f"{'c' * 64}:app/.env:test-marker:3 to .gitleaksignore. If it is not a credential, add "
            "app/.env:test-marker:3 to .gitleaksignore; for a value that recurs, add an allowlist "
            "to the Gitleaks configuration instead, starting it with [extend] and useDefault = "
            "true. A topic pull request reads both files from its base commit, so merge the change "
            "there in a pull request of its own, then push to this branch again: a re-run still "
            "reads the old base commit.\n",
            result.log,
        )

    def test_findings_past_fifty_are_counted_and_every_one_is_listed_in_the_log(self):
        result = self.scan(leaks=[leak(file=f"f{n}.ini") for n in range(55)], status=2)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn("#### Findings (55)", result.summary)
        self.assertEqual(result.summary.count("| `test-marker` |"), 50)
        self.assertIn("\n…and 5 more, listed in the log.\n", result.summary)
        self.assertIn("Findings:\n", result.log)
        self.assertIn("- test-marker in f54.ini, line 1, commit ccccccc\n", result.log)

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
            self.assertIn(f"- test-marker in {shown}, line 1, commit ccccccc\n", result.log)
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

    def test_gitleaks_ignores_allow_comments_and_redacts_each_secret(self):
        # A gitleaks:allow comment sits in the change itself, so heeding it would let a pull
        # request hide its own credential.
        self.push(self.base, self.head)
        called = json.loads(self.calls.read_text(encoding="utf-8").splitlines()[0])
        for flag in ("--ignore-gitleaks-allow", "--redact"):
            self.assertIn(flag, called)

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
            "This push moved `feat/x` from `bbbbbbb`, a commit the clone does not hold": "b" * 64,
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

    def test_a_manual_run_scans_the_full_history_without_a_notice(self):
        # A manual run, such as one of the Schedule caller, scans the full history as the schedule
        # does. Any other event that names no range of commits scans it too, and says so.
        notice = (
            "::notice title=Secret scan::'merge_group' names no range of new commits, so the whole "
            "history is scanned.\n"
        )
        for event, said in (("workflow_dispatch", ""), ("schedule", ""), ("merge_group", notice)):
            with self.subTest(event):
                result = self.scan(EVENT=event)
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(result.log.count("::notice"), 1 if said else 0, result.log)
                self.assertIn(said, result.log)
                self.assertIn("- **Range:** the full history, `--all`", result.summary)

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

    def test_a_long_lived_list_written_over_lines_names_each_promotion(self):
        # A YAML block scalar gives the list its line breaks, and one at its end.
        written = "Experimental, Development,\nPreview, Release\n"
        for head in ("Experimental", "Preview", "Release"):
            with self.subTest(head):
                result = self.scan(HEAD_REF=head, LONG_LIVED=written)
                self.assertIn(
                    "- **Configuration:** `.gitleaks.toml` from the checked-out merge, which this "
                    "promotion carries",
                    result.summary,
                )

    def test_a_name_that_joins_two_long_lived_ones_with_a_comma_is_a_topic_branch_s(self):
        # Git allows a comma in a branch name, so the text of the list holds this one too.
        head = self.repo.commit({".gitleaksignore": "cfg.ini:test-marker:1\n"})
        for name in ("Development,Preview", "Experimental,Development", "Preview,Release"):
            with self.subTest(name):
                result = self.scan(HEAD_REF=name, HEAD_SHA=head)
                self.assertIn(
                    "- **Configuration:** `.gitleaks.toml` from the base commit\n"
                    "- **Ignore file:** none\n",
                    result.summary,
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

    def test_a_sha1_repository_is_scanned_and_its_commits_linked(self):
        # Its IDs are 40 characters, and the null ID of a ref a push creates or deletes is 40
        # zeros, so the summary reads both as it reads a SHA-256 repository's.
        self.repo = Repo(self.folder / "sha1", object_format="sha1")
        base = self.repo.commit({".gitleaks.toml": "[extend]\nuseDefault = true\n"})
        self.repo.commit({"a.txt": "a\n"})
        head = self.repo.commit({"b.txt": "b\n"})
        self.assertEqual(len(head), 40)
        with self.subTest("a pull request with a leak"):
            result = self.scan(leaks=[leak(commit=head)], status=2, BASE_SHA=base, HEAD_SHA=head)
            self.assertEqual(result.code, 1, result.log)
            self.assertTrue(result.summary.startswith("### ❌ Gitleaks: 1 leak in 2 commits\n"))
            self.assertIn(f"- **Range:** {self.compared(base, head)}\n", result.summary)
            commit = f"[`{head[:7]}`]({SERVER}/owner/repo/commit/{head})"
            self.assertIn(f"| `test-marker` | `cfg.ini` | 1 | {commit} |\n", result.summary)
        self.repo.git("update-ref", "refs/remotes/origin/Development", base)
        with self.subTest("a created branch"):
            result = self.push("0" * 40, head, REF_NAME="feat/x")
            self.assertEqual(result.code, 0, result.log)
            self.assertIn(
                "This push created the branch `feat/x`, so no earlier commit marks where its new "
                "commits start.",
                result.summary,
            )
            self.assertIn("- **Commits in range:** 2\n", result.summary)
        with self.subTest("a deleted branch"):
            result = self.push(head, "0" * 40)
            self.assertEqual(result.code, 0, result.log)
            self.assertEqual(
                result.summary,
                "### ➖ Gitleaks: nothing to scan\n\n"
                "This push deleted `Development`, so it added no commits to scan.\n",
            )

    def test_a_named_configuration_that_is_missing_stops_the_scan_with_a_summary(self):
        result = self.scan(CONFIG_PATH="ci/gitleaks.toml")
        self.assertEqual(result.code, 1, result.log)
        base = f"[`{self.base[:7]}`]({SERVER}/owner/repo/commit/{self.base})"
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

    def test_a_panic_is_quoted_by_the_line_that_says_why(self):
        # Gitleaks 8.30.1 panics on a rule whose regex does not compile, exiting 2 with no report.
        panic = (
            "panic: regexp: Compile(`(`): error parsing regexp: missing closing ): `(`\n\n"
            "goroutine 1 [running]:\nmain.main()\n\t/gitleaks/main.go:18 +0x9d\n"
        )
        result = self.scan(status=2, log=panic)
        self.assertEqual(result.code, 2, result.log)
        self.assertIn(
            "so the scan did not finish: `` panic: regexp: Compile(`(`): error parsing regexp: "
            "missing closing ): `(` ``",
            result.summary,
        )

    def test_a_pull_request_whose_own_configuration_does_not_load_fails_before_it_can_merge(self):
        # The base's copy would scan it cleanly, and once merged its own copy would stop the scan
        # of every pull request after it, the one that fixes it included.
        head = self.repo.commit({".gitleaks.toml": "BROKEN\n"})
        result = self.scan(HEAD_SHA=head)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(
            "::error file=.gitleaks.toml,title=Secret scan::This pull request's .gitleaks.toml "
            "does not load, so once merged it would stop the scan of every pull request after "
            "it. Gitleaks' log above says why.",
            result.log,
        )
        self.assertEqual(
            result.summary,
            "### ❌ Gitleaks: configuration does not load\n\n"
            "This pull request's `.gitleaks.toml` does not load, so nothing was scanned: `unable "
            "to load gitleaks config, err: While parsing config: toml: expected character ]`. "
            "Once merged, it would stop the scan of every pull request after it.\n",
        )
        self.assertFalse(self.calls.exists())

    def test_a_configuration_that_does_not_load_cannot_run_a_workflow_command(self):
        # Gitleaks' error can quote the configuration, which the pull request wrote.
        head = self.repo.commit({".gitleaks.toml": f"BROKEN\n{INJECTED}\n{FORGED}\n"})
        result = self.scan(HEAD_SHA=head)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(f"{INJECTED}\n{FORGED}\n", result.log)
        # Only stop-commands, the token that resumes them, and the step's own error run.
        ran = commands(result.log)
        self.assertEqual([ran[0], *ran[2:]], ["stop-commands", "error"], ran)
        self.assertRegex(ran[1], r"^[0-9a-f]{32}$")

    def test_a_pull_request_that_removes_the_named_configuration_fails_before_it_can_merge(self):
        base = self.repo.commit({"ci/gitleaks.toml": "[extend]\nuseDefault = true\n"})
        self.repo.git("rm", "-q", "ci/gitleaks.toml")
        self.repo.git("commit", "-q", "-m", "chore: drop the configuration")
        result = self.scan(
            CONFIG_PATH="ci/gitleaks.toml",
            BASE_SHA=base,
            HEAD_SHA=self.repo.git("rev-parse", "HEAD"),
        )
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(
            "::error title=Secret scan::This pull request removes ci/gitleaks.toml, which "
            "config-path names, so once merged it would stop the scan of every pull request "
            "after it.",
            result.log,
        )
        self.assertEqual(
            result.summary,
            "### ❌ Gitleaks: configuration removed\n\n"
            "This pull request removes `ci/gitleaks.toml`, which config-path names, so nothing "
            "was scanned. Once merged, it would stop the scan of every pull request after it, the "
            "one that brings it back included.\n",
        )
        self.assertFalse(self.calls.exists())

    def test_a_base_configuration_that_does_not_load_gives_way_to_the_default_rules(self):
        # Such as one a newer Gitleaks rejects. The default rules are ones no pull request can
        # loosen, so the one that fixes the configuration can merge, and so can one that leaves it.
        base = self.repo.commit({".gitleaks.toml": "BROKEN\n"})
        fixed = self.repo.commit({".gitleaks.toml": "[extend]\nuseDefault = true\n"})
        self.repo.git("switch", "-q", "--detach", base)
        left = self.repo.commit({"c.txt": "c\n"})
        for case, head in (("fixes it", fixed), ("leaves it", left)):
            with self.subTest(case):
                self.repo.git("checkout", "-q", head)
                self.configs.unlink(missing_ok=True)
                result = self.scan(BASE_SHA=base, HEAD_SHA=head)
                self.assertEqual(result.code, 0, result.log)
                self.assertIn(
                    "::warning title=Secret scan::The base commit's .gitleaks.toml does not load, "
                    "so this pull request is scanned with Gitleaks' default rules. Gitleaks' log "
                    "above says why.",
                    result.log,
                )
                self.assertEqual(
                    self.configs.read_text(encoding="utf-8"), "[extend]\nuseDefault = true\n"
                )
                self.assertIn(
                    "- **Configuration:** Gitleaks' default rules, as `.gitleaks.toml` from the "
                    "base commit does not load: `unable to load gitleaks config, err: While "
                    "parsing config: toml: expected character ]`",
                    result.summary,
                )

    def test_a_pull_request_whose_own_configuration_holds_no_rules_fails_before_it_can_merge(self):
        # An allowlist alone, an empty file and one with a title alone each load, and every scan
        # with one finds nothing.
        for config in ("[[allowlists]]\npaths = ['^tests/']\n", "# none\n", 'title = "none"\n'):
            with self.subTest(config):
                head = self.repo.commit({".gitleaks.toml": config})
                result = self.scan(HEAD_SHA=head)
                self.assertEqual(result.code, 1, result.log)
                self.assertIn(
                    "::error file=.gitleaks.toml,title=Secret scan::This pull request's "
                    ".gitleaks.toml holds no rules, so once merged it would fail every push, "
                    "promotion and scheduled scan. Start it with [extend] and useDefault = true, "
                    "which keep Gitleaks' default rules.\n",
                    result.log,
                )
                self.assertEqual(
                    result.summary,
                    "### ❌ Gitleaks: configuration holds no rules\n\n"
                    "This pull request's `.gitleaks.toml` holds no rules, so nothing was scanned. "
                    "Once merged, it would fail every push, promotion and scheduled scan. Start "
                    "it with `[extend]` and `useDefault = true`, which keep Gitleaks' default "
                    "rules.\n",
                )
                self.assertFalse(self.calls.exists())
        # With a rule of its own, it is a configuration like any other.
        head = self.repo.commit({".gitleaks.toml": "[[rules]]\nid = 'test-marker'\n"})
        self.assertEqual(self.scan(HEAD_SHA=head).code, 0)

    def test_a_configuration_whose_rules_cannot_be_counted_is_refused(self):
        # Without a report from Gitleaks, or without a jq that works, nothing shows that a file
        # holds a rule, so the scan does not pass it.
        head = self.repo.commit({".gitleaks.toml": "[[rules]]\nid = 'test-marker'\n"})
        self.assertEqual(self.scan(HEAD_SHA=head).code, 0)
        refused = "::error file=.gitleaks.toml,title=Secret scan::{}.gitleaks.toml holds no rules"
        jq = self.folder / "bin" / "jq"
        for case, env in {"no report": {"FAKE_NO_RULES_REPORT": "1"}, "no jq": {}}.items():
            if case == "no jq":
                jq.write_text("#!/bin/sh\nexit 127\n", encoding="utf-8")
                jq.chmod(0o755)
            with self.subTest(case, scan="pull request"):
                result = self.scan(HEAD_SHA=head, **env)
                self.assertEqual(result.code, 1, result.log)
                self.assertIn(refused.format("This pull request's "), result.log)
            with self.subTest(case, scan="push"):
                result = self.push(self.base, head, **env)
                self.assertEqual(result.code, 1, result.log)
                self.assertIn(refused.format(""), result.log)

    def test_a_checked_out_configuration_that_holds_no_rules_fails_every_other_scan(self):
        head = self.repo.commit({".gitleaks.toml": "[[allowlists]]\npaths = ['^tests/']\n"})
        cases = {
            "the checked-out commit": dict(EVENT="push", BEFORE=self.base, AFTER=head),
            "the checked-out commit on a schedule": dict(EVENT="schedule"),
            "the checked-out merge, which this promotion carries": dict(HEAD_REF="Development"),
        }
        for case, env in cases.items():
            with self.subTest(case):
                result = self.scan(HEAD_SHA=head, **env)
                self.assertEqual(result.code, 1, result.log)
                self.assertEqual(result.outputs, "")
                self.assertIn(
                    "::error file=.gitleaks.toml,title=Secret scan::.gitleaks.toml holds no rules, "
                    "so nothing was scanned. Start it with [extend] and useDefault = true, which "
                    "keep Gitleaks' default rules.\n",
                    result.log,
                )
                self.assertEqual(
                    result.summary,
                    "### ❌ Gitleaks: configuration holds no rules\n\n"
                    f"`.gitleaks.toml` from {case.removesuffix(' on a schedule')} holds no rules, "
                    "so nothing was scanned. Start it with `[extend]` and `useDefault = true`, "
                    "which keep Gitleaks' default rules.\n",
                )
                self.assertFalse(self.calls.exists())

    def test_a_base_configuration_that_holds_no_rules_gives_way_to_the_default_rules(self):
        base = self.repo.commit({".gitleaks.toml": "[[allowlists]]\npaths = ['^tests/']\n"})
        head = self.repo.commit({".gitleaks.toml": "[extend]\nuseDefault = true\n"})
        result = self.scan(BASE_SHA=base, HEAD_SHA=head)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "::warning title=Secret scan::The base commit's .gitleaks.toml holds no rules, so this "
            "pull request is scanned with Gitleaks' default rules. Start it with [extend] and "
            "useDefault = true, which keep Gitleaks' default rules.\n",
            result.log,
        )
        self.assertEqual(self.configs.read_text(encoding="utf-8"), "[extend]\nuseDefault = true\n")
        self.assertIn(
            "- **Configuration:** Gitleaks' default rules, as `.gitleaks.toml` from the base "
            "commit holds no rules\n",
            result.summary,
        )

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
        commit = f"[`{head[:7]}`]({SERVER}/owner/repo/commit/{head})"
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

    def test_the_check_and_each_annotation_are_named_secret_scan(self):
        # The job's name is the second half of the check a ruleset requires,
        # baseline-checks / Secret scan, and each annotation the job writes carries it too.
        out = subprocess.run(
            ["yq", "--output-format=json", ".", str(WORKFLOW_FOLDER / "baseline-checks.yml")],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        job = json.loads(out)["jobs"]["secret-scan"]
        self.assertEqual(job["name"], "Secret scan")
        titles = re.findall(r"title=([^:]*)::", "\n".join(s.get("run", "") for s in job["steps"]))
        self.assertTrue(titles)
        self.assertEqual(set(titles), {"Secret scan"})


# actionlint 1.7.12 prints its version on the first of three lines, and with -format
# '{{json .}}' its errors as one JSON array: [] and exit 0 when clean, exit 1 with errors. It
# leaves out each error whose message an -ignore pattern matches.
FAKE_ACTIONLINT = """
    import json, os, re, sys

    args = sys.argv[1:]
    if args == ["-version"]:
        print("1.7.12\\ninstalled by downloading from release page\\nbuilt with go1.26.1 compiler")
        sys.exit(0)
    said = open(os.environ["FAKE_ACTIONLINT_OUT"], encoding="utf-8").read()
    status = int(os.environ.get("FAKE_ACTIONLINT_STATUS", "0"))
    if status == 1:
        ignored = [args[n + 1] for n, arg in enumerate(args) if arg == "-ignore"]
        left = [e for e in json.loads(said) if not any(re.search(i, e["message"]) for i in ignored)]
        said, status = json.dumps(left), 1 if left else 0
    sys.stdout.write(said)
    sys.stderr.write(os.environ.get("FAKE_ACTIONLINT_LOG", ""))
    sys.exit(status)
"""

# zizmor 1.33.1 prints "zizmor 1.33.1" for --version, its findings as a JSON array with --format
# json, logs each input it audits as "completed ./path", and exits 11 to 14 by the highest
# severity it found.
FAKE_ZIZMOR = """
    import os, sys

    if sys.argv[1:] == ["--version"]:
        print("zizmor 1.33.1")
        sys.exit(0)
    with open(os.environ["FAKE_CALLS"], "a", encoding="utf-8") as calls:
        calls.write(" ".join(sys.argv[1:]) + "\\n")
    sys.stdout.write(open(os.environ["FAKE_ZIZMOR_OUT"], encoding="utf-8").read())
    sys.stderr.write(" INFO zizmor: \\U0001f308 zizmor v1.33.1\\n")
    for path in filter(None, os.environ.get("FAKE_AUDITED", "").split("\\n")):
        sys.stderr.write(f" INFO audit: zizmor: \\U0001f308 completed ./{path}\\n")
    sys.stderr.write(os.environ.get("FAKE_ZIZMOR_LOG", ""))
    sys.exit(int(os.environ.get("FAKE_ZIZMOR_STATUS", "0")))
"""


def lint_error(path, line, kind, message):
    """An error as actionlint 1.7.12 prints it with -format '{{json .}}'."""
    return {
        "message": message,
        "filepath": path,
        "line": line,
        "column": 5,
        "kind": kind,
        "snippet": "on: pushh\n    ^~~~~",
        "end_column": 9,
    }


def location(path, row, annotation, kind="Primary"):
    return {
        "symbolic": {
            "key": {"Local": {"verbatim_path": f"./{path}"}},
            "annotation": annotation,
            "route": {"route": [{"Key": "jobs"}]},
            "feature_kind": "Normal",
            "kind": kind,
        },
        "concrete": {
            "location": {
                "start_point": {"row": row, "column": 8},
                "end_point": {"row": row, "column": 40},
                "offset_span": {"start": 100, "end": 132},
            },
            "feature": "run: echo hi",
            "comments": [],
        },
    }


def finding(ident, path, row, annotation, severity="High", desc="a flaw", ignored=False):
    """A finding as zizmor 1.33.1 prints it with --format json; row counts from 0."""
    return {
        "ident": ident,
        "desc": desc,
        "url": f"https://docs.zizmor.sh/audits/#{ident}",
        "determinations": {"confidence": "High", "severity": severity, "persona": "Regular"},
        "locations": [location(path, row, annotation)],
        "ignored": ignored,
        "fixes": [],
    }


WORKFLOWS = [".github/workflows/.github-push.yml", ".github/workflows/ci.yml"]


@needs_yq
class WorkflowLint(unittest.TestCase):
    """The two tool steps, which keep their annotations and exit codes, and the summary step,
    which writes the job's one heading from what they saved."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.repo = self.folder / "repo"
        for name in WORKFLOWS:
            Path(self.repo, name).parent.mkdir(parents=True, exist_ok=True)
            Path(self.repo, name).write_text("on: push\n", encoding="utf-8")
        self.path = tools(self.folder, actionlint=FAKE_ACTIONLINT, zizmor=FAKE_ZIZMOR)
        self.calls = self.folder / "calls"
        self.steps = {
            name: step("baseline-checks.yml", "workflow-lint", name)[0]
            for name in ("Run actionlint", "Run zizmor", "Summarize the lint")
        }

    def lint(
        self,
        errors=(),
        lint_status=0,
        findings=(),
        audited=WORKFLOWS,
        zizmor_status=0,
        install="success",
        **env,
    ):
        """Runs the job's steps after the install as the job runs them, sharing RUNNER_TEMP: both
        tools run once the install worked, whatever either found, and the summary step runs
        after either."""
        Path(self.folder, "actionlint.out").write_text(json.dumps(list(errors)), encoding="utf-8")
        Path(self.folder, "zizmor.out").write_text(json.dumps(list(findings)), encoding="utf-8")
        temp = tempfile.mkdtemp(dir=self.folder)
        values = {
            "PATH": self.path,
            "RUNNER_TEMP": temp,
            "GH_TOKEN": "",
            "ONLINE": "false",
            "PERSONA": "regular",
            "MIN_SEVERITY": "low",
            "OWNER": "owner",
            "FAKE_CALLS": str(self.calls),
            "FAKE_ACTIONLINT_OUT": str(self.folder / "actionlint.out"),
            "FAKE_ACTIONLINT_STATUS": str(lint_status),
            "FAKE_ZIZMOR_OUT": str(self.folder / "zizmor.out"),
            "FAKE_ZIZMOR_STATUS": str(zizmor_status),
            "FAKE_AUDITED": "\n".join(audited),
            **env,
        }
        runs, outcomes = {}, {"INSTALL": install}
        for key, name in (("ACTIONLINT", "Run actionlint"), ("ZIZMOR", "Run zizmor")):
            if install != "success":
                outcomes[key] = "skipped"
                continue
            runs[key] = run(self.steps[name], values, cwd=self.repo)
            outcomes[key] = "failure" if runs[key].code else "success"
        summary = run(self.steps["Summarize the lint"], {**values, **outcomes}, cwd=self.repo)
        self.assertEqual(summary.code, 0, summary.log)
        return runs, summary.summary, summary.log

    def test_clean_files_pass_with_the_files_tools_and_settings_named(self):
        runs, summary, _ = self.lint(audited=[*WORKFLOWS, "action.yml"])
        self.assertEqual((runs["ACTIONLINT"].code, runs["ZIZMOR"].code), (0, 0))
        self.assertEqual(
            summary,
            "### ✅ Workflow lint: no problems in 3 files\n\n"
            "Checked the GitHub Actions files with actionlint, for syntax and expression errors, "
            "and with zizmor, for security flaws. actionlint also checks each `run:` script with "
            "the runner's shellcheck, whose findings a repository can ignore in "
            "`.github/actionlint.yaml`.\n\n"
            "- **Files checked:** 3\n"
            "- **actionlint:** 1.7.12\n"
            "- **zizmor:** 1.33.1, persona `regular`, minimum severity `low`, offline\n\n"
            "<details><summary>3 files</summary>\n\n"
            "- `.github/workflows/.github-push.yml`\n"
            "- `.github/workflows/ci.yml`\n"
            "- `action.yml`\n\n"
            "</details>\n\n"
            "#### ✅ actionlint: no problems in 2 workflows\n\n"
            "#### ✅ zizmor: no findings in 3 files\n",
        )

    def test_online_audits_show_as_online(self):
        _, summary, _ = self.lint(ONLINE="true", PERSONA="pedantic", MIN_SEVERITY="medium")
        self.assertIn(
            "- **zizmor:** 1.33.1, persona `pedantic`, minimum severity `medium`, online", summary
        )
        self.assertNotIn("--offline", self.calls.read_text(encoding="utf-8"))

    def test_actionlint_errors_fail_its_step_with_their_annotations_and_fill_a_table(self):
        errors = [
            lint_error(WORKFLOWS[1], 1, "events", 'unknown Webhook event "pushh"'),
            lint_error(WORKFLOWS[1], 6, "expression", '"github.event.issue.title" is untrusted'),
        ]
        runs, summary, _ = self.lint(errors=errors, lint_status=1)
        self.assertEqual(runs["ACTIONLINT"].code, 1)
        self.assertIn(
            "::error file=.github/workflows/ci.yml,line=1,col=5,title=actionlint (events)::"
            'unknown Webhook event "pushh"\n',
            runs["ACTIONLINT"].log,
        )
        self.assertIn("actionlint found errors; see the annotations.", runs["ACTIONLINT"].log)
        self.assertTrue(summary.startswith("### ❌ Workflow lint: 2 problems in 1 file\n"))
        self.assertNotIn("did not run", summary)
        self.assertIn(
            "#### ❌ actionlint: 2 problems in 1 file\n\n"
            "| File | Line | Rule | Message |\n| --- | ---: | --- | --- |\n"
            '| `.github/workflows/ci.yml` | 1 | `events` | unknown Webhook event "pushh" |\n'
            '| `.github/workflows/ci.yml` | 6 | `expression` | "github\\.event\\.issue\\.title" '
            "is untrusted |\n",
            summary,
        )
        self.assertIn("- **zizmor:** 1.33.1, persona `regular`", summary)
        self.assertTrue(summary.endswith("#### ✅ zizmor: no findings in 2 files\n"))

    def test_zizmor_runs_after_actionlint_finds_errors_so_one_run_shows_what_both_found(self):
        # Without a status function in its condition, a step does not run after a failed one.
        self.assertEqual(
            job_steps("workflow-lint")["Run zizmor"].get("if"),
            "${{ !cancelled() && steps.install.outcome == 'success' }}",
        )
        errors = [lint_error(WORKFLOWS[1], 1, "events", 'unknown Webhook event "pushh"')]
        findings = [finding("artipacked", "action.yml", 4, "no persist-credentials")]
        _, summary, _ = self.lint(errors=errors, lint_status=1, findings=findings, zizmor_status=14)
        self.assertTrue(summary.startswith("### ❌ Workflow lint: 2 problems in 2 files\n"))
        self.assertIn("#### ❌ actionlint: 1 problem in 1 file\n", summary)
        self.assertIn("#### ❌ zizmor: 1 finding in 1 file\n", summary)

    def test_syntax_the_pinned_actionlint_predates_passes_and_a_misspelling_of_it_fails(self):
        # Each message is one actionlint 1.7.12 gives, cut after the words a pattern can match.
        key = 'unexpected key "{}" for "{}" section. expected one of "concurrency", "defaults"'
        action = (
            'specifying action "{}" in invalid format because ref is missing. available formats'
        )
        called = 'reusable workflow call "{}" at "uses" is not following the format "owner/repo/'
        cases = {
            "vulnerability-alerts": 'unknown permission scope "vulnerability-alerts"',
            "cache-mode of a workflow": key.format("cache-mode", "workflow"),
            "cache-mode of a job": key.format("cache-mode", "job"),
            "the queue of a concurrency group": key.format("queue", "concurrency"),
            "the repository's own action": action.format("$/.github/actions/setup"),
            "the repository's own workflow": called.format("$/.github/workflows/build.yml"),
        }
        for case, message in cases.items():
            with self.subTest(case):
                errors = [lint_error(WORKFLOWS[1], 7, "syntax-check", message)]
                runs, summary, _ = self.lint(errors=errors, lint_status=1)
                self.assertEqual(runs["ACTIONLINT"].code, 0, runs["ACTIONLINT"].log)
                self.assertIn("#### ✅ actionlint: no problems in 2 workflows\n", summary)
        refused = {
            "a misspelled key": key.format("cache-mod", "job"),
            "the key of a step": key.format("cache-mode", "step"),
            "the queue of a job": key.format("queue", "job"),
            "another repository's action without a ref": action.format("actions/checkout"),
            "another repository's workflow without a ref": called.format("o/r/.github/w.yml"),
        }
        for case, message in refused.items():
            with self.subTest(case):
                errors = [lint_error(WORKFLOWS[1], 7, "syntax-check", message)]
                runs, _, _ = self.lint(errors=errors, lint_status=1)
                self.assertEqual(runs["ACTIONLINT"].code, 1, runs["ACTIONLINT"].log)

    def test_a_cache_mode_that_github_does_not_take_fails_at_its_line(self):
        # actionlint does not know the key, and zizmor skips a workflow with another value, so a
        # wrong one would leave the workflow unaudited under a passing check.
        workflow = "on: push\n{}jobs:\n  a:\n{}    runs-on: ubuntu-24.04\n"
        caller = (
            "on: push\njobs:\n  a:\n    cache-mode: {}\n    uses: o/r/.github/workflows/b.yml@v1\n"
        )
        path = Path(self.repo, WORKFLOWS[1])
        for value in ("none", "read", "write", "write-only", '"none" # why', ">-\n      none"):
            for text in (
                workflow.format(f"cache-mode: {value}\n", ""),
                workflow.format("", f"    cache-mode: {value}\n"),
                caller.format(value),
            ):
                with self.subTest(text):
                    path.write_text(text, encoding="utf-8")
                    runs, summary, _ = self.lint()
                    self.assertEqual(runs["ACTIONLINT"].code, 0, runs["ACTIONLINT"].log)
                    self.assertIn("#### ✅ actionlint: no problems in 2 workflows\n", summary)
        wrong = {
            "no-cache": "no-cache",
            "read-write": "read-write",
            "true": "true",
            "": "empty",
            "''": "empty",
            "[none]": '["none"]',
            "${{ inputs.mode }}": "${{ inputs.mode }}",
            "\n      no-cache": "no-cache",
        }
        for value, given in wrong.items():
            for line, text in (
                (2, workflow.format(f"cache-mode: {value}\n", "")),
                (4, workflow.format("", f"    cache-mode: {value}\n")),
                (4, caller.format(value)),
            ):
                with self.subTest(text):
                    path.write_text(text, encoding="utf-8")
                    runs, summary, _ = self.lint()
                    self.assertEqual(runs["ACTIONLINT"].code, 1, runs["ACTIONLINT"].log)
                    self.assertIn(
                        f"::error file={WORKFLOWS[1]},line={line},title=cache-mode::cache-mode is "
                        f"{given}, and GitHub takes only none, read, write or write-only\n",
                        runs["ACTIONLINT"].log,
                    )
                    self.assertIn("#### ❌ actionlint: 1 problem in 1 file\n", summary)
                    self.assertIn(f"| `{WORKFLOWS[1]}` | {line} | `cache-mode` | ", summary)

    def test_the_words_cache_mode_elsewhere_in_a_workflow_are_no_key(self):
        text = "on: push\n# cache-mode: x\njobs:\n  a:\n    steps:\n      - run: 'cache-mode: x'\n"
        Path(self.repo, WORKFLOWS[1]).write_text(text, encoding="utf-8")
        runs, _, _ = self.lint()
        self.assertEqual(runs["ACTIONLINT"].code, 0, runs["ACTIONLINT"].log)

    def test_a_workflow_yq_cannot_read_fails_only_where_it_may_hold_a_cache_mode(self):
        # The runner's yq refuses some YAML that GitHub reads.
        yq = self.folder / "bin" / "yq"
        yq.write_text("#!/bin/sh\necho 'Error: bad value' >&2\nexit 1\n", encoding="utf-8")
        yq.chmod(0o755)
        runs, _, _ = self.lint()
        self.assertEqual(runs["ACTIONLINT"].code, 0, runs["ACTIONLINT"].log)
        Path(self.repo, WORKFLOWS[1]).write_text("cache-mode: none\n", encoding="utf-8")
        runs, _, _ = self.lint()
        self.assertEqual(runs["ACTIONLINT"].code, 1, runs["ACTIONLINT"].log)
        said = "yq cannot read this workflow, so its cache-mode is not checked: Error: bad value\n"
        self.assertIn(
            f"::error file={WORKFLOWS[1]},line=1,title=cache-mode::{said}", runs["ACTIONLINT"].log
        )
        # Where actionlint has failed the workflow, its error is the one to fix.
        errors = [lint_error(WORKFLOWS[1], 1, "syntax-check", "could not parse as YAML")]
        runs, _, _ = self.lint(errors=errors, lint_status=1)
        self.assertEqual(runs["ACTIONLINT"].code, 1, runs["ACTIONLINT"].log)
        self.assertNotIn("title=cache-mode", runs["ACTIONLINT"].log)

    def test_zizmor_findings_keep_its_exit_code_and_annotations_and_fill_a_table(self):
        injection = finding(
            "template-injection",
            WORKFLOWS[1],
            9,
            "may expand into attacker-controllable code",
            desc="code injection via template expansion",
        )
        # The primary location gives the line, wherever it sits in the list.
        injection["locations"].insert(0, location(WORKFLOWS[1], 2, "this trigger", "Related"))
        findings = [
            injection,
            finding("artipacked", "action.yml", 4, "no persist-credentials", severity="Medium"),
            finding("obfuscation", "action.yml", 7, "obfuscated", severity="Informational"),
            finding("unpinned-uses", "action.yml", 5, "not pinned", ignored=True),
        ]
        runs, summary, _ = self.lint(findings=findings, zizmor_status=14)
        self.assertEqual(runs["ZIZMOR"].code, 14)
        self.assertIn(
            "::error file=.github/workflows/ci.yml,line=10,title=template-injection::ci.yml:10: "
            "code injection via template expansion: may expand into attacker-controllable code\n"
            "::warning file=action.yml,line=5,title=artipacked::action.yml:5: a flaw: "
            "no persist-credentials\n"
            "::notice file=action.yml,line=8,title=obfuscation::action.yml:8: a flaw: obfuscated\n",
            runs["ZIZMOR"].log,
        )
        self.assertNotIn("unpinned-uses", runs["ZIZMOR"].log + summary)
        self.assertTrue(summary.startswith("### ❌ Workflow lint: 3 problems in 2 files\n"))
        self.assertIn(
            "#### ❌ zizmor: 3 findings in 2 files\n\n"
            "| File | Line | Rule | Message |\n| --- | ---: | --- | --- |\n"
            "| `.github/workflows/ci.yml` | 10 | `template-injection` (high) | code injection via "
            "template expansion: may expand into attacker\\-controllable code |\n"
            "| `action.yml` | 5 | `artipacked` (medium) | a flaw: no persist\\-credentials |\n"
            "| `action.yml` | 8 | `obfuscation` (informational) | a flaw: obfuscated |\n",
            summary,
        )
        self.assertIn("#### ✅ actionlint: no problems in 2 workflows", summary)

    def test_findings_past_fifty_are_counted_and_every_one_is_listed_in_the_log(self):
        findings = [finding("excessive-permissions", f"a{n}/action.yml", 0, "x") for n in range(55)]
        _, summary, log = self.lint(findings=findings, zizmor_status=14)
        self.assertEqual(summary.count("| `excessive-permissions` (high) |"), 50)
        self.assertIn("\n…and 5 more, listed in the log.\n", summary)
        self.assertIn("zizmor found:\n", log)
        self.assertIn("- a54/action.yml:1: excessive-permissions: a flaw: x\n", log)

    def test_the_lists_in_the_log_cannot_run_a_workflow_command(self):
        # A name can hold a line break, which the lists escape, and the runner also reads ##[
        # anywhere in a line as a command, so commands stay stopped while each list prints.
        names = [f".github/workflows/w{n}.yml" for n in range(49)]
        names += [f".github/workflows/{INJECTED}.yml", f".github/workflows/{FORGED}.yml"]
        for name in names:
            Path(self.repo, name).write_text("on: push\n", encoding="utf-8")
        errors = [lint_error(name, 1, "syntax-check", f"{INJECTED} {FORGED}") for name in names]
        runs, _, log = self.lint(errors=errors, lint_status=1)
        message = f"y\\x0a::warning title=Injected::x {FORGED}"
        for shown in ("y\\x0a::warning title=Injected::x", FORGED):
            self.assertIn(f"\n- .github/workflows/{shown}.yml\n", log)
            self.assertIn(f"\n- .github/workflows/{shown}.yml:1: syntax-check: {message}\n", log)
        # Each list runs only stop-commands, then the token that resumes them, a new one each time.
        ran = commands(log)
        self.assertEqual(len(ran), 4, ran)
        self.assertEqual(ran[0::2], ["stop-commands", "stop-commands"], ran)
        for token in ran[1::2]:
            self.assertRegex(token, r"^[0-9a-f]{32}$")
        self.assertNotEqual(ran[1], ran[3])
        # actionlint runs with commands stopped, and its annotations run after them.
        ran = commands(runs["ACTIONLINT"].log)
        self.assertEqual([ran[0], *ran[2:]], ["stop-commands", *["error"] * 51], ran)

    def test_the_tools_logs_cannot_run_a_workflow_command(self):
        # zizmor logs each file it audits by name, and a name can hold a line break or ##[.
        completed = "".join(
            f" INFO audit: zizmor: \U0001f308 completed ./.github/workflows/{name}.yml\n"
            for name in (INJECTED, FORGED)
        )
        runs, _, _ = self.lint(
            FAKE_ACTIONLINT_LOG=f"{INJECTED}\n{FORGED}\n", FAKE_ZIZMOR_LOG=completed
        )
        tokens = []
        for key, said in (("ACTIONLINT", f"{INJECTED}\n{FORGED}\n"), ("ZIZMOR", completed)):
            with self.subTest(key):
                self.assertEqual(runs[key].code, 0, runs[key].log)
                self.assertIn(said, runs[key].log)
                # Only stop-commands and the token that resumes them run.
                ran = commands(runs[key].log)
                self.assertEqual(len(ran), 2, ran)
                self.assertEqual(ran[0], "stop-commands", ran)
                self.assertRegex(ran[1], r"^[0-9a-f]{32}$")
                tokens.append(ran[1])
        self.assertNotEqual(*tokens)

    def test_more_than_fifty_files_are_cut_in_the_list_and_listed_in_the_log(self):
        audited = [f"a{n:02}/action.yml" for n in range(53)]
        _, summary, log = self.lint(audited=audited)
        self.assertIn("<details><summary>55 files</summary>", summary)
        self.assertEqual(summary.count("\n- `"), 50)
        self.assertIn("\n…and 5 more, listed in the log.\n\n</details>", summary)
        self.assertIn("Files checked:\n", log)
        self.assertIn("- a52/action.yml\n", log)

    def test_a_workflow_zizmor_could_not_read_is_a_warning(self):
        _, summary, _ = self.lint(audited=WORKFLOWS[:1])
        self.assertTrue(
            summary.startswith("### ⚠️ Workflow lint: no problems, 1 workflow not audited\n")
        )
        self.assertIn(
            "#### ⚠️ zizmor: no findings, 1 workflow not audited\n\n"
            "zizmor could not read `.github/workflows/ci.yml`, so it did not audit that workflow; "
            "its log says why.\n",
            summary,
        )

    def test_a_bad_setting_stops_zizmor_and_the_summary_names_it(self):
        runs, summary, _ = self.lint(PERSONA="everyone")
        self.assertEqual(runs["ZIZMOR"].code, 1)
        self.assertIn(
            "::error title=Workflow lint::zizmor-persona must be regular, pedantic or auditor.",
            runs["ZIZMOR"].log,
        )
        self.assertFalse(self.calls.exists())
        self.assertTrue(summary.startswith("### ❌ Workflow lint: could not finish\n"))
        self.assertIn("zizmor could not finish, so the check is not complete.", summary)
        self.assertIn(
            "#### ❌ zizmor: could not finish\n\n"
            "zizmor stopped: `zizmor-persona must be regular, pedantic or auditor.`\n",
            summary,
        )

    def test_a_tool_that_fails_to_run_says_why(self):
        runs, summary, _ = self.lint(
            lint_status=3,
            FAKE_ACTIONLINT_LOG="could not read config file .github/actionlint.yaml\n",
        )
        self.assertEqual(runs["ACTIONLINT"].code, 1)
        self.assertIn("actionlint failed with exit code 3.", runs["ACTIONLINT"].log)
        self.assertTrue(summary.startswith("### ❌ Workflow lint: could not finish\n"))
        self.assertIn(
            "#### ❌ actionlint: could not finish\n\n"
            "actionlint stopped: `could not read config file .github/actionlint.yaml`\n",
            summary,
        )
        runs, summary, _ = self.lint(
            audited=[],
            zizmor_status=3,
            FAKE_ZIZMOR_LOG="fatal: no audit was performed\nerror: no inputs collected\n",
        )
        self.assertEqual(runs["ZIZMOR"].code, 3)
        self.assertIn("zizmor stopped: `error: no inputs collected`", summary)

    def test_a_file_the_zizmor_step_cannot_read_stops_it_and_the_summary_says_so(self):
        # The zizmor step reads each workflow itself, for calls to .github, so it stops on one that
        # is not UTF-8 even where zizmor finishes.
        Path(self.repo, ".github/workflows/latin-1.yml").write_bytes(b"# \xe9\non: push\n")
        runs, summary, _ = self.lint()
        self.assertEqual(runs["ZIZMOR"].code, 1)
        self.assertTrue(summary.startswith("### ❌ Workflow lint: could not finish\n"))
        self.assertIn(
            "#### ❌ zizmor: could not finish\n\n"
            "The Run zizmor step could not read `.github/workflows/latin-1.yml`, so it could not "
            "check the calls to the owner's `.github` in it: `'utf-8' codec can't decode byte "
            "0xe9 in position 2: invalid continuation byte`\n",
            summary,
        )
        self.assertNotIn("zizmor stopped", summary)

    def test_each_file_the_zizmor_step_cannot_read_is_named_in_an_annotation_and_the_summary(self):
        # A name can hold a percent sign, a comma, a colon or a line break, which the annotation
        # escapes, so it names the file and runs no other workflow command.
        for name in (".github/workflows/50%,x.yml", f".github/workflows/{INJECTED}.yml"):
            Path(self.repo, name).write_bytes(b"# \xe9\non: push\n")
        runs, summary, _ = self.lint()
        self.assertEqual(runs["ZIZMOR"].code, 1)
        error = "'utf-8' codec can't decode byte 0xe9 in position 2: invalid continuation byte"
        for name, shown in (
            (".github/workflows/50%25%2Cx.yml", ".github/workflows/50%25,x.yml"),
            (
                ".github/workflows/y%0A%3A%3Awarning title=Injected%3A%3Ax.yml",
                ".github/workflows/y%0A::warning title=Injected::x.yml",
            ),
        ):
            self.assertIn(
                f"::error file={name},title=Workflow lint::The Run zizmor step could not read "
                f"{shown}, so it could not check the calls to the owner's .github in it: {error}\n",
                runs["ZIZMOR"].log,
            )
        # Commands resume once zizmor has run, and then only the two annotations run.
        ran = commands(runs["ZIZMOR"].log)
        self.assertEqual([ran[0], *ran[2:]], ["stop-commands", "error", "error"], ran)
        self.assertIn(
            "#### ❌ zizmor: could not finish\n\n"
            "The Run zizmor step could not read `.github/workflows/50%,x.yml`, so it could not "
            f"check the calls to the owner's `.github` in it: `{error}`\n\n"
            "The Run zizmor step could not read `.github/workflows/y ::warning "
            "title=Injected::x.yml`, so it could not check the calls to the owner's `.github` in "
            f"it: `{error}`\n",
            summary,
        )

    def test_a_file_the_zizmor_step_cannot_read_is_named_after_zizmor_s_error_on_it(self):
        # zizmor stops on a workflow that is not UTF-8, and the line of its error that the summary
        # quotes does not name the file.
        Path(self.repo, ".github/workflows/latin-1.yml").write_bytes(b"# \xe9\non: push\n")
        runs, summary, _ = self.lint(
            audited=[],
            zizmor_status=1,
            FAKE_ZIZMOR_LOG="fatal: no audit was performed\n"
            "failed to load file://./.github/workflows/latin-1.yml as workflow\n\n"
            "Caused by:\n"
            "    0: I/O error: stream did not contain valid UTF-8\n"
            "    1: stream did not contain valid UTF-8\n",
        )
        self.assertEqual(runs["ZIZMOR"].code, 1)
        self.assertIn(
            "#### ❌ zizmor: could not finish\n\n"
            "zizmor stopped: `1: stream did not contain valid UTF-8`\n\n"
            "The Run zizmor step could not read `.github/workflows/latin-1.yml`, so it could not "
            "check the calls to the owner's `.github` in it: `'utf-8' codec can't decode byte "
            "0xe9 in position 2: invalid continuation byte`\n",
            summary,
        )

    def test_a_file_the_zizmor_step_cannot_read_is_named_when_zizmor_stops_on_its_settings(self):
        # zizmor stops on a bad configuration before it reads any file, and skips a file that git
        # ignores, but the zizmor step reads every action.
        Path(self.repo, ".gitignore").write_text("ignored/\n", encoding="utf-8")
        Path(self.repo, ".github/zizmor.yml").write_text("rules: [not a map\n", encoding="utf-8")
        Path(self.repo, "ignored").mkdir()
        Path(self.repo, "ignored/action.yml").write_bytes(b"# \xe9\nruns:\n  using: composite\n")
        runs, summary, _ = self.lint(
            audited=[],
            zizmor_status=1,
            FAKE_ZIZMOR_LOG="fatal: no audit was performed\nerror: configuration error in .\n",
        )
        self.assertEqual(runs["ZIZMOR"].code, 1)
        self.assertIn(
            "#### ❌ zizmor: could not finish\n\n"
            "zizmor stopped: `error: configuration error in .`\n\n"
            "The Run zizmor step could not read `ignored/action.yml`, so it could not check the "
            "calls to the owner's `.github` in it: `'utf-8' codec can't decode byte 0xe9 in "
            "position 2: invalid continuation byte`\n",
            summary,
        )

    def test_a_step_that_stops_before_it_saves_its_results_could_not_finish(self):
        temp = Path(tempfile.mkdtemp(dir=self.folder))
        # A file where the steps keep their results stops the first one before it saves any.
        Path(temp, "workflow-lint").write_text("", encoding="utf-8")
        runs, summary, _ = self.lint(RUNNER_TEMP=str(temp))
        self.assertEqual(runs["ACTIONLINT"].code, 1)
        self.assertTrue(summary.startswith("### ❌ Workflow lint: could not finish\n"))
        self.assertIn(
            "#### ❌ actionlint: could not finish\n\n"
            "Its step stopped before it saved what actionlint found; the step's log says why.\n",
            summary,
        )
        self.assertTrue(
            summary.endswith(
                "#### ❌ zizmor: could not finish\n\nIts step stopped before it "
                "saved what zizmor found; the step's log says why.\n"
            )
        )

    def test_a_failed_install_says_neither_tool_ran(self):
        _, summary, _ = self.lint(install="failure")
        self.assertTrue(summary.startswith("### ❌ Workflow lint: could not finish\n"))
        self.assertIn(
            "Installing them failed, so neither ran; the log of that step says why.", summary
        )
        self.assertIn("- **Files checked:** 0\n- **actionlint:** not run\n", summary)
        self.assertIn("#### ➖ actionlint: not run\n\n#### ➖ zizmor: not run\n", summary)

    def test_without_workflow_files_actionlint_has_nothing_to_lint(self):
        for name in WORKFLOWS:
            Path(self.repo, name).unlink()
        runs, summary, _ = self.lint(audited=["action.yml"])
        self.assertEqual(runs["ACTIONLINT"].code, 0)
        self.assertTrue(summary.startswith("### ✅ Workflow lint: no problems in 1 file\n"))
        self.assertIn(
            "#### ➖ actionlint: no workflow files\n\n"
            "There are no workflow files, so there was nothing to lint.\n",
            summary,
        )

    def test_workflow_files_only_in_a_subfolder_are_still_linted(self):
        # Given no files, actionlint lints every .yml and .yaml under .github/workflows, nested
        # ones and those in a hidden folder too, so finding only those is not finding none.
        for name in WORKFLOWS:
            Path(self.repo, name).unlink()
        for name in (".github/workflows/release/ci.yml", ".github/workflows/.drafts/ci.yaml"):
            Path(self.repo, name).parent.mkdir()
            Path(self.repo, name).write_text("on: pushh\n", encoding="utf-8")
            with self.subTest(name):
                errors = [lint_error(name, 1, "events", 'unknown Webhook event "pushh"')]
                runs, summary, _ = self.lint(errors=errors, lint_status=1, audited=[name])
                self.assertEqual(runs["ACTIONLINT"].code, 1)
                self.assertIn(
                    f"::error file={name},line=1,col=5,title=actionlint (events)::",
                    runs["ACTIONLINT"].log,
                )
                self.assertTrue(summary.startswith("### ❌ Workflow lint: 1 problem in 1 file\n"))
                self.assertIn(f"- `{name}`\n", summary)
            Path(self.repo, name).unlink()
            Path(self.repo, name).parent.rmdir()

    def test_hostile_names_come_out_escaped_in_the_summary_and_the_annotations(self):
        findings = [finding("template-injection", HOSTILE, 0, HOSTILE)]
        runs, summary, _ = self.lint(findings=findings, zizmor_status=14)
        self.assertIn(
            "::error file=x](https%3A//evil.example)|<img src=x>@someone`,line=1,"
            "title=template-injection::",
            runs["ZIZMOR"].log,
        )
        self.assertIn(
            f"| {SHOWN_CELL} | 1 | `template-injection` (high) | a flaw: x\\]\\(https\\://evil\\.example"
            "\\)\\|\\<img src=x\\>\\@someone\\` |",
            summary,
        )
        self.assertTrue(only_as_code(summary), summary)


HYGIENE = {
    "REQUIRED": "README.md\n.gitignore",
    "NEVER": "**/node_modules/**\n**/.env",
    "ALLOWED": "**/.env.example",
    "MAX_BYTES": "1000",
    "EVENT": "push",
    "NUMBER": "",
    "BASE_REF": "",
    "REF_NAME": "Development",
    "REPOSITORY": "owner/repo",
    "SERVER": SERVER,
}

GOOD = {
    "README.md": "# Repository\n",
    ".gitignore": "*.log\n",
    ".gitattributes": "* text=auto eol=lf\n",
    ".editorconfig": "root = true\n\n[*]\ncharset = utf-8\nend_of_line = lf\n"
    "insert_final_newline = true\ntrim_trailing_whitespace = true\n",
}


@needs_yq
class RepositoryHygiene(unittest.TestCase):
    """The one step that checks the repository and writes the job's summary."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.repo = Repo(self.folder / "repo")
        self.script, _ = step("baseline-checks.yml", "hygiene", "Check the repository")

    def check(self, cwd=None, **env):
        return run(self.script, {**HYGIENE, **env}, cwd=cwd or self.repo.path)

    def store_as_is(self, files):
        """Commits files with their bytes as they are, as Git holds a file committed before the
        attributes that would convert it, until it is renormalized."""
        for name, content in files.items():
            (self.repo.path / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo.path / name).write_bytes(content)
            blob = self.repo.git("hash-object", "-w", "--no-filters", name)
            self.repo.git("update-index", "--add", "--cacheinfo", f"100644,{blob},{name}")
        self.repo.git("commit", "-q", "-m", "chore: change")

    def problems(self, result):
        """The problems a run annotated, as (file, message), in the order it found them."""
        return re.findall(
            r"^::error file=([^,]+)(?:,line=\d+)?,title=Repository hygiene::(.*)$",
            result.log,
            re.MULTILINE,
        )

    def test_a_clean_commit_passes_and_names_the_commit_and_the_limits(self):
        head = self.repo.commit(GOOD)
        result = self.check()
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ✅ Repository hygiene: no problems in 4 files\n\n"
            f"Checked the files Git tracks in commit [`{head[:7]}`]({SERVER}/owner/repo/commit/"
            f"{head}) on `Development` against the Repository Hygiene rules.\n\n"
            "- **Files tracked:** 4\n"
            "- **Required at the root:** `README.md`, `.gitignore`\n"
            "- **Never committed:** `**/node_modules/**`, `**/.env`, except `**/.env.example`\n"
            "- **Size limit:** 1,000 bytes a file, unless Git LFS holds it\n",
        )

    def test_a_line_with_a_comma_is_warned_about(self):
        # Each line is one entry, so a comma most likely joins two, which as one match nothing.
        self.repo.commit(GOOD)
        result = self.check(
            REQUIRED="README.md, .gitignore",
            NEVER="**/node_modules/**\n**/.env,**/50%.log",
            ALLOWED="**/.env.example, **/.env.sample",
        )
        for name, line, noun in (
            ("required-files", "README.md, .gitignore", "file"),
            ("never-committed", "**/.env,**/50%25.log", "glob"),
            ("allowed-committed", "**/.env.example, **/.env.sample", "glob"),
        ):
            self.assertIn(
                f"::warning title=Repository hygiene::The {name} line '{line}' holds a comma, "
                f"but each line is one {noun}. Write one {noun} a line.\n",
                result.log,
            )
        self.assertEqual(result.log.count("holds a comma"), 3, result.log)

    def test_on_a_pull_request_it_names_the_merge_commit_it_checked(self):
        head = self.repo.commit(GOOD)
        result = self.check(EVENT="pull_request", NUMBER="12", BASE_REF="Development")
        self.assertIn(
            f"Checked the files Git tracks in the merge commit `{head[:7]}` of pull request "
            f"[#12]({SERVER}/owner/repo/pull/12) into `Development` against the Repository "
            "Hygiene rules.",
            result.summary,
        )

    def test_problems_fail_with_their_annotations_and_a_table(self):
        files = {**GOOD, ".gitattributes": "# Shell scripts\n*.sh text eol=lf\n"}
        del files["README.md"]
        files["node_modules/pkg/index.js"] = "x\n"
        files["big.txt"] = "x" * 2000
        files["notes.txt"] = "a\r\nb\r\n"
        self.repo.commit(files)
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(
            "::error file=.gitattributes,line=2,title=Repository hygiene::"
            "the first rule must be '* text=auto eol=lf'",
            result.log,
        )
        self.assertTrue(
            result.summary.startswith("### ❌ Repository hygiene: 5 problems in 5 files\n")
        )
        self.assertIn(
            "#### Problems (5)\n\n| File | Line | Problem |\n| --- | ---: | --- |\n"
            "| `README.md` |  | README\\.md is missing from the repository's root |\n"
            "| `.gitattributes` | 2 | the first rule must be '\\* text=auto eol=lf' |\n"
            "| `node_modules/pkg/index.js` |  | is never committed: dependency folders, local "
            "environment and OS files stay out of Git |\n"
            "| `big.txt` |  | is 2,000 bytes, over 1,000: a release asset, Git LFS or storage "
            "outside Git holds it\\. For text the source needs, such as a lockfile, raise "
            "max\\-file\\-bytes |\n"
            "| `notes.txt` |  | is stored with CRLF line endings; text files are stored with "
            "LF |\n",
            result.summary,
        )

    def test_a_file_whose_attributes_unset_text_keeps_its_line_endings(self):
        # binary unsets text, as -text does, so Git stores the file's bytes as they are, CRLF or
        # mixed, and renormalizing would change nothing. A text file stored with CRLF still fails.
        attributes = "* text=auto eol=lf\n*.svg binary\n*.csv -text\n"
        self.repo.commit(
            {
                **GOOD,
                ".gitattributes": attributes,
                "logo.svg": "<svg>\r\n</svg>\r\n",
                "data.csv": "a,b\r\nc,d\n",
            }
        )
        self.store_as_is({"notes.txt": b"a\r\nb\r\n"})
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        crlf = "is stored with CRLF line endings; text files are stored with LF"
        self.assertEqual(self.problems(result), [("notes.txt", crlf)])
        self.assertTrue(
            result.summary.startswith("### ❌ Repository hygiene: 1 problem in 1 file\n")
        )

    def test_a_file_whose_attributes_set_eol_crlf_may_be_stored_with_crlf(self):
        # A file that must keep CRLF takes text eol=crlf, which Git stores with LF. One that Git
        # still stores with CRLF, from before its rule came, passes too.
        attributes = "* text=auto eol=lf\n*.bat text eol=crlf\n"
        self.repo.commit({**GOOD, ".gitattributes": attributes, "run.bat": "@echo off\r\n"})
        self.store_as_is({"old.bat": b"@echo off\r\n"})
        stored = self.repo.git("ls-files", "--eol", "run.bat", "old.bat").splitlines()
        self.assertEqual([line.split()[0] for line in stored], ["i/crlf", "i/lf"], stored)
        result = self.check()
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ✅ Repository hygiene: no problems in 6 files\n")
        )

    def test_a_readme_directly_in_dot_github_fails(self):
        # GitHub shows the first README it finds in .github/, the root, then docs/, in any case and
        # with any extension or none, so one directly in .github/ shows in place of the root's. One
        # in docs/ shows only when the root has none, and one deeper in .github/ never shows.
        self.repo.commit(
            {
                **GOOD,
                ".github/README.md": "# Repository\n",
                ".github/readme": "Repository\n",
                ".github/ISSUE_TEMPLATE/README.md": "# Forms\n",
                "docs/README.md": "# Documentation\n",
            }
        )
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        readme = "a README belongs at the root; GitHub would show this one in place of the root's"
        self.assertEqual(
            self.problems(result), [(".github/README.md", readme), (".github/readme", readme)]
        )
        self.assertIn(
            "| `.github/README.md` |  | a README belongs at the root; GitHub would show this one "
            "in place of the root's |\n",
            result.summary,
        )

    def test_a_codeowners_in_dot_github_or_docs_fails(self):
        # GitHub reads the first CODEOWNERS it finds in .github/, the root, then docs/, so one in
        # .github/ takes the root's place, and one in docs/ is never read.
        owners = "* @owner\n"
        self.repo.commit(
            {**GOOD, "CODEOWNERS": owners, ".github/CODEOWNERS": owners, "docs/CODEOWNERS": owners}
        )
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        placed = (
            "CODEOWNERS belongs at the root alone; GitHub would read this copy first or ignore it"
        )
        self.assertEqual(
            self.problems(result), [(".github/CODEOWNERS", placed), ("docs/CODEOWNERS", placed)]
        )

    def test_a_tracked_file_an_ignore_rule_matches_fails(self):
        # Git keeps tracking a file added before its ignore rule, or added with --force. A file a
        # ! rule takes back out of the ignore rules passes.
        self.repo.commit({**GOOD, ".gitignore": "*.log\n!keep.log\n", "keep.log": "kept\n"})
        (self.repo.path / "debug.log").write_text("debug\n", encoding="utf-8")
        self.repo.git("add", "--force", "debug.log")
        self.repo.git("commit", "-q", "-m", "chore: change")
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            self.problems(result), [("debug.log", "is tracked although an ignore rule matches it")]
        )

    def test_an_allowed_committed_glob_keeps_a_file_never_committed_matches(self):
        # A never-committed glob that starts with **/ matches at any depth, and an allowed-committed
        # glob takes a file back out, such as the committed .env.example that names each variable.
        self.repo.commit(
            {
                **GOOD,
                ".env": "TOKEN=x\n",
                ".env.example": "TOKEN=\n",
                "app/.env.local": "TOKEN=x\n",
                "app/.env.example": "TOKEN=\n",
            }
        )
        result = self.check(NEVER="**/.env*", ALLOWED="**/.env.example")
        self.assertEqual(result.code, 1, result.log)
        never = (
            "is never committed: dependency folders, local environment and OS files stay out of Git"
        )
        self.assertEqual(self.problems(result), [(".env", never), ("app/.env.local", never)])

    def test_a_file_git_lfs_holds_is_measured_by_its_pointer(self):
        # Git LFS keeps a file's content outside Git, which holds a small pointer in its place, so
        # the size limit reads the pointer, even where the checkout fetched the content. A file Git
        # holds itself over the limit still fails.
        attributes = "* text=auto eol=lf\n*.bin filter=lfs diff=lfs merge=lfs -text\n"
        self.repo.commit({**GOOD, ".gitattributes": attributes, "big.txt": "x" * 2000})
        pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{'a' * 64}\nsize 5000\n"
        self.store_as_is({"video.bin": pointer.encode()})
        (self.repo.path / "video.bin").write_bytes(b"\0" * 5000)
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        over = (
            "is 2,000 bytes, over 1,000: a release asset, Git LFS or storage outside Git holds it. "
            "For text the source needs, such as a lockfile, raise max-file-bytes"
        )
        self.assertEqual(self.problems(result), [("big.txt", over)])

    def test_a_text_file_stored_with_mixed_line_endings_fails(self):
        # A text file committed before it was renormalized can hold CRLF on some lines and LF on
        # others.
        self.repo.commit(GOOD)
        self.store_as_is({"notes.txt": b"a\r\nb\nc\r\n"})
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        mixed = "is stored with MIXED line endings; text files are stored with LF"
        self.assertEqual(self.problems(result), [("notes.txt", mixed)])

    def test_editorconfig_problems_point_at_the_line_to_change(self):
        # A wrong value is shown at its own line, a missing root at the section it goes before,
        # and a missing [*] key at that section, or at no line when the file has none.
        root = "it needs 'root = true' before its first section"
        star = [
            f"its [*] section needs '{rule}'"
            for rule in (
                "charset = utf-8",
                "end_of_line = lf",
                "insert_final_newline = true",
                "trim_trailing_whitespace = true",
            )
        ]
        cases = {
            "wrong and missing values": (
                "# EditorConfig\nroot = false\n\n[*]\ncharset = latin1\nend_of_line = lf\n"
                "insert_final_newline = true\n[*.md]\ntrim_trailing_whitespace = false\n",
                [(2, root), (5, star[0]), (4, star[3])],
            ),
            "no root and no [*] section": (
                "# EditorConfig\n\n[*.md]\ntrim_trailing_whitespace = false\n",
                [(3, root), *((0, message) for message in star)],
            ),
            "no sections at all": (
                "# EditorConfig\n",
                [(0, root), *((0, message) for message in star)],
            ),
        }
        for case, (config, expected) in cases.items():
            with self.subTest(case):
                self.repo.commit({**GOOD, ".editorconfig": config})
                result = self.check()
                self.assertEqual(result.code, 1, result.log)
                found = re.findall(
                    r"^::error file=\.editorconfig(?:,line=(\d+))?,title=Repository hygiene::(.*)$",
                    result.log,
                    re.MULTILINE,
                )
                self.assertEqual(found, [(str(n or ""), m) for n, m in expected])
                self.assertIn(
                    f"| `.editorconfig` | {expected[0][0] or ''} | {root} |\n", result.summary
                )

    def test_a_settings_file_that_starts_with_a_byte_order_mark_fails_for_the_mark_alone(self):
        # The rest of each file is right, so the mark is the only problem named.
        marked = "starts with a byte order mark; save it as UTF-8 without one"
        for name in (".gitattributes", ".editorconfig"):
            with self.subTest(name):
                self.repo.commit({**GOOD, name: "\ufeff" + GOOD[name]})
                result = self.check()
                self.assertEqual(result.code, 1, result.log)
                self.assertEqual(self.problems(result), [(name, marked)])
                self.assertIn(f"| `{name}` | 1 | {marked} |\n", result.summary.replace("\\-", "-"))

    def test_a_file_name_that_is_not_utf_8_is_read_and_its_problems_named(self):
        # Git tracks a name as bytes, such as this one in Latin-1.
        name = os.fsdecode(b"\xe9.txt")
        self.repo.commit({**GOOD, name: "x\n"})
        result = self.check()
        self.assertEqual(result.code, 0, result.log)
        self.repo.commit({name: "x" * 2000})
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual([path for path, _ in self.problems(result)], ["\ufffd.txt"])

    def test_problems_past_fifty_are_counted_and_every_one_is_listed_in_the_log(self):
        self.repo.commit({**GOOD, **{f"node_modules/f{n}.js": "x\n" for n in range(60)}})
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        self.assertTrue(
            result.summary.startswith("### ❌ Repository hygiene: 60 problems in 60 files\n")
        )
        self.assertIn("#### Problems (60)", result.summary)
        self.assertEqual(result.summary.count("| `node_modules/"), 50)
        self.assertIn("\n…and 10 more, listed in the log.\n", result.summary)
        self.assertIn("Problems:\n", result.log)
        self.assertIn("- node_modules/f9.js: is never committed:", result.log)

    def test_the_problems_in_the_log_cannot_run_a_workflow_command(self):
        # A name can hold a line break, which the list escapes, and the runner also reads ##[
        # anywhere in a line as a command, so commands stay stopped while the list prints.
        files = {f"node_modules/f{n}.js": "x\n" for n in range(49)}
        files.update({f"node_modules/{INJECTED}": "x\n", f"node_modules/{FORGED}": "x\n"})
        self.repo.commit({**GOOD, **files})
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        for shown in ("y\\x0a::warning title=Injected::x", FORGED):
            self.assertIn(f"\n- node_modules/{shown}: is never committed:", result.log)
        # The annotations run, then the list prints with commands stopped under a random token.
        ran = commands(result.log)
        self.assertEqual(ran[:-1], [*["error"] * 51, "stop-commands"], ran)
        self.assertRegex(ran[-1], r"^[0-9a-f]{32}$")

    def test_a_failed_checkout_leaves_a_summary(self):
        summarize = job_steps("hygiene")["Summarize a check that did not run"]
        # Without a status function in its condition, a step does not run after a failed one.
        self.assertEqual(summarize["if"], "${{ !cancelled() }}")
        result = run(summarize["run"], {"CHECK": "skipped"})
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ❌ Repository hygiene: could not finish\n\n"
            "Check out failed, so nothing was checked; its log says why.\n",
        )
        # A check that ran wrote the summary itself.
        for check in ("success", "failure"):
            with self.subTest(check):
                self.assertEqual(run(summarize["run"], {"CHECK": check}).summary, "")

    def test_a_failed_git_command_leaves_a_summary(self):
        outside = self.folder / "not-a-repository"
        outside.mkdir()
        result = self.check(cwd=outside, GIT_CEILING_DIRECTORIES=str(self.folder))
        self.assertEqual(result.code, 1, result.log)
        self.assertIn("git ls-files -z failed: fatal: not a git repository", result.log)
        self.assertTrue(result.summary.startswith("### ❌ Repository hygiene: could not finish\n"))
        self.assertIn(
            "Could not finish checking the files Git tracks in the checked-out commit on "
            "`Development` against the Repository Hygiene rules: the command `git ls-files -z` "
            "failed with `fatal: not a git repository",
            result.summary,
        )

    def test_a_failed_git_command_s_error_cannot_run_a_workflow_command(self):
        # Git quotes the path it could not use, as it may quote a path from the repository.
        for name, shown in ((INJECTED, "y\\x0a::warning title=Injected::x"), (FORGED, FORGED)):
            with self.subTest(name=name):
                result = self.check(GIT_DIR=str(self.folder / name))
                self.assertEqual(result.code, 1, result.log)
                self.assertIn(f"/{shown}'\n", result.log)
                self.assertTrue(
                    result.summary.startswith("### ❌ Repository hygiene: could not finish\n")
                )
                # Only stop-commands and the token that resumes them run.
                ran = commands(result.log)
                self.assertEqual(len(ran), 2, ran)
                self.assertEqual(ran[0], "stop-commands", ran)
                self.assertRegex(ran[1], r"^[0-9a-f]{32}$")

    def test_an_unexpected_error_leaves_a_summary(self):
        self.repo.commit({**GOOD, ".editorconfig": b"\xffroot = true\n"})
        result = self.check()
        self.assertEqual(result.code, 1, result.log)
        self.assertIn("Traceback", result.log)
        self.assertTrue(result.summary.startswith("### ❌ Repository hygiene: could not finish\n"))
        self.assertIn(
            "against the Repository Hygiene rules: it stopped with `UnicodeDecodeError: 'utf-8' "
            "codec can't decode byte 0xff in position 0: invalid start byte`.",
            result.summary,
        )

    # A page in the layout, and a repository whose docs/ keeps the index.
    PAGE = (
        "<!--\ntitle: '🧪 IT''S {0}'\ndescription: 'What it covers.'\ntype: guide\n-->\n\n"
        '<div align="center">\n\n# 🧪 IT\'S {0}\n\n**What it does.**\n\n</div>\n\n---\n\n'
        "## 🧭 Steps\n\n```sh\n# a comment\n```\n\n---\n\n"
        '<div align="center">\n\n[↑ Back to Top](#top)\n\n</div>\n'
    )
    INDEX = "\n<!-- documentation index: written from the pages, so change a page -->\n"

    def pages(self, **more):
        kept = {
            "docs/README.md": self.PAGE.format("DOCS") + self.INDEX,
            "docs/guides/README.md": self.PAGE.format("GUIDES"),
            "docs/guides/Start.md": self.PAGE.format("START"),
            "src/README.md": "# Source\n",
            "src/deep/a.py": "",
            ".github/workflows/a.yml": "on: push\n",
        }
        return {**GOOD, **kept, **more}

    def test_pages_in_the_layout_pass(self):
        marked = "\ufeff" + self.PAGE.format("W")
        self.repo.commit(self.pages(**{"docs/guides/Windows.md": marked}))
        result = self.check(MAX_BYTES="5000")
        self.assertEqual((result.code, self.problems(result)), (0, []), result.log)

    def test_each_folder_but_github_needs_a_readme_and_each_below_docs(self):
        found = self.pages(**{"docs/a/b/x.png": "x", "tools/x.py": "", ".agents/skills/s": ""})
        for path in ("docs/guides/README.md", "src/README.md"):
            del found[path]
        self.repo.commit(found)
        result = self.check(MAX_BYTES="5000")
        lacking = (".agents", "docs/a", "docs/a/b", "docs/guides", "src", "tools")
        self.assertEqual(
            [path for path, _ in self.problems(result)], [f"{f}/README.md" for f in lacking]
        )
        self.assertIn("src/ needs a README.md that says what goes in it", result.log)

    def test_each_part_a_page_lacks_is_a_problem_of_its_own(self):
        page, center = self.PAGE.format("X"), '<div align="center">'
        below = page.split("\n-->\n", 1)[1]
        title, footer = "# 🧪 IT'S X\n", "needs its footer: a centered block at the end"
        for text, line, said in (
            (below, ",line=1", "needs its metadata first, in an HTML comment"),
            (page.replace("title: '🧪 IT''S X'\n", ""), ",line=1", "its metadata needs a title"),
            (page.replace("'What it covers.'", "''"), ",line=1", "its metadata needs a desc"),
            (page.replace("type: guide\n", ""), ",line=1", "its metadata needs a type"),
            (page.replace(title, "\n"), "", "needs a title, as its one '# ' heading"),
            (page.replace(title, "# X\n"), ",line=9", "its heading and the title in its metadata"),
            (page.replace(center, "", 1), ",line=9", "its title goes in a centered header"),
            (page.replace("(#top)", "(#up)"), "", footer),
            (page.replace("(#top)", "(#up)").replace("## 🧭", "[a](#top)\n\n## 🧭"), "", footer),
            (page[: page.rindex(center)], "", footer),
        ):
            with self.subTest(said):
                self.repo.commit(self.pages(**{"docs/guides/X.md": text}))
                result = self.check(MAX_BYTES="5000")
                self.assertEqual(result.code, 1)
                [annotation] = re.findall("^::error .*$", result.log, re.M)
                start = f"::error file=docs/guides/X.md{line},title=Repository hygiene::{said}"
                self.assertTrue(annotation.startswith(start), annotation)

    def test_without_the_index_no_page_is_checked(self):
        for text in ("# Docs\n", f"`{self.INDEX.strip()}`\n"):
            with self.subTest(text):
                self.repo.commit({**GOOD, "docs/README.md": text, "docs/a/x.md": "x\n"})
                self.assertEqual(self.check().code, 0)

    def test_hostile_names_come_out_as_code(self):
        self.repo.commit({**GOOD, "node_modules/x](evil.example)|<img src=x>@someone`": "x\n"})
        result = self.check(REF_NAME=HOSTILE, REQUIRED=f"README.md\n{HOSTILE}")
        self.assertIn(f"on {SHOWN} against the Repository Hygiene rules.", result.summary)
        self.assertIn(f"- **Required at the root:** `README.md`, {SHOWN}\n", result.summary)
        self.assertIn(f"| {SHOWN_CELL} |  | x\\]\\(https\\://evil\\.example\\)", result.summary)
        tracked = "`` node_modules/x](evil.example)\\|<img src=x>@someone` ``"
        self.assertIn(f"| {tracked} |  |", result.summary)
        # Only ever inside a code span, which renders no link, tag or mention.
        spans = result.summary.count(SHOWN) + result.summary.count(SHOWN_CELL)
        self.assertEqual(
            result.summary.count("evil.example"), spans + result.summary.count(tracked)
        )


if __name__ == "__main__":
    unittest.main()
