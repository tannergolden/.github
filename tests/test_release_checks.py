"""release-checks.py: which runs of a merge it waits for, and what stops the release."""

import re
import sys
import unittest
from pathlib import Path

from fake_gh import route, run, step
from workflow_files import Context, read, runs

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = "release-publish.yml"
SCRIPT = ROOT / ".github" / "scripts" / "release-checks.py"
COMMIT = "a" * 64
FAILS = {"status": 1, "stderr": "gh: Bad Gateway (HTTP 502)"}


def one(number, name="Push", conclusion="success", **more):
    """A workflow run as GitHub gives it. Those of one name are runs of one workflow."""
    return {
        "id": number,
        "name": name,
        "path": ".github/workflows/a.yml",
        "workflow_id": name,
        "run_number": number,
        "head_branch": "Preview",
        "event": "push",
        "status": "completed" if conclusion else "in_progress",
        "conclusion": conclusion,
        **more,
    }


OWN = one(9, "Release", None)


class Job(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.job = read(ROOT / ".github" / "workflows" / WORKFLOW)["jobs"]["checks"]
        script, cls.step_env = step(WORKFLOW, "checks", "Wait for the merge's workflows")
        # The same script, but it does not sleep between two looks.
        awake = "import runpy, time; time.sleep = lambda seconds: None; runpy.run_path"
        cls.script = script.replace(
            "python3 -I .release-workflow/.github/scripts/release-checks.py",
            f'{sys.executable} -I -c \'{awake}("{SCRIPT}", run_name="__main__")\'',
        )

    def run_job(self, *looks, minutes="60", tag="v0.0.1-rc.1", tags=()):
        """Runs the step. Each of LOOKS is the runs GitHub lists the next time it is asked, and the
        last stays. TAGS pairs each tag that is there with whether GitHub verifies it, or None for
        one that is no tag object, as git tag makes without -a or -s."""
        routes = [
            route(rf"/actions/runs\?head_sha={COMMIT}&", **look)
            if isinstance(look, dict)
            else route(rf"/actions/runs\?head_sha={COMMIT}&", [{"workflow_runs": look}])
            for look in looks
        ]
        for early in routes[:-1]:
            early["times"] = 1
        refs = []
        for number, (name, verified) in enumerate(tags):
            kind, sha = "commit" if verified is None else "tag", f"{number:064x}"
            refs.append({"ref": f"refs/tags/{name}", "object": {"type": kind, "sha": sha}})
            routes.append(route(f"/git/tags/{sha}$", {"verification": {"verified": verified}}))
        full = re.escape(tag.partition("-")[0])
        routes.append(route(rf"/git/matching-refs/tags/{full}$", [refs]))
        return run(
            self.script,
            {
                "REPOSITORY": "owner/repo",
                "BRANCH": "Preview",
                "COMMIT": COMMIT,
                "RUN_ID": "9",
                "WAIT_MINUTES": minutes,
                "TAG": tag,
            },
            routes,
        )

    def passed(self, *looks, said="Every workflow the merge started passed."):
        result = self.run_job(*looks)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(f"### ✅ Release checks: passed\n\n{said}\n", result.summary)
        return result

    def refused(self, *looks, said, **kwargs):
        result = self.run_job(*looks, **kwargs)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(f"### ❌ Release checks: {said}\n", result.summary)
        return result

    def test_these_tests_set_what_the_step_reads(self):
        read_here = set(re.findall(r'env\["(\w+)"\]', SCRIPT.read_text(encoding="utf-8")))
        self.assertEqual(set(self.step_env) - {"GH_TOKEN"}, read_here - {"GITHUB_OUTPUT"})

    def test_it_waits_until_every_run_has_passed(self):
        waiting = [OWN, one(1, conclusion=None), one(2, "Build", "skipped")]
        result = self.passed(waiting, waiting, [OWN, one(1), one(2, "Build", "skipped")])
        self.assertEqual(result.log.count("Waiting for 1 of 2 runs."), 2)
        link = "[`Push`](https://github.com/owner/repo/actions/runs/1) (success)"
        self.assertIn(f"- **Runs:** {link}, [`Build`]", result.summary)
        self.passed([OWN], said="The merge started no other workflow.")

    def test_a_run_that_did_not_pass_stops_it_at_once(self):
        for conclusion in ("failure", "cancelled", "timed_out", "action_required", "stale"):
            with self.subTest(conclusion):
                runs_now = [OWN, one(1, conclusion=conclusion), one(2, "Build", None)]
                result = self.refused(runs_now, said="did not pass")
                self.assertIn(f"runs/1) ({conclusion.replace('_', ' ')})\n", result.summary)
                self.assertNotIn("Build", result.summary)

    def test_only_what_this_merge_started_counts(self):
        others = [
            one(1, "PR", "failure", event="pull_request"),
            one(2, "Nightly", "failure", event="schedule"),
            one(3, "Other", "failure", head_branch="Development"),
            # A release waiting in line is a run of this workflow, and would wait for this one.
            one(8, "Release", "failure"),
        ]
        self.passed([OWN, *others], said="The merge started no other workflow.")
        scan = one(4, "CodeQL", "failure", event="dynamic")
        self.refused([OWN, *others, scan], said="did not pass")

    def test_the_later_run_of_a_workflow_counts(self):
        self.passed([one(2), OWN, one(1, conclusion="failure")])
        self.refused([one(1), OWN, one(2, conclusion="failure")], said="did not pass")

    def test_it_stops_waiting_at_the_limit(self):
        said = "did not finish within 0 minutes"
        result = self.refused([OWN, one(1, conclusion=None)], said=said, minutes="0")
        self.assertIn("- **Unfinished:** [`Push`]", result.summary)
        self.assertIn("(in progress)", result.summary)

    def test_a_major_waits_for_a_person_until_a_tag_of_it_is_signed(self):
        signed, unsigned, bare = (("v2.0.0-rc.1", how) for how in (True, False, None))
        for tag, tags, expected in (
            ("v2.0.0-rc.1", [], True),
            ("v12.0.0-rc.1", [], True),
            ("v2.0.0-rc.2", [signed], False),
            ("v2.0.0", [signed], False),
            # The tag itself, signed by a person or by a run whose release failed afterwards.
            ("v2.0.0-rc.1", [signed], False),
            # Anyone who can push can make these, so they stand for no approval.
            ("v2.0.0-rc.2", [unsigned], True),
            ("v2.0.0-rc.2", [bare], True),
            ("v2.0.0", [bare, ("v2.0.0-rc.2", False)], True),
            ("v2.0.0-rc.3", [bare, ("v2.0.0-rc.2", True)], False),
            ("v2.0.0-rc.1", [("v2.0.0-beta.1", True), ("v2.0.01", True)], True),
            ("v1.10.0-rc.1", [], False),
            ("v1.0.1", [], False),
            ("v0.1.0-rc.1", [], False),
        ):
            with self.subTest(tag, tags=tags):
                result = self.run_job([OWN, one(1)], tag=tag, tags=tags)
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(result.outputs, f"approval={str(expected).lower()}\n")
                said = f"- **Approval:** `{tag}` is a major version, so it waits for one\n"
                self.assertEqual(said in result.summary, expected)

    def test_an_answer_that_fails_is_asked_for_again(self):
        self.passed(FAILS, FAILS, [OWN, one(1)])
        self.refused(FAILS, said="could not finish")

    def test_it_runs_only_where_a_draft_was_opened(self):
        names = {"prerelease-branch": "Preview", "release-branch": "Release"}
        for event, branch, tag, expected in (
            ("push", "Preview", "v0.0.1-rc.1", True),
            ("push", "Release", "v0.0.1", True),
            ("push", "Release", "", False),
            ("push", "Development", "v0.0.1", False),
            ("pull_request", "Release", "v0.0.1", False),
        ):
            github = Context(event_name=event, ref_name=branch)
            inputs = Context(tag=tag, **names)
            self.assertEqual(runs(self.job["if"], github, inputs), expected, (event, branch, tag))

    def test_a_failed_setup_step_gives_the_job_its_heading(self):
        script, _ = step(WORKFLOW, "checks", "Summarize a failed setup step")
        for source, said in (
            ("failure", "Finding the commit this workflow runs from failed"),
            ("success", "Checking out the release script failed"),
        ):
            with self.subTest(said):
                result = run(script, {"SOURCE": source}, [])
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("### ❌ Release checks: could not finish\n", result.summary)
                self.assertIn(said, result.summary)


if __name__ == "__main__":
    unittest.main()
