"""What a run changes in a repository, in a dry run and when applying, and what a private
repository's errors leave out of the public log."""

import unittest
from unittest import mock

from fake_api import MERGE_OPTIONS, OWNER, Fake, area, load, repo


class Applying(unittest.TestCase):
    def test_a_dry_run_reports_and_writes_nothing(self):
        fake = Fake()
        run = area(load(), fake, repo(delete_branch_on_merge=False), "merging")
        self.assertEqual(run.changes, ["Would set delete_branch_on_merge = true"])
        self.assertEqual(fake.writes(), [])

    def test_applying_makes_the_call_and_says_it_did(self):
        fake = Fake()
        run = area(load(apply=True), fake, repo(delete_branch_on_merge=False), "merging")
        self.assertEqual(run.changes, ["Did set delete_branch_on_merge = true"])
        self.assertEqual(fake.writes(), [("PATCH", f"repos/{OWNER}/x")])

    def test_a_refused_call_is_an_error_with_github_s_reason(self):
        fake = Fake(write_failures={("PATCH", "repos/"): (403, {"message": "Nope"})})
        run = area(load(apply=True), fake, repo(delete_branch_on_merge=False), "merging")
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
        run = area(m, fake, repo(delete_branch_on_merge=False), "merging")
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

    def test_an_area_that_fails_is_an_error_and_never_stops_the_run(self):
        m = load()
        run = m.Repository(Fake(), repo(), "x")
        with mock.patch.object(run, "merging", side_effect=KeyError("boom")):
            run.merging.__name__ = "merging"
            run.run()
        self.assertEqual(run.errors, ["merging: 'boom'"])


class Merging(unittest.TestCase):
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
            "merging",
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
            "merging",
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
        area(m, fake, repo(squash_merge_commit_message="PR_BODY"), "merging")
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
        area(m, fake, repo(merge_commit_title="MERGE_MESSAGE"), "merging")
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
        run = area(m, Fake(), data, "merging")
        self.assertEqual(run.changes, ["Would set web_commit_signoff_required = true"])
        # The same words in a report and an apply, so they claim nothing a report did not do.
        self.assertEqual(
            run.notes,
            [
                "GitHub did not return 'web_commit_signoff_required', so the run sets it without "
                "comparing; the token may lack Contents: write"
            ],
        )


class PrivateNames(unittest.TestCase):
    """A run's errors reach its public summary and its log, so a private repository's never hold its
    name."""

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

    def test_a_name_among_the_words_the_script_adds_to_an_error_is_not_cleaned_there(self):
        for name, error, shown in (
            ("address", 'Get "https://api.github.com/x": EOF', "Get an address on GitHub: EOF"),
            ("GitHub", 'Get "https://api.github.com/x": EOF', "Get an address on GitHub: EOF"),
            ("https", 'Get "https://api.github.com/x', "Get an address on GitHub"),
            ("listing", "listing failed with 502: no listing", "listing failed with 502: no {}"),
            # Only as whole words, so not where a longer name ends in one.
            ("my-listing", "my-listing failed with 5", "{} failed with 5"),
            ("response", "gh failed with no response", "gh failed with no response"),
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
        self.assertEqual(run.errors, ["merging: Patch an address on GitHub: unexpected EOF"])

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
        run = area(self.m, fake, repo(delete_branch_on_merge=False), "merging")
        self.assertEqual(run.errors, [f"set delete_branch_on_merge = true: 404 {said}"])


if __name__ == "__main__":
    unittest.main()
