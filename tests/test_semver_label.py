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


ENV = {
    "REPOSITORY": "owner/repo",
    "EVENT": "pull_request",
    "NUMBER": "7",
    "TITLE": "fix(x): 🐛 a",
    "BODY": "",
    "AUTHOR_TYPE": "User",
    "HEAD_REF": "fix/x",
    "HEAD_REPOSITORY": "owner/repo",
    "READ_ONLY": "false",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
}
# Every label is in the repository, and each may be added and removed.
LABELS = [
    route(r"^repos/owner/repo/labels/", {}),
    route(r"/issues/\d+/labels/", method="DELETE"),
    route(r"/issues/\d+/labels$", method="POST"),
]


NO_RELEASE = route(r"/releases/latest$", status=1, stderr="gh: Not Found (HTTP 404)")


def event(who, label, kind="labeled"):
    return {"event": kind, "actor": {"login": who}, "label": {"name": f"semver: {label}"}}


@needs_yq
class Step(unittest.TestCase):
    """What the tests of each event share: the job's step, and a made-up repository."""

    @classmethod
    def setUpClass(cls):
        cls.job = read(ROOT / ".github" / "workflows" / WORKFLOW)["jobs"]["pr-semver"]
        script, cls.step_env = step(WORKFLOW, "pr-semver", "Label by what the changed files ship")
        cls.script = script.replace(
            "python3 -I .semver-workflow/.github/scripts/semver-label.py",
            f"{sys.executable} -I {SCRIPT}",
        )

    def commit(self, folder, files):
        """Commits these files: {path: text}."""
        for path, text in files.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(text, encoding="utf-8")
        git(folder, "add", "-A")
        git(folder, "commit", "-q", "--allow-empty", "-m", "a")

    def start(self, folder):
        git(folder, "init", "-q", "-b", "main")
        self.commit(folder, {"src/a.js": "a", ".github/versioning.yml": json.dumps(SETTINGS)})


class Job(Step):
    """The job on a pull request's own event, and the job around the step."""

    def label(self, files, current=(), events=(), *routes, **env):
        """Runs the step where the pull request changes these files: {path: text}."""
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)

            self.start(folder)
            git(folder, "checkout", "-q", "-b", "topic")
            self.commit(folder, files)
            head = git(folder, "rev-parse", "HEAD").strip()
            git(folder, "checkout", "-q", "main")
            # What only the base holds is no change of the pull request's.
            self.commit(folder, {"src/base.js": "b"})
            git(folder, "merge", "-q", "--no-ff", "-m", "b", "topic")
            result = run(
                self.script,
                {**ENV, "HEAD_SHA": head, **env},
                [
                    *routes,
                    route(LABELED, [{"name": name} for name in current]),
                    route(EVENTS, [list(events)]),
                    route(r"/collaborators/owner/permission$", {"permission": "admin"}),
                    route(r"/collaborators/helper/permission$", {"permission": "write"}),
                    route(r"/collaborators/", status=1, stderr="gh: Not Found (HTTP 404)"),
                    NO_RELEASE,
                    *LABELS,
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
        self.assertIn("so the scheduled run sets the label; it is semver: patch.", result.log)
        self.assertIn("- **Label:** `semver: patch`, left to the scheduled run", result.summary)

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

    def test_it_runs_on_open_pull_requests_and_on_the_schedule(self):
        def github(name, state=None):
            pull = Context(state=state) if state else None
            return Context(event_name=name, event=Context(pull_request=pull or Context()))

        self.assertTrue(runs(self.job["if"], github("pull_request", "open")))
        self.assertFalse(runs(self.job["if"], github("pull_request", "closed")))
        for name in ("schedule", "workflow_dispatch"):
            self.assertTrue(runs(self.job["if"], github(name)))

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


def pull(number, title="fix(x): 🐛 a", head="fix/x", labels=(), repo="owner/repo", merged=None):
    """A pull request as the list gives it. MERGED is the day of November it merged on."""
    at = f"2026-11-{merged or 9:02}T10:00:00Z"
    return {
        "number": number,
        "title": title,
        "head": {"ref": head, "repo": {"full_name": repo} if repo else None},
        "labels": [{"name": name} for name in labels],
        "merged_at": at if merged else None,
        "updated_at": at,
    }


NOTHING = "Users must change: nothing.\n"


@needs_yq
class Breaks(Step):
    """A pull request that takes something from the users of the last release: what counts, what it
    needs from v1.0.0 on, and what it only warns of before."""

    def change(
        self, release, base, files, body=NOTHING, chosen=None, tag="v1.2.0", latest=None, **env
    ):
        """Runs the job's step for a pull request that changes FILES, {path: text, or None for one
        it removes}, where the last release held RELEASE and the pull request's base adds BASE.
        TAG is that release's tag, and LATEST the one GitHub names, where that is another."""
        with tempfile.TemporaryDirectory() as folder:
            origin, clone = Path(folder, "origin"), Path(folder, "clone")
            origin.mkdir()
            self.start(origin)
            self.commit(origin, release)
            git(origin, "tag", "-a", "-m", "a", tag)
            self.commit(origin, {"src/later.js": "a", **base})
            git(origin, "checkout", "-q", "-b", "topic")
            for path in [path for path, text in files.items() if text is None]:
                (origin / path).unlink()
            self.commit(origin, {path: text for path, text in files.items() if text is not None})
            head = git(origin, "rev-parse", "HEAD").strip()
            git(origin, "checkout", "-q", "main")
            git(origin, "merge", "-q", "--no-ff", "-m", "b", "topic")
            # As the job's checkout leaves it: the merge and its parents, and no tag.
            git(folder, "clone", "-q", "--no-tags", "--depth", "2", f"file://{origin}", str(clone))
            events = [event("owner", chosen)] if chosen else []
            result = run(
                self.script,
                {**ENV, "TITLE": "fix(x): 🐛 a", "HEAD_SHA": head, "BODY": body, **env},
                [
                    route(r"/releases/latest$", {"tag_name": latest or tag}),
                    route(LABELED, []),
                    route(EVENTS, [events]),
                    route(r"/collaborators/owner/permission$", {"permission": "admin"}),
                    *LABELS,
                ],
                cwd=clone,
            )
        added = {a for call in result.calls for a in call if a.startswith("labels[]=")}
        return result, "".join(added).removeprefix("labels[]=semver: ")

    RENAMED = CALLED.replace("size:", "width:")
    WIDER = CALLED.replace("      size:", "      width: {type: string}\n      size:")
    CASES = (
        # What it does, what the release held, what the base adds, the change, and what it breaks.
        ("renames an input", {SHARED: CALLED}, {}, {SHARED: RENAMED}, "input 'size' is removed"),
        ("removes a workflow", {SHARED: CALLED}, {}, {SHARED: None}, "is removed or renamed"),
        ("removes a file", {"guides/a.md": "a"}, {}, {"guides/a.md": None}, "is removed or renam"),
        ("the same, not released", {}, {SHARED: CALLED}, {SHARED: RENAMED}, None),
        ("an unreleased file", {}, {"guides/a.md": "a"}, {"guides/a.md": None}, None),
        ("an unreleased input", {SHARED: CALLED}, {SHARED: WIDER}, {SHARED: CALLED}, None),
        # An earlier pull request renamed it, and was asked then.
        ("one already gone", {SHARED: CALLED}, {SHARED: RENAMED}, {SHARED: CALLED + "#"}, None),
        ("a file nobody relies on", {"src/b.js": "a"}, {}, {"src/b.js": None}, None),
        ("a file that never shipped", {"docs/b.md": "a"}, {}, {"docs/b.md": None}, None),
    )

    def test_only_what_the_last_release_held_can_break(self):
        for name, release, base, files, breaks in self.CASES:
            with self.subTest(name):
                title = "docs: 📝 a" if "docs/b.md" in files else "feat(x): ✨ a"
                result, label = self.change(release, base, files, TITLE=title)
                self.assertEqual(result.code, 1 if breaks else 0, result.log)
                self.assertIn("**Last release:** `v1.2.0`", result.summary)
                if breaks:
                    self.assertEqual(label, "minor")
                    self.assertIn(breaks, result.summary)
                    self.assertIn("since it breaks something others rely on", result.summary)
                else:
                    self.assertNotIn("| Verdict |", result.summary)

    def test_taking_a_file_off_the_settings_hides_no_break(self):
        # What shipped with the last release is what its own settings say.
        for settings in ({"not-shipped": ["*"]}, {"offers": []}):
            with self.subTest(settings=settings):
                hidden = {"guides/a.md": None, ".github/versioning.yml": json.dumps(settings)}
                result, label = self.change({"guides/a.md": "a"}, {}, hidden)
                self.assertEqual((result.code, label), (1, "minor"), result.log)
        # The base's settings stand in for a release that has none.
        bare = {"guides/a.md": "a", ".github/versioning.yml": ""}
        again = {".github/versioning.yml": json.dumps(SETTINGS)}
        self.assertEqual(self.change(bare, again, {"guides/a.md": None})[0].code, 1)

    def test_from_v1_a_break_needs_an_answer(self):
        release, files = {SHARED: CALLED}, {SHARED: self.RENAMED}
        reason = "Why.\n\n## ✅ Validation\n\nNot breaking: no caller sets it.\n"
        why = f"Why.\n\n{NOTHING}"
        footer = "Why.\n\nBREAKING CHANGE: size is now width\n"
        fix, bang = "fix(x): 🐛 a", "fix(x)!: 🐛 a"
        feat = {"TITLE": "feat(x): ✨ a"}
        for name, body, title, chosen, code, says in (
            ("no answer", why, feat["TITLE"], None, 1, "start a line of the description's"),
            ("a patch by hand", why, feat["TITLE"], "patch", 1, "has to set 'semver: major'"),
            ("a reason", reason, feat["TITLE"], None, 0, "**Not breaking:** `no caller sets it.`"),
            ("its own mark", footer, "feat(x)!: ✨ a", None, 1, "also takes no breaking mark"),
            ("a mark and a reason", reason, "feat(x)!: ✨ a", None, 1, "takes no breaking mark"),
            ("a major, not said", why, feat["TITLE"], "major", 1, "does not say so"),
            (
                "a major",
                footer,
                "feat(x)!: ✨ a",
                "major",
                0,
                "### ✅ Semver label: `semver: major`",
            ),
        ):
            with self.subTest(name):
                result, _ = self.change(release, {}, files, body, chosen, TITLE=title)
                self.assertEqual(result.code, code, result.log)
                self.assertIn(says, result.summary)
                self.assertIn("input 'size' is removed or renamed` | breaking |", result.summary)
                if code:
                    self.assertIn("Semver label: a breaking change needs an answer", result.summary)
        # A mark alone counts where the change ships, though no file shows what breaks.
        for title, path, by, code in (
            (bang, "src/a.js", "User", 1),
            (fix, "src/a.js", "User", 1),
            ("chore(x)!: 🔧 a", "docs/a.md", "User", 0),
            (fix, "src/a.js", "Bot", 0),
            (bang, "src/a.js", "Bot", 1),
        ):
            with self.subTest(title=title, path=path, by=by):
                result, label = self.change(
                    {}, {}, {path: "b"}, footer, TITLE=title, AUTHOR_TYPE=by
                )
                self.assertEqual(result.code, code, result.log)
                expected = "minor" if code else "none" if path == "docs/a.md" else "patch"
                self.assertEqual(label, expected)

    def test_what_ships_says_what_its_users_must_change(self):
        ships, docs = {"src/a.js": "b"}, {"docs/a.md": "b"}
        docs_title, bang = "docs: 📝 a", "fix(x)!: 🐛 a"
        reason = "## Validation\n\nNot breaking: no caller sets it."
        asks, more = "what the users of v1.2.0 must change. Start a line", "**Users must change:**"
        for name, files, body, env, code, label, says in (
            ("no line", ships, "Why.", {}, 1, "patch", asks),
            ("an empty one", ships, "Users must change:\n\n## Footers", {}, 1, "patch", asks),
            ("nothing", ships, "- Users must change: nothing", {}, 0, "patch", f"{more} `nothing`"),
            ("no line, none needed", docs, "Why.", {"TITLE": docs_title}, 0, "none", "ships"),
            ("something", ships, "Users must change: a", {}, 1, "minor", f"{more} `a`"),
            (
                "something, and nothing ships",
                docs,
                "Users must change: a",
                {"TITLE": docs_title},
                0,
                "none",
                "ships",
            ),
            ("a mark", ships, "BREAKING CHANGE: a", {"TITLE": bang}, 1, "minor", "a major version"),
            ("a reason", ships, reason, {}, 0, "patch", "### ✅"),
            ("a bot", ships, "Users must change: a", {"AUTHOR_TYPE": "Bot"}, 0, "patch", "### ✅"),
        ):
            with self.subTest(name):
                result, got = self.change({}, {}, files, body, **env)
                self.assertEqual((result.code, got), (code, label), result.log)
                self.assertIn(says, result.summary)
                self.assertEqual(asks in result.summary, says == asks)
        # Before v1.0.0 the line is asked for too, and a break it names only warns.
        early = self.change({}, {}, ships, "Why.", tag="v0.9.0")[0]
        self.assertEqual(early.code, 1, early.log)
        self.assertIn("### ❌ Semver label: what its users must change is not said", early.summary)
        told, got = self.change({}, {}, ships, "Users must change: a", tag="v0.9.0")
        self.assertEqual((told.code, got), (0, "minor"), told.log)
        self.assertIn("since it says that its users must change something", told.summary)
        # Untrusted text stays code.
        said = self.change({}, {}, ships, f"Users must change: {HOSTILE}")[0]
        self.assertNotIn("\n::error::", said.summary)

    def test_an_administrator_s_major_still_needs_its_marks(self):
        ships, asks = {"src/a.js": "b"}, "Users must change: a"
        result, _ = self.change({}, {}, ships, asks, "major")
        self.assertEqual(result.code, 1, result.log)
        self.assertIn("the description does not say so", result.summary)
        marked = f"{asks}\n\nBREAKING CHANGE: a"
        result, _ = self.change({}, {}, ships, marked, "major", TITLE="fix(x)!: 🐛 a")
        self.assertEqual(result.code, 0, result.log)

    def test_before_v1_it_only_warns(self):
        for tag, code in (("v0.9.12", 0), ("0.1.0", 0), ("v10.0.1", 1), ("spring", 1)):
            with self.subTest(tag=tag):
                result, label = self.change(
                    {SHARED: CALLED}, {}, {SHARED: self.RENAMED}, tag=tag, TITLE="feat(x): ✨ a"
                )
                self.assertEqual((result.code, label), (code, "minor"), result.log)
                if not code:
                    warned = f"::warning title=Semver label::It breaks something the users of {tag}"
                    self.assertIn(warned, result.log)
                    self.assertIn("- **Breaking:** `It breaks something", result.summary)

    def test_a_changed_default_is_left_to_a_person(self):
        old, new = (
            CALLED.replace("{type: string}", f"{{type: string, default: {size}}}")
            for size in ("small", "'| ::error::large'")
        )
        result, label = self.change({SHARED: old}, {}, {SHARED: new})
        self.assertEqual((result.code, label), (0, "patch"), result.log)
        self.assertIn(
            "::warning title=Semver label::.github/workflows/check.yml: input", result.log
        )
        self.assertIn("| for you to judge |", result.summary)
        self.assertIn("\\| ::error::large", result.summary)

    def test_a_workflow_github_refuses_or_a_missing_tag_stops_it(self):
        broken = CALLED + "  empty:\n"
        result, label = self.change({SHARED: CALLED}, {}, {SHARED: broken}, TITLE="feat(x): ✨ a")
        self.assertEqual((result.code, label), (1, ""), result.log)
        self.assertIn("job 'empty' has nothing under it", result.summary)
        # The base held it so, which the change that mends it cannot be blamed for.
        mended = self.change({SHARED: broken}, {}, {SHARED: self.RENAMED}, TITLE="feat(x): ✨ a")
        self.assertEqual(mended[0].code, 0, mended[0].log)
        result, label = self.change({}, {}, {"src/a.js": "b"}, latest="v9.9.9")
        self.assertEqual((result.code, label), (1, ""), result.log)
        self.assertIn("### ❌ Semver label: could not finish\n\n`git fetch", result.summary)


class ScheduledRun(Step):
    """The job on the schedule, over the open pull requests and those since the last release."""

    def sweep(self, pulls, *routes, released=None, held=None):
        """Runs the step over PULLS, each a pull() and its files, or None for a head GitHub does
        not hold. RELEASED is the day of November the latest release's commit was made, and without
        one there is no release yet. HELD is what that release and each base hold."""
        latest = NO_RELEASE
        if released:
            latest = route(r"/releases/latest$", {"tag_name": "v1.2.0"})
        date = f"2026-11-{released or 1:02}T12:00:00Z"
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            self.start(folder)
            if held:
                self.commit(folder, held)
            git(folder, "tag", "v1.2.0")
            cut = git(folder, "rev-parse", "HEAD").strip()
            for found, files in pulls:
                if files is None:
                    continue
                git(folder, "checkout", "-q", "--detach", cut)
                self.commit(folder, files)
                git(folder, "update-ref", f"refs/pull/{found['number']}/head", "HEAD")
                git(folder, "checkout", "-q", "main")
                git(folder, "merge", "-q", "--squash", f"refs/pull/{found['number']}/head")
                if found["merged_at"]:
                    self.commit(folder, {})
                    found["merge_commit_sha"] = git(folder, "rev-parse", "HEAD").strip()
                else:
                    git(folder, "reset", "-q", "--hard")
            # What only the base holds is no change of a pull request's.
            self.commit(folder, {"src/base.js": "b"})
            for found, _ in pulls:
                found["base"] = {"sha": git(folder, "rev-parse", "HEAD").strip()}
            git(folder, "remote", "add", "origin", str(folder))
            result = run(
                self.script,
                {**ENV, "EVENT": "schedule", "NUMBER": "", "TITLE": "", "HEAD_SHA": ""},
                [
                    *routes,
                    route(
                        r"^repos/owner/repo$", {"has_pull_requests": True, "default_branch": "main"}
                    ),
                    route(r"/pulls\?state=open", [[p for p, _ in pulls if not p["merged_at"]]]),
                    route(
                        r"/pulls\?state=closed.*&page=1$", [p for p, _ in pulls if p["merged_at"]]
                    ),
                    latest,
                    route(r"/commits/v1\.2\.0$", {"commit": {"committer": {"date": date}}}),
                    route(r"/issues/\d+/events", [[]]),
                    *LABELS,
                ],
                cwd=folder,
            )
        self.changed = {}
        for call in result.calls:
            path = next((a for a in call if a.startswith("repos/")), "")
            if "POST" in call or "DELETE" in call:
                mark = "+" if "POST" in call else "-"
                label = (
                    call[-1].removeprefix("labels[]=") if mark == "+" else path.rsplit("/", 1)[1]
                )
                number = int(path.split("/")[4])
                shown = mark + urllib.parse.unquote(label).removeprefix("semver: ")
                self.changed.setdefault(number, set()).add(shown)
        return result

    def test_each_open_one_is_labeled_a_fork_s_included(self):
        ships, docs = {"src/a.js": "b"}, {"docs/a.md": "b"}
        settings = {".github/versioning.yml": json.dumps({"not-shipped": ["src/*", ".github/*"]})}
        result = self.sweep(
            [
                (pull(1, repo="ada/repo"), ships),
                (pull(2, repo=None, head="Development"), ships),
                (pull(3, labels=["semver: patch"]), ships),
                (pull(4, "docs: 📝 a", labels=["semver: patch"]), docs),
                (pull(5, "feat: ✨ a", head="Development", labels=["semver: minor"]), ships),
                (pull(6), {SHARED: "on: ["}),
                (pull(7, "chore: 🔧 a"), {**ships, **settings}),
                (pull(8), docs),
            ]
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            self.changed,
            {
                1: {"+patch"},
                2: {"+patch"},
                4: {"+none", "-patch"},
                5: {"-minor"},
                7: {"+none"},
                8: {"+none"},
            },
        )
        self.assertTrue(result.summary.startswith("### ✅ Semver label: checked 8, 6 changed\n"))
        url = "https://github.com/owner/repo/pull"
        for row in (
            f"| [#1]({url}/1) | added `semver: patch` | `semver: patch`, since it changes",
            f"| [#3]({url}/3) | already right | `semver: patch`, since",
            f"| [#5]({url}/5) | removed `semver: minor` | none: a promotion |\n",
            f"| [#6]({url}/6) | none | `{SHARED}` cannot be read: `",
        ):
            self.assertIn(row, result.summary)

    def test_an_administrator_s_label_stands(self):
        events = route(r"/issues/1/events", [[event("owner", "major")]])
        admin = route(r"/collaborators/owner/permission$", {"permission": "admin"})
        found = [(pull(1, labels=["semver: major"]), {"src/a.js": "b"})]
        result = self.sweep(found, events, admin)
        self.assertEqual(self.changed, {})
        self.assertIn(
            "| already right | `semver: major`, since an administrator set it |", result.summary
        )

    def test_a_merged_one_gains_a_missing_label_and_keeps_one_it_has(self):
        ships = {"src/a.js": "b"}
        result = self.sweep(
            [
                (pull(1, merged=2), ships),
                (pull(2, merged=5), {"src/c.js": "b"}),
                (pull(3, merged=6, labels=["semver: none"]), {"src/d.js": "b"}),
                (pull(4, merged=7, head="Preview"), {"src/e.js": "b"}),
                (pull(5, "docs: 📝 a", merged=8), {"docs/a.md": "b"}),
            ],
            released=3,
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(self.changed, {2: {"+patch"}, 5: {"+none"}})
        self.assertTrue(result.summary.startswith("### ✅ Semver label: checked 2, 2 changed\n"))
        self.assertIn("- **Merged since the latest release:** 4\n", result.summary)
        self.assertIn(
            "- **Latest release:** `v1.2.0`, with what merged from `2026-11-03T12:00:00Z` on\n",
            result.summary,
        )

    def test_one_merged_while_the_release_waited_is_labeled(self):
        first = {"commit": {"committer": {"date": "2026-11-05T09:00:00Z"}}}
        lacks = route(r"/compare/v1\.2\.0\.\.\.main\?per_page=1$", {"commits": [first]})
        found = [(pull(number, merged=number), {f"src/{number}.js": "b"}) for number in (3, 6)]
        result = self.sweep(found, lacks, released=8)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(self.changed, {6: {"+patch"}})

    def test_a_breaking_change_is_a_minor_and_fails_nothing(self):
        breaks = {SHARED: CALLED.replace("size:", "width:")}
        reason = "## Validation\r\n\r\nNot breaking: no caller sets it."
        chore = "chore: 🔧 a"
        gone = {SHARED: CALLED.replace("    inputs:\n      size: {type: string}\n", "")}
        pulls = [
            (pull(1, chore), gone),
            ({**pull(2, chore), "body": reason}, gone),
            ({**pull(3, chore), "body": "BREAKING CHANGE: a"}, {"src/a.js": "b"}),
            (
                {**pull(4, chore), "body": "BREAKING CHANGE: a", "user": {"type": "Bot"}},
                {"src/a.js": "b"},
            ),
            (pull(5, chore, merged=20), breaks),
        ]
        result = self.sweep(pulls, released=10, held={SHARED: CALLED})
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            self.changed,
            {1: {"+minor"}, 2: {"+patch"}, 3: {"+minor"}, 4: {"+patch"}, 5: {"+minor"}},
        )
        self.assertIn("since it breaks something others rely on", result.summary)

    def test_a_head_that_cannot_be_fetched_is_named_and_the_rest_go_on(self):
        ships = {"src/a.js": "b"}
        result = self.sweep([(pull(2), None), (pull(1), ships)])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(self.changed, {1: {"+patch"}})
        self.assertIn("| none | its changes could not be read: `", result.summary)

    def test_with_none_to_label_it_says_so(self):
        self.assertIn("### ➖ Semver label: no pull request to label\n", self.sweep([]).summary)
        off = route(r"^repos/owner/repo$", {"has_pull_requests": False, "default_branch": "main"})
        self.assertIn(
            "### ➖ Semver label: pull requests turned off\n", self.sweep([], off).summary
        )


if __name__ == "__main__":
    unittest.main()
