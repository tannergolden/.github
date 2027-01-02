"""release-version.py: the version a promotion or a hotfix leads to, counted from the labels of the
pull requests it holds, and how the Next version job of Pull Request Triage reports it."""

import importlib.util
import json
import random
import re
import sys
import unittest
from pathlib import Path

from fake_gh import HOSTILE, git, method_of, needs_yq, route, run, step
from release_repository import LONG_LIVED, SETTINGS, Repository
from workflow_files import Context, read, runs

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = "pull-request-triage.yml"
SCRIPT = ROOT / ".github" / "scripts" / "release-version.py"
spec = importlib.util.spec_from_file_location("release_version", SCRIPT)
version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(version)

BOT = {"login": "github-actions[bot]"}


def tags(*names):
    return {version.parse(name) for name in names}


class Count(unittest.TestCase):
    """The arithmetic, with no repository."""

    def test_labels_count_in_the_order_they_merged(self):
        for base, labels, wanted in (
            ("v0.0.0", "minor " * 10 + "patch patch", "v0.10.2"),
            ("v0.4.0", "minor minor patch patch patch", "v0.6.3"),
            ("v1.4.0", "minor minor patch patch patch", "v1.6.3"),
            ("v0.4.2", "patch none minor", "v0.5.0"),
            ("v0.4.2", "none none", "v0.4.2"),
            ("v0.4.2", "", "v0.4.2"),
            # A major takes in all that ships with it, before it and after it, and only once.
            ("v0.41.3", "minor major patch minor", "v1.0.0"),
            ("v1.2.3", "major major", "v2.0.0"),
        ):
            with self.subTest(base=base, labels=labels):
                core = version.count(version.parse(base).core, labels.split())
                self.assertEqual(version.named(core), wanted)

    def test_any_order_gives_what_a_count_by_hand_does(self):
        chance = random.Random(7)
        for _ in range(500):
            base = tuple(chance.randrange(4) for _ in range(3))
            labels = chance.choices(["none", "patch", "minor"], k=chance.randrange(12))
            minors = [at for at, label in enumerate(labels) if label == "minor"]
            after = labels[minors[-1] + 1 :] if minors else labels
            patches = after.count("patch") + (0 if minors else base[2])
            wanted = (base[0], base[1] + len(minors), patches)
            self.assertEqual(version.count(base, labels), wanted, (base, labels))
            # A change that merges later never lowers it.
            for label in ("none", "patch", "minor", "major"):
                self.assertGreaterEqual(version.count(base, [*labels, label]), wanted)

    def test_a_candidate_s_number_never_goes_down_and_is_never_used_twice(self):
        for there, labels, wanted in (
            ("v0.4.0", "patch", "v0.4.1-rc.1"),
            ("v0.4.0 v0.4.1-rc.1", "patch none", "v0.4.1-rc.2"),
            # A patch goes on with the candidates of its minor version, and a minor starts anew.
            ("v0.4.0 v0.4.1-rc.1", "patch patch", "v0.4.2-rc.2"),
            ("v0.4.0 v0.5.0-rc.1", "minor patch", "v0.5.1-rc.2"),
            ("v0.4.0 v0.5.0-rc.1 v0.5.1-rc.2", "minor patch patch patch", "v0.5.3-rc.3"),
            ("v0.4.0 v0.5.0-rc.1 v0.5.1-rc.2", "minor patch minor", "v0.6.0-rc.1"),
            ("v0.4.0 v0.5.0-rc.1 v0.5.1-rc.2", "minor patch major", "v1.0.0-rc.1"),
            # So does a full release, whose own candidates are done.
            ("v0.4.0 v0.4.0-rc.1 v0.4.0-rc.2", "patch", "v0.4.1-rc.1"),
            # A label was lowered after the candidate went out.
            ("v0.4.0 v0.5.0-rc.1", "patch", "v0.5.0-rc.2"),
            ("v0.4.0 v1.0.0-rc.1 v1.0.0-rc.2", "minor", "v1.0.0-rc.3"),
            ("v0.4.0 v0.3.0-rc.9", "minor", "v0.5.0-rc.1"),
        ):
            with self.subTest(there=there, labels=labels):
                tag = version.next_candidate((0, 4, 0), labels.split(), tags(*there.split()))
                self.assertEqual(version.named(*tag), wanted)
        self.assertIsNone(version.next_candidate((0, 4, 0), ["none"], tags("v0.4.0")))
        with self.assertRaisesRegex(version.Refused, "leads to v0.5.0, but a tag"):
            version.next_candidate((0, 4, 0), ["minor"], tags("v0.4.0", "v0.5.0"))

    def test_a_hotfix_takes_the_next_patch_no_tag_has(self):
        for there, wanted in (
            ("v0.4.0", "v0.4.1"),
            ("v0.4.0 v0.4.1-rc.1 v0.4.2-rc.1 v0.5.0-rc.1", "v0.4.3"),
        ):
            tag = version.next_patch((0, 4, 0), tags(*there.split()))
            self.assertEqual(version.named(*tag), wanted)

    def test_only_a_version_or_a_candidate_is_read_as_one(self):
        self.assertEqual(version.parse("v1.20.3"), ((1, 20, 3), 0))
        self.assertEqual(version.parse("v1.0.0-rc.12"), ((1, 0, 0), 12))
        for name in ("1.0.0", "v1.0", "v01.0.0", "v1.0.0-rc.0", "v1.0.0-beta.1", "v1.0.0+a", "v1"):
            self.assertIsNone(version.parse(name), name)


@needs_yq
class Job(Repository, unittest.TestCase):
    """The job, over a made-up repository with the four branches."""

    closed, tracked = [], True

    @classmethod
    def setUpClass(cls):
        cls.job = read(ROOT / ".github" / "workflows" / WORKFLOW)["jobs"]["pr-version"]
        script, cls.step_env = step(WORKFLOW, "pr-version", "Count the version and keep the note")
        cls.script = script.replace(
            "python3 -I .release-workflow/.github/scripts/release-version.py",
            f"{sys.executable} -I {SCRIPT}",
        )

    def run_job(self, head, base, label=None, *routes, state="open"):
        """Runs the step for a pull request that would merge one branch into another, or with
        STATE '' or 'closed' for every open one."""
        git(self.origin.parent, "clone", "-q", str(self.origin), str(self.clone))
        commit = self.git("rev-parse", head).strip()
        listed = sorted(self.pulls, key=lambda pull: pull["updated_at"], reverse=True)
        result = run(
            self.script,
            {
                "REPOSITORY": "owner/repo",
                "NUMBER": "99",
                "BASE_REF": base,
                "HEAD_REF": head,
                "HEAD_SHA": commit,
                "STATE": state,
                "LONG_LIVED": LONG_LIVED,
                "PRERELEASE_BRANCH": "Preview",
                "RELEASE_BRANCH": "Release",
            },
            [
                *routes,
                route(r"repo$", {"has_pull_requests": True, "has_issues": self.tracked}),
                route(r"/issues\?state=closed&", self.closed),
                *(
                    route(
                        rf"/pulls\?state=open&base={base}&",
                        [pull for pull in self.opened if pull["base"]["ref"] == base],
                    )
                    for base in ("Preview", "Release")
                ),
                route(r"/issues/\d+/comments\?", [self.comments]),
                route(r"/issues/\d+/comments$", method="POST"),
                route(r"/issues/comments/\d+$", method="PATCH"),
                route(r"/issues/99/labels", [{"name": f"semver: {label}"}] if label else []),
                route(r"/pulls\?state=closed.*&page=1$", listed),
                route(r"/pulls\?state=closed&base=Release&", listed),
                *self.label_events(),
                *(route(rf"/releases/tags/{re.escape(name)}$", {}) for name in self.published),
                route(r"/releases/tags/", status=1, stderr="gh: Not Found (HTTP 404)"),
                route(r"/commits/\w+/pulls", []),
            ],
            cwd=self.clone,
        )
        return result

    def leads_to(self, wanted, head="Development", base="Preview", label=None):
        result = self.run_job(head, base, label)
        self.assertEqual(result.code, 0, result.log)
        heading = "nothing to release" if wanted is None else f"`{wanted}`"
        self.assertIn(f"Next version: {heading}\n", result.summary)
        # The clone goes, so the next question starts from what the repository holds then.
        self.clone.rename(self.clone.with_name(f"clone-{self.clock}"))
        return result

    def notes(self, result):
        """Each note the run wrote, as (method, path, body)."""
        return [
            (method_of(call), next(a for a in call if a.startswith("repos/")), json.loads(call[-1]))
            for call in result.calls
            if "--input" in call
        ]

    def open(self, number, head, base, repo="owner/repo"):
        """Opens a pull request a run for every note finds."""
        commit = self.git("rev-parse", head).strip()
        branch = {"ref": head, "sha": commit, "repo": {"full_name": repo}}
        self.opened.append({"number": number, "base": {"ref": base}, "head": branch, "labels": []})

    def test_these_tests_set_what_the_step_reads(self):
        read_here = set(re.findall(r'env\["(\w+)"\]', SCRIPT.read_text(encoding="utf-8")))
        self.assertEqual(set(self.step_env) - {"GH_TOKEN"}, read_here)

    def test_a_candidate_whose_issue_was_closed_is_not_released(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.0.1-rc.1")
        mark = "<!-- release-suggestion: release v0.0.1-rc.1{} -->\n\nText"
        self.closed = [{"number": 40, "body": mark.format("")}, {"number": 39, "body": None}]
        self.leads_to("v0.0.1", "Preview", "Release")
        self.closed[0]["body"] = mark.format(" closed")
        self.clock, self.tracked = self.clock + 1, False
        self.leads_to("v0.0.1", "Preview", "Release")
        self.clock, self.tracked = self.clock + 1, True
        result = self.run_job("Preview", "Release")
        self.clone.rename(self.clone.with_name(f"clone-{self.clock}"))
        self.assertEqual(result.code, 1, result.log)
        self.assertIn("The full release of `v0.0.1-rc.1` was skipped", result.summary)
        self.assertIn("Reopen #40 to release it, or promote a later candidate.", result.summary)
        # A later candidate has an issue of its own.
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.0.2-rc.1")
        self.leads_to("v0.0.2", "Preview", "Release")

    def test_a_repository_from_its_first_candidate_to_a_hotfix(self):
        self.topic("minor", "feat(x): ✨ a")
        self.topic("patch")
        self.topic("none", "docs: 📝 a", {"docs/a.md": "a"})
        result = self.leads_to("v0.1.1-rc.1")
        self.assertIn(
            "- **Last release:** none yet, so the count starts at v0.0.0\n", result.summary
        )
        self.assertIn("- **Changes:** 3, in the order they merged\n", result.summary)
        self.assertIn("| #1 `feat(x): ✨ a` | `minor`, by its label |\n", result.summary)
        self.merge("Development", "Preview")
        self.tag("v0.1.1-rc.1")
        self.leads_to("v0.1.1", "Preview", "Release")
        # A fix found on the candidate takes a number of its own, and the release follows it.
        self.topic("patch")
        self.leads_to("v0.1.2-rc.2")
        self.merge("Development", "Preview")
        self.tag("v0.1.2-rc.2")
        self.merge("Preview", "Release")
        self.tag("v0.1.2")
        self.leads_to(None)
        self.topic("minor", "feat(x): ✨ b")
        self.assertIn("- **Last release:** `v0.1.2`\n", self.leads_to("v0.2.0-rc.1").summary)
        # A hotfix is a patch to the release, and counts once in what follows it.
        self.git("switch", "-q", "-c", "hotfix/x", "Release")
        self.commit("fix(x): 🐛 b", {"src/b.js": "b"})
        self.leads_to("v0.1.3", "hotfix/x", "Release", "patch")
        self.leads_to(None, "hotfix/x", "Release", "none")
        self.topic("patch", base="Release", files={"src/b.js": "b"})
        self.tag("v0.1.3")
        result = self.run_job("Development", "Preview")
        self.assertEqual(result.code, 1)
        self.assertIn(
            "It lacks a hotfix `Release` holds: `fix(x): 🐛 a`. Merge `Release`", result.summary
        )
        self.clone.rename(self.clone.with_name("clone-hotfix"))
        self.git("switch", "-q", "-c", "chore/back-merge-0-1-3", "Development")
        self.git("merge", "-q", "--no-ff", "-m", "chore: a", "Release")
        self.merge("chore/back-merge-0-1-3", "Development")
        result = self.leads_to("v0.2.0-rc.1")
        self.assertIn("- **Changes:** 1, in", result.summary)

    def test_a_promotion_into_release_needs_a_published_candidate(self):
        self.topic("minor", "feat(x): ✨ a")
        self.merge("Development", "Preview")
        result = self.run_job("Preview", "Release")
        self.assertEqual(result.code, 1)
        self.assertIn("### ❌ Next version: not yet\n", result.summary)
        self.assertIn("The latest commit of `Preview` is no release candidate", result.summary)
        self.clone.rename(self.clone.with_name("clone-1"))
        self.tag("v0.1.0-rc.1", publish=False)
        result = self.run_job("Preview", "Release")
        self.assertEqual(result.code, 1)
        self.assertIn("`v0.1.0-rc.1` is not published yet.", result.summary)

    def test_a_label_the_files_disagree_with_is_named(self):
        self.topic("patch", "feat(x): ✨ a")
        self.topic(None)
        chosen = self.topic("patch", "feat(x): ✨ b")
        self.events[chosen] = [("owner", "patch")]
        self.git("switch", "-q", "Development")
        self.commit("fix(x): 🐛 pushed", {"src/c.js": "c"})
        result = self.leads_to("v0.0.4-rc.1")
        for row in (
            "| #1 `feat(x): ✨ a` | `patch`, by its label; `its files call for minor` |",
            "| #2 `fix(x): 🐛 a` | `patch`, by its files, since it has no label |",
            "| #3 `feat(x): ✨ b` | `patch`, by its label, set by an administrator |",
            "| `fix(x): 🐛 pushed` | `patch`, by its files, since no pull request merged it |",
        ):
            self.assertIn(row, result.summary)
        self.assertIn("- **To check:** 1, as the table says\n", result.summary)
        self.assertIn("::warning title=Next version::1 of the changes may have", result.log)

    def test_an_administrator_s_choice_outlasts_a_later_change(self):
        self.topic("minor", "feat(x): ✨ released")
        self.merge("Development", "Preview")
        self.merge("Preview", "Release")
        self.tag("v0.1.0")
        # The title, the label now, who set which label in turn, and how the change counts.
        admin = "by its label, set by an administrator |"
        unasked = "by its files; `its major label does not count, since no administrator set it` |"
        rows = []
        for title, now, events, expected in (
            ("fix(x): 🐛 a", "major", [("writer", "major")], f"`patch`, {unasked}"),
            ("feat(x)!: ✨ b", "major", [("writer", "major")], f"`minor`, {unasked}"),
            (
                "feat(x): ✨ c",
                "none",
                [("owner", "patch"), ("writer", "none")],
                f"`patch`, {admin}",
            ),
            ("feat(x): ✨ d", None, [("owner", "patch")], f"`patch`, {admin}"),
            ("fix(x): 🐛 e", None, [], "`patch`, by its files, since it has no label |"),
        ):
            self.events[self.topic(now, title)] = events
            rows.append(f"`{title}` | {expected}")
        result = self.leads_to("v0.2.3-rc.1")
        for row in rows:
            self.assertIn(row, result.summary)
        self.assertIn("- **To check:** 2, as the table says\n", result.summary)
        for title, now, events in (
            ("fix(x): 🐛 f", "major", [("owner", "major")]),
            ("feat(x)!: ✨ g", "minor", [("owner", "major"), ("writer", "minor")]),
        ):
            self.events[self.topic(now, title)] = events
            row = f"`{title}` | `major`, {admin}"
            self.assertIn(row, self.leads_to("v1.0.0-rc.1").summary)

    def test_what_a_merge_commit_brought_counts_once(self):
        self.topic("patch")
        self.git("switch", "-q", "-c", "feat/x")
        for name in "bc":
            self.commit(f"feat(x): ✨ {name}", {f"src/{name}.js": "a"})
        self.git("switch", "-q", "Development")
        self.git("merge", "-q", "--no-ff", "-m", "feat(x): ✨ d", "feat/x")
        self.merged(self.git("rev-parse", "HEAD").strip(), "feat(x): ✨ d", "minor")
        # One into another topic branch counts with the branch it went into.
        self.merged(self.git("rev-parse", "feat/x").strip(), "fix: 🐛 e", "patch", base="feat/x")
        self.assertIn("- **Changes:** 2, in", self.leads_to("v0.1.0-rc.1").summary)

    def squash(self, head, base):
        """Merges a promotion or a back-merge with a squash, which is a mistake."""
        self.git("switch", "-q", base)
        self.git("merge", "-q", "--squash", head)
        commit = self.commit("chore: 🚀 promote", {})
        self.merged(commit, "chore: 🚀 promote", None, base, head)

    def test_a_squashed_promotion_counts_until_a_merge_brings_its_changes(self):
        self.git("branch", "Experimental", "Development")
        self.topic("minor", "feat(x): ✨ a", base="Experimental")
        self.topic("patch", "fix(x): 🐛 b", {"src/b.js": "b"}, base="Experimental")
        self.squash("Experimental", "Development")
        row = "| #3 `chore: 🚀 promote` | `patch`, by its files, since a squash lost the changes it"
        self.assertIn(row, self.leads_to("v0.0.1-rc.1").summary)
        # A promotion of the same branch, merged as it should be, brings them one by one.
        self.topic("patch", "fix(x): 🐛 c", {"src/c.js": "c"}, base="Experimental")
        self.merge("Experimental", "Development")
        result = self.leads_to("v0.1.2-rc.1")
        self.assertNotIn("a squash lost", result.summary)
        self.assertIn("- **Changes:** 3, in", result.summary)

    def test_a_back_merge_squashed_after_the_release_is_no_change(self):
        self.topic("patch")
        self.merge("Development", "Preview")
        self.merge("Preview", "Release")
        self.tag("v0.0.1")
        self.topic("patch", "fix(x): 🐛 urgent", {"src/b.js": "b"}, base="Release")
        self.tag("v0.0.2")
        self.squash("Release", "Development")
        self.merge("Release", "Development")
        self.leads_to(None)

    def test_two_changes_of_one_second_count_in_the_order_git_has_them(self):
        # The numbers alone would count the fix first, which a feature after it sets back to 0.
        self.topic("patch", "fix(x): 🐛 a")
        self.topic("minor", "feat(x): ✨ b")
        fix, feature = self.pulls
        fix["merged_at"] = feature["merged_at"]
        fix["merge_commit_sha"], feature["merge_commit_sha"] = (
            feature["merge_commit_sha"],
            fix["merge_commit_sha"],
        )
        self.leads_to("v0.1.1-rc.1")

    def test_tags_of_another_style_ask_where_to_start(self):
        self.topic("minor", "feat(x): ✨ a")
        self.merge("Development", "Preview")
        self.merge("Preview", "Release")
        self.tag("2026.12.1")
        self.topic("patch")
        result = self.run_job("Development", "Preview")
        self.assertEqual(result.code, 1)
        self.assertIn("The last release is `2026.12.1`, which is no version", result.summary)
        self.clone.rename(self.clone.with_name("clone-1"))
        settings = json.dumps({**SETTINGS, "start-from": "v3.1.4"})
        self.topic("none", "chore: 🔧 a", {".github/versioning.yml": settings})
        self.assertIn("- **Last release:** `2026.12.1`\n", self.leads_to("v3.1.5-rc.1").summary)

    def test_a_hotfix_is_a_patch_to_a_release(self):
        self.git("switch", "-q", "-c", "hotfix/x", "Release")
        self.commit("fix(x): 🐛 b", {"src/b.js": "b"})
        result = self.run_job("hotfix/x", "Release", "patch")
        self.assertEqual(result.code, 1)
        self.assertIn("Nothing is released yet", result.summary)
        self.clone.rename(self.clone.with_name("clone-1"))
        self.git("tag", "v1.0.0", "Release")
        result = self.run_job("hotfix/x", "Release", "minor")
        self.assertEqual(result.code, 1)
        self.assertIn(
            "A hotfix is a patch, and this one is labeled `semver: minor`", result.summary
        )

    def test_hostile_titles_come_out_as_code(self):
        self.topic("patch", HOSTILE)
        result = self.leads_to("v0.0.1-rc.1")
        self.assertNotIn(f"\n{HOSTILE}", result.log)
        self.assertRegex(result.summary, r"\| #1 `+ ?.*`+ \| `patch`, by its label")

    def test_a_failed_call_stops_it(self):
        failed = route(r"/pulls\?state=closed", status=1, stderr="gh: Bad Gateway (HTTP 502)")
        self.topic("patch")
        result = self.run_job("Development", "Preview", None, failed)
        self.assertEqual(result.code, 1)
        self.assertIn("### ❌ Next version: could not finish\n\nThe call `GET", result.summary)

    def test_the_note_follows_the_count(self):
        self.topic("patch", "feat(x): ✨ a")
        self.topic("minor", "feat(x): ✨ b @someone")
        result = self.leads_to("v0.1.0-rc.1")
        [(method, path, body)] = self.notes(result)
        self.assertEqual((method, path), ("POST", "repos/owner/repo/issues/99/comments"))
        body = body["body"]
        self.assertTrue(body.startswith("<!-- next-version -->\n### 🏷️ Next version: `v0.1.0-rc.1`"))
        self.assertIn("since the first commit. Merge it with **Create a merge commit**:", body)
        self.assertIn("**To check before it merges:** 1 of the changes may have the wrong", body)
        self.assertIn("<details><summary>2 changes counted</summary>", body)
        self.assertIn("| #2 `feat(x): ✨ b @someone` | `minor`, by its label |", body)
        self.assertIn("- **Note:** added\n", result.summary)
        # The same note is left alone, and another person's comment that quotes it always is.
        quoted = {"id": 7, "user": {"login": "ada"}, "body": body}
        self.comments = [quoted, {"id": 8, "user": BOT, "body": body.replace("\n", "\r\n")}]
        result = self.leads_to("v0.1.0-rc.1")
        self.assertEqual(self.notes(result), [])
        self.assertIn("- **Note:** already right\n", result.summary)
        self.topic("minor", "feat(x): ✨ c")
        result = self.leads_to("v0.2.0-rc.1")
        [(method, path, body)] = self.notes(result)
        self.assertEqual((method, path), ("PATCH", "repos/owner/repo/issues/comments/8"))
        self.assertIn("- **Note:** updated\n", result.summary)

    def test_the_note_says_why_a_promotion_has_to_wait(self):
        self.topic("minor", "feat(x): ✨ a")
        self.merge("Development", "Preview")
        result = self.run_job("Preview", "Release")
        [(_, _, body)] = self.notes(result)
        self.assertIn("### ⏸️ Next version: not yet\n\nThe latest commit of `Preview`", body["body"])
        self.assertEqual(result.code, 1)

    def test_the_note_of_a_hotfix_names_what_it_takes_along(self):
        self.tag("v1.0.0")
        self.topic("patch", base="Release")
        self.git("switch", "-q", "-c", "hotfix/x", "Release")
        self.commit("fix(x): 🐛 b", {"src/b.js": "b"})
        result = self.leads_to("v1.0.1", "hotfix/x", "Release", "patch")
        said = (
            "It also releases what `Release` holds and no release does yet, counted since `v1.0.0`."
        )
        [(_, _, body)] = self.notes(result)
        self.assertIn(said, body["body"])

    def test_the_note_of_a_hotfix_asks_for_a_squash(self):
        self.git("tag", "v1.0.0", "Release")
        self.git("switch", "-q", "-c", "hotfix/x", "Release")
        self.commit("fix(x): 🐛 b", {"src/b.js": "b"})
        result = self.leads_to("v1.0.1", "hotfix/x", "Release", "patch")
        [(_, _, body)] = self.notes(result)
        self.assertIn(
            "The next free patch after `v1.0.0`. Merge it with **Squash and", body["body"]
        )

    def test_a_base_that_moved_away_retires_the_note(self):
        for comments, wrote, said in (
            ([], 0, "none to change"),
            ([{"id": 8, "user": BOT, "body": "<!-- next-version -->\na"}], 1, "updated"),
        ):
            with self.subTest(said):
                self.comments = comments
                result = self.run_job("Development", "Experimental")
                self.assertEqual(result.code, 0, result.log)
                notes = self.notes(result)
                self.assertEqual(len(notes), wrote)
                self.assertIn(f"- **Note:** {said}\n", result.summary)
                self.clone.rename(self.clone.with_name(f"clone-{wrote}"))
        self.assertIn("### ➖ Next version: none\n\nThis pull request merges", notes[0][2]["body"])

    def test_every_open_note_is_brought_up_to_date(self):
        self.topic("minor", "feat(x): ✨ a")
        self.open(5, "Development", "Preview")
        self.open(6, "Preview", "Release")
        self.open(7, "Development", "Preview", repo="ada/repo")
        self.open(8, "Development", "Preview")
        self.opened[-1]["head"]["sha"] = "0" * 40
        for state in ("", "closed"):
            with self.subTest(state=state):
                result = self.run_job("Development", "Preview", state=state)
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual(
                    [path for _, path, _ in self.notes(result)],
                    [f"repos/owner/repo/issues/{number}/comments" for number in (5, 6)],
                )
                self.assertIn("### ✅ Next version: checked 3\n", result.summary)
                self.assertRegex(result.summary, r"\| \[#5\]\S+ \| `v0\.1\.0-rc\.1` \| added \|")
                self.assertRegex(result.summary, r"\| \[#6\]\S+ \| nothing to release \| added \|")
                self.assertRegex(result.summary, r"\| \[#8\]\S+ \| left to its own run \| \|")
                self.clone.rename(self.clone.with_name(f"clone-{state}"))
        self.opened = []
        result = self.run_job("Development", "Preview", state="")
        self.assertIn("### ➖ Next version: none open\n", result.summary)
        self.clone.rename(self.clone.with_name("clone-none"))
        off = route(r"repo$", {"has_pull_requests": False})
        result = self.run_job("Development", "Preview", None, off, state="")
        self.assertIn("### ➖ Next version: pull requests turned off\n", result.summary)

    def test_a_note_that_cannot_be_written_leaves_the_version(self):
        locked = "gh: Unable to create comment because issue is locked. (HTTP 403)"
        refused = route(r"/issues/99/comments$", method="POST", status=1, stderr=locked)
        self.topic("patch")
        result = self.run_job("Development", "Preview", None, refused)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("### 🏷️ Next version: `v0.0.1-rc.1`\n", result.summary)
        self.assertIn(f"- **Note:** not written: `{locked}`\n", result.summary)
        self.assertIn("::warning title=Next version::#99: the note could not", result.log)

    def test_it_runs_where_a_note_may_change(self):
        inputs = Context(**{"prerelease-branch": "Preview", "release-branch": "Release"})
        for base, before, repo, state, merged, expected in (
            ("Preview", None, "owner/repo", "open", False, True),
            ("Release", None, "owner/repo", "open", False, True),
            ("Development", None, "owner/repo", "open", False, False),
            ("Development", "Preview", "owner/repo", "open", False, True),
            ("Development", "Experimental", "owner/repo", "open", False, False),
            ("Release", None, "ada/repo", "open", False, False),
            ("Release", None, "owner/repo", "closed", False, False),
            ("Development", None, "owner/repo", "closed", True, True),
        ):
            with self.subTest(base=base, before=before, repo=repo, state=state, merged=merged):
                head = Context(repo=Context(full_name=repo))
                pull = Context(state=state, merged=merged, base=Context(ref=base), head=head)
                change = Context(base=Context(ref=Context(**{"from": before})))
                github = Context(
                    event_name="pull_request",
                    repository="owner/repo",
                    event=Context(pull_request=pull, changes=change),
                )
                self.assertEqual(runs(self.job["if"], github, inputs), expected)
                # A failed Semver label, such as one asking for another title, stops no count.
                self.assertEqual(runs(self.job["if"], github, inputs, "failure"), expected)
        for event, expected in (("schedule", True), ("workflow_dispatch", True), ("push", False)):
            github = Context(event_name=event, event=Context())
            self.assertEqual(runs(self.job["if"], github, inputs), expected, event)
        self.assertEqual(self.job["needs"], "pr-semver")

    def test_a_failed_setup_step_gives_the_job_its_heading(self):
        script, _ = step(WORKFLOW, "pr-version", "Summarize a failed setup step")
        for outcomes, said in (
            (("failure", "skipped"), "Checking out the repository failed"),
            (("success", "failure"), "Finding the commit this workflow runs from failed"),
            (("success", "success"), "Checking out the version script failed"),
        ):
            with self.subTest(said):
                result = run(script, dict(zip(("CHECKOUT", "SOURCE"), outcomes, strict=True)), [])
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("### ❌ Next version: could not finish\n", result.summary)
                self.assertIn(said, result.summary)


if __name__ == "__main__":
    unittest.main()
