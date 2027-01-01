"""Pull Request Triage's Type label job, run as the workflow runs its step with a fake gh."""

import unittest
import urllib.parse

from fake_gh import HOSTILE, needs_yq, route, run, step

WORKFLOW = "pull-request-triage.yml"
PULL = "[#7](https://github.com/owner/repo/pull/7)"
BAD_GATEWAY = "gh: Server Error (HTTP 502)"
ENV = {
    "REPOSITORY": "owner/repo",
    "EVENT": "pull_request",
    "NUMBER": "7",
    "TITLE": "fix(x): 🐛 a",
    "OLD_TITLE": "",
    "AUTHOR": "ada",
    "MERGED_AT": "",
    "HEAD_REF": "fix/x",
    "HEAD_REPOSITORY": "owner/repo",
    "BASE_REF": "Development",
    "READ_ONLY": "false",
    "TYPE_LABELS": "feat=type: feature\nfix=type: bug\nperf=type: performance\n"
    "security=type: security",
    "INHERITED": "type: accessibility, area:",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
    "PRERELEASE_BRANCH": "Preview",
    "PRERELEASE_LABEL": "type: pre-release",
    "PROMOTION_LABEL": "type: release",
}


# Every label is in the repository, and each may be added and removed.
LABELS = [
    route(r"^repos/owner/repo/labels/", {}),
    route(r"/issues/\d+/labels/", method="DELETE"),
    route(r"/issues/\d+/labels$", method="POST"),
]


def issue(*labels, kind=None, repository="owner/repo"):
    """One issue the pull request closes, as the query answers it."""
    return {
        "repository": {"nameWithOwner": repository},
        "issueType": {"name": kind} if kind else None,
        "labels": {"nodes": [{"name": name} for name in labels]},
    }


def closing(*issues):
    """The answer to the query for the issues a pull request closes."""
    return {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": issues}}}}}


@needs_yq
class Job(unittest.TestCase):
    """What the tests of each event share: the job's step, and what it changed."""

    def setUp(self):
        self.script, self.env = step(
            WORKFLOW, "pr-type", "Label by the title, the issues closed and the alerts fixed"
        )

    def label(self, current=(), *routes, issues=(), **env):
        """Runs the step for pull request 7, carrying these labels and closing these issues, with
        every label in the repository. An earlier route wins."""
        return run(
            self.script,
            {**ENV, **env},
            [
                *routes,
                route(r"/issues/7/labels\?per_page=100$", [{"name": name} for name in current]),
                route(r"^graphql$", closing(*issues), method="POST"),
                *LABELS,
            ],
        )

    def changed(self, result):
        """The labels the step added and removed."""
        self.assertEqual(result.code, 0, result.log)
        added, removed = set(), set()
        for call in result.calls:
            path = next((a for a in call if a.startswith("repos/")), "")
            if "POST" in call:
                added |= {a.removeprefix("labels[]=") for a in call if a.startswith("labels[]=")}
            elif "DELETE" in call:
                removed.add(urllib.parse.unquote(path.rsplit("/", 1)[1]))
        return added, removed


class TypeLabel(Job):
    """The job on a pull request's own event."""

    def test_the_title_s_type_gives_the_label(self):
        for title, label in (
            ("feat: ✨ a", "type: feature"),
            ("feat(api)!: ✨ a", "type: feature"),
            ("fix(x): 🐛 a", "type: bug"),
            ("security: 🔒 a", "type: security"),
        ):
            with self.subTest(title=title):
                self.assertEqual(self.changed(self.label(TITLE=title)), ({label}, set()))

    def test_a_type_with_no_label_adds_none(self):
        result = self.label(["type: bug"], TITLE="wip: 🚧 a")
        self.assertEqual(self.changed(result), (set(), {"type: bug"}))
        self.assertIn(
            "- **Type label:** none: `type-labels` pairs no label with `wip`", result.summary
        )

    def test_the_summary_gives_each_change_and_the_labels_left(self):
        result = self.label(["type: feature", "size: small"], issues=[issue("area: x")])
        self.assertEqual(self.changed(result), ({"area: x", "type: bug"}, {"type: feature"}))
        self.assertEqual(
            result.summary,
            f"### ✅ Type label: 3 changes\n\nLabeled {PULL} by its title, the issues it closes "
            "and, for Dependabot, the alerts it fixes.\n\n"
            f"- **Pull request:** {PULL}\n- **Title:** `fix(x): 🐛 a`\n"
            "- **Type label:** `type: bug`\n- **From closing issues:** `area: x`\n"
            "- **Labels now:** `area: x`, `size: small`, `type: bug`\n\n"
            "#### Changes (3)\n\n- Removed `type: feature`\n- Added `area: x`\n"
            "- Added `type: bug`\n",
        )

    def test_labels_already_right_are_left_as_they_are(self):
        result = self.label(["type: bug"])
        self.assertEqual(self.changed(result), (set(), set()))
        self.assertTrue(result.summary.startswith("### ✅ Type label: already right\n"))

    def test_a_label_an_issue_or_a_person_adds_stays_until_the_title_leaves_its_type(self):
        current = ["type: bug", "type: security", "type: performance"]
        env = {"INHERITED": "type: performance"}
        self.assertEqual(self.changed(self.label(current, **env)), (set(), set()))
        retitles = (("security: 🔒 a", "type: security"), ("perf: ⚡ a", "type: performance"))
        for old, label in retitles:
            with self.subTest(old=old):
                result = self.label(current, OLD_TITLE=old, **env)
                self.assertEqual(self.changed(result), (set(), {label}))

    def test_an_issue_gives_only_the_labels_named_and_its_type_counts_as_one(self):
        far = issue("area: far", repository="owner/other")
        for closed, inherited, taken in (
            ([issue("area: x", "priority: high")], "area:", {"area: x"}),
            ([issue(kind="Accessibility")], "type: accessibility", {"type: accessibility"}),
            ([issue(kind="Documentation")], "type: accessibility, area:", set()),
            ([far, issue("area: x", repository="Owner/Repo")], "area:", {"area: x"}),
        ):
            with self.subTest(closed=closed, inherited=inherited):
                result = self.label(["type: bug"], issues=closed, INHERITED=inherited)
                self.assertEqual(self.changed(result), (taken, set()))

    def test_with_no_label_to_take_the_issues_are_never_read(self):
        result = self.label(["type: bug"], INHERITED="")
        self.assertFalse(any("graphql" in call for call in result.calls))
        self.assertIn("none read: `inherited-labels` is empty", result.summary)

    def test_issues_that_cannot_be_read_are_a_warning(self):
        failing = route(r"^graphql$", method="POST", status=1, stderr="gh: 100% down (HTTP 502)")
        result = self.label([], failing)
        self.assertEqual(self.changed(result), ({"type: bug"}, set()))
        self.assertTrue(result.summary.startswith("### ⚠️ Type label: 1 change\n"))
        self.assertIn("- **From closing issues:** unknown: they could not be read", result.summary)
        self.assertIn(
            f"#### Warnings (1)\n\n- The issues {PULL} closes could not be read, so it takes no "
            "label from them. The error: `gh: 100% down (HTTP 502)`\n",
            result.summary,
        )
        # The runner turns %25 back into %.
        self.assertIn("The error: gh: 100%25 down (HTTP 502)\n", result.log)

    def test_a_promotion_or_a_back_merge_takes_one_label(self):
        for head, base, current, expected in (
            ("Experimental", "Development", (), ({"type: release"}, set())),
            ("Development", "Preview", (), ({"type: pre-release"}, set())),
            ("Preview", "Release", ("type: chore",), ({"type: release"}, set())),
            ("chore/back-merge-1-4-1", "Development", (), ({"type: release"}, set())),
            # One moved to another base swaps its label.
            (
                "Development",
                "Preview",
                ("type: release",),
                ({"type: pre-release"}, {"type: release"}),
            ),
        ):
            with self.subTest(head=head, base=base, current=current):
                result = self.label(current, HEAD_REF=head, BASE_REF=base)
                self.assertEqual(self.changed(result), expected)
        result = self.label([], HEAD_REF="Development", BASE_REF="Preview")
        self.assertIn(
            f"\n{PULL} is a promotion into `Preview`, from `Development`. The pull requests it "
            "carries are labeled already, so it takes only `type: pre-release`, which keeps it out "
            "of the release notes.\n",
            result.summary,
        )

    def test_a_promotion_takes_no_label_where_the_input_is_empty(self):
        result = self.label([], HEAD_REF="Preview", BASE_REF="Release", PROMOTION_LABEL="")
        self.assertEqual(self.changed(result), (set(), set()))
        self.assertIn("so it takes no label.\n", result.summary)

    def test_a_fork_s_branch_with_such_a_name_is_labeled_by_its_title(self):
        for head in ("Development", "chore/back-merge-1-4-1"):
            for fork, where in (("someone/repo", "`someone/repo`"), ("", "a deleted fork")):
                with self.subTest(head=head, fork=fork):
                    result = self.label(HEAD_REF=head, HEAD_REPOSITORY=fork, READ_ONLY="true")
                    self.assertEqual(self.changed(result), (set(), set()))
                    self.assertIn("- Add `type: bug`\n", result.summary)
                    self.assertEqual(f"but it is in {where}, not" in result.summary, head[0] == "D")

    def test_a_read_only_run_lists_what_it_would_change(self):
        result = self.label(["type: feature"], HEAD_REPOSITORY="someone/repo", READ_ONLY="true")
        self.assertEqual(self.changed(result), (set(), set()))
        self.assertTrue(
            result.summary.startswith("### ⚠️ Type label: labels left to the scheduled run\n")
        )
        self.assertIn(
            "#### Changes (2)\n\n- Add `type: bug`\n- Remove `type: feature`\n", result.summary
        )
        self.assertIn("so the scheduled run sets the labels: type: bug.\n", result.log)
        # A fork's pull request whose labels are right leaves nothing to do.
        result = self.label(["type: bug"], HEAD_REPOSITORY="someone/repo", READ_ONLY="true")
        self.assertTrue(result.summary.startswith("### ✅ Type label: already right\n"))

    def test_a_title_that_is_no_conventional_commit_changes_nothing(self):
        for title in ("Update things", "fix:no space", "Fix: 🐛 a", ""):
            with self.subTest(title=title):
                result = self.label(["type: bug"], TITLE=title)
                self.assertEqual(self.changed(result), (set(), set()))
                self.assertIn("title not a Conventional Commit\n", result.summary)

    def test_a_label_missing_here_is_not_created(self):
        # GitHub creates a label that a pull request is given and the repository lacks.
        lacks = route(r"/repo/labels/", status=1, stderr="gh: Not Found (HTTP 404)")
        result = self.label([], lacks)
        self.assertEqual(self.changed(result), (set(), set()))
        self.assertTrue(result.summary.startswith("### ⚠️ Type label: a label missing here\n"))
        self.assertIn("- `type: bug` does not exist here, so it was not added\n", result.summary)

    def test_a_label_another_run_removed_is_no_failure(self):
        gone = route(r"/labels/type", method="DELETE", status=1, stderr="gh: Gone (HTTP 404)")
        result = self.label(["type: feature"], gone)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("- `type: feature` was already gone\n- Added `type: bug`\n", result.summary)

    def test_a_failed_call_stops_the_job_and_names_itself(self):
        for path, method, call in (
            (r"/repo/labels/", "GET", "GET repos/owner/repo/labels/type%3A%20bug"),
            (r"/7/labels/", "DELETE", "DELETE repos/owner/repo/issues/7/labels/type%3A%20feature"),
            (r"/7/labels$", "POST", "POST repos/owner/repo/issues/7/labels"),
        ):
            with self.subTest(call=call):
                failing = route(path, method=method, status=1, stderr=BAD_GATEWAY)
                result = self.label(["type: feature"], failing)
                self.assertEqual(result.code, 1, result.log)
                shown = call.replace("%", "%25")
                self.assertIn(f"::The call {shown} failed: {BAD_GATEWAY}\n", result.log)
                self.assertEqual(
                    result.summary,
                    "### ❌ Type label: could not finish\n\n"
                    f"The call `{call}` failed: `{BAD_GATEWAY}`\n",
                )

    def test_a_line_with_a_comma_is_warned_about(self):
        pairs = "feat=type: feature, fix=type: bug\nfix=type: bug"
        result = self.label([], TYPE_LABELS=pairs)
        self.assertEqual(self.changed(result), ({"type: bug"}, set()))
        self.assertIn(
            "- The `type-labels` line `feat=type: feature, fix=type: bug` holds a comma, but each "
            "line is one pair. Write one pair a line.\n",
            result.summary,
        )

    def test_hostile_text_comes_out_as_code_and_runs_no_command(self):
        title = f"fix: {HOSTILE}"
        label = f"area: {HOSTILE}\n::warning title=Injected::y"
        result = self.label([label], TITLE=title, HEAD_REPOSITORY="a/b", READ_ONLY="true")
        self.assertIn(f"- **Title:** `` {title} ``\n", result.summary)
        self.assertNotIn("\n::", result.summary)
        self.assertNotIn("Injected", result.log)
        result = self.label([], issues=[issue(label)], HEAD_REPOSITORY="a/b", READ_ONLY="true")
        self.assertNotIn("\n::warning", result.log)

    def test_the_step_s_env_is_the_one_these_tests_run(self):
        self.assertEqual(set(self.env) - {"GH_TOKEN"}, set(ENV))

    def test_only_a_fork_s_run_is_read_only(self):
        # Dependabot's runs hold what the calling job grants, so its labels are set at once.
        self.assertEqual(
            self.env["READ_ONLY"],
            "${{ github.event.pull_request.head.repo.full_name != github.repository }}",
        )


BUMP = "chore(deps): 📦 bump lodash from 4.17.20 to 4.17.21"
METADATA = """Bumps {name}.

---
updated-dependencies:
- dependency-name: {name}
  dependency-version: {version}
  dependency-type: direct:production
...
"""


def alert(name="lodash", patched="4.17.21", **fields):
    """One Dependabot alert, open unless FIELDS says otherwise."""
    return {
        "state": "open",
        "dependency": {"package": {"name": name}},
        "security_vulnerability": {"first_patched_version": {"identifier": patched}},
        **fields,
    }


class DependabotFixes(Job):
    """A pull request from Dependabot that fixes an alert takes the security label."""

    def fixes(self, *alerts, commits=(), routes=(), **env):
        """Runs the step for Dependabot's pull request 7 with these alerts and commit messages."""
        listed = [[{"commit": {"message": message}} for message in commits]]
        return self.label(
            [],
            *routes,
            route(r"/pulls/7/commits", listed),
            route(r"/dependabot/alerts\?state=open,fixed", [list(alerts)]),
            **{"AUTHOR": "dependabot[bot]", "TITLE": BUMP, "INHERITED": "", **env},
        )

    def test_an_update_to_the_version_an_open_alert_names_is_a_fix(self):
        checkout = METADATA.format(name="actions/checkout", version="4.2.2")
        grouped = {"TITLE": "chore(deps): 📦 bump the npm group with 2 updates"}
        for alerts, commits, env, fix in (
            ([alert()], [METADATA.format(name="lodash", version="4.17.21")], {}, True),
            ([alert()], ["Bump lodash"], {}, True),
            ([alert()], [METADATA.format(name="lodash", version="4.17.21")], grouped, True),
            ([alert("actions/checkout", "v4.2.2")], [checkout], grouped, True),
            ([alert()], [METADATA.format(name="lodash", version="4.18.0")], grouped, False),
            ([alert("left-pad")], [METADATA.format(name="lodash", version="4.17.21")], {}, False),
            ([alert(state="fixed", fixed_at="2026-11-20T10:05:00Z")], [], {}, False),
            ([], [], {}, False),
        ):
            with self.subTest(alerts=alerts, commits=commits, env=env):
                result = self.fixes(*alerts, commits=commits, **env)
                self.assertEqual(
                    self.changed(result), ({"type: security"} if fix else set(), set())
                )
                self.assertEqual("it fixes a Dependabot alert" in result.summary, fix)

    def test_a_merged_update_fixes_an_alert_closed_within_a_day(self):
        # GitHub opens an alert again after a revert, so an open one says nothing of a merged fix.
        for state, fixed_at, fix in (
            ("fixed", "2026-11-20T10:05:00Z", True),
            ("fixed", "2026-11-21T11:00:00Z", False),
            ("fixed", "2026-11-20T09:00:00Z", False),
            ("open", None, False),
        ):
            with self.subTest(state=state, fixed_at=fixed_at):
                fixed = alert(state=state, fixed_at=fixed_at)
                result = self.fixes(fixed, MERGED_AT="2026-11-20T10:00:00Z")
                self.assertEqual(self.changed(result)[0], {"type: security"} if fix else set())

    def test_the_label_is_the_one_security_pairs_with(self):
        result = self.fixes(alert(), TYPE_LABELS="security=risk: security")
        self.assertEqual(self.changed(result), ({"risk: security"}, set()))

    def test_a_person_s_pull_request_never_reads_the_alerts(self):
        result = self.fixes(alert(), AUTHOR="ada")
        self.assertEqual(self.changed(result), (set(), set()))
        self.assertFalse(result.called("GET", "dependabot/alerts"))

    def test_alerts_or_commits_that_cannot_be_read_are_a_warning(self):
        off = route(r"/dependabot/alerts", status=1, stderr="gh: Alerts are off (HTTP 403)")
        result = self.fixes(routes=[off])
        self.assertEqual(self.changed(result), (set(), set()))
        self.assertTrue(result.summary.startswith("### ⚠️ Type label: already right\n"))
        self.assertIn(
            "- **Security fix:** unknown: the Dependabot alerts could not be read\n", result.summary
        )
        self.assertIn(
            "- The Dependabot alerts could not be read, so no Dependabot pull request is labeled "
            "as a security fix. Either they are off here, or GitHub did not answer. The error: "
            "`gh: Alerts are off (HTTP 403)`\n",
            result.summary,
        )
        # The title still names what a single update moves.
        unread = route(r"/pulls/7/commits", status=1, stderr=BAD_GATEWAY)
        result = self.fixes(alert(), routes=[unread])
        self.assertEqual(self.changed(result), ({"type: security"}, set()))
        self.assertIn(
            f"- The commits of {PULL} could not be read, so only its title says what it updates. "
            f"The error: `{BAD_GATEWAY}`\n",
            result.summary,
        )


def pull(number, title="fix: 🐛 a", labels=("type: bug",), head="fix/x", **fields):
    """One pull request, as GitHub lists it."""
    return {
        "number": number,
        "title": title,
        "body": "",
        "labels": [{"name": label} for label in labels],
        "user": {"login": "ada"},
        "base": {"ref": "Development"},
        "head": {"ref": head, "repo": {"full_name": "owner/repo"}},
        **fields,
    }


def merged(number, day, **fields):
    """One pull request merged, and last updated, on this day of November."""
    stamp = f"2026-11-{day:02}T10:00:00Z"
    return pull(number, merged_at=stamp, updated_at=stamp, **fields)


class ScheduledRun(Job):
    """The job on the schedule, over the open pull requests and those since the last release."""

    def sweep(self, open_pulls=(), closed=(), released=None, routes=(), **env):
        """Runs the step on the schedule. RELEASED is the day of November the latest release's
        commit was made, and without one there is no release yet."""
        latest = route(r"/releases/latest$", status=1, stderr="gh: Not Found (HTTP 404)")
        if released:
            latest = route(r"/releases/latest$", {"tag_name": "v1.2.0"})
        date = f"2026-11-{released or 1:02}T12:00:00Z"
        return run(
            self.script,
            {**ENV, "EVENT": "schedule", "NUMBER": "", "TITLE": "", **env},
            [
                *routes,
                route(r"^repos/owner/repo$", {"has_pull_requests": True, "default_branch": "main"}),
                route(r"/pulls\?state=open", [list(open_pulls)]),
                latest,
                route(r"/commits/v1\.2\.0$", {"commit": {"committer": {"date": date}}}),
                route(r"/pulls\?state=closed.*&page=1$", list(closed[:100])),
                route(r"/pulls\?state=closed.*&page=2$", list(closed[100:])),
                route(r"^graphql$", closing(), method="POST"),
                *LABELS,
            ],
        )

    def test_each_open_one_is_labeled_a_fork_s_included(self):
        fork = {"head": {"ref": "Development", "repo": {"full_name": "ada/repo"}}}
        gone = {"head": {"ref": "fix/x", "repo": None}}
        promotion = {"base": {"ref": "Preview"}}
        result = self.sweep(
            [
                {**pull(1, labels=["type: feature"]), **fork},
                {**pull(2, labels=[]), **gone},
                pull(3),
                {**pull(4, labels=[], head="Development"), **promotion},
                pull(5, "Update things", labels=[]),
            ]
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ✅ Type label: checked 5 pull requests, 3 changed\n")
        )
        url = "https://github.com/owner/repo/pull"
        self.assertIn(
            "#### Open (5)\n\n| Pull request | Change | Labels now |\n| --- | --- | --- |\n"
            f"| [#1]({url}/1) | Removed `type: feature`; Added `type: bug` | `type: bug` |\n"
            f"| [#2]({url}/2) | Added `type: bug` | `type: bug` |\n"
            f"| [#3]({url}/3) | none | `type: bug` |\n"
            f"| [#4]({url}/4) | Added `type: pre-release` | `type: pre-release` |\n"
            f"| [#5]({url}/5) | none: its title is not a Conventional Commit | none |\n",
            result.summary,
        )

    def test_a_merged_one_gains_what_it_lacks_and_loses_nothing(self):
        # A person may have corrected the type after the merge, so a label it has stays.
        result = self.sweep(
            closed=[
                merged(6, 9, labels=["semver: patch"]),
                merged(5, 8, title="feat: ✨ a", labels=["type: documentation", "type: bug"]),
                merged(4, 7, labels=[], head="Preview"),
                {**merged(3, 6, labels=[]), "merged_at": None},
            ]
        )
        self.assertEqual(self.changed(result), ({"type: bug", "type: release"}, set()))
        self.assertIn("- **Merged since the latest release:** 3, 2 changed\n", result.summary)
        self.assertIn(
            "**Latest release:** none yet, so every merged pull request counts", result.summary
        )

    def test_merged_ones_count_from_the_release_s_commit(self):
        # The list is sorted by last update, so it stops at the first page with an older one.
        closed = [merged(n, 9, labels=[]) for n in range(200, 100, -1)] + [
            merged(99, 4, labels=[]),
            {**merged(98, 2, labels=[]), "updated_at": "2026-11-08T10:00:00Z"},
            merged(97, 2, labels=[]),
        ]
        result = self.sweep(closed=closed, released=3)
        self.assertEqual(result.code, 0, result.log)
        labeled = {call[3].split("/")[4] for call in result.calls if "POST" in call}
        self.assertEqual(labeled, {str(n) for n in range(99, 201) if n != 100})
        self.assertIn(
            "- **Latest release:** `v1.2.0`, with what merged from `2026-11-03T12:00:00Z` on\n",
            result.summary,
        )
        self.assertIn("…and 51 more, listed in the log.", result.summary)

    def test_one_merged_while_the_release_waited_is_labeled(self):
        first = {"commit": {"committer": {"date": "2026-11-05T09:00:00Z"}}}
        lacks = route(r"/compare/v1\.2\.0\.\.\.main\?per_page=1$", {"commits": [first]})
        closed = [merged(2, 6, labels=[]), merged(1, 3, labels=[])]
        result = self.sweep(closed=closed, released=8, routes=[lacks])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(self.changed(result), ({"type: bug"}, set()))
        self.assertIn("- **Merged since the latest release:** 1, 1 changed\n", result.summary)

    def test_a_merged_one_s_issues_are_read_only_where_it_names_one(self):
        for body, asked in (("Closes: #4", True), ("fixes owner/repo#4", True), ("See #4", False)):
            with self.subTest(body=body):
                area = route(r"^graphql$", closing(issue("area: x")), method="POST")
                result = self.sweep(closed=[merged(6, 9, body=body)], routes=[area])
                self.assertEqual(self.changed(result), ({"area: x"} if asked else set(), set()))
                self.assertEqual(any("graphql" in call for call in result.calls), asked)

    def test_the_alerts_are_read_once_a_run(self):
        bot = {"user": {"login": "dependabot[bot]"}, "title": BUMP, "labels": []}
        fixed = alert(state="fixed", fixed_at="2026-11-09T10:05:00Z")
        routes = [
            route(r"/dependabot/alerts", [[fixed]]),
            route(r"/pulls/\d+/commits", [[]]),
        ]
        result = self.sweep(closed=[merged(6, 9, **bot), merged(5, 2, **bot)], routes=routes)
        self.assertEqual(self.changed(result), ({"type: security"}, set()))
        self.assertIn("- **Merged since the latest release:** 2, 1 changed\n", result.summary)
        self.assertEqual(sum("dependabot/alerts" in " ".join(call) for call in result.calls), 1)

    def test_a_failure_midway_keeps_the_rows_done(self):
        failing = route(r"/issues/2/labels$", method="POST", status=1, stderr=BAD_GATEWAY)
        result = self.sweep([pull(1, labels=[]), pull(2, labels=[])], routes=[failing])
        self.assertEqual(result.code, 1, result.log)
        self.assertTrue(result.summary.startswith("### ❌ Type label: could not finish\n"))
        self.assertIn("#### Open (1)\n", result.summary)

    def test_with_none_to_label_it_says_so(self):
        result = self.sweep()
        self.assertTrue(
            result.summary.startswith(
                "### ➖ Type label: no pull request to label\n\nNo pull request is open, and none "
                "merged since the latest release.\n"
            )
        )
        off = route(r"^repos/owner/repo$", {"has_pull_requests": False, "default_branch": "main"})
        result = self.sweep(routes=[off])
        self.assertTrue(result.summary.startswith("### ➖ Type label: pull requests turned off\n"))

    def test_hostile_labels_run_no_command_in_the_log(self):
        name = "area: z ##[warning]Forged\n::warning title=Injected::y"
        result = self.sweep([pull(1, labels=[name, "type: bug"])])
        self.assertEqual(result.code, 0, result.log)
        before, _, after = result.log.partition("::stop-commands::")
        self.assertNotIn("Forged", before)
        token = after.split("\n", 1)[0]
        self.assertNotIn("Forged", after.partition(f"\n::{token}::\n")[2])
        self.assertNotIn("\n::warning", result.log + result.summary)


if __name__ == "__main__":
    unittest.main()
