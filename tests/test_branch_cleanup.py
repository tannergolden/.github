"""Branch Cleanup: the step that deletes a closed pull request's unmerged branch, run as the
workflow runs it with a fake gh."""

import unittest

from fake_api import needs_yq
from fake_gh import route, run, step

SHA = "a" * 64
# The event: pull request 12, from feat/x, closes without merging.
ENV = {
    "REPOSITORY": "owner/repo",
    "NUMBER": "12",
    "HEAD_REF": "feat/x",
    "HEAD_SHA": SHA,
    "HEAD_REPOSITORY": "owner/repo",
    "MERGED": "false",
    "ACTOR": "ada",
    "LONG_LIVED": "Experimental, Development, Preview, Release, Archived",
}


def pull(number, head="feat/y", base="Development", repo="owner/repo"):
    """An open pull request, as the pulls API lists it."""
    return {
        "number": number,
        "head": {"ref": head, "repo": {"full_name": repo}},
        "base": {"ref": base},
    }


@needs_yq
class BranchCleanup(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("branch-cleanup.yml", "cleanup", "Delete the unmerged branch")

    def cleanup(self, open_pulls=(), routes=(), **env):
        """Runs the step with these pull requests open, and the branch still at the commit the
        pull request closed at, unless routes say otherwise."""
        return run(
            self.script,
            {**ENV, **env},
            [
                *routes,
                route(r"/pulls\?state=open", [list(open_pulls)]),
                route(r"/git/ref/heads/", {"object": {"sha": SHA}}),
                route(r"/git/refs/heads/", method="DELETE"),
            ],
        )

    def test_a_pull_request_reopened_before_the_job_looks_keeps_its_branch(self):
        result = self.cleanup(open_pulls=[pull(3), pull(12, head="feat/x")])
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("DELETE", "git/refs"))
        self.assertIn("feat/x stays: open pull requests #12 use it.", result.log)


if __name__ == "__main__":
    unittest.main()
