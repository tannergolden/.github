"""Each settings area a run checks: features and merging, who may open issues and pull requests,
security, Actions and labels, in a dry run and when applying, and what a private repository's
notes and errors leave out of the public log."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fake_api import (
    DEFAULT_BRANCH,
    DOT_GITHUB,
    MERGE_OPTIONS,
    OWNER,
    SHARED_LABELS,
    Fake,
    area,
    base_routes,
    in_line_labels,
    in_line_rulesets,
    load,
    needs_yq,
    repo,
)


def ruleset_listing(*names):
    return (200, [{"id": n, "name": name} for n, name in enumerate(names, 1)])


def refusing_yq(folder, said):
    """A PATH whose yq refuses every file with SAID on stderr and exit code 1, as the runner's yq
    refuses a file that holds .inf."""
    bin_dir = Path(folder, "bin")
    bin_dir.mkdir()
    yq = bin_dir / "yq"
    yq.write_text(
        f"#!{sys.executable}\nimport sys\nsys.stdin.read()\nsys.exit({said!r})\n", encoding="utf-8"
    )
    yq.chmod(0o755)
    return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


class Applying(unittest.TestCase):
    def test_a_dry_run_reports_and_writes_nothing(self):
        m = load()
        routes = base_routes()
        routes["vulnerability-alerts"] = (404, {"message": "Not Found"})
        fake = Fake(routes)
        run = area(m, fake, repo(), "security")
        self.assertEqual(run.changes, ["Would turn on Dependabot alerts and the dependency graph"])
        self.assertEqual(fake.writes(), [])

    def test_applying_makes_the_call_and_says_it_did(self):
        m = load(apply=True)
        routes = base_routes()
        routes["vulnerability-alerts"] = (404, {"message": "Not Found"})
        fake = Fake(routes)
        run = area(m, fake, repo(), "security")
        self.assertEqual(run.changes, ["Did turn on Dependabot alerts and the dependency graph"])
        self.assertEqual(fake.writes(), [("PUT", f"repos/{OWNER}/x/vulnerability-alerts")])

    def test_a_refused_call_is_an_error_with_github_s_reason(self):
        m = load(apply=True)
        routes = base_routes()
        routes["vulnerability-alerts"] = (404, {"message": "Not Found"})
        fake = Fake(
            routes, write_failures={("PUT", "vulnerability-alerts"): (403, {"message": "Nope"})}
        )
        run = area(m, fake, repo(), "security")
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
        run = area(m, fake, repo(delete_branch_on_merge=False), "features_and_merging")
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

    def test_a_reason_of_several_lines_comes_on_one(self):
        # The log would run a line of it that starts with :: as a workflow command, and an
        # annotation ends at the first line.
        m = load()
        for data, said in (
            (
                {"message": "Invalid request.\n\nInvalid property /rules/0."},
                "Invalid request. Invalid property /rules/0.",
            ),
            ("<!DOCTYPE html>\n::warning::Unicorn\n", "<!DOCTYPE html> ::warning::Unicorn"),
        ):
            self.assertEqual(m.message(data), said)

    def test_one_area_failing_leaves_the_others_running(self):
        m = load()
        run = m.Repository(Fake(), repo(), "x")
        with mock.patch.object(run, "security", side_effect=KeyError("boom"), create=True):
            run.security.__name__ = "security"
            run.run()
        self.assertIn("security: 'boom'", run.errors)
        self.assertIn("Would create ruleset 'Integration'", run.changes)


class FeaturesAndMerging(unittest.TestCase):
    # git's answer for a wiki with no pages, and for a private wiki the token cannot read.
    NO_WIKI = SimpleNamespace(returncode=128, stdout="", stderr="remote: Repository not found.")

    def test_the_merge_options_are_those_repository_settings_sets(self):
        # Written out in fake_api, and held by every repository the tests give the run, so a change
        # to any of them fails here, and in each test of a repository in line, before an owner's
        # run applies it everywhere.
        self.assertEqual(load().MERGE, MERGE_OPTIONS)

    def test_settings_that_differ_are_set_in_one_call(self):
        m = load(apply=True)
        fake = Fake()
        area(
            m,
            fake,
            repo(allow_rebase_merge=True, delete_branch_on_merge=False),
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
        area(m, fake, repo(squash_merge_commit_message="PR_BODY"), "features_and_merging")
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
        area(m, fake, repo(merge_commit_title="MERGE_MESSAGE"), "features_and_merging")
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
        data = repo()
        del data["web_commit_signoff_required"]
        run = area(m, Fake(), data, "features_and_merging")
        self.assertEqual(run.changes, ["Would set web_commit_signoff_required = true"])
        # The same words in a report and an apply, so they claim nothing a report did not do.
        self.assertEqual(
            run.notes,
            [
                "GitHub did not return 'web_commit_signoff_required', so the run sets it without "
                "comparing; the token may lack Contents: write"
            ],
        )

    def test_secret_scanning_is_turned_on_only_where_public(self):
        m = load()
        public = repo(security_and_analysis={})
        run = area(m, Fake(), public, "features_and_merging")
        self.assertEqual(
            run.changes,
            ["Would set secret_scanning = enabled, secret_scanning_push_protection = enabled"],
        )
        only_scanning = repo(security_and_analysis={"secret_scanning": {"status": "enabled"}})
        self.assertEqual(
            area(m, Fake(), only_scanning, "features_and_merging").changes,
            ["Would set secret_scanning_push_protection = enabled"],
        )
        private = repo(public=False)
        self.assertEqual(area(m, Fake(), private, "features_and_merging").changes, [])

    def test_projects_with_none_the_token_sees_stay_on_with_a_note(self):
        # A fine-grained token cannot see the projects a personal account owns, so 0 proves nothing.
        m = load()
        run = area(m, Fake(), repo(has_projects=True), "features_and_merging")
        self.assertEqual(run.changes, [])
        self.assertEqual(
            run.notes,
            [
                "projects stay on, since the token cannot see the projects the account owns: turn "
                "them off by hand if none is linked (Repository Settings)"
            ],
        )

    def test_a_linked_project_turns_projects_on(self):
        m = load()
        count = {"data": {"repository": {"projectsV2": {"totalCount": 1}}}}
        run = area(m, Fake(graphql={"projectsV2": (200, count)}), repo(), "features_and_merging")
        self.assertEqual(run.changes, ["Would set has_projects = true"])
        self.assertEqual(run.notes, [])

    def test_a_private_wiki_git_cannot_find_stays_on_until_the_token_reads_one(self):
        # git gives the same answer for a wiki with no pages and for one the token cannot read,
        # until the token has read another private repository's wiki in the run.
        m = load()
        pages = SimpleNamespace(returncode=0, stdout="0123abc\trefs/heads/master\n", stderr="")
        answers = {"quince": self.NO_WIKI, "medlar": pages, "loquat": self.NO_WIKI}

        def git(args, **_):
            return answers[args[-1].rsplit("/", 1)[1].removesuffix(".wiki.git")]

        runs = {}
        with mock.patch.object(m.subprocess, "run", side_effect=git):
            for name in answers:
                data = repo(public=False, has_wiki=True, full_name=f"{OWNER}/{name}", name=name)
                runs[name] = area(m, Fake(), data, "features_and_merging")
        self.assertEqual(runs["quince"].changes, [])
        self.assertEqual(
            runs["quince"].notes,
            [
                "the wiki stays on, since git answers 'not found' both for a wiki with no pages "
                "and for one the token cannot read: turn it off by hand if it has no pages "
                "(Repository Settings)"
            ],
        )
        self.assertEqual(runs["medlar"].changes, [])
        self.assertEqual(runs["loquat"].changes, ["Would set has_wiki = false"])
        self.assertEqual(runs["loquat"].notes, [])

    def test_a_public_wiki_git_cannot_find_has_no_pages(self):
        m = load()
        with mock.patch.object(m.subprocess, "run", return_value=self.NO_WIKI):
            run = area(m, Fake(), repo(has_wiki=True), "features_and_merging")
        self.assertEqual(run.changes, ["Would set has_wiki = false"])
        self.assertEqual(run.notes, [])

    def test_a_failed_projects_count_leaves_projects_as_they_are(self):
        m = load()
        fake = Fake(graphql={"projectsV2": (200, {"errors": [{"message": "no"}]})})
        r = m.Repository(fake, repo(), "x")
        self.assertEqual(r.uses_features(), {"wiki": False})
        self.assertTrue(r.notes[0].startswith("could not count its projects"), r.notes)

    def test_the_wiki_check_passes_the_token_to_git_by_environment_only(self):
        m = load()
        answer = SimpleNamespace(returncode=0, stdout="", stderr="")
        with (
            mock.patch.dict("os.environ", {"GH_TOKEN": "not-a-real-token"}),
            mock.patch.object(m.subprocess, "run", return_value=answer) as git,
        ):
            found = m.Repository(Fake(), repo(has_wiki=True), "x").uses_features()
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
        run = area(m, Fake(), repo(open_pull_requests=True), "features_and_merging")
        self.assertEqual(
            run.changes, ['Would set pull_request_creation_policy = "collaborators_only"']
        )
        self.assertFalse(run.open_pull_requests)

    def test_once_set_up_pull_requests_opened_by_hand_stay_open(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = ruleset_listing("Integration")
        run = area(m, Fake(routes), repo(open_pull_requests=True), "features_and_merging")
        self.assertEqual(run.changes, [])
        self.assertIn(
            "lets everyone open pull requests, which the run takes as set by hand and leaves: "
            "limit it by hand if it was not (Repository Settings)",
            run.notes,
        )

    def test_unreadable_rulesets_keep_an_opening_with_a_note(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = (403, {"message": "Forbidden"})
        run = area(m, Fake(routes), repo(open_pull_requests=True), "features_and_merging")
        self.assertEqual(run.changes, [])
        self.assertTrue(any("cannot tell whether that was set by hand" in n for n in run.notes))

    def test_a_failed_list_of_rulesets_keeps_an_opening_and_fails_the_run_once(self):
        m = load(apply=True)
        routes = base_routes()
        routes["rulesets"] = (502, {"message": "Server Error"})
        routes["labels"] = (200, in_line_labels())
        fake = Fake(routes)
        run = area(m, fake, repo(open_pull_requests=True))
        self.assertEqual(fake.writes(), [])
        self.assertTrue(any("cannot tell whether that was set by hand" in n for n in run.notes))
        self.assertEqual(
            run.errors, ["could not read rulesets, so they stay as they are: 502 Server Error"]
        )

    def test_the_first_run_limits_issues_to_collaborators(self):
        m = load(apply=True)
        fake = Fake(graphql=self.issues_open_to_all())
        run = area(m, fake, repo(), "features_and_merging")
        self.assertEqual(run.changes, ["Did let only collaborators open issues"])
        self.assertEqual(len(fake.mutations()), 1)
        self.assertIn("issueCreationPolicy: COLLABORATORS_ONLY", fake.mutations()[0])

    def test_once_set_up_issues_opened_by_hand_stay_open(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = ruleset_listing("Mine", "Release")
        run = area(m, Fake(routes, graphql=self.issues_open_to_all()), repo(), "issue_creation")
        self.assertEqual(run.changes, [])
        self.assertIn(
            "lets everyone open issues, which the run takes as set by hand and leaves: limit it by "
            "hand if it was not (Repository Settings)",
            run.notes,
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

    def test_a_ruleset_of_the_repository_s_own_does_not_count_as_set_up(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = ruleset_listing("Mine")
        run = area(m, Fake(routes, graphql=self.issues_open_to_all()), repo(), "issue_creation")
        self.assertEqual(run.changes, ["Would let only collaborators open issues"])

    def test_an_unreadable_issue_policy_is_left_with_a_note(self):
        m = load()
        fake = Fake(graphql={"issueCreationPolicy": (502, {"message": "Bad gateway"})})
        run = area(m, fake, repo(), "issue_creation")
        self.assertEqual(run.changes, [])
        self.assertTrue(run.notes[0].startswith("could not read who may open issues"), run.notes)


class Discussions(unittest.TestCase):
    def test_every_repository_has_them(self):
        m = load()
        for full_name in (f"{OWNER}/x", DOT_GITHUB):
            name = full_name.split("/")[1]
            data = repo(full_name=full_name, name=name, has_discussions=False)
            run = area(m, Fake(), data, "features_and_merging")
            self.assertIn("Would set has_discussions = true", run.changes)

    def test_a_repository_that_has_them_is_left_as_it_is_and_not_counted(self):
        m = load()
        fake = Fake()
        run = area(m, fake, repo(), "features_and_merging")
        self.assertFalse(any("has_discussions" in change for change in run.changes))
        queries = [body["query"] for _, path, body in fake.calls if path == "graphql"]
        self.assertFalse(any("discussions" in query for query in queries))

    def test_applying_uses_the_graphql_mutation(self):
        m = load(apply=True)
        fake = Fake()
        run = area(m, fake, repo(has_discussions=False), "features_and_merging")
        self.assertIn("Did set has_discussions = true", run.changes)
        self.assertTrue(any("hasDiscussionsEnabled" in q for q in fake.mutations()))


class Security(unittest.TestCase):
    def test_toggles_that_are_off_are_turned_on(self):
        m = load()
        routes = base_routes()
        routes["automated-security-fixes"] = (200, {"enabled": False})
        routes["vulnerability-alerts"] = (404, {"message": "Not Found"})
        routes["private-vulnerability-reporting"] = (200, {"enabled": False})
        run = area(m, Fake(routes), repo(), "security")
        self.assertEqual(
            run.changes,
            [
                "Would turn on Dependabot alerts and the dependency graph",
                "Would turn on Dependabot security updates",
                "Would turn on private vulnerability reporting",
            ],
        )

    def test_release_immutability_that_is_on_is_turned_off(self):
        m = load()
        routes = base_routes()
        routes["immutable-releases"] = (200, {"enabled": True, "enforced_by_owner": False})
        run = area(m, Fake(routes), repo(), "security")
        self.assertEqual(run.changes, ["Would turn off release immutability"])

    def test_applying_turns_release_immutability_off_with_a_delete(self):
        m = load(apply=True)
        routes = base_routes()
        routes["immutable-releases"] = (200, {"enabled": True, "enforced_by_owner": False})
        fake = Fake(routes)
        run = area(m, fake, repo(), "security")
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
                run = area(m, fake, repo(), "security")
                self.assertEqual(run.changes, [])
                self.assertEqual(fake.writes(), [])

    def test_an_unreadable_toggle_is_a_note(self):
        m = load()
        routes = base_routes()
        routes["immutable-releases"] = (500, {"message": "x"})
        run = area(m, Fake(routes), repo(), "security")
        self.assertEqual(run.changes, [])
        self.assertIn("could not read release immutability", run.notes)

    def test_a_private_repository_skips_reporting_and_code_scanning(self):
        m = load()
        routes = base_routes()
        routes["private-vulnerability-reporting"] = (404, {"message": "Not Found"})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(routes)
        run = area(m, fake, repo(public=False), "security")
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
        run = area(m, Fake(routes), repo(), "code_scanning")
        self.assertEqual(run.changes, ["Would turn on CodeQL default setup"])

    def test_open_pull_requests_get_the_fork_note(self):
        m = load()
        run = area(m, Fake(), repo(open_pull_requests=True), "code_scanning")
        self.assertEqual(len(run.notes), 1)
        self.assertTrue(
            run.notes[0].startswith(
                "accepts pull requests from forks, which CodeQL default setup skips"
            )
        )

    def test_collaborator_only_pull_requests_get_no_fork_note(self):
        m = load()
        self.assertEqual(area(m, Fake(), repo(), "code_scanning").notes, [])

    def test_actions_turned_on_comes_before_default_setup(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": False})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(routes)
        run = m.Repository(fake, repo(), "x")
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
        run = m.Repository(fake, repo(), "x")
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
        run = m.Repository(Fake(routes), repo(), "x")
        run.run()
        self.assertIn(
            "Would turn Actions on, and allow selected actions only, pinned by full commit SHA",
            run.changes,
        )
        self.assertIn("Would turn on CodeQL default setup", run.changes)

    def test_an_unreadable_default_setup_is_a_note(self):
        m = load()
        routes = base_routes()
        routes["code-scanning/default-setup"] = (403, {"message": "Forbidden"})
        run = area(m, Fake(routes), repo(), "code_scanning")
        self.assertEqual(run.changes, [])
        self.assertEqual(run.notes, ["could not read CodeQL default setup: 403 Forbidden"])


class Actions(unittest.TestCase):
    def test_a_repository_in_line_changes_nothing(self):
        m = load()
        run = area(m, Fake(), repo(), "actions")
        self.assertEqual((run.changes, run.notes, run.errors), ([], [], []))

    def test_unreadable_reads_are_notes_and_retention_is_held(self):
        m = load()
        routes = base_routes()
        routes["actions/permissions/workflow"] = (403, {"message": "Forbidden"})
        routes["actions/permissions/fork-pr-contributor-approval"] = (500, {"message": "x"})
        routes["actions/permissions/artifact-and-log-retention"] = (200, {"days": 30})
        run = area(m, Fake(routes), repo(), "actions")
        self.assertIn("could not read the workflow token's permissions: 403 Forbidden", run.notes)
        self.assertIn("could not read who needs approval to run workflows: 500 x", run.notes)
        self.assertEqual(
            run.changes,
            ["Would keep checks, runs, statuses, artifacts and logs for GitHub's default 90 days"],
        )

    def test_a_write_token_and_loose_run_approval_are_tightened(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions/workflow"] = (
            200,
            {"default_workflow_permissions": "write", "can_approve_pull_request_reviews": True},
        )
        routes["actions/permissions/fork-pr-contributor-approval"] = (
            200,
            {"approval_policy": "first_time_contributors"},
        )
        fake = Fake(routes)
        run = area(m, fake, repo(), "actions")
        self.assertEqual(run.errors, [])
        self.assertEqual(
            run.changes,
            [
                "Did give the workflow token read access, never opening or approving pull requests",
                "Did require approval for every outside contributor's run",
            ],
        )
        self.assertEqual(
            {path.rsplit("/", 1)[1]: body for method, path, body in fake.calls if method == "PUT"},
            {
                "workflow": {
                    "default_workflow_permissions": "read",
                    "can_approve_pull_request_reviews": False,
                },
                "fork-pr-contributor-approval": {"approval_policy": "all_external_contributors"},
            },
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
        run = area(m, Fake(routes), repo(), "actions")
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
        run = area(m, fake, repo(), "actions")
        self.assertIn(
            "could not read the allowed actions, so they stay as they are: 500 x", run.errors
        )
        self.assertFalse(any(p.endswith("/selected-actions") for meth, p in fake.writes()))

    def test_all_actions_allowed_becomes_selected_actions_with_the_owner_s(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": True, "allowed_actions": "all"})
        fake = Fake(routes)
        area(m, fake, repo(), "actions")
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

    def test_a_line_says_where_an_apply_stops_allowing_verified_creators(self):
        m = load()
        routes = base_routes()
        routes["actions/permissions/selected-actions"][1]["verified_allowed"] = True
        run = area(m, Fake(routes), repo(), "actions")
        self.assertEqual(
            run.changes,
            [
                "Would allow GitHub's actions, plus the list as it is, and stop allowing verified "
                "creators"
            ],
        )
        # Actions is on already, so the line for the policy does not speak of it.
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": True, "allowed_actions": "all"})
        run = area(m, Fake(routes), repo(), "actions")
        self.assertIn("Would allow selected actions only, pinned by full commit SHA", run.changes)

    def test_a_line_says_where_an_apply_allows_more_than_the_repository_s_own_actions(self):
        routes = base_routes()
        routes["actions/permissions"][1]["allowed_actions"] = "local_only"
        run = area(load(), Fake(routes), repo(), "actions")
        self.assertIn(
            "Would allow selected actions, not the repository's own actions only, pinned by full "
            "commit SHA",
            run.changes,
        )

    def test_a_policy_set_without_its_list_says_what_that_blocks(self):
        # GitHub takes the list only once the policy allows selected actions, so a failure between
        # the two calls blocks every outside action the workflows use.
        said = (
            "now allows selected actions only, but the list of them was not set, so its workflows' "
            "outside actions are blocked: run Apply the settings again"
        )

        class Dropped(Fake):
            def call(self, method, path, body=None, accept=None):
                if method == "PUT" and path.endswith("/selected-actions"):
                    raise RuntimeError("unexpected EOF")
                return super().call(method, path, body, accept)

        refused = {("PUT", "selected-actions"): (502, {"message": "Server Error"})}
        for why, before, fakes, errors in (
            ("refused", "all", lambda r: Fake(r, write_failures=refused), 2),
            ("no answer", "all", Dropped, 2),
            # The list there before still holds.
            ("selected already", "selected", lambda r: Fake(r, write_failures=refused), 1),
            ("both set", "all", Fake, 0),
        ):
            with self.subTest(why=why):
                routes = base_routes()
                routes["actions/permissions"][1]["allowed_actions"] = before
                routes["actions/permissions/selected-actions"][1]["patterns_allowed"] = []
                run = load(apply=True).Repository(fakes(routes), repo(), "x")
                run.run()
                self.assertEqual(run.errors.count(said), 1 if errors == 2 else 0)
                self.assertEqual(len(run.errors), errors, run.errors)
        routes["actions/permissions"][1]["allowed_actions"] = "all"
        self.assertEqual(area(load(), Fake(routes), repo(), "actions").errors, [])

    def test_a_private_repository_skips_fork_approval_and_policies(self):
        m = load()
        fake = Fake()
        area(m, fake, repo(public=False), "actions")
        read = [p for _, p, _ in fake.calls]
        self.assertFalse(
            any("fork-pr-contributor-approval" in p or "actions/policies" in p for p in read)
        )


class WorkflowReads(unittest.TestCase):
    """Only a 404 for the workflows folder means the default branch has none. Any other failure to
    read the workflows is an error, and the allowed actions, CodeQL default setup and the rulesets,
    which they decide, stay as they are."""

    UNREAD = "so the allowed actions, CodeQL default setup and the rulesets stay as they are"

    def routes(self, m):
        """A repository a run would change in each of those: every action allowed, default setup
        off and no rulesets. Everything else is in line."""
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": True, "allowed_actions": "all"})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        routes["labels"] = (200, in_line_labels())
        return routes

    def test_a_missing_workflows_folder_means_none(self):
        m = load(apply=True)
        routes = self.routes(m)
        routes["contents/.github/workflows"] = (404, {"message": "Not Found"})
        fake = Fake(routes)
        run = area(m, fake, repo())
        self.assertEqual(run.errors, [])
        self.assertEqual(
            {path.split("/x/", 1)[1] for _, path in fake.writes()},
            {
                "actions/permissions",
                "actions/permissions/selected-actions",
                "code-scanning/default-setup",
                "rulesets",
            },
        )

    def test_a_failed_listing_changes_nothing_the_workflows_decide(self):
        m = load(apply=True)
        routes = self.routes(m)
        routes["contents/.github/workflows"] = (502, {"message": "Server Error"})
        fake = Fake(routes)
        run = area(m, fake, repo())
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            [f"could not read the default branch's workflows, {self.UNREAD}: 502 Server Error"],
        )

    def test_a_file_that_cannot_be_fetched_changes_nothing_they_decide(self):
        m = load(apply=True)
        routes = self.routes(m)
        listed = [{"type": "file", "name": "ci.yml", "path": ".github/workflows/ci.yml"}]
        routes["contents/.github/workflows"] = (200, listed)
        routes["contents/.github/workflows/ci.yml"] = (502, {"message": "Server Error"})
        fake = Fake(routes)
        run = area(m, fake, repo())
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            [
                f"could not read .github/workflows/ci.yml on the default branch, {self.UNREAD}: "
                "502 Server Error"
            ],
        )

    def test_a_file_yq_cannot_parse_changes_nothing_they_decide(self):
        m = load(apply=True)
        workflow = f"{OWNER}/x/.github/workflows/ci.yml@{DEFAULT_BRANCH}"
        fake = Fake(self.routes(m), files={workflow: "on: push\nenv:\n  LIMIT: .inf\n"})
        refused = "Error: json: unsupported value: +Inf"
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.dict(os.environ, {"PATH": refusing_yq(folder, refused)}),
        ):
            run = area(m, fake, repo())
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            [
                f"could not read .github/workflows/ci.yml on the default branch, {self.UNREAD}: "
                f"yq exited with 1: {refused}"
            ],
        )


def light_theme_contrast(color):
    """The contrast of a label's name with its color in GitHub's light theme, which writes the name
    in white on a color whose perceived lightness is under 0.453 and in black on any other, as
    Primer's IssueLabelToken does, with luminance and contrast as WCAG defines them."""
    r, g, b = (int(color[i : i + 2], 16) / 255 for i in (0, 2, 4))
    lightness = 0.2126 * r + 0.7152 * g + 0.0722 * b
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b))
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if lightness < 0.453:
        return 1.05 / (luminance + 0.05)
    return (luminance + 0.05) / 0.05


class Labels(unittest.TestCase):
    def test_the_labels_are_the_shared_labels_in_full_and_in_order(self):
        # Written out in fake_api, so a label dropped from the set or added to it fails here, as a
        # change to one fails each test of a repository in line, before an owner's run applies it
        # everywhere.
        self.assertEqual(load().LABELS, SHARED_LABELS)

    def test_labels_in_line_change_nothing_whatever_the_color_case(self):
        m = load()
        labels = in_line_labels()
        for label in labels:
            label["color"] = label["color"].upper()
        routes = base_routes()
        routes["labels"] = (200, labels)
        self.assertEqual(area(m, Fake(routes), repo(), "labels").changes, [])

    def test_a_missing_label_is_created_and_a_different_one_updated(self):
        # Each with its entry's name, color and description.
        m = load(apply=True)
        labels = in_line_labels()
        missing = labels.pop(0)
        wrong = labels[0]
        entry = dict(wrong)
        wrong.update(name=wrong["name"].upper(), color="000000")
        routes = base_routes()
        routes["labels"] = (200, labels)
        fake = Fake(routes)
        run = area(m, fake, repo(), "labels")
        self.assertEqual(
            run.changes,
            [
                f"Did create label '{missing['name']}'",
                f"Did update label '{wrong['name'].lower()}'",
            ],
        )
        quoted = wrong["name"].replace(" ", "%20").replace(":", "%3A")
        self.assertEqual(
            fake.writes(),
            [("POST", f"repos/{OWNER}/x/labels"), ("PATCH", f"repos/{OWNER}/x/labels/{quoted}")],
        )
        self.assertEqual(
            [body for method, _, body in fake.calls if method != "GET"],
            [
                missing,
                {
                    "new_name": entry["name"],
                    "color": entry["color"],
                    "description": entry["description"],
                },
            ],
        )

    def test_a_dry_run_says_what_it_would_create_and_update_and_writes_nothing(self):
        m = load()
        labels = in_line_labels()
        missing = labels.pop(0)
        labels[0]["color"] = "000000"
        routes = base_routes()
        routes["labels"] = (200, labels)
        fake = Fake(routes)
        run = area(m, fake, repo(), "labels")
        self.assertEqual(
            run.changes,
            [
                f"Would create label '{missing['name']}'",
                f"Would update label '{labels[0]['name']}'",
            ],
        )
        self.assertEqual(fake.writes(), [])

    def test_a_label_whose_name_differs_only_in_case_is_renamed_not_created(self):
        # The run matches it to its entry in any case, and its name's case alone is a difference
        # it sets right.
        m = load(apply=True)
        labels = in_line_labels()
        critical = next(label for label in labels if label["name"] == "priority: critical")
        critical["name"] = "Priority: Critical"
        routes = base_routes()
        routes["labels"] = (200, labels)
        fake = Fake(routes)
        run = area(m, fake, repo(), "labels")
        self.assertEqual(run.changes, ["Did update label 'priority: critical'"])
        self.assertEqual(
            fake.writes(), [("PATCH", f"repos/{OWNER}/x/labels/Priority%3A%20Critical")]
        )
        patch = next(body for method, _, body in fake.calls if method == "PATCH")
        self.assertEqual(patch["new_name"], "priority: critical")

    def test_a_label_outside_the_shared_set_stays(self):
        # A label the repository added for itself. The run creates and updates the shared labels,
        # and never deletes one.
        m = load(apply=True)
        own = {
            "name": "github_actions",
            "color": "000000",
            "description": "Pull requests that update GitHub Actions code",
        }
        routes = base_routes()
        routes["labels"] = (200, in_line_labels() + [own])
        fake = Fake(routes)
        run = area(m, fake, repo(), "labels")
        self.assertEqual(run.changes, [])
        self.assertEqual(run.errors, [])
        self.assertEqual(fake.writes(), [])

    def test_unreadable_labels_are_an_error(self):
        m = load()
        routes = base_routes()
        routes["labels"] = (403, {"message": "Forbidden"})
        run = area(m, Fake(routes), repo(), "labels")
        self.assertEqual(run.changes, [])
        self.assertEqual(
            run.errors, ["could not read the labels: listing failed with 403: Forbidden"]
        )

    def test_the_other_areas_still_run_where_the_labels_cannot_be_read(self):
        # A whole run reads and reports as it does where the labels are in line, the rulesets that
        # come after the labels included, and the error is its only difference.
        m = load()
        readable = base_routes()
        readable["labels"] = (200, in_line_labels())
        unreadable = base_routes()
        unreadable["labels"] = (403, {"message": "Forbidden"})
        fine, failing = Fake(readable), Fake(unreadable)
        in_line = area(m, fine, repo())
        run = area(m, failing, repo())
        self.assertEqual(in_line.errors, [])
        self.assertEqual(
            run.errors, ["could not read the labels: listing failed with 403: Forbidden"]
        )
        self.assertIn("Would create ruleset 'Integration'", run.changes)
        self.assertEqual(run.changes, in_line.changes)
        self.assertEqual(run.notes, in_line.notes)
        self.assertEqual(failing.calls, fine.calls)

    def test_github_s_question_label_is_described_by_what_adding_it_does(self):
        # GitHub's own text asks for more information, which would lead a triager to add the label
        # to an issue that lacks details, yet Discussion Posts points it to Q&A and closes it.
        m = load(apply=True)
        labels = in_line_labels()
        question = next(label for label in labels if label["name"] == "question")
        question["description"] = "Further information is requested"
        routes = base_routes()
        routes["labels"] = (200, labels)
        fake = Fake(routes)
        run = area(m, fake, repo(), "labels")
        self.assertEqual(run.changes, ["Did update label 'question'"])
        patch = next(body for method, _, body in fake.calls if method == "PATCH")
        self.assertIn("points to Q&A and closes", patch["description"])

    def test_github_s_accessibility_pink_is_darkened_until_its_name_reads_at_4_5_to_1(self):
        # On GitHub's own pink, the label's white name reads at 3.43:1, under the 4.5:1 that text
        # needs.
        self.assertLess(light_theme_contrast("f143ab"), 4.5)
        m = load()
        labels = in_line_labels()
        accessibility = next(label for label in labels if label["name"] == "accessibility")
        self.assertGreaterEqual(light_theme_contrast(accessibility["color"]), 4.5)
        accessibility["color"] = "f143ab"
        routes = base_routes()
        routes["labels"] = (200, labels)
        run = area(m, Fake(routes), repo(), "labels")
        self.assertEqual(run.changes, ["Would update label 'accessibility'"])


class PrivateNames(unittest.TestCase):
    """A run's notes, errors and changes reach its public summary, and its notes and errors its log
    too, so a private repository's never hold its name, and count its workflows, branches, checks
    and outside actions rather than name them."""

    def setUp(self):
        self.m = load()

    def private(self, routes=None, files=None):
        data = repo(public=False, full_name=f"{OWNER}/Hollow-Quince", name="Hollow-Quince")
        return self.m.Repository(Fake(routes, files=files), data, "private repository 3")

    def test_an_error_that_repeats_its_name_gives_its_number(self):
        routes = base_routes()
        message = f"Could not resolve to a Repository with the name '{OWNER}/hollow-quince'."
        routes["actions/permissions"] = (404, {"message": message})
        run = self.private(routes)
        run.actions()
        self.assertEqual(
            run.errors,
            [
                "could not read the Actions permissions: 404 Could not resolve to a Repository "
                "with the name 'private repository 3'."
            ],
        )

    def test_a_note_that_repeats_its_name_gives_its_number(self):
        routes = base_routes()
        routes["actions/permissions/workflow"] = (403, {"message": "HOLLOW-QUINCE is locked"})
        run = self.private(routes)
        run.actions()
        self.assertEqual(
            run.notes,
            ["could not read the workflow token's permissions: 403 private repository 3 is locked"],
        )

    def test_a_name_that_is_a_common_word_leaves_the_script_s_own_words_whole(self):
        # Anyone can read the script, so a gap in one of its sentences would show the name.
        for name, said in (
            ("projects", "the token cannot see the projects the account owns"),
            ("workflow", "no workflow on the default branch reports a required check"),
        ):
            with self.subTest(name=name):
                data = repo(public=False, full_name=f"{OWNER}/{name}", name=name, has_projects=True)
                run = self.m.Repository(Fake(), data, "private repository 3")
                run.features_and_merging()
                run.rulesets()
                self.assertTrue(any(said in note for note in run.notes), run.notes)

    def test_a_name_among_the_words_the_script_adds_to_an_error_is_not_cleaned_there(self):
        missing = "yq is missing from the runner, so the workflows cannot be read"
        for name, error, shown in (
            ("address", 'Get "https://api.github.com/x": EOF', "Get an address on GitHub: EOF"),
            ("GitHub", 'Get "https://api.github.com/x": EOF', "Get an address on GitHub: EOF"),
            ("https", 'Get "https://api.github.com/x', "Get an address on GitHub"),
            ("listing", "listing failed with 502: no listing", "listing failed with 502: no {}"),
            # Only as whole words, so not where a longer name ends in one.
            ("my-listing", "my-listing failed with 5", "{} failed with 5"),
            ("graphql", "GraphQL failed with 502: Bad", "GraphQL failed with 502: Bad"),
            ("response", "gh failed with no response", "gh failed with no response"),
            ("yq", "yq exited with 1: yq", "yq exited with 1: {}"),
            ("runner", missing, missing),
            # GitHub's own words lose it before an address as after one.
            ("x", 'x: "https://api.github.com/x": x', "{}: an address on GitHub: {}"),
        ):
            with self.subTest(name=name):
                data = repo(public=False, full_name=f"{OWNER}/{name}", name=name)
                run = self.m.Repository(Fake(), data, "private repository 3")
                self.assertEqual(run.redact(error), shown.replace("{}", "private repository 3"))

    def test_a_call_with_no_answer_shows_no_file_or_branch_name(self):
        # gh quotes the call's whole address where the connection drops. The default branch's name
        # is in each address that reads its workflows.
        workflow = ".github/workflows/deploy-to-staging.yml"
        listed = [{"type": "file", "name": "deploy-to-staging.yml", "path": workflow}]
        for dropped, area_name in (
            ("contents/.github/workflows?ref=payroll", "actions"),
            (f"contents/{workflow}?ref=payroll", "actions"),
            ("branches/feature%2Fpayroll/protection", "rulesets"),
        ):
            with self.subTest(dropped=dropped):
                routes = base_routes()
                routes["branches"] = (200, [{"name": "feature/payroll"}])
                if area_name == "actions":
                    routes["contents/.github/workflows"] = (200, listed)
                run = self.private(routes)
                run.repo["default_branch"] = "payroll"
                get = run.api.get

                def drop(path, accept=None, get=get, dropped=dropped):
                    if path.endswith(dropped):
                        raise RuntimeError(f'Get "https://api.github.com/{path}": unexpected EOF')
                    return get(path, accept)

                run.api.get = drop
                run.run()
                shown = "\n".join(run.changes + run.notes + run.errors)
                self.assertIn("Get an address on GitHub: unexpected EOF", shown)
                for name in ("payroll", "staging", "Quince", "github.com"):
                    self.assertNotIn(name, shown)

    @needs_yq
    def test_a_workflow_file_is_read_by_its_name_in_quotes(self):
        # gh refuses an address with a % of its own, on every run.
        name = "100%.yml"
        fake = Fake(files={f"{OWNER}/x/.github/workflows/{name}@{DEFAULT_BRANCH}": "on: push\n"})
        run = area(self.m, fake, repo(), "actions")
        self.assertEqual(run.errors, [])
        read = [path for _, path, _ in fake.calls if path.split("?")[0].endswith(".yml")]
        self.assertEqual(
            read,
            [f"repos/{OWNER}/x/contents/.github/workflows/100%25.yml?ref={DEFAULT_BRANCH}"],
        )

    def test_only_its_name_as_a_whole_word_is_replaced(self):
        routes = base_routes()
        routes["actions/permissions"] = (
            404,
            {"message": "Hollow-Quince is not hollow-quinces or hollow-quince2"},
        )
        run = self.private(routes)
        run.actions()
        self.assertEqual(
            run.errors,
            [
                "could not read the Actions permissions: 404 private repository 3 is not "
                "hollow-quinces or hollow-quince2"
            ],
        )

    def test_a_public_repository_s_error_keeps_its_name(self):
        message = f"Could not resolve to a Repository with the name '{OWNER}/hollow-quince'."
        routes = base_routes()
        routes["actions/permissions"] = (404, {"message": message})
        data = repo(full_name=f"{OWNER}/Hollow-Quince", name="Hollow-Quince")
        run = area(self.m, Fake(routes), data, "actions")
        self.assertEqual(run.errors, [f"could not read the Actions permissions: 404 {message}"])

    @needs_yq
    def test_a_filtered_workflow_is_not_named(self):
        workflow = f"{OWNER}/Hollow-Quince/.github/workflows/deploy-to-staging.yml"
        filtered = (
            "on:\n  pull_request:\n    paths: ['src/**']\n"
            "jobs:\n  lint:\n    runs-on: x\n    steps: []\n"
        )
        run = self.private(files={f"{workflow}@{DEFAULT_BRANCH}": filtered})
        self.assertEqual(run.required_checks(), [])
        self.assertEqual(
            run.notes,
            [
                "a workflow filters its pull_request trigger by paths, so no ruleset requires its "
                "checks: every required check runs on every pull request (Branch Protection)"
            ],
        )

    @needs_yq
    def test_a_matrix_it_cannot_name_names_no_job(self):
        workflow = f"{OWNER}/Hollow-Quince/.github/workflows/deploy-to-staging.yml"
        matrix = (
            "on: [pull_request]\njobs:\n  test:\n    strategy:\n"
            "      matrix: ${{ fromJSON(needs.plan.outputs.matrix) }}\n"
        )
        run = self.private(files={f"{workflow}@{DEFAULT_BRANCH}": matrix})
        self.assertEqual(run.required_checks(), [])
        self.assertEqual(
            run.notes,
            [
                "a job has a matrix whose checks the run cannot name, so no ruleset requires "
                "them: add them to the rulesets by hand (Branch Protection)"
            ],
        )

    @needs_yq
    def test_a_job_named_another_way_names_neither_job_nor_check(self):
        workflow = f"{OWNER}/Hollow-Quince/.github/workflows/deploy-to-staging.yml"
        lint = "on: [pull_request]\njobs:\n  lint:\n    name: Style check\n"
        run = self.private(files={f"{workflow}@{DEFAULT_BRANCH}": lint})
        self.assertEqual(run.required_checks(), [])
        self.assertEqual(
            run.notes,
            [
                "a job whose ID is lint, test or build reports under another name, so no ruleset "
                "requires it: name it after its ID, or drop its name (Branch Protection)"
            ],
        )

    def test_a_workflow_yq_cannot_parse_is_neither_named_nor_quoted(self):
        # yq's error can quote the file it refuses.
        workflow = f"{OWNER}/Hollow-Quince/.github/workflows/deploy-to-staging.yml"
        text = "on: push\nenv:\n  LIMIT: 99999999999999999999\n"
        run = self.private(files={f"{workflow}@{DEFAULT_BRANCH}": text})
        refused = 'Error: strconv.ParseInt: parsing "99999999999999999999": value out of range'
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.dict(os.environ, {"PATH": refusing_yq(folder, refused)}),
        ):
            run.actions()
        self.assertEqual(
            run.errors,
            [
                "could not read a workflow on the default branch, so the allowed actions, CodeQL "
                "default setup and the rulesets stay as they are"
            ],
        )

    def test_classic_protection_gives_how_many_branches(self):
        for held, said in (
            (["Development"], "1 branch"),
            (["Development", "hotfix/login"], "2 branches"),
        ):
            with self.subTest(held=held):
                routes = base_routes()
                routes["branches"] = (200, [{"name": name} for name in held])
                for name in held:
                    routes[f"branches/{name.replace('/', '%2F')}/protection"] = (200, {"url": "x"})
                run = self.private(routes)
                run.rulesets()
                self.assertIn(
                    f"classic branch protection still holds {said}: convert it to a ruleset, "
                    "then delete it (Branch Protection)",
                    run.notes,
                )
                self.assertFalse(any("hotfix" in note for note in run.notes), run.notes)

    def test_a_stale_check_gives_how_many_checks(self):
        routes = base_routes()
        saved = in_line_rulesets(checks=["deploy-staging", "e2e"], codeql=False)
        routes["rulesets"] = (200, saved)
        run = self.private(routes)
        run.rulesets()
        self.assertIn(
            "ruleset 'Integration' requires 2 checks, which no workflow on the default branch "
            "reports, so a pull request waits on it: rename or remove it",
            run.notes,
        )
        named = [n for n in run.notes if "deploy-staging" in n or "e2e" in n]
        self.assertEqual(named, [])

    @needs_yq
    def test_its_allowed_actions_line_names_only_the_owner_s_pattern(self):
        workflow = f"{OWNER}/Hollow-Quince/.github/workflows/build.yml@{DEFAULT_BRANCH}"
        uses = (
            "on: push\njobs:\n  build:\n    runs-on: x\n    steps:\n"
            "      - uses: other/action@abc\n"
        )
        for have, said in (
            ([], f"`{OWNER}/*` and 1 outside action"),
            ([f"{OWNER}/*", "other/action@*"], "the list as it is"),
        ):
            with self.subTest(have=have):
                routes = base_routes()
                routes["actions/permissions/selected-actions"] = (
                    200,
                    {
                        "github_owned_allowed": False,
                        "verified_allowed": False,
                        "patterns_allowed": have,
                    },
                )
                run = self.private(routes, files={workflow: uses})
                run.selected_actions(True)
                self.assertEqual(run.changes, [f"Would allow GitHub's actions, plus {said}"])


if __name__ == "__main__":
    unittest.main()
