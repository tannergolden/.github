"""Content Checks: Prose Lint's steps and Merge Conflict, run as the workflow runs them with a fake
gh, or read from the workflow file where a step only sets up an action."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from fake_api import needs_yq
from fake_gh import WORKFLOWS, run, step


def action_step(job, name):
    """A step of content-checks.yml as data, read with the yq GitHub's runners carry."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / "content-checks.yml")],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return next(s for s in json.loads(out)["jobs"][job]["steps"] if s.get("name") == name)


@needs_yq
class SetUpNode(unittest.TestCase):
    def test_it_caches_nothing_whatever_package_json_names(self):
        found = action_step("prose-lint", "Set up Node.js")
        self.assertTrue(found["uses"].startswith("actions/setup-node@"))
        self.assertIs(found["with"].get("package-manager-cache"), False)
        self.assertNotIn("cache", found["with"])


# What the step says after why it refuses a package.yaml.
UNREAD = (
    ". Without a YAML parser this check cannot read a package.yaml as Prettier does, so it refuses"
    " any that mentions prettier or holds a backslash, even one that lists prettier only as a"
    " dependency. Move Prettier's settings to .prettierrc.json, and a manifest that lists prettier"
    " to package.json"
)


@needs_yq
class RefuseConfigurationThatRunsCode(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(
            "content-checks.yml", "prose-lint", "Refuse configuration that runs code"
        )

    def refuse(self, files):
        """Runs the step over a repository that tracks these files; returns the run and the reason
        given for each path it refuses."""
        with tempfile.TemporaryDirectory() as folder:
            env = {"PATH": os.environ["PATH"], "HOME": folder}
            subprocess.run(
                ["git", "init", "-q", "--object-format=sha256", folder], env=env, check=True
            )
            for name, text in files.items():
                Path(folder, name).parent.mkdir(parents=True, exist_ok=True)
                Path(folder, name).write_text(text, encoding="utf-8")
            subprocess.run(["git", "-C", folder, "add", "-A"], env=env, check=True)
            result = run(self.script, {"CONFIG": ""}, cwd=folder)
        found = re.findall(
            r"::error file=([^,]+),title=Prose lint::\S+ (.+?)\. This check", result.log
        )
        return result, dict(found)

    def test_a_configuration_that_names_a_package_is_refused_in_every_format(self):
        result, refused = self.refuse(
            {
                "a/.prettierrc": "# Shared: https://example.com\n'@acme/prettier-config'\n",
                "b/.prettierrc.json": '"@acme/prettier-config"\n',
                "c/.prettierrc.json5": "// Shared: https://example.com\n'@acme/prettier-config'\n",
                "d/.prettierrc.yaml": '"@acme/prettier-config" # shared\n',
                "e/.prettierrc.yml": "prettier-config-acme\n",
                "f/package.yaml": "name: demo\nprettier: '@acme/prettier-config'\n",
                "g/package.json": '{"name": "demo", "prettier": "@acme/prettier-config"}\n',
            }
        )
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            refused,
            {
                "a/.prettierrc": "names a shared configuration package",
                "b/.prettierrc.json": "names a shared configuration package",
                "c/.prettierrc.json5": "names a shared configuration package",
                "d/.prettierrc.yaml": "names a shared configuration package",
                "e/.prettierrc.yml": "names a shared configuration package",
                "f/package.yaml": "mentions prettier" + UNREAD,
                "g/package.json": "names a shared Prettier configuration package",
            },
        )

    def test_settings_alone_pass_in_every_format(self):
        result, refused = self.refuse(
            {
                "a/.prettierrc": "# Settings: https://prettier.io/docs/options\nsemi: false\n",
                "b/.prettierrc": "# No settings yet\n",
                "c/.prettierrc.json": '{"semi": false}\n',
                "d/.prettierrc.json5": "// Settings: https://prettier.io\n{semi: false}\n",
                "e/.prettierrc.yaml": "'singleQuote': true\n",
                "f/.prettierrc.yml": "---\nproseWrap: always\n",
                "h/package.json": '{"name": "demo", "prettier": {"semi": false}}\n',
            }
        )
        self.assertEqual(refused, {})
        self.assertEqual(result.code, 0, result.log)

    def test_a_package_yaml_that_could_hold_a_prettier_key_is_refused(self):
        # Prettier 3.10.2 reads a to g as naming ./shared.cjs, and runs it. Without a YAML parser
        # the step cannot tell them from h to j, so it refuses each package.yaml that mentions
        # prettier in any case or holds a backslash. k does neither, and passes.
        result, refused = self.refuse(
            {
                "a/package.yaml": "{name: demo, prettier: ./shared.cjs}\n",
                "b/package.yaml": "  name: demo\n  prettier: ./shared.cjs\n",
                "c/package.yaml": "name: demo\n&p prettier: ./shared.cjs\n",
                "d/package.yaml": 'name: demo\n"pr\\x65ttier": ./shared.cjs\n',
                "e/package.yaml": "name: demo\n'prettier': ./shared.cjs\n",
                "f/package.yaml": "name: demo\n? prettier\n: ./shared.cjs\n",
                "g/package.yaml": 'name: demo\n"prettier": ./shared.cjs\n',
                "h/package.yaml": "name: demo\ndevDependencies:\n  prettier: 3.10.2\n",
                "i/package.yaml": "name: demo\ndescription: Docs that Prettier formats\n",
                "j/package.yaml": 'name: demo\nscripts:\n  lint: "markdownlint-cli2 \\"*.md\\""\n',
                "k/package.yaml": "name: demo\nscripts:\n  lint: markdownlint-cli2 .\n",
            }
        )
        self.assertEqual(result.code, 1, result.log)
        backslash = "holds a backslash, which YAML can use to spell prettier" + UNREAD
        self.assertEqual(
            refused,
            {
                **{f"{c}/package.yaml": "mentions prettier" + UNREAD for c in "abcefghi"},
                "d/package.yaml": backslash,
                "j/package.yaml": backslash,
            },
        )


if __name__ == "__main__":
    unittest.main()
