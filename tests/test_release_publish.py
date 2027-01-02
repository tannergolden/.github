"""release-publish.py: the tag it signs, what it publishes, and how the Release publish job reports
it."""

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fake_gh import git, method_of, needs_yq, route, run, step
from release_repository import LONG_LIVED, Repository
from workflow_files import Context, read, runs

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = "release-publish.yml"
SCRIPT = ROOT / ".github" / "scripts" / "release-publish.py"
spec = importlib.util.spec_from_file_location("release_publish", SCRIPT)
publish = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publish)

URL = "https://github.com/owner/repo/releases/tag/v0.0.1-rc.1"
NOT_FOUND = {"status": 1, "stderr": "gh: Not Found (HTTP 404)"}


def new_key(folder, name, passphrase=""):
    """Makes an SSH key and returns its private and its public half."""
    path = Path(folder, name)
    command = ["ssh-keygen", "-q", "-t", "ed25519", "-N", passphrase, "-C", "a", "-f", str(path)]
    subprocess.run(command, check=True)
    return path.read_text(encoding="utf-8"), path.with_suffix(".pub").read_text(encoding="utf-8")


@needs_yq
class Job(Repository, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.job = read(ROOT / ".github" / "workflows" / WORKFLOW)["jobs"]["publish"]
        script, cls.step_env = step(WORKFLOW, "publish", "Sign the tag and publish")
        cls.script = script.replace(
            "python3 -I .release-workflow/.github/scripts/release-publish.py",
            f"{sys.executable} -I {SCRIPT}",
        )
        with tempfile.TemporaryDirectory() as folder:
            cls.private, cls.public = new_key(folder, "ours")
            cls.locked, _ = new_key(folder, "locked", "a passphrase")
            cls.foreign, _ = new_key(folder, "foreign")

    def setUp(self):
        super().setUp()
        self.release = {"id": 7, "tag_name": "v0.0.1-rc.1", "draft": True, "html_url": URL}
        self.release["body"] = None
        self.topic("patch")
        self.merge("Development", "Preview")

    def run_job(self, *routes, tag="v0.0.1-rc.1", branch="Preview", key=None, verified=True):
        """Runs the step as the caller starts it once the draft is open. The secret has lost its
        last line break, as GitHub's own command line leaves it."""
        self.clock += 1
        clone = self.clone.with_name(f"clone-{self.clock}")
        git(self.origin.parent, "clone", "-q", str(self.origin), str(clone))
        listed = sorted(self.pulls, key=lambda pull: pull["updated_at"], reverse=True)
        answer = {"verified": verified, "reason": "valid" if verified else "unknown_key"}
        return run(
            self.script,
            {
                "REPOSITORY": "owner/repo",
                "BRANCH": branch,
                "COMMIT": self.git("rev-parse", branch).strip(),
                "TAG": tag,
                "RELEASE_ID": "7",
                "SIGNER": "",
                "RELEASE_SIGNING_KEY": self.private.strip() if key is None else key,
                "LONG_LIVED": LONG_LIVED,
                "PRERELEASE_BRANCH": "Preview",
                "RELEASE_BRANCH": "Release",
            },
            [
                *routes,
                *(
                    route(
                        rf"/pulls\?state=closed&base={base}&",
                        [pull for pull in listed if pull["base"]["ref"] == base],
                    )
                    for base in ("Preview", "Release")
                ),
                route(r"/pulls\?state=closed.*&page=1$", listed),
                *self.label_events(),
                *(route(rf"/releases/tags/{re.escape(name)}$", {}) for name in self.published),
                route(r"/releases/tags/", **NOT_FOUND),
                route(r"/commits/\w+/pulls", []),
                route(r"^users/owner$", {"id": 42, "login": "Owner", "name": "Ada Lovelace"}),
                route(r"^users/owner/ssh_signing_keys", [[{"key": self.public}]]),
                route(r"/git/ref/tags/", {"object": {"type": "tag", "sha": "a1"}}),
                route(r"/git/tags/a1$", {"verification": answer}),
                route(r"/releases/7$", {**self.release, "draft": False}, method="PATCH"),
                route(r"/releases/7$", self.release),
                route(r"/releases/latest$", **NOT_FOUND),
            ],
            cwd=clone,
        )

    def sent(self, result):
        """What the step sent to publish the draft, or None where it published nothing."""
        calls = [json.loads(call[-1]) for call in result.calls if method_of(call) == "PATCH"]
        self.assertLessEqual(len(calls), 1)
        return calls[0] if calls else None

    def refused(self, *said, tagged=False, **kwargs):
        result = self.run_job(**kwargs)
        self.assertEqual((result.code, result.outputs), (1, ""), result.log)
        self.assertIn("### ❌ Release publish: refused\n", result.summary)
        for text in said:
            self.assertIn(text, result.summary)
        self.assertIsNone(self.sent(result))
        self.assertEqual(bool(self.git("tag").strip()), tagged)

    def test_these_tests_set_what_the_step_reads(self):
        read_here = set(re.findall(r'env\["(\w+)"\]', SCRIPT.read_text(encoding="utf-8")))
        asked = read_here - {"GITHUB_OUTPUT"} | {publish.SECRET}
        self.assertEqual(set(self.step_env) - {"GH_TOKEN"}, asked)

    def test_it_signs_the_tag_as_the_owner_and_publishes(self):
        result = self.run_job()
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("### ✅ Release publish: `v0.0.1-rc.1`\n", result.summary)
        self.assertEqual(result.outputs, f"release-url={URL}\n")
        self.assertEqual(
            self.sent(result),
            {
                "tag_name": "v0.0.1-rc.1",
                "draft": False,
                "prerelease": True,
                "make_latest": "false",
            },
        )
        fields = "%(objecttype) %(subject)|%(taggername) %(taggeremail)"
        shown = self.git("for-each-ref", f"--format={fields}", "refs/tags").strip()
        owner = "Ada Lovelace <42+Owner@users.noreply.github.com>"
        self.assertEqual(shown, f"tag Release 0.0.1-rc.1|{owner}")
        self.assertEqual(self.git("rev-parse", "v0.0.1-rc.1^{}"), self.git("rev-parse", "Preview"))
        with tempfile.NamedTemporaryFile("w", suffix=".signers") as allowed:
            allowed.write(f"* {self.public}")
            allowed.flush()
            self.git(
                "-c", f"gpg.ssh.allowedSignersFile={allowed.name}", "verify-tag", "v0.0.1-rc.1"
            )
        for secret in self.private.splitlines()[1:-1]:
            self.assertNotIn(secret, result.log + result.summary)

    def test_a_full_release_becomes_the_latest(self):
        self.tag("v0.0.1-rc.1")
        self.merge("Preview", "Release")
        self.release["tag_name"] = "v0.0.1"
        result = self.run_job(tag="v0.0.1", branch="Release")
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(self.sent(result)["make_latest"], "true")
        self.assertFalse(self.sent(result)["prerelease"])

    def test_one_finished_after_a_higher_one_is_not_the_latest(self):
        self.tag("v0.0.9-rc.1")
        self.merge("Preview", "Release")
        self.release["tag_name"] = "v0.0.9"
        for other, expected in (
            ("v0.0.10", "false"),
            ("v0.0.8", "true"),
            # A style that gives no number to compare.
            ("2026.12.1", "true"),
        ):
            with self.subTest(other):
                out = route(r"/releases/latest$", {"tag_name": other})
                result = self.run_job(out, tag="v0.0.9", branch="Release")
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(self.sent(result)["make_latest"], expected)

    def test_a_run_started_again_carries_on(self):
        # The tag is there, and the release still a draft: no key is needed, and no second tag made.
        self.tag("v0.0.1-rc.1", publish=False)
        before = self.git("rev-parse", "v0.0.1-rc.1")
        result = self.run_job(key="")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("signed by an earlier run or by a person", result.summary)
        self.assertEqual(self.git("rev-parse", "v0.0.1-rc.1"), before)
        self.assertIsNotNone(self.sent(result))
        # Once the release is out too, there is nothing left to do.
        self.release["draft"] = False
        result = self.run_job()
        self.assertIn(", published already", result.summary)
        self.assertIsNone(self.sent(result))

    def test_a_key_that_cannot_sign_is_refused_before_any_tag(self):
        self.refused("`v0.0.1-rc.1` is not signed yet", "holds no `RELEASE_SIGNING_KEY`", key="")
        for key in ("no key", self.locked):
            self.refused("is no private SSH key, or it has a passphrase.", key=key)
        self.refused("is not one of the signing keys of `owner`", key=self.foreign)

    def test_a_tag_github_does_not_verify_is_not_published(self):
        said = "GitHub does not verify the tag `v0.0.1-rc.1`: `unknown_key`."
        self.refused(said, verified=False, tagged=True)
        plain = route(r"/git/ref/tags/", {"object": {"type": "commit", "sha": "a1"}})
        result = self.run_job(plain)
        self.assertIn("`v0.0.1-rc.1`: `not signed`", result.summary)
        self.assertIsNone(self.sent(result))

    def test_a_label_changed_since_the_draft_stops_it(self):
        self.pulls[0]["labels"] = [{"name": "semver: minor"}]
        self.refused("The labels count to `v0.1.0-rc.1` now, and the draft is `v0.0.1-rc.1`.")
        self.pulls[0]["labels"] = [{"name": "semver: none"}]
        self.refused("The labels count to `no release` now")

    def test_a_draft_that_is_gone_stops_it(self):
        said = "The draft of `v0.0.1-rc.1` is gone, or names another tag."
        self.release["tag_name"] = "v9.9.9"
        self.refused(said)
        result = self.run_job(route(r"/releases/7$", **NOT_FOUND))
        self.assertIn(said, result.summary)
        self.assertEqual(self.git("tag"), "")

    def test_a_draft_another_commit_took_over_stops_it(self):
        ours = self.git("rev-parse", "Preview").strip()
        for commit, refused in (("c" * 40, True), (ours, False)):
            mark = publish.release.MARKER.format(commit, "d" * 12).replace("\n", "\r\n")
            self.release["body"] = f"{mark}What changed"
            if refused:
                self.refused("The draft of `v0.0.1-rc.1` is for `ccccccc` now")
            else:
                self.assertEqual(self.run_job().code, 0)
        # One that is out names the commit it went out for, whichever run asks.
        self.release["draft"] = False
        self.assertEqual(self.run_job().code, 0)

    def test_a_call_github_refuses_fails_the_job(self):
        error = {"status": 1, "stderr": "gh: Bad Gateway (HTTP 502)"}
        for path in (r"^users/owner$", r"/git/ref/tags/", r"/releases/7$"):
            with self.subTest(path):
                result = self.run_job(route(path, **error))
                self.assertEqual(result.code, 1)
                self.assertIn("### ❌ Release publish: could not finish\n", result.summary)
        # The tag is there by now, and only the last call is left.
        result = self.run_job(route(r"/releases/7$", method="PATCH", **error))
        self.assertEqual((result.code, result.outputs), (1, ""))
        self.assertIn("is tagged, but its release could not be published: `gh:", result.summary)

    def test_it_runs_once_the_checks_and_any_approval_have_passed(self):
        for checks, status, expected in (
            ("success", "success", True),
            ("skipped", "success", False),
            ("success", "failure", False),
            ("success", "cancelled", False),
        ):
            needs = Context(checks=Context(result=checks))
            self.assertEqual(
                runs(self.job["if"], Context(), status=status, needs=needs),
                expected,
                (checks, status),
            )
        self.assertEqual(self.job["needs"], ["checks", "approval"])
        self.assertEqual(self.job["environment"], {"name": "release-signing", "deployment": False})

    def test_a_failed_setup_step_gives_the_job_its_heading(self):
        script, _ = step(WORKFLOW, "publish", "Summarize a failed setup step")
        for outcomes, said in (
            (("failure", "skipped"), "Checking out the repository failed"),
            (("success", "failure"), "Finding the commit this workflow runs from failed"),
            (("success", "success"), "Checking out the release script failed"),
        ):
            with self.subTest(said):
                result = run(script, dict(zip(("CHECKOUT", "SOURCE"), outcomes, strict=True)), [])
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("### ❌ Release publish: could not finish\n", result.summary)
                self.assertIn(said, result.summary)


@needs_yq
class Approval(unittest.TestCase):
    """The job a major's first candidate waits in, which GitHub starts once someone approves it."""

    @classmethod
    def setUpClass(cls):
        cls.job = read(ROOT / ".github" / "workflows" / WORKFLOW)["jobs"]["approval"]
        cls.script, _ = step(WORKFLOW, "approval", "Find who approved it")

    def run_job(self, approvals=(), verified=None):
        sha = "b" * 64
        refs = [
            {"ref": "refs/tags/v2.0.0-rc.10", "object": {"type": "tag", "sha": "c" * 64}},
            {"ref": "refs/tags/v2.0.0-rc.1", "object": {"type": "tag", "sha": sha}},
        ]
        return run(
            self.script,
            {"REPOSITORY": "owner/repo", "RUN_ID": "9", "TAG": "v2.0.0-rc.1"},
            [
                route(r"/actions/runs/9/approvals$", list(approvals)),
                route(r"/git/matching-refs/tags/v2", refs[: 1 if verified is None else 2]),
                route(rf"/git/tags/{sha}$", {"verification": {"verified": verified}}),
            ],
        )

    def answer(self, state, name="major-release"):
        return {"state": state, "environments": [{"name": name}], "user": {"login": "ada"}}

    def test_an_approval_lets_it_go_on(self):
        result = self.run_job([self.answer("rejected"), self.answer("approved")])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "### ✅ Major approval: approved\n\n`ada` approved `v2.0.0-rc.1`.\n", result.summary
        )

    def test_a_tag_a_person_signed_counts_as_one(self):
        result = self.run_job(verified=True)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("### ✅ Major approval: signed\n", result.summary)

    def test_without_either_nothing_is_tagged(self):
        other = [self.answer("approved", "release-signing"), self.answer("rejected")]
        for given in ({}, {"approvals": other}, {"verified": False}):
            with self.subTest(given):
                result = self.run_job(**given)
                self.assertEqual(result.code, 1)
                self.assertIn("### ❌ Major approval: nobody approved it\n", result.summary)

    def test_it_is_skipped_only_where_release_checks_says_so(self):
        for approval, expected in (("true", True), ("false", False), ("", True)):
            for checks in ("success", "skipped"):
                found = Context(result=checks, outputs=Context(approval=approval))
                held = runs(self.job["if"], Context(), Context(), needs=Context(checks=found))
                self.assertEqual(held, expected and checks == "success", (approval, checks))
        checks = read(ROOT / ".github" / "workflows" / WORKFLOW)["jobs"]["checks"]
        self.assertEqual(checks["outputs"], {"approval": "${{ steps.checks.outputs.approval }}"})
        self.assertIn("checks", [each.get("id") for each in checks["steps"]])
        self.assertEqual(self.job["environment"], {"name": "major-release", "deployment": False})


if __name__ == "__main__":
    unittest.main()
