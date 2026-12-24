"""release-version.py: which version tags the release workflow accepts, and why it refuses
others."""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_api import needs_yq
from fake_gh import HOSTILE, WORKFLOWS, route, run, step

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

    def test_a_tag_holds_no_build_metadata(self):
        for tag in ("v1.4.0+20261217", "v1.4.0+sha.3d1f5b7", "v1.4.0-rc.1+build.1"):
            with self.subTest(tag=tag):
                with self.assertRaises(rv.Refused) as refused:
                    check(tag, ["v1.3.0"])
                self.assertEqual(
                    str(refused.exception),
                    f"{tag} holds build metadata, the part from its +, but a tag is the version "
                    f"alone, such as {tag.split('+')[0]}.",
                )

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

    def test_a_first_release_rises_above_a_released_candidate(self):
        with self.assertRaisesRegex(rv.Refused, "v0.1.0 is not above v1.0.0-rc.1"):
            check("v0.1.0", ["v1.0.0-rc.1"])
        self.assertEqual(check("v1.0.0", ["v1.0.0-rc.1"])["bump"], "first")
        # A refused stable tag left in place is no release, so there is still none to patch.
        with self.assertRaisesRegex(rv.Refused, "v0.1.1 is not above v1.0.0-rc.1"):
            check("v0.1.1", ["v0.1.0", "v1.0.0-rc.1"], released=["v1.0.0-rc.1"])

    def test_a_first_release_s_notes_start_at_its_first_released_candidate(self):
        # GitHub might start them at the last candidate, which holds the same code.
        existing = ["v1.0.0-rc.1", "v1.0.0-rc.2", "v1.0.0-rc.3"]
        self.assertEqual(check("v1.0.0", existing)["notes-start"], "v1.0.0-rc.1")
        released = ["v1.0.0-rc.2", "v1.0.0-rc.3"]
        self.assertEqual(check("v1.0.0", existing, released)["notes-start"], "v1.0.0-rc.2")
        # One released candidate is the last too, so it is no start.
        self.assertEqual(check("v1.0.0", existing, ["v1.0.0-rc.2"])["notes-start"], "")
        # A candidate's notes, and a first release with no candidate, start where GitHub chooses.
        self.assertEqual(check("v1.0.0-rc.4", existing)["notes-start"], "")
        self.assertEqual(check("v0.1.0")["notes-start"], "")
        # After a release, every tag's notes start at it.
        for tag in ("v1.1.0", "v1.1.0-rc.2"):
            with self.subTest(tag=tag):
                outputs = check(tag, ["v1.0.0", "v1.1.0-rc.1"])
                self.assertEqual(outputs["notes-start"], "v1.0.0")

    def test_after_a_released_1_0_0_candidate_the_refusal_offers_v1_0_0_alone(self):
        for tag in ("v1.1.0", "v2.0.0-rc.1"):
            with self.subTest(tag=tag):
                with self.assertRaises(rv.Refused) as refused:
                    check(tag, ["v1.0.0-rc.1"])
                self.assertEqual(
                    str(refused.exception),
                    f"{tag} would be the first release, which is v1.0.0, since a candidate of it "
                    "is released already.",
                )
        # A 0.1.0 candidate leaves both open.
        with self.assertRaisesRegex(rv.Refused, "which is v0.1.0, or v1.0.0 when"):
            check("v0.2.0", ["v0.1.0-rc.1"])

    def test_a_first_release_on_a_commit_with_one_parent_is_on_a_branch_it_came_from(self):
        # With no release yet there is nothing to hotfix, so such a commit is a squashed or
        # rebased promotion unless the pre-release branch or the default branch holds it.
        with self.assertRaises(rv.Refused) as refused:
            check("v0.1.0", hotfix=True, upstream=lambda: False)
        self.assertEqual(
            str(refused.exception),
            "v0.1.0 would be the first release, but its commit has a single parent, as a squashed "
            "or rebased promotion leaves. Promote with a merge commit, and tag that merge commit.",
        )
        self.assertEqual(check("v0.1.0", hotfix=True, upstream=lambda: True)["bump"], "first")
        # A merge commit, a later release and a candidate ask nothing of the branches.
        for tag, existing, hotfix in (
            ("v0.1.0", [], False),
            ("v0.1.1", ["v0.1.0"], True),
            ("v0.1.0-rc.1", [], True),
        ):
            with self.subTest(tag=tag):
                check(tag, existing, hotfix=hotfix, upstream=lambda: self.fail("asked"))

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

    def test_a_released_version_is_never_reused(self):
        # Build metadata leaves the version the same, so a tag released with it, from before the
        # check refused it, ranks equal to the version alone: equal is not above.
        with self.assertRaises(rv.Refused) as refused:
            check("v1.2.0", ["v1.1.0", "v1.2.0+build.1"])
        self.assertEqual(
            str(refused.exception),
            "v1.2.0 is not above v1.2.0+build.1, which is released already. A version only grows, "
            "and is never reused.",
        )
        # A tag with build metadata of its own is refused for that first.
        with self.assertRaisesRegex(rv.Refused, "v1.2.0\\+build.2 holds build metadata"):
            check("v1.2.0+build.2", ["v1.1.0", "v1.2.0"])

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

    def test_a_release_holds_the_last_candidate_s_commit(self):
        # A squashed or rebased promotion copies the candidate's tree, but not its commit.
        existing = ["v0.1.0", "v0.2.0-rc.1", "v0.2.0-rc.2"]
        held = []
        with self.assertRaises(rv.Refused) as refused:
            check("v0.2.0", existing, holds=lambda name: held.append(name) or False)
        self.assertEqual(
            str(refused.exception),
            "v0.2.0 does not hold the commit v0.2.0-rc.2 was tagged on, as when its promotion was "
            "squashed or rebased. Promote with a merge commit, and tag that merge commit.",
        )
        self.assertEqual(held, ["v0.2.0-rc.2"])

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

    def test_a_squashed_promotion_is_no_hotfix(self):
        # Its commit has a single parent, as a hotfix's has, but it holds the candidate's code. The
        # hotfix rule would ask for a patch, which would then pass, so the commit is checked first.
        existing = ["v0.1.0", "v0.2.0-rc.1"]
        with self.assertRaisesRegex(rv.Refused, "v0.2.0 does not hold the commit v0.2.0-rc.1"):
            check("v0.2.0", existing, hotfix=True, holds=lambda name: False)
        # A hotfix changes the code, so one tagged with the candidate's version gets that rule.
        with self.assertRaisesRegex(
            rv.Refused, "on a hotfix, which is a patch release: tag v0.1.1"
        ):
            check("v0.2.0", existing, hotfix=True, same_tree=lambda name: False)

    def test_a_hotfix_passes_over_a_patch_with_a_released_candidate(self):
        # v1.0.1 must ship the code v1.0.1-rc.1 was validated with, which the hotfix changes.
        existing = ["v1.0.0", "v1.0.1-rc.1"]
        other_code = {"same_tree": lambda name: False}
        outputs = check("v1.0.2", existing, hotfix=True, **other_code)
        self.assertEqual((outputs["previous-tag"], outputs["bump"]), ("v1.0.0", "patch"))
        for tag in ("v1.0.1", "v1.1.0"):
            with self.subTest(tag=tag):
                with self.assertRaises(rv.Refused) as refused:
                    check(tag, existing, hotfix=True, **other_code)
                self.assertEqual(
                    str(refused.exception),
                    f"{tag} is on a hotfix, which is a patch release: tag v1.0.2. A candidate of "
                    "v1.0.1 is released already, so v1.0.1 must ship that candidate's code.",
                )
        # A candidate with no release, refused, takes no version.
        check("v1.0.1", existing, ["v1.0.0"], hotfix=True, **other_code)
        with self.assertRaisesRegex(rv.Refused, "v1.0.2 does not follow v1.0.0 by one step"):
            check("v1.0.2", existing, ["v1.0.0"], hotfix=True, **other_code)
        # A commit with the candidate's code changes none of it, so it keeps v1.0.1. With no pull
        # request from the pre-release branch to tell, as after a fast-forward or a pushed squash,
        # its code decides: a fast-forward passes, and a squash lacks the candidate's commit.
        check("v1.0.1", existing, hotfix=True)
        with self.assertRaisesRegex(rv.Refused, "v1.0.1 does not hold the commit v1.0.1-rc.1"):
            check("v1.0.1", existing, hotfix=True, holds=lambda name: False)
        # Nor does the squash pass as v1.0.2, so the next patch is no way around that check.
        with self.assertRaisesRegex(rv.Refused, "v1.0.2 does not follow v1.0.0 by one step"):
            check("v1.0.2", existing, hotfix=True, holds=lambda name: False)
        # Only a hotfix passes over it: a promotion's release of v1.0.2 skips a step.
        with self.assertRaisesRegex(rv.Refused, "v1.0.2 does not follow v1.0.0 by one step"):
            check("v1.0.2", existing)
        # Once v1.0.2 is released, v1.0.1 never is, and the next candidate steps from v1.0.2.
        with self.assertRaisesRegex(rv.Refused, "v1.0.1 is not above v1.0.2"):
            check("v1.0.1", [*existing, "v1.0.2"])
        check("v1.0.3-rc.1", [*existing, "v1.0.2"])

    def test_a_squashed_or_rebased_promotion_is_refused_whatever_its_version(self):
        # Its commit has a single parent, as a hotfix's has, and code no candidate need hold, so
        # it would pass as the next free patch, or as the next patch with no candidate released.
        # The pull request from the pre-release branch that left it tells it from a hotfix.
        promotion = {"hotfix": True, "same_tree": lambda name: False, "squashed": lambda: 7}
        for existing, tag in (
            (["v1.0.0", "v1.0.1-rc.1"], "v1.0.1"),
            (["v1.0.0", "v1.0.1-rc.1"], "v1.0.2"),
            (["v1.0.0"], "v1.0.1"),
        ):
            with self.subTest(existing=existing, tag=tag):
                with self.assertRaises(rv.Refused) as refused:
                    check(tag, existing, **promotion)
                self.assertEqual(
                    str(refused.exception),
                    f"{tag} is on the commit promotion #7 left when it was squashed or rebased. "
                    "Promote with a merge commit, and tag that merge commit.",
                )
        # A merge commit and a candidate are no squash, so neither asks for the pull request.
        unasked = {"squashed": lambda: self.fail("asked for the pull request")}
        check("v1.0.1", ["v1.0.0", "v1.0.1-rc.1"], **unasked)
        check("v1.0.1-rc.2", ["v1.0.0", "v1.0.1-rc.1"], hotfix=True, **unasked)

    def test_before_any_release_a_single_parent_marks_no_hotfix(self):
        # A stable tag with no release, as one refused and left in place, leaves none to hotfix.
        # The rule for a first release has checked where the commit came from, so any one step
        # passes, as for a merge commit.
        for tag in ("v0.1.1", "v0.2.0", "v1.0.0"):
            with self.subTest(tag=tag):
                self.assertEqual(check(tag, ["v0.1.0"], [], hotfix=True)["bump"], "first")
        # Once v0.1.0 has a release, the same commit is a hotfix, which takes the next free patch.
        with self.assertRaisesRegex(rv.Refused, "v0.2.0 is on a hotfix, which is a patch release"):
            check("v0.2.0", ["v0.1.0"], hotfix=True)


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
                changes = titles(*messages)
                if refused:
                    with self.assertRaisesRegex(rv.Refused, refused):
                        check(tag, [base], changes_since=changes)
                else:
                    result = check(tag, [base], changes_since=changes)
                    self.assertEqual(result["previous-tag"], base)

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

    def test_a_commit_with_no_pull_request_that_changes_a_shipped_file_is_a_patch(self):
        # As Pull Request Triage labels a pull request that changes one 'semver: patch'.
        shipped = [rv.Change("docs(x): 📚 a", ships=True)]
        self.assertEqual(
            rv.bump_of(shipped[0]),
            ("patch", "title, but it changes a file `shipped-paths` names"),
        )
        outputs = check("v1.2.1", ["v1.2.0"], changes_since=lambda name: shipped)
        self.assertIn("1 of them read from the title", outputs["notice"])
        # Breaking changes and features still count by their title.
        self.assertEqual(rv.bump_of(rv.Change("feat(x): ✨ a", ships=True)), ("minor", "title"))

    def test_the_types_that_count_as_nothing_come_from_no_release_types(self):
        # Pull Request Triage and Release pass their no-release-types input; unset, the default.
        with mock.patch.dict(os.environ, {"NO_RELEASE": "chore, docs,, chore"}):
            self.assertEqual(rv.no_release_types(), ("chore", "docs"))
            self.assertEqual(rv.bump_of(rv.Change("chore(x): 🧹 a")), ("none", "title"))
            self.assertEqual(rv.bump_of(rv.Change("ci(x): 👷 a")), ("patch", "title"))
            with self.assertRaises(rv.Refused) as refused:
                check("v1.2.1", ["v1.2.0"], changes_since=titles("chore(x): 🧹 a"))
            self.assertIn("(1 commit(s), each chore or docs, or labeled", str(refused.exception))
        unshipped = [rv.Change("docs(x): 📚 a", ("semver: none",))]
        with mock.patch.dict(os.environ, {"NO_RELEASE": ""}):
            self.assertEqual(rv.bump_of(rv.Change("docs(x): 📚 a")), ("patch", "title"))
            with self.assertRaises(rv.Refused) as refused:
                check("v1.2.1", ["v1.2.0"], changes_since=lambda name: unshipped)
            self.assertIn("(1 commit(s), each labeled 'semver: none')", str(refused.exception))
        with mock.patch.dict(os.environ):
            os.environ.pop("NO_RELEASE", None)
            self.assertEqual(rv.no_release_types(), ("docs", "test", "ci"))
            with self.assertRaises(rv.Refused) as refused:
                check("v1.2.1", ["v1.2.0"], changes_since=titles("ci(x): 👷 a"))
            self.assertIn("each docs, test or ci, or labeled", str(refused.exception))

    def test_nothing_that_ships_is_nothing_to_release(self):
        for tag in ("v1.2.1", "v1.3.0-rc.1"):
            with self.subTest(tag=tag):
                with self.assertRaises(rv.Refused) as refused:
                    check(tag, ["v1.2.0"], changes_since=titles("docs(x): 📚 a", "ci(x): 👷 b"))
                self.assertEqual(
                    str(refused.exception),
                    "Nothing since v1.2.0 changes what ships (2 commit(s), each docs, test or ci, "
                    "or labeled 'semver: none'), so there is nothing to release.",
                )
        # With no commit since, merges aside, there is no change to describe.
        with self.assertRaises(rv.Refused) as refused:
            check("v1.2.1", ["v1.2.0"], changes_since=lambda name: [])
        self.assertEqual(
            str(refused.exception),
            "v1.2.1 holds no commit since v1.2.0, merges aside, so there is nothing to release.",
        )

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


def propose(kind, existing=(), released=None, changes=None, **kwargs):
    """propose() with every existing tag released unless released names them, and one fix since
    the previous release unless changes says otherwise."""
    released = set(existing) if released is None else set(released)
    changes = [rv.Change("fix(x): 🐛 a", ("semver: patch",), 4)] if changes is None else changes
    return rv.propose(kind, tags(*existing), released, changes_since=lambda name: changes, **kwargs)


BRANCHES = {"development": "Development", "prerelease": "Preview", "release": "Release"}


class Propose(unittest.TestCase):
    def test_the_first_candidate_and_release_are_0_1_0(self):
        self.assertEqual(propose("candidate")["tag"], "v0.1.0-rc.1")
        self.assertEqual(propose("release")["tag"], "v0.1.0")
        self.assertEqual(propose("candidate", ["v0.1.0-rc.1"])["tag"], "v0.1.0-rc.2")

    def test_a_released_1_0_0_candidate_makes_the_first_release_1_0_0(self):
        self.assertEqual(propose("release", ["v1.0.0-rc.1"])["tag"], "v1.0.0")
        self.assertEqual(propose("candidate", ["v1.0.0-rc.1"])["tag"], "v1.0.0-rc.2")

    def test_the_next_version_is_the_smallest_step_its_changes_allow(self):
        feature = [rv.Change("feat(x): ✨ a", ("semver: minor",))]
        breaking = [rv.Change("feat(x)!: ✨ a", ("semver: major",))]
        self.assertEqual(propose("candidate", ["v0.1.0"])["tag"], "v0.1.1-rc.1")
        self.assertEqual(propose("candidate", ["v0.1.0"], changes=feature)["tag"], "v0.1.1-rc.1")
        self.assertEqual(propose("candidate", ["v0.1.0"], changes=breaking)["tag"], "v0.2.0-rc.1")
        self.assertEqual(propose("candidate", ["v1.4.2"], changes=feature)["tag"], "v1.5.0-rc.1")
        self.assertEqual(propose("candidate", ["v1.4.2"], changes=breaking)["tag"], "v2.0.0-rc.1")
        self.assertEqual(propose("release", ["v1.4.2"], changes=feature)["tag"], "v1.5.0")

    def test_candidates_count_on_and_a_refused_tag_is_stepped_past(self):
        self.assertEqual(
            propose("candidate", ["v1.0.0", "v1.0.1-rc.1", "v1.0.1-rc.2"])["tag"], "v1.0.1-rc.3"
        )
        # An open candidate carries on, unless the changes since call for a larger step.
        self.assertEqual(propose("candidate", ["v0.1.0", "v0.2.0-rc.1"])["tag"], "v0.2.0-rc.2")
        self.assertEqual(propose("release", ["v0.1.0", "v0.2.0-rc.1"])["tag"], "v0.2.0")
        feature = [rv.Change("feat(x): ✨ a", ("semver: minor",))]
        self.assertEqual(
            propose("candidate", ["v1.0.0", "v1.0.1-rc.1"], changes=feature)["tag"], "v1.1.0-rc.1"
        )
        # v1.0.1 was refused and left in place, or its release is a draft the preview cannot see:
        # the note waits, and names the version past it.
        refused = propose("release", ["v1.0.0", "v1.0.1"], ["v1.0.0"])
        self.assertIsNone(refused["tag"])
        self.assertIn("keep it and tag v1.0.2, the next version past it", refused["problem"])

    def test_a_release_holds_its_last_candidate_s_code(self):
        existing = ["v1.0.0", "v1.0.1-rc.1", "v1.0.1-rc.2"]
        self.assertEqual(propose("release", existing, same_tree=lambda n: True)["tag"], "v1.0.1")
        moved = propose("release", existing, same_tree=lambda n: n != "v1.0.1-rc.2")
        self.assertIsNone(moved["tag"])
        self.assertIn("not validated with. Tag v1.0.1-rc.3 on it", moved["problem"])

    def test_a_hotfix_is_the_next_patch_and_no_more(self):
        self.assertEqual(propose("hotfix", ["v1.0.0", "v1.1.0"])["tag"], "v1.1.1")
        # The next patch with no released candidate: v1.1.1 must ship v1.1.1-rc.1's code.
        passed = propose("hotfix", ["v1.1.0", "v1.1.1-rc.1"], same_tree=lambda name: False)
        self.assertEqual((passed["tag"], passed["problem"]), ("v1.1.2", None))
        feature = [rv.Change("feat(x): ✨ a", ("semver: minor",), 8)]
        larger = propose("hotfix", ["v1.1.0"], changes=feature)
        self.assertIsNone(larger["tag"])
        self.assertIn(
            "A hotfix is a patch release, but this change calls for a minor", larger["problem"]
        )

    def test_a_promotion_waits_for_a_hotfix_to_be_merged_back(self):
        for kind in ("candidate", "release"):
            with self.subTest(kind=kind):
                held = propose(kind, ["v1.0.0", "v1.0.1"], missing_hotfixes=["fix(x): 🐛 urgent"])
                self.assertEqual((held["tag"], held["hold"]), (None, ["fix(x): 🐛 urgent"]))
        self.assertEqual(
            propose("hotfix", ["v1.0.0"], missing_hotfixes=["fix(x): 🐛 urgent"])["tag"], "v1.0.1"
        )

    def test_nothing_that_ships_proposes_no_tag(self):
        nothing = propose("candidate", ["v1.0.0"], changes=[rv.Change("docs(x): 📚 a")])
        self.assertEqual((nothing["tag"], nothing["required"]), (None, "none"))

    def test_a_highest_tag_with_no_release_it_can_see_holds_the_version(self):
        # v1.1.0's release is a draft with notes, which the tag check counts and the preview
        # cannot see.
        feature = [rv.Change("feat(x): ✨ a", ("semver: minor",))]
        for kind in ("candidate", "release", "hotfix"):
            with self.subTest(kind=kind):
                waiting = propose(kind, ["v1.0.0", "v1.1.0"], ["v1.0.0"])
                self.assertIsNone(waiting["tag"])
                self.assertEqual(waiting["unpublished"], "v1.1.0")
                self.assertTrue(
                    waiting["problem"].startswith(
                        "v1.1.0 is the highest version tag, but it has no published release."
                    )
                )
                self.assertIn(
                    "If the release of v1.1.0 is a draft with notes, publish it", waiting["problem"]
                )
        # Measured from v1.0.0, v1.1.1-rc.1 is a minor step. The check that sees the draft
        # measures from v1.1.0 and refuses it, while a check with v1.1.0 refused accepts it.
        waiting = propose("candidate", ["v1.0.0", "v1.1.0"], ["v1.0.0"], changes=feature)
        self.assertIn("keep it and tag v1.1.1-rc.1, the next version past it", waiting["problem"])
        # A repository may have tagged it before it had Release Tag, and Dependabot would offer a
        # refused tag to whoever pins this repository's tags.
        self.assertIn(
            "publish it. If v1.1.0 was tagged before this repository had Release Tag, publish a "
            "release for it. If Release Tag refused v1.1.0, delete the tag, or, where no other "
            "repository pins this one's tags, keep it and tag v1.1.1-rc.1, the next version past "
            "it. The next run then brings this note up to date.",
            waiting["problem"],
        )
        with self.assertRaisesRegex(rv.Refused, "minor release, but v1.1.1-rc.1 is a patch one"):
            check("v1.1.1-rc.1", ["v1.0.0", "v1.1.0"], changes_since=lambda name: feature)
        check("v1.1.1-rc.1", ["v1.0.0", "v1.1.0"], ["v1.0.0"], changes_since=lambda name: feature)
        # Once the release is published, the note gives the version the check accepts.
        published = propose("candidate", ["v1.0.0", "v1.1.0"], changes=feature)
        self.assertEqual((published["tag"], published["unpublished"]), ("v1.2.0-rc.1", None))
        check("v1.2.0-rc.1", ["v1.0.0", "v1.1.0"], changes_since=lambda name: feature)
        # A missing hotfix and nothing to release still say so.
        held = propose("candidate", ["v1.0.0", "v1.1.0"], ["v1.0.0"], missing_hotfixes=["fix: a"])
        self.assertEqual((held["hold"], held["problem"]), (["fix: a"], None))
        docs = [rv.Change("docs(x): 📚 a")]
        nothing = propose("candidate", ["v1.0.0", "v1.1.0"], ["v1.0.0"], changes=docs)
        self.assertEqual((nothing["required"], nothing["problem"]), ("none", None))

    def test_a_highest_candidate_with_no_release_it_can_see_holds_the_version(self):
        # v1.0.0-rc.1's release is a draft with notes, so the first release is v1.0.0, and
        # v0.1.0-rc.1 falls below it.
        first = propose("candidate", ["v1.0.0-rc.1"], [])
        self.assertEqual((first["tag"], first["waits"]), (None, "v1.0.0-rc.1"))
        self.assertTrue(
            first["problem"].startswith(
                "v1.0.0-rc.1 is the highest version tag, but it has no published release."
            )
        )
        with self.assertRaisesRegex(rv.Refused, "v0.1.0-rc.1 is not above v1.0.0-rc.1"):
            check("v0.1.0-rc.1", ["v1.0.0-rc.1"])
        # Were it refused, the note would give v0.1.0-rc.1, below it, so it names no tag to keep
        # it with.
        self.assertIn("refused v1.0.0-rc.1, delete the tag. The next run", first["problem"])
        self.assertEqual(propose("candidate", ["v1.0.0-rc.1"])["tag"], "v1.0.0-rc.2")
        # The pre-release branch moved on from v1.1.0-rc.1, whose release is a draft with notes.
        feature = [rv.Change("feat(x): ✨ a", ("semver: minor",))]
        existing = ["v1.0.0", "v1.1.0-rc.1"]
        moved = propose("release", existing, ["v1.0.0"], changes=feature, same_tree=lambda n: False)
        self.assertEqual((moved["tag"], moved["waits"]), (None, "v1.1.0-rc.1"))
        self.assertIn("v1.1.0-rc.1 is a draft with notes, publish it", moved["problem"])
        self.assertIn("keep it and tag v1.1.0, the next version past it", moved["problem"])
        kwargs = {"same_tree": lambda name: False, "changes_since": lambda name: feature}
        with self.assertRaisesRegex(rv.Refused, "v1.1.0 does not hold the code v1.1.0-rc.1"):
            check("v1.1.0", existing, **kwargs)
        check("v1.1.0", existing, ["v1.0.0"], **kwargs)
        # Once published, the note says what the check says.
        published = propose("release", existing, changes=feature, same_tree=lambda n: False)
        self.assertEqual((published["tag"], published["waits"]), (None, None))
        self.assertIn("not validated with. Tag v1.1.0-rc.2 on it", published["problem"])
        # A promotion into the pre-release branch gives the candidate past it, which the check
        # accepts whether v1.1.0-rc.1's release is a draft or it was refused, so nothing waits.
        candidate = propose("candidate", existing, ["v1.0.0"], changes=feature)
        self.assertEqual((candidate["tag"], candidate["waits"]), ("v1.1.0-rc.2", None))
        for released in (existing, ["v1.0.0"]):
            check("v1.1.0-rc.2", existing, released, changes_since=lambda name: feature)

    def test_the_note_names_no_tag_to_keep_while_another_tag_could_refuse_it(self):
        # v1.1.0's release is a draft with notes, and v1.1.1-rc.1, which the note gave before, was
        # refused. The check measures from v1.1.0 and refuses v1.1.1-rc.2, so the note waits on it.
        feature = [rv.Change("feat(x): ✨ a", ("semver: minor",))]
        existing = ["v1.0.0", "v1.1.0", "v1.1.1-rc.1"]
        waiting = propose("candidate", existing, ["v1.0.0"], changes=feature)
        self.assertEqual((waiting["tag"], waiting["waits"]), (None, "v1.1.0"))
        self.assertIn(
            "If the release of v1.1.0 is a draft with notes, publish it.", waiting["problem"]
        )
        self.assertNotIn("keep it", waiting["problem"])
        with self.assertRaisesRegex(rv.Refused, "minor release, but v1.1.1-rc.2 is a patch one"):
            check("v1.1.1-rc.2", existing, ["v1.0.0", "v1.1.0"], changes_since=lambda n: feature)
        # v2.0.0's release is a draft with notes, and v2.1.0 was refused: kept, v2.1.1-rc.1 would
        # still fall short of the breaking change since v2.0.0, so the note names no tag to keep
        # v2.1.0 with.
        breaking = [rv.Change("feat(x)!: ✨ a", ("semver: major",))]
        existing = ["v1.0.0", "v2.0.0", "v2.1.0"]
        waiting = propose("candidate", existing, ["v1.0.0"], changes=breaking)
        self.assertEqual((waiting["tag"], waiting["waits"]), (None, "v2.1.0"))
        self.assertIn("refused v2.1.0, delete the tag. The next run", waiting["problem"])
        with self.assertRaisesRegex(rv.Refused, "major release, but v2.1.1-rc.1 is a minor one"):
            check("v2.1.1-rc.1", existing, ["v1.0.0", "v2.0.0"], changes_since=lambda n: breaking)
        # With no previous release, any other such tag could refuse it: v0.2.0-rc.1's draft with
        # notes refuses v0.1.1.
        hotfix = propose("hotfix", ["v0.1.0", "v0.2.0-rc.1"], [])
        self.assertEqual((hotfix["tag"], hotfix["waits"]), (None, "v0.1.0"))
        self.assertIn("refused v0.1.0, delete the tag. The next run", hotfix["problem"])
        with self.assertRaisesRegex(rv.Refused, "v0.1.1 is not above v0.2.0-rc.1"):
            check("v0.1.1", ["v0.1.0", "v0.2.0-rc.1"], ["v0.2.0-rc.1"], hotfix=True)
        # A tag below the previous release changes nothing the check decides, so the note still
        # names the tag to keep it with.
        existing = ["v1.0.0", "v1.0.1-rc.1", "v1.1.0", "v1.2.0"]
        kept = propose("candidate", existing, ["v1.0.0", "v1.1.0"], changes=feature)
        self.assertEqual((kept["tag"], kept["waits"]), (None, "v1.2.0"))
        self.assertIn("keep it and tag v1.2.1-rc.1, the next version past it", kept["problem"])
        drafts = ["v1.0.0", "v1.0.1-rc.1", "v1.1.0"]
        check("v1.2.1-rc.1", existing, drafts, changes_since=lambda name: feature)

    def test_the_highest_tag_candidates_aside_and_a_hotfix_s_own_candidate_hold_it_too(self):
        # v1.0.0's release is a draft with notes below v1.1.0-rc.1's published one. The check
        # measures the breaking change from v1.0.0, and calls for a major release.
        breaking = [rv.Change("feat(x)!: ✨ a", ("semver: major",))]
        existing = ["v0.9.0", "v1.0.0", "v1.1.0-rc.1"]
        stable = propose("candidate", existing, ["v0.9.0", "v1.1.0-rc.1"], changes=breaking)
        self.assertEqual((stable["tag"], stable["waits"]), (None, "v1.0.0"))
        self.assertTrue(
            stable["problem"].startswith(
                "v1.0.0 is the highest version tag, candidates aside, but it has no published "
                "release."
            )
        )
        with self.assertRaisesRegex(rv.Refused, "major release, but v1.1.0-rc.2 is a minor one"):
            check("v1.1.0-rc.2", existing, changes_since=lambda name: breaking)
        # A hotfix passes over a version with a released candidate, here a draft.
        existing = ["v1.1.0", "v1.1.1-rc.1", "v1.2.0-rc.1"]
        seen = ["v1.1.0", "v1.2.0-rc.1"]
        hotfix = propose("hotfix", existing, seen, same_tree=lambda name: False)
        self.assertEqual((hotfix["tag"], hotfix["waits"]), (None, "v1.1.1-rc.1"))
        self.assertTrue(
            hotfix["problem"].startswith(
                "v1.1.1-rc.1 is the latest candidate of v1.1.1, but it has no published release."
            )
        )
        self.assertIn("keep it and tag v1.1.1, the next version past it", hotfix["problem"])
        with self.assertRaisesRegex(rv.Refused, "v1.1.1 is on a hotfix, .*: tag v1.1.2. A cand"):
            check("v1.1.1", existing, hotfix=True, same_tree=lambda name: False)
        check("v1.1.2", existing, hotfix=True, same_tree=lambda name: False)
        check("v1.1.1", existing, seen, hotfix=True, same_tree=lambda name: False)

    def test_a_tag_with_no_release_it_can_see_below_a_published_one_holds_nothing(self):
        # v1.1.0-rc.1 was refused, or its release is a draft, below v1.1.0-rc.2's published one:
        # the check decides alike either way.
        feature = [rv.Change("feat(x): ✨ a", ("semver: minor",))]
        existing = ["v1.0.0", "v1.1.0-rc.1", "v1.1.0-rc.2"]
        seen = ["v1.0.0", "v1.1.0-rc.2"]
        for kind, tag in (("candidate", "v1.1.0-rc.3"), ("release", "v1.1.0")):
            with self.subTest(kind=kind):
                proposal = propose(kind, existing, seen, changes=feature)
                self.assertEqual((proposal["tag"], proposal["waits"]), (tag, None))
                check(tag, existing, seen, changes_since=lambda name: feature)
                check(tag, existing, changes_since=lambda name: feature)
        # A published candidate holds nothing.
        published = propose("candidate", ["v1.0.0", "v1.1.0-rc.1"], changes=feature)
        self.assertEqual((published["tag"], published["waits"]), ("v1.1.0-rc.2", None))
        # Nor does a later version's candidate hold a hotfix, which rises above no candidate.
        hotfix = propose("hotfix", ["v1.1.0", "v1.2.0-rc.1"], ["v1.1.0"])
        self.assertEqual((hotfix["tag"], hotfix["waits"]), ("v1.1.1", None))
        check("v1.1.1", ["v1.1.0", "v1.2.0-rc.1"], hotfix=True)

    def test_every_proposed_tag_passes_the_check_it_will_meet(self):
        cases = [
            ("candidate", ["v0.1.0", "v0.2.0-rc.1"]),
            ("release", ["v0.1.0", "v0.2.0-rc.1"]),
            ("hotfix", ["v0.1.0", "v0.2.0"]),
            ("candidate", ["v1.0.0", "v1.0.1"]),
        ]
        for kind, existing in cases:
            with self.subTest(kind=kind, existing=existing):
                tag = propose(kind, existing)["tag"]
                check(tag, existing, hotfix=kind == "hotfix")


class Note(unittest.TestCase):
    def test_a_version_note_gives_the_tag_commands_and_the_changes_behind_it(self):
        changes = [
            rv.Change("feat(x): ✨ add a | b", ("semver: minor",), 12),
            rv.Change("ci(x): 👷 c\n\nbody"),
        ]
        text = rv.note(propose("candidate", ["v1.0.0"], changes=changes), BRANCHES)
        self.assertTrue(text.startswith(rv.MARKER + "\n### 🏷️ Next version: `v1.1.0-rc.1`"))
        self.assertIn("This promotion makes a release candidate.", text)
        self.assertIn(
            "git switch Preview\ngit pull --ff-only\n"
            'git tag -s v1.1.0-rc.1 -m "Release 1.1.0-rc.1"\n'
            "git tag -v v1.1.0-rc.1\ngit push origin tag v1.1.0-rc.1\n",
            text,
        )
        self.assertIn("Since `v1.0.0`, 2 change(s) call for a minor release:", text)
        self.assertIn("| #12 feat\\(x\\): ✨ add a \\| b | minor, by its label |", text)
        self.assertIn("| ci\\(x\\): 👷 c | none, by its title |", text)

    def test_a_release_and_a_hotfix_are_tagged_on_the_release_branch(self):
        merge = (
            " Merge it with a merge commit: choose Create a merge commit from the merge button's "
            "menu."
        )
        for kind, what in (("release", f"a release.{merge}"), ("hotfix", "a patch release.")):
            with self.subTest(kind=kind):
                text = rv.note(propose(kind, ["v1.0.0"]), BRANCHES)
                self.assertIn(
                    f"makes {what} Once it merges, tag the commit it leaves on `Release`", text
                )
                self.assertIn("git switch Release\n", text)

    def test_before_1_0_0_the_note_says_the_step_is_smaller(self):
        text = rv.note(propose("candidate", ["v0.1.0"]), BRANCHES)
        self.assertIn("(before 1.0.0, a breaking change is a minor and a feature a patch)", text)

    def test_a_hold_a_problem_nothing_and_a_first_release_each_say_so(self):
        held = rv.note(
            propose("candidate", ["v1.0.0"], missing_hotfixes=["fix: a", "fix: b"]), BRANCHES
        )
        self.assertIn("### ⏸️ Hold: merge the hotfix back first", held)
        self.assertIn(
            "`Release` has 2 commit(s) this pull request lacks, such as `fix: a`. Merge `Release` "
            "back into `Development` by pull request, from a branch cut from `Development`, and "
            "land it with a merge commit: choose Create a merge commit from the merge button's "
            "menu. A squash leaves this hold in place. Then promote it, so no release loses the "
            "fix.\n",
            held,
        )
        self.assertNotIn("git tag", held)
        problem = rv.note(
            propose("hotfix", ["v1.0.0"], changes=[rv.Change("feat(x): ✨ a")]), BRANCHES
        )
        self.assertIn("### ⚠️ No version yet\n\nA hotfix is a patch release", problem)
        nothing = rv.note(
            propose("release", ["v1.0.0"], changes=[rv.Change("docs(x): 📚 a")]), BRANCHES
        )
        self.assertIn("### 🏷️ Nothing to release", nothing)
        self.assertIn(
            "Every change since `v1.0.0` has a `docs`, `test` or `ci` title, or is labeled "
            "`semver: none`, so this can merge without a tag.",
            nothing,
        )
        # The note names the types the no-release-types input lists, if any.
        unshipped = [rv.Change("chore(x): 🧹 a", ("semver: none",))]
        for listed, says in (("chore", "has a `chore` title, or is"), ("", "is")):
            with self.subTest(listed=listed), mock.patch.dict(os.environ, {"NO_RELEASE": listed}):
                text = rv.note(propose("release", ["v1.0.0"], changes=unshipped), BRANCHES)
                self.assertIn(f"Every change since `v1.0.0` {says} labeled `semver: none`", text)
        first = rv.note(propose("candidate"), BRANCHES)
        self.assertIn(
            "No version is tagged yet, candidates aside, so no change is counted. The first "
            "release is `v0.1.0`, or `v1.0.0`",
            first,
        )
        waiting = rv.note(propose("candidate", ["v1.0.0", "v1.1.0"], ["v1.0.0"]), BRANCHES)
        self.assertIn(
            "### ⚠️ No version yet\n\nv1.1.0 is the highest version tag, but it has no published "
            "release.",
            waiting,
        )
        self.assertNotIn("git tag", waiting)

    def test_a_commit_s_subject_cannot_shape_the_note(self):
        # Anyone can write a subject: in the table it is plain words, in the hold inline code.
        subject = f"fix(x): 🐛 keep <!-- comments, thanks @octocat {HOSTILE}"
        changes = [rv.Change(f"{subject}\n\nbody", ("semver: patch",), 12)]
        text = rv.note(propose("candidate", ["v1.0.0"], changes=changes), BRANCHES)
        self.assertIn(
            "| #12 fix\\(x\\): 🐛 keep \\<\\!\\-\\- comments, thanks \\@\u200boctocat x\\]\\("
            "https\\://evil\\.example\\)\\|\\<img src=x\\>\\@\u200bsomeone\\` | patch, by its "
            "label |\n",
            text,
        )
        # GitHub finds mentions once Markdown has dropped the backslash, so each @ is broken too.
        self.assertIn("@\u200boctocat", text)
        self.assertNotIn("@octocat", text)
        self.assertNotIn("@someone", text)
        # The marker is the note's one HTML comment.
        self.assertEqual(text.count("<!--"), 1)
        held = rv.note(propose("candidate", ["v1.0.0"], missing_hotfixes=[subject]), BRANCHES)
        self.assertIn(
            "lacks, such as `` fix(x): 🐛 keep <!-- comments, thanks @octocat x](https://evil."
            "example)|<img src=x>@someone` ``. Merge `Release` back",
            held,
        )

    def test_a_version_past_a_tag_with_no_published_release_is_no_first_release(self):
        past = (
            "No version tag, candidates aside, has a published release yet, so no change is "
            "counted. The next version steps past `v0.1.0`, the highest of them."
        )
        for kind in ("candidate", "release"):
            with self.subTest(kind=kind):
                text = rv.note(propose(kind, ["v0.1.0"], []), BRANCHES)
                self.assertIn(past, text)
                self.assertNotIn("The first release is", text)
        # Below a candidate whose release is published, the note does not say no release is.
        text = rv.note(propose("candidate", ["v0.1.0", "v0.2.0-rc.1"], ["v0.2.0-rc.1"]), BRANCHES)
        self.assertIn(past, text)
        self.assertNotIn("No release is published", text)

    def test_a_note_that_waits_on_a_candidate_names_no_first_release(self):
        # v1.0.0-rc.1's release is a draft with notes, or it was refused: the first version is
        # v1.0.0, or v0.1.0 too.
        text = rv.note(propose("candidate", ["v1.0.0-rc.1"], []), BRANCHES)
        self.assertIn(
            "Only candidates are tagged yet, so no change is counted. The first version waits on "
            "`v1.0.0-rc.1`, which has no published release.",
            text,
        )
        self.assertNotIn("The first release is", text)
        # With v1.0.0-rc.1's release published and v1.0.0-rc.2's not, a release waits on rc.2,
        # and the note does not say no release is published.
        tags = ["v1.0.0-rc.1", "v1.0.0-rc.2"]
        text = rv.note(propose("release", tags, ["v1.0.0-rc.1"]), BRANCHES)
        self.assertIn(
            "Only candidates are tagged yet, so no change is counted. The first version waits on "
            "`v1.0.0-rc.2`, which has no published release.",
            text,
        )
        self.assertNotIn("No release is published", text)

    def test_after_a_released_1_0_0_candidate_the_note_offers_v1_0_0_alone(self):
        for kind in ("candidate", "release"):
            with self.subTest(kind=kind):
                text = rv.note(propose(kind, ["v1.0.0-rc.1"]), BRANCHES)
                self.assertIn(
                    "No version is tagged yet, candidates aside, so no change is counted. The "
                    "first release is `v1.0.0`, since a candidate of it is released already.",
                    text,
                )
                self.assertNotIn("v0.1.0", text)


class Repository(unittest.TestCase):
    """check_tag() and preview() on a real repository with the branch flow's promotions, hotfix
    and back-merge."""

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
        # Releases still drafts: the check's token lists them, and the preview's does not. Each
        # the release job made or filled in has notes, and a build's that it never filled has none.
        self.drafts = set()
        self.empty_drafts = set()
        # The note each pull request carries, from every run of the preview so far.
        self.posted = {}
        self.pulls = {}
        self.pulls_open = {}
        self.comments = {}
        # A RUNNER_TEMP and step summary of the test's own, so the check and the preview write
        # nothing into the summary of a CI run that runs these tests.
        runner = tempfile.TemporaryDirectory()
        self.addCleanup(runner.cleanup)
        self.runner = Path(runner.name)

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

    def squash(self, source, target):
        # A promotion squashed into one commit: a merge's tree, with a single parent.
        self.git("switch", "-q", target)
        self.git("merge", "-q", "--squash", source)
        self.git("commit", "-q", "-m", f"chore(release): promote {source}")

    def squashed_by(self, number, head, repo="owner/repo"):
        # The pull request GitHub gives for Release's tip, as its squash or rebase left it.
        sha = self.git("rev-parse", "Release").strip()
        self.pulls[sha] = [
            {
                "number": number,
                "merge_commit_sha": sha,
                "labels": [],
                "head": {"ref": head, "repo": {"full_name": repo}},
            }
        ]

    def tag(self, name, branch):
        self.git("tag", name, branch)

    def push(self):
        # Each of the branches the repository has made: a new one may have no release branch yet.
        for branch in ("Development", "Preview", "Release"):
            if self.git("branch", "--list", branch).strip():
                sha = self.git("rev-parse", branch).strip()
                self.git("update-ref", f"refs/remotes/origin/{branch}", sha)

    def run_main(
        self,
        tag,
        release_branch="Release",
        prerelease_branch="Preview",
        shipped="",
        no_release=None,
        default_branch="Development",
    ):
        self.push()
        out = Path(self.dir.name + "-output")
        out.write_text("")
        self.addCleanup(out.unlink, missing_ok=True)
        env = {
            "TAG": tag,
            "REPOSITORY": "owner/repo",
            "RELEASE_BRANCH": release_branch,
            "PRERELEASE_BRANCH": prerelease_branch,
            "DEFAULT_BRANCH": default_branch,
            "REQUIRE_SIGNED": "false",
            "ALLOW_PRERELEASE": "true",
            "SHIPPED": shipped,
            "GITHUB_OUTPUT": str(out),
            "GITHUB_SERVER_URL": "https://github.com",
            "RUNNER_TEMP": str(self.runner),
        }
        if no_release is not None:
            env["NO_RELEASE"] = no_release
        check = self.runner / "release-check.json"
        check.unlink(missing_ok=True)

        def api(path):
            if path.startswith("repos/owner/repo/releases"):
                return (
                    [{"tag_name": name, "draft": False, "body": ""} for name in self.released]
                    + [{"tag_name": name, "draft": True, "body": "notes"} for name in self.drafts]
                    + [{"tag_name": name, "draft": True, "body": ""} for name in self.empty_drafts]
                )
            sha = path.split("/commits/", 1)[1].split("/", 1)[0]
            found = self.pulls.get(sha, [])
            # A read that failed on each try, as api() raises it.
            if isinstance(found, Exception):
                raise found
            return found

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
                    rv.check_tag()
                    code = 0
                except SystemExit as exit:
                    code = exit.code
        finally:
            os.chdir(cwd)
        outputs = dict(line.split("=", 1) for line in out.read_text().splitlines())
        # What the check leaves for the release job's summary step.
        self.check = json.loads(check.read_text()) if check.exists() else None
        return code, stdout.getvalue(), outputs

    def pull(self, number, head, base, title="chore(release): 🔖 promote"):
        self.pulls_open[number] = {
            "number": number,
            "state": "open",
            "title": title,
            "body": "",
            "labels": [],
            "head": {
                "ref": head,
                "sha": self.git("rev-parse", head).strip(),
                "repo": {"full_name": "owner/repo"},
            },
            "base": {"ref": base},
        }

    def run_preview(self, number=None, shipped="", no_release=None):
        """preview() for pull request number, or for every open one as on a schedule. Returns
        its log and the note each pull request now carries."""
        self.push()
        env = {
            "MODE": "preview",
            "REPOSITORY": "owner/repo",
            "DEVELOPMENT_BRANCH": "Development",
            "PRERELEASE_BRANCH": "Preview",
            "RELEASE_BRANCH": "Release",
            "NUMBER": "" if number is None else str(number),
            "SHIPPED": shipped,
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_STEP_SUMMARY": str(self.runner / "summary.md"),
        }
        if no_release is not None:
            env["NO_RELEASE"] = no_release
        Path(env["GITHUB_STEP_SUMMARY"]).write_text("")

        def api(path):
            path = path.removeprefix("repos/owner/repo/").split("?", 1)[0]
            if path == "releases":
                return [{"tag_name": name} for name in self.released]
            if path == "pulls":
                return list(self.pulls_open.values())
            if path.startswith("pulls/"):
                return self.pulls_open[int(path.split("/")[1])]
            if path.startswith("issues/"):
                return self.comments.get(int(path.split("/")[1]), [])
            return self.pulls.get(path.split("/")[1], [])

        def api_write(method, path, fields):
            self.assertEqual((method, path), ("POST", f"repos/owner/repo/issues/{number}/comments"))

        notes = {}

        def post_note(repo, number, body, add=True):
            # A note that no longer applies changes one there already, and adds none.
            if not add and number not in self.posted:
                return None
            self.posted[number] = notes[number] = body
            return "added" if add else "updated"

        stdout = io.StringIO()
        cwd = os.getcwd()
        os.chdir(self.path)
        try:
            with (
                mock.patch.dict(os.environ, env),
                mock.patch.object(rv, "api", side_effect=api),
                mock.patch.object(rv, "post_note", side_effect=post_note),
                contextlib.redirect_stdout(stdout),
            ):
                rv.preview()
        finally:
            os.chdir(cwd)
        self.summary = Path(env["GITHUB_STEP_SUMMARY"]).read_text()
        return stdout.getvalue(), notes

    def proposed(self, number):
        log, notes = self.run_preview(number)
        heading = notes[number].splitlines()[1]
        return heading.split("`")[1] if "Next version" in heading else heading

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
        self.assertEqual(
            outputs,
            {
                "version": "0.2.0-rc.1",
                "previous-tag": "v0.1.0",
                "bump": "minor",
                "notes-start": "v0.1.0",
            },
        )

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
        self.assertIn(
            "lacks 1 hotfix commit(s) on the release branch, such as 'fix(a): 🐛 urgent'. Merge "
            "the release branch back into the development branch with a merge commit, not a "
            "squash, and promote it, then tag a new candidate.",
            log,
        )
        # A squash brings the hotfix's code back without its commit, so the check still refuses.
        self.squash("Release", "Development")
        self.promote("Development", "Preview")
        self.git("tag", "-d", "v0.1.2-rc.1")
        self.tag("v0.1.2-rc.1", "Preview")
        self.assertEqual(self.run_main("v0.1.2-rc.1")[0], 1)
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

    def test_a_hotfix_passes_over_a_patch_whose_candidate_is_released(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("fix(a): 🐛 two")
        self.promote("Development", "Preview")
        self.release("v1.0.1-rc.1", "Preview")
        self.commit("fix(a): 🐛 urgent", branch="Release")
        self.tag("v1.0.1", "Release")
        code, log, _ = self.run_main("v1.0.1")
        self.assertEqual(code, 1)
        self.assertIn(
            "v1.0.1 is on a hotfix, which is a patch release: tag v1.0.2. A candidate of v1.0.1 "
            "is released already, so v1.0.1 must ship that candidate's code.",
            log,
        )
        self.git("tag", "-d", "v1.0.1")
        self.tag("v1.0.2", "Release")
        code, log, outputs = self.run_main("v1.0.2")
        self.assertEqual(code, 0, log)
        self.assertEqual((outputs["version"], outputs["previous-tag"]), ("1.0.2", "v1.0.0"))

    def test_with_no_hotfix_counted_a_fix_takes_no_free_patch(self):
        # With no Preview, or Release as both, a single parent marks no hotfix, so a fix after a
        # released candidate is held to that candidate's version and its code.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("fix(a): 🐛 two")
        self.promote("Development", "Preview")
        self.release("v1.0.1-rc.1", "Preview")
        self.commit("fix(a): 🐛 urgent", branch="Release")
        self.git("branch", "-D", "Preview")
        self.git("update-ref", "-d", "refs/remotes/origin/Preview")
        for prerelease in ("Preview", "Release"):
            with self.subTest(prerelease=prerelease):
                self.tag("v1.0.2", "Release")
                code, log, _ = self.run_main("v1.0.2", "Release", prerelease)
                self.assertEqual(code, 1)
                self.assertIn("v1.0.2 does not follow v1.0.0 by one step", log)
                self.git("tag", "-d", "v1.0.2")
                self.tag("v1.0.1", "Release")
                code, log, _ = self.run_main("v1.0.1", "Release", prerelease)
                self.assertEqual(code, 1)
                self.assertIn("v1.0.1 does not hold the code v1.0.1-rc.1 was validated with", log)
                self.git("tag", "-d", "v1.0.1")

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

    def test_on_a_single_branch_a_candidate_behind_the_tip_lacks_no_hotfix(self):
        self.commit("feat(a): ✨ one")
        self.tag("v0.1.0", "Development")
        code, log, _ = self.run_main("v0.1.0", "Development", "Development")
        self.assertEqual(code, 0, log)
        self.released.add("v0.1.0")
        self.commit("feat(a): ✨ two")
        self.commit("fix(a): 🐛 three")
        self.tag("v0.2.0-rc.1", "Development~1")
        code, log, outputs = self.run_main("v0.2.0-rc.1", "Development", "Development")
        self.assertEqual(code, 0, log)
        self.assertEqual(outputs["version"], "0.2.0-rc.1")
        self.assertIn(
            "- **Hotfixes:** none to hold, since candidates and releases share `Development`\n",
            self.check["markdown"],
        )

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

    def test_a_squashed_promotion_is_refused_and_a_merged_one_passes(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.release("v1.0.0-rc.1", "Preview")
        self.squash("Preview", "Release")
        self.tag("v1.0.0", "Release")
        code, log, _ = self.run_main("v1.0.0")
        self.assertEqual(code, 1)
        self.assertIn(
            "v1.0.0 does not hold the commit v1.0.0-rc.1 was tagged on, as when its promotion was "
            "squashed or rebased.",
            log,
        )
        # Promoted again with a merge commit, the release holds the candidate's commit.
        self.promote("Preview", "Release")
        self.git("tag", "-d", "v1.0.0")
        self.tag("v1.0.0", "Release")
        code, log, outputs = self.run_main("v1.0.0")
        self.assertEqual(code, 0, log)
        self.assertEqual(outputs["version"], "1.0.0")

    def test_a_squashed_patch_promotion_is_refused(self):
        # Its single parent reads as a hotfix's, which a patch passes, so the commit decides.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.release("v1.0.0-rc.1", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("fix(a): 🐛 two")
        self.promote("Development", "Preview")
        self.release("v1.0.1-rc.1", "Preview")
        self.squash("Preview", "Release")
        self.tag("v1.0.1", "Release")
        code, log, _ = self.run_main("v1.0.1")
        self.assertEqual(code, 1)
        self.assertIn("v1.0.1 does not hold the commit v1.0.1-rc.1 was tagged on", log)

    def test_a_squashed_minor_promotion_is_refused_as_one_not_as_a_hotfix(self):
        # The hotfix rule would ask for v1.0.1, which would then pass, so the commit comes first.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("feat(a): ✨ two")
        self.promote("Development", "Preview")
        self.release("v1.1.0-rc.1", "Preview")
        self.squash("Preview", "Release")
        self.tag("v1.1.0", "Release")
        code, log, _ = self.run_main("v1.1.0")
        self.assertEqual(code, 1)
        self.assertIn("v1.1.0 does not hold the commit v1.1.0-rc.1 was tagged on", log)
        self.assertNotIn("tag v1.0.1", log)

    def test_a_squashed_first_release_is_refused_and_a_merged_one_passes(self):
        # With no release before it there is nothing to hotfix, and no candidate to compare.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.squash("Preview", "Release")
        self.tag("v0.1.0", "Release")
        code, log, _ = self.run_main("v0.1.0")
        self.assertEqual(code, 1)
        self.assertIn(
            "v0.1.0 would be the first release, but its commit has a single parent, as a squashed "
            "or rebased promotion leaves.",
            log,
        )
        self.promote("Preview", "Release")
        self.git("tag", "-d", "v0.1.0")
        self.tag("v0.1.0", "Release")
        code, log, outputs = self.run_main("v0.1.0")
        self.assertEqual(code, 0, log)
        self.assertEqual(outputs["version"], "0.1.0")

    def test_a_refused_first_release_left_in_place_leaves_the_next_tag_first(self):
        # A refused tag may stay, but it has no release, so there is still no release to hotfix.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.squash("Preview", "Release")
        self.tag("v0.1.0", "Release")
        code, log, _ = self.run_main("v0.1.0")
        self.assertEqual(code, 1, log)
        self.tag("v0.1.1", "Release")
        code, log, _ = self.run_main("v0.1.1")
        self.assertEqual(code, 1)
        self.assertIn("v0.1.1 would be the first release, but its commit has a single parent", log)

    def test_a_patch_on_a_squash_refused_for_its_candidate_is_still_the_first_release(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.release("v1.0.0-rc.1", "Preview")
        self.squash("Preview", "Release")
        self.tag("v1.0.0", "Release")
        code, log, _ = self.run_main("v1.0.0")
        self.assertIn("v1.0.0 does not hold the commit v1.0.0-rc.1 was tagged on", log)
        self.tag("v1.0.1", "Release")
        code, log, _ = self.run_main("v1.0.1")
        self.assertEqual(code, 1)
        self.assertIn("v1.0.1 would be the first release, but its commit has a single parent", log)

    def test_a_release_branch_that_is_the_default_branch_shows_no_first_release_s_origin(self):
        # It holds every tag on it, so only the pre-release branch can show where one came from.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.squash("Preview", "Release")
        self.tag("v0.1.0", "Release")
        for default in ("Release", "Development"):
            with self.subTest(default=default):
                code, log, _ = self.run_main("v0.1.0", default_branch=default)
                self.assertEqual(code, 1)
                self.assertIn("v0.1.0 would be the first release, but its commit has a single", log)
        self.git("tag", "-d", "v0.1.0")
        self.commit("fix(a): 🐛 two", branch="Preview")
        self.git("branch", "-f", "Release", "Preview")
        self.tag("v0.1.0", "Release")
        code, log, _ = self.run_main("v0.1.0", default_branch="Release")
        self.assertEqual(code, 0, log)

    def promoted_past_a_candidate(self):
        # v1.0.0 and v1.0.1-rc.1 released, then a fix no candidate holds promoted into Preview, and
        # Preview squashed into Release.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("fix(a): 🐛 two")
        self.promote("Development", "Preview")
        self.release("v1.0.1-rc.1", "Preview")
        self.commit("fix(a): 🐛 untested")
        self.promote("Development", "Preview")
        self.squash("Preview", "Release")

    def test_a_promotion_squashed_past_its_candidate_is_refused_as_any_patch(self):
        # Its code is not the candidate's, so it would pass as v1.0.2, the next free patch, and
        # ship a fix no candidate validated. Its pull request from Preview tells it from a hotfix.
        self.promoted_past_a_candidate()
        self.squashed_by(7, "Preview")
        for tag in ("v1.0.1", "v1.0.2"):
            with self.subTest(tag=tag):
                self.tag(tag, "Release")
                code, log, _ = self.run_main(tag)
                self.git("tag", "-d", tag)
                self.assertEqual(code, 1)
                self.assertIn(
                    f"{tag} is on the commit promotion #7 left when it was squashed or rebased. "
                    "Promote with a merge commit, and tag that merge commit.",
                    log,
                )

    def test_a_failed_read_of_the_squash_s_pull_request_stops_the_check(self):
        # Read as no pull request, the squash would pass as v1.0.2, so the check fails, closed, and
        # names the read, as for its other reads through the API. With no answer, its summary
        # calls the tag neither a hotfix nor a squash.
        unknown = (
            "- **Hotfix:** not known, since the pull request that left its commit could not be read"
        )
        self.promoted_past_a_candidate()
        sha = self.git("rev-parse", "Release").strip()
        path = f"repos/owner/repo/commits/{sha}/pulls?per_page=100"
        self.pulls[sha] = subprocess.CalledProcessError(
            1, ["gh", "api", "--paginate", "--slurp", path], stderr="gh: Server Error (HTTP 502)"
        )
        self.tag("v1.0.2", "Release")
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_main("v1.0.2")
        check = json.loads((self.runner / "release-check.json").read_text())
        self.assertEqual(check["outcome"], "failed")
        self.assertEqual(
            check["lead"],
            f"The command `gh api --paginate --slurp {path}` failed: `gh: Server Error (HTTP 502)`",
        )
        self.assertIn(unknown, check["markdown"].splitlines())
        # So does an answer without merge_commit_sha, as REST API version 2026-03-10 gives.
        self.squashed_by(7, "Preview")
        del self.pulls[sha][0]["merge_commit_sha"]
        with self.assertRaises(RuntimeError):
            self.run_main("v1.0.2")
        check = json.loads((self.runner / "release-check.json").read_text())
        self.assertEqual(check["outcome"], "failed")
        self.assertEqual(
            check["lead"],
            f"It stopped on an error: `RuntimeError: GitHub gave pull request #7 of {sha} with no "
            "merge_commit_sha, so a squashed promotion cannot be told from a hotfix.`",
        )
        self.assertIn(unknown, check["markdown"].splitlines())

    def test_a_squashed_promotion_with_no_candidate_is_refused_and_a_merged_one_passes(self):
        # With no released candidate of v1.0.1 there is no code to compare, so the squash passed as
        # the next patch, a hotfix. Its pull request from Preview tells it from one.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("fix(a): 🐛 two")
        self.promote("Development", "Preview")
        self.squash("Preview", "Release")
        self.squashed_by(7, "Preview")
        self.tag("v1.0.1", "Release")
        code, log, _ = self.run_main("v1.0.1")
        self.assertEqual(code, 1)
        self.assertIn("v1.0.1 is on the commit promotion #7 left when it was squashed or", log)
        # Promoted again with a merge commit, the release is no hotfix.
        self.promote("Preview", "Release")
        self.git("tag", "-d", "v1.0.1")
        self.tag("v1.0.1", "Release")
        code, log, outputs = self.run_main("v1.0.1")
        self.assertEqual(code, 0, log)
        self.assertEqual(outputs["version"], "1.0.1")

    def test_a_hotfix_s_own_pull_request_is_no_promotion(self):
        # Only a pull request from this repository's Preview marks a promotion: a hotfix's from its
        # own branch, or a fork's from a branch of the same name, leaves a hotfix.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("fix(a): 🐛 urgent", branch="Release")
        for head, repo in (("hotfix/urgent", "owner/repo"), ("Preview", "someone/repo")):
            with self.subTest(head=head, repo=repo):
                self.squashed_by(8, head, repo)
                self.tag("v1.0.1", "Release")
                code, log, outputs = self.run_main("v1.0.1")
                self.git("tag", "-d", "v1.0.1")
                self.assertEqual(code, 0, log)
                self.assertEqual(outputs["version"], "1.0.1")

    def test_a_first_release_on_a_commit_with_one_parent_passes_where_it_came_from(self):
        # A release branch cut from the default branch's tip, or moved to a commit of the
        # pre-release branch, holds that very commit, not a copy.
        self.commit("feat(a): ✨ one")
        self.git("branch", "-f", "Release", "Development")
        self.tag("v0.1.0", "Release")
        code, log, _ = self.run_main("v0.1.0")
        self.assertEqual(code, 0, log)
        self.git("tag", "-d", "v0.1.0")
        self.commit("fix(a): 🐛 two", branch="Preview")
        self.git("branch", "-f", "Release", "Preview")
        self.tag("v0.1.0", "Release")
        code, log, _ = self.run_main("v0.1.0")
        self.assertEqual(code, 0, log)

    def test_the_summary_s_hotfix_fact_says_what_the_check_held_a_single_parent_to(self):
        # With no stable release there is none to hotfix: a single parent asks only where the
        # commit came from, from the branches the check reads. Once there is one, a hotfix takes
        # the next free patch, and a promotion's squash is no hotfix.
        def hotfix_fact():
            return [line for line in self.check["markdown"].splitlines() if "**Hotfix:**" in line]

        self.commit("feat(a): ✨ one")
        self.git("branch", "-f", "Release", "Development")
        self.tag("v0.1.0", "Release")
        for default, outcome, where in (
            ("Release", 1, "`Preview`"),
            ("Development", 0, "`Preview` or `Development`"),
        ):
            with self.subTest(default=default):
                code, log, _ = self.run_main("v0.1.0", default_branch=default)
                self.assertEqual(code, outcome, log)
                self.assertEqual(
                    hotfix_fact(),
                    [
                        "- **Hotfix:** not counted, since no stable version has a release yet: "
                        f"its commit has a single parent, so {where} must hold it"
                    ],
                )
        # v0.1.0 passed but has no release, so v0.2.0 is still the first, and takes any one step.
        self.promote("Development", "Preview")
        self.commit("feat(b): ✨ two", branch="Preview")
        self.git("branch", "-f", "Release", "Preview")
        self.tag("v0.2.0", "Release")
        code, log, outputs = self.run_main("v0.2.0")
        self.assertEqual((code, outputs["bump"]), (0, "first"), log)
        self.assertIn("so `Preview` or `Development` must hold it", hotfix_fact()[0])
        self.released.add("v0.2.0")
        self.commit("fix(b): 🐛 urgent", branch="Release")
        self.tag("v0.2.1", "Release")
        code, log, _ = self.run_main("v0.2.1")
        self.assertEqual(code, 0, log)
        self.assertEqual(
            hotfix_fact(),
            ["- **Hotfix:** yes: its commit has a single parent, so it takes the next free patch"],
        )
        self.released.add("v0.2.1")
        self.commit("fix(c): 🐛 three")
        self.promote("Development", "Preview")
        self.squash("Preview", "Release")
        self.squashed_by(7, "Preview")
        self.tag("v0.2.2", "Release")
        code, log, _ = self.run_main("v0.2.2")
        self.assertEqual(code, 1)
        self.assertEqual(
            hotfix_fact(),
            [
                "- **Hotfix:** no: its commit has a single parent, but promotion "
                "[#7](https://github.com/owner/repo/pull/7) left it when squashed or rebased"
            ],
        )

    def test_a_branch_the_remote_lacks_holds_no_commit(self):
        history = rv.History("owner/repo", "Release")
        self.commit("feat(a): ✨ one")
        commit = self.git("rev-parse", "Development").strip()
        cwd = os.getcwd()
        os.chdir(self.path)
        try:
            self.push()
            self.assertTrue(history.on_branch(commit, "Development"))
            self.assertFalse(history.on_branch(commit, "Preview"))
            self.git("update-ref", "-d", "refs/remotes/origin/Development")
            self.assertFalse(history.on_branch(commit, "Development"))
        finally:
            os.chdir(cwd)

    def test_a_git_failure_is_no_answer_to_what_holds_a_commit(self):
        # Outside a repository git exits 128, which says nothing of the commits: the run stops.
        history = rv.History("owner/repo", "Release")
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        ceiling = {"GIT_CEILING_DIRECTORIES": str(Path(outside.name).parent)}
        cwd = os.getcwd()
        os.chdir(outside.name)
        try:
            for name, call in (
                ("holds", lambda: history.holds("0" * 64, "v1.0.0")),
                ("on_branch", lambda: history.on_branch("0" * 64, "Development")),
            ):
                with self.subTest(name), mock.patch.dict(os.environ, ceiling):
                    with self.assertRaises(subprocess.CalledProcessError) as raised:
                        call()
                    self.assertEqual(raised.exception.returncode, 128)
        finally:
            os.chdir(cwd)

    def test_the_label_of_the_pull_request_that_merged_a_commit_counts(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("fix(a): 🐛 retire the old flag")
        sha = self.git("rev-parse", "HEAD").strip()
        self.pulls[sha] = [
            # A promotion that carried the commit lists it too, under a merge commit of its own.
            {"number": 9, "merge_commit_sha": "0" * 64, "labels": [{"name": "semver: major"}]},
            {"number": 7, "merge_commit_sha": sha, "labels": [{"name": "semver: minor"}]},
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

    def test_a_merge_commit_s_pull_request_counts_by_its_label_and_a_promotion_s_does_not(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        # Its pull request, landed with a merge commit, alone marks the break, so none names the
        # commit as the one it left. A promotion lists the commit too, and so does an open one.
        self.commit("feat(a): ✨ rename the input")
        sha = self.git("rev-parse", "HEAD").strip()
        merged = {"merge_commit_sha": "0" * 64, "merged_at": "2026-12-01T00:00:00Z"}
        promotion = {**merged, "number": 9, "labels": [{"name": "type: release"}]}
        waiting = {**promotion, "number": 10, "merged_at": None}
        waiting["labels"] = [{"name": "semver: patch"}]
        topic = {**merged, "number": 7, "labels": [{"name": "semver: major"}]}
        self.pulls[sha] = [promotion, waiting, topic]
        self.promote("Development", "Preview")
        self.tag("v1.1.0-rc.1", "Preview")
        code, log, _ = self.run_main("v1.1.0-rc.1")
        self.assertEqual(code, 1, log)
        self.assertIn("call for a major release, but v1.1.0-rc.1 is a minor one", log)
        self.assertIn(
            "[#7](https://github.com/owner/repo/pull/7) | `semver: major` | major, by its label |",
            self.check["markdown"],
        )
        # Where two topic pull requests list it, the larger label counts, whichever comes first.
        other = {**merged, "number": 5, "labels": [{"name": "semver: minor"}]}
        for listed in ([topic, other], [other, topic]):
            with self.subTest(listed=[pull["number"] for pull in listed]):
                self.pulls[sha] = listed
                code, log, _ = self.run_main("v1.1.0-rc.1")
                self.assertEqual(code, 1, log)
                self.assertIn("call for a major release, but v1.1.0-rc.1 is a minor one", log)
                self.assertIn("[#7](https://github.com/owner/repo/pull/7)", self.check["markdown"])
        # With no topic pull request, the commit counts by its own title.
        self.pulls[sha] = [promotion, waiting]
        code, log, _ = self.run_main("v1.1.0-rc.1")
        self.assertEqual(code, 0, log)
        self.assertIn("| none | none | minor, by its title |", self.check["markdown"])

    def test_a_pull_request_with_no_merge_commit_named_stops_the_check(self):
        # REST API version 2026-03-10 leaves the field out. Read as no pull request, the label
        # would be lost and v1.0.1 would pass.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("fix(a): 🐛 rename the input")
        sha = self.git("rev-parse", "HEAD").strip()
        self.pulls[sha] = [{"number": 7, "labels": [{"name": "semver: major"}]}]
        self.promote("Development", "Preview")
        self.tag("v1.0.1-rc.1", "Preview")
        with self.assertRaises(RuntimeError):
            self.run_main("v1.0.1-rc.1")
        check = json.loads((self.runner / "release-check.json").read_text())
        self.assertEqual(
            (check["outcome"], check["lead"]),
            (
                "failed",
                f"It stopped on an error: `RuntimeError: GitHub gave pull request #7 of {sha} "
                "with no merge_commit_sha, so the label its change counts by cannot be told.`",
            ),
        )

    def test_a_commit_with_no_pull_request_counts_by_the_files_it_changes(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        # Each commit writes a file of its own, change-3 here, and no pull request merged it.
        self.commit("ci(a): 👷 move the script")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.tag("v1.0.1", "Release")
        code, log, _ = self.run_main("v1.0.1")
        self.assertEqual(code, 1)
        self.assertIn("so there is nothing to release", log)
        for shipped in ("change-3", "other/*\nchange-*"):
            with self.subTest(shipped=shipped):
                code, log, outputs = self.run_main("v1.0.1", shipped=shipped)
                self.assertEqual(code, 0, log)
                self.assertEqual(outputs["bump"], "patch")
                self.assertIn(
                    "| ci\\(a\\): 👷 move the script | none | none | patch, by its title, but it "
                    "changes a file `shipped-paths` names |",
                    self.check["markdown"],
                )
        self.pull(2, "Development", "Preview")
        _, notes = self.run_preview(2, shipped="change-*")
        self.assertIn(
            "| ci\\(a\\): 👷 move the script | patch, by its title, but it changes a file "
            "`shipped-paths` names |",
            notes[2],
        )

    def test_both_modes_count_a_title_no_release_types_lists_as_nothing(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("chore(a): 🧹 tidy")
        self.pull(2, "Development", "Preview")
        _, notes = self.run_preview(2, no_release="chore")
        self.assertIn(
            "### 🏷️ Nothing to release\n\nEvery change since `v1.0.0` has a `chore` title, or is "
            "labeled `semver: none`",
            notes[2],
        )
        # By default, a chore title is a patch.
        self.assertEqual(self.proposed(2), "v1.0.1-rc.1")
        self.promote("Development", "Preview")
        self.tag("v1.0.1-rc.1", "Preview")
        # A type the input lists reaches the error annotation on one line, its % escaped.
        code, log, _ = self.run_main("v1.0.1-rc.1", no_release="chore, 50%, a\nb")
        self.assertEqual(code, 1)
        self.assertIn(
            "::error title=Release::Nothing since v1.0.0 changes what ships (1 commit(s), each "
            "chore, 50%25 or a b, or labeled 'semver: none'), so there is nothing to release.\n",
            log,
        )
        code, log, outputs = self.run_main("v1.0.1-rc.1")
        self.assertEqual((code, outputs["bump"]), (0, "patch"), log)

    def test_a_shipped_paths_line_with_a_comma_is_warned_about(self):
        # Each line is one pattern, so a comma most likely joins two, which as one match no file:
        # 'other/*, change-*' counts no commit, and change-* on a line of its own does.
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("ci(a): 👷 move the script")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.tag("v1.0.1", "Release")
        code, log, outputs = self.run_main("v1.0.1", shipped="other/*, change-*\n50%,x\nchange-*")
        self.assertEqual(code, 0, log)
        self.assertEqual(outputs["bump"], "patch")
        for line in ("other/*, change-*", "50%25,x"):
            self.assertIn(
                f"::warning title=Release::The shipped-paths line '{line}' holds a comma, but "
                "each line is one pattern. Write one pattern a line.\n",
                log,
            )
        self.assertEqual(log.count("holds a comma"), 2, log)
        # Pull Request Triage's labels job warns in the run the preview is part of.
        self.pull(2, "Development", "Preview")
        log, _ = self.run_preview(2, shipped="other/*, change-*")
        self.assertNotIn("holds a comma", log)

    def test_a_tag_off_its_branch_is_refused(self):
        self.commit("feat(a): ✨ one")
        self.tag("v0.1.0", "Development")
        code, log, _ = self.run_main("v0.1.0")
        self.assertEqual(code, 1)
        self.assertIn("is not on Release", log)

    def test_a_tag_whose_branch_the_repository_lacks_is_told_so(self):
        # A repository that tags on its default branch alone has no Release or Preview, the
        # branches a caller that passes neither input names.
        self.git("branch", "-D", "Preview", "Release")
        self.commit("feat(a): ✨ one")
        for tag, branch, kind in (
            ("v0.1.0-rc.1", "Preview", "a release candidate"),
            ("v0.1.0", "Release", "a release"),
        ):
            with self.subTest(tag=tag):
                self.tag(tag, "Development")
                code, log, _ = self.run_main(tag)
                self.git("tag", "-d", tag)
                self.assertEqual(code, 1)
                self.assertIn(
                    f"::error title=Release::{tag} must sit on {branch}, but the repository has "
                    "no such branch. Pass the branches it tags on as release-branch and "
                    "prerelease-branch, or both empty for its default branch.\n",
                    log,
                )
                self.assertNotIn("is not on", log)
                self.assertTrue(
                    self.check["markdown"].endswith(
                        f"\n- **Branch:** not on `{branch}`, where {kind} must sit, since the "
                        "repository has no such branch"
                    )
                )
        # Passed both empty, the workflow names its default branch, where the tag sits.
        self.tag("v0.1.0", "Development")
        code, log, _ = self.run_main("v0.1.0", "Development", "Development")
        self.assertEqual(code, 0, log)

    def test_with_no_pre_release_branch_a_single_parent_marks_no_hotfix(self):
        # A repository that tags on Release alone and keeps the Preview default promotes nothing
        # into Release. A squash commit there is no hotfix, and the first release no squashed
        # promotion, though no other branch holds its commit. Its candidates need Preview.
        self.git("branch", "-D", "Preview")
        for tag, title in (("v1.0.0", "feat(a): ✨ one"), ("v1.1.0", "feat(b): ✨ two")):
            self.commit(title, branch="Release")
            self.tag(tag, "Release")
            code, log, outputs = self.run_main(tag)
            self.assertEqual(code, 0, log)
            self.assertIn(
                "\n- **Hotfix:** not counted, since the repository has no `Preview`\n",
                self.check["markdown"],
            )
            self.released.add(tag)
        self.assertEqual(outputs["bump"], "minor")
        self.commit("feat(c): ✨ three", branch="Release")
        self.tag("v1.2.0-rc.1", "Release")
        code, log, _ = self.run_main("v1.2.0-rc.1")
        self.assertEqual(code, 1)
        self.assertIn(
            "::error title=Release::v1.2.0-rc.1 must sit on Preview, but the repository has no "
            "such branch. Pass the branches it tags on as release-branch and prerelease-branch, "
            "or both empty for its default branch.\n",
            log,
        )

    def test_with_no_pre_release_branch_a_merge_commit_is_plainly_no_hotfix(self):
        # A merge commit is no hotfix on any branches, so the summary gives no reason for it.
        self.git("branch", "-D", "Preview")
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Release")
        self.tag("v1.0.0", "Release")
        code, log, _ = self.run_main("v1.0.0")
        self.assertEqual(code, 0, log)
        self.assertIn("\n- **Hotfix:** no\n", self.check["markdown"])

    def test_with_no_pre_release_branch_a_pull_request_into_release_gets_no_hotfix_note(self):
        # The tag check counts no hotfix where Preview does not exist, so, as on one branch, the
        # version note offers none either, and the summary says why.
        self.git("branch", "-D", "Preview")
        self.commit("feat(a): ✨ one", branch="Release")
        self.tag("v1.0.0", "Release")
        self.released.add("v1.0.0")
        self.git("branch", "feat/b", "Release")
        self.commit("feat(b): ✨ two", branch="feat/b")
        self.pull(1, "feat/b", "Release", title="feat(b): ✨ two")
        log, notes = self.run_preview(1)
        self.assertEqual(notes, {})
        self.assertIn("#1 is no open promotion or hotfix, so it gets no version note.\n", log)
        why = (
            "it merges `feat/b` into `Release`, which is no hotfix, since the repository has no "
            "`Preview`"
        )
        link = "[#1](https://github.com/owner/repo/pull/1)"
        self.assertTrue(
            self.summary.startswith(
                f"### ➖ Release preview: no note for #1\n\n{link} gets no version note: {why}.\n"
            )
        )
        # A note it had from before says it no longer applies, and why.
        self.posted[1] = "an earlier note"
        _, notes = self.run_preview(1)
        self.assertEqual(
            notes[1],
            f"{rv.MARKER}\n### ➖ No version note\n\nThis pull request no longer leads to a "
            f"release: {why}. The version this note gave before no longer applies.\n",
        )
        # On a schedule, the summary says why no pull request into Release counts as a hotfix.
        self.run_preview()
        self.assertIn(
            f"\n- **No note:** {link}, since none is an open promotion or hotfix\n"
            "- **Hotfixes:** not counted, since the repository has no `Preview`\n",
            self.summary,
        )

    def test_a_tag_s_name_is_checked_before_its_branch(self):
        # The caller's tag filter, v*.*.*, lets through names that are no version. Each is
        # refused for its name, so the tag pushed again on the right branch has the right name too.
        self.commit("feat(a): ✨ one")
        for tag, reason in (
            ("v01.0.0", "is not 'v' followed by a Semantic Versioning 2.0.0 version"),
            ("v0.1.0-beta.1", "is not a release candidate"),
        ):
            with self.subTest(tag=tag):
                self.tag(tag, "Development")
                code, log, _ = self.run_main(tag)
                self.assertEqual(code, 1)
                self.assertIn(reason, log)
                self.assertNotIn("is not on", log)

    def test_each_version_a_note_proposes_is_one_the_release_workflow_accepts(self):
        self.commit("feat(a): ✨ one")
        self.pull(1, "Development", "Preview")
        self.assertEqual(self.proposed(1), "v0.1.0-rc.1")
        self.promote("Development", "Preview")
        self.release("v0.1.0-rc.1", "Preview")
        self.pull(2, "Preview", "Release")
        self.assertEqual(self.proposed(2), "v0.1.0")
        self.promote("Preview", "Release")
        self.release("v0.1.0", "Release")
        self.commit("fix(a): 🐛 urgent", branch="Release")
        self.git("branch", "hotfix/urgent", "Release")
        self.pull(3, "hotfix/urgent", "Release", title="fix(a): 🐛 urgent")
        self.assertEqual(self.proposed(3), "v0.1.1")
        self.release("v0.1.1", "Release")
        self.commit("feat(a)!: ✨ two")
        self.pull(4, "Development", "Preview")
        self.assertEqual(self.proposed(4), "### ⏸️ Hold: merge the hotfix back first")
        self.git("switch", "-q", "Development")
        self.git("merge", "-q", "--no-ff", "-m", "chore(release): merge back", "Release")
        self.pull(4, "Development", "Preview")
        self.assertEqual(self.proposed(4), "v0.2.0-rc.1")
        self.promote("Development", "Preview")
        self.release("v0.2.0-rc.1", "Preview")
        self.commit("fix(a): 🐛 three")
        self.pull(5, "Development", "Preview")
        self.assertEqual(self.proposed(5), "v0.2.0-rc.2")

    def test_a_draft_release_holds_the_note_until_it_is_published(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("feat(a): ✨ two")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.tag("v1.1.0", "Release")
        code, log, _ = self.run_main("v1.1.0")
        self.assertEqual(code, 0, log)
        self.drafts.add("v1.1.0")
        self.commit("feat(a): ✨ three")
        self.pull(2, "Development", "Preview")
        _, notes = self.run_preview(2)
        self.assertIn(
            "### ⚠️ No version yet\n\nv1.1.0 is the highest version tag, but it has no published "
            "release.",
            notes[2],
        )
        self.assertIn("keep it and tag v1.1.1-rc.1, the next version past it", notes[2])
        self.assertTrue(self.summary.startswith("### ⚠️ Release preview: no version yet for #2\n"))
        # The version the note proposed before: a minor step from v1.0.0, and a patch one from the
        # draft, which the check counts.
        self.promote("Development", "Preview")
        self.tag("v1.1.1-rc.1", "Preview")
        code, log, _ = self.run_main("v1.1.1-rc.1")
        self.assertEqual(code, 1)
        self.assertIn(
            "The commits since v1.1.0 call for a minor release, but v1.1.1-rc.1 is a patch one.",
            log,
        )
        self.git("tag", "-d", "v1.1.1-rc.1")
        self.drafts.discard("v1.1.0")
        self.released.add("v1.1.0")
        self.assertEqual(self.proposed(2), "v1.2.0-rc.1")
        self.tag("v1.2.0-rc.1", "Preview")
        code, log, outputs = self.run_main("v1.2.0-rc.1")
        self.assertEqual(code, 0, log)
        self.assertEqual(outputs["previous-tag"], "v1.1.0")

    def test_a_build_s_draft_with_no_notes_is_no_release(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("feat(a): ✨ two")
        self.promote("Development", "Preview")
        # The build drafted v1.1.0's release, and the tag was pushed off its branch, so the check
        # refused it and the job never filled the draft in.
        self.tag("v1.1.0", "Preview")
        code, log, _ = self.run_main("v1.1.0")
        self.assertEqual(code, 1)
        self.assertIn("v1.1.0 is not on Release", log)
        self.empty_drafts.add("v1.1.0")
        self.commit("fix(a): 🐛 three")
        self.promote("Development", "Preview")
        self.tag("v1.1.1-rc.1", "Preview")
        code, log, outputs = self.run_main("v1.1.1-rc.1")
        self.assertEqual(code, 0, log)
        # Measured from v1.0.0, as if v1.1.0 had no release, and still past its number.
        self.assertEqual((outputs["previous-tag"], outputs["bump"]), ("v1.0.0", "minor"))

    def test_a_released_1_0_0_candidate_is_released_as_1_0_0(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.release("v1.0.0-rc.1", "Preview")
        self.promote("Preview", "Release")
        self.pull(2, "Preview", "Release")
        self.assertEqual(self.proposed(2), "v1.0.0")
        self.tag("v0.1.0", "Release")
        code, log, _ = self.run_main("v0.1.0")
        self.assertEqual(code, 1)
        self.assertIn("v0.1.0 is not above v1.0.0-rc.1, which is released already", log)
        self.tag("v1.0.0", "Release")
        code, log, outputs = self.run_main("v1.0.0")
        self.assertEqual(code, 0, log)
        self.assertEqual(
            outputs,
            {"version": "1.0.0", "previous-tag": "", "bump": "first", "notes-start": ""},
        )

    def test_a_first_release_below_a_released_candidate_is_refused_in_the_summary(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.release("v1.0.0-rc.1", "Preview")
        # A candidate before the first release is no release itself.
        self.assertEqual(
            self.check["lead"],
            "v1\\.0\\.0\\-rc\\.1 follows no stable release, so no change is counted\\.",
        )
        self.assertIn(
            "#### ✅ Version check: a candidate before the first release\n", self.check["markdown"]
        )
        self.promote("Preview", "Release")
        self.tag("v0.1.0", "Release")
        self.run_main("v0.1.0")
        self.assertEqual(self.check["outcome"], "refused")
        self.assertEqual(
            self.check["lead"],
            "v0\\.1\\.0 is not above v1\\.0\\.0\\-rc\\.1, which is released already\\. A "
            "version only grows, and is never reused\\.",
        )
        self.tag("v1.0.0", "Release")
        code, log, _ = self.run_main("v1.0.0")
        self.assertEqual(code, 0, log)
        self.assertEqual(self.check["outcome"], "passed")
        self.assertIn("#### ✅ Version check: the first release\n", self.check["markdown"])
        self.assertIn(
            "- **Previous release:** none: it follows no stable release", self.check["markdown"]
        )

    def test_after_a_released_1_0_0_candidate_the_summary_refuses_another_first_version(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.release("v1.0.0-rc.1", "Preview")
        self.promote("Preview", "Release")
        self.tag("v1.1.0", "Release")
        code, log, _ = self.run_main("v1.1.0")
        self.assertEqual(code, 1, log)
        self.assertEqual(self.check["outcome"], "refused")
        self.assertEqual(
            self.check["lead"],
            "v1\\.1\\.0 would be the first release, which is v1\\.0\\.0, since a candidate of "
            "it is released already\\.",
        )
        self.assertTrue(self.check["markdown"].startswith("#### ❌ Version check: refused\n"))

    def test_a_release_whose_branch_moved_on_needs_another_candidate_first(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.release("v0.1.0-rc.1", "Preview")
        self.commit("fix(a): 🐛 late")
        self.promote("Development", "Preview")
        self.pull(1, "Preview", "Release")
        log, notes = self.run_preview(1)
        self.assertIn("### ⚠️ No version yet", notes[1])
        self.assertIn("Tag v0.1.0-rc.2 on it", notes[1])

    def test_on_a_schedule_every_open_promotion_and_hotfix_gets_its_note(self):
        self.commit("feat(a): ✨ one")
        self.pull(1, "Development", "Preview")
        self.git("branch", "feat/b", "Development")
        self.pull(2, "feat/b", "Development", title="feat(b): ✨ b")
        log, notes = self.run_preview()
        self.assertEqual(list(notes), [1])
        self.assertIn("#1: v0.1.0-rc.1; the note is added.", log)

    def test_a_passed_check_leaves_its_step_and_the_changes_it_read_for_the_summary(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit(f"fix(a): 🐛 retire the flag {HOSTILE}")
        sha = self.git("rev-parse", "HEAD").strip()
        self.pulls[sha] = [
            {"number": 7, "merge_commit_sha": sha, "labels": [{"name": "semver: minor"}]}
        ]
        self.commit("docs: 📚 say so")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.tag("v1.1.0", "Release")
        code, log, _ = self.run_main("v1.1.0")
        self.assertEqual(code, 0, log)
        self.assertEqual(self.check["outcome"], "passed")
        self.assertEqual(
            self.check["lead"],
            "v1\\.1\\.0 is a minor release after v1\\.0\\.0; its 2 commit\\(s\\) call for at "
            "least a minor release, 1 of them read from the title for want of a label\\.",
        )
        commit = self.git("rev-parse", "v1.1.0^{commit}").strip()
        self.assertEqual(
            self.check["markdown"],
            "#### ✅ Version check: a minor release after `v1.0.0`\n\n"
            f"- **Tag:** `v1.1.0`, a release, at [`{commit[:12]}`]"
            f"(https://github.com/owner/repo/commit/{commit})\n"
            "- **Signed:** not checked, since `require-signed-tag` is off\n"
            "- **Branch:** on `Release`, where a release must sit\n"
            "- **Hotfix:** no\n"
            "- **Previous release:** `v1.0.0`\n"
            "- **Step:** minor, where its 2 changes since `v1.0.0` call for at least a minor "
            "release\n\n"
            "The changes it read since `v1.0.0`:\n\n"
            "| Change | Pull request | Labels | Counts as |\n"
            "| --- | --- | --- | --- |\n"
            "| docs: 📚 say so | none | none | none, by its title |\n"
            "| fix\\(a\\): 🐛 retire the flag x\\]\\(https\\://evil\\.example\\)\\|\\<img src=x\\>"
            "\\@someone\\` | [#7](https://github.com/owner/repo/pull/7) | `semver: minor` | "
            "minor, by its label |",
        )

    def test_a_refused_check_leaves_the_reason_and_the_step_the_changes_call_for(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v1.0.0", "Release")
        self.commit("feat(b): ✨ two")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.tag("v1.0.1", "Release")
        code, log, _ = self.run_main("v1.0.1")
        self.assertEqual(code, 1)
        self.assertEqual(self.check["outcome"], "refused")
        self.assertEqual(
            self.check["lead"],
            "The commits since v1\\.0\\.0 call for a minor release, but v1\\.0\\.1 is a patch "
            "one\\.",
        )
        markdown = self.check["markdown"]
        self.assertTrue(
            markdown.startswith("#### ❌ Version check: refused\n\n- **Tag:** `v1.0.1`")
        )
        self.assertIn("- **Previous release:** `v1.0.0`\n", markdown)
        self.assertIn("- **Required step:** minor, from its 1 change since `v1.0.0`\n", markdown)
        self.assertIn("| feat\\(b\\): ✨ two | none | none | minor, by its title |", markdown)

    def test_a_tag_off_its_branch_or_lacking_a_hotfix_says_so_in_the_summary(self):
        self.commit("feat(a): ✨ one")
        self.tag("v0.1.0", "Development")
        self.run_main("v0.1.0")
        self.assertEqual(
            self.check["lead"],
            "v0\\.1\\.0 is not on Release, the branch a tag like it must sit on\\.",
        )
        self.assertIn(
            "- **Branch:** not on `Release`, where a release must sit", self.check["markdown"]
        )
        self.git("tag", "-d", "v0.1.0")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v0.1.0", "Release")
        self.commit("fix(a): 🐛 urgent", branch="Release")
        self.commit("feat(a): ✨ two")
        self.promote("Development", "Preview")
        self.tag("v0.2.0-rc.1", "Preview")
        code, _, _ = self.run_main("v0.2.0-rc.1")
        self.assertEqual(code, 1)
        self.assertIn("- **Tag:** `v0.2.0-rc.1`, a release candidate, at ", self.check["markdown"])
        self.assertIn(
            "- **Hotfixes:** it lacks 1 commit on `Release`, such as fix\\(a\\): 🐛 urgent",
            self.check["markdown"],
        )

    def test_a_pull_request_whose_base_moved_says_its_note_no_longer_applies(self):
        self.commit("feat(a): ✨ one")
        self.git("branch", "fix/a", "Development")
        self.pull(3, "fix/a", "Release", title="fix(a): 🐛 a")
        _, notes = self.run_preview(3)
        self.assertIn("### 🏷️ Next version: `v0.1.0`", notes[3])
        # Moved to Development, it is a topic pull request.
        self.pulls_open[3]["base"]["ref"] = "Development"
        log, notes = self.run_preview(3)
        self.assertEqual(
            notes[3],
            f"{rv.MARKER}\n### ➖ No version note\n\nThis pull request no longer leads to a "
            "release: it merges `fix/a` into `Development`, which is no promotion or hotfix. The "
            "version this note gave before no longer applies.\n",
        )
        self.assertIn("#3: its note no longer applies, and is updated.\n", log)
        self.assertTrue(self.summary.startswith("### ➖ Release preview: no note for #3\n"))
        self.assertIn("\n- **Earlier note:** updated to say it no longer applies\n", self.summary)
        # One that never had a note gets none, and a closed one keeps its note.
        self.git("branch", "feat/b", "Development")
        self.pull(4, "feat/b", "Development", title="feat(b): ✨ b")
        self.assertEqual(self.run_preview(4)[1], {})
        self.pull(5, "Development", "Preview")
        self.run_preview(5)
        self.pulls_open[5]["state"] = "closed"
        self.assertEqual(self.run_preview(5)[1], {})

    def test_a_head_the_checkout_lacks_is_fetched_with_gh_s_credentials(self):
        # The checkout keeps no credentials, which a private repository needs for the fetch.
        self.commit("feat(a): ✨ one")
        self.pull(2, "Development", "Preview")
        self.pulls_open[2]["head"]["sha"] = "d" * 64
        calls, real = [], subprocess.run

        def recorded(args, *more, **options):
            calls.append(args)
            if args[1] == "cat-file":
                options.setdefault("stderr", subprocess.DEVNULL)  # The head is meant to be missing.
            return real(args, *more, **options)

        with mock.patch.object(rv.subprocess, "run", side_effect=recorded):
            log, notes = self.run_preview(2)
        helper = "credential.helper=!gh auth git-credential"
        fetch = ["git", "-c", "credential.helper=", "-c", helper, "fetch", "--quiet", "origin"]
        self.assertEqual([c for c in calls if "fetch" in c], [[*fetch, "d" * 64]])
        self.assertIn("#2: its head could not be fetched.", log)
        self.assertEqual(notes, {})

    def test_with_no_release_branch_yet_a_candidate_lacks_no_hotfix(self):
        self.git("branch", "-D", "Release")
        self.commit("feat(a): ✨ one")
        self.pull(2, "Development", "Preview")
        self.assertEqual(self.proposed(2), "v0.1.0-rc.1")
        none = "- **Hotfixes:** none to hold, since `Release` does not exist yet\n"
        self.assertIn(none, self.summary)
        self.promote("Development", "Preview")
        self.tag("v0.1.0-rc.1", "Preview")
        code, log, _ = self.run_main("v0.1.0-rc.1")
        self.assertEqual(code, 0, log)
        self.assertIn(none, self.check["markdown"])

    def test_only_a_ref_git_cannot_find_counts_as_no_release_branch(self):
        history = rv.History("owner/repo", "Release")
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        cwd = os.getcwd()
        os.chdir(self.path)
        try:
            self.push()
            self.assertTrue(history.has_release_branch())
            self.git("update-ref", "-d", "refs/remotes/origin/Release")
            self.assertFalse(history.has_release_branch())
            # Outside a repository git exits 128, which says nothing of the branch: the run stops.
            os.chdir(outside.name)
            ceiling = {"GIT_CEILING_DIRECTORIES": str(Path(outside.name).parent)}
            with (
                mock.patch.dict(os.environ, ceiling),
                self.assertRaises(subprocess.CalledProcessError) as raised,
            ):
                history.has_release_branch()
        finally:
            os.chdir(cwd)
        self.assertEqual(raised.exception.returncode, 128)
        self.assertIn("not a git repository", rv.failure(raised.exception))

    def test_the_preview_summary_gives_the_version_and_the_changes_that_set_its_step(self):
        self.commit("feat(a): ✨ one")
        self.promote("Development", "Preview")
        self.promote("Preview", "Release")
        self.release("v0.1.0", "Release")
        self.commit("feat(a)!: ✨ two")
        sha = self.git("rev-parse", "HEAD").strip()
        self.pulls[sha] = [
            {"number": 7, "merge_commit_sha": sha, "labels": [{"name": "semver: major"}]}
        ]
        self.commit("fix(a): 🐛 three")
        self.pull(2, "Development", "Preview")
        self.run_preview(2)
        self.assertEqual(
            self.summary,
            "### ✅ Release preview: `v0.2.0-rc.1` for #2\n\n"
            "Worked out the version [#2](https://github.com/owner/repo/pull/2) leads to once it "
            "merges, with the release workflow's own checks, and put it in a note on the pull "
            "request.\n\n"
            "- **Pull request:** [#2](https://github.com/owner/repo/pull/2)\n"
            "- **Leads to:** a release candidate, since it promotes `Development` into `Preview`\n"
            "- **Proposes:** `v0.2.0-rc.1`\n"
            "- **Base release:** `v0.1.0`\n"
            "- **Required step:** minor (before 1.0.0, a breaking change counts as a minor and a "
            "feature as a patch), from 2 changes since `v0.1.0`\n"
            "- **Note:** added\n\n"
            "Changes that set the step (1):\n\n"
            "| Change | Pull request | Counts as |\n"
            "| --- | --- | --- |\n"
            "| feat\\(a\\)\\!: ✨ two | [#7](https://github.com/owner/repo/pull/7) | major, by its "
            "label |\n",
        )
        self.run_preview()
        self.assertTrue(self.summary.startswith("### ✅ Release preview: 1 version note\n"))
        self.assertIn(
            "#### ✅ [#2](https://github.com/owner/repo/pull/2): `v0.2.0-rc.1`", self.summary
        )


class PreviewSettings(unittest.TestCase):
    def run_preview(self, **env):
        base = {"MODE": "preview", "REPOSITORY": "owner/repo", "NUMBER": "1"}
        stdout = io.StringIO()
        calls = []

        def api(path):
            calls.append(path)
            if path == "repos/owner/repo":
                return {"default_branch": "Main"}
            return {"number": 1, "state": "open", "head": {"ref": "Main", "repo": None}}

        with (
            mock.patch.dict(os.environ, {**base, **env}, clear=True),
            mock.patch.object(rv, "api", side_effect=api),
            contextlib.redirect_stdout(stdout),
        ):
            rv.preview()
        return stdout.getvalue(), calls

    def test_an_empty_pre_release_or_release_branch_turns_the_note_off(self):
        for env in (
            {"PRERELEASE_BRANCH": "", "RELEASE_BRANCH": "Release"},
            {"PRERELEASE_BRANCH": "Preview", "RELEASE_BRANCH": ""},
        ):
            with self.subTest(env=env):
                log, calls = self.run_preview(DEVELOPMENT_BRANCH="Development", **env)
                self.assertIn("no pull request gets a version note", log)
                self.assertEqual(calls, [])

    def test_an_empty_development_branch_is_the_repository_s_default_branch(self):
        log, calls = self.run_preview(
            DEVELOPMENT_BRANCH="", PRERELEASE_BRANCH="Preview", RELEASE_BRANCH="Release"
        )
        self.assertEqual(calls, ["repos/owner/repo", "repos/owner/repo/pulls/1"])
        self.assertIn("#1 is no open promotion or hotfix", log)


class KindOf(unittest.TestCase):
    def pull(self, head, base, repo="owner/repo"):
        return {
            "head": {"ref": head, "repo": None if repo is None else {"full_name": repo}},
            "base": {"ref": base},
        }

    def test_promotions_and_hotfixes_get_a_note_and_nothing_else_does(self):
        cases = [
            (("Development", "Preview"), "candidate"),
            (("Preview", "Release"), "release"),
            (("hotfix/urgent", "Release"), "hotfix"),
            (("Development", "Release"), None),
            (("feat/x", "Development"), None),
            (("feat/x", "Preview"), None),
            (("Experimental", "Development"), None),
        ]
        for (head, base), kind in cases:
            with self.subTest(head=head, base=base):
                self.assertEqual(rv.kind_of(self.pull(head, base), "owner/repo", BRANCHES), kind)

    def test_on_one_branch_a_topic_pull_request_is_no_hotfix(self):
        branches = {"development": "main", "prerelease": "main", "release": "main"}
        self.assertIsNone(rv.kind_of(self.pull("feat/x", "main"), "owner/repo", branches))

    def test_a_pull_request_from_a_fork_or_a_deleted_fork_gets_none(self):
        for repo in ("someone/repo", None):
            with self.subTest(repo=repo):
                pull = self.pull("Preview", "Release", repo=repo)
                self.assertIsNone(rv.kind_of(pull, "owner/repo", BRANCHES))


def fixture_git(path, *args):
    """git in a fixture repository, with an identity and no global settings."""
    env = {
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "PATH": os.environ["PATH"],
        "HOME": str(path),
    }
    return subprocess.run(
        ["git", *args], cwd=path, env=env, check=True, capture_output=True, text=True
    ).stdout


def listed_release(number, url, tag, draft=True, body=None):
    """A release named for its tag, as GET repos/{owner}/{repo}/releases lists it."""
    found = {"id": number, "tag_name": tag, "name": tag, "draft": draft, "body": body}
    return {**found, "html_url": url}


# The warning the draft step gives a repository with no .github/release.yml, whole, as the log and
# the summary show it. test_release_summary.py checks it too.
UNGROUPED = (
    "The notes are not sorted into groups and list the promotions too, since this repository has "
    "no .github/release.yml. Copy the one beside this workflow to sort them by label."
)


@needs_yq
class DraftNotes(unittest.TestCase):
    """GitHub sorts the draft's notes by the repository's own .github/release.yml, which no
    repository takes from the account's .github repository: the step says so where there is
    none."""

    URL = "https://github.com/owner/repo/releases/tag/v1.0.0"
    DRAFTED = (
        "### ✅ Release: drafted `v1.0.0`\n\n`v1.0.0` passed its check.\n\n"
        "#### ✅ GitHub release: drafted\n\n"
        f"- **Release:** [`v1.0.0`]({URL}), a draft for a person to read and publish\n"
        "- **Notes:** generated with no start tag, since the version check named no previous "
        "release, so GitHub chose where they start\n"
    )

    def setUp(self):
        self.script, _ = step("release.yml", "release", "Draft the release")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = folder.name
        self.git("init", "-q", "--object-format=sha256", "-b", "Release")
        self.git("commit", "-q", "--allow-empty", "-m", "chore: 🎉 start")
        self.git("update-ref", "refs/remotes/origin/Development", "HEAD")
        # Where the step records what it did, for the summary step that writes the job's summary.
        runner = tempfile.TemporaryDirectory()
        self.addCleanup(runner.cleanup)
        self.runner = runner.name

    def git(self, *args):
        return fixture_git(self.path, *args)

    def summarize(self):
        """The job's summary, as the summary step writes it from what the draft step recorded."""
        script, _ = step("release.yml", "release", "Summarize")
        passed = dict.fromkeys(("CHECKOUT", "SOURCE", "SCRIPT", "VERIFY", "PUBLISH"), "success")
        env = {"EVENT": "push", "REPOSITORY": "owner/repo", "TAG": "v1.0.0", "PREVIOUS": ""}
        env["NOTES_START"] = ""
        return run(script, {**env, **passed, "RUNNER_TEMP": self.runner}).summary

    def add(self, name):
        Path(self.path, ".github").mkdir(exist_ok=True)
        Path(self.path, ".github", name).write_text("changelog: {}\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", f"ci: 👷 add {name}")

    def draft(self, existing=()):
        """The step for tag v1.0.0, with the releases list holding EXISTING."""
        routes = [
            route(r"/releases\?per_page=100", list(existing)),
            route(r"/releases/generate-notes$", {"name": "v1.0.0", "body": "notes"}, method="POST"),
            route(r"/releases/\d+$", {"tag_name": "v1.0.0"}, method="PATCH"),
            route(r"^$", self.URL + "\n"),  # gh release create names no API path
        ]
        env = {
            "GH_TOKEN": "x",
            "REPOSITORY": "owner/repo",
            "TAG": "v1.0.0",
            "NOTES_START": "",
            "DRAFT": "true",
            "DEFAULT_BRANCH": "Development",
            "RUNNER_TEMP": self.runner,
        }
        return run(self.script, env, routes, cwd=self.path)

    def test_a_repository_without_a_release_config_is_told_its_notes_are_not_grouped(self):
        self.git("tag", "v1.0.0")
        result = self.draft()
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(f"::warning title=Release::{UNGROUPED}", result.log)
        self.assertIn(
            f"[`v1.0.0`]({self.URL}), a draft for a person to read and publish\n"
            "- **Notes:** generated with no start tag, since the version check named no previous "
            f"release, so GitHub chose where they start\n- **Groups:** none. {UNGROUPED}",
            self.summarize(),
        )

    def test_filling_in_a_draft_s_notes_warns_too(self):
        self.git("tag", "v1.0.0")
        draft = "https://github.com/owner/repo/releases/tag/untagged-1"
        result = self.draft(existing=[listed_release(7, draft, "v1.0.0")])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(f"::warning title=Release::{UNGROUPED}", result.log)
        self.assertIn(
            f"[`v1.0.0`]({draft}), a draft the caller's build made, which had no notes\n"
            "- **Notes:** generated with no start tag, since the version check named no previous "
            f"release, so GitHub chose where they start\n- **Groups:** none. {UNGROUPED}",
            self.summarize(),
        )

    def test_a_release_config_on_the_tag_or_the_default_branch_is_enough(self):
        self.add("release.yml")
        self.git("tag", "v1.0.0")
        result = self.draft()
        self.assertEqual((result.code, self.summarize()), (0, self.DRAFTED))
        self.assertNotIn("::warning", result.log)
        # Only the default branch holds one, and as release.yaml.
        self.git("tag", "-d", "v1.0.0")
        self.git("rm", "-q", ".github/release.yml")
        self.git("commit", "-q", "-m", "ci: 👷 drop it")
        self.git("tag", "v1.0.0")
        self.add("release.yaml")
        self.git("update-ref", "refs/remotes/origin/Development", "HEAD")
        result = self.draft()
        self.assertEqual((result.code, self.summarize()), (0, self.DRAFTED))
        self.assertNotIn("::warning", result.log)


class PostNote(unittest.TestCase):
    def post(self, comments, body="new", fail=False):
        calls = []

        def api_write(method, path, fields):
            if fail:
                raise subprocess.CalledProcessError(
                    1, "gh", stderr="HTTP 403: Resource not accessible"
                )
            calls.append((method, path, fields))

        stdout = io.StringIO()
        with (
            mock.patch.object(rv, "api", return_value=comments),
            mock.patch.object(rv, "api_write", side_effect=api_write),
            contextlib.redirect_stdout(stdout),
        ):
            outcome = rv.post_note("owner/repo", 3, body)
        return outcome, calls, stdout.getvalue()

    def comment(self, id, body, login=rv.BOT):
        kind = "Bot" if login.endswith("[bot]") else "User"
        return {"id": id, "body": body, "user": {"login": login, "type": kind}}

    def test_the_first_note_is_added(self):
        outcome, calls, _ = self.post([self.comment(1, "looks good", "ada")])
        self.assertEqual(outcome, "added")
        self.assertEqual(calls, [("POST", "repos/owner/repo/issues/3/comments", {"body": "new"})])

    def test_a_later_note_updates_the_bot_s_comment_and_no_one_else_s(self):
        comments = [
            self.comment(1, f"quoting {rv.MARKER}", "ada"),
            self.comment(2, f"{rv.MARKER}\nold"),
        ]
        outcome, calls, _ = self.post(comments)
        self.assertEqual(outcome, "updated")
        self.assertEqual(calls, [("PATCH", "repos/owner/repo/issues/comments/2", {"body": "new"})])

    def test_another_app_s_comment_with_the_marker_is_not_the_note(self):
        # The job's token writes as github-actions[bot]; another app's comment is not its own.
        other = self.comment(1, f"{rv.MARKER}\nquoted", "some-app[bot]")
        outcome, calls, _ = self.post([other])
        self.assertEqual(outcome, "added")
        self.assertEqual(calls, [("POST", "repos/owner/repo/issues/3/comments", {"body": "new"})])
        outcome, calls, _ = self.post([other, self.comment(2, f"{rv.MARKER}\nold")])
        self.assertEqual(outcome, "updated")
        self.assertEqual(calls, [("PATCH", "repos/owner/repo/issues/comments/2", {"body": "new"})])

    def test_a_note_that_no_longer_applies_is_updated_but_never_added(self):
        with (
            mock.patch.object(rv, "api", return_value=[self.comment(1, "looks good", "ada")]),
            mock.patch.object(rv, "api_write") as write,
        ):
            self.assertIsNone(rv.post_note("owner/repo", 3, "gone", add=False))
        write.assert_not_called()
        comments = [self.comment(2, f"{rv.MARKER}\nold")]
        with (
            mock.patch.object(rv, "api", return_value=comments),
            mock.patch.object(rv, "api_write") as write,
        ):
            self.assertEqual(rv.post_note("owner/repo", 3, "gone", add=False), "updated")
        write.assert_called_once_with(
            "PATCH", "repos/owner/repo/issues/comments/2", {"body": "gone"}
        )

    def test_an_unchanged_note_is_left_alone(self):
        outcome, calls, _ = self.post([self.comment(2, f"{rv.MARKER}\nsame")], f"{rv.MARKER}\nsame")
        self.assertEqual((outcome, calls), ("already up to date", []))

    def test_a_token_that_cannot_comment_leaves_a_notice_instead_of_failing(self):
        outcome, calls, log = self.post([], fail=True)
        self.assertEqual(outcome, "not written, since the token cannot comment")
        self.assertIn("::notice title=Release preview::#3: HTTP 403: Resource not accessible", log)

    def test_the_note_s_comment_is_kept_so_the_summary_can_link_it(self):
        def api_write(method, path, fields):
            return {"id": 55} if method == "POST" else {}

        for comments, noted in (
            ([], {"id": 55}),
            ([self.comment(2, f"{rv.MARKER}\nold")], {"id": 2}),
        ):
            with (
                self.subTest(comments=comments),
                mock.patch.object(rv, "api", return_value=comments),
                mock.patch.object(rv, "api_write", side_effect=api_write),
            ):
                rv.post_note("owner/repo", 3, "new")
                self.assertEqual(rv.NOTED[3], noted)
        self.post([self.comment(2, f"{rv.MARKER}\nold")], fail=True)
        self.assertEqual(rv.NOTED[3], {"id": 2, "error": "HTTP 403: Resource not accessible"})

    def test_any_other_failed_write_keeps_its_error_for_the_summary(self):
        def api_write(method, path, fields):
            raise subprocess.CalledProcessError(1, "gh", stderr="gh: Server Error (HTTP 502)")

        with (
            mock.patch.object(rv, "api", return_value=[]),
            mock.patch.object(rv, "api_write", side_effect=api_write),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            outcome = rv.post_note("owner/repo", 3, "new")
        self.assertEqual(outcome, "not written, since the write failed")
        self.assertEqual(rv.NOTED[3], {"error": "gh: Server Error (HTTP 502)"})

    def test_a_write_returns_github_s_answer(self):
        for out, answer in (('{"id": 55}', {"id": 55}), ("", {})):
            done = subprocess.CompletedProcess([], 0, stdout=out)
            with self.subTest(out=out), mock.patch.object(rv.subprocess, "run", return_value=done):
                self.assertEqual(
                    rv.api_write("POST", "repos/owner/repo/issues/3/comments", {}), answer
                )


# HOSTILE as code: a code span renders no link, tag or mention.
SHOWN = "`` x](https://evil.example)|<img src=x>@someone` ``"


class CheckSummary(unittest.TestCase):
    """What check_tag() leaves for the release job's summary step when it refuses a tag before
    reading the history, or cannot finish."""

    def check(self, api, tag="v1.0.0"):
        """check_tag() for tag with signed tags required. Returns how it ended (an exit code or
        the error it raised) and what it left for the summary."""
        runner = tempfile.TemporaryDirectory()
        self.addCleanup(runner.cleanup)
        env = {
            "TAG": tag,
            "REPOSITORY": "owner/repo",
            "RELEASE_BRANCH": "Release",
            "PRERELEASE_BRANCH": "Preview",
            "REQUIRE_SIGNED": "true",
            "ALLOW_PRERELEASE": "true",
            "GITHUB_OUTPUT": str(Path(runner.name, "outputs")),
            "GITHUB_SERVER_URL": "https://github.com",
            "RUNNER_TEMP": runner.name,
        }
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(rv, "api", side_effect=api),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            try:
                rv.check_tag()
                ended = 0
            except SystemExit as exit:
                ended = exit.code
            except subprocess.CalledProcessError as error:
                ended = error
        return ended, json.loads(Path(runner.name, "release-check.json").read_text())

    def test_a_lightweight_tag_is_refused_as_unsigned(self):
        ended, check = self.check(lambda path: {"object": {"type": "commit", "sha": "a" * 40}})
        self.assertEqual(ended, 1)
        self.assertEqual(check["outcome"], "refused")
        self.assertEqual(
            check["lead"],
            "v1\\.0\\.0 is a lightweight tag\\. Release tags are annotated and signed: git tag "
            "\\-s\\.",
        )
        self.assertEqual(
            check["markdown"],
            "#### ❌ Version check: refused\n\n- **Tag:** `v1.0.0`, a release\n"
            "- **Signed:** no: it is a lightweight tag",
        )

    def test_a_tag_github_does_not_verify_is_refused(self):
        def api(path):
            if "/git/ref/" in path:
                return {"object": {"type": "tag", "sha": "b" * 40}}
            return {"verification": {"verified": False, "reason": "unsigned"}}

        ended, check = self.check(api)
        self.assertEqual(ended, 1)
        self.assertIn(
            "- **Signed:** no: GitHub does not show it as Verified (`unsigned`)", check["markdown"]
        )

    def test_a_failed_call_leaves_could_not_finish(self):
        def api(path):
            raise subprocess.CalledProcessError(
                1,
                ["gh", "api", "--paginate", "--slurp", path],
                stderr="gh: Server Error (HTTP 502)",
            )

        ended, check = self.check(api)
        self.assertIsInstance(ended, subprocess.CalledProcessError)
        self.assertEqual(check["outcome"], "failed")
        self.assertEqual(
            check["lead"],
            "The command `gh api --paginate --slurp repos/owner/repo/git/ref/tags/v1.0.0` failed: "
            "`gh: Server Error (HTTP 502)`",
        )
        self.assertEqual(
            check["markdown"],
            "#### ❌ Version check: could not finish\n\n- **Tag:** `v1.0.0`, a release",
        )

    def test_a_hostile_tag_name_is_escaped(self):
        ended, check = self.check(lambda path: {}, tag=HOSTILE)
        self.assertEqual(ended, 1)
        self.assertTrue(check["lead"].startswith("x\\]\\(https\\://evil\\.example\\)\\|\\<img"))
        self.assertNotIn("evil.example", check["lead"])
        self.assertEqual(check["markdown"], f"#### ❌ Version check: refused\n\n- **Tag:** {SHOWN}")


def entry(number, proposal=None, kind="candidate", head="Development", base="Preview", **fields):
    """One promotion or hotfix pull request as preview() leaves it for the summary: its proposal
    and, by default, a note added."""
    pull = {
        "number": number,
        "state": "open",
        "title": "chore(release): 🔖 promote",
        "body": "",
        "labels": [],
        "head": {"ref": head, "sha": "c" * 64, "repo": {"full_name": "owner/repo"}},
        "base": {"ref": base},
    }
    found = {"pull": pull, "kind": kind}
    if proposal is not None:
        found.update(proposal=proposal, outcome="added", noted={})
    return {**found, **fields}


FEATURE = [
    rv.Change("feat(x): ✨ a", ("semver: minor",), 5),
    rv.Change("fix(x): 🐛 b", ("semver: patch",), 6),
]


class PreviewSummary(unittest.TestCase):
    """The run summary preview() writes: each promotion and hotfix pull request's version or why
    it has none, the release and changes behind it, and what became of its note."""

    def summary(self, notes=(), others=(), number="4", error=None, branches=BRANCHES, retired=()):
        """The summary as preview() writes it."""
        report = {"repo": "owner/repo", "branches": branches, "notes": notes, "others": others}
        report["retired"] = retired
        env = {"NUMBER": number, "GITHUB_SERVER_URL": "https://github.com"}
        with mock.patch.dict(os.environ, env):
            return "\n".join(rv.preview_summary(report, error)) + "\n"

    def test_a_proposed_version_links_its_note_and_the_changes_that_set_its_step(self):
        proposal = propose("candidate", ["v1.0.0"], changes=FEATURE)
        note = entry(4, proposal, outcome="updated", noted={"id": 99})
        self.assertEqual(
            self.summary([note]),
            "### ✅ Release preview: `v1.1.0-rc.1` for #4\n\n"
            "Worked out the version [#4](https://github.com/owner/repo/pull/4) leads to once it "
            "merges, with the release workflow's own checks, and put it in a note on the pull "
            "request.\n\n"
            "- **Pull request:** [#4](https://github.com/owner/repo/pull/4)\n"
            "- **Leads to:** a release candidate, since it promotes `Development` into `Preview`\n"
            "- **Proposes:** `v1.1.0-rc.1`\n"
            "- **Base release:** `v1.0.0`\n"
            "- **Required step:** minor, from 2 changes since `v1.0.0`\n"
            "- **Note:** [updated](https://github.com/owner/repo/pull/4#issuecomment-99)\n\n"
            "Changes that set the step (1):\n\n"
            "| Change | Pull request | Counts as |\n| --- | --- | --- |\n"
            "| feat\\(x\\): ✨ a | [#5](https://github.com/owner/repo/pull/5) | "
            "minor, by its label |\n",
        )

    def test_a_hold_a_problem_and_nothing_to_release_each_say_why(self):
        cases = [
            (
                entry(4, propose("candidate", ["v1.0.0"], missing_hotfixes=["fix(a): 🐛 urgent"])),
                "### ⚠️ Release preview: on hold for #4\n",
                "- **Proposes:** nothing yet, on hold: `Release` has 1 commit this pull request "
                "lacks, such as fix\\(a\\): 🐛 urgent. Merge `Release` back into `Development` "
                "first, with a merge commit\n",
            ),
            (
                entry(
                    4, propose("hotfix", ["v1.0.0"], changes=FEATURE), "hotfix", "fix/x", "Release"
                ),
                "### ⚠️ Release preview: no version yet for #4\n",
                "- **Leads to:** a patch release, since it is a hotfix from `fix/x` into "
                "`Release`\n"
                "- **Proposes:** nothing yet: A hotfix is a patch release, but this change calls "
                "for a minor one\\. Make it on the development branch, and release it with the "
                "next promotion\\.\n",
            ),
            (
                entry(4, propose("candidate", ["v1.0.0"], changes=[rv.Change("docs: 📚 a")])),
                "### ✅ Release preview: nothing to release for #4\n",
                "- **Proposes:** nothing: no change in it changes what ships\n"
                "- **Base release:** `v1.0.0`\n"
                "- **Required step:** none, from 1 change since `v1.0.0`\n",
            ),
            (
                entry(4, propose("candidate")),
                "### ✅ Release preview: `v0.1.0-rc.1` for #4\n",
                "- **Base release:** none yet: no version is tagged, candidates aside\n"
                "- **Note:** added\n",
            ),
        ]
        for note, heading, facts in cases:
            with self.subTest(heading=heading):
                summary = self.summary([note])
                self.assertTrue(summary.startswith(heading), summary)
                self.assertIn(facts, summary)
        self.assertNotIn("Changes that set the step", self.summary([cases[2][0]]))

    def test_a_note_the_run_could_not_write_says_why(self):
        # A token that may not comment, and any other failure, as post_note() tells them apart.
        for why, error, noted in (
            ("the token cannot comment", "HTTP 403: Resource not accessible by integration", 99),
            ("the write failed", "gh: Server Error (HTTP 502)", None),
        ):
            with self.subTest(why=why):
                note = entry(
                    4,
                    propose("candidate", ["v1.0.0"]),
                    outcome=f"not written, since {why}",
                    noted={"id": noted, "error": error},
                )
                summary = self.summary([note])
                self.assertTrue(summary.startswith("### ⚠️ Release preview: `v1.0.1-rc.1` for #4\n"))
                stays = (
                    "; the [note there](https://github.com/owner/repo/pull/4#issuecomment-99) "
                    "stays as it was"
                    if noted
                    else ""
                )
                self.assertIn(f"- **Note:** not written, since {why}: `{error}`{stays}\n", summary)

    def test_a_first_release_above_a_released_candidate_says_so(self):
        above = (
            "- **Base release:** none yet: no version is tagged, candidates aside, and the first "
            "release rises above `v1.0.0-rc.1`, a candidate already released\n"
        )
        release = entry(4, propose("release", ["v1.0.0-rc.1"]), "release", "Preview", "Release")
        summary = self.summary([release])
        self.assertTrue(summary.startswith("### ✅ Release preview: `v1.0.0` for #4\n"), summary)
        self.assertIn(above, summary)
        candidate = self.summary([entry(4, propose("candidate", ["v1.0.0-rc.1"]))])
        self.assertTrue(candidate.startswith("### ✅ Release preview: `v1.0.0-rc.2` for #4\n"))
        self.assertIn(above, candidate)
        # A released 0.1.0 candidate lifts nothing: 0.1.0 is the first release anyway.
        first = self.summary([entry(4, propose("release", ["v0.1.0-rc.1"]), "release")])
        self.assertIn(
            "- **Base release:** none yet: no version is tagged, candidates aside\n", first
        )

    def test_a_version_past_a_tag_with_no_published_release_is_no_first_release(self):
        summary = self.summary([entry(4, propose("candidate", ["v0.1.0"], []))])
        self.assertIn(
            "- **Base release:** none published: the next version steps past `v0.1.0`, which has "
            "no published release\n",
            summary,
        )
        self.assertNotIn("no version is tagged", summary)
        summary = self.summary([entry(4, propose("candidate", ["v1.0.0-rc.1"], []))])
        self.assertIn(
            "- **Base release:** none published: the first version waits on `v1.0.0-rc.1`, which "
            "has no published release\n",
            summary,
        )
        self.assertNotIn("no version is tagged", summary)

    def test_a_head_that_could_not_be_fetched_gets_no_note(self):
        summary = self.summary([entry(4, unfetched=True)])
        self.assertTrue(summary.startswith("### ⚠️ Release preview: head not fetched for #4\n"))
        self.assertIn(
            "- **Proposes:** nothing: its head `cccccccccccc` could not be fetched, so it got no "
            "note\n",
            summary,
        )

    def test_a_pull_request_that_gets_no_note_says_why(self):
        def other(head, base, repo="owner/repo", state="open"):
            return {
                "number": 4,
                "state": state,
                "head": {"ref": head, "repo": {"full_name": repo}},
                "base": {"ref": base},
            }

        lead = "[#4](https://github.com/owner/repo/pull/4) gets no version note:"
        for pull, why in (
            (
                other("Preview", "Release", "someone/repo"),
                "it comes from a fork, so it is a topic pull request",
            ),
            (other("Development", "Preview", state="closed"), "it is not open"),
            (
                other("feat/x", "Preview"),
                "it merges `feat/x` into `Preview`, which is no promotion or hotfix",
            ),
        ):
            with self.subTest(why=why):
                self.assertEqual(
                    self.summary(others=[pull]),
                    f"### ➖ Release preview: no note for #4\n\n{lead} {why}.\n",
                )

    def test_an_earlier_note_that_no_longer_applies_says_what_became_of_it(self):
        pull = {
            "number": 4,
            "state": "open",
            "head": {"ref": "fix/a", "repo": {"full_name": "owner/repo"}},
            "base": {"ref": "Development"},
        }
        link = "[#4](https://github.com/owner/repo/pull/4)"
        url = "https://github.com/owner/repo/pull/4#issuecomment-99"
        updated = {"pull": pull, "outcome": "updated", "noted": {"id": 99}}
        self.assertEqual(
            self.summary(others=[pull], retired=[updated]),
            f"### ➖ Release preview: no note for #4\n\n{link} gets no version note: it merges "
            "`fix/a` into `Development`, which is no promotion or hotfix.\n\n"
            f"- **Earlier note:** [updated]({url}) to say it no longer applies\n",
        )
        same = {**updated, "outcome": "already up to date"}
        self.assertIn(
            f"- **Earlier note:** [up to date]({url}): it says it no longer applies\n",
            self.summary(others=[pull], retired=[same]),
        )
        # One that could not be changed is one to look at, whichever heading the run takes.
        failed = {
            "pull": pull,
            "outcome": "not written, since the write failed",
            "noted": {"id": 99, "error": "gh: HTTP 502"},
        }
        summary = self.summary(others=[pull], retired=[failed])
        self.assertTrue(summary.startswith("### ⚠️ Release preview: no note for #4\n"), summary)
        self.assertIn(
            "- **Earlier note:** not written, since the write failed: `gh: HTTP 502`; the "
            f"[note there]({url}) stays as it was\n",
            summary,
        )
        scheduled = self.summary(others=[pull], retired=[failed], number="")
        self.assertTrue(scheduled.startswith("### ⚠️ Release preview: no open promotion"))
        notes = [entry(5, propose("candidate", ["v1.0.0"]))]
        scheduled = self.summary(notes, [pull], number="", retired=[failed])
        self.assertTrue(scheduled.startswith("### ⚠️ Release preview: 1 version note\n"))
        # On a schedule, the fact names the pull request it is on.
        self.assertIn(
            f"- **No note:** {link}, since none is an open promotion or hotfix\n"
            f"- **Earlier note on {link}:** not written, since the write failed",
            scheduled,
        )

    def test_notes_turned_off_or_nothing_open_need_nothing(self):
        off = {**BRANCHES, "prerelease": ""}
        self.assertEqual(
            self.summary(branches=off),
            "### ➖ Release preview: version notes off\n\n"
            "No pre-release or release branch is set, so no pull request gets a version note.\n",
        )
        self.assertEqual(
            self.summary(number=""),
            "### ➖ Release preview: no open promotion or hotfix\n\nNo open pull request into "
            "`Preview` or `Release` is a promotion or a hotfix, so none gets a version note.\n",
        )

    def test_a_schedule_gives_each_note_a_section_up_to_fifty(self):
        hold = propose("candidate", ["v1.0.0"], missing_hotfixes=["fix(a): 🐛 urgent"])
        notes = [entry(1, hold)] + [
            entry(n, propose("candidate", ["v1.0.0"])) for n in range(2, 53)
        ]
        other = {"number": 99, "head": {"ref": "feat/x"}, "base": {"ref": "Preview"}}
        summary = self.summary(notes, [other], number="")
        self.assertTrue(
            summary.startswith(
                "### ⚠️ Release preview: 52 version notes, 1 to look at\n\nWorked out the version "
                "each open promotion and hotfix leads to once it merges, with the release "
                "workflow's own checks, and brought its note up to date.\n\n"
                "- **No note:** [#99](https://github.com/owner/repo/pull/99), since none is an "
                "open promotion or hotfix\n"
            )
        )
        self.assertIn("#### ⚠️ [#1](https://github.com/owner/repo/pull/1): on hold\n", summary)
        self.assertIn(
            "#### ✅ [#2](https://github.com/owner/repo/pull/2): `v1.0.1-rc.1`\n", summary
        )
        self.assertEqual(summary.count("\n#### "), 50)
        self.assertTrue(summary.endswith("\n\n…and 2 more, listed in the log.\n"))

    def test_a_run_that_stops_says_so_with_the_notes_so_far(self):
        error = subprocess.CalledProcessError(
            1,
            ["gh", "api", "--paginate", "--slurp", "repos/owner/repo/pulls/5"],
            stderr="gh: HTTP 502",
        )
        notes = [entry(4, propose("candidate", ["v1.0.0"])), entry(5)]
        summary = self.summary(notes, number="", error=error)
        self.assertTrue(
            summary.startswith(
                "### ❌ Release preview: could not finish\n\nThe command "
                "`gh api --paginate --slurp repos/owner/repo/pulls/5` failed: `gh: HTTP 502`\n"
            )
        )
        self.assertIn("#### ✅ [#4](https://github.com/owner/repo/pull/4): `v1.0.1-rc.1`", summary)
        self.assertIn("#### ⚠️ [#5](https://github.com/owner/repo/pull/5): not worked out", summary)
        self.assertIn("- **Proposes:** nothing: the run stopped before it was worked out", summary)

    def test_hostile_branches_and_subjects_are_escaped(self):
        changes = [rv.Change(f"feat(x): ✨ {HOSTILE}", (), 5)]
        note = entry(4, propose("candidate", ["v1.0.0"], changes=changes), head=HOSTILE)
        summary = self.summary([note])
        self.assertIn(f"since it promotes {SHOWN} into `Preview`", summary)
        self.assertIn(
            "| feat\\(x\\): ✨ x\\]\\(https\\://evil\\.example\\)\\|\\<img src=x\\>\\@someone\\` |",
            summary,
        )
        self.assertEqual(summary.count("evil.example"), summary.count(SHOWN))

    def test_preview_writes_the_summary_on_every_outcome(self):
        def preview(api, **env):
            runner = tempfile.TemporaryDirectory()
            self.addCleanup(runner.cleanup)
            summary = Path(runner.name, "summary.md")
            base = {
                "MODE": "preview",
                "REPOSITORY": "owner/repo",
                "NUMBER": "1",
                "DEVELOPMENT_BRANCH": "Development",
                "PRERELEASE_BRANCH": "Preview",
                "RELEASE_BRANCH": "Release",
                "GITHUB_STEP_SUMMARY": str(summary),
            }
            with (
                mock.patch.dict(os.environ, {**base, **env}, clear=True),
                mock.patch.object(rv, "api", side_effect=api),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                try:
                    rv.preview()
                except subprocess.CalledProcessError:
                    pass
            return summary.read_text()

        def failing(path):
            raise subprocess.CalledProcessError(
                1, ["gh", "api", "--paginate", "--slurp", path], stderr="gh: HTTP 502"
            )

        self.assertEqual(
            preview(failing),
            "### ❌ Release preview: could not finish\n\nThe command "
            "`gh api --paginate --slurp repos/owner/repo/pulls/1` failed: `gh: HTTP 502`\n",
        )
        self.assertTrue(
            preview(failing, RELEASE_BRANCH="").startswith(
                "### ➖ Release preview: version notes off\n"
            )
        )


@needs_yq
class NoteWriteFailure(unittest.TestCase):
    """The preview step when gh cannot write the note: only a 403 says the token cannot comment,
    and any other failure is shown as it is."""

    def setUp(self):
        self.script, _ = step(
            "pull-request-triage.yml", "release-preview", "Write the version note"
        )
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = folder.name
        self.git("init", "-q", "--object-format=sha256", "-b", "Development")
        self.git("commit", "-q", "--allow-empty", "-m", "chore: 🎉 start")
        self.git("branch", "Preview")
        self.git("branch", "Release")
        self.git("commit", "-q", "--allow-empty", "-m", "feat(a): ✨ one")
        for branch in ("Development", "Preview", "Release"):
            self.git("update-ref", f"refs/remotes/origin/{branch}", branch)
        # Where the job checks out the script beside the workflow.
        scripts = Path(self.path, ".release-workflow", ".github", "scripts")
        scripts.mkdir(parents=True)
        (scripts / "release-version.py").symlink_to(SCRIPT)

    def git(self, *args):
        return fixture_git(self.path, *args)

    def write_note(self, stderr):
        """The step for promotion #3, with gh failing to add its note with this error."""
        sha = self.git("rev-parse", "HEAD").strip()
        pull = {
            "number": 3,
            "state": "open",
            "title": "chore(release): 🔖 promote",
            "head": {"ref": "Development", "sha": sha, "repo": {"full_name": "owner/repo"}},
            "base": {"ref": "Preview"},
        }
        routes = [
            route(r"/pulls/3$", [pull]),
            route(r"/releases\?", [[]]),
            route(r"/issues/3/comments\?", [[]]),
            route(r"/issues/3/comments$", method="POST", status=1, stderr=stderr),
        ]
        env = {
            "MODE": "preview",
            "GH_TOKEN": "x",
            "REPOSITORY": "owner/repo",
            "NUMBER": "3",
            "DEVELOPMENT_BRANCH": "Development",
            "PRERELEASE_BRANCH": "Preview",
            "RELEASE_BRANCH": "Release",
        }
        result = run(self.script, env, routes, cwd=self.path)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(result.called("POST", "repos/owner/repo/issues/3/comments"), result.log)
        return result.log

    def test_a_403_says_the_token_cannot_comment(self):
        log = self.write_note("gh: Resource not accessible by integration (HTTP 403)\n")
        self.assertIn(
            "::notice title=Release preview::#3: gh: Resource not accessible by integration "
            "(HTTP 403)\n",
            log,
        )
        self.assertIn(
            "#3: v0.1.0-rc.1; the note is not written, since the token cannot comment.", log
        )

    def test_any_other_failure_is_shown_as_it_is(self):
        cases = {
            "a server error": "gh: Server Error (HTTP 502)\n",
            "a rate limit": "gh: API rate limit exceeded for installation ID 1. (HTTP 403)\n",
            "an error of two lines": "gh: Validation Failed (HTTP 422)\nbody is too long\n",
        }
        for case, stderr in cases.items():
            with self.subTest(case):
                log = self.write_note(stderr)
                # On one line, as a workflow command needs.
                shown = stderr.strip().replace("\n", "%0A")
                warning = "::warning title=Release preview::#3: the note could not be written: "
                self.assertIn(f"{warning}{shown}\n", log)
                self.assertIn(
                    "#3: v0.1.0-rc.1; the note is not written, since the write failed.", log
                )
                self.assertNotIn("cannot comment", log)


# What gh said when GitHub had no server free to answer.
OUTAGE = (
    "gh: No server is currently available to service your request. Sorry about that. Please "
    "try resubmitting your request and contact us if the problem persists. (HTTP 503)"
)

# A gh that fails its first FAILS calls with STDERR, then answers each with STDOUT, counting its
# calls in FAKE_DIR.
FAILS_THEN_ANSWERS = """
import os, sys

count = os.path.join(os.environ["FAKE_DIR"], "calls")
calls = int(open(count).read()) + 1 if os.path.exists(count) else 1
open(count, "w").write(str(calls))
if calls <= int(os.environ["FAILS"]):
    sys.stderr.write(os.environ["STDERR"])
    sys.exit(1)
sys.stdout.write(os.environ["STDOUT"])
"""


class Api(unittest.TestCase):
    """api() through gh: a 4xx fails at once, any other failure is tried again twice, and what gh
    said about a failure that lasts goes to the log."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        gh = self.folder / "gh"
        gh.write_text(f"#!{sys.executable}\n{FAILS_THEN_ANSWERS}", encoding="utf-8")
        gh.chmod(0o755)

    def call(self, fails, stderr):
        """api() on a gh that fails FAILS times with STDERR first. Returns its answer or error,
        the waits between tries, how many calls gh took and what went to the log."""
        env = {
            "PATH": f"{self.folder}{os.pathsep}{os.environ['PATH']}",
            "FAKE_DIR": str(self.folder),
            "FAILS": str(fails),
            "STDERR": stderr,
            # --slurp gives every page in a list, so one object comes as a list of one.
            "STDOUT": '[{"default_branch": "Development"}]',
        }
        log = io.StringIO()
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(rv.time, "sleep") as sleep,
            contextlib.redirect_stdout(log),
        ):
            try:
                found = rv.api("repos/owner/repo")
            except subprocess.CalledProcessError as error:
                found = error
        waits = [c.args[0] for c in sleep.call_args_list]
        calls = int((self.folder / "calls").read_text())
        return found, waits, calls, log.getvalue()

    def test_each_read_names_the_api_version(self):
        # gh sends a version of its own, and a later one drops merge_commit_sha.
        answer = subprocess.CompletedProcess([], 0, "[[]]", "")
        with mock.patch.object(rv.subprocess, "run", return_value=answer) as ran:
            self.assertEqual(rv.api("repos/owner/repo/releases"), [])
        command = ran.call_args.args[0]
        self.assertEqual(command[command.index("-H") + 1], "X-GitHub-Api-Version: 2022-11-28")

    def test_a_brief_outage_is_tried_again(self):
        # A 5xx with a JSON message, one with an error page, and a dropped connection.
        failures = [OUTAGE, "gh: HTTP 502", 'Get "https://api.github.com/repos/owner/repo": EOF']
        for stderr in failures:
            with self.subTest(stderr=stderr):
                (self.folder / "calls").unlink(missing_ok=True)
                found, waits, calls, log = self.call(1, stderr)
                self.assertEqual(found, {"default_branch": "Development"})
                self.assertEqual((waits, calls, log), ([10], 2, ""))

    def test_a_failure_that_lasts_ends_with_gh_s_message_in_the_log(self):
        # A 4xx would answer the same again, so it is not tried again.
        for stderr, waits in (("gh: Not Found (HTTP 404)", []), (OUTAGE, [10, 30])):
            with self.subTest(stderr=stderr):
                (self.folder / "calls").unlink(missing_ok=True)
                found, found_waits, calls, log = self.call(3, stderr)
                self.assertIsInstance(found, subprocess.CalledProcessError)
                self.assertEqual((found_waits, calls), (waits, len(waits) + 1))
                self.assertIn(f"gh api repos/owner/repo failed: {stderr}\n", log)

    def test_gh_s_message_cannot_run_a_workflow_command(self):
        forged = "gh: x\n::warning title=Forged::Injected\ny ##[warning]Forged (HTTP 404)"
        found, _, _, log = self.call(3, forged)
        self.assertIsInstance(found, subprocess.CalledProcessError)
        lines = log.splitlines()
        token = lines[0].removeprefix("::stop-commands::")
        self.assertRegex(token, r"^[0-9a-f]{32}$")
        self.assertEqual(lines[-1], f"::{token}::")
        self.assertEqual(
            lines[1:-1],
            [
                "gh api repos/owner/repo failed: gh: x",
                "::warning title=Forged::Injected",
                "y ##[warning]Forged (HTTP 404)",
            ],
        )


@needs_yq
class ShippedPaths(unittest.TestCase):
    def test_the_check_and_the_preview_pass_the_shipped_paths_input(self):
        for workflow, job, name in (
            ("release.yml", "release", "Verify the tag"),
            ("pull-request-triage.yml", "release-preview", "Write the version note"),
        ):
            with self.subTest(workflow=workflow):
                _, env = step(workflow, job, name)
                self.assertEqual(env["SHIPPED"], "${{ inputs.shipped-paths }}")


def inputs_of(workflow):
    """The inputs a reusable workflow takes, read with mikefarah's yq, the Go one GitHub's
    runners carry."""
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOWS / workflow)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)["on"]["workflow_call"]["inputs"]


@needs_yq
class ReleaseTagCaller(unittest.TestCase):
    def test_a_tag_s_push_and_its_release_s_runs_never_replace_each_other(self):
        # GitHub keeps one run of a group pending and cancels it when a newer one queues, so a
        # caller that runs on more than one event keys its group on the event too.
        out = subprocess.run(
            [
                "yq",
                "--output-format=json",
                ".concurrency",
                str(WORKFLOWS / ".github-release-tag.yml"),
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        concurrency = json.loads(out)
        self.assertEqual(
            concurrency["group"],
            "${{ github.workflow }}-${{ github.event_name }}-${{ github.ref }}",
        )
        self.assertIs(concurrency["cancel-in-progress"], False)

    def test_a_tag_s_discussion_posts_jobs_go_one_at_a_time(self):
        # Both events' runs can post for the tag, so the later job finds the earlier one's post.
        out = subprocess.run(
            [
                "yq",
                "--output-format=json",
                '.jobs["discussion-posts"].concurrency',
                str(WORKFLOWS / ".github-release-tag.yml"),
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        concurrency = json.loads(out)
        self.assertEqual(
            concurrency["group"], "${{ github.workflow }}-discussion-posts-${{ github.ref }}"
        )
        self.assertIs(concurrency["cancel-in-progress"], False)


@needs_yq
class NoReleaseTypes(unittest.TestCase):
    def test_the_check_and_the_preview_pass_one_no_release_types_input(self):
        """Release's input of the name defaults to Pull Request Triage's, and to the script's
        own, so the note and the check count a title alike."""
        for workflow, job, name in (
            ("release.yml", "release", "Verify the tag"),
            ("pull-request-triage.yml", "release-preview", "Write the version note"),
        ):
            with self.subTest(workflow=workflow):
                _, env = step(workflow, job, name)
                self.assertEqual(env["NO_RELEASE"], "${{ inputs.no-release-types }}")
                listed = inputs_of(workflow)["no-release-types"]
                self.assertEqual((listed["type"], listed["default"]), ("string", rv.NO_RELEASE))


def resolved(expression, values):
    """An env value written ${{ a || b || ... }}, as GitHub reads it: the first operand that is
    not empty."""
    operands = expression.removeprefix("${{").removesuffix("}}").split("||")
    return next((values[name.strip()] for name in operands if values[name.strip()]), "")


@needs_yq
class TagBranches(unittest.TestCase):
    def test_the_check_and_the_preview_default_to_the_same_branches(self):
        """A caller that passes neither branch gets the same two from Release and from Pull
        Request Triage: Release and Preview, where Releases & Versioning puts every tag."""
        for workflow in ("release.yml", "pull-request-triage.yml"):
            with self.subTest(workflow=workflow):
                listed = inputs_of(workflow)
                defaults = (
                    listed["release-branch"]["default"],
                    listed["prerelease-branch"]["default"],
                )
                self.assertEqual(defaults, ("Release", "Preview"))

    def test_an_empty_branch_falls_back_to_the_release_branch_then_the_default_branch(self):
        # A repository that tags on its default branch alone passes both empty.
        _, env = step("release.yml", "release", "Verify the tag")
        defaults = {name: spec.get("default") for name, spec in inputs_of("release.yml").items()}
        for passed, branches in (
            ({}, ("Release", "Preview")),
            ({"release-branch": "", "prerelease-branch": ""}, ("main", "main")),
            ({"prerelease-branch": ""}, ("Release", "Release")),
            ({"release-branch": "Stable"}, ("Stable", "Preview")),
        ):
            with self.subTest(passed=passed):
                values = {f"inputs.{name}": value for name, value in {**defaults, **passed}.items()}
                values["github.event.repository.default_branch"] = "main"
                found = tuple(
                    resolved(env[name], values) for name in ("RELEASE_BRANCH", "PRERELEASE_BRANCH")
                )
                self.assertEqual(found, branches)


if __name__ == "__main__":
    unittest.main()
