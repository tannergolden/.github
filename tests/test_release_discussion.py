"""Release: the step that links a discussion to a published release, run as the workflow runs it,
with a fake gh that records each call and answers as the test sets."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from fake_api import needs_yq
from test_workflows import Context, runs

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml"
STEP = "Start the release's discussion"

FAKE_GH = textwrap.dedent(
    """\
    import json, os, sys

    args = sys.argv[1:]
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps(args) + "\\n")
    path = next(a for a in args if a.startswith("repos/"))
    if "/releases/tags/" in path:
        answer = os.environ.get("FAKE_TAG_ID", "")
    else:
        answer = os.environ.get("FAKE_PATCH", "")
    if answer.startswith("FAIL "):
        sys.stderr.write(answer[5:] + "\\n")
        sys.exit(1)
    print(answer)
    """
)


def step():
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOW)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    job = json.loads(out)["jobs"]["release"]
    return next(s for s in job["steps"] if s.get("name") == STEP)


@needs_yq
class Discussion(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        bin_dir = Path(self.dir.name, "bin")
        bin_dir.mkdir()
        fake = bin_dir / "gh"
        fake.write_text(f"#!{sys.executable}\n{FAKE_GH}")
        fake.chmod(0o755)
        self.log = Path(self.dir.name, "gh.log")
        self.summary = Path(self.dir.name, "summary.md")
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    def run_step(self, release_id="", patch="", tag_id=""):
        """The step's exit code and output, and each gh call it made."""
        self.log.write_text("")
        self.summary.write_text("")
        env = {
            "PATH": self.path,
            "FAKE_GH_LOG": str(self.log),
            "FAKE_PATCH": patch,
            "FAKE_TAG_ID": tag_id,
            "GITHUB_STEP_SUMMARY": str(self.summary),
            "GH_TOKEN": "unused",
            "REPOSITORY": "owner/repo",
            "RELEASE_ID": release_id,
            "TAG": "v1.2.0",
            "CATEGORY": "Announcements",
        }
        done = subprocess.run(
            ["bash", "-e", "-c", step()["run"]], env=env, capture_output=True, text=True
        )
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        return done.returncode, done.stdout + done.stderr, calls

    def test_a_published_release_gets_its_discussion(self):
        code, out, calls = self.run_step(release_id="41", patch="https://x/discussions/6")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1, calls)
        self.assertIn("repos/owner/repo/releases/41", calls[0])
        self.assertIn("discussion_category_name=Announcements", calls[0])
        self.assertIn("-X", calls[0])
        self.assertIn("Release discussion: https://x/discussions/6", self.summary.read_text())
        self.assertNotIn("::warning", out)

    def test_a_release_published_at_once_is_found_by_its_tag(self):
        code, out, calls = self.run_step(tag_id="52", patch="https://x/discussions/7")
        self.assertEqual(code, 0, out)
        self.assertIn("repos/owner/repo/releases/tags/v1.2.0", calls[0])
        self.assertIn("repos/owner/repo/releases/52", calls[1])

    def test_a_failure_warns_and_passes(self):
        code, out, _ = self.run_step(release_id="41", patch="FAIL HTTP 404\nNot Found")
        self.assertEqual(code, 0, out)
        warning = next(line for line in out.splitlines() if line.startswith("::warning"))
        self.assertIn(
            "No discussion started for v1.2.0 in 'Announcements': HTTP 404 Not Found", warning
        )
        self.assertEqual(self.summary.read_text(), "")

    def test_a_missing_tag_warns_without_patching(self):
        code, out, calls = self.run_step(tag_id="FAIL HTTP 404")
        self.assertEqual(code, 0, out)
        self.assertIn("::warning", out)
        self.assertEqual(len(calls), 1, calls)

    def test_no_link_back_warns(self):
        code, out, _ = self.run_step(release_id="41", patch="")
        self.assertEqual(code, 0, out)
        self.assertIn("GitHub linked none", out)


@needs_yq
class WhenItRuns(unittest.TestCase):
    """The step's `if:` across the events and inputs that decide it."""

    def decide(self, event, category="Announcements", draft=True, created=None):
        # runs() reads only `github` and `inputs`, and Python names hold no hyphen, so the step's
        # own output goes in as `github.created` and the category as `inputs.category`.
        condition = (
            step()["if"]
            .replace("steps.publish.outputs.created", "github.created")
            .replace("inputs.release-discussion-category", "inputs.category")
        )
        github = Context(event_name=event, created=created)
        return runs(condition, github, Context(category=category, draft=draft))

    def test_it_runs_on_publish_and_after_publishing_at_once(self):
        self.assertTrue(self.decide("release"))
        self.assertTrue(self.decide("push", draft=False, created="true"))

    def test_it_waits_for_a_draft_to_be_published(self):
        self.assertFalse(self.decide("push", draft=True, created="true"))
        self.assertFalse(self.decide("push", draft=False, created=None))

    def test_an_empty_category_turns_it_off(self):
        self.assertFalse(self.decide("release", category=""))


if __name__ == "__main__":
    unittest.main()
