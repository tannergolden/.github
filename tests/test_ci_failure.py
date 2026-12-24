"""CI Failure: the step that opens, updates or closes the issue tracking a failing long-lived
branch, run as the workflow runs it with a fake gh."""

import re
import unittest

from fake_api import needs_yq
from fake_gh import route, run, step

ENV = {
    "REPOSITORY": "owner/repo",
    "RUN_ID": "100",
    "RUN_NUMBER": "41",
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
PASSED = job(9, "content-checks / License check", "success")
# The account the run's token acts as, which opens the tracking issue.
BOT = {"login": "github-actions[bot]", "type": "Bot"}
MISSING = route(r"/labels/", status=1, stderr="gh: Not Found (HTTP 404)")


def issue(number, body=""):
    """An open tracking issue."""
    return {"number": number, "title": TITLE, "body": body, "user": BOT}


def fields(result, method, path):
    """The -f fields of each call the step made with this method to exactly this path."""
    found = []
    for args in result.calls:
        args = args[1:] if args[:1] == ["api"] else args
        verb = args[args.index("-X") + 1] if "-X" in args else "GET"
        if verb == method and path in args:
            found.append([args[i + 1] for i, arg in enumerate(args) if arg == "-f"])
    return found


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

    def test_another_job_still_unfinished_leaves_the_issue_as_it_is(self):
        cases = {
            # Its check run ID starts with this job's, which must not pass for it.
            "still running": job(70, "content-checks / Prose lint", None, "in_progress"),
            "still queued": job(8, "baseline-checks / Gitleaks", None, "queued"),
        }
        for case, other in cases.items():
            with self.subTest(case):
                result = self.track([other, PASSED], issues=[issue(3)])
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("POST", "repos/owner/repo/issues"))
                self.assertFalse(result.called("PATCH", "repos/owner/repo/issues"))
                note = (
                    f"Left the tracking issue as it is: {other['name']} "
                    f"({other['status']}) did not finish, so this run "
                    "cannot tell whether Development passes."
                )
                self.assertIn(note, result.log)
                self.assertIn(
                    f"Left the tracking issue as it is: `{other['name']}` did not finish, so this "
                    "run cannot tell whether `Development` passes.",
                    result.summary,
                )
        with self.subTest("only this job still running"):
            failed = job(8, "baseline-checks / Gitleaks", "failure")
            result = self.track([failed, PASSED], issues=[issue(3)])
            self.assertEqual(result.code, 0, result.log)
            self.assertTrue(result.called("POST", "repos/owner/repo/issues/3/comments"))
            self.assertIn("#3: added this failed run.", result.log)

    def test_a_job_past_its_time_limit_is_tracked_as_a_failure(self):
        """GitHub ends a job that runs past timeout-minutes as cancelled, and a cancelled run skips
        this job, so a cancelled job beside no failed one is a failure to track."""
        cancelled = job(8, "test / Unit tests", "cancelled")
        with self.subTest("no issue open"):
            result = self.track([cancelled, PASSED])
            self.assertEqual(result.code, 0, result.log)
            opened = fields(result, "POST", "repos/owner/repo/issues")
            self.assertEqual(len(opened), 1, result.log)
            self.assertIn("The jobs that failed:\n\n- `test / Unit tests`\n", opened[0][1])
            self.assertIn("#9: opened for this failure.", result.log)
        with self.subTest("an issue open"):
            result = self.track([cancelled, PASSED], issues=[issue(3)])
            self.assertEqual(result.code, 0, result.log)
            self.assertTrue(result.called("POST", "repos/owner/repo/issues/3/comments"))
            self.assertFalse(result.called("PATCH", "repos/owner/repo/issues"))
            self.assertIn("#3: added this failed run.", result.log)

    def test_a_failed_job_is_tracked_even_when_another_was_cancelled(self):
        """A fail-fast matrix cancels the jobs beside one that fails, and the run still fails."""
        failed = job(8, "baseline-checks / Gitleaks", "failure")
        cancelled = job(10, "content-checks / Prose lint", "cancelled")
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
            "failed": ([job(8, "baseline-checks / Gitleaks", "failure")], []),
            # A newer run in the job's concurrency group cancelled it, so that run decides.
            "cancelled by a newer run": ([job(8, "test / Unit tests", "cancelled")], []),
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
        failed = job(8, "baseline-checks / Gitleaks", "failure")
        cases = {
            "a comment the job wrote links it": (
                issue(3),
                [{"body": f"It failed again, in [this run]({RUN}).", "user": BOT}],
            ),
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
            longer = {"body": f"In [this run]({RUN}0).", "user": BOT}
            listed = route(r"/issues/3/comments\?", [[longer]])
            result = self.track([failed], issues=[issue(3)], routes=[listed])
            self.assertTrue(result.called("POST", "repos/owner/repo/issues/3/comments"))

    def test_someone_else_s_comment_that_links_the_run_is_not_the_job_s_report(self):
        """Anyone can link a run that is still going. Were that taken for the job's report, no
        failure would be recorded, and a pass on a re-run would close the issue."""
        failed = job(8, "baseline-checks / Gitleaks", "failure")
        note = {
            "body": f"Looking at [it]({RUN}).",
            "user": {"login": "mallory", "type": "User"},
        }
        listed = route(r"/issues/3/comments\?", [[note]])
        result = self.track([failed], issues=[issue(3)], routes=[listed])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(len(fields(result, "POST", "repos/owner/repo/issues/3/comments")), 1)
        self.assertIn("#3: added this failed run.", result.log)

    def test_a_commit_that_passes_only_on_a_rerun_leaves_the_issue_open(self):
        """A re-run diagnoses a failed check, never fixes it. When the issue, or a comment the job
        wrote on it, names the commit as failed, a pass on a re-run leaves the issue open, with a
        comment that a check may be flaky. A first attempt, or a re-run at a commit no failure the
        job wrote names, still closes it."""
        failed = job(8, "baseline-checks / Gitleaks", "failure")

        def sent(result, path):
            # The body the job sent, so each issue below holds the job's own words.
            return next(f for f in fields(result, "POST", path)[0] if f.startswith("body="))[5:]

        opened = sent(self.track([failed]), "repos/owner/repo/issues")
        other = sent(self.track([failed], SHA="b" * 64), "repos/owner/repo/issues")
        again = sent(self.track([failed], issues=[issue(3)]), "repos/owner/repo/issues/3/comments")
        own = {"body": again, "user": BOT}
        someone = {"body": again, "user": {"login": "mallory", "type": "User"}}
        cases = {
            "the issue names the commit": ("2", opened, [], True),
            "a comment the job wrote names it": ("2", other, [own], True),
            "the first attempt": ("1", opened, [], False),
            "a re-run at another commit": ("2", other, [], False),
            "someone else's comment names it": ("2", other, [someone], False),
        }
        flaky = (
            f"body=Push passes on `Development` at {ENV['SHA']} only on a re-run, attempt 2 of "
            f"[run 41]({RUN}). The same commit failed before, so a check may be flaky. A re-run "
            "never fixes a failed check, so this issue stays open."
        )
        for case, (attempt, body, comments, kept) in cases.items():
            with self.subTest(case):
                listed = [
                    route(rf"/attempts/{attempt}/jobs", [{"jobs": [ITSELF, PASSED]}]),
                    route(r"/issues/3/comments\?", [comments]),
                ]
                result = self.track(
                    [PASSED], issues=[issue(3, body)], routes=listed, RUN_ATTEMPT=attempt
                )
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(result.called("PATCH", "issues/3"), not kept)
                (comment,) = fields(result, "POST", "repos/owner/repo/issues/3/comments")
                if kept:
                    self.assertEqual(comment, [flaky])
                    self.assertIn(
                        "#3: left open, since this commit passes only on a re-run.", result.log
                    )
                else:
                    self.assertTrue(comment[0].startswith("body=Push passes again on "), comment)
                    self.assertIn("#3: closed, since the branch passes again.", result.log)

    def test_a_failed_call_fails_the_job_and_names_its_method_and_path(self):
        error = "gh: Server Error (HTTP 502)"
        failed = job(8, "baseline-checks / Gitleaks", "failure")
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
        tracked = {"number": 3, "title": "Push is failing on dev`x", "body": "", "user": BOT}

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
        failed = job(8, "baseline-checks / Gitleaks", "failure")
        with self.subTest("missing"):
            result = self.track([failed], routes=[MISSING])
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

    def test_an_issue_someone_else_opened_with_its_title_is_left_alone(self):
        """Anyone can open an issue with the tracking issue's title, so only one the run's token
        opened is the tracking issue, whether or not the label exists."""
        failed = job(8, "baseline-checks / Gitleaks", "failure")
        planted = {**issue(4), "user": {"login": "mallory", "type": "User"}}
        for case, routes in {"labeled": [], "label missing": [MISSING]}.items():
            with self.subTest(case, outcome="failed"):
                result = self.track([failed], issues=[planted], routes=routes)
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("POST", "issues/4/comments"))
                self.assertEqual(len(fields(result, "POST", "repos/owner/repo/issues")), 1)
                self.assertIn("#9: opened for this failure.", result.log)
            with self.subTest(case, outcome="passed"):
                result = self.track([PASSED], issues=[planted], routes=routes)
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("POST", "issues/4/comments"))
                self.assertFalse(result.called("PATCH", "issues/4"))
                self.assertIn("nothing to close", result.summary)

    def test_the_bot_s_issue_for_another_branch_or_workflow_is_left_alone(self):
        """The bot opens one issue for each workflow and branch, so only its title says which one
        tracks this run's failure."""
        failed = job(8, "baseline-checks / Gitleaks", "failure")
        others = [
            {**issue(4), "title": "Push is failing on Preview"},
            {**issue(5), "title": "Integration is failing on Development"},
        ]
        for case, jobs, opened in (("failed", [failed], 1), ("passed", [PASSED], 0)):
            with self.subTest(case):
                result = self.track(jobs, issues=others)
                self.assertEqual(result.code, 0, result.log)
                for number in (4, 5):
                    path = f"repos/owner/repo/issues/{number}"
                    self.assertEqual(fields(result, "POST", f"{path}/comments"), [])
                    self.assertEqual(fields(result, "PATCH", path), [])
                self.assertEqual(len(fields(result, "POST", "repos/owner/repo/issues")), opened)

    def test_the_search_asks_for_the_label_only_when_it_exists(self):
        """The issue carries the label when it exists, so the search lists only labeled issues.
        Without the label, the issue it opens has none, so every open issue is listed."""
        failed = job(8, "baseline-checks / Gitleaks", "failure")
        cases = {
            "labeled": ([], "/issues?state=open&labels=ci%3A%20failure&per_page=100"),
            "label missing": ([MISSING], "/issues?state=open&per_page=100"),
        }
        for case, (routes, listed) in cases.items():
            with self.subTest(case):
                result = self.track([failed], issues=[issue(3)], routes=routes)
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(result.called("GET", listed), result.calls)
                self.assertIn("#3: added this failed run.", result.log)

    def test_the_label_comes_from_the_failure_label_input(self):
        _, env = step("ci-failure.yml", "track", "Open, update or close the tracking issue")
        self.assertEqual(env["LABEL"], "${{ inputs.failure-label }}")

    def test_the_issue_opens_with_its_title_body_and_label(self):
        """The create call sends the title the next run looks for, the body, and the label when it
        exists, which the next run's search asks for. Without the label, it sends none."""
        failed = job(8, "baseline-checks / Gitleaks", "failure")
        body = (
            f"body=Push failed on `Development` at {ENV['SHA']}, in [run 41]({RUN}).\n\n"
            "The jobs that failed:\n\n- `baseline-checks / Gitleaks`\n\n"
            "A failed check on a long-lived branch comes before any other work: whoever merged the "
            "change fixes it or reverts it. This issue closes when the branch passes again.\n"
        )
        cases = {
            "labeled": ([], [f"title={TITLE}", body, "labels[]=ci: failure"]),
            "label missing": ([MISSING], [f"title={TITLE}", body]),
        }
        for case, (routes, sent) in cases.items():
            with self.subTest(case):
                result = self.track([failed], routes=routes)
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(fields(result, "POST", "repos/owner/repo/issues"), [sent])

    def test_two_tracking_issues_get_one_comment_on_a_failure_and_both_close_on_a_pass(self):
        """A failure adds itself to the first issue listed alone. A pass comments on each issue,
        then closes it as completed, not as not planned, which would say it was never worth
        fixing."""
        failed = job(8, "baseline-checks / Gitleaks", "failure")
        with self.subTest("failed"):
            result = self.track([failed], issues=[issue(3), issue(4)])
            self.assertEqual(result.code, 0, result.log)
            again = (
                f"body=It failed again at {ENV['SHA']}, in [run 41]({RUN}):\n\n"
                "- `baseline-checks / Gitleaks`\n"
            )
            self.assertEqual(
                fields(result, "POST", "repos/owner/repo/issues/3/comments"), [[again]]
            )
            self.assertEqual(fields(result, "POST", "repos/owner/repo/issues/4/comments"), [])
            self.assertEqual(fields(result, "POST", "repos/owner/repo/issues"), [])
        with self.subTest("passed"):
            result = self.track([PASSED], issues=[issue(3), issue(4)])
            self.assertEqual(result.code, 0, result.log)
            passes = f"body=Push passes again on `Development` at {ENV['SHA']}, in [run 41]({RUN})."
            for number in (3, 4):
                path = f"repos/owner/repo/issues/{number}"
                self.assertEqual(fields(result, "POST", f"{path}/comments"), [[passes]])
                self.assertEqual(
                    fields(result, "PATCH", path), [["state=closed", "state_reason=completed"]]
                )
            self.assertIn("#3: closed, since the branch passes again.", result.log)
            self.assertIn("#4: closed, since the branch passes again.", result.log)

    def test_a_pull_request_with_the_tracking_issue_s_title_is_left_alone(self):
        """The issues API lists pull requests too, so one the bot opened with the tracking issue's
        title is neither commented on nor closed."""
        failed = job(8, "baseline-checks / Gitleaks", "failure")
        pull = {
            **issue(4),
            "pull_request": {"url": "https://api.github.com/repos/owner/repo/pulls/4"},
        }
        with self.subTest("failed"):
            result = self.track([failed], issues=[pull])
            self.assertEqual(result.code, 0, result.log)
            self.assertEqual(fields(result, "POST", "repos/owner/repo/issues/4/comments"), [])
            self.assertEqual(len(fields(result, "POST", "repos/owner/repo/issues")), 1)
        with self.subTest("passed"):
            result = self.track([PASSED], issues=[pull])
            self.assertEqual(result.code, 0, result.log)
            self.assertEqual(fields(result, "POST", "repos/owner/repo/issues/4/comments"), [])
            self.assertEqual(fields(result, "PATCH", "repos/owner/repo/issues/4"), [])


if __name__ == "__main__":
    unittest.main()
