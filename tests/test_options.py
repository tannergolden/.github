"""main(): which repositories a run reads, what its summary and log say, and how it exits."""

import os
import unittest
from unittest import mock

from fake_api import (
    DEFAULT_BRANCH,
    OWNER,
    Account,
    base_routes,
    in_line_labels,
    in_line_rulesets,
    load,
    needs_yq,
    run_main,
)

OURS = ("Integration", "Preview", "Release", "Experimental", "Release tags")


def remove_routes():
    routes = base_routes()
    routes["rulesets"] = (200, in_line_rulesets() + [{"id": 6, "name": "Mine", "rules": []}])
    return routes


def repository_sections(summary):
    return [line[4:] for line in summary.splitlines() if line.startswith("### ")]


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
        m = load()
        routes = base_routes()
        page = "<h1>Unicorn & friends</h1>"
        routes["actions/permissions"] = (502, page)
        routes["code-scanning/default-setup"] = (502, page)
        _, summary, log = run_main(m, Account(names=("a",), private=(), routes=routes))
        shown = "502 &lt;h1&gt;Unicorn &amp; friends&lt;/h1&gt;\n"
        self.assertIn(f"- ❌ could not read the Actions permissions: {shown}", summary)
        self.assertIn(f"- ⚠️ could not read CodeQL default setup: {shown}", summary)
        self.assertNotIn("<h1>", summary)
        self.assertIn(f"a: could not read the Actions permissions: 502 {page}\n", log)

    def test_an_applied_run_says_so(self):
        m = load(apply=True)
        code, summary, _ = run_main(m, Account(names=("a",), private=()))
        self.assertTrue(summary.startswith("## Repository settings\n\nApplied.\n"))
        self.assertEqual(code, 0)

    def test_a_repository_in_line_says_so_and_the_run_passes(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = (200, in_line_rulesets())
        routes["labels"] = (200, in_line_labels())
        account = Account(names=("a",), private=(), routes=routes)
        code, summary, log = run_main(m, account)
        section = summary.split(f"### {OWNER}/a\n\n", 1)[1].split("\n\n", 1)[0]
        # The fake repository has no workflows, so this note is the one line left, and the log
        # shows it as a warning.
        note = (
            "no workflow on the default branch reports a required check, so the rulesets leave the "
            "status checks rule out"
        )
        self.assertEqual(section, f"- ⚠️ {note}")
        self.assertEqual(
            log.splitlines(), [f"::warning title=Repository settings::{OWNER}/a: {note}"]
        )
        self.assertEqual(code, 0)

    @needs_yq
    def test_a_repository_with_nothing_to_change_or_note_is_already_in_line(self):
        routes = base_routes()
        routes["rulesets"] = (200, in_line_rulesets(checks=["test"]))
        routes["labels"] = (200, in_line_labels())
        account = Account(names=("a",), private=(), routes=routes)
        account.fake.files = {
            f"{OWNER}/a/.github/workflows/ci.yml@{DEFAULT_BRANCH}": (
                "on: pull_request\njobs:\n  test:\n    runs-on: x\n    steps: []\n"
            )
        }
        code, summary, log = run_main(load(), account)
        section = summary.split(f"### {OWNER}/a\n\n", 1)[1].split("\n\n", 1)[0]
        self.assertEqual((section, log, code), ("- Already in line.", "", 0))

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
        self.assertFalse(any("rulesets" in path for _, path in account.fake.writes()))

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

    def test_a_note_or_an_error_that_repeats_its_name_shows_its_number(self):
        m = load()
        routes = base_routes()
        message = f"Could not resolve to a Repository with the name '{OWNER}/hollow-quince'."
        routes["actions/permissions"] = (404, {"message": message})
        routes["rulesets"] = (
            403,
            {"message": "Upgrade to GitHub Pro or make Hollow-Quince public"},
        )
        account = Account(names=("Hollow-Quince",), private=("Hollow-Quince",), routes=routes)
        code, summary, log = run_main(m, account)
        self.assertIn(
            "- ❌ could not read the Actions permissions: 404 Could not resolve to a Repository "
            "with the name 'private repository 1'.\n",
            summary,
        )
        self.assertIn(
            "- ⚠️ could not read rulesets (403 Upgrade to GitHub Pro or make private repository 1 "
            "public); ",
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


class RemoveRulesets(unittest.TestCase):
    """Remove the rulesets deletes the rulesets the run creates except Release tags, which shows
    the next run that the repository was set up."""

    def test_a_dry_run_lists_only_the_four_rulesets_it_removes(self):
        m = load(repositories="a", remove=True)
        account = Account(routes=remove_routes())
        code, summary, _ = run_main(m, account)
        for name in set(OURS) - {"Release tags"}:
            self.assertIn(f"- Would delete ruleset '{name}'\n", summary)
        self.assertNotIn("ruleset 'Release tags'", summary)
        self.assertNotIn("Mine", summary)
        self.assertIn("Removing the rulesets this workflow creates, except Release tags", summary)
        # Automatic deletion stays on, and those rulesets kept it from taking a promotion's branch.
        self.assertIn(
            "Without them, GitHub deletes Preview or Experimental when a promotion from it merges: "
            "first apply the settings again or turn off its automatic deletion, or restore the "
            "branch from its pull request.\n",
            summary,
        )
        self.assertNotIn("Set by hand", summary)
        self.assertEqual(account.fake.writes(), [])
        self.assertEqual(code, 0)

    def test_it_reads_no_other_setting(self):
        m = load(repositories="a", remove=True)
        account = Account(routes=remove_routes())
        run_main(m, account)
        read = sorted({path for _, path, _ in account.fake.calls})
        # Each of the four rulesets is read, for the branches it guards.
        self.assertEqual(
            read,
            [
                f"repos/{OWNER}/a",
                *(f"repos/{OWNER}/a/rulesets/{number}" for number in range(1, 5)),
                f"repos/{OWNER}/a/rulesets?includes_parents=false&per_page=100",
            ],
        )

    def test_applying_deletes_only_those_four(self):
        m = load(repositories="a", remove=True, apply=True)
        account = Account(routes=remove_routes())
        code, summary, _ = run_main(m, account)
        deleted = sorted(
            path.rsplit("/", 1)[1]
            for path in (p for meth, p in account.fake.writes() if meth == "DELETE")
        )
        self.assertEqual(deleted, ["1", "2", "3", "4"])
        self.assertEqual({meth for meth, _ in account.fake.writes()}, {"DELETE"})
        self.assertEqual(summary.count("- Did delete ruleset"), 4)
        self.assertEqual(code, 0)

    def test_a_ruleset_of_the_repository_s_own_under_one_of_the_names_stays(self):
        # It guards none of the branches the run's does. One that cannot be read may be either.
        m = load(repositories="a", remove=True, apply=True)
        routes = remove_routes()
        release = routes["rulesets"][1][2]
        release["conditions"]["ref_name"]["include"] = ["refs/heads/release/*"]
        code, summary, _ = run_main(m, Account(routes=routes))
        said = (
            "- ⚠️ ruleset 'Release' names none of the branches or tags the run's own of that name "
            "does, so a removal leaves it: delete it by hand if nothing needs it\n"
        )
        self.assertIn(said, summary)
        self.assertNotIn("delete ruleset 'Release'", summary)
        self.assertEqual(summary.count("- Did delete ruleset"), 3)
        self.assertEqual(code, 0)
        # Alone, it is still one the summary speaks of, in either mode.
        for apply in (False, True):
            routes["rulesets"] = (200, [release])
            alone = Account(routes=routes)
            m = load(repositories="a", remove=True, apply=apply)
            code, summary, _ = run_main(m, alone)
            self.assertIn(said, summary)
            self.assertNotIn("Holds none", summary)
            self.assertEqual((alone.fake.writes(), code), ([], 0))
        account = Account(routes=remove_routes())
        get = account.fake.get

        def fail_preview(path, accept=None):
            if path.endswith("/rulesets/2"):
                return 502, {"message": "Server Error"}
            return get(path, accept)

        account.fake.get = fail_preview
        code, summary, _ = run_main(m, account)
        self.assertIn(
            "- ❌ could not read ruleset 'Preview', so it stays: 502 Server Error\n", summary
        )
        self.assertEqual(summary.count("- Did delete ruleset"), 3)
        self.assertEqual(code, 1)

    def test_a_repository_with_none_of_them_says_so(self):
        m = load(repositories="a", remove=True)
        code, summary, _ = run_main(m, Account())
        self.assertIn("- Holds none of these rulesets.\n", summary)
        self.assertEqual(code, 0)

    def test_unreadable_rulesets_fail_the_run(self):
        m = load(repositories="a", remove=True)
        routes = base_routes()
        routes["rulesets"] = (403, {"message": "Forbidden"})
        code, summary, _ = run_main(m, Account(routes=routes))
        self.assertIn("- ❌ could not read rulesets: 403 Forbidden\n", summary)
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
