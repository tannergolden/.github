"""Remove the rulesets, and the list of what it would delete: which rulesets go, which stay, and
what the next run still knows."""

import unittest

from fake_api import (
    OWNER,
    Account,
    Fake,
    area,
    base_routes,
    in_line_rulesets,
    load,
    repo,
    run_main,
)

OURS = {ruleset["name"] for ruleset in in_line_rulesets()}
MINE = {"id": 6, "name": "Mine", "rules": []}  # one of the repository's own


def routes_with(rulesets):
    return {**base_routes(), "rulesets": (200, rulesets)}


class RemoveRulesets(unittest.TestCase):
    """Remove the rulesets deletes the rulesets the run creates except Release tags, which shows
    the next run that the repository was set up."""

    def test_a_dry_run_lists_only_the_four_rulesets_it_removes(self):
        m = load(repositories="a", remove=True)
        account = Account(routes=routes_with(in_line_rulesets() + [MINE]))
        code, summary, _ = run_main(m, account)
        for name in OURS - {"Release tags"}:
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
        account = Account(routes=routes_with(in_line_rulesets() + [MINE]))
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
        account = Account(routes=routes_with(in_line_rulesets() + [MINE]))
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
        routes = routes_with(in_line_rulesets() + [MINE])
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
        account = Account(routes=routes_with(in_line_rulesets() + [MINE]))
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
        code, summary, _ = run_main(m, Account(routes=routes_with([])))
        self.assertIn("- Holds none of these rulesets.\n", summary)
        self.assertEqual(code, 0)

    def test_unreadable_rulesets_fail_the_run(self):
        m = load(repositories="a", remove=True)
        routes = base_routes()
        routes["rulesets"] = (403, {"message": "Forbidden"})
        code, summary, _ = run_main(m, Account(routes=routes))
        self.assertIn("- ❌ could not read rulesets: 403 Forbidden\n", summary)
        self.assertEqual(code, 1)

    def test_a_removal_knows_the_default_branch_by_its_own_name(self):
        saved = in_line_rulesets()[:3]
        saved[0]["conditions"]["ref_name"]["include"] = ["refs/heads/main"]
        saved[2]["conditions"]["ref_name"]["include"] = ["~DEFAULT_BRANCH"]
        for default, deleted in (("main", [1, 2]), ("Release", [2, 3])):
            with self.subTest(default=default):
                fake = Fake(routes_with(saved))
                area(load(apply=True), fake, repo(default=default), "remove_rulesets")
                self.assertEqual(
                    fake.writes(), [("DELETE", f"repos/{OWNER}/x/rulesets/{n}") for n in deleted]
                )

    def test_after_remove_the_rulesets_an_opening_by_hand_stays_open(self):
        # The removal leaves Release tags, which shows the next run that the repository was set up.
        m = load(apply=True)
        saved = in_line_rulesets()
        routes = base_routes()
        routes["rulesets"] = (200, saved)
        removal = Fake(routes)
        area(m, removal, repo(), "remove_rulesets")
        deleted = {
            path.rsplit("/", 1)[1] for method, path in removal.writes() if method == "DELETE"
        }
        routes["rulesets"] = (200, [r for r in saved if str(r["id"]) not in deleted])
        run = area(m, Fake(routes), repo(open_pull_requests=True), "features_and_merging")
        self.assertEqual(run.changes, [])
        self.assertIn(
            "lets everyone open pull requests, which the run takes as set by hand and leaves: "
            "limit it by hand if it was not (Repository Settings)",
            run.notes,
        )


if __name__ == "__main__":
    unittest.main()
