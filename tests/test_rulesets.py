"""The five rulesets Branch Protection sets: created, kept in line, and left alone where they should
be."""

import copy
import itertools
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_api import (
    DEFAULT_BRANCH,
    DOT_GITHUB,
    OWNER,
    STALE,
    UNNAMED,
    Fake,
    area,
    base_routes,
    branch_protection,
    in_line_rulesets,
    load,
    needs_yq,
    repo,
)
from fake_gh import FAKE_GH, route


def routes_with(rulesets):
    routes = base_routes()
    routes["rulesets"] = (200, rulesets)
    return routes


def by_name(rulesets):
    return {ruleset["name"]: ruleset for ruleset in rulesets}


def in_any_order(rulesets):
    """RULESETS with each one's rules sorted by type, since every rule of a ruleset applies
    whatever their order."""
    return [{**r, "rules": sorted(r["rules"], key=lambda rule: rule["type"])} for r in rulesets]


class RulesetsAsBranchProtectionSetsThem(unittest.TestCase):
    """What the run writes to every repository's rulesets, against Branch Protection's rulesets as
    fake_api writes them out, so a change to any rule fails here before an owner's run applies
    it everywhere."""

    def test_each_ruleset_is_the_one_branch_protection_sets(self):
        m = load()
        for maintainers, checks, codeql in itertools.product(
            (1, 2, 3), ((), ("baseline-checks / Secret scan", "lint")), (True, False)
        ):
            with self.subTest(maintainers=maintainers, checks=checks, codeql=codeql):
                self.assertEqual(
                    in_any_order(m.desired_rulesets(list(checks), maintainers, codeql)),
                    in_any_order(branch_protection(checks, maintainers, codeql)),
                )

    def test_a_run_creates_each_ruleset_as_branch_protection_sets_it(self):
        # A public repository with one maintainer, whose pull requests CodeQL analyses, and with
        # no workflow that reports a check.
        m = load(apply=True)
        fake = Fake()
        area(m, fake, repo(), "rulesets")
        created = [body for method, _, body in fake.calls if method == "POST"]
        self.assertEqual(in_any_order(created), in_any_order(branch_protection()))

    def test_a_ruleset_saved_by_an_earlier_run_lets_its_branch_be_created(self):
        # An earlier run refused the first push to a branch whose required checks report only on
        # pull requests. An apply changes that alone, once in each ruleset that requires checks.
        saved = in_line_rulesets(("lint",))
        for ruleset in saved:
            for rule in ruleset["rules"]:
                if rule["type"] == "required_status_checks":
                    rule["parameters"]["do_not_enforce_on_create"] = False
        workflow = {"on": {"pull_request": None}, "jobs": {"lint": {"runs-on": "x", "steps": []}}}
        files = {f"{OWNER}/x/.github/workflows/ci.yml@{DEFAULT_BRANCH}": workflow}
        fake = Fake(routes_with(saved), files=files)
        area(load(apply=True), fake, repo(), "rulesets")
        put = [body for method, _, body in fake.calls if method == "PUT"]
        wanted = branch_protection(("lint",))[:3]
        self.assertEqual(in_any_order(put), in_any_order(wanted))

    def test_a_ruleset_edited_by_hand_in_any_part_the_run_sets_is_put_back(self):
        # A repository whose lint job reports a check on pull requests, with Integration as the run
        # saved it, then edited by hand in one part the run compares.
        workflow = {"on": {"pull_request": None}, "jobs": {"lint": {"runs-on": "x", "steps": []}}}
        files = {f"{OWNER}/x/.github/workflows/ci.yml@{DEFAULT_BRANCH}": workflow}

        def rule(ruleset, kind):
            return next(r for r in ruleset["rules"] if r["type"] == kind)["parameters"]

        def branches(ruleset):
            ruleset["conditions"]["ref_name"]["include"].remove("refs/heads/Experimental")

        def check_from_any_app(ruleset):
            check = rule(ruleset, "required_status_checks")["required_status_checks"][0]
            del check["integration_id"]

        def scanning_threshold(ruleset):
            tool = rule(ruleset, "code_scanning")["code_scanning_tools"][0]
            tool["security_alerts_threshold"] = "medium_or_higher"

        def target(ruleset):
            ruleset["target"] = "tag"

        m = load()
        fake = Fake(routes_with(in_line_rulesets(("lint",))), files=files)
        self.assertEqual(area(m, fake, repo(), "rulesets").changes, [])
        wanted = by_name(branch_protection(("lint",)))["Integration"]
        tool = '[{"alerts_threshold": "none", "security_alerts_threshold": "%s", "tool": "CodeQL"}]'
        high, medium = tool % "high_or_higher", tool % "medium_or_higher"
        for edit, said in (
            (branches, "also targets refs/heads/Experimental"),
            (check_from_any_app, "takes lint from GitHub Actions only"),
            (scanning_threshold, f"code_scanning_tools {high}, not {medium}"),
            (target, "target branch, not tag"),
        ):
            with self.subTest(edit=edit.__name__):
                saved = in_line_rulesets(("lint",))
                edit(saved[0])
                m = load()
                run = area(m, Fake(routes_with(saved), files=files), repo(), "rulesets")
                self.assertEqual(
                    run.changes,
                    [
                        "Would update ruleset 'Integration'",
                        f"Would set in ruleset 'Integration': {said}",
                    ],
                )
                m = load(apply=True)
                fake = Fake(routes_with(saved), files=files)
                area(m, fake, repo(), "rulesets")
                self.assertEqual(fake.writes(), [("PUT", f"repos/{OWNER}/x/rulesets/1")])
                put = [body for method, _, body in fake.calls if method == "PUT"]
                self.assertEqual(in_any_order(put), in_any_order([wanted]))


class RequiredCheckJobs(unittest.TestCase):
    """The universal workflows' jobs whose checks the rulesets require, written out here as
    Branch Protection's Required Checks lists them, so dropping or adding one fails here before an
    owner's run applies it to every repository."""

    def test_the_rulesets_require_each_shared_check_branch_protection_lists(self):
        self.assertEqual(
            load().CHECK_JOBS,
            {
                # Secret scanning, Workflow lint and Hygiene.
                "baseline-checks": {"secret-scan", "workflow-lint", "hygiene"},
                # Prose lint and License check. Merge conflict only labels a pull request.
                "content-checks": {"prose-lint", "license-check"},
                # Dependency review.
                "dependency-review": {"review"},
                # The sign-off check, Commit lint, which a release up to v1.0.0-rc.3 runs as the
                # job commit-lint, and Branch flow.
                "pull-request-checks": {
                    "sign-off",
                    "conventional-commits",
                    "commit-lint",
                    "branch-flow",
                },
            },
        )


class RulesetsInLine(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_saved_rulesets_that_match_change_nothing(self):
        fake = Fake(routes_with(in_line_rulesets()))
        run = area(self.m, fake, repo(), "rulesets")
        self.assertEqual(run.changes, [])
        self.assertEqual(run.errors, [])
        self.assertEqual(fake.writes(), [])

    def test_missing_rulesets_are_created_with_one_signature_note(self):
        run = area(self.m, Fake(), repo(), "rulesets")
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
        run = area(self.m, Fake(), repo(), "rulesets")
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
        run = area(self.m, Fake(routes), repo(public=False), "rulesets")
        self.assertEqual(run.changes, [])
        # No ruleset keeps automatic deletion from taking a promotion's branch, so the note says so.
        self.assertEqual(
            run.notes,
            [
                "could not read rulesets (403 Upgrade to GitHub Pro); a private repository needs "
                "GitHub Pro for them, and follows Branch Protection without enforcement, so "
                "GitHub deletes Preview or Experimental when a promotion from it merges: restore "
                "the branch from its pull request"
            ],
        )

    def test_a_failed_list_of_rulesets_is_an_error_and_changes_nothing(self):
        for answer, public in [
            ((502, {"message": "Server Error"}), True),
            # Only a private repository's 403 means its plan has no rulesets.
            ((403, {"message": "You have exceeded a secondary rate limit"}), True),
            ((502, {"message": "Server Error"}), False),
        ]:
            with self.subTest(answer=answer, public=public):
                m = load(apply=True)
                routes = base_routes()
                routes["rulesets"] = answer
                fake = Fake(routes)
                run = area(m, fake, repo(public=public), "rulesets")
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
        # Taken for missing, the run would create it again beside the one GitHub holds. A private
        # repository's own rulesets are its own, so its error names none.
        for public, which in ((True, "'Integration'"), (False, "one of them")):
            with self.subTest(public=public):
                m = load(apply=True)
                fake = Fake(routes_with(in_line_rulesets()))
                get = fake.get

                def get_or_fail(path, accept=None, get=get):
                    if path == f"repos/{OWNER}/x/rulesets/1":
                        return 502, {"message": "Server Error"}
                    return get(path, accept)

                fake.get = get_or_fail
                run = area(m, fake, repo(public=public), "rulesets")
                self.assertEqual(fake.writes(), [])
                self.assertEqual(
                    run.errors,
                    [
                        "could not read rulesets, so they stay as they are: 502 Server Error for "
                        f"{which}"
                    ],
                )

    def test_a_ruleset_deleted_since_the_list_is_created_again(self):
        m = load(apply=True)
        fake = Fake(routes_with(in_line_rulesets()))
        get = fake.get

        def get_or_gone(path, accept=None):
            if path == f"repos/{OWNER}/x/rulesets/1":
                return 404, {"message": "Not Found"}
            return get(path, accept)

        fake.get = get_or_gone
        run = area(m, fake, repo(), "rulesets")
        self.assertEqual(run.errors, [])
        self.assertEqual(fake.writes(), [("POST", f"repos/{OWNER}/x/rulesets")])

    def test_a_failed_read_of_codeql_default_setup_leaves_the_rulesets(self):
        # Taken for no language, it would create the integration ruleset without code scanning.
        m = load(apply=True)
        routes = base_routes()
        routes["code-scanning/default-setup"] = (502, {"message": "Server Error"})
        fake = Fake(routes)
        run = area(m, fake, repo(), "rulesets")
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
        run = area(m, fake, repo(), "rulesets")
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
        saved = in_line_rulesets()
        by_name(saved)["Release tags"]["bypass_actors"] = []
        run = area(self.m, Fake(routes_with(saved)), repo(), "rulesets")
        self.assertEqual(
            run.changes,
            [
                "Would update ruleset 'Release tags'",
                "Would set in ruleset 'Release tags': adds 1 to the bypass list",
            ],
        )


class WhatARulesetWriteSets(unittest.TestCase):
    """A report names what an apply would set in each ruleset, so an owner sees a gate or a
    loosening before it lands. A check or rule that goes has a line of its own."""

    WORKFLOW = {
        "on": {"pull_request": None},
        "jobs": {name: {"runs-on": "x", "steps": []} for name in ("lint", "test")},
    }

    def lines(self, saved, public=True, apply=False, failures=None):
        """The lines of a run over the rulesets SAVED that say what it sets."""
        files = {f"{OWNER}/x/.github/workflows/ci.yml@{DEFAULT_BRANCH}": self.WORKFLOW}
        fake = Fake(routes_with(saved), files=files, write_failures=failures)
        run = area(load(apply=apply), fake, repo(public=public), "rulesets")
        return [line for line in run.changes if " set in " in line]

    def edited(self, public=True):
        """The rulesets in line, but for Integration, edited by hand in most parts at once."""
        saved = in_line_rulesets(("lint", "test"), codeql=public)
        ruleset = by_name(saved)["Integration"]
        ruleset["enforcement"] = "disabled"
        refs = ruleset["conditions"]["ref_name"]
        refs["include"].remove("refs/heads/Experimental")
        refs["include"].append("refs/heads/more")
        refs["exclude"] = ["refs/heads/a", "refs/heads/b"]
        ruleset["bypass_actors"] = [
            {"actor_id": 7, "actor_type": "Integration", "bypass_mode": "always"}
        ]
        ruleset["rules"] = [rule for rule in ruleset["rules"] if rule["type"] != "deletion"]
        rules = {rule["type"]: rule.get("parameters") for rule in ruleset["rules"]}
        rules["pull_request"]["required_approving_review_count"] = 2
        rules["required_status_checks"]["strict_required_status_checks_policy"] = True
        checks = rules["required_status_checks"]["required_status_checks"]
        checks[:] = [{"context": "lint"}]
        return saved

    def test_every_part_a_write_changes_is_named(self):
        for public, more, experimental, excluded, added, tied in (
            (True, "refs/heads/more", "refs/heads/Experimental", "refs/heads/a, refs/heads/b")
            + ("test", "lint"),
            (False, "1 branch", "1 branch", "2 branches", "1 check", "1 check"),
        ):
            with self.subTest(public=public):
                self.assertEqual(
                    self.lines(self.edited(public), public=public),
                    [
                        "Would set in ruleset 'Integration': enforcement active, not disabled; no "
                        f"longer targets {more}; also targets {experimental}; no longer excludes "
                        f"{excluded}; adds 1 to the bypass list; takes 1 off the bypass list; adds "
                        "deletion; required_approving_review_count 0, not 2; requires "
                        f"{added}; takes {tied} from GitHub Actions only; "
                        "strict_required_status_checks_policy false, not true"
                    ],
                )

    def test_a_created_ruleset_s_line_names_only_the_checks_it_requires(self):
        for public, checks in ((True, "lint, test"), (False, "2 checks")):
            with self.subTest(public=public):
                self.assertEqual(
                    self.lines([], public=public),
                    [
                        f"Would set in ruleset '{name}': requires {checks}"
                        for name in ("Integration", "Preview", "Release")
                    ],
                )

    def test_a_private_repository_s_tags_are_counted_as_tags(self):
        saved = in_line_rulesets(("lint", "test"), codeql=False)
        by_name(saved)["Release tags"]["conditions"]["ref_name"]["include"].append("refs/tags/x")
        self.assertEqual(
            self.lines(saved, public=False),
            ["Would set in ruleset 'Release tags': no longer targets 1 tag"],
        )

    def test_a_write_github_refuses_sets_nothing(self):
        saved = self.edited()
        number = by_name(saved)["Integration"]["id"]
        for refused in (False, True):
            with self.subTest(refused=refused):
                failures = {("PUT", f"rulesets/{number}"): (422, {"message": "No"})}
                lines = self.lines(saved, apply=True, failures=failures if refused else None)
                self.assertEqual(
                    [line.split(":")[0] for line in lines],
                    [] if refused else ["Did set in ruleset 'Integration'"],
                )


class RulesetsKeepWhatTheRepositoryAdded(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.saved = in_line_rulesets()
        named = by_name(self.saved)
        named["Release"]["rules"] += [
            {"type": "required_linear_history"},
            {"type": "code_scanning", "parameters": {}},
        ]
        named["Experimental"]["rules"] += [{"type": "non_fast_forward"}]
        named["Integration"]["rules"] += [{"type": "creation"}]
        self.run_ = area(self.m, Fake(routes_with(self.saved)), repo(), "rulesets")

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

    def test_integration_and_preview_lose_what_branch_protection_rules_out(self):
        # Linear history would refuse a promotion's merge commit, and a missing analysis would hold
        # a promotion. The code scanning rule names no tool, so only its ruleset rules it out.
        m = load(apply=True)
        saved = in_line_rulesets()
        named = by_name(saved)
        named["Integration"]["rules"] += [{"type": "required_linear_history"}]
        named["Preview"]["rules"] += [
            {"type": "required_linear_history"},
            {"type": "code_scanning", "parameters": {}},
        ]
        fake = Fake(routes_with(saved))
        run = area(m, fake, repo(), "rulesets")
        self.assertEqual(
            run.changes, ["Did update ruleset 'Integration'", "Did update ruleset 'Preview'"]
        )
        for name, held in (
            ("Integration", "required_linear_history"),
            ("Preview", "code_scanning, required_linear_history"),
        ):
            self.assertIn(
                f"ruleset '{name}' held {held}, which Branch Protection rules out, so the run "
                "removes it",
                run.notes,
            )
        updated = [body for method, _, body in fake.calls if method == "PUT"]
        wanted = by_name(branch_protection())
        self.assertEqual(
            in_any_order(updated), in_any_order([wanted["Integration"], wanted["Preview"]])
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
        saved = in_line_rulesets(checks=["gone"])
        run = area(self.m, Fake(routes_with(saved)), repo(), "rulesets")
        self.assertIn(
            f"ruleset 'Integration' requires gone, {STALE}",
            run.notes,
        )

    def test_a_required_check_of_another_app_is_not_called_stale(self):
        # Another app reports it, which the run cannot see. One with no source counts as before.
        saved = in_line_rulesets(checks=["coverage"])
        for ruleset in saved:
            for rule in ruleset["rules"]:
                if rule["type"] == "required_status_checks":
                    rule["parameters"]["required_status_checks"] = [
                        {"context": "codecov/patch", "integration_id": 254},
                        {"context": "coverage"},
                    ]
        run = area(self.m, Fake(routes_with(saved)), repo(), "rulesets")
        self.assertEqual(
            [note for note in run.notes if "requires" in note],
            [
                f"ruleset '{name}' requires coverage, {STALE}"
                for name in ("Integration", "Preview", "Release")
            ],
        )

    def test_a_status_checks_rule_left_requiring_nothing_goes(self):
        # With no workflow, the run wants no status checks rule, and keeps one as the repository's
        # only while it requires a check the run does not remove.
        m = load(apply=True)
        fake = Fake(routes_with(in_line_rulesets(checks=["lint"])))
        run = area(m, fake, repo(), "rulesets")
        self.assertIn(
            "Did remove lint from ruleset 'Integration', since no job on the default branch "
            "reports it in a run that counts for a pull request",
            run.changes,
        )
        updated = {body["name"]: body for method, _, body in fake.calls if method == "PUT"}
        self.assertEqual(sorted(updated), ["Integration", "Preview", "Release"])
        for name, body in updated.items():
            types = {rule["type"] for rule in body["rules"]}
            self.assertNotIn("required_status_checks", types, name)
        self.assertEqual([n for n in run.notes if "held" in n or "also holds" in n], [])


@needs_yq
class StaleChecks(unittest.TestCase):
    """A check a ruleset requires is stale where no job reports it in a run GitHub counts for a
    required check, whether the run or the repository added it to the ruleset."""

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
        saved = in_line_rulesets(checks=["baseline-checks / Secret scan", "lint", *added])
        run = area(self.m, Fake(routes_with(saved), files=self.files), repo(), "rulesets")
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
            f"ruleset 'Integration' requires baseline-checks / Gitleaks, e2e, preview, {STALE}",
            self.stale_notes("baseline-checks / Gitleaks", "e2e", "preview"),
        )


@needs_yq
class RemoveStaleChecks(unittest.TestCase):
    """An apply removes a check no job reports where the run could have set it: one from GitHub
    Actions named lint, test or build, or '<calling job> / <job>' where the calling job still calls
    a shared workflow or the job is one a ruleset requires from it. A job's check counts only from
    a workflow on an event GitHub counts for a required check, such as push or pull_request. While
    the run cannot name every check a job reports, it removes none, and says which job it cannot
    name."""

    SHARED = f"{DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc"
    CI = f"{OWNER}/x/.github/workflows/ci.yml@{DEFAULT_BRANCH}"
    MORE = f"{OWNER}/x/.github/workflows/more.yml@{DEFAULT_BRANCH}"
    WORKFLOW = f"""on:
  pull_request:
jobs:
  baseline-checks:
    uses: {DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc
  preview:
    uses: ./.github/workflows/preview.yml
  test:
    strategy:
      matrix:
        python: ['3.13']
    runs-on: ubuntu-24.04
    steps: []
"""
    # The checks the jobs report, which the rulesets require.
    REPORTED = ["baseline-checks / Secret scan", "test (3.13)"]
    # Checks no job reports that an earlier run could have set: the shared job before it was
    # renamed Secret scan, the calling job before it was renamed baseline-checks, a matrix value
    # since dropped, and a job since deleted.
    REMOVED = ["baseline-checks / Gitleaks", "checks / Secret scan", "lint", "test (3.12)"]
    # Checks no job reports under names the run never gives, which the warning names.
    KEPT = ["deploy / Upload", "e2e"]
    WARNING = f"ruleset 'Integration' requires build, deploy / Upload, e2e, {STALE}"
    # A workflow's jobs, which report on a pull request's head commit where a push to its branch
    # runs them, say, but count for no required check from a run on schedule or workflow_dispatch.
    ELSEWHERE = f"""jobs:
  lint:
    runs-on: ubuntu-24.04
    steps: []
  baseline-checks:
    uses: {DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc
"""
    # A job whose checks the run cannot name, as the note names it, and the file that holds it.
    UNNAMED = {
        "a matrix from an expression": (
            "the job unit in .github/workflows/more.yml",
            MORE,
            """on:
  pull_request:
jobs:
  unit:
    strategy:
      matrix:
        python: ${{ fromJSON(vars.PYTHON_VERSIONS) }}
    runs-on: ubuntu-24.04
    steps: []
""",
        ),
        "an expression in a job's name": (
            "the job smoke in .github/workflows/more.yml",
            MORE,
            """on:
  pull_request:
jobs:
  smoke:
    name: Smoke ${{ github.event_name }}
    runs-on: ubuntu-24.04
    steps: []
""",
        ),
        "a calling job with a matrix": (
            "the job deploy in .github/workflows/more.yml",
            MORE,
            """on:
  pull_request:
jobs:
  deploy:
    strategy:
      matrix:
        site: [docs, app]
    uses: ./.github/workflows/deploy.yml
""",
        ),
        "an expression in a job's name on a push": (
            "the job smoke in .github/workflows/more.yml",
            MORE,
            """on: push
jobs:
  smoke:
    name: Smoke ${{ github.ref_name }}
    runs-on: ubuntu-24.04
    steps: []
""",
        ),
        "an expression in a shared job's name": (
            "the job docs that the job baseline-checks in .github/workflows/checks.yml calls",
            SHARED,
            "jobs:\n  secret-scan:\n    name: Secret scan\n    runs-on: ubuntu-24.04\n"
            "    steps: []\n  docs:\n    name: Docs ${{ inputs.part }}\n"
            "    runs-on: ubuntu-24.04\n    steps: []\n",
        ),
    }

    def setUp(self):
        self.files = {
            f"{OWNER}/x/.github/workflows/checks.yml@{DEFAULT_BRANCH}": self.WORKFLOW,
            self.SHARED: (
                "jobs:\n  secret-scan:\n    name: Secret scan\n"
                "    runs-on: ubuntu-24.04\n    steps: []\n"
            ),
        }

    def saved(self, codeql=True, more=()):
        """The rulesets as an earlier run saved them, requiring the checks REPORTED, REMOVED, KEPT
        and MORE from GitHub Actions, and build from any source, which a person added."""
        checks = self.REPORTED + self.REMOVED + self.KEPT + list(more)
        saved = in_line_rulesets(checks=checks, codeql=codeql)
        for ruleset in saved:
            for rule in ruleset["rules"]:
                if rule["type"] == "required_status_checks":
                    rule["parameters"]["required_status_checks"].append({"context": "build"})
        return saved

    def report(self, files, more=()):
        """A run that only reports, where the default branch or .github also holds FILES, by key,
        and the rulesets also require the checks MORE."""
        m = load()
        fake = Fake(routes_with(self.saved(more=more)), files={**self.files, **files})
        return area(m, fake, repo(), "rulesets")

    def would_remove(self, checks):
        return (
            f"Would remove {', '.join(checks)} from ruleset 'Integration', since no job on the "
            "default branch reports them in a run that counts for a pull request"
        )

    def test_a_report_names_each_check_an_apply_would_remove(self):
        m = load()
        fake = Fake(routes_with(self.saved()), files=self.files)
        run = area(m, fake, repo(), "rulesets")
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.changes,
            [
                line
                for name in ("Integration", "Preview", "Release")
                for line in (
                    f"Would update ruleset '{name}'",
                    f"Would remove {', '.join(self.REMOVED)} from ruleset '{name}', since no "
                    "job on the default branch reports them in a run that counts for a pull "
                    "request",
                )
            ],
        )
        # The warning names only the checks the run keeps.
        self.assertIn(self.WARNING, run.notes)

    def test_an_apply_removes_them_and_keeps_every_other_check(self):
        m = load(apply=True)
        fake = Fake(routes_with(self.saved()), files=self.files)
        run = area(m, fake, repo(), "rulesets")
        self.assertEqual(run.errors, [])
        required = {
            body["name"]: sorted(
                (check["context"], check.get("integration_id"))
                for rule in body["rules"]
                if rule["type"] == "required_status_checks"
                for check in rule["parameters"]["required_status_checks"]
            )
            for method, _, body in fake.calls
            if method == "PUT"
        }
        left = sorted([(c, m.ACTIONS_APP) for c in self.REPORTED + self.KEPT] + [("build", None)])
        self.assertEqual(required, {"Integration": left, "Preview": left, "Release": left})
        self.assertIn(
            f"Did remove {', '.join(self.REMOVED)} from ruleset 'Release', since no job on the "
            "default branch reports them in a run that counts for a pull request",
            run.changes,
        )

    def test_a_failed_update_removes_no_check_and_says_so(self):
        m = load(apply=True)
        refused = {("PUT", "rulesets/1"): (422, {"message": "Validation Failed"})}
        fake = Fake(routes_with(self.saved()), files=self.files, write_failures=refused)
        run = area(m, fake, repo(), "rulesets")
        self.assertEqual([line for line in run.changes if "'Integration'" in line], [])
        self.assertEqual(run.errors, ["update ruleset 'Integration': 422 Validation Failed"])

    def test_a_job_that_drops_its_matrix_leaves_none_of_its_checks(self):
        plain = "on: pull_request\njobs:\n  test:\n    runs-on: x\n    steps: []\n"
        fake = Fake(
            routes_with(in_line_rulesets(checks=["test", "test (3.12)"])), files={self.CI: plain}
        )
        run = area(load(), fake, repo(), "rulesets")
        self.assertIn(
            "Would remove test (3.12) from ruleset 'Integration', since no job on the default "
            "branch reports it in a run that counts for a pull request",
            run.changes,
        )

    def test_another_app_s_check_of_a_removed_name_stays(self):
        saved = in_line_rulesets(checks=["lint", "test"])
        for ruleset in saved:
            for rule in ruleset["rules"]:
                if rule["type"] == "required_status_checks":
                    rule["parameters"]["required_status_checks"].append(
                        {"context": "test", "integration_id": 254}
                    )
        lint = "on: pull_request\njobs:\n  lint:\n    runs-on: x\n    steps: []\n"
        m = load(apply=True)
        fake = Fake(routes_with(saved), files={self.CI: lint})
        area(m, fake, repo(), "rulesets")
        left = [
            [(check["context"], check["integration_id"]) for check in checks]
            for method, _, body in fake.calls
            if method == "PUT"
            for rule in body["rules"]
            if rule["type"] == "required_status_checks"
            for checks in [rule["parameters"]["required_status_checks"]]
        ]
        self.assertEqual(left, [[("lint", m.ACTIONS_APP), ("test", 254)]] * 3)

    def test_a_private_repository_s_line_counts_the_checks(self):
        m = load()
        fake = Fake(routes_with(self.saved(codeql=False)), files=self.files)
        run = area(m, fake, repo(public=False), "rulesets")
        self.assertIn(
            "Would remove 4 checks from ruleset 'Integration', since no job on the default "
            "branch reports them in a run that counts for a pull request",
            run.changes,
        )
        named = [line for line in run.changes if any(check in line for check in self.REMOVED)]
        self.assertEqual(named, [])

    def test_a_job_name_that_cannot_be_expanded_removes_nothing(self):
        stale = ", ".join(sorted(self.REMOVED + self.KEPT + ["build"]))
        why_not = (
            "reports a check under a name the run cannot work out, so an apply removes none of the "
            "checks no job reports: remove each by hand only where nothing else, such as another "
            "app, reports it"
        )
        for why, (job, key, text) in self.UNNAMED.items():
            with self.subTest(why=why):
                m = load(apply=True)
                fake = Fake(routes_with(self.saved()), files={**self.files, key: text})
                run = area(m, fake, repo(), "rulesets")
                self.assertEqual(fake.writes(), [])
                self.assertEqual(run.changes, [])
                self.assertIn(f"ruleset 'Integration' requires {stale}, {STALE}", run.notes)
                # One note says which job keeps the run from removing them.
                self.assertEqual([n for n in run.notes if why_not in n], [f"{job} {why_not}"])
        # A private repository's workflow files and jobs are its own.
        m = load()
        _, key, text = self.UNNAMED["an expression in a job's name"]
        fake = Fake(routes_with(self.saved(codeql=False)), files={**self.files, key: text})
        run = area(m, fake, repo(public=False), "rulesets")
        self.assertEqual([n for n in run.notes if why_not in n], [f"a job {why_not}"])

    def test_a_name_with_its_expression_as_written_goes_though_a_job_s_name_holds_one(self):
        # An earlier run required the calling job's name as its workflow writes it, which no job
        # that runs reports. A name with the expression filled in was added by hand, so it stays.
        raw = "chk-${{ inputs.a }} / Secret scan"
        caller = f"""on: [pull_request]
jobs:
  checks:
    name: chk-${{{{ inputs.a }}}}
    uses: {self.SHARED}
"""
        for public, others in ((True, []), (True, ["lint"]), (False, [])):
            with self.subTest(public=public, others=others):
                m = load(apply=True)
                saved = in_line_rulesets(checks=[raw, "chk-1 / Secret scan"], codeql=public)
                for ruleset in saved:
                    for rule in ruleset["rules"]:
                        if rule["type"] == "required_status_checks":
                            # The run cannot tell whether another app reports its own.
                            rule["parameters"]["required_status_checks"] += [
                                {"context": raw, "integration_id": 254},
                                *({"context": c, "integration_id": 15368} for c in others),
                            ]
                # Only a shared job whose check a ruleset requires is one it leaves out.
                shared = self.files[self.SHARED] + "  links:\n    name: Links\n    steps: []\n"
                fake = Fake(routes_with(saved), files={self.SHARED: shared, self.CI: caller})
                run = area(m, fake, repo(public=public), "rulesets")
                self.assertEqual(run.errors, [])
                required = [
                    [(c["context"], c["integration_id"]) for c in rule["parameters"][rule["type"]]]
                    for method, _, body in fake.calls
                    if method == "PUT"
                    for rule in body["rules"]
                    if rule["type"] == "required_status_checks"
                ]
                left = [("chk-1 / Secret scan", 15368), (raw, 254), *((c, 15368) for c in others)]
                self.assertEqual(required, [left] * 3)
                self.assertIn(
                    f"Did remove {raw if public else '1 check'} from ruleset 'Release', since no "
                    "job on the default branch reports it in a run that counts for a pull request",
                    run.changes,
                )
                left_out = "Secret scan" if public else "1 check"
                self.assertIn(f"requires none of them ({left_out}):", "\n".join(run.notes))
                self.assertEqual(
                    [note.split(" by hand")[0] for note in run.notes if "removes none" in note],
                    [
                        "the job checks in .github/workflows/ci.yml reports a check under a name "
                        "the run cannot work out, so an apply removes none of the other checks no "
                        "job reports: remove each"
                    ]
                    * len(others),
                )

    def test_a_job_name_that_cannot_be_expanded_needs_no_note_where_nothing_would_go(self):
        m = load()
        _, key, text = self.UNNAMED["an expression in a job's name"]
        fake = Fake(
            routes_with(in_line_rulesets(checks=self.REPORTED)), files={**self.files, key: text}
        )
        run = area(m, fake, repo(), "rulesets")
        self.assertEqual(run.notes, [])

    def test_a_job_keeps_its_check_only_on_an_event_github_counts(self):
        # A run on a push to a pull request's branch reports on its head commit too, and its call
        # to the shared workflow names the same checks as the pull request's, so the shared job's
        # old name still goes. GitHub counts no check from a run on schedule or workflow_dispatch
        # for a required one, and a workflow that only other workflows call reports under their
        # calling jobs' names alone, so lint goes there.
        for on, kept in (
            ("push", ["lint"]),
            ("[pull_request_review, pull_request_target]", ["lint"]),
            ("[deployment, deployment_status]", ["lint"]),
            ("[workflow_dispatch]", []),
            ("{schedule: [{cron: '0 6 * * *'}]}", []),
            ("workflow_call", []),
        ):
            with self.subTest(on=on):
                run = self.report({self.CI: f"on: {on}\n{self.ELSEWHERE}"})
                removed = [check for check in self.REMOVED if check not in kept]
                self.assertIn(self.would_remove(removed), run.changes)
                self.assertIn(self.WARNING, run.notes)

    def test_a_shared_call_on_a_push_alone_sets_no_check(self):
        # Only a workflow that runs on pull requests sets what the rulesets require and the names
        # the run gives, so a push's call to the shared workflow adds no required check, nor a note
        # on its calling job's matrix, and a check under that job's name that no job reports
        # stays, with the warning.
        push = f"on: push\njobs:\n  push-checks:\n    uses: {self.SHARED}\n"
        matrix = (
            "on: push\njobs:\n  push-checks:\n    strategy:\n      matrix:\n        os: [a, b]\n"
            f"    uses: {self.SHARED}\n"
        )
        for why, workflow in (("a call", push), ("a calling job with a matrix", matrix)):
            with self.subTest(why=why):
                m = load()
                run = m.Repository(Fake(files={**self.files, self.CI: workflow}), repo(), "x")
                self.assertEqual(run.required_checks(), self.REPORTED)
                self.assertEqual(run.notes, [])
        run = self.report({self.CI: push}, more=["push-checks / Gitleaks"])
        self.assertIn(self.would_remove(self.REMOVED), run.changes)
        self.assertIn(
            "ruleset 'Integration' requires build, deploy / Upload, e2e, push-checks / Gitleaks, "
            + STALE,
            run.notes,
        )

    def test_a_shared_workflow_read_as_holding_no_jobs_changes_nothing(self):
        # A shared workflow always holds jobs, so one that comes back empty or without them is a
        # read gone wrong, never a workflow whose checks no job reports.
        class Empty(Fake):
            def _read(self, path):
                return (200, None) if "baseline-checks.yml" in path else super()._read(path)

        for why, answers, hub in (
            ("an empty file", Empty, ""),
            ("no jobs", Fake, "on: workflow_call\n"),
            ("jobs that are no mapping", Fake, "jobs: [secret-scan]\n"),
        ):
            with self.subTest(why=why):
                m = load(apply=True)
                files = {**self.files, self.SHARED: hub}
                fake = answers(routes_with(self.saved()), files=files)
                run = area(m, fake, repo(), "rulesets")
                self.assertEqual(fake.writes(), [])
                self.assertEqual(run.changes, [])
                self.assertEqual(
                    run.errors,
                    [
                        "could not read .github/workflows/baseline-checks.yml from "
                        f"{DOT_GITHUB} at abc, so the rulesets stay as they are: it holds no jobs"
                    ],
                )

    def test_a_workflow_file_written_as_json_counts(self):
        # JSON is YAML too, and the API call decodes it as yq would parse it.
        workflow = {"on": {"pull_request": None}, "jobs": {"lint": {"runs-on": "x", "steps": []}}}
        run = self.report({self.CI: workflow})
        self.assertIn(self.would_remove([c for c in self.REMOVED if c != "lint"]), run.changes)
        self.assertIn(self.WARNING, run.notes)

    def test_a_shared_job_with_a_matrix_or_a_call_keeps_its_checks(self):
        # A shared job's checks take its name after the calling job's, as any job's take it: with
        # each combination of its matrix in brackets after it, or before each job of its own call.
        matrix = (
            "    strategy:\n      matrix:\n        part: [one]\n"
            "    runs-on: ubuntu-24.04\n    steps: []\n"
        )
        call = "    uses: ./.github/workflows/inner.yml\n"
        for job, check in (
            (matrix, "baseline-checks / docs (one)"),
            (call, "baseline-checks / docs / Inner job"),
        ):
            with self.subTest(check=check):
                hub = self.files[self.SHARED] + "  docs:\n" + job
                run = self.report({self.SHARED: hub}, more=[check])
                self.assertIn(self.would_remove(self.REMOVED), run.changes)
                self.assertIn(self.WARNING, run.notes)

    def test_a_shared_job_with_a_matrix_is_required_under_each_name_it_reports(self):
        m = load()
        files = dict(self.files)
        files[self.SHARED] = (
            "jobs:\n  secret-scan:\n    name: Secret scan\n    strategy:\n      matrix:\n"
            "        part: [one, two]\n    runs-on: ubuntu-24.04\n    steps: []\n"
        )
        run = m.Repository(Fake(files=files), repo(), "x")
        self.assertEqual(
            run.required_checks(),
            [
                "baseline-checks / Secret scan (one)",
                "baseline-checks / Secret scan (two)",
                "test (3.13)",
            ],
        )
        self.assertEqual(run.notes, [])

    def test_a_shared_job_whose_checks_the_run_cannot_name_is_required_under_none(self):
        # As a repository's own job is, with one note for the two calls to it: a matrix from an
        # expression, a call to a workflow the run does not read, or an expression in the name.
        inner = "Scan ${{ inputs.x }}"
        parts = "    strategy:\n      matrix:\n        part: [one, two]\n"
        for part, name, job in (
            (
                "has a matrix",
                "Secret scan",
                "    strategy:\n      matrix:\n        part: ${{ inputs.parts }}\n",
            ),
            ("calls a workflow", "Secret scan", "    uses: ./.github/workflows/inner.yml\n"),
            ("has an expression in its name", inner, "    steps: []\n"),
            ("has an expression in its name", inner + " ${{ matrix.part }}", parts),
        ):
            note = f"{part}, {UNNAMED}"
            if name != "Secret scan":
                note = note.replace("them: list", "them: give it a plain name, or list")
            with self.subTest(part=part, name=name):
                m = load()
                files = dict(self.files)
                files[self.SHARED] = f"jobs:\n  secret-scan:\n    name: {name}\n" + job
                files[self.CI] = f"on: pull_request\njobs:\n  more:\n    uses: {self.SHARED}\n"
                run = m.Repository(Fake(files=files), repo(), "x")
                self.assertEqual(run.required_checks(), ["test (3.13)"])
                self.assertEqual(
                    run.notes,
                    [
                        "the job secret-scan in .github/workflows/baseline-checks.yml from "
                        f"{DOT_GITHUB} at abc {note}"
                    ],
                )

    def test_a_shared_job_s_name_with_its_expression_as_written_is_removed_for_good(self):
        raw = "baseline-checks / Scan ${{ inputs.x }}"
        files = dict(self.files)
        files[self.SHARED] = (
            "jobs:\n  secret-scan:\n    name: Scan ${{ inputs.x }}\n    steps: []\n"
        )
        fake = Fake(routes_with(in_line_rulesets(checks=[raw, "test (3.13)"])), files=files)
        run = area(load(apply=True), fake, repo(), "rulesets")
        written = [body for method, _, body in fake.calls if method == "PUT"]
        self.assertEqual(len(written), 3)
        self.assertNotIn("${{", str(written))
        self.assertEqual(
            [line for line in run.changes if raw in line],
            [
                f"Did remove {raw} from ruleset '{name}', since no job on the default branch "
                "reports it in a run that counts for a pull request"
                for name in ("Integration", "Preview", "Release")
            ],
        )


class GhAnswers(unittest.TestCase):
    """The real Api class, run against the fake gh, which prints each answer as gh prints it with
    --include: the status line and headers, a blank line, then the body. An answer of 300 or more
    comes back for the caller to read, since gh exits 1 on it, while gh exiting 1 after a success,
    as where the transfer is cut off mid-body, raises rather than give a part of the body as the
    whole, with what gh says on one line. A listing reads 100 at a time until a page comes back
    short."""

    PATH = "repos/o/x/contents/.github/workflows/ci.yml?ref=main"
    OK = "HTTP/2.0 200 OK\nContent-Type: application/json; charset=utf-8\r\n\r\n"

    def setUp(self):
        self.m = load()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        gh = self.folder / "gh"
        gh.write_text(f"#!{sys.executable}\n{FAKE_GH}", encoding="utf-8")
        gh.chmod(0o755)
        env = {
            "PATH": f"{self.folder}{os.pathsep}{os.environ['PATH']}",
            "FAKE_GH_LOG": str(self.folder / "gh.log"),
            "FAKE_GH_ROUTES": str(self.folder / "routes.json"),
        }
        patched = mock.patch.dict(os.environ, env)
        patched.start()
        self.addCleanup(patched.stop)

    def answer(self, *routes):
        """Has the fake gh answer each call from the first of ROUTES it matches."""
        (self.folder / "routes.json").write_text(json.dumps(routes), encoding="utf-8")

    def calls(self):
        """Each call's arguments after gh api, with a body sent on standard input last."""
        log = (self.folder / "gh.log").read_text(encoding="utf-8")
        return [json.loads(line)[1:] for line in log.splitlines()]

    def call(self, printed, said, code, graphql=False):
        """Api.call, or where GRAPHQL Api.graphql, where gh prints PRINTED and SAID on stderr, and
        exits with CODE."""
        method = "POST" if graphql else "GET"
        self.answer(route("", printed, method=method, status=code, stderr=said))
        if graphql:
            return self.m.Api().graphql("{ viewer { login } }")
        return self.m.Api.call("GET", self.PATH, accept="application/vnd.github.raw+json")

    def test_a_body_cut_off_after_a_success_raises(self):
        printed = (
            "HTTP/2.0 200 OK\nContent-Type: application/vnd.github.raw+json\r\n\r\n"
            "on:\n  pull_request:\njobs:\n  t"
        )
        with self.assertRaisesRegex(RuntimeError, "^unexpected EOF$"):
            self.call(printed, "unexpected EOF\n", 1)

    def test_graphql_errors_raise_on_one_line(self):
        # gh says each error on a line of its own, and the log would run one that starts with ::
        # as a workflow command.
        printed = (
            "HTTP/2.0 200 OK\nContent-Type: application/json\r\n\r\n"
            '{"data":null,"errors":[{"message":"first problem"},{"message":"::warning::second"}]}'
        )
        with self.assertRaises(RuntimeError) as raised:
            self.call(printed, "gh: first problem\n::warning::second\n", 1, graphql=True)
        self.assertEqual(str(raised.exception), "gh: first problem ::warning::second")

    def test_an_answer_of_300_or_more_comes_back_to_read(self):
        printed = (
            'HTTP/2.0 404 Not Found\nContent-Type: application/json\r\n\r\n{"message":"Not Found"}'
        )
        self.assertEqual(
            self.call(printed, "gh: Not Found (HTTP 404)\n", 1), (404, {"message": "Not Found"})
        )

    def test_a_whole_answer_comes_back(self):
        printed = "HTTP/2.0 200 OK\nContent-Type: application/vnd.github.raw+json\r\n\r\n"
        self.assertEqual(self.call(printed + "on: push\n", "", 0), (200, "on: push\n"))
        self.assertEqual(self.call(printed, "", 0), (200, None))

    def test_a_call_gives_gh_its_method_path_header_and_body(self):
        # The fake prints its answer whatever gh is given, so the arguments are checked here.
        # Without --include, gh would print no status line, and no answer would read as a success.
        self.answer(route(r"^repos/o/x/rulesets/7$", self.OK + '{"id": 7}', method="PUT"))
        status, data = self.m.Api.call(
            "PUT", "repos/o/x/rulesets/7", {"name": "Integration"}, accept="application/json"
        )
        self.assertEqual((status, data), (200, {"id": 7}))
        self.assertEqual(
            self.calls(),
            [
                [
                    "--method",
                    "PUT",
                    "--include",
                    "repos/o/x/rulesets/7",
                    "--header",
                    "Accept: application/json",
                    "--input",
                    "-",
                    '{"name": "Integration"}',
                ]
            ],
        )

    def test_no_content_comes_back_with_no_body(self):
        printed = "HTTP/2.0 204 No Content\nDate: Fri, 18 Dec 2026 15:00:00 GMT\r\n\r\n"
        self.assertEqual(self.call(printed, "", 0), (204, None))

    def test_the_head_ends_at_its_first_blank_line(self):
        # gh ends the status line in LF, and each header and the blank line after them in CRLF,
        # while a file's body may hold a blank line of its own.
        printed = "HTTP/2.0 200 OK\nContent-Type: application/vnd.github.raw+json\r\n\r\n"
        body = "on: push\n\njobs:\n  test: {}\n"
        self.assertEqual(self.call(printed + body, "", 0), (200, body))

    def test_gh_failing_with_no_answer_raises_what_it_says_on_one_line(self):
        # No status line: gh failed before GitHub answered.
        with self.assertRaises(RuntimeError) as raised:
            self.call("", "error connecting to the API\ncheck the connection\n", 1)
        self.assertEqual(str(raised.exception), "error connecting to the API check the connection")
        with self.assertRaisesRegex(RuntimeError, "^gh failed with no response$"):
            self.call("", "", 1)

    def test_an_answer_with_no_status_line_reads_as_status_0(self):
        # As where gh runs without --include. No caller takes 0 for a success.
        self.assertEqual(self.call("[]", "", 0), (0, None))

    def test_a_full_page_is_followed_by_the_next(self):
        first, last = [{"id": n} for n in range(100)], [{"id": 100}]
        self.answer(
            route(r"^repos/o/x/labels\?per_page=100&page=1$", self.OK + json.dumps(first)),
            route(r"^repos/o/x/labels\?per_page=100&page=2$", self.OK + json.dumps(last)),
        )
        self.assertEqual(self.m.Api().pages("repos/o/x/labels"), first + last)
        self.assertEqual(len(self.calls()), 2)

    def test_a_page_that_fails_stops_the_listing_with_github_s_reason(self):
        # A path with a query of its own takes the page after an &.
        failed = (
            "HTTP/2.0 502 Bad Gateway\nContent-Type: application/json\r\n\r\n"
            '{"message": "Server Error"}'
        )
        self.answer(
            route(r"\?affiliation=all&per_page=100&page=1$", self.OK + json.dumps([{}] * 100)),
            route(r"\?affiliation=all&per_page=100&page=2$", failed, status=1),
        )
        with self.assertRaisesRegex(RuntimeError, "^listing failed with 502: Server Error$"):
            self.m.Api().pages("repos/o/x/collaborators?affiliation=all")

    def test_graphql_sends_its_query_and_variables_and_gives_the_data(self):
        self.answer(
            route(r"^graphql$", self.OK + '{"data": {"node": {"id": "R_1"}}}', method="POST")
        )
        query = "query($id: ID!) { node(id: $id) { id } }"
        self.assertEqual(self.m.Api().graphql(query, id="R_1"), {"node": {"id": "R_1"}})
        *_, body = self.calls()[0]
        self.assertEqual(json.loads(body), {"query": query, "variables": {"id": "R_1"}})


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
        run = area(m, Fake(routes), repo(), "rulesets")
        rule = self.pull_request_rule(run)
        self.assertEqual(rule["required_approving_review_count"], 1)
        self.assertTrue(rule["require_code_owner_review"])
        self.assertTrue(rule["require_last_push_approval"])

    def test_a_second_maintainer_brings_a_saved_ruleset_the_required_review(self):
        # Only where the maintainers could not be counted does a saved ruleset keep its reviews.
        routes = routes_with(in_line_rulesets(maintainers=1))
        routes["collaborators"] = (200, [{"type": "User", "permissions": {"push": True}}] * 2)
        fake = Fake(routes)
        area(load(apply=True), fake, repo(), "rulesets")
        updated = [body for method, _, body in fake.calls if method == "PUT"]
        wanted = by_name(branch_protection(maintainers=2))
        self.assertEqual(
            in_any_order(updated),
            in_any_order([wanted[name] for name in ("Integration", "Preview", "Release")]),
        )

    def test_a_bot_or_a_collaborator_who_cannot_push_is_no_second_maintainer(self):
        # Neither one's approval counts for a merge, so the one person who can push still works
        # alone.
        person = {
            "type": "User",
            "permissions": {"admin": True, "maintain": True, "push": True, "pull": True},
        }
        for why, other in (
            ("a bot", {"type": "Bot", "permissions": {"push": True, "pull": True}}),
            ("a reader", {"type": "User", "permissions": {"push": False, "pull": True}}),
        ):
            with self.subTest(why=why):
                routes = base_routes()
                routes["collaborators"] = (200, [person, other])
                m = load(apply=True)
                rule = self.pull_request_rule(area(m, Fake(routes), repo(), "rulesets"))
                self.assertEqual(rule["required_approving_review_count"], 0)
                self.assertFalse(rule["require_code_owner_review"])
                self.assertFalse(rule["require_last_push_approval"])

    def test_unreadable_collaborators_count_as_one_maintainer(self):
        routes = base_routes()
        routes["collaborators"] = (403, {"message": "Forbidden"})
        m = load(apply=True)
        run = area(m, Fake(routes), repo(), "rulesets")
        self.assertEqual(self.pull_request_rule(run)["required_approving_review_count"], 0)
        self.assertTrue(
            any(n.startswith("could not count maintainers") for n in run.notes), run.notes
        )

    def test_unreadable_collaborators_leave_a_saved_rulesets_reviews(self):
        # The count is unknown, so a saved ruleset keeps the approval two maintainers need, while
        # one the run creates gets one maintainer's reviews.
        m = load(apply=True)
        saved = by_name(in_line_rulesets(maintainers=2))["Integration"]
        routes = routes_with([saved])
        routes["collaborators"] = (403, {"message": "Forbidden"})
        fake = Fake(routes)
        run = area(m, fake, repo(), "rulesets")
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
        routes = routes_with(in_line_rulesets(maintainers=2))
        routes["collaborators"] = (502, {"message": "Server Error"})
        fake = Fake(routes)
        run = area(m, fake, repo(), "rulesets")
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            ["could not count maintainers, so the rulesets stay as they are: 502 Server Error"],
        )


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


class ChecksSomePullRequestsNeverGet(unittest.TestCase):
    """The run keeps a required check while a job reports it on any run GitHub counts, so it names
    each one that no run reports on every pull request, and says where none of the repository's own
    jobs is required."""

    CI = f"{OWNER}/x/.github/workflows/ci.yml@{DEFAULT_BRANCH}"
    MORE = f"{OWNER}/x/.github/workflows/more.yml@{DEFAULT_BRANCH}"
    # Every filter that leaves out some pull requests.
    FILTERED = (
        {"pull_request": {"types": ["closed"]}},
        {"pull_request": {"types": "labeled"}},
        {"pull_request": {"paths": ["src/**"]}},
        {"pull_request_target": {"branches-ignore": ["x"]}},
        {"pull_request": {"branches": [DEFAULT_BRANCH, "Preview", "Release"]}},
        {"pull_request": {"branches": "Release"}},
        {"pull_request": {"branches": ["**", "!Preview"]}},
        {"pull_request": {"branches": ["**"], "paths": ["src/**"]}},
        {"push": {"branches": [DEFAULT_BRANCH, "Experimental", "Preview", "Release"]}},
        {"push": {"tags": ["v*"]}},
    )

    def notes(self, *workflows, checks=("test",), public=True):
        """The notes of a run over the rulesets that require CHECKS, where each of WORKFLOWS gives
        its trigger and the names of its jobs, and what the run would change."""
        files = {
            path: {"on": on, "jobs": {job: {"steps": []} for job in jobs}}
            for path, (on, jobs) in zip((self.CI, self.MORE), workflows, strict=False)
        }
        saved = in_line_rulesets(checks, codeql=public)
        run = area(load(), Fake(routes_with(saved), files=files), repo(public=public), "rulesets")
        self.assertEqual(run.changes, [])
        return run.notes

    def waits(self, checks):
        return (
            f"the rulesets require {checks}, which some pull requests never get, since each "
            "workflow that reports it filters its trigger: run it on every pull request, or take "
            "the check out of each ruleset"
        )

    def test_a_required_check_only_a_filtered_workflow_reports_is_named_once(self):
        for on in self.FILTERED:
            for public, checks in ((True, "test"), (False, "1 check")):
                with self.subTest(on=on, public=public):
                    notes = self.notes((on, ["test"]), public=public)
                    self.assertEqual(notes[-1], self.waits(checks))
                    # It is neither unreported nor the repository's own addition, and the rulesets
                    # hold the rule that requires it.
                    said = " ".join(notes)
                    for wrong in ("no workflow on the default", "which the repository", "rule out"):
                        self.assertNotIn(wrong, said)

    def test_a_check_some_run_reports_on_every_pull_request_is_not_named(self):
        for steady in (
            "pull_request",
            ["push"],
            {"pull_request": {"types": ["opened"]}, "push": None},
            # A pull request event's branches are the ones pull requests go into.
            {"pull_request": {"branches": [DEFAULT_BRANCH, "Experimental", "Preview", "Release"]}},
            {"pull_request_target": {"branches": ["**"]}},
            {"pull_request": {"branches": ["*e*"]}},
        ):
            with self.subTest(steady=steady):
                notes = self.notes((self.FILTERED[-2], ["test"]), (steady, ["test"]))
                self.assertFalse([note for note in notes if "never get" in note], notes)

    def test_a_check_no_job_reports_at_all_is_named_for_that_alone(self):
        notes = self.notes((self.FILTERED[0], ["test"]), checks=("deploy / Upload", "test"))
        self.assertEqual(notes[-1], self.waits("test"))
        self.assertTrue([note for note in notes if f"requires deploy / Upload, {STALE}" in note])

    def test_a_filter_is_held_against_the_branches_of_the_rulesets_that_require_it(self):
        # The check is one a person added to Release's ruleset, the one branch the filter lists.
        for required, named in ((("Release",), False), (("Preview", "Release"), True)):
            with self.subTest(required=required):
                saved = in_line_rulesets(["e2e"])
                for ruleset in saved:
                    if ruleset["name"] not in required:
                        ruleset["rules"] = [
                            r for r in ruleset["rules"] if r["type"] != "required_status_checks"
                        ]
                on = {"pull_request": {"branches": "Release"}}
                files = {self.CI: {"on": on, "jobs": {"e2e": {"steps": []}}}}
                run = area(load(), Fake(routes_with(saved), files=files), repo(), "rulesets")
                self.assertEqual(self.waits("e2e") in run.notes, named, run.notes)

    def none_required(self, checks):
        return (
            f"the rulesets require no check of the repository's own, such as {checks}: name a job "
            "that runs on every pull request lint, test or build, or add its check to the "
            "rulesets by hand (Branch Protection)"
        )

    def test_a_repository_none_of_whose_own_jobs_is_required_is_told_so(self):
        shared = {
            f"{DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc": {
                "jobs": {"secret-scan": {"name": "Secret scan", "steps": []}}
            },
            self.CI: {
                "on": ["pull_request"],
                "jobs": {
                    "baseline-checks": {
                        "uses": f"{DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc"
                    }
                },
            },
        }
        scan = "baseline-checks / Secret scan"

        def notes(on, jobs, checks=(scan,), public=True):
            files = {**shared, self.MORE: {"on": on, "jobs": jobs}}
            routes = routes_with(in_line_rulesets(checks, codeql=public))
            run = area(load(), Fake(routes, files=files), repo(public=public), "rulesets")
            return [note for note in run.notes if "of the repository's own" in note]

        jobs = {
            "unit": {"name": "Unit tests", "steps": []},
            "race": {"name": "Race ${{ github.base_ref }}", "steps": []},
        }
        both = self.none_required("Race …, Unit tests")
        self.assertEqual(notes("pull_request", jobs), [both])
        # A filtered workflow's jobs count, since it has no note of its own.
        self.assertEqual(notes({"pull_request": {"paths": ["src/**"]}}, jobs), [both])
        self.assertEqual(
            notes("pull_request", jobs, public=False), [self.none_required("2 checks it reports")]
        )
        for case, silent in {
            "none runs on a pull request": notes("push", jobs),
            "a ruleset requires one": notes("pull_request", jobs, (scan, "Unit tests")),
            "a job is lint": notes("pull_request", {**jobs, "lint": {"steps": []}}),
            "a job named otherwise has a note": notes(
                "pull_request", {**jobs, "lint": {"name": "Style", "steps": []}}
            ),
        }.items():
            with self.subTest(case=case):
                self.assertEqual(silent, [])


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


class Archiving(unittest.TestCase):
    """Branch Protection's archive steps disable some rulesets before Archived becomes the
    default branch."""

    def setUp(self):
        self.m = load()
        saved = [r for r in in_line_rulesets() if r["name"] != "Release"]
        for ruleset in saved:
            if ruleset["name"] in ("Preview", "Experimental"):
                ruleset["enforcement"] = "disabled"
        self.routes = routes_with(saved)

    def test_disabled_rulesets_stay_disabled_and_missing_ones_are_not_made(self):
        run = area(self.m, Fake(self.routes), repo(default="Archived"), "rulesets")
        self.assertEqual(run.changes, [])
        self.assertEqual(
            sorted(n for n in run.notes if "stays disabled" in n),
            [
                "ruleset 'Experimental' stays disabled while Archived is the default branch",
                "ruleset 'Preview' stays disabled while Archived is the default branch",
            ],
        )

    def test_outside_archiving_a_disabled_ruleset_is_switched_back_on(self):
        run = area(self.m, Fake(self.routes), repo(), "rulesets")
        self.assertEqual(
            sorted(run.changes),
            [
                "Would create ruleset 'Release'",
                "Would set in ruleset 'Experimental': enforcement active, not disabled",
                "Would set in ruleset 'Preview': enforcement active, not disabled",
                "Would update ruleset 'Experimental'",
                "Would update ruleset 'Preview'",
            ],
        )


if __name__ == "__main__":
    unittest.main()
