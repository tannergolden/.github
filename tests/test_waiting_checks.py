"""Required checks that some pull requests never get, and rulesets that require none of a
repository's own."""

import unittest

from fake_api import (
    DEFAULT_BRANCH,
    DOT_GITHUB,
    OWNER,
    STALE,
    Fake,
    area,
    base_routes,
    in_line_rulesets,
    load,
    repo,
)


def routes_with(rulesets):
    return {**base_routes(), "rulesets": (200, rulesets)}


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


if __name__ == "__main__":
    unittest.main()
