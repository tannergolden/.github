"""Content Checks: the summary Prose Lint writes for each outcome. Its steps run for real, in a
scratch repository."""

import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from fake_gh import HOSTILE, needs_yq, run, step

WORKFLOW = "content-checks.yml"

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


def done(outcome, **outputs):
    return {"outputs": outputs, "outcome": outcome, "conclusion": outcome}


class ProseLintJob:
    """One run of the Prose lint job in a scratch repository, its steps in order, as on a runner."""

    def __init__(self, files, **inputs):
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        self.repo, self.temp = root / "repo", root / "temp"
        for folder in (self.repo, self.temp):
            folder.mkdir()
        for name, body in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(body, encoding="utf-8")
        subprocess.run(
            ["git", "init", "-q", "--object-format=sha256", "."], cwd=self.repo, check=True
        )
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        self.inputs = {
            "INCLUDE": "**/*.md\n**/*.mdx",
            "EXCLUDE": "",
            "FORBIDDEN": "\u2014",
            "BANNED": "delve\nrobust",
            "ALLOWED": "",
            **inputs,
        }
        self.steps = {"checkout": done("success")}
        self.results = {}

    def close(self):
        self.folder.cleanup()

    def real(self, step_id, name, when=True, **env):
        """Runs a step's script, unless the runner would skip it."""
        if not when:
            self.steps[step_id] = done("skipped")
            return None
        script, _ = step(WORKFLOW, "prose-lint", name)
        result = run(script, {"RUNNER_TEMP": self.temp, **env}, cwd=self.repo)
        outputs = dict(line.split("=", 1) for line in result.outputs.splitlines() if "=" in line)
        self.steps[step_id] = done("success" if result.code == 0 else "failure", **outputs)
        self.results[step_id] = result
        return result

    def run(self):
        """Runs the job, and returns the summary step's run."""
        self.real("files", "List the files", INCLUDE=self.inputs["INCLUDE"], **self.only("EXCLUDE"))
        found = self.steps["files"]["outputs"].get("count", "0") != "0"
        self.real(
            "phrases",
            "Check characters and phrases",
            found,
            **self.only("FORBIDDEN", "BANNED", "ALLOWED"),
        )
        script, _ = step(WORKFLOW, "prose-lint", "Summarize")
        steps = json.dumps(self.steps)
        env = {"RUNNER_TEMP": self.temp, "STEPS": steps, **self.inputs}
        return run(script, env, cwd=self.repo)

    def only(self, *names):
        return {name: self.inputs[name] for name in names}


@needs_yq
class ProseLint(unittest.TestCase):
    def job(self, files=None, **inputs):
        job = ProseLintJob(FILES if files is None else files, **inputs)
        self.addCleanup(job.close)
        return job

    def test_a_clean_run_shows_the_files_and_the_check(self):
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
        self.assertIn(
            "#### ✅ Characters and phrases: no problems\n\n"
            "- **Forbidden characters:** U+2014\n- **Banned phrases:** 2\n"
            "- **Allowed phrases:** none\n",
            summary,
        )
        self.assertEqual(summary.count("\n### "), 0, "one heading for the job")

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
        steps = {"checkout": done("failure"), "files": done("skipped")}
        job = self.job()
        env = {"RUNNER_TEMP": job.temp, "STEPS": json.dumps(steps), **job.inputs}
        summary = run(script, env, cwd=job.repo).summary
        self.assertTrue(
            summary.startswith(
                "### ❌ Prose lint: could not finish\n\n"
                "Check out failed, so no check ran; its log says why.\n"
            ),
            summary,
        )

    def test_a_check_that_fails_before_it_reads_the_files_says_so(self):
        job = self.job()
        job.real("files", "List the files", **job.only("INCLUDE", "EXCLUDE"))
        script, _ = step(WORKFLOW, "prose-lint", "Summarize")
        steps = json.dumps({**job.steps, "phrases": done("failure")})
        env = {"RUNNER_TEMP": job.temp, "STEPS": steps, **job.inputs}
        summary = run(script, env, cwd=job.repo).summary
        self.assertTrue(summary.startswith("### ❌ Prose lint: could not finish\n"), summary)
        self.assertIn("\n\nCharacters and phrases could not finish.\n", summary)
        self.assertIn(
            "Its step, Check characters and phrases, failed before it finished; the step's log "
            "says why.\n",
            summary,
        )

    def test_an_empty_phrase_list_turns_the_phrase_check_off(self):
        summary = self.job(BANNED="").run().summary
        self.assertTrue(summary.startswith("### ✅ Prose lint: no problems in 3 files\n"), summary)
        self.assertIn(
            "- **Banned phrases:** none, since the banned-phrases input is empty", summary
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

    def test_a_hostile_file_name_is_escaped(self):
        name = HOSTILE.replace("/", "") + ".md"
        summary = self.job({**FILES, name: "# Words\n\nWe delve.\n"}).run().summary
        shown = "``x](https:evil.example)\\|<img src=x>@someone`.md``"
        self.assertIn(f"| {shown} | 3 | `delve` | Banned phrase; say it plainly |", summary)
        self.assertIn("- ``x](https:evil.example)|<img src=x>@someone`.md``", summary)
