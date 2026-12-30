"""What a run changes in a repository: its features, who may open issues and pull requests, how it
merges, and its labels, in a dry run and when applying, and what a private repository's notes and
errors leave out of the public log."""

import unittest
from types import SimpleNamespace
from unittest import mock

from fake_api import (
    MERGE_OPTIONS,
    OWNER,
    SHARED_LABELS,
    Fake,
    area,
    base_routes,
    in_line_labels,
    load,
    repo,
)


class Applying(unittest.TestCase):
    def test_a_dry_run_reports_and_writes_nothing(self):
        fake = Fake()
        run = area(load(), fake, repo(delete_branch_on_merge=False), "features_and_merging")
        self.assertEqual(run.changes, ["Would set delete_branch_on_merge = true"])
        self.assertEqual(fake.writes(), [])

    def test_applying_makes_the_call_and_says_it_did(self):
        fake = Fake()
        run = area(
            load(apply=True), fake, repo(delete_branch_on_merge=False), "features_and_merging"
        )
        self.assertEqual(run.changes, ["Did set delete_branch_on_merge = true"])
        self.assertEqual(fake.writes(), [("PATCH", f"repos/{OWNER}/x")])

    def test_a_refused_call_is_an_error_with_github_s_reason(self):
        fake = Fake(write_failures={("PATCH", "repos/"): (403, {"message": "Nope"})})
        run = area(
            load(apply=True), fake, repo(delete_branch_on_merge=False), "features_and_merging"
        )
        self.assertEqual(run.changes, [])
        self.assertEqual(run.errors, ["set delete_branch_on_merge = true: 403 Nope"])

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
        fake = Fake({**base_routes(), "labels": (200, in_line_labels()[1:])})
        run = m.Repository(fake, repo(), "x")
        with mock.patch.object(run, "features_and_merging", side_effect=KeyError("boom")):
            run.features_and_merging.__name__ = "features_and_merging"
            run.run()
        self.assertEqual(run.errors, ["features_and_merging: 'boom'"])
        self.assertEqual(run.changes, ["Would create label 'priority: critical'"])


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


def ruleset_listing(*names):
    return (200, [{"id": n, "name": name} for n, name in enumerate(names, 1)])


def first_run():
    """The answers for a repository no run has set up, which holds no rulesets."""
    return {**base_routes(), "rulesets": (200, [])}


class WhoMayOpen(unittest.TestCase):
    """The first run limits issues and pull requests to collaborators; later runs keep what the
    owner opened by hand."""

    def issues_open_to_all(self):
        return {
            "issueCreationPolicy": (200, {"data": {"repository": {"issueCreationPolicy": "ALL"}}})
        }

    def test_the_first_run_limits_pull_requests_to_collaborators(self):
        m = load()
        run = area(m, Fake(first_run()), repo(open_pull_requests=True), "features_and_merging")
        self.assertEqual(
            run.changes, ['Would set pull_request_creation_policy = "collaborators_only"']
        )
        self.assertFalse(run.open_pull_requests)

    def test_once_set_up_pull_requests_opened_by_hand_stay_open(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = ruleset_listing("Integration", "Release tags")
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
        fake = Fake(routes)
        run = area(m, fake, repo(open_pull_requests=True))
        self.assertEqual(fake.writes(), [])
        self.assertTrue(any("cannot tell whether that was set by hand" in n for n in run.notes))
        self.assertEqual(
            run.errors, ["could not read rulesets, so they stay as they are: 502 Server Error"]
        )

    def test_the_first_run_limits_issues_to_collaborators(self):
        m = load(apply=True)
        fake = Fake(first_run(), graphql=self.issues_open_to_all())
        run = area(m, fake, repo(), "features_and_merging")
        self.assertEqual(run.changes, ["Did let only collaborators open issues"])
        self.assertEqual(len(fake.mutations()), 1)
        self.assertIn("issueCreationPolicy: COLLABORATORS_ONLY", fake.mutations()[0])

    def test_once_set_up_issues_opened_by_hand_stay_open(self):
        m = load()
        routes = base_routes()
        routes["rulesets"] = ruleset_listing("Mine", "Release tags")
        run = area(m, Fake(routes, graphql=self.issues_open_to_all()), repo(), "issue_creation")
        self.assertEqual(run.changes, [])
        self.assertIn(
            "lets everyone open issues, which the run takes as set by hand and leaves: limit it by "
            "hand if it was not (Repository Settings)",
            run.notes,
        )

    def test_a_ruleset_of_the_repository_s_own_does_not_count_as_set_up(self):
        # Nor does one under a name the run gives its own, but for the last one it makes.
        m = load()
        routes = base_routes()
        routes["rulesets"] = ruleset_listing("Mine", "Release")
        run = area(m, Fake(routes, graphql=self.issues_open_to_all()), repo(), "issue_creation")
        self.assertEqual(run.changes, ["Would let only collaborators open issues"])

    def test_an_unreadable_issue_policy_is_left_with_a_note(self):
        m = load()
        fake = Fake(graphql={"issueCreationPolicy": (502, {"message": "Bad gateway"})})
        run = area(m, fake, repo(), "issue_creation")
        self.assertEqual(run.changes, [])
        self.assertTrue(run.notes[0].startswith("could not read who may open issues"), run.notes)


class Discussions(unittest.TestCase):
    def test_a_repository_without_them_gets_them(self):
        run = area(load(), Fake(), repo(has_discussions=False), "features_and_merging")
        self.assertEqual(run.changes, ["Would set has_discussions = true"])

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


def luminance(color):
    """How light COLOR is, from 0 for black to 1 for white, as WCAG defines it."""
    channels = (int(color[i : i + 2], 16) / 255 for i in (0, 2, 4))
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def light_theme_contrast(color):
    """The contrast of a label's name with its color in GitHub's light theme, which writes the name
    in white on a color whose perceived lightness is under 0.453 and in black on any other, as
    Primer's IssueLabelToken does, with contrast as WCAG defines it."""
    r, g, b = (int(color[i : i + 2], 16) / 255 for i in (0, 2, 4))
    lightness = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if lightness < 0.453:
        return 1.05 / (luminance(color) + 0.05)
    return (luminance(color) + 0.05) / 0.05


class Labels(unittest.TestCase):
    def test_the_labels_are_the_shared_labels_in_full_and_in_order(self):
        # Written out in fake_api, so a label dropped from the set or added to it fails here, as a
        # change to one fails each test of a repository in line, before an owner's run applies it
        # everywhere.
        self.assertEqual(load().LABELS, SHARED_LABELS)

    def test_each_label_reads_and_no_two_with_one_prefix_share_a_color(self):
        prefixes = {}
        for name, color, _ in load().LABELS:
            with self.subTest(name=name):
                self.assertGreaterEqual(light_theme_contrast(color), 4.5)
            if ": " in name:
                prefixes.setdefault(name.split(": ")[0], []).append(color)
        for prefix, colors in prefixes.items():
            with self.subTest(prefix=prefix):
                self.assertEqual(len(set(colors)), len(colors))

    def test_the_heavier_a_label_the_darker_its_color(self):
        colors = {name: color for name, color, _ in load().LABELS}
        for prefix, values in {
            "priority": ("critical", "high", "medium", "low"),
            "risk": ("critical", "high", "medium", "low", "none"),
            "semver": ("major", "minor", "patch", "none"),
            "size": ("extra large", "large", "medium", "small", "extra small"),
        }.items():
            with self.subTest(prefix=prefix):
                lights = [luminance(colors[f"{prefix}: {value}"]) for value in values]
                self.assertEqual(lights, sorted(lights))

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

    def test_github_s_question_label_is_described_by_what_adding_it_does(self):
        # GitHub's own text asks for more information, which would lead a triager to add the label
        # to an issue that lacks details, yet the label sends an issue to Q&A and closes it.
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
    """A run's notes and errors reach its public summary and its log, so a private repository's
    never hold its name."""

    def setUp(self):
        self.m = load(apply=True)

    def private(self, said):
        """The run of a private repository whose one change GitHub refuses, in the words SAID."""
        data = repo(
            public=False,
            full_name=f"{OWNER}/Hollow-Quince",
            name="Hollow-Quince",
            delete_branch_on_merge=False,
        )
        fake = Fake(write_failures={("PATCH", "repos/"): (404, {"message": said})})
        run = self.m.Repository(fake, data, "private repository 3")
        run.run()
        return run

    def test_an_error_that_repeats_its_name_gives_its_number(self):
        said = f"Could not resolve to a Repository with the name '{OWNER}/hollow-quince'."
        self.assertEqual(
            self.private(said).errors,
            [
                "set delete_branch_on_merge = true: 404 Could not resolve to a Repository with the "
                "name 'private repository 3'."
            ],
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

    def test_a_note_that_repeats_its_name_gives_its_number(self):
        data = repo(public=False, full_name=f"{OWNER}/Hollow-Quince", name="Hollow-Quince")
        locked = (403, {"message": "HOLLOW-QUINCE is locked"})
        fake = Fake(graphql={"issueCreationPolicy": locked})
        run = self.m.Repository(fake, data, "private repository 3")
        run.features_and_merging()
        self.assertEqual(
            run.notes,
            [
                "could not read who may open issues, so it stays as it is: GraphQL failed with "
                "403: private repository 3 is locked"
            ],
        )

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

    def test_a_call_with_no_answer_shows_no_address(self):
        # gh quotes the call's whole address where the connection drops.
        data = repo(public=False, full_name=f"{OWNER}/Hollow-Quince", name="Hollow-Quince")
        data["delete_branch_on_merge"] = False
        run = self.m.Repository(Fake(), data, "private repository 3")

        def drop(method, path, body=None, accept=None):
            raise RuntimeError(f'Patch "https://api.github.com/{path}": unexpected EOF')

        run.api.call = drop
        run.run()
        lost = "Patch an address on GitHub: unexpected EOF"
        self.assertEqual(
            run.errors,
            [
                f"features_and_merging: {lost}",
                f"actions: {lost}",
                f"security: {lost}",
                f"could not read the labels: {lost}",
                f"rulesets: {lost}",
            ],
        )

    def test_only_its_name_as_a_whole_word_is_replaced(self):
        run = self.private("Hollow-Quince is not hollow-quinces or hollow-quince2")
        self.assertEqual(
            run.errors,
            [
                "set delete_branch_on_merge = true: 404 private repository 3 is not hollow-quinces "
                "or hollow-quince2"
            ],
        )

    def test_a_public_repository_s_error_keeps_its_name(self):
        said = f"Could not resolve to a Repository with the name '{OWNER}/x'."
        fake = Fake(write_failures={("PATCH", "repos/"): (404, {"message": said})})
        run = area(self.m, fake, repo(delete_branch_on_merge=False), "features_and_merging")
        self.assertEqual(run.errors, [f"set delete_branch_on_merge = true: 404 {said}"])


if __name__ == "__main__":
    unittest.main()
