"""Release: the job's one run summary, which its last step writes from what the steps before it
left under RUNNER_TEMP, run as the workflow runs each step with a fake gh. What the version check
leaves is tested with the script, in tests/test_release_version.py."""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fake_api import needs_yq
from fake_gh import HOSTILE, referenced, route, run, step
from test_release_version import fixture_git, listed_release, rv

WORKFLOW = "release.yml"
SCRIPT = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "release-version.py"
URL = "https://github.com/owner/repo/releases/tag/v1.2.0"
# HOSTILE as code: a code span renders no link, tag or mention.
SHOWN = "`` x](https://evil.example)|<img src=x>@someone` ``"

PASSED = {
    "outcome": "passed",
    "lead": "v1\\.2\\.0 is a minor release after v1\\.1\\.0; its 2 commit\\(s\\) call for at least "
    "a minor release\\.",
    "markdown": "#### ✅ Version check: a minor release after `v1.1.0`\n\n- **Tag:** `v1.2.0`",
}
REFUSED = {
    "outcome": "refused",
    "lead": "The commits since v1\\.1\\.0 call for a minor release, but v1\\.2\\.0 is a patch "
    "one\\.",
    "markdown": "#### ❌ Version check: refused\n\n- **Tag:** `v1.2.0`",
}
ENV = {
    "EVENT": "push",
    "REPOSITORY": "owner/repo",
    "TAG": "v1.2.0",
    "PREVIOUS": "v1.1.0",
    "NOTES_START": "v1.1.0",
    "CHECKOUT": "success",
    "SOURCE": "success",
    "SCRIPT": "success",
    "VERIFY": "success",
    "PUBLISH": "success",
}


UNGROUPED = (
    "The notes are not sorted into groups and list the promotions too, since this repository has "
    "no .github/release.yml. Copy the one beside this workflow to sort them by label."
)


def record(action, url=URL, draft="true", prerelease="", ungrouped=False):
    """What the draft step records it did, as its record() and warn_if_ungrouped() write it."""
    found = f"action={action}\nurl={url}\ndraft={draft}\nprerelease={prerelease}\n"
    return found + (f"ungrouped={UNGROUPED}\n" if ungrouped else "")


def commands(log):
    """The workflow commands a runner would run from this log: each line that starts with :: and
    each that holds ##[ anywhere, but none while commands are stopped. A carriage return ends a
    line too."""
    found, token = [], None
    for line in re.split(r"\r\n|\r|\n", log):
        line = line.lstrip(" ")
        if token is not None:
            token = None if line == f"::{token}::" else token
        elif line.startswith("::stop-commands::"):
            token = line.removeprefix("::stop-commands::")
        elif line.startswith("::") or "##[" in line:
            found.append(line)
    return found


def stopped(log):
    """The lines the log prints while commands are stopped, each time under a random token."""
    lines, token = [], None
    for line in log.split("\n"):
        if token is None:
            started = re.fullmatch(r"::stop-commands::([0-9a-f]{32})", line)
            token = started[1] if started else None
        elif line == f"::{token}::":
            token = None
        else:
            lines.append(line)
    return lines


class ChangesInTheLog(unittest.TestCase):
    """Past 50 changes, a summary's table sends the reader to the log, which lists them all."""

    def test_subjects_print_to_the_log_with_commands_stopped(self):
        # A subject ends at its first line break, but may hold a carriage return, which ends a
        # line on a runner too, and ##[, which the runner reads as a command anywhere in a line.
        changes = [rv.Change(f"fix: 🐛 {n}", (), n) for n in range(1, 52)]
        changes += [
            rv.Change("fix: a\r::warning title=Injected::y\n\nThe body.", (), 98),
            rv.Change("fix: b ##[warning]Forged", (), 99),
        ]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rv.changes_table("owner/repo", changes, "Changes:", "plain")
        self.assertEqual(commands(out.getvalue()), [])
        listed = stopped(out.getvalue())
        self.assertEqual(len(listed), 53)
        self.assertIn("Change: fix: a\\x0d::warning title=Injected::y (#98)", listed)
        self.assertIn("Change: fix: b ##[warning]Forged (#99)", listed)


@needs_yq
class Summarize(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(WORKFLOW, "release", "Summarize")
        runner = tempfile.TemporaryDirectory()
        self.addCleanup(runner.cleanup)
        self.runner = Path(runner.name)

    def leave(self, name, content):
        """Leaves what an earlier step would under RUNNER_TEMP."""
        text = content if isinstance(content, str) else json.dumps(content)
        Path(self.runner, name).write_text(text, encoding="utf-8")

    def summarize(self, **env):
        result = run(self.script, {**ENV, "RUNNER_TEMP": str(self.runner), **env})
        self.assertEqual(result.code, 0, result.log)
        return result.summary

    def test_a_new_draft_is_linked_after_the_check(self):
        self.leave("release-check.json", PASSED)
        self.leave("release-draft", record("created", prerelease="false"))
        self.assertEqual(
            self.summarize(),
            f"### ✅ Release: drafted `v1.2.0`\n\n{PASSED['lead']}\n\n{PASSED['markdown']}\n\n"
            "#### ✅ GitHub release: drafted\n\n"
            f"- **Release:** [`v1.2.0`]({URL}), a draft for a person to read and publish\n"
            "- **Notes:** generated from the pull requests merged since `v1.1.0`\n",
        )

    def test_a_published_pre_release_and_notes_with_no_start_tag_say_so(self):
        # With no previous release the step names GitHub no start tag, and GitHub's docs do not
        # say where it then starts the notes, so the summary says only that.
        url = "https://github.com/owner/repo/releases/tag/v0.1.0-rc.1"
        self.leave("release-check.json", PASSED)
        self.leave("release-draft", record("created", url, "false", "true"))
        summary = self.summarize(TAG="v0.1.0-rc.1", PREVIOUS="", NOTES_START="")
        self.assertTrue(summary.startswith("### ✅ Release: published `v0.1.0-rc.1`\n"))
        self.assertIn(
            f"- **Release:** [`v0.1.0-rc.1`]({url}), published, marked as a pre-release\n"
            "- **Notes:** generated with no start tag, since the version check named no previous "
            "release, so GitHub chose where they start\n",
            summary,
        )
        self.leave("release-draft", record("filled"))
        self.assertIn(
            "- **Notes:** generated with no start tag, since the version check named no previous "
            "release, so GitHub chose where they start\n",
            self.summarize(PREVIOUS="", NOTES_START=""),
        )

    def test_a_first_release_s_notes_start_at_its_first_released_candidate(self):
        self.leave("release-check.json", PASSED)
        self.leave("release-draft", record("created"))
        summary = self.summarize(TAG="v1.0.0", PREVIOUS="", NOTES_START="v1.0.0-rc.1")
        self.assertIn(
            "- **Notes:** generated from the pull requests merged since `v1.0.0-rc.1`, the "
            "version's first released candidate, as no stable release comes before it\n",
            summary,
        )

    def test_a_build_s_draft_gets_its_notes_filled_in(self):
        self.leave("release-check.json", PASSED)
        self.leave("release-draft", record("filled"))
        summary = self.summarize()
        self.assertTrue(summary.startswith("### ✅ Release: filled in the notes of `v1.2.0`\n"))
        self.assertIn(
            "#### ✅ GitHub release: notes filled in\n\n"
            f"- **Release:** [`v1.2.0`]({URL}), a draft made before the tag existed, which had "
            "no notes\n",
            summary,
        )

    def test_notes_without_groups_need_a_look(self):
        self.leave("release-check.json", PASSED)
        self.leave("release-draft", record("created", ungrouped=True))
        summary = self.summarize()
        self.assertTrue(
            summary.startswith("### ⚠️ Release: drafted `v1.2.0`, its notes ungrouped\n"), summary
        )
        self.assertIn(
            "#### ⚠️ GitHub release: drafted\n\n"
            f"- **Release:** [`v1.2.0`]({URL}), a draft for a person to read and publish\n"
            "- **Notes:** generated from the pull requests merged since `v1.1.0`\n"
            f"- **Groups:** none. {UNGROUPED}\n",
            summary,
        )
        self.leave("release-draft", record("filled", ungrouped=True))
        summary = self.summarize()
        self.assertTrue(
            summary.startswith("### ⚠️ Release: filled in the notes of `v1.2.0`, ungrouped\n")
        )
        self.assertIn(
            "#### ⚠️ GitHub release: notes filled in\n\n- **Release:** [`v1.2.0`]", summary
        )
        self.assertIn(f"- **Groups:** none. {UNGROUPED}\n", summary)

    def test_the_caller_s_own_workflow_passed_over_is_named(self):
        own, shared = f"owner/repo {'a' * 64}", f"owner/.github {'b' * 64}"
        self.leave("release-script-source", f"{shared}\n{own}\n")
        self.leave("release-check.json", PASSED)
        self.leave("release-draft", record("created"))
        summary = self.summarize()
        self.assertTrue(
            summary.startswith(
                f"### ✅ Release: drafted `v1.2.0`\n\n{PASSED['lead']}\n\n"
                f"- **Release script:** from `owner/.github` at `{'b' * 12}`, not from the "
                f"caller's own workflow of the same name, `owner/repo` at `{'a' * 12}`\n\n"
                "#### ✅ Version check:"
            ),
            summary,
        )

    def test_a_rerun_that_finds_the_release_leaves_it_as_it_is(self):
        self.leave("release-check.json", PASSED)
        self.leave("release-draft", record("kept", draft="false"))
        summary = self.summarize()
        self.assertTrue(
            summary.startswith("### ✅ Release: `v1.2.0` checked, its release already there\n")
        )
        self.assertTrue(
            summary.endswith(
                "#### ➖ GitHub release: already there\n\n"
                f"- **Release:** [`v1.2.0`]({URL}), published already, so this run left it as "
                "it is\n"
            )
        )

    def test_a_refused_tag_gives_the_reason_and_drafts_nothing(self):
        self.leave("release-check.json", REFUSED)
        self.assertEqual(
            self.summarize(VERIFY="failure", PUBLISH="skipped"),
            f"### ❌ Release: `v1.2.0` refused\n\n{REFUSED['lead']}\n\n{REFUSED['markdown']}\n\n"
            "#### ➖ GitHub release: not run\n\nThe tag was refused, so no release was drafted.\n",
        )

    def test_a_check_that_cannot_finish_says_so(self):
        failed = {
            "outcome": "failed",
            "lead": "The command `git rev-parse v1.2.0^{commit}` failed: `fatal: bad revision`",
            "markdown": "#### ❌ Version check: could not finish\n\n- **Tag:** `v1.2.0`",
        }
        self.leave("release-check.json", failed)
        summary = self.summarize(VERIFY="failure", PUBLISH="skipped")
        self.assertTrue(
            summary.startswith(f"### ❌ Release: could not finish\n\n{failed['lead']}\n\n")
        )
        self.assertIn("The tag was not checked through, so no release was drafted.", summary)
        Path(self.runner, "release-check.json").unlink()
        summary = self.summarize(VERIFY="failure", PUBLISH="skipped")
        self.assertIn(
            "The version check stopped without a result; the step's log says why.", summary
        )

    def test_a_failed_setup_step_is_why_nothing_was_checked(self):
        self.leave(
            "release-source.err",
            "The run does not name one release workflow to run the script of: none.\n",
        )
        self.assertEqual(
            self.summarize(SOURCE="failure", SCRIPT="skipped", VERIFY="skipped", PUBLISH="skipped"),
            "### ❌ Release: could not finish\n\nFinding the commit this workflow runs from "
            "failed, so `v1.2.0` was not checked: "
            "`The run does not name one release workflow to run the script of: none.`\n\n"
            "#### ➖ Version check: not run\n\nIts script was not ready.\n\n"
            "#### ➖ GitHub release: not run\n\nNo tag was checked.\n",
        )
        summary = self.summarize(CHECKOUT="failure", SOURCE="skipped", SCRIPT="skipped")
        self.assertIn(
            "Checking out the repository failed, so `v1.2.0` was not checked; the step's log says "
            "why.",
            summary,
        )

    def test_a_failed_draft_keeps_the_check_and_gives_the_error(self):
        self.leave("release-check.json", PASSED)
        self.leave("release-draft.err", "HTTP 422: Validation Failed\n")
        self.assertEqual(
            self.summarize(PUBLISH="failure"),
            "### ❌ Release: could not finish\n\n"
            "`v1.2.0` passed its check, but its release could not be drafted.\n\n"
            f"{PASSED['markdown']}\n\n"
            "#### ❌ GitHub release: could not finish\n\n"
            "A call failed: `HTTP 422: Validation Failed`\n",
        )

    def test_a_release_event_checks_nothing(self):
        skipped = {k: "skipped" for k in ("CHECKOUT", "SOURCE", "SCRIPT", "VERIFY", "PUBLISH")}
        self.assertEqual(
            self.summarize(EVENT="release", **skipped),
            "### ➖ Release: nothing to check\n\nThis job checks a version tag and drafts its "
            "release when the tag is pushed. On a release event it checks nothing, and runs only "
            "so the caller's later jobs can follow it.\n",
        )

    def test_only_an_address_on_this_repository_s_releases_is_a_link(self):
        self.leave("release-check.json", PASSED)
        for url in ("https://evil.example/owner/repo/releases/tag/v1.2.0", f"{URL})[x](y"):
            with self.subTest(url=url):
                self.leave("release-draft", record("created", url))
                summary = self.summarize()
                self.assertIn(f"- **Release:** `{url}`, a draft", summary)
                self.assertNotIn("](https://evil", summary)

    def test_a_hostile_tag_comes_out_as_code(self):
        self.leave("release-source.err", f"{HOSTILE}\n")
        summary = self.summarize(TAG=HOSTILE, SOURCE="failure")
        self.assertIn(f"failed, so {SHOWN} was not checked: {SHOWN}", summary)
        self.assertEqual(summary.count("evil.example"), summary.count(SHOWN))


@needs_yq
class StepsLeaveTheirParts(unittest.TestCase):
    """The steps before the summary step leave what it reads: the source step its error, the
    draft step what it did or its error, and the script the check's part."""

    def setUp(self):
        runner = tempfile.TemporaryDirectory()
        self.addCleanup(runner.cleanup)
        self.runner = Path(runner.name)
        # The caller's checkout, whose default branch holds a .github/release.yml to group the
        # notes by.
        checkout = tempfile.TemporaryDirectory()
        self.addCleanup(checkout.cleanup)
        self.checkout = Path(checkout.name)
        fixture_git(self.checkout, "init", "-q", "-b", "Development")
        Path(self.checkout, ".github").mkdir()
        Path(self.checkout, ".github", "release.yml").write_text("changelog: {}\n")
        fixture_git(self.checkout, "add", ".")
        fixture_git(self.checkout, "commit", "-q", "-m", "ci: 👷 group the notes")
        fixture_git(self.checkout, "update-ref", "refs/remotes/origin/Development", "HEAD")

    def summarize(self, **env):
        script, _ = step(WORKFLOW, "release", "Summarize")
        return run(script, {**ENV, "RUNNER_TEMP": str(self.runner), **env}).summary

    def find(self, *routes):
        script, _ = step(WORKFLOW, "release", "Find the commit this workflow runs from")
        env = {"REPOSITORY": "owner/repo", "RUN_ID": "5", "RUNNER_TEMP": str(self.runner)}
        return run(script, env, routes)

    def draft(self, *routes, **env):
        script, _ = step(WORKFLOW, "release", "Draft the release")
        base = {
            "REPOSITORY": "owner/repo",
            "TAG": "v1.2.0",
            "NOTES_START": "v1.1.0",
            "DRAFT": "true",
            "DEFAULT_BRANCH": "Development",
            "RUNNER_TEMP": str(self.runner),
        }
        return run(script, {**base, **env}, routes, cwd=self.checkout)

    def test_an_unreadable_run_leaves_its_error(self):
        result = self.find(route(r"actions/runs/5$", status=1, stderr="gh: Not Found (HTTP 404)"))
        self.assertEqual(result.code, 1)
        self.assertEqual(result.summary, "")
        self.assertIn("gh: Not Found (HTTP 404)", result.log)
        summary = self.summarize(SOURCE="failure", SCRIPT="skipped", VERIFY="skipped")
        self.assertIn(
            "Finding the commit this workflow runs from failed, so `v1.2.0` was not checked: "
            "`gh: Not Found (HTTP 404)`",
            summary,
        )

    def test_a_run_naming_two_sources_leaves_why(self):
        result = self.find(
            route(
                r"actions/runs/5$",
                referenced("release.yml", f"a/.github {'a' * 40}", "b/.github x"),
            )
        )
        self.assertEqual(result.code, 1)
        self.assertIn(
            "::error title=Release::The run does not name one release workflow", result.log
        )
        summary = self.summarize(SOURCE="failure", SCRIPT="skipped", VERIFY="skipped")
        # Every entry, as the annotation lists them.
        self.assertIn(
            "`The run does not name one release workflow to run the script of: "
            f"a/.github {'a' * 40}, b/.github x.`",
            summary,
        )

    def test_the_caller_s_own_workflow_is_passed_over_for_the_summary_to_name(self):
        own, shared = f"owner/repo {'a' * 40}", f"owner/.github {'b' * 40}"
        result = self.find(route(r"actions/runs/5$", referenced("release.yml", own, shared)))
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.outputs, f"repository=owner/.github\nsha={'b' * 40}\n")
        self.assertIn(
            f"- **Release script:** from `owner/.github` at `{'b' * 12}`, not from the caller's "
            f"own workflow of the same name, `owner/repo` at `{'a' * 12}`\n",
            self.summarize(VERIFY="skipped", PUBLISH="skipped"),
        )
        # A run that names one entry passes none over.
        Path(self.runner, "release-script-source").unlink()
        result = self.find(route(r"actions/runs/5$", referenced("release.yml", shared)))
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(Path(self.runner, "release-script-source").exists())

    def test_a_new_draft_is_recorded(self):
        result = self.draft(route(r"/releases\?per_page=100", []), route(r"^$", f"{URL}\n"))
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.summary, "")
        self.assertIn(f"release-url={URL}", result.outputs)
        create = next(c for c in result.calls if c[:2] == ["release", "create"])
        self.assertIn("--draft", create)
        self.assertEqual(create[create.index("--notes-start-tag") + 1], "v1.1.0")
        Path(self.runner, "release-check.json").write_text(json.dumps(PASSED))
        summary = self.summarize()
        self.assertTrue(summary.startswith("### ✅ Release: drafted `v1.2.0`\n"))
        self.assertIn(f"- **Release:** [`v1.2.0`]({URL}), a draft for a person", summary)

    def test_a_pre_release_published_at_once_is_recorded(self):
        url = "https://github.com/owner/repo/releases/tag/v1.2.0-rc.1"
        result = self.draft(
            route(r"/releases\?per_page=100", []),
            route(r"^$", f"{url}\n"),
            TAG="v1.2.0-rc.1",
            DRAFT="false",
        )
        self.assertEqual(result.code, 0, result.log)
        create = next(c for c in result.calls if c[:2] == ["release", "create"])
        self.assertIn("--prerelease", create)
        self.assertNotIn("--draft", create)
        summary = self.summarize(TAG="v1.2.0-rc.1")
        self.assertTrue(summary.startswith("### ✅ Release: published `v1.2.0-rc.1`\n"))
        self.assertIn(f"[`v1.2.0-rc.1`]({url}), published, marked as a pre-release", summary)

    def test_the_draft_step_s_gh_calls_are_pinned(self):
        # A new release comes from the tag already pushed, never a tag gh would make.
        result = self.draft(route(r"/releases\?per_page=100", []), route(r"^$", f"{URL}\n"))
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.calls[-1],
            ["release", "create", "v1.2.0", "--repo", "owner/repo", "--verify-tag"]
            + ["--title", "v1.2.0", "--generate-notes", "--notes-start-tag", "v1.1.0", "--draft"],
        )
        # A build's draft gets notes from the same start, then the notes written into it.
        result = self.draft(
            route(r"/releases\?per_page=100", [listed_release(5, URL, "v1.2.0")]),
            route(r"/releases/generate-notes$", {"name": "v1.2.0", "body": "notes"}, method="POST"),
            route(r"/releases/5$", "{}", method="PATCH"),
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.calls[1:],
            [
                ["api", "-X", "POST", "repos/owner/repo/releases/generate-notes"]
                + ["-f", "tag_name=v1.2.0", "-f", "previous_tag_name=v1.1.0", "--jq", ".body"],
                ["api", "-X", "PATCH", "repos/owner/repo/releases/5"]
                + ["-F", f"body=@{self.runner}/notes.md"],
            ],
        )

    def test_a_published_release_with_no_notes_is_left_alone(self):
        # Only a draft with no notes is the build's to fill in.
        published = listed_release(5, URL, "v1.2.0", draft=False, body="")
        result = self.draft(route(r"/releases\?per_page=100", [published]))
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("POST", "generate-notes"))
        self.assertFalse(result.called("PATCH", "releases/5"))
        recorded = Path(self.runner, "release-draft").read_text(encoding="utf-8")
        self.assertEqual(recorded, record("kept", draft="false"))

    def test_a_hyphen_in_build_metadata_marks_no_pre_release(self):
        # The check refuses build metadata before this step runs; the step still reads the
        # version alone, before the +.
        result = self.draft(
            route(r"/releases\?per_page=100", []),
            route(r"^$", f"{URL}\n"),
            TAG="v1.2.0+build-5",
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertNotIn("--prerelease", result.calls[-1])
        recorded = Path(self.runner, "release-draft").read_text(encoding="utf-8")
        self.assertIn("prerelease=false\n", recorded)

    def test_a_first_release_s_notes_start_where_the_check_says(self):
        result = self.draft(
            route(r"/releases\?per_page=100", []),
            route(r"^$", f"{URL}\n"),
            TAG="v1.0.0",
            NOTES_START="v1.0.0-rc.1",
        )
        self.assertEqual(result.code, 0, result.log)
        create = next(c for c in result.calls if c[:2] == ["release", "create"])
        self.assertEqual(create[create.index("--notes-start-tag") + 1], "v1.0.0-rc.1")
        # A build's draft gets its notes from the same start.
        result = self.draft(
            route(r"/releases\?per_page=100", [listed_release(5, URL, "v1.0.0")]),
            route(r"/releases/generate-notes$", {"name": "v1.0.0", "body": "notes"}, method="POST"),
            route(r"/releases/5$", "{}", method="PATCH"),
            TAG="v1.0.0",
            NOTES_START="v1.0.0-rc.1",
        )
        self.assertEqual(result.code, 0, result.log)
        notes = next(c for c in result.calls if any("generate-notes" in a for a in c))
        self.assertIn("previous_tag_name=v1.0.0-rc.1", notes)

    def test_a_build_s_empty_draft_is_filled_in(self):
        result = self.draft(
            route(r"/releases\?per_page=100", [listed_release(5, URL, "v1.2.0")]),
            route(
                r"/releases/generate-notes$",
                {"name": "v1.2.0", "body": "## What's Changed\n"},
                method="POST",
            ),
            route(r"/releases/5$", "{}", method="PATCH"),
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("PATCH", "releases/5"))
        self.assertIn("### ✅ Release: filled in the notes of `v1.2.0`", self.summarize())

    def test_only_the_tag_s_own_draft_gets_the_notes(self):
        # Another tag's draft comes first, and this tag's draft has a title that is not its tag.
        other = "https://github.com/owner/repo/releases/tag/untagged-6"
        titled = {**listed_release(5, URL, "v1.2.0"), "name": "Faster sign-in"}
        notes = "## What's Changed\n\n* Faster sign-in"
        result = self.draft(
            route(r"/releases\?per_page=100", [listed_release(6, other, "v1.3.0"), titled]),
            route(r"/releases/generate-notes$", {"name": "v1.2.0", "body": notes}, method="POST"),
            route(r"/releases/\d+$", "{}", method="PATCH"),
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("PATCH", "releases/5"))
        self.assertFalse(result.called("PATCH", "releases/6"))
        self.assertIn(f"release-url={URL}", result.outputs)
        # The file the PATCH sends holds the generated notes.
        self.assertEqual(Path(self.runner, "notes.md").read_text(encoding="utf-8"), f"{notes}\n")

    def test_notes_with_no_release_config_are_recorded_ungrouped(self):
        fixture_git(self.checkout, "rm", "-q", ".github/release.yml")
        fixture_git(self.checkout, "commit", "-q", "-m", "ci: 👷 drop it")
        fixture_git(self.checkout, "update-ref", "refs/remotes/origin/Development", "HEAD")
        result = self.draft(route(r"/releases\?per_page=100", []), route(r"^$", f"{URL}\n"))
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(f"::warning title=Release::{UNGROUPED}", result.log)
        self.assertEqual(result.summary, "")
        summary = self.summarize()
        self.assertTrue(
            summary.startswith("### ⚠️ Release: drafted `v1.2.0`, its notes ungrouped\n")
        )
        self.assertIn(f"- **Groups:** none. {UNGROUPED}\n", summary)

    def test_a_release_already_there_is_left_alone(self):
        result = self.draft(
            route(r"/releases\?per_page=100", [listed_release(5, URL, "v1.2.0", body="x" * 240)])
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("PATCH", "releases/5"))
        summary = self.summarize()
        self.assertIn(
            f"- **Release:** [`v1.2.0`]({URL}), a draft with notes already, so this run left it "
            "as it is",
            summary,
        )

    def test_a_failed_call_leaves_its_error(self):
        result = self.draft(
            route(r"/releases\?per_page=100", []),
            route(r"^$", status=1, stderr="HTTP 422: Validation Failed (tag_name already_exists)"),
        )
        self.assertNotEqual(result.code, 0)
        self.assertIn("HTTP 422: Validation Failed", result.log)
        summary = self.summarize(PUBLISH="failure")
        self.assertIn(
            "A call failed: `HTTP 422: Validation Failed (tag_name already_exists)`", summary
        )

    def test_a_refusal_from_the_script_reaches_the_summary(self):
        # A name the check refuses before it reads any history, so no checkout is needed.
        env = {
            **{k: v for k, v in os.environ.items() if k in ("PATH", "HOME")},
            "TAG": "v01.2.0",
            "REPOSITORY": "owner/repo",
            "RELEASE_BRANCH": "Release",
            "PRERELEASE_BRANCH": "Preview",
            "REQUIRE_SIGNED": "true",
            "ALLOW_PRERELEASE": "true",
            "RUNNER_TEMP": str(self.runner),
            "GITHUB_OUTPUT": str(Path(self.runner, "outputs")),
        }
        check = subprocess.run(
            [sys.executable, "-I", str(SCRIPT)], env=env, capture_output=True, text=True
        )
        self.assertEqual(check.returncode, 1, check.stderr)
        summary = self.summarize(TAG="v01.2.0", VERIFY="failure", PUBLISH="skipped")
        self.assertTrue(
            summary.startswith(
                "### ❌ Release: `v01.2.0` refused\n\nv01\\.2\\.0 is not 'v' followed by a "
                "Semantic Versioning 2\\.0\\.0 version, such as v1\\.4\\.0\\.\n\n"
                "#### ❌ Version check: refused\n\n- **Tag:** `v01.2.0`\n\n"
            )
        )

    def test_a_branch_the_repository_lacks_is_named_in_the_summary(self):
        # The checkout's one branch is its default branch, Development, as in a repository that
        # tags on it alone and passes neither branch input, so the workflow names Release.
        fixture_git(self.checkout, "tag", "v0.1.0")
        env = {
            **{k: v for k, v in os.environ.items() if k in ("PATH", "HOME")},
            "TAG": "v0.1.0",
            "REPOSITORY": "owner/repo",
            "RELEASE_BRANCH": "Release",
            "PRERELEASE_BRANCH": "Preview",
            "REQUIRE_SIGNED": "false",
            "ALLOW_PRERELEASE": "true",
            "RUNNER_TEMP": str(self.runner),
            "GITHUB_OUTPUT": str(Path(self.runner, "outputs")),
        }
        check = subprocess.run(
            [sys.executable, "-I", str(SCRIPT)],
            env=env,
            cwd=self.checkout,
            capture_output=True,
            text=True,
        )
        self.assertEqual(check.returncode, 1, check.stderr)
        summary = self.summarize(TAG="v0.1.0", VERIFY="failure", PUBLISH="skipped")
        self.assertTrue(
            summary.startswith(
                "### ❌ Release: `v0.1.0` refused\n\nv0\\.1\\.0 must sit on Release, but the "
                "repository has no such branch\\. Pass the branches it tags on as release\\-branch "
                "and prerelease\\-branch, or both empty for its default branch\\.\n\n"
            )
        )
        self.assertIn(
            "\n- **Branch:** not on `Release`, where a release must sit, since the repository "
            "has no such branch\n\n#### ➖ GitHub release: not run\n",
            summary,
        )


if __name__ == "__main__":
    unittest.main()
