"""A call to GitHub that fails in passing: each place that reads asks again after 10 seconds, then
after 30, and no call that writes is made twice."""

import json
import re
import unittest
from pathlib import Path

from fake_gh import needs_yq, route, run, step

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / ".github" / "scripts"
# What gh prints where the connection fails, where GitHub answers with an outage's page, and where
# GitHub itself answers that it failed. Then what it prints for answers that would stay the same.
PASSING = (
    "error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com",
    'Get "https://api.github.com/repos/owner/repo": dial tcp 192.0.2.1:443: i/o timeout',
    "invalid character '<' looking for beginning of value",
    "gh: Bad Gateway (HTTP 502)",
    "gh: HTTP 504",
)
LASTING = (
    "gh: Not Found (HTTP 404)",
    "gh: API rate limit exceeded (HTTP 403)",
    "gh: Could not resolve to a Repository with the name 'owner/repo'.",
)
READ = ("repos/owner/repo",)
LISTED = ("--paginate", "--slurp", "repos/owner/repo/issues?per_page=100")
WRITES = (
    ("-X", "POST", "repos/owner/repo/issues", "-f", "title=a"),
    ("-X", "DELETE", "repos/owner/repo/issues/1/labels/a"),
)
GRAPHQL = ("graphql", "-f", "query=query { viewer { login } }")
IMPORTS = "import json, os, re, subprocess, sys"


def inline(workflow, job, name, function):
    """The function of this name in the Python a step holds, as Python source."""
    script, _ = step(workflow, job, name)
    return re.search(rf"^def {function}\(.*?(?=^\S)", script, re.M | re.S)[0]


def ways():
    """Each way the workflows call the API: Python that defines ask(*args), what gh answers, and
    whether it takes GraphQL as gh's own arguments."""
    triage = "pull-request-triage.yml"
    size = inline(triage, "pr-size", "Count and label", "gh")
    kind = inline(
        triage, "pr-type", "Label by the title, the issues closed and the alerts fixed", "asked"
    )
    conflict = ("content-checks.yml", "merge-conflict", "Label conflicting pull requests")
    status = inline("issue-status.yml", "status", "Set the status labels", "gh")
    unchecked = "\nask = lambda *args: gh(*args, check=False)"
    shared = f"""import importlib.util
spec = importlib.util.spec_from_file_location("semver", {str(SCRIPTS / "semver-label.py")!r})
semver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(semver)
def ask(*args):
    try:
        return subprocess.CompletedProcess(args, 0, semver.gh(*args), "")
    except SystemExit:
        return subprocess.CompletedProcess(args, 1, "", "failed")"""
    return {
        "the scripts": (shared, False),
        "Size label": (size + unchecked, False),
        "Type label": (kind + "\nask = asked", True),
        "Merge conflict": (inline(*conflict, "gh") + unchecked, False),
        "Issue status": (status + unchecked, True),
    }


@needs_yq
class Python(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ways = ways()

    def ask(self, source, args, *routes):
        """Runs one call, and returns the run with its exit code as the log's last word."""
        call = f"r = ask(*{json.dumps(args)})\nprint(r.returncode, r.stdout.strip())"
        script = f"python3 -I - <<'PY'\n{IMPORTS}\n{source}\n{call}\nPY\n"
        return run(script, {}, routes)

    def test_a_read_that_fails_in_passing_is_made_again(self):
        for name, (source, graphql) in self.ways.items():
            for args in (READ, LISTED, *([GRAPHQL] if graphql else [])):
                method = "POST" if args == GRAPHQL else "GET"
                for error in PASSING:
                    with self.subTest(name, args=args, error=error):
                        down = route(".", method=method, status=1, stderr=error, times=2)
                        result = self.ask(source, args, down, route(".", "{}", method=method))
                        self.assertEqual(result.waits, ["10", "30"], result.log)
                        self.assertIn("0 {}\n", result.log)

    def test_it_is_given_up_after_the_third_try(self):
        for name, (source, _) in self.ways.items():
            with self.subTest(name):
                result = self.ask(source, READ, route(".", status=1, stderr=PASSING[0]))
                self.assertEqual((result.waits, len(result.calls)), (["10", "30"], 3), result.log)
                self.assertIn("1 \n", result.log)

    def test_an_answer_that_would_stay_the_same_is_taken_at_once(self):
        for name, (source, _) in self.ways.items():
            for error in LASTING:
                with self.subTest(name, error=error):
                    result = self.ask(source, READ, route(".", status=1, stderr=error))
                    self.assertEqual((result.waits, len(result.calls)), ([], 1), result.log)

    def test_a_call_that_writes_is_made_once(self):
        # GitHub may have carried it out although its answer was lost.
        for name, (source, _) in self.ways.items():
            for args in WRITES:
                with self.subTest(name, args=args):
                    down = route(".", method=args[1], status=1, stderr=PASSING[0])
                    result = self.ask(source, args, down)
                    self.assertEqual((result.waits, len(result.calls)), ([], 1), result.log)

    def test_a_file_that_breaks_off_is_read_again_from_its_start(self):
        source = self.ways["the scripts"][0]
        source += "\nr = semver.call('repos/owner/repo', reads=True, into='file')"
        source += "\nprint(r.returncode, open('file').read())"
        down = route(".", "cut sh", status=1, stderr="unexpected EOF", times=1)
        result = run(
            f"python3 -I - <<'PY'\n{IMPORTS}\n{source}\nPY\n", {}, [down, route(".", "whole")]
        )
        self.assertEqual(result.waits, ["10"], result.log)
        self.assertIn("0 whole\n", result.log)

    def test_a_discussion_is_read_again_but_never_posted_again(self):
        source = self.ways["the scripts"][0].replace("semver-label.py", "discussion-posts.py")
        source += "\nask = lambda query: print(semver.graphql(query))"
        for query, waits in (("query { a }", ["10", "30"]), ("mutation { a }", [])):
            with self.subTest(query):
                routes = [
                    route("graphql", method="POST", status=1, stderr=PASSING[0], times=2),
                    route("graphql", {"data": "read"}, method="POST"),
                ]
                script = f"{IMPORTS}\n{source}\nask({query!r})"
                result = run(f"python3 -I - <<'PY'\n{script}\nPY\n", {}, routes)
                self.assertEqual(result.waits, waits, result.log)
                self.assertEqual("read\n" in result.log, bool(waits))


@needs_yq
class Shell(unittest.TestCase):
    """The two steps that call gh from Bash."""

    def license(self, error, times):
        script, _ = step("content-checks.yml", "license-check", "Check the license")
        found = {"path": "LICENSE", "license": {"spdx_id": "MIT"}}
        env = {"REPOSITORY": "owner/repo", "REF": "a" * 40, "EXPECTED": "MIT", "STATEMENT": ""}
        env["SERVER"] = "https://github.com"
        down = route("/license", status=1, stderr=error, times=times)
        return run(script, env, [down, route("/license", found)])

    def approval(self, error, times):
        script, _ = step("release-publish.yml", "approval", "Find who approved it")
        approved = {"state": "approved", "environments": [{"name": "major-release"}]}
        env = {"REPOSITORY": "owner/repo", "RUN_ID": "9", "TAG": "v1.0.0-rc.1"}
        down = route("/approvals", status=1, stderr=error, times=times)
        return run(
            script, env, [down, route("/approvals", [{**approved, "user": {"login": "ada"}}])]
        )

    def test_a_read_that_fails_in_passing_is_made_again(self):
        for check in (self.license, self.approval):
            for error in PASSING:
                with self.subTest(check.__name__, error=error):
                    result = check(error, 2)
                    self.assertEqual((result.code, result.waits), (0, ["10", "30"]), result.log)

    def test_any_other_failure_ends_it(self):
        for check in (self.license, self.approval):
            for error, times, waits in ((LASTING[0], None, []), (PASSING[0], None, ["10", "30"])):
                with self.subTest(check.__name__, error=error):
                    result = check(error, times)
                    self.assertEqual((result.code, result.waits), (1, waits), result.log)


if __name__ == "__main__":
    unittest.main()
