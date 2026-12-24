"""workflow-interface.py: which changes to a reusable workflow count as breaking a caller, and when
the check lets them through."""

import contextlib
import importlib.util
import io
import os
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fake_api import load, needs_yq
from fake_gh import step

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


def breaking(old, new):
    return wi.compare(wi.interface(old), wi.interface(new))[0]


def stopped(log):
    """The lines of LOG printed while workflow commands were stopped, and the lines outside."""
    inside, outside, token = [], [], None
    for line in log.splitlines():
        if token is None and (started := re.fullmatch(r"::stop-commands::([0-9a-f]{32})", line)):
            token = started[1]
        elif token is not None and line == f"::{token}::":
            token = None
        else:
            (outside if token is None else inside).append(line)
    return inside, outside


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

    def test_check_jobs_is_read_from_the_settings_script_as_written(self):
        # The script reads its settings from the environment when it runs, so it is never run.
        text = 'import os\nOWNER = os.environ["OWNER"]\nCHECK_JOBS = {\n    "a": {"x", "y"},\n}\n'
        self.assertEqual(wi.check_jobs(text), {"a": {"x", "y"}})
        with self.assertRaises(ValueError):
            wi.check_jobs("CHECKS = {}\n")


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
        found, notes = wi.compare(wi.interface(old), wi.interface(new))
        self.assertEqual(found, [])
        self.assertIn("input 'a' changed its default from 10 to 20", notes[0])
        # An input's first default changes what a caller that leaves it out gets, too.
        bare = workflow(inputs={"a": {"type": "number"}})
        found, notes = wi.compare(wi.interface(bare), wi.interface(new))
        self.assertEqual(found, [])
        self.assertIn("input 'a' changed its default from None to 20", notes[0])

    def test_a_default_of_many_lines_is_pointed_out_by_the_lines_that_changed(self):
        # A list can run to 70 lines, and the whole of both defaults would fill the warning.
        lines = [f"phrase {n}" for n in range(70)]
        old = workflow(inputs={"a": {"type": "string", "default": "\n".join(lines) + "\n"}})
        edited = [*lines[:3], "new phrase", *lines[4:], "last phrase"]
        new = workflow(inputs={"a": {"type": "string", "default": "\n".join(edited) + "\n"}})
        found, notes = wi.compare(wi.interface(old), wi.interface(new))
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
            wi.compare(wi.interface(old), wi.interface(new))[1],
            [
                "input 'a' changed its default, adding the line 'b': breaking if a caller that "
                "relied on it now fails, unless a check only finds more, which is minor"
            ],
        )
        # Only the last line break gone: no line is added or removed.
        new = workflow(inputs={"a": {"type": "string", "default": "\n".join(lines)}})
        self.assertEqual(
            wi.compare(wi.interface(old), wi.interface(new))[1],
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

    def test_removing_or_renaming_a_required_job_s_id_breaks(self):
        # The settings workflow finds each check a ruleset requires by its job's ID, so after a
        # renamed ID a ruleset it creates goes without the check, though the check's name stays.
        # Any other job's ID may change.
        old = workflow(jobs={"commit-lint": {"name": "Commits"}, "label": {"name": "Label"}})
        new = workflow(
            jobs={"conventional-commits": {"name": "Commits"}, "labels": {"name": "Label"}}
        )
        message = (
            "job ID 'commit-lint' is removed or renamed, and the settings workflow finds its "
            "required check by that ID"
        )
        required = {"commit-lint", "sign-off"}
        found, _ = wi.compare(wi.interface(old), wi.interface(new), required)
        self.assertEqual(found, [message])
        self.assertEqual(breaking(old, new), [])
        found, _ = wi.compare(wi.interface(old), wi.interface(workflow(jobs={})), required)
        self.assertEqual(
            found,
            [
                "job 'Commits' is removed or renamed, which renames its check",
                "job 'Label' is removed or renamed, which renames its check",
                message,
            ],
        )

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
    """The rule each place that reads a pull request's description reads it by. No step can import
    a shared file, so Pull Request Checks and Pull Request Triage each hold a copy in their steps,
    and each copy must match this script's word for word."""

    @needs_yq
    def test_each_workflow_holds_the_script_s_copy(self):
        script = SCRIPT.read_text(encoding="utf-8")
        checks = (
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )
        triage = ("pull-request-triage.yml", "pr-labels", "Label by the title")
        # Triage reads no heading, so it holds no copy of the Validation sections.
        for place, blocks in ((checks, list(RULE)), (triage, list(RULE)[:1])):
            run_script, _ = step(*place)
            for first in blocks:
                with self.subTest(workflow=place[0], block=first):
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
        self.assertIsNone(wi.not_breaking(template.read_text(encoding="utf-8")))

    def test_a_not_breaking_line_must_start_a_line_of_its_own(self):
        # As the template asks: a list item, or a sentence that holds the words, says nothing.
        for line in ("- Not breaking: no caller requires it.", "So. Not breaking: none needs it."):
            with self.subTest(line=line):
                self.assertIsNone(wi.not_breaking(f"## Validation\n\n{line}"))


@needs_yq
class Repository(unittest.TestCase):
    """main() on a real SHA-256 repository, as the check runs it."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)
        self.git("init", "-q", "--object-format=sha256", "-b", "Development")
        (self.path / ".github" / "workflows").mkdir(parents=True)

    def git(self, *args):
        env = {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "PATH": os.environ["PATH"],
            "HOME": self.dir.name,
        }
        return subprocess.run(
            ["git", *args], cwd=self.path, env=env, check=True, capture_output=True, text=True
        ).stdout

    def write(self, name, text):
        (self.path / ".github" / "workflows" / name).write_text(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: 🔧 change")
        return self.git("rev-parse", "HEAD").strip()

    def run_main(self, base, title="ci(x): 👷 change", body="", promotion="false"):
        """The exit code and the log, with the run's summary in self.summary."""
        summary = self.path.parent / (self.path.name + "-summary.md")
        summary.unlink(missing_ok=True)
        self.addCleanup(summary.unlink, missing_ok=True)
        env = {
            "BASE": base,
            "TITLE": title,
            "BODY": body,
            "PROMOTION": promotion,
            "GITHUB_STEP_SUMMARY": str(summary),
        }
        stdout = io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.path)
        try:
            with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(stdout):
                try:
                    wi.main()
                    code = 0
                except SystemExit as exit:
                    code = exit.code
        finally:
            os.chdir(cwd)
        self.summary = summary.read_text(encoding="utf-8")
        return code, stdout.getvalue()

    def reusable(self, extra_input=None, job="Check", job_id="check", default=None, required=False):
        lines = ["on:", "  workflow_call:", "    inputs:", "      depth:", "        type: number"]
        if extra_input:
            lines += [f"      {extra_input}:", "        type: string"]
            lines += [f"        default: {default}"] if default is not None else []
            lines += ["        required: true"] if required else []
        lines += [
            "permissions: {}",
            "jobs:",
            f"  {job_id}:",
            f"    name: {job}",
            "    runs-on: ubuntu-24.04",
            "    permissions:",
            "      contents: read",
            "    steps:",
            "      - run: echo hi",
        ]
        return "\n".join(lines) + "\n"

    def test_an_unmarked_breaking_change_fails_and_a_marked_one_passes(self):
        self.write("shared.yml", self.reusable())
        self.write(".own-caller.yml", "on: push\njobs: {}\n")
        base = self.commit()
        self.write("shared.yml", self.reusable(job="Checks"))
        code, log = self.run_main(base)
        self.assertEqual(code, 1, log)
        self.assertIn(
            "::error file=.github/workflows/shared.yml,title=Workflow interface::job 'Check' is "
            "removed or renamed, which renames its check",
            log,
        )
        self.assertIn("\nBreaking, but the pull request does not say so:\n", self.summary)
        code, log = self.run_main(base, title="ci(x)!: 👷 rename the check")
        self.assertEqual(code, 0, log)
        body = "Why.\n\n## ✅ Validation\n\nNot breaking: no caller requires it yet."
        code, log = self.run_main(base, body=body)
        self.assertEqual(code, 0, log)
        self.assertIn("Passed as not breaking: no caller requires it yet.", log)
        body = "Why.\r\n\r\n## Validation\r\n\r\nNot breaking: no caller requires it.\r\n"
        code, log = self.run_main(base, body=body)
        self.assertEqual(code, 0, log)
        self.assertIn("Passed as not breaking: no caller requires it.\n", log)

    def test_a_not_breaking_line_counts_only_where_validation_shows_it(self):
        # Pull Requests & Code Reviews puts the line in Validation. One in a comment, which a
        # reader never sees, or in a code fence, which quotes it, says nothing.
        self.write("shared.yml", self.reusable())
        base = self.commit()
        self.write("shared.yml", self.reusable(job="Checks"))
        line = "Not breaking: no caller requires it yet."
        for body in (
            f"Why.\n\n{line}\n\n## ✅ Validation\n\nNot verified: nothing.",
            f"## ✅ Validation\n\n<!--\n{line}\n-->\n\nNot verified: nothing.",
            f"## ✅ Validation\n\n```text\n{line}\n```\n\nNot verified: nothing.",
        ):
            with self.subTest(body=body):
                code, log = self.run_main(base, body=body)
                self.assertEqual(code, 1, log)
                self.assertNotIn("Passed as not breaking", log)

    def test_a_required_job_s_id_comes_from_the_base_s_check_jobs(self):
        # With no settings script on the base, no ruleset requires a job by its ID.
        self.write("shared.yml", self.reusable())
        base = self.commit()
        self.write("shared.yml", self.reusable(job_id="checks"))
        code, log = self.run_main(base)
        self.assertEqual(code, 0, log)
        self.write("shared.yml", self.reusable())
        scripts = self.path / ".github" / "scripts"
        scripts.mkdir()
        (scripts / "repository-settings.py").write_text(
            'CHECK_JOBS = {\n    "shared": {"check"},\n    "other": {"lint"},\n}\n'
        )
        base = self.commit()
        self.write("shared.yml", self.reusable(job_id="checks"))
        code, log = self.run_main(base)
        self.assertEqual(code, 1, log)
        self.assertIn(
            "::error file=.github/workflows/shared.yml,title=Workflow interface::job ID 'check' is "
            "removed or renamed, and the settings workflow finds its required check by that ID",
            log,
        )
        # An ID that only another workflow's entry names is not required of this one.
        self.write("shared.yml", self.reusable(job="Lint", job_id="lint"))
        base = self.commit()
        self.write("shared.yml", self.reusable(job="Lint", job_id="lint-all"))
        code, log = self.run_main(base)
        self.assertEqual(code, 0, log)

    def test_a_name_or_reason_from_the_pull_request_starts_no_workflow_command(self):
        # The head's workflow files and the description are the pull request author's. The runner
        # reads a line that starts with '::' as a workflow command, and '##[' anywhere in a line,
        # so a line break in a name, or '##[' in a reason, could otherwise run one.
        # A '%' is escaped first, or the runner would read '%0A' in a name as a line break.
        self.assertEqual(wi.command_text("a%0A\nb"), "a%250A%0Ab")
        crafted = '"c\\n::warning::INJECTED"'
        self.write("shared,x.yml", self.reusable(extra_input=crafted, default="a"))
        base = self.commit()
        self.write("shared,x.yml", self.reusable(extra_input=crafted, default="b", required=True))
        code, log = self.run_main(base)
        self.assertEqual(code, 1, log)
        inside, outside = stopped(log)
        self.assertIn(
            "- .github/workflows/shared,x.yml: input 'c\\x0a::warning::INJECTED' is now required",
            inside,
        )
        where = "file=.github/workflows/shared%2Cx.yml,title=Workflow interface"
        self.assertEqual(
            outside,
            [
                f"::warning {where}::input 'c%0A::warning::INJECTED' changed its default from 'a' "
                "to 'b': breaking if a caller that relied on it now fails, unless a check only "
                "finds more, which is minor",
                f"::error {where}::input 'c%0A::warning::INJECTED' is now required",
                "::error title=Workflow interface::These changes can break a caller. Mark the pull "
                "request breaking with a '!' before the title's colon and a 'BREAKING CHANGE:' "
                "footer, or, if no caller depends on what changed, add a line to the description's "
                "Validation section that starts with 'Not breaking:' and says why.",
            ],
        )
        self.assertIn(
            "- `.github/workflows/shared,x.yml`: input 'c ::warning::INJECTED' is now required",
            self.summary,
        )
        body = "## Validation\n\nNot breaking: ##[warning]spoof <b>x</b>"
        code, log = self.run_main(base, body=body)
        self.assertEqual(code, 0, log)
        inside, outside = stopped(log)
        self.assertEqual(inside[0], "Passed as not breaking: ##[warning]spoof <b>x</b>")
        self.assertFalse([line for line in outside if not line.startswith("::warning ")])
        self.assertIn(
            "Passed as not breaking (\\#\\#\\[warning\\]spoof \\<b\\>x\\</b\\>):", self.summary
        )
        # An address left whole becomes a link that takes in the backslash after it, so the tag
        # behind it would come through as one.
        body = "## Validation\n\nNot breaking: see https://a<b>: x"
        self.run_main(base, body=body)
        self.assertIn("(see https\\://a\\<b\\>: x):", self.summary)

    def test_a_run_that_finds_only_changed_defaults_lists_them_to_be_judged(self):
        # Whether a passing repository now fails is for the author to judge, so the run gives no
        # all-clear, in its log or its summary.
        self.write("shared.yml", self.reusable(extra_input="a", default="65"))
        base = self.commit()
        self.write("shared.yml", self.reusable(extra_input="a", default="50"))
        item = "input 'a' changed its default from 65 to 50"
        judge = "No change fails this check, but each changed default needs judging:"
        body = "## Validation\n\nNot breaking: every caller sets it."
        for given, heading, lead in (
            ({}, judge, judge),
            (
                {"title": "ci(x)!: 👷 change"},
                "The pull request says it is breaking, so these changes are expected:",
                "Breaking, as the pull request says:",
            ),
            (
                {"body": body},
                "Passed as not breaking: every caller sets it.",
                "Passed as not breaking (every caller sets it\\.):",
            ),
            (
                {"promotion": "true"},
                "A promotion: each change was judged on the topic pull request that brought it:",
                "A promotion, each change judged on the topic pull request that brought it:",
            ),
        ):
            with self.subTest(heading=heading):
                code, log = self.run_main(base, **given)
                self.assertEqual(code, 0, log)
                inside, outside = stopped(log)
                self.assertEqual(inside[0], heading)
                self.assertIn(item, inside[1])
                self.assertEqual(len(outside), 1, outside)
                self.assertIn(
                    f"::warning file=.github/workflows/shared.yml,title=Workflow interface::{item}",
                    outside[0],
                )
                self.assertNotIn("could break a caller", log + self.summary)
                self.assertIn(f"\n{lead}\n- `.github/workflows/shared.yml`: {item}", self.summary)

    def test_a_promotion_lists_what_it_carries_and_passes(self):
        # Each change was judged on the topic pull request that brought it, and a promotion has
        # no branch of its own to take a fix, so it is not judged again.
        self.write("shared.yml", self.reusable())
        base = self.commit()
        self.write("shared.yml", self.reusable(job="Checks"))
        title = "chore(promotion): 🚀 promote Development to Preview"
        code, log = self.run_main(base, title=title, promotion="true")
        self.assertEqual(code, 0, log)
        self.assertIn("A promotion: each change was judged on the topic pull request", log)
        self.assertIn("job 'Check' is removed or renamed", log)
        self.assertNotIn("::error", log)
        code, log = self.run_main(base, title=title)
        self.assertEqual(code, 1, log)

    def test_an_added_optional_input_passes_and_a_removed_workflow_fails(self):
        self.write("shared.yml", self.reusable())
        base = self.commit()
        self.write("shared.yml", self.reusable(extra_input="extra"))
        code, log = self.run_main(base)
        self.assertEqual(code, 0, log)
        self.assertIn("No reusable workflow changed in a way that could break a caller.", log)
        self.assertIn("\nNo change could break a caller.\n", self.summary)
        (self.path / ".github" / "workflows" / "shared.yml").unlink()
        code, log = self.run_main(base)
        self.assertEqual(code, 1, log)
        self.assertIn("the workflow is removed or renamed", log)

    def test_a_workflow_with_a_mistake_fails_by_its_name_and_the_mistake(self):
        good = self.reusable(extra_input="a")
        self.write("shared.yml", good)
        base = self.commit()
        job = good.index("  check:\n")
        for text, mistake in (
            (good.replace("on:\n", "on: a: b\n"), "mapping values are not allowed"),
            (good.replace("a:\n        type: string", "a: string"), "input 'a' is not a mapping"),
            (good[:job] + "  check:\n", "job 'check' has nothing under it"),
            (
                "on: [push, {workflow_call: null}]\n" + good[good.index("permissions:") :],
                "on lists a block where the name of an event belongs",
            ),
            (
                good.replace("contents: read", "contents: [read]"),
                "permission 'contents' is a block",
            ),
            (
                good.replace("contents: read", "contents: {a: b}"),
                "permission 'contents' is a block",
            ),
        ):
            with self.subTest(mistake=mistake):
                self.write("shared.yml", text)
                code, log = self.run_main(base)
                self.assertEqual(code, 1, log)
                self.assertRegex(
                    log,
                    r"\A::error file=\.github/workflows/shared\.yml,title=Workflow interface::"
                    rf"the check cannot read this workflow: .*{mistake}.*\n\Z",
                )
                self.assertRegex(
                    self.summary,
                    r"\A### Workflow interface\n\nThe check cannot read "
                    rf"`\.github/workflows/shared\.yml`: .*{mistake}",
                )

    def test_a_yaml_workflow_is_compared_as_a_yml_one_is(self):
        # GitHub runs a workflow file named .yaml as it runs one named .yml.
        self.write("shared.yaml", self.reusable())
        base = self.commit()
        self.write("shared.yaml", self.reusable(job="Checks"))
        code, log = self.run_main(base)
        self.assertEqual(code, 1, log)
        self.assertIn(
            "::error file=.github/workflows/shared.yaml,title=Workflow interface::"
            "job 'Check' is removed or renamed, which renames its check\n",
            log,
        )

    def test_a_base_with_no_workflows_has_nothing_a_change_can_break(self):
        # A long-lived branch still at its empty first commit, as Preview is before its first
        # promotion, holds no workflow a caller could call.
        self.git("commit", "-q", "--allow-empty", "-m", "chore: 🌱 start")
        base = self.git("rev-parse", "HEAD").strip()
        self.write("shared.yml", self.reusable())
        self.commit()
        code, log = self.run_main(base)
        self.assertEqual(code, 0, log)
        self.assertIn("No reusable workflow changed in a way that could break a caller.", log)

    def test_a_base_that_is_not_a_commit_still_fails(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_main("0" * 64)

    def test_a_read_that_fails_stops_the_check(self):
        # An object missing from the base, as in a broken clone, is no missing file: the run
        # stops, where it would pass as if the base held no settings script, or no workflows.
        self.write("shared.yml", self.reusable())
        settings = self.path / ".github" / "scripts" / "repository-settings.py"
        settings.parent.mkdir()
        settings.write_text('CHECK_JOBS = {"shared": {"check"}}\n')
        with_settings = self.commit()
        settings.unlink()
        without_settings = self.commit()
        for base, path in (
            (with_settings, ".github/scripts/repository-settings.py"),
            (without_settings, ".github/workflows"),
        ):
            with self.subTest(path=path):
                found = self.git("rev-parse", f"{base}:{path}").strip()
                (self.path / ".git" / "objects" / found[:2] / found[2:]).unlink()
                with self.assertRaises(subprocess.CalledProcessError):
                    self.run_main(base)


@needs_yq
class ThisRepository(unittest.TestCase):
    def test_every_shared_workflow_here_has_an_interface_and_callers_do_not(self):
        folder = ROOT / ".github" / "workflows"
        for path in sorted(folder.glob("*.yml")):
            with self.subTest(path=path.name):
                found = wi.interface(wi.parse(path.read_text()))
                if path.name.startswith(".github-"):
                    self.assertIsNone(found)
                else:
                    self.assertIsNotNone(found)
                    self.assertTrue(found["checks"])

    def test_each_output_a_workflow_declares_is_written_by_the_step_it_names(self):
        # The check compares outputs by name, so one that names a key no step writes would reach
        # each caller empty, and nothing else would say so.
        def one(pattern, value):
            found = re.fullmatch(r"\$\{\{ " + pattern + r" \}\}", value)
            self.assertIsNotNone(found, value)
            return found.groups()

        for path in sorted((ROOT / ".github" / "workflows").glob("[!.]*.yml")):
            doc = wi.parse(path.read_text(encoding="utf-8"))
            for name, spec in (doc["on"]["workflow_call"].get("outputs") or {}).items():
                with self.subTest(workflow=path.name, output=name):
                    job_id, output = one(r"jobs\.([\w-]+)\.outputs\.([\w-]+)", spec["value"])
                    job = doc["jobs"][job_id]
                    step_id, key = one(
                        r"steps\.([\w-]+)\.outputs\.([\w-]+)", job["outputs"][output]
                    )
                    run = next(s["run"] for s in job["steps"] if s.get("id") == step_id)
                    if script := re.fullmatch(
                        r"python3 -I \S+/(\.github/scripts/\S+)", run.strip()
                    ):
                        run = (ROOT / script[1]).read_text(encoding="utf-8")
                    # The write itself, in the shell, in Python, or in the script's outputs.
                    written = rf'(?:echo |write\(f?)"{re.escape(key)}=|^ +"{re.escape(key)}": '
                    self.assertTrue(re.search(written, run, re.M), f"nothing writes {key}")

    def test_check_jobs_reads_as_the_settings_script_holds_it(self):
        text = (ROOT / wi.SETTINGS).read_text(encoding="utf-8")
        self.assertEqual(wi.check_jobs(text), load().CHECK_JOBS)


if __name__ == "__main__":
    unittest.main()
