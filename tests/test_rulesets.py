"""The five rulesets Branch Protection sets: created, kept in line, and left alone where they should
be."""

import copy
import itertools
import unittest

from fake_api import (
    DEFAULT_BRANCH,
    DOT_GITHUB,
    OWNER,
    Fake,
    area,
    base_routes,
    branch_protection,
    in_line_rulesets,
    load,
    repo,
)
from fake_gh import needs_yq


def routes_with(rulesets):
    routes = base_routes()
    routes["rulesets"] = (200, rulesets)
    return routes


def no_rulesets():
    """The answers for a repository no run has set up."""
    return routes_with([])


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
        m = load(apply=True)
        fake = Fake(no_rulesets())
        area(m, fake, repo(), "rulesets")
        created = [body for method, _, body in fake.calls if method == "POST"]
        self.assertEqual(in_any_order(created), in_any_order(branch_protection()))

    def test_a_ruleset_that_blocks_its_branch_s_first_push_is_put_right(self):
        # Its required checks report only on pull requests, so a branch could never be created. An
        # apply changes that alone, once in each ruleset that requires checks.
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

        def merge_methods(ruleset):
            rule(ruleset, "pull_request")["allowed_merge_methods"].append("rebase")

        m = load()
        fake = Fake(routes_with(in_line_rulesets(("lint",))), files=files)
        self.assertEqual(area(m, fake, repo(), "rulesets").changes, [])
        wanted = by_name(branch_protection(("lint",)))["Integration"]
        methods = 'allowed_merge_methods ["merge", "squash"], not ["merge", "rebase", "squash"]'
        tool = '[{"alerts_threshold": "none", "security_alerts_threshold": "%s", "tool": "CodeQL"}]'
        high, medium = tool % "high_or_higher", tool % "medium_or_higher"
        for edit, said in (
            (branches, "also targets refs/heads/Experimental"),
            (check_from_any_app, "takes lint from GitHub Actions only"),
            (merge_methods, methods),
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
        run = area(self.m, Fake(no_rulesets()), repo(), "rulesets")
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
        run = area(self.m, Fake(no_rulesets()), repo(), "rulesets")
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
        routes = no_rulesets()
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
                routes = no_rulesets()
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
        want = by_name(self.m.desired_rulesets(["lint"], 1, True))["Integration"]
        have = copy.deepcopy(want)
        have["rules"][1]["parameters"]["required_status_checks"].append(
            {"context": "e2e", "integration_id": 15368}
        )
        self.assertEqual(self.checks(self.m.merge_ruleset(have, want)), ["lint", "e2e"])

    def test_a_higher_approval_count_is_kept_where_approvals_are_required(self):
        want = by_name(self.m.desired_rulesets([], 2, True))["Integration"]
        have = copy.deepcopy(want)
        have["rules"][0]["parameters"]["required_approving_review_count"] = 3
        merged = self.m.merge_ruleset(have, want)
        self.assertEqual(merged["rules"][0]["parameters"]["required_approving_review_count"], 3)

    def test_an_approval_count_is_dropped_for_one_maintainer(self):
        want = by_name(self.m.desired_rulesets([], 1, True))["Integration"]
        have = copy.deepcopy(want)
        have["rules"][0]["parameters"]["required_approving_review_count"] = 3
        merged = self.m.merge_ruleset(have, want)
        self.assertEqual(merged["rules"][0]["parameters"]["required_approving_review_count"], 0)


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
        routes = no_rulesets()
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
                routes = no_rulesets()
                routes["collaborators"] = (200, [person, other])
                m = load(apply=True)
                rule = self.pull_request_rule(area(m, Fake(routes), repo(), "rulesets"))
                self.assertEqual(rule["required_approving_review_count"], 0)
                self.assertFalse(rule["require_code_owner_review"])
                self.assertFalse(rule["require_last_push_approval"])

    def test_unreadable_collaborators_count_as_one_maintainer(self):
        routes = no_rulesets()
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
