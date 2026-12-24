"""Branch Cleanup: the summary the cleanup step writes for each outcome, run as the workflow runs it
with a fake gh."""

import unittest

from fake_api import needs_yq
from fake_gh import HOSTILE, route, run, step

SHA = "a" * 64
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
class BranchCleanupSummary(unittest.TestCase):
    def setUp(self):
        self.script, _ = step("branch-cleanup.yml", "cleanup", "Delete the unmerged branch")

    def cleanup(self, open_pulls=(), ref_sha=SHA, routes=(), **env):
        """Runs the step for pull request 12 closing, with these open pull requests and the
        branch at this commit (None: already gone), unless routes say otherwise."""
        found = [*routes, route(r"/pulls\?state=open", [list(open_pulls)])]
        if ref_sha:
            found.append(route(r"/git/ref/heads/", {"object": {"sha": ref_sha}}))
        found.append(route(r"/git/refs/heads/", method="DELETE"))
        return run(self.script, {**ENV, **env}, found)

    def test_an_unmerged_branch_no_one_uses_is_deleted(self):
        result = self.cleanup(open_pulls=[pull(3)])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("DELETE", "git/refs/heads/feat/x"))
        self.assertTrue(result.summary.startswith("### ✅ Branch cleanup: deleted `feat/x`\n"))
        self.assertIn(
            "Deleted `feat/x`; restore it from the pull request if the work returns.",
            result.summary,
        )
        self.assertIn(
            "- **Pull request:** [#12](https://github.com/owner/repo/pull/12), "
            "closed without merging",
            result.summary,
        )
        self.assertIn(f"- **Branch:** `feat/x` at `{SHA[:12]}`", result.summary)
        self.assertIn("- **Closed by:** [@ada](https://github.com/ada)", result.summary)

    def test_each_branch_that_stays_says_why(self):
        cases = {
            "merged, left to GitHub": dict(MERGED="true"),
            "a fork's branch, left alone": dict(HEAD_REPOSITORY="someone/repo"),
            "left to Dependabot": dict(ACTOR="dependabot[bot]"),
            "long-lived branch, kept": dict(HEAD_REF="Development"),
            "default branch, kept": dict(HEAD_REF="main", DEFAULT_BRANCH="main"),
            "already gone": dict(ref_sha=None),
            "moved, kept": dict(ref_sha="b" * 64),
        }
        for outcome, env in cases.items():
            with self.subTest(outcome):
                result = self.cleanup(**env)
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("DELETE", "git/refs"))
                self.assertTrue(
                    result.summary.startswith(f"### ➖ Branch cleanup: {outcome}\n"), result.summary
                )

    def test_a_merged_branch_is_left_to_a_setting_that_may_be_off(self):
        result = self.cleanup(MERGED="true")
        self.assertIn(
            "`feat/x` merged, so it is left to the repository's Automatically delete head "
            "branches setting, which may be off.",
            result.summary,
        )

    def test_a_merged_fork_branch_is_left_alone_not_to_github(self):
        result = self.cleanup(MERGED="true", HEAD_REPOSITORY="someone/repo")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith("### ➖ Branch cleanup: a fork's branch, left alone\n")
        )
        self.assertNotIn("automatic deletion", result.summary + result.log)

    def test_a_merged_promotion_keeps_its_long_lived_or_default_head(self):
        # The rulesets keep these branches, so GitHub's automatic deletion never removes them.
        cases = {
            "long-lived branch, kept": dict(HEAD_REF="Development", DEFAULT_BRANCH="main"),
            "default branch, kept": dict(HEAD_REF="main", DEFAULT_BRANCH="main"),
        }
        for outcome, env in cases.items():
            with self.subTest(outcome):
                result = self.cleanup(MERGED="true", **env)
                self.assertEqual(result.code, 0, result.log)
                self.assertFalse(result.called("DELETE", "git/refs"))
                self.assertTrue(
                    result.summary.startswith(f"### ➖ Branch cleanup: {outcome}\n"), result.summary
                )
                self.assertIn("so it stays.", result.log)
                self.assertNotIn("automatic deletion", result.summary + result.log)

    def test_a_branch_another_pull_request_uses_stays_and_links_it(self):
        result = self.cleanup(open_pulls=[pull(3, base="feat/x"), pull(5, head="feat/x")])
        self.assertFalse(result.called("DELETE", "git/refs"))
        self.assertIn("### ➖ Branch cleanup: in use, kept", result.summary)
        self.assertIn(
            "`feat/x` stays: open pull requests [#3](https://github.com/owner/repo/pull/3), "
            "[#5](https://github.com/owner/repo/pull/5) use it.",
            result.summary,
        )

    def test_a_refused_deletion_keeps_the_branch_and_gives_github_s_answer(self):
        refused = route(
            r"/git/refs/heads/",
            method="DELETE",
            status=1,
            stderr="gh: Validation Failed (HTTP 422)",
        )
        result = self.cleanup(routes=[refused])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Branch cleanup: deletion refused, kept\n\n"
                "`feat/x` stays: deleting it failed: `gh: Validation Failed (HTTP 422)`\n"
            ),
            result.summary,
        )
        self.assertIn(f"- **Branch:** `feat/x` at `{SHA[:12]}`", result.summary)

    def test_a_failed_lookup_or_deletion_fails_the_job_and_gives_github_s_answer(self):
        cases = {
            "lookup failed": (
                route(r"/git/ref/heads/", status=1, stderr="gh: Forbidden (HTTP 403)"),
                "`feat/x`: looking it up failed: `gh: Forbidden (HTTP 403)`",
            ),
            "deletion failed": (
                route(
                    r"/git/refs/heads/",
                    method="DELETE",
                    status=1,
                    stderr="gh: Server Error (HTTP 502)",
                ),
                "`feat/x`: deleting it failed: `gh: Server Error (HTTP 502)`",
            ),
        }
        for outcome, (failing, lead) in cases.items():
            with self.subTest(outcome):
                result = self.cleanup(routes=[failing])
                self.assertEqual(result.code, 1, result.log)
                self.assertTrue(
                    result.summary.startswith(f"### ❌ Branch cleanup: {outcome}\n\n{lead}\n"),
                    result.summary,
                )
                self.assertIn(f"- **Branch:** `feat/x` at `{SHA[:12]}`", result.summary)

    def test_a_deletion_that_finds_the_branch_gone_says_so(self):
        gone = route(
            r"/git/refs/heads/",
            method="DELETE",
            status=1,
            stderr="gh: Reference does not exist (HTTP 422)",
        )
        result = self.cleanup(routes=[gone])
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ➖ Branch cleanup: already gone\n\n`feat/x` is already gone.\n"
            ),
            result.summary,
        )

    def test_a_deleted_fork_and_a_bot_show_plainly(self):
        result = self.cleanup(HEAD_REPOSITORY="", ACTOR="dependabot[bot]")
        self.assertIn("- **Branch:** `feat/x` in a deleted fork at `aaaaaaaaaaaa`", result.summary)
        self.assertIn(
            "- **Closed by:** [dependabot\\[bot\\]](https://github.com/apps/dependabot)",
            result.summary,
        )

    def test_a_failed_call_fails_the_job_and_says_which_call(self):
        error = "gh: Server Error (HTTP 502)"
        result = self.cleanup(routes=[route(r"/pulls\?state=open", status=1, stderr=error)])
        self.assertEqual(result.code, 1)
        self.assertIn("### ❌ Branch cleanup: could not finish", result.summary)
        self.assertIn(
            f"The call `GET repos/owner/repo/pulls?state=open&per_page=100` failed: `{error}`",
            result.summary,
        )

    def test_hostile_names_come_out_as_code(self):
        result = self.cleanup(HEAD_REF=HOSTILE, ACTOR=HOSTILE)
        shown = "`` x](https://evil.example)|<img src=x>@someone` ``"
        self.assertIn(f"### ✅ Branch cleanup: deleted {shown}", result.summary)
        self.assertIn(f"- **Closed by:** {shown}", result.summary)
        # Only ever inside a code span, which renders no link, tag or mention.
        self.assertEqual(result.summary.count("evil.example"), result.summary.count(shown))


if __name__ == "__main__":
    unittest.main()
