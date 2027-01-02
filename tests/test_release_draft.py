"""release-draft.py: the draft release a merged promotion or hotfix leads to, with its notes, and
how the Release draft job reports it."""

import hashlib
import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

from fake_gh import HOSTILE, git, method_of, needs_yq, route, run, step
from release_repository import LONG_LIVED, Repository
from workflow_files import Context, read, runs

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = "release-draft.yml"
SCRIPT = ROOT / ".github" / "scripts" / "release-draft.py"
spec = importlib.util.spec_from_file_location("release_draft", SCRIPT)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

GROUPS = {
    "changelog": {
        "exclude": {"labels": ["skip me"], "authors": ["octobot"]},
        "categories": [
            {"title": "✨ Features", "labels": ["type: feature"]},
            {
                "title": "🐛 Fixes",
                "labels": ["type: bug"],
                "exclude": {"authors": ["helper"]},
            },
            {"title": "📦 Other", "labels": ["*"], "exclude": {"labels": ["type: ci"]}},
        ],
    }
}


@needs_yq
class Job(Repository, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = read(ROOT / ".github" / "workflows" / WORKFLOW)
        cls.job = cls.workflow["jobs"]["draft"]
        script, cls.step_env = step(WORKFLOW, "draft", "Open the draft")
        cls.script = script.replace(
            "python3 -I .release-workflow/.github/scripts/release-draft.py",
            f"{sys.executable} -I {SCRIPT}",
        )

    def setUp(self):
        super().setUp()
        self.releases = []

    def run_job(self, branch, *routes, commit=None):
        """Runs the step as the push of a merge into the branch starts it."""
        self.clock += 1
        clone = self.clone.with_name(f"clone-{self.clock}")
        git(self.origin.parent, "clone", "-q", str(self.origin), str(clone))
        listed = sorted(self.pulls, key=lambda pull: pull["updated_at"], reverse=True)
        saved = {"id": 7, "draft": True, "html_url": "https://github.com/owner/repo/releases/1"}
        return run(
            self.script,
            {
                "REPOSITORY": "owner/repo",
                "BRANCH": branch,
                "COMMIT": commit or self.git("rev-parse", branch).strip(),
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
                *(
                    route(rf"/releases/tags/{re.escape(name)}$", {"assets": []})
                    for name in self.published
                ),
                route(r"/releases/tags/", status=1, stderr="gh: Not Found (HTTP 404)"),
                route(r"/commits/\w+/pulls", []),
                route(r"/releases\?", [self.releases]),
                route(r"/releases$", saved, method="POST"),
                route(r"/releases/\d+$", saved, method="PATCH"),
            ],
            cwd=clone,
        )

    def drafted(self, name, branch, *routes, **kwargs):
        """Runs the step, checks the tag it gives, and returns what it sent GitHub."""
        result = self.run_job(branch, *routes, **kwargs)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(f"### ✅ Release draft: `{name}`\n", result.summary)
        self.assertIn(f"tag={name}\n", result.outputs)
        sent = [
            (method_of(call), json.loads(call[-1])) for call in result.calls if "--input" in call
        ]
        self.assertEqual(len(sent), 1, result.calls)
        return *sent[0], result

    def refused(self, branch, *said):
        result = self.run_job(branch)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn("### ❌ Release draft: refused\n", result.summary)
        for text in said:
            self.assertIn(text, result.summary)
        self.assertFalse(result.called("POST", "releases"))

    def test_these_tests_set_what_the_step_reads(self):
        read_here = set(re.findall(r'env\["(\w+)"\]', SCRIPT.read_text(encoding="utf-8")))
        self.assertEqual(set(self.step_env) - {"GH_TOKEN"}, read_here - {"GITHUB_OUTPUT"})
        outputs = {
            name: re.search(r"outputs\.([\w-]+) ", spec["value"])[1]
            for name, spec in self.workflow["on"]["workflow_call"]["outputs"].items()
        }
        self.assertEqual({name: name for name in self.job["outputs"]}, outputs)

    def test_a_candidate_its_release_and_a_hotfix(self):
        self.topic("minor", "feat(x): ✨ a")
        self.topic("patch")
        self.merge("Development", "Preview")
        method, sent, result = self.drafted("v0.1.1-rc.1", "Preview")
        self.assertEqual(method, "POST")
        self.assertEqual(
            {key: value for key, value in sent.items() if key != "body"},
            {"tag_name": "v0.1.1-rc.1", "name": "v0.1.1-rc.1", "draft": True, "prerelease": True},
        )
        self.assertIn(
            "version=0.1.1\nprerelease=true\nprevious-tag=\nrelease-id=7\n", result.outputs
        )
        mark, _, text = sent["body"].partition("\n")
        commit = self.git("rev-parse", "Preview").strip()
        self.assertEqual(mark, f"<!-- release-notes {commit} {release.hashed(text)} -->")
        self.assertEqual(
            text,
            "## What's Changed\n\n"
            "* feat(x): ✨ a by @ada in https://github.com/owner/repo/pull/1\n"
            "* fix(x): 🐛 a by @ada in https://github.com/owner/repo/pull/2\n\n"
            "**Full Changelog**: https://github.com/owner/repo/commits/v0.1.1-rc.1\n",
        )
        self.tag("v0.1.1-rc.1")
        self.merge("Preview", "Release")
        _, sent, result = self.drafted("v0.1.1", "Release")
        # A first release's notes hold what its candidate's did, and not only what came after it.
        self.assertIn("/pull/1\n", sent["body"])
        self.assertFalse(sent["prerelease"])
        self.assertIn("version=0.1.1\nprerelease=false\n", result.outputs)
        self.tag("v0.1.1")
        self.topic("patch", "fix(x): 🐛 urgent", base="Release")
        _, sent, result = self.drafted("v0.1.2", "Release")
        self.assertIn("previous-tag=v0.1.1\n", result.outputs)
        self.assertEqual(sent["body"].count("\n* "), 1)
        self.assertIn("* fix(x): 🐛 urgent by @ada in", sent["body"])
        self.assertIn("https://github.com/owner/repo/compare/v0.1.1...v0.1.2\n", sent["body"])

    def test_a_candidate_lists_what_is_new_since_the_one_before(self):
        def listed(name, branch, **kwargs):
            _, sent, result = self.drafted(name, branch, **kwargs)
            start = re.search(r"/(compare|commits)/(\S+)\n$", sent["body"])[2]
            return re.findall(r"/pull/(\d+)\n", sent["body"]), start, result

        self.topic("minor", "feat(x): ✨ a", {"src/a.js": "a"})
        self.merge("Development", "Preview")
        self.assertEqual(listed("v0.1.0-rc.1", "Preview")[:2], (["1"], "v0.1.0-rc.1"))
        self.tag("v0.1.0-rc.1")
        self.topic("patch", "fix(x): 🐛 b", {"src/b.js": "b"})
        self.merge("Development", "Preview")
        found, start, result = listed("v0.1.1-rc.2", "Preview")
        self.assertEqual((found, start), (["3"], "v0.1.0-rc.1...v0.1.1-rc.2"))
        self.assertIn(
            "**Changes:** 2, with 1 new since `v0.1.0-rc.1`, in the notes by group", result.summary
        )
        self.assertIn("previous-tag=\n", result.outputs)
        # Tagged, but its release failed, so the next one tells of its changes too.
        self.tag("v0.1.1-rc.2", publish=False)
        self.assertEqual(listed("v0.1.1-rc.2", "Preview")[0], ["3"])
        second = self.git("rev-parse", "Preview").strip()
        self.topic("patch", "fix(x): 🐛 c", {"src/c.js": "c"})
        self.merge("Development", "Preview")
        found, start, _ = listed("v0.1.2-rc.3", "Preview")
        self.assertEqual((found, start), (["3", "5"], "v0.1.0-rc.1...v0.1.2-rc.3"))
        self.tag("v0.1.2-rc.3")
        # An earlier one that runs again starts where it did.
        self.assertEqual(listed("v0.1.1-rc.2", "Preview", commit=second)[0], ["3"])
        # The full release lists them all.
        self.merge("Preview", "Release")
        found, start, _ = listed("v0.1.2", "Release")
        self.assertEqual((found, start), (["1", "3", "5"], "v0.1.2"))
        self.tag("v0.1.2")
        # After it, the first candidate starts there, and the next at that one, also where a hotfix
        # went out between the two.
        self.topic("patch", "fix(x): 🐛 d", {"src/d.js": "d"})
        self.merge("Development", "Preview")
        found, start, _ = listed("v0.1.3-rc.1", "Preview")
        self.assertEqual((found, start), (["8"], "v0.1.2...v0.1.3-rc.1"))
        self.tag("v0.1.3-rc.1")
        self.topic("patch", "fix(x): 🐛 urgent", {"src/u.js": "u"}, base="Release")
        self.tag("v0.1.4")
        self.merge("Release", "Development")
        self.topic("patch", "fix(x): 🐛 e", {"src/e.js": "e"})
        self.merge("Development", "Preview")
        found, start, result = listed("v0.1.6-rc.1", "Preview")
        self.assertEqual((found, start), (["12"], "v0.1.3-rc.1...v0.1.6-rc.1"))
        self.assertIn("previous-tag=v0.1.4\n", result.outputs)

    def test_a_run_started_again_makes_no_second_draft(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        ours = {"id": 5, "tag_name": "v0.0.1-rc.1", "draft": True, "html_url": "https://a"}
        files = [{"id": 31, "name": "a.zip"}]
        written = self.mark("Preview", "a")
        for body, sends in (
            ("", True),
            (written, True),
            # Saved unchanged in GitHub's editor.
            (written.replace("\n", "\r\n").strip(), True),
            (f"{written}By hand\n", False),
            ("By hand", False),
        ):
            with self.subTest(body):
                self.releases = [{**ours, "body": body, "assets": files}]
                result = self.run_job("Preview")
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("build=true\n", result.outputs)
                self.assertEqual(result.called("PATCH", "/releases/5"), sends)
                self.assertFalse(result.called("POST", "releases"))
                self.assertFalse(result.called("DELETE", "assets"))
        # Once the tag is there, it says the version, and a published release is left alone.
        self.tag("v0.0.1-rc.1")
        self.releases = [{**ours, "draft": False, "body": "a"}]
        result = self.run_job("Preview")
        self.assertIn("tag=v0.0.1-rc.1\n", result.outputs)
        self.assertIn(", published already", result.summary.replace("- **Release:** pub", ", pub"))
        self.assertFalse(result.called("PATCH", "releases"))
        # Its files are out, so a build may not replace them.
        self.assertIn("build=false\n", result.outputs)
        self.merge("Preview", "Release")
        self.tag("v0.0.1", publish=False)
        self.releases = []
        self.drafted("v0.0.1", "Release")

    def mark(self, commit, text, changed=""):
        """Notes as an earlier run wrote them for the commit, and as a person CHANGED them."""
        sha = self.git("rev-parse", commit).strip()
        return release.MARKER.format(sha, release.hashed(text)) + (changed or text) + "\n"

    def test_a_draft_an_earlier_commit_left_is_taken_over_without_its_files(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.0.1-rc.1")
        self.merge("Preview", "Release")
        self.tag("v0.0.1")
        # Two hotfixes that get the same version, since the first one's release failed.
        self.topic("patch", "fix(x): 🐛 b", {"src/b.js": "b"}, base="Release")
        first = self.git("rev-parse", "Release").strip()
        self.topic("patch", "fix(x): 🐛 c", {"src/c.js": "c"}, base="Release")
        draft = {"id": 5, "tag_name": "v0.0.2", "draft": True, "html_url": "https://a"}
        draft["assets"] = [{"id": 31, "name": "a.zip"}, {"id": 32, "name": "b.zip"}]
        gone = route(r"/releases/assets/\d+$", method="DELETE")
        for changed, said in (("", "without its files"), ("By hand", "and with a person's notes")):
            with self.subTest(changed):
                self.releases = [{**draft, "body": self.mark(first, "a", changed)}]
                method, sent, result = self.drafted("v0.0.2", "Release", gone)
                self.assertEqual(method, "PATCH")
                self.assertTrue(result.called("DELETE", "/releases/assets/31"))
                self.assertTrue(result.called("DELETE", "/releases/assets/32"))
                self.assertIn(f"a draft made for `{first[:7]}`, brought over", result.summary)
                self.assertIn(said, result.summary)
                commit = self.git("rev-parse", "Release").strip()
                self.assertTrue(sent["body"].startswith(f"<!-- release-notes {commit} "))
                self.assertEqual("By hand" in sent["body"], bool(changed))
                self.assertEqual("fix(x): 🐛 c" in sent["body"], not changed)
        # The notes still count as a person's the next time.
        self.releases = [{**draft, "body": sent["body"]}]
        result = self.run_job("Release")
        self.assertIn("a draft with a person's notes, left as they are", result.summary)
        self.assertFalse(result.called("DELETE", "assets"))

    def test_a_tagged_candidate_can_run_again_after_a_hotfix(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.0.1-rc.1")
        self.merge("Preview", "Release")
        self.tag("v0.0.1")
        self.topic("patch", "fix(x): 🐛 b", {"src/b.js": "b"})
        self.merge("Development", "Preview")
        self.tag("v0.0.2-rc.1", publish=False)
        self.topic("patch", "fix(x): 🐛 urgent", {"src/c.js": "c"}, base="Release")
        self.tag("v0.0.3")
        _, sent, result = self.drafted("v0.0.2-rc.1", "Preview")
        self.assertIn("previous-tag=v0.0.1\n", result.outputs)
        self.assertEqual(sent["body"].count("\n* "), 1)
        self.assertIn("* fix(x): 🐛 b by", sent["body"])

    def test_two_drafts_of_one_name_are_for_a_person_to_sort_out(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        one = {"tag_name": "v0.0.1-rc.1", "draft": True, "html_url": "https://a", "body": ""}
        self.releases = [{**one, "id": 1}, {**one, "id": 2}]
        self.refused("Preview", "2 drafts name `v0.0.1-rc.1`, and only one can be published.")

    def test_nothing_to_release_sets_no_tag(self):
        self.topic("none", "docs: 📝 a", {"docs/a.md": "a"})
        self.merge("Development", "Preview")
        first = self.git("rev-parse", "Preview").strip()
        result = self.run_job("Preview")
        self.assertEqual((result.code, result.outputs), (0, ""), result.log)
        self.assertIn("### ➖ Release draft: nothing to release\n", result.summary)
        self.assertIn("nothing it holds changes what ships.", result.summary)
        # A run for an earlier merge finds that a later one took its changes out.
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.0.1-rc.1")
        result = self.run_job("Preview", commit=first)
        self.assertIn("`v0.0.1-rc.1` holds this commit already.", result.summary)

    def test_a_promotion_with_no_published_candidate_is_refused(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        self.merge("Preview", "Release")
        self.refused("Release", "The latest commit of `Preview` is no release candidate")

    def test_a_squashed_promotion_is_refused_and_can_be_merged_again(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.0.1-rc.1")
        self.git("switch", "-q", "Release")
        self.git("merge", "-q", "--squash", "Preview")
        self.merged(self.commit("chore: 🚀 a", {}), "chore: 🚀 a", None, "Release", "Preview")
        self.refused("Release", "The promotion into `Release` was squashed")
        self.merge("Preview", "Release")
        _, sent, _ = self.drafted("v0.0.1", "Release")
        self.assertEqual(sent["body"].count("\n* "), 1)
        self.tag("v0.0.1")
        # The commit the squash left is no hotfix the next promotion lacks, and no change.
        self.topic("patch", "fix(x): 🐛 b")
        self.merge("Development", "Preview")
        _, sent, _ = self.drafted("v0.0.2-rc.1", "Preview")
        self.assertEqual(sent["body"].count("\n* "), 1)

    def test_a_hotfix_merged_meanwhile_holds_back_no_earlier_release(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.0.1-rc.1")
        self.merge("Preview", "Release")
        promoted = self.git("rev-parse", "Release").strip()
        self.topic("patch", "fix(x): 🐛 urgent", {"src/b.js": "b"}, base="Release")
        _, sent, _ = self.drafted("v0.0.1", "Release", commit=promoted)
        self.assertNotIn("urgent", sent["body"])
        self.git("tag", "v0.0.1", promoted)
        self.drafted("v0.0.2", "Release")

    def test_a_hotfix_takes_out_the_promotion_whose_release_failed(self):
        self.topic("minor", "feat(x): ✨ a")
        self.merge("Development", "Preview")
        self.tag("v0.1.0-rc.1")
        self.merge("Preview", "Release")
        promoted = self.git("rev-parse", "Release").strip()
        # One that ships nothing, such as a fix to the workflow, leaves what the candidate was.
        self.topic("none", "ci: 🤖 a", {".github/a.yml": "a"}, base="Release")
        _, sent, result = self.drafted("v0.1.0", "Release")
        self.assertEqual(sent["body"].count("\n* "), 2)
        self.assertIn("build=false\n", result.outputs)
        self.assertIn("- **Files:** none, as `v0.1.0-rc.1` has them\n", result.summary)
        self.topic("patch", "fix(x): 🐛 urgent", {"src/b.js": "b"}, base="Release")
        self.topic("none", "ci: 🤖 b", {".github/a.yml": "b"}, base="Release")
        _, sent, result = self.drafted("v0.1.1", "Release")
        self.assertEqual(sent["body"].count("\n* "), 4)
        self.assertIn("build=true\n", result.outputs)
        self.tag("v0.1.1")
        result = self.run_job("Release", commit=promoted)
        self.assertIn("`v0.1.1` holds this commit already.", result.summary)

    def test_a_hotfix_takes_out_one_before_it_that_failed(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.0.1-rc.1")
        self.merge("Preview", "Release")
        self.tag("v0.0.1")
        self.topic("patch", "fix(x): 🐛 urgent", {"src/b.js": "b"}, base="Release")
        self.topic("none", "ci: 🤖 a", {".github/a.yml": "a"}, base="Release")
        _, sent, _ = self.drafted("v0.0.2", "Release")
        self.assertIn("urgent", sent["body"])

    def test_a_hotfix_with_no_label_goes_by_its_files(self):
        self.topic("minor", "feat(x): ✨ a")
        self.merge("Development", "Preview")
        self.tag("v0.1.0-rc.1")
        self.merge("Preview", "Release")
        self.tag("v0.1.0")
        self.topic(None, "docs: 📝 a", {"docs/a.md": "a"}, base="Release")
        result = self.run_job("Release")
        self.assertEqual((result.code, result.outputs), (0, ""), result.log)
        self.assertIn("nothing it holds changes what ships.", result.summary)
        # One pushed straight to the branch does too.
        self.commit("docs: 📝 b", {"docs/b.md": "b"})
        self.assertEqual(self.run_job("Release").outputs, "")
        # Whatever it adds, a hotfix is a patch.
        self.topic(None, "feat(x): ✨ b", {"src/b.js": "b"}, base="Release")
        self.drafted("v0.1.1", "Release")
        # A major no administrator chose counts for nothing.
        self.topic("major", "fix(x): 🐛 c", {"src/c.js": "c"}, base="Release")
        self.events[len(self.pulls)] = [("writer", "major")]
        self.drafted("v0.1.1", "Release")
        self.events[len(self.pulls)] = [("owner", "major")]
        self.refused("Release", "A hotfix is a patch, and this one is labeled `semver: major`.")

    def shipped(self, *assets, held=(), damaged=False, **more):
        """Drafts the release of a candidate that holds ASSETS, by name and text, on a draft that
        has HELD. Returns the names it copied and the run."""
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.0.1-rc.1")
        self.merge("Preview", "Release")
        named = {
            name: f"sha256:{hashlib.sha256(text.encode()).hexdigest()}" for name, text in assets
        }
        listed = [
            {"id": number, "name": name, "digest": named[name]}
            for number, (name, _) in enumerate(assets, 1)
        ]
        draft = {"id": 7, "html_url": "https://a", "draft": True}
        draft["assets"] = [{"name": name, "digest": named[name]} for name in held]
        routes = [
            route(r"/releases/tags/v0\.0\.1-rc\.1$", {"assets": listed}),
            route(r"/releases$", draft, method="POST"),
            *(
                route(rf"/releases/assets/{number}$", "cut short" if damaged else text)
                for number, (_, text) in enumerate(assets, 1)
            ),
        ]
        routes.append(route(r"^$", more.get("upload", ""), status=more.get("status", 0)))
        result = self.run_job("Release", *routes)
        sent = [call for call in result.calls if call[:2] == ["release", "upload"]]
        self.assertTrue(all(call[2] == "v0.0.1" for call in sent))
        return [Path(call[3]).name for call in sent], result

    def test_a_release_ships_its_candidate_s_files(self):
        sent, result = self.shipped(("a.zip", "a"), ("b.zip", "b"), held=["b.zip"])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(sent, ["a.zip"])
        self.assertIn("build=false\n", result.outputs)
        self.assertIn("- **Files:** 2, as `v0.0.1-rc.1` has them\n", result.summary)

    def test_only_what_no_candidate_built_is_built(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        self.assertIn("build=true\n", self.run_job("Preview").outputs)
        self.tag("v0.0.1-rc.1")
        self.merge("Preview", "Release")
        self.tag("v0.0.1")
        self.topic("patch", "fix(x): 🐛 urgent", {"src/b.js": "b"}, base="Release")
        self.assertIn("build=true\n", self.run_job("Release").outputs)

    def test_a_file_that_arrives_damaged_or_not_at_all_stops_it(self):
        sent, result = self.shipped(("a.zip", "a"), damaged=True)
        self.assertEqual((sent, result.code, result.outputs), ([], 1, ""))
        self.assertIn("`a.zip` arrived damaged from `v0.0.1-rc.1`", result.summary)

    def test_an_upload_github_refuses_stops_it(self):
        _, result = self.shipped(("a.zip", "a"), status=1)
        self.assertEqual((result.code, result.outputs), (1, ""))
        self.assertIn("`a.zip` could not be copied from `v0.0.1-rc.1`: `", result.summary)

    def test_the_repository_s_groups_sort_the_notes(self):
        self.git("switch", "-q", "Development")
        self.commit("chore: 🔧 a", {".github/release.yml": json.dumps(GROUPS, ensure_ascii=False)})
        self.git("branch", "-f", "Preview", "Development")
        for title, label, author in (
            ("fix(x): 🐛 a", "type: bug", "ada"),
            ("feat(x): ✨ b", "type: feature", "ada"),
            ("chore(x): 🔧 c", "type: chore", "ada"),
            ("ci(x): 🤖 d", "type: ci", "ada"),
            ("fix(x): 🐛 e", "skip me", "ada"),
            ("fix(x): 🐛 f", "type: bug", "octobot"),
            ("fix(x): 🐛 g", "type: bug", "helper"),
        ):
            self.topic("patch", title)
            self.pulls[-1]["labels"].append({"name": label})
            self.pulls[-1]["user"]["login"] = author
        self.merge("Development", "Preview")
        _, sent, _ = self.drafted("v0.0.7-rc.1", "Preview")
        shown = re.findall(r"^(?:###|\*) (.*?)(?: by .*)?$", sent["body"], re.MULTILINE)
        wanted = ["✨ Features", "feat(x): ✨ b", "🐛 Fixes", "fix(x): 🐛 a", "📦 Other"]
        # The commit nobody opened a pull request for is a change too.
        self.assertEqual(shown, [*wanted, "chore: 🔧 a", "chore(x): 🔧 c", "fix(x): 🐛 g"])

    def test_groups_github_could_not_read_stop_it(self):
        for text, said in (("changelog: [a", "cannot be read"), ("a: b", "it is not laid out as")):
            with self.subTest(text):
                self.topic("patch", files={".github/release.yml": text, "src/a.js": text})
                self.merge("Development", "Preview")
                result = self.run_job("Preview")
                self.assertEqual(result.code, 1)
                self.assertIn(said, result.summary)

    def test_a_title_cannot_mention_or_link(self):
        self.topic("patch", HOSTILE)
        self.merge("Development", "Preview")
        _, sent, result = self.drafted("v0.0.1-rc.1", "Preview")
        self.assertIn(
            r"x\](https://evil.example)\|\<img src=x\>@" + "\u200bsomeone\\`", sent["body"]
        )
        self.assertNotIn(HOSTILE, result.summary)
        self.assertEqual(release.words("run `a_b @c` on *d*"), r"run `a_b @c` on \*d\*")

    def test_long_notes_end_with_the_full_changelog(self):
        change = release.version.Change(1, "a" * 200, "patch", "", None, None)
        tag = release.version.Tag((1, 0, 0), 0)
        landed = release.Landed(tag, "", "v0.9.0", [change] * 1000)
        text = release.notes("owner/repo", "v1.0.0", landed, (None, set(), set()))
        self.assertLess(len(text), 125_000)
        self.assertRegex(
            text, r"a\n\n…and more, which .*\n\n\*\*Full Changelog\*\*: \S+v1\.0\.0\n$"
        )

    def test_a_draft_github_refuses_fails_the_job(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        no = route(r"/releases$", method="POST", status=1, stderr="gh: Bad Gateway (HTTP 502)")
        result = self.run_job("Preview", no)
        self.assertEqual((result.code, result.outputs), (1, ""))
        self.assertIn("The draft for `v0.0.1-rc.1` could not be written: `gh: Bad", result.summary)

    def test_it_runs_on_a_push_to_either_branch(self):
        inputs = Context(**{"prerelease-branch": "Preview", "release-branch": "Release"})
        for event, branch, expected in (
            ("push", "Preview", True),
            ("push", "Release", True),
            ("push", "Development", False),
            ("pull_request", "Release", False),
        ):
            github = Context(event_name=event, ref_name=branch)
            self.assertEqual(runs(self.job["if"], github, inputs), expected, (event, branch))

    def test_a_failed_setup_step_gives_the_job_its_heading(self):
        script, _ = step(WORKFLOW, "draft", "Summarize a failed setup step")
        for outcomes, said in (
            (("failure", "skipped"), "Checking out the repository failed"),
            (("success", "failure"), "Finding the commit this workflow runs from failed"),
            (("success", "success"), "Checking out the release script failed"),
        ):
            with self.subTest(said):
                result = run(script, dict(zip(("CHECKOUT", "SOURCE"), outcomes, strict=True)), [])
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("### ❌ Release draft: could not finish\n", result.summary)
                self.assertIn(said, result.summary)


if __name__ == "__main__":
    unittest.main()
