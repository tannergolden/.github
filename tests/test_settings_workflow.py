"""The ⚙️ Settings workflow file: where its job runs, what each mode does, and how it hands over the
repositories input."""

import unittest

from fake_api import DEFAULT_BRANCH
from fake_gh import WORKFLOWS, needs_yq
from workflow_files import Context, read, runs


@needs_yq
class SettingsInput(unittest.TestCase):
    def test_the_repositories_input_never_passes_through_an_env_block(self):
        """The runner prints a step's env: block in the public log before the settings script
        masks anything, so the script reads the input from the event instead."""
        workflow = read(WORKFLOWS / ".github-settings.yml")
        blocks = [workflow.get("env")]
        for job in (workflow.get("jobs") or {}).values():
            blocks += [job.get("env")] + [step.get("env") for step in job.get("steps") or []]
        passed = [
            name
            for block in blocks
            for name, value in (block or {}).items()
            if "inputs.repositories" in str(value)
        ]
        self.assertEqual(passed, [])


@needs_yq
class SettingsGuard(unittest.TestCase):
    def test_the_settings_job_runs_only_on_the_default_branch_itself(self):
        """The job holds the administrator token, and a tag can share the default branch's
        name."""
        job = read(WORKFLOWS / ".github-settings.yml")["jobs"]["settings"]
        repository = Context(default_branch=DEFAULT_BRANCH)
        for ref, expected in (
            (f"refs/heads/{DEFAULT_BRANCH}", True),
            (f"refs/tags/{DEFAULT_BRANCH}", False),
            ("refs/heads/Experimental", False),
        ):
            github = Context(
                event_name="workflow_dispatch",
                ref=ref,
                ref_name=ref.split("/", 2)[2],
                event=Context(repository=repository),
            )
            with self.subTest(ref=ref):
                self.assertEqual(runs(job.get("if"), github), expected)


@needs_yq
class SettingsModes(unittest.TestCase):
    def test_only_the_apply_and_remove_modes_change_anything(self):
        """A mode's name stands in the options and again in the expressions that tell the script
        what to do, so a name changed in one place alone would run another mode."""
        workflow = read(WORKFLOWS / ".github-settings.yml")
        mode = workflow["on"]["workflow_dispatch"]["inputs"]["mode"]
        env = next(
            step["env"] for step in workflow["jobs"]["settings"]["steps"] if "APPLY" in str(step)
        )
        modes = {
            "Report what differs": (False, False),
            "Apply the settings": (True, False),
            "List the rulesets to remove": (False, True),
            "Remove the rulesets": (True, True),
        }
        self.assertEqual(mode["options"], list(modes))
        self.assertEqual(mode["default"], "Report what differs")
        for name, expected in modes.items():
            with self.subTest(mode=name):
                told = (env["APPLY"], env["REMOVE_RULESETS"])
                self.assertEqual(
                    tuple(runs(expression, Context(), Context(mode=name)) for expression in told),
                    expected,
                )


if __name__ == "__main__":
    unittest.main()
