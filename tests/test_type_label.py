"""Pull Request Triage's Type label job, run as the workflow runs its step with a fake gh."""

import unittest
import urllib.parse

from fake_gh import HOSTILE, needs_yq, route, run, step

WORKFLOW = "pull-request-triage.yml"
PULL = "[#7](https://github.com/owner/repo/pull/7)"
BAD_GATEWAY = "gh: Server Error (HTTP 502)"
ENV = {
    "REPOSITORY": "owner/repo",
    "NUMBER": "7",
    "TITLE": "fix(x): 🐛 a",
    "OLD_TITLE": "",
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
class TypeLabel(unittest.TestCase):
    def setUp(self):
        self.script, self.env = step(
            WORKFLOW, "pr-type", "Label by the title and the issues it closes"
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
                route(r"^repos/owner/repo/labels/", {}),
                route(r"/issues/7/labels/", method="DELETE"),
                route(r"/issues/7/labels$", method="POST"),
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
            f"### ✅ Type label: 3 changes\n\nLabeled {PULL} by its title and the issues it closes."
            f"\n\n- **Pull request:** {PULL}\n- **Title:** `fix(x): 🐛 a`\n"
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
        self.assertTrue(result.summary.startswith("### ⚠️ Type label: labels not set\n"))
        self.assertIn(
            "#### Changes (2)\n\n- Add `type: bug`\n- Remove `type: feature`\n", result.summary
        )
        self.assertIn("so it sets no label; it calls for type: bug.\n", result.log)
        # A fork's pull request whose labels are right needs nothing.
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


if __name__ == "__main__":
    unittest.main()
