"""Runs a workflow step as the workflow runs it, with a fake gh, so a test needs no network and no
token: the fake answers each API call from the routes the test gives, logs every call, and answers
any other call as a 404. A body a call sends on standard input, with --input -, is logged as the
call's last item. A fake sleep logs each wait and returns at once. The step's summary, outputs and
log come back for the test to read, with the waits.

A route that answers a call with --jq gives the JSON the API sends, and the fake prints what gh
would: the filter's results, run with jq and the step's environment. As gh does, it runs the filter
on each page on its own, so a route answering a --paginate call may give several pages one after
another, and it leaves a failed call's answer unfiltered."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"

# The tests read the workflow files with mikefarah's yq, the Go one GitHub's runners carry. The yq
# that pip installs is kislyuk's, a different tool. Away from CI the workflow tests skip without yq;
# in CI they run, so a runner without it fails them.
needs_yq = unittest.skipUnless(
    shutil.which("yq") or os.environ.get("CI") == "true",
    "yq parses the workflow files, as on a runner",
)

# Git tells whatever it starts, such as a hook or a git rebase --exec command, which repository it
# works on, through variables such as GIT_DIR. A test's own git would then commit to that one, and
# not to the test's, so each of them goes before any test runs.
for name in subprocess.run(
    ["git", "rev-parse", "--local-env-vars"], check=True, capture_output=True, text=True
).stdout.split():
    os.environ.pop(name, None)

FAKE_GH = r"""
import json, os, re, subprocess, sys

args = sys.argv[1:]
body = [sys.stdin.read()] if "--input" in args and args[args.index("--input") + 1] == "-" else []
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args + body) + "\n")
if args and args[0] == "api":
    args = args[1:]
# gh takes the method after -X or --method. Without one, it sends POST where the call sends a body
# with --input or adds a parameter with -f, -F, --raw-field or --field, and GET otherwise.
named = next((args[n + 1] for n, a in enumerate(args[:-1]) if a in ("-X", "--method")), None)
sends = {"--input", "-f", "-F", "--raw-field", "--field"} & set(args)
method = named or ("POST" if sends else "GET")
path = next((a for a in args if re.match(r"(repos/|graphql$|search/|users/|user$)", a)), "")
flag = next((a for a in args if a in ("--jq", "-q")), None)


def fail(printed, error):
    sys.stdout.write(printed)
    sys.stderr.write(error.rstrip("\n") + "\n")
    sys.exit(1)


def shown(value):
    # One result as gh prints it: a string as it is, null as an empty line, a whole number with
    # no point and any other to two places, and an array or object as compact JSON, its keys
    # sorted and <, >, &, U+2028 and U+2029 escaped.
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(int(value)) if value == int(value) else f"{value:.2f}"
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    for char in "<>&\u2028\u2029":
        text = text.replace(char, f"\\u{ord(char):04x}")
    return text


def filtered(answer, query):
    # Each page the answer holds, in turn, as gh reads the pages of a --paginate call.
    pages, space, decoder = [], re.compile(r"[ \t\n\r]*"), json.JSONDecoder()
    at = space.match(answer).end()
    while at < len(answer):
        try:
            end = decoder.raw_decode(answer, at)[1]
        except ValueError as error:
            fail("", str(error))
        pages.append(answer[at:end])
        at = space.match(answer, end).end()
    if not pages:
        fail("", "unexpected end of JSON input")
    if len(pages) > 1 and "--paginate" not in args:
        fail("", "invalid character after top-level value: only a --paginate call reads pages")
    printed = ""
    for page in pages:
        jq = subprocess.run(["jq", "-c", query], input=page, capture_output=True, text=True)
        # jq -c ends each result with a line break and escapes any inside it.
        lines = jq.stdout.split("\n")[:-1]
        printed += "".join(shown(json.loads(line)) + "\n" for line in lines)
        if jq.returncode:
            fail(printed, jq.stderr)
    return printed


for n, route in enumerate(json.load(open(os.environ["FAKE_GH_ROUTES"], encoding="utf-8"))):
    if route.get("method", "GET") == method and re.search(route["path"], path):
        if route.get("times") is not None:
            # A route that answers only so many calls leaves the rest to the routes after it.
            used = f"{os.environ['FAKE_GH_ROUTES']}.{n}"
            count = int(open(used).read()) if os.path.exists(used) else 0
            if count >= route["times"]:
                continue
            open(used, "w").write(str(count + 1))
        answer = route.get("stdout", "")
        if flag and route.get("status", 0) == 0:
            answer = filtered(answer, args[args.index(flag) + 1])
        sys.stdout.write(answer)
        sys.stderr.write(route.get("stderr", ""))
        sys.exit(route.get("status", 0))
sys.stderr.write(f"gh: Not Found (HTTP 404): {method} {path}")
sys.exit(1)
"""

FAKE_SLEEP = """
import os, sys

with open(os.environ["FAKE_SLEEP_LOG"], "a", encoding="utf-8") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
"""

# Text no summary may show as it came: a link, an image, a tag, a table cell and a mention.
HOSTILE = "x](https://evil.example)|<img src=x>@someone`"


def step(workflow, job, name):
    """The run script of a step and its env, read with mikefarah's yq, the Go one GitHub's
    runners carry."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / workflow)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    found = next(s for s in json.loads(out)["jobs"][job]["steps"] if s.get("name") == name)
    return found["run"], found.get("env", {})


def method_of(args):
    """The method gh sends for a call given ARGS after gh api, as the fake gh reads it."""
    named = next((args[n + 1] for n, a in enumerate(args[:-1]) if a in ("-X", "--method")), None)
    sends = {"--input", "-f", "-F", "--raw-field", "--field"} & set(args)
    return named or ("POST" if sends else "GET")


def route(path, stdout="", method="GET", status=0, stderr="", times=None):
    """One answer of the fake gh: a regular expression the call's path must match. With TIMES, it
    answers only the first TIMES calls that match."""
    body = stdout if isinstance(stdout, str) else json.dumps(stdout)
    found = {"method": method, "path": path, "stdout": body, "status": status, "stderr": stderr}
    return {**found, "times": times}


class Run:
    """One run of a step: its exit code, log, summary, outputs, the gh calls it made and the
    seconds it asked sleep to wait."""

    def __init__(self, process, folder):
        self.code = process.returncode
        self.log = process.stdout + process.stderr
        self.summary = Path(folder, "summary.md").read_text(encoding="utf-8")
        self.outputs = Path(folder, "outputs").read_text(encoding="utf-8")
        lines = Path(folder, "gh.log").read_text(encoding="utf-8").splitlines()
        self.calls = [json.loads(line) for line in lines]
        self.waits = Path(folder, "sleep.log").read_text(encoding="utf-8").split()

    def called(self, method, fragment):
        """Whether the step made a call with this method to a path holding this text."""
        for args in self.calls:
            args = args[1:] if args and args[0] == "api" else args
            if method_of(args) == method and any(fragment in a for a in args):
                return True
        return False


def run(script, env, routes=(), cwd=None):
    """Runs the script with bash, as a runner does, with only the given env and the fake gh."""
    with tempfile.TemporaryDirectory() as folder:
        bin_dir = Path(folder, "bin")
        bin_dir.mkdir()
        fake = bin_dir / "gh"
        fake.write_text(f"#!{sys.executable}\n{FAKE_GH}", encoding="utf-8")
        fake.chmod(0o755)
        sleep = bin_dir / "sleep"
        sleep.write_text(f"#!{sys.executable}\n{FAKE_SLEEP}", encoding="utf-8")
        sleep.chmod(0o755)
        Path(folder, "routes.json").write_text(json.dumps(list(routes)), encoding="utf-8")
        for name in ("summary.md", "outputs", "gh.log", "sleep.log"):
            Path(folder, name).write_text("", encoding="utf-8")
        temp = Path(folder, "runner-temp")
        temp.mkdir()
        full = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": folder,
            "FAKE_GH_LOG": str(Path(folder, "gh.log")),
            "FAKE_GH_ROUTES": str(Path(folder, "routes.json")),
            "FAKE_SLEEP_LOG": str(Path(folder, "sleep.log")),
            "GITHUB_STEP_SUMMARY": str(Path(folder, "summary.md")),
            "GITHUB_OUTPUT": str(Path(folder, "outputs")),
            "RUNNER_TEMP": str(temp),
            **{k: str(v) for k, v in env.items()},
        }
        # A runner gives a step no input, so the step reads from /dev/null. The tests that set
        # BASH_ENV need it too: when its input is a socket, as some shells pass on, bash -c takes
        # itself for a remote shell, reads ~/.bashrc in its place and skips BASH_ENV.
        process = subprocess.run(
            ["bash", "-e", "-c", script],
            env=full,
            cwd=cwd or folder,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        return Run(process, folder)


def git(folder, *args, when=None):
    """git in folder, with an identity and no global settings. WHEN is the time any commit it makes
    has, in seconds."""
    env = {
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "HOME": str(folder),
        "PATH": os.environ["PATH"],
    }
    if when:
        env |= dict.fromkeys(("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"), f"@{when} +0000")
    return subprocess.run(
        ["git", *args], cwd=folder, env=env, check=True, capture_output=True, text=True
    ).stdout
