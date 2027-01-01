"""Rulesets the run did not make: which ones a note names, and which ones the run leaves."""

import unittest

from fake_api import DEFAULT_BRANCH, OWNER, Fake, area, base_routes, in_line_rulesets, load, repo


def routes_with(rulesets):
    return {**base_routes(), "rulesets": (200, rulesets)}


class OtherRulesets(unittest.TestCase):
    """GitHub applies every active ruleset of a branch at once, so the run names each one it did
    not make that holds a branch its own hold, and leaves it. A ruleset under one of the run's
    names is the run's only where it guards one of the same branches or tags."""

    BESIDE = (
        "applies beside the run's own on each branch both hold, the stricter rule winning: delete "
        "it where the run's replace it"
    )
    OWN = (
        "names none of the branches or tags the run's own of that name does, so the run leaves it "
        "and makes none: rename it"
    )

    def notes(self, *others, public=True, name="Mine", rules=(), apply=False, **more):
        """The run's notes on a ruleset beside its own, saved with the fields each of OTHERS
        gives, and what the run writes."""
        saved = in_line_rulesets(codeql=public)
        for number, other in enumerate(others, 90):
            include, exclude = other.pop("include"), other.pop("exclude", [])
            other = {
                "id": number,
                "name": name,
                "target": "branch",
                "enforcement": "active",
                "conditions": {"ref_name": {"include": include, "exclude": exclude}},
                "rules": list(rules),
                **other,
            }
            saved = [ruleset for ruleset in saved if ruleset["name"] != other["name"]] + [other]
        fake = Fake(routes_with(saved))
        run = area(load(apply=apply), fake, repo(public=public, **more), "rulesets")
        self.assertEqual(run.errors, [])
        said = [n for n in run.notes if "of its own" in n or f"'{name}'" in n]
        return said, fake.writes()

    def test_one_that_holds_a_branch_the_run_s_own_hold_is_named_and_left(self):
        for include in (
            ["refs/heads/Preview", "refs/heads/gh-pages"],
            ["~ALL"],
            ["~DEFAULT_BRANCH"],
            ["refs/heads/Re*"],
            ["refs/heads/**/Development"],
            ["refs/heads/?elease"],
        ):
            with self.subTest(include=include):
                said, writes = self.notes({"include": include}, apply=True)
                self.assertEqual((said, writes), ([f"ruleset 'Mine' {self.BESIDE}"], []))

    def test_one_that_holds_none_of_them_is_not_named(self):
        for other in (
            {"include": ["refs/heads/release/*", "refs/heads/gh-pages"]},
            {"include": ["refs/heads/*/*", "refs/*"]},
            {"include": []},
            {"include": ["refs/heads/Preview"], "enforcement": "disabled"},
            {"include": ["~ALL"], "target": "tag"},
            {"include": ["refs/heads/Re*"], "exclude": ["refs/heads/Release"]},
        ):
            with self.subTest(other=dict(other)):
                self.assertEqual(self.notes(other), ([], []))

    def test_its_checks_that_nothing_reports_are_named_too(self):
        rules = [
            {
                "type": "required_status_checks",
                "parameters": {
                    "required_status_checks": [
                        {"context": "old lint", "integration_id": 15368},
                        {"context": "codecov/patch", "integration_id": 254},
                    ]
                },
            }
        ]
        for public, which, checks in (
            (True, "ruleset 'Mine'", "old lint"),
            (False, "a ruleset of its own", "1 check"),
        ):
            with self.subTest(public=public):
                said, _ = self.notes(
                    {"include": ["refs/heads/Release"]}, public=public, rules=rules
                )
                self.assertEqual(
                    said,
                    [
                        f"{which} requires {checks}, which no workflow on the default branch "
                        f"reports, so a pull request waits on it, and {self.BESIDE}"
                    ],
                )

    def test_one_under_a_name_of_the_run_s_that_guards_other_refs_is_left(self):
        # Taken for the run's own, an apply would move it off the branches it guards.
        for name, target, include, more in (
            ("Release", "branch", ["refs/heads/release/*"], ""),
            ("Release tags", "tag", ["refs/tags/v*"], ""),
            ("Preview", "branch", ["~ALL"], ", or delete it where the run's would replace it"),
        ):
            with self.subTest(name=name):
                said, writes = self.notes(
                    {"include": include, "target": target}, name=name, apply=True
                )
                self.assertEqual(
                    (said, writes), ([f"ruleset '{name}' {self.OWN}{more}, then run again"], [])
                )

    def test_one_under_a_name_of_the_run_s_that_guards_the_same_is_corrected(self):
        # The default branch is the same branch by its own name as by ~DEFAULT_BRANCH.
        for name, include, default in (
            ("Release", ["refs/heads/Release", "refs/heads/main"], DEFAULT_BRANCH),
            ("Integration", ["refs/heads/main"], "main"),
            ("Release", ["~DEFAULT_BRANCH"], "Release"),
        ):
            with self.subTest(name=name, include=include):
                said, writes = self.notes(
                    {"include": include}, name=name, apply=True, default=default
                )
                self.assertEqual((said, writes), ([], [("PUT", f"repos/{OWNER}/x/rulesets/90")]))


if __name__ == "__main__":
    unittest.main()
