"""Pull Request Triage: the run summary of each job, run as the workflow runs its steps with a fake
gh: Size label, Type and semver labels, and the steps around Release preview's script, which writes
its own summary (tests/test_release_version.py)."""

import importlib.util
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_api import needs_yq
from fake_gh import HOSTILE, WORKFLOWS, route, run, step
from test_pull_request_labels import git
from test_workflows import Context, runs

SCRIPT = WORKFLOWS.parent / "scripts" / "release-version.py"
spec = importlib.util.spec_from_file_location("release_version", SCRIPT)
rv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rv)

WORKFLOW = "pull-request-triage.yml"
PULL = "https://github.com/owner/repo/pull"
# HOSTILE as code, alone and in a table cell, where a pipe would end the cell.
SHOWN = "`` x](https://evil.example)|<img src=x>@someone` ``"
IN_CELL = SHOWN.replace("|", "\\|")

SIZE_ENV = {
    "REPOSITORY": "owner/repo",
    "EVENT": "pull_request",
    "NUMBER": "12",
    "HEAD_REF": "feat/x",
    "HEAD_REPOSITORY": "owner/repo",
    "READ_ONLY": "false",
    "LOCKFILES": "package-lock.json\nuv.lock",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
    "SMALL_AT": "10",
    "MEDIUM_AT": "50",
    "LARGE_AT": "200",
    "EXTRA_LARGE_ABOVE": "1000",
    "FAIL_ON_EXTRA_LARGE": "false",
    "LABELS": "size: extra small, size: small, size: medium, size: large, size: extra large",
}
THRESHOLDS = (
    "- **Thresholds:** `size: extra small` below 10 counted lines, `size: small` from 10, "
    "`size: medium` from 50, `size: large` from 200, `size: extra large` above 1000"
)


def changed(filename, additions=0, deletions=0, status="modified"):
    """One file of a pull request, as GitHub lists it."""
    return {"filename": filename, "status": status, "additions": additions, "deletions": deletions}


def commands(log):
    """The workflow commands a runner would run from this log: each line that starts with :: and
    each that holds ##[ anywhere, but none while commands are stopped. A carriage return ends a
    line too."""
    found, token = [], None
    for line in re.split(r"\r\n|\r|\n", log):
        line = line.lstrip(" ")
        if token is not None:
            token = None if line == f"::{token}::" else token
        elif line.startswith("::stop-commands::"):
            token = line.removeprefix("::stop-commands::")
        elif line.startswith("::") or "##[" in line:
            found.append(line)
    return found


def stopped(log):
    """The lines the log prints while commands are stopped, each time under a random token."""
    lines, token = [], None
    for line in log.split("\n"):
        if token is None:
            started = re.fullmatch(r"::stop-commands::([0-9a-f]{32})", line)
            token = started[1] if started else None
        elif line == f"::{token}::":
            token = None
        else:
            lines.append(line)
    return lines


def steps_of(job):
    """A job's steps, as the workflow file holds them."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / WORKFLOW)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)["jobs"][job]["steps"]


def pull(number, title="fix: 🐛 a", head="feat/x", labels=(), **fields):
    """One pull request, as GitHub lists it."""
    return {
        "number": number,
        "title": title,
        "body": "",
        "labels": [{"name": label} for label in labels],
        "user": {"login": "ada"},
        "head": {"ref": head, "repo": {"full_name": "owner/repo"}},
        **fields,
    }


@needs_yq
class SizeLabel(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(WORKFLOW, "pr-size", "Count and label")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # The step asks git which files .gitattributes marks generated, as in the job's checkout:
        # the default branch, one commit deep, whose head a scheduled run can fetch.
        origin = self.origin = Path(folder.name, "origin")
        origin.mkdir()
        git(origin, "init", "-q", "--object-format=sha256", "-b", "main")
        Path(origin, ".gitattributes").write_text("dist/** linguist-generated\n")
        git(origin, "add", ".")
        git(origin, "commit", "-q", "-m", "start")
        self.head = git(origin, "rev-parse", "HEAD").strip()
        git(folder.name, "clone", "-q", "--depth=1", f"file://{origin}", "checkout")
        self.checkout = Path(folder.name, "checkout")

    def size(self, files=(), labels=(), routes=None, **env):
        """Runs the step for pull request 12, changing these files and carrying these labels,
        with every size label in the repository, unless routes says otherwise."""
        if routes is None:
            routes = self.routes(files, labels)
        return run(self.script, {**SIZE_ENV, **env}, routes, cwd=self.checkout)

    def routes(self, files=(), labels=()):
        """The calls for pull request 12, changing these files and carrying these labels."""
        return [
            route(r"/pulls/12/files", [list(files)]),
            route(r"/pulls/12$", {"labels": [{"name": label} for label in labels]}),
            route(r"repos/owner/repo/labels/"),
            route(r"/issues/12/labels/", method="DELETE"),
            route(r"/issues/12/labels$", method="POST"),
        ]

    def schedule(self, pulls, *routes, **env):
        """Runs the step on the schedule with these open pull requests, each changing 3 lines,
        and each head on origin unless the pull request names another."""
        for each in pulls:
            each["head"].setdefault("sha", self.head)
        routes = [
            *routes,
            route(r"repos/owner/repo$", {"has_pull_requests": True}),
            route(r"/pulls\?state=open", [list(pulls)]),
            route(r"/pulls/\d+/files", [[changed("a.py", 3)]]),
            route(r"repos/owner/repo/labels/"),
            route(r"/issues/\d+/labels/", method="DELETE"),
            route(r"/issues/\d+/labels$", method="POST"),
        ]
        env = {
            **SIZE_ENV,
            "EVENT": "schedule",
            "NUMBER": "",
            "HEAD_REF": "",
            "READ_ONLY": "true",
            **env,
        }
        return run(self.script, env, routes, cwd=self.checkout)

    def test_a_pull_request_is_labeled_by_the_lines_a_person_reads(self):
        files = [
            changed("src/app.py", 30, 5),
            changed("package-lock.json", 400, 100),
            changed("dist/bundle.js", 1000),
            changed("old.txt", deletions=20, status="removed"),
        ]
        result = self.size(files, labels=["size: large", "bug"])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ✅ Size label: `size: small` for 35 lines\n\n")
        )
        self.assertIn(
            f"Sized [#12]({PULL}/12) by the lines a person reads: lines added plus lines removed, "
            "leaving out lockfiles, generated files and files deleted whole.",
            result.summary,
        )
        for fact in (
            f"- **Pull request:** [#12]({PULL}/12)",
            "- **Counted:** 35 lines in 1 file",
            "- **Left out:** 1520 lines: 500 in 1 lockfile, 1000 in 1 generated file, "
            "20 in 1 file deleted whole",
            THRESHOLDS,
            "- **Label:** added `size: small`; removed `size: large`",
        ):
            self.assertIn(fact, result.summary)
        self.assertIn(
            "<details><summary>3 files left out</summary>\n\n"
            "| File | Why | Lines |\n| --- | --- | ---: |\n"
            "| `package-lock.json` | lockfile | 500 |\n"
            "| `dist/bundle.js` | marked `linguist-generated` | 1000 |\n"
            "| `old.txt` | deleted whole | 20 |\n\n</details>\n",
            result.summary,
        )
        self.assertTrue(result.called("DELETE", "issues/12/labels/size%3A%20large"))
        self.assertTrue(result.called("POST", "issues/12/labels"))
        self.assertIn("label=size: small", result.outputs)

    def test_a_lockfiles_line_with_a_comma_is_warned_about(self):
        # Each line is one name, so a comma most likely joins two, which as one match no file:
        # the lockfile is counted.
        files = [changed("src/app.py", 3), changed("package-lock.json", 40)]
        result = self.size(files, LOCKFILES="package-lock.json, 50%.lock\nuv.lock")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "::warning title=Pull request size::The lockfiles line 'package-lock.json, "
            "50%25.lock' holds a comma, but each line is one file name. Write one file name a "
            "line.\n",
            result.log,
        )
        self.assertEqual(result.log.count("holds a comma"), 1, result.log)
        self.assertIn("- **Counted:** 43 lines in 2 files\n", result.summary)

    def test_a_label_already_set_is_left_as_it_is(self):
        result = self.size([changed("a.py", 3)], labels=["size: extra small"])
        self.assertTrue(
            result.summary.startswith("### ✅ Size label: `size: extra small` for 3 lines\n")
        )
        self.assertIn("- **Label:** `size: extra small`, already set", result.summary)
        self.assertIn(
            "- **Left out:** nothing: no lockfile, generated file or file deleted whole",
            result.summary,
        )
        self.assertNotIn("<details>", result.summary)
        self.assertFalse(result.called("POST", "labels"))

    def test_a_promotion_is_not_sized(self):
        result = self.size(HEAD_REF="Development")
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.calls, [])
        self.assertEqual(
            result.summary,
            "### ➖ Size label: promotion, not sized\n\n"
            f"[#12]({PULL}/12) comes from `Development`, a long-lived branch of this repository, "
            "so it is a promotion, which carries changes already reviewed: it is not sized.\n",
        )

    def test_a_fork_s_branch_with_a_long_lived_name_is_sized(self):
        fork = {"HEAD_REF": "Development", "HEAD_REPOSITORY": "someone/fork", "READ_ONLY": "true"}
        result = self.size([changed("a.py", 60)], **fork)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Size label: `size: medium` left to the scheduled run\n"
            )
        )
        self.assertIn(
            f"- **Pull request:** [#12]({PULL}/12)\n- **Promotion:** no: its branch `Development` "
            "has a long-lived branch's name, but it is in `someone/fork`, not this repository\n",
            result.summary,
        )
        result = self.size([changed("a.py", 60)], **{**fork, "HEAD_REPOSITORY": ""})
        self.assertIn("but it is in a deleted fork, not this repository", result.summary)

    def test_a_read_only_run_says_what_it_would_set(self):
        result = self.size([changed("a.py", 60)], HEAD_REPOSITORY="someone/fork", READ_ONLY="true")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Size label: `size: medium` left to the scheduled run\n"
            )
        )
        self.assertIn(
            "- **Label:** `size: medium`, not set: this run treats its token as read-only, since "
            "the pull request comes from a fork. The scheduled run sets it.",
            result.summary,
        )
        self.assertIn("- **Counted:** 60 lines in 1 file", result.summary)
        self.assertNotIn("Promotion", result.summary)
        self.assertFalse(result.called("POST", "labels") or result.called("DELETE", "labels"))

    def test_a_label_missing_here_needs_a_look(self):
        routes = [
            route(r"/pulls/12/files", [[changed("a.py", 60)]]),
            route(r"/pulls/12$", {"labels": []}),
        ]
        result = self.size(routes=routes)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ⚠️ Size label: `size: medium` does not exist here\n")
        )
        self.assertIn(
            "- **Label:** `size: medium` does not exist here, so none was added", result.summary
        )

    def test_a_failed_label_lookup_is_its_own_failure(self):
        # Only a 404 says the label is missing here. A 502 says nothing about it, so the job stops
        # and names the call, rather than warn and pass with no size label.
        failing = route(r"repos/owner/repo/labels/", status=1, stderr="gh: Server Error (HTTP 502)")
        result = self.size(routes=[failing, *self.routes([changed("a.py", 60)])])
        self.assertEqual(result.code, 1, result.log)
        # The runner turns %25 back into %, so the annotation shows the call as it was made.
        self.assertIn(
            "::error title=Pull request size::The call GET "
            "repos/owner/repo/labels/size%253A%2520medium failed: gh: Server Error (HTTP 502)\n",
            result.log,
        )
        self.assertEqual(
            result.summary,
            "### ❌ Size label: could not finish\n\nThe call "
            "`GET repos/owner/repo/labels/size%3A%20medium` failed: "
            "`gh: Server Error (HTTP 502)`\n",
        )
        self.assertNotIn("does not exist here", result.log)
        self.assertFalse(result.called("POST", "labels"))

    def test_an_extra_large_pull_request_fails_where_the_caller_asks(self):
        result = self.size([changed("a.py", 1500)], FAIL_ON_EXTRA_LARGE="true")
        self.assertEqual(result.code, 1)
        self.assertTrue(
            result.summary.startswith("### ❌ Size label: 1500 lines, more than 1000\n")
        )
        self.assertIn(
            "That is more than one pull request may hold, so the check fails: split it.",
            result.summary,
        )
        self.assertIn(THRESHOLDS + ", which fails this check", result.summary)
        self.assertIn("- **Label:** added `size: extra large`", result.summary)

    def test_as_many_lines_as_extra_large_above_still_pass(self):
        result = self.size([changed("a.py", 1000)], FAIL_ON_EXTRA_LARGE="true")
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.outputs, "label=size: large\n")

    def test_the_size_labels_come_from_the_size_labels_input(self):
        _, env = step(WORKFLOW, "pr-size", "Count and label")
        self.assertEqual(env["LABELS"], "${{ inputs.size-labels }}")

    def test_a_wrong_number_of_labels_stops_it(self):
        result = self.size(LABELS="small, large")
        self.assertEqual(result.code, 1)
        self.assertIn(
            "::error title=Pull request size::size-labels must name exactly five labels.",
            result.log,
        )
        self.assertEqual(
            result.summary,
            "### ❌ Size label: could not finish\n\nThe `size-labels` input must name exactly "
            "five size labels, smallest to largest, but it names 2: `small`, `large`.\n",
        )

    def test_a_failed_call_is_its_own_failure(self):
        routes = [route(r"/pulls/12/files", status=1, stderr="gh: Server Error (HTTP 502)")]
        result = self.size(routes=routes)
        self.assertEqual(result.code, 1)
        self.assertEqual(
            result.summary,
            "### ❌ Size label: could not finish\n\nThe call "
            "`GET repos/owner/repo/pulls/12/files?per_page=100` failed: "
            "`gh: Server Error (HTTP 502)`\n",
        )

    def test_a_failed_git_is_its_own_failure(self):
        routes = [route(r"/pulls/12/files", [[changed("a.py", 3)]])]
        # Outside a checkout, git cannot read .gitattributes.
        result = run(self.script, SIZE_ENV, routes)
        self.assertEqual(result.code, 1)
        self.assertTrue(
            result.summary.startswith(
                "### ❌ Size label: could not finish\n\n`git check-attr` failed: `fatal: not a git"
            ),
            result.summary,
        )
        # What git says may name a path, so the log prints it with commands stopped.
        self.assertTrue(
            stopped(result.log)[0].startswith("git check-attr failed: fatal: not a git")
        )

    def test_a_size_label_already_gone_is_no_failure(self):
        gone = route(
            r"/issues/12/labels/", method="DELETE", status=1, stderr="gh: Not Found (HTTP 404)"
        )
        result = self.size(routes=[gone, *self.routes([changed("a.py", 30)], ["size: large"])])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ✅ Size label: `size: small` for 30 lines\n")
        )
        self.assertIn(
            "- **Label:** added `size: small`; `size: large` was already gone", result.summary
        )

    def test_a_failed_removal_is_its_own_failure(self):
        failing = route(
            r"/issues/12/labels/", method="DELETE", status=1, stderr="gh: Server Error (HTTP 502)"
        )
        result = self.size(routes=[failing, *self.routes([changed("a.py", 30)], ["size: large"])])
        self.assertEqual(result.code, 1)
        removal = "repos/owner/repo/issues/12/labels/size%3A%20large"
        self.assertIn(f"gh api DELETE {removal} failed: gh: Server Error (HTTP 502)", result.log)
        self.assertEqual(
            result.summary,
            f"### ❌ Size label: could not finish\n\nThe call `DELETE {removal}` failed: "
            "`gh: Server Error (HTTP 502)`\n",
        )

    def test_a_schedule_sizes_each_open_pull_request_in_a_row(self):
        pulls = [pull(n) for n in range(1, 56)] + [pull(99, head="Development")]
        pulls[0]["labels"] = [{"name": "size: extra small"}]
        result = self.schedule(pulls)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ✅ Size label: sized 55 open pull requests, 54 relabeled\n"
            )
        )
        self.assertIn(
            "- **Open pull requests:** 55 sized, 54 relabeled; promotions, not sized: "
            f"[#99]({PULL}/99)",
            result.summary,
        )
        self.assertIn(THRESHOLDS + "\n", result.summary)
        self.assertIn(
            "#### Pull requests (55)\n\n| Pull request | Counted lines | Left out | Size label |",
            result.summary,
        )
        self.assertIn(
            f"| [#1]({PULL}/1) | 3 | 0 | `size: extra small`, already set |", result.summary
        )
        self.assertIn(f"| [#2]({PULL}/2) | 3 | 0 | added `size: extra small` |", result.summary)
        # Fifty rows and the promotion's link; the log lists the rest.
        self.assertEqual(result.summary.count(f"]({PULL}/"), 51)
        self.assertIn("…and 5 more, listed in the log.", result.summary)
        self.assertIn("#55: 3 counted lines, 0 left out, size: extra small (added)", result.log)
        self.assertIn("#99: a promotion from Development, not sized.", result.log)
        self.assertNotIn("Not fetched", result.summary)

    def test_a_pull_request_whose_merge_and_head_cannot_be_fetched_is_named(self):
        # Origin keeps no merge here, and pull request 2's head is not on it either, so the
        # checkout's .gitattributes stands in.
        unfetched = pull(2)
        unfetched["head"]["sha"] = "f" * 64
        result = self.schedule([pull(1), unfetched, pull(3)])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "::notice title=Pull request size::The head of #2 could not be fetched", result.log
        )
        self.assertTrue(
            result.summary.startswith(
                "### ✅ Size label: sized 3 open pull requests, 3 relabeled\n"
            )
        )
        self.assertIn(
            f"- **Not fetched:** [#2]({PULL}/2): neither its merge nor its head could be fetched, "
            "so the checkout's `.gitattributes` said which of its files are generated\n",
            result.summary,
        )

    def test_a_merge_that_can_be_fetched_marks_the_generated_files(self):
        # Origin keeps pull request 5's merge, which marks gen/ generated, though not its head:
        # the row leaves gen/ out, and the merge stood in for the head, so neither is named.
        git(self.origin, "switch", "-q", "--detach")
        Path(self.origin, "gen").mkdir()
        Path(self.origin, "gen", ".gitattributes").write_text("* linguist-generated\n")
        git(self.origin, "add", ".")
        git(self.origin, "commit", "-q", "-m", "merge")
        git(self.origin, "update-ref", "refs/pull/5/merge", "HEAD")
        merged = pull(5)
        merged["head"]["sha"] = "f" * 64
        files = route(r"/pulls/5/files", [[changed("gen/data.txt", 500), changed("a.py", 3)]])
        result = self.schedule([merged], files)
        self.assertEqual(result.code, 0, result.log)
        self.assertNotIn("could not be fetched", result.log)
        self.assertIn(f"| [#5]({PULL}/5) | 3 | 500 | added `size: extra small` |", result.summary)
        self.assertNotIn("Not fetched", result.summary)

    def test_a_failure_midway_keeps_the_rows_done(self):
        failing = route(r"/pulls/2/files", status=1, stderr="gh: Server Error (HTTP 502)")
        result = self.schedule([pull(1), pull(2)], failing)
        self.assertEqual(result.code, 1)
        self.assertTrue(
            result.summary.startswith(
                "### ❌ Size label: could not finish\n\nThe call "
                "`GET repos/owner/repo/pulls/2/files?per_page=100` failed: "
                "`gh: Server Error (HTTP 502)` It sized the pull requests below before that.\n"
            )
        )
        self.assertIn(f"| [#1]({PULL}/1) | 3 | 0 | added `size: extra small` |", result.summary)

    def test_a_schedule_with_nothing_open_says_so(self):
        result = self.schedule([pull(99, head="Development")])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ➖ Size label: no open pull request to size\n\nEvery open pull request is a "
                "promotion, which carries changes already reviewed, so none is sized.\n"
            )
        )
        result = self.schedule([])
        self.assertTrue(
            result.summary.startswith(
                "### ➖ Size label: no open pull request to size\n\n"
                "No open pull request needs a size label.\n"
            )
        )

    def test_a_repository_without_pull_requests_has_none_to_size(self):
        routes = [route(r"repos/owner/repo$", {"has_pull_requests": False})]
        result = run(self.script, {**SIZE_ENV, "EVENT": "schedule"}, routes, cwd=self.checkout)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ➖ Size label: pull requests turned off\n\n"
            "This repository has pull requests turned off, so there are none to size.\n",
        )

    def test_hostile_paths_labels_and_branches_come_out_as_code(self):
        labels = f"xs, s, {HOSTILE}, l, xl"
        files = [changed("a.py", 60), changed(HOSTILE, deletions=4, status="removed")]
        result = self.size(files, LABELS=labels)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith(f"### ✅ Size label: {SHOWN} for 60 lines\n"))
        self.assertIn(f"| {IN_CELL} | deleted whole | 4 |", result.summary)
        # Only ever inside a code span, which renders no link, tag or mention.
        shown = result.summary.count(SHOWN) + result.summary.count(IN_CELL)
        self.assertEqual(result.summary.count("evil.example"), shown)
        result = self.size(HEAD_REF=HOSTILE, LONG_LIVED=HOSTILE)
        self.assertIn(f"comes from {SHOWN}, a long-lived branch", result.summary)
        self.assertEqual(result.summary.count("evil.example"), result.summary.count(SHOWN))
        fork = {"HEAD_REPOSITORY": HOSTILE, "READ_ONLY": "true"}
        result = self.size([changed("a.py", 3)], HEAD_REF=HOSTILE, LONG_LIVED=HOSTILE, **fork)
        self.assertIn(
            f"its branch {SHOWN} has a long-lived branch's name, but it is in {SHOWN},",
            result.summary,
        )
        self.assertEqual(result.summary.count("evil.example"), result.summary.count(SHOWN))

    def test_paths_print_to_the_log_with_commands_stopped(self):
        # Past 50 files left out, the log lists them all. A path may hold a line break, and ##[,
        # which the runner reads as a command anywhere in a line.
        files = [changed(f"d{n}/package-lock.json", 1) for n in range(51)]
        files += [
            changed("a\n::warning title=Injected::x/package-lock.json", 1),
            changed("b ##[warning]Forged/package-lock.json", 1),
        ]
        result = self.size(files)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(commands(result.log), [])
        listed = stopped(result.log)
        self.assertIn(
            "- a\\x0a::warning title=Injected::x/package-lock.json (lockfile, 1 lines)", listed
        )
        self.assertIn("- b ##[warning]Forged/package-lock.json (lockfile, 1 lines)", listed)

    def test_labels_and_branches_print_to_the_log_with_commands_stopped(self):
        labels = "xs\n::warning title=Injected::y, s, m, l, xl"
        branch = "Development ##[warning]Forged"
        result = self.schedule([pull(1), pull(2, head=branch)], LABELS=labels, LONG_LIVED=branch)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(commands(result.log), [])
        listed = stopped(result.log)
        self.assertIn(
            "#1: 3 counted lines, 0 left out, xs\\x0a::warning title=Injected::y (added); "
            "removed none.",
            listed,
        )
        self.assertIn("#2: a promotion from Development ##[warning]Forged, not sized.", listed)


LABEL_ENV = {
    "REPOSITORY": "owner/repo",
    "EVENT": "pull_request",
    "NUMBER": "7",
    "HEAD_REF": "feat/x",
    "HEAD_REPOSITORY": "owner/repo",
    "READ_ONLY": "false",
    "TITLE": "feat(api)!: ✨ add a thing",
    "OLD_TITLE": "",
    "AUTHOR": "ada",
    "BODY": "",
    "TYPE_LABELS": "feat=type: feature\nfix=type: bug\nchore=type: chore\nsecurity=type: security",
    "NO_RELEASE": "docs, test, ci",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
    "PROMOTION_LABEL": "type: release",
    "INHERITED": "type: accessibility",
    "SHIPPED": "",
}

# The issues pull request 7 closes: one here, carrying a label it inherits and one it does not.
ISSUES = {
    "data": {
        "repository": {
            "pullRequest": {
                "closingIssuesReferences": {
                    "nodes": [
                        {
                            "repository": {"nameWithOwner": "owner/repo"},
                            "labels": {
                                "nodes": [{"name": "type: accessibility"}, {"name": "priority"}]
                            },
                        }
                    ]
                }
            }
        }
    }
}

BUMP = "chore(deps): 📦 bump lodash from 4.17.20 to 4.17.21"
COMMIT = """Bumps lodash from 4.17.20 to 4.17.21.

---
updated-dependencies:
- dependency-name: lodash
  dependency-version: 4.17.21
  dependency-type: direct:production
...
"""
ALERT = {
    "state": "open",
    "dependency": {"package": {"name": "lodash"}},
    "security_vulnerability": {"first_patched_version": {"identifier": "4.17.21"}},
}


@needs_yq
class TypeAndSemverLabels(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(WORKFLOW, "pr-labels", "Label by the title")

    def label(self, current=(), *routes, missing=False, **env):
        """Runs the step for pull request 7 carrying these labels, with every label in the
        repository unless missing. Earlier routes win."""
        routes = [
            *routes,
            route(r"/issues/7/labels\?per_page=100$", [{"name": name} for name in current]),
            # GitHub gives 30 labels to a call that asks for no number of them.
            route(r"/issues/7/labels$", [{"name": name} for name in current[:30]], method="GET"),
            route(r"^graphql$", ISSUES, method="POST"),
            route(r"/issues/7/labels/", method="DELETE"),
            route(r"/issues/7/labels$", method="POST"),
            *([] if missing else [route(r"repos/owner/repo/labels/")]),
        ]
        return run(self.script, {**LABEL_ENV, **env}, routes)

    def test_the_labels_added_and_removed_and_those_it_ends_with(self):
        # The type label another title sets goes too, with no retitle to show it.
        result = self.label(["semver: patch", "type: bug"])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ✅ Type and semver labels: added 3 labels, removed 2\n\n"
                f"Labeled [#7]({PULL}/7) by its title, the issues it closes and, for Dependabot, "
                "the alerts it fixes.\n"
            )
        )
        for fact in (
            f"- **Pull request:** [#7]({PULL}/7)",
            "- **Title:** feat\\(api\\)\\!: ✨ add a thing",
            "- **Parsed:** type `feat`, scope `api`, breaking: yes, by the `!` in the title",
            "- **Semver:** `semver: major`, for a breaking change",
            "- **Type label:** `type: feature`",
            "- **From closing issues:** `type: accessibility`",
            "- **Labels now:** `semver: major`, `type: accessibility`, `type: feature`",
        ):
            self.assertIn(fact, result.summary)
        self.assertIn(
            "#### Changes (5)\n\n- Added `semver: major`\n- Added `type: accessibility`\n"
            "- Added `type: feature`\n- Removed `semver: patch`\n- Removed `type: bug`\n",
            result.summary,
        )
        self.assertTrue(result.called("DELETE", "labels/semver%3A%20patch"))
        self.assertTrue(result.called("DELETE", "labels/type%3A%20bug"))

    def test_a_breaking_change_footer_and_a_retitle_are_shown(self):
        result = self.label(
            ["semver: major", "type: accessibility", "type: bug"],
            TITLE="fix: 🐛 drop the old flag",
            OLD_TITLE="feat: ✨ drop the old flag",
            BODY="Drops it.\n\nBREAKING CHANGE: the flag is gone",
        )
        self.assertTrue(
            result.summary.startswith("### ✅ Type and semver labels: labels already right\n")
        )
        self.assertIn("Its labels were right already.", result.summary)
        self.assertIn(
            "- **Parsed:** type `fix`, breaking: yes, by a `BREAKING CHANGE:` footer",
            result.summary,
        )
        self.assertIn("- **Retitled from:** feat: ✨ drop the old flag", result.summary)
        self.assertFalse(result.called("POST", "/labels") or result.called("DELETE", "labels"))

    def test_a_breaking_change_footer_with_a_hyphen_counts_too(self):
        # Conventional Commits and the release script take either form of the footer.
        result = self.label(
            ["semver: patch", "type: accessibility", "type: bug"],
            TITLE="fix: 🐛 drop the old flag",
            BODY="Drops it.\n\nBREAKING-CHANGE: the flag is gone",
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "- **Parsed:** type `fix`, breaking: yes, by a `BREAKING-CHANGE:` footer",
            result.summary,
        )
        self.assertIn("- **Semver:** `semver: major`, for a breaking change", result.summary)
        self.assertIn("- Added `semver: major`\n- Removed `semver: patch`\n", result.summary)

    def test_a_read_only_run_says_what_it_would_change(self):
        result = self.label(
            ["semver: patch", "type: bug"], HEAD_REPOSITORY="someone/fork", READ_ONLY="true"
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Type and semver labels: 5 changes left to the scheduled run\n"
            )
        )
        self.assertIn(
            "This run treats its token as read-only, since the pull request comes from a fork, so "
            "it changed no label: the scheduled run makes these changes.",
            result.summary,
        )
        self.assertIn("- **Labels now:** `semver: patch`, `type: bug`", result.summary)
        self.assertIn(
            "#### Changes it would make (5)\n\n- Add `semver: major`\n- Add `type: accessibility`\n"
            "- Add `type: feature`\n- Remove `semver: patch`\n- Remove `type: bug`\n",
            result.summary,
        )
        self.assertFalse(result.called("POST", "/labels") or result.called("DELETE", "labels"))

    def test_a_title_that_is_no_conventional_commit_changes_nothing(self):
        result = self.label(["semver: patch"], TITLE="Update things")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Type and semver labels: title not a Conventional Commit\n\n"
                f"The title of [#7]({PULL}/7) is not a Conventional Commit, so no label was added "
                "or removed. The Conventional commits check says why.\n"
            )
        )
        self.assertIn("- **Labels now:** `semver: patch`", result.summary)
        self.assertFalse(result.called("POST", "/labels") or result.called("DELETE", "labels"))

    def test_a_promotion_takes_only_the_promotion_label(self):
        result = self.label([], HEAD_REF="Development")
        self.assertTrue(
            result.summary.startswith(
                "### ✅ Type and semver labels: added 1 label\n\n"
                f"[#7]({PULL}/7) comes from `Development`, a long-lived branch of this repository, "
                "so it is a promotion: the pull requests it carries are labeled already, so it "
                "takes only `type: release`, which keeps it out of the release notes.\n"
            )
        )
        self.assertIn("- **Labels now:** `type: release`", result.summary)

    def test_a_fork_s_branch_with_a_long_lived_name_is_labeled_by_its_title(self):
        fork = {"HEAD_REF": "Development", "HEAD_REPOSITORY": "someone/fork", "READ_ONLY": "true"}
        result = self.label([], **fork)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Type and semver labels: 3 changes left to the scheduled run\n"
            )
        )
        self.assertIn(
            "- **Promotion:** no: its branch `Development` has a long-lived branch's name, but it "
            "is in `someone/fork`, not this repository\n- **Parsed:**",
            result.summary,
        )
        self.assertNotIn("type: release", result.summary)

    def test_a_label_missing_here_needs_a_look(self):
        result = self.label([], missing=True, TITLE="fix: 🐛 a", INHERITED="")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ⚠️ Type and semver labels: 2 labels missing\n")
        )
        self.assertIn(
            "- **From closing issues:** none read: `inherited-labels` is empty", result.summary
        )
        self.assertIn(
            "- `semver: patch` does not exist here, so it was not added\n"
            "- `type: bug` does not exist here, so it was not added\n",
            result.summary,
        )
        self.assertIn("- **Labels now:** none", result.summary)

    def test_a_failed_label_lookup_is_its_own_failure(self):
        # Only a 404 says the label is missing here. A 502 says nothing about it, so the job stops
        # and names the call, rather than warn and pass with the label left off.
        failing = route(r"repos/owner/repo/labels/", status=1, stderr="gh: Server Error (HTTP 502)")
        result = self.label([], failing, TITLE="fix: 🐛 a", INHERITED="")
        self.assertEqual(result.code, 1, result.log)
        # The runner turns %25 back into %, so the annotation shows the call as it was made.
        self.assertIn(
            "::error title=Pull request labels::The call GET "
            "repos/owner/repo/labels/semver%253A%2520patch failed: gh: Server Error (HTTP 502)\n",
            result.log,
        )
        self.assertEqual(
            result.summary,
            "### ❌ Type and semver labels: could not finish\n\nThe call "
            "`GET repos/owner/repo/labels/semver%3A%20patch` failed: "
            "`gh: Server Error (HTTP 502)`\n",
        )
        self.assertNotIn("does not exist here", result.log)
        self.assertFalse(result.called("POST", "labels"))

    def test_a_dependabot_fix_takes_the_security_label(self):
        result = self.label(
            [],
            route(r"/pulls/7/commits", [[{"commit": {"message": COMMIT}}]]),
            route(r"/dependabot/alerts", [[ALERT]]),
            AUTHOR="dependabot[bot]",
            TITLE=BUMP,
            INHERITED="",
        )
        self.assertTrue(
            result.summary.startswith("### ✅ Type and semver labels: added 3 labels\n")
        )
        self.assertIn(
            "- **Security fix:** `type: security`: it fixes a Dependabot alert", result.summary
        )
        self.assertIn("- Added `type: security`", result.summary)

    def test_a_merged_pull_request_fixes_an_alert_only_by_the_merged_rule(self):
        # The step's own expression gives the merge time: empty while the pull request is open.
        _, env = step(WORKFLOW, "pr-labels", "Label by the title")
        self.assertEqual(env["MERGED_AT"], "${{ github.event.pull_request.merged_at }}")
        # GitHub opens the alert again after a revert, so a label taken off by hand stays off.
        fixed = {**ALERT, "state": "fixed", "fixed_at": "2026-11-20T10:05:00Z"}
        for alert, takes in ((ALERT, False), (fixed, True)):
            with self.subTest(state=alert["state"]):
                result = self.label(
                    ["semver: patch", "type: chore"],
                    route(r"/pulls/7/commits", [[{"commit": {"message": COMMIT}}]]),
                    route(r"/dependabot/alerts", [[alert]]),
                    AUTHOR="dependabot[bot]",
                    TITLE=BUMP,
                    MERGED_AT="2026-11-20T10:00:00Z",
                    INHERITED="",
                )
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual("- Added `type: security`" in result.summary, takes)

    def test_a_label_past_the_30th_is_seen(self):
        # An issue holds up to 100 labels, and GitHub gives 30 a page by default.
        current = [f"area: {n}" for n in range(30)] + ["semver: patch", "type: bug"]
        result = self.label(current, TITLE="fix: 🐛 a", INHERITED="")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ✅ Type and semver labels: labels already right\n"),
            result.summary,
        )

    def test_unreadable_alerts_are_a_warning_in_the_summary(self):
        # The annotation takes GitHub's error on one line, with % escaped, and 300 characters of it.
        error = "gh: Dependabot alerts are\n100% off (HTTP 403)" + "." * 300
        result = self.label(
            [],
            route(r"/pulls/7/commits", [[{"commit": {"message": COMMIT}}]]),
            route(r"/dependabot/alerts", status=1, stderr=error),
            AUTHOR="dependabot[bot]",
            TITLE=BUMP,
            INHERITED="",
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith("### ⚠️ Type and semver labels: added 2 labels\n"))
        self.assertIn(
            "- **Security fix:** unknown: the Dependabot alerts could not be read", result.summary
        )
        self.assertIn(
            "#### Warnings (1)\n\n- The Dependabot alerts could not be read, so no Dependabot "
            "pull request is labeled as a security fix. Either they are off here, or GitHub did "
            f"not answer. The error: `gh: Dependabot alerts are 100% off (HTTP 403){'.' * 255}`\n",
            result.summary,
        )
        self.assertIn(
            "Either they are off here, or GitHub did not answer. The error: gh: Dependabot alerts "
            f"are 100%25 off (HTTP 403){'.' * 255}\n",
            result.log,
        )

    def test_unreadable_commits_leave_a_dependabot_fix_unknown(self):
        # A grouped update's title names no package, so without its commits the job cannot tell
        # whether it fixes an alert.
        result = self.label(
            [],
            route(r"/pulls/7/commits", status=1, stderr="gh: Server Error (HTTP 502)"),
            route(r"/dependabot/alerts", [[ALERT]]),
            AUTHOR="dependabot[bot]",
            TITLE="chore(deps): 📦 bump the npm group with 2 updates",
            INHERITED="",
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith("### ⚠️ Type and semver labels: added 2 labels\n"))
        self.assertIn(
            "- **Security fix:** unknown: its commits could not be read\n", result.summary
        )
        self.assertIn(
            f"#### Warnings (1)\n\n- The commits of [#7]({PULL}/7) could not be read, so only its "
            "title says what it updates. The error: `gh: Server Error (HTTP 502)`\n",
            result.summary,
        )

    def test_unreadable_closing_issues_are_unknown(self):
        result = self.label([], route(r"^graphql$", method="POST", status=1, stderr="gh: HTTP 502"))
        self.assertIn("- **From closing issues:** unknown: they could not be read", result.summary)
        self.assertIn(
            f"- The issues [#7]({PULL}/7) closes could not be read, so it takes no label from "
            "them. The error: `gh: HTTP 502`\n",
            result.summary,
        )

    def test_files_that_cannot_be_read_are_taken_to_ship_one(self):
        # With shipped-paths set, a docs title takes 'semver: patch' when it changes a shipped
        # file, and when its files cannot be read: the fact says which.
        unread = route(r"/pulls/7/files", status=1, stderr="gh: Server Error (HTTP 502)")
        result = self.label([], unread, TITLE="docs: 📝 fix a typo", SHIPPED="src/**")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "- **Semver:** `semver: patch`, for a `docs` title, but the files it changes could "
            "not be read, so it is taken to ship one\n",
            result.summary,
        )
        self.assertIn(
            f"- The files [#7]({PULL}/7) changes could not be read, so it is taken to ship one. "
            "The error: `gh: Server Error (HTTP 502)`\n",
            result.summary,
        )
        shipped = route(r"/pulls/7/files", [[{"filename": "src/app.py"}]])
        result = self.label([], shipped, TITLE="docs: 📝 fix a typo", SHIPPED="src/**")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "- **Semver:** `semver: patch`, for a `docs` title, but it changes a file "
            "`shipped-paths` names\n",
            result.summary,
        )

    def test_a_line_with_a_comma_is_warned_about(self):
        # Each line is one entry, so a comma most likely joins two: a pair gives its type the rest
        # of the line as its label, and a pattern matches no file.
        files = route(r"/pulls/7/files", [[{"filename": "src/app.py"}]])
        result = self.label(
            [],
            files,
            TITLE="docs: 📝 fix a typo",
            TYPE_LABELS="feat=type: feature, fix=type: bug\ndocs=type: docs",
            SHIPPED="src/**, lib/**\n50%,x",
            INHERITED="",
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ⚠️ Type and semver labels: added 2 labels\n"),
            result.summary,
        )
        self.assertIn(
            "#### Warnings (3)\n\n"
            "- The `type-labels` line `feat=type: feature, fix=type: bug` holds a comma, but each "
            "line is one pair. Write one pair a line.\n"
            "- The `shipped-paths` line `src/**, lib/**` holds a comma, but each line is one "
            "pattern. Write one pattern a line.\n"
            "- The `shipped-paths` line `50%,x` holds a comma, but each line is one pattern. "
            "Write one pattern a line.\n",
            result.summary,
        )
        self.assertIn(
            "::warning title=Pull request labels::The shipped-paths line '50%25,x' holds a comma, "
            "but each line is one pattern. Write one pattern a line.\n",
            result.log,
        )
        self.assertEqual(result.log.count("holds a comma"), 3, result.log)

    def test_a_failed_call_is_its_own_failure(self):
        failing = route(
            r"/labels/semver", method="DELETE", status=1, stderr="gh: Server Error (HTTP 502)"
        )
        result = self.label(["semver: patch"], failing, TITLE="feat: ✨ a")
        self.assertEqual(result.code, 1)
        removal = "repos/owner/repo/issues/7/labels/semver%3A%20patch"
        self.assertIn(f"gh api DELETE {removal} failed: gh: Server Error (HTTP 502)", result.log)
        self.assertEqual(
            result.summary,
            "### ❌ Type and semver labels: could not finish\n\nThe call "
            f"`DELETE {removal}` failed: `gh: Server Error (HTTP 502)`\n",
        )

    def test_a_label_already_gone_is_no_failure(self):
        gone = route(
            r"/labels/semver",
            method="DELETE",
            status=1,
            stderr="gh: Label does not exist (HTTP 404)",
        )
        result = self.label(["semver: patch"], gone, TITLE="feat: ✨ a")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ✅ Type and semver labels: added 3 labels, 1 already gone\n"
            )
        )
        self.assertIn(
            "- Added `type: feature`\n- `semver: patch` was already gone\n", result.summary
        )
        self.assertIn(
            "- **Labels now:** `semver: minor`, `type: accessibility`, `type: feature`",
            result.summary,
        )

    def schedule(self, open_pulls=(), merged=(), latest=None, extra=(), **env):
        """Runs the step on the schedule with these open pull requests, these merged ones and the
        latest release as this route gives it (None: no release yet). Extra routes win."""
        if latest is None:
            latest = route(r"/releases/latest$", status=1, stderr="gh: Not Found (HTTP 404)")
        routes = [
            *extra,
            route(r"repos/owner/repo$", {"has_pull_requests": True}),
            route(r"/pulls\?state=open", [list(open_pulls)]),
            latest,
            route(r"/pulls\?state=closed", list(merged)),
            route(r"repos/owner/repo/labels/"),
            route(r"/issues/\d+/labels$", method="POST"),
            route(r"/issues/\d+/labels/", method="DELETE"),
        ]
        env = {**LABEL_ENV, "EVENT": "schedule", "NUMBER": "", "TITLE": "", "INHERITED": "", **env}
        return run(self.script, env, routes)

    def test_a_schedule_labels_open_and_merged_pull_requests_in_rows(self):
        open_pulls = [pull(n) for n in range(1, 55)] + [pull(55, title="Update things")]
        merged = [
            pull(
                60,
                title="feat: ✨ b",
                labels=["semver: minor", "type: feature"],
                updated_at="2026-11-05T00:00:00Z",
                merged_at="2026-11-04T00:00:00Z",
            ),
            pull(61, updated_at="2026-10-01T00:00:00Z", merged_at="2026-10-01T00:00:00Z"),
        ]
        release = {"tag_name": "v1.2.0", "published_at": "2026-11-01T10:00:00Z"}
        commit = {"commit": {"committer": {"date": "2026-10-31T16:00:00Z"}}}
        latest = route(r"/releases/latest$", release)
        result = self.schedule(open_pulls, merged, latest, [route(r"/commits/v1\.2\.0$", commit)])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ✅ Type and semver labels: checked 56 pull requests, 54 changed\n"
            )
        )
        for fact in (
            "- **Open pull requests:** 55, 54 changed",
            "- **Merged since the latest release:** 1, 0 changed",
            "- **Latest release:** `v1.2.0`, counted from its commit's date, "
            "`2026-10-31T16:00:00Z`",
        ):
            self.assertIn(fact, result.summary)
        self.assertIn(
            "#### Open pull requests (55)\n\n| Pull request | Change | Labels now |\n"
            f"| --- | --- | --- |\n| [#1]({PULL}/1) | Added `semver: patch`; Added `type: bug` | "
            "`semver: patch`, `type: bug` |\n",
            result.summary,
        )
        self.assertIn("…and 5 more, listed in the log.", result.summary)
        self.assertIn("#55: the title is not a Conventional Commit", result.log)
        self.assertIn(
            "#### Merged since the latest release (1)\n\n| Pull request | Change | Labels now |\n"
            f"| --- | --- | --- |\n| [#60]({PULL}/60) | none | `semver: minor`, `type: feature` |",
            result.summary,
        )
        self.assertNotIn(f"[#61]({PULL}/61)", result.summary)

    def test_merged_ones_count_from_the_date_of_the_release_s_commit(self):
        # The release holds no pull request merged after its tag's commit was made. Its created_at
        # is when its annotated tag was made, and it was published later still. Pull request 62
        # merged after the commit but before the tag, so the sweep labels it for the next release.
        # Pull request 63 merged before the commit was made, though after the commit's author date.
        release = {
            "tag_name": "v1.2.0",
            "created_at": "2026-12-15T00:38:11Z",
            "published_at": "2026-12-15T00:44:46Z",
        }
        dates = {
            "author": {"date": "2026-12-13T08:00:00Z"},
            "committer": {"date": "2026-12-14T11:21:34Z"},
        }
        commit = route(r"/commits/v1\.2\.0$", {"commit": dates})
        merged = [
            pull(62, updated_at="2026-12-14T18:00:00Z", merged_at="2026-12-14T18:00:00Z"),
            pull(63, updated_at="2026-12-14T09:00:00Z", merged_at="2026-12-14T09:00:00Z"),
        ]
        latest = route(r"/releases/latest$", release)
        result = self.schedule(merged=merged, latest=latest, extra=[commit])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "#### Merged since the latest release (1)\n\n| Pull request | Change | Labels now |\n"
            f"| --- | --- | --- |\n| [#62]({PULL}/62) | Added `semver: patch`; Added `type: bug` | "
            "`semver: patch`, `type: bug` |\n",
            result.summary,
        )
        self.assertNotIn(f"[#63]({PULL}/63)", result.summary)
        self.assertIn(
            "- **Latest release:** `v1.2.0`, counted from its commit's date, "
            "`2026-12-14T11:21:34Z`\n",
            result.summary,
        )

    def test_an_unreadable_release_commit_leaves_the_merged_ones_unchecked(self):
        # With no date for the release's commit, the job cannot tell which merged pull requests the
        # release holds, so it warns and labels only the open ones, as with an unreadable release.
        release = {
            "tag_name": "v1.2.0",
            "created_at": "2026-12-15T00:38:11Z",
            "published_at": "2026-12-15T00:44:46Z",
        }
        failing = route(r"/commits/v1\.2\.0$", status=1, stderr="gh: Server Error (HTTP 502)")
        merged = [pull(60, updated_at="2026-12-16T00:00:00Z", merged_at="2026-12-16T00:00:00Z")]
        latest = route(r"/releases/latest$", release)
        result = self.schedule([pull(1)], merged, latest, [failing])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Type and semver labels: checked 1 pull request, 1 changed\n\nLabeled each "
                "open pull request by its title, the issues it closes and, for Dependabot, the "
                "alerts it fixes. It labeled no merged pull request, since the latest release's "
                "commit could not be read.\n"
            )
        )
        self.assertIn(
            "- **Merged since the latest release:** not checked, since the latest release's commit "
            "could not be read\n",
            result.summary,
        )
        self.assertIn(
            "- **Latest release:** `v1.2.0`, whose commit could not be read, so no merged pull "
            "request was labeled\n",
            result.summary,
        )
        self.assertIn(
            "#### Warnings (1)\n\n- The latest release's commit could not be read, so merged pull "
            "requests were not labeled. The error: `gh: Server Error (HTTP 502)`\n",
            result.summary,
        )
        self.assertNotIn(f"[#60]({PULL}/60)", result.summary)
        self.assertFalse(result.called("GET", "pulls?state=closed"))

    def test_a_schedule_swaps_the_type_label_another_title_set(self):
        # A title changed in a run that could not write: the schedule swaps its type label.
        retitled = pull(1, labels=["semver: minor", "type: feature"])
        result = self.schedule([retitled])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            f"| [#1]({PULL}/1) | Added `semver: patch`; Added `type: bug`; "
            "Removed `semver: minor`; Removed `type: feature` | `semver: patch`, `type: bug` |",
            result.summary,
        )

    def test_a_label_another_run_removed_shows_in_its_row(self):
        gone = route(r"/issues/1/labels/", method="DELETE", status=1, stderr="gh: HTTP 404")
        result = self.schedule([pull(1, labels=["semver: minor"])], extra=[gone])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            f"| [#1]({PULL}/1) | Added `semver: patch`; Added `type: bug`; `semver: minor` was "
            "already gone | `semver: patch`, `type: bug` |",
            result.summary,
        )
        self.assertIn(
            "#1: semver: patch, type: bug; added semver: patch, type: bug; removed none; "
            "already gone: semver: minor.",
            result.log,
        )

    def test_an_unreadable_release_leaves_the_merged_ones_unchecked(self):
        latest = route(r"/releases/latest$", status=1, stderr="gh: Server Error (HTTP 500)")
        result = self.schedule(latest=latest)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Type and semver labels: no pull request to label\n\nNo pull request is "
                "open, and the merged ones were not checked, since the latest release could not "
                "be read.\n"
            )
        )
        self.assertIn(
            "- **Merged since the latest release:** not checked, since the latest release could "
            "not be read",
            result.summary,
        )
        self.assertIn(
            "#### Warnings (1)\n\n- The latest release could not be read, so merged pull requests "
            "were not labeled. The error: `gh: Server Error (HTTP 500)`\n",
            result.summary,
        )

    def test_with_no_release_yet_every_merged_one_counts(self):
        result = self.schedule()
        self.assertTrue(
            result.summary.startswith(
                "### ➖ Type and semver labels: no pull request to label\n\nNo pull request is "
                "open, and none merged since the latest release, so there is none to label.\n"
            )
        )
        self.assertIn(
            "- **Latest release:** none yet, so every merged pull request counts", result.summary
        )

    def test_a_repository_without_pull_requests_has_none_to_label(self):
        routes = [route(r"repos/owner/repo$", {"has_pull_requests": False})]
        result = run(self.script, {**LABEL_ENV, "EVENT": "schedule"}, routes)
        self.assertEqual(
            result.summary,
            "### ➖ Type and semver labels: pull requests turned off\n\n"
            "This repository has pull requests turned off, so there are none to label.\n",
        )

    def test_hostile_titles_and_labels_are_escaped(self):
        result = self.label(
            [],
            TITLE=f"fix: {HOSTILE}",
            OLD_TITLE=HOSTILE,
            TYPE_LABELS=f"fix={HOSTILE}",
            INHERITED="",
        )
        self.assertEqual(result.code, 0, result.log)
        escaped = "x\\]\\(https\\://evil\\.example\\)\\|\\<img src=x\\>\\@someone\\`"
        self.assertIn(f"- **Title:** fix: {escaped}", result.summary)
        self.assertIn(f"- **Retitled from:** {escaped}", result.summary)
        self.assertIn(f"- **Type label:** {SHOWN}", result.summary)
        self.assertIn(f"- Added {SHOWN}", result.summary)
        # Raw, only ever inside a code span, which renders no link, tag or mention.
        self.assertEqual(result.summary.count("evil.example"), result.summary.count(SHOWN))

    def test_labels_print_to_the_log_with_commands_stopped(self):
        # The labels the closed issue carries go into the pull request's line in the log.
        names = ["area: x\n::warning title=Injected::y", "area: z ##[warning]Forged"]
        issue = {
            "repository": {"nameWithOwner": "owner/repo"},
            "labels": {"nodes": [{"name": name} for name in names]},
        }
        closes = {"closingIssuesReferences": {"nodes": [issue]}}
        issues = route(
            r"^graphql$", {"data": {"repository": {"pullRequest": closes}}}, method="POST"
        )
        result = self.schedule([pull(1)], extra=[issues], INHERITED="area:")
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(commands(result.log), [])
        self.assertIn(
            "#1: area: x\\x0a::warning title=Injected::y, area: z ##[warning]Forged, "
            "semver: patch, type: bug; added area: x\\x0a::warning title=Injected::y, "
            "area: z ##[warning]Forged, semver: patch, type: bug; removed none.",
            stopped(result.log),
        )


@needs_yq
class FailedSetup(unittest.TestCase):
    """A step that fails before a job's script skips the one that writes the job's summary, so a
    last step writes it."""

    def test_a_failed_checkout_gives_the_size_job_its_heading(self):
        steps = steps_of("pr-size")
        self.assertEqual(steps[0]["id"], "checkout")
        last = steps[-1]
        self.assertEqual(last["if"], "${{ failure() && steps.checkout.outcome == 'failure' }}")
        result = run(last["run"], {})
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ❌ Size label: could not finish\n\nChecking out the repository failed, so no "
            "pull request was sized; the step's log says why.\n",
        )

    def test_a_failed_setup_step_gives_the_release_preview_job_its_heading(self):
        steps = steps_of("release-preview")
        checkouts = [
            s.get("id") for s in steps if s.get("uses", "").startswith("actions/checkout@")
        ]
        self.assertEqual(checkouts, ["checkout", "script"])
        last = steps[-1]
        self.assertEqual(
            last["if"],
            "${{ failure() && (steps.checkout.outcome == 'failure' "
            "|| steps.source.outcome == 'failure' || steps.script.outcome == 'failure') }}",
        )
        self.assertEqual(
            last["env"],
            {
                "CHECKOUT": "${{ steps.checkout.outcome }}",
                "SOURCE": "${{ steps.source.outcome }}",
            },
        )
        for checkout, source, failed in (
            ("failure", "skipped", "Checking out the repository"),
            ("success", "failure", "Finding the commit this workflow runs from"),
            ("success", "success", "Checking out the release script"),
        ):
            with self.subTest(checkout=checkout, source=source):
                result = run(last["run"], {"CHECKOUT": checkout, "SOURCE": source})
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(
                    result.summary,
                    f"### ❌ Release preview: could not finish\n\n{failed} failed, so no version "
                    "was worked out and no note written; the step's log says why.\n",
                )


@needs_yq
class ReleasePreviewGate(unittest.TestCase):
    """The first step, on a pull request event: a pull request that gets no note ends the job
    there, before the full checkout and the checkout of the script, with the summary the script
    would write."""

    BRANCHES = {"development": "Development", "prerelease": "Preview", "release": "Release"}

    def setUp(self):
        self.script, _ = step(
            WORKFLOW, "release-preview", "End early when the pull request gets no note"
        )

    def gate(self, base, head, repo="owner/repo", state="open", prerelease="Preview", moved=""):
        env = {
            "REPOSITORY": "owner/repo",
            "NUMBER": "7",
            "STATE": state,
            "BASE_REF": base,
            "HEAD_REF": head,
            "HEAD_REPOSITORY": repo,
            "RETARGETED_FROM": moved,
            "DEVELOPMENT_BRANCH": "Development",
            "PRERELEASE_BRANCH": prerelease,
            "RELEASE_BRANCH": "Release",
        }
        return run(self.script, env)

    def script_summary(self, pull, branches):
        """The summary release-version.py writes for pull request 7 when it gets no note."""
        report = {"repo": "owner/repo", "branches": branches, "notes": [], "others": [pull]}
        env = {"NUMBER": "7", "GITHUB_SERVER_URL": "https://github.com"}
        with mock.patch.dict(os.environ, env):
            return "\n".join(rv.preview_summary(report)) + "\n"

    def test_it_ends_the_job_for_each_pull_request_the_script_gives_no_note(self):
        cases = [
            # base, head, head repository, state
            ("Preview", "Development", "owner/repo", "open"),
            ("Release", "Preview", "owner/repo", "open"),
            ("Release", "fix/urgent", "owner/repo", "open"),
            ("Development", "feat/x", "owner/repo", "open"),
            ("Release", "Development", "owner/repo", "open"),
            ("Preview", f"feat/{HOSTILE}", "owner/repo", "open"),
            ("Preview", "Development", "fork/repo", "open"),
            # A fork deleted since: the event names no head repository.
            ("Release", "fix/urgent", "", "open"),
            ("Release", "fix/urgent", "owner/repo", "closed"),
        ]
        for base, head, repo, state in cases:
            with self.subTest(base=base, head=head, repo=repo, state=state):
                result = self.gate(base, head, repo, state)
                self.assertEqual(result.code, 0, result.log)
                pull = {
                    "number": 7,
                    "state": state,
                    "base": {"ref": base},
                    "head": {"ref": head, "repo": {"full_name": repo} if repo else None},
                }
                if rv.kind_of(pull, "owner/repo", self.BRANCHES) and state == "open":
                    self.assertEqual((result.outputs, result.summary, result.log), ("", "", ""))
                    continue
                self.assertEqual(result.outputs, "note=false\n")
                self.assertEqual(result.summary, self.script_summary(pull, self.BRANCHES))
                self.assertEqual(
                    result.log, "#7 is no open promotion or hotfix, so it gets no version note.\n"
                )

    def test_a_base_moved_off_a_promotion_s_branch_goes_on_to_the_script(self):
        # The script then edits a note the pull request had to say it no longer applies.
        for moved in ("Release", "Preview"):
            with self.subTest(moved=moved):
                result = self.gate("Development", "fix/a", moved=moved)
                self.assertEqual((result.code, result.outputs, result.summary), (0, "", ""))
        # Off any other branch, or from a fork or once closed, it has no note to change.
        for moved, repo, state in (
            ("Experimental", "owner/repo", "open"),
            ("Release", "fork/repo", "open"),
            ("Release", "owner/repo", "closed"),
        ):
            with self.subTest(moved=moved, repo=repo, state=state):
                result = self.gate("Development", "fix/a", repo, state, moved=moved)
                self.assertEqual((result.code, result.outputs), (0, "note=false\n"))

    def test_with_notes_off_it_ends_the_job_for_every_pull_request(self):
        result = self.gate("Preview", "Development", prerelease="")
        self.assertEqual((result.code, result.outputs), (0, "note=false\n"), result.log)
        branches = {**self.BRANCHES, "prerelease": ""}
        self.assertEqual(result.summary, self.script_summary({}, branches))
        self.assertTrue(result.summary.startswith("### ➖ Release preview: version notes off\n"))

    def test_the_development_branch_is_the_default_branch_where_the_input_is_empty(self):
        _, env = step(WORKFLOW, "release-preview", "End early when the pull request gets no note")
        self.assertEqual(
            env["DEVELOPMENT_BRANCH"],
            "${{ inputs.development-branch || github.event.repository.default_branch }}",
        )

    def test_the_checkouts_and_the_script_wait_for_it(self):
        steps = steps_of("release-preview")
        self.assertEqual(
            (steps[0]["id"], steps[0]["if"]), ("gate", "github.event_name == 'pull_request'")
        )
        # Each step up to the script's; the last writes the summary of a failed checkout.
        for later in steps[1:-1]:
            with self.subTest(step=later["name"]):
                self.assertEqual(later["if"], "steps.gate.outputs.note != 'false'")
        self.assertEqual(steps[-2]["name"], "Write the version note")


@needs_yq
class ReleasePreviewOrder(unittest.TestCase):
    def test_it_runs_after_the_labels_job_whatever_that_ended_in(self):
        """A hotfix's note counts its semver label above its title, and a label the labels job
        changes with this run's token starts no run, so the note waits for that job."""
        out = subprocess.run(
            ["yq", "--output-format=json", ".", str(WORKFLOWS / WORKFLOW)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        job = json.loads(out)["jobs"]["release-preview"]
        self.assertEqual(job["needs"], "pr-labels")
        for event in ("pull_request", "schedule", "workflow_dispatch", "push"):
            for status in ("success", "failure", "cancelled"):
                with self.subTest(event=event, status=status):
                    expected = event != "push" and status != "cancelled"
                    github = Context(event_name=event)
                    self.assertEqual(runs(job["if"], github, status=status), expected)


if __name__ == "__main__":
    unittest.main()
