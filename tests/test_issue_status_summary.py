"""Issue Status: the step that keeps each issue's status label true, run as the workflow runs it
with a fake gh, and the summary it writes for each event and outcome."""

import unittest

from fake_gh import HOSTILE, needs_yq, route, run, step
from test_issue_status import (
    ENV,
    PROGRESS,
    REVIEW,
    SWEEP,
    graphql as answer,
    issue as ref,
    pull,
)
from workflow_files import Context, runs

# Every label exists, every label change goes through, and no open issue is in review.
LABELS = route(r"^repos/owner/repo/labels/", {})
WRITES = [
    route(r"/issues/\d+/labels/", method="DELETE"),
    route(r"/issues/\d+/labels$", [], method="POST"),
]
NONE_IN_REVIEW = route(r"/issues\?state=open", [[]])
# HOSTILE as code() writes it, and as cell() then writes it in a table: no link, tag or mention.
SHOWN = "`` x](https://evil.example)|<img src=x>@someone` ``"
IN_CELL = "`` x](https://evil.example)\\|<img src=x>@someone` ``"


def link(kind, number, repository="owner/repo"):
    return f"[#{number}](https://github.com/{repository}/{kind}/{number})"


@needs_yq
class IssueStatus(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("issue-status.yml", "status", "Set the status labels")

    def status(self, found, cwd=None, **env):
        return run(self.script, {**ENV, **env}, found, cwd=cwd)

    def test_a_pull_request_open_for_review_lists_each_issue_it_changed(self):
        closes = [
            ref(5, PROGRESS, "bug"),
            ref(6),
            ref(7, REVIEW),
            ref(8, state="CLOSED"),
            ref(9, repo="someone/else"),
        ]
        result = self.status([answer(closes), LABELS, *WRITES])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ✅ Issue status: 2 issues updated\n"), result.summary
        )
        self.assertIn(
            f"{link('pull', 12)} is open for review, so each open issue here that it closes takes "
            "`status: needs review`.\n",
            result.summary,
        )
        self.assertIn("- **Event:** `pull_request`, `opened`", result.summary)
        self.assertIn(
            f"- **Pull request:** {link('pull', 12)}, which closes 3 open issues here",
            result.summary,
        )
        self.assertIn("#### Changes (2)", result.summary)
        self.assertIn(
            f"| {link('issues', 5)} | `status: in progress` | `status: needs review` | "
            f"{link('pull', 12)} is open for review |",
            result.summary,
        )
        self.assertIn(f"| {link('issues', 6)} | none | `status: needs review` | ", result.summary)
        # #7 had the label already: no call changed it, so it is no update.
        self.assertNotIn("issues/7)", result.summary)
        self.assertIn(
            "#5: took off 'status: in progress'.\n#5: put on 'status: needs review'.\n", result.log
        )

    def test_a_draft_or_a_pull_request_closed_unmerged_puts_issues_in_progress(self):
        cases = {"is a draft": {"PR_DRAFT": "true"}, "closed without merging": {"ACTION": "closed"}}
        for state, env in cases.items():
            with self.subTest(state):
                result = self.status([answer([ref(5, REVIEW)]), LABELS, *WRITES], **env)
                self.assertEqual(result.code, 0, result.log)
                self.assertIn(
                    f"{link('pull', 12)} {state}, so each open issue here that it closes takes "
                    "`status: in progress`, unless another pull request open for review closes it "
                    "too.\n",
                    result.summary,
                )
                self.assertIn(
                    f"| {link('issues', 5)} | `status: needs review` | `status: in progress` | "
                    f"{link('pull', 12)} {state} |",
                    result.summary,
                )

    def test_another_pull_request_open_for_review_is_named_as_the_reason(self):
        found = answer([ref(5, PROGRESS)], open_pulls=[pull(13, ref(5, PROGRESS))])
        result = self.status([found, LABELS, *WRITES], ACTION="converted_to_draft", PR_DRAFT="true")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            f"| {link('issues', 5)} | `status: in progress` | `status: needs review` | "
            f"{link('pull', 13)} is open for review |",
            result.summary,
        )

    def test_issues_already_right_count_as_no_change(self):
        result = self.status([answer([ref(7, REVIEW)]), LABELS, *WRITES])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual([call for call in result.calls if "graphql" not in call], [])
        self.assertTrue(
            result.summary.startswith("### ➖ Issue status: no change\n"), result.summary
        )
        self.assertIn("takes `status: needs review`. Each one has it already.", result.summary)
        self.assertNotIn("####", result.summary)

    def test_a_pull_request_that_closes_no_issue_here_says_so(self):
        result = self.status([answer([ref(9, repo="someone/else")])])
        self.assertTrue(result.summary.startswith("### ➖ Issue status: no change\n"))
        self.assertIn("It closes no open issue here.", result.summary)
        self.assertIn("which closes 0 open issues here", result.summary)

    def test_a_missing_label_is_no_update_and_warns(self):
        result = self.status([answer([ref(6), ref(5, PROGRESS)]), *WRITES])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("::warning title=Issue status::The label 'status: needs review'", result.log)
        self.assertIn("#6: 'status: needs review' does not exist here", result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Issue status: 1 issue updated, `status: needs review` missing\n"
            ),
            result.summary,
        )
        self.assertIn(
            "- **Missing label:** `status: needs review` does not exist here, so "
            f"{link('issues', 6)}, {link('issues', 5)} did not get it",
            result.summary,
        )
        # #5 lost its old label, which is a change; #6 changed in nothing.
        self.assertIn(f"| {link('issues', 5)} | `status: in progress` | none | ", result.summary)
        self.assertNotIn(f"| {link('issues', 6)}", result.summary)

    def test_a_missing_label_alone_is_a_warning_with_no_change(self):
        result = self.status([answer([ref(6)]), *WRITES])
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Issue status: no change, `status: needs review` missing\n"
            ),
            result.summary,
        )

    def test_an_issue_marked_by_hand_is_listed_as_kept(self):
        cases = {
            "pull request opened": ({}, answer([ref(7, "status: blocked")])),
            "catch-up": (SWEEP, answer(open_pulls=[pull(12, ref(7, "status: on hold"))])),
        }
        for case, (env, found) in cases.items():
            with self.subTest(case):
                routes = [found, LABELS, NONE_IN_REVIEW, *WRITES]
                result = self.status([route(r"^repos/owner/repo$", {}), *routes], **env)
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("DELETE", "labels"))
                self.assertTrue(
                    result.summary.startswith("### ➖ Issue status: no change, 1 kept by hand\n"),
                    result.summary,
                )
                marked = "status: blocked" if case == "pull request opened" else "status: on hold"
                self.assertIn(
                    f"- **Kept by hand:** {link('issues', 7)} (`{marked}`): a person marked each "
                    "one, so its status labels stay",
                    result.summary,
                )
                self.assertNotIn("has it already", result.summary)

    def test_a_dependabot_pull_request_s_run_lists_its_changes_and_a_fork_s_says_read_only(self):
        _, env = step("issue-status.yml", "status", "Set the status labels")
        authors = {
            "dependabot[bot]": ("owner/repo", "### ✅ Issue status: 1 issue updated\n"),
            "someone": ("someone/repo", "### ➖ Issue status: read-only token, labels kept\n"),
        }
        for actor, (head, outcome) in authors.items():
            with self.subTest(actor):
                pull_request = Context(head=Context(repo=Context(full_name=head)))
                github = Context(
                    repository="owner/repo", actor=actor, event=Context(pull_request=pull_request)
                )
                read_only = str(runs(env["READ_ONLY"], github)).lower()
                result = self.status([answer([ref(7)]), LABELS, *WRITES], READ_ONLY=read_only)
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(result.summary.startswith(outcome), result.summary)

    def test_runs_that_change_nothing_say_why(self):
        cases = {
            "read-only token, labels kept": (
                {"READ_ONLY": "true"},
                "This run's token is read-only, as for a pull request from a fork, so the labels "
                f"of the issues {link('pull', 12)} closes stay as they are. The scheduled catch-up "
                "sets them while it is open.",
            ),
            "merged, left to the issues": (
                {"ACTION": "closed", "PR_MERGED": "true"},
                f"{link('pull', 12)} merged, so the issues it closes close too, and only open "
                "ones take a status here.",
            ),
            "pull requests turned off": (
                SWEEP,
                "This repository has pull requests turned off, so no issue waits on one.",
            ),
        }
        found = [route(r"^repos/owner/repo$", {"has_pull_requests": False})]
        for outcome, (env, lead) in cases.items():
            with self.subTest(outcome):
                result = self.status(found, **env)
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(any(c[1] == "graphql" for c in result.calls), result.calls)
                self.assertTrue(
                    result.summary.startswith(f"### ➖ Issue status: {outcome}\n\n{lead}\n"),
                    result.summary,
                )

    def test_an_empty_prefix_fails_before_any_call(self):
        result = self.status([answer([ref(7, "type: bug")])], PREFIX="")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.calls, [])
        self.assertIn("::error title=Issue status::status-prefix must not be empty", result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ❌ Issue status: no status prefix\n\nThe `status-prefix` input is empty, and "
                "every label starts with an empty prefix, so each would count as a status label. "
                "No label changes until it holds the start every status label shares, `status: ` "
                "by default.\n"
            ),
            result.summary,
        )

    def test_an_empty_review_label_fails_before_any_call(self):
        result = self.status([answer([ref(7, "status: ready")])], REVIEW="")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.calls, [])
        self.assertTrue(
            result.summary.startswith(
                "### ❌ Issue status: no review label\n\nThe `review-label` input is empty, so "
                "every open issue would count as in review, and the daily catch-up would change "
                "its status. No label changes until it names a label. Leave the input out for "
                "`status: needs review`.\n"
            ),
            result.summary,
        )

    def test_a_label_already_gone_counts_as_removed(self):
        gone = route(
            r"/issues/6/labels/", method="DELETE", status=1, stderr="gh: Not Found (HTTP 404)"
        )
        result = self.status([gone, answer([ref(6, PROGRESS)]), LABELS, *WRITES])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            f"| {link('issues', 6)} | `status: in progress` | `status: needs review` | ",
            result.summary,
        )

    def test_a_failed_removal_fails_the_job_and_keeps_what_changed(self):
        failed = route(
            r"/issues/6/labels/", method="DELETE", status=1, stderr="gh: Server Error (HTTP 502)"
        )
        result = self.status([failed, answer([ref(5), ref(6, PROGRESS)]), LABELS, *WRITES])
        self.assertEqual(result.code, 1)
        self.assertTrue(
            result.summary.startswith("### ❌ Issue status: could not finish\n"), result.summary
        )
        path = "repos/owner/repo/issues/6/labels/status%3A%20in%20progress"
        self.assertIn(
            f"The call `DELETE {path}` failed: `gh: Server Error (HTTP 502)`", result.summary
        )
        self.assertIn(f"| {link('issues', 5)} | none | `status: needs review` | ", result.summary)
        self.assertIn(f"gh api DELETE {path} failed: gh: Server Error (HTTP 502)", result.log)

    def test_a_label_taken_off_before_a_failed_call_is_still_listed(self):
        error = "gh: Server Error (HTTP 500)"
        cases = {
            "pull request": (
                {},
                [
                    route(r"/issues/5/labels$", method="POST", status=1, stderr=error),
                    answer([ref(5, PROGRESS)]),
                ],
                f"| {link('issues', 5)} | `status: in progress` | none | "
                f"{link('pull', 12)} is open for review; stopped at the failed call |",
                "#5: took off 'status: in progress'.\n",
            ),
            "catch-up": (
                SWEEP,
                [
                    route(
                        r"/issues/5/labels/status%3A%20in", method="DELETE", status=1, stderr=error
                    ),
                    route(r"^repos/owner/repo$", {}),
                    answer(open_pulls=[pull(12, ref(5, "status: ready", PROGRESS))]),
                ],
                f"| {link('issues', 5)} | `status: ready`, `status: in progress` | "
                f"`status: in progress` | {link('pull', 12)} is open for review; stopped at the "
                "failed call |",
                "#5: took off 'status: ready'.\n",
            ),
        }
        for case, (env, found, row, line) in cases.items():
            with self.subTest(case):
                result = self.status([*found, LABELS, *WRITES], **env)
                self.assertEqual(result.code, 1)
                self.assertTrue(
                    result.summary.startswith("### ❌ Issue status: could not finish\n"),
                    result.summary,
                )
                self.assertIn("#### Changes (1)", result.summary)
                self.assertIn(row, result.summary)
                self.assertIn(line, result.log)

    def test_the_catch_up_sets_each_issue_from_its_open_pull_requests(self):
        open_pulls = [
            pull(20, ref(5), draft=True),
            pull(21, ref(5), ref(6, REVIEW)),
            pull(22, ref(7, REVIEW), draft=True),
        ]
        # #8 is in review, but no open pull request closes it any more.
        in_review = route(r"/issues\?state=open", [[{"number": 8, "labels": [{"name": REVIEW}]}]])
        found = [
            route(r"^repos/owner/repo$", {"has_pull_requests": True}),
            answer(open_pulls=open_pulls),
            in_review,
            LABELS,
            *WRITES,
        ]
        result = self.status(found, **SWEEP)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith("### ✅ Issue status: 3 issues updated\n"))
        self.assertIn("- **Event:** `schedule`\n", result.summary)
        self.assertIn(
            "The catch-up gives each open issue here that an open pull request closes the status "
            "those pull requests would set: `status: needs review` while one is open for review, "
            "else `status: in progress`. An issue in review that none closes goes back to "
            "`status: in progress`.",
            result.summary,
        )
        self.assertIn("- **Open pull requests:** 3, closing 3 open issues here", result.summary)
        self.assertIn(
            "- **In review, closed by none:** 1 open issue carrying `status: needs review` that no "
            "open pull request closes",
            result.summary,
        )
        self.assertIn(
            f"| {link('issues', 5)} | none | `status: needs review` | {link('pull', 21)} is open "
            "for review |",
            result.summary,
        )
        self.assertIn(
            f"| {link('issues', 7)} | `status: needs review` | `status: in progress` | "
            f"{link('pull', 22)} is a draft |",
            result.summary,
        )
        self.assertIn(
            f"| {link('issues', 8)} | `status: needs review` | `status: in progress` | no open "
            "pull request closes it |",
            result.summary,
        )
        self.assertNotIn(f"| {link('issues', 6)}", result.summary)

    def test_a_failed_query_names_the_graphql_call(self):
        found = [
            route(
                r"^graphql$",
                method="POST",
                status=1,
                stderr="gh: Could not resolve to a PullRequest",
            )
        ]
        result = self.status(found)
        self.assertEqual(result.code, 1)
        self.assertIn(
            "The call `POST graphql` failed: `gh: Could not resolve to a PullRequest`",
            result.summary,
        )

    def test_an_unexpected_answer_still_leaves_a_summary(self):
        found = [
            route(r"^graphql$", {"data": {"repository": {"pullRequest": None}}}, method="POST")
        ]
        result = self.status(found)
        self.assertEqual(result.code, 1)
        self.assertIn("### ❌ Issue status: could not finish", result.summary)
        self.assertIn(
            "The step stopped on an error: `TypeError: 'NoneType' object is not subscriptable`",
            result.summary,
        )

    def test_a_long_list_is_cut_and_the_log_lists_every_change(self):
        result = self.status([answer([ref(n) for n in range(1, 52)]), LABELS, *WRITES])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith("### ✅ Issue status: 51 issues updated\n"))
        self.assertEqual(result.summary.count("\n| [#"), 50)
        self.assertIn("…and 1 more, listed in the log.", result.summary)
        self.assertIn("#51: put on 'status: needs review'.", result.log)

    def test_hostile_labels_come_out_escaped(self):
        result = self.status([answer([ref(5, HOSTILE)]), LABELS, *WRITES], PREFIX="x")
        self.assertIn(
            f"| {link('issues', 5)} | {IN_CELL} | `status: needs review` | ", result.summary
        )
        result = self.status([answer([ref(5)])], REVIEW=HOSTILE)
        self.assertIn(f"- **Missing label:** {SHOWN} does not exist here", result.summary)
        self.assertEqual(result.summary.count("evil.example"), result.summary.count(SHOWN))


if __name__ == "__main__":
    unittest.main()
