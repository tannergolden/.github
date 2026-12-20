"""Runs a workflow step as the workflow runs it, with a fake gh, so a test needs no network and no
token: the fake answers each API call from the routes the test gives, logs every call, and answers
any other call as a 404. A body a call sends on standard input, with --input -, is logged as the
call's last item. A fake sleep logs each wait and returns at once. The step's summary, outputs and
log come back for the test to read, with the waits."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"

FAKE_GH = """
import json, os, re, sys

args = sys.argv[1:]
body = [sys.stdin.read()] if "--input" in args and args[args.index("--input") + 1] == "-" else []
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args + body) + "\\n")
if args and args[0] == "api":
    args = args[1:]
method = args[args.index("-X") + 1] if "-X" in args else "GET"
path = next((a for a in args if re.match(r"(repos/|graphql$|search/|user$)", a)), "")
for n, route in enumerate(json.load(open(os.environ["FAKE_GH_ROUTES"], encoding="utf-8"))):
    if route.get("method", "GET") == method and re.search(route["path"], path):
        if route.get("times") is not None:
            # A route that answers only so many calls leaves the rest to the routes after it.
            used = f"{os.environ['FAKE_GH_ROUTES']}.{n}"
            count = int(open(used).read()) if os.path.exists(used) else 0
            if count >= route["times"]:
                continue
            open(used, "w").write(str(count + 1))
        sys.stdout.write(route.get("stdout", ""))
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
    """The run script of a step and its env, read with the yq GitHub's runners carry."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / workflow)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    found = next(s for s in json.loads(out)["jobs"][job]["steps"] if s.get("name") == name)
    return found["run"], found.get("env", {})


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
            verb = args[args.index("-X") + 1] if "-X" in args else "GET"
            if verb == method and any(fragment in a for a in args):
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
