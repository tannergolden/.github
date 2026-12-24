"""Issue Status: the step that keeps each issue's status label true, run as the workflow runs it
with a fake gh, and the summary it writes for each event and outcome."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from fake_api import needs_yq
from fake_gh import HOSTILE, WORKFLOWS, route, run, step
from test_issue_status import issue_labels
from test_workflows import Context, runs

REVIEW = "status: needs review"
PROGRESS = "status: in progress"
RELEASE = "status: awaiting release"
ENV = {
    "REPOSITORY": "owner/repo",
    "SERVER": "https://github.com",
    "EVENT": "pull_request",
    "ACTION": "opened",
    "PR_NUMBER": "12",
    "PR_DRAFT": "false",
    "PR_MERGED": "false",
    "READ_ONLY": "false",
    "ISSUE_NUMBER": "",
    "STATE_REASON": "",
    "PRERELEASE": "",
    "TAG": "",
    "REVIEW": REVIEW,
    "PROGRESS": PROGRESS,
    "RELEASE": RELEASE,
    "PREFIX": "status: ",
}
CLOSED = {"EVENT": "issues", "ACTION": "closed", "ISSUE_NUMBER": "5", "STATE_REASON": "completed"}
REOPENED = {**CLOSED, "ACTION": "reopened", "STATE_REASON": "reopened"}
SWEEP = {"EVENT": "schedule", "ACTION": ""}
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


def ref(number, *labels, state="OPEN", repository="owner/repo"):
    """An issue as a pull request's closing references list it."""
    return {
        "number": number,
        "state": state,
        "repository": {"nameWithOwner": repository},
        "labels": {"nodes": [{"name": name} for name in labels]},
    }


def pull(number, *issues, draft=False):
    """An open pull request as the open pull request list gives it, with the issues it closes."""
    return {"number": number, "isDraft": draft, "closingIssuesReferences": {"nodes": list(issues)}}


def answer(closes=(), open_pulls=(), closer=None):
    """The answer to every GraphQL query of a run, since the fake gh tells them apart only by path:
    the issues the event's pull request closes, the open pull requests, and what closed an issue."""
    repository = {
        "pullRequest": {"closingIssuesReferences": {"nodes": list(closes)}},
        "pullRequests": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": list(open_pulls),
        },
        "issue": {"timelineItems": {"nodes": [{"closer": closer}] if closer else []}},
    }
    return route(r"^graphql$", {"data": {"repository": repository}}, method="POST")


def merged(number, oid, repository="owner/repo"):
    return {
        "__typename": "PullRequest",
        "merged": True,
        "mergeCommit": {"oid": oid},
        "number": number,
        "repository": {"nameWithOwner": repository},
    }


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
            ref(9, repository="someone/else"),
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
        result = self.status([answer([ref(9, repository="someone/else")])])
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
                f"{link('pull', 12)} merged, so the issues it closes close too, and their own "
                "closed event labels them.",
            ),
            "a prerelease, labels kept": (
                {
                    "EVENT": "release",
                    "ACTION": "published",
                    "PRERELEASE": "true",
                    "TAG": "v2.0.0-rc",
                },
                "`v2.0.0-rc` is a prerelease, which ships nothing, so no status label changes.",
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
            "closed as not planned": (
                {**CLOSED, "STATE_REASON": "not_planned"},
                [
                    route(
                        r"/issues/5/labels/status%3A%20in", method="DELETE", status=1, stderr=error
                    ),
                    issue_labels(5, REVIEW, PROGRESS),
                ],
                f"| {link('issues', 5)} | `status: needs review`, `status: in progress` | "
                "`status: in progress` | closed as not planned; stopped at the failed call |",
                "#5: took off 'status: needs review'.\n",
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

    def test_an_issue_closed_as_not_planned_loses_every_status_label(self):
        for reason, how in (("not_planned", "as not planned"), ("duplicate", "as a duplicate")):
            with self.subTest(reason):
                labels = issue_labels(5, REVIEW, "type: bug")
                result = self.status([labels, *WRITES], **{**CLOSED, "STATE_REASON": reason})
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(
                    result.summary.startswith("### ✅ Issue status: 1 issue updated\n"),
                    result.summary,
                )
                self.assertIn(
                    f"{link('issues', 5)} closed {how}, so no pull request will finish it: it "
                    "loses every status label, `status: blocked` and `status: on hold` included.",
                    result.summary,
                )
                self.assertIn(f"- **Issue:** {link('issues', 5)}, closed {how}", result.summary)
                self.assertIn(
                    f"| {link('issues', 5)} | `status: needs review` | none | closed {how} |",
                    result.summary,
                )

    def test_an_issue_closed_as_not_planned_with_no_status_label_says_so(self):
        found = [issue_labels(5, "type: bug"), *WRITES]
        result = self.status(found, **{**CLOSED, "STATE_REASON": "not_planned"})
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("DELETE", "labels"))
        self.assertTrue(
            result.summary.startswith("### ➖ Issue status: no change\n"), result.summary
        )
        self.assertIn("`status: on hold` included. It carries none.\n", result.summary)

    def test_an_issue_closed_without_a_merge_loses_a_hold_and_any_other_status(self):
        closes = {
            "as not planned": ([], {"STATE_REASON": "not_planned"}),
            "as completed by hand": ([answer(), LABELS], {}),
        }
        for how, (found, env) in closes.items():
            for labels in (["status: needs triage"], ["status: on hold", PROGRESS]):
                with self.subTest(how=how, labels=labels):
                    read = [*found, issue_labels(5, *labels), *WRITES]
                    result = self.status(read, **{**CLOSED, **env})
                    self.assertEqual(result.code, 0, result.log)
                    self.assertTrue(
                        result.summary.startswith("### ✅ Issue status: 1 issue updated\n"),
                        result.summary,
                    )
                    self.assertNotIn("Kept by hand", result.summary)
                    shown = ", ".join(f"`{label}`" for label in labels)
                    self.assertIn(
                        f"| {link('issues', 5)} | {shown} | none | closed {how} |", result.summary
                    )

    def issue_closed(self, closer, labels=(REVIEW,)):
        found = [answer(closer=closer), issue_labels(5, *labels), LABELS, *WRITES]
        return self.status(found, **CLOSED)

    def test_an_issue_closed_by_a_merged_pull_request_awaits_release(self):
        oid = "a1" * 32
        result = self.issue_closed(merged(12, oid))
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith("### ✅ Issue status: 1 issue updated\n"))
        cause = (
            f"closed by {link('pull', 12)}, merged as "
            f"[`{oid[:12]}`](https://github.com/owner/repo/commit/{oid})"
        )
        self.assertIn(
            f"{link('issues', 5)} was closed by a change merged here, so the work is done: it "
            "takes `status: awaiting release` in place of every other status label, "
            "`status: blocked` and `status: on hold` included, until a release ships it.",
            result.summary,
        )
        self.assertIn(f"- **Issue:** {link('issues', 5)}, {cause}", result.summary)
        self.assertIn(
            f"| {link('issues', 5)} | `status: needs review` | `status: awaiting release` | "
            f"{cause} |",
            result.summary,
        )

    def test_an_issue_marked_by_hand_and_closed_by_a_merged_change_loses_the_mark(self):
        oid = "a1" * 32
        for marked in ("status: blocked", "status: on hold"):
            with self.subTest(marked):
                result = self.issue_closed(merged(12, oid), labels=(marked, REVIEW, "type: bug"))
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(
                    result.summary.startswith("### ✅ Issue status: 1 issue updated\n"),
                    result.summary,
                )
                self.assertNotIn("Kept by hand", result.summary)
                self.assertIn(
                    f"| {link('issues', 5)} | `{marked}`, `status: needs review` | "
                    f"`status: awaiting release` | closed by {link('pull', 12)}, merged as "
                    f"[`{oid[:12]}`](https://github.com/owner/repo/commit/{oid}); the work is "
                    f"done, so `{marked}` goes too |",
                    result.summary,
                )

    def test_an_issue_closed_by_a_commit_links_the_commit(self):
        oid = "c3" * 32
        commit = {"__typename": "Commit", "oid": oid, "repository": {"nameWithOwner": "owner/repo"}}
        result = self.issue_closed(commit, labels=())
        self.assertIn(
            f"| {link('issues', 5)} | none | `status: awaiting release` | closed by commit "
            f"[`{oid[:12]}`](https://github.com/owner/repo/commit/{oid}) |",
            result.summary,
        )

    def test_an_issue_closed_by_a_change_elsewhere_keeps_its_labels_and_links_it(self):
        oid = "b2" * 32
        result = self.issue_closed(merged(3, oid, repository="other/lib.js"))
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("POST", "labels"))
        self.assertTrue(
            result.summary.startswith(
                "### ➖ Issue status: not closed by a change here, labels kept\n\n"
                f"{link('issues', 5)} was not closed by a change merged here, so no release here "
                "ships it, and its labels stay.\n"
            ),
            result.summary,
        )
        self.assertIn(
            f"- **Issue:** {link('issues', 5)}, closed by {link('pull', 3, 'other/lib.js')} in "
            f"other/lib\\.js, merged as [`{oid[:12]}`](https://github.com/other/lib.js/commit/{oid})",
            result.summary,
        )

    def test_a_web_address_in_a_repository_s_name_comes_out_as_plain_text(self):
        result = self.issue_closed(merged(3, "b2" * 32, repository="https://evil.example/<b>"))
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("in https\\://evil\\.example/\\<b\\>, ", result.summary)

    def test_an_issue_closed_as_completed_by_hand_loses_every_status_label(self):
        result = self.issue_closed(None, labels=(REVIEW, "type: bug"))
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("DELETE", "issues/5/labels/status%3A%20needs%20review"))
        self.assertFalse(result.called("POST", "labels"))
        self.assertTrue(
            result.summary.startswith(
                "### ✅ Issue status: 1 issue updated\n\n"
                f"{link('issues', 5)} closed as completed by hand, with no commit or pull request "
                "behind it, so the work is done and no release here ships it: it loses every "
                "status label, `status: blocked` and `status: on hold` included.\n"
            ),
            result.summary,
        )
        self.assertIn(
            f"- **Issue:** {link('issues', 5)}, closed as completed by hand", result.summary
        )
        self.assertIn(
            f"| {link('issues', 5)} | `status: needs review` | none | "
            "closed as completed by hand |",
            result.summary,
        )

    def test_a_reopened_issue_loses_awaiting_release_and_names_its_pull_requests(self):
        cases = {
            "none": (answer(), "`status: needs triage` | reopened |"),
            link("pull", 13): (
                answer(open_pulls=[pull(13, ref(5, RELEASE))]),
                f"`status: needs review` | reopened; {link('pull', 13)} is open for review |",
            ),
        }
        for closing, (found, change) in cases.items():
            with self.subTest(closing):
                labels = issue_labels(5, RELEASE, "type: bug")
                result = self.status([found, labels, LABELS, *WRITES], **REOPENED)
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(
                    result.summary.startswith(
                        "### ✅ Issue status: 1 issue updated\n\n"
                        f"{link('issues', 5)} reopened, so its work goes on and no release waits "
                        "to ship it: it loses `status: awaiting release`. While an open pull "
                        "request closes it, it takes the status those pull requests would set: "
                        "`status: needs review` while one is open for review, else "
                        "`status: in progress`. While none does, it keeps any status label it has "
                        "left, or else takes `status: needs triage`.\n"
                    ),
                    result.summary,
                )
                self.assertIn(
                    f"- **Event:** `issues`, `reopened`\n- **Issue:** {link('issues', 5)}, "
                    f"reopened\n- **Open pull requests closing it:** {closing}\n",
                    result.summary,
                )
                self.assertIn(
                    f"| {link('issues', 5)} | `status: awaiting release` | {change}", result.summary
                )

    def test_a_reopened_issue_with_nothing_to_change_says_why(self):
        cases = {
            "It has one, so none is added.": [],
            "It has that status already.": [pull(13, ref(5, REVIEW))],
        }
        for quiet, open_pulls in cases.items():
            with self.subTest(quiet):
                found = [answer(open_pulls=open_pulls), issue_labels(5, "status: ready")]
                result = self.status([*found, LABELS, *WRITES], **REOPENED)
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual([call for call in result.calls if "-X" in call], [])
                self.assertTrue(
                    result.summary.startswith("### ➖ Issue status: no change\n"), result.summary
                )
                self.assertIn(f"else takes `status: needs triage`. {quiet}\n", result.summary)

    def tagged(self, shipped):
        """A repository whose tag v1.0.0 holds one fix and not a later one, and one closed issue
        awaiting release, closed by the fix the tag holds or by the later one."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name)

        def git(*args):
            env = {
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
                "PATH": os.environ["PATH"],
                "HOME": folder.name,
            }
            done = subprocess.run(
                ["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                cwd=path,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            return done.stdout.strip()

        git("init", "-q", "--object-format=sha256", "-b", "Release")
        git("commit", "-q", "--allow-empty", "-m", "fix: 🐛 the fix")
        fix = git("rev-parse", "HEAD")
        git("tag", "v1.0.0")
        git("commit", "-q", "--allow-empty", "-m", "fix: 🐛 a later fix")
        later = git("rev-parse", "HEAD")
        oid = fix if shipped else later
        issue = {"number": 5, "labels": [{"name": RELEASE}, {"name": "bug"}]}
        found = [
            route(r"/issues\?state=closed&labels=", [[issue, {"number": 6, "pull_request": {}}]]),
            answer(closer=merged(12, oid)),
            *WRITES,
        ]
        return path, found, oid

    def test_a_release_clears_the_status_of_each_issue_it_ships(self):
        path, found, oid = self.tagged(shipped=True)
        env = {"EVENT": "release", "ACTION": "published", "PRERELEASE": "false", "TAG": "v1.0.0"}
        result = self.status(found, cwd=path, **env)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("DELETE", "issues/5/labels/status%3A%20awaiting%20release"))
        self.assertTrue(result.summary.startswith("### ✅ Issue status: 1 issue updated\n"))
        self.assertIn(
            "Release `v1.0.0` was published, so each closed issue carrying "
            "`status: awaiting release` whose closing commit it holds loses its status label.",
            result.summary,
        )
        self.assertIn("- **Release:** `v1.0.0`", result.summary)
        self.assertIn(
            "- **Checked:** 1 closed issue carrying `status: awaiting release`", result.summary
        )
        self.assertIn("- **Shipped in it:** 1 of them, by their closing commit", result.summary)
        self.assertIn(
            f"| {link('issues', 5)} | `status: awaiting release` | none | `v1.0.0` holds "
            f"[`{oid[:12]}`](https://github.com/owner/repo/commit/{oid}) |",
            result.summary,
        )

    def test_a_release_that_ships_none_of_them_says_so(self):
        path, found, _ = self.tagged(shipped=False)
        env = {"EVENT": "release", "ACTION": "published", "PRERELEASE": "false", "TAG": "v1.0.0"}
        result = self.status(found, cwd=path, **env)
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("DELETE", "labels"))
        self.assertTrue(result.summary.startswith("### ➖ Issue status: no change\n"))
        self.assertIn("It holds the closing commit of none of them.", result.summary)
        self.assertIn("- **Shipped in it:** 0 of them", result.summary)

    def test_a_tag_push_with_its_release_published_clears_what_it_ships(self):
        path, found, oid = self.tagged(shipped=True)
        published = route(r"/releases/tags/v1\.0\.0$", {"draft": False, "prerelease": False})
        result = self.status([published, *found], cwd=path, EVENT="push", ACTION="", TAG="v1.0.0")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.summary.startswith("### ✅ Issue status: 1 issue updated\n"))
        self.assertIn(
            "Tag `v1.0.0` was pushed, and its release is published, so each closed issue "
            "carrying `status: awaiting release` whose closing commit it holds loses its status "
            "label.",
            result.summary,
        )
        self.assertIn("- **Event:** `push`\n- **Tag:** `v1.0.0`\n", result.summary)
        self.assertIn(
            f"| {link('issues', 5)} | `status: awaiting release` | none | ", result.summary
        )

    def test_a_tag_push_with_no_published_release_or_a_prerelease_changes_nothing(self):
        cases = {
            "no release": (
                route(r"/releases/tags/", status=1, stderr="gh: Not Found (HTTP 404)"),
                "no published release yet, labels kept",
                "Tag `v1.0.0` was pushed, and it has no published release yet, so no status label "
                "changes. Publishing its release runs this again.",
            ),
            "a draft": (
                route(r"/releases/tags/", {"draft": True, "prerelease": False}),
                "no published release yet, labels kept",
                "Tag `v1.0.0` was pushed, and it has no published release yet",
            ),
            "a prerelease": (
                route(r"/releases/tags/", {"draft": False, "prerelease": True}),
                "a prerelease, labels kept",
                "`v1.0.0` is a prerelease, which ships nothing, so no status label changes.",
            ),
        }
        for case, (release, outcome, lead) in cases.items():
            with self.subTest(case):
                result = self.status([release], EVENT="push", ACTION="", TAG="v1.0.0")
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("GET", "issues?state=closed"))
                self.assertTrue(
                    result.summary.startswith(f"### ➖ Issue status: {outcome}\n\n{lead}"),
                    result.summary,
                )
                self.assertIn("- **Tag:** `v1.0.0`", result.summary)

    def test_an_empty_release_label_changes_nothing_on_a_release_and_says_so(self):
        events = {
            "Release": {"EVENT": "release", "ACTION": "published", "PRERELEASE": "false"},
            "Tag": {"EVENT": "push", "ACTION": ""},
        }
        for shown, env in events.items():
            with self.subTest(shown):
                result = self.status([], RELEASE="", TAG="v1.0.0", **env)
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(
                    result.summary.startswith(
                        "### ➖ Issue status: no release label, labels kept\n\nThe `release-label` "
                        "input is empty, so no issue waits for a release, and no status label "
                        "changes.\n"
                    ),
                    result.summary,
                )
                self.assertIn(f"- **{shown}:** `v1.0.0`", result.summary)

    def test_a_tag_push_whose_release_cannot_be_read_fails_and_says_so(self):
        failed = route(r"/releases/tags/", status=1, stderr="gh: Server Error (HTTP 502)")
        result = self.status([failed], EVENT="push", ACTION="", TAG="v1.0.0")
        self.assertEqual(result.code, 1)
        self.assertTrue(
            result.summary.startswith("### ❌ Issue status: could not finish\n"), result.summary
        )
        self.assertIn(
            "The call `GET repos/owner/repo/releases/tags/v1.0.0` failed: "
            "`gh: Server Error (HTTP 502)`",
            result.summary,
        )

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
        found = [route(r"^graphql$", {"data": {"repository": {"issue": None}}}, method="POST")]
        result = self.status(found, **CLOSED)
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

    def test_hostile_labels_and_tags_come_out_escaped(self):
        result = self.status([answer([ref(5, HOSTILE)]), LABELS, *WRITES], PREFIX="x")
        self.assertIn(
            f"| {link('issues', 5)} | {IN_CELL} | `status: needs review` | ", result.summary
        )
        result = self.status([], EVENT="release", PRERELEASE="true", TAG=HOSTILE)
        self.assertIn(f"{SHOWN} is a prerelease", result.summary)
        result = self.status([answer([ref(5)])], REVIEW=HOSTILE)
        self.assertIn(f"- **Missing label:** {SHOWN} does not exist here", result.summary)
        self.assertEqual(result.summary.count("evil.example"), result.summary.count(SHOWN))


@needs_yq
class FailedCheckout(unittest.TestCase):
    """A failed checkout skips the step that writes the job's summary, so a last step writes it."""

    def test_a_failed_checkout_of_the_history_leaves_a_summary(self):
        out = subprocess.run(
            ["yq", "--output-format=json", ".", str(WORKFLOWS / "issue-status.yml")],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        steps = json.loads(out)["jobs"]["status"]["steps"]
        self.assertEqual(steps[0]["id"], "checkout")
        last = steps[-1]
        self.assertEqual(last["if"], "${{ failure() && steps.checkout.outcome == 'failure' }}")
        result = run(last["run"], {})
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ❌ Issue status: could not finish\n\nChecking out the history failed, so no "
            "issue's status was changed; that step's log says why.\n",
        )


if __name__ == "__main__":
    unittest.main()
