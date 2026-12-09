"""What the default branch's workflow files decide: the checks rulesets require, whether CodeQL runs
as a workflow, and which outside actions are allowed."""

import json
import subprocess
import unittest
from pathlib import Path

from fake_api import DOT_GITHUB, OWNER, Fake, area, base_routes, load, needs_yq, repo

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


def files(**workflows):
    """Workflow files by name, plus the shared workflows .github serves, which the script reads at
    the ref a caller pins."""
    found = {f".github/workflows/{name}.yml": text for name, text in workflows.items()}
    found[".github/workflows/baseline-checks.yml"] = SHARED_BASELINE_CHECKS
    found[".github/workflows/dependency-review.yml"] = SHARED_DEPENDENCY_REVIEW
    return found


@needs_yq
class RequiredChecks(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def checks(self, workflows, **repo_fields):
        run = self.m.Repository(Fake(files=workflows), repo(self.m, **repo_fields), "x")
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

    def test_every_shared_check_that_judges_a_change_is_required_and_no_labeler(self):
        workflows = files()
        jobs, judged = [], []
        for name, judges in self.m.CHECK_JOBS.items():
            body = "".join(
                f"  {job}:\n    name: Run {job}\n    runs-on: ubuntu-24.04\n    steps: []\n"
                for job in sorted(judges)
            )
            workflows[f".github/workflows/{name}.yml"] = "jobs:\n" + body
            jobs.append(f"  {name}:\n    uses: {OWNER}/.github/.github/workflows/{name}.yml@abc\n")
            judged += [f"{name} / Run {job}" for job in judges]
        for name in ("pr-labels", "pr-size", "merge-conflict"):
            workflows[f".github/workflows/{name}.yml"] = (
                "jobs:\n  label:\n    name: Label\n    runs-on: ubuntu-24.04\n    steps: []\n"
            )
            jobs.append(f"  {name}:\n    uses: {OWNER}/.github/.github/workflows/{name}.yml@abc\n")
        workflows[".github/workflows/pr.yml"] = "on:\n  pull_request:\njobs:\n" + "".join(jobs)
        found, _ = self.checks(workflows)
        self.assertEqual(found, sorted(judged))

    def test_a_labeler_beside_a_check_in_one_workflow_is_not_required(self):
        name, (job,) = next((n, j) for n, j in self.m.CHECK_JOBS.items() if len(j) == 1)
        workflows = files(pr=caller(name, f"{OWNER}/.github/.github/workflows/{name}.yml"))
        workflows[f".github/workflows/{name}.yml"] = (
            f"jobs:\n  {job}:\n    name: Judge\n    runs-on: x\n    steps: []\n"
            "  label:\n    name: Label\n    runs-on: x\n    steps: []\n"
        )
        self.assertEqual(self.checks(workflows)[0], [f"{name} / Judge"])

    def test_a_workflow_filtered_by_path_is_not_required(self):
        filtered = (
            "on:\n  pull_request:\n    paths: ['src/**']\n"
            "jobs:\n  lint:\n    runs-on: x\n    steps: []\n"
        )
        found, notes = self.checks(files(lint=filtered))
        self.assertEqual(found, [])
        self.assertIn(
            ".github/workflows/lint.yml filters its pull_request trigger by paths, so no "
            "ruleset requires its checks: every required check runs on every pull request "
            "(Branch Protection)",
            notes,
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
        found, _ = self.checks(files(secret=local), full_name=DOT_GITHUB, name=".github")
        self.assertEqual(found, ["baseline-checks / Gitleaks"])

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


class JobContexts(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_a_plain_name_is_its_own_context(self):
        self.assertEqual(self.m.job_contexts("lint", {}), ["lint"])

    def test_a_matrix_name_reports_each_value(self):
        job = {"strategy": {"matrix": {"os": ["linux", 3]}}}
        self.assertEqual(self.m.job_contexts("${{ matrix.os }}", job), ["linux", "3"])

    def test_a_matrix_from_an_expression_reports_nothing_it_can_know(self):
        job = {"strategy": {"matrix": {"os": "${{ fromJSON(inputs.os) }}"}}}
        self.assertEqual(self.m.job_contexts("${{ matrix.os }}", job), [])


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
UPLOAD_ONLY = """on: push
jobs:
  scan:
    runs-on: ubuntu-24.04
    steps:
      - uses: github/codeql-action/upload-sarif@abc
"""


@needs_yq
class SharedCheckJobs(unittest.TestCase):
    def test_each_required_job_is_in_its_shared_workflow(self):
        for name, judges in load().CHECK_JOBS.items():
            path = WORKFLOWS / f"{name}.yml"
            self.assertTrue(path.is_file(), f"{path.name} is missing")
            parsed = subprocess.run(
                ["yq", "--output-format=json", ".", str(path)],
                capture_output=True,
                text=True,
                check=True,
            )
            jobs = json.loads(parsed.stdout).get("jobs") or {}
            self.assertLessEqual(judges, set(jobs), f"{path.name} lacks a required job")


@needs_yq
class CodeQLWorkflow(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_a_codeql_workflow_turns_default_setup_off(self):
        run = area(
            self.m,
            Fake(files={".github/workflows/codeql.yml": CODEQL}),
            repo(self.m),
            "code_scanning",
        )
        self.assertEqual(
            run.changes,
            [
                "Would turn off CodeQL default setup, since .github/workflows/codeql.yml "
                "runs CodeQL itself"
            ],
        )

    def test_with_default_setup_off_a_codeql_workflow_needs_nothing(self):
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(routes, files={".github/workflows/codeql.yml": CODEQL})
        run = area(self.m, fake, repo(self.m, open_pull_requests=True), "code_scanning")
        self.assertEqual((run.changes, run.notes), ([], []))

    def test_a_codeql_workflow_on_pull_requests_earns_the_code_scanning_rule(self):
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        run = self.m.Repository(
            Fake(routes, files={".github/workflows/codeql.yml": CODEQL}), repo(self.m), "x"
        )
        self.assertIs(run.codeql_languages(), True)

    def test_uploading_another_tool_s_results_is_not_codeql(self):
        run = area(
            self.m,
            Fake(files={".github/workflows/scan.yml": UPLOAD_ONLY}),
            repo(self.m),
            "code_scanning",
        )
        self.assertEqual(run.changes, [])
        self.assertEqual(run.advanced_codeql(), [])


class DefaultSetupLanguages(unittest.TestCase):
    """Without a CodeQL workflow, the rule waits until default setup has found a language."""

    def setUp(self):
        self.m = load()

    def languages(self, setup):
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, setup)
        return self.m.Repository(Fake(routes), repo(self.m), "x").codeql_languages()

    def test_configured_with_a_language(self):
        self.assertIs(self.languages({"state": "configured", "languages": ["python"]}), True)

    def test_configured_with_no_language_yet(self):
        self.assertIs(self.languages({"state": "configured", "languages": []}), False)

    def test_not_configured(self):
        self.assertIs(self.languages({"state": "not-configured", "languages": ["python"]}), False)


@needs_yq
class AllowedActions(unittest.TestCase):
    def test_outside_actions_and_reusable_workflows_already_run_are_allowed(self):
        m = load()
        reuse = """on: push
jobs:
  call:
    uses: someone/tools/.github/workflows/build.yml@abc
  step:
    runs-on: ubuntu-24.04
    steps:
      - uses: other/action/sub@abc
      - uses: actions/checkout@abc
      - uses: ./local-action
      - uses: docker://alpine:3
"""
        run = area(m, Fake(files={".github/workflows/reuse.yml": reuse}), repo(m), "actions")
        self.assertEqual(
            run.changes,
            [
                "Would allow GitHub's actions, plus other/action@*, "
                "someone/tools/.github/workflows/build.yml@*"
            ],
        )


if __name__ == "__main__":
    unittest.main()
