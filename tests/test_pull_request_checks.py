"""Pull Request Checks: the Conventional commits step, run as the workflow runs it with a fake gh,
on a topic branch that carries commits already on another long-lived branch, such as one cut from
Development into Experimental, whose squash commits hold only a title and trailers, and on text
that tries to start a workflow command of its own."""

import re
import time
import unittest
from pathlib import Path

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
    "REQUIRE_VALIDATION": "true",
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
        self.assertNotIn(SQUASH[:12], result.summary)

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


TEMPLATE = Path(__file__).resolve().parents[1] / ".github" / "pull_request_template.md"
GOOD_TABLE = (
    "| Check                           | Result             | Ran on  |\n"
    "| :------------------------------ | :----------------- | :------ |\n"
    "| `tests/test_release_version.py` | Fixed: 3 new tests | `6e4e840` |\n"
    "| Unit tests                      | Pass: 819 tests    | 6e4e840 |\n"
    "| Prose lint                      | Pending: see the checks list | Head |\n"
)
# The header and delimiter rows a table of evidence opens with.
HEADER = "| Check | Result | Ran on |\n| --- | --- | --- |\n"
CLOSING = "Not breaking: the new input is optional.\nNot verified: a real release."


def described(table=GOOD_TABLE, closing=CLOSING, heading="## ✅ Validation", comment=""):
    """A description whose Validation section holds the verdict, TABLE, steps and CLOSING, between
    a Summary and a Risk & Rollback, which the check leaves alone."""
    return (
        "## 📝 Summary\n\nWhy.\n\n"
        f"{heading}\n\n{comment}The new tests fail on `Development` and pass here.\n\n"
        f"{table}\n1. Run the dry run and read what it prints.\n\n{closing}\n\n"
        "## 💥 Risk & Rollback\n\n- It reaches this repository on merge.\n"
    )


@needs_yq
class Validation(unittest.TestCase):
    """The description's Validation section, laid out as Pull Requests & Code Reviews sets it: a
    table of Check, Result and Ran on, and a closing 'Not verified:' line."""

    def setUp(self):
        self.script, _ = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )

    def lint(self, body, **env):
        routes = [route(r"/pulls/7/commits", listed((TOPIC, WITH_BODY)))]
        return run(self.script, {**LINT, "COMMITS": "1", "BODY": body, **env}, routes)

    def errors(self, result):
        """The description's problems, as the log's errors name them."""
        prefix = "::error title=Conventional commits::Pull request: "
        return [line[len(prefix) :] for line in result.log.splitlines() if line.startswith(prefix)]

    def assert_fails(self, body, message):
        result = self.lint(body)
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(self.errors(result), [message])

    def test_a_section_laid_out_as_set_passes(self):
        result = self.lint(described())
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("- **Description:** passes\n", result.summary)
        self.assertIn("validation table required", result.summary)

    def test_a_description_without_validation_is_not_checked(self):
        result = self.lint("Why.\n\n## Testing\n\n- It works.\n")
        self.assertEqual(result.code, 0, result.log)

    def test_the_heading_needs_no_emoji(self):
        result = self.lint(described(heading="## Validation"))
        self.assertEqual(result.code, 0, result.log)
        self.assert_fails(
            described(table="", heading="### validation"),
            "the Validation section has no table; add one with the columns Check, Result and "
            "Ran on",
        )

    def test_each_heading_github_renders_is_read(self):
        # Any run of emoji, a colon, a closing run of '#', or an underline of '-'.
        for heading in (
            "## Validation:",
            "## ✅ 🧪 Validation",
            "## :white_check_mark: Validation",
            "  ### Validation ###",
            "Validation\n----------",
        ):
            with self.subTest(heading=heading):
                self.assert_fails(
                    described(table="- Unit tests pass.\n", heading=heading),
                    "the Validation section has no table; add one with the columns Check, Result "
                    "and Ran on",
                )
        # An underline of '=' makes a level 1 heading.
        self.assert_fails(
            "Why.\n\nValidation\n==========\n\n- Unit tests pass.\n\nNot verified: nothing.\n",
            "the Validation section has no table; add one with the columns Check, Result and "
            "Ran on",
        )

    def test_bold_text_or_another_heading_is_not_the_section(self):
        # '**Validation**' is bold text, and '### Input validation' heads some other section. A
        # paragraph of two lines makes one heading of both, and a list item takes no underline.
        for heading in (
            "**Validation**",
            "### Input validation",
            "Why.\nValidation\n---",
            "- Validation\n---",
        ):
            with self.subTest(heading=heading):
                result = self.lint(described(table="- Unit tests pass.\n", heading=heading))
                self.assertEqual(result.code, 0, result.log)

    def test_the_template_s_comment_is_left_out(self):
        template = TEMPLATE.read_text(encoding="utf-8")
        section = template.split("## ✅ Validation", 1)[1].split("\n## ", 1)[0]
        comment = re.search(r"<!--.*?-->", section, re.S).group(0)
        result = self.lint(described(comment=comment + "\n\n"))
        self.assertEqual(result.code, 0, result.log)
        # After the closing line too, where its last line would end the section.
        result = self.lint(described(closing=f"{CLOSING}\n\n{comment}"))
        self.assertEqual(result.code, 0, result.log)

    def test_an_unclosed_comment_hides_the_rest(self):
        # GitHub hides all that follows a '<!--' that starts a line and no '-->' closes, so a
        # reader sees no closing line.
        self.assert_fails(
            described(closing="<!-- a note\nNot verified: a real release."),
            "the Validation section does not end with a plain 'Not verified:' line; end it with "
            "one naming what nobody checked, or 'Not verified: nothing.': "
            "'1. Run the dry run and read what it prints.'",
        )

    def test_a_comment_opener_in_a_code_fence_is_code(self):
        # A fence shows a '<!--' as it is, so the Validation section after it is still read.
        fenced = "```html\n<!-- the template's guidance\n```\n\n"
        self.assert_fails(
            fenced + described(table="- Unit tests pass.\n"),
            "the Validation section has no table; add one with the columns Check, Result and "
            "Ran on",
        )

    def test_a_body_of_unclosed_comment_openers_finishes_fast(self):
        # Matched with a regular expression, each '<!--' read on to the end of the body for a
        # '-->', so 10,000 of them took about two seconds. Each kind is read in one pass: at a
        # line's start or inside a line, in a row or one a line.
        for openers in ("<!--" * 10_000, "<!--\n" * 10_000, "a <!--" * 10_000, "a <!--\n" * 10_000):
            with self.subTest(openers=openers[:12]):
                start = time.monotonic()
                result = self.lint("Why.\n\n" + openers)
                self.assertEqual(result.code, 0, result.log)
                self.assertLess(time.monotonic() - start, 1)

    def test_an_opener_inside_a_line_that_nothing_closes_is_text(self):
        # Inside a line, with no '-->' in its paragraph, a '<!--' is text, so GitHub shows the
        # section after it.
        self.assert_fails(
            "Why `<!--` matters.\n\n" + described(table="- Unit tests pass.\n"),
            "the Validation section has no table; add one with the columns Check, Result and "
            "Ran on",
        )

    def test_an_opener_inside_a_line_closed_later_in_its_paragraph_is_a_comment(self):
        # The comment runs on to the next line, so the closing line shows without it.
        result = self.lint(described(closing=f"{CLOSING} <!-- a note\nthat runs on -->"))
        self.assertEqual(result.code, 0, result.log)

    def test_an_opener_inside_a_line_closed_after_a_blank_line_is_text(self):
        # A blank line ends its paragraph, so the '-->' under it closes nothing.
        comment = "<!-- a note -->\n\n"
        self.assert_fails(
            "Why `<!--` matters.\n\n" + described(table="- Unit tests pass.\n", comment=comment),
            "the Validation section has no table; add one with the columns Check, Result and "
            "Ran on",
        )

    def test_the_template_s_empty_skeleton_fails_until_filled_in(self):
        template = TEMPLATE.read_text(encoding="utf-8")
        result = self.lint(template)
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            self.errors(result),
            [
                "a Validation row leaves Check, Result and Ran on empty; fill in every cell: "
                "'| | | |'",
                "the Validation section does not end with a plain 'Not verified:' line; end it "
                "with one naming what nobody checked, or 'Not verified: nothing.': "
                "'Not verified:'",
            ],
        )
        filled = template.replace(
            "|       |        |        |\n\nNot verified:\n",
            "| Unit tests | Pass: 12 tests | Head |\n\nNot verified: nothing.\n",
        )
        self.assertNotEqual(filled, template)
        result = self.lint(filled)
        self.assertEqual(result.code, 0, result.log)

    def test_an_escaped_pipe_stays_in_its_cell(self):
        table = HEADER + "| `a \\| b` checks | Pass | Head |\n"
        result = self.lint(described(table=table))
        self.assertEqual(result.code, 0, result.log)

    def test_the_input_turns_it_off(self):
        result = self.lint(described(table="", closing=""), REQUIRE_VALIDATION="false")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("validation table off", result.summary)

    def test_a_missing_table_fails(self):
        self.assert_fails(
            described(table="- Unit tests pass.\n"),
            "the Validation section has no table; add one with the columns Check, Result and "
            "Ran on",
        )

    def test_a_table_with_other_columns_fails(self):
        self.assert_fails(
            described(table="| Test | Outcome |\n| --- | --- |\n| Unit tests | Pass |\n"),
            "the Validation table's header is not 'Check | Result | Ran on'; name its three "
            "columns so: '| Test | Outcome |'",
        )

    def test_a_table_without_a_delimiter_row_fails(self):
        self.assert_fails(
            described(table="| Check | Result | Ran on |\n| Unit tests | Pass | Head |\n"),
            "the Validation table has no delimiter row; put '| --- | --- | --- |' under its header",
        )

    def test_a_table_without_a_row_fails(self):
        self.assert_fails(
            described(table=HEADER),
            "the Validation table has no row; add one for each test file and check you ran",
        )

    def test_a_row_without_three_cells_fails(self):
        table = HEADER + "| a | b | Pass | Head |\n"
        self.assert_fails(
            described(table=table),
            "a Validation row has 4 cells, not 3; give it a Check, Result and Ran on, and write a "
            "'|' inside a cell as '\\|': '| a | b | Pass | Head |'",
        )

    def test_an_empty_cell_fails(self):
        table = HEADER + "| Unit tests | | Head |\n"
        self.assert_fails(
            described(table=table),
            "a Validation row leaves Result empty; fill in every cell: '| Unit tests | | Head |'",
        )
        self.assert_fails(
            described(table=HEADER + "| | | Head |\n"),
            "a Validation row leaves Check and Result empty; fill in every cell: '| | | Head |'",
        )

    def test_a_result_with_another_word_fails(self):
        table = HEADER + "| Unit tests | Passed | Head |\n"
        self.assert_fails(
            described(table=table),
            "a Validation row's Result does not start with Pass, Fail, Fixed, Pending, Skipped or "
            "Not run, with any detail after ': ': '| Unit tests | Passed | Head |'",
        )

    def test_a_skip_without_a_reason_fails(self):
        table = HEADER + "| Dry run | Not run | Head |\n"
        self.assert_fails(
            described(table=table),
            "a Validation row says Not run with no reason; give it after ': ': "
            "'| Dry run | Not run | Head |'",
        )
        table = HEADER + "| Dry run | Skipped: | Head |\n"
        self.assert_fails(
            described(table=table),
            "a Validation row says Skipped with no reason; give it after ': ': "
            "'| Dry run | Skipped: | Head |'",
        )

    def test_a_ran_on_that_is_no_commit_fails(self):
        table = HEADER + "| Unit tests | Pass | latest |\n"
        self.assert_fails(
            described(table=table),
            "a Validation row's Ran on is neither a commit ID nor 'Head'; name the commit it ran "
            "on: '| Unit tests | Pass | latest |'",
        )

    def test_not_breaking_as_a_list_item_fails(self):
        self.assert_fails(
            described(closing="- **Not breaking:** it adds an input.\nNot verified: nothing."),
            "'Not breaking:' is a list item in Validation; write it as a plain line, the only kind "
            "the breaking-change check reads: '- **Not breaking:** it adds an input.'",
        )

    def test_a_rule_under_the_closing_line_is_left_out(self):
        for rule in ("---", "***", "_ _ _"):
            result = self.lint(described(closing=f"{CLOSING}\n\n{rule}"))
            self.assertEqual(result.code, 0, result.log)

    def test_a_rule_right_under_the_closing_line_makes_it_a_heading(self):
        # With no blank line above it, '---' underlines the paragraph, which GitHub renders as a
        # heading that ends the section.
        self.assert_fails(
            described(closing=f"{CLOSING}\n---"),
            "the Validation section does not end with a plain 'Not verified:' line; end it with "
            "one naming what nobody checked, or 'Not verified: nothing.': "
            "'1. Run the dry run and read what it prints.'",
        )

    def test_a_section_that_does_not_end_with_not_verified_fails(self):
        self.assert_fails(
            described(closing="- Not verified: a real release."),
            "the Validation section does not end with a plain 'Not verified:' line; end it with "
            "one naming what nobody checked, or 'Not verified: nothing.': "
            "'- Not verified: a real release.'",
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

    def setUp(self):
        self.script, _ = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )

    def errors(self, title="feat(checks): ✅ try a spike", body="Why.", message=WITH_BODY):
        """The problems the check finds, as the log's errors name them."""
        routes = [route(r"/pulls/7/commits", listed((TOPIC, message)))]
        env = {**LINT, "COMMITS": "1", "TITLE": title, "BODY": body}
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

    def test_a_wrapped_footer_is_named_as_wrapped(self):
        # It was taken for no footer: named as missing beside a '!', and passed with no '!'.
        footers = f"BREAKING CHANGE: the foo input is\n  renamed to bar\n{TRAILERS}"
        wrapped = (
            "Commit eeeeeeeeeeee: has a line among its footers that is not 'Key: value'; each "
            "footer and trailer must be one line: 'renamed to bar'"
        )
        message = f"feat(checks)!: ✅ try a spike\n\nTo see if it holds.\n\n{footers}"
        self.assertEqual(self.errors(message=message), [wrapped])
        message = f"feat(checks): ✅ try a spike\n\nTo see if it holds.\n\n{footers}"
        self.assertEqual(
            self.errors(message=message),
            [
                wrapped,
                "Commit eeeeeeeeeeee: has a 'BREAKING CHANGE:' footer but no '!' before the colon",
            ],
        )
        # Footers are no body, so a commit that holds only those has none.
        message = f"feat(checks)!: ✅ try a spike\n\n{footers}"
        self.assertEqual(
            self.errors(message=message), [wrapped, "Commit eeeeeeeeeeee: has no body saying why"]
        )


if __name__ == "__main__":
    unittest.main()
