"""release-version.py: which version tags the release workflow accepts, and why it refuses others."""

import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "release-version.py"
spec = importlib.util.spec_from_file_location("release_version", SCRIPT)
rv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rv)


def tags(*names):
    return {name: rv.parse(name) for name in names}


def check(tag, existing=(), released=None, **kwargs):
    """verify() with every existing tag released unless released names them, and one fix since
    the previous release unless changes_since says otherwise."""
    released = set(existing) if released is None else set(released)
    kwargs.setdefault("changes_since", lambda name: [rv.Change("fix(x): 🐛 a")])
    return rv.verify(tag, tags(*existing), released, **kwargs)


class Format(unittest.TestCase):
    def test_a_version_tag_needs_the_v_and_semver(self):
        for tag in ("1.0.0", "v1.0", "v01.0.0", "release-1"):
            with self.subTest(tag=tag), self.assertRaisesRegex(rv.Refused, "Semantic Versioning"):
                check(tag)

    def test_a_pre_release_is_a_numbered_candidate(self):
        for tag in ("v0.1.0-beta.1", "v0.1.0-rc", "v0.1.0-rc.0", "v0.1.0-rc.1.1"):
            with self.subTest(tag=tag), self.assertRaisesRegex(rv.Refused, "-rc.N"):
                check(tag)

    def test_a_pre_release_is_refused_where_they_are_turned_off(self):
        with self.assertRaisesRegex(rv.Refused, "does not release them"):
            check("v0.1.0-rc.1", allow_prerelease=False)


class FirstRelease(unittest.TestCase):
    def test_the_first_release_is_0_1_0_or_1_0_0(self):
        for tag in ("v0.1.0", "v1.0.0", "v0.1.0-rc.1", "v1.0.0-rc.1"):
            with self.subTest(tag=tag):
                outputs = check(tag)
                self.assertEqual((outputs["previous-tag"], outputs["bump"]), ("", "first"))

    def test_any_other_first_version_is_refused(self):
        for tag in ("v0.0.1", "v0.2.0", "v2.0.0", "v0.0.1-rc.1"):
            with self.subTest(tag=tag), self.assertRaisesRegex(rv.Refused, "first release"):
                check(tag)

    def test_a_refused_first_tag_that_stays_is_followed_by_the_next_version(self):
        outputs = check("v0.1.1", ["v0.1.0"], released=[])
        self.assertEqual((outputs["previous-tag"], outputs["bump"]), ("", "first"))
        with self.assertRaisesRegex(rv.Refused, "one step"):
            check("v0.3.0", ["v0.1.0"], released=[])


class Order(unittest.TestCase):
    def test_a_version_never_goes_below_a_release(self):
        with self.assertRaisesRegex(rv.Refused, "not above v0.3.0"):
            check("v0.2.1", ["v0.1.0", "v0.2.0", "v0.3.0"])

    def test_a_candidate_of_a_released_version_is_refused(self):
        with self.assertRaisesRegex(rv.Refused, "not above v0.2.0"):
            check("v0.2.0-rc.3", ["v0.1.0", "v0.2.0-rc.1", "v0.2.0"])

    def test_a_hotfix_may_sit_below_a_later_version_s_released_candidate(self):
        existing = ["v1.2.0", "v1.3.0-rc.1"]
        self.assertEqual(check("v1.2.1", existing, hotfix=True)["previous-tag"], "v1.2.0")
        # A candidate still rises above every released version, candidates included.
        with self.assertRaisesRegex(rv.Refused, "not above v1.3.0-rc.1"):
            check("v1.2.1-rc.1", existing)

    def test_a_refused_tag_constrains_nothing_but_its_number(self):
        # v0.5.0-rc.1 was refused and left in place; it does not block the right candidate.
        outputs = check("v0.2.0-rc.1", ["v0.1.0", "v0.5.0-rc.1"], released=["v0.1.0"])
        self.assertEqual(outputs["previous-tag"], "v0.1.0")

    def test_a_refused_stable_tag_is_answered_with_the_next_version(self):
        # v0.2.0 was refused and left in place: the next version follows it, measured against
        # v0.1.0, the release it moves on from.
        existing = ["v0.1.0", "v0.2.0"]
        with self.assertRaisesRegex(rv.Refused, "one step"):
            check("v0.2.0-rc.1", existing, released=["v0.1.0"])
        outputs = check("v0.2.1", existing, released=["v0.1.0"])
        self.assertEqual((outputs["previous-tag"], outputs["bump"]), ("v0.1.0", "minor"))
        self.assertEqual(check("v0.3.0", existing, released=["v0.1.0"])["bump"], "minor")

    def test_a_version_moves_one_step(self):
        for tag in ("v0.4.0", "v0.2.2", "v1.1.0", "v2.0.0", "v0.3.1-rc.1", "v0.2.0-rc.1"):
            with self.subTest(tag=tag), self.assertRaisesRegex(rv.Refused, "one step|not above"):
                check(tag, ["v0.1.0", "v0.2.0"])
        for tag in ("v1.0.0", "v0.3.0", "v0.2.1", "v0.3.0-rc.1", "v0.2.1-rc.1", "v1.0.0-rc.1"):
            with self.subTest(tag=tag):
                check(tag, ["v0.1.0", "v0.2.0"])


class Candidates(unittest.TestCase):
    def test_candidates_count_up_from_one(self):
        self.assertEqual(check("v0.2.0-rc.1", ["v0.1.0"])["previous-tag"], "v0.1.0")
        check("v0.2.0-rc.2", ["v0.1.0", "v0.2.0-rc.1"])
        with self.assertRaisesRegex(rv.Refused, "tag v0.2.0-rc.2"):
            check("v0.2.0-rc.3", ["v0.1.0", "v0.2.0-rc.1"])
        with self.assertRaisesRegex(rv.Refused, "tag v0.2.0-rc.1"):
            check("v0.2.0-rc.2", ["v0.1.0"])

    def test_a_refused_candidate_still_takes_its_number(self):
        check("v0.2.0-rc.2", ["v0.1.0", "v0.2.0-rc.1"], released=["v0.1.0"])

    def test_a_candidate_lacking_a_hotfix_is_refused(self):
        with self.assertRaisesRegex(rv.Refused, "lacks 1 hotfix.*fix: patch it.*Merge"):
            check("v0.2.0-rc.1", ["v0.1.0"], missing_hotfixes=["fix: patch it"])

    def test_a_release_holds_the_last_candidate_s_code(self):
        existing = ["v0.1.0", "v0.2.0-rc.1", "v0.2.0-rc.2"]
        compared = []

        def same_tree(name):
            compared.append(name)
            return name != "v0.2.0-rc.2"

        with self.assertRaisesRegex(rv.Refused, "v0.2.0-rc.2 was validated with"):
            check("v0.2.0", existing, same_tree=same_tree)
        self.assertEqual(compared, ["v0.2.0-rc.2"])
        check("v0.2.0", existing, same_tree=lambda name: True)

    def test_only_a_released_candidate_is_compared(self):
        existing = ["v0.1.0", "v0.2.0-rc.1", "v0.2.0-rc.2"]
        compared = []
        check(
            "v0.2.0",
            existing,
            released=["v0.1.0", "v0.2.0-rc.1"],
            same_tree=lambda name: compared.append(name) or True,
        )
        self.assertEqual(compared, ["v0.2.0-rc.1"])

    def test_a_release_with_no_candidate_compares_nothing(self):
        check("v0.2.0", ["v0.1.0"], same_tree=lambda name: self.fail(name))


class Hotfixes(unittest.TestCase):
    def test_a_hotfix_is_a_patch(self):
        self.assertEqual(check("v0.2.1", ["v0.1.0", "v0.2.0"], hotfix=True)["bump"], "patch")
        for tag in ("v0.3.0", "v1.0.0"):
            with self.subTest(tag=tag), self.assertRaisesRegex(rv.Refused, "tag v0.2.1"):
                check(tag, ["v0.1.0", "v0.2.0"], hotfix=True)


def titles(*messages):
    return lambda name: [rv.Change(m) for m in messages]


class Bump(unittest.TestCase):
    def test_the_step_is_at_least_what_the_commits_call_for(self):
        cases = [
            # base, messages, tag, refused
            ("v1.2.0", ["feat(x): ✨ add"], "v1.2.1", "minor release"),
            ("v1.2.0", ["fix(x)!: 🐛 change"], "v1.3.0", "major release"),
            ("v1.2.0", ["fix(x): 🐛 a\n\nBREAKING CHANGE: b"], "v1.3.0", "major release"),
            ("v1.2.0", ["perf(x): ⚡ a"], "v1.2.1", None),
            ("v1.2.0", ["docs(x): 📚 a", "refactor(x): ♻️ b"], "v1.2.1", None),
            ("v1.2.0", ["chore(x): 🧹 a"], "v1.2.1", None),
            # Before 1.0.0 a breaking change is a minor and a feature a patch.
            ("v0.2.0", ["feat(x)!: ✨ a"], "v0.2.1", "minor release"),
            ("v0.2.0", ["feat(x)!: ✨ a"], "v0.3.0", None),
            ("v0.2.0", ["feat(x): ✨ a"], "v0.2.1", None),
        ]
        for base, messages, tag, refused in cases:
            with self.subTest(tag=tag, messages=messages):
                run = lambda: check(tag, [base], changes_since=titles(*messages))
                if refused:
                    with self.assertRaisesRegex(rv.Refused, refused):
                        run()
                else:
                    self.assertEqual(run()["previous-tag"], base)

    def test_a_pull_request_s_semver_label_outranks_its_title(self):
        # A deprecation is a fix by its title and a minor by its label.
        deprecation = [rv.Change("fix(x): 🐛 a", ("type: deprecation", "semver: minor"))]
        with self.assertRaisesRegex(rv.Refused, "minor release"):
            check("v1.2.1", ["v1.2.0"], changes_since=lambda name: deprecation)
        # A label can also say a feature changes nothing that ships.
        unshipped = [rv.Change("feat(x): ✨ a", ("semver: none",))]
        with self.assertRaisesRegex(rv.Refused, "nothing to release"):
            check("v1.2.1", ["v1.2.0"], changes_since=lambda name: unshipped)

    def test_the_largest_label_wins_and_a_change_without_one_falls_back_to_its_title(self):
        changes = [
            rv.Change("feat(x): ✨ a", ("semver: patch", "semver: major")),
            rv.Change("docs(x): 📚 b"),
        ]
        self.assertEqual(rv.bump_of(changes[0]), ("major", "label"))
        self.assertEqual(rv.bump_of(changes[1]), ("none", "title"))
        self.assertEqual(rv.bump_of(rv.Change("Update README")), ("patch", "title"))
        outputs = check("v2.0.0", ["v1.2.0"], changes_since=lambda name: changes)
        self.assertIn("1 of them read from the title", outputs["notice"])

    def test_nothing_that_ships_is_nothing_to_release(self):
        for tag in ("v1.2.1", "v1.3.0-rc.1"):
            with self.subTest(tag=tag), self.assertRaisesRegex(rv.Refused, "nothing to release"):
                check(tag, ["v1.2.0"], changes_since=titles("docs(x): 📚 a", "ci(x): 👷 b"))
        with self.assertRaisesRegex(rv.Refused, "Nothing since v1.2.0 changes what ships"):
            check("v1.2.1", ["v1.2.0"], changes_since=lambda name: [])

    def test_the_commits_are_read_from_the_last_release(self):
        seen = []

        def changes_since(name):
            seen.append(name)
            return [rv.Change("fix(x): 🐛 a")]

        check(
            "v0.3.0-rc.1",
            ["v0.1.0", "v0.2.0", "v0.2.1"],
            released=["v0.1.0", "v0.2.0"],
            changes_since=changes_since,
        )
        self.assertEqual(seen, ["v0.2.0"])


class Repository(unittest.TestCase):
    """main() on a real repository with the branch flow's promotions, hotfix and back-merge."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = self.dir.name
        self.git("init", "-q", "--object-format=sha256", "-b", "Development")
        self.commits = 0
        self.commit("chore: 🎉 start")
        self.git("branch", "Preview")
        self.git("branch", "Release")
        self.released = set()
        self.pulls = {}

    def git(self, *args):
        env = {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "PATH": os.environ["PATH"],
            "HOME": self.path,
        }
        return subprocess.run(
            ["git", *args], cwd=self.path, env=env, check=True, capture_output=True, text=True
        ).stdout

    def commit(self, message, branch="Development"):
        if self.git("branch", "--show-current").strip() != branch:
            self.git("switch", "-q", branch)
        # A file of its own per commit, so merging the branches back never conflicts.
        self.commits += 1
        Path(self.path, f"change-{self.commits}").write_text(message + "\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", message)

    def promote(self, source, target):
        self.git("switch", "-q", target)
        self.git("merge", "-q", "--no-ff", "-m", f"chore(release): promote {source}", source)

    def tag(self, name, branch):
        self.git("tag", name, branch)

    def run_main(self, tag, release_branch="Release", prerelease_branch="Preview"):
        for branch in ("Development", "Preview", "Release"):
            sha = self.git("rev-parse", branch).strip()
            self.git("update-ref", f"refs/remotes/origin/{branch}", sha)
        out = Path(self.dir.name + "-output")
        out.write_text("")
        self.addCleanup(out.unlink, missing_ok=True)
        env = {
            "TAG": tag,
            "REPOSITORY": "owner/repo",
            "RELEASE_BRANCH": release_branch,
            "PRERELEASE_BRANCH": prerelease_branch,
            "REQUIRE_SIGNED": "false",
            "ALLOW_PRERELEASE": "true",
            "GITHUB_OUTPUT": str(out),
        }
        def api(path):
            if path.startswith("repos/owner/repo/releases"):
                return [{"tag_name": name} for name in self.released]
            sha = path.split("/commits/", 1)[1].split("/", 1)[0]
            return self.pulls.get(sha, [])

        stdout = io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.path)
        try:
            with (
                mock.patch.dict(os.environ, env),
                mock.patch.object(rv, "api", side_effect=api),
                contextlib.redirect_stdout(stdout),
            ):
                try:
                    rv.main()
                    code = 0
                except SystemExit as exit:
                    code = exit.code
        finally:
            os.chdir(cwd)
        outputs = dict(line.split("=", 1) for line in out.read_text().splitlines())
        return code, stdout.getvalue(), outputs

    def release(self, name, branch):
        self.tag(name, branch)
        code, log, _ = self.run_main(name)
        self.assertEqual(code, 0, log)
        self.released.add(name)

    def test_a_candidate_after_a_release_follows_it(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.release("v0.1.0-rc.1", "Preview")
        self.promote("Preview", "Release")
        self.release("v0.1.0", "Release")
        self.commit("feat(a)!: ✨ two")
        self.promote("Development", "Preview")
        self.tag("v0.1.1-rc.1", "Preview")
        code, log, _ = self.run_main("v0.1.1-rc.1")
        self.assertEqual(code, 1)
        self.assertIn("call for a minor release", log)
        self.tag("v0.2.0-rc.1", "Preview")
        code, log, outputs = self.run_main("v0.2.0-rc.1")
        self.assertEqual(code, 0, log)
        self.assertEqual(outputs, {"version": "0.2.0-rc.1", "previous-tag": "v0.1.0", "bump": "minor"})

    def test_a_hotfix_holds_the_next_candidate_until_it_is_merged_back(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v0.1.0", "Release")
        self.commit("fix(a): 🐛 urgent", branch="Release")
        self.release("v0.1.1", "Release")
        self.commit("feat(a): ✨ two")
        self.promote("Development", "Preview")
        self.tag("v0.1.2-rc.1", "Preview")
        code, log, _ = self.run_main("v0.1.2-rc.1")
        self.assertEqual(code, 1)
        self.assertIn("lacks 1 hotfix commit(s) on the release branch, such as 'fix(a): 🐛 urgent'", log)
        self.promote("Release", "Development")
        self.promote("Development", "Preview")
        self.tag("v0.1.2-rc.2", "Preview")
        code, log, outputs = self.run_main("v0.1.2-rc.2")
        self.assertEqual(code, 0, log)
        self.assertEqual(outputs["previous-tag"], "v0.1.1")

    def test_a_hotfix_tag_must_be_a_patch(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v0.1.0", "Release")
        self.commit("feat(a): ✨ urgent", branch="Release")
        self.tag("v0.2.0", "Release")
        code, log, _ = self.run_main("v0.2.0")
        self.assertEqual(code, 1)
        self.assertIn("on a hotfix, which is a patch release: tag v0.1.1", log)

    def test_on_a_single_branch_a_squash_commit_is_no_hotfix(self):
        self.commit("feat(a): ✨ one")
        self.tag("v0.1.0", "Development")
        code, log, _ = self.run_main("v0.1.0", "Development", "Development")
        self.assertEqual(code, 0, log)
        self.released.add("v0.1.0")
        self.commit("feat(a): ✨ two")
        self.tag("v0.2.0", "Development")
        code, log, outputs = self.run_main("v0.2.0", "Development", "Development")
        self.assertEqual(code, 0, log)
        self.assertEqual(outputs["bump"], "minor")

    def test_a_release_must_hold_what_its_candidate_held(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.release("v0.1.0-rc.1", "Preview")
        self.commit("feat(a): ✨ untested")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.tag("v0.1.0", "Release")
        code, log, _ = self.run_main("v0.1.0")
        self.assertEqual(code, 1)
        self.assertIn("does not hold the code v0.1.0-rc.1 was validated with", log)

    def test_the_label_of_the_pull_request_that_merged_a_commit_counts(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("fix(a): 🐛 retire the old flag")
        sha = self.git("rev-parse", "HEAD").strip()
        self.pulls[sha] = [
            # A promotion that carried the commit lists it too, under a merge commit of its own.
            {"merge_commit_sha": "0" * 64, "labels": [{"name": "semver: major"}]},
            {"merge_commit_sha": sha, "labels": [{"name": "semver: minor"}]},
        ]
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.tag("v1.0.1", "Release")
        code, log, _ = self.run_main("v1.0.1")
        self.assertEqual(code, 1)
        self.assertIn("call for a minor release", log)
        self.tag("v1.1.0", "Release")
        code, log, outputs = self.run_main("v1.1.0")
        self.assertEqual(code, 0, log)
        self.assertEqual(outputs["bump"], "minor")
        self.assertIn("its 1 commit(s) call for at least a minor release.", log)

    def test_a_tag_off_its_branch_is_refused(self):
        self.commit("feat(a): ✨ one")
        self.tag("v0.1.0", "Development")
        code, log, _ = self.run_main("v0.1.0")
        self.assertEqual(code, 1)
        self.assertIn("is not on Release", log)


if __name__ == "__main__":
    unittest.main()
