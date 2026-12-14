"""workflow-interface.py: which changes to a reusable workflow count as breaking a caller, and when
the check lets them through."""

import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_api import needs_yq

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


class Interface(unittest.TestCase):
    def test_only_a_workflow_with_workflow_call_has_one(self):
        self.assertIsNone(wi.interface(workflow(on={"push": None})))
        self.assertIsNone(wi.interface(None))
        self.assertIsNotNone(wi.interface(workflow(on=["push", "workflow_call"])))
        self.assertIsNotNone(wi.interface(workflow(on="workflow_call")))

    def test_permissions_are_the_most_any_job_asks_for(self):
        doc = workflow(
            jobs={
                "a": {"permissions": {"contents": "read", "issues": "write"}},
                "b": {"permissions": {"contents": "write"}},
                "c": {},
            }
        )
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
        summary = self.path.parent / (self.path.name + "-summary.md")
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
        return code, stdout.getvalue()

    def reusable(self, extra_input=None, job="Check"):
        lines = ["on:", "  workflow_call:", "    inputs:", "      depth:", "        type: number"]
        if extra_input:
            lines += [f"      {extra_input}:", "        type: string"]
        lines += [
            "permissions: {}",
            "jobs:",
            "  check:",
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
        code, log = self.run_main(base, title="ci(x)!: 👷 rename the check")
        self.assertEqual(code, 0, log)
        code, log = self.run_main(base, body="Why.\n\nNot breaking: no caller requires it yet.")
        self.assertEqual(code, 0, log)
        self.assertIn("Passed as not breaking: no caller requires it yet.", log)
        code, log = self.run_main(base, body="Why.\r\n\r\nNot breaking: no caller requires it.\r\n")
        self.assertEqual(code, 0, log)
        self.assertIn("Passed as not breaking: no caller requires it.\n", log)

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
        (self.path / ".github" / "workflows" / "shared.yml").unlink()
        code, log = self.run_main(base)
        self.assertEqual(code, 1, log)
        self.assertIn("the workflow is removed or renamed", log)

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


if __name__ == "__main__":
    unittest.main()
