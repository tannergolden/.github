"""Each settings area a run checks: features and merging, who may open issues and pull requests,
security, Actions and labels, in a dry run and when applying."""

import unittest
from types import SimpleNamespace
from unittest import mock

from fake_api import DOT_GITHUB, OWNER, Fake, area, base_routes, in_line_labels, load, repo


def ruleset_listing(*names):
    return (200, [{"id": n, "name": name} for n, name in enumerate(names, 1)])


class Applying(unittest.TestCase):
    def test_a_dry_run_reports_and_writes_nothing(self):
        m = load()
        routes = base_routes()
        routes["vulnerability-alerts"] = (404, {"message": "Not Found"})
        fake = Fake(routes)
        run = area(m, fake, repo(m), "security")
        self.assertEqual(run.changes, ["Would turn on Dependabot alerts and the dependency graph"])
        self.assertEqual(fake.writes(), [])

    def test_applying_makes_the_call_and_says_it_did(self):
        m = load(apply=True)
        routes = base_routes()
        routes["vulnerability-alerts"] = (404, {"message": "Not Found"})
        fake = Fake(routes)
        run = area(m, fake, repo(m), "security")
        self.assertEqual(run.changes, ["Did turn on Dependabot alerts and the dependency graph"])
        self.assertEqual(fake.writes(), [("PUT", f"repos/{OWNER}/x/vulnerability-alerts")])

    def test_a_refused_call_is_an_error_with_github_s_reason(self):
        m = load(apply=True)
        routes = base_routes()
        routes["vulnerability-alerts"] = (404, {"message": "Not Found"})
        fake = Fake(
            routes, write_failures={("PUT", "vulnerability-alerts"): (403, {"message": "Nope"})}
        )
        run = area(m, fake, repo(m), "security")
        self.assertEqual(run.changes, [])
        self.assertEqual(
            run.errors, ["turn on Dependabot alerts and the dependency graph: 403 Nope"]
        )

    def test_a_validation_failure_keeps_github_s_detail(self):
        m = load(apply=True)
        refused = (
            422,
            {
                "message": "Validation Failed",
                "errors": [
                    {"resource": "Repository", "code": "custom", "message": "Not allowed"},
                    {"resource": "Repository", "field": "merge_commit_title", "code": "invalid"},
                    "Plain reason",
                ],
            },
        )
        fake = Fake(write_failures={("PATCH", f"repos/{OWNER}/x"): refused})
        run = area(m, fake, repo(m, delete_branch_on_merge=False), "features_and_merging")
        self.assertEqual(
            run.errors,
            [
                "set delete_branch_on_merge = true: 422 Validation Failed: Not allowed; "
                "merge_commit_title invalid; Plain reason"
            ],
        )

    def test_a_reason_with_no_message_is_its_detail_or_body(self):
        m = load()
        self.assertEqual(
            m.message({"errors": [{"field": "name", "code": "missing"}]}), "name missing"
        )
        self.assertEqual(m.message({"documentation_url": "u"}), '{"documentation_url": "u"}')

    def test_one_area_failing_leaves_the_others_running(self):
        m = load()
        run = m.Repository(Fake(), repo(m), "x")
        with mock.patch.object(run, "security", side_effect=KeyError("boom"), create=True):
            run.security.__name__ = "security"
            run.run()
        self.assertIn("security: 'boom'", run.errors)
        self.assertIn("Would create ruleset 'Integration'", run.changes)


class FeaturesAndMerging(unittest.TestCase):
    def test_settings_that_differ_are_set_in_one_call(self):
        m = load(apply=True)
        fake = Fake()
        area(
            m,
            fake,
            repo(m, allow_rebase_merge=True, delete_branch_on_merge=False),
            "features_and_merging",
        )
        patches = [
            body
            for method, path, body in fake.calls
            if method == "PATCH" and path == f"repos/{OWNER}/x"
        ]
        self.assertEqual(patches, [{"allow_rebase_merge": False, "delete_branch_on_merge": True}])

    def test_default_messages_follow_the_merge_methods_in_a_second_call(self):
        m = load(apply=True)
        fake = Fake()
        run = area(
            m,
            fake,
            repo(
                m,
                allow_merge_commit=False,
                merge_commit_title="MERGE_MESSAGE",
                merge_commit_message="PR_TITLE",
                squash_merge_commit_message="PR_BODY",
                delete_branch_on_merge=False,
            ),
            "features_and_merging",
        )
        patches = [
            body
            for method, path, body in fake.calls
            if method == "PATCH" and path == f"repos/{OWNER}/x"
        ]
        self.assertEqual(
            patches,
            [
                {"allow_merge_commit": True, "delete_branch_on_merge": True},
                {
                    "squash_merge_commit_message": "BLANK",
                    "merge_commit_title": "PR_TITLE",
                    "merge_commit_message": "BLANK",
                    "squash_merge_commit_title": "PR_TITLE",
                },
            ],
        )
        self.assertEqual(len(run.changes), 2)

    def test_a_message_alone_goes_with_its_title_in_one_call(self):
        m = load(apply=True)
        fake = Fake()
        area(m, fake, repo(m, squash_merge_commit_message="PR_BODY"), "features_and_merging")
        patches = [
            body
            for method, path, body in fake.calls
            if method == "PATCH" and path == f"repos/{OWNER}/x"
        ]
        self.assertEqual(
            patches,
            [{"squash_merge_commit_message": "BLANK", "squash_merge_commit_title": "PR_TITLE"}],
        )

    def test_a_title_alone_goes_with_its_message(self):
        m = load(apply=True)
        fake = Fake()
        area(m, fake, repo(m, merge_commit_title="MERGE_MESSAGE"), "features_and_merging")
        patches = [
            body
            for method, path, body in fake.calls
            if method == "PATCH" and path == f"repos/{OWNER}/x"
        ]
        self.assertEqual(
            patches, [{"merge_commit_title": "PR_TITLE", "merge_commit_message": "BLANK"}]
        )

    def test_a_setting_github_did_not_return_is_set_with_a_note(self):
        m = load()
        data = repo(m)
        del data["web_commit_signoff_required"]
        run = area(m, Fake(), data, "features_and_merging")
        self.assertEqual(run.changes, ["Would set web_commit_signoff_required = true"])
        self.assertTrue(any("did not return 'web_commit_signoff_required'" in n for n in run.notes))

    def test_secret_scanning_is_turned_on_only_where_public(self):
        m = load()
        public = repo(m, security_and_analysis={})
        run = area(m, Fake(), public, "features_and_merging")
        self.assertEqual(run.changes, ["Would set security_and_analysis = enabled"])
        private = repo(m, public=False)
        self.assertEqual(area(m, Fake(), private, "features_and_merging").changes, [])

    def test_unused_projects_are_turned_off(self):
        m = load()
        run = area(m, Fake(), repo(m, has_projects=True), "features_and_merging")
        self.assertEqual(run.changes, ["Would set has_projects = false"])

    def test_a_failed_projects_count_leaves_projects_as_they_are(self):
        m = load()
        fake = Fake(graphql={"projectsV2": (200, {"errors": [{"message": "no"}]})})
        r = m.Repository(fake, repo(m), "x")
        self.assertEqual(r.uses_features(), {"wiki": False})
        self.assertTrue(r.notes[0].startswith("could not count its projects"), r.notes)

    def test_the_wiki_check_passes_the_token_to_git_by_environment_only(self):
        m = load()
        answer = SimpleNamespace(returncode=0, stdout="", stderr="")
        with (
            mock.patch.dict("os.environ", {"GH_TOKEN": "not-a-real-token"}),
            mock.patch.object(m.subprocess, "run", return_value=answer) as git,
        ):
            found = m.Repository(Fake(), repo(m, has_wiki=True), "x").uses_features()
        self.assertIs(found["wiki"], False)  # a wiki with no pages has no branches
        args, kwargs = git.call_args
        self.assertEqual(
            args[0], ["git", "ls-remote", "--heads", f"https://github.com/{OWNER}/x.wiki.git"]
        )
        self.assertNotIn("not-a-real-token", " ".join(args[0]))
        self.assertEqual(kwargs["env"]["GIT_CONFIG_KEY_0"], "http.extraHeader")
        self.assertEqual(kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertTrue(kwargs["env"]["GIT_CONFIG_VALUE_0"].startswith("AUTHORIZATION: basic "))


class WhoMayOpen(unittest.TestCase):
    """The first run limits issues and pull requests to collaborators; later runs keep what the
    owner opened by hand."""

    def issues_open_to_all(self):
        return {
            "issueCreationPolicy": (200, {"data": {"repository": {"issueCreationPolicy": "ALL"}}})
        }

    def test_the_first_run_limits_pull_requests_to_collaborators(self):
        m = load()
        run = area(m, Fake(), repo(m, open_pull_requests=True), "features_and_merging")
        self.assertEqual(
            run.changes, ['Would set pull_request_creation_policy = "collaborators_only"']
        )
        self.assertFalse(run.open_pull_requests)

    def test_once_set_up_pull_requests_opened_by_hand_stay_open(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = ruleset_listing("Integration")
        run = area(m, Fake(routes), repo(m, open_pull_requests=True), "features_and_merging")
        self.assertEqual(run.changes, [])
        self.assertIn(
            "lets everyone open pull requests, as set by hand, so the run leaves it "
            "(Repository Settings)",
            run.notes,
        )

    def test_unreadable_rulesets_keep_an_opening_with_a_note(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = (403, {"message": "Forbidden"})
        run = area(m, Fake(routes), repo(m, open_pull_requests=True), "features_and_merging")
        self.assertEqual(run.changes, [])
        self.assertTrue(any("cannot tell whether that was set by hand" in n for n in run.notes))

    def test_the_first_run_limits_issues_to_collaborators(self):
        m = load(apply=True)
        fake = Fake(graphql=self.issues_open_to_all())
        run = area(m, fake, repo(m), "issue_creation")
        self.assertEqual(run.changes, ["Did let only collaborators open issues"])
        self.assertEqual(len(fake.mutations()), 1)
        self.assertIn("issueCreationPolicy: COLLABORATORS_ONLY", fake.mutations()[0])

    def test_once_set_up_issues_opened_by_hand_stay_open(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = ruleset_listing("Mine", "Release")
        run = area(m, Fake(routes, graphql=self.issues_open_to_all()), repo(m), "issue_creation")
        self.assertEqual(run.changes, [])
        self.assertIn(
            "lets everyone open issues, as set by hand, so the run leaves it (Repository Settings)",
            run.notes,
        )

    def test_a_ruleset_of_the_repository_s_own_does_not_count_as_set_up(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = ruleset_listing("Mine")
        run = area(m, Fake(routes, graphql=self.issues_open_to_all()), repo(m), "issue_creation")
        self.assertEqual(run.changes, ["Would let only collaborators open issues"])

    def test_an_unreadable_issue_policy_is_left_with_a_note(self):
        m = load()
        fake = Fake(graphql={"issueCreationPolicy": (502, {"message": "Bad gateway"})})
        run = area(m, fake, repo(m), "issue_creation")
        self.assertEqual(run.changes, [])
        self.assertTrue(run.notes[0].startswith("could not read who may open issues"), run.notes)


class Discussions(unittest.TestCase):
    def test_every_repository_has_them(self):
        m = load()
        for full_name in (f"{OWNER}/x", DOT_GITHUB):
            name = full_name.split("/")[1]
            data = repo(m, full_name=full_name, name=name, has_discussions=False)
            run = area(m, Fake(), data, "features_and_merging")
            self.assertIn("Would set has_discussions = true", run.changes)

    def test_a_repository_that_has_them_is_left_as_it_is_and_not_counted(self):
        m = load()
        fake = Fake()
        run = area(m, fake, repo(m), "features_and_merging")
        self.assertFalse(any("has_discussions" in change for change in run.changes))
        queries = [body["query"] for _, path, body in fake.calls if path == "graphql"]
        self.assertFalse(any("discussions" in query for query in queries))

    def test_applying_uses_the_graphql_mutation(self):
        m = load(apply=True)
        fake = Fake()
        run = area(m, fake, repo(m, has_discussions=False), "features_and_merging")
        self.assertIn("Did set has_discussions = true", run.changes)
        self.assertTrue(any("hasDiscussionsEnabled" in q for q in fake.mutations()))


class Security(unittest.TestCase):
    def test_toggles_that_are_off_are_turned_on(self):
        m = load()
        routes = base_routes()
        routes["automated-security-fixes"] = (200, {"enabled": False})
        routes["vulnerability-alerts"] = (404, {"message": "Not Found"})
        run = area(m, Fake(routes), repo(m), "security")
        self.assertEqual(
            run.changes,
            [
                "Would turn on Dependabot alerts and the dependency graph",
                "Would turn on Dependabot security updates",
            ],
        )

    def test_release_immutability_that_is_on_is_turned_off(self):
        m = load()
        routes = base_routes()
        routes["immutable-releases"] = (200, {"enabled": True, "enforced_by_owner": False})
        run = area(m, Fake(routes), repo(m), "security")
        self.assertEqual(run.changes, ["Would turn off release immutability"])

    def test_applying_turns_release_immutability_off_with_a_delete(self):
        m = load(apply=True)
        routes = base_routes()
        routes["immutable-releases"] = (200, {"enabled": True, "enforced_by_owner": False})
        fake = Fake(routes)
        run = area(m, fake, repo(m), "security")
        self.assertEqual(run.changes, ["Did turn off release immutability"])
        self.assertEqual(
            [call for call in fake.writes() if call[1].endswith("/immutable-releases")],
            [("DELETE", f"repos/{OWNER}/x/immutable-releases")],
        )

    def test_release_immutability_that_is_off_stays_off(self):
        for answer in [(200, {"enabled": False}), (404, {"message": "Not Found"})]:
            with self.subTest(answer=answer):
                m = load(apply=True)
                routes = base_routes()
                routes["immutable-releases"] = answer
                fake = Fake(routes)
                run = area(m, fake, repo(m), "security")
                self.assertEqual(run.changes, [])
                self.assertEqual(fake.writes(), [])

    def test_an_unreadable_toggle_is_a_note(self):
        m = load()
        routes = base_routes()
        routes["immutable-releases"] = (500, {"message": "x"})
        run = area(m, Fake(routes), repo(m), "security")
        self.assertEqual(run.changes, [])
        self.assertIn("could not read release immutability", run.notes)

    def test_a_private_repository_skips_reporting_and_code_scanning(self):
        m = load()
        routes = base_routes()
        routes["private-vulnerability-reporting"] = (404, {"message": "Not Found"})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(routes)
        run = area(m, fake, repo(m, public=False), "security")
        self.assertEqual(run.changes, [])
        self.assertFalse(
            any(
                "private-vulnerability-reporting" in p or "code-scanning" in p
                for _, p, _ in fake.calls
            )
        )


class CodeScanning(unittest.TestCase):
    def test_default_setup_is_turned_on_where_no_workflow_runs_codeql(self):
        m = load()
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        run = area(m, Fake(routes), repo(m), "code_scanning")
        self.assertEqual(run.changes, ["Would turn on CodeQL default setup"])

    def test_open_pull_requests_get_the_fork_note(self):
        m = load()
        run = area(m, Fake(), repo(m, open_pull_requests=True), "code_scanning")
        self.assertEqual(len(run.notes), 1)
        self.assertTrue(
            run.notes[0].startswith(
                "accepts pull requests from forks, which CodeQL default setup skips"
            )
        )

    def test_collaborator_only_pull_requests_get_no_fork_note(self):
        m = load()
        self.assertEqual(area(m, Fake(), repo(m), "code_scanning").notes, [])

    def test_actions_turned_on_comes_before_default_setup(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": False})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(routes)
        run = m.Repository(fake, repo(m), "x")
        run.run()
        writes = [(method, path) for method, path, _ in fake.calls if method != "GET"]
        self.assertLess(
            writes.index(("PUT", f"repos/{OWNER}/x/actions/permissions")),
            writes.index(("PATCH", f"repos/{OWNER}/x/code-scanning/default-setup")),
        )
        self.assertIn("Did turn on CodeQL default setup", run.changes)

    def test_default_setup_waits_while_actions_stays_off(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": False})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(
            routes,
            write_failures={("PUT", "actions/permissions"): (409, {"message": "Disabled"})},
        )
        run = m.Repository(fake, repo(m), "x")
        run.run()
        self.assertFalse(any(v != "GET" and "code-scanning" in path for v, path, _ in fake.calls))
        self.assertIn(
            "Actions is off, so CodeQL default setup stays as it is until a run turns Actions on",
            run.notes,
        )

    def test_a_dry_run_shows_default_setup_where_actions_is_off(self):
        m = load()
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": False})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        run = m.Repository(Fake(routes), repo(m), "x")
        run.run()
        self.assertIn("Would turn on CodeQL default setup", run.changes)

    def test_an_unreadable_default_setup_is_a_note(self):
        m = load()
        routes = base_routes()
        routes["code-scanning/default-setup"] = (403, {"message": "Forbidden"})
        run = area(m, Fake(routes), repo(m), "code_scanning")
        self.assertEqual(run.changes, [])
        self.assertEqual(run.notes, ["could not read CodeQL default setup: 403 Forbidden"])


class Actions(unittest.TestCase):
    def test_a_repository_in_line_changes_nothing(self):
        m = load()
        run = area(m, Fake(), repo(m), "actions")
        self.assertEqual((run.changes, run.notes, run.errors), ([], [], []))

    def test_unreadable_reads_are_notes_and_retention_is_held(self):
        m = load()
        routes = base_routes()
        routes["actions/permissions/workflow"] = (403, {"message": "Forbidden"})
        routes["actions/permissions/fork-pr-contributor-approval"] = (500, {"message": "x"})
        routes["actions/permissions/artifact-and-log-retention"] = (200, {"days": 30})
        run = area(m, Fake(routes), repo(m), "actions")
        self.assertIn("could not read the workflow token's permissions: 403 Forbidden", run.notes)
        self.assertIn("could not read who needs approval to run workflows: 500 x", run.notes)
        self.assertEqual(
            run.changes,
            ["Would keep checks, runs, statuses, artifacts and logs for GitHub's default 90 days"],
        )

    def test_only_an_active_policy_allowing_pull_request_target_is_named(self):
        m = load()
        allows = [{"parameters": {"allowed_events": ["pull_request_target"]}}]
        routes = base_routes()
        routes["actions/policies"] = (
            200,
            {
                "policies": [
                    {"name": "on", "enforcement": "active", "rules": allows},
                    {"name": "off", "enforcement": "disabled", "rules": allows},
                ]
            },
        )
        run = area(m, Fake(routes), repo(m), "actions")
        self.assertEqual(
            run.notes,
            [
                "Actions policy 'on' allows pull_request_target: check that one workflow truly "
                "needs it (Repository Settings)"
            ],
        )

    def test_a_failed_read_of_the_allowed_actions_never_blanks_them(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions/selected-actions"] = (500, {"message": "x"})
        fake = Fake(routes)
        run = area(m, fake, repo(m), "actions")
        self.assertIn(
            "could not read the allowed actions, so they stay as they are: 500 x", run.errors
        )
        self.assertFalse(any(p.endswith("/selected-actions") for meth, p in fake.writes()))

    def test_all_actions_allowed_becomes_selected_actions_with_the_owner_s(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": True, "allowed_actions": "all"})
        fake = Fake(routes)
        area(m, fake, repo(m), "actions")
        puts = {p.rsplit("/", 1)[1]: b for meth, p, b in fake.calls if meth == "PUT"}
        self.assertEqual(
            puts["permissions"],
            {"enabled": True, "allowed_actions": "selected", "sha_pinning_required": True},
        )
        self.assertEqual(
            puts["selected-actions"],
            {
                "github_owned_allowed": True,
                "verified_allowed": False,
                "patterns_allowed": [f"{OWNER}/*"],
            },
        )

    def test_a_private_repository_skips_fork_approval_and_policies(self):
        m = load()
        fake = Fake()
        area(m, fake, repo(m, public=False), "actions")
        read = [p for _, p, _ in fake.calls]
        self.assertFalse(
            any("fork-pr-contributor-approval" in p or "actions/policies" in p for p in read)
        )


class Labels(unittest.TestCase):
    def test_labels_in_line_change_nothing_whatever_the_color_case(self):
        m = load()
        labels = in_line_labels(m)
        for label in labels:
            label["color"] = label["color"].upper()
        routes = base_routes()
        routes["labels"] = (200, labels)
        self.assertEqual(area(m, Fake(routes), repo(m), "labels").changes, [])

    def test_a_missing_label_is_created_and_a_different_one_updated(self):
        m = load(apply=True)
        labels = in_line_labels(m)
        missing = labels.pop(0)
        wrong = labels[0]
        wrong.update(name=wrong["name"].upper(), color="000000")
        routes = base_routes()
        routes["labels"] = (200, labels)
        fake = Fake(routes)
        run = area(m, fake, repo(m), "labels")
        self.assertEqual(
            run.changes,
            [
                f"Did create label '{missing['name']}'",
                f"Did update label '{wrong['name'].lower()}'",
            ],
        )
        patch = next((p, b) for meth, p, b in fake.calls if meth == "PATCH")
        quoted = wrong["name"].replace(" ", "%20").replace(":", "%3A")
        self.assertEqual(patch[0], f"repos/{OWNER}/x/labels/{quoted}")
        self.assertEqual(patch[1]["new_name"], wrong["name"].lower())

    def test_unreadable_labels_are_an_error(self):
        m = load()
        routes = base_routes()
        routes["labels"] = (403, {"message": "Forbidden"})
        run = area(m, Fake(routes), repo(m), "labels")
        self.assertEqual(run.changes, [])
        self.assertEqual(run.errors, ["could not read the labels: listing failed with 403"])


if __name__ == "__main__":
    unittest.main()
