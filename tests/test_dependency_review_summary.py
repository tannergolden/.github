"""Dependency Review: the summary step after the action, run as the workflow runs it, for each way
the review can end. GitHub hands the step the action's outcome and, from its outputs, the type of
each change it listed, comma-separated; each test gives those as the action would leave them."""

import json
import subprocess
import unittest

from fake_api import needs_yq
from fake_gh import HOSTILE, WORKFLOWS, run, step

BASE, HEAD = "a" * 64, "b" * 64
ENV = {
    "OUTCOME": "success",
    "WARN_ONLY": "false",
    "HEAD_REF": "feat/x",
    "NUMBER": "12",
    "BASE_SHA": BASE,
    "HEAD_SHA": HEAD,
    "REPOSITORY": "owner/repo",
    "SERVER": "https://github.com",
    "FAIL_ON_SEVERITY": "low",
    "FAIL_ON_SCOPES": "runtime",
    "REPORTED": "true",
    "CHANGES": "added,added,removed",
    "VULNERABLE": "",
    "FORBIDDEN": "",
    "UNRESOLVED": "",
    "UNKNOWN": "",
    "DENIED": "",
}
PULL = (
    "pull request [#12](https://github.com/owner/repo/pull/12), "
    f"[`{'a' * 12}...{'b' * 12}`](https://github.com/owner/repo/compare/{BASE}...{HEAD})"
)
SCOPE = f"the dependency changes of {PULL}"
REVIEWED = f"Reviewed {SCOPE}, for known vulnerabilities and licenses outside the allowlist."
PROMOTION = (
    "- **Promotion:** yes, from `Development`, so problems and failures are reported, not failed, "
    "unless the review could not finish"
)
PASSES = (
    " Once the action has reported the changes, a promotion's review reports a failure without "
    "failing, so this check passes. The action's log and its own summary say why."
)


def steps():
    """The review job's steps by name, read with the yq GitHub's runners carry."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / "dependency-review.yml")],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {s.get("name"): s for s in json.loads(out)["jobs"]["review"]["steps"]}


@needs_yq
class DependencyReviewSummary(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("dependency-review.yml", "review", "Summarize the review")

    def summary(self, **env):
        result = run(self.script, {**ENV, **env})
        self.assertEqual(result.code, 0, result.log)
        # The step writes only to the summary, so nothing it reads can start a workflow command.
        self.assertEqual(result.log, "")
        return result.summary

    def test_a_review_with_no_problems_names_the_range_the_rules_and_the_counts(self):
        self.assertEqual(
            self.summary(),
            "### ✅ Dependency review: no problems in 3 changes\n\n"
            f"{REVIEWED}\n\n"
            "- **Promotion:** no, so a problem fails the review\n"
            "- **Fails on:** an advisory of `low` severity or higher, or a license outside the "
            "allowlist, in `runtime` dependencies\n"
            "- **Dependency changes:** 2 added, 1 removed\n"
            "- **Vulnerable changes:** 0\n"
            "- **License problems:** 0 outside the allowlist, 0 unresolved, 0 unknown\n"
            "- **Denied changes:** 0\n",
        )

    def test_a_pull_request_without_dependency_changes_passes(self):
        summary = self.summary(CHANGES="")
        self.assertTrue(summary.startswith("### ✅ Dependency review: no dependency changes\n"))
        self.assertIn("- **Dependency changes:** 0 added, 0 removed", summary)

    def test_problems_fail_the_review_and_are_counted(self):
        summary = self.summary(OUTCOME="failure", VULNERABLE="added", FORBIDDEN="added")
        self.assertTrue(summary.startswith("### ❌ Dependency review: 2 problems in 3 changes\n"))
        self.assertIn(f"{REVIEWED} The action's own summary lists each one.", summary)
        self.assertIn("- **Vulnerable changes:** 1", summary)
        self.assertIn("- **License problems:** 1 outside the allowlist, 0 unresolved", summary)

    def test_a_promotion_reports_problems_without_failing(self):
        summary = self.summary(WARN_ONLY="true", HEAD_REF="Development", VULNERABLE="added")
        self.assertTrue(summary.startswith("### ⚠️ Dependency review: 1 problem, reported only\n"))
        self.assertIn("A promotion's review reports problems without failing", summary)
        self.assertIn(PROMOTION, summary)
        self.assertNotIn("Fails on", summary)

    def test_a_promotion_s_review_that_finished_and_failed_is_reported_and_its_check_passes(self):
        promotion = dict(OUTCOME="failure", WARN_ONLY="true", HEAD_REF="Development")
        self.assertEqual(
            self.summary(**promotion, UNRESOLVED="added"),
            "### ⚠️ Dependency review: failed, reported only\n\n"
            f"{REVIEWED} The action failed on 1 license it could not resolve, which it fails on "
            f"even for a promotion.{PASSES}\n\n"
            f"{PROMOTION}\n"
            "- **Dependency changes:** 2 added, 1 removed\n"
            "- **Vulnerable changes:** 0\n"
            "- **License problems:** 0 outside the allowlist, 1 unresolved, 0 unknown\n"
            "- **Denied changes:** 0\n",
        )
        summary = self.summary(**promotion, VULNERABLE="added")
        self.assertTrue(summary.startswith("### ⚠️ Dependency review: failed, reported only\n"))
        self.assertIn(
            f"{REVIEWED} The action failed for a reason other than a problem it found.{PASSES}",
            summary,
        )

    def test_a_promotion_s_review_that_could_not_finish_fails(self):
        # Without the changes the action reports, nothing was reviewed, and the step after the
        # review fails the job, a promotion's too.
        summary = self.summary(
            OUTCOME="failure",
            WARN_ONLY="true",
            HEAD_REF="Development",
            REPORTED="false",
            CHANGES="",
        )
        self.assertEqual(
            summary,
            "### ❌ Dependency review: could not finish\n\n"
            f"The review of {SCOPE} failed before the action reported the changes; the action's "
            "log and its own summary say why. Even a promotion's review fails then, since nothing "
            "was reviewed.\n\n"
            f"{PROMOTION}\n",
        )

    def test_the_summary_never_decides_the_check(self):
        summarize = steps()["Summarize the review"]
        self.assertEqual(summarize["if"], "${{ !cancelled() }}")
        self.assertIs(summarize["continue-on-error"], True)
        # A promotion's review continues on error, so its conclusion is success even when it
        # failed; its outcome tells the two apart.
        self.assertEqual(summarize["env"]["OUTCOME"], "${{ steps.review.outcome }}")

    def test_dependencies_without_a_known_license_need_a_look(self):
        summary = self.summary(UNKNOWN="added,added")
        self.assertTrue(summary.startswith("### ⚠️ Dependency review: 2 unknown licenses\n"))
        self.assertIn(
            "The action found no license for 2 added dependencies, so the allowlist could not "
            "judge them; its own summary lists each one.",
            summary,
        )

    def test_a_failure_before_the_action_reported_could_not_finish(self):
        summary = self.summary(OUTCOME="failure", REPORTED="false", CHANGES="")
        self.assertEqual(
            summary,
            "### ❌ Dependency review: could not finish\n\n"
            f"The review of {SCOPE} failed before the action reported the changes; the action's "
            "log and its own summary say why.\n\n"
            "- **Promotion:** no, so a problem fails the review\n"
            "- **Fails on:** an advisory of `low` severity or higher, or a license outside the "
            "allowlist, in `runtime` dependencies\n",
        )

    def test_a_failure_with_no_problem_found_could_not_finish(self):
        summary = self.summary(OUTCOME="failure")
        self.assertTrue(summary.startswith("### ❌ Dependency review: could not finish\n"))
        self.assertIn(f"{REVIEWED} The action failed although it found no problem;", summary)

    def test_a_review_that_did_not_run_says_so(self):
        summary = self.summary(OUTCOME="skipped", WARN_ONLY="", REPORTED="false", CHANGES="")
        self.assertEqual(
            summary,
            "### ❌ Dependency review: could not finish\n\n"
            f"The review of {SCOPE} did not run, since a step before it failed; the job's log "
            "says why.\n",
        )

    def test_an_action_that_reports_nothing_had_nothing_to_review(self):
        summary = self.summary(REPORTED="false", CHANGES="")
        self.assertTrue(summary.startswith("### ➖ Dependency review: nothing to review\n"))
        self.assertIn(
            f"The action reported no dependency changes for {PULL}, so it reviewed nothing.",
            summary,
        )

    def test_hostile_names_come_out_as_code(self):
        shown = "`` x](https://evil.example)|<img src=x>@someone` ``"
        cases = {
            f"- **Promotion:** yes, from {shown}, so problems": dict(
                WARN_ONLY="true", HEAD_REF=HOSTILE
            ),
            f"- **Fails on:** an advisory of {shown} severity or higher, or a license outside the "
            f"allowlist, in {shown} dependencies": dict(
                FAIL_ON_SEVERITY=HOSTILE, FAIL_ON_SCOPES=HOSTILE
            ),
        }
        for fact, env in cases.items():
            with self.subTest(fact):
                summary = self.summary(**env)
                self.assertIn(fact, summary)
                # Only ever inside a code span, which renders no link, tag or mention.
                self.assertEqual(summary.count("evil.example"), summary.count(shown))


if __name__ == "__main__":
    unittest.main()
