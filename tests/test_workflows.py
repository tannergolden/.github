"""What the default branch's workflow files decide: the checks rulesets require, whether CodeQL runs
as a workflow, and which outside actions are allowed."""

import ast
import importlib.util
import json
import re
import subprocess
import unicodedata
import unittest
from pathlib import Path
from types import SimpleNamespace

from fake_api import (
    DEFAULT_BRANCH,
    DOT_GITHUB,
    OWNER,
    UNNAMED,
    Fake,
    area,
    base_routes,
    load,
    needs_yq,
    repo,
)

import fake_gh

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
# The breaking-change check, whose interface() reports what a calling job must grant a workflow.
INTERFACE = WORKFLOWS.parent / "scripts" / "workflow-interface.py"
spec = importlib.util.spec_from_file_location("workflow_interface", INTERFACE)
wi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wi)
SHARED_BASELINE_CHECKS = (
    "jobs:\n  secret-scan:\n    name: Gitleaks\n    runs-on: ubuntu-24.04\n    steps: []\n"
)
SHARED_DEPENDENCY_REVIEW = (
    "jobs:\n  review:\n    name: Review\n    runs-on: ubuntu-24.04\n    steps: []\n"
)
# The old ID of each required job that took a new one, which CHECK_JOBS keeps beside the new ID
# while a repository still pins a release with the old: {workflow: {old ID: new ID}}.
RENAMED_JOBS = {"pull-request-checks": {"commit-lint": "conventional-commits"}}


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

    def test_conventional_commits_is_required_from_a_job_by_its_new_id_or_its_old_one(self):
        # The job's ID was commit-lint up to v1.0.0-rc.3, and a repository may still pin one of
        # those releases.
        shared = f"{DOT_GITHUB}/.github/workflows/pull-request-checks.yml"
        for key in ("conventional-commits", "commit-lint"):
            workflows = files(pr=caller("pull-request-checks", shared))
            workflows[f"{shared}@abc"] = (
                f"jobs:\n  {key}:\n    name: Conventional commits\n    runs-on: x\n    steps: []\n"
            )
            with self.subTest(key=key):
                self.assertEqual(
                    self.checks(workflows)[0], ["pull-request-checks / Conventional commits"]
                )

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
        # The jobs moved out of the Pull Request caller with their names, so the rulesets still
        # require the same checks.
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


def read(path):
    """A workflow file of this repository, parsed."""
    parsed = subprocess.run(
        ["yq", "--output-format=json", ".", str(path)], capture_output=True, text=True, check=True
    )
    return json.loads(parsed.stdout)


def triggers(workflow):
    """The workflow's events, each with the activity types it starts on, or None for every one."""
    on = workflow.get("on")
    if isinstance(on, str):
        on = [on]
    if isinstance(on, list):
        return {event: None for event in on}
    return {
        event: spec.get("types") if isinstance(spec, dict) else None for event, spec in on.items()
    }


class Context(SimpleNamespace):
    """A context object that reads a missing property as null, as GitHub's expressions do."""

    def __getattr__(self, name):
        return None


def runs(condition, github, inputs=None, status="success", steps=None):
    """Whether a job's `if:` lets it run, for the small part of GitHub's expression syntax the
    workflows here use: comparisons, `!`, `&&`, `||`, contains(), format(), fromJSON() and the
    status functions, after the jobs before it ended in this status: success, failure or cancelled.
    A condition that names no status function gets success() added, as GitHub adds it. A step's
    condition reads the outputs of the steps before it from STEPS."""
    text = "success()" if condition is None else str(condition).strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2]
    if not re.search(r"\b(?:always|success|failure|cancelled)\(\)", text):
        text = f"success() && ({text})"
    swaps = {"&&": " and ", "||": " or ", "!": " not "}
    python = re.sub(r"'[^']*'|&&|\|\||!(?!=)", lambda m: swaps.get(m.group(0), m.group(0)), text)
    names = {
        "github": github,
        "inputs": inputs or Context(),
        "steps": steps or Context(),
        "always": lambda: True,
        "success": lambda: status == "success",
        "failure": lambda: status == "failure",
        "cancelled": lambda: status == "cancelled",
        "fromJSON": json.loads,
        "contains": lambda within, item: item in within,
        # {0} takes the first value, and null reads as an empty string.
        "format": lambda text, *values: text.format(*("" if v is None else v for v in values)),
        "true": True,
        "false": False,
        "null": None,
    }
    return bool(eval(f"({python})", {"__builtins__": {}}, names))


def refs(event, spec):
    """The refs GitHub runs an event on, each with its kind: a push on each branch its filter names
    and on a version tag if it names tags, a release on its tag, a pull request on its merge ref,
    and any other event on the default branch."""
    spec = spec if isinstance(spec, dict) else {}
    if event == "push" and (spec.get("branches") or spec.get("tags")):
        found = [(f"refs/heads/{branch}", "branch") for branch in spec.get("branches") or []]
        return found + ([("refs/tags/v1.2.0", "tag")] if spec.get("tags") else [])
    if event == "release":
        return [("refs/tags/v1.2.0", "tag")]
    if event == "pull_request":
        return [("refs/pull/12/merge", "branch")]
    return [(f"refs/heads/{DEFAULT_BRANCH}", "branch")]


def events(callers):
    """Each caller's file name with a GitHub context for every event, activity type and ref it
    starts on. Each context holds the ref names GitHub sets, since a condition comparing two names
    that are missing would read null on both sides and always hold. A pull request is open, but on
    its close."""
    for path, workflow in callers:
        on = workflow.get("on")
        for event, types in triggers(workflow).items():
            spec = on.get(event) if isinstance(on, dict) else None
            for ref, ref_type in refs(event, spec):
                for action in types or [None]:
                    repository = Context(private=False, default_branch=DEFAULT_BRANCH)
                    found = Context(action=action, repository=repository)
                    if event == "pull_request":
                        found.pull_request = Context(
                            state="closed" if action == "closed" else "open"
                        )
                    yield (
                        path.name,
                        Context(
                            event_name=event,
                            ref=ref,
                            ref_name=ref.split("/", 2)[2],
                            ref_type=ref_type,
                            event=found,
                        ),
                    )


def workflows():
    """The workflows here that start runs of their own, each parsed: the callers, the manual
    Settings workflow and Integration. Then the shared workflows the callers call, by file name."""
    found = [(path, read(path)) for path in sorted(WORKFLOWS.glob("*.yml"))]
    if not found:
        raise AssertionError(f"no workflow files in {WORKFLOWS}: check them out with the tests")
    callers = [(p, w) for p, w in found if "workflow_call" not in triggers(w)]
    shared = {p.name: w for p, w in found if "workflow_call" in triggers(w)}
    return callers, shared


# The workflows this repository writes for itself, as Universal Workflows calls a
# repository-specific workflow: Integration runs this repository's lint and test, and ends with a
# ci-failure job, since CI Failure reads only the jobs of its own run. None is a caller.
OWN_WORKFLOWS = {".github-integration.yml"}


def tracks_own_failures(path, called):
    """Whether a calling job is an own workflow's call to CI Failure. It tracks that workflow's
    failures in an issue of its own, so it runs beside the 📤 Push caller's on each push, and off a
    push CI Failure's one job skips: a single skipped check, which no ruleset requires."""
    return path.name in OWN_WORKFLOWS and called == "ci-failure.yml"


@needs_yq
class SharedCheckJobs(unittest.TestCase):
    def test_each_required_job_is_in_its_shared_workflow(self):
        for name, judges in load().CHECK_JOBS.items():
            path = WORKFLOWS / f"{name}.yml"
            self.assertTrue(path.is_file(), f"{path.name} is missing")
            jobs = read(path).get("jobs") or {}
            kept = set(RENAMED_JOBS.get(name, {}))
            self.assertLessEqual(judges - kept, set(jobs), f"{path.name} lacks a required job")

    def test_a_renamed_job_s_old_id_is_required_beside_its_new_one(self):
        check_jobs = load().CHECK_JOBS
        for name, renamed in RENAMED_JOBS.items():
            jobs = set(read(WORKFLOWS / f"{name}.yml").get("jobs") or {})
            for old, new in renamed.items():
                with self.subTest(old=old):
                    self.assertLessEqual({old, new}, check_jobs[name])
                    self.assertNotIn(old, jobs)
                    self.assertIn(new, jobs)


@needs_yq
class GroupedWorkflows(unittest.TestCase):
    """Shared workflows are grouped by the events that run them, so no check shows as skipped."""

    def test_every_shared_job_runs_on_every_event_its_callers_start_on(self):
        callers, shared = workflows()
        for path, workflow in callers:
            for job in (workflow.get("jobs") or {}).values():
                called = re.fullmatch(r"\./\.github/workflows/([^@]+)", job.get("uses") or "")
                if not called:
                    continue
                target = shared[called.group(1)]
                own = tracks_own_failures(path, called.group(1))
                for name, github in events([(path, workflow)]):
                    # Off a push, an own workflow's CI Failure job skips, as it should.
                    if own and github.event_name != "push":
                        continue
                    for job_id, inner in (target.get("jobs") or {}).items():
                        with self.subTest(caller=name, job=f"{called.group(1)} {job_id}"):
                            context = f"{github.event_name} {github.event.action or ''}".strip()
                            self.assertTrue(
                                runs(inner.get("if"), github),
                                f"{job_id} is skipped on {context}: move it to a group "
                                "that runs on the same events",
                            )

    def test_a_shared_job_called_after_failed_jobs_runs_after_them(self):
        """A calling job with `if: always()` starts after the jobs it needs fail. No document says
        whether the success() GitHub adds to a called job's condition sees those failures, so a
        job there that must run after them names a status function itself."""
        callers, shared = workflows()
        for path, workflow in callers:
            for job in (workflow.get("jobs") or {}).values():
                called = re.fullmatch(r"\./\.github/workflows/([^@]+)", job.get("uses") or "")
                if not called or not job.get("needs"):
                    continue
                own = tracks_own_failures(path, called.group(1))
                for name, github in events([(path, workflow)]):
                    if not runs(job.get("if"), github, status="failure"):
                        continue
                    # Off a push, an own workflow's CI Failure job skips, as it should.
                    if own and github.event_name != "push":
                        continue
                    for job_id, inner in (shared[called.group(1)].get("jobs") or {}).items():
                        with self.subTest(caller=name, job=f"{called.group(1)} {job_id}"):
                            self.assertTrue(
                                runs(inner.get("if"), github, status="failure"),
                                f"{job_id} is skipped after a failed job: name a status "
                                "function in its condition, such as !cancelled()",
                            )

    def test_every_caller_job_runs_on_every_event_its_caller_starts_on(self):
        callers, _ = workflows()
        for path, workflow in callers:
            for name, github in events([(path, workflow)]):
                for job_id, job in (workflow.get("jobs") or {}).items():
                    with self.subTest(caller=name, job=job_id):
                        context = f"{github.event_name} {github.event.action or ''}".strip()
                        self.assertTrue(
                            runs(job.get("if"), github),
                            f"{job_id} is skipped on {context}: a caller's every job runs on "
                            "every event that starts it",
                        )

    def test_no_event_starts_a_shared_workflow_from_two_callers(self):
        """One event that started two callers of a shared workflow would run it twice."""
        callers, _ = workflows()
        starts = []
        for path, workflow in callers:
            for job in (workflow.get("jobs") or {}).values():
                called = re.fullmatch(r"\./\.github/workflows/([^@]+)", job.get("uses") or "")
                # An own workflow's CI Failure runs beside the 📤 Push caller's on the same push.
                if called and not tracks_own_failures(path, called.group(1)):
                    starts += [(called.group(1), *start) for start in events([(path, workflow)])]
        for index, (target, name, github) in enumerate(starts):
            for other_target, other, theirs in starts[index + 1 :]:
                if other_target != target or other == name:
                    continue
                # The same event on the same kind of ref, of one activity type or of any where
                # either caller starts on every type.
                actions = {github.event.action, theirs.event.action}
                same = (
                    github.event_name == theirs.event_name
                    and github.ref_type == theirs.ref_type
                    and (None in actions or len(actions) == 1)
                )
                with self.subTest(shared=target, callers=f"{name} {other}"):
                    context = f"{github.event_name} {github.event.action or ''}".strip()
                    self.assertFalse(
                        same, f"{context} starts {target} from both {name} and {other}"
                    )

    def test_the_gate_skips_a_closed_pull_request_and_triage_still_runs(self):
        """A label added by hand after the merge, as the release notes invite, or an edit, starts a
        run on a closed pull request too, which has no merge left to gate. Each job that gates one
        skips there. Triage still runs, so the label moves the semver label at once, and so does
        ci-failure, whose CI Failure job skips on any pull request."""
        kept = {
            ".github-pull-request.yml": {"pull-request-triage"},
            ".github-integration.yml": {"ci-failure"},
        }
        checked = 0
        for name, running in kept.items():
            path = WORKFLOWS / name
            workflow = read(path)
            for _, github in events([(path, workflow)]):
                if github.event_name != "pull_request":
                    continue
                github.event.pull_request.state = "closed"
                for job_id, job in (workflow.get("jobs") or {}).items():
                    checked += 1
                    expected = job_id in running
                    with self.subTest(caller=name, action=github.event.action, job=job_id):
                        self.assertIs(
                            runs(job.get("if"), github),
                            expected,
                            "run it on a closed pull request"
                            if expected
                            else "gate only an open pull request",
                        )
        self.assertTrue(checked, "found no job to check")

    def test_a_job_condition_that_leaves_out_an_event_is_caught(self):
        github = Context(event_name="schedule", event=Context(action=None))
        self.assertFalse(runs("github.event_name == 'pull_request'", github))
        self.assertTrue(runs("github.event_name == 'pull_request' || always()", github))
        self.assertTrue(runs(None, github))

    def test_callers_start_with_an_emoji_and_shared_workflows_do_not(self):
        """As Universal Workflows names them: a caller or a manual workflow starts with an emoji of
        its own, and a shared workflow, or one this repository writes for itself, is plain."""
        callers, shared = workflows()
        marks = {}
        for path, workflow in callers:
            if path.name in OWN_WORKFLOWS:
                with self.subTest(own=path.name):
                    self.assertTrue(
                        (workflow.get("name") or "")[:1].isalpha(),
                        "name a workflow this repository writes for itself plainly",
                    )
                continue
            mark, _, rest = (workflow.get("name") or "").partition(" ")
            with self.subTest(caller=path.name):
                self.assertEqual(
                    unicodedata.category(mark[:1]), "So", "start the name with an emoji"
                )
                self.assertTrue(rest[:1].isupper(), "follow the emoji with a capitalized name")
                self.assertNotIn(mark, marks, f"{marks.get(mark)} already uses {mark}")
                marks[mark] = path.name
        for name, workflow in shared.items():
            with self.subTest(shared=name):
                self.assertTrue(
                    (workflow.get("name") or "")[:1].isalpha(), "name a shared workflow plainly"
                )


@needs_yq
class IsolatedPython(unittest.TestCase):
    """A shared workflow calls python3 only with -I. Without it, python3 - and python3 -m put the
    current directory, in many steps the caller's checkout, first on sys.path, so a json.py or
    venv.py at the repository's root would load in place of the standard library's."""

    def test_every_python3_call_in_a_shared_workflow_runs_isolated(self):
        _, shared = workflows()
        calls = 0
        for name, workflow in shared.items():
            for job_id, job in (workflow.get("jobs") or {}).items():
                for step in job.get("steps") or []:
                    script = step.get("run") or ""
                    for found in re.finditer(r"\bpython3?\b", script):
                        call = script[found.start() :].partition("\n")[0]
                        calls += 1
                        with self.subTest(workflow=name, job=job_id, step=step.get("name")):
                            self.assertRegex(call, r"^python3 -I\b", "call python3 -I")
        self.assertTrue(calls, "found no python3 call to check")


SCRIPTS = WORKFLOWS.parent / "scripts"
NAME = r"[A-Z_][A-Z0-9_]*"
# How a script reads a name: in the shell, in Python and in a jq filter. The shell's pattern
# passes over jq's $ENV.NAME, which the last one reads.
READS = (
    rf"\$\{{?(?!ENV\.)({NAME})",
    rf"environ\[[\"']({NAME})[\"']\]",
    rf"environ\.get\([\"']({NAME})[\"']",
    rf"getenv\([\"']({NAME})[\"']",
    rf"(?:\$ENV|\benv)\.({NAME})",
)
# A name a shell script sets itself, to read or to hand to a command it starts.
SETS = rf"(?:^|[\s;(&|])(?:export\s+)?({NAME})="
# Names a step may read that no env block sets: CI, HOME and PATH, which the runner sets with
# every GITHUB_ and RUNNER_ name, and names bash sets itself.
GIVEN = {"CI", "HOME", "PATH", "PIPESTATUS", "PWD", "RANDOM", "SRANDOM"}
# The token names each tool a step calls reads, as its --help lists them.
TOOL_READS = {
    "gh": {"GH_TOKEN", "GITHUB_TOKEN"},
    "lychee": {"GITHUB_TOKEN"},
    "zizmor": {"GH_TOKEN", "GITHUB_TOKEN", "ZIZMOR_GITHUB_TOKEN"},
}


def reads(script):
    """The names a script reads by name."""
    return {name for pattern in READS for name in re.findall(pattern, script)}


def reads_name(text, name):
    """Whether a script, a script file it runs or a tool it calls reads NAME: by name, through a
    quoted name it looks up, or through an f-string the name fits."""
    if name in reads(text) or re.search(rf"[\"']{name}[\"']", text):
        return True
    for template in re.findall(r"environ\[f[\"']([^\"']+)[\"']\]", text):
        if re.fullmatch(re.sub(r"\{[^}]*\}", "[A-Z0-9_]+", template), name):
            return True
    return any(
        name in names and re.search(rf"\b{tool}\b", text) for tool, names in TOOL_READS.items()
    )


@needs_yq
class StepEnvironments(unittest.TestCase):
    """A run step's env block sets each name its script reads, and the script reads each name the
    block sets, so a name spelled two ways, or left behind when a script stops reading it, fails
    here. A name read by a script file the step runs, or by a tool it calls, counts as read. It
    checks names, not values: a name set from the wrong field passes it."""

    def test_each_run_step_sets_what_it_reads_and_reads_what_it_sets(self):
        checked = 0
        for path in sorted(WORKFLOWS.glob("*.yml")):
            workflow = read(path)
            in_workflow = ""
            for job_id, job in (workflow.get("jobs") or {}).items():
                inherited = {**(workflow.get("env") or {}), **(job.get("env") or {})}
                in_job = ""
                for step in job.get("steps") or []:
                    if "run" not in step:
                        continue
                    checked += 1
                    script, env = step["run"], step.get("env") or {}
                    text = script + "".join(
                        (SCRIPTS / name).read_text(encoding="utf-8")
                        for name in re.findall(r"\.github/scripts/([\w.-]+\.py)", script)
                    )
                    in_job += text
                    known = {*env, *inherited, *GIVEN, *re.findall(SETS, script, re.M)}
                    unset = sorted(
                        name
                        for name in reads(script) - known
                        if not name.startswith(("GITHUB_", "RUNNER_"))
                    )
                    unread = sorted(name for name in env if not reads_name(text, name))
                    with self.subTest(workflow=path.name, job=job_id, step=step.get("name")):
                        self.assertEqual(
                            [f"reads {name}, which no env block sets" for name in unset]
                            + [f"sets {name}, which nothing reads" for name in unread],
                            [],
                        )
                for name in job.get("env") or {}:
                    with self.subTest(workflow=path.name, job=job_id, env=name):
                        self.assertTrue(reads_name(in_job, name), f"no step reads {name}")
                in_workflow += in_job
            for name in workflow.get("env") or {}:
                with self.subTest(workflow=path.name, env=name):
                    self.assertTrue(reads_name(in_workflow, name), f"no step reads {name}")
        self.assertTrue(checked, "found no run step to check")


@needs_yq
class ScriptSource(unittest.TestCase):
    """A shared job that runs a script of this repository checks it out at the commit its own
    workflow file came from, as GitHub names it in the job context, so a caller pinned to a release
    runs that release's script."""

    # Each such job, and the title its annotations carry.
    JOBS = {
        ("discussion-posts.yml", "discussion-posts"): "Discussion posts",
        ("pull-request-triage.yml", "release-preview"): "Release preview",
        ("release.yml", "release"): "Release",
    }
    STEP = "Find the commit this workflow runs from"

    def test_each_job_checks_its_script_out_at_its_own_commit(self):
        found = set()
        for path in sorted(WORKFLOWS.glob("[!.]*.yml")):
            for job_id, job in (read(path).get("jobs") or {}).items():
                steps = job.get("steps") or []
                for at, step in enumerate(steps):
                    given = step.get("with") or {}
                    if "repository" not in given:
                        continue
                    with self.subTest(workflow=path.name, job=job_id):
                        found.add((path.name, job_id))
                        self.assertEqual(given["repository"], "${{ job.workflow_repository }}")
                        self.assertEqual(given["ref"], "${{ job.workflow_sha }}")
                        # An empty value stops the job first, on every event the checkout runs on.
                        self.assertEqual(steps[at - 1]["name"], self.STEP)
                        self.assertEqual(steps[at - 1].get("if"), step.get("if"))
        self.assertEqual(found, set(self.JOBS))

    def source(self, job, repository, sha):
        script, env = fake_gh.step(*job, self.STEP)
        values = {
            "${{ job.workflow_repository }}": repository,
            "${{ job.workflow_sha }}": sha,
        }
        return fake_gh.run(script, {name: values[value] for name, value in env.items()})

    def test_a_job_whose_commit_github_does_not_name_stops_before_the_checkout(self):
        shared = "owner/.github"
        for job, title in self.JOBS.items():
            for sha in ("a" * 40, "b" * 64):
                with self.subTest(job=job, sha=sha):
                    result = self.source(job, shared, sha)
                    self.assertEqual((result.code, result.log), (0, ""))
            for repository, sha in (
                ("", "a" * 64),
                (shared, ""),
                ("", ""),
                (shared, "v1.0.0"),
                (shared, "a" * 41),
                (shared, f"{'a' * 40}\n"),
            ):
                with self.subTest(job=job, repository=repository, sha=sha):
                    result = self.source(job, repository, sha)
                    self.assertEqual(result.code, 1)
                    self.assertEqual(
                        result.log,
                        f"::error title={title}::GitHub did not name the repository and commit "
                        "this workflow runs from.\n",
                    )


@needs_yq
class SettingsInput(unittest.TestCase):
    def test_the_repositories_input_never_passes_through_an_env_block(self):
        """The runner prints a step's env: block in the public log before the settings script
        masks anything, so the script reads the input from the event instead."""
        workflow = read(WORKFLOWS / ".github-settings.yml")
        blocks = [workflow.get("env")]
        for job in (workflow.get("jobs") or {}).values():
            blocks += [job.get("env")] + [step.get("env") for step in job.get("steps") or []]
        passed = [
            name
            for block in blocks
            for name, value in (block or {}).items()
            if "inputs.repositories" in str(value)
        ]
        self.assertEqual(passed, [])


@needs_yq
class SettingsGuard(unittest.TestCase):
    def test_the_settings_job_runs_only_on_the_default_branch_itself(self):
        """The job holds the administrator token, and a tag can share the default branch's
        name."""
        job = read(WORKFLOWS / ".github-settings.yml")["jobs"]["settings"]
        repository = Context(default_branch=DEFAULT_BRANCH)
        for ref, expected in (
            (f"refs/heads/{DEFAULT_BRANCH}", True),
            (f"refs/tags/{DEFAULT_BRANCH}", False),
            ("refs/heads/Experimental", False),
        ):
            github = Context(
                event_name="workflow_dispatch",
                ref=ref,
                ref_name=ref.split("/", 2)[2],
                event=Context(repository=repository),
            )
            with self.subTest(ref=ref):
                self.assertEqual(runs(job.get("if"), github), expected)


@needs_yq
class SettingsModes(unittest.TestCase):
    def test_only_the_apply_and_remove_modes_change_anything(self):
        """A mode's name stands in the options and again in the expressions that tell the script
        what to do, so a name changed in one place alone would run another mode."""
        workflow = read(WORKFLOWS / ".github-settings.yml")
        mode = workflow["on"]["workflow_dispatch"]["inputs"]["mode"]
        env = next(
            step["env"] for step in workflow["jobs"]["settings"]["steps"] if "APPLY" in str(step)
        )
        modes = {
            "Report what differs": (False, False),
            "Apply the settings": (True, False),
            "List the rulesets to remove": (False, True),
            "Remove the rulesets": (True, True),
        }
        self.assertEqual(mode["options"], list(modes))
        self.assertEqual(mode["default"], "Report what differs")
        for name, expected in modes.items():
            with self.subTest(mode=name):
                told = (env["APPLY"], env["REMOVE_RULESETS"])
                self.assertEqual(
                    tuple(runs(expression, Context(), Context(mode=name)) for expression in told),
                    expected,
                )


@needs_yq
class CallerConcurrency(unittest.TestCase):
    def test_the_sweeps_run_one_at_a_time_however_they_start(self):
        """Every sweep acts on the whole repository, so a run by hand that overlaps a scheduled
        one would run each sweep twice. One group holds every run, whatever starts it and
        whatever branch it runs on, and a run waits rather than cancel the one before it."""
        concurrency = read(WORKFLOWS / ".github-schedule.yml").get("concurrency") or {}
        group = str(concurrency.get("group") or "")
        self.assertTrue(group, "give the schedule a concurrency group")
        self.assertLessEqual(
            set(re.findall(r"\b(?:github|inputs|vars)\.[\w.-]+", group)),
            {"github.workflow", "github.repository"},
            "key the group on nothing that differs between runs",
        )
        self.assertIs(concurrency.get("cancel-in-progress"), False)

    def test_no_push_run_waits_in_another_s_group(self):
        """GitHub keeps one run of a group waiting and cancels it when a newer one queues, whatever
        cancel-in-progress says. Branches cut from one commit push it together, so each run needs
        a group of its own."""
        concurrency = read(WORKFLOWS / ".github-push.yml")["concurrency"]
        self.assertIn("${{ github.run_id }}", concurrency["group"])
        self.assertIs(concurrency["cancel-in-progress"], False)


@needs_yq
class CallerGrants(unittest.TestCase):
    """GitHub fails a run at its start when a job of a called workflow asks for more than its
    calling job grants, so each calling job here grants at least what workflow-interface.py reports
    the called file's jobs ask for. A calling job without a permissions: block of its own grants
    the caller's top-level one, so the test compares that one, and says which one it compared.
    Where the caller has no top-level block either, GitHub gives the repository's default grant,
    which no file holds, so the test compares an empty grant and still names the top-level one.
    That is stricter than GitHub, never looser, so it passes no caller GitHub would fail; and every
    caller here sets permissions: {} at the top."""

    def test_each_calling_job_grants_what_the_workflow_it_calls_asks_for(self):
        callers, shared = workflows()
        checked = 0
        for path, workflow in callers:
            for job_id, job in (workflow.get("jobs") or {}).items():
                called = re.fullmatch(r"\./\.github/workflows/([^@]+)", job.get("uses") or "")
                if not called:
                    continue
                checked += 1
                if "permissions" in job:
                    compared, grants = "its own permissions", wi.permissions(job["permissions"])
                else:
                    compared = "the caller's top-level permissions"
                    grants = wi.permissions(workflow.get("permissions"))
                asks = wi.interface(shared[called.group(1)])["permissions"]
                short = [
                    f"{scope}: {wi.level_name(level)}"
                    for scope, level in sorted(asks.items())
                    if max(grants.get(scope, 0), grants.get("*", 0)) < level
                ]
                with self.subTest(caller=path.name, job=job_id, compared=compared):
                    self.assertEqual(
                        short,
                        [],
                        f"grant these in {compared}: {called.group(1)} asks for them, and GitHub "
                        "fails the run at its start without them",
                    )
        self.assertTrue(checked, "found no calling job to check")


# This repository's own lint and test, run as a workflow of its own.
INTEGRATION = WORKFLOWS / ".github-integration.yml"
TESTS = Path(__file__).resolve().parent
# A part of a path that a test builds as it runs, such as the name of a file it picks.
ANY = "*"


def paths_the_tests_read():
    """Each path outside tests/ that a module in tests/ builds from its own file, as
    Path(__file__).resolve().parents[1] / ".github" / "release.yml" builds .github/release.yml:
    directly, or through a name that module, or one it imports from, binds to such a path. A part
    that is no string, such as a file the test picks as it runs, ends the path at its folder, and a
    folder comes back ending in a slash. A path the scan cannot name below the root, such as one a
    script's constant holds, it passes over."""
    trees = {path.stem: ast.parse(path.read_text(encoding="utf-8")) for path in TESTS.glob("*.py")}
    # Each module's top-level names: the expression bound to each, or the module and name it
    # imports.
    bound = {module: {} for module in trees}
    for module, tree in trees.items():
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        bound[module][target.id] = node.value
            elif isinstance(node, ast.ImportFrom) and node.module in trees:
                for alias in node.names:
                    bound[module][alias.asname or alias.name] = (node.module, alias.name)

    def named(module, name, seen):
        """The parts of the path NAME is bound to in MODULE, or in the module it comes from."""
        value = bound.get(module, {}).get(name)
        if value is None or (module, name) in seen:
            return None
        seen = seen | {(module, name)}
        if isinstance(value, tuple):
            return named(*value, seen)
        return parts(module, value, seen)

    def up(found, levels):
        """The folder LEVELS up from the path FOUND, or None above the root."""
        if found is None or found[-1:] == [ANY]:
            return found
        return found[:-levels] if len(found) >= levels else None

    def parts(module, node, seen=frozenset()):
        """The parts, from the root, of the path NODE builds, or None when it builds none."""
        if isinstance(node, ast.Call) and not node.keywords:
            arguments = [ast.unparse(argument) for argument in node.args]
            if ast.unparse(node.func) == "Path" and arguments == ["__file__"]:
                return ["tests", f"{module}.py"]
            if isinstance(node.func, ast.Attribute) and node.func.attr == "resolve":
                return None if arguments else parts(module, node.func.value, seen)
            return None
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            return up(parts(module, node.value, seen), 1)
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Attribute)
            and node.value.attr == "parents"
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, int)
        ):
            return up(parts(module, node.value.value, seen), node.slice.value + 1)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            found = parts(module, node.left, seen)
            if found is None or found[-1:] == [ANY]:
                return found
            right = node.right
            if isinstance(right, ast.Constant) and isinstance(right.value, str):
                return found + [part for part in right.value.split("/") if part]
            return found + [ANY]
        if isinstance(node, ast.Name):
            return named(module, node.id, seen)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in trees:
                return named(node.value.id, node.attr, seen)
        return None

    found = set()
    for module, tree in trees.items():
        # The left side of a longer path is only part of the path a test reads.
        inner = {
            id(node.left)
            for node in ast.walk(tree)
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Div):
                continue
            path = None if id(node) in inner else parts(module, node)
            if not path or path[0] in ("tests", ANY):
                continue
            if path[-1] == ANY:
                found.add("/".join(path[:-1]) + "/")
            elif TESTS.parent.joinpath(*path).is_dir():
                found.add("/".join(path) + "/")
            else:
                found.add("/".join(path))
    return found


@needs_yq
class OwnIntegration(unittest.TestCase):
    """This repository's lint and test run on every pull request and every push to a long-lived
    branch, as Continuous Integration & Delivery sets, from Integration: a caller holds only
    calling jobs, as Universal Workflows sets."""

    GATE = "Look for a change to a file the tests read"

    def test_a_caller_holds_only_calling_jobs(self):
        checked = 0
        for path in sorted(WORKFLOWS.glob(".github-*.yml")):
            jobs = read(path).get("jobs") or {}
            # An own workflow is no caller, and nor is a file with no calling job, such as the
            # Settings workflow.
            calls = any("uses" in (job or {}) for job in jobs.values())
            if path.name in OWN_WORKFLOWS or not calls:
                continue
            checked += 1
            for job_id, job in jobs.items():
                with self.subTest(caller=path.name, job=job_id):
                    self.assertIn("uses", job or {}, "run a job's own steps outside the callers")
        self.assertTrue(checked, "found no caller to check")

    def test_lint_and_test_keep_their_names_and_run_on_every_pull_request(self):
        workflow = read(INTEGRATION)
        jobs = workflow["jobs"]
        self.assertEqual(
            {job_id: (jobs.get(job_id) or {}).get("name") for job_id in ("test", "lint")},
            {"test": "test", "lint": "lint"},
        )
        trigger = workflow["on"]["pull_request"]
        self.assertFalse(
            {"branches", "branches-ignore", "paths", "paths-ignore"} & set(trigger),
            "a required check runs on every pull request",
        )
        # GitHub's default types, and an edit of the title, description or base.
        self.assertLessEqual({"opened", "reopened", "synchronize", "edited"}, set(trigger["types"]))

    def test_a_push_to_a_long_lived_branch_runs_every_test_and_lints_the_python(self):
        """A push runs the tests whatever changed: two pull requests that each pass can still fail
        together once both land."""
        workflow = read(INTEGRATION)
        branches = read(WORKFLOWS / ".github-push.yml")["on"]["push"]["branches"]
        self.assertEqual(workflow["on"]["push"]["branches"], branches)
        jobs = workflow["jobs"]
        # A step that did not run has no outputs.
        skipped = Context(changed=Context(outputs=Context()))
        for branch in branches:
            push = Context(
                event_name="push",
                ref=f"refs/heads/{branch}",
                ref_name=branch,
                ref_type="branch",
                event=Context(),
            )
            for job_id in ("test", "lint"):
                job = jobs[job_id]
                last = job["steps"][-1]
                with self.subTest(branch=branch, job=job_id):
                    self.assertTrue(runs(job.get("if"), push))
                    self.assertTrue(runs(last.get("if"), push, steps=skipped), last["name"])
            gate = next(step for step in jobs["test"]["steps"] if step.get("id") == "changed")
            with self.subTest(branch=branch, step=gate["name"]):
                self.assertFalse(runs(gate.get("if"), push), "a push runs every test")

    def test_ci_failure_runs_last_and_tracks_each_push_whatever_the_checks_did(self):
        """CI Failure reads only the jobs of its own run, so Integration tracks its own failures:
        its last job calls CI Failure after every other job, after a failure too, on each push."""
        workflow = read(INTEGRATION)
        jobs = workflow["jobs"]
        last = jobs.get("ci-failure") or {}
        self.assertEqual(list(jobs)[-1], "ci-failure", "end with a ci-failure job")
        self.assertEqual(last.get("uses"), "./.github/workflows/ci-failure.yml")
        self.assertEqual(sorted(last.get("needs") or []), sorted(set(jobs) - {"ci-failure"}))
        track = read(WORKFLOWS / "ci-failure.yml")["jobs"]["track"]
        pushes = [github for _, github in events([(INTEGRATION, workflow)])]
        pushes = [github for github in pushes if github.event_name == "push"]
        self.assertTrue(pushes, "found no push to check")
        for github in pushes:
            for status in ("success", "failure"):
                with self.subTest(branch=github.ref_name, status=status):
                    self.assertTrue(runs(last.get("if"), github, status=status))
                    self.assertTrue(runs(track.get("if"), github, status=status))

    def test_a_pull_request_runs_the_tests_only_when_it_changes_a_file_they_read(self):
        tests = read(INTEGRATION)["jobs"]["test"]["steps"][-1]
        pull_request = Context(event_name="pull_request", event=Context(action="synchronize"))
        for found, expected in (("true", True), ("false", False)):
            outputs = Context(changed=Context(outputs=Context(run=found)))
            with self.subTest(run=found):
                self.assertIs(runs(tests.get("if"), pull_request, steps=outputs), expected)

    def gate(self, *files):
        """The outputs of the gate step on a pull request that changes FILES, each as the API
        lists it."""
        script, _ = fake_gh.step(".github-integration.yml", "test", self.GATE)
        env = {"GH_TOKEN": "token", "REPOSITORY": DOT_GITHUB, "NUMBER": "7"}
        result = fake_gh.run(script, env, [fake_gh.route(r"/pulls/7/files\?", list(files))])
        self.assertEqual(result.code, 0, result.log)
        return result.outputs.splitlines()

    def test_the_filter_names_every_path_the_tests_read(self):
        """A pull request that changes only a file the tests read still runs them, so a change to
        the pull request template or release.yml is checked against the tests that read it."""
        found = paths_the_tests_read()
        self.assertTrue(found, "found no path the tests read")
        for path in sorted(found):
            # A folder stands for any file in it.
            changed = f"{path}file" if path.endswith("/") else path
            with self.subTest(path=path):
                self.assertIn("run=true", self.gate({"filename": changed, "status": "modified"}))

    def test_a_file_renamed_away_from_where_the_tests_read_it_still_runs_them(self):
        """The API lists a renamed file at its new path, with its old path beside it."""
        renamed = {
            "filename": "Labels.md",
            "previous_filename": "docs/references/Labels.md",
            "status": "renamed",
        }
        self.assertIn("run=true", self.gate(renamed))


@needs_yq
class CodeQLWorkflow(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_a_codeql_workflow_turns_default_setup_off(self):
        # Where GitHub gives no state for it, the line says so, since a disabled one scans nothing.
        unread = ", though GitHub did not say whether it is on"
        for answer, more in (
            ((200, {"state": "active"}), ""),
            ((200, {}), unread),
            ((404, {"message": "Not Found"}), unread),
        ):
            with self.subTest(answer=answer):
                routes = base_routes()
                routes["actions/workflows/codeql.yml"] = answer
                fake = Fake(routes, files=files(codeql=CODEQL))
                run = area(self.m, fake, repo(), "code_scanning")
                self.assertEqual(
                    run.changes,
                    [
                        "Would turn off CodeQL default setup, since .github/workflows/codeql.yml "
                        f"runs CodeQL itself{more}"
                    ],
                )

    def test_default_setup_stays_as_it_is_beside_a_disabled_codeql_workflow(self):
        # GitHub disables the workflow when default setup is turned on, and turning that off again
        # would leave nothing that scans the repository.
        name = ".github/workflows/codeql.yml"
        for state in ("disabled_manually", "disabled_inactivity", "disabled_fork"):
            for setup, stays in (
                ("configured", "on"),
                ("not-configured", "off, and nothing scans the repository"),
            ):
                with self.subTest(state=state, setup=setup):
                    routes = base_routes()
                    routes["code-scanning/default-setup"] = (200, {"state": setup})
                    routes["actions/workflows/codeql.yml"] = (200, {"state": state})
                    fake = Fake(routes, files=files(codeql=CODEQL))
                    run = area(load(apply=True), fake, repo(), "code_scanning")
                    self.assertEqual(fake.writes(), [])
                    self.assertEqual(
                        run.notes,
                        [
                            f"{name} runs CodeQL but is disabled, so CodeQL default setup stays "
                            f"{stays}: enable the workflow on the Actions tab, or delete its file "
                            "to use default setup"
                        ],
                    )

    def test_one_codeql_workflow_that_is_not_disabled_turns_default_setup_off(self):
        # An answer that gives no state counts as not disabled, and the line says so.
        off, on = (200, {"state": "disabled_manually"}), (200, {"state": "active"})
        none = (404, {"message": "Not Found"})
        for first, answer, more in (
            (off, on, ""),
            (none, on, ""),
            (off, none, ", though GitHub did not say whether it is on"),
        ):
            with self.subTest(first=first, answer=answer):
                routes = base_routes()
                routes["actions/workflows/codeql.yml"] = first
                routes["actions/workflows/scan.yml"] = answer
                fake = Fake(routes, files=files(codeql=CODEQL, scan=CODEQL))
                run = area(self.m, fake, repo(), "code_scanning")
                self.assertEqual(run.notes, [])
                self.assertEqual(
                    run.changes,
                    [
                        "Would turn off CodeQL default setup, since .github/workflows/codeql.yml, "
                        f".github/workflows/scan.yml runs CodeQL itself{more}"
                    ],
                )

    def test_with_default_setup_off_a_codeql_workflow_needs_nothing(self):
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(routes, files=files(codeql=CODEQL))
        run = area(self.m, fake, repo(open_pull_requests=True), "code_scanning")
        self.assertEqual((run.changes, run.notes), ([], []))

    def test_a_codeql_workflow_on_pull_requests_earns_the_code_scanning_rule(self):
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        run = self.m.Repository(Fake(routes, files=files(codeql=CODEQL)), repo(), "x")
        self.assertIs(run.codeql_languages(), True)

    def test_uploading_another_tool_s_results_is_not_codeql(self):
        run = area(
            self.m,
            Fake(files=files(scan=UPLOAD_ONLY)),
            repo(),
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
        return self.m.Repository(Fake(routes), repo(), "x").codeql_languages()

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
        run = area(m, Fake(files=files(reuse=reuse)), repo(), "actions")
        self.assertEqual(
            run.changes,
            [
                "Would allow GitHub's actions, plus `other/action/sub@*`, "
                "`someone/tools/.github/workflows/build.yml@*`"
            ],
        )

    COMPOSITES = {
        ".github/actions/setup/action.yml": """runs:
  using: composite
  steps:
    - uses: astral-sh/setup-uv@abc
    - uses: ./.github/actions/deep
    - uses: ./.github/actions/setup
""",
        ".github/actions/deep/action.yaml": """runs:
  using: composite
  steps:
    - uses: oven-sh/setup-bun/sub@abc
    - uses: actions/cache@abc
    - run: echo done
""",
        "action.yml": "runs:\n  using: node24\n  main: index.js\n",
    }
    CALLS_THEM = """on: push
jobs:
  call:
    uses: ./.github/workflows/other.yml
  step:
    runs-on: ubuntu-24.04
    steps:
      - uses: $/.github/actions/setup
      - uses: ./
      - uses: ./made/in/the/run
"""

    def test_outside_actions_the_repository_s_own_actions_call_are_allowed(self):
        # At any depth. GitHub checks each against the list, and a folder that is missing from the
        # default branch is one a run makes or checks out.
        holds = {f"{OWNER}/x/{path}@{DEFAULT_BRANCH}": t for path, t in self.COMPOSITES.items()}
        fake = Fake(files={**files(ci=self.CALLS_THEM), **holds})
        run = area(load(), fake, repo(), "actions")
        self.assertEqual(run.errors, [])
        self.assertEqual(
            run.changes,
            [
                "Would allow GitHub's actions, plus `astral-sh/setup-uv@*`, "
                "`oven-sh/setup-bun/sub@*`"
            ],
        )
        asked = [path for _, path, _ in fake.calls if "actions/setup/action.yml" in path]
        self.assertEqual(len(asked), 1)

    def test_an_action_of_its_own_that_cannot_be_read_leaves_what_the_workflows_decide(self):
        # Before any write, since a list without its outside actions would block them.
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": True, "allowed_actions": "all"})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        routes["contents/.github/actions/setup/action.yml"] = (502, {"message": "Server Error"})
        for public, which in (
            (True, ".github/actions/setup/action.yml"),
            (False, "an action of its own"),
        ):
            with self.subTest(public=public):
                fake = Fake(routes, files=files(ci=self.CALLS_THEM))
                run = area(
                    load(apply=True), fake, repo(public=public), "actions", "security", "rulesets"
                )
                self.assertEqual(fake.writes(), [])
                self.assertEqual(
                    run.errors,
                    [
                        f"could not read {which} on the default branch, so the allowed actions, "
                        "CodeQL default setup and the rulesets stay as they are: 502 Server Error"
                    ],
                )

    def test_a_workflow_or_composite_action_with_a_docker_step_gets_a_note(self):
        # GitHub refuses the step whatever the list holds, so an apply stops the workflow.
        image = (
            "on: push\njobs:\n  lint:\n    runs-on: x\n    steps:\n"
            "      - uses: docker://alpine:3\n      - uses: docker://alpine:3\n"
        )
        plain = "on: push\njobs:\n  use:\n    steps: [{uses: ./setup}]\n"
        holds = {
            f"{OWNER}/x/{folder}/action.yml@{DEFAULT_BRANCH}": (
                f"runs:\n  using: composite\n  steps: [{{uses: '{uses}'}}]\n"
            )
            for folder, uses in (("setup", "./deep"), ("deep", "docker://alpine:3"))
        }
        for public, which in (
            (True, ".github/workflows/a.yml, .github/workflows/b.yml, deep/action.yml"),
            (False, "3 files"),
        ):
            for apply in (False, True):
                with self.subTest(public=public, apply=apply):
                    fake = Fake(files={**files(a=image, b=image, plain=plain), **holds})
                    run = area(load(apply=apply), fake, repo(public=public), "actions")
                    self.assertEqual(run.changes, [])
                    self.assertEqual(
                        run.notes,
                        [
                            "GitHub refuses a docker:// step under these settings, so a workflow "
                            f"that runs one fails: in {which}, run the image with docker run in "
                            "a run: step instead (Repository Settings)"
                        ],
                    )


@needs_yq
class IssueLabeledRuns(unittest.TestCase):
    def test_a_pending_run_is_replaced_only_by_one_for_the_same_label_and_issue(self):
        # GitHub keeps one run of a group pending and cancels it when a newer one queues, so a
        # group an issue's labels share would let another label's run cancel the question's.
        concurrency = read(WORKFLOWS / ".github-issue-labeled.yml")["concurrency"]
        self.assertEqual(
            concurrency["group"],
            "${{ github.workflow }}-${{ github.event.issue.number }}-"
            "${{ github.event.label.name }}",
        )
        self.assertIs(concurrency["cancel-in-progress"], False)


if __name__ == "__main__":
    unittest.main()
