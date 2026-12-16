"""CI Failure: the step that opens, updates or closes the issue tracking a failing long-lived
branch, run as the workflow runs it with a fake gh."""

import re
import unittest

from fake_api import needs_yq
from fake_gh import route, run, step

ENV = {
    "REPOSITORY": "owner/repo",
    "RUN_ID": "100",
    "RUN_ATTEMPT": "1",
    "CHECK_RUN_ID": "7",
    "WORKFLOW": "Push",
    "BRANCH": "Development",
    "SHA": "a" * 64,
    "SERVER": "https://github.com",
    "LABEL": "ci: failure",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
}
TITLE = "Push is failing on Development"
RUN = "https://github.com/owner/repo/actions/runs/100"
NEWER = "https://github.com/owner/repo/actions/runs/101"


def job(check_run, name, conclusion, status="completed"):
    """A job of the run, as the jobs API lists it."""
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "check_run_url": f"https://api.github.com/repos/owner/repo/check-runs/{check_run}",
    }


# This job's own entry: it is still running when it reads the run's jobs.
ITSELF = job(7, "ci-failure / CI failure", None, "in_progress")
PASSED = job(9, "push-content-checks / License check", "success")


def issue(number, body=""):
    """An open tracking issue."""
    return {"number": number, "title": TITLE, "body": body}


@needs_yq
class CIFailure(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("ci-failure.yml", "track", "Open, update or close the tracking issue")

    def track(self, jobs, issues=(), routes=(), **env):
        """Runs the step after a run with these other jobs, with these issues open. The run is the
        newest of its workflow on the branch, and no issue has comments, unless routes say not."""
        return run(
            self.script,
            {**ENV, **env},
            [
                *routes,
                route(r"/attempts/1/jobs", [{"jobs": [ITSELF, *jobs]}]),
                route(r"^repos/owner/repo$", {"has_issues": True}),
                route(r"/actions/runs/100$", {"id": 100, "workflow_id": 5}),
                route(
                    r"/actions/workflows/5/runs\?",
                    {"workflow_runs": [{"id": 100, "html_url": RUN}]},
                ),
                route(r"/issues\?state=open", [list(issues)]),
                route(r"/issues/\d+/comments\?", [[]]),
                route(r"/labels/", {"name": "ci: failure"}),
                route(r"/issues$", {"number": 9}, method="POST"),
                route(r"/issues/\d+/comments", {}, method="POST"),
                route(r"/issues/\d+$", {}, method="PATCH"),
            ],
        )

    def test_another_job_cancelled_or_unfinished_leaves_the_issue_as_it_is(self):
        cases = {
            "cancelled": job(8, "push-baseline-checks / Gitleaks", "cancelled"),
            # Its check run ID starts with this job's, which must not pass for it.
            "still running": job(70, "push-content-checks / Prose lint", None, "in_progress"),
        }
        for case, other in cases.items():
            with self.subTest(case):
                result = self.track([other, PASSED], issues=[issue(3)])
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("POST", "repos/owner/repo/issues"))
                self.assertFalse(result.called("PATCH", "repos/owner/repo/issues"))
                note = (
                    f"Left the tracking issue as it is: {other['name']} "
                    f"({other['conclusion'] or other['status']}) did not finish, so this run "
                    "cannot tell whether Development passes."
                )
                self.assertIn(note, result.log)
                self.assertIn(
                    f"Left the tracking issue as it is: `{other['name']}` did not finish, so this "
                    "run cannot tell whether `Development` passes.",
                    result.summary,
                )
        with self.subTest("only this job still running"):
            failed = job(8, "push-baseline-checks / Gitleaks", "failure")
            result = self.track([failed, PASSED], issues=[issue(3)])
            self.assertEqual(result.code, 0, result.log)
            self.assertTrue(result.called("POST", "repos/owner/repo/issues/3/comments"))
            self.assertIn("#3: added this failed run.", result.log)

    def test_a_failed_job_is_tracked_even_when_another_was_cancelled(self):
        """A fail-fast matrix cancels the jobs beside one that fails, and the run still fails."""
        failed = job(8, "push-baseline-checks / Gitleaks", "failure")
        cancelled = job(10, "push-content-checks / Prose lint", "cancelled")
        with self.subTest("no issue open"):
            result = self.track([failed, cancelled, PASSED])
            self.assertEqual(result.code, 0, result.log)
            self.assertTrue(result.called("POST", "repos/owner/repo/issues"))
            self.assertIn("#9: opened for this failure.", result.log)
        with self.subTest("an issue open"):
            result = self.track([failed, cancelled, PASSED], issues=[issue(3)])
            self.assertEqual(result.code, 0, result.log)
            self.assertTrue(result.called("POST", "repos/owner/repo/issues/3/comments"))
            self.assertIn("#3: added this failed run.", result.log)

    def test_a_job_that_cannot_find_its_own_entry_fails_and_says_why(self):
        """Without its own entry, the job would read itself as unfinished and never close the issue,
        so it fails instead, in an error that cannot start another command."""
        cases = {
            "": "job.check_run_id is empty",
            "5": "no job has check run 5, the ID job.check_run_id gives",
            "5%\n::error::forged": (
                "no job has check run 5%25%0A::error::forged, the ID job.check_run_id gives"
            ),
        }
        for check_run, why in cases.items():
            with self.subTest(check_run=check_run):
                result = self.track([PASSED], issues=[issue(3)], CHECK_RUN_ID=check_run)
                self.assertEqual(result.code, 1, result.log)
                self.assertIn(
                    "::error title=CI failure::This job cannot find its own entry among the run's "
                    f"jobs, so it cannot tell whether the others have finished: {why}.\n",
                    result.log,
                )
                self.assertIsNone(re.search(r"^::error::", result.log, re.M), result.log)
                self.assertFalse(result.called("POST", "repos/owner/repo/issues"))
                self.assertFalse(result.called("PATCH", "repos/owner/repo/issues"))

    def test_a_run_a_newer_run_follows_leaves_the_issue_to_it(self):
        newer = route(
            r"/actions/workflows/5/runs\?", {"workflow_runs": [{"id": 101, "html_url": NEWER}]}
        )
        cases = {
            # Overlapping failed runs would each open an issue.
            "failed": ([job(8, "push-baseline-checks / Gitleaks", "failure")], []),
            # An older run that passes and finishes late would close it while the tip fails.
            "passed": ([PASSED], [issue(3)]),
        }
        for case, (jobs, issues) in cases.items():
            with self.subTest(case):
                result = self.track(jobs, issues=issues, routes=[newer])
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("POST", "repos/owner/repo/issues"))
                self.assertFalse(result.called("PATCH", "repos/owner/repo/issues"))
                self.assertTrue(
                    result.called("GET", "actions/workflows/5/runs?branch=Development&event=push")
                )
                note = (
                    f"Left the tracking issue as it is: {NEWER} is a newer run on Development, "
                    "so it decides whether the branch passes."
                )
                self.assertIn(note, result.log)
                self.assertIn(
                    f"Left the tracking issue as it is: [a newer run]({NEWER}) on `Development` "
                    "decides whether the branch passes.",
                    result.summary,
                )

    def test_a_rerun_adds_no_second_comment_for_its_run(self):
        failed = job(8, "push-baseline-checks / Gitleaks", "failure")
        cases = {
            "a comment links it": (issue(3), [{"body": f"It failed again, in [this run]({RUN})."}]),
            "the issue links it": (issue(3, body=f"Push failed, in [this run]({RUN})."), []),
        }
        for case, (tracked, comments) in cases.items():
            with self.subTest(case):
                listed = route(r"/issues/3/comments\?", [comments])
                result = self.track([failed], issues=[tracked], routes=[listed])
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("POST", "repos/owner/repo/issues"))
                note = "#3: already names this run, so it gets no second comment."
                self.assertIn(note, result.log)
                self.assertIn(
                    "[#3](https://github.com/owner/repo/issues/3) already names this run, so it "
                    "gets no second comment.",
                    result.summary,
                )
        with self.subTest("another run's link only starts with this one's"):
            listed = route(r"/issues/3/comments\?", [[{"body": f"In [this run]({RUN}0)."}]])
            result = self.track([failed], issues=[issue(3)], routes=[listed])
            self.assertTrue(result.called("POST", "repos/owner/repo/issues/3/comments"))

    def test_a_failed_call_fails_the_job_and_names_its_method_and_path(self):
        error = "gh: Server Error (HTTP 502)"
        failed = job(8, "push-baseline-checks / Gitleaks", "failure")
        cases = {
            "GET repos/owner/repo/actions/runs/100/attempts/1/jobs?per_page=100": (
                route(r"/attempts/1/jobs", status=1, stderr=error)
            ),
            "POST repos/owner/repo/issues/3/comments": (
                route(r"/issues/3/comments$", method="POST", status=1, stderr=error)
            ),
        }
        for call, broken in cases.items():
            with self.subTest(call):
                result = self.track([failed], issues=[issue(3)], routes=[broken])
                self.assertEqual(result.code, 1, result.log)
                self.assertIn(f"gh api {call} failed: {error}", result.log)
        with self.subTest("a call that writes no error"):
            silent = route(r"/attempts/1/jobs", status=4)
            result = self.track([failed], issues=[issue(3)], routes=[silent])
            self.assertEqual(result.code, 1, result.log)
            self.assertIn(
                "gh api GET repos/owner/repo/actions/runs/100/attempts/1/jobs?per_page=100 "
                "failed: exit code 4\n",
                result.log,
            )

    def test_job_and_branch_names_with_a_backtick_stay_whole_code_spans(self):
        """The issue body and comments name jobs and the branch as code spans fenced by more
        backticks than they hold, so a backtick in a name cannot end the span early."""
        failed = job(8, "lint `x` / y", "failure")
        env = {"BRANCH": "dev`x", "LONG_LIVED": "dev`x"}
        tracked = {"number": 3, "title": "Push is failing on dev`x", "body": ""}

        def body(result, path):
            sent = next(c for c in result.calls if any(a.endswith(path) for a in c))
            return next(a for a in sent if a.startswith("body="))

        with self.subTest("opened"):
            result = self.track([failed], **env)
            self.assertEqual(result.code, 0, result.log)
            sent = body(result, "repos/owner/repo/issues")
            self.assertIn("body=Push failed on ``dev`x`` at ", sent)
            self.assertIn("\n- ``lint `x` / y``\n", sent)
        with self.subTest("commented"):
            result = self.track([failed], issues=[tracked], **env)
            self.assertIn("\n- ``lint `x` / y``\n", body(result, "issues/3/comments"))
        with self.subTest("closed"):
            result = self.track([PASSED], issues=[tracked], **env)
            sent = body(result, "issues/3/comments")
            self.assertTrue(sent.startswith("body=Push passes again on ``dev`x`` at "), sent)

    def test_only_a_404_reads_the_label_as_missing(self):
        """Any other failed lookup fails the job, rather than opening the issue with no label."""
        failed = job(8, "push-baseline-checks / Gitleaks", "failure")
        with self.subTest("missing"):
            missing = route(r"/labels/", status=1, stderr="gh: Not Found (HTTP 404)")
            result = self.track([failed], routes=[missing])
            self.assertEqual(result.code, 0, result.log)
            self.assertTrue(result.called("POST", "repos/owner/repo/issues"))
            self.assertIn("The label 'ci: failure' does not exist here", result.log)
        with self.subTest("lookup failed"):
            error = "gh: Forbidden (HTTP 403)"
            broken = route(r"/labels/", status=1, stderr=error)
            result = self.track([failed], routes=[broken])
            self.assertEqual(result.code, 1, result.log)
            self.assertFalse(result.called("POST", "repos/owner/repo/issues"))
            self.assertNotIn("does not exist here", result.log)
            self.assertIn(
                f"gh api GET repos/owner/repo/labels/ci%3A%20failure failed: {error}", result.log
            )


if __name__ == "__main__":
    unittest.main()
