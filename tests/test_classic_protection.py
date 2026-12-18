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

    def test_a_failed_list_of_protected_branches_is_a_note(self):
        # Taken for no protected branch, it would hide classic protection that still holds.
        routes = base_routes()
        routes["branches"] = (502, {"message": "Server Error"})
        run = area(self.m, Fake(routes), repo(self.m), "rulesets")
        self.assertIn("could not check for classic branch protection (502 Server Error)", run.notes)

    def test_a_branch_whose_protection_cannot_be_read_is_a_note(self):
        # A private repository's branch names are its own, so its note counts them.
        for public, said, held in (
            (True, "hotfix/x", "Development"),
            (False, "1 branch", "1 branch"),
        ):
            with self.subTest(public=public):
                routes = base_routes()
                routes["branches"] = (200, [{"name": "Development"}, {"name": "hotfix/x"}])
                routes["branches/Development/protection"] = (200, {"url": "x"})
                routes["branches/hotfix%2Fx/protection"] = (502, {"message": "Server Error"})
                run = area(self.m, Fake(routes), repo(self.m, public=public), "rulesets")
                self.assertEqual(
                    [n for n in run.notes if "classic" in n],
                    [
                        f"classic branch protection still holds {held}: convert it to a ruleset, "
                        "then delete it (Branch Protection)",
                        f"could not check {said} for classic branch protection (502 Server Error)",
                    ],
                )


if __name__ == "__main__":
    unittest.main()
