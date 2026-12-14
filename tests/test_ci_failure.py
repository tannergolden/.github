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
        """Runs the step after a run with these other jobs, with these issues open."""
        return run(
            self.script,
            {**ENV, **env},
            [
                *routes,
                route(r"/attempts/1/jobs", [{"jobs": [ITSELF, *jobs]}]),
                route(r"^repos/owner/repo$", {"has_issues": True}),
                route(r"/issues\?state=open", [list(issues)]),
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
                self.assertIn(note, result.summary)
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


if __name__ == "__main__":
    unittest.main()
