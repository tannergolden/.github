"""semver-label.py: the label a pull request's files and title call for, and how the Semver label
job of Pull Request Triage sets it, run over a made-up repository with a fake gh."""

import importlib.util
import json
import re
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from fake_gh import HOSTILE, git, needs_yq, route, run, step
from workflow_files import Context, read, runs

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = "pull-request-triage.yml"
SCRIPT = ROOT / ".github" / "scripts" / "semver-label.py"
spec = importlib.util.spec_from_file_location("semver_label", SCRIPT)
semver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(semver)

SETTINGS = {
    "not-shipped": ["docs/*", "tests/*", ".github/workflows/.github-*.yml", "README.md"],
    "offers": ["forms/*", "guides/*"],
    "version-files": ["package.json"],
}
CALLED = """# What it does
on:
  workflow_call:
    inputs:
      size: {type: string}
permissions: {}
jobs:
  check:
    name: Check
    runs-on: ubuntu-24.04
    steps:
      - run: |
          # A note
          python3 - <<'PY'
          # Another note
          print("a")
          PY
"""
SHARED = ".github/workflows/check.yml"
PYTHON = '#!/usr/bin/env python3\n"""What it does"""\n# A note\nprint("a")  # b\n'


@needs_yq
class Rules(unittest.TestCase):
    """work_out(): the label for the changed files and the title."""

    def work_out(self, files, title="chore: 🔧 a", settings=None):
        """The label's last word and the problem with the title, for {path: (before, after)}, each
        a text, a (mode, text) or None."""

        def side(value):
            mode, text = value if isinstance(value, tuple) else ("100644", value)
            return None if text is None else (mode, text.encode())

        found = {path: tuple(side(value) for value in sides) for path, sides in files.items()}
        with mock.patch.object(semver, "contents", lambda side: side[1]):
            chosen = SETTINGS if settings is None else settings
            label, _, problem, rows = semver.work_out(chosen, found, title)
        self.assertEqual([path for path, _ in rows], sorted(files))
        return label.removeprefix("semver: "), problem

    def judge(self, cases):
        """Each case is a name, the files, the title, the label and part of the problem or None."""
        for name, files, title, label, problem in cases:
            with self.subTest(name):
                got, said = self.work_out(files, title)
                self.assertEqual(got, label)
                if problem is None:
                    self.assertIsNone(said)
                else:
                    self.assertIn(problem, said or "")

    def test_what_ships_and_the_title_give_the_label(self):
        ships, docs = {"src/a.js": ("a", "b")}, {"docs/a.md": ("a", "b")}
        self.judge(
            [
                ("a page about the work", docs, "docs: 📝 a", "none", None),
                ("a fix to what ships", ships, "fix(x): 🐛 a", "patch", None),
                ("a chore that ships", ships, "chore: 🔧 a", "patch", None),
                ("a feature", ships, "feat(x): ✨ a", "minor", None),
                ("a feature marked breaking", ships, "feat(x)!: ✨ a", "minor", None),
                ("one file that ships is enough", {**ships, **docs}, "docs: 📝 a", "patch", None),
                ("a title of no known form", ships, "Update a.js", "patch", None),
                ("a feat that ships nothing", docs, "feat: ✨ a", "none", "A feat title says"),
                ("a fix that ships nothing", docs, "fix: 🐛 a", "none", "A fix title says"),
                ("a perf that ships nothing", docs, "perf: ⚡ a", "none", "A perf title says"),
                ("nothing changed", {}, "chore: 🔧 a", "none", None),
            ]
        )

    def test_something_added_for_others_is_a_minor_and_needs_a_feat(self):
        form, page = {"forms/a.yml": (None, "a")}, {"guides/a.md": (None, "a")}
        self.judge(
            [
                ("an added form", form, "feat: ✨ a", "minor", None),
                ("an added form as a fix", form, "fix: 🐛 a", "minor", "must be a feat."),
                ("an added page", page, "docs: 📝 a", "minor", None),
                ("an added page as a fix", page, "fix: 🐛 a", "minor", "a feat or docs."),
                ("a changed form", {"forms/a.yml": ("a", "b")}, "fix: 🐛 a", "patch", None),
                ("a removed form", {"forms/a.yml": ("a", None)}, "fix: 🐛 a", "patch", None),
            ]
        )

    def test_a_called_workflow_is_read_for_what_it_adds(self):
        def change(old, new):
            self.assertEqual(CALLED.count(old), 1, old)
            return {SHARED: (CALLED, CALLED.replace(old, new))}

        new_job = CALLED + "  more:\n    runs-on: ubuntu-24.04\n    steps: [{run: a}]\n"
        own = CALLED.replace("workflow_call:\n    inputs:\n      size: {type: string}", "push:")
        inputs = "      size: {type: string}\n"
        more = inputs + "      b: {type: string}\n"
        output = inputs + "    outputs:\n      b: {value: c}\n"
        secret = inputs + "    secrets:\n      token: {required: false}\n"
        self.judge(
            [
                ("a workflow", {SHARED: (None, CALLED)}, "feat: ✨ a", "minor", None),
                ("now callable", {SHARED: (own, CALLED)}, "feat: ✨ a", "minor", None),
                ("not callable", {SHARED: (None, own)}, "ci: 👷 a", "patch", None),
                ("an input", change(inputs, more), "fix: 🐛 a", "minor", "must be a feat."),
                ("an output", change(inputs, output), "feat: ✨ a", "minor", None),
                ("a secret", change(inputs, secret), "feat: ✨ a", "minor", None),
                ("a check", {SHARED: (CALLED, new_job)}, "feat: ✨ a", "minor", None),
                (
                    "a renamed check",
                    change("name: Check", "name: Test"),
                    "fix: 🐛 a",
                    "patch",
                    None,
                ),
                ("a renamed job ID", change("  check:", "  test:"), "fix: 🐛 a", "patch", None),
                ("a changed step", change('print("a")', 'print("b")'), "fix: 🐛 a", "patch", None),
            ]
        )

    def test_only_comments_count_for_nothing_in_workflows_and_python(self):
        own = ".github/workflows/own.yml"
        text = 'echo "\n# not a comment"\n'
        script = f"on: push\njobs: {{a: {{steps: [{{run: {json.dumps(text)}}}]}}}}\n"
        self.judge(
            [
                (
                    f"{path}: {old!r}",
                    {path: (body, body.replace(old, new))},
                    "ci: 👷 a",
                    label,
                    None,
                )
                for path, body, old, new, label in (
                    (SHARED, CALLED, "# What it does", "# What it is for", "none"),
                    (SHARED, CALLED, "# A note", "# A longer note", "none"),
                    (SHARED, CALLED, "# Another note", "# One more", "none"),
                    (SHARED, CALLED, "{type: string}", "{type: 'string'}", "none"),
                    (own, script, "not a comment", "b", "patch"),
                    ("a.py", PYTHON, "# A note\n", "", "none"),
                    ("a.py", PYTHON, "  # b", "", "none"),
                    ("a.py", PYTHON, "What it does", "What it is for", "patch"),
                    ("a.py", PYTHON, "python3", "python3 -I", "patch"),
                    ("a.py", "a (\n# b", "# b", "# c", "patch"),
                    ("a.sh", "# a\nb\n", "# a", "# c", "patch"),
                    ("action.yml", "# a\nb: c\n", "# a", "# d", "patch"),
                )
            ]
        )

    def test_the_mode_and_the_version_alone(self):
        old = '{\n  "version": "1.2.3",\n  "a": "1.2.3"\n}\n'
        version = old.replace('"version": "1.2.3"', '"version": "1.3.0-rc.1"')
        self.judge(
            [
                ("a mode", {"a.py": (PYTHON, ("100755", PYTHON))}, "fix: 🐛 a", "patch", None),
                ("the version", {"package.json": (old, version)}, "chore: 🔧 a", "none", None),
                (
                    "a dependency",
                    {"package.json": (old, old.replace('"a": "1.2.3"', '"a": "2.0.0"'))},
                    "build: 📦 a",
                    "patch",
                    None,
                ),
                ("a version elsewhere", {"b.json": (old, version)}, "chore: 🔧 a", "patch", None),
            ]
        )

    def test_without_settings_only_github_s_and_the_editor_s_files_ship_nothing(self):
        for path, label in (
            (".github/dependabot.yml", "none"),
            (".github/workflows/own.yml", "none"),
            ("AGENTS.md", "none"),
            ("README.md", "patch"),
            ("docs/a.md", "patch"),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.work_out({path: ("a: 1", "a: 2")}, settings={})[0], label)

    def test_a_workflow_that_cannot_be_read_stops_it(self):
        with self.assertRaises(semver.Unreadable) as stopped:
            self.work_out({SHARED: (CALLED, "on: [")})
        self.assertEqual(stopped.exception.args[0], SHARED)
        # One the base held so is a change that fixes it.
        self.assertEqual(self.work_out({SHARED: ("on: [", CALLED)}, "feat: ✨ a"), ("minor", None))

    def test_this_repository_s_own_settings_name_what_it_ships(self):
        settings = semver.parse((ROOT / semver.SETTINGS).read_bytes(), semver.SETTINGS)
        self.assertLessEqual(set(settings), {"not-shipped", "offers", "version-files"})
        for path, ships in (
            (f".github/workflows/{WORKFLOW}", True),
            (".github/scripts/semver-label.py", True),
            (".github/SECURITY.md", True),
            (".github/workflows/.github-pull-request.yml", False),
            ("docs/distribution/Pull-Request-Triage.md", False),
            ("tests/test_semver_label.py", False),
        ):
            with self.subTest(path=path):
                self.assertTrue(path.startswith("docs/") or (ROOT / path).exists())
                self.assertEqual(not semver.matches(path, settings["not-shipped"]), ships)


LABELED = r"/issues/7/labels\?per_page=100$"
EVENTS = r"/issues/7/events\?per_page=100$"
PULL = "[#7](https://github.com/owner/repo/pull/7)"


def event(who, label, kind="labeled"):
    return {"event": kind, "actor": {"login": who}, "label": {"name": f"semver: {label}"}}


@needs_yq
class Job(unittest.TestCase):
    """The job's step over a made-up pull request, and the job around it."""

    @classmethod
    def setUpClass(cls):
        cls.job = read(ROOT / ".github" / "workflows" / WORKFLOW)["jobs"]["pr-semver"]
        script, cls.step_env = step(WORKFLOW, "pr-semver", "Label by what the changed files ship")
        cls.script = script.replace(
            "python3 -I .semver-workflow/.github/scripts/semver-label.py",
            f"{sys.executable} -I {SCRIPT}",
        )

    def label(self, files, current=(), events=(), *routes, **env):
        """Runs the step where the pull request changes these files: {path: text}."""
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)

            def commit(contents):
                for path, text in contents.items():
                    (folder / path).parent.mkdir(parents=True, exist_ok=True)
                    (folder / path).write_text(text, encoding="utf-8")
                git(folder, "add", "-A")
                git(folder, "commit", "-q", "--allow-empty", "-m", "a")

            git(folder, "init", "-q", "-b", "main")
            commit({"src/a.js": "a", ".github/versioning.yml": json.dumps(SETTINGS)})
            git(folder, "checkout", "-q", "-b", "topic")
            commit(files)
            head = git(folder, "rev-parse", "HEAD").strip()
            git(folder, "checkout", "-q", "main")
            # What only the base holds is no change of the pull request's.
            commit({"src/base.js": "b"})
            git(folder, "merge", "-q", "--no-ff", "-m", "b", "topic")
            result = run(
                self.script,
                {
                    "REPOSITORY": "owner/repo",
                    "NUMBER": "7",
                    "TITLE": "fix(x): 🐛 a",
                    "AUTHOR_TYPE": "User",
                    "HEAD_REF": "fix/x",
                    "HEAD_SHA": head,
                    "HEAD_REPOSITORY": "owner/repo",
                    "READ_ONLY": "false",
                    "LONG_LIVED": "Experimental, Development, Preview, Release",
                    **env,
                },
                [
                    *routes,
                    route(LABELED, [{"name": name} for name in current]),
                    route(EVENTS, [list(events)]),
                    route(r"/collaborators/owner/permission$", {"permission": "admin"}),
                    route(r"/collaborators/helper/permission$", {"permission": "write"}),
                    route(r"/collaborators/", status=1, stderr="gh: Not Found (HTTP 404)"),
                    route(r"^repos/owner/repo/labels/", {}),
                    route(r"/issues/7/labels/", method="DELETE"),
                    route(r"/issues/7/labels$", method="POST"),
                ],
                cwd=folder,
            )
        added, removed = set(), set()
        for call in result.calls:
            path = next((a for a in call if a.startswith("repos/")), "")
            if "POST" in call:
                added |= {a.removeprefix("labels[]=") for a in call if a.startswith("labels[]=")}
            elif "DELETE" in call:
                removed.add(urllib.parse.unquote(path.rsplit("/", 1)[1]))
        return result, added, removed

    def test_these_tests_set_what_the_step_reads(self):
        read_here = set(re.findall(r'env\["(\w+)"\]', SCRIPT.read_text(encoding="utf-8")))
        read_here |= {"REPOSITORY", "NUMBER", "TITLE", "HEAD_REF"}
        self.assertEqual(set(self.step_env) - {"GH_TOKEN"}, read_here)

    def test_the_label_is_set_and_the_summary_says_why(self):
        result, added, removed = self.label({"src/a.js": "b"}, ["semver: minor", "size: small"])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual((added, removed), ({"semver: patch"}, {"semver: minor"}))
        self.assertEqual(
            result.summary,
            f"### ✅ Semver label: `semver: patch`\n\n{PULL} moves the version by "
            f"`semver: patch`.\n\n- **Pull request:** {PULL}\n- **Title:** `fix(x): 🐛 a`\n"
            "- **Worked out:** `semver: patch`, since it changes what ships and adds nothing "
            "others can rely on\n- **Label:** removed `semver: minor`, added `semver: patch`\n\n"
            "<details><summary>1 changed file</summary>\n\n| File | Counts as |\n| --- | --- |\n"
            "| `src/a.js` | counts |\n\n</details>\n",
        )

    def test_a_label_already_right_is_left_as_it_is(self):
        result, added, removed = self.label({"src/a.js": "b"}, ["semver: patch"])
        self.assertEqual((result.code, added, removed), (0, set(), set()))
        self.assertIn("- **Label:** already right\n", result.summary)

    def test_a_title_that_does_not_match_fails_once_the_label_is_set(self):
        result, added, _ = self.label({"docs/a.md": "b"})
        self.assertEqual((result.code, added), (1, {"semver: none"}))
        self.assertIn("::error title=Semver label::A fix title says", result.log)
        self.assertIn("### ❌ Semver label: the title does not match the files\n", result.summary)
        # A bot cannot be asked for another title.
        self.assertEqual(self.label({"docs/a.md": "b"}, AUTHOR_TYPE="Bot")[0].code, 0)

    def test_only_an_administrator_s_label_stands(self):
        for name, events, wanted in (
            ("an administrator's", [event("owner", "major")], "major"),
            (
                "one removed again",
                [event("owner", "major"), event("owner", "major", "unlabeled")],
                "patch",
            ),
            (
                "one a run swapped out",
                [event("owner", "none"), event("github-actions[bot]", "none", "unlabeled")],
                "none",
            ),
            ("the last of two", [event("owner", "none"), event("owner", "minor")], "minor"),
            ("a collaborator's", [event("helper", "major")], "patch"),
            ("a stranger's", [event("nobody", "major")], "patch"),
            ("a bot's", [event("tool[bot]", "major")], "patch"),
        ):
            with self.subTest(name):
                result, added, removed = self.label({"src/a.js": "b"}, ["semver: major"], events)
                self.assertEqual(result.code, 0, result.log)
                right = wanted == "major"
                self.assertEqual(added, set() if right else {f"semver: {wanted}"})
                self.assertEqual(removed, set() if right else {"semver: major"})
                self.assertEqual("**Set by hand:**" in result.summary, wanted != "patch")

    def test_a_promotion_and_a_back_merge_carry_no_label(self):
        for head, kind in (("Development", "promotion"), ("chore/back-merge-1-4-1", "back-merge")):
            with self.subTest(head=head):
                result, added, removed = self.label({}, ["semver: minor"], HEAD_REF=head)
                self.assertEqual((result.code, added, removed), (0, set(), {"semver: minor"}))
                self.assertIn(f"### ➖ Semver label: {kind}, no label\n", result.summary)
                # A fork's branch of that name is a topic branch.
                fork = {"HEAD_REF": head, "HEAD_REPOSITORY": "ada/repo"}
                self.assertEqual(self.label({"src/a.js": "b"}, **fork)[1], {"semver: patch"})

    def test_a_fork_s_run_says_what_it_would_set(self):
        result, added, removed = self.label({"src/a.js": "b"}, READ_ONLY="true")
        self.assertEqual((result.code, added, removed), (0, set(), set()))
        self.assertIn("so it sets no label; it calls for semver: patch.", result.log)
        self.assertIn("- **Label:** `semver: patch`, not set:", result.summary)

    def test_what_it_cannot_read_or_set_stops_it(self):
        missing = route(r"^repos/owner/repo/labels/", status=1, stderr="gh: Not Found (HTTP 404)")
        failed = route(EVENTS, status=1, stderr="gh: Server Error (HTTP 502)")
        change = {"src/a.js": "b"}
        for name, files, routes, env, said in (
            ("no label", change, [missing], {}, "The label 'semver: patch' does not exist here."),
            (
                "a failed call",
                change,
                [failed],
                {},
                "The call GET repos/owner/repo/issues/7/events",
            ),
            ("an old merge", change, [], {"HEAD_SHA": "a" * 40}, "The checkout is not the merge"),
            ("a workflow", {SHARED: "on: ["}, [], {}, f"{SHARED} cannot be read"),
            ("settings", {".github/versioning.yml": "offers: a"}, [], {}, "offers is not a list"),
        ):
            with self.subTest(name):
                result, added, _ = self.label(files, (), (), *routes, **env)
                self.assertEqual((result.code, added), (1, set()), result.log)
                self.assertIn("::error title=Semver label::", result.log)
                self.assertIn(said, result.log)
                self.assertIn("### ❌ Semver label: could not finish\n", result.summary)

    def test_hostile_paths_and_titles_come_out_as_code(self):
        path = "src/a\n::warning title=Injected::<b>|`x` @ada.js"
        result, _, _ = self.label({path: "b"}, TITLE=f"fix(x): 🐛 {HOSTILE}")
        self.assertEqual(result.code, 0, result.log)
        self.assertNotRegex(result.log, r"(?m)^::warning")
        self.assertIn("| ``src/a ::warning title=Injected::<b>\\|`x` @ada.js`` |", result.summary)

    def test_it_runs_on_open_pull_requests_and_never_on_the_schedule(self):
        def github(name, state=None):
            pull = Context(state=state) if state else None
            return Context(event_name=name, event=Context(pull_request=pull or Context()))

        self.assertTrue(runs(self.job["if"], github("pull_request", "open")))
        self.assertFalse(runs(self.job["if"], github("pull_request", "closed")))
        self.assertFalse(runs(self.job["if"], github("schedule")))

    def test_a_changed_label_starts_only_the_label_jobs_and_cancels_nothing(self):
        # A pull request can open and take a label in the same second. Were one run to cancel the
        # other, GitHub could judge the pull request by the cancelled checks.
        caller = read(ROOT / ".github" / "workflows" / ".github-pull-request.yml")
        jobs, every = caller["jobs"], set(caller["jobs"])
        cancels = caller["concurrency"]["cancel-in-progress"]
        self.assertIn(
            "contains(github.event.action, 'label') && '-label'", caller["concurrency"]["group"]
        )
        for action, label, started in (
            ("opened", None, every),
            ("synchronize", None, every),
            ("edited", None, every),
            ("labeled", "semver: major", {"pull-request-triage"}),
            ("unlabeled", "semver: major", {"pull-request-triage"}),
            ("labeled", "dependencies", set()),
        ):
            with self.subTest(action=action, label=label):
                event = Context(
                    action=action, label=Context(name=label), pull_request=Context(state="open")
                )
                github = Context(event_name="pull_request", event=event)
                found = {name for name, job in jobs.items() if runs(job.get("if"), github)}
                self.assertEqual(found, started)
                self.assertEqual(runs(cancels, github), label is None)

    def test_a_failed_setup_step_gives_the_job_its_heading(self):
        last = self.job["steps"][-1]
        ids = [s["id"] for s in self.job["steps"] if "id" in s]
        self.assertEqual(ids, re.findall(r"steps\.(\w+)\.outcome", last["if"]))
        for failed, words in (
            ("checkout", "Checking out the repository"),
            ("source", "Finding the commit this workflow runs from"),
            ("script", "Checking out the label script"),
        ):
            env = {k: "failure" if k == failed.upper() else "success" for k in last["env"]}
            self.assertEqual(
                run(last["run"], env).summary,
                f"### ❌ Semver label: could not finish\n\n{words} failed, so no label was worked "
                "out; the step's log says why.\n",
            )

    def test_the_script_comes_from_the_commit_the_workflow_runs_from(self):
        source = next(s for s in self.job["steps"] if s.get("id") == "source")
        for repository, sha, code in (
            ("owner/repo", "a" * 40, 0),
            ("owner/repo", "b" * 64, 0),
            ("", "a" * 40, 1),
            ("owner/repo", "", 1),
        ):
            env = {"SCRIPT_REPOSITORY": repository, "SCRIPT_SHA": sha}
            self.assertEqual(run(source["run"], env).code, code)


if __name__ == "__main__":
    unittest.main()
