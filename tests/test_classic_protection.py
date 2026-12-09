"""Classic branch protection is named only where it really holds a branch.

GitHub lists a branch a ruleset covers as protected too, so the script asks each listed branch for
its classic protection, which answers 404 where only rulesets hold it.
"""

import unittest

from fake_api import Fake, area, base_routes, load, repo


class ClassicProtection(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def run_with(self, protected, classic):
        routes = base_routes()
        routes["branches"] = (200, [{"name": name} for name in protected])
        for name in classic:
            routes[f"branches/{name.replace('/', '%2F')}/protection"] = (200, {"url": "x"})
        fake = Fake(routes)
        run = area(self.m, fake, repo(self.m), "rulesets")
        return [n for n in run.notes if "classic" in n], fake

    def test_branches_held_only_by_rulesets_are_not_named(self):
        notes, _ = self.run_with(["Development", "Experimental", "Preview", "Release"], [])
        self.assertEqual(notes, [])

    def test_each_branch_with_classic_protection_is_named_once(self):
        notes, _ = self.run_with(
            ["Development", "Experimental", "hotfix/x"], ["Development", "hotfix/x"]
        )
        self.assertEqual(
            notes,
            [
                "classic branch protection still holds Development, hotfix/x: convert it to a "
                "ruleset, then delete it (Branch Protection)"
            ],
        )

    def test_a_branch_name_with_a_slash_is_quoted(self):
        _, fake = self.run_with(["hotfix/x"], [])
        asked = [path for _, path, _ in fake.calls if path.endswith("/protection")]
        self.assertEqual(asked, ["repos/tannergolden/x/branches/hotfix%2Fx/protection"])

    def test_no_protected_branch_asks_nothing_more(self):
        _, fake = self.run_with([], [])
        self.assertFalse(any(path.endswith("/protection") for _, path, _ in fake.calls))


if __name__ == "__main__":
    unittest.main()
