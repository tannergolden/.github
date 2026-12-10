"""Pull Request Labels: the semver label a pull request event sets, run as the workflow runs it,
with a fake gh that serves the pull request's files and records the labels it adds."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from fake_api import needs_yq

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "pull-request-triage.yml"

FAKE_GH = textwrap.dedent(
    """\
    import json, os, sys

    args = sys.argv[1:]
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps(args) + "\\n")
    if args[0] == "api":
        args = args[1:]
    path = next(a for a in args if a.startswith("repos/"))
    if path.endswith("/labels") and "--jq" in args:
        print("[]")
    elif "/files" in path:
        files = json.loads(os.environ["FAKE_FILES"])
        if files == "fail":
            sys.exit("gh: HTTP 502")
        print(json.dumps([files]))
    """
)


def workflow():
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOW)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)


def label_script():
    """The labels job's Python, as its step hands it to python3."""
    job = workflow()["jobs"]["pr-labels"]
    step = next(s for s in job["steps"] if s.get("name") == "Label by the title")
    run = step["run"]
    return run.split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0], step["env"]


@needs_yq
class ShippedPaths(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        bin_dir = Path(self.dir.name, "bin")
        bin_dir.mkdir()
        fake = bin_dir / "gh"
        fake.write_text(f"#!{sys.executable}\n{FAKE_GH}")
        fake.chmod(0o755)
        self.log = Path(self.dir.name, "gh.log")
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    def labels(self, title, files, shipped):
        """The labels the job adds to pull request 7 with this title, these changed files and
        these shipped-paths."""
        script, _ = label_script()
        self.log.write_text("")
        env = {
            "PATH": self.path,
            "FAKE_GH_LOG": str(self.log),
            "FAKE_FILES": json.dumps(files),
            "GITHUB_STEP_SUMMARY": str(Path(self.dir.name, "summary.md")),
            "REPOSITORY": "owner/repo",
            "EVENT": "pull_request",
            "NUMBER": "7",
            "HEAD_REF": "ci/topic",
            "READ_ONLY": "false",
            "TITLE": title,
            "OLD_TITLE": "",
            "BODY": "",
            "TYPE_LABELS": "ci=type: ci\nfeat=type: feature\ndocs=type: documentation",
            "NO_RELEASE": "docs, test, ci",
            "LONG_LIVED": "Experimental, Development, Preview, Release",
            "PROMOTION_LABEL": "type: release",
            "INHERITED": "",
            "SHIPPED": shipped,
        }
        run = subprocess.run(
            [sys.executable, "-I", "-c", script], env=env, capture_output=True, text=True
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.stdout = run.stdout
        added = set()
        for line in self.log.read_text().splitlines():
            args = json.loads(line)
            if "POST" in args:
                added.update(a.split("=", 1)[1] for a in args if a.startswith("labels[]="))
        return added

    def test_a_ci_title_on_a_shipped_file_takes_patch(self):
        files = [{"filename": ".github/workflows/release.yml"}]
        shipped = ".github/workflows/[!.]*.yml\n.github/scripts/*"
        self.assertEqual(
            self.labels("ci(release): 👷 a", files, shipped), {"semver: patch", "type: ci"}
        )

    def test_a_ci_title_on_files_nothing_ships_stays_none(self):
        files = [
            {"filename": ".github/workflows/.github-pull-request.yml"},
            {"filename": "README.md"},
        ]
        shipped = ".github/workflows/[!.]*.yml\n.github/scripts/*"
        self.assertEqual(self.labels("ci(x): 👷 a", files, shipped), {"semver: none", "type: ci"})

    def test_a_file_moved_out_of_the_shipped_paths_still_counts(self):
        files = [{"filename": "old/release.yml", "previous_filename": ".github/scripts/release.py"}]
        self.assertEqual(
            self.labels("docs(x): 📚 a", files, ".github/scripts/*"),
            {"semver: patch", "type: documentation"},
        )

    def test_an_unreadable_file_list_warns_and_counts_as_shipping(self):
        shipped = ".github/workflows/[!.]*.yml"
        self.assertEqual(self.labels("ci(x): 👷 a", "fail", shipped), {"semver: patch", "type: ci"})
        self.assertIn("::warning title=Pull request labels::The files #7 changes", self.stdout)

    def test_without_shipped_paths_the_files_are_never_read(self):
        files = [{"filename": ".github/workflows/release.yml"}]
        self.assertEqual(self.labels("ci(x): 👷 a", files, ""), {"semver: none", "type: ci"})
        self.assertNotIn("/files", self.log.read_text())

    def test_a_title_that_already_ships_does_not_read_the_files(self):
        files = [{"filename": "README.md"}]
        added = self.labels("feat(x): ✨ a", files, ".github/scripts/*")
        self.assertEqual(added, {"semver: minor", "type: feature"})
        self.assertNotIn("/files", self.log.read_text())


@needs_yq
class Inputs(unittest.TestCase):
    def test_the_step_passes_the_shipped_paths_input(self):
        _, env = label_script()
        self.assertEqual(env["SHIPPED"], "${{ inputs.shipped-paths }}")
        inputs = workflow()["on"]["workflow_call"]["inputs"]
        self.assertEqual(inputs["shipped-paths"]["default"], "")


if __name__ == "__main__":
    unittest.main()
