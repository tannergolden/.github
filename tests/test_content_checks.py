"""Content Checks: Prose Lint's steps, run as the workflow runs them."""

import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from fake_gh import WORKFLOWS, needs_yq, run, step


def inputs():
    """The inputs content-checks.yml takes, read with mikefarah's yq, the Go one GitHub's
    runners carry."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / "content-checks.yml")],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)["on"]["workflow_call"]["inputs"]


@needs_yq
class ListTheFiles(unittest.TestCase):
    def listed(self, files, links=()):
        """Runs the step with its default globs over a repository that tracks FILES and LINKS,
        pairs of a symbolic link and what it leads to; returns the names it lists."""
        script, _ = step("content-checks.yml", "prose-lint", "List the files")
        with tempfile.TemporaryDirectory() as folder:
            repo, env = Path(folder, "repo"), {"PATH": os.environ["PATH"], "HOME": folder}
            for name in files:
                Path(repo, name).parent.mkdir(parents=True, exist_ok=True)
                Path(repo, name).write_text("# Title\n", encoding="utf-8")
            for name, target in links:
                Path(repo, name).symlink_to(target)
            subprocess.run(
                ["git", "init", "-q", "--object-format=sha256", repo], env=env, check=True
            )
            subprocess.run(["git", "-C", repo, "add", "-A"], env=env, check=True)
            given = {name: inputs()[name]["default"] for name in ("include", "exclude")}
            values = {"INCLUDE": given["include"], "EXCLUDE": given["exclude"]}
            result = run(script, {**values, "RUNNER_TEMP": folder}, cwd=repo)
            self.assertEqual(result.code, 0, result.log)
            found = Path(folder, "files.bin").read_bytes().decode().split("\0")[:-1]
        self.assertIn(f"count={len(found)}\n", result.outputs)
        return found

    def test_a_symbolic_link_is_left_out_and_every_other_name_is_kept(self):
        # CLAUDE.md often leads to AGENTS.md. A name may hold a tab or a line break, or start as
        # the mode of a link does.
        files = ["120000 a.md", "AGENTS.md", "docs/a\tb.md", "docs/one\ntwo.md", "docs/日本.md"]
        links = [("CLAUDE.md", "AGENTS.md"), ("docs/index.md", "../AGENTS.md")]
        self.assertEqual(self.listed(files, links), files)


@needs_yq
class CheckCharactersAndPhrases(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("content-checks.yml", "prose-lint", "Check characters and phrases")

    def found(self, document, banned="delve\nmaster", allowed="", name=b"guide.md"):
        """Runs the step over one document, and returns the line and the phrase of each finding."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, os.fsdecode(name)).write_text(document, encoding="utf-8")
            Path(folder, "files.bin").write_bytes(name + b"\0")
            env = {"FORBIDDEN": "", "BANNED": banned, "ALLOWED": allowed, "RUNNER_TEMP": folder}
            result = run(self.script, env, cwd=folder)
            problems = json.loads(Path(folder, "prose-lint", "phrases.json").read_text())
        self.assertEqual(result.code, 1 if problems else 0, result.log)
        return [(line, phrase) for _, line, phrase, _ in problems]

    def test_a_phrase_counts_in_prose_and_not_in_code_a_link_target_or_a_tag(self):
        cases = {
            "prose": ("Push to master.\n", [(1, "master")]),
            "any letter case": ("Delve into MASTER.\n", [(1, "delve"), (1, "master")]),
            "inside a longer word": ("A mastery of remaster and master-key.\n", []),
            "inline code": ("Push to `master`.\n", []),
            "prose beside inline code": ("Push `it` to master.\n", [(1, "master")]),
            "a fence": ("```bash\ngit push origin master\n```\n\nDelve.\n", [(5, "delve")]),
            "a tilde fence": ("~~~text\nmaster\n~~~\n\nDelve.\n", [(5, "delve")]),
            "a shorter fence inside": ("````text\n```\nmaster\n````\nDelve.\n", [(5, "delve")]),
            "a fence in a quote": (
                "> ```bash\n> git push origin master\n> ```\n> Delve.\n",
                [(4, "delve")],
            ),
            "a fence in an alert": (
                "> [!TIP]\n>\n> ```bash\n> git push origin master\n> ```\n",
                [],
            ),
            "a fence on a list item's line": (
                "- ```bash\n  master\n  ```\n\nDelve.\n",
                [(5, "delve")],
            ),
            "a fence shown in a longer one": (
                "````text\n```js\nmaster\n```\n````\nDelve.\n",
                [(6, "delve")],
            ),
            "a fence with a language inside": (
                "```text\n```js\nmaster\n```\nDelve.\n",
                [(5, "delve")],
            ),
            "a line that starts with a span": ("```x``` is code.\nDelve.\n", [(2, "delve")]),
            "a span in two backticks": ("Write ``master ` it`` here.\n", []),
            "two spans in one line": ("Use `a` on master, not `b`.\n", [(1, "master")]),
            "a link target": ("See [the guide](docs/master.md).\n", []),
            "a target that holds parentheses": ("See [it](docs/a_(b)/master.md).\n", []),
            "a target in angle brackets": (
                "See [it](<docs/a (b/master.md>) and delve.\n",
                [(1, "delve")],
            ),
            "prose in parentheses": ("See [it](a.md) (on master).\n", [(1, "master")]),
            "a link's definition": ("[guide]: ../master/README.md\n", []),
            "a definition's title": ("[guide]: ../a.md 'Delve'\n", [(1, "delve")]),
            "a note in brackets": ("[Note]: master the tool.\n", [(1, "master")]),
            "a definition's target alone": ("[Note]: simply-run/master.md  \n", []),
            "a footnote": ("[^1]: Master the tool.\n", [(1, "master")]),
            "a link's text": ("See [master](docs/guide.md).\n", [(1, "master")]),
            "an HTML tag": ('<a name="master"></a>\n', []),
            "a bare address": ("See https://example.com/tree/master today.\n", []),
        }
        for case, (document, expected) in cases.items():
            with self.subTest(case):
                self.assertEqual(self.found(document), expected)

    def test_a_long_run_of_spaces_after_a_bracket_is_read_in_a_moment(self):
        # A pattern that tries each space as the start of a target takes 47 seconds on this run, and
        # the step's takes none to speak of, so the limit leaves room for a busy machine.
        start = time.monotonic()
        found = self.found("](" + " " * 60_000 + "\nDelve.\n")
        self.assertEqual(found, [(2, "delve")])
        self.assertLess(time.monotonic() - start, 10)

    def test_the_default_list_holds_each_form_of_a_word_it_bans(self):
        words = [
            word + end for word in ("whitelist", "blacklist") for end in ("", "s", "ed", "ing")
        ]
        default = inputs()["banned-phrases"]["default"]
        found = self.found("".join(f"{word}\n" for word in words), default)
        self.assertEqual(found, list(enumerate(words, 1)))

    def test_a_phrase_matches_with_either_apostrophe(self):
        document = "It's worth noting.\n\nIt\u2019s worth noting.\n"
        for phrase in ("it's worth noting", "It\u2019s worth noting"):
            with self.subTest(phrase):
                lines = [line for line, _ in self.found(document, phrase)]
                self.assertEqual(lines, [1, 3])

    def test_an_allowed_phrase_comes_out_of_the_list_and_the_rest_stays(self):
        banned = "harness\nharnesses\nit's worth noting\ndelve"
        document = "The harness.\nTwo harnesses.\nIt's worth noting.\nDelve.\n"
        for allowed, left in (
            ("", [1, 2, 3, 4]),
            ("  Harness \n\n", [2, 3, 4]),
            ("HARNESSES\nIt\u2019s worth noting", [1, 4]),
            ("no such entry", [1, 2, 3, 4]),
        ):
            with self.subTest(allowed):
                found = self.found(document, banned, allowed)
                self.assertEqual([line for line, _ in found], left)

    def test_a_file_whose_name_is_not_utf_8_is_read_too(self):
        self.assertEqual(self.found("Delve.\n", name=b"sample-\xe9.md"), [(1, "delve")])


if __name__ == "__main__":
    unittest.main()
