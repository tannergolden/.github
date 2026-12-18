"""The five rulesets Branch Protection sets: created, kept in line, and left alone where they should
be."""

import copy
import unittest

from fake_api import (
    DEFAULT_BRANCH,
    DOT_GITHUB,
    OWNER,
    Fake,
    area,
    base_routes,
    in_line_rulesets,
    load,
    needs_yq,
    repo,
)


def routes_with(rulesets):
    routes = base_routes()
    routes["rulesets"] = (200, rulesets)
    return routes


def by_name(rulesets):
    return {ruleset["name"]: ruleset for ruleset in rulesets}


class RulesetsInLine(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_saved_rulesets_that_match_change_nothing(self):
        fake = Fake(routes_with(in_line_rulesets(self.m)))
        run = area(self.m, fake, repo(self.m), "rulesets")
        self.assertEqual(run.changes, [])
        self.assertEqual(run.errors, [])
        self.assertEqual(fake.writes(), [])

    def test_missing_rulesets_are_created_with_one_signature_note(self):
        run = area(self.m, Fake(), repo(self.m), "rulesets")
        self.assertEqual(
            run.changes,
            [
                "Would create ruleset 'Integration'",
                "Would create ruleset 'Preview'",
                "Would create ruleset 'Release'",
                "Would create ruleset 'Experimental'",
                "Would create ruleset 'Release tags'",
            ],
        )
        signature_notes = [n for n in run.notes if "Verified commits" in n]
        self.assertEqual(len(signature_notes), 1, run.notes)

    def test_without_required_checks_the_status_checks_rule_is_left_out(self):
        run = area(self.m, Fake(), repo(self.m), "rulesets")
        self.assertIn(
            "no workflow on the default branch reports a required check, so the rulesets leave "
            "the status checks rule out",
            run.notes,
        )
        for ruleset in self.m.desired_rulesets([], 1, True):
            types = {rule["type"] for rule in ruleset["rules"]}
            self.assertNotIn("required_status_checks", types, ruleset["name"])

    def test_no_ruleset_requires_a_branch_to_be_up_to_date(self):
        wanted = self.m.desired_rulesets(["secret-scan / Gitleaks"], 1, True)
        rules = [
            (ruleset["name"], rule)
            for ruleset in wanted
            for rule in ruleset["rules"]
            if rule["type"] == "required_status_checks"
        ]
        self.assertEqual([name for name, _ in rules], ["Integration", "Preview", "Release"])
        for name, rule in rules:
            self.assertFalse(rule["parameters"]["strict_required_status_checks_policy"], name)
        integration = by_name(wanted)["Integration"]
        saved = copy.deepcopy(integration)
        for rule in saved["rules"]:
            if rule["type"] == "required_status_checks":
                rule["parameters"]["strict_required_status_checks_policy"] = True
        merged = self.m.merge_ruleset(saved, integration)
        self.assertEqual(merged, integration)

    def test_unreadable_rulesets_are_a_note_not_a_change(self):
        routes = base_routes()
        routes["rulesets"] = (403, {"message": "Upgrade to GitHub Pro"})
        run = area(self.m, Fake(routes), repo(self.m, public=False), "rulesets")
        self.assertEqual(run.changes, [])
        self.assertEqual(len(run.notes), 1)
        self.assertTrue(
            run.notes[0].startswith("could not read rulesets (403 Upgrade to GitHub Pro)")
        )

    def test_a_failed_list_of_rulesets_is_an_error_and_changes_nothing(self):
        for answer in [
            (502, {"message": "Server Error"}),
            # Only a private repository's 403 means its plan has no rulesets.
            (403, {"message": "You have exceeded a secondary rate limit"}),
        ]:
            with self.subTest(answer=answer):
                m = load(apply=True)
                routes = base_routes()
                routes["rulesets"] = answer
                fake = Fake(routes)
                run = area(m, fake, repo(m), "rulesets")
                self.assertEqual(fake.writes(), [])
                self.assertEqual(
                    run.errors,
                    [
                        "could not read rulesets, so they stay as they are: "
                        f"{answer[0]} {answer[1]['message']}"
                    ],
                )
                self.assertEqual(run.notes, [])

    def test_a_ruleset_that_cannot_be_read_leaves_every_ruleset(self):
        # Taken for missing, the run would create it again beside the one GitHub holds.
        m = load(apply=True)
        fake = Fake(routes_with(in_line_rulesets(m)))
        get = fake.get

        def get_or_fail(path, accept=None):
            if path == f"repos/{OWNER}/x/rulesets/1":
                return 502, {"message": "Server Error"}
            return get(path, accept)

        fake.get = get_or_fail
        run = area(m, fake, repo(m), "rulesets")
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            [
                "could not read rulesets, so they stay as they are: 502 Server Error for "
                "'Integration'"
            ],
        )

    def test_a_ruleset_deleted_since_the_list_is_created_again(self):
        m = load(apply=True)
        fake = Fake(routes_with(in_line_rulesets(m)))
        get = fake.get

        def get_or_gone(path, accept=None):
            if path == f"repos/{OWNER}/x/rulesets/1":
                return 404, {"message": "Not Found"}
            return get(path, accept)

        fake.get = get_or_gone
        run = area(m, fake, repo(m), "rulesets")
        self.assertEqual(run.errors, [])
        self.assertEqual(fake.writes(), [("POST", f"repos/{OWNER}/x/rulesets")])

    def test_a_failed_read_of_codeql_default_setup_leaves_the_rulesets(self):
        # Taken for no language, it would create the integration ruleset without code scanning.
        m = load(apply=True)
        routes = base_routes()
        routes["code-scanning/default-setup"] = (502, {"message": "Server Error"})
        fake = Fake(routes)
        run = area(m, fake, repo(m), "rulesets")
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            [
                "could not read CodeQL default setup, so the rulesets stay as they are: 502 "
                "Server Error"
            ],
        )

    @needs_yq
    def test_a_shared_workflow_that_cannot_be_read_leaves_the_rulesets(self):
        # Its job names are the checks its caller reports, so without them the checks are unknown.
        m = load(apply=True)
        caller = (
            "on:\n  pull_request:\njobs:\n  baseline-checks:\n"
            f"    uses: {DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc\n"
        )
        routes = base_routes()
        shared = "contents/.github/workflows/baseline-checks.yml"
        routes[shared] = (502, {"message": "Server Error"})
        files = {f"{OWNER}/x/.github/workflows/pr.yml@{DEFAULT_BRANCH}": caller}
        fake = Fake(routes, files=files)
        run = area(m, fake, repo(m), "rulesets")
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            [
                f"could not read .github/workflows/baseline-checks.yml from {DOT_GITHUB} at abc, "
                "so the rulesets stay as they are: 502 Server Error"
            ],
        )


class ReleaseTags(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_only_the_admin_role_bypasses_the_tag_and_integration_rulesets(self):
        admin = [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
        bypass = {r["name"]: r["bypass_actors"] for r in self.m.desired_rulesets([], 1, True)}
        self.assertEqual(
            bypass,
            {
                "Integration": admin,
                "Preview": [],
                "Release": [],
                "Experimental": [],
                "Release tags": admin,
            },
        )

    def test_a_tag_ruleset_saved_without_the_bypass_is_updated(self):
        saved = in_line_rulesets(self.m)
        by_name(saved)["Release tags"]["bypass_actors"] = []
        run = area(self.m, Fake(routes_with(saved)), repo(self.m), "rulesets")
        self.assertEqual(run.changes, ["Would update ruleset 'Release tags'"])


class RulesetsKeepWhatTheRepositoryAdded(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.saved = in_line_rulesets(self.m)
        named = by_name(self.saved)
        named["Release"]["rules"] += [
            {"type": "required_linear_history"},
            {"type": "code_scanning", "parameters": {}},
        ]
        named["Experimental"]["rules"] += [{"type": "non_fast_forward"}]
        named["Integration"]["rules"] += [{"type": "creation"}]
        self.run_ = area(self.m, Fake(routes_with(self.saved)), repo(self.m), "rulesets")

    def test_rules_branch_protection_rules_out_are_removed(self):
        self.assertIn("Would update ruleset 'Release'", self.run_.changes)
        self.assertIn(
            "ruleset 'Release' held code_scanning, required_linear_history, which Branch "
            "Protection rules out, so the run removes it",
            self.run_.notes,
        )
        merged = self.m.merge_ruleset(
            by_name(self.saved)["Release"], by_name(self.m.desired_rulesets([], 1, True))["Release"]
        )
        self.assertTrue(
            {r["type"] for r in merged["rules"]}.isdisjoint(
                {"required_linear_history", "code_scanning"}
            )
        )

    def test_experimental_keeps_deletion_as_its_one_rule(self):
        self.assertIn("Would update ruleset 'Experimental'", self.run_.changes)
        self.assertIn(
            "ruleset 'Experimental' held non_fast_forward, which Branch Protection rules out, so "
            "the run removes it",
            self.run_.notes,
        )

    def test_a_rule_the_repository_added_stays(self):
        self.assertNotIn("Would update ruleset 'Integration'", self.run_.changes)
        self.assertIn(
            "ruleset 'Integration' also holds creation, which the repository added and the "
            "run keeps",
            self.run_.notes,
        )


class MergeRuleset(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def checks(self, ruleset):
        for rule in ruleset["rules"]:
            if rule["type"] == "required_status_checks":
                return [c["context"] for c in rule["parameters"]["required_status_checks"]]
        return None

    def test_extra_required_checks_are_kept(self):
        want = by_name(self.m.desired_rulesets(["lint"], 1, False))["Integration"]
        have = copy.deepcopy(want)
        have["rules"][1]["parameters"]["required_status_checks"].append(
            {"context": "e2e", "integration_id": 15368}
        )
        self.assertEqual(self.checks(self.m.merge_ruleset(have, want)), ["lint", "e2e"])

    def test_a_higher_approval_count_is_kept_where_approvals_are_required(self):
        want = by_name(self.m.desired_rulesets([], 2, False))["Integration"]
        have = copy.deepcopy(want)
        have["rules"][0]["parameters"]["required_approving_review_count"] = 3
        merged = self.m.merge_ruleset(have, want)
        self.assertEqual(merged["rules"][0]["parameters"]["required_approving_review_count"], 3)

    def test_an_approval_count_is_dropped_for_one_maintainer(self):
        want = by_name(self.m.desired_rulesets([], 1, False))["Integration"]
        have = copy.deepcopy(want)
        have["rules"][0]["parameters"]["required_approving_review_count"] = 3
        merged = self.m.merge_ruleset(have, want)
        self.assertEqual(merged["rules"][0]["parameters"]["required_approving_review_count"], 0)

    def test_a_required_check_no_workflow_reports_is_named(self):
        saved = in_line_rulesets(self.m, checks=["gone"])
        run = area(self.m, Fake(routes_with(saved)), repo(self.m), "rulesets")
        self.assertIn(
            "ruleset 'Integration' requires gone, which no workflow on the default branch "
            "reports, so a pull request waits on it: rename or remove it",
            run.notes,
        )


@needs_yq
class StaleChecks(unittest.TestCase):
    """A check a ruleset requires is stale where no job of a workflow that runs on pull requests
    reports it, whether the run or the repository added it to the ruleset."""

    WORKFLOWS = {
        "calls": f"""on:
  pull_request:
jobs:
  baseline-checks:
    uses: {DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc
  preview:
    uses: ./.github/workflows/preview.yml
  deploy:
    strategy:
      matrix:
        site: [docs, app]
    uses: ./.github/workflows/deploy.yml
  scan:
    name: Scan ${{{{ matrix.part }}}}
    strategy:
      matrix:
        part: [one, two]
    uses: {DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc
""",
        "jobs": """on:
  pull_request:
jobs:
  lint:
    runs-on: ubuntu-24.04
    steps: []
  e2e:
    name: End to end
    runs-on: ubuntu-24.04
    steps: []
  unit:
    strategy:
      matrix:
        python: ${{ fromJSON(vars.PYTHON_VERSIONS) }}
    runs-on: ubuntu-24.04
    steps: []
""",
        "docs": """on:
  pull_request:
    paths: [docs/**]
jobs:
  links:
    runs-on: ubuntu-24.04
    steps: []
""",
    }

    def setUp(self):
        self.m = load()
        self.files = {
            f"{OWNER}/x/.github/workflows/{name}.yml@{DEFAULT_BRANCH}": text
            for name, text in self.WORKFLOWS.items()
        }
        # Since the rulesets were saved, the shared workflow has renamed its job Gitleaks.
        self.files[f"{DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc"] = (
            "jobs:\n  secret-scan:\n    name: Secret scan\n"
            "    runs-on: ubuntu-24.04\n    steps: []\n"
        )

    def stale_notes(self, *added):
        """The run's notes on stale checks, where the rulesets require the checks the run finds and
        the checks ADDED."""
        saved = in_line_rulesets(self.m, checks=["baseline-checks / Secret scan", "lint", *added])
        run = area(self.m, Fake(routes_with(saved), files=self.files), repo(self.m), "rulesets")
        return [note for note in run.notes if "no workflow on the default branch reports" in note]

    def test_a_check_the_repository_added_that_its_job_reports_is_not_stale(self):
        self.assertEqual(self.stale_notes("End to end"), [])

    def test_a_check_the_run_does_not_name_is_not_stale_where_a_job_reports_it(self):
        # A filtered workflow reports on the pull requests it runs on, a job with a matrix from an
        # expression reports under its name with its values after it, and the jobs of a workflow
        # the run does not read report under the calling job's name.
        self.assertEqual(self.stale_notes("links", "unit (3.12)", "preview / Build site"), [])

    def test_a_calling_job_with_a_matrix_reports_its_values_in_a_form_the_run_cannot_know(self):
        # GitHub writes the calling job's matrix into its half of each check's name: in brackets
        # after a name that holds no matrix value, and filled in where the name holds one.
        self.assertEqual(self.stale_notes("deploy (docs) / Upload", "Scan one / Secret scan"), [])

    def test_a_check_no_job_reports_is_stale_whoever_added_it(self):
        # The shared job's old name, a job's ID where it reports under its name, and a calling
        # job's name alone.
        self.assertIn(
            "ruleset 'Integration' requires baseline-checks / Gitleaks, e2e, preview, which no "
            "workflow on the default branch reports, so a pull request waits on it: rename or "
            "remove it",
            self.stale_notes("baseline-checks / Gitleaks", "e2e", "preview"),
        )


class Maintainers(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def pull_request_rule(self, run):
        body = next(
            body
            for method, path, body in run.api.calls
            if method == "POST" and path.endswith("/rulesets") and body["name"] == "Integration"
        )
        return body["rules"][0]["parameters"]

    def test_two_maintainers_need_each_others_approval(self):
        routes = base_routes()
        people = [{"type": "User", "permissions": {"push": True}}] * 2
        routes["collaborators"] = (200, people + [{"type": "Bot", "permissions": {"push": True}}])
        m = load(apply=True)
        run = area(m, Fake(routes), repo(m), "rulesets")
        rule = self.pull_request_rule(run)
        self.assertEqual(rule["required_approving_review_count"], 1)
        self.assertTrue(rule["require_code_owner_review"])
        self.assertTrue(rule["require_last_push_approval"])

    def test_unreadable_collaborators_count_as_one_maintainer(self):
        routes = base_routes()
        routes["collaborators"] = (403, {"message": "Forbidden"})
        m = load(apply=True)
        run = area(m, Fake(routes), repo(m), "rulesets")
        self.assertEqual(self.pull_request_rule(run)["required_approving_review_count"], 0)
        self.assertTrue(
            any(n.startswith("could not count maintainers") for n in run.notes), run.notes
        )

    def test_unreadable_collaborators_leave_a_saved_rulesets_reviews(self):
        # The count is unknown, so a saved ruleset keeps the approval two maintainers need, while
        # one the run creates gets one maintainer's reviews.
        m = load(apply=True)
        saved = by_name(in_line_rulesets(m, maintainers=2))["Integration"]
        routes = routes_with([saved])
        routes["collaborators"] = (403, {"message": "Forbidden"})
        fake = Fake(routes)
        run = area(m, fake, repo(m), "rulesets")
        self.assertEqual(fake.writes(), [("POST", f"repos/{OWNER}/x/rulesets")] * 4)
        created = {body["name"]: body for method, _, body in fake.calls if method == "POST"}
        preview = created["Preview"]["rules"][0]["parameters"]
        self.assertEqual(preview["required_approving_review_count"], 0)
        self.assertIn(
            "could not count maintainers (403 Forbidden), so a ruleset the run creates gets one "
            "maintainer's reviews and the existing ones keep theirs",
            run.notes,
        )

    def test_collaborators_that_fail_otherwise_leave_the_rulesets(self):
        # Counted as one maintainer, two maintainers' rulesets would lose their approval.
        m = load(apply=True)
        routes = routes_with(in_line_rulesets(m, maintainers=2))
        routes["collaborators"] = (502, {"message": "Server Error"})
        fake = Fake(routes)
        run = area(m, fake, repo(m), "rulesets")
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            ["could not count maintainers, so the rulesets stay as they are: 502 Server Error"],
        )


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
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, setup)
        fake = Fake(routes, files=files)
        run = area(m, fake, repo(m), "rulesets")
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
        self.saved = in_line_rulesets(self.m, codeql=True)

    def test_a_repository_gone_private_loses_the_codeql_rule(self):
        run = area(self.m, Fake(routes_with(self.saved)), repo(self.m, public=False), "rulesets")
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
        run = area(self.m, Fake(routes), repo(self.m), "rulesets")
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
        run = area(self.m, Fake(routes_with(self.saved)), repo(self.m, public=False), "rulesets")
        self.assertNotIn("Would update ruleset 'Integration'", run.changes)
        self.assertNotIn(self.NOTE, run.notes)
        self.assertIn(
            "ruleset 'Integration' also holds code_scanning, which the repository added and the "
            "run keeps",
            run.notes,
        )


class Archiving(unittest.TestCase):
    """Branch Protection's archive steps disable some rulesets before Archived becomes the
    default branch."""

    def setUp(self):
        self.m = load()
        saved = [r for r in in_line_rulesets(self.m) if r["name"] != "Release"]
        for ruleset in saved:
            if ruleset["name"] in ("Preview", "Experimental"):
                ruleset["enforcement"] = "disabled"
        self.routes = routes_with(saved)

    def test_disabled_rulesets_stay_disabled_and_missing_ones_are_not_made(self):
        run = area(self.m, Fake(self.routes), repo(self.m, default="Archived"), "rulesets")
        self.assertEqual(run.changes, [])
        self.assertEqual(
            sorted(n for n in run.notes if "stays disabled" in n),
            [
                "ruleset 'Experimental' stays disabled while Archived is the default branch",
                "ruleset 'Preview' stays disabled while Archived is the default branch",
            ],
        )

    def test_outside_archiving_a_disabled_ruleset_is_switched_back_on(self):
        run = area(self.m, Fake(self.routes), repo(self.m), "rulesets")
        self.assertEqual(
            sorted(run.changes),
            [
                "Would create ruleset 'Release'",
                "Would update ruleset 'Experimental'",
                "Would update ruleset 'Preview'",
            ],
        )


if __name__ == "__main__":
    unittest.main()
