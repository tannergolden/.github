"""discussion-posts.py: the post that announces a full release, the summary of a month, the forms
they fill in, and how the Discussion posts job reports it."""

import importlib.util
import json
import re
import shlex
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fake_gh import HOSTILE, git, needs_yq, route, run, step
from release_repository import LONG_LIVED, Repository, date
from test_title_emoji import EMOJI
from workflow_files import Context, read, runs

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = "discussion-posts.yml"
SCRIPT = ROOT / ".github" / "scripts" / "discussion-posts.py"
spec = importlib.util.spec_from_file_location("discussion_posts", SCRIPT)
posts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(posts)

HOME = "https://github.com/owner/repo"
CATEGORIES = [{"id": "C0", "slug": "general"}, {"id": "C1", "slug": "announcements"}]


def forum(categories=CATEGORIES, on=True):
    """What GitHub gives of a repository's discussions."""
    nodes = {"nodes": categories}
    home = {"id": "R1", "hasDiscussionsEnabled": on, "discussionCategories": nodes}
    return {"data": {"viewer": {"login": "github-actions[bot]"}, "repository": home}}


def page(*bodies, author="github-actions", after=None, quiet=0, comments=()):
    """A page of a category's discussions, each with one of the bodies, made QUIET days ago and with
    these comments."""
    nodes = [
        {
            "id": f"D{40 + at}",
            "number": 40 + at,
            "body": body,
            "createdAt": ago(quiet),
            "author": {"login": author},
            "comments": {"nodes": list(comments)},
        }
        for at, body in enumerate(bodies)
    ]
    info = {"hasNextPage": bool(after), "endCursor": after}
    return {"data": {"repository": {"discussions": {"pageInfo": info, "nodes": nodes}}}}


def ago(days):
    """The time this many days ago, as GitHub writes one."""
    then = datetime.now(timezone.utc) - timedelta(days=days, hours=1)
    return then.strftime("%Y-%m-%dT%H:%M:%SZ")


def said(days, *replies):
    """A comment made this many days ago, with a reply made as many days ago as each of REPLIES."""
    nodes = [{"createdAt": ago(each)} for each in replies]
    return {"createdAt": ago(days), "replies": {"nodes": nodes}}


# Runs the script as if it were this day.
ON = """import datetime, importlib.util, sys
spec = importlib.util.spec_from_file_location("posts", sys.argv[1])
posts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(posts)
posts.today = lambda: datetime.date.fromisoformat(sys.argv[2])
posts.main()"""
STARTED = {"data": {"createDiscussion": {"discussion": {"id": "D1", "number": 50}}}}


@needs_yq
class Job(Repository, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.job = read(ROOT / ".github" / "workflows" / WORKFLOW)["jobs"]["posts"]
        script, cls.step_env = step(
            WORKFLOW, "posts", "Post the release or the month, and close what is done"
        )
        cls.script = script.replace(
            "python3 -I .discussion-posts/.github/scripts/discussion-posts.py",
            f"{sys.executable} -I -c {shlex.quote(ON)} {SCRIPT} $DAY",
        )

    def setUp(self):
        super().setUp()
        self.releases, self.day = [], "2026-12-20"

    def change(self, label, title, *labels, body=None, **pull):
        """Merges a pull request with these labels besides its semver one."""
        number = self.topic(label, title)
        self.pulls[-1]["labels"] += [{"name": name} for name in labels]
        self.pulls[-1] |= {"body": body, **pull}
        return number

    def release(self, tag, **fields):
        """Promotes what is merged to the release branch, tags it and publishes it."""
        self.merge("Development", "Release")
        self.tag(tag)
        self.releases.append(
            {
                "tag_name": tag,
                "name": tag,
                "draft": False,
                "prerelease": False,
                "published_at": date(1_790_000_000 + self.clock),
                "html_url": f"{HOME}/releases/tag/{tag}",
                "body": "<!-- release-notes -->\n## What's Changed",
                **fields,
            }
        )

    def run_job(self, tag, *routes, answers=None, source="tannergolden/.github", **env):
        self.clock += 1
        clone = self.clone.with_name(f"clone-{self.clock}")
        git(self.origin.parent, "clone", "-q", "-b", "Release", str(self.origin), str(clone))
        found = next((each for each in self.releases if each["tag_name"] == tag), None)
        # The three GraphQL calls a post takes, in turn: the categories, the posts and the start.
        answers = [forum(), page(), STARTED] if answers is None else answers
        return run(
            self.script,
            {
                "REPOSITORY": "owner/repo",
                "SCRIPT_REPOSITORY": source,
                "TAG": tag,
                "ANNOUNCEMENTS_CATEGORY": "announcements",
                "GENERAL_CATEGORY": "general",
                "DAY": self.day,
                "CLOSE_AFTER_DAYS": "30",
                "LONG_LIVED": LONG_LIVED,
                **env,
            },
            [
                *routes,
                *(route(r"^graphql$", each, method="POST", times=1) for each in answers),
                *([route(r"/releases/tags/", found)] if found else []),
                route(r"/releases\?", [self.releases]),
                route(r"/pulls\?state=closed.*&page=1$", self.pulls[::-1]),
                route(r"/issues/\d+/events", [[]]),
                route(r"/commits/\w+/pulls", []),
                route(
                    r"^repos/owner/\.github/contents/\.github/DISCUSSION_TEMPLATE/announcements",
                    (ROOT / ".github/DISCUSSION_TEMPLATE/announcements.yml").read_text("utf-8"),
                ),
            ],
            cwd=clone,
        )

    def sent(self, result):
        """The variables of each GraphQL call that changed something."""
        calls = [json.loads(call[-1]) for call in result.calls if "graphql" in call]
        return [call["variables"] for call in calls if call["query"].startswith("mutation")]

    def posted(self, tag, *routes, **kwargs):
        """Runs the job, checks that it posted once, and returns the title, the body's fields by
        their labels' first word, and the run."""
        result = self.run_job(tag, *routes, **kwargs)
        self.assertEqual(result.code, 0, result.log)
        (post,) = self.sent(result)[:1]
        self.assertEqual((post["repository"], post["category"]), ("R1", "C1"))
        return post["title"], self.fields(post["body"]), result

    def fields(self, body):
        return dict(re.findall(r"^### \S+ (.*?)\n\n(.*?)(?=\n\n### |\Z)", body, re.M | re.S))

    def test_these_tests_set_what_the_step_reads(self):
        read_here = set(re.findall(r'env\["(\w+)"\]', SCRIPT.read_text(encoding="utf-8")))
        self.assertEqual(set(self.step_env) - {"GH_TOKEN"}, read_here)

    def test_a_release_with_nothing_to_act_on(self):
        self.change("minor", "feat(x): ✨ a")
        self.release("v0.1.0")
        self.change("minor", "feat(x): ✨ add `b`")
        self.change("patch", "fix(x): 🐛 mend c", "type: bug")
        self.change("none", "docs: 📚 d", "type: documentation")
        self.release("v0.2.0")
        title, fields, result = self.posted("v0.2.0")
        self.assertEqual(title, "🚀 v0.2.0 released: 1 feature and 1 fix")
        day = posts.human_date(self.releases[-1]["published_at"])
        self.assertEqual(
            fields,
            {
                "What Kind Of Announcement Is It?": "A release",
                "Version": "v0.2.0",
                "When It Takes Effect": f"Now: it was published on {day}.",
                "Announcement": "**v0.2.0** of `repo` is out. It holds 3 changes since v0.1.0: "
                "1 feature, 1 fix and 1 docs change.\n\n"
                "#### 📊 At A Glance\n\n- Out 0 days after v0.1.0\n"
                "- 3 pull requests from 1 person\n"
                "- 1 file changed, with 1 line added and 1 removed\n\n"
                "#### 🙌 Contributors\n\n"
                "Thanks to [ada](https://github.com/ada) for the changes in it.",
                "Who It Affects": "Everyone who uses `repo`, once they update to v0.2.0. Nothing "
                "in it is marked as breaking, so what you use should keep working.",
                "Do Readers Need To Act?": "No action is needed",
                "Action Needed": "None. Update to v0.2.0 when it suits you.",
                "Links": f"- [The release and its notes]({HOME}/releases/tag/v0.2.0)\n"
                f"- [Every change since v0.1.0]({HOME}/compare/v0.1.0...v0.2.0)\n\n"
                "Questions about this release, or trouble updating? Reply here.",
                "Before You Post": fields["Before You Post"],
            },
        )
        boxes = fields["Before You Post"]
        self.assertRegex(boxes, r"^- \[X\] Nothing here .*\n- \[X\] It says who .*\n- \[ \] If an")
        self.assertTrue(boxes.endswith("\n\n<!-- discussion-posts: release v0.2.0 -->"))
        self.assertIn("### ✅ Discussion posts: posted the release\n", result.summary)
        self.assertIn(f"Posted [#50]({HOME}/discussions/50) in `announcements`.", result.summary)
        self.assertIn("- **Form:** `announcements` of `owner/.github`\n", result.summary)

    def test_what_a_reader_has_to_act_on_comes_first(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v1.0.0")
        first = self.change("major", "feat(x)!: 💥 drop the *old* flag", "type: feature")
        second = self.change("minor", "fix(x): 🐛 b", body="Why.\n\nBREAKING CHANGE: rename c.")
        quoted = {"body": "BREAKING CHANGE: theirs.", "user": {"login": "d[bot]", "type": "Bot"}}
        self.change("patch", "build(deps): ⬆️ bump d", "dependencies", **quoted)
        third = self.change("patch", "fix(x): 🔒 close e", "type: security")
        fourth = self.change("patch", "docs(x): 📚 warn of f", "type: deprecation")
        self.release("v2.0.0")
        title, fields, _ = self.posted("v2.0.0")
        self.assertEqual(title, "💥 v2.0.0 released: 2 breaking changes and 1 security fix")
        self.assertEqual(fields["Do Readers Need To Act?"], "Action is required")
        said = fields["Announcement"].split("\n\n#### ")[0].split("\n\n")
        self.assertIn("It holds 5 changes since v1.0.0: 1 security fix, 1 deprecation,", said[0])
        link = "[#{0}](" + HOME + "/pull/{0})"
        self.assertEqual(
            said[1::2],
            [
                "**It breaks compatibility.** Read these before you update:",
                "**It closes or hardens something.** Update soon if it affects you:",
                "**It deprecates something.** What it deprecates still works, and goes in a later "
                "release:",
            ],
        )
        self.assertEqual(
            said[2],
            f"- Drop the \\*old\\* flag ({link.format(first)})\n- B ({link.format(second)}): Why.",
        )
        self.assertEqual(said[4], f"- Close e ({link.format(third)})")
        self.assertIn("has to change their own code or settings", fields["Who It Affects"])
        steps = fields["Action Needed"].split("\n")
        self.assertEqual(
            [re.search(r"\[#(\d+)\]", each)[1] for each in steps],
            [str(number) for number in (first, second, third, fourth)],
        )
        # A footer says what to change, and where there is none, the pull request does.
        self.assertIn("breaks, and change what uses it.", steps[0])
        self.assertTrue(steps[1].endswith("): rename c."), steps[1])

    def test_the_gist_of_each_change_to_act_on(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v1.0.0")
        body = """<!-- a note -->
## 📝 Summary

The **old** flag hid a [bug](https://example.com), so `--old` <b>goes</b>, @ada. One commit:

- 💥 `feat`: a list nobody needs here.

## 💥 Risk

BREAKING CHANGE: pass `--new`
in its place.

Signed-off-by: Ada <a@example.com>
"""
        number = self.change("major", "feat(x)!: 💥 b", body=body)
        self.release("v2.0.0")
        _, fields, _ = self.posted("v2.0.0")
        gist = "The old flag hid a bug, so `--old` \\<b\\>goes\\</b\\>, @\u200bada."
        self.assertIn(f"/pull/{number})): {gist}\n", fields["Announcement"])
        self.assertTrue(fields["Action Needed"].endswith("): pass `--new` in its place."))

    def test_a_gist_is_a_paragraph_or_nothing(self):
        for body, gist in (
            ("Mends a.\n\nMore.", "Mends a."),
            ("- a list\n- more\n\n> a quote\n\nThe words.", "The words."),
            ("```\ncode\n```\n\n<details>\n\n*Not* a list.", "\\*Not\\* a list."),
            ("## Summary\n\n- only a list\n\n## Risk\n\nLow.", ""),
            ("This pull request is fine. It mends a.", "It mends a."),
            ("Summary\n---\nIt mends a.", "It mends a."),
            (None, ""),
        ):
            with self.subTest(body):
                pull = {"number": 1, "body": body, "user": {"login": "ada", "type": "User"}}
                change = posts.version.Change(1, "fix: 🐛 a", "patch", "", None, pull)
                self.assertEqual(posts.lead_of(change), gist)

    def test_a_vulnerability_fixed_in_private(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1")
        self.git("switch", "-q", "Development")
        self.commit("Merge commit from fork", {"src/b.js": "b"})
        self.release("v0.0.2")
        title, fields, _ = self.posted("v0.0.2")
        self.assertEqual(title, "🔒 v0.0.2 released: 1 security fix")
        self.assertIn("**It fixes a vulnerability.** Update soon", fields["Announcement"])
        self.assertIn("exposed to the vulnerability it fixes", fields["Who It Affects"])
        self.assertEqual(fields["Do Readers Need To Act?"], "Action is recommended")
        self.assertEqual(
            fields["Action Needed"], "- Update to v0.0.2 soon: it fixes a vulnerability."
        )

    def test_an_advisory_counts_where_a_person_names_it(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1")
        advisory = "GHSA-2222-3333-4444"
        for at, (notes, expected) in enumerate(
            (
                (f"Fixes {advisory}.", True),
                (f"* fix: 🐛 name {advisory} by @ada in {HOME}/pull/2", False),
                (f"<!-- {advisory} -->", False),
            ),
            2,
        ):
            with self.subTest(notes):
                self.change("patch", "docs: 📚 b")
                self.release(f"v0.0.{at}", body=notes)
                title, _, _ = self.posted(f"v0.0.{at}")
                said = (
                    "🔒 v0.0.{} released: a security fix" if expected else "🚀 v0.0.{} released: up"
                )
                self.assertTrue(title.startswith(said.format(at)), title)

    def test_a_release_with_files_and_no_notes(self):
        self.change("minor", "feat(x): ✨ a")
        bot = {"login": "d[bot]", "type": "Bot"}
        self.change("patch", "build(deps): ⬆️ b", "dependencies", user=bot)
        self.change("patch", "fix(x): 🐛 c", user={"login": "Owner", "type": "User"})
        file = {"name": "a_b.zip", "size": 2_500_000, "browser_download_url": f"{HOME}/a_b.zip"}
        self.release("v0.1.0", body="", assets=[file])
        _, fields, _ = self.posted("v0.1.0")
        said = fields["Announcement"]
        self.assertIn("- 3 pull requests from 2 people\n- 1 file to download, under Links\n", said)
        self.assertRegex(said, r"(?s)#### 📝 What Changed\n\n- A \(.*\n- B \(.*\n- C \(.*\n\n")
        self.assertTrue(
            said.endswith("Thanks to [ada](https://github.com/ada) for the changes in it.")
        )
        self.assertIn(f"- [The release]({HOME}/releases/tag/v0.1.0)\n", fields["Links"])
        self.assertIn(f"\n- [a\\_b.zip]({HOME}/a_b.zip), 2.4 MB\n", fields["Links"])
        self.assertEqual(posts.size(500), "500 bytes")
        self.assertEqual(posts.size(3 * 1024**3), "3.0 GB")

    def test_a_long_post_leaves_out_what_the_links_hold(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v1.0.0")
        for _ in range(60):
            self.change("patch", "fix(x): 🐛 b", "type: security", body="Word " * 400)
        self.release("v1.0.1")
        _, fields, result = self.posted("v1.0.1")
        self.assertLess(len(self.sent(result)[0]["body"]), 65_536)
        self.assertNotIn("Word", fields["Announcement"])
        self.assertIn("\n- And 10 more, which the links below lead to.", fields["Announcement"])

    def test_a_discussion_the_release_links_gets_the_post_as_a_reply(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1", discussion_url=f"{HOME}/discussions/7")

        def talk(*bodies, author="github-actions"):
            nodes = [{"body": body, "author": {"login": author}} for body in bodies]
            found = {"id": "D7", "number": 7, "first": {"nodes": nodes}, "last": {"nodes": []}}
            return {"data": {"repository": {"discussion": found}}}

        marked = "<!-- discussion-posts: release v0.0.1 -->"
        for found in (talk(), talk(marked, author="ada")):
            result = self.run_job("v0.0.1", answers=[forum(), page(), found, {"data": {}}])
            self.assertEqual(result.code, 0, result.log)
            (reply,) = self.sent(result)
            self.assertEqual((reply["id"], "title" in reply), ("D7", False))
            self.assertTrue(reply["body"].endswith(marked))
            fields = self.fields(reply["body"])
            self.assertIn("Announcement", fields)
            # The boxes are promises the form asks of a post.
            self.assertNotIn("Before You Post", fields)
            self.assertIn(f"Replied on [#7]({HOME}/discussions/7), which", result.summary)
        result = self.run_job("v0.0.1", answers=[forum(), page(), talk(marked)])
        self.assertEqual((result.code, self.sent(result)), (0, []))
        self.assertIn("The post is up already, as a reply on [#7]", result.summary)

    def test_advice_without_a_break(self):
        for name, emoji, said in (
            ("type: security", "🔒", "Read what [#"),
            ("type: deprecation", "🚀", "Move off what [#"),
        ):
            with self.subTest(name):
                self.change("patch", "fix(x): 🐛 a")
                self.release(f"v0.0.{self.clock}")
                self.change("patch", "fix(x): 🐛 b", name)
                tag = f"v0.0.{self.clock}"
                self.release(tag)
                title, fields, _ = self.posted(tag)
                self.assertTrue(title.startswith(emoji), title)
                self.assertEqual(fields["Do Readers Need To Act?"], "Action is recommended")
                self.assertIn(said, fields["Action Needed"])

    def test_a_first_release_breaks_nothing(self):
        self.change("major", "feat(x)!: 💥 a", "type: security")
        self.release("v1.0.0", name=None)
        title, fields, result = self.posted("v1.0.0")
        self.assertEqual(title, "🚀 v1.0.0 released: 1 security fix")
        self.assertIn("It is the first release. It holds 1 change: ", fields["Announcement"])
        self.assertNotIn("**It ", fields["Announcement"])
        self.assertEqual(fields["Do Readers Need To Act?"], "No action is needed")
        self.assertIn("No release came before it.", fields["Who It Affects"])
        self.assertIn(f"({HOME}/commits/v1.0.0)", fields["Links"])
        self.assertIn("- **Last release:** none\n", result.summary)

    def test_a_release_of_upkeep_alone_says_so(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1")
        self.change("patch", "build(x): 📦 b")
        self.release("v0.0.2", name="Winter")
        title, fields, _ = self.posted("v0.0.2")
        self.assertEqual(title, "🚀 Winter released: upkeep only")
        self.assertTrue(fields["Announcement"].startswith("**Winter** of `repo` is out."))

    def test_the_release_before_is_the_last_one_its_own_line_holds(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v1.0.0")
        self.git("branch", "old", "Release")
        self.change("major", "feat(x)!: 💥 b")
        self.release("v2.0.0")
        self.release("v2.1.0-rc.1", prerelease=True)
        self.git("switch", "-q", "old")
        self.commit("fix(x)!: 🐛 mend the old line", {"src/b.js": "b"})
        self.git("branch", "-f", "Development", "old")
        self.tag("v1.0.1")
        self.releases.append({**self.releases[0], "tag_name": "v1.0.1", "name": "v1.0.1"})
        title, fields, _ = self.posted("v1.0.1")
        # A commit no pull request merged is a change too, by its own title and message.
        self.assertEqual(title, "💥 v1.0.1 released: 1 breaking change")
        self.assertIn("compare/v1.0.0...v1.0.1)", fields["Links"])
        self.assertRegex(fields["Action Needed"], r"\[`[0-9a-f]{7}`\]\(\S+/commit/[0-9a-f]+\)")

    def test_only_a_full_release_gets_a_post(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1-rc.1", prerelease=True)
        result = self.run_job("v0.0.1-rc.1")
        self.assertEqual((result.code, self.sent(result)), (0, []))
        self.assertIn("### ➖ Discussion posts: nothing posted\n", result.summary)
        self.assertIn("`v0.0.1-rc.1` is a pre-release, and only a full release", result.summary)
        self.assertFalse(result.called("POST", "graphql"))

    def test_a_run_started_again_makes_no_second_post(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1")
        mine = "Hi\n\n<!-- discussion-posts: release v0.0.1 -->"
        result = self.run_job("v0.0.1", answers=[forum(), page("a", after="x"), page("b", mine)])
        self.assertEqual((result.code, self.sent(result)), (0, []))
        self.assertIn(f"The post is up already: [#41]({HOME}/discussions/41).", result.summary)
        # A copy someone else pasted stands in for nothing.
        copied = [forum(), page(mine, author="ada"), STARTED]
        self.assertEqual(len(self.sent(self.run_job("v0.0.1", answers=copied))), 1)

    def test_what_a_repository_lacks_is_said_and_fails_nothing(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1")
        none = route(r"/DISCUSSION_TEMPLATE/", status=1, stderr="gh: Not Found (HTTP 404)")
        for routes, answers, icon, said in (
            ([], [forum(on=False)], "➖", "Discussions is off in this repository"),
            ([], [forum([])], "⚠️", "The repository has no discussion category `announcements`"),
            ([none], [forum(), page()], "⚠️", "There is no form for the category `announcements`"),
        ):
            with self.subTest(said):
                result = self.run_job("v0.0.1", *routes, answers=answers)
                self.assertEqual((result.code, self.sent(result)), (0, []), result.log)
                self.assertIn(f"### {icon} Discussion posts: nothing posted\n", result.summary)
                self.assertIn(said, result.summary)
                self.assertEqual("::warning " in result.log, icon == "⚠️")

    def test_the_repository_s_own_form_comes_first(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1")
        form = """
title: "News: "
labels: [news, gone]
body:
  - {type: input, id: version, attributes: {label: Tag}, validations: {required: true}}
  - {type: dropdown, id: kind, attributes: {label: Kind, options: [Event, Something else]}}
  - {type: dropdown, id: mood, attributes: {label: Mood, options: [Good, Great], default: 1}}
  - {type: textarea, id: extra, attributes: {label: Extra}}
"""
        result = self.run_job(
            "v0.0.1",
            route(r"^repos/owner/repo/contents/", form),
            route(r"/labels/news$", {"node_id": "L1"}),
            answers=[forum(), page(), STARTED, {"data": {}}],
        )
        self.assertEqual(result.code, 0, result.log)
        post, labels = self.sent(result)
        self.assertEqual(post["title"], "News: 🚀 v0.0.1 released: 1 fix")
        self.assertEqual(
            post["body"],
            "### Tag\n\nv0.0.1\n\n### Kind\n\nSomething else\n\n### Mood\n\nGreat\n\n"
            "### Extra\n\n_No response_\n\n<!-- discussion-posts: release v0.0.1 -->",
        )
        self.assertEqual(labels, {"id": "D1", "labels": ["L1"]})
        self.assertIn("### ⚠️ Discussion posts: posted the release\n", result.summary)
        self.assertIn("The form's label `gone` does not exist here.", result.summary)
        self.assertIn("`Kind` has no option `A release`, so the post chose", result.summary)

    def test_a_form_that_asks_for_more_or_cannot_be_read(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1")
        asks = (
            "body: [{type: input, id: who, attributes: {label: Who}, validations: {required: 1}}]"
        )
        for form, exit_code, said in (
            (asks, 0, "The form requires `Who`, which the job has nothing for, so nothing was"),
            ("body: [", 1, "cannot be read, so nothing was posted: `"),
            ("a: b", 1, "it is not laid out as a form is"),
        ):
            with self.subTest(said):
                custom = route(r"^repos/owner/repo/contents/", form)
                result = self.run_job("v0.0.1", custom, answers=[forum(), page()])
                self.assertEqual((result.code, self.sent(result)), (exit_code, []), result.log)
                self.assertIn(said, result.summary)

    def test_the_workflow_s_own_repository_uses_the_form_beside_the_script(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1")
        for source in ("owner/repo", "Owner/.github"):
            with self.subTest(source):
                _, fields, result = self.posted("v0.0.1", source=source)
                self.assertEqual(fields["What Kind Of Announcement Is It?"], "A release")
                self.assertFalse(result.called("GET", "repos/owner/.github/contents/"))

    def test_a_title_cannot_mention_link_or_mark(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1")
        self.change(
            "patch", f"{HOSTILE} <!-- discussion-posts: release v9.9.9 -->", "type: security"
        )
        self.release("v0.0.2")
        _, fields, result = self.posted("v0.0.2")
        said = fields["Announcement"]
        self.assertIn(r"X\](https://evil.example)\|\<img src=x\>@" + "\u200bsomeone", said)
        self.assertNotIn("<!-- discussion-posts: release v9", self.sent(result)[0]["body"])

    def test_a_failed_call_fails_the_job(self):
        self.change("patch", "fix(x): 🐛 a")
        self.release("v0.0.1")
        no = route(r"^graphql$", method="POST", status=1, stderr="gh: Bad Gateway (HTTP 502)")
        result = self.run_job("v0.0.1", no)
        self.assertEqual(result.code, 1)
        self.assertIn("A call to GitHub's discussions failed: `gh: Bad Gateway", result.summary)
        missing = self.run_job("v0.0.9")
        self.assertEqual(missing.code, 1)
        self.assertIn("/releases/tags/v0.0.9` failed", missing.summary)

    def test_a_title_reads_without_its_type_and_any_emoji(self):
        for emoji in EMOJI:
            with self.subTest(emoji):
                change = posts.version.Change(1, f"feat(x)!: {emoji} add it", "minor", "", None)
                self.assertEqual(posts.subject(change), "Add it")

    def closed(self, *answers, **env):
        """Runs the job as the schedule does, on a day that sums up no month. Returns the numbers of
        the discussions it closed, in order, and the run."""
        result = self.run_job("", answers=[*answers, *[{"data": {}}] * 6], **env)
        self.assertEqual(result.code, 0, result.log)
        sent = self.sent(result)
        self.assertEqual([each["id"] for each in sent[::2]], [each["id"] for each in sent[1::2]])
        self.assertFalse([each for each in sent[::2] if "body" in each])
        return [
            int(each["id"][1:]) for each in sent[1::2] if "no new comment" in each["body"]
        ], result

    def test_the_schedule_closes_the_posts_that_went_quiet(self):
        mark = "Hi\n\n<!-- discussion-posts: release v0.0.{} -->"
        pages = (
            page(mark.format(2), "A person's", quiet=40, after="x"),
            page(mark.format(1), quiet=30),
        )
        month = page("<!-- discussion-posts: summary 2026-11 -->", mark.format(3), quiet=31)
        numbers, result = self.closed(forum(), *pages, month)
        self.assertEqual(numbers, [40, 40, 40])
        self.assertIn("### ✅ Discussion posts: closed 3 posts\n", result.summary)
        self.assertIn(f"Closed [#40]({HOME}/discussions/40), [#40]", result.summary)
        self.assertIn("- **Closes after:** 30 quiet days\n", result.summary)
        # Only what is open counts, and the note asks for nothing.
        asked = [json.loads(call[-1])["query"] for call in result.calls if "graphql" in call]
        self.assertIn("states: [OPEN]", asked[1])

    def test_a_post_people_still_talk_about_stays_open(self):
        mark = "<!-- discussion-posts: release v0.0.1 -->"
        for found in (
            page(mark, quiet=29),
            page(mark, quiet=90, comments=[said(80), said(5)]),
            page(mark, quiet=90, comments=[said(80, 3), said(70)]),
            page(mark, quiet=90, author="ada"),
            page("<!-- discussion-posts: summary 2026-12 -->", quiet=90),
            page(),
        ):
            numbers, result = self.closed(forum(), found, page())
            self.assertEqual(numbers, [])
            self.assertIn("### ➖ Discussion posts: nothing to post or close\n", result.summary)
        quiet = page(mark, quiet=90, comments=[said(80, 70), said(31)])
        self.assertEqual(self.closed(forum(), quiet, page())[0], [40])

    def test_how_long_a_post_stays_open_is_an_input(self):
        found = page("<!-- discussion-posts: release v0.0.1 -->", quiet=0)
        self.assertEqual(self.closed(forum(), found, page(), CLOSE_AFTER_DAYS="0")[0], [40])
        _, result = self.closed(CLOSE_AFTER_DAYS="-1")
        self.assertIn("`close-after-days` is below 0, so no post closes.", result.summary)
        self.assertFalse(result.called("POST", "graphql"))

    def test_a_repository_without_the_category_gets_no_daily_warning(self):
        for answer in (forum(on=False), forum([])):
            _, result = self.closed(answer)
            self.assertIn("### ➖ Discussion posts: nothing to post or close\n", result.summary)
            self.assertNotIn("::warning ", result.log)

    def month(self, *pulls, issues=(), releases=(), answers=None, about=(), routes=(), day="01"):
        """Runs the job as the schedule does on a day of December, over the merged PULLS, the
        ISSUES and the RELEASES GitHub holds. Returns the title and the fields of the summary it
        posted, or None twice, and the run."""
        self.day, self.pulls = f"2026-12-{day}", list(pulls)
        self.releases = list(releases)
        home = {"default_branch": "Development", "created_at": "2026-03-04", "has_issues": True}
        general = (ROOT / ".github/DISCUSSION_TEMPLATE/general.yml").read_text("utf-8")
        both = [*pulls, *issues]
        result = self.run_job(
            "",
            *routes,
            route(r"^repos/owner/repo$", {**home, **dict(about)}),
            route(r"/issues\?state=all&since=2026-10-01T", [both]),
            route(r"/issues\?state=open&labels=good%20first%20issue", []),
            route(r"/issues\?state=open&labels=help%20wanted", []),
            route(r"/milestones\?", []),
            route(r"/pulls\?state=open", []),
            route(r"/contents/\.github/DISCUSSION_TEMPLATE/general", general),
            answers=[forum(), page(), page(), *(answers or [forum(), page(), STARTED])],
        )
        self.assertEqual(result.code, 0, result.log)
        sent = self.sent(result)
        if not sent:
            return None, None, result
        self.assertEqual((sent[0]["repository"], sent[0]["category"]), ("R1", "C0"))
        return sent[0]["title"], self.fields(sent[0]["body"]), result

    def item(self, number, title, day, *labels, by="ada", **fields):
        """A pull request merged on a day such as 11-05, as GitHub gives one."""
        at = f"2026-{day}T10:00:00Z"
        return {
            "number": number,
            "title": title,
            "user": {"login": by, "type": "Bot" if by.endswith("[bot]") else "User"},
            "labels": [{"name": name} for name in labels],
            "html_url": f"{HOME}/pull/{number}",
            "comments": 0,
            "created_at": at,
            "updated_at": at,
            "merged_at": at,
            "closed_at": at,
            "body": None,
            "head": {"ref": f"topic-{number}", "repo": {"full_name": "owner/repo"}},
            "base": {"ref": "Development"},
            "pull_request": {},
            **fields,
        }

    def asked(self, number, title, day, closed=None, **fields):
        """An issue opened on a day, and closed on another."""
        at = closed and f"2026-{closed}T10:00:00Z"
        found = self.item(number, title, day, html_url=f"{HOME}/issues/{number}", **fields)
        del found["pull_request"]
        return {**found, "closed_at": at}

    def out(self, tag, day, **fields):
        return {
            "tag_name": tag,
            "name": tag,
            "draft": False,
            "prerelease": False,
            "published_at": f"2026-{day}T10:00:00Z",
            "html_url": f"{HOME}/releases/tag/{tag}",
            **fields,
        }

    def test_the_month_before_is_summed_up(self):
        promotion = self.item(8, "chore: 🚀 promote", "11-20", by="owner")
        promotion["head"]["ref"] = "Development"
        title, fields, result = self.month(
            self.item(1, "feat(x): ✨ add a @flag", "11-02", "type: feature", "semver: minor"),
            self.item(2, "fix(x)!: 🐛 drop [it](http://a.b)", "11-30", "type: bug", by="owner"),
            self.item(3, "chore(deps): ⬆️ b", "11-04", "dependencies", by="dependabot[bot]"),
            self.item(4, "feat: ✨ too early", "10-31", "type: feature"),
            self.item(5, "feat: ✨ too late", "12-01", "type: feature"),
            self.item(6, "fix: 🐛 stacked", "11-05", "type: bug", base={"ref": "topic-1"}),
            self.item(7, "fix: 🐛 at once", "11-06", "type: bug", base={"ref": "Release"}),
            promotion,
            issues=[
                self.asked(20, "It fails", "11-03", "11-09", comments=4),
                self.asked(21, "One comment", "11-03", comments=1, by="bob"),
                self.asked(22, "An old one", "10-03", "11-04"),
                self.asked(23, "After it", "12-01", comments=9),
            ],
            releases=[
                self.out("v1.1.0", "11-21", name="v1.1.0"),
                self.out("v1.1.0-rc.1", "11-20", prerelease=True),
                self.out("v1.0.0", "10-10"),
            ],
        )
        self.assertEqual(title, "🗓️ November 2026: 1 release and 4 changes merged")
        self.assertEqual(fields["What Kind Of Post Is It?"], "A general discussion")
        message = fields["Message"]
        self.assertTrue(
            message.startswith(
                "Here is what happened in `repo` in November 2026: 1 release and 4 changes merged, "
                "with 2 issues opened and 2 closed.\n\n#### 📊 In Numbers\n\n"
                "| Count | November | October |\n| --- | ---: | ---: |\n| Releases | 1 | 1 |\n"
                "| Changes merged | 4 | 1 |\n| Issues opened | 2 | 1 |\n| Issues closed | 2 | 0 |\n"
            ),
            message,
        )
        for held in (
            f"- [v1.1.0]({HOME}/releases/tag/v1.1.0), published on 21 November 2026\n",
            f"##### Breaking changes (1)\n\n- Drop \\[it\\](http://a.b) ([#2]({HOME}/pull/2))\n",
            f"##### Features (1)\n\n- Add a @\u200bflag ([#1]({HOME}/pull/1))\n",
            f"##### Fixes (1)\n\n- At once ([#7]({HOME}/pull/7))\n",
            "Behind the scenes: 1 dependency update.\n",
            f"have the most comments:\n\n- [#20: It fails]({HOME}/issues/20)\n\n",
            "Thanks to [ada](https://github.com/ada) and [bob](https://github.com/bob) for taking",
        ):
            self.assertIn(held, message)
        self.assertNotIn("Coming Up", message)
        self.assertNotIn("Help Wanted", message)
        links = fields["Links"]
        span = "2026-11-01..2026-11-30"
        self.assertIn(f"/pulls?q=is%3Apr%20is%3Amerged%20merged%3A{span})\n", links)
        self.assertIn(f"- [Every issue closed]({HOME}/issues?q=is%3Aissue%20closed%3A{span}", links)
        self.assertIn(
            "### ✅ Discussion posts: posted the summary of November 2026", result.summary
        )
        self.assertIn(f"[#50]({HOME}/discussions/50), in `general`.", result.summary)
        body = self.sent(result)[0]["body"]
        self.assertTrue(body.endswith("\n\n<!-- discussion-posts: summary 2026-11 -->"))

    def test_what_comes_next_and_what_wants_help(self):
        milestone = {"title": "v2 | *b*", "html_url": "m", "closed_issues": 1, "open_issues": 2}
        pulls = [self.item(number, f"fix: 🐛 step {number}", "11-09") for number in range(30, 37)]
        wanted = [self.asked(40, "Take this", "11-02"), self.item(41, "no issue", "11-02")]
        fields = self.month(
            self.item(1, "feat: ✨ a", "11-02"),
            routes=[
                route(r"/milestones\?", [{**milestone, "due_on": "2027-05-01T08:00:00Z"}]),
                route(r"/pulls\?state=open", pulls),
                route(r"labels=good%20first%20issue", wanted),
                route(r"labels=help%20wanted", wanted[:1]),
            ],
        )[1]
        message = fields["Message"]
        self.assertIn(
            "#### 🔜 Coming Up\n\n- [v2 \\| \\*b\\*](m): 1 of 3 issues closed, due 1 May 2027\n"
            f"- Step 30 ([#30]({HOME}/pull/30))\n",
            message,
        )
        self.assertIn(f"- And [2 more pull requests]({HOME}/pulls)\n", message)
        self.assertIn(
            f"#### 🤝 Help Wanted\n\n- [#40: Take this]({HOME}/issues/40)\n\n#### 🙌", message
        )

    def test_a_month_nobody_would_read_about_gets_no_summary(self):
        upkeep = self.item(1, "docs: 📝 a", "11-02", "type: documentation", by="owner")
        bot = self.item(2, "chore(deps): ⬆️ a", "11-02", "dependencies", by="dependabot[bot]")
        for pulls in ((), (upkeep, bot)):
            title, _, result = self.month(*pulls)
            self.assertIsNone(title)
            self.assertIn("November 2026 had no release, no change readers", result.summary)
            self.assertIn("### ➖ Discussion posts: nothing to post or close\n", result.summary)
        # Somebody else's first change is news, whatever it is.
        title, fields, _ = self.month({**upkeep, "user": {"login": "ada", "type": "User"}})
        self.assertEqual(title, "🗓️ November 2026: 1 change merged")
        self.assertIn("Behind the scenes: 1 docs change.", fields["Message"])

    def test_a_month_is_summed_up_once_in_its_first_week(self):
        change = self.item(1, "feat: ✨ a", "11-02")
        self.assertIsNotNone(self.month(change, day="07")[0])
        title, _, result = self.month(change, day="08")
        self.assertIsNone(title)
        self.assertIn("summed up in the first 7 days of a month.", result.summary)
        up = page("<!-- discussion-posts: summary 2026-11 -->")
        title, _, result = self.month(change, answers=[forum(), up])
        self.assertIsNone(title)
        self.assertIn("The summary of November 2026 is up already: [#40]", result.summary)
        # Another month's is not this one's, and nor is one a person wrote.
        for other in (
            page("<!-- discussion-posts: summary 2026-10 -->"),
            page("<!-- discussion-posts: summary 2026-11 -->", author="ada"),
        ):
            self.assertIsNotNone(self.month(change, answers=[forum(), other, STARTED])[0])

    def test_a_repository_without_issues_or_a_month_before(self):
        about = {"has_issues": False, "created_at": "2026-11-01T09:00:00Z"}
        fields = self.month(self.item(1, "feat: ✨ a", "11-02"), about=about)[1]
        self.assertIn(
            "| Count | November |\n| --- | ---: |\n| Releases | 0 |\n| Changes merged | 1 |\n\n",
            fields["Message"],
        )
        self.assertNotIn("issue", fields["Message"] + fields["Links"])
        about = {"has_pull_requests": False}
        fields = self.month(issues=[self.asked(1, "a", "11-02")], about=about)[1]
        self.assertNotIn("Changes merged", fields["Message"])
        self.assertNotIn("is%3Apr", fields["Links"])

    def test_a_busy_month_fits_in_a_post(self):
        many = [
            self.item(number, f"{kind}: {'[' * 240}", "11-02")
            for number, kind in enumerate(
                ("feat", "fix", "perf", "revert", "security", "x") * 50, 1
            )
        ]
        _, fields, result = self.month(*many)
        self.assertIn("- And 45 more, which the links below lead to.", fields["Message"])
        self.assertLess(len(self.sent(result)[0]["body"]), 65_536)

    def test_a_forum_without_the_general_category_gets_no_daily_warning(self):
        only = [forum(CATEGORIES[1:]), page(), forum(CATEGORIES[1:])]
        self.day = "2026-12-01"
        result = self.run_job("", answers=only)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("The repository has no discussion category `general`", result.summary)
        self.assertNotIn("::warning ", result.log)

    def test_the_schedule_caller_grants_what_the_job_asks_for(self):
        caller = read(ROOT / ".github/workflows/.github-schedule.yml")["jobs"]["discussion-posts"]
        self.assertEqual(caller["permissions"], self.job["permissions"])

    def test_it_runs_on_a_tag_a_release_a_person_publishes_and_the_schedule(self):
        for tag, event, action, expected in (
            ("v1.0.0", "push", None, True),
            ("", "push", None, False),
            ("", "release", "released", True),
            # GitHub sends this one too, which would start a second run beside the first.
            ("", "release", "published", False),
            ("", "schedule", None, True),
            ("", "workflow_dispatch", None, True),
            ("", "pull_request", "opened", False),
        ):
            github = Context(event_name=event, event=Context(action=action))
            inputs = Context(**{"release-tag": tag})
            self.assertEqual(runs(self.job["if"], github, inputs), expected, (tag, event, action))

    def test_the_release_caller_runs_it_once_a_full_release_is_out(self):
        job = read(ROOT / ".github/workflows/.github-release.yml")["jobs"]["discussion-posts"]
        self.assertEqual(job["permissions"], self.job["permissions"])
        for published, prerelease, expected in (
            ("success", "false", True),
            ("success", "true", False),
            ("skipped", "", False),
            ("failure", "false", False),
        ):
            draft = Context(outputs=Context(prerelease=prerelease))
            needs = {"release-draft": draft, "release-publish": Context(result=published)}
            held = runs(job["if"], Context(), needs=Context(**needs))
            self.assertEqual(held, expected, (published, prerelease))

    def test_a_failed_setup_step_gives_the_job_its_heading(self):
        script, _ = step(WORKFLOW, "posts", "Summarize a failed setup step")
        for outcomes, said in (
            (("failure", "skipped"), "Checking out the repository failed"),
            (("success", "failure"), "Finding the commit this workflow runs from failed"),
            (("success", "success"), "Checking out the script and the forms failed"),
        ):
            with self.subTest(said):
                result = run(script, dict(zip(("CHECKOUT", "SOURCE"), outcomes, strict=True)), [])
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("### ❌ Discussion posts: could not finish\n", result.summary)
                self.assertIn(said, result.summary)


if __name__ == "__main__":
    unittest.main()
