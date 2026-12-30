"""main(): which repositories a run reads, what its summary and log say, and how it exits."""

import os
import unittest
from unittest import mock

from fake_api import DEFAULT_BRANCH, OWNER, Account, in_line_rulesets, load, run_main
from fake_gh import needs_yq


def repository_sections(summary):
    return [line[4:] for line in summary.splitlines() if line.startswith("### ")]


# What the run says of the fake repository, which has no workflows.
NO_CHECK = (
    "no workflow on the default branch reports a required check, so the rulesets leave the "
    "status checks rule out"
)


class Scope(unittest.TestCase):
    def test_every_repository_runs_when_none_is_named(self):
        m = load()
        code, summary, _ = run_main(m, Account())
        self.assertEqual(
            repository_sections(summary),
            [f"{OWNER}/b", f"{OWNER}/a", "private repository 1", "Set by hand"],
        )
        self.assertNotIn("Only the repositories", summary)
        self.assertEqual(code, 0)

    def test_named_repositories_limit_the_run(self):
        m = load(repositories=f"{OWNER}/a, private repository 1")
        account = Account()
        code, summary, _ = run_main(m, account)
        self.assertEqual(
            repository_sections(summary), [f"{OWNER}/a", "private repository 1", "Set by hand"]
        )
        self.assertIn("Only the repositories the run named: 2 of 3.", summary)
        self.assertFalse(any(f"{OWNER}/b" in path for _, path, _ in account.fake.calls))
        self.assertEqual(code, 0)

    def test_a_bare_name_matches_in_any_case(self):
        m = load(repositories="B")
        code, summary, _ = run_main(m, Account())
        self.assertEqual(repository_sections(summary), [f"{OWNER}/b", "Set by hand"])
        self.assertEqual(code, 0)

    def test_a_name_that_matches_nothing_stops_before_any_read(self):
        m = load(repositories=f"{OWNER}/a, nope")
        account = Account()
        code, summary, _ = run_main(m, account)
        # The input names a repository too, so the error gives only the entry that matches none.
        self.assertEqual(
            code,
            "::error title=Repository settings::The repositories input names entry 2 of its list, "
            "which no repository of the account matches. Nothing was read or changed.",
        )
        self.assertFalse(any(path.startswith("repos/") for _, path, _ in account.fake.calls))
        self.assertEqual(summary, "")

    def test_a_private_repository_named_by_its_own_name_stops_the_run_unread(self):
        for entry in ("secret", f"{OWNER}/secret", "SECRET"):
            with self.subTest(entry=entry):
                m = load(repositories=f"{OWNER}/b, {entry}")
                account = Account(names=("b", "secret"), private=("secret",))
                code, summary, log = run_main(m, account)
                self.assertEqual(
                    code,
                    "::error title=Repository settings::The repositories input names private "
                    "repository 1 by name, and the public log must never show a private "
                    "repository's name. Write private repository 1 instead. Nothing was read or "
                    "changed.",
                )
                self.assertFalse(
                    any(path.startswith("repos/") for _, path, _ in account.fake.calls)
                )
                self.assertEqual(summary, "")
                self.assertEqual(log.splitlines(), [f"::add-mask::{OWNER}/secret"])

    def test_an_entry_that_only_holds_a_private_name_is_given_by_its_place(self):
        # The right name in the wrong form matches nothing, and the public log shows the error.
        for entry in (
            "b hollow-quince",
            "b; hollow-quince",
            "hollow-quince.git",
            "hollow-quince/",
            "@hollow-quince",
            "someone/hollow-quince",
            f"https://github.com/{OWNER}/Hollow-Quince",
            "hollow-quinse",
        ):
            with self.subTest(entry=entry):
                m = load(repositories=f"b, {entry}, {entry}")
                account = Account(names=("b", "Hollow-Quince"), private=("Hollow-Quince",))
                code, summary, _ = run_main(m, account)
                self.assertEqual(
                    code,
                    "::error title=Repository settings::The repositories input names entries 2, 3 "
                    "of its list, which no repository of the account matches. Nothing was read or "
                    "changed.",
                )
                self.assertEqual(summary, "")

    def test_the_input_comes_from_the_event_and_never_the_environment(self):
        # Set in a step's env: block, the runner would print it in the public log.
        with mock.patch.dict(os.environ, {"REPOSITORIES": f"{OWNER}/b"}):
            m = load(repositories=f"{OWNER}/a")
            code, summary, _ = run_main(m, Account())
        self.assertEqual(repository_sections(summary), [f"{OWNER}/a", "Set by hand"])
        self.assertEqual(code, 0)


class Summary(unittest.TestCase):
    def test_a_dry_run_says_so_and_lists_what_is_set_by_hand(self):
        m = load()
        code, summary, _ = run_main(m, Account(names=("a",), private=()))
        self.assertTrue(
            summary.startswith("## Repository settings\n\nDry run: nothing was changed.\n")
        )
        for line in m.BY_HAND:
            self.assertIn(f"- {line}\n", summary)
        # A dry run that only lists changes passes: only an error fails it.
        self.assertEqual(code, 0)

    def test_the_set_by_hand_list_keeps_github_s_malware_preset_off(self):
        # Dependency Management leaves the preset off, since it would also dismiss a package
        # malicious in every version, and GitHub offers no API for Dependabot's rules.
        m = load()
        _, summary, _ = run_main(m, Account(names=("a",), private=()))
        by_hand = summary.split("### Set by hand\n\n", 1)[1]
        self.assertIn("'Dismiss package malware alerts'", by_hand)
        self.assertIn("kept off in every repository (Dependency Management)", by_hand)

    def test_the_set_by_hand_list_names_github_s_pages_and_the_sponsor_button(self):
        # GitHub's docs call a repository's page Advanced Security, and Code security the account's.
        _, summary, _ = run_main(load(), Account(names=("a",), private=()))
        by_hand = summary.split("### Set by hand\n\n", 1)[1].splitlines()
        for line in (
            "- Dependabot malware alerts: Settings > Advanced Security > Dependabot malware "
            "alerts, in every repository.",
            "- Each public repository's Sponsorships switch: Settings > General > Features > "
            "Sponsorships, on where it should show the Sponsor button (Community Health Files).",
        ):
            self.assertIn(line, by_hand)

    def test_the_summary_shows_github_s_words_as_text(self):
        # GitHub can answer with a page of HTML, which Markdown would render. The log shows it as
        # it is.
        page = "<h1>Unicorn & friends</h1>"
        account = Account(names=("a",), private=(), differing=("a",))
        account.fake.write_failures = {("PATCH", "repos/"): (502, page)}
        account.fake.routes["code-scanning/default-setup"] = (502, page)
        _, summary, log = run_main(load(apply=True), account)
        shown = "502 &lt;h1&gt;Unicorn &amp; friends&lt;/h1&gt;\n"
        self.assertIn(f"- ❌ set delete_branch_on_merge = true: {shown}", summary)
        self.assertIn(f"- ⚠️ could not read CodeQL default setup: {shown}", summary)
        self.assertNotIn("<h1>", summary)
        self.assertIn(f"a: set delete_branch_on_merge = true: 502 {page}\n", log)

    def test_an_applied_run_says_so(self):
        m = load(apply=True)
        code, summary, _ = run_main(m, Account(names=("a",), private=()))
        self.assertTrue(summary.startswith("## Repository settings\n\nApplied.\n"))
        self.assertEqual(code, 0)

    def test_a_note_is_the_one_line_of_a_repository_in_line_and_the_run_passes(self):
        code, summary, log = run_main(load(), Account(names=("a",), private=()))
        section = summary.split(f"### {OWNER}/a\n\n", 1)[1].split("\n\n", 1)[0]
        # The fake repository has no workflows, so this note is the one line left, and the log
        # shows it as a warning.
        self.assertEqual(section, f"- ⚠️ {NO_CHECK}")
        self.assertEqual(
            log.splitlines(), [f"::warning title=Repository settings::{OWNER}/a: {NO_CHECK}"]
        )
        self.assertEqual(code, 0)

    @needs_yq
    def test_a_repository_with_nothing_to_change_or_note_is_already_in_line(self):
        account = Account(names=("a",), private=())
        account.fake.routes["rulesets"] = (200, in_line_rulesets(checks=["test"]))
        account.fake.files = {
            f"{OWNER}/a/.github/workflows/ci.yml@{DEFAULT_BRANCH}": (
                "on: pull_request\njobs:\n  test:\n    runs-on: x\n    steps: []\n"
            )
        }
        code, summary, log = run_main(load(), account)
        section = summary.split(f"### {OWNER}/a\n\n", 1)[1].split("\n\n", 1)[0]
        self.assertEqual((section, log, code), ("- Already in line.", "", 0))

    def test_a_repository_that_differs_lists_each_change_and_the_run_passes(self):
        account = Account(names=("a",), private=(), differing=("a",))
        code, summary, _ = run_main(load(), account)
        section = summary.split(f"### {OWNER}/a\n\n", 1)[1].split("\n\n", 1)[0]
        change = "- Would set delete_branch_on_merge = true"
        self.assertEqual((section, code), (f"{change}\n- ⚠️ {NO_CHECK}", 0))

    def test_archived_repositories_and_forks_are_skipped_unread(self):
        m = load()
        account = Account(
            names=("old", "copy"), private=(), skipped={"old": "archived", "copy": "fork"}
        )
        code, summary, _ = run_main(m, account)
        self.assertIn(f"### {OWNER}/old\n\nSkipped: archived, so read-only.", summary)
        self.assertIn(
            f"### {OWNER}/copy\n\nSkipped: a fork, which keeps its own project's settings.", summary
        )
        self.assertEqual(account.fake.calls, [])
        self.assertEqual(code, 0)


class Failures(unittest.TestCase):
    def test_one_unreadable_repository_leaves_the_rest_running_and_fails_the_run(self):
        m = load()
        code, summary, log = run_main(m, Account(failing=("a",)))
        self.assertEqual(code, 1)
        lost = f'could not read it (Get "https://api.github.com/repos/{OWNER}/a": unexpected EOF)'
        self.assertIn(f"### {OWNER}/a\n\n- ❌ {lost}\n", summary)
        self.assertIn(f"### {OWNER}/b\n", summary)
        self.assertIn("### private repository 1\n", summary)
        self.assertIn(f"::error title=Repository settings::{OWNER}/a: {lost}\n", log)

    def test_an_unreadable_private_repository_s_reason_leaves_out_its_name(self):
        account = Account(names=("quince",), private=("quince",), failing=("quince",))
        code, summary, log = run_main(load(), account)
        lost = "could not read it (Get an address on GitHub: unexpected EOF)"
        self.assertEqual(code, 1)
        self.assertIn(f"### private repository 1\n\n- ❌ {lost}\n", summary)
        self.assertEqual(
            log.splitlines()[1:],
            [f"::error title=Repository settings::private repository 1: {lost}"],
        )

    def test_a_listing_that_fails_is_one_error_and_a_summary(self):
        again = "Run it again."
        for why, what in (
            (
                "listing failed with 401: Bad credentials",
                "The token expired or was revoked: replace REPOSITORY_SETTINGS_TOKEN.",
            ),
            ("listing failed with 403: API rate limit exceeded", again),
            ("listing failed with 502: 100% <b>down</b>", again),
            ("unexpected EOF", again),
        ):
            with self.subTest(why=why):
                account = Account(unlisted=why)
                code, summary, log = run_main(load(apply=True), account)
                lost = (
                    f"Could not list the account's repositories: {why}. {what} Nothing was read "
                    "or changed."
                )
                shown = lost.replace("<", "&lt;").replace(">", "&gt;")
                self.assertEqual(summary, f"## Repository settings\n\n❌ {shown}\n")
                self.assertEqual(
                    code, f"::error title=Repository settings::{lost}".replace("%", "%25")
                )
                self.assertEqual((log, account.fake.calls), ("", []))

    def test_a_runner_without_yq_fails_each_repository_and_reads_the_rest(self):
        account = Account()
        for name in account.names:
            account.fake.files[f"{OWNER}/{name}/.github/workflows/ci.yml@{DEFAULT_BRANCH}"] = (
                "on: push\njobs: {}\n"
            )
        m = load(apply=True)
        with mock.patch.object(m.shutil, "which", return_value=None):
            code, summary, log = run_main(m, account)
        self.assertEqual(code, 1)
        self.assertEqual(log.count("yq is missing from the runner"), 3)
        self.assertEqual(repository_sections(summary)[-1], "Set by hand")
        self.assertFalse(any("actions/permissions" in path for _, path in account.fake.writes()))

    def test_without_a_token_nothing_is_read(self):
        m = load()
        account = Account()
        code, summary, _ = run_main(m, account, token="")
        self.assertIn("holds no REPOSITORY_SETTINGS_TOKEN", code)
        self.assertEqual(account.fake.calls, [])
        self.assertEqual(summary, "")


class PrivateNames(unittest.TestCase):
    """Run logs are public, so a private repository is named only by its number."""

    def setUp(self):
        self.m = load()
        _, self.summary, self.log = run_main(
            self.m, Account(names=("b", "secret"), private=("secret",))
        )

    def test_the_summary_uses_its_number(self):
        self.assertIn("### private repository 1\n", self.summary)
        self.assertNotIn("secret", self.summary)

    def test_only_its_full_name_is_masked_before_anything_else_is_printed(self):
        # The runner hides a masked value inside every word that holds it, so its name masked
        # alone would leave gaps all through the log that show it.
        lines = self.log.splitlines()
        self.assertEqual(lines[0], f"::add-mask::{OWNER}/secret")
        self.assertEqual([line for line in lines if line.startswith("::add-mask::")], lines[:1])
        self.assertNotIn("secret", "\n".join(lines[1:]))

    def test_an_error_that_repeats_its_name_shows_its_number(self):
        names = ("Hollow-Quince",)
        account = Account(names=names, private=names, differing=names)
        said = f"Could not resolve to a Repository with the name '{OWNER}/hollow-quince'."
        account.fake.write_failures = {("PATCH", "repos/"): (404, {"message": said})}
        code, summary, log = run_main(load(apply=True), account)
        self.assertIn(
            "- ❌ set delete_branch_on_merge = true: 404 Could not resolve to a Repository with "
            "the name 'private repository 1'.\n",
            summary,
        )
        printed = log.splitlines()[1:]  # after the mask
        self.assertNotIn("quince", (summary + "\n".join(printed)).lower())
        self.assertEqual(code, 1)

    @needs_yq
    def test_its_outside_actions_are_counted_and_still_allowed(self):
        # The change line reaches the summary, and the log too when GitHub refuses it. The body of
        # the call, which neither shows, still names each one.
        workflow = """on: push
jobs:
  call:
    uses: someone/tools/.github/workflows/build.yml@abc
  step:
    runs-on: ubuntu-24.04
    steps:
      - uses: other/action/sub@abc
"""
        line = "allow GitHub's actions, plus 2 outside actions"
        for refused, said in ((False, f"- Did {line}\n"), (True, f"- ❌ {line}: 500 x\n")):
            with self.subTest(refused=refused):
                m = load(apply=True)
                account = Account(names=("Hollow-Quince",), private=("Hollow-Quince",))
                account.fake.files = {
                    f"{OWNER}/Hollow-Quince/.github/workflows/build.yml@{DEFAULT_BRANCH}": workflow
                }
                if refused:
                    account.fake.write_failures = {
                        ("PUT", "selected-actions"): (500, {"message": "x"})
                    }
                _, summary, log = run_main(m, account)
                self.assertIn(said, summary)
                if refused:
                    self.assertIn(f"private repository 1: {line}: 500 x\n", log)
                shown = summary + log
                self.assertNotIn("other/action", shown)
                self.assertNotIn("someone/tools", shown)
                puts = [
                    body
                    for method, path, body in account.fake.calls
                    if method == "PUT" and path.endswith("/selected-actions")
                ]
                self.assertEqual(
                    puts,
                    [
                        {
                            "github_owned_allowed": True,
                            "verified_allowed": False,
                            "patterns_allowed": [
                                "other/action/sub@*",
                                "someone/tools/.github/workflows/build.yml@*",
                                f"{OWNER}/*",
                            ],
                        }
                    ],
                )


if __name__ == "__main__":
    unittest.main()
