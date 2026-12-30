"""Pull Request Checks: the Conventional commits step, run as the workflow runs it with a fake gh,
on a topic branch that carries commits already on another long-lived branch, such as one cut from
Development into Experimental, whose squash commits hold only a title and trailers, and on text
that tries to start a workflow command of its own."""

import unittest

from fake_gh import needs_yq, route, run, step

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
    """The pull request's commits, each a sha and a message, as the API lists them."""
    return [
        {
            "sha": sha,
            "parents": [{"sha": BASE_SHA}],
            "commit": {"message": message, "author": {"name": "Ada", "email": "ada@example.com"}},
            "author": {"login": "ada"},
        }
        for sha, message in commits
    ]


@needs_yq
class CarriedCommits(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )

    def lint(self, topic_message, development=None):
        """Runs the step for pull request 7, from feat/try-it into Experimental, which carries
        one of Development's squash commits and one commit of its own. Development's comparison
        with the base answers as given; Preview and Release are not found."""
        if development is None:
            commits = [{"sha": SQUASH}, {"sha": "f" * 64}]
            development = route(r"/compare/b{64}\.\.\.Development\?", {"commits": commits})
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
        self.assertNotIn(SQUASH[:7], result.summary)

    def test_a_branch_that_cannot_be_compared_leaves_its_commits_checked(self):
        failed = route(r"/compare/", status=1, stderr="gh: Server Error (HTTP 502)")
        result = self.lint(WITH_BODY, failed)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(f"{SQUASH}) | has no body saying why |", result.summary)
        self.assertIn(
            "::warning title=Conventional commits::Could not compare the base with Development, "
            "so the commits this pull request carries from it are checked too.",
            result.log,
        )


@needs_yq
class ErrorLines(unittest.TestCase):
    def test_commit_text_cannot_start_a_workflow_command(self):
        script, _ = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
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
                "::error title=Conventional commits::Pull request: title scope "
                "'a%0D::warning::cr%250A%0A::notice::lf' is not a kebab-case noun"
            ],
        )


@needs_yq
class EmptyDescription(unittest.TestCase):
    def test_a_description_of_only_comments_is_empty(self):
        # GitHub hides each comment, so the record the squash commit links to shows nothing.
        script, _ = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )
        routes = [route(r"/pulls/7/commits", listed((TOPIC, WITH_BODY)))]
        body = "<!-- Why it changes. -->\n\n<!--\nThe template's guidance.\n-->\n"
        result = run(script, {**LINT, "COMMITS": "1", "BODY": body}, routes)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(
            "::error title=Conventional commits::Pull request: the description is empty, and it "
            "is the record the squash commit links to\n",
            result.log,
        )


@needs_yq
class BreakingChange(unittest.TestCase):
    """A breaking change as Conventional Commits marks it: a '!' before the title's colon and a
    'BREAKING CHANGE:' footer. The description's footer is read by the description rule."""

    # A pull request that marks a break in both places, as one of its commits then may.
    MARKED = {
        "title": "feat(checks)!: ✅ try a spike",
        "body": "Why.\n\nBREAKING CHANGE: the foo input is renamed to bar",
    }

    def setUp(self):
        self.script, _ = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )

    def errors(self, title="feat(checks): ✅ try a spike", body="Why.", message=WITH_BODY, **extra):
        """The problems the check finds, as the log's errors name them."""
        routes = [route(r"/pulls/7/commits", listed((TOPIC, message)))]
        env = {**LINT, "COMMITS": "1", "TITLE": title, "BODY": body, **extra}
        prefix = "::error title=Conventional commits::"
        log = run(self.script, env, routes).log
        return [line[len(prefix) :] for line in log.splitlines() if line.startswith(prefix)]

    def test_a_footer_after_an_opener_inside_a_line_that_nothing_closes_is_read(self):
        # GitHub shows such a '<!--' as text, so the footer under it shows too.
        body = "Why `<!--` matters.\n\nBREAKING CHANGE: the foo input is renamed to bar"
        self.assertEqual(self.errors("feat(checks)!: ✅ try a spike", body), [])
        self.assertEqual(
            self.errors(body=body),
            ["Pull request: has a 'BREAKING CHANGE:' footer but no '!' before the colon"],
        )

    def test_a_footer_in_a_comment_or_a_code_fence_is_no_footer(self):
        # A reader never sees the one, and the other quotes a footer, such as an example commit's.
        footer = "BREAKING CHANGE: the foo input is renamed to bar"
        self.assertEqual(self.errors("feat(checks)!: ✅ try a spike", f"Why.\n\n{footer}"), [])
        for body in (f"Why.\n\n<!--\n{footer}\n-->", f"Why.\n\n```text\n{footer}\n```"):
            with self.subTest(body=body):
                self.assertEqual(self.errors(body=body), [])
                self.assertEqual(
                    self.errors("feat(checks)!: ✅ try a spike", body),
                    [
                        "Pull request: marks a breaking change with '!' but has no "
                        "'BREAKING CHANGE:' footer"
                    ],
                )

    def test_a_footer_below_another_trailer_is_named_as_out_of_place(self):
        footers = f"Closes: #1\nBREAKING CHANGE: the foo input is renamed to bar\n{TRAILERS}"
        self.assertEqual(
            self.errors(
                **self.MARKED,
                message=f"feat(checks)!: ✅ try a spike\n\nTo see if it holds.\n\n{footers}",
            ),
            ["Commit eeeeeee: the 'BREAKING CHANGE:' footer is not the first footer"],
        )

    def test_a_footer_outside_the_last_paragraph_is_told_where_to_go(self):
        # git commit --amend --signoff leaves a blank line below a 'BREAKING CHANGE:' footer, so
        # adding a missing sign-off took the footer out of the last paragraph.
        title = "feat(checks)!: ✅ try a spike\n\nTo see if it holds."
        footer = "BREAKING CHANGE: the foo input is renamed to bar"
        misplaced = [
            "Commit eeeeeee: the 'BREAKING CHANGE:' footer is not in the last paragraph; put "
            "it right above the other trailers, with no blank line between them"
        ]
        for case, message, problems in (
            ("a blank line", f"{title}\n\n{footer}\n\n{TRAILERS}", misplaced),
            ("prose after it", f"{title}\n\n{footer}\n\nMore of why.\n\n{TRAILERS}", misplaced),
            ("in its place", f"{title}\n\n{footer}\n{TRAILERS}", []),
            (
                "none at all",
                f"{title}\n\n{TRAILERS}",
                [
                    "Commit eeeeeee: marks a breaking change with '!' but has no 'BREAKING "
                    "CHANGE:' footer"
                ],
            ),
        ):
            with self.subTest(case):
                self.assertEqual(
                    self.errors("feat(checks)!: ✅ try a spike", f"Why.\n\n{footer}", message),
                    problems,
                )
        # With no '!' either, both are named, or the break would pass unseen.
        title = "feat(checks): ✅ try a spike"
        message = f"{title}\n\nTo see if it holds.\n\n{footer}\n\n{TRAILERS}"
        self.assertEqual(
            self.errors(title, message=message),
            [
                *misplaced,
                "Commit eeeeeee: has a 'BREAKING CHANGE:' footer but no '!' before the colon",
            ],
        )

    def test_a_key_with_a_hyphen_is_named_as_such(self):
        footer = "BREAKING-CHANGE: the foo input is renamed to bar"
        self.assertEqual(
            self.errors(body=f"Why.\n\n{footer}"),
            [
                "Pull request: writes 'BREAKING-CHANGE:'; the key is 'BREAKING CHANGE:', with a "
                "space"
            ],
        )

    def test_a_wrapped_footer_is_named_as_wrapped(self):
        # It was taken for no footer: named as missing beside a '!', and passed with no '!'.
        footers = f"BREAKING CHANGE: the foo input is\n  renamed to bar\n{TRAILERS}"
        wrapped = (
            "Commit eeeeeee: has a line among its footers that is not 'Key: value'; each "
            "footer and trailer must be one line: 'renamed to bar'"
        )
        message = f"feat(checks)!: ✅ try a spike\n\nTo see if it holds.\n\n{footers}"
        self.assertEqual(self.errors(**self.MARKED, message=message), [wrapped])
        message = f"feat(checks): ✅ try a spike\n\nTo see if it holds.\n\n{footers}"
        self.assertEqual(
            self.errors(message=message),
            [
                wrapped,
                "Commit eeeeeee: has a 'BREAKING CHANGE:' footer but no '!' before the colon",
            ],
        )
        # Footers are no body, so a commit that holds only those has none.
        message = f"feat(checks)!: ✅ try a spike\n\n{footers}"
        self.assertEqual(
            self.errors(**self.MARKED, message=message),
            [wrapped, "Commit eeeeeee: has no body saying why"],
        )

    def test_a_line_close_to_a_footer_is_named_as_no_footer(self):
        # Nothing reads such a line as a break: not this check, the label or the release post. So
        # with no '!' in the title, the break shipped as a minor release.
        for line in (
            "BREAKING CHANGE:\nthe foo input is renamed to bar",
            "BREAKING CHANGE",
            "BREAKING CHANGE:  the foo input is renamed to bar",
            "BREAKING CHANGE:the foo input is renamed to bar",
            "- BREAKING CHANGE: the foo input is renamed to bar",
            "- `BREAKING CHANGE: the foo input is renamed to bar`",
            "**BREAKING CHANGE:** the foo input is renamed to bar",
            "**BREAKING CHANGE**: the foo input is renamed to bar",
            "BREAKING CHANGES: the foo input is renamed to bar",
            " BREAKING CHANGE: the foo input is renamed to bar",
        ):
            with self.subTest(line=line):
                shown = " ".join(line.split("\n")[0].split())
                self.assertEqual(
                    self.errors(body=f"Why.\n\n{line}\n"),
                    [
                        "Pull request: has a breaking-change line that nothing reads as a footer; "
                        "write it as one plain line, 'BREAKING CHANGE: <what breaks, and what to "
                        "do>', with one space after the colon, or reword it if nothing breaks: "
                        f"'{shown}'"
                    ],
                )

    def test_a_line_that_only_names_the_footer_passes(self):
        for body in (
            "Why.\n\n- `BREAKING CHANGE:` lines are read outside fences only.",
            "Why.\n\nA BREAKING CHANGE: footer is one line.",
            "Why.\n\n## Breaking changes\n\nNone.",
            "Why.\n\n```text\n- BREAKING CHANGE: an example\n```",
        ):
            with self.subTest(body=body):
                self.assertEqual(self.errors(body=body), [])
        # An exact footer is the one that counts, so a line close to it beside that one is text.
        body = "BREAKING CHANGE: foo is now bar\n\n- BREAKING CHANGES: the list above"
        self.assertEqual(self.errors("feat(checks)!: ✅ try a spike", body), [])

    def test_a_bot_s_or_a_promotion_s_line_close_to_a_footer_passes(self):
        # A bot's description quotes other projects' notes, and a promotion lists its pull requests.
        body = "Why.\n\n- BREAKING CHANGE: the foo input is renamed to bar"
        self.assertEqual(self.errors(body=body, PR_AUTHOR="dependabot[bot]"), [])
        self.assertEqual(self.errors(body=body, HEAD_REF="Development", BASE_REF="Preview"), [])

    def test_a_break_only_a_commit_marks_is_asked_of_the_title(self):
        # The squash merge keeps the title alone, so a mark only a commit carries would be lost.
        footer = "BREAKING CHANGE: the foo input is renamed to bar"
        message = f"feat(checks)!: ✅ drop foo\n\nWhy it goes.\n\n{footer}\n{TRAILERS}"
        self.assertEqual(
            self.errors(message=message),
            [
                "Commit eeeeeee: marks a breaking change that the pull request's title, all "
                "the squash merge keeps, does not; add '!' and a 'BREAKING CHANGE:' footer there, "
                "or drop this mark if nothing breaks"
            ],
        )
        self.assertEqual(self.errors(**self.MARKED, message=message), [])


if __name__ == "__main__":
    unittest.main()
