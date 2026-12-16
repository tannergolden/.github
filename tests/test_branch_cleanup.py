"""Branch Cleanup: the step that deletes a closed pull request's unmerged branch, run as the
workflow runs it with a fake gh."""

import re
import unittest

from fake_api import needs_yq
from fake_gh import route, run, step

SHA = "a" * 64
# The event: pull request 12, from feat/x, closes without merging.
ENV = {
    "REPOSITORY": "owner/repo",
    "SERVER": "https://github.com",
    "NUMBER": "12",
    "HEAD_REF": "feat/x",
    "HEAD_SHA": SHA,
    "HEAD_REPOSITORY": "owner/repo",
    "DEFAULT_BRANCH": "Development",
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

    def test_the_default_branch_stays(self):
        result = self.cleanup(HEAD_REF="main", DEFAULT_BRANCH="main")
        self.assertEqual(result.code, 0, result.log)
        self.assertFalse(result.called("DELETE", "git/refs"))
        self.assertIn("main is the default branch, so it stays.", result.log)

    def test_only_a_404_reads_as_gone_and_any_other_failed_lookup_fails_the_job(self):
        cases = {
            "gh: Not Found (HTTP 404)": None,
            "gh: Forbidden (HTTP 403)": "gh: Forbidden (HTTP 403)",
            "gh: Server Error (HTTP 502)": "gh: Server Error (HTTP 502)",
            # A line break in GitHub's answer cannot start another workflow command.
            "gh: Forbidden (HTTP 403)\n::warning::forged 100%": (
                "gh: Forbidden (HTTP 403)%0A::warning::forged 100%25"
            ),
        }
        for error, escaped in cases.items():
            with self.subTest(error):
                result = self.cleanup(routes=[route(r"/git/ref/heads/", status=1, stderr=error)])
                self.assertEqual(result.code, 0 if escaped is None else 1, result.log)
                self.assertFalse(result.called("DELETE", "git/refs"))
                if escaped is None:
                    self.assertIn("feat/x is already gone.", result.log)
                    self.assertNotIn("::warning", result.log)
                else:
                    self.assertIn(
                        f"::error title=Branch cleanup::feat/x: looking it up failed: {escaped}\n",
                        result.log,
                    )
                    self.assertIsNone(re.search(r"^::warning::", result.log, re.M), result.log)

    def test_a_branch_github_will_not_delete_stays_with_a_warning(self):
        # GitHub's answer goes into a workflow command, so a line break in it cannot start another.
        refusal = "gh: Validation Failed (HTTP 422)\n::error::forged 100%"
        deleting = route(r"/git/refs/heads/", method="DELETE", status=1, stderr=refusal)
        result = self.cleanup(routes=[deleting])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "::warning title=Branch cleanup::feat/x stays: deleting it failed: "
            "gh: Validation Failed (HTTP 422)%0A::error::forged 100%25\n",
            result.log,
        )
        self.assertIsNone(re.search(r"^::error::", result.log, re.M), result.log)
        self.assertIn(
            "### ⚠️ Branch cleanup: deletion refused, kept\n\n`feat/x` stays: deleting it failed: "
            "`gh: Validation Failed (HTTP 422) ::error::forged 100%`\n",
            result.summary,
        )

    def test_a_deletion_that_finds_the_branch_gone_reads_as_gone(self):
        for error in ("gh: Reference does not exist (HTTP 422)", "gh: Not Found (HTTP 404)"):
            with self.subTest(error):
                deleting = route(r"/git/refs/heads/", method="DELETE", status=1, stderr=error)
                result = self.cleanup(routes=[deleting])
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("feat/x is already gone.", result.log)
                self.assertNotIn("::warning", result.log)
                self.assertNotIn("::error", result.log)

    def test_any_other_failed_deletion_fails_the_job(self):
        cases = {
            "gh: Forbidden (HTTP 403)": "gh: Forbidden (HTTP 403)",
            "gh: Server Error (HTTP 502)": "gh: Server Error (HTTP 502)",
            "gh: Server Error (HTTP 502)\n::warning::forged 100%": (
                "gh: Server Error (HTTP 502)%0A::warning::forged 100%25"
            ),
        }
        for error, escaped in cases.items():
            with self.subTest(error):
                deleting = route(r"/git/refs/heads/", method="DELETE", status=1, stderr=error)
                result = self.cleanup(routes=[deleting])
                self.assertEqual(result.code, 1, result.log)
                self.assertIn(
                    f"::error title=Branch cleanup::feat/x: deleting it failed: {escaped}\n",
                    result.log,
                )
                self.assertIsNone(re.search(r"^::warning::", result.log, re.M), result.log)

    def test_a_failed_call_fails_the_job_and_names_its_method_and_path(self):
        error = "gh: Server Error (HTTP 502)"
        result = self.cleanup(routes=[route(r"/pulls\?state=open", status=1, stderr=error)])
        self.assertEqual(result.code, 1, result.log)
        self.assertIn(
            f"gh api GET repos/owner/repo/pulls?state=open&per_page=100 failed: {error}",
            result.log,
        )

    def test_a_failed_listing_of_open_pull_requests_prints_an_error(self):
        cases = {
            "gh: Server Error (HTTP 502)": "gh: Server Error (HTTP 502)",
            # A line break in GitHub's answer cannot start another workflow command.
            "gh: Server Error (HTTP 502)\n::warning::forged 100%": (
                "gh: Server Error (HTTP 502)%0A::warning::forged 100%25"
            ),
        }
        for error, escaped in cases.items():
            with self.subTest(error):
                listing = route(r"/pulls\?state=open", status=1, stderr=error)
                result = self.cleanup(routes=[listing])
                self.assertEqual(result.code, 1, result.log)
                self.assertFalse(result.called("DELETE", "git/refs"))
                self.assertIn(
                    "::error title=Branch cleanup::gh api GET "
                    f"repos/owner/repo/pulls?state=open&per_page=100 failed: {escaped}\n",
                    result.log,
                )
                self.assertIsNone(re.search(r"^::warning::", result.log, re.M), result.log)


if __name__ == "__main__":
    unittest.main()
