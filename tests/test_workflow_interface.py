"""workflow-interface.py: which changes to a reusable workflow could break a caller, and how a pull
request's title and description say whether one does."""

import importlib.util
import time
import unittest
from pathlib import Path

from fake_gh import needs_yq, step

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "workflow-interface.py"
spec = importlib.util.spec_from_file_location("workflow_interface", SCRIPT)
wi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wi)


def workflow(inputs=None, outputs=None, secrets=None, permissions=None, jobs=None, on=None):
    """A reusable workflow as parsed data."""
    call = {"inputs": inputs or {}, "outputs": outputs or {}, "secrets": secrets or {}}
    return {
        "on": on if on is not None else {"workflow_call": call},
        "permissions": {},
        "jobs": jobs or {"check": {"name": "Check", "permissions": permissions or {}}},
    }


def compare(old, new):
    """What compare() finds, in words: the changes that break a caller, and those to judge."""
    found = wi.compare(wi.interface(old), wi.interface(new))
    return tuple([words for _, words in kind] for kind in found)


def breaking(old, new):
    return compare(old, new)[0]


class Interface(unittest.TestCase):
    def test_only_a_workflow_with_workflow_call_has_one(self):
        self.assertIsNone(wi.interface(workflow(on={"push": None})))
        self.assertIsNone(wi.interface(None))
        self.assertIsNotNone(wi.interface(workflow(on=["push", "workflow_call"])))
        self.assertIsNotNone(wi.interface(workflow(on="workflow_call")))

    def test_permissions_are_the_most_any_job_asks_for(self):
        a = {"permissions": {"contents": "read", "issues": "write"}}
        b = {"permissions": {"contents": "write"}}
        # In both orders, so the most any job asks for wins, not the last job's level.
        for jobs in ({"a": a, "b": b, "c": {}}, {"b": b, "a": a, "c": {}}):
            with self.subTest(order=list(jobs)):
                doc = workflow(jobs=jobs)
                doc["permissions"] = {"actions": "read"}
                self.assertEqual(
                    wi.interface(doc)["permissions"], {"contents": 2, "issues": 2, "actions": 1}
                )
        self.assertEqual(
            wi.interface(workflow(jobs={"a": {"permissions": "read-all"}}))["permissions"],
            {"*": 1},
        )

    def test_a_job_is_named_by_its_name_or_else_its_id(self):
        doc = workflow(jobs={"size": {"name": "Size label"}, "test": {}})
        self.assertEqual(set(wi.interface(doc)["checks"]), {"Size label", "test"})
        self.assertEqual(wi.interface(doc)["jobs"], {"size", "test"})


class Breaking(unittest.TestCase):
    def test_removing_or_tightening_an_input_breaks(self):
        old = workflow(inputs={"a": {"type": "string"}, "b": {"type": "string"}})
        new = workflow(inputs={"a": {"type": "boolean", "required": True}})
        self.assertEqual(
            breaking(old, new),
            [
                "input 'a' is now required",
                "input 'a' changed type from string to boolean",
                "input 'b' is removed or renamed",
            ],
        )

    def test_a_new_input_breaks_only_when_required(self):
        old = workflow()
        self.assertEqual(breaking(old, workflow(inputs={"a": {"type": "string"}})), [])
        self.assertEqual(
            breaking(old, workflow(inputs={"a": {"type": "string", "required": True}})),
            ["input 'a' is new and required"],
        )

    def test_a_changed_default_is_pointed_out_not_failed(self):
        old = workflow(inputs={"a": {"type": "number", "default": 10}})
        new = workflow(inputs={"a": {"type": "number", "default": 20}})
        found, notes = compare(old, new)
        self.assertEqual(found, [])
        self.assertIn("input 'a' changed its default from 10 to 20", notes[0])
        # An input's first default changes what a caller that leaves it out gets, too.
        bare = workflow(inputs={"a": {"type": "number"}})
        found, notes = compare(bare, new)
        self.assertEqual(found, [])
        self.assertIn("input 'a' changed its default from None to 20", notes[0])

    def test_a_default_of_many_lines_is_pointed_out_by_the_lines_that_changed(self):
        # A list can run to 70 lines, and the whole of both defaults would fill the warning.
        lines = [f"phrase {n}" for n in range(70)]
        old = workflow(inputs={"a": {"type": "string", "default": "\n".join(lines) + "\n"}})
        edited = [*lines[:3], "new phrase", *lines[4:], "last phrase"]
        new = workflow(inputs={"a": {"type": "string", "default": "\n".join(edited) + "\n"}})
        found, notes = compare(old, new)
        self.assertEqual(found, [])
        self.assertEqual(
            notes,
            [
                "input 'a' changed its default, adding the lines 'new phrase' and 'last phrase', "
                "and removing the line 'phrase 3': breaking if a caller that relied on it now "
                "fails, unless a check only finds more, which is minor"
            ],
        )
        # A list that only grew by a line, which a check that finds more is.
        new = workflow(inputs={"a": {"type": "string", "default": "\n".join([*lines, "b"]) + "\n"}})
        self.assertEqual(
            compare(old, new)[1],
            [
                "input 'a' changed its default, adding the line 'b': breaking if a caller that "
                "relied on it now fails, unless a check only finds more, which is minor"
            ],
        )
        # Only the last line break gone: no line is added or removed.
        new = workflow(inputs={"a": {"type": "string", "default": "\n".join(lines)}})
        self.assertEqual(
            compare(old, new)[1],
            [
                "input 'a' changed only the line breaks of its default: breaking if a caller "
                "that relied on it now fails, unless a check only finds more, which is minor"
            ],
        )

    def test_removing_an_output_breaks_and_adding_one_does_not(self):
        old = workflow(outputs={"a": {}, "b": {}})
        self.assertEqual(
            breaking(old, workflow(outputs={"a": {}})), ["output 'b' is removed or renamed"]
        )
        self.assertEqual(breaking(old, workflow(outputs={"a": {}, "b": {}, "c": {}})), [])

    def test_secrets_break_like_inputs(self):
        old = workflow(secrets={"token": {}, "key": {"required": False}})
        new = workflow(secrets={"key": {"required": True}, "new": {"required": True}})
        self.assertEqual(
            breaking(old, new),
            [
                "secret 'token' is removed or renamed",
                "secret 'key' is now required",
                "secret 'new' is new and required",
            ],
        )

    def test_asking_the_caller_for_more_breaks_and_for_less_does_not(self):
        old = workflow(permissions={"contents": "read", "issues": "write"})
        self.assertEqual(
            breaking(old, workflow(permissions={"contents": "write"})),
            ["the calling job must now grant contents: write, not read"],
        )
        self.assertEqual(
            breaking(old, workflow(permissions={"contents": "read", "actions": "read"})),
            ["the calling job must now grant actions: read, not none"],
        )
        self.assertEqual(breaking(old, workflow(permissions={"contents": "read"})), [])

    def test_a_wider_block_at_the_top_breaks_though_each_job_sets_its_own(self):
        # GitHub checks the called file's own block against the calling job, whatever its jobs set.
        old = workflow(permissions={"contents": "read"})
        for block, asked in (({"issues": "read"}, "issues: read"), ("write-all", "*: write")):
            with self.subTest(block=block):
                new = {**old, "permissions": block}
                self.assertEqual(
                    breaking(old, new), [f"the calling job must now grant {asked}, not none"]
                )
                self.assertEqual(breaking(new, old), [])

    def test_narrowing_read_all_to_named_scopes_asks_for_no_more(self):
        old = workflow(permissions="read-all")
        self.assertEqual(breaking(old, workflow(permissions={"contents": "read"})), [])
        self.assertEqual(
            breaking(old, workflow(permissions={"contents": "write"})),
            ["the calling job must now grant contents: write, not read"],
        )
        self.assertEqual(
            breaking(workflow(permissions={"contents": "read"}), workflow(permissions="read-all")),
            ["the calling job must now grant *: read, not none"],
        )

    def test_renaming_a_job_renames_its_check(self):
        old = workflow(jobs={"a": {"name": "Size label"}})
        self.assertEqual(
            breaking(old, workflow(jobs={"a": {"name": "Size"}})),
            ["job 'Size label' is removed or renamed, which renames its check"],
        )
        self.assertEqual(breaking(old, workflow(jobs={"b": {"name": "Size label"}, "c": {}})), [])

    def test_a_changed_job_id_is_pointed_out_and_breaks_nothing(self):
        # The check keeps its name, but the settings workflow finds a required one by its job's ID.
        old = workflow(jobs={"commit-lint": {"name": "Commits"}, "label": {"name": "Label"}})
        new = workflow(jobs={"conventional-commits": {"name": "Commits"}, "label": {}})
        self.assertEqual(
            compare(old, new),
            (
                ["job 'Label' is removed or renamed, which renames its check"],
                [
                    "job ID 'commit-lint' is gone: breaking if anything finds the job by it, as "
                    "the settings workflow does"
                ],
            ),
        )

    def test_each_change_names_what_it_touches(self):
        # semver-label.py looks for the same thing among the changes since the last release.
        old = workflow(inputs={"a": {}, "b": {"default": 1}}, secrets={"c": {}}, outputs={"d": {}})
        new = workflow(inputs={"b": {"default": 2}}, permissions={"issues": "read"})
        found = wi.compare(wi.interface(old), wi.interface(new))
        self.assertEqual(
            [[touched for touched, _ in kind] for kind in found],
            [["input 'a'", "output 'd'", "secret 'c'", "permission issues"], ["input 'b'"]],
        )
        for text, says in (({"a": None}, "job 'a' has nothing"), ({"a": "b"}, "job 'a' is not")):
            with self.assertRaisesRegex(ValueError, says):
                wi.interface(workflow(jobs=text))

    def test_adding_or_changing_a_matrix_renames_a_job_s_checks(self):
        old = workflow(jobs={"test": {}})
        matrix = {"test": {"strategy": {"matrix": {"python": ["3.12"]}}}}
        message = ["job 'test' changed its matrix, which renames its checks"]
        self.assertEqual(breaking(old, workflow(jobs=matrix)), message)
        wider = {"test": {"strategy": {"matrix": {"python": ["3.12", "3.13"]}}}}
        self.assertEqual(breaking(workflow(jobs=matrix), workflow(jobs=wider)), message)
        self.assertEqual(breaking(workflow(jobs=matrix), workflow(jobs=matrix)), [])

    def test_losing_workflow_call_breaks(self):
        self.assertEqual(
            breaking(workflow(), workflow(on={"push": None})),
            ["it can no longer be called: its workflow_call trigger is gone"],
        )


class Declared(unittest.TestCase):
    def test_a_bang_or_a_footer_says_breaking(self):
        self.assertTrue(wi.declared("feat(x)!: ✨ a", ""))
        self.assertTrue(wi.declared("feat(x): ✨ a", "Why.\n\nBREAKING CHANGE: inputs moved"))
        self.assertFalse(wi.declared("feat(x): ✨ a!", "The BREAKING CHANGE: is not a footer"))

    def test_a_footer_in_a_comment_or_a_code_fence_says_nothing(self):
        # A reader never sees the one, and the other quotes a footer, such as an example commit's.
        footer = "BREAKING CHANGE: the v1 endpoints are gone"
        self.assertFalse(wi.declared("feat(x): ✨ a", f"Why.\n\n<!--\n{footer}\n-->"))
        self.assertFalse(wi.declared("feat(x): ✨ a", f"Why.\n\n```text\n{footer}\n```"))
        self.assertTrue(wi.declared("feat(x): ✨ a", f"```text\nx\n```\n<!-- x -->\n{footer}"))


# The two blocks of the description rule, each from its first line to its last.
RULE = {
    "# The description rule: how": "# End of the description rule.\n",
    "# The description rule's Validation sections.": (
        "# End of the description rule's Validation sections.\n"
    ),
}


def rule_block(text, first):
    """The block of TEXT that starts with the line FIRST, up to its last line."""
    start = text.index(first)
    return text[start : text.index(RULE[first], start) + len(RULE[first])]


class DescriptionRule(unittest.TestCase):
    """The rule each place that reads a pull request's description reads it by. Conventional commits
    of Pull Request Checks runs without a checkout of this repository, so its step holds a copy,
    which must match this script's word for word."""

    @needs_yq
    def test_the_workflow_holds_the_script_s_copy(self):
        script = SCRIPT.read_text(encoding="utf-8")
        run_script, _ = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )
        for first in RULE:
            with self.subTest(block=first):
                self.assertEqual(run_script.count(first), 1)
                self.assertEqual(rule_block(run_script, first), rule_block(script, first))

    def test_comments_are_taken_out_and_fences_marked(self):
        body = "a <!-- b --> c\n<!--\nd\n-->e\r\n```html\n<!-- f\n```\ng"
        self.assertEqual(
            wi.description_lines(body),
            [
                ("a  c", False),
                ("", False),
                ("e", False),
                ("```html", True),
                ("<!-- f", True),
                ("```", True),
                ("g", False),
            ],
        )
        self.assertEqual(wi.description_text(body), "a  c\n\ne\ng")

    def test_an_unclosed_comment_at_a_line_s_start_hides_the_rest_fences_included(self):
        self.assertEqual(wi.description_lines("a\n<!-- c\n```\nd"), [("a", False), ("", False)])

    def test_an_opener_inside_a_line_hides_only_up_to_a_close_in_its_paragraph(self):
        # It is inline HTML, which a later line of its paragraph may close. Past a blank line, the
        # paragraph has ended, so a '-->' there closes nothing and the '<!--' is text.
        self.assertEqual(
            wi.description_lines("a <!-- b\nc --> d\ne"),
            [("a ", False), (" d", False), ("e", False)],
        )
        self.assertEqual(
            wi.description_lines("a <!-- b\n\nc --> d"),
            [("a <!-- b", False), ("", False), ("c --> d", False)],
        )

    def test_an_opener_inside_a_line_that_nothing_closes_is_text(self):
        # GitHub shows it, so the Validation section and the footer after it are read.
        prose = "Why `<!--` matters.\n\n"
        validation = "## Validation\n\nNot breaking: no input moved"
        self.assertEqual(wi.not_breaking(prose + validation), "no input moved")
        self.assertTrue(wi.declared("feat(x): ✨ a", prose + "BREAKING CHANGE: inputs moved"))

    def test_a_body_of_unclosed_comment_openers_reads_fast(self):
        # Were each '<!--' to read ahead for its '-->', 10,000 of them would take seconds.
        for openers in ("<!--" * 10_000, "<!--\n" * 10_000, "a <!--" * 10_000, "a <!--\n" * 10_000):
            with self.subTest(openers=openers[:12]):
                start = time.monotonic()
                wi.description_lines("Why.\n\n" + openers)
                self.assertLess(time.monotonic() - start, 1)

    def test_a_heading_of_long_emoji_runs_reads_fast(self):
        # A pattern that repeats a group of emoji could backtrack for long on such a heading.
        for text in (":Z:" * 30_000, ":Z: " * 30_000 + "x", "✅ " * 30_000 + "Validation"):
            with self.subTest(text=text[:12]):
                start = time.monotonic()
                wi.names_validation(text)
                self.assertLess(time.monotonic() - start, 1)
        self.assertTrue(wi.names_validation(":Z: " * 30_000 + "validation :"))
        self.assertFalse(wi.names_validation(":Z:" * 30_000 + "Validation"))

    def test_a_closing_fence_may_end_in_spaces_or_tabs(self):
        self.assertEqual(
            wi.description_lines("```\ncode\n```  \t\nafter"),
            [("```", True), ("code", True), ("```  \t", True), ("after", False)],
        )

    def test_backticks_with_a_backtick_after_them_open_no_fence(self):
        # A backtick fence's info string holds no backtick, but a tilde fence's may.
        self.assertEqual(
            wi.description_lines("```a`b\nafter\n~~~a`b\ncode\n~~~\nlast"),
            [
                ("```a`b", False),
                ("after", False),
                ("~~~a`b", True),
                ("code", True),
                ("~~~", True),
                ("last", False),
            ],
        )

    def test_headings_read_as_github_renders_them(self):
        # A list item takes no underline, so its '---' is a rule, and four spaces make code.
        body = "# A #\n## Validation:\nB\n===\n- c\n---\n  ### ✅ 🧪 Validation ###\n    # d\n**e**"
        self.assertEqual(
            wi.headings(wi.description_lines(body)),
            [
                (0, 1, 1, "A"),
                (1, 2, 2, "Validation:"),
                (2, 4, 1, "B"),
                (6, 7, 3, "✅ 🧪 Validation"),
            ],
        )

    def test_a_not_breaking_line_counts_under_each_validation_heading(self):
        line = "Not breaking: no caller requires it yet."
        for heading in (
            "## Validation:",
            "## ✅ 🧪 Validation",
            "Validation\n---",
            "Validation\n===",
        ):
            with self.subTest(heading=heading):
                reason = wi.not_breaking(f"Why.\n\n{heading}\n\n{line}")
                self.assertEqual(reason, "no caller requires it yet.")
        for heading in ("**Validation**", "### Input validation", "Why.\nValidation\n---"):
            with self.subTest(heading=heading):
                self.assertIsNone(wi.not_breaking(f"{heading}\n\n{line}"))
        # An underlined heading ends the section as any other of its level does.
        body = f"## Validation\n\nNot verified: nothing.\n\nRisk\n----\n\n{line}"
        self.assertIsNone(wi.not_breaking(body))

    def test_the_unedited_template_says_nothing(self):
        # Its Validation section names the line only in a comment that asks for one.
        template = ROOT / ".github" / "pull_request_template.md"
        text = template.read_text(encoding="utf-8")
        self.assertIsNone(wi.not_breaking(text))
        self.assertIsNone(wi.users_change(text))
        filled = text.replace("\nUsers must change:\n", "\nUsers must change: nothing.\n")
        self.assertEqual(wi.users_change(filled), "")

    def test_what_users_must_change_is_read_from_its_line(self):
        for line, said in (
            ("Users must change: nothing", ""),
            ("Users must change: Nothing.", ""),
            ("- Users must change: `nothing`, since the input keeps its default.", ""),
            ("Users must change: none (only the log differs)", ""),
            ("Users must change: nothing but the name of an input", None),
            ("* Users must change: the input `size`, now `width`", None),
            ("Users must change: nonetheless, the input", None),
        ):
            with self.subTest(line=line):
                expected = line.split(": ", 1)[1] if said is None else said
                self.assertEqual(wi.users_change(f"Why.\r\n\r\n{line}\r\nMore."), expected)
        for body in (
            None,
            "",
            "Users must change:",
            "Users must change:\n\nnothing",
            "What users must change: nothing",
            "<!-- a\nUsers must change: nothing\n-->",
            "```\nUsers must change: nothing\n```",
        ):
            with self.subTest(body=body):
                self.assertIsNone(wi.users_change(body))

    def test_a_not_breaking_line_must_start_a_line_of_its_own(self):
        # As the template asks: a list item, or a sentence that holds the words, says nothing.
        for line in ("- Not breaking: no caller requires it.", "So. Not breaking: none needs it."):
            with self.subTest(line=line):
                self.assertIsNone(wi.not_breaking(f"## Validation\n\n{line}"))
