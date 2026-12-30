"""The checks the rulesets require: which jobs count, and the names they report under."""

import unittest
from pathlib import Path

from fake_api import (
    DEFAULT_BRANCH,
    DOT_GITHUB,
    OWNER,
    UNNAMED,
    Fake,
    area,
    base_routes,
    in_line_rulesets,
    load,
    repo,
)
from fake_gh import needs_yq
from workflow_files import read

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
SHARED_BASELINE_CHECKS = (
    "jobs:\n  secret-scan:\n    name: Gitleaks\n    runs-on: ubuntu-24.04\n    steps: []\n"
)
SHARED_DEPENDENCY_REVIEW = (
    "jobs:\n  review:\n    name: Review\n    runs-on: ubuntu-24.04\n    steps: []\n"
)


def caller(job, workflow, ref="@abc"):
    return f"""on:
  pull_request:
jobs:
  {job}:
    uses: {workflow}{ref}
"""


def files(repository=f"{OWNER}/x", **workflows):
    """The repository's workflow files by name, on its default branch, plus the shared workflows
    .github serves at the ref a caller pins and on its own default branch, keyed as the fake API
    keys them."""
    found = {
        f"{repository}/.github/workflows/{name}.yml@{DEFAULT_BRANCH}": text
        for name, text in workflows.items()
    }
    shared = f"{DOT_GITHUB}/.github/workflows"
    for ref in ("abc", DEFAULT_BRANCH):
        found[f"{shared}/baseline-checks.yml@{ref}"] = SHARED_BASELINE_CHECKS
        found[f"{shared}/dependency-review.yml@{ref}"] = SHARED_DEPENDENCY_REVIEW
    return found


@needs_yq
class RequiredChecks(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def checks(self, workflows, **repo_fields):
        run = self.m.Repository(Fake(files=workflows), repo(**repo_fields), "x")
        return run.required_checks(), run.notes

    def test_a_shared_check_is_named_as_the_caller_reports_it(self):
        found, _ = self.checks(
            files(
                secret=caller(
                    "baseline-checks", f"{OWNER}/.github/.github/workflows/baseline-checks.yml"
                )
            )
        )
        self.assertEqual(found, ["baseline-checks / Gitleaks"])

    def test_a_shared_check_is_read_from_dot_github_at_the_pinned_ref(self):
        # Since the pin, .github's default branch has renamed the job, and the calling repository
        # has a file of its own by that name.
        shared = ".github/workflows/baseline-checks.yml"
        workflows = files(secret=caller("baseline-checks", f"{DOT_GITHUB}/{shared}"))
        workflows[f"{DOT_GITHUB}/{shared}@{DEFAULT_BRANCH}"] = SHARED_BASELINE_CHECKS.replace(
            "Gitleaks", "Secrets"
        )
        workflows[f"{OWNER}/x/{shared}@{DEFAULT_BRANCH}"] = SHARED_BASELINE_CHECKS.replace(
            "Gitleaks", "Own scan"
        )
        self.assertEqual(self.checks(workflows)[0], ["baseline-checks / Gitleaks"])

    def test_a_uses_line_may_name_the_account_in_any_case(self):
        workflow = f"{OWNER.capitalize()}/.github/.github/workflows/baseline-checks.yml"
        found, _ = self.checks(files(secret=caller("baseline-checks", workflow)))
        self.assertEqual(found, ["baseline-checks / Gitleaks"])

    def test_every_shared_check_that_judges_a_change_is_required_and_no_labeler(self):
        workflows = files()
        jobs, judged = [], []
        for name, judges in self.m.CHECK_JOBS.items():
            body = "".join(
                f"  {job}:\n    name: Run {job}\n    runs-on: ubuntu-24.04\n    steps: []\n"
                for job in sorted(judges)
            )
            workflows[f"{DOT_GITHUB}/.github/workflows/{name}.yml@abc"] = "jobs:\n" + body
            jobs.append(f"  {name}:\n    uses: {OWNER}/.github/.github/workflows/{name}.yml@abc\n")
            judged += [f"{name} / Run {job}" for job in judges]
        for name in ("pr-labels", "pr-size", "merge-conflict"):
            workflows[f"{DOT_GITHUB}/.github/workflows/{name}.yml@abc"] = (
                "jobs:\n  label:\n    name: Label\n    runs-on: ubuntu-24.04\n    steps: []\n"
            )
            jobs.append(f"  {name}:\n    uses: {OWNER}/.github/.github/workflows/{name}.yml@abc\n")
        caller_file = f"{OWNER}/x/.github/workflows/pr.yml@{DEFAULT_BRANCH}"
        workflows[caller_file] = "on:\n  pull_request:\njobs:\n" + "".join(jobs)
        found, _ = self.checks(workflows)
        self.assertEqual(found, sorted(judged))

    def test_a_labeler_beside_a_check_in_one_workflow_is_not_required(self):
        name, (job,) = next((n, j) for n, j in self.m.CHECK_JOBS.items() if len(j) == 1)
        workflows = files(pr=caller(name, f"{OWNER}/.github/.github/workflows/{name}.yml"))
        workflows[f"{DOT_GITHUB}/.github/workflows/{name}.yml@abc"] = (
            f"jobs:\n  {job}:\n    name: Judge\n    runs-on: x\n    steps: []\n"
            "  label:\n    name: Label\n    runs-on: x\n    steps: []\n"
        )
        self.assertEqual(self.checks(workflows)[0], [f"{name} / Judge"])

    def test_a_workflow_filtered_by_branch_or_path_is_not_required(self):
        for key, value in {
            "branches": "[Development]",
            "branches-ignore": "[Experimental]",
            "paths": "['src/**']",
            "paths-ignore": "['docs/**']",
        }.items():
            with self.subTest(key):
                # Neither its own lint nor the shared checks it calls.
                filtered = (
                    f"on:\n  pull_request:\n    {key}: {value}\n"
                    "jobs:\n  lint:\n    runs-on: x\n    steps: []\n"
                    "  baseline-checks:\n"
                    f"    uses: {DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc\n"
                )
                found, notes = self.checks(files(lint=filtered))
                self.assertEqual(found, [])
                self.assertIn(
                    f".github/workflows/lint.yml filters its pull_request trigger by {key}, so "
                    "the run requires none of its checks: every required check runs on every pull "
                    "request (Branch Protection)",
                    notes,
                )

    def test_a_workflow_whose_types_leave_out_an_open_pull_request_is_not_required(self):
        # Its check would wait for good on a new pull request, or on a push to one.
        lint = "on:\n  pull_request:\n    types: {}\njobs:\n  lint:\n    steps: []\n"
        for types, required in (
            ("[closed]", False),
            ("closed", False),
            ("[opened, reopened]", False),
            ("synchronize", False),
            ("[opened, synchronize]", True),
            ("[labeled, synchronize, opened]", True),
            ("[]", True),
        ):
            with self.subTest(types=types):
                note = (
                    ".github/workflows/lint.yml filters its pull_request trigger by types, so the "
                    "run requires none of its checks: every required check runs on every pull "
                    "request (Branch Protection)"
                )
                self.assertEqual(
                    self.checks(files(lint=lint.format(types))),
                    (["lint"], []) if required else ([], [note]),
                )

    def test_a_filtered_workflow_with_no_check_to_require_draws_no_note(self):
        # Dropping its filter would change nothing, such as for the callers that run on a close.
        for job in (
            f"  tracking:\n    uses: {DOT_GITHUB}/.github/workflows/tracking.yml@abc\n",
            "  tidy:\n    steps: []\n",
        ):
            with self.subTest(job=job):
                closed = f"on:\n  pull_request:\n    types: [closed]\njobs:\n{job}"
                self.assertEqual(self.checks(files(closed=closed)), ([], []))
        # A build job that calls another account's workflow is left out for what it calls.
        closed = (
            "on:\n  pull_request:\n    types: closed\n"
            "jobs:\n  build:\n    uses: someone/x/.github/workflows/build.yml@abc\n"
        )
        self.assertEqual(
            self.checks(files(closed=closed)),
            ([], [f"the job build in .github/workflows/closed.yml calls a workflow, {UNNAMED}"]),
        )

    def test_a_workflow_that_never_runs_on_pull_requests_is_not_required(self):
        found, _ = self.checks(
            files(lint="on: push\njobs:\n  lint:\n    runs-on: x\n    steps: []\n")
        )
        self.assertEqual(found, [])

    def test_dependency_review_is_not_required_in_a_private_repository(self):
        review = caller(
            "dependency-review", f"{OWNER}/.github/.github/workflows/dependency-review.yml"
        )
        self.assertEqual(self.checks(files(review=review))[0], ["dependency-review / Review"])
        self.assertEqual(self.checks(files(review=review), public=False)[0], [])

    def test_a_local_call_counts_only_in_the_dot_github_repository(self):
        local = caller("baseline-checks", "./.github/workflows/baseline-checks.yml", ref="")
        self.assertEqual(self.checks(files(secret=local))[0], [])
        found, _ = self.checks(
            files(DOT_GITHUB, secret=local), full_name=DOT_GITHUB, name=".github"
        )
        self.assertEqual(found, ["baseline-checks / Gitleaks"])

    def test_this_repository_requires_its_shared_checks_by_the_names_its_workflows_give(self):
        # Its callers call the shared workflows by local path, so each check takes its job's name
        # from the workflow files here.
        workflows = {
            f"{DOT_GITHUB}/.github/workflows/{path.name}@{DEFAULT_BRANCH}": path.read_text()
            for path in WORKFLOWS.glob("*.yml")
        }
        found, _ = self.checks(workflows, full_name=DOT_GITHUB, name=".github")
        self.assertIn("baseline-checks / Secret scan", found)
        self.assertIn("pull-request-checks / Conventional commits", found)
        self.assertNotIn("baseline-checks / Gitleaks", found)

    def test_this_repository_requires_its_own_lint_and_test_from_integration(self):
        workflows = {
            f"{DOT_GITHUB}/.github/workflows/{path.name}@{DEFAULT_BRANCH}": path.read_text()
            for path in WORKFLOWS.glob("*.yml")
        }
        found, _ = self.checks(workflows, full_name=DOT_GITHUB, name=".github")
        self.assertLessEqual({"lint", "test"}, set(found))
        del workflows[f"{DOT_GITHUB}/.github/workflows/.github-integration.yml@{DEFAULT_BRANCH}"]
        found, _ = self.checks(workflows, full_name=DOT_GITHUB, name=".github")
        self.assertFalse({"lint", "test"} & set(found))

    def test_own_checks_are_named_by_job_and_by_matrix_value(self):
        own = """on: [pull_request]
jobs:
  lint:
    runs-on: x
    steps: []
  suite:
    name: ${{ matrix.kind }}
    strategy:
      matrix:
        kind: [test, build, docs]
    runs-on: x
    steps: []
  deploy:
    runs-on: x
    steps: []
"""
        self.assertEqual(self.checks(files(ci=own))[0], ["build", "lint", "test"])

    def test_a_matrix_job_reports_its_values_in_brackets_after_its_name(self):
        own = """on: [pull_request]
jobs:
  test:
    strategy:
      matrix:
        python: ['3.12', '3.13']
        os: [ubuntu-24.04]
    runs-on: x
    steps: []
  compile:
    name: build
    strategy:
      matrix:
        target: [web, cli]
        exclude:
          - target: cli
    runs-on: x
    steps: []
"""
        found, notes = self.checks(files(ci=own))
        self.assertEqual(
            found, ["build (web)", "test (3.12, ubuntu-24.04)", "test (3.13, ubuntu-24.04)"]
        )
        self.assertEqual(notes, [])

    def test_a_matrix_of_include_entries_alone_reports_each_value(self):
        own = """on: [pull_request]
jobs:
  checks:
    name: ${{ matrix.check }}
    strategy:
      matrix:
        include:
          - check: lint
            command: ruff check .
          - check: test
            command: pytest
    runs-on: x
    steps: []
"""
        found, notes = self.checks(files(ci=own))
        self.assertEqual(found, ["lint", "test"])
        self.assertEqual(notes, [])

    def test_a_lint_test_or_build_job_named_another_way_gets_a_note(self):
        own = """on: [pull_request]
jobs:
  lint:
    name: Lint
    runs-on: x
    steps: []
  build:
    name: Build ${{ matrix.os }}
    strategy:
      matrix:
        os: [linux, macos]
    runs-on: x
    steps: []
  test:
    runs-on: x
    steps: []
"""
        found, notes = self.checks(files(ci=own))
        self.assertEqual(found, ["test"])
        self.assertEqual(
            notes,
            [
                "the job lint in .github/workflows/ci.yml reports as Lint, so the run requires "
                "none of its checks: name it after its ID, or drop its name (Branch Protection)",
                "the job build in .github/workflows/ci.yml reports as Build linux, Build macos, so "
                "the run requires none of its checks: name it after its ID, or drop its name "
                "(Branch Protection)",
            ],
        )

    def test_a_job_whose_checks_need_its_name_is_told_to_list_them(self):
        # Without the name, GitHub would give each check values the run cannot work out.
        own = """on: [pull_request]
jobs:
  test:
    name: Test (${{ matrix.os }})
    strategy:
      matrix:
        os: [linux]
        include: [{os: macos}]
    runs-on: x
    steps: []
"""
        found, notes = self.checks(files(ci=own))
        self.assertEqual(found, [])
        self.assertEqual(
            notes,
            [
                "the job test in .github/workflows/ci.yml reports as Test (linux), Test (macos), "
                "so the run requires none of its checks: list its checks in the rulesets by hand, "
                "as pull requests name them (Branch Protection)"
            ],
        )

    def test_a_lint_test_or_build_job_that_calls_a_workflow_gets_a_note(self):
        # Its check reports as `test / <inner job>`, so the rulesets come out without it. A filter
        # is not what leaves it out, so a filtered workflow's gets the note too.
        def caller(on, *jobs):
            return f"on: {on}\njobs:\n" + "".join(
                f"  {key}:\n    name: {name}\n    uses: ./.github/workflows/suite.yml\n"
                for key, name in jobs
            )

        for on, jobs, noted in (
            ("[pull_request]", [("test", "test"), ("deploy", "deploy")], ["test"]),
            ("[pull_request]", [("checks", "lint"), ("deploy", "deploy")], ["checks"]),
            ("{pull_request: {paths: [src/**]}}", [("build", "Build it")], ["build"]),
            ("[push]", [("test", "test")], []),
        ):
            with self.subTest(on=on, jobs=jobs):
                found, notes = self.checks(files(ci=caller(on, *jobs)))
                self.assertEqual(found, [])
                self.assertEqual(
                    [note for note in notes if "filters" not in note],
                    [
                        f"the job {key} in .github/workflows/ci.yml calls a workflow, {UNNAMED}"
                        for key in noted
                    ],
                )
        found, notes = self.checks(files(ci=caller("[pull_request]", ("test", "x"))), public=False)
        self.assertEqual((found, notes), ([], [f"a job calls a workflow, {UNNAMED}"]))

    def test_a_calling_job_named_by_an_expression_is_left_out_with_one_note(self):
        # GitHub fills the expression in, so no job that runs reports under the name as written.
        for key, name in (("checks", "Checks on"), ("test", "Test")):
            workflow = (
                f"on: [pull_request]\njobs:\n  {key}:\n"
                f"    name: {name} ${{{{ github.base_ref }}}}\n"
                f"    uses: {DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc\n"
            )
            with self.subTest(key=key):
                self.assertEqual(
                    self.checks(files(ci=workflow)),
                    (
                        [],
                        [
                            f"the job {key} in .github/workflows/ci.yml has an expression in its "
                            "name, "
                            + UNNAMED.replace(
                                "them: list", "them (Gitleaks): give it a plain name, or list"
                            )
                        ],
                    ),
                )

    def test_a_job_named_by_a_matrix_value_needs_no_note_where_none_is_lint_test_or_build(self):
        # Only a job whose ID is lint, test or build is meant to report as one.
        docs = """on: [pull_request]
jobs:
  docs:
    name: ${{ matrix.site }}
    strategy:
      matrix:
        site: [docs, blog]
    runs-on: x
    steps: []
"""
        self.assertEqual(self.checks(files(ci=docs)), ([], []))

    def test_a_matrix_whose_checks_cannot_be_named_is_left_out_with_a_note(self):
        test = "on: [pull_request]\njobs:\n  test:\n    strategy:\n      matrix: {matrix}\n"
        for matrix in (
            "${{ fromJSON(needs.plan.outputs.matrix) }}",
            "{python: '${{ fromJSON(needs.plan.outputs.versions) }}'}",
            "{config: [{python: '3.12', os: linux}]}",
            # GitHub does not say which of an include entry's values it writes after the name.
            "{python: ['3.12'], include: [{python: '3.13'}]}",
        ):
            with self.subTest(matrix=matrix):
                found, notes = self.checks(files(ci=test.format(matrix=matrix)))
                self.assertEqual(found, [])
                self.assertEqual(
                    notes,
                    [f"the job test in .github/workflows/ci.yml has a matrix, {UNNAMED}"],
                )

    def test_a_shared_workflow_called_with_a_matrix_is_left_out_with_a_note(self):
        # GitHub writes the calling job's matrix into its half of each check's name, in a form its
        # docs do not give.
        for name in ("", "    name: ${{ matrix.x }}\n"):
            workflow = (
                f"on:\n  pull_request:\njobs:\n  baseline-checks:\n{name}"
                "    strategy:\n      matrix:\n        x: [a, b]\n"
                f"    uses: {DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc\n"
            )
            with self.subTest(name=name):
                self.assertEqual(
                    self.checks(files(secret=workflow)),
                    (
                        [],
                        [
                            "the job baseline-checks in .github/workflows/secret.yml has a "
                            f"matrix, {UNNAMED.replace('them:', 'them (Gitleaks):')}"
                        ],
                    ),
                )
                self.assertEqual(
                    self.checks(files(secret=workflow), public=False),
                    (
                        [],
                        [f"a job has a matrix, {UNNAMED.replace('them:', 'them (1 check):')}"],
                    ),
                )


@needs_yq
class SharedJobs(unittest.TestCase):
    """A shared workflow's own job can have a matrix, call a workflow in turn, or hold an expression
    in its name, as a repository's own job can."""

    SHARED = f"{DOT_GITHUB}/.github/workflows/baseline-checks.yml@abc"
    CI = f"{OWNER}/x/.github/workflows/ci.yml@{DEFAULT_BRANCH}"

    def setUp(self):
        self.files = files(
            secret=caller("baseline-checks", f"{DOT_GITHUB}/.github/workflows/baseline-checks.yml")
        )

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
                self.assertEqual(run.required_checks(), [])
                self.assertEqual(
                    run.notes,
                    [
                        "the job secret-scan in .github/workflows/baseline-checks.yml from "
                        f"{DOT_GITHUB} at abc {note}"
                    ],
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
                routes = {**base_routes(), "rulesets": (200, in_line_rulesets(["e2e"]))}
                fake = answers(routes, files=files)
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


class JobContexts(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_a_plain_name_is_its_own_context(self):
        self.assertEqual(self.m.job_contexts("lint", {}), ["lint"])

    def test_a_matrix_name_reports_each_value(self):
        job = {"strategy": {"matrix": {"os": ["linux", 3]}}}
        self.assertEqual(self.m.job_contexts("${{ matrix.os }}", job), ["linux", "3"])

    def test_a_matrix_from_an_expression_has_names_the_run_cannot_know(self):
        job = {"strategy": {"matrix": {"os": "${{ fromJSON(inputs.os) }}"}}}
        self.assertIsNone(self.m.job_contexts("${{ matrix.os }}", job))

    def test_a_value_is_written_as_github_writes_it(self):
        job = {"strategy": {"matrix": {"python": [3.0, 3.12], "experimental": [False]}}}
        self.assertEqual(
            self.m.job_contexts("test", job), ["test (3, false)", "test (3.12, false)"]
        )

    def test_a_name_with_a_matrix_value_gets_nothing_after_it(self):
        job = {"strategy": {"matrix": {"os": ["linux", "macos"], "python": ["3.12"]}}}
        self.assertEqual(
            self.m.job_contexts("Build ${{ matrix.os }}", job), ["Build linux", "Build macos"]
        )

    def test_include_and_exclude_entries_change_the_combinations_as_github_s_examples(self):
        # Both from Running variations of jobs in a workflow, in GitHub's docs.
        included = {
            "fruit": ["apple", "pear"],
            "animal": ["cat", "dog"],
            "include": [
                {"color": "green"},
                {"color": "pink", "animal": "cat"},
                {"fruit": "apple", "shape": "circle"},
                {"fruit": "banana"},
                {"fruit": "banana", "animal": "cat"},
            ],
        }
        self.assertEqual(
            self.m.combinations(included),
            [
                {"fruit": "apple", "animal": "cat", "color": "pink", "shape": "circle"},
                {"fruit": "apple", "animal": "dog", "color": "green", "shape": "circle"},
                {"fruit": "pear", "animal": "cat", "color": "pink"},
                {"fruit": "pear", "animal": "dog", "color": "green"},
                {"fruit": "banana"},
                {"fruit": "banana", "animal": "cat"},
            ],
        )
        excluded = {
            "os": ["macos-latest", "windows-latest"],
            "version": [12, 14, 16],
            "environment": ["staging", "production"],
            "exclude": [
                {"os": "macos-latest", "version": 12, "environment": "production"},
                {"os": "windows-latest", "version": 16},
            ],
        }
        found = self.m.combinations(excluded)
        self.assertEqual(len(found), 9)
        self.assertNotIn({"os": "windows-latest", "version": 16, "environment": "staging"}, found)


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
                # The sign-off check, Conventional commits and Branch flow.
                "pull-request-checks": {
                    "sign-off",
                    "conventional-commits",
                    "branch-flow",
                },
            },
        )


@needs_yq
class SharedCheckJobs(unittest.TestCase):
    def test_each_required_job_is_in_its_shared_workflow(self):
        for name, judges in load().CHECK_JOBS.items():
            path = WORKFLOWS / f"{name}.yml"
            self.assertTrue(path.is_file(), f"{path.name} is missing")
            jobs = read(path).get("jobs") or {}
            self.assertLessEqual(judges, set(jobs), f"{path.name} lacks a required job")


if __name__ == "__main__":
    unittest.main()
