"""Issue Status: the step that keeps each issue's status label true as its pull requests move, run
as the workflow runs it with a fake gh."""

import unittest
import urllib.parse

from fake_api import needs_yq
from fake_gh import route, run, step
from test_workflows import Context, runs

REVIEW = "status: needs review"
PROGRESS = "status: in progress"
RELEASE = "status: awaiting release"
SHA = "a" * 64
ENV = {
    "REPOSITORY": "owner/repo",
    "EVENT": "pull_request",
    "ACTION": "opened",
    "PR_NUMBER": "12",
    "PR_DRAFT": "false",
    "PR_MERGED": "false",
    "READ_ONLY": "false",
    "ISSUE_NUMBER": "7",
    "STATE_REASON": "completed",
    "PRERELEASE": "false",
    "TAG": "v1.2.0",
    "REVIEW": REVIEW,
    "PROGRESS": PROGRESS,
    "RELEASE": RELEASE,
    "PREFIX": "status: ",
}
SWEEP = {"EVENT": "schedule", "ACTION": ""}
# Every repository has pull requests on and every label, and takes each label change.
BASE = [
    route(r"^repos/[^/]+/[^/]+$", {"has_pull_requests": True}),
    route(r"^repos/[^/]+/[^/]+/labels/", {"name": "label"}),
    route(r"/issues/\d+/labels/", method="DELETE"),
    route(r"/issues/\d+/labels$", [], method="POST"),
    route(r"/issues\?state=open", [[]]),
]


def issue(number, *labels, state="OPEN", repo="owner/repo"):
    """An issue as a pull request's closing references list it."""
    return {
        "number": number,
        "state": state,
        "repository": {"nameWithOwner": repo},
        "labels": {"nodes": [{"name": label} for label in labels]},
    }


def pull(number, *issues, draft=False):
    """An open pull request as the catch-up lists it, with the issues it closes."""
    return {"number": number, "isDraft": draft, "closingIssuesReferences": {"nodes": list(issues)}}


def graphql(closes=(), open_pulls=(), closer=None):
    """The answer to every GraphQL query, since the fake gh tells them apart only by path: each
    query reads its own part, the issues the event's pull request closes, the open pull requests
    or what closed an issue."""
    repository = {
        "pullRequest": {"closingIssuesReferences": {"nodes": list(closes)}},
        "pullRequests": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": list(open_pulls),
        },
        "issue": {"timelineItems": {"nodes": [{"closer": closer}] if closer else []}},
    }
    return route(r"^graphql$", {"data": {"repository": repository}})


def listed(number, *labels):
    """An issue as the REST API lists it."""
    return {"number": number, "labels": [{"name": label} for label in labels]}


def added(result, number, label):
    """Whether the step put the label on the issue."""
    path = f"repos/owner/repo/issues/{number}/labels"
    return any(path in args and f"labels[]={label}" in args for args in result.calls)


def removed(result, number, label):
    """Whether the step took the label off the issue."""
    path = f"repos/owner/repo/issues/{number}/labels/{urllib.parse.quote(label, safe='')}"
    return any("DELETE" in args and path in args for args in result.calls)


@needs_yq
class IssueStatus(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("issue-status.yml", "status", "Set the status labels")

    def status(self, routes=(), **env):
        """Runs the step for this event, with these answers before the defaults."""
        return run(self.script, {**ENV, **env}, [*routes, *BASE])

    def test_an_issue_takes_needs_review_in_place_of_another_status(self):
        result = self.status([graphql(closes=[issue(7, "status: ready", "type: bug")])])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(removed(result, 7, "status: ready"))
        self.assertTrue(added(result, 7, REVIEW))
        self.assertFalse(removed(result, 7, "type: bug"))

    def test_an_issue_closed_by_a_merged_change_takes_only_awaiting_release(self):
        # The work is done, so neither mark a person set holds the issue back any more.
        merged = {
            "__typename": "PullRequest",
            "merged": True,
            "mergeCommit": {"oid": "a" * 64},
            "repository": {"nameWithOwner": "owner/repo"},
        }
        timeline = {"issue": {"timelineItems": {"nodes": [{"closer": merged}]}}}
        closed = route(r"^graphql$", {"data": {"repository": timeline}})
        for marked in ("status: blocked", "status: on hold"):
            with self.subTest(marked):
                labels = route(r"/issues/7/labels$", [marked, REVIEW, "type: bug"])
                result = self.status([closed, labels], EVENT="issues", ACTION="closed")
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(removed(result, 7, marked))
                self.assertTrue(removed(result, 7, REVIEW))
                self.assertTrue(added(result, 7, RELEASE))
                self.assertFalse(removed(result, 7, "type: bug"))

    def test_an_issue_marked_blocked_or_on_hold_keeps_its_labels(self):
        for marked in ("status: blocked", "status: on hold"):
            cases = {
                "pull request opened": ({}, graphql(closes=[issue(7, marked)])),
                "catch-up": (SWEEP, graphql(open_pulls=[pull(12, issue(7, marked))])),
            }
            for case, (env, answer) in cases.items():
                with self.subTest(marked=marked, case=case):
                    result = self.status([answer], **env)
                    self.assertEqual(result.code, 0, result.log)
                    self.assertFalse(removed(result, 7, marked))
                    self.assertFalse(added(result, 7, REVIEW))
                    self.assertIn(f"#7 is marked '{marked}' by hand", result.log)

    def test_another_pull_request_open_for_review_keeps_the_issue_in_review(self):
        events = {
            "converted_to_draft": {"ACTION": "converted_to_draft", "PR_DRAFT": "true"},
            "closed": {"ACTION": "closed"},
        }
        for action, env in events.items():
            with self.subTest(action):
                answer = graphql(closes=[issue(7, REVIEW)], open_pulls=[pull(13, issue(7, REVIEW))])
                result = self.status([answer], **env)
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(removed(result, 7, REVIEW))
                self.assertFalse(added(result, 7, PROGRESS))

    def test_an_issue_with_only_drafts_left_goes_in_progress(self):
        # The event's own pull request counts as the event says, even where the list of open pull
        # requests still shows it as it was.
        open_pulls = [pull(12, issue(7, REVIEW)), pull(13, issue(7, REVIEW), draft=True)]
        answer = graphql(closes=[issue(7, REVIEW)], open_pulls=open_pulls)
        result = self.status([answer], ACTION="converted_to_draft", PR_DRAFT="true")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(removed(result, 7, REVIEW))
        self.assertTrue(added(result, 7, PROGRESS))

    def test_the_catch_up_puts_an_issue_no_open_pull_request_closes_in_progress(self):
        in_review = [
            listed(7, REVIEW),  # its pull request closed, or dropped its closing keyword
            listed(8, REVIEW),  # a pull request open for review still closes it
            listed(9, REVIEW, "status: blocked"),  # marked by hand
            {**listed(10, REVIEW), "pull_request": {}},  # a pull request, not an issue
        ]
        answer = graphql(open_pulls=[pull(13, issue(8, REVIEW))])
        result = self.status([route(r"/issues\?state=open", [in_review]), answer], **SWEEP)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("GET", "issues?state=open&labels=status%3A%20needs%20review"))
        self.assertTrue(removed(result, 7, REVIEW))
        self.assertTrue(added(result, 7, PROGRESS))
        for number in (8, 9, 10):
            with self.subTest(number):
                self.assertFalse(removed(result, number, REVIEW))
                self.assertFalse(added(result, number, PROGRESS))

    def test_a_dependabot_pull_request_s_run_sets_the_status_and_a_fork_s_does_not(self):
        _, env = step("issue-status.yml", "status", "Set the status labels")
        authors = {"dependabot[bot]": ("owner/repo", False), "someone": ("someone/repo", True)}
        for actor, (head, read_only) in authors.items():
            with self.subTest(actor):
                pull_request = Context(head=Context(repo=Context(full_name=head)))
                github = Context(
                    repository="owner/repo", actor=actor, event=Context(pull_request=pull_request)
                )
                self.assertEqual(runs(env["READ_ONLY"], github), read_only)
                answer = graphql(closes=[issue(7)])
                result = self.status([answer], READ_ONLY=str(read_only).lower())
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(added(result, 7, REVIEW), not read_only)

    def test_an_empty_prefix_stops_the_run_before_any_change(self):
        result = self.status([graphql(closes=[issue(7, "type: bug")])], PREFIX="")
        self.assertEqual(result.code, 1)
        self.assertIn("::error title=Issue status::status-prefix must not be empty", result.log)
        self.assertEqual(result.calls, [])

    def test_a_label_already_gone_counts_as_removed(self):
        gone = route(
            r"/issues/7/labels/", method="DELETE", status=1, stderr="gh: Not Found (HTTP 404)"
        )
        result = self.status([gone, graphql(closes=[issue(7, "status: ready")])])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(removed(result, 7, "status: ready"))
        self.assertTrue(added(result, 7, REVIEW))

    def test_any_other_failure_to_remove_a_label_fails_the_run(self):
        failed = route(
            r"/issues/7/labels/", method="DELETE", status=1, stderr="gh: Server Error (HTTP 502)"
        )
        result = self.status([failed, graphql(closes=[issue(7, "status: ready")])])
        self.assertEqual(result.code, 1)
        path = "repos/owner/repo/issues/7/labels/status%3A%20ready"
        self.assertIn(f"gh api DELETE {path} failed: gh: Server Error (HTTP 502)", result.log)
        self.assertFalse(added(result, 7, REVIEW))

    def test_an_issue_closed_as_not_planned_or_a_duplicate_loses_its_pull_request_status(self):
        for reason in ("not_planned", "duplicate"):
            for status in (REVIEW, PROGRESS):
                with self.subTest(reason=reason, status=status):
                    labels = route(r"/issues/7/labels$", [status, "type: bug"])
                    result = self.status(
                        [labels], EVENT="issues", ACTION="closed", STATE_REASON=reason
                    )
                    self.assertEqual(result.code, 0, result.log)
                    self.assertTrue(removed(result, 7, status))
                    self.assertFalse(removed(result, 7, "type: bug"))
                    self.assertIn("- #7: no status label", result.summary)

    def test_an_issue_closed_as_a_duplicate_keeps_any_other_status(self):
        labels = route(r"/issues/7/labels$", ["status: needs triage", "type: bug"])
        result = self.status([labels], EVENT="issues", ACTION="closed", STATE_REASON="duplicate")
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(any("DELETE" in args for args in result.calls))

    def test_a_blocked_or_on_hold_issue_closed_as_not_planned_keeps_its_labels(self):
        for reason in ("not_planned", "duplicate"):
            for marked in ("status: blocked", "status: on hold"):
                with self.subTest(reason=reason, marked=marked):
                    labels = route(r"/issues/7/labels$", [marked, PROGRESS])
                    result = self.status(
                        [labels], EVENT="issues", ACTION="closed", STATE_REASON=reason
                    )
                    self.assertEqual(result.code, 0, result.log)
                    self.assertFalse(any("DELETE" in args for args in result.calls))
                    self.assertIn(f"#7 is marked '{marked}' by hand", result.log)

    def test_only_a_change_merged_here_awaits_a_release_here(self):
        closers = {
            "pull request": {
                "__typename": "PullRequest",
                "merged": True,
                "mergeCommit": {"oid": SHA},
            },
            "commit": {"__typename": "Commit", "oid": SHA},
        }
        for kind, closer in closers.items():
            for repository, awaits in (("owner/repo", True), ("other/repo", False)):
                with self.subTest(kind=kind, repository=repository):
                    from_repository = {**closer, "repository": {"nameWithOwner": repository}}
                    labels = route(r"/issues/7/labels$", [REVIEW])
                    result = self.status(
                        [graphql(closer=from_repository), labels], EVENT="issues", ACTION="closed"
                    )
                    self.assertEqual(result.code, 0, result.log)
                    self.assertEqual(added(result, 7, RELEASE), awaits)

    def test_graphql_takes_names_as_strings_and_numbers_as_numbers(self):
        events = {"pull request": {}, "issue closed": {"EVENT": "issues", "ACTION": "closed"}}
        for repository in ("2048/game", "owner/2048", "owner/true", "null/repo"):
            for event, env in events.items():
                with self.subTest(repository=repository, event=event):
                    answer = graphql(closes=[issue(7, repo=repository)])
                    result = self.status([answer], REPOSITORY=repository, **env)
                    self.assertEqual(result.code, 0, result.log)
                    flags = {}
                    for args in (a for a in result.calls if "graphql" in a):
                        for flag, field in zip(args[:-1], args[1:], strict=True):
                            if flag in ("-f", "-F"):
                                flags.setdefault(field.split("=", 1)[0], set()).add(flag)
                    self.assertEqual(flags.get("owner"), {"-f"})
                    self.assertEqual(flags.get("name"), {"-f"})
                    self.assertEqual(flags.get("number"), {"-F"})


if __name__ == "__main__":
    unittest.main()
