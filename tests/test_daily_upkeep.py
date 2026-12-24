"""Daily Upkeep: the Author answered step, run as the workflow runs it with a fake gh, in a
repository with issues turned off and in one with them on, and the check Stale runs before
actions/stale. Both jobs fail on an empty waiting label."""

import json
import re
import subprocess
import unittest

from fake_api import needs_yq
from fake_gh import WORKFLOWS, route, run, step

ENV = {
    "REPOSITORY": "owner/repo",
    "SERVER": "https://github.com",
    "WAITING": "status: needs info",
    "STALE": "status: stale",
    "TRIAGE": "status: triage",
}
WAITING_ISSUE = {
    "number": 3,
    "user": {"login": "ada"},
    "labels": [{"name": "status: needs info"}, {"name": "status: stale"}],
}
# An empty label, and one of only spaces, which actions/stale trims to empty.
EMPTY = ("", " \t")


@needs_yq
class AuthorAnswered(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(
            "daily-upkeep.yml", "needs-info", "Hand answered items back to triage"
        )

    def test_with_issues_turned_off_it_stops_with_a_note(self):
        result = run(self.script, ENV, [route(r"^repos/owner/repo$", {"has_issues": False})])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "This repository has issues turned off, so nothing is handed back", result.log
        )
        self.assertFalse(result.called("GET", "repos/owner/repo/issues?"), result.calls)

    def test_with_issues_on_an_answered_issue_goes_back_to_triage(self):
        labeled = {
            "event": "labeled",
            "label": {"name": "status: needs info"},
            "created_at": "2026-01-01T00:00:00Z",
        }
        answer = {"user": {"login": "ada"}, "created_at": "2026-01-02T00:00:00Z"}
        result = run(
            self.script,
            ENV,
            [
                route(r"^repos/owner/repo$", {"has_issues": True}),
                route(r"/labels/status%3A%20triage$", {"name": "status: triage"}),
                route(r"/issues\?state=open", [[WAITING_ISSUE]]),
                route(r"/issues/3/events", [[labeled]]),
                route(r"/issues/3/comments", [[answer]]),
                route(r"/issues/3/labels/", method="DELETE"),
                route(r"/issues/3/labels$", method="POST"),
            ],
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("DELETE", "labels/status%3A%20needs%20info"), result.calls)
        self.assertTrue(result.called("DELETE", "labels/status%3A%20stale"), result.calls)
        self.assertTrue(result.called("POST", "labels[]=status: triage"), result.calls)
        self.assertIn("#3: its author answered, so it is back with triage.", result.log)

    def test_an_empty_waiting_label_fails_before_any_call(self):
        # With no label, every open item would list as waiting on its author.
        for waiting in EMPTY:
            with self.subTest(waiting=waiting):
                routes = [
                    route(r"^repos/owner/repo$", {"has_issues": True}),
                    route(r"/issues\?state=open", [[WAITING_ISSUE]]),
                ]
                result = run(self.script, {**ENV, "WAITING": waiting}, routes)
                self.assertEqual(result.code, 1, result.log)
                self.assertIn(
                    "::error title=Author answered::waiting-label must not be empty", result.log
                )
                self.assertEqual(result.calls, [])


def stale_job():
    """The Stale job as the workflow gives it, read with yq."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / "daily-upkeep.yml")],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)["jobs"]["stale"]


@needs_yq
class Stale(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("daily-upkeep.yml", "stale", "Check the waiting label")

    def test_the_job_has_no_cache_to_find_a_saved_place_in(self):
        # Without actions: write the job cannot delete a place a run saved, so each later run would
        # skip the items that place covers. Granting it would change what every caller grants.
        job = stale_job()
        self.assertNotIn("actions", job["permissions"])
        self.assertEqual(job.get("cache-mode"), "none")

    def test_the_action_takes_each_rule_a_caller_sets(self):
        # Without only-labels, the action would warn about and close every quiet item, and without
        # the others it would go by its own defaults.
        action = next(s for s in stale_job()["steps"] if s.get("id") == "stale")["with"]
        for name, source in (
            ("only-labels", "waiting-label"),
            ("stale-issue-label", "stale-label"),
            ("stale-pr-label", "stale-label"),
            ("exempt-issue-labels", "exempt-labels"),
            ("exempt-pr-labels", "exempt-labels"),
            ("days-before-stale", "days-before-stale"),
            ("days-before-close", "days-before-close"),
            ("operations-per-run", "operations-per-run"),
        ):
            with self.subTest(name):
                self.assertEqual(action.get(name), f"${{{{ inputs.{source} }}}}")

    def message(self, name, **inputs):
        """One of the action's messages as GitHub fills it in, with these inputs."""
        values = {"days-before-stale": 30, "days-before-close": 14}
        values.update({key.replace("_", "-"): value for key, value in inputs.items()})
        given = next(s for s in stale_job()["steps"] if s.get("id") == "stale")["with"][name]

        def filled(found):
            # The form the messages use: an input alone, or one of two texts chosen by a limit.
            # In Python, "and" and "or" pick a value as GitHub's "&&" and "||" do.
            written = re.sub(r"inputs\.([\w-]+)", r"inputs['\1']", found[1])
            written = written.replace("&&", "and").replace("||", "or")
            known = {"inputs": values, "format": lambda text, *args: text.format(*args)}
            return str(eval(written, {"__builtins__": {}}, known))

        return " ".join(re.sub(r"\$\{\{(.*?)\}\}", filled, given).split())

    def test_the_warnings_say_when_the_item_closes_and_what_counts(self):
        # After the warning, actions/stale counts a comment and no push.
        self.assertEqual(
            self.message("stale-issue-message"),
            "This issue waits on its author and has had no activity for 30 days. It closes in 14 "
            "days unless someone answers the question above in a comment.",
        )
        self.assertEqual(
            self.message("stale-pr-message"),
            "This pull request waits on its author and has had no activity for 30 days. It closes "
            "in 14 days unless someone replies here. Once the change asked for is pushed, say so "
            "in a comment, since a push alone does not count.",
        )

    def test_a_warning_gives_no_date_where_nothing_closes(self):
        self.assertEqual(
            self.message("stale-issue-message", days_before_close=-1),
            "This issue waits on its author and has had no activity for 30 days. Answer the "
            "question above in a comment.",
        )
        self.assertEqual(
            self.message("stale-pr-message", days_before_close=-1),
            "This pull request waits on its author and has had no activity for 30 days. Once the "
            "change asked for is pushed, say so in a comment, since a push alone does not count.",
        )
        # At 0 it closes on the next run, so the warning still says so.
        self.assertIn("It closes in 0 days", self.message("stale-pr-message", days_before_close=0))

    def test_a_closed_pull_request_s_author_is_told_to_ask_in_a_comment(self):
        # GitHub lets no author reopen a pull request a bot closed without triage access.
        self.assertEqual(
            self.message("close-pr-message"),
            "Closed: it waited on its author with no reply here. Its branch is kept. Say so in a "
            "comment here when the work returns, and it can be reopened.",
        )

    def test_an_empty_waiting_label_fails_before_actions_stale_runs(self):
        # actions/stale reads an empty only-labels as no filter, so it would close every quiet item.
        steps = stale_job()["steps"]
        names = [s.get("name") for s in steps]
        action = names.index("Warn about and close stale items")
        self.assertLess(names.index("Check the waiting label"), action)
        # With no condition of its own, the action runs only once every step before it passed.
        self.assertNotIn("if", steps[action])
        for waiting in EMPTY:
            with self.subTest(waiting=waiting):
                result = run(self.script, {"WAITING": waiting})
                self.assertEqual(result.code, 1, result.log)
                self.assertIn("::error title=Stale::waiting-label must not be empty", result.log)

    def test_a_waiting_label_lets_actions_stale_run(self):
        result = run(self.script, {"WAITING": "status: needs info"})
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.log, "")


if __name__ == "__main__":
    unittest.main()
