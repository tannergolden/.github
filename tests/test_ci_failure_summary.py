"""CI Failure: the summary the tracking step writes for each outcome, run as the workflow runs it
with a fake gh."""

import re
import unittest

from fake_api import needs_yq
from fake_gh import HOSTILE, route, run, step

SHA = "c" * 64
ENV = {
    "REPOSITORY": "owner/repo",
    "RUN_ID": "1",
    "RUN_NUMBER": "41",
    "RUN_ATTEMPT": "1",
    "CHECK_RUN_ID": "7",
    "WORKFLOW": "📤 Push",
    "BRANCH": "Development",
    "SHA": SHA,
    "SERVER": "https://github.com",
    "LABEL": "ci: failure",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
}
TITLE = "📤 Push is failing on Development"
ISSUE_5 = "[#5](https://github.com/owner/repo/issues/5)"
# The open issue that tracks the failure, opened by the account the run's token acts as.
TRACKING = {"number": 5, "title": TITLE, "user": {"login": "github-actions[bot]", "type": "Bot"}}


def job(name, conclusion, check_run=1, status="completed"):
    """A job of the run, as the jobs API lists it."""
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "check_run_url": f"https://api.github.com/repos/owner/repo/check-runs/{check_run}",
    }


# This job's own entry: it is still running when it reads the run's jobs.
ITSELF = job("ci-failure / CI failure", None, 7, "in_progress")


def routes(jobs, issues=(), has_issues=True, label=True, newest=1, comments=()):
    """The answers for a run with these other jobs and these open issues."""
    found = [
        route(r"actions/runs/1/attempts/1/jobs", [{"jobs": [*jobs, ITSELF]}]),
        route(r"^repos/owner/repo$", {"has_issues": has_issues}),
        route(r"/actions/runs/1$", {"id": 1, "workflow_id": 5}),
        route(
            r"/actions/workflows/5/runs\?",
            {
                "workflow_runs": [
                    {
                        "id": newest,
                        "html_url": f"https://github.com/owner/repo/actions/runs/{newest}",
                    }
                ]
            },
        ),
        route(r"/issues\?state=open", [list(issues)]),
        route(r"/issues/\d+/comments\?", [list(comments)]),
        route(r"/issues/\d+/comments$", {}, method="POST"),
        route(r"/issues/\d+$", {}, method="PATCH"),
        route(r"/issues$", {"number": 7}, method="POST"),
    ]
    if label:
        found.append(route(r"/labels/ci%3A%20failure$", {}))
    return found


FAILED = [
    job("baseline-checks / Gitleaks", "failure"),
    job("content-checks / Prose lint", "timed_out"),
    job("content-checks / License check", "success"),
]
PASSED = [job("baseline-checks / Gitleaks", "success")]


@needs_yq
class CIFailureSummary(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("ci-failure.yml", "track", "Open, update or close the tracking issue")

    def track(self, found, **env):
        return run(self.script, {**ENV, **env}, found)

    def test_a_topic_branch_is_not_tracked_and_says_so(self):
        result = self.track([], BRANCH="feat/x")
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.calls, [])
        self.assertTrue(result.summary.startswith("### ➖ CI failure: not tracked\n"))
        self.assertIn(
            "`feat/x` is not a long-lived branch, so its failures are not tracked.",
            result.summary,
        )

    def test_a_branch_whose_name_holds_the_list_s_comma_is_not_tracked(self):
        result = self.track([], BRANCH="Development,Preview")
        self.assertEqual(result.calls, [])
        self.assertTrue(result.summary.startswith("### ➖ CI failure: not tracked\n"))

    def test_a_first_failure_opens_a_labeled_issue_and_lists_the_jobs(self):
        result = self.track(routes(FAILED))
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("POST", "repos/owner/repo/issues"))
        self.assertTrue(
            result.summary.startswith("### ⚠️ CI failure: 2 failed jobs on `Development`\n")
        )
        self.assertIn(
            "Opened [#7](https://github.com/owner/repo/issues/7) to track the failure, "
            "labeled `ci: failure`.",
            result.summary,
        )
        self.assertIn(
            f"- **Commit:** [`{SHA[:12]}`](https://github.com/owner/repo/commit/{SHA})",
            result.summary,
        )
        self.assertIn("#### Jobs (3)", result.summary)
        self.assertIn("| `baseline-checks / Gitleaks` | `failure` |", result.summary)
        self.assertIn("| `content-checks / License check` | `success` |", result.summary)
        self.assertNotIn("CI failure | ", result.summary)

    def test_a_missing_label_is_named(self):
        result = self.track(routes(FAILED, label=False))
        self.assertIn(
            "to track the failure; the label `ci: failure` does not exist here, so it has none.",
            result.summary,
        )

    def test_a_later_failure_adds_the_run_to_the_open_issue(self):
        result = self.track(routes(FAILED, issues=[TRACKING]))
        self.assertTrue(result.called("POST", "issues/5/comments"))
        self.assertIn(f"Added this run to {ISSUE_5}, which tracks the failure.", result.summary)

    def test_a_rerun_says_the_issue_names_it_already(self):
        run_link = {
            "body": "It failed again, in [this run](https://github.com/owner/repo/actions/runs/1).",
            "user": TRACKING["user"],
        }
        result = self.track(routes(FAILED[:1], issues=[TRACKING], comments=[run_link]))
        self.assertFalse(result.called("POST", "issues/5/comments"))
        self.assertTrue(
            result.summary.startswith("### ⚠️ CI failure: 1 failed job on `Development`\n")
        )
        self.assertIn(
            f"{ISSUE_5} already names this run, so it gets no second comment.",
            result.summary,
        )

    def test_a_passing_run_closes_the_issue(self):
        result = self.track(routes(PASSED, issues=[TRACKING]))
        self.assertTrue(result.called("PATCH", "issues/5"))
        self.assertTrue(result.summary.startswith("### ✅ CI failure: `Development` passes\n"))
        self.assertIn(f"Closed {ISSUE_5}, since the branch passes again.", result.summary)

    def test_a_pass_only_on_a_rerun_leaves_the_issue_open_and_says_why(self):
        failure = {
            "body": (
                f"It failed again at {SHA}, in "
                "[this run](https://github.com/owner/repo/actions/runs/1)."
            ),
            "user": TRACKING["user"],
        }
        found = [
            route(r"actions/runs/1/attempts/2/jobs", [{"jobs": [*PASSED, ITSELF]}]),
            *routes(PASSED, issues=[TRACKING], comments=[failure]),
        ]
        result = self.track(found, RUN_ATTEMPT="2")
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("PATCH", "issues/5"))
        self.assertTrue(
            result.summary.startswith("### 🔁 CI failure: `Development` passes only on a re-run\n")
        )
        self.assertIn(
            f"Left {ISSUE_5} open: `Development` failed at this commit before, and passes only on "
            "attempt 2 of this run, so a check may be flaky.",
            result.summary,
        )
        self.assertIn("- **Run attempt:** 2", result.summary)

    def test_a_passing_run_with_nothing_open_says_so(self):
        result = self.track(routes(PASSED))
        self.assertIn(
            "No issue tracks a failure here, so there is nothing to close.",
            result.summary,
        )

    def test_an_unfinished_job_leaves_the_issue_and_says_which(self):
        jobs = [*PASSED, job("content-checks / Merge conflict", None, status="in_progress")]
        result = self.track(routes(jobs, issues=[TRACKING]))
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("POST", "issues/5/comments"))
        self.assertTrue(result.summary.startswith("### ⏸️ CI failure: left as it is\n"))
        self.assertIn(
            "Left the tracking issue as it is: `content-checks / Merge conflict` did not "
            "finish, so this run cannot tell whether `Development` passes.",
            result.summary,
        )
        self.assertIn("| `content-checks / Merge conflict` | `in_progress` |", result.summary)

    def test_a_job_past_its_time_limit_counts_as_failed_and_shows_as_cancelled(self):
        # GitHub ends a job that runs past its time limit as cancelled.
        jobs = [*PASSED, job("test / Unit tests", "cancelled")]
        for has_issues in (True, False):
            with self.subTest(has_issues=has_issues):
                result = self.track(routes(jobs, has_issues=has_issues))
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(
                    result.summary.startswith("### ⚠️ CI failure: 1 failed job on `Development`\n")
                )
                self.assertIn("| `test / Unit tests` | `cancelled` |", result.summary)

    def test_a_failed_job_is_tracked_even_when_another_was_cancelled(self):
        # A fail-fast matrix cancels the rest once one leg fails: the failure still counts.
        jobs = [*FAILED, job("content-checks / Merge conflict", "cancelled")]
        result = self.track(routes(jobs))
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("POST", "repos/owner/repo/issues"))
        self.assertTrue(
            result.summary.startswith("### ⚠️ CI failure: 2 failed jobs on `Development`\n")
        )
        self.assertIn("| `content-checks / Merge conflict` | `cancelled` |", result.summary)
        result = self.track(routes(jobs, has_issues=False))
        self.assertTrue(
            result.summary.startswith("### ⚠️ CI failure: 2 failed jobs on `Development`\n")
        )

    def test_a_newer_run_is_linked_as_the_one_that_decides(self):
        result = self.track(routes(FAILED, newest=2))
        self.assertFalse(result.called("POST", "repos/owner/repo/issues"))
        self.assertTrue(result.summary.startswith("### ⏭️ CI failure: left to a newer run\n"))
        self.assertIn(
            "Left the tracking issue as it is: [a newer run]"
            "(https://github.com/owner/repo/actions/runs/2) on `Development` decides whether the "
            "branch passes.",
            result.summary,
        )

    def test_a_job_without_its_own_entry_says_why_it_could_not_finish(self):
        result = self.track(routes(PASSED), CHECK_RUN_ID="")
        self.assertEqual(result.code, 1, result.log)
        self.assertTrue(result.summary.startswith("### ❌ CI failure: could not finish\n"))
        self.assertIn(
            "so it cannot tell whether the others have finished: `job.check_run_id is empty`.",
            result.summary,
        )

    def test_issues_turned_off_are_named_in_either_outcome(self):
        result = self.track(routes(FAILED, has_issues=False))
        self.assertIn("::warning title=CI failure::", result.log)
        self.assertTrue(
            result.summary.startswith("### ⚠️ CI failure: 2 failed jobs on `Development`\n")
        )
        self.assertIn("issues turned off, so no issue tracks the failure.", result.summary)
        result = self.track(routes(PASSED, has_issues=False))
        self.assertTrue(result.summary.startswith("### ✅ CI failure: `Development` passes\n"))
        self.assertIn("issues turned off, so no issue tracks failures.", result.summary)

    def test_issues_turned_off_warn_with_the_job_names_escaped(self):
        """A job name is untrusted, so a newline in it cannot start a command of its own."""
        jobs = [job("x\n::error::Forged", "failure"), job("y\r%0A", "failure")]
        result = self.track(routes(jobs, has_issues=False))
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "::warning title=CI failure::This repository has issues turned off, so no issue "
            "tracks the failure of x%0A::error::Forged, y%0D%250A.\n",
            result.log,
        )
        self.assertIsNone(re.search(r"^::error", result.log, re.M), result.log)

    def test_issues_turned_off_and_an_unfinished_job_cannot_tell_whether_the_branch_passes(self):
        jobs = [*PASSED, job("content-checks / Merge conflict", None, status="in_progress")]
        result = self.track(routes(jobs, has_issues=False))
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⏸️ CI failure: cannot tell whether `Development` passes\n"
            )
        )
        self.assertIn(
            "`content-checks / Merge conflict` did not finish, so this run cannot tell "
            "whether `Development` passes. This repository has issues turned off",
            result.summary,
        )

    def test_a_failed_call_fails_the_job_and_says_which_call(self):
        found = [
            route(
                r"actions/runs/1/attempts/1/jobs",
                status=1,
                stderr="gh: Forbidden (HTTP 403)",
            )
        ]
        result = self.track(found)
        self.assertEqual(result.code, 1)
        self.assertIn("### ❌ CI failure: could not finish", result.summary)
        self.assertIn(
            "The call `GET repos/owner/repo/actions/runs/1/attempts/1/jobs?per_page=100` failed: "
            "`gh: Forbidden (HTTP 403)`",
            result.summary,
        )

    def test_a_long_job_list_is_cut_and_hostile_names_are_escaped(self):
        jobs = [job(f"check {n}", "success") for n in range(55)] + [
            job("a|b<img src=x>[l](u)", "failure")
        ]
        result = self.track(routes(jobs))
        self.assertIn("#### Jobs (56)", result.summary)
        self.assertIn("…and 6 more, listed in the log.", result.summary)
        self.assertIn("a|b<img src=x>[l](u) (failure)", result.log)
        result = self.track(routes([job("a|b<img src=x>[l](u)", "failure")]))
        self.assertIn("| `a\\|b<img src=x>[l](u)` | `failure` |", result.summary)
        # A job name is a code span, so it cannot link, mention or hold HTML; its pipe is escaped.
        result = self.track(routes([job(HOSTILE, "failure")]))
        self.assertIn(
            "| `` x](https://evil.example)\\|<img src=x>@someone` `` | `failure` |", result.summary
        )

    def test_a_job_list_in_the_log_runs_no_command(self):
        """The runner obeys a `##[command]` anywhere in a line, so the names print with commands
        stopped, under a new token each run."""
        jobs = [job(f"check {n}", "success") for n in range(51)] + [
            job("x ##[warning]Forged", "failure"),
            job("y\r::warning title=Forged::z", "failure"),
        ]
        tokens = []
        for _ in range(2):
            lines = self.track(routes(jobs)).log.splitlines()
            listed = next(i for i, line in enumerate(lines) if line.startswith("Jobs: "))
            stop = re.fullmatch(r"::stop-commands::([0-9a-f]{32})", lines[listed - 1])
            self.assertIsNotNone(stop, lines[listed - 1])
            self.assertEqual(lines[listed + 1], f"::{stop.group(1)}::")
            self.assertIn("x ##[warning]Forged (failure)", lines[listed])
            self.assertIn("y ::warning title=Forged::z (failure)", lines[listed])
            tokens.append(stop.group(1))
        self.assertNotEqual(tokens[0], tokens[1])


if __name__ == "__main__":
    unittest.main()
