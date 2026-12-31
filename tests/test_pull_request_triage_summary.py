"""Pull Request Triage: the run summary of each job, run as the workflow runs its steps with a fake
gh."""

import json
import re
import tempfile
import unittest
from pathlib import Path

from fake_gh import HOSTILE, WORKFLOWS, git, needs_yq, route, run, step
from workflow_files import read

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
    "SMALL_AT": "50",
    "MEDIUM_AT": "100",
    "LARGE_AT": "250",
    "EXTRA_LARGE_AT": "500",
    "MEDIUM_FILES_AT": "20",
    "LARGE_FILES_AT": "50",
    "SPLIT_ABOVE": "1000",
    "REQUIRE_SPLIT": "false",
    "LABELS": "size: extra small, size: small, size: medium, size: large, size: extra large",
}

THRESHOLDS = (
    "- **Thresholds:** `size: extra small` below 50 counted lines, `size: small` from 50, "
    "`size: medium` from 100 or 20 files, `size: large` from 250 or 50 files, "
    "`size: extra large` from 500"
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
            route(r"repos/owner/repo$", {"has_pull_requests": True, "default_branch": "main"}),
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
            changed("src/app.py", 60, 5),
            changed("package-lock.json", 400, 100),
            changed("dist/bundle.js", 1000),
            changed("old.txt", deletions=20, status="removed"),
        ]
        result = self.size(files, labels=["size: large", "bug"])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ✅ Size label: `size: small` for 65 lines\n\n")
        )
        self.assertIn(
            f"Sized [#12]({PULL}/12) by the lines a person reads: lines added plus lines removed, "
            "leaving out lockfiles, generated files and files deleted whole, with the tests that "
            "come with a change at half.",
            result.summary,
        )
        for fact in (
            f"- **Pull request:** [#12]({PULL}/12)",
            "- **Counted:** 65 lines in 1 file",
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
        result = self.size([changed("a.py", 120)], **fork)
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
        result = self.size([changed("a.py", 120)], **{**fork, "HEAD_REPOSITORY": ""})
        self.assertIn("but it is in a deleted fork, not this repository", result.summary)

    def test_a_read_only_run_says_what_it_would_set(self):
        result = self.size([changed("a.py", 120)], HEAD_REPOSITORY="someone/fork", READ_ONLY="true")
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
        self.assertIn("- **Counted:** 120 lines in 1 file", result.summary)
        self.assertNotIn("Promotion", result.summary)
        self.assertFalse(result.called("POST", "labels") or result.called("DELETE", "labels"))

    def test_a_label_missing_here_needs_a_look(self):
        routes = [
            route(r"/pulls/12/files", [[changed("a.py", 120)]]),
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
        result = self.size(routes=[failing, *self.routes([changed("a.py", 120)])])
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

    def test_a_pull_request_past_the_limit_is_asked_to_split(self):
        result = self.size([changed("a.py", 1500)])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith("### ⚠️ Size label: 1500 lines, more than 1000\n"))
        self.assertIn(
            "It is past 1000, where a pull request gets hard to review, so split it if you can.",
            result.summary,
        )
        self.assertIn("- **Label:** added `size: extra large`", result.summary)
        self.assertIn(
            "::warning title=Pull request size::1500 counted lines is more than 1000, past which a "
            "pull request is hard to review. Split it if you can.\n",
            result.log,
        )
        self.assertEqual(result.outputs, "label=size: extra large\n")

    def test_one_past_the_limit_fails_where_the_caller_asks(self):
        result = self.size([changed("a.py", 1500)], REQUIRE_SPLIT="true")
        self.assertEqual(result.code, 1)
        self.assertTrue(
            result.summary.startswith("### ❌ Size label: 1500 lines, more than 1000\n")
        )
        self.assertIn("so the check fails: split it.\n", result.summary)
        self.assertIn("- **Label:** added `size: extra large`", result.summary)
        self.assertIn("::error title=Pull request size::1500 counted lines", result.log)

    def test_as_many_lines_as_the_limit_need_no_split(self):
        for env in ({}, {"SPLIT_ABOVE": "0"}):
            lines = 1500 if env else 1000
            with self.subTest(lines=lines):
                result = self.size([changed("a.py", lines)], REQUIRE_SPLIT="true", **env)
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(
                    result.summary.startswith(
                        f"### ✅ Size label: `size: extra large` for {lines} lines\n"
                    )
                )
                self.assertNotIn("Split it", result.log)

    def test_each_label_starts_at_its_own_number(self):
        for lines, label in (
            (0, "extra small"),
            (49, "extra small"),
            (50, "small"),
            (99, "small"),
            (100, "medium"),
            (249, "medium"),
            (250, "large"),
            (499, "large"),
            (500, "extra large"),
        ):
            with self.subTest(lines=lines):
                self.assertEqual(
                    self.size([changed("a.py", lines)]).outputs, f"label=size: {label}\n"
                )

    def test_tests_that_come_with_a_change_count_at_half(self):
        files = [changed("src/a.py", 30), changed("tests/test_a.py", 40, 1)]
        result = self.size(files)
        self.assertTrue(
            result.summary.startswith("### ✅ Size label: `size: small` for 51 lines\n")
        )
        self.assertIn(
            "- **Counted:** 51 lines in 2 files, 41 test lines among them counted at half\n",
            result.summary,
        )

    def test_tests_on_their_own_count_in_full(self):
        # A lockfile beside them is no change they test.
        files = [changed("tests/test_a.py", 60), changed("uv.lock", 9)]
        result = self.size(files)
        self.assertIn("- **Counted:** 60 lines in 1 file\n", result.summary)

    def test_many_files_raise_the_label_and_never_past_large(self):
        def spread(count):
            return [changed(f"src/{n}.py", 1) for n in range(count)]

        result = self.size(spread(20))
        self.assertTrue(
            result.summary.startswith(
                "### ✅ Size label: `size: medium` for 20 lines in 20 files\n"
            )
        )
        self.assertIn(
            "- **Raised:** from `size: extra small`, since it changes 20 files\n", result.summary
        )
        for files, label in (
            (spread(19), "extra small"),
            (spread(49), "medium"),
            (spread(50), "large"),
            (spread(400), "large"),
            # Enough lines of their own need no raising.
            (spread(20) + [changed("a.py", 300)], "large"),
            # A file left out of the count is none a person reads.
            (spread(19) + [changed("uv.lock", 1)], "extra small"),
        ):
            with self.subTest(files=len(files), label=label):
                result = self.size(files)
                self.assertEqual(result.outputs, f"label=size: {label}\n")
        self.assertNotIn("Raised", result.summary)

    def test_what_counts_as_a_test(self):
        tests = """
            tests/test_a.py src/pkg/test_a.py a/conftest.py pkg/x_test.go src/a.test.ts
            src/a.spec.tsx src/__tests__/a.js app/src/test/java/A.java app/src/androidTest/B.kt
            src/FooTest.java src/FooTests.cs My.App.Tests/Foo.cs AppUITests/Login.swift
            spec/models/user_spec.rb a/user_spec.rb Foo.Tests.ps1 x/y.snap run.bats login.feature
            e2e/login.ts cypress/fixtures/a.json tests/fixtures/data.json integration_tests/a.rs
            src/tests.rs test.sh a/test-utils.ts FooSpec.scala testdata/x.golden
        """
        others = """
            src/app.py src/latest.py src/contest.py src/Contest.java src/attestation.go
            .github/workflows/test.yml app.spec openapi.spec.yaml docs/tests.md tests/README.md
            src/ABTest.java src/testimonials.tsx src/testing.py Makefile test src/greatest/a.py
            specs/feature/plan.md src/inspect.py src/spectrum.js test-results.html
        """
        # Each file changes its own power of two, so the lines counted at half name the tests.
        paths = (tests + others).split()
        result = self.size([changed(path, 2**n) for n, path in enumerate(paths)])
        halved = int(re.search(r", (\d+) test lines among them", result.summary)[1])
        self.assertEqual(
            [path for n, path in enumerate(paths) if halved >> n & 1], tests.split(), result.log
        )

    def test_the_step_reads_each_input_and_these_tests_run_its_defaults(self):
        _, env = step(WORKFLOW, "pr-size", "Count and label")
        self.assertEqual(set(env) - {"GH_TOKEN"}, set(SIZE_ENV))
        inputs = read(WORKFLOWS / WORKFLOW)["on"]["workflow_call"]["inputs"]
        names = {"LONG_LIVED": "long-lived-branches", "LABELS": "size-labels"}
        for key, value in SIZE_ENV.items():
            name = names.get(key, key.lower().replace("_", "-"))
            if name in inputs:
                with self.subTest(input=name):
                    self.assertEqual(env[key], f"${{{{ inputs.{name} }}}}")
                    if name != "lockfiles":
                        self.assertEqual(json.dumps(inputs[name]["default"]).strip('"'), value)

    def test_every_input_is_read_by_a_job(self):
        workflow = read(WORKFLOWS / WORKFLOW)
        self.assertEqual(
            set(re.findall(r"\$\{\{ inputs\.([a-z-]+) \}\}", json.dumps(workflow["jobs"]))),
            set(workflow["on"]["workflow_call"]["inputs"]),
        )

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
        result = self.size(routes=[gone, *self.routes([changed("a.py", 60)], ["size: large"])])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ✅ Size label: `size: small` for 60 lines\n")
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
            "#### Pull requests (55)\n\n"
            "| Pull request | Counted lines | Files | Left out | Size label |",
            result.summary,
        )
        self.assertIn(
            f"| [#1]({PULL}/1) | 3 | 1 | 0 | `size: extra small`, already set |", result.summary
        )
        self.assertIn(f"| [#2]({PULL}/2) | 3 | 1 | 0 | added `size: extra small` |", result.summary)
        # Fifty rows and the promotion's link; the log lists the rest.
        self.assertEqual(result.summary.count(f"]({PULL}/"), 51)
        self.assertIn("…and 5 more, listed in the log.", result.summary)
        self.assertIn("#55: 3 lines in 1 file, 0 left out, size: extra small (added)", result.log)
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
        self.assertIn(
            f"| [#5]({PULL}/5) | 3 | 1 | 500 | added `size: extra small` |", result.summary
        )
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
        self.assertIn(f"| [#1]({PULL}/1) | 3 | 1 | 0 | added `size: extra small` |", result.summary)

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
        routes = [
            route(r"repos/owner/repo$", {"has_pull_requests": False, "default_branch": "main"})
        ]
        result = run(self.script, {**SIZE_ENV, "EVENT": "schedule"}, routes, cwd=self.checkout)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ➖ Size label: pull requests turned off\n\n"
            "This repository has pull requests turned off, so there are none to size.\n",
        )

    def test_hostile_paths_labels_and_branches_come_out_as_code(self):
        labels = f"xs, s, {HOSTILE}, l, xl"
        files = [changed("a.py", 120), changed(HOSTILE, deletions=4, status="removed")]
        result = self.size(files, LABELS=labels)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith(f"### ✅ Size label: {SHOWN} for 120 lines\n"))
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
            "#1: 3 lines in 1 file, 0 left out, xs\\x0a::warning title=Injected::y (added); "
            "removed none.",
            listed,
        )
        self.assertIn("#2: a promotion from Development ##[warning]Forged, not sized.", listed)


@needs_yq
class FailedSetup(unittest.TestCase):
    """A step that fails before a job's script skips the one that writes the job's summary, so a
    last step writes it."""

    def test_a_failed_checkout_gives_the_size_job_its_heading(self):
        steps = read(WORKFLOWS / WORKFLOW)["jobs"]["pr-size"]["steps"]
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


if __name__ == "__main__":
    unittest.main()
