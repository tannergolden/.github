"""Promotions: the steps that judge a pull request by a copy taken from the base, run as the
workflows run them, check that a promotion is judged by the copy it carries.

A promotion has no branch of its own to take a fix: its head is a long-lived branch, which changes
only through pull requests, and its base changes only through the promotion itself. So a fault in
the base's copy could never be fixed, and the copy the promotion carries, judged when each topic
pull request merged, decides instead. A topic pull request, and any pull request from a fork, keeps
the base's copy, so it cannot loosen its own check. So does a back-merge, which comes from a branch
of its own, chore/back-merge-<x>-<y>-<z>: an exception by name would let any branch so named loosen
its own check."""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from fake_api import needs_yq

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
REPOSITORY = "owner/repo"


def step(workflow, job, name):
    """The run script of a workflow's step, read as the runner reads it."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / workflow)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    steps = json.loads(out)["jobs"][job]["steps"]
    return next(s for s in steps if s.get("name") == name)["run"]


class Repo:
    """A SHA-256 repository with a base commit and a head commit on top of it."""

    def __init__(self, path):
        self.path = path
        path.mkdir()
        self.git("init", "-q", "--object-format=sha256", "-b", "Development")

    def git(self, *args):
        env = {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "PATH": os.environ["PATH"],
            "HOME": str(self.path),
        }
        return subprocess.run(
            ["git", *args], cwd=self.path, env=env, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "chore: 🔧 change")
        return self.git("rev-parse", "HEAD")


def head(ref, repository=REPOSITORY):
    return {
        "HEAD_REF": ref,
        "HEAD_REPOSITORY": repository,
        "REPOSITORY": REPOSITORY,
        "LONG_LIVED": "Experimental, Development, Preview, Release",
    }


CASES = {
    "a topic pull request": head("fix/something"),
    "a promotion": head("Development"),
    "a back-merge": head("chore/back-merge-1-4-1"),
    "a fork's branch named like a long-lived one": head("Development", "someone/repo"),
}
CARRIED = {"a promotion"}


@needs_yq
class InterfaceScript(unittest.TestCase):
    """The lint job's step that runs workflow-interface.py, in the merge commit GitHub tests for a
    pull request, whose first parent is the base."""

    SCRIPT = ".github/scripts/workflow-interface.py"
    STEP = "Compare each reusable workflow's interface with the base"

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.repo = Repo(Path(self.dir.name, "repo"))
        stub = "import os\nprint('{} copy, promotion', os.environ.get('PROMOTION'))\n"
        self.base = self.repo.commit({self.SCRIPT: stub.format("base")})
        self.repo.commit({self.SCRIPT: stub.format("carried")})
        self.merge(self.base, "Development")
        self.run_script = step(".github-integration.yml", "lint", self.STEP)

    def merge(self, base, branch):
        """Check out the merge commit GitHub tests: BRANCH merged into BASE, its first parent."""
        self.repo.git("checkout", "-q", "--detach", base)
        self.repo.git("merge", "-q", "--no-ff", "--no-edit", "--allow-unrelated-histories", branch)

    def run_step(self, env):
        temp = Path(self.dir.name, "runner")
        temp.mkdir(exist_ok=True)
        env = {**env, "PATH": os.environ["PATH"], "RUNNER_TEMP": str(temp)}
        done = subprocess.run(
            ["bash", "-e", "-c", self.run_script],
            cwd=self.repo.path,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_only_a_promotion_runs_the_copy_it_carries(self):
        for case, env in CASES.items():
            with self.subTest(case):
                if case in CARRIED:
                    self.assertEqual(self.run_step(env), "carried copy, promotion true")
                else:
                    self.assertEqual(self.run_step(env), "base copy, promotion false")

    def test_a_base_without_the_script_runs_the_head_s_copy(self):
        self.repo.git("checkout", "-q", "--orphan", "empty")
        self.repo.git("rm", "-rq", "--cached", ".")
        self.repo.git("commit", "-q", "--allow-empty", "-m", "chore: 🌱 start")
        empty = self.repo.git("rev-parse", "HEAD")
        self.repo.git("checkout", "-q", "-f", "Development")
        self.merge(empty, "Development")
        self.assertEqual(self.run_step(head("fix/something")), "carried copy, promotion false")

    def test_the_base_is_the_merge_commit_s_first_parent_not_the_event_s_base_sha(self):
        """Another pull request can merge moments before the run, so the event's base.sha names an
        older commit than the one GitHub merged the head into."""
        self.repo.git("checkout", "-q", "-b", "topic", self.base)
        self.repo.commit({"README.md": "A change of the pull request's own.\n"})
        self.repo.git("checkout", "-q", "-b", "moved-on", self.base)
        stub = "import os\nprint('newer base copy, base', os.environ.get('BASE'))\n"
        newer = self.repo.commit({self.SCRIPT: stub})
        self.merge(newer, "topic")
        # The step once took BASE from the event's base.sha. Given here, it changes nothing.
        stale = {**head("fix/something"), "BASE": self.base}
        self.assertEqual(self.run_step(stale), f"newer base copy, base {newer}")


FAKE_GITLEAKS = textwrap.dedent(
    """\
    import json, os, shutil, sys

    args = sys.argv[1:]
    # As the real one does when asked for a report, it lists each rule it loaded, here one.
    if "--report-path" in args:
        with open(args[args.index("--report-path") + 1], "w", encoding="utf-8") as report:
            json.dump({"runs": [{"tool": {"driver": {"rules": [{"id": "marker"}]}}}]}, report)
    shutil.copy(args[args.index("--config") + 1], os.environ["FAKE_CONFIG_COPY"])
    """
)


@needs_yq
class SecretScan(unittest.TestCase):
    """Baseline Checks' secret scan step, with a fake gitleaks that keeps the configuration."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.repo = Repo(Path(self.dir.name, "repo"))
        self.base = self.repo.commit({".gitleaks.toml": "# base\n"})
        self.head = self.repo.commit({".gitleaks.toml": "# carried\n"})
        bin_dir = Path(self.dir.name, "bin")
        bin_dir.mkdir()
        fake = bin_dir / "gitleaks"
        fake.write_text(f"#!{sys.executable}\n{FAKE_GITLEAKS}")
        fake.chmod(0o755)
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
        self.run_script = step("baseline-checks.yml", "secret-scan", "Scan the commits")

    def config_used(self, env, config_path=""):
        temp = Path(self.dir.name, "runner")
        temp.mkdir(exist_ok=True)
        copy = Path(self.dir.name, "config-used.toml")
        copy.unlink(missing_ok=True)
        env = {
            **env,
            "PATH": self.path,
            "RUNNER_TEMP": str(temp),
            "GITHUB_WORKSPACE": str(self.repo.path),
            "GITHUB_OUTPUT": str(Path(self.dir.name, "output")),
            "GITHUB_STEP_SUMMARY": str(Path(self.dir.name, "summary")),
            "FAKE_CONFIG_COPY": str(copy),
            "CONFIG_PATH": config_path,
            "FULL_HISTORY": "false",
            "EVENT": "pull_request",
            "BASE_SHA": self.base,
            "HEAD_SHA": self.head,
        }
        done = subprocess.run(
            ["bash", "-e", "-c", self.run_script],
            cwd=self.repo.path,
            env=env,
            capture_output=True,
            text=True,
        )
        return done.returncode, done.stdout + done.stderr, copy.read_text() if copy.exists() else ""

    def test_only_a_promotion_reads_the_configuration_it_carries(self):
        for case, env in CASES.items():
            with self.subTest(case):
                code, out, config = self.config_used(env)
                self.assertEqual(code, 0, out)
                self.assertEqual(config, "# carried\n" if case in CARRIED else "# base\n")

    def test_a_named_configuration_a_promotion_carries_is_read_even_when_the_base_has_none(self):
        # Before a first promotion, a long-lived base holds no configuration at all.
        self.base = self.repo.git("rev-parse", "HEAD~1")
        self.repo.commit({"ci/gitleaks.toml": "# named\n"})
        self.head = self.repo.git("rev-parse", "HEAD")
        code, out, config = self.config_used(head("Development"), config_path="ci/gitleaks.toml")
        self.assertEqual(code, 0, out)
        self.assertEqual(config, "# named\n")
        code, out, _ = self.config_used(head("fix/something"), config_path="ci/gitleaks.toml")
        self.assertEqual(code, 1, out)
        self.assertIn("ci/gitleaks.toml is not in the base commit.", out)


FAKE_GH = """
import os, sys
# Records that the step read the pull request's commits, and lists none.
open(os.environ["FAKE_GH_CALLED"], "a").write(" ".join(sys.argv[1:]) + "\\n")
"""


@needs_yq
class PassedAsAPromotion(unittest.TestCase):
    """The steps that pass a promotion, or judge it more lightly, since what it carries was judged
    when each topic pull request merged. A back-merge, and a fork's branch named like a long-lived
    one, is a topic pull request to every one of them."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        bin_dir = Path(self.dir.name, "bin")
        bin_dir.mkdir()
        fake = bin_dir / "gh"
        fake.write_text(f"#!{sys.executable}\n{FAKE_GH}")
        fake.chmod(0o755)
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    def run_step(self, script, env):
        called = Path(self.dir.name, "gh-called")
        called.unlink(missing_ok=True)
        output = Path(self.dir.name, "output")
        output.write_text("")
        env = {
            **env,
            "PATH": self.path,
            "RUNNER_TEMP": self.dir.name,
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(Path(self.dir.name, "summary")),
            "FAKE_GH_CALLED": str(called),
        }
        done = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
        return done, called.exists(), output.read_text()

    def test_sign_off_reads_the_commits_of_all_but_a_promotion(self):
        script = step("pull-request-checks.yml", "sign-off", "Check every commit's sign-off")
        sign_off = {"NUMBER": "1", "COMMITS": "1", "EXEMPT": "", "BOT_SIGN_OFFS": ""}
        base = {"BASE_REF": "Development", "BASE_SHA": "b" * 64}
        for case, env in CASES.items():
            with self.subTest(case):
                done, read, _ = self.run_step(script, {**env, **sign_off, **base})
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(read, case not in CARRIED)

    def test_conventional_commits_reads_the_commits_of_all_but_a_promotion(self):
        script = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )
        lint = {
            "NUMBER": "1",
            "COMMITS": "1",
            "BASE_REF": "Development",
            "BASE_SHA": "b" * 64,
            "TITLE": "feat(checks): ✅ check something",
            "BODY": "Why.",
            "PR_AUTHOR": "someone",
            "TYPES": "feat, fix",
            "REQUIRE_SCOPE": "true",
            "REQUIRE_EMOJI": "true",
            "EMOJI_EXEMPT": "",
            "MAX_LENGTH": "72",
            "MAX_PR_LENGTH": "65",
            "REQUIRE_BODY": "true",
            "REQUIRE_VALIDATION": "true",
            "EXEMPT": "",
        }
        for case, env in CASES.items():
            with self.subTest(case):
                done, read, _ = self.run_step(script, {**env, **lint})
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(read, case not in CARRIED)

    def test_dependency_review_only_warns_on_a_promotion(self):
        script = step("dependency-review.yml", "review", "Find whether this is a promotion")
        for case, env in CASES.items():
            with self.subTest(case):
                done, _, output = self.run_step(script, env)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                warn = "true" if case in CARRIED else "false"
                self.assertEqual(output, f"warn-only={warn}\n")

    def test_branch_flow_takes_a_fork_s_long_lived_name_for_a_topic_branch(self):
        script = step(
            "pull-request-checks.yml", "branch-flow", "Check the branch name and the path"
        )
        bases = {"Development": "Preview"}
        for case, env in CASES.items():
            if env["HEAD_REF"] not in bases:
                continue
            with self.subTest(case):
                same = env["HEAD_REPOSITORY"] == env["REPOSITORY"]
                done, _, _ = self.run_step(
                    script,
                    {
                        "HEAD_REF": env["HEAD_REF"],
                        "SAME_REPOSITORY": "true" if same else "false",
                        "BASE_REF": bases[env["HEAD_REF"]],
                        "DEFAULT_BRANCH": "Development",
                        "PR_AUTHOR": "someone",
                        "TYPES": "feat, fix",
                        "TOOLS": "",
                    },
                )
                self.assertEqual(done.returncode, 0 if case in CARRIED else 1, done.stdout)
                if case not in CARRIED:
                    self.assertIn("is not '<type>/<topic>'", done.stdout)


if __name__ == "__main__":
    unittest.main()
