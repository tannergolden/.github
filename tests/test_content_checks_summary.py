"""Content Checks: the summary each job writes for each outcome. License check and Merge conflict
run as the workflow runs them, with a fake gh. Prose lint runs its steps in a scratch repository:
List the files, the configuration check and the phrase check run for real, markdownlint runs
through a fake docker and the spelling step through a fake typos, and Prettier and lychee, which a
runner downloads, are stood in for by what their steps leave, except where a test runs lychee's
step with stand-ins for its download. Each tool's output is taken from what the pinned tool
prints."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fake_api import needs_yq
from fake_gh import FAKE_SLEEP, HOSTILE, WORKFLOWS, route, run, step

WORKFLOW = "content-checks.yml"

# What the pinned tools print, captured from markdownlint-cli2 v0.24.2, Prettier 3.10.2, typos
# 1.53.0 (with its locale set to en-us) and lychee 0.24.2. Prettier colors its output where CI is
# set, as it is on a runner.
MARKDOWNLINT_PASS = (
    "markdownlint-cli2 v0.24.2 (markdownlint v0.42.2)\n"
    "Finding: :README.md :docs/guide.md\n"
    "Linting: 2 files\n"
    "Summary: 0 issues in 0 files\n"
)
MARKDOWNLINT_FINDINGS = (
    "docs/guide.md:3 error MD032/blanks-around-lists Lists should be surrounded by blank lines"
    ' [Context: "* list item"]\n'
    "docs/guide.md:4:1 error MD004/ul-style Unordered list style"
    " [Expected: asterisk; Actual: dash]\n"
    "README.md:3:31 error MD009/no-trailing-spaces Trailing spaces [Expected: 0 or 2; Actual: 3]\n"
)
PRETTIER_PASS = "Checking formatting...\nAll matched files use Prettier code style!\n"
PRETTIER_FINDINGS = (
    "Checking formatting...\n"
    "[\x1b[31merror\x1b[39m] docs/bad.yml: SyntaxError: Flow sequence in block collection must be"
    " sufficiently indented and end with a ] (2:1)\n"
    "[\x1b[31merror\x1b[39m]   1 | a: [\n"
    "[\x1b[31merror\x1b[39m] > 2 | b: 1\n"
    "[\x1b[33mwarn\x1b[39m] README.md\n"
    "Error occurred when checking code style in the above file.\n"
)
TYPOS_FINDINGS = (
    '{"type":"typo","path":"README.md","line_num":3,"byte_offset":4,"typo":"colour",'
    '"corrections":["color"]}\n'
    '{"type":"typo","path":"docs/colour-name.md","byte_offset":0,"typo":"colour",'
    '"corrections":["color"]}\n'
)
TYPOS_NO_SUGGESTION = (
    '{"type":"typo","path":"README.md","line_num":3,"byte_offset":4,"typo":"zorp",'
    '"corrections":null}\n'
    '{"type":"typo","path":"docs/zorp-name.md","byte_offset":0,"typo":"zorp",'
    '"corrections":null}\n'
)
TYPOS_BROKEN = (
    "TOML parse error at line 1, column 5\n  |\n1 | [bad\n  |     ^\n"
    "unclosed table, expected `]`\n\n"
)
LYCHEE_COUNTS = """# Summary

| Status         | Count |
|----------------|-------|
| 🔍 Total       | {total}     |
| 🔗 Unique      | {total}     |
| ✅ Successful  | {passed}     |
| ⏳ Timeouts    | 0     |
| 🔀 Redirected  | 0     |
| 👻 Excluded    | 0     |
| ❓ Unknown     | 0     |
| 🚫 Errors      | {failed}     |
| ⛔ Unsupported | 0     |
"""
LYCHEE_ERRORS = (
    "\n## Errors per input\n\n### Errors in README.md\n\n"
    "* [ERROR] <file://{root}/docs/missing.md> (at 5:24) | File not found. Check if file exists"
    " and path is correct\n"
    "* [404] <https://example.com/gone> (at 7:1) | Rejected status code: 404 Not Found\n"
)
LYCHEE_BROKEN = "[ERROR] Error while loading config: Cannot load configuration file: lychee.toml\n"
# An error shaped like the one Docker gave a run of this job when Docker Hub refused the pull.
PULL_REFUSED = (
    'Error response from daemon: Get "https://registry-1.docker.io/v2/": denied: Just a moment...\n'
)

FAKE_DOCKER = """
import os, sys
# Each call's command, pull or run, goes to DOCKER_LOG when the test names one, and a run's
# arguments to a file beside it.
log = os.environ.get("DOCKER_LOG")
if log:
    with open(log, "a", encoding="utf-8") as out:
        out.write(sys.argv[1] + "\\n")
if sys.argv[1] == "pull":
    # The first DOCKER_PULL_FAILURES pulls fail, as when Docker Hub refuses them for a while.
    pulls = open(log, encoding="utf-8").read().split().count("pull") if log else 1
    if pulls <= int(os.environ.get("DOCKER_PULL_FAILURES", "0")):
        sys.stderr.write(os.environ.get("DOCKER_PULL_ERR", ""))
        sys.exit(1)
    sys.exit(0)
if log:
    with open(log + ".args", "w", encoding="utf-8") as out:
        out.write("\\n".join(sys.argv[1:]))
sys.stdout.write(os.environ.get("DOCKER_OUT", ""))
sys.stderr.write(os.environ.get("DOCKER_ERR", ""))
sys.exit(int(os.environ.get("DOCKER_STATUS", "0")))
"""

# The spelling step's tools: a python3 whose venv module does nothing, and the venv's pip and
# typos, which print what the test gives and exit as it says. typos keeps the arguments it got.
FAKE_PYTHON = f'[ "$1 $2 $3" = "-I -m venv" ] && exit 0\nexec "{sys.executable}" "$@"\n'
FAKE_TYPOS = (
    'printf "%s\\n" "$@" > "$FAKE_TYPOS/args"\n'
    'cat "$FAKE_TYPOS/out"\ncat "$FAKE_TYPOS/err" >&2\nexit "$TYPOS_STATUS"\n'
)

# The links step's downloads, stood in for: curl and tar do nothing, sha256sum reads the sum it is
# given and passes, and the lychee already in place copies the report the test gives to where
# --output says, then exits as the test says.
FAKE_DOWNLOADS = {"curl": "exit 0\n", "sha256sum": "cat > /dev/null\n", "tar": "exit 0\n"}
FAKE_LYCHEE = (
    'while [ $# -gt 0 ]; do [ "$1" = --output ] && cp "$FAKE_REPORT" "$2"; shift; done\n'
    'exit "$LYCHEE_STATUS"\n'
)
# The Prettier step's node, which prints what the test gives and exits as it says.
FAKE_NODE = 'printf "%s" "$NODE_OUT"\nexit "$NODE_STATUS"\n'

# The configuration step's reason for refusing a package.yaml, after what it found, as the summary
# escapes it.
UNREAD = (
    "\\. Without a YAML parser this check cannot read a package\\.yaml as Prettier does, so it"
    " refuses any that mentions prettier or holds a backslash, even one that lists prettier only as"
    " a dependency\\. Move Prettier's settings to \\.prettierrc\\.json, and a manifest that lists"
    " prettier to package\\.json"
)

FILES = {
    "README.md": "# Title\n\nText.\n",
    "docs/guide.md": "# Guide\n\nText.\n",
    "docs/notes.mdx": "# Notes\n\nText.\n",
    "src/skip.txt": "Not Markdown.\n",
}


def commands(log):
    """The workflow commands a runner would run from a step's log, by name: a line that starts with
    :: once its leading space is trimmed, or one that holds ##[ anywhere. Once stop-commands runs,
    only the token it names runs, which resumes them."""
    ran, token = [], None
    for line in re.split(r"\r\n|\r|\n", log):
        line = line.lstrip()
        if line.startswith("::") and "::" in line[2:]:
            info, data = line[2:].split("::", 1)
        elif "##[" in line and "]" in line.split("##[", 1)[1]:
            info, data = line.split("##[", 1)[1].split("]", 1)
        else:
            continue
        name = info.split(" ", 1)[0]
        if token is None or name == token:
            ran.append(name)
            token = data if name == "stop-commands" else None
    return ran


def job_steps(job):
    """A job's steps as data, read with mikefarah's yq, the Go one GitHub's runners carry."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / WORKFLOW)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)["jobs"][job]["steps"]


def done(outcome, **outputs):
    return {"outputs": outputs, "outcome": outcome, "conclusion": outcome}


class ProseLintJob:
    """One run of the Prose lint job in a scratch repository, its steps in order: each check runs
    whatever the others found, and markdownlint and Prettier only once their configuration passed,
    as on a runner."""

    def __init__(self, files, **inputs):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.repo, self.temp, self.bin = root / "repo", root / "temp", root / "bin"
        self.typos, self.docker = root / "typos", root / "docker.log"
        for folder in (self.repo, self.temp, self.bin, self.typos):
            folder.mkdir()
        for name, body in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(body, encoding="utf-8")
        subprocess.run(
            ["git", "init", "-q", "--object-format=sha256", "."], cwd=self.repo, check=True
        )
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        tools = {
            self.bin / "docker": f"#!{sys.executable}\n{FAKE_DOCKER}",
            self.bin / "python3": f"#!/bin/bash\n{FAKE_PYTHON}",
            self.bin / "sleep": f"#!{sys.executable}\n{FAKE_SLEEP}",
            self.temp / "typos" / "bin" / "pip": "#!/bin/bash\nexit 0\n",
            self.temp / "typos" / "bin" / "typos": f"#!/bin/bash\n{FAKE_TYPOS}",
        }
        for path, body in tools.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
            path.chmod(0o755)
        self.inputs = {
            "INCLUDE": "**/*.md\n**/*.mdx",
            "EXCLUDE": "",
            "CONFIG": "",
            "CHECK_SPELLING": "true",
            "CHECK_LINKS": "true",
            "EXTERNAL": "false",
            "SINGLE_QUOTE": "true",
            "FORBIDDEN": "\u2014",
            "BANNED": "delve\nrobust",
            "ALLOWED": "",
            **inputs,
        }
        self.steps = {"checkout": done("success"), "node": done("success")}
        self.results = {}

    def close(self):
        self.folder.cleanup()

    def real(self, step_id, name, when=True, **env):
        """Runs a step's script, unless the runner would skip it."""
        if not when:
            self.steps[step_id] = done("skipped")
            return None
        script, _ = step(WORKFLOW, "prose-lint", name)
        path = f"{self.bin}{os.pathsep}{os.environ['PATH']}"
        result = run(script, {"RUNNER_TEMP": self.temp, "PATH": path, **env}, cwd=self.repo)
        outputs = dict(line.split("=", 1) for line in result.outputs.splitlines() if "=" in line)
        self.steps[step_id] = done("success" if result.code == 0 else "failure", **outputs)
        self.results[step_id] = result
        return result

    def left(self, step_id, version, parts, status, when=True):
        """What a step that downloads its tool leaves: the tool's version, its output and its exit
        code, which its step exits with. A status of None is a step that failed before the tool
        ran."""
        if not when:
            self.steps[step_id] = done("skipped")
            return
        (self.temp / "prose-lint" / f"{step_id}.version").write_text(version + "\n")
        for name, body in parts.items():
            (self.temp / name).write_text(body, encoding="utf-8")
        if status is not None:
            (self.temp / "prose-lint" / f"{step_id}.status").write_text(f"{status}\n")
        # lychee's step fails on a broken link, which lychee exits 2 on.
        self.steps[step_id] = done("success" if status == 0 else "failure")

    def run(
        self,
        markdownlint=(0, MARKDOWNLINT_PASS, ""),
        prettier=(0, PRETTIER_PASS),
        spelling=(0, "", ""),
        links=(0, None, ""),
        pull=(0, ""),
    ):
        """Runs the job; each tool's part is its exit code and what it printed, and the image
        pull's is how many pulls fail before one works and what each failure printed. Returns the
        summary step's run."""
        self.real("files", "List the files", INCLUDE=self.inputs["INCLUDE"], **self.only("EXCLUDE"))
        found = self.steps["files"]["outputs"].get("count", "0") != "0"
        self.real("config", "Refuse configuration that runs code", found, **self.only("CONFIG"))
        read = self.steps["config"]["outcome"] == "success"
        _, env = step(WORKFLOW, "prose-lint", "Run markdownlint")
        status, out, err = markdownlint
        failures, refused = pull
        self.real(
            "markdownlint",
            "Run markdownlint",
            read,
            CONFIG=self.inputs["CONFIG"],
            IMAGE=env["IMAGE"],
            DOCKER_STATUS=status,
            DOCKER_OUT=out,
            DOCKER_ERR=err,
            DOCKER_LOG=self.docker,
            DOCKER_PULL_FAILURES=failures,
            DOCKER_PULL_ERR=refused,
        )
        status, log = prettier
        self.left("prettier", "Prettier 3.10.2", {"prose-lint/prettier.log": log}, status, read)
        status, out, err = spelling
        (self.typos / "out").write_text(out, encoding="utf-8")
        (self.typos / "err").write_text(err, encoding="utf-8")
        _, env = step(WORKFLOW, "prose-lint", "Check spelling")
        spell = found and self.inputs["CHECK_SPELLING"] == "true"
        self.real(
            "spelling", "Check spelling", spell, FAKE_TYPOS=self.typos, TYPOS_STATUS=status, **env
        )
        status, report, log = links
        if report is None:
            report = LYCHEE_COUNTS.format(total=1, passed=1, failed=0)
        parts = {
            "links.md": report.replace("{root}", str(self.repo.resolve())),
            "prose-lint/links.log": log,
        }
        check = found and self.inputs["CHECK_LINKS"] == "true"
        self.left("links", "lychee 0.24.2", parts, status, check)
        self.real(
            "phrases",
            "Check characters and phrases",
            found,
            **self.only("FORBIDDEN", "BANNED", "ALLOWED"),
        )
        script, _ = step(WORKFLOW, "prose-lint", "Summarize")
        env = {k: v for k, v in self.inputs.items() if k != "CONFIG"}
        steps = json.dumps(self.steps)
        return run(script, {"RUNNER_TEMP": self.temp, "STEPS": steps, **env}, cwd=self.repo)

    def only(self, *names):
        return {name: self.inputs[name] for name in names}


@needs_yq
class ProseLint(unittest.TestCase):
    def job(self, files=None, **inputs):
        job = ProseLintJob(FILES if files is None else files, **inputs)
        self.addCleanup(job.close)
        return job

    def test_a_clean_run_shows_the_files_and_each_check(self):
        result = self.job().run()
        self.assertEqual(result.code, 0, result.log)
        summary = result.summary
        self.assertTrue(summary.startswith("### ✅ Prose lint: no problems in 3 files\n"), summary)
        self.assertIn("Checked 3 files against Document Styling & Formatting.", summary)
        self.assertIn("- **Files:** 3 files: 2 `.md`, 1 `.mdx`", summary)
        self.assertIn("- **Include:** `**/*.md`, `**/*.mdx`", summary)
        self.assertIn("- **Exclude:** `**/node_modules/**`", summary)
        self.assertIn(
            "<details><summary>3 files</summary>\n\n- `README.md`\n- `docs/guide.md`\n"
            "- `docs/notes.mdx`\n\n</details>",
            summary,
        )
        for section in (
            "#### ✅ Configuration: no problems\n\n"
            "- **Read:** no markdownlint or Prettier configuration",
            "#### ✅ markdownlint: no problems\n\n- **Version:** markdownlint-cli2 v0.24.2\n"
            "- **Configuration:** markdownlint's rules, with MD013 and MD033 off, as Document "
            "Styling sets, MD041 off for every file, and MD007 off, since Prettier sets the indent",
            "#### ✅ Prettier: no problems\n\n- **Version:** Prettier 3.10.2\n"
            "- **Options:** `--check --single-quote`\n- **Configuration:** none at the root",
            "#### ✅ Spelling: no misspellings\n\n- **Version:** typos 1.53.0",
            "#### ✅ Links: no broken links\n\n- **Version:** lychee 0.24.2\n"
            "- **Scope:** links within the repository only, since check-external-links is false\n"
            "- **Configuration:** none at the root\n- **Links:** 1 checked, 1 passed, 0 failed",
            "#### ✅ Characters and phrases: no problems\n\n"
            "- **Forbidden characters:** U+2014\n- **Banned phrases:** 2\n"
            "- **Allowed phrases:** none\n",
        ):
            self.assertIn(section, summary)
        self.assertEqual(summary.count("\n### "), 0, "one heading for the job")

    def test_the_repository_configuration_is_named(self):
        files = {
            **FILES,
            ".markdownlint.yaml": "MD013: false\n",
            ".prettierrc.yaml": "proseWrap: always\n",
            "_typos.toml": "[default]\n",
            "lychee.toml": "max_redirects = 3\n",
            "package.json": '{"prettier": {"semi": false}}\n',
        }
        summary = self.job(files, EXTERNAL="true", SINGLE_QUOTE="false").run().summary
        self.assertIn(
            "- **Read:** `.markdownlint.yaml`, `.prettierrc.yaml`, `package.json`", summary
        )
        self.assertIn("- **Configuration:** `.markdownlint.yaml` at the root", summary)
        self.assertIn("- **Options:** `--check`\n", summary)
        self.assertIn(
            "- **Configuration:** `.prettierrc.yaml`, `package.json` at the root", summary
        )
        self.assertIn("- **Configuration:** `_typos.toml` at the root", summary)
        self.assertIn("- **Scope:** every link, fetching other sites too", summary)
        self.assertIn("- **Configuration:** `lychee.toml` at the root", summary)

    def test_a_project_file_that_holds_a_tool_s_settings_is_named(self):
        # Each tool reads one configuration: its own file, or else the first of Cargo.toml and
        # pyproject.toml, then package.json for lychee, that holds a table for it. lychee reads
        # .lycheeignore as well.
        typos, lychee = "Spelling: no misspellings", "Links: no broken links"
        python = "[tool.typos]\n[tool.lychee]\nmax_redirects = 3\n"
        rust = '[package]\nname = "x"\n[package.metadata.typos]\n[package.metadata.lychee]\n'
        cases = (
            ({"pyproject.toml": python}, "`pyproject.toml`", "`pyproject.toml`"),
            ({"pyproject.toml": python, "Cargo.toml": rust}, "`Cargo.toml`", "`Cargo.toml`"),
            ({"Cargo.toml": "[workspace.metadata.typos]\n"}, "`Cargo.toml`", None),
            ({"package.json": '{"lychee": {}, "typos": {}}\n'}, None, "`package.json`"),
            ({"package.json": "[]\n", "pyproject.toml": "tool = 3\n"}, None, None),
            ({"Cargo.toml": "[broken\n", "pyproject.toml": python}, *["`pyproject.toml`"] * 2),
            (
                {"typos.toml": "", "lychee.toml": "", ".lycheeignore": "", "Cargo.toml": rust},
                "`typos.toml`",
                "`lychee.toml`, `.lycheeignore`",
            ),
            (
                {".lycheeignore": "", "pyproject.toml": python},
                "`pyproject.toml`",
                "`pyproject.toml`, `.lycheeignore`",
            ),
        )
        for files, *expected in cases:
            with self.subTest(files):
                summary = self.job({**FILES, **files}).run().summary
                for heading, name in zip((typos, lychee), expected, strict=True):
                    section = summary.split(f"#### ✅ {heading}\n", 1)[1].split("\n#### ", 1)[0]
                    where = f"{name} at the root" if name else "none at the root"
                    self.assertIn(f"- **Configuration:** {where}\n", section)

    def test_a_markdownlint_file_the_tool_does_not_read_leaves_the_default_on(self):
        read = [".markdownlint-cli2.jsonc", ".markdownlint-cli2.yaml"]
        read += [f".markdownlint.{end}" for end in ("jsonc", "json", "yaml", "yml")]
        unread = [".markdownlint-cli2.json", ".markdownlint-cli2.yml", ".markdownlint.toml"]
        for name in read:
            with self.subTest(name):
                summary = self.job({**FILES, name: "{}\n"}).run().summary
                self.assertIn(f"- **Configuration:** `{name}` at the root", summary)
        summary = self.job({**FILES, **dict.fromkeys(unread, "{}\n")}).run().summary
        self.assertIn("- **Configuration:** markdownlint's rules, with MD013", summary)

    def test_the_markdownlint_config_input_is_named(self):
        files = {**FILES, "lint/strict.markdownlint.yaml": "default: true\n"}
        summary = self.job(files, CONFIG="lint/strict.markdownlint.yaml").run().summary
        self.assertIn(
            "- **Configuration:** `lint/strict.markdownlint.yaml`, from the markdownlint-config "
            "input",
            summary,
        )

    def test_markdownlint_problems_are_listed_and_the_checks_after_it_still_run(self):
        result = self.job().run(markdownlint=(1, MARKDOWNLINT_PASS, MARKDOWNLINT_FINDINGS))
        self.assertEqual(result.code, 0, result.log)
        summary = result.summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: 3 problems in 2 files\n"), summary)
        self.assertIn("Formatting. markdownlint found problems.\n", summary)
        self.assertIn(
            "#### ❌ markdownlint: 3 problems in 2 files\n\n"
            "- **Version:** markdownlint-cli2 v0.24.2",
            summary,
        )
        self.assertIn("| File | Line | Rule | Message |\n| --- | --- | --- | --- |", summary)
        self.assertIn(
            "| `docs/guide.md` | 3 | `MD032/blanks-around-lists` | Lists should be surrounded by "
            'blank lines \\[Context: "\\* list item"\\] |',
            summary,
        )
        self.assertIn(
            "| `README.md` | 3 | `MD009/no-trailing-spaces` | Trailing spaces \\[Expected: 0 or 2; "
            "Actual: 3\\] |",
            summary,
        )
        self.assertNotIn("not run", summary)
        self.assertIn("#### ✅ Characters and phrases: no problems", summary)

    def test_one_run_lists_what_every_check_found(self):
        files = {**FILES, "docs/words.md": "# Words\n\nWe delve in.\n"}
        result = self.job(files).run(
            markdownlint=(1, MARKDOWNLINT_PASS, MARKDOWNLINT_FINDINGS),
            prettier=(1, "Checking formatting...\n[warn] docs/guide.md\n"),
        )
        summary = result.summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: 5 problems in 3 files\n"), summary)
        self.assertIn(
            "markdownlint, Prettier and Characters and phrases found problems.\n", summary
        )
        for heading in ("markdownlint: 3 problems", "Prettier: 1 problem", "phrases: 1 problem"):
            self.assertIn(heading, summary)

    def test_a_check_that_cannot_finish_leaves_the_others_findings(self):
        files = {**FILES, "docs/words.md": "# Words\n\nWe delve in.\n"}
        summary = self.job(files).run(prettier=(None, "")).summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: could not finish\n"), summary)
        self.assertIn(
            "\n\nPrettier could not finish. Characters and phrases found problems.\n", summary
        )
        # A check whose findings only its log holds leaves no total to give.
        summary = self.job(files).run(markdownlint=(1, "", "No line it reads.\n")).summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: problems found\n"), summary)

    def test_a_refused_configuration_leaves_the_checks_that_do_not_read_it(self):
        files = {
            **FILES,
            ".prettierrc.js": "module.exports = {};\n",
            "docs/words.md": "# Words\n\nWe delve in.\n",
        }
        out = (
            '{"type":"typo","path":"docs/words.md","line_num":3,"typo":"colour",'
            '"corrections":["color"]}'
        )
        summary = self.job(files).run(spelling=(2, out + "\n", "")).summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: 3 problems in 2 files\n"), summary)
        self.assertIn(
            "Configuration, Spelling and Characters and phrases found problems. markdownlint and "
            "Prettier did not run, since the Configuration check did not pass.\n",
            summary,
        )

    def test_each_check_runs_after_another_fails_and_the_job_still_fails(self):
        listed = "${{ !cancelled() && steps.files.outputs.count > 0"
        accepted = "${{ !cancelled() && steps.config.outcome == 'success' }}"
        steps = job_steps("prose-lint")
        conditions = {s.get("id"): s.get("if") for s in steps}
        for check, condition in (
            ("markdownlint", accepted),
            ("prettier", accepted),
            ("spelling", f"{listed} && inputs.check-spelling }}}}"),
            ("links", f"{listed} && inputs.check-links }}}}"),
            ("phrases", f"{listed} }}}}"),
        ):
            with self.subTest(check):
                self.assertEqual(conditions[check], condition)
        # A step that may fail without failing the job would let a problem through.
        self.assertEqual([s["name"] for s in steps if "continue-on-error" in s], ["Summarize"])

    def test_the_markdownlint_step_keeps_its_exit_code_and_log(self):
        job = self.job()
        job.real("files", "List the files", INCLUDE="**/*.md", EXCLUDE="")
        _, env = step(WORKFLOW, "prose-lint", "Run markdownlint")
        result = job.real(
            "markdownlint",
            "Run markdownlint",
            CONFIG="",
            IMAGE=env["IMAGE"],
            DOCKER_STATUS=1,
            DOCKER_OUT=MARKDOWNLINT_PASS,
            DOCKER_ERR=MARKDOWNLINT_FINDINGS,
        )
        self.assertEqual(result.code, 1)
        self.assertIn(MARKDOWNLINT_FINDINGS, result.log)
        self.assertEqual(result.summary, "")
        part = job.temp / "prose-lint"
        self.assertEqual((part / "markdownlint.status").read_text(), "1\n")
        self.assertEqual((part / "markdownlint.version").read_text(), "markdownlint-cli2 v0.24.2\n")
        self.assertEqual((part / "markdownlint.config").read_text(), "default\n")
        # Prettier sets the indent of a list from .editorconfig, so MD007 would refuse its output.
        rules = json.loads((job.temp / "markdownlint" / ".markdownlint.jsonc").read_text())
        self.assertEqual(rules, dict.fromkeys(("MD007", "MD013", "MD033", "MD041"), False))

    def test_each_tool_runs_with_the_options_that_hold_it(self):
        # markdownlint's container sees the checkout read-only and has no network, and the globs
        # of the repository's configuration add no file. typos leaves out what its configuration
        # excludes, though the job names each file.
        job = self.job()
        job.run()
        docker = Path(f"{job.docker}.args").read_text().split("\n")
        self.assertEqual(docker[docker.index("--network") + 1], "none")
        self.assertIn(f"{job.repo.resolve()}:/workdir:ro", docker)
        self.assertIn("--no-globs", docker)
        self.assertIn("--force-exclude", (job.typos / "args").read_text().split("\n"))

    def test_a_refused_image_pull_is_tried_again(self):
        # Docker Hub refuses the first two pulls and lets the third through.
        job = self.job()
        summary = job.run(pull=(2, PULL_REFUSED)).summary
        markdownlint = job.results["markdownlint"]
        self.assertEqual(markdownlint.code, 0, markdownlint.log)
        self.assertEqual(job.docker.read_text().split(), ["pull", "pull", "pull", "run"])
        self.assertEqual(markdownlint.waits, ["30", "30"])
        self.assertIn(f"Pull 2 of 3 failed:\n{PULL_REFUSED}", markdownlint.log)
        self.assertTrue(summary.startswith("### ✅ Prose lint: no problems in 3 files\n"), summary)

    def test_an_image_that_cannot_be_pulled_fails_its_check_and_says_so(self):
        job = self.job()
        summary = job.run(pull=(3, PULL_REFUSED)).summary
        markdownlint = job.results["markdownlint"]
        self.assertEqual(markdownlint.code, 1, markdownlint.log)
        self.assertEqual(job.docker.read_text().split(), ["pull", "pull", "pull"])
        self.assertEqual(markdownlint.waits, ["30", "30"])
        self.assertEqual((job.temp / "prose-lint" / "markdownlint.status").read_text(), "pull\n")
        self.assertTrue(summary.startswith("### ❌ Prose lint: could not finish\n"), summary)
        self.assertIn(
            "#### ❌ markdownlint: could not finish\n\nIts step, Run markdownlint, could not pull "
            "markdownlint-cli2's image in three tries: `Error response from daemon: Get "
            '"https://registry-1.docker.io/v2/": denied: Just a moment...`.',
            summary,
        )
        self.assertIn("#### ✅ Prettier: no problems", summary)

    def test_markdownlint_warnings_alone_pass_with_a_warning(self):
        warning = "README.md:3 warning MD009/no-trailing-spaces Trailing spaces\n"
        summary = self.job().run(markdownlint=(0, MARKDOWNLINT_PASS, warning)).summary
        self.assertTrue(summary.startswith("### ⚠️ Prose lint: 1 warning in 1 file\n"), summary)
        self.assertIn("markdownlint found warnings, and no problems.", summary)
        self.assertIn(
            "| `README.md` | 3 | `MD009/no-trailing-spaces` | Warning: Trailing spaces |", summary
        )

    def test_prettier_lists_unformatted_files_and_files_it_cannot_parse(self):
        files = {**FILES, "docs/bad.yml": "a: [\nb: 1\n"}
        job = self.job(files, INCLUDE="**/*.md\n**/*.mdx\n**/*.yml")
        summary = job.run(prettier=(123, PRETTIER_FINDINGS)).summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: 2 problems in 2 files\n"), summary)
        self.assertIn("- **Files:** 4 files: 2 `.md`, 1 `.mdx`, 1 `.yml`", summary)
        self.assertIn("#### ❌ Prettier: 2 problems in 2 files", summary)
        self.assertIn(
            "| `docs/bad.yml` | SyntaxError: Flow sequence in block collection must be "
            "sufficiently indented and end with a \\] \\(2:1\\) |",
            summary,
        )
        self.assertIn("| `README.md` | Not formatted as Prettier formats it |", summary)

    def test_a_misspelling_with_no_suggestion_says_so(self):
        # A word the typos configuration marks as never valid comes with no corrections.
        summary = self.job().run(spelling=(2, TYPOS_NO_SUGGESTION, "")).summary
        self.assertIn(
            "| `README.md` | 3 | `zorp` | Misspelled, and typos has no suggestion |", summary
        )
        self.assertIn(
            "| `docs/zorp-name.md` |  | `zorp` | Misspelled in the file name, and typos has no "
            "suggestion |",
            summary,
        )

    def test_misspellings_list_a_misspelled_file_name_without_a_line(self):
        files = {**FILES, "_typos.toml": '[default]\nlocale = "en-us"\n'}
        job = self.job(files)
        summary = job.run(spelling=(2, TYPOS_FINDINGS, "")).summary
        spelling = job.results["spelling"]
        self.assertEqual(spelling.code, 1, spelling.log)
        self.assertIn(
            "::error file=docs/colour-name.md,title=Spelling::'colour' in the file name should be "
            "color.",
            spelling.log,
        )
        self.assertEqual(spelling.summary, "")
        self.assertTrue(
            summary.startswith("### ❌ Prose lint: 2 misspellings in 2 files\n"), summary
        )
        self.assertIn(
            "#### ❌ Spelling: 2 misspellings in 2 files\n\n- **Version:** typos 1.53.0\n"
            "- **Configuration:** `_typos.toml` at the root",
            summary,
        )
        self.assertIn("| File | Line | Word | Message |", summary)
        self.assertIn("| `README.md` | 3 | `colour` | Should be color |", summary)
        self.assertIn(
            "| `docs/colour-name.md` |  | `colour` | Should be color, in the file name |", summary
        )
        self.assertIn("#### ✅ Links: no broken links", summary)

    def test_broken_links_show_where_each_is(self):
        report = LYCHEE_COUNTS.format(total=3, passed=1, failed=2) + LYCHEE_ERRORS
        summary = self.job().run(links=(2, report, "")).summary
        self.assertTrue(
            summary.startswith("### ❌ Prose lint: 2 broken links in 1 file\n"), summary
        )
        self.assertIn("- **Links:** 3 checked, 1 passed, 2 failed", summary)
        self.assertIn(
            "| `README.md` | 5 | `docs/missing.md` | File not found\\. Check if file exists and "
            "path is correct |",
            summary,
        )
        self.assertIn(
            "| `README.md` | 7 | `https://example.com/gone` | Rejected status code: 404 Not "
            "Found |",
            summary,
        )

    def test_forbidden_characters_and_banned_phrases_are_listed(self):
        files = {**FILES, "docs/words.md": "# Words\n\nWe delve in \u2014 a `robust` plan.\n"}
        job = self.job(files)
        summary = job.run().summary
        log = job.results["phrases"].log
        self.assertIn("::error file=docs/words.md,line=3,title=Forbidden character::", log)
        self.assertIn("::error file=docs/words.md,line=3,title=Banned phrase::", log)
        self.assertTrue(summary.startswith("### ❌ Prose lint: 2 problems in 1 file\n"), summary)
        self.assertIn(
            "| `docs/words.md` | 3 | `U+2014` | Not allowed; use a comma, colon, parentheses or a "
            "spaced hyphen |",
            summary,
        )
        self.assertIn("| `docs/words.md` | 3 | `delve` | Banned phrase; say it plainly |", summary)
        self.assertNotIn("`robust`", summary)

    def test_allowed_phrases_are_named_and_not_counted_as_banned(self):
        files = {**FILES, "docs/words.md": "# Words\n\nA robust plan.\n"}
        summary = self.job(files, ALLOWED="Robust\n").run().summary
        self.assertTrue(summary.startswith("### ✅ Prose lint: no problems in 4 files\n"), summary)
        self.assertIn("- **Banned phrases:** 1\n- **Allowed phrases:** `robust`\n", summary)
        summary = self.job(files, ALLOWED="Robust\nHarn\ndelve in").run().summary
        self.assertIn(
            "- **Banned phrases:** 1\n"
            "- **Allowed phrases:** `robust`, `harn`, `delve in`; not on the list: `harn`, "
            "`delve in`\n",
            summary,
        )
        summary = self.job(files, ALLOWED="Robust\ndelve").run().summary
        self.assertIn(
            "- **Banned phrases:** none, since the allowed-phrases input takes out each one\n",
            summary,
        )

    def test_configuration_that_runs_code_is_refused_and_listed(self):
        files = {**FILES, ".markdownlint.cjs": "module.exports = {};\n", ".prettierrc": '"x"\n'}
        summary = self.job(files).run().summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: 2 problems in 2 files\n"), summary)
        self.assertIn(
            "Configuration found problems. markdownlint and Prettier did not run, since the "
            "Configuration check did not pass.\n",
            summary,
        )
        self.assertIn("- **Read:** `.markdownlint.cjs`, `.prettierrc`", summary)
        self.assertIn(
            "| `.markdownlint.cjs` | is a JavaScript or TypeScript configuration |", summary
        )
        self.assertIn("| `.prettierrc` | names a shared configuration package |", summary)
        self.assertIn("#### ➖ markdownlint: not run", summary)
        self.assertIn("#### ✅ Links: no broken links", summary)

    def test_a_prettier_configuration_naming_a_package_is_refused_in_any_format(self):
        files = {
            **FILES,
            ".prettierrc.yaml": '"@acme/prettier-config"\n',
            "package.yaml": "name: demo\nprettier: '@acme/prettier-config'\n",
        }
        summary = self.job(files).run().summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: 2 problems in 2 files\n"), summary)
        self.assertIn("- **Read:** `.prettierrc.yaml`, `package.yaml`", summary)
        self.assertIn("| `.prettierrc.yaml` | names a shared configuration package |", summary)
        self.assertIn(f"| `package.yaml` | mentions prettier{UNREAD} |", summary)
        self.assertIn("#### ➖ Prettier: not run", summary)

    def test_a_package_yaml_that_could_set_prettier_is_refused_with_the_whole_reason(self):
        # The step cannot read a package.yaml as Prettier does, so it refuses one that mentions
        # prettier, here only as a dependency, or holds a backslash. Its reason runs past the 200
        # characters a tool's message is cut at, and the summary shows it whole.
        files = {
            **FILES,
            "package.yaml": "name: demo\ndevDependencies:\n  prettier: 3.10.2\n",
            "docs/package.yaml": 'name: docs\nscripts:\n  lint: "markdownlint-cli2 \\"*.md\\""\n',
        }
        summary = self.job(files).run().summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: 2 problems in 2 files\n"), summary)
        self.assertIn("- **Read:** `docs/package.yaml`, `package.yaml`", summary)
        self.assertIn(f"| `package.yaml` | mentions prettier{UNREAD} |", summary)
        self.assertIn(
            "| `docs/package.yaml` | holds a backslash, which YAML can use to spell prettier"
            f"{UNREAD} |",
            summary,
        )
        self.assertIn("#### ➖ Prettier: not run", summary)

    def test_a_tool_that_cannot_run_says_why(self):
        job = self.job()
        summary = job.run(spelling=(78, "", TYPOS_BROKEN)).summary
        spelling = job.results["spelling"]
        self.assertEqual(spelling.code, 78, spelling.log)
        self.assertIn("::error title=Spelling::typos failed with exit code 78.", spelling.log)
        self.assertTrue(summary.startswith("### ❌ Prose lint: could not finish\n"), summary)
        self.assertIn("\n\nSpelling could not finish.\n", summary)
        self.assertIn(
            "#### ❌ Spelling: could not finish\n\nIts step, Check spelling, stopped with exit "
            "code 78: `` TOML parse error at line 1, column 5 | 1 | [bad | ^ unclosed table, "
            "expected `]` ``.",
            summary,
        )
        summary = self.job().run(links=(3, "", LYCHEE_BROKEN)).summary
        self.assertIn(
            "Its step, Check links, stopped with exit code 3: `[ERROR] Error while loading config: "
            "Cannot load configuration file: lychee.toml`.",
            summary,
        )
        error = "docker: Error response from daemon: pull access denied.\n"
        summary = self.job().run(markdownlint=(125, "", error)).summary
        self.assertIn(
            "Its step, Run markdownlint, stopped with exit code 125: `docker: Error response from "
            "daemon: pull access denied.`.",
            summary,
        )

    def test_a_step_that_fails_before_its_tool_runs_says_so(self):
        summary = self.job().run(prettier=(None, "")).summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: could not finish\n"), summary)
        self.assertIn(
            "#### ❌ Prettier: could not finish\n\nIts step, Run Prettier, failed before it "
            "finished; the step's log says why.\n\n- **Version:** Prettier 3.10.2",
            summary,
        )

    def test_checks_turned_off_say_so(self):
        summary = self.job(CHECK_SPELLING="false", CHECK_LINKS="false", BANNED="").run().summary
        self.assertTrue(summary.startswith("### ✅ Prose lint: no problems in 3 files\n"), summary)
        self.assertIn("Spelling and Links are off by input.", summary)
        self.assertIn("#### ➖ Spelling: off\n\nThe check-spelling input turns it off.", summary)
        self.assertIn("#### ➖ Links: off\n\nThe check-links input turns it off.", summary)
        self.assertIn(
            "- **Banned phrases:** none, since the banned-phrases input is empty", summary
        )

    def test_globs_are_read_without_the_space_around_them(self):
        job = self.job(INCLUDE="  **/*.md \n \n\t**/*.mdx\t", EXCLUDE=" docs/notes.mdx \n")
        summary = job.run().summary
        self.assertTrue(summary.startswith("### ✅ Prose lint: no problems in 2 files\n"), summary)
        self.assertIn("- **Include:** `**/*.md`, `**/*.mdx`\n", summary)
        self.assertIn("- **Exclude:** `docs/notes.mdx`, `**/node_modules/**`\n", summary)
        self.assertIn("- `README.md`\n- `docs/guide.md`\n\n</details>", summary)

    def test_an_include_that_matches_no_file_warns(self):
        job = self.job(INCLUDE="docs/none/**/*.md", EXCLUDE="vendor/**")
        result = job.run()
        self.assertEqual(
            result.summary,
            "### ⚠️ Prose lint: include matches no file\n\n"
            "No tracked file matches the include globs, so no file was checked.\n\n"
            "- **Include:** `docs/none/**/*.md`\n"
            "- **Exclude:** `vendor/**`, `**/node_modules/**`\n",
        )
        self.assertIn(
            "::warning title=Prose lint::No tracked file matches the include globs, so no file "
            "was checked.\n",
            job.results["files"].log,
        )

    def test_a_line_with_a_comma_is_warned_about(self):
        # Each line is one glob, so a comma most likely joins two, which as one match nothing.
        job = self.job(INCLUDE="**/*.md, docs/**\n**/*.mdx", EXCLUDE="vendor/**,dist/**\n50%,x")
        job.run()
        log = job.results["files"].log
        for name, line in (
            ("include", "**/*.md, docs/**"),
            ("exclude", "vendor/**,dist/**"),
            ("exclude", "50%25,x"),
        ):
            self.assertIn(
                f"::warning title=Prose lint::The {name} line '{line}' holds a comma, but each "
                "line is one glob. Write one glob a line.\n",
                log,
            )
        self.assertEqual(log.count("holds a comma"), 3, log)

    def test_no_files_is_nothing_to_do(self):
        # Exclude leaves out every file include matches, or include names no glob, which checks
        # no file rather than every one Git tracks.
        cases = {
            "all excluded": ("docs/**/*.md", "docs/**", "`docs/**/*.md`", "`docs/**`, "),
            "no glob": ("", "", "nothing", ""),
            "only space": (" \n\t", "", "nothing", ""),
        }
        for case, (include, exclude, included, excluded) in cases.items():
            with self.subTest(case):
                job = self.job(INCLUDE=include, EXCLUDE=exclude)
                result = job.run()
                self.assertEqual(
                    result.summary,
                    "### ➖ Prose lint: no files to check\n\n"
                    "No tracked file matches these globs, so there is nothing to check.\n\n"
                    f"- **Include:** {included}\n"
                    f"- **Exclude:** {excluded}`**/node_modules/**`\n",
                )
                self.assertNotIn("::warning", job.results["files"].log)

    def test_a_failed_setup_step_means_no_check_ran(self):
        script, _ = step(WORKFLOW, "prose-lint", "Summarize")
        steps = {"checkout": done("success"), "node": done("failure"), "files": done("skipped")}
        job = self.job()
        env = {k: v for k, v in job.inputs.items() if k != "CONFIG"}
        result = run(script, {"STEPS": json.dumps(steps), **env}, cwd=job.repo)
        self.assertTrue(
            result.summary.startswith(
                "### ❌ Prose lint: could not finish\n\n"
                "Set up Node.js failed, so no check ran; its log says why.\n"
            ),
            result.summary,
        )

    def test_long_lists_are_cut_and_the_log_lists_them_all(self):
        files = {f"docs/page-{n:02}.md": "# Page\n\ndelve\n" for n in range(55)}
        result = self.job(files).run()
        summary = result.summary
        self.assertIn("<details><summary>55 files</summary>", summary)
        self.assertEqual(summary.count("…and 5 more, listed in the log."), 2)
        self.assertNotIn("page-50.md", summary)
        self.assertIn("- docs/page-54.md", result.log)
        self.assertIn("- docs/page-54.md 3 delve Banned phrase; say it plainly", result.log)

    def test_the_lists_in_the_log_cannot_run_a_workflow_command(self):
        # A name can hold a line break, which the list escapes, and the runner also reads ##[
        # anywhere in a line as a command, so commands stay stopped while each list prints.
        files = {f"docs/page-{n:02}.md": "# Page\n\ndelve\n" for n in range(53)}
        files["docs/##[warning]pwned.md"] = "# Page\n\ndelve\n"
        files["docs/x\n::warning title=Injected::pwned.md"] = "# Page\n\ndelve\n"
        result = self.job(files).run()
        self.assertIn("…and 5 more, listed in the log.", result.summary)
        self.assertIn("- docs/##[warning]pwned.md\n", result.log)
        self.assertIn("- docs/x\\x0a::warning title=Injected::pwned.md\n", result.log)
        # Each list runs only stop-commands, then the token that resumes them, a new one each time.
        ran = commands(result.log)
        self.assertEqual(len(ran), 4, ran)
        self.assertEqual(ran[0::2], ["stop-commands", "stop-commands"], ran)
        for token in ran[1::2]:
            self.assertRegex(token, r"^[0-9a-f]{32}$")
        self.assertNotEqual(ran[1], ran[3])

    def test_the_link_report_in_the_log_cannot_run_a_workflow_command(self):
        # lychee's report quotes a file's name as it is, line breaks and all, and the step prints
        # it to the log, so commands stay stopped while it prints.
        job = self.job()
        job.real("files", "List the files", INCLUDE=job.inputs["INCLUDE"], EXCLUDE="")
        for name, body in FAKE_DOWNLOADS.items():
            (job.bin / name).write_text(f"#!/bin/bash\n{body}", encoding="utf-8")
            (job.bin / name).chmod(0o755)
        lychee = job.temp / "lychee" / "lychee"
        lychee.parent.mkdir()
        lychee.write_text(f"#!/bin/bash\n{FAKE_LYCHEE}", encoding="utf-8")
        lychee.chmod(0o755)
        report = job.temp / "report.md"
        report.write_text(
            LYCHEE_COUNTS.format(total=1, passed=0, failed=1)
            + "\n## Errors per input\n\n### Errors in x\n::warning title=Injected::pwned.md\n\n"
            "* [ERROR] <file:///repo/nope.md> (at 3:3) | File not found ##[warning]pwned\n",
            encoding="utf-8",
        )
        script, env = step(WORKFLOW, "prose-lint", "Check links")
        given = {
            "RUNNER_TEMP": job.temp,
            "PATH": f"{job.bin}{os.pathsep}{os.environ['PATH']}",
            "EXTERNAL": "false",
            "LYCHEE_VERSION": env["LYCHEE_VERSION"],
            "LYCHEE_SHA256": env["LYCHEE_SHA256"],
            "FAKE_REPORT": report,
            "LYCHEE_STATUS": 2,
        }
        tokens = []
        for _ in range(2):
            result = run(script, given, cwd=job.repo)
            self.assertEqual(result.code, 2, result.log)
            self.assertIn("* [ERROR] <file:///repo/nope.md> (at 3:3) | File not found", result.log)
            # Only stop-commands, the token that resumes them, and the step's own error run.
            ran = commands(result.log)
            self.assertEqual(len(ran), 3, ran)
            self.assertEqual([ran[0], ran[2]], ["stop-commands", "error"], ran)
            self.assertRegex(ran[1], r"^[0-9a-f]{32}$")
            tokens.append(ran[1])
        self.assertNotEqual(*tokens)

    def test_a_refused_file_name_cannot_run_a_workflow_command(self):
        # A tracked file's name can hold a line break and colons, which the configuration step's
        # annotation escapes, so only its error runs.
        name = "x\n::warning title=Injected::pwned/.prettierrc.js"
        job = self.job({**FILES, name: "module.exports = {};\n"})
        job.run()
        result = job.results["config"]
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(commands(result.log), ["error"], result.log)
        self.assertIn(
            "::error file=x%0A%3A%3Awarning title=Injected%3A%3Apwned/.prettierrc.js,"
            "title=Prose lint::x%0A::warning title=Injected::pwned/.prettierrc.js is a JavaScript "
            "or TypeScript configuration. This check runs none of the repository's code",
            result.log,
        )

    def test_markdownlint_output_in_the_log_cannot_run_a_workflow_command(self):
        # markdownlint quotes a file's name as it is, line breaks and all, and the step prints
        # what it says, so commands stay stopped while it prints.
        found = (
            "x\n::warning title=Injected::pwned.md:1 error MD041/first-line-heading Heading "
            '[Context: "##[warning]pwned"]\n'
        )
        tokens = []
        for _ in range(2):
            job = self.job()
            job.run(markdownlint=(1, MARKDOWNLINT_PASS, found))
            result = job.results["markdownlint"]
            self.assertEqual(result.code, 1, result.log)
            self.assertIn(found, result.log)
            # Only stop-commands and the token that resumes them run.
            ran = commands(result.log)
            self.assertEqual(len(ran), 2, ran)
            self.assertEqual(ran[0], "stop-commands", ran)
            self.assertRegex(ran[1], r"^[0-9a-f]{32}$")
            tokens.append(ran[1])
        self.assertNotEqual(*tokens)

    def test_prettier_output_in_the_log_cannot_run_a_workflow_command(self):
        # Prettier names each file it would change as it is, line breaks and all, and the step
        # prints what it says, so commands stay stopped while it prints.
        job = self.job()
        job.real("files", "List the files", INCLUDE=job.inputs["INCLUDE"], EXCLUDE="")
        for name, body in {**FAKE_DOWNLOADS, "node": FAKE_NODE}.items():
            (job.bin / name).write_text(f"#!/bin/bash\n{body}", encoding="utf-8")
            (job.bin / name).chmod(0o755)
        said = "[warn] x\n::warning title=Injected::pwned.md\n[warn] ##[warning]pwned.md\n"
        script, env = step(WORKFLOW, "prose-lint", "Run Prettier")
        given = {
            "RUNNER_TEMP": job.temp,
            "PATH": f"{job.bin}{os.pathsep}{os.environ['PATH']}",
            "SINGLE_QUOTE": "true",
            "PRETTIER_VERSION": env["PRETTIER_VERSION"],
            "PRETTIER_SHA256": env["PRETTIER_SHA256"],
            "NODE_OUT": said,
            "NODE_STATUS": 1,
        }
        tokens = []
        for _ in range(2):
            result = run(script, given, cwd=job.repo)
            # xargs exits 123 when the command it runs exits 1, as Prettier does on a problem.
            self.assertEqual(result.code, 123, result.log)
            self.assertIn(said, result.log)
            self.assertEqual((job.temp / "prose-lint" / "prettier.log").read_text(), said)
            # Only stop-commands and the token that resumes them run.
            ran = commands(result.log)
            self.assertEqual(len(ran), 2, ran)
            self.assertEqual(ran[0], "stop-commands", ran)
            self.assertRegex(ran[1], r"^[0-9a-f]{32}$")
            tokens.append(ran[1])
        self.assertNotEqual(*tokens)

    def test_hostile_names_and_messages_are_escaped(self):
        name = HOSTILE.replace("/", "") + ".md"
        files = {**FILES, name: "# Words\n\nWe delve.\n"}
        found = f'{name}:1 error MD041/first-line-heading Heading [Context: "{HOSTILE}"]\n'
        result = self.job(files).run(markdownlint=(1, MARKDOWNLINT_PASS, found))
        summary = result.summary
        shown = "``x](https:evil.example)\\|<img src=x>@someone`.md``"
        self.assertIn(f"| {shown} | 1 | `MD041/first-line-heading` |", summary)
        self.assertIn(
            '\\[Context: "x\\]\\(https\\://evil\\.example\\)\\|\\<img src=x\\>\\@someone\\`"\\] |',
            summary,
        )
        self.assertIn("- ``x](https:evil.example)|<img src=x>@someone`.md``", summary)


LICENSE_ENV = {
    "REPOSITORY": "owner/repo",
    "SERVER": "https://github.com",
    "EXPECTED": "MIT",
    "STATEMENT": "all rights reserved",
    "REF": "refs/pull/12/merge",
}
NOT_FOUND = "gh: Not Found (HTTP 404)"
# What gh prints when GitHub answers a label's removal with an error: the label is not on the pull
# request any more, or GitHub failed.
GONE = "gh: Label does not exist (HTTP 404)"
FAILED = "gh: Server Error (HTTP 502)"


@needs_yq
class LicenseCheck(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(WORKFLOW, "license-check", "Check the license")

    def check(self, answer=None, files=(), error=NOT_FOUND, **env):
        """Runs the step in a checkout holding these files, with GitHub answering this license
        identifier and file, or failing with this error."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, body in files:
            (Path(folder.name) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(folder.name) / name).write_text(body, encoding="utf-8")
        if answer is None:
            found = route(r"/license\?ref=", '{"message":"Not Found"}', status=1, stderr=error)
        else:
            spdx_id, path = answer
            detected = {"key": spdx_id.lower(), "name": spdx_id, "spdx_id": spdx_id}
            found = route(r"/license\?ref=", {"name": path, "path": path, "license": detected})
        return run(self.script, {**LICENSE_ENV, **env}, [found], cwd=folder.name)

    def test_the_expected_license_passes_and_says_where_it_is(self):
        result = self.check(("MIT", "LICENSE"), [("LICENSE", "MIT License\n")])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ✅ License check: `MIT`\n\n"
            "GitHub detects `MIT`, the license this repository must have.\n\n"
            "- **Expected:** `MIT`\n"
            "- **GitHub detects:** `MIT` in `LICENSE`\n"
            "- **License files at the root:** `LICENSE`\n"
            "- **Checked:** the merge commit of [#12](https://github.com/owner/repo/pull/12)\n",
        )

    def test_another_license_fails(self):
        result = self.check(("Apache-2.0", "LICENSE.md"), [("LICENSE.md", "Apache\n")])
        self.assertEqual(result.code, 1)
        self.assertIn("::error title=License check::GitHub detects the license as", result.log)
        self.assertTrue(
            result.summary.startswith("### ❌ License check: `Apache-2.0`, not `MIT`\n")
        )
        self.assertIn(
            "GitHub detects `Apache-2.0`, but the repository's license is `MIT`.", result.summary
        )

    def test_no_license_fails_and_a_failed_call_is_named(self):
        result = self.check()
        self.assertEqual(result.code, 1)
        self.assertIn(
            "::error title=License check::GitHub detects no license file; the repository's license "
            "is MIT.\n",
            result.log,
        )
        self.assertTrue(result.summary.startswith("### ❌ License check: no license, not `MIT`\n"))
        self.assertIn(
            "GitHub detects no license file, but the repository's license is `MIT`.", result.summary
        )
        self.assertIn("- **GitHub detects:** no license file\n", result.summary)
        result = self.check(error="gh: Server Error (HTTP 502)", REF="c" * 40)
        self.assertEqual(result.code, 1)
        # The annotation names the failed call, as the summary does.
        self.assertIn(
            "::error title=License check::The license call failed (gh: Server Error (HTTP 502)), "
            "which this check counts as no license; the repository's license is MIT.\n",
            result.log,
        )
        self.assertNotIn("GitHub detects no license file", result.log)
        self.assertIn(
            "The license call failed with `gh: Server Error (HTTP 502)`, which this check counts "
            "as no license, but the repository's license is `MIT`.",
            result.summary,
        )
        self.assertIn(
            f"- **Checked:** [`{'c' * 12}`](https://github.com/owner/repo/commit/{'c' * 40})",
            result.summary,
        )
        # An error over two lines stays on the annotation's one line, its % escaped.
        result = self.check(error="gh: Server Error (HTTP 502)\n100% down\n")
        self.assertEqual(result.code, 1)
        self.assertIn(
            "::error title=License check::The license call failed (gh: Server Error (HTTP 502) "
            "100%25 down), which this check counts as no license; the repository's license is "
            "MIT.\n",
            result.log,
        )

    def test_no_license_passes_when_the_readme_says_so(self):
        files = [("README.md", "# Repo\n\nAll rights reserved.\n")]
        result = self.check(files=files, EXPECTED="none")
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ✅ License check: no license, and the README says so\n\n"
            "This repository grants no license: it holds no license file, and `README.md` says "
            "`all rights reserved`.\n\n"
            "- **Expected:** no license, with a README that says `all rights reserved`\n"
            "- **GitHub detects:** no license file\n"
            "- **License files at the root:** none\n"
            "- **README:** `README.md`\n"
            "- **Checked:** the merge commit of [#12](https://github.com/owner/repo/pull/12)\n",
        )

    def test_no_license_fails_on_a_license_file_or_a_silent_readme(self):
        result = self.check(files=[("COPYING", "x\n"), ("README.md", "x\n")], EXPECTED="none")
        self.assertEqual(result.code, 1)
        self.assertTrue(
            result.summary.startswith("### ❌ License check: a license, where none is granted\n")
        )
        self.assertIn("This repository grants no license, yet it holds `COPYING`.", result.summary)
        result = self.check(files=[(".github/README.md", "# Repo\n")], EXPECTED="none")
        self.assertEqual(result.code, 1)
        self.assertIn(
            "The README must say `all rights reserved`, so readers know no license is granted, "
            "but `.github/README.md` does not.",
            result.summary,
        )
        self.assertIn("- **README:** `.github/README.md`", result.summary)
        result = self.check(EXPECTED="none")
        self.assertIn("but there is none in .github, the root or docs.", result.summary)

    def test_the_readme_in_the_github_folder_comes_first(self):
        # GitHub shows the README in .github before the one at the root, and that before docs.
        says, silent = "All rights reserved.\n", "# Repo\n"
        for order in ((".github", ""), ("", "docs")):
            first, then = (str(Path(folder, "README.md")) for folder in order)
            with self.subTest(first):
                result = self.check(files=[(first, says), (then, silent)], EXPECTED="none")
                self.assertEqual(result.code, 0, result.log)
                self.assertIn(f"- **README:** `{first}`\n", result.summary)
                result = self.check(files=[(first, silent), (then, says)], EXPECTED="none")
                self.assertEqual(result.code, 1, result.log)

    def test_a_readme_md_comes_before_any_other_readme_beside_it(self):
        # The disk lists a folder in an order of its own, so each file is written first and last.
        says, silent = "All rights reserved.\n", "# Repo\n"
        for name in ("README.md", "readme.md"):
            for other in ("README.es.md", "README.de.md", "README", "README.rst"):
                for body, beside, code in ((says, silent, 0), (silent, says, 1)):
                    files = [(name, body), (other, beside)]
                    for order in (files, files[::-1]):
                        with self.subTest(files=order):
                            result = self.check(files=order, EXPECTED="none")
                            self.assertEqual(result.code, code, result.log)
                            self.assertIn(f"- **README:** `{name}`\n", result.summary)
        files = [("README.rst", silent), ("README.adoc", says)]
        result = self.check(files=files, EXPECTED="none")
        self.assertIn("- **README:** `README.adoc`\n", result.summary)

    def test_the_statement_is_matched_whole_whatever_its_line_breaks(self):
        silent, says = "# Repo\n\nNothing here.\n", "# Repo\n\nAll rights\nreserved.\n"
        both = "all rights reserved\nno license is granted\n"
        cases = (
            ("all rights reserved\n", silent, 1),
            ("all rights reserved\n", says, 0),
            ("all rights reserved", says, 0),
            (both, says, 1),
            (both, f"{says[:-2]}  \nNo license is granted.\n", 0),
        )
        for statement, body, code in cases:
            with self.subTest(statement=statement, body=body):
                files = [("README.md", body)]
                result = self.check(files=files, EXPECTED="none", STATEMENT=statement)
                self.assertEqual(result.code, code, result.log)
        # A long README does not end the step early.
        files = [("README.md", says + "word\n" * 200_000)]
        self.assertEqual(self.check(files=files, EXPECTED="none").code, 0)

    def test_a_blank_statement_fails_and_is_named(self):
        files = [("README.md", "All rights reserved.\n")]
        for statement in ("", " ", "\n \n"):
            with self.subTest(statement):
                result = self.check(files=files, EXPECTED="none", STATEMENT=statement)
                self.assertEqual(result.code, 1, result.log)
                self.assertIn(
                    "::error title=License check::rights-statement is blank, so any README would "
                    "pass.",
                    result.log,
                )
                self.assertTrue(
                    result.summary.startswith("### ❌ License check: could not finish\n"),
                    result.summary,
                )
        # Where the repository has a license, nothing reads the statement.
        result = self.check(("MIT", "LICENSE"), [("LICENSE", "MIT License\n")], STATEMENT="")
        self.assertEqual(result.code, 0, result.log)

    def test_a_step_that_stops_early_still_writes_its_summary(self):
        result = self.check(RUNNER_TEMP="/nonexistent/runner-temp")
        self.assertNotEqual(result.code, 0)
        self.assertTrue(result.summary.startswith("### ❌ License check: could not finish\n"))
        self.assertIn(
            "The check stopped with exit code 1 before it reached a result; its log says why.",
            result.summary,
        )
        self.assertIn("No such file or directory", result.log)

    def test_a_check_that_did_not_start_still_writes_the_heading(self):
        # When Check out fails, the check step, which writes the summary on every exit, never runs.
        steps = job_steps("license-check")
        names = [s["name"] for s in steps]
        self.assertEqual(steps[names.index("Check the license")].get("id"), "check")
        found = steps[names.index("Summarize a check that did not start")]
        self.assertEqual(found["if"], "${{ !cancelled() && steps.check.outcome == 'skipped' }}")
        self.assertIs(found.get("continue-on-error"), True)
        result = run(found["run"], {})
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ❌ License check: could not finish\n\n"
            "Check out failed, so no license was checked; its log says why.\n",
        )

    def test_hostile_names_come_out_as_code(self):
        name = HOSTILE.replace("/", "")
        result = self.check((HOSTILE, name), [("LICENSE-" + name, "x\n")], EXPECTED="none")
        shown = "`` x](https://evil.example)|<img src=x>@someone` ``"
        self.assertIn(
            "yet it holds `` LICENSE-x](https:evil.example)|<img src=x>@someone` ``.",
            result.summary,
        )
        self.assertIn(f"- **GitHub detects:** {shown} in", result.summary)


MERGE_ENV = {
    "REPOSITORY": "owner/repo",
    "SERVER": "https://github.com",
    "EVENT": "push",
    "DELETED": "false",
    "BRANCH": "Development",
    "NUMBER": "",
    "FROM_FORK": "false",
    "LABEL": "status: conflict",
}


def pull(number, mergeable=True, state="clean", labels=(), title=None, open_=True):
    return {
        "number": number,
        "title": title or f"Change {number}",
        "state": "open" if open_ else "closed",
        "mergeable": mergeable,
        "mergeable_state": state,
        "labels": [{"name": name} for name in labels],
        "base": {"ref": "Development"},
    }


def answers(pulls, label=True, has_pull_requests=True):
    """The answers for a repository with these open pull requests into Development."""
    found = [
        route(r"^repos/owner/repo$", {"has_pull_requests": has_pull_requests}),
        route(r"/pulls\?state=open", [[{"number": p["number"]} for p in pulls]]),
        route(r"/issues/\d+/labels$", [], method="POST"),
        route(r"/issues/\d+/labels/", [], method="DELETE"),
    ]
    found += [route(rf"/pulls/{p['number']}$", p) for p in pulls]
    if label:
        found.append(route(r"repos/owner/repo/labels/", {"name": "status: conflict"}))
    return found


@needs_yq
class MergeConflict(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(WORKFLOW, "merge-conflict", "Label conflicting pull requests")

    def label(self, found, **env):
        return run(self.script, {**MERGE_ENV, **env}, found)

    def test_a_push_labels_and_unlabels_each_pull_request_into_the_branch(self):
        pulls = [
            pull(3, False, "dirty"),
            pull(4, True, "clean", ["status: conflict"]),
            pull(5, True, "blocked"),
            pull(6, False, "dirty", ["status: conflict"]),
            pull(7, False, "draft"),
        ]
        result = self.label(answers(pulls))
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("POST", "issues/3/labels"))
        self.assertTrue(result.called("DELETE", "issues/4/labels/"))
        self.assertTrue(result.called("POST", "issues/7/labels"))
        self.assertTrue(
            result.summary.startswith("### ⚠️ Merge conflict: 3 of 5 pull requests conflict\n"),
            result.summary,
        )
        self.assertIn(
            "Checked the open pull requests into `Development`, since a push to a base can put "
            "them in conflict.\n\n"
            "- **Event:** a push to `Development`\n"
            "- **Label:** `status: conflict`\n"
            "- **Added to:** [#3](https://github.com/owner/repo/pull/3), "
            "[#7](https://github.com/owner/repo/pull/7)\n"
            "- **Removed from:** [#4](https://github.com/owner/repo/pull/4)\n\n"
            "#### Pull requests (5)\n\n"
            "| Pull request | Title | Mergeable | Label |\n| --- | --- | --- | --- |\n"
            "| [#3](https://github.com/owner/repo/pull/3) | Change 3 | no, `dirty` | added |\n"
            "| [#4](https://github.com/owner/repo/pull/4) | Change 4 | yes, `clean` | removed |\n"
            "| [#5](https://github.com/owner/repo/pull/5) | Change 5 | yes, `blocked` | none |\n"
            "| [#6](https://github.com/owner/repo/pull/6) | Change 6 | no, `dirty` | kept |\n"
            "| [#7](https://github.com/owner/repo/pull/7) | Change 7 | no, `draft` | added |\n",
            result.summary,
        )

    def test_the_label_is_found_in_any_letter_case(self):
        # GitHub answers for a label whatever case a call gives, and names it as the repository
        # spells it, so that is the name to take it off by.
        for given, held in (
            ("status: conflict", "Status: Conflict"),
            ("Status: Conflict", "status: conflict"),
        ):
            with self.subTest(given):
                pulls = [pull(3, labels=[held]), pull(4, False, "dirty", [held]), pull(5, False)]
                result = self.label(answers(pulls), LABEL=given)
                self.assertEqual(result.code, 0, result.log)
                name = held.replace(": ", "%3A%20")
                self.assertTrue(result.called("DELETE", f"repos/owner/repo/issues/3/labels/{name}"))
                self.assertFalse(result.called("POST", "issues/4/labels"))
                self.assertTrue(result.called("POST", "issues/5/labels"))

    def test_a_pull_request_event_checks_that_pull_request(self):
        env = {"EVENT": "pull_request", "NUMBER": "12", "BRANCH": "12/merge"}
        result = self.label(answers([pull(12)]), **env)
        self.assertTrue(
            result.summary.startswith("### ✅ Merge conflict: #12 does not conflict\n"),
            result.summary,
        )
        self.assertIn(
            "Checked [#12](https://github.com/owner/repo/pull/12) against its base.", result.summary
        )
        self.assertIn(
            "- **Event:** pull request [#12](https://github.com/owner/repo/pull/12)", result.summary
        )
        result = self.label(answers([pull(12, False, "dirty")]), **env)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("POST", "issues/12/labels"))
        self.assertTrue(result.summary.startswith("### ⚠️ Merge conflict: #12 conflicts, labeled\n"))
        result = self.label(answers([pull(12, open_=False)]), **env)
        self.assertTrue(
            result.summary.startswith("### ✅ Merge conflict: #12 closed, label left as it is\n"),
            result.summary,
        )

    def test_unknown_and_closed_pull_requests_keep_their_label(self):
        # The step waits up to 53 s for GitHub to work out mergeability; time.sleep returns at once
        # here. The step's python3 -I ignores PYTHONPATH, so bash, which runs BASH_ENV first, makes
        # python3 a function that hands the real one that change ahead of the step's own Python.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        Path(folder.name, "no_wait.py").write_text('__import__("time").sleep = lambda s: None\n')
        Path(folder.name, "bash_env").write_text(
            f'python3() {{ cat "{folder.name}/no_wait.py" - | "{sys.executable}" "$@"; }}\n'
        )
        pulls = [pull(8, None, "unknown"), pull(9, True, "clean", open_=False), pull(10)]
        result = self.label(answers(pulls), BASH_ENV=Path(folder.name, "bash_env"))
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(sum("pulls/8" in " ".join(call) for call in result.calls), 6)
        self.assertIn("#8: mergeability unknown, so its label is left as it is.", result.log)
        self.assertIn("#9: closed, so its label is left as it is.", result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Merge conflict: no conflicts in 3 pull requests, 1 unknown\n"
            ),
            result.summary,
        )
        self.assertIn(
            "- **Mergeability unknown:** [#8](https://github.com/owner/repo/pull/8), so the label "
            "is left as it is",
            result.summary,
        )
        # In the order GitHub listed them, though #8 was worked out last.
        self.assertIn(
            "| [#8](https://github.com/owner/repo/pull/8) |  | unknown | left as it is |\n"
            "| [#9](https://github.com/owner/repo/pull/9) | Change 9 | closed | left as it is |\n"
            "| [#10](https://github.com/owner/repo/pull/10) | Change 10 | yes, `clean` | none |\n",
            result.summary,
        )

    def test_an_address_in_a_title_does_not_become_a_link(self):
        # GitHub links a bare address, and takes the backslash that escapes a tag as its last
        # character, so the tag after it would be live. An escaped colon leaves no address.
        pulls = [pull(3, title="fix: see https://a<a href=https://evil%2Eexample>the report")]
        result = self.label(answers(pulls))
        self.assertIn(
            "| fix: see https\\://a\\<a href=https\\://evil%2Eexample\\>the report |",
            result.summary,
        )

    def test_each_early_exit_says_why(self):
        cases = {
            "branch deleted": (dict(DELETED="true"), answers([])),
            "pull requests turned off": ({}, answers([], has_pull_requests=False)),
            "no open pull requests": ({}, answers([])),
        }
        for outcome, (env, found) in cases.items():
            with self.subTest(outcome):
                result = self.label(found, **env)
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("POST", "labels"))
                self.assertTrue(
                    result.summary.startswith(f"### ➖ Merge conflict: {outcome}\n"), result.summary
                )

    def test_a_fork_and_a_missing_label_say_so(self):
        env = {"EVENT": "pull_request", "NUMBER": "12", "FROM_FORK": "true"}
        result = self.label([], **env)
        self.assertIn("::notice title=Merge conflict::", result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ➖ Merge conflict: a fork's pull request, left to the next push\n"
            )
        )
        result = self.label(answers([pull(3), pull(4)], label=False))
        self.assertIn("::warning title=Merge conflict::", result.log)
        self.assertTrue(result.summary.startswith("### ⚠️ Merge conflict: label missing\n"))
        self.assertIn(
            "The label `status: conflict` does not exist here, so this run checked no pull "
            "request and set no label.",
            result.summary,
        )
        self.assertIn(
            "- **Not checked:** [#3](https://github.com/owner/repo/pull/3), "
            "[#4](https://github.com/owner/repo/pull/4)",
            result.summary,
        )

    def test_a_failed_call_fails_the_job_and_keeps_what_it_did(self):
        pulls = [pull(3, False, "dirty"), pull(4, True, "clean", ["status: conflict"])]
        found = answers(pulls)
        found.insert(0, route(r"/issues/4/labels/", method="DELETE", status=1, stderr=FAILED))
        result = self.label(found)
        self.assertEqual(result.code, 1)
        self.assertTrue(result.summary.startswith("### ❌ Merge conflict: could not finish\n"))
        self.assertIn(
            "The call `DELETE repos/owner/repo/issues/4/labels/status%3A%20conflict` failed: "
            "`gh: Server Error (HTTP 502)`.\n",
            result.summary,
        )
        self.assertIn("- **Added to:** [#3](https://github.com/owner/repo/pull/3)", result.summary)
        self.assertIn(
            "gh api -X DELETE repos/owner/repo/issues/4/labels/status%3A%20conflict failed: "
            + FAILED,
            result.log,
        )
        found = answers(pulls)
        found.insert(0, route(r"/pulls/4$", method="GET", status=1, stderr=FAILED))
        result = self.label(found)
        self.assertEqual(result.code, 1)
        self.assertIn(
            f"The call `GET repos/owner/repo/pulls/4` failed: `{FAILED}`.", result.summary
        )

    def test_a_failed_label_lookup_fails_the_job_rather_than_calling_the_label_missing(self):
        # Only a 404 means the label is missing: a brief outage must not pass the check unchecked.
        found = answers([pull(3, False, "dirty")])
        found.insert(0, route(r"repos/owner/repo/labels/", status=1, stderr=FAILED))
        result = self.label(found)
        self.assertEqual(result.code, 1, result.log)
        self.assertNotIn("::warning", result.log)
        self.assertFalse(result.called("POST", "labels"))
        self.assertTrue(result.summary.startswith("### ❌ Merge conflict: could not finish\n"))
        self.assertIn(
            f"The call `GET repos/owner/repo/labels/status%3A%20conflict` failed: `{FAILED}`.\n",
            result.summary,
        )

    def test_a_label_already_gone_is_reported_as_gone(self):
        found = answers([pull(4, True, "clean", ["status: conflict"])])
        found.insert(0, route(r"/issues/4/labels/", method="DELETE", status=1, stderr=GONE))
        result = self.label(found)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary.splitlines()[0], "### ✅ Merge conflict: no conflicts in 1 pull request"
        )
        self.assertNotIn("Removed from", result.summary)
        self.assertIn(
            "| [#4](https://github.com/owner/repo/pull/4) | Change 4 | yes, `clean` | already "
            "gone |",
            result.summary,
        )
        result = self.label(found, EVENT="pull_request", NUMBER="4")
        self.assertEqual(
            result.summary.splitlines()[0],
            "### ✅ Merge conflict: #4 no longer conflicts, label already gone",
        )

    def test_an_unexpected_fault_still_writes_the_summary(self):
        found = answers([pull(3)])
        found.insert(0, route(r"/pulls/3$", "<html>Bad gateway</html>"))
        result = self.label(found)
        self.assertEqual(result.code, 1)
        self.assertIn("Traceback", result.log)
        self.assertTrue(result.summary.startswith("### ❌ Merge conflict: could not finish\n"))
        self.assertIn("The step stopped on `JSONDecodeError: Expecting value:", result.summary)

    def test_a_long_list_is_cut_and_the_log_lists_it(self):
        result = self.label(answers([pull(n) for n in range(1, 56)]))
        self.assertIn("#### Pull requests (55)", result.summary)
        self.assertIn("…and 5 more, listed in the log.", result.summary)
        self.assertNotIn("pull/51)", result.summary)
        self.assertIn("#55: mergeable yes (clean); label none.", result.log)

    def test_hostile_text_is_escaped(self):
        found = answers([pull(3, False, "dirty", title=HOSTILE)])
        result = self.label(found, LABEL=HOSTILE, BRANCH=HOSTILE)
        self.assertTrue(
            result.summary.startswith("### ⚠️ Merge conflict: 1 of 1 pull request conflicts\n")
        )
        shown = "`` x](https://evil.example)|<img src=x>@someone` ``"
        self.assertIn(f"- **Label:** {shown}", result.summary)
        self.assertIn(f"- **Event:** a push to {shown}", result.summary)
        self.assertIn(
            "| x\\]\\(https\\://evil\\.example\\)\\|\\<img src=x\\>\\@someone\\` | no, `dirty` |",
            result.summary,
        )


if __name__ == "__main__":
    unittest.main()
