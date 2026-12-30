"""Required checks no job reports: which ones a run names, and which ones an apply removes."""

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
from fake_gh import needs_yq


def routes_with(rulesets):
    return {**base_routes(), "rulesets": (200, rulesets)}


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


if __name__ == "__main__":
    unittest.main()
