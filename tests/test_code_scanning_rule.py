"""The code scanning rule: when the Integration ruleset requires CodeQL, and when it goes."""

import unittest

from fake_api import (
    DEFAULT_BRANCH,
    OWNER,
    Fake,
    area,
    base_routes,
    files,
    in_line_rulesets,
    load,
    repo,
)
from fake_gh import needs_yq

CODEQL = """on:
  pull_request:
  push:
jobs:
  analyze:
    runs-on: ubuntu-24.04
    steps:
      - uses: github/codeql-action/init@abc
      - uses: github/codeql-action/analyze@abc
"""


def routes_with(rulesets):
    return {**base_routes(), "rulesets": (200, rulesets)}


def no_rulesets():
    """The answers for a repository no run has set up."""
    return routes_with([])


def by_name(rulesets):
    return {ruleset["name"]: ruleset for ruleset in rulesets}


class CodeScanningRule(unittest.TestCase):
    """A public repository's integration ruleset requires code scanning once CodeQL has found a
    language, which default setup does in its first analysis, after the run that turns it on."""

    NOTE = (
        "CodeQL default setup has found no language yet, so Integration leaves out code scanning: "
        "start another run once CodeQL's first analysis has finished (Branch Protection)"
    )

    def run_with(self, setup, files=None):
        """The run, and the rule types of the integration ruleset it creates."""
        m = load(apply=True)
        routes = no_rulesets()
        routes["code-scanning/default-setup"] = (200, setup)
        fake = Fake(routes, files=files)
        run = area(m, fake, repo(), "rulesets")
        integration = next(
            body
            for method, _, body in fake.calls
            if method == "POST" and body.get("name") == "Integration"
        )
        return run, {rule["type"] for rule in integration["rules"]}

    def test_default_setup_with_no_language_yet_says_to_run_again(self):
        for setup in (
            {"state": "configured", "languages": []},
            {"state": "not-configured", "languages": []},
        ):
            with self.subTest(setup=setup):
                run, rules = self.run_with(setup)
                self.assertNotIn("code_scanning", rules)
                self.assertIn(self.NOTE, run.notes)

    def test_a_language_found_adds_the_rule_with_no_note(self):
        run, rules = self.run_with({"state": "configured", "languages": ["python"]})
        self.assertIn("code_scanning", rules)
        self.assertNotIn(self.NOTE, run.notes)

    @needs_yq
    def test_a_codeql_workflow_off_pull_requests_waits_for_no_analysis(self):
        # Default setup stays off beside the workflow, so no first analysis would add the rule.
        codeql = """on: push
jobs:
  analyze:
    runs-on: ubuntu-24.04
    steps:
      - uses: github/codeql-action/init@abc
      - uses: github/codeql-action/analyze@abc
"""
        files = {f"{OWNER}/x/.github/workflows/codeql.yml@{DEFAULT_BRANCH}": codeql}
        run, rules = self.run_with({"state": "not-configured", "languages": []}, files)
        self.assertEqual(run.errors, [])
        self.assertNotIn("code_scanning", rules)
        self.assertNotIn(self.NOTE, run.notes)


class CodeScanningRuleWithoutCodeQL(unittest.TestCase):
    """Where CodeQL analyses no pull request, as in a private repository, Integration loses the
    code scanning rule the run set for CodeQL alone, but keeps one the repository set."""

    NOTE = (
        "ruleset 'Integration' held code_scanning for CodeQL, which analyses none of the "
        "repository's pull requests, so the run removes it"
    )

    def setUp(self):
        self.m = load()
        # Saved while CodeQL analysed each pull request, so Integration requires code scanning.
        self.saved = in_line_rulesets(codeql=True)

    def test_a_repository_gone_private_loses_the_codeql_rule(self):
        run = area(self.m, Fake(routes_with(self.saved)), repo(public=False), "rulesets")
        self.assertIn("Would update ruleset 'Integration'", run.changes)
        self.assertIn(self.NOTE, run.notes)
        self.assertEqual([note for note in run.notes if "also holds" in note], [])
        merged = self.m.merge_ruleset(
            by_name(self.saved)["Integration"],
            by_name(self.m.desired_rulesets([], 1, False))["Integration"],
        )
        self.assertNotIn("code_scanning", {rule["type"] for rule in merged["rules"]})

    def test_a_public_repository_whose_codeql_has_no_language_loses_it_too(self):
        routes = routes_with(self.saved)
        routes["code-scanning/default-setup"] = (200, {"state": "configured", "languages": []})
        run = area(self.m, Fake(routes), repo(), "rulesets")
        self.assertIn("Would update ruleset 'Integration'", run.changes)
        self.assertIn(self.NOTE, run.notes)

    def test_code_scanning_the_repository_set_for_another_tool_too_stays(self):
        rule = next(
            rule
            for rule in by_name(self.saved)["Integration"]["rules"]
            if rule["type"] == "code_scanning"
        )
        rule["parameters"]["code_scanning_tools"].append(
            {"tool": "Semgrep", "security_alerts_threshold": "none", "alerts_threshold": "errors"}
        )
        run = area(self.m, Fake(routes_with(self.saved)), repo(public=False), "rulesets")
        self.assertNotIn("Would update ruleset 'Integration'", run.changes)
        self.assertNotIn(self.NOTE, run.notes)
        self.assertIn(
            "ruleset 'Integration' also holds code_scanning, which the repository added and the "
            "run keeps",
            run.notes,
        )


class DefaultSetupLanguages(unittest.TestCase):
    """Without a CodeQL workflow, the rule waits until default setup has found a language."""

    def setUp(self):
        self.m = load()

    def languages(self, setup):
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, setup)
        return self.m.Repository(Fake(routes), repo(), "x").codeql_languages()

    def test_configured_with_a_language(self):
        self.assertIs(self.languages({"state": "configured", "languages": ["python"]}), True)

    def test_configured_with_no_language_yet(self):
        self.assertIs(self.languages({"state": "configured", "languages": []}), False)

    def test_not_configured(self):
        self.assertIs(self.languages({"state": "not-configured", "languages": ["python"]}), False)

    @needs_yq
    def test_a_codeql_workflow_on_pull_requests_earns_the_code_scanning_rule(self):
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        run = self.m.Repository(Fake(routes, files=files(codeql=CODEQL)), repo(), "x")
        self.assertIs(run.codeql_languages(), True)


if __name__ == "__main__":
    unittest.main()
