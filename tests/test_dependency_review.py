"""Dependency Review: whether a pull request is a promotion, found by running the step's script as
the workflow runs it, and what the later steps make of the answer, read from the workflow file, as
is whether the job runs at all."""

import json
import re
import subprocess
import unittest

from fake_api import needs_yq
from fake_gh import WORKFLOWS, run, step
from test_workflows import Context, read, runs

ENV = {
    "REPOSITORY": "owner/repo",
    "HEAD_REPOSITORY": "owner/repo",
    "HEAD_REF": "feat/x",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
}

# The step that runs the action, and the one after it that fails a review that could not finish.
REVIEW, CHECK = "Review the dependency changes", "Fail when the review could not finish"


def review_steps():
    """The review job's steps by name, read with mikefarah's yq, the Go one GitHub's runners
    carry."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / "dependency-review.yml")],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {s.get("name"): s for s in json.loads(out)["jobs"]["review"]["steps"]}


def value(setting, context):
    """What GitHub makes of a step setting: a plain value, or an expression in ${{ }}."""
    found = re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}", str(setting), re.S)
    return evaluate(found.group(1), context) if found else setting


def evaluate(expression, context):
    """What GitHub makes of an expression, given the steps context, for the forms this workflow
    uses: a step's outcome or output, empty when the step set none, or a string; one compared with
    another, which GitHub does ignoring case; and comparisons joined with &&."""

    def operand(text):
        literal = re.fullmatch(r"'([^']*)'", text.strip())
        if literal:
            return literal.group(1)
        if re.fullmatch(r"steps\.[\w-]+\.(outcome|outputs\.[\w-]+)", text.strip()):
            return context.get(text.strip(), "")
        raise AssertionError(f"the test cannot read {text.strip()!r}")

    def comparison(text):
        left, equals, right = text.partition("==")
        return operand(left).lower() == operand(right).lower() if equals else operand(left)

    terms = [comparison(term) for term in expression.split("&&")]
    return all(terms) if len(terms) > 1 else terms[0]


@needs_yq
class DependencyReview(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("dependency-review.yml", "review", "Find whether this is a promotion")
        steps = review_steps()
        self.review, self.check = steps[REVIEW], steps.get(CHECK)

    def test_the_job_runs_only_on_a_public_repository_s_pull_requests(self):
        """In a private repository, dependency review runs only with GitHub Code Security or GitHub
        Advanced Security, which no personal account can buy, so the job skips one, and no input
        can run it there."""
        job = read(WORKFLOWS / "dependency-review.yml")["jobs"]["review"]
        self.assertNotIn("inputs.", str(job["if"]))
        cases = {
            "a pull request in a public repository": ("pull_request", False, True),
            "a pull request in a private repository": ("pull_request", True, False),
            "a push to a public repository": ("push", False, False),
        }
        for case, (event, private, runs_it) in cases.items():
            with self.subTest(case):
                repository = Context(private=private)
                github = Context(event_name=event, event=Context(repository=repository))
                self.assertIs(runs(job["if"], github), runs_it)

    def test_a_promotion_continues_past_what_warn_only_still_fails(self):
        """warn-only leaves the action failing on a license it cannot resolve, so the step
        continues on error exactly when warn-only is on, and GitHub takes only a boolean there."""
        cases = {
            "a promotion": ({"HEAD_REF": "Development"}, True),
            "a topic branch": ({}, False),
            "a branch whose name joins two long-lived ones": (
                {"HEAD_REF": "Development,Preview"},
                False,
            ),
            "a fork's branch named like a long-lived one": (
                {"HEAD_REF": "Development", "HEAD_REPOSITORY": "someone/repo"},
                False,
            ),
        }
        for case, (env, promotion) in cases.items():
            with self.subTest(case):
                result = run(self.script, {**ENV, **env})
                self.assertEqual(result.code, 0, result.log)
                outputs = dict(line.split("=", 1) for line in result.outputs.splitlines())
                context = {f"steps.promotion.outputs.{name}": v for name, v in outputs.items()}
                warn_only = value(self.review["with"]["warn-only"], context)
                self.assertEqual(warn_only, "true" if promotion else "false")
                continues = value(self.review.get("continue-on-error", False), context)
                self.assertIs(continues, promotion)

    def test_the_action_takes_each_rule_a_caller_sets(self):
        """Dropped or misspelled here, an input would leave the action on a rule of its own, and
        the caller's allowlist or severity would go unread while the review passes."""
        rules = (
            "fail-on-severity",
            "fail-on-scopes",
            "allow-licenses",
            "allow-dependencies-licenses",
        )
        for name in rules:
            with self.subTest(name):
                self.assertEqual(self.review["with"].get(name), f"${{{{ inputs.{name} }}}}")

    def test_a_list_written_over_lines_names_each_of_its_branches(self):
        # A YAML block scalar gives the list its line breaks, and one at its end.
        written = "Experimental, Development,\nPreview, Release\n"
        for head in ("Experimental", "Preview", "Release"):
            with self.subTest(head):
                result = run(self.script, {**ENV, "HEAD_REF": head, "LONG_LIVED": written})
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("warn-only=true\n", result.outputs)

    def test_a_review_that_could_not_finish_fails_even_on_a_promotion(self):
        """The action sets dependency-changes once its API calls have answered, whatever it found,
        since a problem marks it failed without stopping it, so a failed review without the output
        reviewed nothing. A promotion's review continues on error, so the next step fails it; any
        other fails the job itself, as before."""
        self.assertIsNotNone(self.check, f"no step named {CHECK!r}")
        # With no status function in its condition, GitHub adds success(), false once a step failed
        # the job, so the step runs only after a review that failed and continued on error.
        self.assertNotRegex(str(self.check["if"]), r"\b(success|failure|always|cancelled)\(")
        cases = {
            "a promotion whose review failed on what it found": ("true", "[]", False),
            "a promotion whose review could not finish": ("true", None, True),
            "another pull request whose review failed on what it found": ("false", "[]", True),
            "another pull request whose review could not finish": ("false", None, True),
        }
        for case, (warn_only, changes, fails) in cases.items():
            with self.subTest(case):
                # The steps context knows a step by its id.
                review = f"steps.{self.review.get('id')}"
                context = {
                    "steps.promotion.outputs.warn-only": warn_only,
                    f"{review}.outcome": "failure",
                }
                if changes is not None:
                    context[f"{review}.outputs.dependency-changes"] = changes
                failed = not value(self.review.get("continue-on-error", False), context)
                checks = not failed and evaluate(self.check["if"], context)
                self.assertIs(checks, warn_only == "true" and changes is None)
                if checks:
                    result = run(self.check["run"], self.check.get("env", {}))
                    self.assertEqual(result.code, 1, result.log)
                    self.assertIn(
                        "::error title=Dependency review::The dependency review could not finish, "
                        "so nothing was reviewed. The review step's log says why.\n",
                        result.log,
                    )
                    failed = True
                self.assertIs(failed, fails)


if __name__ == "__main__":
    unittest.main()
