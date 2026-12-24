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
# One line per check: its result, where it ran and the check. Lines indented under an item, such
# as a folded block, belong to it and are not read.
GOOD_LIST = (
    "- Fixed on `6e4e840`: `tests/test_release_version.py`, 3 new tests\n"
    "- Pass on `6e4e840`, `019f148`: unit tests, 819 tests\n"
    "  <details><summary>Which tests</summary>\n\n"
    "  - a nested line, which is no item\n\n"
    "  </details>\n"
    "* Pass on Head: Conventional commits and Sign-off\n"
    "- Pending: Prose lint, the checks list shows the result\n"
    "- Not run: the dry run, it needs a live token\n"
)
CLOSING = "Not breaking: the new input is optional.\nNot verified: a real release."
NO_LIST = (
    "the Validation section has no list; add a line for each test file and check you ran, such "
    "as '- Pass on `1a2b3c4`: unit tests' or '- Pending on Head: Prose lint'"
)


def table_problem(row):
    """The problem for a table in Validation whose first row is ROW."""
    return (
        "the Validation section holds a table; write each of its rows as a line of the list, such "
        "as '- Pass on `1a2b3c4`: unit tests' or '- Pending on Head: Prose lint': "
        f"'{row}'"
    )


def no_item(line):
    """The problem for LINE, a list item in Validation that does not take the list's form."""
    return (
        "a Validation item does not read '- <result> on <commits>: <check>'; start it with Pass, "
        "Fail, Fixed, Pending, Skipped or Not run, then ' on ' and each commit ID in backticks, "
        f"comma-separated, or 'on Head', then ': ' and the check: '{line}'"
    )


def described(evidence=GOOD_LIST, closing=CLOSING, heading="## ✅ Validation", comment=""):
    """A description whose Validation section holds the verdict, EVIDENCE, steps and CLOSING,
    between a Summary and a Risk & Rollback, which the check leaves alone."""
    return (
        "## 📝 Summary\n\nWhy.\n\n"
        f"{heading}\n\n{comment}The new tests fail on `Development` and pass here.\n\n"
        f"{evidence}\n1. Run the dry run and read what it prints.\n\n{closing}\n\n"
        "## 💥 Risk & Rollback\n\n- It reaches this repository on merge.\n"
    )


class Described(unittest.TestCase):
    """Runs the Conventional commits step on a description."""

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


@needs_yq
class Validation(Described):
    """The description's Validation section, laid out as Pull Requests & Code Reviews sets it: a
    list of one line per check, giving its result, where it ran and the check, and a closing
    'Not verified:' line."""

    def test_a_section_laid_out_as_set_passes(self):
        result = self.lint(described())
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("- **Description:** passes\n", result.summary)
        self.assertIn("validation list checked where the section is present", result.summary)
        self.assertNotIn("::warning", result.log)

    def test_a_description_without_validation_is_not_checked(self):
        result = self.lint("Why.\n\n## Testing\n\n- It works.\n")
        self.assertEqual(result.code, 0, result.log)

    def test_the_heading_needs_no_emoji(self):
        result = self.lint(described(heading="## Validation"))
        self.assertEqual(result.code, 0, result.log)
        self.assert_fails(described(evidence="", heading="### validation"), NO_LIST)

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
                    described(evidence="- Unit tests pass.\n", heading=heading),
                    no_item("- Unit tests pass."),
                )
        # An underline of '=' makes a level 1 heading.
        self.assert_fails(
            "Why.\n\nValidation\n==========\n\n- Unit tests pass.\n\nNot verified: nothing.\n",
            no_item("- Unit tests pass."),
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
                result = self.lint(described(evidence="- Unit tests pass.\n", heading=heading))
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
            fenced + described(evidence="- Unit tests pass.\n"), no_item("- Unit tests pass.")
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
            "Why `<!--` matters.\n\n" + described(evidence="- Unit tests pass.\n"),
            no_item("- Unit tests pass."),
        )

    def test_an_opener_inside_a_line_closed_later_in_its_paragraph_is_a_comment(self):
        # The comment runs on to the next line, so the closing line shows without it.
        result = self.lint(described(closing=f"{CLOSING} <!-- a note\nthat runs on -->"))
        self.assertEqual(result.code, 0, result.log)

    def test_an_opener_inside_a_line_closed_after_a_blank_line_is_text(self):
        # A blank line ends its paragraph, so the '-->' under it closes nothing.
        comment = "<!-- a note -->\n\n"
        self.assert_fails(
            "Why `<!--` matters.\n\n" + described(evidence="- Unit tests pass.\n", comment=comment),
            no_item("- Unit tests pass."),
        )

    def test_the_template_s_empty_skeleton_fails_until_filled_in(self):
        template = TEMPLATE.read_text(encoding="utf-8")
        result = self.lint(template)
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            self.errors(result),
            [
                "a Validation item names no check after ': '; name it, with any detail after "
                "it: '- Pass on Head:'",
                "the Validation section does not end with a plain 'Not verified:' line; end it "
                "with one naming what nobody checked, or 'Not verified: nothing.': "
                "'Not verified:'",
            ],
        )
        filled = template.replace(
            "- Pass on Head:\n\nNot verified:\n",
            "- Pass on `1a2b3c4`: unit tests, 12 tests\n\nNot verified: nothing.\n",
        )
        self.assertNotEqual(filled, template)
        result = self.lint(filled)
        self.assertEqual(result.code, 0, result.log)
        self.assertNotIn("::warning", result.log)

    def test_the_input_turns_it_off(self):
        result = self.lint(described(evidence="", closing=""), REQUIRE_VALIDATION="false")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("validation list off", result.summary)

    def test_a_commit_id_may_be_as_long_as_sha_256_makes_it(self):
        # A repository made with --object-format=sha256 has IDs of 64 characters.
        for ran_on in (f"`{'a1' * 32}`", f"`6e4e840`, `{'b2' * 32}`"):
            with self.subTest(ran_on=ran_on):
                result = self.lint(described(evidence=f"- Pass on {ran_on}: unit tests\n"))
                self.assertEqual(result.code, 0, result.log)

    def test_an_item_or_a_table_may_be_indented_by_one_space(self):
        # An indent of two or more puts a line under the item above it; one space does not.
        self.assert_fails(
            described(evidence=" - Unit tests pass.\n"), no_item("- Unit tests pass.")
        )
        self.assert_fails(
            described(evidence=GOOD_LIST + "\n | Tag | Bump |\n | --- | --- |\n"),
            table_problem("| Tag | Bump |"),
        )

    def test_a_section_with_no_item_fails(self):
        self.assert_fails(described(evidence=""), NO_LIST)
        self.assert_fails(described(evidence="Unit tests pass on `6e4e840`.\n"), NO_LIST)

    def test_an_item_in_another_form_fails(self):
        # The result word as written, the commits in backticks, a colon before the check, and
        # '- ' or '* ' to open it.
        for line in (
            "- Unit tests pass.",
            "- pass on Head: unit tests",
            "- Passed on `6e4e840`: unit tests",
            "- Pass on 6e4e840: unit tests",
            "- Pass on `6E4E840`: unit tests",
            "- Pass on `6e4e840` `019f148`: unit tests",
            "- Pass on head: unit tests",
            "- Pass - unit tests",
            "+ Pass on Head: unit tests",
            "- **Pass** on Head: unit tests",
        ):
            with self.subTest(line=line):
                self.assert_fails(described(evidence=line + "\n"), no_item(line))

    def test_an_item_wrong_only_in_its_spacing_is_told_so(self):
        # The error quotes the line with its spaces collapsed, which is then the form it asks for.
        spacing = "; its spacing is wrong: use single plain spaces, and none before the dash"
        for line in (
            " - Pass on Head: unit tests",
            "-  Pass on Head: unit tests",
            "-\tPass on Head: unit tests",
            "- Pass  on Head: unit tests",
            "- Pass\u00a0on Head: unit tests",
        ):
            with self.subTest(line=line):
                self.assert_fails(
                    described(evidence=line + "\n"),
                    no_item("- Pass on Head: unit tests") + spacing,
                )

    def test_each_item_is_read(self):
        evidence = "- Pass on Head: unit tests\n- Unit tests pass.\n- Passed on Head: lint\n"
        result = self.lint(described(evidence=evidence))
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            self.errors(result),
            [no_item("- Unit tests pass."), no_item("- Passed on Head: lint")],
        )

    def test_pass_fail_and_fixed_name_where_they_ran(self):
        for word in ("Pass", "Fail", "Fixed"):
            with self.subTest(word=word):
                self.assert_fails(
                    described(evidence=f"- {word}: unit tests\n"),
                    f"a Validation item says {word} but not where it ran; write '{word} on "
                    f"`<commit>`:' or '{word} on Head:': '- {word}: unit tests'",
                )

    def test_pending_may_name_where_it_runs_or_not(self):
        for line in ("- Pending: Prose lint", "- Pending on Head: Prose lint"):
            with self.subTest(line=line):
                result = self.lint(described(evidence=line + "\n"))
                self.assertEqual(result.code, 0, result.log)
        result = self.lint(described(evidence="- Pending on `6e4e840`: Prose lint\n"))
        self.assertEqual(result.code, 0, result.log)

    def test_a_check_that_did_not_run_names_no_commit(self):
        for word in ("Skipped", "Not run"):
            line = f"- {word} on Head: the dry run, it needs a live token"
            with self.subTest(word=word):
                self.assert_fails(
                    described(evidence=line + "\n"),
                    f"a Validation item says {word} and names where it ran; a check that did not "
                    f"run names no commit, so write '- {word}: <check>, <reason>': '{line}'",
                )

    def test_an_item_with_nothing_after_its_colon_fails(self):
        # Spaces after the colon name no check either, a no-break space included.
        for evidence in (f"- Pass on Head:{spaces}\n" for spaces in ("", " ", "  ", " \u00a0")):
            with self.subTest(evidence=evidence):
                self.assert_fails(
                    described(evidence=evidence),
                    "a Validation item names no check after ': '; name it, with any detail after "
                    "it: '- Pass on Head:'",
                )
        result = self.lint(described(evidence="- Pass on Head:  unit tests\n"))
        self.assertEqual(result.code, 0, result.log)
        for word in ("Skipped", "Not run"):
            with self.subTest(word=word):
                self.assert_fails(
                    described(evidence=f"- {word}:  \n"),
                    f"a Validation item says {word} with no check or reason; give both after "
                    f"': ', such as '- {word}: Prose lint, it needs a live token': '- {word}:'",
                )

    def test_lines_under_an_item_and_numbered_steps_are_not_read(self):
        # A continuation line, a folded block, a nested list and a fence belong to the item above
        # them, and a numbered step is no item.
        evidence = (
            "- Fixed on `6e4e840`: the line tests, 18 of 21 fail on the previous commit's\n"
            "  workflow\n"
            "  <details><summary>Which 18 fail, and why 3 pass</summary>\n\n"
            "  - test_a fails: it reads no line\n"
            "    - nested deeper\n\n"
            "  ```text\n- not an item\n  ```\n\n"
            "  </details>\n\n"
            "1. Open the run and read its summary.\n"
            "2. - a step's own list\n"
        )
        result = self.lint(described(evidence=evidence))
        self.assertEqual(result.code, 0, result.log)

    def test_a_table_in_an_item_s_detail_is_not_read(self):
        evidence = (
            "- Pass on `6e4e840`: the dry run, 2 of 2 releases\n"
            "  <details><summary>What each printed</summary>\n\n"
            "  | Tag | Bump |\n  | --- | --- |\n  | v1.2.0 | minor |\n\n"
            "  </details>\n"
        )
        result = self.lint(described(evidence=evidence))
        self.assertEqual(result.code, 0, result.log)
        self.assertNotIn("::warning", result.log)

    def test_a_table_fails(self):
        # The layout the list replaced, and a table of any other columns.
        for header in ("| Check | Result | Ran on |", "| Test | Outcome |"):
            table = f"{header}\n| --- | --- |\n| Unit tests | Pass |\n"
            with self.subTest(header=header):
                self.assert_fails(described(evidence=table), table_problem(header))

    def test_a_table_beside_a_list_fails(self):
        self.assert_fails(
            described(evidence=GOOD_LIST + "\n| Tag | Bump |\n| --- | --- |\n| v1.2.0 | minor |\n"),
            table_problem("| Tag | Bump |"),
        )

    def test_items_beside_a_table_are_read(self):
        body = described(evidence="| Tag |\n| --- |\n\n- Unit tests pass.\n")
        result = self.lint(body)
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            self.errors(result), [table_problem("| Tag |"), no_item("- Unit tests pass.")]
        )

    def test_not_breaking_as_a_list_item_fails(self):
        self.assert_fails(
            described(closing="- **Not breaking:** it adds an input.\nNot verified: nothing."),
            "'Not breaking:' is a list item in Validation; write it as a plain line, the only kind "
            "the breaking-change check reads: '- **Not breaking:** it adds an input.'",
        )

    def test_a_rule_under_the_closing_line_is_left_out(self):
        for rule in ("---", "***", "_ _ _", "* * *"):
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
            ["Commit eeeeeeeeeeee: the 'BREAKING CHANGE:' footer is not the first footer"],
        )

    def test_a_footer_outside_the_last_paragraph_is_told_where_to_go(self):
        # git commit --amend --signoff leaves a blank line below a 'BREAKING CHANGE:' footer, so
        # adding a missing sign-off took the footer out of the last paragraph.
        title = "feat(checks)!: ✅ try a spike\n\nTo see if it holds."
        footer = "BREAKING CHANGE: the foo input is renamed to bar"
        misplaced = [
            "Commit eeeeeeeeeeee: the 'BREAKING CHANGE:' footer is not in the last paragraph; put "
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
                    "Commit eeeeeeeeeeee: marks a breaking change with '!' but has no 'BREAKING "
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
                "Commit eeeeeeeeeeee: has a 'BREAKING CHANGE:' footer but no '!' before the colon",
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
            "Commit eeeeeeeeeeee: has a line among its footers that is not 'Key: value'; each "
            "footer and trailer must be one line: 'renamed to bar'"
        )
        message = f"feat(checks)!: ✅ try a spike\n\nTo see if it holds.\n\n{footers}"
        self.assertEqual(self.errors(**self.MARKED, message=message), [wrapped])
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
            self.errors(**self.MARKED, message=message),
            [wrapped, "Commit eeeeeeeeeeee: has no body saying why"],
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
                "Commit eeeeeeeeeeee: marks a breaking change that the pull request's title, all "
                "the squash merge keeps, does not; add '!' and a 'BREAKING CHANGE:' footer there, "
                "or drop this mark if nothing breaks"
            ],
        )
        self.assertEqual(self.errors(**self.MARKED, message=message), [])


if __name__ == "__main__":
    unittest.main()
