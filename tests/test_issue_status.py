"""Issue Status: the step that keeps each issue's status label true as its pull requests move, run
as the workflow runs it with a fake gh, and the callers that run it."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from fake_api import needs_yq
from fake_gh import WORKFLOWS, route, run, step
from test_workflows import Context, events, read, runs

REVIEW = "status: needs review"
PROGRESS = "status: in progress"
RELEASE = "status: awaiting release"
TRIAGE = "status: needs triage"
SHA = "a" * 64
ENV = {
    "REPOSITORY": "owner/repo",
    "SERVER": "https://github.com",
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
TAG_PUSH = {"EVENT": "push", "ACTION": "", "TAG": "v1.2.0", "PRERELEASE": ""}
REOPENED = {"EVENT": "issues", "ACTION": "reopened", "STATE_REASON": "reopened"}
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
    return route(r"^graphql$", {"data": {"repository": repository}}, method="POST")


def listed(number, *labels):
    """An issue as the REST API lists it."""
    return {"number": number, "labels": [{"name": label} for label in labels]}


def issue_labels(number, *names):
    """The answer to a read of issue NUMBER's labels, as the API lists them, 100 a page or not."""
    return route(rf"/issues/{number}/labels(\?per_page=100)?$", [{"name": name} for name in names])


def granted(caller):
    """The permissions, each with its comment, that a caller grants its issue-status job."""
    text = (WORKFLOWS / f".github-{caller}.yml").read_text(encoding="utf-8")
    job = re.search(r"^  issue-status:\n((?:    .*\n|\n)*)", text, re.M).group(1)
    return re.search(r"^    permissions:\n((?:      .*\n)+)", job, re.M).group(1)


def added(result, number, label):
    """Whether the step put the label on the issue."""
    path = f"repos/owner/repo/issues/{number}/labels"
    return any(path in args and f"labels[]={label}" in args for args in result.calls)


def removed(result, number, label):
    """Whether the step took the label off the issue."""
    path = f"repos/owner/repo/issues/{number}/labels/{urllib.parse.quote(label, safe='')}"
    return any("DELETE" in args and path in args for args in result.calls)


class GitVariables(unittest.TestCase):
    def test_importing_fake_gh_drops_the_repository_git_passes_on(self):
        # As a hook or git rebase --exec in a linked worktree starts the tests.
        passed = {"GIT_DIR": "/elsewhere/.git", "GIT_INDEX_FILE": "/elsewhere/.git/index"}
        done = subprocess.run(
            [sys.executable, "-c", "import fake_gh, os; print(*os.environ)"],
            cwd=Path(__file__).resolve().parent,
            env={**os.environ, **passed},
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(set(done.stdout.split()) & set(passed), set())


@needs_yq
class IssueStatus(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("issue-status.yml", "status", "Set the status labels")

    def status(self, routes=(), cwd=None, **env):
        """Runs the step for this event, with these answers before the defaults."""
        return run(self.script, {**ENV, **env}, [*routes, *BASE], cwd=cwd)

    def tagged(self):
        """A repository whose tag v1.2.0 holds its first commit and not its second, with both."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)

        def git(*args):
            config = ["-c", "user.name=Ada", "-c", "user.email=ada@example.com"]
            unsigned = ["-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
            command = ["git", "-C", folder, *config, *unsigned, *args]
            # A home of its own keeps a person's hooks and settings off these commits.
            env = {"PATH": os.environ["PATH"], "HOME": folder}
            done = subprocess.run(command, env=env, check=True, capture_output=True, text=True)
            return done.stdout

        git("init", "-q", "--object-format=sha256")
        git("commit", "-q", "--allow-empty", "-m", "fix: one")
        shipped = git("rev-parse", "HEAD").strip()
        git("tag", "v1.2.0")
        git("commit", "-q", "--allow-empty", "-m", "fix: two")
        return folder, shipped, git("rev-parse", "HEAD").strip()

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
        closed = route(r"^graphql$", {"data": {"repository": timeline}}, method="POST")
        for marked in ("status: blocked", "status: on hold"):
            with self.subTest(marked):
                labels = issue_labels(7, marked, REVIEW, "type: bug")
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

    def test_an_empty_review_label_stops_the_run_before_any_change(self):
        # GitHub lists every open issue for an empty label filter, whatever status each one has.
        every_open = route(r"/issues\?state=open&labels=(%20)*&", [[listed(7, "status: ready")]])
        for review in ("", "  "):
            with self.subTest(review):
                result = self.status([every_open, graphql()], **SWEEP, REVIEW=review)
                self.assertEqual(result.code, 1)
                error = "::error title=Issue status::review-label must not be empty"
                self.assertIn(error, result.log)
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

    def test_a_label_lookup_that_fails_fails_the_run(self):
        failed = route(
            r"^repos/[^/]+/[^/]+/labels/", status=1, stderr="gh: Server Error (HTTP 502)"
        )
        result = self.status([failed, graphql(closes=[issue(7, "status: ready")])])
        self.assertEqual(result.code, 1)
        path = "repos/owner/repo/labels/status%3A%20needs%20review"
        self.assertIn(f"gh api GET {path} failed: gh: Server Error (HTTP 502)", result.log)
        self.assertNotIn("does not exist here", result.log)
        self.assertFalse(added(result, 7, REVIEW))
        self.assertIn(
            f"The call `GET {path}` failed: `gh: Server Error (HTTP 502)`", result.summary
        )
        self.assertIn("; stopped at the failed call |", result.summary)

    def test_an_issue_closed_as_not_planned_or_a_duplicate_loses_its_pull_request_status(self):
        for reason in ("not_planned", "duplicate"):
            for status in (REVIEW, PROGRESS):
                with self.subTest(reason=reason, status=status):
                    labels = issue_labels(7, status, "type: bug")
                    result = self.status(
                        [labels], EVENT="issues", ACTION="closed", STATE_REASON=reason
                    )
                    self.assertEqual(result.code, 0, result.log)
                    self.assertTrue(removed(result, 7, status))
                    self.assertFalse(removed(result, 7, "type: bug"))
                    shown = "not planned" if reason == "not_planned" else "a duplicate"
                    self.assertIn(
                        f"| [#7](https://github.com/owner/repo/issues/7) | `{status}` | none | "
                        f"closed as {shown} |",
                        result.summary,
                    )

    def test_an_issue_closed_without_a_merge_loses_every_status_label(self):
        others = ("status: needs triage", "status: ready", "status: needs info", "status: stale")
        # Closed as completed with no closer behind it, the issue was closed by hand.
        for reason in ("not_planned", "duplicate", "completed"):
            with self.subTest(reason):
                labels = issue_labels(7, *others, "type: bug")
                result = self.status(
                    [graphql(), labels], EVENT="issues", ACTION="closed", STATE_REASON=reason
                )
                self.assertEqual(result.code, 0, result.log)
                for label in others:
                    self.assertTrue(removed(result, 7, label), label)
                self.assertFalse(removed(result, 7, "type: bug"))
                self.assertFalse(any("POST" in args for args in result.calls))

    def test_a_blocked_or_on_hold_issue_closed_without_a_merge_loses_its_labels_too(self):
        # Closing the issue ends its work, so a hold no longer keeps its status labels.
        for reason in ("not_planned", "duplicate", "completed"):
            for marked in ("status: blocked", "status: on hold"):
                with self.subTest(reason=reason, marked=marked):
                    labels = issue_labels(7, marked, PROGRESS)
                    result = self.status(
                        [graphql(), labels], EVENT="issues", ACTION="closed", STATE_REASON=reason
                    )
                    self.assertEqual(result.code, 0, result.log)
                    self.assertTrue(removed(result, 7, marked))
                    self.assertTrue(removed(result, 7, PROGRESS))
                    self.assertNotIn(f"#7 is marked '{marked}' by hand", result.log)

    def test_a_closed_issue_loses_a_status_label_past_the_thirtieth(self):
        # GitHub lists 30 labels to a page unless a read asks for more.
        names = [*(f"area: {n}" for n in range(1, 36)), PROGRESS]
        pages = [
            route(r"/issues/7/labels$", [{"name": name} for name in names[:30]]),
            route(r"/issues/7/labels\?per_page=100$", [{"name": name} for name in names]),
        ]
        merged = {"__typename": "Commit", "oid": SHA, "repository": {"nameWithOwner": "owner/repo"}}
        cases = {"as not planned": ("not_planned", None), "by a change": ("completed", merged)}
        for how, (reason, closer) in cases.items():
            with self.subTest(how):
                result = self.status(
                    [graphql(closer=closer), *pages],
                    EVENT="issues",
                    ACTION="closed",
                    STATE_REASON=reason,
                )
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(removed(result, 7, PROGRESS))
                self.assertEqual(added(result, 7, RELEASE), closer is not None)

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
                    labels = issue_labels(7, REVIEW)
                    result = self.status(
                        [graphql(closer=from_repository), labels], EVENT="issues", ACTION="closed"
                    )
                    self.assertEqual(result.code, 0, result.log)
                    self.assertEqual(added(result, 7, RELEASE), awaits)

    def test_a_reopened_issue_loses_awaiting_release_and_takes_its_pull_requests_status(self):
        cases = {
            "no open pull request": ([], TRIAGE),
            "one open for review": ([pull(13, issue(7, RELEASE))], REVIEW),
            "only a draft": ([pull(13, issue(7, RELEASE), draft=True)], PROGRESS),
        }
        for case, (open_pulls, status) in cases.items():
            with self.subTest(case):
                labels = issue_labels(7, RELEASE, "type: bug")
                result = self.status([graphql(open_pulls=open_pulls), labels], **REOPENED)
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(removed(result, 7, RELEASE))
                self.assertFalse(removed(result, 7, "type: bug"))
                for label in (REVIEW, PROGRESS, TRIAGE):
                    self.assertEqual(added(result, 7, label), label == status)
                # With no open pull request listing them, the step reads the labels, 100 a page.
                read = "repos/owner/repo/issues/7/labels?per_page=100"
                self.assertEqual(any(read in args for args in result.calls), not open_pulls)

    def test_a_reopened_issue_under_a_hold_loses_only_awaiting_release(self):
        # No release waits to ship an open issue, so the hold keeps every status label but that one.
        for marked in ("status: blocked", "status: on hold"):
            for open_pulls in ([], [pull(13, issue(7, marked, RELEASE, PROGRESS))]):
                with self.subTest(marked=marked, open_pulls=len(open_pulls)):
                    labels = issue_labels(7, marked, RELEASE, PROGRESS)
                    result = self.status([graphql(open_pulls=open_pulls), labels], **REOPENED)
                    self.assertEqual(result.code, 0, result.log)
                    self.assertTrue(removed(result, 7, RELEASE))
                    self.assertFalse(removed(result, 7, marked))
                    self.assertFalse(removed(result, 7, PROGRESS))
                    self.assertFalse(any("POST" in args for args in result.calls))
                    # The hold keeps off only the status an open pull request would set.
                    held = f"#7 is marked '{marked}' by hand" in result.log
                    self.assertEqual(held, bool(open_pulls))

    def test_a_reopened_issue_with_no_status_left_goes_back_to_triage(self):
        # A close by hand takes every status label off, so a reopen finds none to go by.
        cases = {
            "no label at all": ([], True),
            "only its type": (["type: bug"], True),
            "a status a workflow's close left on": (["status: needs info", "status: stale"], False),
            "a hold": (["status: on hold"], False),
        }
        for case, (labels, triaged) in cases.items():
            with self.subTest(case):
                answers = [graphql(), issue_labels(7, *labels)]
                result = self.status(answers, **REOPENED)
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(added(result, 7, TRIAGE), triaged)
                self.assertFalse(any("DELETE" in args for args in result.calls))

    def test_a_reopened_issue_takes_triage_beside_a_release_label_of_another_prefix(self):
        answers = [graphql(), issue_labels(7, "unreleased")]
        result = self.status(answers, **REOPENED, RELEASE="unreleased")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(removed(result, 7, "unreleased"))
        self.assertTrue(added(result, 7, TRIAGE))
        self.assertIn("| `unreleased` | `status: needs triage` | reopened |", result.summary)

    def test_graphql_takes_names_as_strings_and_numbers_as_numbers(self):
        events = {"pull request": {}, "issue closed": {"EVENT": "issues", "ACTION": "closed"}}
        for repository in ("2048/game", "owner/2048", "owner/true", "null/repo"):
            for event, env in events.items():
                with self.subTest(repository=repository, event=event):
                    answer = graphql(closes=[issue(7, repo=repository)])
                    # The issue closed by hand, so the step reads its labels too.
                    labels = issue_labels(7)
                    result = self.status([answer, labels], REPOSITORY=repository, **env)
                    self.assertEqual(result.code, 0, result.log)
                    flags = {}
                    for args in (a for a in result.calls if "graphql" in a):
                        for flag, field in zip(args[:-1], args[1:], strict=True):
                            if flag in ("-f", "-F"):
                                flags.setdefault(field.split("=", 1)[0], set()).add(flag)
                    self.assertEqual(flags.get("owner"), {"-f"})
                    self.assertEqual(flags.get("name"), {"-f"})
                    self.assertEqual(flags.get("number"), {"-F"})

    def test_a_tag_push_whose_release_is_published_clears_what_it_ships(self):
        folder, shipped, later = self.tagged()
        published = route(r"/releases/tags/v1\.2\.0$", {"draft": False, "prerelease": False})
        awaiting = route(r"/issues\?state=closed", [[listed(7, RELEASE)]])
        for commit, ships in ((shipped, True), (later, False)):
            with self.subTest(ships=ships):
                closer = {
                    "__typename": "PullRequest",
                    "merged": True,
                    "mergeCommit": {"oid": commit},
                    "repository": {"nameWithOwner": "owner/repo"},
                }
                answers = [published, awaiting, graphql(closer=closer)]
                result = self.status(answers, cwd=folder, **TAG_PUSH)
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(removed(result, 7, RELEASE), ships)

    def test_a_tag_push_with_no_published_release_changes_nothing_and_says_so(self):
        answers = {
            "no release": route(r"/releases/tags/", status=1, stderr="gh: Not Found (HTTP 404)"),
            "a draft": route(r"/releases/tags/", {"draft": True, "prerelease": False}),
            "a prerelease": route(r"/releases/tags/", {"draft": False, "prerelease": True}),
        }
        for case, answer in answers.items():
            with self.subTest(case):
                awaiting = route(r"/issues\?state=closed", [[listed(7, RELEASE)]])
                result = self.status([answer, awaiting], **TAG_PUSH)
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("GET", "issues?state=closed"))
                self.assertIn("so no status label changes", result.log)

    def test_a_tag_push_whose_release_cannot_be_read_fails(self):
        failed = route(r"/releases/tags/", status=1, stderr="gh: Server Error (HTTP 502)")
        result = self.status([failed], **TAG_PUSH)
        self.assertEqual(result.code, 1)
        path = "repos/owner/repo/releases/tags/v1.2.0"
        self.assertIn(f"gh api GET {path} failed: gh: Server Error (HTTP 502)", result.log)

    def test_an_empty_release_label_ends_a_release_run_before_any_call(self):
        # An empty label filter would list every closed issue, and read what closed each one.
        events = {
            "release": {"EVENT": "release", "ACTION": "published", "PRERELEASE": "false"},
            "tag push": TAG_PUSH,
        }
        for event, env in events.items():
            with self.subTest(event):
                published = route(r"/releases/tags/", {"draft": False, "prerelease": False})
                closed = route(r"/issues\?state=closed", [[listed(7, RELEASE)]])
                result = self.status([published, closed, graphql()], **{**env, "RELEASE": ""})
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(result.calls, [])
                self.assertIn("release-label is empty", result.log)

    def test_the_job_and_its_checkout_run_on_a_version_tag_push(self):
        job = read(WORKFLOWS / "issue-status.yml")["jobs"]["status"]
        checkout = next(s for s in job["steps"] if s.get("name") == "Check out the history")
        for ref_type, runs_on_it in (("tag", True), ("branch", False)):
            with self.subTest(ref_type):
                push = Context(event_name="push", ref_type=ref_type, event=Context(action=None))
                self.assertEqual(runs(job["if"], push), runs_on_it)
        tag = Context(event_name="push", ref_type="tag", event=Context(action=None))
        self.assertTrue(runs(checkout["if"], tag))
        for prerelease in (False, True):
            release = Context(
                event_name="release", event=Context(release=Context(prerelease=prerelease))
            )
            self.assertEqual(runs(checkout["if"], release), not prerelease)
        _, env = step("issue-status.yml", "status", "Set the status labels")
        self.assertEqual(env["TAG"], "${{ github.event.release.tag_name || github.ref_name }}")

    def test_the_job_runs_when_an_issue_closes_or_reopens(self):
        job = read(WORKFLOWS / "issue-status.yml")["jobs"]["status"]
        for action, runs_on_it in (("closed", True), ("reopened", True), ("labeled", False)):
            with self.subTest(action):
                github = Context(event_name="issues", event=Context(action=action))
                self.assertEqual(runs(job["if"], github), runs_on_it)

    def test_release_tag_runs_it_after_the_release_job_on_both_its_events(self):
        path = WORKFLOWS / ".github-release-tag.yml"
        workflow = read(path)
        job = workflow["jobs"]["issue-status"]
        self.assertEqual(job["uses"], "./.github/workflows/issue-status.yml")
        self.assertEqual(job["needs"], "release")
        started = {github.event_name: github for _, github in events([(path, workflow)])}
        self.assertEqual(set(started), {"push", "release"})
        for event, github in started.items():
            with self.subTest(event):
                self.assertTrue(runs(job.get("if"), github))
        self.assertEqual(granted("release-tag"), granted("tracking"))

    def test_a_pre_release_turned_into_a_full_release_runs_it(self):
        # GitHub sends released alone for that change, and published alone for a pre-release.
        path = WORKFLOWS / ".github-release-tag.yml"
        started = {
            github.event.action: github
            for _, github in events([(path, read(path))])
            if github.event_name == "release"
        }
        self.assertEqual(set(started), {"published", "released"})
        job = read(WORKFLOWS / "issue-status.yml")["jobs"]["status"]
        for action, github in started.items():
            with self.subTest(action):
                self.assertTrue(runs(job["if"], github))
        edited = Context(event_name="release", event=Context(action="edited"))
        self.assertFalse(runs(job["if"], edited))

    def test_tracking_runs_it_when_an_issue_closes_or_reopens(self):
        path = WORKFLOWS / ".github-tracking.yml"
        workflow = read(path)
        self.assertEqual(
            workflow["jobs"]["issue-status"]["uses"], "./.github/workflows/issue-status.yml"
        )
        started = {
            (github.event_name, github.event.action) for _, github in events([(path, workflow)])
        }
        self.assertLessEqual({("issues", "closed"), ("issues", "reopened")}, started)


if __name__ == "__main__":
    unittest.main()
