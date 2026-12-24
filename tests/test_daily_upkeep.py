"""Daily Upkeep: the Author answered step, run as the workflow runs it with a fake gh, in a
repository with issues turned off and in one with them on, and the check Stale runs before
actions/stale. Both jobs fail on an empty waiting label."""

import json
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
