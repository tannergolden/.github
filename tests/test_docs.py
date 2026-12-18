"""Docs: each block in docs/ that doc_blocks.py writes matches the workflow file it comes from, so a
page never shows an input, a permission or a caller the files no longer hold, and every universal
workflow has a page."""

import difflib
import re
import unittest
from unittest import mock

import doc_blocks
from fake_api import needs_yq

PAGE = doc_blocks.DOCS / "distribution" / "Example.md"


def render(kind, text, name="example.yml"):
    """A block rendered from a workflow file's text, as the page above would show it."""
    return doc_blocks.render(name, kind, PAGE, text, doc_blocks.parse(text)).strip("\n")


def cells(row):
    """A table row's cells, without their padding."""
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", row.strip())[1:-1]]


def reusable(inputs="", jobs="  check:\n    name: Check\n    permissions: {}\n"):
    """A reusable workflow's text, with the inputs and jobs given."""
    block = f"    inputs:\n{inputs}" if inputs else ""
    return f"on:\n  workflow_call:\n{block}permissions: {{}}\njobs:\n{jobs}"


def string_input(name, description, default=None):
    """An optional string input's lines; a default given as a list is written one item a line."""
    lines = f"      {name}:\n        description: {description}\n        type: string\n"
    if isinstance(default, list):
        return lines + "        default: |-\n" + "".join(f"          {item}\n" for item in default)
    if default is not None:
        return lines + f"        default: {default}\n"
    return lines


@needs_yq
class Pages(unittest.TestCase):
    """The blocks in docs/ against the files in .github/workflows."""

    def test_each_block_matches_the_workflow_file_it_comes_from(self):
        checked = 0
        for page in doc_blocks.pages():
            text = page.read_text("utf-8")
            for match in doc_blocks.blocks(text):
                checked += 1
                where = (
                    f"{page.relative_to(doc_blocks.ROOT)}, {match['kind']} from {match['source']}"
                )
                with self.subTest(where):
                    expected = doc_blocks.render(match["source"], match["kind"], page)
                    diff = "".join(
                        difflib.unified_diff(
                            match["body"].splitlines(keepends=True),
                            expected.splitlines(keepends=True),
                            "on the page",
                            "from the workflow file",
                        )
                    )
                    if diff:
                        self.fail(
                            f"{where}: the block no longer matches. Run python3 "
                            f"tests/doc_blocks.py to write it again, and review the difference:"
                            f"\n{diff}"
                        )
        self.assertGreater(checked, 0, "docs/ holds no generated blocks, so nothing was checked")

    def test_every_caller_has_a_block_in_the_callers_reference(self):
        text = (doc_blocks.DOCS / "references" / "Callers.md").read_text("utf-8")
        shown = {match["source"] for match in doc_blocks.blocks(text) if match["kind"] == "caller"}
        self.assertEqual(shown, set(doc_blocks.callers()))

    def test_every_universal_workflow_has_a_page(self):
        found = doc_blocks.universal()
        self.assertIn("release.yml", found, "found no universal workflows to check")
        for name in found:
            with self.subTest(name):
                self.assertIsNotNone(
                    doc_blocks.documented(name),
                    f"{name} has no page: add one to docs/ named after its name:, as Content "
                    f"Checks is docs/distribution/Content-Checks.md",
                )


@needs_yq
class Inputs(unittest.TestCase):
    def test_a_required_input_shows_required_in_place_of_a_default(self):
        text = reusable(
            "      license:\n        description: The license.\n"
            "        type: string\n        required: true\n"
        )
        row = render("inputs", text).splitlines()[2]
        self.assertEqual(cells(row), ["`license`", "string", "Required", "The license."])

    def test_an_input_without_a_default_shows_the_default_github_gives(self):
        text = reusable(
            string_input("name", "A name.")
            + "      strict:\n        description: Be strict.\n        type: boolean\n"
        )
        rows = [cells(row) for row in render("inputs", text).splitlines()[2:]]
        self.assertEqual(rows[0], ["`name`", "string", "Empty", "A name."])
        self.assertEqual(rows[1], ["`strict`", "boolean", "`false`", "Be strict."])

    def test_a_short_list_shows_each_line_and_a_long_one_points_to_the_file(self):
        # A newline list shows one entry a line, so it never reads as a comma-separated one.
        many = [f"item-{n}" for n in range(doc_blocks.LONGEST_LIST + 1)]
        text = reusable(
            string_input("short", "Few.", ["item-0", "item-1"])
            + string_input("long", "Many.", many)
            + string_input("commas", "Comma-separated.", "'item-0, item-1'")
        )
        rows = [cells(row) for row in render("inputs", text).splitlines()[2:]]
        self.assertEqual(rows[0][2], "`item-0`<br />`item-1`")
        self.assertEqual(
            rows[1][2], "The list in [`example.yml`](../../.github/workflows/example.yml)"
        )
        self.assertEqual(rows[2][2], "`item-0, item-1`")

    def test_a_character_outside_ascii_shows_as_its_code_point(self):
        block = render("inputs", reusable(string_input("forbidden", "Characters.", "\u2014")))
        self.assertEqual(cells(block.splitlines()[2])[2], "`U+2014`")
        self.assertNotIn("\u2014", block)

    def test_a_pipe_in_a_description_is_escaped_so_the_row_keeps_its_cells(self):
        block = render("inputs", reusable(string_input("mode", "One of a | b.")))
        self.assertEqual(cells(block.splitlines()[2])[3], "One of a \\| b.")

    def test_a_description_escapes_what_markdown_would_read_as_markup(self):
        description = "Reads _typos.toml, src/** and '<type>/', not snake_case."
        block = render("inputs", reusable(string_input("paths", description)))
        self.assertEqual(
            cells(block.splitlines()[2])[3],
            "Reads \\_typos.toml, src/\\*\\* and '\\<type>/', not snake_case.",
        )

    def test_an_address_in_a_description_becomes_a_link_rather_than_a_bare_one(self):
        description = "Signs off as support@github.com, or see https://example.com/a_b."
        block = render("inputs", reusable(string_input("bots", description)))
        self.assertEqual(
            cells(block.splitlines()[2])[3],
            "Signs off as <support@github.com>, or see <https://example.com/a_b>.",
        )


@needs_yq
class CallingJob(unittest.TestCase):
    def test_it_grants_the_highest_level_any_job_asks_with_their_reasons(self):
        jobs = (
            "  one:\n    permissions:\n      contents: read # check out the repository\n"
            "      issues: read # read the issues\n"
            "  two:\n    permissions:\n      issues: write # label the issues\n"
        )
        block = render("calling-job", reusable(jobs=jobs))
        self.assertIn("      contents: read # check out the repository\n", block)
        self.assertIn("      issues: write # label the issues\n", block)

    def test_it_calls_the_workflow_at_a_release_tag(self):
        line = "    uses: tannergolden/.github/.github/workflows/example.yml@<version>\n"
        self.assertIn(line, render("calling-job", reusable()))

    def test_a_required_input_is_passed_as_a_placeholder(self):
        text = reusable(
            "      license:\n        description: The license.\n"
            "        type: string\n        required: true\n"
        )
        self.assertIn("    with:\n      license: <license>\n", render("calling-job", text))

    def test_a_permission_written_inline_fails_rather_than_lose_its_reason(self):
        jobs = "  one:\n    permissions: { contents: read }\n"
        with self.assertRaisesRegex(ValueError, "one to a line"):
            render("calling-job", reusable(jobs=jobs))


@needs_yq
class Caller(unittest.TestCase):
    def test_a_list_passed_shows_below_its_input_one_entry_a_line(self):
        text = (
            "on: push\npermissions: {}\njobs:\n  release:\n"
            "    uses: ./.github/workflows/release.yml\n    with:\n      release-branch: Release\n"
            "      shipped-paths: |-\n        src/**\n        lib/**\n"
        )
        row = cells(render("caller", text, ".github-example.yml").splitlines()[-1])
        self.assertEqual(
            row[3], "`release-branch`: `Release`<br />`shipped-paths`:<br />`src/**`<br />`lib/**`"
        )


@needs_yq
class ClosedPullRequestGuard(unittest.TestCase):
    """A 🔀 Pull Request job that gates the merge skips a closed pull request. Its workflow's page
    says so below the calling job, which leaves the guard out, since 📤 Push and ⏰ Schedule call
    some of the same workflows with the same job; and the caller's block notes it."""

    GATES = ("baseline-checks", "dependency-review", "pull-request-checks", "content-checks")

    def test_each_gate_s_page_says_to_guard_its_calling_job_in_the_pull_request_caller(self):
        for gate in self.GATES:
            name = f"{gate}.yml"
            _, page = doc_blocks.documented(name)
            block = doc_blocks.render(name, "calling-job", page).strip("\n")
            job, _, line = block.partition("```\n\n")
            with self.subTest(gate):
                self.assertNotIn("if:", job)
                self.assertTrue(
                    line.startswith(f"In 🔀 Pull Request, add `if: {doc_blocks.OPEN_ONLY}`"),
                    f"no line on the guard below the calling job: {line!r}",
                )

    def test_the_pull_request_caller_s_block_notes_each_gate_skips_a_closed_pull_request(self):
        page = doc_blocks.DOCS / "references" / "Callers.md"
        block = doc_blocks.render(".github-pull-request.yml", "caller", page)
        gates = "`baseline-checks`, `dependency-review`, `pull-request-checks` and `content-checks`"
        self.assertIn(f"- {gates} skip on a closed pull request.", block)

    def test_a_pull_request_job_guarded_another_way_fails_rather_than_be_explained_wrongly(self):
        real = doc_blocks.workflow

        def guarded_another_way(name):
            text, doc = real(name)
            if name != doc_blocks.PULL_REQUEST_CALLER:
                return text, doc
            job = {**doc["jobs"]["baseline-checks"], "if": "github.event.action != 'labeled'"}
            return text, {**doc, "jobs": {**doc["jobs"], "baseline-checks": job}}

        _, page = doc_blocks.documented("baseline-checks.yml")
        with mock.patch.object(doc_blocks, "workflow", guarded_another_way):
            with self.assertRaisesRegex(ValueError, "runs it with"):
                doc_blocks.render("baseline-checks.yml", "calling-job", page)


class Markers(unittest.TestCase):
    def test_a_start_marker_without_an_end_marker_fails(self):
        text = "<!-- generated by tests/doc_blocks.py from example.yml: inputs -->\n\nOld text.\n"
        with self.assertRaisesRegex(ValueError, "no end marker"):
            doc_blocks.blocks(text)

    def test_an_unknown_kind_fails_and_names_the_kinds(self):
        with self.assertRaisesRegex(ValueError, "inputs, outputs"):
            doc_blocks.render("example.yml", "tables", PAGE, reusable(), {})


if __name__ == "__main__":
    unittest.main()
