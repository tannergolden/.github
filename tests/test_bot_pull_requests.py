"""Bot Pull Requests: the Summary it lays out for a bot's pull request, run as the workflow runs
it, with a fake gh that serves one open pull request and records the description it writes."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from fake_api import needs_yq

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "daily-upkeep.yml"
TEMPLATE = ROOT / ".github" / "pull_request_template.md"

FAKE_GH = textwrap.dedent(
    """\
    import json, os, sys

    args = sys.argv[1:]
    if args[0] == "api":
        args = args[1:]
    path = next(a for a in args if a.startswith("repos/"))
    pr = json.loads(os.environ["FAKE_PR"])
    if "-X" in args and "PATCH" in args:
        body = next(a for a in args if a.startswith("body="))[len("body="):]
        with open(os.environ["FAKE_OUT"], "w", encoding="utf-8") as out:
            out.write(body)
    elif path == "repos/owner/repo":
        print(json.dumps({"has_pull_requests": True}))
    elif path == "repos/owner/repo/contents/.github/pull_request_template.md":
        with open(os.environ["FAKE_TEMPLATE"], encoding="utf-8") as template:
            print(template.read(), end="")
    elif "/contents/" in path:
        sys.exit("gh: Not Found (HTTP 404)")
    elif path.startswith("repos/owner/repo/pulls?"):
        print(json.dumps([[pr]]))
    elif "/check-runs" in path:
        print(json.dumps({"check_runs": [{"name": "lint", "app": {"slug": "github-actions"}}]}))
    elif path.endswith("/commits?per_page=100"):
        print(json.dumps([json.loads(os.environ["FAKE_COMMITS"])]))
    elif path.endswith("/files?per_page=100"):
        print(json.dumps([json.loads(os.environ["FAKE_FILES"])]))
    else:
        sys.exit(f"gh: unexpected {path}")
    """
)

DEPENDABOT_BODY = (
    "Bumps [actions/checkout](https://github.com/actions/checkout) from 4.1.0 to 4.2.0.\n"
    "<details>\n<summary>Release notes</summary>\n\nNotes.\n</details>"
)


def commit(message):
    return {"commit": {"message": message}}


def bump(package, old, new):
    return commit(
        f"build(deps): bump {package} from {old} to {new}\n\n"
        f"Bumps [{package}](https://github.com/{package}) from {old} to {new}.\n"
        f"- [Release notes](https://github.com/{package}/releases)\n"
        f"- [Commits](https://github.com/{package}/compare)\n\n"
        "---\nupdated-dependencies:\n"
        f"- dependency-name: {package}\n\n"
        "Signed-off-by: dependabot[bot] <support@github.com>"
    )


def script():
    """The job's Python, as its step hands it to python3."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOW)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    job = json.loads(out)["jobs"]["bot-pull-requests"]
    step = next(s for s in job["steps"] if s.get("name") == "Lay out bot pull requests")
    return step["run"].split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]


@needs_yq
class Summary(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        bin_dir = Path(self.dir.name, "bin")
        bin_dir.mkdir()
        fake = bin_dir / "gh"
        fake.write_text(f"#!{sys.executable}\n{FAKE_GH}")
        fake.chmod(0o755)
        self.out = Path(self.dir.name, "body.md")
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    def summary(self, commits, login="dependabot[bot]", title=None, body=DEPENDABOT_BODY):
        """The Summary section the job writes for one open pull request with these commits."""
        pr = {
            "number": 5,
            "title": title or "build(deps): 📦 bump actions/checkout from 4.1.0 to 4.2.0",
            "body": body,
            "user": {"login": login, "type": "Bot"},
            "head": {"sha": "f" * 64},
            "created_at": "2026-01-01T00:00:00Z",
        }
        env = {
            "PATH": self.path,
            "FAKE_PR": json.dumps(pr),
            "FAKE_OUT": str(self.out),
            "FAKE_TEMPLATE": str(TEMPLATE),
            "FAKE_COMMITS": json.dumps(commits),
            "FAKE_FILES": json.dumps([{"filename": ".github/workflows/ci.yml"}]),
            "GITHUB_STEP_SUMMARY": str(Path(self.dir.name, "summary.md")),
            "REPOSITORY": "owner/repo",
            "OWNER": "owner",
            "BOTS": "",
        }
        run = subprocess.run(
            [sys.executable, "-I", "-c", script()], env=env, capture_output=True, text=True
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        written = self.out.read_text()
        return written.split("## 📝 Summary\n\n", 1)[1].split("\n## ", 1)[0].strip()

    def test_one_commit_is_counted_listed_and_marked_as_the_place_to_start(self):
        text = self.summary([bump("actions/checkout", "4.1.0", "4.2.0")])
        opening, bullet, left = text.split("\n\n")
        self.assertTrue(opening.startswith("Dependabot opened it to keep a dependency current"))
        self.assertTrue(opening.endswith("One commit:"), opening)
        self.assertEqual(
            " ".join(bullet.split()),
            "- `build(deps)` bumps actions/checkout from 4.1.0 to 4.2.0. Start the review here.",
        )
        self.assertEqual(
            " ".join(left.split()),
            "Left out: whatever Dependabot's configuration skips, such as a version it is set "
            "to ignore.",
        )

    def test_each_commit_gets_a_bullet_in_order_and_only_the_first_says_start(self):
        text = self.summary(
            [bump("actions/checkout", "4.1.0", "4.2.0"), bump("actions/stale", "9.0.0", "9.1.0")]
        )
        opening, bullets, _ = text.split("\n\n")
        self.assertTrue(opening.endswith("Two commits:"), opening)
        items = [" ".join(b.split()) for b in bullets.split("\n- ")]
        self.assertEqual(len(items), 2)
        self.assertIn("actions/checkout", items[0])
        self.assertIn("Start the review here.", items[0])
        self.assertIn("actions/stale", items[1])
        self.assertNotIn("Start the review here.", items[1])

    def test_an_emoji_the_bot_wrote_leads_and_none_is_made_up(self):
        with_emoji = self.summary([commit("build(deps): 📦 bump a from 1 to 2")])
        self.assertIn("- 📦 `build(deps)` bump a from 1 to 2.", with_emoji)
        without = self.summary([commit("build(deps): bump a from 1 to 2")])
        self.assertIn("- `build(deps)` bump a from 1 to 2.", without)

    def test_a_title_without_a_type_is_kept_as_written(self):
        text = self.summary(
            [commit("update the generated file\n\nSigned-off-by: bot <bot@example.com>")],
            login="some-bot[bot]",
            title="update the generated file",
            body="",
        )
        self.assertIn("- Update the generated file. Start the review here.", text)
        self.assertIn("some-bot, a bot, opened it, not a person.", text)
        left = "Left out: whatever some-bot leaves out, which this workflow cannot see."
        self.assertIn(left, text)

    def test_bullets_wrap_at_72_with_a_hanging_indent(self):
        text = self.summary([bump("actions/" + "long-name-" * 5 + "x", "1.0.0", "2.0.0")])
        bullet = text.split("\n\n")[1]
        lines = bullet.splitlines()
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(line) <= 72 for line in lines), lines)
        self.assertTrue(all(line.startswith("  ") for line in lines[1:]), lines)


if __name__ == "__main__":
    unittest.main()
