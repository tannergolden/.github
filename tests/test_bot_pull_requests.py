"""Bot Pull Requests: the Summary, Validation and Risk & Rollback it lays out for a bot's pull
request, run as the workflow runs it, with a fake gh that serves one open pull request and records
the description it writes."""

import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from fake_api import needs_yq
from fake_gh import route, run, step
from test_pull_request_checks import LINT
from test_pull_request_checks import listed as listed_commits

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "daily-upkeep.yml"
TRIAGE = ROOT / ".github" / "workflows" / "pull-request-triage.yml"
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
        body = json.load(sys.stdin)["body"]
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
    elif path == "repos/owner/repo/commits/" + pr["head"]["sha"]:
        head = {"committer": {"date": pr["created_at"]}}
        print(json.dumps({"sha": pr["head"]["sha"], "commit": head}))
    elif "/check-runs" in path:
        names = json.loads(os.environ["FAKE_CHECKS"])
        runs = [{"name": n, "app": {"slug": "github-actions"}} for n in names]
        print(json.dumps([{"check_runs": runs}]))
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


class BotRun(unittest.TestCase):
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

    def section(
        self,
        heading,
        commits,
        login="dependabot[bot]",
        title=None,
        body=DEPENDABOT_BODY,
        checks=("lint",),
        file=".github/workflows/ci.yml",
    ):
        """One section the job writes for one open pull request with these commits."""
        pr = {
            "number": 5,
            "title": title or "build(deps): 📦 bump actions/checkout from 4.1.0 to 4.2.0",
            "body": body,
            "user": {"login": login, "type": "Bot"},
            "head": {"sha": "f" * 64},
            "base": {"ref": "Development"},
            "created_at": "2026-01-01T00:00:00Z",
        }
        env = {
            "PATH": self.path,
            "FAKE_PR": json.dumps(pr),
            "FAKE_OUT": str(self.out),
            "FAKE_TEMPLATE": str(TEMPLATE),
            "FAKE_COMMITS": json.dumps(commits),
            "FAKE_FILES": json.dumps([{"filename": file}]),
            "FAKE_CHECKS": json.dumps(list(checks)),
            "GITHUB_STEP_SUMMARY": str(Path(self.dir.name, "summary.md")),
            "REPOSITORY": "owner/repo",
            "SERVER": "https://github.com",
            "OWNER": "owner",
            "BOTS": "",
            "CHECK_RUN_ID": "99",
        }
        run = subprocess.run(
            [sys.executable, "-I", "-c", script()], env=env, capture_output=True, text=True
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        written = self.out.read_text()
        self.written = written
        return written.split(f"## {heading}\n\n", 1)[1].split("\n## ", 1)[0].strip()


@needs_yq
class Summary(BotRun):
    def summary(self, commits, **kwargs):
        return self.section("📝 Summary", commits, **kwargs)

    def test_one_commit_is_counted_listed_and_marked_as_the_place_to_start(self):
        text = self.summary([bump("actions/checkout", "4.1.0", "4.2.0")])
        opening, bullet, left = text.split("\n\n")
        # Neither a schedule nor an alert is named: the job cannot tell a security update from a
        # version update, and only the second keeps a schedule.
        why = (
            "Dependabot opened it to keep a dependency current, as Dependency Management sets out."
        )
        self.assertTrue(flat(opening).startswith(f"{why} Bumps actions/checkout"), opening)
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
        self.assertTrue(flat(opening).endswith("Two commits:"), opening)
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

    def test_any_emoji_the_bot_wrote_leads_its_bullet(self):
        # Some emoji start with a digit or a letter: a keycap, or the information sign.
        for emoji in ("1️⃣", "#️⃣", "ℹ️", "‼️"):
            with self.subTest(emoji=emoji):
                text = self.summary([commit(f"build(deps): {emoji} bump a from 1 to 2")])
                self.assertIn(f"- {emoji} `build(deps)` bump a from 1 to 2.", text)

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

    def test_a_group_of_five_updates_reads_as_sentences(self):
        # From five updates on, Dependabot ends its first line with a colon and puts a table under
        # it, in the description and in the commit alike.
        said = (
            "Bumps the npm group with 5 updates:\n\n"
            "| Package | From | To |\n| --- | --- | --- |\n| [a](https://a.example) | `1` | `2` |"
        )
        title = "build(deps): bump the npm group with 5 updates"
        text = flat(self.summary([commit(f"{title}\n\n{said}")], title=title, body=said))
        self.assertIn("sets out. Bumps the npm group with 5 updates. It changes ", text)
        self.assertIn(
            "- `build(deps)` bumps the npm group with 5 updates. Start the review here.", text
        )

    def test_a_title_keeps_the_mark_its_first_word_starts_with(self):
        # With no description, the opening paragraph takes the title, without the emoji it leads
        # with.
        for words, shown in (
            ("📦 .nvmrc to v22", ".nvmrc to v22."),
            ("@types/node to 20", "@types/node to 20."),
            ("[core] bump a", "[core] bump a."),
            ("📦 bump a", "Bump a."),
            ("#️⃣ bump a", "Bump a."),
            ("ℹ️ bump a", "Bump a."),
        ):
            with self.subTest(words):
                title = f"build(deps): {words}"
                text = flat(self.summary([commit(title)], title=title, body=""))
                self.assertIn(f"as Dependency Management sets out. {shown} It changes", text)

    def test_bullets_wrap_at_72_with_a_hanging_indent(self):
        text = self.summary([bump("actions/" + "long-name-" * 5 + "x", "1.0.0", "2.0.0")])
        bullet = text.split("\n\n")[1]
        lines = bullet.splitlines()
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(line) <= 72 for line in lines), lines)
        self.assertTrue(all(line.startswith("  ") for line in lines[1:]), lines)


def flat(text):
    """The text with its wrapping undone, to compare against one line."""
    return " ".join(text.split())


@needs_yq
class Validation(BotRun):
    def validation(self, **kwargs):
        return self.section("✅ Validation", [bump("actions/checkout", "4.1.0", "4.2.0")], **kwargs)

    def test_it_names_the_checks_in_a_list_and_leaves_their_results_to_the_checks_list(self):
        text = self.validation(checks=("lint", "test"))
        self.assertEqual(
            text,
            "These checks run against it on this pull request, and its checks list\n"
            "shows each result.\n\n"
            "- Pending on `ffffffffffff`: `lint`, its checks list shows the result\n"
            "- Pending on `ffffffffffff`: `test`, its checks list shows the result\n\n"
            "Dependabot's notes below hold its release notes.\n\n"
            "Not verified: whatever these checks do not cover. Dependabot reports no test of its "
            "own, so the reviewer judges the rest from the diff.",
        )

    def test_a_check_s_name_is_written_as_it_is(self):
        # A list item needs no escaping, so a '|' or a backtick in a name stays as written.
        text = self.validation(checks=("test (a | b)", "a `b` c"))
        self.assertIn("These checks run against it", text)
        self.assertIn(
            "- Pending on `ffffffffffff`: `test (a | b)`, its checks list shows the result\n", text
        )
        self.assertIn(
            "- Pending on `ffffffffffff`: ``a `b` c``, its checks list shows the result\n", text
        )

    def test_with_no_check_all_of_it_is_unverified(self):
        text = self.validation(checks=())
        self.assertTrue(text.startswith("No check ran on it within an hour"), text)
        self.assertIn("\n\n- Not run: its checks, none started within an hour\n\n", text)
        self.assertTrue(
            text.endswith("\n\nNot verified: all of it, since no check ran on it."), text
        )

    def test_notes_are_named_only_when_they_hold_that_section(self):
        self.assertIn("Dependabot's notes below hold its release notes.", flat(self.validation()))
        text = self.validation(body="It changes the commits and the changelog wording.")
        self.assertNotIn("notes below hold", text)

    def test_what_it_writes_passes_the_validation_check(self):
        # Conventional commits reads the description the job writes, so its layout must pass.
        lint, _ = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )
        commits = [route(r"/pulls/7/commits", listed_commits(("e" * 64, "feat(a): ✅ b\n\nWhy.")))]
        for checks in (("lint", "test (a | b)", "a `b` c: d"), ()):
            with self.subTest(checks=checks):
                self.validation(checks=checks)
                result = run(lint, {**LINT, "COMMITS": "1", "BODY": self.written}, commits)
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("- **Description:** passes\n", result.summary)
                self.assertNotIn("::", result.log)


@needs_yq
class RiskAndRollback(BotRun):
    def risk(self, title, commits=None, **kwargs):
        commits = commits or [commit(title)]
        return flat(self.section("💥 Risk & Rollback", commits, title=title, body="", **kwargs))

    def test_it_says_where_it_takes_effect_and_what_a_revert_leaves(self):
        text = self.risk("build(deps): bump actions/checkout from 4.1.0 to 4.2.0")
        self.assertIn("- It takes effect when it merges into `Development`.", text)
        self.assertIn("- It changes workflows that run with this repository's token", text)
        self.assertIn("- Steps after it merges: none that this workflow can see.", text)
        self.assertIn(
            "- To undo it, revert the commit it lands as. A revert does not undo what its "
            "workflows did while it was merged. Dependabot may open the update again",
            text,
        )

    def test_a_dependency_in_a_file_it_does_not_know_is_still_called_out(self):
        title = "build(deps): bump a from 4.1.0 to 4.2.0"
        text = self.risk(title, file="gradle/libs.versions.toml")
        self.assertIn(
            "- It changes a dependency, in a file this workflow does not know by name.", text
        )
        self.assertNotIn("changes no file this workflow knows", text)
        # A change that is no dependency update keeps the plain sentence.
        text = self.risk("docs: fix a typo", login="some-bot[bot]", file="README.md")
        self.assertIn(
            "- It changes no file this workflow knows as a dependency, workflow, ownership or "
            "secret file.",
            text,
        )

    def test_it_knows_each_lockfile_size_label_leaves_out_and_each_pin(self):
        known = next(
            re.compile(ast.literal_eval(node.value.args[0]))
            for node in ast.walk(ast.parse(script()))
            if isinstance(node, ast.Assign)
            and getattr(node.targets[0], "id", "") == "dependency_files"
        )
        out = subprocess.run(
            ["yq", "--output-format=json", ".", str(TRIAGE)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        lockfiles = json.loads(out)["on"]["workflow_call"]["inputs"]["lockfiles"]["default"].split()
        self.assertIn("package-lock.json", lockfiles)
        pins = [
            "Dockerfile",
            "Containerfile",
            "app.Containerfile",
            "rust-toolchain",
            "rust-toolchain.toml",
            ".devcontainer/devcontainer-lock.json",
            ".devcontainer-lock.json",
        ]
        for name in lockfiles + pins:
            with self.subTest(name):
                self.assertRegex(name, known)
        # Each also holds settings that are no dependency, and a bot may change those alone.
        for name in (".devcontainer/devcontainer.json", "deno.json", "flake.nix"):
            with self.subTest(name):
                self.assertNotRegex(name, known)

    def test_a_minor_update_is_not_called_safe_outright(self):
        text = self.risk("build(deps): bump a from 4.1.0 to 4.2.0", file="package.json")
        self.assertIn(
            "It holds a minor or patch update, from 4.1.0 to 4.2.0, which Semantic Versioning "
            "does not allow to break, if the project follows it.",
            text,
        )
        self.assertNotIn("should not break anything", text)

    def test_a_major_update_named_after_a_minor_one_is_still_major(self):
        text = self.risk("build(deps): bump a from 1.0.0 to 1.1.0 and b from 2.0.0 to 3.0.0")
        self.assertIn("It holds a major update, from 2.0.0 to 3.0.0, which Semantic", text)

    def test_a_minor_jump_before_one_is_major(self):
        self.assertIn("major update, from 0.3.0 to 0.4.0", self.risk("bump a from 0.3.0 to 0.4.0"))

    def test_a_bump_between_commit_hashes_is_no_version_jump(self):
        text = self.risk("build(deps): bump actions/x from 11bd719 to 08c6903")
        self.assertNotIn("Semantic Versioning", text)
        self.assertNotIn("update, from", text)

    def test_a_breaking_title_without_a_footer_says_none_says_what_breaks(self):
        text = self.risk("feat(deps)!: drop the old client")
        self.assertIn(
            "Its title marks it as a breaking change, but no commit carries a `BREAKING CHANGE:` "
            "footer saying what breaks.",
            text,
        )

    def test_a_breaking_footer_is_pointed_to(self):
        message = "feat(deps)!: drop the old client\n\nBREAKING CHANGE: the old client is gone"
        text = self.risk("feat(deps)!: drop the old client", commits=[commit(message)])
        self.assertIn("It is marked as a breaking change, and Footers says what breaks.", text)


ABOVE = "A note from a person, above the layout."
BELOW = "A note from a person, below the layout."
START = "<!-- Laid out by Daily Upkeep's Bot pull requests job at "
END = "<!-- End of the Bot Pull Requests layout."
NOTES = "<!-- The bot's own notes."
# A refusal from GitHub, on two lines, so the warning that names it has a break to escape.
REFUSAL = "gh: Validation Failed (HTTP 422)\nbody is too long (maximum is 65536 characters)\n"
# What gh says when the token may not write pull requests.
DENIED = "gh: Resource not accessible by integration (HTTP 403)\n"


def dependabot_pull(number, body, sha):
    return {
        "number": number,
        "title": "build(deps): 📦 bump actions/checkout from 4.1.0 to 4.2.0",
        "body": body,
        "user": {"login": "dependabot[bot]", "type": "Bot"},
        "head": {"sha": sha},
        "base": {"ref": "Development"},
        "created_at": "2026-01-01T00:00:00Z",
    }


def written(result, number):
    """The description the step sent for this pull request, or None."""
    for args in result.calls:
        if "PATCH" in args and f"repos/owner/repo/pulls/{number}" in args:
            return json.loads(args[-1])["body"]
    return None


@needs_yq
class LaidOutAgain(unittest.TestCase):
    """The whole step, run through the fake gh with each open pull request it is given."""

    def setUp(self):
        self.script, _ = step("daily-upkeep.yml", "bot-pull-requests", "Lay out bot pull requests")

    def lay_out(self, *pulls, routes=()):
        """Runs the step over these open pull requests, each a bump of actions/checkout. Routes
        given here answer before the usual ones."""
        return run(
            self.script,
            {
                "REPOSITORY": "owner/repo",
                "SERVER": "https://github.com",
                "OWNER": "owner",
                "BOTS": "",
                "CHECK_RUN_ID": "99",
            },
            [
                *routes,
                route(r"^repos/owner/repo$", {"has_pull_requests": True}),
                route(r"/contents/\.github/pull_request_template\.md$", TEMPLATE.read_text()),
                route(r"/pulls\?state=open", [list(pulls)]),
                route(r"/check-runs", [{"check_runs": [{"id": 1, "name": "lint", "app": {}}]}]),
                route(r"/pulls/\d+/commits", [[bump("actions/checkout", "4.1.0", "4.2.0")]]),
                route(r"/pulls/\d+/files", [[{"filename": ".github/workflows/ci.yml"}]]),
                route(r"/pulls/\d+$", method="PATCH"),
            ],
        )

    def test_validation_names_every_check_but_this_job_s_own(self):
        own = {"id": 99, "name": "upkeep / Bot pull requests", "app": {"slug": "github-actions"}}
        first = [
            {"id": 1000 + n, "name": f"check {n:03}", "app": {"slug": "github-actions"}}
            for n in range(100)
        ]
        last = {"id": 2000, "name": "on the second page", "app": {"slug": "some-app"}}
        pages = [{"check_runs": [own, *first[:99]]}, {"check_runs": [first[99], last]}]
        result = self.lay_out(
            dependabot_pull(5, DEPENDABOT_BODY, "a" * 64), routes=[route(r"/check-runs", pages)]
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("GET", "--paginate"), result.calls)
        text = written(result, 5)
        self.assertIn(
            "\n- Pending on `aaaaaaaaaaaa`: `check 000`, its checks list shows the result\n", text
        )
        self.assertIn("\n- Pending on `aaaaaaaaaaaa`: `on the second page`, ", text)
        # A line for each: 99 on the first page but its own, and two more. Its own would make 102.
        self.assertEqual(text.count("\n- Pending on `aaaaaaaaaaaa`: "), 101)
        self.assertNotIn("upkeep / Bot pull requests", text)

    def test_new_commits_keep_what_a_person_wrote_above_and_below_the_layout(self):
        first = written(self.lay_out(dependabot_pull(5, DEPENDABOT_BODY, "a" * 64)), 5)
        edited = f"{ABOVE}\n\n{first}\n\n{BELOW}"
        result = self.lay_out(dependabot_pull(5, edited, "b" * 64))
        self.assertEqual(result.code, 0, result.log)
        again = written(result, 5)
        self.assertTrue(again.startswith(f"{ABOVE}\n\n{START}{'b' * 64}. -->"), again[:200])
        self.assertTrue(again.endswith(f"\n\n{BELOW}"), again[-200:])
        self.assertEqual(again.count(START), 1)
        self.assertEqual(again.count(END), 1)
        # The bot's own notes are laid out again once, from the folded block that held them.
        self.assertEqual(again.count("Bumps [actions/checkout](https://github.com/"), 1)

    def test_a_layout_from_before_the_end_marker_keeps_what_is_above_it(self):
        # Before the end marker, the layout ran to the end of the description, so all of it
        # below the first marker is laid out again.
        old = (
            f"{ABOVE}\n\n{START}{'a' * 64}. -->\n\n## 📝 Summary\n\nThe old summary.\n\n"
            f"<details>\n<summary>Dependabot's notes</summary>\n\n{DEPENDABOT_BODY}\n\n"
            "</details>\n"
        )
        result = self.lay_out(dependabot_pull(5, old, "b" * 64))
        self.assertEqual(result.code, 0, result.log)
        again = written(result, 5)
        self.assertTrue(again.startswith(f"{ABOVE}\n\n{START}{'b' * 64}. -->"), again[:200])
        self.assertNotIn("The old summary.", again)
        self.assertEqual(again.count("Bumps [actions/checkout](https://github.com/"), 1)
        self.assertTrue(again.endswith("stays. -->"), again[-200:])

    def test_a_description_that_leaves_out_only_footers_is_the_bot_s_own(self):
        # The template says to delete Footers when it holds no line, and no other section.
        sections = ("📝 Summary", "🔗 Linked Work", "✅ Validation", "💥 Risk & Rollback")
        filled = "\n\n".join(f"## {section}\n\nThe agent's own words." for section in sections)
        short = filled.split("\n\n## 💥")[0]
        result = self.lay_out(
            dependabot_pull(5, filled, "a" * 64), dependabot_pull(6, short, "b" * 64)
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertIsNone(written(result, 5))
        self.assertIn("#5: its bot filled in the template itself, so it stays.", result.log)
        self.assertIsNotNone(written(result, 6))

    def test_a_layout_at_its_head_commit_stays(self):
        first = written(self.lay_out(dependabot_pull(5, DEPENDABOT_BODY, "a" * 64)), 5)
        result = self.lay_out(dependabot_pull(5, first, "a" * 64))
        self.assertEqual(result.code, 0, result.log)
        self.assertIsNone(written(result, 5))
        self.assertIn("#5: laid out already at aaaaaaaaaaaa, so it stays.", result.log)

    def test_a_layout_from_before_the_validation_list_is_laid_out_again(self):
        # Laid out at its head commit, but with the checks as bullets, as before the table, or
        # in a table, as before the list.
        bullets = (
            "- This check runs against it on this pull request, and its checks list shows each "
            "result: `lint`."
        )
        table = (
            "| Check | Result | Ran on |\n| :--- | :--- | :--- |\n"
            "| `lint` | Pending: its checks list shows the result | aaaaaaaaaaaa |"
        )
        lint, _ = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )
        commits = [route(r"/pulls/7/commits", listed_commits(("e" * 64, "feat(a): ✅ b\n\nWhy.")))]
        for evidence in (bullets, table):
            with self.subTest(evidence=evidence):
                old = (
                    f"{START}{'a' * 64}. -->\n\n## 📝 Summary\n\nBumps it.\n\n"
                    f"## ✅ Validation\n\n{evidence}\n\n"
                    "Not verified: whatever these checks do not cover.\n\n"
                    "## 💥 Risk & Rollback\n\n- It takes effect when it merges.\n\n"
                    f"<details>\n<summary>Dependabot's notes</summary>\n\n{DEPENDABOT_BODY}\n\n"
                    "</details>\n"
                )
                result = self.lay_out(dependabot_pull(5, old, "a" * 64))
                self.assertEqual(result.code, 0, result.log)
                self.assertIn(
                    "#5: its Validation section is not a list, so it is laid out again.",
                    result.log,
                )
                again = written(result, 5)
                self.assertTrue(again.startswith(f"{START}{'a' * 64}. -->"), again[:200])
                self.assertIn(
                    "\n- Pending on `aaaaaaaaaaaa`: `lint`, its checks list shows the result\n",
                    again,
                )
                self.assertNotIn("- This check runs", again)
                self.assertNotIn("| Check |", again)
                self.assertEqual(again.count("Bumps [actions/checkout](https://github.com/"), 1)
                checked = run(lint, {**LINT, "COMMITS": "1", "BODY": old}, commits)
                self.assertEqual(checked.code, 1, checked.log)
                # The new layout passes with no warning.
                checked = run(lint, {**LINT, "COMMITS": "1", "BODY": again}, commits)
                self.assertEqual(checked.code, 0, checked.log)
                self.assertNotIn("::", checked.log)

    def test_the_notes_are_found_by_their_comment_whatever_the_fold_s_summary_says(self):
        first = written(self.lay_out(dependabot_pull(5, DEPENDABOT_BODY, "a" * 64)), 5)
        self.assertIn(f"<summary>Dependabot's notes</summary>\n\n{NOTES}", first)
        # The fold names the bot otherwise, as a person or a later release may write it.
        edited = first.replace("Dependabot's notes</summary>", "dependabot[bot]'s notes</summary>")
        result = self.lay_out(dependabot_pull(5, edited, "b" * 64))
        self.assertEqual(result.code, 0, result.log)
        again = written(result, 5)
        self.assertTrue(again.startswith(f"{START}{'b' * 64}. -->"), again[:200])
        self.assertEqual(again.count("Bumps [actions/checkout](https://github.com/"), 1)
        self.assertEqual(again.count(NOTES), 1)

    def test_notes_that_cannot_be_found_leave_the_description_as_it_is(self):
        # A layout from before the comment, whose fold no longer names the bot as the job does.
        old = (
            f"{START}{'a' * 64}. -->\n\n## 📝 Summary\n\nThe old summary.\n\n"
            f"<details>\n<summary>Notes</summary>\n\n{DEPENDABOT_BODY}\n\n</details>\n"
        )
        result = self.lay_out(
            dependabot_pull(5, old, "b" * 64), dependabot_pull(6, DEPENDABOT_BODY, "c" * 64)
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertIsNone(written(result, 5), "it was laid out again without the bot's notes")
        self.assertIn(
            "::warning title=Bot pull requests::#5 was not laid out again: the bot's notes cannot "
            "be found, since its fold holds neither the comment that opens them nor the summary "
            "'Dependabot's notes'.",
            result.log,
        )
        self.assertIsNotNone(written(result, 6))

    def test_a_layout_with_no_notes_is_laid_out_again(self):
        # A bot that writes no description gets no fold, so there are no notes to find.
        first = written(self.lay_out(dependabot_pull(5, "", "a" * 64)), 5)
        self.assertNotIn("<details>", first)
        result = self.lay_out(dependabot_pull(5, first, "b" * 64))
        self.assertEqual(result.code, 0, result.log)
        again = written(result, 5)
        self.assertTrue(again.startswith(f"{START}{'b' * 64}. -->"), again[:200])
        self.assertNotIn("<details>", again)

    def test_notes_too_long_for_github_are_cut_at_a_line_to_fit(self):
        # Notes the bot could write, under GitHub's limit alone but over it with the layout.
        lines = "\n".join(f"- Change {i:03}: " + "x" * 60 for i in range(870))
        notes = f"{DEPENDABOT_BODY}\n\n{lines}"
        self.assertLess(len(notes), 65536)
        result = self.lay_out(dependabot_pull(5, notes, "a" * 64))
        self.assertEqual(result.code, 0, result.log)
        again = written(result, 5)
        self.assertLessEqual(len(again), 65536)
        self.assertIn("Bumps [actions/checkout](https://github.com/", again)
        # Cut after a whole line, saying so, with the rest of the layout after the notes.
        self.assertRegex(again, r"- Change \d{3}: x{60}\n\n_Cut here to fit GitHub's limit")
        self.assertIn(
            "edit history keeps all of Dependabot's notes._\n\n</details>\n\n## 🧾", again
        )
        self.assertTrue(again.endswith("stays. -->"), again[-200:])

    def test_notes_of_several_bytes_a_character_are_sent_whole(self):
        # Within GitHub's limit in characters, but past the 128 KiB one argument may hold.
        lines = "\n".join(f"- Change {i:03}: " + "🐛" * 60 for i in range(600))
        notes = f"{DEPENDABOT_BODY}\n\n{lines}"
        self.assertLess(len(notes), 65536)
        self.assertGreater(len(notes.encode()), 131072)
        result = self.lay_out(dependabot_pull(5, notes, "a" * 64))
        self.assertEqual(result.code, 0, result.log[-500:])
        self.assertIn(notes, written(result, 5))

    def test_a_cut_inside_the_bot_s_html_closes_it_before_the_footers(self):
        # Release notes as Dependabot writes them, in a fold, a quote and a list, cut to fit.
        items = "\n".join(
            f"<li>Change {i:04} by a contributor in a pull request</li>" for i in range(1160)
        )
        notes = (
            "Bumps [actions/checkout](https://github.com/actions/checkout) from 4.1.0 to 4.2.0.\n"
            "<details>\n<summary>Release notes</summary>\n<blockquote>\n<h2>v4.2.0</h2>\n"
            f"<ul>\n{items}\n</ul>\n</blockquote>\n</details>"
        )
        self.assertLess(len(notes), 65536)
        result = self.lay_out(dependabot_pull(5, notes, "a" * 64))
        self.assertEqual(result.code, 0, result.log)
        again = written(result, 5)
        self.assertLessEqual(len(again), 65536)
        self.assertIn("_Cut here to fit GitHub's limit", again)
        # The Footers, and the end marker after them, stay outside the folded notes.
        folded = again[: again.index("## 🧾 Footers")]
        for tag in ("details", "blockquote", "ul", "li"):
            self.assertEqual(folded.count(f"<{tag}>"), folded.count(f"</{tag}>"), tag)
        self.assertEqual(sum(line.startswith("```") for line in folded.splitlines()) % 2, 0)

    def test_a_cut_inside_a_code_fence_closes_it_before_the_footers(self):
        code = "\n".join(f"line {i:04}: " + "x" * 60 for i in range(900))
        notes = f"{DEPENDABOT_BODY}\n\n```text\n{code}\n```"
        self.assertLess(len(notes), 65536)
        result = self.lay_out(dependabot_pull(5, notes, "a" * 64))
        self.assertEqual(result.code, 0, result.log)
        again = written(result, 5)
        self.assertLessEqual(len(again), 65536)
        self.assertIn("_Cut here to fit GitHub's limit", again)
        folded = again[: again.index("## 🧾 Footers")]
        self.assertEqual(sum(line.startswith("```") for line in folded.splitlines()) % 2, 0)

    def test_a_refused_description_is_warned_of_and_the_rest_are_laid_out(self):
        refused = route(r"/pulls/5$", method="PATCH", status=1, stderr=REFUSAL)
        result = self.lay_out(
            dependabot_pull(5, DEPENDABOT_BODY, "a" * 64),
            dependabot_pull(6, DEPENDABOT_BODY, "b" * 64),
            routes=[refused],
        )
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(
            "::warning title=Bot pull requests::#5 was not laid out: gh: Validation Failed "
            "(HTTP 422)%0Abody is too long (maximum is 65536 characters)\n",
            result.log,
        )
        self.assertNotIn("#5: laid out in the template.", result.log)
        self.assertIn("#6: laid out in the template.", result.log)
        self.assertIsNotNone(written(result, 6))
        self.assertTrue(result.summary.strip(), "no summary was written")
        self.assertIn(
            "::error title=Bot pull requests::Not laid out, as GitHub refused the update: #5.",
            result.log,
        )

    def test_refused_updates_fail_the_job_once_every_pull_request_is_tried(self):
        # A caller that grants only pull-requests: read, so GitHub refuses every update.
        denied = route(r"/pulls/\d+$", method="PATCH", status=1, stderr=DENIED)
        result = self.lay_out(
            dependabot_pull(5, DEPENDABOT_BODY, "a" * 64),
            dependabot_pull(6, DEPENDABOT_BODY, "b" * 64),
            routes=[denied],
        )
        self.assertEqual(result.code, 1, result.log)
        self.assertTrue(result.called("PATCH", "repos/owner/repo/pulls/5"), result.calls)
        self.assertTrue(result.called("PATCH", "repos/owner/repo/pulls/6"), result.calls)
        self.assertIn(
            "::error title=Bot pull requests::Not laid out, as GitHub refused the update: #5, #6.",
            result.log,
        )


if __name__ == "__main__":
    unittest.main()
