"""Content Checks: Prose Lint's steps and Merge Conflict, run as the workflow runs them with a fake
gh, or read from the workflow file where a step only sets up an action."""

import json
import subprocess
import unittest

from fake_api import needs_yq
from fake_gh import WORKFLOWS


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


if __name__ == "__main__":
    unittest.main()
