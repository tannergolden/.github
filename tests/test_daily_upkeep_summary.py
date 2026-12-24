"""Daily Upkeep: the summary each job writes, run as the workflow runs each step with a fake gh, for
each outcome: Author answered, Stale and Bot pull requests."""

import json
import unittest
import urllib.parse
from datetime import datetime, timezone

from fake_api import needs_yq
from fake_gh import HOSTILE, route, run, step

WORKFLOW = "daily-upkeep.yml"
# HOSTILE as code() writes it, and as cell() then writes it in a table: no link, tag or mention.
SHOWN = "`` x](https://evil.example)|<img src=x>@someone` ``"
IN_CELL = "`` x](https://evil.example)\\|<img src=x>@someone` ``"
# HOSTILE as text() writes it: every character that could open a link, tag or mention escaped.
WORDS = "x\\]\\(https\\://evil\\.example\\)\\|\\<img src=x\\>\\@someone\\`"


def only_as_code(summary):
    """Whether HOSTILE's link shows only inside code spans, where it renders as plain text."""
    return summary.count("evil.example") == summary.count(SHOWN) + summary.count(IN_CELL)


ANSWERED = {
    "REPOSITORY": "owner/repo",
    "SERVER": "https://github.com",
    "WAITING": "status: needs info",
    "STALE": "status: stale",
    "TRIAGE": "status: needs triage",
}
LABELED_AT = "2026-11-20T10:00:00Z"


def item(
    number, title="It crashes on start", author="ada", labels=("status: needs info",), pull=False
):
    """An open issue or pull request as the issues list returns it."""
    found = {
        "number": number,
        "title": title,
        "user": {"login": author},
        "labels": [{"name": name} for name in labels],
    }
    if pull:
        found["pull_request"] = {"url": f"https://api.github.com/repos/owner/repo/pulls/{number}"}
    return found


def labeled(name="status: needs info", at=LABELED_AT):
    return {"event": "labeled", "label": {"name": name}, "created_at": at}


def comment(number, author="ada", at="2026-12-01T09:00:00Z"):
    return {"id": number, "user": {"login": author}, "created_at": at}


def answered_routes(items, events=None, comments=None, triage=True):
    """The answers for these open items, each labeled on LABELED_AT and answered by ada on December
    1, unless a test gives other events or comments for every item."""
    found = [route(r"/issues\?state=open&labels=", [list(items)])]
    if triage:
        found.append(route(r"/labels/status%3A%20needs%20triage$", {}))
    found += [
        route(r"/issues/\d+/events", [events if events is not None else [labeled()]]),
        route(r"/issues/\d+/comments", [comments if comments is not None else [comment(7)]]),
        route(r"/issues/\d+/labels/", method="DELETE"),
        route(r"/issues/\d+/labels$", [], method="POST"),
    ]
    return found


@needs_yq
class AuthorAnswered(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(WORKFLOW, "needs-info", "Hand answered items back to triage")

    def answered(self, found, has_issues=True, **env):
        """Runs the step in a repository with issues on, unless has_issues says otherwise."""
        settings = route(r"^repos/owner/repo$", {"has_issues": has_issues})
        return run(self.script, {**ANSWERED, **env}, [settings, *found])

    def test_an_answered_issue_goes_back_to_triage_and_says_how(self):
        found = item(12, labels=("status: needs info", "status: stale", "bug"))
        result = self.answered(answered_routes([found]))
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("POST", "issues/12/labels"))
        self.assertTrue(
            result.summary.startswith("### ✅ Author answered: 1 item handed back to triage\n"),
            result.summary,
        )
        self.assertIn(
            "- **Waiting label:** `status: needs info`, taken off an item once its author answers, "
            "with `status: stale`",
            result.summary,
        )
        self.assertIn(
            "- **Triage label:** `status: needs triage`, put on an answered issue; a pull request "
            "takes none",
            result.summary,
        )
        self.assertIn(
            "- **Checked:** 1 open item carrying `status: needs info`: 1 answered, 0 still waiting",
            result.summary,
        )
        self.assertIn("#### Handed back (1)", result.summary)
        self.assertIn(
            "| [#12](https://github.com/owner/repo/issues/12) It crashes on start | 2026-11-20 | "
            "[@ada](https://github.com/ada) on "
            "[2026-12-01](https://github.com/owner/repo/issues/12#issuecomment-7) | "
            "Took off `status: stale` and `status: needs info`; put on `status: needs triage` |",
            result.summary,
        )

    def test_an_answered_pull_request_takes_no_triage_label(self):
        result = self.answered(answered_routes([item(13, pull=True)]))
        self.assertFalse(result.called("POST", "issues/13/labels"))
        self.assertIn(
            "| [#13](https://github.com/owner/repo/pull/13) It crashes on start | 2026-11-20 | "
            "[@ada](https://github.com/ada) on "
            "[2026-12-01](https://github.com/owner/repo/pull/13#issuecomment-7) | "
            "Took off `status: needs info` |",
            result.summary,
        )

    def test_an_issue_with_the_triage_label_already_says_so(self):
        found = item(12, labels=("status: needs info", "status: needs triage"))
        result = self.answered(answered_routes([found]))
        self.assertFalse(result.called("POST", "issues/12/labels"))
        self.assertIn(
            "Took off `status: needs info`; had `status: needs triage` already |", result.summary
        )

    def test_a_label_in_another_letter_case_is_the_same_label(self):
        # GitHub finds a label in any letter case, so the caller's spelling may differ from the
        # repository's. Each label comes off under its own name.
        labels = ("status: needs info", "status: stale", "status: needs triage")
        named = {"WAITING": "Status: Needs Info", "STALE": "Status: Stale"}
        result = self.answered(
            answered_routes([item(12, labels=labels)]), **named, TRIAGE="Status: Needs Triage"
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("DELETE", "labels/status%3A%20needs%20info"), result.calls)
        self.assertTrue(result.called("DELETE", "labels/status%3A%20stale"), result.calls)
        self.assertFalse(result.called("POST", "issues/12/labels"), result.calls)
        self.assertIn(
            "| Took off `status: stale` and `status: needs info`; had `Status: Needs Triage` "
            "already |",
            result.summary,
        )

    def waiting(self, *items):
        """Runs the step on #12, which someone else answered and whose author wrote before the
        label went on, and on any other item given, whose label went on under another name."""
        found = [
            route(r"/issues\?state=open&labels=", [[item(12), *items]]),
            route(r"/labels/status%3A%20needs%20triage$", {}),
            route(r"/issues/12/events", [[labeled()]]),
            route(
                r"/issues/12/comments",
                [[comment(1, author="grace"), comment(2, at="2026-11-19T00:00:00Z")]],
            ),
            route(r"/issues/\d+/events", [[labeled(name="needs info")]]),
        ]
        return self.answered(found)

    def test_an_item_with_no_answer_keeps_waiting(self):
        result = self.waiting()
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("DELETE", "labels"))
        self.assertTrue(
            result.summary.startswith("### ➖ Author answered: no answers yet\n"), result.summary
        )
        self.assertIn(
            "Checked each open issue and pull request carrying `status: needs info` for a comment "
            "from its author since the label went on. None has one, so each keeps waiting.",
            result.summary,
        )
        self.assertIn(
            "- **Checked:** 1 open item carrying `status: needs info`: 0 answered, 1 still waiting",
            result.summary,
        )
        self.assertNotIn("Not checked", result.summary)

    def test_items_left_waiting_each_say_why(self):
        result = self.waiting(item(13))
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("DELETE", "labels"))
        self.assertTrue(
            result.summary.startswith("### ⚠️ Author answered: 1 could not be dated\n"),
            result.summary,
        )
        self.assertIn(
            "No record shows when `status: needs info` went on "
            "[#13](https://github.com/owner/repo/issues/13) under that name, as after the label is "
            "renamed, so no answer could be dated and it was not checked for one: it keeps "
            "waiting, and Stale can still close it. Checked each other one for a comment from its "
            "author since the label went on, and found none.",
            result.summary,
        )
        self.assertIn(
            "- **Checked:** 1 of 2 open items carrying `status: needs info`: 0 answered, 1 still "
            "waiting\n- **Not checked:** 1, with no record of when `status: needs info` went on",
            result.summary,
        )
        self.assertIn("<details><summary>2 left waiting</summary>", result.summary)
        self.assertIn(
            "- [#12](https://github.com/owner/repo/issues/12) It crashes on start: waiting since "
            "2026-11-20, with no comment from its author since",
            result.summary,
        )
        self.assertIn(
            "- [#13](https://github.com/owner/repo/issues/13) It crashes on start: no record of "
            "when `status: needs info` went on, so an answer cannot be dated",
            result.summary,
        )
        self.assertIn("#12: no comment from its author since 2026-11-20T10:00:00Z", result.log)
        self.assertIn("#13: no record of when 'status: needs info' went on", result.log)

    def test_a_renamed_label_dates_no_item_so_none_is_checked(self):
        found = answered_routes([item(12), item(13)], events=[labeled(name="needs info")])
        result = self.answered(found)
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("GET", "/comments"), result.calls)
        self.assertTrue(
            result.summary.startswith("### ⚠️ Author answered: 2 could not be dated\n"),
            result.summary,
        )
        self.assertIn(
            "No record shows when `status: needs info` went on "
            "[#12](https://github.com/owner/repo/issues/12), "
            "[#13](https://github.com/owner/repo/issues/13) under that name, as after the label is "
            "renamed, so no answer could be dated and none of them was checked for one: each "
            "keeps waiting, and Stale can still close it.\n",
            result.summary,
        )
        self.assertIn(
            "- **Checked:** 0 of 2 open items carrying `status: needs info`: 0 answered, 0 still "
            "waiting\n- **Not checked:** 2,",
            result.summary,
        )

    def test_nothing_waiting_says_so(self):
        result = self.answered(answered_routes([]))
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ➖ Author answered: nothing waiting\n"), result.summary
        )
        self.assertIn(
            "No open issue or pull request carries `status: needs info`, so none waits on its "
            "author.",
            result.summary,
        )

    def test_issues_turned_off_stops_and_says_so(self):
        result = self.answered(answered_routes([item(12)]), has_issues=False)
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("GET", "repos/owner/repo/issues?"), result.calls)
        self.assertTrue(
            result.summary.startswith("### ➖ Author answered: issues turned off\n"),
            result.summary,
        )
        self.assertIn(
            "This repository has issues turned off, so nothing is handed back to triage. The job "
            "finds what waits on its author through issues, so a pull request waiting here stays "
            "as it is too.",
            result.summary,
        )
        self.assertIn("- **Waiting label:** `status: needs info`", result.summary)
        self.assertNotIn("- **Checked:**", result.summary)
        self.assertIn("This repository has issues turned off", result.log)

    def test_an_answer_without_an_id_shows_its_date_unlinked(self):
        result = self.answered(answered_routes([item(12)], comments=[{**comment(7), "id": None}]))
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("[@ada](https://github.com/ada) on 2026-12-01 | Took off", result.summary)

    def test_a_missing_triage_label_warns_and_names_the_fix(self):
        result = self.answered(answered_routes([item(12)], triage=False))
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("POST", "issues/12/labels"))
        self.assertIn(
            "::warning title=Author answered::The label 'status: needs triage'", result.log
        )
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Author answered: 1 item handed back, `status: needs triage` missing\n"
            ),
            result.summary,
        )
        self.assertIn(
            "`status: needs triage` does not exist here, so no answered issue got it: create the "
            "label, then add it to those issues.",
            result.summary,
        )
        self.assertIn(
            "- **Triage label:** `status: needs triage`, which does not exist here, so an answered "
            "issue takes none",
            result.summary,
        )
        self.assertIn(
            "Took off `status: needs info`; `status: needs triage` does not exist here, so none "
            "was put on |",
            result.summary,
        )

    def test_a_failed_triage_label_lookup_fails_rather_than_reading_as_missing(self):
        outage = route(
            r"/labels/status%3A%20needs%20triage$",
            status=1,
            stderr="gh: Server Error (HTTP 502)",
        )
        result = self.answered([outage, *answered_routes([item(12)], triage=False)])
        self.assertNotEqual(result.code, 0, result.log)
        self.assertFalse(result.called("GET", "issues?state=open"), result.calls)
        self.assertNotIn("does not exist here", result.log)
        self.assertTrue(
            result.summary.startswith("### ❌ Author answered: could not finish\n"), result.summary
        )
        self.assertIn(
            "The call `GET repos/owner/repo/labels/status%3A%20needs%20triage` failed: "
            "`gh: Server Error (HTTP 502)`",
            result.summary,
        )

    def test_no_triage_label_set_puts_none_on(self):
        result = self.answered(answered_routes([item(12)]), TRIAGE="")
        self.assertFalse(result.called("POST", "issues/12/labels"))
        self.assertTrue(result.summary.startswith("### ✅ Author answered: 1 item handed back"))
        self.assertIn(
            "- **Triage label:** none set, so an answered issue takes none", result.summary
        )

    def test_an_empty_waiting_label_fails_and_says_why(self):
        result = self.answered(answered_routes([item(12)]), WAITING="")
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(result.calls, [])
        self.assertTrue(
            result.summary.startswith("### ❌ Author answered: no waiting label\n"), result.summary
        )
        self.assertIn(
            "The `waiting-label` input is empty, so no item can be told apart as waiting on its "
            "author, and nothing was checked or changed. Leave the input out, or pass the label an "
            "item waiting on its author carries, `status: needs info` by default.",
            result.summary,
        )
        self.assertIn("- **Waiting label:** none set\n", result.summary)
        self.assertNotIn("- **Checked:**", result.summary)

    def test_a_failed_call_fails_the_job_and_keeps_what_was_done(self):
        found = [
            route(r"/issues\?state=open&labels=", [[item(12), item(13)]]),
            route(r"/labels/status%3A%20needs%20triage$", {}),
            route(r"/issues/12/events", [[labeled()]]),
            route(r"/issues/12/comments", [[comment(7)]]),
            route(r"/issues/13/events", status=1, stderr="gh: Server Error (HTTP 502)"),
            route(r"/issues/\d+/labels/", method="DELETE"),
            route(r"/issues/\d+/labels$", [], method="POST"),
        ]
        result = self.answered(found)
        self.assertEqual(result.code, 1)
        self.assertTrue(
            result.summary.startswith("### ❌ Author answered: could not finish\n"), result.summary
        )
        self.assertIn(
            "The call `GET repos/owner/repo/issues/13/events?per_page=100` failed: "
            "`gh: Server Error (HTTP 502)`",
            result.summary,
        )
        self.assertIn(
            "- **Checked:** 1 of 2 open items carrying `status: needs info`: 1 answered, 0 still "
            "waiting",
            result.summary,
        )
        self.assertIn("| [#12](https://github.com/owner/repo/issues/12) ", result.summary)
        self.assertIn(
            "gh api GET repos/owner/repo/issues/13/events?per_page=100 failed", result.log
        )

    def test_a_call_that_fails_after_a_change_still_lists_it(self):
        failed = route(
            r"/issues/13/labels/status%3A%20needs%20info$",
            method="DELETE",
            status=1,
            stderr="gh: Server Error (HTTP 500)",
        )
        found = item(13, labels=("status: needs info", "status: stale"))
        result = self.answered([failed, *answered_routes([found])])
        self.assertEqual(result.code, 1)
        self.assertTrue(result.called("DELETE", "issues/13/labels/status%3A%20stale"))
        self.assertTrue(
            result.summary.startswith("### ❌ Author answered: could not finish\n"), result.summary
        )
        self.assertIn(
            "The call `DELETE repos/owner/repo/issues/13/labels/status%3A%20needs%20info` failed: "
            "`gh: Server Error (HTTP 500)`",
            result.summary,
        )
        self.assertIn(
            "- **Checked:** 1 open item carrying `status: needs info`: 1 answered, 0 still waiting",
            result.summary,
        )
        self.assertIn(
            "| [#13](https://github.com/owner/repo/issues/13) It crashes on start | 2026-11-20 | "
            "[@ada](https://github.com/ada) on "
            "[2026-12-01](https://github.com/owner/repo/issues/13#issuecomment-7) | "
            "Took off `status: stale`; put on `status: needs triage`; stopped at the failed call |",
            result.summary,
        )
        self.assertIn("#13: took off 'status: stale'.\n", result.log)

    def test_a_second_run_finishes_what_a_failed_call_left_half_done(self):
        # The labels the issue holds carry over from the first run to the second, and the list
        # gives it only while it carries the waiting label, as GitHub's does.
        waiting, stale, triage = "status: needs info", "status: stale", "status: needs triage"

        def once(labels, *failed):
            held = [item(12, labels=labels)] if waiting in labels else []
            result = self.answered([*failed, *answered_routes(held)])
            labels = list(labels)
            # The step stops at a failed call, so every change before the last call went through.
            for args in result.calls[:-1] if failed else result.calls:
                if "POST" in args:
                    labels.append(args[-1].removeprefix("labels[]="))
                elif "DELETE" in args:
                    labels.remove(urllib.parse.unquote(args[-1].rsplit("/", 1)[1]))
            return result, labels

        for method, path in (
            ("POST", r"/issues/12/labels$"),
            ("DELETE", r"/labels/status%3A%20stale$"),
            ("DELETE", r"/labels/status%3A%20needs%20info$"),
        ):
            with self.subTest(method=method, path=path):
                outage = route(path, method=method, status=1, stderr="gh: Bad Gateway (HTTP 502)")
                first, labels = once(["bug", waiting, stale], outage)
                self.assertEqual(first.code, 1, first.log)
                self.assertIn("(HTTP 502)", first.summary)
                second, labels = once(labels)
                self.assertEqual(second.code, 0, second.log)
                self.assertEqual(sorted(labels), ["bug", triage])

    def test_a_label_gone_already_is_no_failure_and_is_said(self):
        # A person took the label off #12 after the run listed it, so GitHub answers 404.
        gone = route(
            r"/issues/12/labels/status%3A%20needs%20info$",
            method="DELETE",
            status=1,
            stderr="gh: Not Found (HTTP 404)",
        )
        found = item(12, labels=("status: needs info", "status: stale"))
        result = self.answered([gone, *answered_routes([found, item(13)])])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("DELETE", "issues/12/labels/status%3A%20stale"))
        self.assertTrue(result.called("POST", "issues/12/labels"))
        self.assertTrue(result.called("DELETE", "issues/13/labels/status%3A%20needs%20info"))
        self.assertTrue(
            result.summary.startswith("### ✅ Author answered: 2 items handed back to triage\n"),
            result.summary,
        )
        self.assertIn(
            "| Took off `status: stale`; put on `status: needs triage`; `status: needs info` was "
            "gone already |",
            result.summary,
        )
        self.assertIn("#12: 'status: needs info' was gone already.\n", result.log)

    def test_an_unexpected_error_still_leaves_a_summary(self):
        found = [route(r"/issues\?state=open&labels=", [[{"number": 12}]])]
        result = self.answered(found)
        self.assertEqual(result.code, 1)
        self.assertIn("### ❌ Author answered: could not finish", result.summary)
        self.assertIn("The step stopped on an error: `KeyError: 'user'`", result.summary)
        self.assertIn("Traceback", result.log)

    def test_a_long_list_is_cut_and_the_log_lists_every_item(self):
        items = [item(n, pull=True) for n in range(1, 52)]
        result = self.answered(answered_routes(items))
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("#### Handed back (51)", result.summary)
        self.assertEqual(result.summary.count("\n| [#"), 50)
        self.assertIn("…and 1 more, listed in the log.", result.summary)
        self.assertIn("#51: its author answered, so it is back with triage.", result.log)

    def test_hostile_titles_logins_and_labels_come_out_escaped(self):
        found = item(12, title=HOSTILE, author=HOSTILE, labels=(HOSTILE,))
        routes = answered_routes(
            [found, item(13, title=HOSTILE, labels=(HOSTILE,))],
            events=[labeled(name=HOSTILE)],
            comments=[comment(7, author=HOSTILE)],
        )
        result = self.answered(routes, WAITING=HOSTILE)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(f"- **Waiting label:** {SHOWN}, taken off", result.summary)
        self.assertIn(
            f"| [#12](https://github.com/owner/repo/issues/12) {WORDS} | 2026-11-20 | "
            f"{IN_CELL} on ",
            result.summary,
        )
        self.assertIn(f"| Took off {IN_CELL}; put on `status: needs triage` |", result.summary)
        self.assertIn(
            f"- [#13](https://github.com/owner/repo/issues/13) {WORDS}: waiting since",
            result.summary,
        )
        self.assertTrue(only_as_code(result.summary), result.summary)


STALE = {
    "REPOSITORY": "owner/repo",
    "SERVER": "https://github.com",
    "OUTCOME": "success",
    "WAITING": "status: needs info",
    "STALE": "status: stale",
    "EXEMPT": "pinned,status: blocked,status: on hold,priority: critical,priority: high",
    "DAYS_BEFORE_STALE": "30",
    "DAYS_BEFORE_CLOSE": "14",
    "OPERATIONS": "100",
}


def listing(kind, items):
    """What the step's environment holds for one of actions/stale's lists: its numbers and its
    titles, each as toJSON writes it, indented over several lines."""
    return {
        f"{kind}_NUMBERS": json.dumps([n for n, _ in items], indent=2),
        f"{kind}_TITLES": json.dumps([t for _, t in items], indent=2),
    }


@needs_yq
class Stale(unittest.TestCase):
    """The step after actions/stale, fed what its outputs hold, since the action itself needs
    GitHub to run."""

    def setUp(self):
        self.script, self.env = step(WORKFLOW, "stale", "Summarize what went stale and closed")

    def stale(self, staled=(), closed=(), **env):
        lists = {**listing("STALED", staled), **listing("CLOSED", closed)}
        return run(self.script, {**STALE, **lists, **env})

    def test_the_step_reads_only_numbers_and_titles_from_the_outputs(self):
        self.assertIn("python3 -I - <<'PY'", self.script)
        for kind, output in (("STALED", "staled-issues-prs"), ("CLOSED", "closed-issues-prs")):
            for field in ("number", "title"):
                with self.subTest(kind=kind, field=field):
                    listed = f"fromJSON(steps.stale.outputs.{output} || '[]').*.{field}"
                    self.assertEqual(
                        self.env[f"{kind}_{field.upper()}S"], f"${{{{ toJSON({listed}) }}}}"
                    )

    def test_marked_and_closed_items_are_listed_with_the_thresholds(self):
        result = self.stale(
            staled=[(12, "Add dark mode"), (13, "Fix the build")], closed=[(9, "Old")]
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ✅ Stale: 2 marked stale, 1 closed\n"), result.summary
        )
        self.assertIn(
            "actions/stale warned the quiet items carrying `status: needs info` and closed those "
            "still quiet after the warning.",
            result.summary,
        )
        self.assertIn(
            "- **Waiting label:** `status: needs info`: only an item carrying it can go stale",
            result.summary,
        )
        self.assertIn(
            "- **Stale after:** 30 days without activity, marked `status: stale` with a comment",
            result.summary,
        )
        self.assertIn(
            "- **Closed after:** 14 more days without activity; an issue closes as not planned",
            result.summary,
        )
        self.assertIn(
            "- **Exempt labels:** `pinned`, `status: blocked`, `status: on hold`, "
            "`priority: critical`, `priority: high`",
            result.summary,
        )
        self.assertIn(
            "- **Operations per run:** at most 100 API operations; on reaching that, actions/stale "
            "stops and warns `No more operations left`, and the next run starts again from the "
            "newest item\n",
            result.summary,
        )
        self.assertIn(
            "#### Marked stale (2)\n\n"
            "- [#12](https://github.com/owner/repo/issues/12) Add dark mode\n"
            "- [#13](https://github.com/owner/repo/issues/13) Fix the build\n",
            result.summary,
        )
        self.assertIn(
            "#### Closed (1)\n\n- [#9](https://github.com/owner/repo/issues/9) Old\n",
            result.summary,
        )

    def test_a_run_that_only_marks_or_only_closes_lists_what_it_did(self):
        for lists, outcome, heading, absent in (
            ({"staled": [(12, "A")]}, "1 marked stale, 0 closed", "Marked stale (1)", "Closed ("),
            ({"closed": [(9, "B")]}, "0 marked stale, 1 closed", "Closed (1)", "Marked stale ("),
        ):
            with self.subTest(outcome):
                result = self.stale(**lists)
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(
                    result.summary.startswith(f"### ✅ Stale: {outcome}\n"), result.summary
                )
                self.assertIn(f"#### {heading}\n", result.summary)
                self.assertNotIn(f"#### {absent}", result.summary)

    def test_minus_one_days_reads_as_never(self):
        result = self.stale(DAYS_BEFORE_STALE="-1", DAYS_BEFORE_CLOSE="-1")
        self.assertIn(
            "- **Stale after:** never: actions/stale marks no item stale itself\n"
            "- **Closed after:** never: a stale item stays open\n",
            result.summary,
        )
        result = self.stale(DAYS_BEFORE_CLOSE="-1")
        self.assertIn("- **Stale after:** 30 days without activity", result.summary)
        self.assertIn("- **Closed after:** never: a stale item stays open\n", result.summary)

    def test_nothing_stale_says_so(self):
        result = self.stale(EXEMPT="")
        self.assertTrue(result.summary.startswith("### ➖ Stale: nothing stale\n"), result.summary)
        self.assertIn(
            "actions/stale found no item carrying `status: needs info` quiet long enough to mark "
            "stale or close, among those it checked.",
            result.summary,
        )
        self.assertIn("- **Exempt labels:** none", result.summary)
        self.assertNotIn("####", result.summary)

    def test_a_failed_action_shows_as_could_not_finish(self):
        # A failed action sets no outputs, so each list reads as empty.
        result = self.stale(OUTCOME="failure")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ❌ Stale: could not finish\n"), result.summary
        )
        self.assertIn(
            "actions/stale stopped on an error before it reported what it marked or closed.",
            result.summary,
        )
        self.assertIn("- **Stale after:** 30 days", result.summary)

    def test_a_skipped_action_shows_as_not_run(self):
        result = self.stale(OUTCOME="skipped")
        self.assertTrue(result.summary.startswith("### ➖ Stale: not run\n"), result.summary)
        self.assertIn(
            "actions/stale did not run, so nothing was marked stale or closed.", result.summary
        )

    def test_an_empty_waiting_label_says_the_job_stopped_before_the_action(self):
        # The check before the action failed on the empty label, so the action was skipped.
        result = self.stale(OUTCOME="skipped", WAITING="")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ❌ Stale: no waiting label\n"), result.summary
        )
        self.assertIn(
            "The `waiting-label` input is empty, and actions/stale reads an empty `only-labels` as "
            "no filter, so it would warn about and close every quiet item. The job stopped before "
            "the action ran, so nothing was marked stale or closed.",
            result.summary,
        )
        self.assertIn("- **Waiting label:** none set\n", result.summary)

    def test_a_long_list_is_cut_and_the_log_lists_every_item(self):
        result = self.stale(staled=[(n, f"Item {n}") for n in range(1, 56)])
        self.assertIn("#### Marked stale (55)", result.summary)
        self.assertEqual(result.summary.count("\n- [#"), 50)
        self.assertIn("…and 5 more, listed in the log.", result.summary)
        self.assertIn("#51, #52, #53, #54, #55", result.log)

    def test_hostile_titles_and_labels_come_out_escaped(self):
        result = self.stale(staled=[(12, HOSTILE)], WAITING=HOSTILE, EXEMPT=f"pinned,{HOSTILE}")
        self.assertIn(f"- [#12](https://github.com/owner/repo/issues/12) {WORDS}", result.summary)
        self.assertIn(f"- **Exempt labels:** `pinned`, {SHOWN}", result.summary)
        self.assertTrue(only_as_code(result.summary), result.summary)


TEMPLATE = "## 📝 Summary\n\n<!-- What and why. -->\n\n## ✅ Validation\n\n<!-- How. -->\n"
LONG_AGO = "2026-01-01T00:00:00Z"
MARKER = "<!-- Laid out by Daily Upkeep's Bot pull requests job at {}. -->"


def sha(number):
    return (f"{number:02x}" * 32)[:64]


def pull(number, login="dependabot[bot]", kind="Bot", body="Bumps a from 1.0.0 to 1.1.0.", **extra):
    """An open pull request as the pulls list returns it, opened long ago."""
    return {
        "number": number,
        "title": f"build(deps): bump a from 1.0.0 to 1.{number}.0",
        "body": body,
        "user": {"login": login, "type": kind},
        "head": {"sha": sha(number)},
        "base": {"ref": "Development"},
        "created_at": LONG_AGO,
        **extra,
    }


def head_commit(number, at=LONG_AGO):
    """A pull request's head commit as its commits list gives it, committed at AT."""
    return {
        "sha": sha(number),
        "commit": {"message": "build(deps): bump a", "committer": {"date": at}},
    }


def bot_routes(pulls, no_checks=(), template=True, has_pull_requests=True, patch=None):
    """The answers for these open pull requests; those in no_checks have no check run yet, and a
    head commit made long ago."""
    found = [route(r"^repos/owner/repo$", {"has_pull_requests": has_pull_requests})]
    if template:
        found.append(
            route(r"^repos/owner/repo/contents/\.github/pull_request_template\.md$", TEMPLATE)
        )
    found.append(route(r"/pulls\?state=open", [list(pulls)]))
    for number in no_checks:
        found.append(route(rf"/commits/{sha(number)}/check-runs", [{"check_runs": []}]))
        found.append(route(rf"/pulls/{number}/commits", [[head_commit(number)]]))
    found += [
        route(
            r"/check-runs",
            [{"check_runs": [{"id": 1, "name": "lint", "app": {"slug": "github-actions"}}]}],
        ),
        route(r"/pulls/\d+/commits", [[{"commit": {"message": "build(deps): bump a"}}]]),
        route(r"/pulls/\d+/files", [[{"filename": "package.json"}]]),
        patch or route(r"/pulls/\d+$", {}, method="PATCH"),
    ]
    return found


BOT_PULLS = {
    "REPOSITORY": "owner/repo",
    "SERVER": "https://github.com",
    "OWNER": "owner",
    "BOTS": "",
    "CHECK_RUN_ID": "99",
}


@needs_yq
class BotPullRequests(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(WORKFLOW, "bot-pull-requests", "Lay out bot pull requests")

    def lay_out(self, found, **env):
        return run(self.script, {**BOT_PULLS, **env}, found)

    def test_each_bot_pull_request_shows_what_the_run_did(self):
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        pulls = [
            pull(5),
            pull(6, login="renovate[bot]", body=MARKER.format(sha(6))),
            pull(7, login="some-bot[bot]", body="## 📝 Summary\n\nIt.\n\n## ✅ Validation\n\nCI."),
            pull(8, created_at=now),
            pull(9, login="ada", kind="User"),
            pull(10, body=MARKER.format(sha(1)) + "\n\nOld layout."),
        ]
        result = self.lay_out(bot_routes(pulls, no_checks=(8,)))
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("PATCH", "pulls/5"))
        self.assertTrue(result.called("PATCH", "pulls/10"))
        self.assertTrue(
            result.summary.startswith("### ✅ Bot pull requests: 2 laid out in the template\n"),
            result.summary,
        )
        self.assertIn("- **Bots:** every account GitHub marks as a bot", result.summary)
        self.assertIn(
            "- **Template:** `.github/pull_request_template.md`, this repository's own",
            result.summary,
        )
        self.assertIn(
            "- **Open pull requests:** 6, 5 of them by bots: 2 laid out, 2 left alone, 1 waiting "
            "for checks",
            result.summary,
        )
        self.assertIn("#### Pull requests (5)", result.summary)
        app = "[dependabot\\[bot\\]](https://github.com/apps/dependabot)"
        title = "build\\(deps\\): bump a from 1\\.0\\.0 to 1\\.{}\\.0"
        rows = [
            f"| [#5](https://github.com/owner/repo/pull/5) {title.format(5)} | {app} | "
            "Laid out in the template |",
            f"| [#6](https://github.com/owner/repo/pull/6) {title.format(6)} | "
            "[renovate\\[bot\\]](https://github.com/apps/renovate) | Left alone: laid out already "
            "at its latest commit, `060606060606` |",
            f"| [#7](https://github.com/owner/repo/pull/7) {title.format(7)} | "
            "[some-bot\\[bot\\]](https://github.com/apps/some-bot) | Left alone: its bot filled in "
            "the template itself |",
            f"| [#8](https://github.com/owner/repo/pull/8) {title.format(8)} | {app} | Waiting: no "
            "check has started, and it opened or got its head commit under an hour ago, so it "
            "waits for a later run |",
            f"| [#10](https://github.com/owner/repo/pull/10) {title.format(10)} | {app} | "
            "Laid out again, since its head commit changed |",
        ]
        for row in rows:
            self.assertIn(row, result.summary)
        self.assertNotIn("[#9]", result.summary)

    def test_a_new_commit_on_an_old_pull_request_waits_an_hour_for_its_checks(self):
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        found = bot_routes([pull(5)], no_checks=(5,))
        found.insert(1, route(r"/pulls/5/commits", [[head_commit(4), head_commit(5, at=now)]]))
        result = self.lay_out(found)
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("PATCH", "pulls/5"), result.calls)
        self.assertIn("got its head commit under an hour ago, so it waits", result.summary)

    def test_a_head_commit_past_the_list_is_read_on_its_own(self):
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        found = bot_routes([pull(5)], no_checks=(5,))
        found.insert(1, route(r"/pulls/5/commits", [[head_commit(4)]]))
        found.insert(1, route(rf"^repos/owner/repo/commits/{sha(5)}$", head_commit(5, at=now)))
        result = self.lay_out(found)
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("PATCH", "pulls/5"), result.calls)
        self.assertIn("got its head commit under an hour ago, so it waits", result.summary)

    def test_pull_requests_turned_off_says_so(self):
        result = self.lay_out(bot_routes([], has_pull_requests=False))
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ➖ Bot pull requests: pull requests turned off\n"),
            result.summary,
        )

    def test_no_template_says_where_it_looked(self):
        result = self.lay_out(bot_routes([pull(5)], template=False))
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("::notice title=Bot pull requests::", result.log)
        self.assertTrue(
            result.summary.startswith("### ➖ Bot pull requests: no template\n"), result.summary
        )
        self.assertIn(
            "Neither this repository nor `owner/.github` has a pull request template in .github/, "
            "the root or docs/, so nothing is laid out.",
            result.summary,
        )

    def test_the_owners_template_is_named_as_the_default(self):
        found = bot_routes([], template=False)
        found.insert(1, route(r"^repos/owner/\.github/contents/\.github/pull_request_", TEMPLATE))
        result = self.lay_out(found)
        self.assertIn(
            "- **Template:** `.github/pull_request_template.md`, the owner's default, from "
            "`owner/.github`",
            result.summary,
        )

    def test_a_failed_template_read_fails_rather_than_reading_as_no_template(self):
        found = bot_routes([pull(5)], template=False)
        outage = route(
            r"^repos/owner/repo/contents/\.github/pull_request_template\.md$",
            status=1,
            stderr="gh: Forbidden (HTTP 403)",
        )
        found.insert(1, outage)
        found.insert(2, route(r"^repos/owner/\.github/contents/\.github/pull_request_", TEMPLATE))
        result = self.lay_out(found)
        self.assertNotEqual(result.code, 0, result.log)
        self.assertFalse(result.called("GET", "contents/.github/PULL_REQUEST_TEMPLATE.md"))
        self.assertFalse(result.called("GET", "repos/owner/.github/"), result.calls)
        self.assertFalse(result.called("PATCH", "pulls"), result.calls)
        self.assertNotIn("::notice", result.log)
        self.assertTrue(
            result.summary.startswith("### ❌ Bot pull requests: could not finish\n"),
            result.summary,
        )
        self.assertIn(
            "The call `GET repos/owner/repo/contents/.github/pull_request_template.md` failed: "
            "`gh: Forbidden (HTTP 403)`",
            result.summary,
        )

    def test_no_bot_pull_requests_says_so(self):
        result = self.lay_out(bot_routes([pull(9, login="ada", kind="User")]))
        self.assertTrue(
            result.summary.startswith("### ➖ Bot pull requests: no bot pull requests\n"),
            result.summary,
        )
        self.assertIn(
            "No open pull request was opened by a bot, so there is nothing to lay out.",
            result.summary,
        )
        self.assertIn("- **Open pull requests:** 1, 0 of them by bots", result.summary)
        self.assertNotIn("####", result.summary)

    def test_nothing_to_lay_out_lists_each_one_and_why(self):
        result = self.lay_out(bot_routes([pull(6, body=MARKER.format(sha(6)))]))
        self.assertFalse(result.called("PATCH", "pulls"))
        self.assertTrue(
            result.summary.startswith("### ➖ Bot pull requests: nothing to lay out\n"),
            result.summary,
        )
        self.assertIn("Left alone: laid out already at its latest commit", result.summary)
        self.assertIn("#6: laid out already at", result.log)

    def test_the_listed_bots_come_from_the_bot_authors_input(self):
        _, env = step(WORKFLOW, "bot-pull-requests", "Lay out bot pull requests")
        self.assertEqual(env["BOTS"], "${{ inputs.bot-authors }}")

    def test_only_the_listed_bots_are_looked_at(self):
        pulls = [pull(5), pull(6, login="renovate[bot]")]
        result = self.lay_out(bot_routes(pulls), BOTS="dependabot[bot]")
        self.assertFalse(result.called("PATCH", "pulls/6"))
        self.assertIn("- **Bots:** `dependabot[bot]`", result.summary)
        self.assertIn(
            "- **Open pull requests:** 2, 1 of them by the listed bots: 1 laid out", result.summary
        )

    def test_a_refused_description_warns_and_the_rest_are_laid_out(self):
        refusal = (
            "gh: Validation Failed (HTTP 422)\nbody is too long (maximum is 65536 characters)\n"
        )
        refused = route(r"/pulls/5$", method="PATCH", status=1, stderr=refusal)
        pulls = [pull(6, body=MARKER.format(sha(6))), pull(5), pull(7)]
        result = self.lay_out([refused, *bot_routes(pulls)])
        self.assertEqual(result.code, 1, result.log)
        self.assertTrue(result.called("PATCH", "pulls/7"))
        self.assertIn("::warning title=Bot pull requests::#5 was not laid out: ", result.log)
        self.assertTrue(
            result.summary.startswith("### ❌ Bot pull requests: failed, 1 refused, 1 laid out\n"),
            result.summary,
        )
        self.assertIn(
            "GitHub refused the description the run wrote for "
            "[#5](https://github.com/owner/repo/pull/5), so it keeps the one it had. The run went "
            "on to the rest, then failed, and the next run tries again. Each row says why GitHub "
            "refused it, or what the run did with it.",
            result.summary,
        )
        self.assertIn(
            "- **Open pull requests:** 3, 3 of them by bots: 1 left alone, 1 refused, 1 laid out",
            result.summary,
        )
        self.assertIn(
            "| Not laid out: GitHub refused the description: `gh: Validation Failed (HTTP 422) "
            "body is too long (maximum is 65536 characters)` |",
            result.summary,
        )
        app = "[dependabot\\[bot\\]](https://github.com/apps/dependabot)"
        title = "build\\(deps\\): bump a from 1\\.0\\.0 to 1\\.7\\.0"
        self.assertIn(
            f"| [#7](https://github.com/owner/repo/pull/7) {title} | {app} | Laid out in the "
            "template |",
            result.summary,
        )

    def test_every_description_refused_fails_the_job_and_names_each(self):
        denied = "gh: Resource not accessible by integration (HTTP 403)\n"
        refused = route(r"/pulls/\d+$", method="PATCH", status=1, stderr=denied)
        result = self.lay_out([refused, *bot_routes([pull(5), pull(6)])])
        self.assertEqual(result.code, 1, result.log)
        self.assertTrue(
            result.summary.startswith("### ❌ Bot pull requests: failed, 2 refused\n"),
            result.summary,
        )
        self.assertIn(
            "GitHub refused the description the run wrote for "
            "[#5](https://github.com/owner/repo/pull/5), "
            "[#6](https://github.com/owner/repo/pull/6), so each keeps the one it had.",
            result.summary,
        )
        self.assertEqual(
            result.summary.count("| Not laid out: GitHub refused the description: "), 2
        )

    def test_a_template_with_no_sections_leaves_each_alone_and_says_why(self):
        for case, text in (
            ("### sections", "### 📝 Summary\n\n### ✅ Validation\n"),
            ("empty", ""),
        ):
            with self.subTest(case):
                found = bot_routes([pull(5)], template=False)
                found.insert(1, route(r"/contents/\.github/pull_request_template\.md$", text))
                result = self.lay_out(found)
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("PATCH", "pulls"))
                self.assertTrue(
                    result.summary.startswith("### ➖ Bot pull requests: nothing to lay out\n"),
                    result.summary,
                )
                self.assertIn(
                    "| Left alone: the template has no `## ` sections to lay out |", result.summary
                )
                self.assertNotIn("filled in the template itself", result.summary)

    def test_a_failed_call_fails_the_job_and_keeps_what_was_done(self):
        failed = route(r"/pulls/7/files", status=1, stderr="gh: Server Error (HTTP 502)")
        pulls = [pull(6, body=MARKER.format(sha(6))), pull(5), pull(7), pull(8)]
        result = self.lay_out([failed, *bot_routes(pulls)])
        self.assertEqual(result.code, 1)
        self.assertTrue(
            result.summary.startswith("### ❌ Bot pull requests: could not finish\n"),
            result.summary,
        )
        self.assertIn(
            "The call `GET repos/owner/repo/pulls/7/files?per_page=100` failed: "
            "`gh: Server Error (HTTP 502)`",
            result.summary,
        )
        self.assertIn(
            "- **Open pull requests:** 4, 3 read before it stopped, 3 of them by bots: "
            "1 left alone, 1 laid out",
            result.summary,
        )
        self.assertIn("| [#5](https://github.com/owner/repo/pull/5) ", result.summary)
        self.assertNotIn("[#7]", result.summary)
        self.assertIn("gh api GET repos/owner/repo/pulls/7/files?per_page=100 failed", result.log)

    def test_text_a_person_wrote_around_the_layout_is_kept_and_said(self):
        body = "A note from a person.\n\n" + MARKER.format(sha(1)) + "\n\nAn earlier layout."
        result = self.lay_out(bot_routes([pull(5, body=body)]))
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "| Laid out again, since its head commit changed, keeping the text a person wrote "
            "above or below it |",
            result.summary,
        )

    def test_a_layout_with_no_validation_list_is_laid_out_again_and_says_why(self):
        bullets = "- This check runs against it."
        table = "| Check | Result | Ran on |\n| :--- | :--- | :--- |\n| `lint` | Pending | Head |"
        for evidence in (bullets, table):
            with self.subTest(evidence=evidence):
                section = f"\n\n## ✅ Validation\n\n{evidence}\n\nNot verified: it.\n"
                result = self.lay_out(bot_routes([pull(5, body=MARKER.format(sha(5)) + section)]))
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(result.called("PATCH", "pulls/5"), result.calls)
                self.assertIn(
                    "| Laid out again, since its Validation section was not a list |",
                    result.summary,
                )

    def test_notes_that_cannot_be_found_leave_it_for_a_person(self):
        # A layout whose fold has neither the comment that opens the notes nor its summary.
        fold = "\n\n<details>\n<summary>Notes</summary>\n\nBumps a.\n\n</details>\n"
        result = self.lay_out(bot_routes([pull(5, body=MARKER.format(sha(1)) + fold), pull(6)]))
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("PATCH", "pulls/5"), result.calls)
        self.assertTrue(result.called("PATCH", "pulls/6"), result.calls)
        heading = "### ⚠️ Bot pull requests: notes not found in 1, 1 laid out\n"
        self.assertTrue(result.summary.startswith(heading), result.summary)
        self.assertIn(
            "The run could not find the bot's notes in "
            "[#5](https://github.com/owner/repo/pull/5), since the fold that holds them has "
            "neither the comment that opens them nor the summary the layout gave it. It keeps the "
            "description it had, rather than lose the notes.",
            result.summary,
        )
        self.assertIn(
            "| Left alone: the bot's notes cannot be found, since its fold holds neither the "
            "comment that opens them nor the summary `Dependabot's notes` |",
            result.summary,
        )

    def test_notes_cut_to_fit_are_said(self):
        lines = "\n".join(f"- Change {i:03}: " + "x" * 60 for i in range(870))
        result = self.lay_out(bot_routes([pull(5, body=f"Bumps a.\n\n{lines}")]))
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "| Laid out in the template, with its bot's notes cut at a line to fit GitHub's limit "
            "on a description |",
            result.summary,
        )

    def test_a_long_list_is_cut_and_the_log_lists_every_pull_request(self):
        pulls = [pull(n, body=MARKER.format(sha(n))) for n in range(1, 52)]
        result = self.lay_out(bot_routes(pulls))
        self.assertIn("#### Pull requests (51)", result.summary)
        self.assertEqual(result.summary.count("\n| [#"), 50)
        self.assertIn("…and 1 more, listed in the log.", result.summary)
        self.assertIn("#51: laid out already at", result.log)

    def test_hostile_titles_and_logins_come_out_escaped(self):
        hostile = pull(5, login=HOSTILE, kind="User", title=HOSTILE, body=MARKER.format(sha(5)))
        result = self.lay_out(bot_routes([hostile]), BOTS=HOSTILE)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(f"- **Bots:** {SHOWN}", result.summary)
        self.assertIn(
            f"| [#5](https://github.com/owner/repo/pull/5) {WORDS} | {IN_CELL} | Left alone",
            result.summary,
        )
        self.assertTrue(only_as_code(result.summary), result.summary)


if __name__ == "__main__":
    unittest.main()
