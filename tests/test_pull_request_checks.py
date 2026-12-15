"""Pull Request Checks: the Commit Lint step, run as the workflow runs it with a fake gh, on a
topic branch that carries commits already on another long-lived branch, such as one cut from
Development into Experimental, whose squash commits hold only a title and trailers, and on text
that tries to start a workflow command of its own."""

import json
import unittest

from fake_api import needs_yq
from fake_gh import route, run, step

BASE_SHA = "b" * 64
SQUASH = "d" * 64
TOPIC = "e" * 64
TRAILERS = "Signed-off-by: Ada <ada@example.com>\nCo-authored-by: Claude <noreply@anthropic.com>"
SQUASH_MESSAGE = f"feat(release): 📣 let posts announce releases (#25)\n\n{TRAILERS}"
WITH_BODY = f"feat(checks): ✅ try a spike\n\nTo see if it holds.\n\n{TRAILERS}"
LINT = {
    "REPOSITORY": "owner/repo",
    "NUMBER": "7",
    "COMMITS": "2",
    "HEAD_REF": "feat/try-it",
    "HEAD_REPOSITORY": "owner/repo",
    "BASE_REF": "Experimental",
    "BASE_SHA": BASE_SHA,
    "TITLE": "feat(checks): ✅ try a spike",
    "BODY": "Why.",
    "PR_AUTHOR": "ada",
    "TYPES": "feat, fix",
    "REQUIRE_SCOPE": "true",
    "REQUIRE_EMOJI": "true",
    "EMOJI_EXEMPT": "",
    "MAX_LENGTH": "72",
    "MAX_PR_LENGTH": "65",
    "REQUIRE_BODY": "true",
    "EXEMPT": "",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
}


def listed(*commits):
    """The pull request's commits, in the shape the step's --jq filter gives."""
    return "".join(
        json.dumps({"sha": sha, "message": message, "login": "ada"}) + "\n"
        for sha, message in commits
    )


@needs_yq
class CarriedCommits(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(
            "pull-request-checks.yml", "commit-lint", "Check the title, description and commits"
        )

    def lint(self, topic_message, development=None):
        """Runs the step for pull request 7, from feat/try-it into Experimental, which carries
        one of Development's squash commits and one commit of its own. Development's comparison
        with the base answers as given; Preview and Release are not found."""
        if development is None:
            development = route(r"/compare/b{64}\.\.\.Development\?", f"{SQUASH}\n{'f' * 64}\n")
        routes = [
            route(r"/pulls/7/commits", listed((SQUASH, SQUASH_MESSAGE), (TOPIC, topic_message))),
            development,
        ]
        return run(self.script, LINT, routes)

    def test_a_squash_commit_already_on_development_is_left_out(self):
        result = self.lint(WITH_BODY)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "### ✅ Conventional commits: title, description and 1 commit pass", result.summary
        )

    def test_the_branch_s_own_commits_are_still_checked(self):
        result = self.lint(f"feat(checks): ✅ try a spike\n\n{TRAILERS}")
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(f"{TOPIC}) | has no body saying why |", result.summary)
        self.assertNotIn(SQUASH[:12], result.summary)

    def test_a_branch_that_cannot_be_compared_leaves_its_commits_checked(self):
        failed = route(r"/compare/", status=1, stderr="gh: Server Error (HTTP 502)")
        result = self.lint(WITH_BODY, failed)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(f"{SQUASH}) | has no body saying why |", result.summary)
        self.assertIn(
            "::warning title=Commit lint::Could not compare the base with Development, so the "
            "commits this pull request carries from it are checked too.",
            result.log,
        )


@needs_yq
class ErrorLines(unittest.TestCase):
    def test_commit_text_cannot_start_a_workflow_command(self):
        script, _ = step(
            "pull-request-checks.yml", "commit-lint", "Check the title, description and commits"
        )
        # The runner ends a command at a carriage return as at a line feed, and its message
        # turns %0A back into a line feed.
        title = "fix(a\r::warning::cr%0A\n::notice::lf): 🐛 fix it"
        routes = [route(r"/pulls/7/commits", listed((TOPIC, WITH_BODY)))]
        result = run(script, {**LINT, "TITLE": title}, routes)
        self.assertEqual(result.code, 1, result.log)
        commands = [line for line in result.log.splitlines() if line.startswith("::")]
        self.assertEqual(
            commands,
            [
                "::error title=Commit lint::Pull request: title scope "
                "'a%0D::warning::cr%250A%0A::notice::lf' is not a kebab-case noun"
            ],
        )


if __name__ == "__main__":
    unittest.main()
