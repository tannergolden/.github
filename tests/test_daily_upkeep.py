"""Daily Upkeep: the Author answered step, run as the workflow runs it with a fake gh, in a
repository with issues turned off and in one with them on."""

import unittest

from fake_api import needs_yq
from fake_gh import route, run, step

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


if __name__ == "__main__":
    unittest.main()
