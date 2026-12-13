"""main(): which repositories a run reads, what its summary and log say, and how it exits."""

import unittest

from fake_api import OWNER, Account, base_routes, in_line_labels, in_line_rulesets, load, run_main

OURS = ("Integration", "Preview", "Release", "Experimental", "Release tags")


def remove_routes():
    routes = base_routes()
    names = OURS + ("Mine",)
    routes["rulesets"] = (
        200,
        [
            {"id": n, "name": name, "target": "branch", "rules": []}
            for n, name in enumerate(names, 1)
        ],
    )
    return routes


def repository_sections(summary):
    return [line[4:] for line in summary.splitlines() if line.startswith("### ")]


class Scope(unittest.TestCase):
    def test_every_repository_runs_when_none_is_named(self):
        m = load()
        code, summary, _ = run_main(m, Account(m))
        self.assertEqual(
            repository_sections(summary),
            [f"{OWNER}/b", f"{OWNER}/a", "private repository 1", "Set by hand"],
        )
        self.assertNotIn("Only the repositories", summary)
        self.assertEqual(code, 0)

    def test_named_repositories_limit_the_run(self):
        m = load(repositories=f"{OWNER}/a, private repository 1")
        account = Account(m)
        code, summary, _ = run_main(m, account)
        self.assertEqual(
            repository_sections(summary), [f"{OWNER}/a", "private repository 1", "Set by hand"]
        )
        self.assertIn("Only the repositories the run named: 2 of 3.", summary)
        self.assertFalse(any(f"{OWNER}/b" in path for _, path, _ in account.fake.calls))
        self.assertEqual(code, 0)

    def test_a_bare_name_matches_in_any_case(self):
        m = load(repositories="B")
        code, summary, _ = run_main(m, Account(m))
        self.assertEqual(repository_sections(summary), [f"{OWNER}/b", "Set by hand"])
        self.assertEqual(code, 0)

    def test_a_name_that_matches_nothing_stops_before_any_read(self):
        m = load(repositories=f"{OWNER}/a, nope")
        account = Account(m)
        code, summary, _ = run_main(m, account)
        self.assertIsInstance(code, str)
        self.assertIn("names none of the account's repositories: nope.", code)
        self.assertIn("Nothing was read or changed", code)
        self.assertFalse(any(path.startswith("repos/") for _, path, _ in account.fake.calls))
        self.assertEqual(summary, "")


class Summary(unittest.TestCase):
    def test_a_dry_run_says_so_and_lists_what_is_set_by_hand(self):
        m = load()
        code, summary, _ = run_main(m, Account(m, names=("a",), private=()))
        self.assertTrue(
            summary.startswith("## Repository settings\n\nDry run: nothing was changed.\n")
        )
        for line in m.BY_HAND:
            self.assertIn(f"- {line}\n", summary)
        # A dry run that only lists changes passes: only an error fails it.
        self.assertEqual(code, 0)

    def test_an_applied_run_says_so(self):
        m = load(apply=True)
        code, summary, _ = run_main(m, Account(m, names=("a",), private=()))
        self.assertTrue(summary.startswith("## Repository settings\n\nApplied.\n"))
        self.assertEqual(code, 0)

    def test_a_repository_in_line_says_so_and_the_run_passes(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = (200, in_line_rulesets(m))
        routes["labels"] = (200, in_line_labels(m))
        code, summary, _ = run_main(m, Account(m, names=("a",), private=(), routes=routes))
        section = summary.split(f"### {OWNER}/a\n\n", 1)[1].split("\n\n", 1)[0]
        # The fake repository has no workflows, so this note is the one line left.
        self.assertEqual(
            section,
            "- ⚠️ no workflow on the default branch reports a required check, so the rulesets "
            "leave the status checks rule out",
        )
        self.assertEqual(code, 0)

    def test_archived_repositories_and_forks_are_skipped_unread(self):
        m = load()
        account = Account(
            m, names=("old", "copy"), private=(), skipped={"old": "archived", "copy": "fork"}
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
        code, summary, log = run_main(m, Account(m, failing=("a",)))
        self.assertEqual(code, 1)
        self.assertIn(f"### {OWNER}/a\n\n- ❌ could not read it (0)", summary)
        self.assertIn(f"### {OWNER}/b\n", summary)
        self.assertIn("### private repository 1\n", summary)
        self.assertIn(f"::error title=Repository settings::{OWNER}/a: could not read it (0)", log)

    def test_without_a_token_nothing_is_read(self):
        m = load()
        account = Account(m)
        code, summary, _ = run_main(m, account, token="")
        self.assertIn("holds no REPOSITORY_SETTINGS_TOKEN", code)
        self.assertEqual(account.fake.calls, [])
        self.assertEqual(summary, "")


class PrivateNames(unittest.TestCase):
    """Run logs are public, so a private repository is named only by its number."""

    def setUp(self):
        self.m = load()
        _, self.summary, self.log = run_main(
            self.m, Account(self.m, names=("b", "secret"), private=("secret",))
        )

    def test_the_summary_uses_its_number(self):
        self.assertIn("### private repository 1\n", self.summary)
        self.assertNotIn("secret", self.summary)

    def test_its_names_are_masked_before_anything_else_is_printed(self):
        lines = self.log.splitlines()
        self.assertEqual(lines[:2], [f"::add-mask::{OWNER}/secret", "::add-mask::secret"])
        self.assertNotIn("secret", "\n".join(lines[2:]))


class RemoveRulesets(unittest.TestCase):
    def test_a_dry_run_lists_only_the_five_rulesets_the_run_creates(self):
        m = load(repositories="a", remove=True)
        account = Account(m, routes=remove_routes())
        code, summary, _ = run_main(m, account)
        for name in OURS:
            self.assertIn(f"- Would delete ruleset '{name}'\n", summary)
        self.assertNotIn("Mine", summary)
        self.assertIn("Removing the rulesets this workflow creates", summary)
        self.assertNotIn("Set by hand", summary)
        self.assertEqual(account.fake.writes(), [])
        self.assertEqual(code, 0)

    def test_it_reads_no_other_setting(self):
        m = load(repositories="a", remove=True)
        account = Account(m, routes=remove_routes())
        run_main(m, account)
        read = sorted({path for _, path, _ in account.fake.calls})
        self.assertEqual(
            read,
            [f"repos/{OWNER}/a", f"repos/{OWNER}/a/rulesets?includes_parents=false&per_page=100"],
        )

    def test_applying_deletes_only_those_five(self):
        m = load(repositories="a", remove=True, apply=True)
        account = Account(m, routes=remove_routes())
        code, summary, _ = run_main(m, account)
        deleted = sorted(
            path.rsplit("/", 1)[1]
            for path in (p for meth, p in account.fake.writes() if meth == "DELETE")
        )
        self.assertEqual(deleted, ["1", "2", "3", "4", "5"])
        self.assertEqual({meth for meth, _ in account.fake.writes()}, {"DELETE"})
        self.assertEqual(summary.count("- Did delete ruleset"), 5)
        self.assertEqual(code, 0)

    def test_a_repository_with_none_of_them_says_so(self):
        m = load(repositories="a", remove=True)
        code, summary, _ = run_main(m, Account(m))
        self.assertIn("- Holds none of these rulesets.\n", summary)
        self.assertEqual(code, 0)

    def test_unreadable_rulesets_fail_the_run(self):
        m = load(repositories="a", remove=True)
        routes = base_routes()
        routes["rulesets"] = (403, {"message": "Forbidden"})
        code, summary, _ = run_main(m, Account(m, routes=routes))
        self.assertIn("- ❌ could not read rulesets: 403 Forbidden\n", summary)
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
