"""Sign-off: the step that checks every commit a pull request adds, run as the workflow runs it,
against commits whose sign-off sits in each place Conventional Commits allows or forbids. The
sign-off and the co-author lines may come in either order, since GitHub's squash merge writes its
sign-off above the co-authors it gathers; every other trailer goes above them. Commit text reaches
the error lines escaped, so it cannot start a workflow command of its own."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fake_api import needs_yq

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "pull-request-checks.yml"
AUTHOR = "Ada Example <ada@example.com>"
SIGN_OFF = f"Signed-off-by: {AUTHOR}"
CO_AUTHOR = "Co-Authored-By: Claude <noreply@anthropic.com>"
GITHUB_CO_AUTHOR = "Co-authored-by: Claude <noreply@anthropic.com>"

# The step lists the commits through gh; this one prints the commits the test wrote, in the shape
# the step's --jq filter gives.
FAKE_GH = """
import os, sys
sys.stdout.write(open(os.environ["FAKE_COMMITS"], encoding="utf-8").read())
"""


def message(*trailers):
    return "\n".join(["fix(auth): 🐛 accept early tokens", "", "Why.", "", *trailers])


@needs_yq
class SignOffPlace(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        bin_dir = Path(self.dir.name, "bin")
        bin_dir.mkdir()
        fake = bin_dir / "gh"
        fake.write_text(f"#!{sys.executable}\n{FAKE_GH}")
        fake.chmod(0o755)
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
        out = subprocess.run(
            ["yq", "--output-format=json", ".", str(WORKFLOW)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        steps = json.loads(out)["jobs"]["sign-off"]["steps"]
        self.script = next(s for s in steps if s["name"] == "Check every commit's sign-off")["run"]

    def check(self, text, email="ada@example.com"):
        commits = Path(self.dir.name, "listed-commits.jsonl")
        commit = {"sha": "a" * 64, "parents": 1, "message": text, "email": email, "login": "ada"}
        commits.write_text(json.dumps(commit) + "\n", encoding="utf-8")
        env = {
            "PATH": self.path,
            "RUNNER_TEMP": self.dir.name,
            "GITHUB_STEP_SUMMARY": str(Path(self.dir.name, "summary")),
            "FAKE_COMMITS": str(commits),
            "REPOSITORY": "owner/repo",
            "HEAD_REPOSITORY": "owner/repo",
            "HEAD_REF": "fix/auth",
            "NUMBER": "1",
            "COMMITS": "1",
            "EXEMPT": "",
            "BOT_SIGN_OFFS": "",
            "LONG_LIVED": "Experimental, Development, Preview, Release",
        }
        return subprocess.run(
            ["bash", "-e", "-c", self.script], env=env, capture_output=True, text=True
        )

    def test_the_sign_off_may_come_before_or_after_the_co_authors(self):
        cases = {
            "the sign-off alone": message(SIGN_OFF),
            "the sign-off below a co-author": message(CO_AUTHOR, SIGN_OFF),
            "the sign-off above a co-author": message(SIGN_OFF, CO_AUTHOR),
            "the sign-off as GitHub's squash merge writes it": message(SIGN_OFF, GITHUB_CO_AUTHOR),
            "the sign-off between two co-authors": message(CO_AUTHOR, SIGN_OFF, GITHUB_CO_AUTHOR),
            "a footer above both": message("Closes: #1", SIGN_OFF, CO_AUTHOR),
        }
        for case, text in cases.items():
            with self.subTest(case):
                done = self.check(text)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_any_other_trailer_below_the_sign_off_fails(self):
        for case, text in {
            "a footer below the sign-off": message(SIGN_OFF, "Closes: #1"),
            "a footer below the co-author below the sign-off": message(
                SIGN_OFF, CO_AUTHOR, "Closes: #1"
            ),
        }.items():
            with self.subTest(case):
                done = self.check(text)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn("'Signed-off-by:' is not at the end", done.stdout)

    def test_co_authors_alone_are_no_sign_off(self):
        done = self.check(message(CO_AUTHOR))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("has no 'Signed-off-by:'", done.stdout)

    def test_a_sign_off_above_a_co_author_still_names_the_author(self):
        done = self.check(message(SIGN_OFF, CO_AUTHOR), email="someone@example.com")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("not the author's email someone@example.com", done.stdout)

    def test_commit_text_cannot_start_a_workflow_command(self):
        # The runner ends a command at a carriage return as at a line feed, and its message
        # turns %0A back into a line feed.
        sign_off = "Signed-off-by: Ada <x\r::warning title=Forged::cr%0A>"
        done = self.check(message(sign_off), email="ada@example.com\n::notice::lf")
        self.assertEqual(done.returncode, 1, done.stdout)
        commands = [line for line in done.stdout.splitlines() if line.startswith("::")]
        self.assertEqual(
            commands,
            [
                "::error title=Sign-off::Commit aaaaaaaaaaaa: the sign-off names "
                "x%0D::warning title=Forged::cr%250A, not the author's email "
                "ada@example.com%0A::notice::lf"
            ],
        )


if __name__ == "__main__":
    unittest.main()
