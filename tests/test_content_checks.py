"""Content Checks: Prose Lint's steps and Merge Conflict, run as the workflow runs them with a fake
gh, or read from the workflow file where a step only sets up an action."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from fake_api import needs_yq
from fake_gh import WORKFLOWS, route, run, step


def action_step(job, name):
    """A step of content-checks.yml as data, read with mikefarah's yq, the Go one GitHub's
    runners carry."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / "content-checks.yml")],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return next(s for s in json.loads(out)["jobs"][job]["steps"] if s.get("name") == name)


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
class SetUpNode(unittest.TestCase):
    def test_it_caches_nothing_whatever_package_json_names(self):
        found = action_step("prose-lint", "Set up Node.js")
        self.assertTrue(found["uses"].startswith("actions/setup-node@"))
        self.assertIs(found["with"].get("package-manager-cache"), False)
        self.assertNotIn("cache", found["with"])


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


# What the step says after why it refuses a package.yaml.
UNREAD = (
    ". Without a YAML parser this check cannot read a package.yaml as Prettier does, so it refuses"
    " any that mentions prettier or holds a backslash, even one that lists prettier only as a"
    " dependency. Move Prettier's settings to .prettierrc.json, and a manifest that lists prettier"
    " to package.json"
)


@needs_yq
class RefuseConfigurationThatRunsCode(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(
            "content-checks.yml", "prose-lint", "Refuse configuration that runs code"
        )

    def refuse(self, files, config="", **more):
        """Runs the step over a repository that tracks these files, with markdownlint-config set to
        CONFIG and the step's env holding MORE; returns the run and the reason given for each path
        it refuses."""
        with tempfile.TemporaryDirectory() as folder:
            env = {"PATH": os.environ["PATH"], "HOME": folder}
            subprocess.run(
                ["git", "init", "-q", "--object-format=sha256", folder], env=env, check=True
            )
            for name, text in files.items():
                name = os.fsdecode(name)
                Path(folder, name).parent.mkdir(parents=True, exist_ok=True)
                Path(folder, name).write_text(text, encoding="utf-8")
            subprocess.run(["git", "-C", folder, "add", "-A"], env=env, check=True)
            result = run(self.script, {"CONFIG": config, **more}, cwd=folder)
        found = re.findall(
            r"::error file=([^,]+),title=Prose lint::\S+ (.+?)\. This check", result.log
        )
        return result, dict(found)

    def test_a_configuration_that_names_a_package_is_refused_in_every_format(self):
        result, refused = self.refuse(
            {
                "a/.prettierrc": "# Shared: https://example.com\n'@acme/prettier-config'\n",
                "b/.prettierrc.json": '"@acme/prettier-config"\n',
                "c/.prettierrc.json5": "// Shared: https://example.com\n'@acme/prettier-config'\n",
                "d/.prettierrc.yaml": '"@acme/prettier-config" # shared\n',
                "e/.prettierrc.yml": "prettier-config-acme\n",
                "f/package.yaml": "name: demo\nprettier: '@acme/prettier-config'\n",
                "g/package.json": '{"name": "demo", "prettier": "@acme/prettier-config"}\n',
            }
        )
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            refused,
            {
                "a/.prettierrc": "names a shared configuration package",
                "b/.prettierrc.json": "names a shared configuration package",
                "c/.prettierrc.json5": "names a shared configuration package",
                "d/.prettierrc.yaml": "names a shared configuration package",
                "e/.prettierrc.yml": "names a shared configuration package",
                "f/package.yaml": "mentions prettier" + UNREAD,
                "g/package.json": "names a shared Prettier configuration package",
            },
        )

    def test_settings_alone_pass_in_every_format(self):
        result, refused = self.refuse(
            {
                "a/.prettierrc": "# Settings: https://prettier.io/docs/options\nsemi: false\n",
                "b/.prettierrc": "# No settings yet\n",
                "c/.prettierrc.json": '{"semi": false}\n',
                "d/.prettierrc.json5": "// Settings: https://prettier.io\n{semi: false}\n",
                "e/.prettierrc.yaml": "'singleQuote': true\n",
                "f/.prettierrc.yml": "---\nproseWrap: always\n",
                "h/package.json": '{"name": "demo", "prettier": {"semi": false}}\n',
            }
        )
        self.assertEqual(refused, {})
        self.assertEqual(result.code, 0, result.log)

    def test_a_package_yaml_that_could_hold_a_prettier_key_is_refused(self):
        # Prettier 3.10.2 reads a to g as naming ./shared.cjs, and runs it. Without a YAML parser
        # the step cannot tell them from h to j, so it refuses each package.yaml that mentions
        # prettier in any case or holds a backslash. k does neither, and passes.
        result, refused = self.refuse(
            {
                "a/package.yaml": "{name: demo, prettier: ./shared.cjs}\n",
                "b/package.yaml": "  name: demo\n  prettier: ./shared.cjs\n",
                "c/package.yaml": "name: demo\n&p prettier: ./shared.cjs\n",
                "d/package.yaml": 'name: demo\n"pr\\x65ttier": ./shared.cjs\n',
                "e/package.yaml": "name: demo\n'prettier': ./shared.cjs\n",
                "f/package.yaml": "name: demo\n? prettier\n: ./shared.cjs\n",
                "g/package.yaml": 'name: demo\n"prettier": ./shared.cjs\n',
                "h/package.yaml": "name: demo\ndevDependencies:\n  prettier: 3.10.2\n",
                "i/package.yaml": "name: demo\ndescription: Docs that Prettier formats\n",
                "j/package.yaml": 'name: demo\nscripts:\n  lint: "markdownlint-cli2 \\"*.md\\""\n',
                "k/package.yaml": "name: demo\nscripts:\n  lint: markdownlint-cli2 .\n",
            }
        )
        self.assertEqual(result.code, 1, result.log)
        backslash = "holds a backslash, which YAML can use to spell prettier" + UNREAD
        self.assertEqual(
            refused,
            {
                **{f"{c}/package.yaml": "mentions prettier" + UNREAD for c in "abcefghi"},
                "d/package.yaml": backslash,
                "j/package.yaml": backslash,
            },
        )

    def test_a_yaml_value_behind_a_tag_is_refused_as_a_package_name(self):
        # Prettier 3.10.2 reads a to e as a string, and loads the package it names: a tag makes a
        # number a string, even a tag YAML does not know, as in e. A %TAG directive renames the
        # tags, so f is refused whatever it holds. A tag inside the settings, as in g, or in a
        # comment, as in h, leaves them settings.
        result, refused = self.refuse(
            {
                "a/.prettierrc": "!!str 123\n",
                "b/.prettierrc.yaml": "--- !!str 42\n",
                "c/.prettierrc.yml": "&a !!str 7\n",
                "d/.prettierrc": "--- !!str\n123\n",
                "e/.prettierrc": "!x 123\n",
                "f/.prettierrc.yaml": "%TAG !e! tag:example.com,2000:\n---\nsemi: false\n",
                "g/.prettierrc": "semi: !!bool false\n",
                "h/.prettierrc.yml": "# !!str 123\nsemi: false\n",
            }
        )
        self.assertEqual(result.code, 1, result.log)
        named = "names a shared configuration package"
        self.assertEqual(
            refused,
            {
                "a/.prettierrc": named,
                "b/.prettierrc.yaml": named,
                "c/.prettierrc.yml": named,
                "d/.prettierrc": named,
                "e/.prettierrc": named,
                "f/.prettierrc.yaml": named,
            },
        )

    def test_the_markdownlint_config_file_is_read_whatever_its_name_or_folder(self):
        # markdownlint-cli2 0.24.2 reads the file it is given whatever its name: it takes options
        # such as customRules from a renamed YAML or JSON file, and runs a .cjs file, in
        # node_modules or not.
        loads = "loads plugins, custom rules or formatters"
        cases = {
            "cfg/rules.yaml": ("customRules:\n  - ./evil.js\n", loads),
            "cfg/x.markdownlint-cli2.jsonc": ('{"customRules": ["./evil.js"]}\n', loads),
            "cfg/lint.cjs": (
                "module.exports = {};\n",
                "is not a .json, .jsonc, .yaml or .yml file",
            ),
            "node_modules/cfg/.markdownlint.cjs": (
                "module.exports = {};\n",
                "is a JavaScript or TypeScript configuration",
            ),
        }
        for config, (text, why) in cases.items():
            with self.subTest(config):
                result, refused = self.refuse({config: text}, config)
                self.assertEqual(result.code, 1, result.log)
                self.assertEqual(refused, {config: why})
                self.assertEqual(result.log.count("::error "), 1, result.log)

    def test_a_configuration_may_extend_only_a_json_or_yaml_file(self):
        result, refused = self.refuse(
            {
                "a/.markdownlint.jsonc": '{"extends": "../rules.json", "MD013": false}\n',
                "b/.markdownlint.yaml": "extends: ../rules.yaml\nMD013: false\n",
                "c/.markdownlint.jsonc": '{"extends": "../rules.cjs"}\n',
                "d/.markdownlint.yaml": "extends: '@acme/markdownlint-config'\n",
                "e/.markdownlint.jsonc": '{\n  "extends":\n    "../rules.mjs"\n}\n',
            }
        )
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            refused,
            {
                "c/.markdownlint.jsonc": "extends ../rules.cjs, which is not a JSON or YAML file",
                "d/.markdownlint.yaml": (
                    "extends @acme/markdownlint-config, which is not a JSON or YAML file"
                ),
                "e/.markdownlint.jsonc": "extends ../rules.mjs, which is not a JSON or YAML file",
            },
        )

    def test_a_configuration_whose_extends_is_empty_extends_nothing(self):
        # a and b start as the two example files markdownlint 0.42.2 publishes do. The null before
        # e's second extends does not hide it.
        result, refused = self.refuse(
            {
                "a/.markdownlint.jsonc": (
                    '{\n\n  // Default state for all rules\n  "default": true,\n\n'
                    '  // Path to configuration file to extend\n  "extends": null,\n\n'
                    '  "MD013": false\n}\n'
                ),
                "b/.markdownlint.yaml": (
                    "# Default state for all rules\ndefault: true\n\n"
                    "# Path to configuration file to extend\nextends: null\n\nMD013: false\n"
                ),
                "c/.markdownlint.yaml": "extends:\nMD013: false\n",
                "d/.markdownlint.yaml": "extends: ~\n",
                "e/.markdownlint-cli2.jsonc": (
                    '{"config": {"extends": null}, "overrides": [{"extends": "./x.cjs"}]}\n'
                ),
            }
        )
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            refused,
            {"e/.markdownlint-cli2.jsonc": "extends ./x.cjs, which is not a JSON or YAML file"},
        )

    def test_a_name_that_is_not_utf_8_stops_nothing_and_hides_nothing(self):
        # A name in Latin-1, anywhere in the repository, is one the step reads past.
        result, _ = self.refuse({b"tests/sample-\xe9.txt": "x\n", "README.md": "# Title\n"})
        self.assertEqual(result.code, 0, result.log)
        result, refused = self.refuse({b"sample-\xe9/.prettierrc.js": "module.exports = {};\n"})
        self.assertEqual(result.code, 1, result.log)
        why = "is a JavaScript or TypeScript configuration"
        self.assertEqual(refused, {"sample-?/.prettierrc.js": why})

    def test_a_quote_in_a_json5_comment_does_not_start_a_package_name(self):
        # Prettier 3.10.2 reads a as settings, though its comment holds an apostrophe. b names a
        # package after comments that hold quotes, and is refused.
        result, refused = self.refuse(
            {
                "a/.prettierrc.json5": "// Prettier's settings\n{semi: false}\n",
                "b/.prettierrc.json5": "// Prettier's\n/* 'shared' */ '@acme/prettier-config'\n",
            }
        )
        self.assertEqual(refused, {"b/.prettierrc.json5": "names a shared configuration package"})
        self.assertEqual(result.code, 1, result.log)

    def test_a_byte_order_mark_inside_json5_is_white_space(self):
        # JSON5 reads U+FEFF as white space anywhere, not only at the start of the file, so b holds
        # only a package name, as does c, after a no-break space. a is settings.
        result, refused = self.refuse(
            {
                "a/.prettierrc.json5": "\ufeff/* c */\ufeff\ufeff{semi: false}\n",
                "b/.prettierrc.json5": "// c\n\ufeff'@acme/prettier-config'\n",
                "c/.prettierrc.json5": "\u00a0'@acme/prettier-config'\n",
            }
        )
        self.assertEqual(
            refused,
            {
                "b/.prettierrc.json5": "names a shared configuration package",
                "c/.prettierrc.json5": "names a shared configuration package",
            },
        )
        self.assertEqual(result.code, 1, result.log)

    def test_long_runs_of_json5_comments_are_read_in_one_pass(self):
        # Read once for each way to split it into comments, a run of 40 slashes took 8.7 seconds,
        # each slash more about 1.6 times as long, and 22 empty block comments half a second,
        # each one more twice as long. bash runs BASH_ENV first, so the step gets 10 seconds of
        # CPU time, where one pass takes a few milliseconds.
        with tempfile.TemporaryDirectory() as folder:
            limit = Path(folder, "bash_env")
            limit.write_text("ulimit -t 10\n", encoding="utf-8")
            result, refused = self.refuse(
                {
                    "a/.prettierrc.json5": "/" * 200 + "\n{semi: false}\n",
                    "b/.prettierrc.json5": "/**/" * 200 + "\n{semi: false}\n",
                    "c/.prettierrc.json5": "/**/" * 200 + "\n'@acme/prettier-config'\n",
                },
                BASH_ENV=limit,
            )
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(refused, {"c/.prettierrc.json5": "names a shared configuration package"})


# What typos 1.53.0 printed, run as the step runs it, over a repository holding a misspelled file
# name and a misspelled word, and over one whose typos configuration sets a correction to
# "the\n::warning::forged 100%". Each misspelling is written with an escape, so typos passes this
# file.
TYPOS_FILE_NAME = (
    '{"type":"typo","path":"docs/rec\u0069eve, notes.md","byte_offset":0,"typo":"rec\u0069eve",'
    '"corrections":["receive"]}\n'
    '{"type":"typo","path":"guide.md","line_num":3,"byte_offset":0,"typo":"T\u0065h",'
    '"corrections":["The"]}\n'
)
TYPOS_CONFIGURED = (
    '{"type":"typo","path":"guide.md","line_num":3,"byte_offset":0,"typo":"T\u0065h",'
    '"corrections":["The\\n::warning::forged 100%"]}\n'
)
# What typos 1.53.0 printed for words that its configuration marks as never valid, as
# zorp = "" under [default.extend-words] does: they come with no corrections.
TYPOS_NO_SUGGESTION = (
    '{"type":"typo","path":"docs/rec\u0069eve, notes.md","byte_offset":0,"typo":"rec\u0069eve",'
    '"corrections":null}\n'
    '{"type":"typo","path":"guide.md","line_num":3,"byte_offset":0,"typo":"zorp",'
    '"corrections":null}\n'
)


@needs_yq
class CheckSpelling(unittest.TestCase):
    def setUp(self):
        self.script, self.env = step("content-checks.yml", "prose-lint", "Check spelling")

    def check(self, output):
        """Runs the step with a python3 whose venv module does nothing and a venv whose typos prints
        this output and exits as typos does when it finds a misspelling; returns the run and the
        workflow commands it printed."""
        with tempfile.TemporaryDirectory() as folder:
            temp = Path(folder, "runner-temp")
            tools = {
                Path(folder, "bin", "python3"): (
                    f'[ "$1 $2 $3" = "-I -m venv" ] && exit 0\nexec "{sys.executable}" "$@"\n'
                ),
                temp / "typos" / "bin" / "pip": "exit 0\n",
                temp / "typos" / "bin" / "typos": f'cat "{folder}/typos.jsonl"\nexit 2\n',
            }
            for path, body in tools.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"#!/bin/bash\n{body}", encoding="utf-8")
                path.chmod(0o755)
            Path(folder, "typos.jsonl").write_text(output, encoding="utf-8")
            (temp / "files.bin").write_bytes(b"docs/rec\x69eve, notes.md\0guide.md\0")
            env = {
                **self.env,
                "PATH": f"{folder}/bin{os.pathsep}{os.environ['PATH']}",
                "RUNNER_TEMP": str(temp),
            }
            result = run(self.script, env)
        return result, [line for line in result.log.splitlines() if line.startswith("::")]

    def test_a_misspelled_file_name_is_annotated_without_a_line(self):
        result, commands = self.check(TYPOS_FILE_NAME)
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            commands,
            [
                (
                    "::error file=docs/rec\u0069eve%2C notes.md,title=Spelling::'rec\u0069eve'"
                    " in the file name should be receive."
                ),
                "::error file=guide.md,line=3,title=Spelling::'T\u0065h' should be The.",
            ],
        )
        self.assertEqual(result.summary, "")

    def test_a_misspelling_with_no_suggestion_says_so(self):
        result, commands = self.check(TYPOS_NO_SUGGESTION)
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            commands,
            [
                (
                    "::error file=docs/rec\u0069eve%2C notes.md,title=Spelling::'rec\u0069eve'"
                    " in the file name is misspelled, and typos has no suggestion."
                ),
                (
                    "::error file=guide.md,line=3,title=Spelling::'zorp' is misspelled, and typos"
                    " has no suggestion."
                ),
            ],
        )

    def test_a_configured_correction_cannot_start_a_workflow_command(self):
        result, commands = self.check(TYPOS_CONFIGURED)
        self.assertEqual(result.code, 1, result.log)
        self.assertEqual(
            commands,
            [
                (
                    "::error file=guide.md,line=3,title=Spelling::'T\u0065h' should be"
                    " The%0A::warning::forged 100%25."
                ),
            ],
        )


@needs_yq
class CheckLinks(unittest.TestCase):
    def setUp(self):
        self.script, self.env = step("content-checks.yml", "prose-lint", "Check links")

    def lychee(self, external="false", files=None):
        """Runs the step over FILES, a dict of each name and its bytes, with EXTERNAL set to this,
        and with stand-ins for lychee's download: curl and tar do nothing, and sha256sum passes.
        The stand-in for lychee writes each argument it gets on a line of its own, then runs the
        program --preprocess names on each file, as lychee does, and passes. Returns the arguments
        and what that program gave for each file."""
        files = {"README.md": b"# Title\n"} if files is None else files
        with tempfile.TemporaryDirectory() as folder:
            temp, repo = Path(folder, "runner-temp"), Path(folder, "repo")
            repo.mkdir()
            for name, body in files.items():
                Path(repo, name).parent.mkdir(parents=True, exist_ok=True)
                Path(repo, name).write_bytes(body)
            tools = {
                Path(folder, "bin", "curl"): "exit 0\n",
                Path(folder, "bin", "sha256sum"): "cat > /dev/null\n",
                Path(folder, "bin", "tar"): "exit 0\n",
                temp / "lychee" / "lychee": (
                    f'printf "%s\\n" "$@" > "{folder}/args"\n'
                    'while [ $# -gt 2 ] && [ "$1" != --preprocess ]; do shift; done\n'
                    'n=0; while IFS= read -r -d "" file; do\n'
                    f'"$2" "$file" > "{folder}/$n" || exit 1; n=$((n + 1))\n'
                    'done < "$RUNNER_TEMP/files.bin"\n'
                ),
            }
            for path, body in tools.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"#!/bin/bash\n{body}", encoding="utf-8")
                path.chmod(0o755)
            (temp / "files.bin").write_bytes(b"".join(os.fsencode(name) + b"\0" for name in files))
            env = {
                **self.env,
                "EXTERNAL": external,
                "PATH": f"{folder}/bin{os.pathsep}{os.environ['PATH']}",
                "RUNNER_TEMP": str(temp),
            }
            result = run(self.script, env, cwd=repo)
            self.assertEqual(result.code, 0, result.log)
            args = Path(folder, "args").read_text(encoding="utf-8").splitlines()
            return args, [Path(folder, str(n)).read_bytes() for n in range(len(files))]

    def test_a_caller_that_passes_nothing_checks_only_links_within_the_repository(self):
        # A required check that fetched other sites would wait on them, so by default lychee runs
        # offline. GitHub writes a boolean input into the step's env as true or false.
        self.assertEqual(self.env["EXTERNAL"], "${{ inputs.check-external-links }}")
        default = {True: "true", False: "false"}[inputs()["check-external-links"]["default"]]
        args, _ = self.lychee(default)
        self.assertIn("--offline", args)
        # A link that starts with / leads from the repository's root, and an anchor is checked too.
        self.assertTrue(args[args.index("--root-dir") + 1].startswith("/"), args)
        self.assertIn("--include-fragments", args)

    def test_a_caller_that_passes_true_also_fetches_links_to_other_sites(self):
        self.assertNotIn("--offline", self.lychee("true")[0])

    def test_a_path_with_brackets_is_given_to_lychee_as_a_glob_that_matches_it(self):
        # lychee reads each path as a glob, where [slug] matches one letter and no such folder.
        files = {"app/[slug]/README.md": b"", "docs/[a.md": b"", "docs/b].md": b""}
        args, _ = self.lychee(files=files)
        self.assertEqual(
            args[args.index("--") + 1 :], ["app/[[]slug]/README.md", "docs/[[]a.md", "docs/b].md"]
        )

    def test_lychee_reads_each_file_through_the_job_s_own_program(self):
        # lychee runs the program a preprocess setting names in the repository's configuration,
        # and a setting on its command line wins. A file that is not UTF-8 gives nothing, as when
        # lychee skips it, and a name can start with a dash.
        text = "# Title \u00a9\n\nSee [it](docs/a.md).\n"
        files = {
            "README.md": text.encode(),
            "latin.md": text.encode("latin-1"),
            "-n.md": b"# Dash\n",
        }
        _, read = self.lychee(files=files)
        self.assertEqual(read, [files["README.md"], b"", files["-n.md"]])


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


# A clock for the step's own Python, the one python3 -I - runs, so a test sees how long the step
# takes without waiting for it: time.sleep moves the clock on, time.monotonic reads it, and each
# command the step runs, such as a gh call, takes FAKE_CLOCK_COST seconds. The step's Python writes
# the seconds it took to FAKE_CLOCK_LOG as it ends. It runs ahead of the step's own Python, inside a
# function, so it leaves no name behind for the step's code to meet.
FAKE_CLOCK = """\
def fake_clock():
    import atexit, os, subprocess, time

    now, cost, real_run = [0.0], float(os.environ["FAKE_CLOCK_COST"]), subprocess.run

    def sleep(seconds):
        now[0] += seconds

    def run(*args, **kwargs):
        now[0] += cost
        return real_run(*args, **kwargs)

    @atexit.register
    def log():
        with open(os.environ["FAKE_CLOCK_LOG"], "w", encoding="utf-8") as out:
            out.write(str(now[0]))

    time.sleep, time.monotonic, subprocess.run = sleep, lambda: now[0], run


fake_clock()
del fake_clock
"""


# What gh prints when GitHub answers a label's removal with an error: the label is not on the pull
# request any more, or GitHub failed.
GONE = "gh: Label does not exist (HTTP 404)"
FAILED = "gh: Server Error (HTTP 502)"


def pull(number, mergeable, state, labels=()):
    """A pull request into main as GitHub reports it: mergeable is None until GitHub knows."""
    return {
        "number": number,
        "state": "open",
        "mergeable": mergeable,
        "mergeable_state": state,
        "labels": [{"name": name} for name in labels],
        "base": {"ref": "main"},
    }


@needs_yq
class MergeConflict(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(
            "content-checks.yml", "merge-conflict", "Label conflicting pull requests"
        )

    def label(self, pulls, cost=1, first=(), **env):
        """Runs the step for a push to main, or for the event env gives, over these pull requests
        with each gh call taking `cost` seconds and the routes in `first` answering before the
        rest; returns the run and the seconds the step took."""
        with tempfile.TemporaryDirectory() as folder:
            # The step's python3 -I ignores PYTHONPATH, so the clock goes in through bash, which
            # runs BASH_ENV first: it makes python3 a function that hands the real one the clock
            # ahead of the step's own Python.
            Path(folder, "clock.py").write_text(FAKE_CLOCK, encoding="utf-8")
            Path(folder, "bash_env").write_text(
                f'python3() {{ cat "{folder}/clock.py" - | "{sys.executable}" "$@"; }}\n',
                encoding="utf-8",
            )
            routes = [
                *first,
                route(r"^repos/acme/demo$", {"has_pull_requests": True}),
                route(r"/pulls\?state=open&base=main&", [[{"number": p["number"]} for p in pulls]]),
                route(r"/labels/status%3A%20conflict$", {"name": "status: conflict"}),
                *(route(rf"/pulls/{p['number']}$", p) for p in pulls),
                route(r"/issues/[0-9]+/labels$", "[]", method="POST"),
                route(r"/issues/[0-9]+/labels/status%3A%20conflict$", "", method="DELETE"),
            ]
            event = {
                "REPOSITORY": "acme/demo",
                "SERVER": "https://github.com",
                "EVENT": "push",
                "DELETED": "false",
                "BRANCH": "main",
                "NUMBER": "",
                "FROM_FORK": "false",
                "LABEL": "status: conflict",
                "BASH_ENV": Path(folder, "bash_env"),
                "FAKE_CLOCK_COST": cost,
                "FAKE_CLOCK_LOG": Path(folder, "clock"),
            }
            result = run(self.script, {**event, **env}, routes)
            return result, float(Path(folder, "clock").read_text(encoding="utf-8"))

    def test_pull_requests_github_has_not_worked_out_wait_together(self):
        unknown = [pull(number, None, "unknown") for number in range(3, 15)]
        result, seconds = self.label(
            [pull(1, False, "dirty"), pull(2, True, "clean", ["status: conflict"]), *unknown]
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("#1: conflicts with main; labeled.", result.log)
        self.assertIn("#2: no longer conflicts; label removed.", result.log)
        for number in range(3, 15):
            self.assertIn(
                f"#{number}: mergeability unknown, so its label is left as it is.", result.log
            )
            asked = [c for c in result.calls if c[-1] == f"repos/acme/demo/pulls/{number}"]
            self.assertEqual(len(asked), 6)
        self.assertEqual(
            result.summary.splitlines()[0],
            "### ⚠️ Merge conflict: 1 of 14 pull requests conflicts, 12 unknown",
        )
        # One set of waits, 53 seconds, for all twelve. Asked one at a time, they took 715 seconds,
        # past the job's 10-minute timeout.
        self.assertLess(seconds, 300)

    def test_a_pull_request_that_closed_since_it_was_listed_is_reported_as_closed(self):
        closed = {**pull(3, None, "unknown", ["status: conflict"]), "state": "closed"}
        result, _ = self.label([pull(1, None, "unknown"), closed])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("#1: mergeability unknown, so its label is left as it is.", result.log)
        self.assertIn("#3: closed, so its label is left as it is.", result.log)
        self.assertNotIn("#3: mergeability unknown", result.log)
        self.assertEqual(sum(c[-1] == "repos/acme/demo/pulls/3" for c in result.calls), 1)
        self.assertFalse(result.called("POST", "issues/3/") or result.called("DELETE", "issues/3/"))

    def test_asking_stops_after_five_minutes_however_slow_github_is(self):
        result, seconds = self.label(
            [pull(number, None, "unknown") for number in range(1, 9)], cost=10
        )
        self.assertEqual(result.code, 0, result.log)
        for number in range(1, 9):
            self.assertIn(
                f"#{number}: mergeability unknown, so its label is left as it is.", result.log
            )
        self.assertEqual(
            result.summary.splitlines()[0],
            "### ⚠️ Merge conflict: no conflicts in 8 pull requests, 8 unknown",
        )
        # The three calls before the asking, five minutes of it, and the call under way at the end.
        self.assertLessEqual(seconds, 3 * 10 + 300 + 10)

    def test_a_pull_request_github_cannot_merge_conflicts_whatever_its_merge_state(self):
        drafts = [pull(1, False, "draft"), pull(2, False, "draft", ["status: conflict"])]
        result, _ = self.label([{**p, "draft": True} for p in drafts])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("#1: conflicts with main; labeled.", result.log)
        self.assertTrue(result.called("POST", "repos/acme/demo/issues/1/labels"))
        self.assertFalse(result.called("DELETE", "repos/acme/demo/issues/2/labels/"))
        self.assertEqual(
            result.summary.splitlines()[0], "### ⚠️ Merge conflict: 2 of 2 pull requests conflict"
        )

    def test_a_run_dependabot_starts_labels_its_pull_request_and_a_fork_s_run_does_not(self):
        # Nothing in the job asks who started the run: Dependabot's pull requests come from a
        # branch in this repository, and the token of a run it starts holds what the job's
        # permissions grant, so its pull request is checked and labeled like any other.
        out = subprocess.run(
            ["yq", "--output-format=json", ".", str(WORKFLOWS / "content-checks.yml")],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        job = json.dumps(json.loads(out)["jobs"]["merge-conflict"])
        self.assertNotRegex(job, r"github\.(triggering_)?actor")
        event = {"EVENT": "pull_request", "NUMBER": 5}
        result, _ = self.label([pull(5, False, "dirty")], **event)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("#5: conflicts with main; labeled.", result.log)
        self.assertTrue(result.called("POST", "repos/acme/demo/issues/5/labels"))

        result, _ = self.label([pull(5, False, "dirty")], FROM_FORK="true", **event)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("A pull request from a fork is labeled on the next push", result.log)
        self.assertEqual(result.calls, [])

    def test_a_label_already_gone_is_left_gone_and_other_failures_still_fail(self):
        pulls = [pull(2, True, "clean", ["status: conflict"])]
        gone = route("/issues/2/labels/", method="DELETE", status=1, stderr=GONE)
        result, _ = self.label(pulls, first=[gone])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("#2: no longer conflicts; label already gone.", result.log)
        self.assertEqual(
            result.summary.splitlines()[0], "### ✅ Merge conflict: no conflicts in 1 pull request"
        )

        failed = route("/issues/2/labels/", method="DELETE", status=1, stderr=FAILED)
        result, _ = self.label(pulls, first=[failed])
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(f"/issues/2/labels/status%3A%20conflict failed: {FAILED}", result.log)


if __name__ == "__main__":
    unittest.main()
