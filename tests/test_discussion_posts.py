"""Discussion Posts: each post the script makes, read against the real discussion forms, with a fake
GitHub that answers from fixed data and records every write."""

import contextlib
import copy
import datetime
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from fake_api import needs_yq

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "discussion-posts.py"
FORMS = ROOT / ".github" / "DISCUSSION_TEMPLATE"
ISSUE_FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"
REPO = "tannergolden/x"
SERVER = "https://github.com"
NOW = datetime.datetime(2026, 12, 1, 12, tzinfo=datetime.timezone.utc)


def load():
    spec = importlib.util.spec_from_file_location("discussion_posts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


posts = load()


def missing(path):
    return subprocess.CalledProcessError(1, ["gh", "api", path], stderr="HTTP 404: Not Found")


def form_files(repo=REPO):
    """The real discussion forms, served as the repository's own."""
    return {
        f"repos/{repo}/contents/.github/DISCUSSION_TEMPLATE/{path.name}": path.read_text("utf-8")
        for path in FORMS.glob("*.yml")
    }


def issue_form_files(repo=REPO):
    files = {
        f"repos/{repo}/contents/.github/ISSUE_TEMPLATE/{path.name}": path.read_text("utf-8")
        for path in ISSUE_FORMS.glob("*.yml")
    }
    listing = [
        {"name": path.name, "path": f".github/ISSUE_TEMPLATE/{path.name}"}
        for path in sorted(ISSUE_FORMS.glob("*.yml"))
    ]
    return files, listing


CATEGORIES = [
    {"id": "C_ann", "slug": "announcements", "name": "Announcements"},
    {"id": "C_gen", "slug": "general", "name": "General"},
    {"id": "C_ide", "slug": "ideas", "name": "Ideas"},
    {"id": "C_qa", "slug": "q-a", "name": "Q&A"},
]


class FakeGitHub:
    """Answers the script's calls from ROUTES (REST paths, query kept or dropped), FILES (raw file
    paths, query dropped) and DISCUSSIONS, and records each write and mutation."""

    def __init__(self, routes=None, files=None, discussions=None, categories=None, search=None):
        self.routes = {"repos/" + REPO: {"default_branch": "Development", "full_name": REPO}}
        self.routes.update(routes or {})
        self.files = form_files() if files is None else files
        self.discussions = discussions or []
        self.categories = CATEGORIES if categories is None else categories
        # Discussion search results: a query's words, joined, to its discussions or its count.
        self.search = search or {}
        self.writes = []
        self.mutations = []

    def get(self, path):
        for key in (path, path.split("?")[0]):
            if key in self.routes:
                return copy.deepcopy(self.routes[key])
        raise missing(path)

    # The fake has no pages: the first page is the whole answer.
    first = get

    def raw(self, path):
        return self.files.get(path.split("?")[0])

    def write(self, method, path, fields):
        self.writes.append((method, path, fields))
        return {}

    def graphql(self, query, **variables):
        if "mutation" in query:
            name = query.split("{", 2)[1].split("(")[0].strip()
            self.mutations.append((name, variables))
            if name == "createDiscussion":
                number = 100 + len(self.mutations)
                made = {
                    "id": f"D_{number}",
                    "number": number,
                    "url": f"{SERVER}/{REPO}/discussions/{number}",
                }
                self.discussions.append(
                    {**made, "body": variables["body"], "category": variables["category"]}
                )
                return {"createDiscussion": {"discussion": made}}
            return {name: {}}
        if "type: DISCUSSION" in query:
            found = self.search.get(variables["q"])
            if "discussionCount" in query:
                return {"search": {"discussionCount": found or 0}}
            return {"search": {"nodes": found or []}}
        if "discussionCategories" in query:
            return {
                "repository": {
                    "id": "R_1",
                    "discussionCategories": {"nodes": self.categories},
                }
            }
        if "categoryId: $category" in query:
            nodes = [d for d in self.discussions if d.get("category") == variables["category"]]
            return {"repository": {"discussions": {"nodes": nodes}}}
        if "discussion(number" in query:
            found = next((d for d in self.discussions if d["number"] == variables["number"]), None)
            return {"repository": {"discussion": found}}
        if "states: [OPEN]" in query:
            nodes = [d for d in self.discussions if not d.get("closed")]
            return {
                "repository": {
                    "discussions": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": nodes,
                    }
                }
            }
        raise AssertionError(f"unexpected query: {query}")

    def made(self, name):
        return [v for n, v in self.mutations if n == name]


def run(fake, event_name, event, **env):
    """Run the script's entry on EVENT, and return the run and what it printed."""
    values = {"REPOSITORY": REPO, "SERVER_URL": SERVER}
    values.update(env)
    out = io.StringIO()
    with mock.patch.dict(os.environ, {}, clear=False), contextlib.redirect_stdout(out):
        os.environ.pop("GITHUB_STEP_SUMMARY", None)
        job = posts.Run(fake, values)
        job.now = NOW
        job.main(event_name, event)
    return job, out.getvalue()


def section(body, label):
    """The text under '### LABEL' in a post body."""
    head = f"### {label}\n\n"
    assert head in body, f"no section {label!r} in:\n{body}"
    rest = body.split(head, 1)[1]
    return rest.split("\n\n### ", 1)[0].split("\n\n<!-- discussion-posts:", 1)[0]


def form(slug):
    return posts.Form(slug, posts.parse_yaml((FORMS / f"{slug}.yml").read_text("utf-8")))


def pull(number, title, labels=(), body="", sha=None, merged="2026-11-20T10:00:00Z"):
    return {
        "number": number,
        "title": title,
        "labels": [{"name": n} for n in labels],
        "body": body,
        "html_url": f"{SERVER}/{REPO}/pull/{number}",
        "merge_commit_sha": sha or f"sha{number}",
        "merged_at": merged,
        "user": {"login": f"person{number}", "type": "User"},
    }


def issue(number, title, labels=(), body="", **extra):
    data = {
        "number": number,
        "title": title,
        "labels": [{"name": n} for n in labels],
        "body": body,
        "html_url": f"{SERVER}/{REPO}/issues/{number}",
        "state": "open",
        "user": {"login": "asker"},
        "assignees": [],
    }
    data.update(extra)
    return data


PULL_BODY = textwrap.dedent(
    """\
    ## 📝 Summary

    <!-- guidance a reader never sees -->
    Renames the `token` input to `app-token`, so the name says which token it takes.

    ## 🔗 Linked Work

    Closes #7

    ## 💥 Risk & Rollback

    - Every caller that passes `token` fails until it passes `app-token`.

    ## 🧾 Footers

    BREAKING CHANGE: the `token` input is now `app-token`; rename it in each caller.
    """
)


@needs_yq
class RenderForms(unittest.TestCase):
    """The body follows the form exactly, as GitHub lays out a submitted form."""

    def test_every_field_shows_in_order_under_its_label_and_markdown_is_left_out(self):
        for slug in ("announcements", "general", "ideas", "q-a"):
            with self.subTest(slug=slug):
                data = posts.parse_yaml((FORMS / f"{slug}.yml").read_text("utf-8"))
                fields = [f for f in data["body"] if f["type"] != "markdown"]
                required = {
                    f["id"]: (f["attributes"].get("options") or ["x"])[0]
                    for f in fields
                    if f.get("validations", {}).get("required") and f["type"] != "checkboxes"
                }
                _, body = posts.Form(slug, data).render("T", required)
                self.assertEqual(
                    [line[4:] for line in body.split("\n") if line.startswith("### ")],
                    [f["attributes"]["label"] for f in fields],
                )
                for field in data["body"]:
                    if field["type"] == "markdown":
                        self.assertNotIn(field["attributes"]["value"].strip()[:40], body)

    def test_empty_fields_say_no_response_and_only_required_boxes_are_ticked(self):
        with self.assertRaises(posts.Missing) as caught:
            form("general").render("T", {})
        self.assertIn("Message", str(caught.exception))
        _, body = form("general").render("T", {"kind": "A general discussion", "message": "Hello"})
        self.assertEqual(section(body, "🔗 Links"), "_No response_")
        checklist = section(body, "☑️ Before You Post").split("\n")
        # GitHub submits the form only once its required boxes are ticked: here the first two.
        self.assertEqual([line[:6] for line in checklist], ["- [X] ", "- [X] ", "- [ ] "])

    def test_a_field_that_renders_as_code_is_fenced_and_a_fence_inside_is_outrun(self):
        values = {
            "topic": "Configuring it",
            "question": "Why?",
            "goal": "To know",
            "output": "Error: ```bad```",
        }
        _, body = form("q-a").render("T", values)
        self.assertEqual(section(body, "🧾 Error Output"), "````text\nError: ```bad```\n````")

    def test_a_dropdown_takes_an_exact_option_or_falls_back_to_something_else(self):
        values = {"kind": "Not an option", "message": "Hi"}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            _, body = form("general").render("T", values)
        self.assertEqual(section(body, "🏷️ What Kind Of Post Is It?"), "Something else")
        self.assertIn("::warning", out.getvalue())
        values = {"kind": ["Not an option", "Feedback"], "message": "Hi"}
        _, body = form("general").render("T", values)
        self.assertEqual(section(body, "🏷️ What Kind Of Post Is It?"), "Feedback")
        values = {"kind": ["Feedback", "An introduction"], "message": "Hi"}
        _, body = form("general").render("T", values)
        self.assertEqual(section(body, "🏷️ What Kind Of Post Is It?"), "Feedback")

    def test_a_required_dropdown_with_no_option_and_no_fallback_is_missing(self):
        with self.assertRaises(posts.Missing) as caught:
            form("announcements").render(
                "T", {"kind": "A release", "announcement": "x", "urgency": "Maybe"}
            )
        self.assertIn("Do Readers Need To Act?", str(caught.exception))

    def test_an_optional_checkbox_is_ticked_only_by_a_word_in_its_label(self):
        values = {
            "kind": "A release",
            "announcement": "x",
            "urgency": "No action is needed",
            "checklist": ["who is affected"],
        }
        _, body = form("announcements").render("T", values)
        lines = section(body, "☑️ Before You Post").split("\n")
        # The first box is required, so it is always ticked; the second by its word.
        self.assertEqual([line[:6] for line in lines], ["- [X] ", "- [X] ", "- [ ] "])
        _, body = form("announcements").render("T", {**values, "checklist": []})
        lines = section(body, "☑️ Before You Post").split("\n")
        self.assertEqual([line[:6] for line in lines], ["- [X] ", "- [ ] ", "- [ ] "])

    def test_the_form_title_prefix_and_labels_are_used(self):
        data = {
            "title": "[News] ",
            "labels": "news",
            "body": [{"type": "input", "id": "a", "attributes": {"label": "A"}}],
        }
        made = posts.Form("x", data)
        self.assertEqual(made.render("Hello", {"a": "1"}), ("[News] Hello", "### A\n\n1"))
        self.assertEqual(made.labels, ["news"])

    def test_a_multiple_choice_dropdown_joins_its_options(self):
        data = {
            "body": [
                {
                    "type": "dropdown",
                    "id": "d",
                    "attributes": {"label": "D", "multiple": True, "options": ["a", "b", "c"]},
                }
            ]
        }
        self.assertEqual(posts.Form("x", data).render("T", {"d": ["c", "a"]})[1], "### D\n\nc, a")


@needs_yq
class FormContract(unittest.TestCase):
    """Every field and option the script fills exists in the real forms, so a form change that
    drops one fails here rather than in a post."""

    FILLED = {
        "announcements": {
            "kind",
            "version",
            "date",
            "announcement",
            "impact",
            "urgency",
            "action",
            "links",
            "checklist",
        },
        "general": {"kind", "message", "when", "links"},
        "ideas": {
            "kind",
            "problem",
            "impact",
            "alternatives",
            "idea",
            "success",
            "links",
            "looking",
        },
        "q-a": {
            "topic",
            "question",
            "goal",
            "tried",
            "happened",
            "example",
            "output",
            "version",
            "links",
        },
    }
    OPTIONS = {
        ("announcements", "kind"): [
            "A release",
            "A breaking change",
            "A deprecation or removal",
            "A change to policies or guidelines",
        ],
        ("announcements", "urgency"): [
            "No action is needed",
            "Action is recommended",
            "Action is required",
        ],
        ("general", "kind"): ["A general discussion", "Looking for help or collaborators"],
        ("ideas", "kind"): [option for _, option in posts.IDEA_KINDS] + [posts.FALLBACK],
        ("q-a", "topic"): [option for _, option in posts.QUESTION_TOPICS] + [posts.FALLBACK],
    }

    def test_every_field_s_label_leads_with_an_emoji(self):
        for slug in ("announcements", "general", "ideas", "q-a"):
            for field in form(slug).fields:
                label = field["attributes"]["label"]
                with self.subTest(slug=slug, label=label):
                    self.assertRegex(label, r"^[^\x00-\x7f]+ [A-Z]")

    def test_every_field_filled_is_in_its_form(self):
        for slug, ids in self.FILLED.items():
            with self.subTest(slug=slug):
                self.assertLessEqual(ids, form(slug).ids())

    def test_every_option_chosen_is_in_its_dropdown(self):
        for (slug, field), options in self.OPTIONS.items():
            with self.subTest(slug=slug, field=field):
                self.assertLessEqual(set(options), set(form(slug).options(field)))

    def test_the_words_that_tick_a_box_each_match_one_option(self):
        for slug, field, words in (
            ("announcements", "checklist", ["who is affected"]),
            ("ideas", "looking", ["feedback on the idea", "decision on whether it fits"]),
        ):
            labels = [o.lower() for o in form(slug).options(field)]
            for word in words:
                with self.subTest(word=word):
                    self.assertEqual(sum(word in label for label in labels), 1)

    def test_the_issue_fields_moved_across_exist_in_the_issue_forms(self):
        ids = set()
        for path in ISSUE_FORMS.glob("*.yml"):
            if path.name != "config.yml":
                data = posts.parse_yaml(path.read_text("utf-8"))
                ids |= {f.get("id") for f in data["body"]}
        for table in (posts.IDEA_FIELDS, posts.QUESTION_FIELDS):
            for target, sources in table.items():
                with self.subTest(target=target):
                    self.assertTrue(set(sources) & ids, sources)


@needs_yq
class ReleasePost(unittest.TestCase):
    def fake(self, discussion_url=f"{SERVER}/{REPO}/discussions/5", extra_routes=None):
        promotion = pull(
            20, "chore(promotion): 🚀 promote Experimental to Development", ["type: release"]
        )
        routes = {
            f"repos/{REPO}/releases/9": {
                "id": 9,
                "tag_name": "v2.0.0",
                "name": "v2.0.0",
                "body": "## What's Changed\n\n* Rename token by @a in #12",
                "html_url": f"{SERVER}/{REPO}/releases/tag/v2.0.0",
                "published_at": "2026-12-01T09:00:00Z",
                "discussion_url": discussion_url,
                "prerelease": False,
            },
            f"repos/{REPO}/releases": [
                {"tag_name": "v2.0.0", "published_at": "2026-12-01T09:00:00Z"},
                {"tag_name": "v1.4.0", "published_at": "2026-11-01T09:00:00Z"},
                {
                    "tag_name": "v1.5.0-rc.1",
                    "published_at": "2026-11-15T09:00:00Z",
                    "prerelease": True,
                },
            ],
            f"repos/{REPO}/compare/v1.4.0...v2.0.0": {
                "commits": [
                    {"sha": "sha20", "commit": {"message": "chore(promotion): 🚀 promote"}},
                    {"sha": "sha13", "commit": {"message": "fix(api): 🐛 x\n\nWhy."}},
                ]
            },
            f"repos/{REPO}/commits/sha20/pulls": [promotion],
            f"repos/{REPO}/pulls/20/commits": [{"sha": "sha12"}],
            f"repos/{REPO}/commits/sha12/pulls": [
                pull(12, "feat(api)!: ✨ rename the token input", ["semver: major"], PULL_BODY)
            ],
            f"repos/{REPO}/commits/sha13/pulls": [
                pull(13, "fix(api): 🔒 check the token's scope", ["type: security"])
            ],
        }
        routes.update(extra_routes or {})
        discussions = [
            {"id": "D_5", "number": 5, "url": f"{SERVER}/{REPO}/discussions/5", "body": "notes"}
        ]
        return FakeGitHub(routes=routes, discussions=discussions)

    def event(self, **extra):
        return {"release": {"id": 9, "prerelease": False, "draft": False, **extra}}

    def test_the_linked_discussion_is_filled_in_from_the_form(self):
        fake = self.fake()
        run(fake, "release", self.event())
        (update,) = fake.made("updateDiscussion")
        self.assertEqual(update["id"], "D_5")
        body = update["body"]
        self.assertEqual(section(body, "🏷️ What Kind Of Announcement Is It?"), "A release")
        self.assertEqual(section(body, "🔖 Version"), "v2.0.0")
        self.assertEqual(section(body, "🚦 Do Readers Need To Act?"), "Action is required")
        announcement = section(body, "📢 Announcement")
        self.assertTrue(
            announcement.startswith(
                "**v2.0.0** of `x` is out, published on December 1, 2026. It holds 2 changes "
                "since v1.4.0: 1 feature and 1 security fix."
            )
        )
        self.assertIn("**It breaks compatibility.** Rename the token input (#12)", announcement)
        self.assertIn("**It fixes a vulnerability** in #13.", announcement)
        # The release page holds the notes; the post points there rather than copying them.
        self.assertNotIn("What's Changed", announcement)
        self.assertNotIn("What changed", announcement)
        self.assertEqual(
            section(body, "📅 When It Takes Effect"), "Now: it was published on December 1, 2026."
        )
        action = section(body, "✅ Action Needed")
        self.assertIn("- The `token` input is now `app-token`; rename it in each caller.", action)
        self.assertIn("- Update to v2.0.0 soon: it fixes a vulnerability (#13).", action)
        self.assertTrue(action.startswith("Before you update to v2.0.0:"))
        links = section(body, "🔗 Links")
        self.assertIn(f"{SERVER}/{REPO}/compare/v1.4.0...v2.0.0", links)
        self.assertIn(f"- Release and its notes: {SERVER}/{REPO}/releases/tag/v2.0.0", links)
        self.assertNotIn("#12", links)
        self.assertNotIn("#20", links)
        self.assertIn("<!-- discussion-posts: release v2.0.0 -->", body)
        self.assertEqual(fake.made("createDiscussion"), [])

    def test_a_release_with_no_linked_discussion_starts_one(self):
        fake = self.fake(discussion_url=None)
        run(fake, "release", self.event())
        (made,) = fake.made("createDiscussion")
        self.assertEqual((made["category"], made["title"]), ("C_ann", "v2.0.0"))

    def test_a_discussion_a_person_started_gets_the_post_as_a_reply(self):
        # A release published by hand links a discussion its publisher wrote, which the
        # workflow's token can't edit; the post goes under it once, without the checkboxes.
        fake = self.fake()
        fake.discussions[0].update(viewerCanUpdate=False, comments={"nodes": []})
        _, out = run(fake, "release", self.event())
        self.assertEqual(fake.made("updateDiscussion"), [])
        self.assertEqual(fake.made("createDiscussion"), [])
        (reply,) = fake.made("addDiscussionComment")
        self.assertEqual(reply["id"], "D_5")
        body = reply["body"]
        self.assertEqual(section(body, "🚦 Do Readers Need To Act?"), "Action is required")
        self.assertIn("rename it in each caller", section(body, "✅ Action Needed"))
        self.assertNotIn("☑️ Before You Post", body)
        self.assertNotIn("- [X]", body)
        self.assertTrue(body.endswith("<!-- discussion-posts: release v2.0.0 -->"))
        self.assertIn(f"Replied with the release post v2.0.0: {SERVER}/{REPO}/discussions/5", out)

    def test_a_release_reply_is_not_made_twice(self):
        fake = self.fake()
        fake.discussions[0].update(
            viewerCanUpdate=False,
            comments={"nodes": [{"body": "...\n\n<!-- discussion-posts: release v2.0.0 -->"}]},
        )
        run(fake, "release", self.event())
        self.assertEqual(fake.mutations, [])

    def test_a_pre_release_posts_nothing(self):
        fake = self.fake()
        run(fake, "release", self.event(prerelease=True))
        self.assertEqual(fake.mutations, [])

    def test_a_plain_release_needs_no_action(self):
        fake = self.fake(
            extra_routes={
                f"repos/{REPO}/commits/sha12/pulls": [pull(12, "feat(api): ✨ add a flag")],
                f"repos/{REPO}/commits/sha13/pulls": [],
            }
        )
        run(fake, "release", self.event())
        body = fake.made("updateDiscussion")[0]["body"]
        self.assertEqual(section(body, "🚦 Do Readers Need To Act?"), "No action is needed")
        self.assertEqual(
            section(body, "✅ Action Needed"),
            "None. Update to v2.0.0 when it suits you to get the changes above.",
        )

    def test_the_release_post_is_skipped_when_announcements_is_missing(self):
        fake = self.fake()
        fake.categories = [c for c in CATEGORIES if c["slug"] != "announcements"]
        _, out = run(fake, "release", self.event())
        self.assertEqual(fake.mutations, [])
        self.assertIn("no discussion category 'announcements'", out)


@needs_yq
class ChangePosts(unittest.TestCase):
    def fake(self, pulls, files=()):
        routes = {
            f"repos/{REPO}/commits/abc/pulls": pulls,
            f"repos/{REPO}/releases": [
                {"tag_name": "v1.4.0", "published_at": "2026-11-01T09:00:00Z"}
            ],
        }
        for item in pulls:
            routes[f"repos/{REPO}/pulls/{item['number']}/files"] = [
                {"filename": name, "status": "modified"} for name in files
            ]
        return FakeGitHub(routes=routes)

    def push(self, ref="refs/heads/Development"):
        return {"ref": ref, "after": "abc", "commits": [{"id": "abc"}]}

    def test_a_breaking_change_is_announced_with_its_footer_and_risk(self):
        fake = self.fake(
            [pull(12, "feat(api)!: ✨ rename the token input", body=PULL_BODY, sha="abc")]
        )
        run(fake, "push", self.push())
        (made,) = fake.made("createDiscussion")
        self.assertEqual(made["title"], "Breaking change: Rename the token input")
        body = made["body"]
        self.assertEqual(section(body, "🏷️ What Kind Of Announcement Is It?"), "A breaking change")
        self.assertEqual(section(body, "🔖 Version"), "The release after v1.4.0")
        self.assertIn("Renames the `token` input", section(body, "📢 Announcement"))
        self.assertNotIn("guidance", body)
        self.assertTrue(
            section(body, "👥 Who It Affects").startswith(
                "- Every caller that passes `token` fails until it passes `app-token`.\n\n"
                "Anyone who relies on what it changes"
            )
        )
        self.assertEqual(section(body, "🚦 Do Readers Need To Act?"), "Action is required")
        self.assertIn("rename it in each caller", section(body, "✅ Action Needed"))
        self.assertIn(f"- Issue it closes, #7: {SERVER}/{REPO}/issues/7", section(body, "🔗 Links"))

    def test_a_post_that_exists_is_not_made_again(self):
        fake = self.fake([pull(12, "feat(api)!: ✨ x", sha="abc")])
        run(fake, "push", self.push())
        run(fake, "push", self.push())
        self.assertEqual(len(fake.made("createDiscussion")), 1)

    def test_a_push_to_another_branch_posts_nothing(self):
        fake = self.fake([pull(12, "feat(api)!: ✨ x", sha="abc")])
        run(fake, "push", self.push("refs/heads/Experimental"))
        run(fake, "push", self.push("refs/tags/v1.0.0"))
        self.assertEqual(fake.mutations, [])

    def test_an_ordinary_change_posts_nothing(self):
        fake = self.fake([pull(12, "fix(api): 🐛 x", ["semver: patch"], sha="abc")])
        run(fake, "push", self.push())
        self.assertEqual(fake.mutations, [])

    def test_a_deprecation_and_a_policy_change_are_each_announced(self):
        fake = self.fake(
            [pull(12, "docs(security): 📝 retire the old form", ["type: deprecation"], sha="abc")],
            files=[".github/SECURITY.md", "README.md", "docs/deep/CONTRIBUTING.md"],
        )
        run(fake, "push", self.push())
        deprecation, policy = fake.made("createDiscussion")
        self.assertEqual(
            section(deprecation["body"], "🏷️ What Kind Of Announcement Is It?"),
            "A deprecation or removal",
        )
        self.assertEqual(
            section(deprecation["body"], "🚦 Do Readers Need To Act?"), "Action is recommended"
        )
        self.assertEqual(policy["title"], "Policy change: Retire the old form")
        announcement = section(policy["body"], "📢 Announcement")
        self.assertIn("The security policy for `x` changed on", announcement)
        policies = announcement.split("#### 📄 The policies\n\n")[1].split("\n\n")[0]
        self.assertTrue(
            policies.startswith(
                f"- [The security policy]({SERVER}/{REPO}/blob/Development/.github/SECURITY.md)"
            )
        )
        self.assertNotIn("README", policies)
        self.assertNotIn("deep", policies)
        self.assertEqual(
            section(policy["body"], "✅ Action Needed"),
            "Read the policy listed under The policies before you next take part. If something "
            "in it is unclear, or you disagree with it, say so here.",
        )
        self.assertEqual(section(policy["body"], "🔖 Version"), "_No response_")

    def test_a_promotion_announces_the_changes_it_carries(self):
        fake = self.fake([pull(20, "chore(promotion): 🚀 promote", ["type: release"], sha="abc")])
        fake.routes[f"repos/{REPO}/pulls/20/commits"] = [{"sha": "s12"}]
        fake.routes[f"repos/{REPO}/commits/s12/pulls"] = [
            pull(12, "feat(api): ✨ rename it", ["semver: major"], sha="s12")
        ]
        fake.routes[f"repos/{REPO}/pulls/12/files"] = []
        run(fake, "push", self.push())
        (made,) = fake.made("createDiscussion")
        self.assertIn("discussion-posts: breaking pull-12", made["body"])

    def test_the_posts_input_turns_a_post_off(self):
        fake = self.fake([pull(12, "feat(api)!: ✨ x", sha="abc")])
        run(fake, "push", self.push(), POSTS="release,policy")
        self.assertEqual(fake.mutations, [])

    def test_an_unknown_post_fails_the_run(self):
        with self.assertRaises(SystemExit):
            posts.Run(FakeGitHub(), {"REPOSITORY": REPO, "POSTS": "release,polls"})


@needs_yq
class IssuePosts(unittest.TestCase):
    def fake(self):
        files, listing = issue_form_files()
        fake = FakeGitHub(files={**form_files(), **files})
        fake.routes[f"repos/{REPO}/contents/.github/ISSUE_TEMPLATE"] = listing
        return fake

    def labeled(self, item, label):
        return {"action": "labeled", "issue": item, "label": {"name": label}}

    FEATURE = textwrap.dedent(
        """\
        ### Before You Start

        - [X] I searched

        ### What Problem Would This Solve?

        I retype the same filter each day.

        ### How Much Would It Matter To You?

        It would save me real time or effort

        ### What Else Did You Consider?

        _No response_

        ### What Should Change?

        Save filters by name.

        ### How Would You Know It Works?

        A saved filter shows in the list.

        ### Anything Else?

        Like a browser bookmark.
        """
    )

    def test_a_help_label_posts_the_issue_as_looking_for_help(self):
        fake = self.fake()
        item = issue(3, "Add a dark theme", ["good first issue"], "### Details\n\nColors.")
        run(fake, "issues", self.labeled(item, "good first issue"))
        (made,) = fake.made("createDiscussion")
        self.assertEqual(
            (made["category"], made["title"]), ("C_gen", "Help wanted: Add a dark theme")
        )
        body = made["body"]
        self.assertEqual(
            section(body, "🏷️ What Kind Of Post Is It?"), "Looking for help or collaborators"
        )
        message = section(body, "💬 Message")
        self.assertIn("good first issue", message)
        # The gist, quoted, and the issue for the rest: the post doesn't copy the issue.
        self.assertIn(
            "#### 📌 What it's about\n\n> Colors.\n\nThe issue has the rest, and what's been "
            "said so far.",
            message,
        )
        self.assertNotIn("Details", message)
        self.assertIn("#### 🛠️ How to pick it up\n\n1. Read the issue", message)
        self.assertIn("3. Open a pull request that says `Closes #3`", message)
        self.assertEqual(
            section(body, "📍 When & Where"),
            "Open now, until someone takes #3 on: this post closes once the issue is assigned or "
            "closed, or loses its `good first issue` label.",
        )
        self.assertEqual(fake.writes, [])

    def test_the_idea_label_opens_the_feature_request_in_ideas_and_keeps_the_issue(self):
        fake = self.fake()
        item = issue(4, "Saved filters", ["type: feature", "type: discussion"], self.FEATURE)
        run(fake, "issues", self.labeled(item, "type: discussion"))
        (made,) = fake.made("createDiscussion")
        body = made["body"]
        self.assertEqual(made["category"], "C_ide")
        self.assertEqual(section(body, "🏷️ What Kind Of Idea Is It?"), "A new capability")
        self.assertEqual(section(body, "🎯 Problem"), "I retype the same filter each day.")
        self.assertEqual(section(body, "💡 Idea"), "Save filters by name.")
        self.assertEqual(
            section(body, "🏁 How You'd Know It Worked"), "A saved filter shows in the list."
        )
        self.assertEqual(section(body, "🔀 Workarounds & Alternatives"), "_No response_")
        self.assertIn("It would save me real time", section(body, "👥 Who It Would Help"))
        links = section(body, "🔗 Links & Examples")
        self.assertIn("Like a browser bookmark.", links)
        self.assertIn("**📍 Where this came from**\n\n@asker opened #4 on December 1, 2026.", links)
        looking = section(body, "🙋 What Are You Looking For?")
        self.assertIn("- [X] Feedback on the idea", looking)
        self.assertIn("- [X] A decision on whether it fits", looking)
        self.assertIn("- [ ] I'd like to help build it", looking)
        self.assertEqual(
            [line[:6] for line in section(body, "☑️ Before You Post").split("\n")],
            ["- [X] ", "- [X] ", "- [ ] "],
        )
        ((method, path, fields),) = fake.writes
        self.assertEqual((method, path), ("POST", f"repos/{REPO}/issues/4/comments"))
        self.assertIn(f"{SERVER}/{REPO}/discussions/", fields["body"])

    def test_the_question_label_moves_a_bug_report_to_q_a_and_closes_the_issue(self):
        fake = self.fake()
        # The headings are the bug report form's own labels.
        data = posts.parse_yaml((ISSUE_FORMS / "Bug-Report.yml").read_text("utf-8"))
        labels = {f["id"]: f["attributes"]["label"] for f in data["body"] if f.get("id")}
        body = (
            f"### {labels['actual']}\n\nIt crashed.\n\n### {labels['steps']}\n\n1. Run it\n\n"
            f"### {labels['logs']}\n\nTraceback\n\n### {labels['version']}\n\nv1.2.0"
        )
        item = issue(5, "Why does it crash?", ["type: bug", "question"], body)
        run(fake, "issues", self.labeled(item, "question"))
        (made,) = fake.made("createDiscussion")
        post = made["body"]
        self.assertEqual(made["category"], "C_qa")
        self.assertEqual(section(post, "🏷️ What Is It About?"), "An error or an unexpected result")
        self.assertEqual(section(post, "❓ Question"), "Why does it crash?")
        self.assertEqual(section(post, "⚠️ What Happened Instead?"), "It crashed.")
        self.assertEqual(section(post, "🪜 Steps Or A Small Example"), "1. Run it")
        self.assertEqual(section(post, "🧾 Error Output"), "```text\nTraceback\n```")
        self.assertEqual(section(post, "🖥️ Version And Setup"), "v1.2.0")
        self.assertIn("@asker opened #5 on", section(post, "🔗 Related Links"))
        comment, close = fake.writes
        self.assertEqual(comment[1], f"repos/{REPO}/issues/5/comments")
        self.assertEqual(
            close,
            ("PATCH", f"repos/{REPO}/issues/5", {"state": "closed", "state_reason": "not_planned"}),
        )

    def test_a_question_with_no_form_answers_keeps_its_whole_body_as_the_goal(self):
        fake = self.fake()
        item = issue(6, "How do I pin it?", ["question"], "I want to pin a version.")
        run(fake, "issues", self.labeled(item, "question"))
        post = fake.made("createDiscussion")[0]["body"]
        self.assertEqual(section(post, "🏷️ What Is It About?"), "Something else")
        self.assertEqual(section(post, "🧭 What Are You Trying To Do?"), "I want to pin a version.")

    def test_a_question_left_unposted_keeps_its_issue_open(self):
        fake = self.fake()
        fake.categories = [c for c in CATEGORIES if c["slug"] != "q-a"]
        run(fake, "issues", self.labeled(issue(6, "Q", ["question"], "Body"), "question"))
        self.assertEqual((fake.mutations, fake.writes), ([], []))

    def test_other_labels_closed_issues_and_pull_requests_post_nothing(self):
        fake = self.fake()
        run(fake, "issues", self.labeled(issue(7, "x", ["type: bug"]), "type: bug"))
        run(fake, "issues", self.labeled(issue(8, "x", state="closed"), "question"))
        run(fake, "issues", self.labeled(issue(9, "x", pull_request={}), "question"))
        self.assertEqual((fake.mutations, fake.writes), ([], []))

    def test_the_owner_s_forms_serve_a_repository_without_its_own(self):
        fake = self.fake()
        fake.files = {k.replace(REPO, "tannergolden/.github"): v for k, v in fake.files.items()}
        run(fake, "issues", self.labeled(issue(3, "Help", ["help wanted"], "x"), "help wanted"))
        self.assertEqual(len(fake.made("createDiscussion")), 1)


@needs_yq
class MonthlySummary(unittest.TestCase):
    SPAN = "2026-11-01..2026-11-30"

    def fake(self, merged=(), opened=0, closed=0):
        q = f"search/issues?q=repo:{REPO}"
        return FakeGitHub(
            routes={
                f"{q}+is:pr+is:merged+base:Development+merged:{self.SPAN}&per_page=100": {
                    "items": list(merged)
                },
                f"{q}+is:issue+created:{self.SPAN}&per_page=100": {
                    "items": [issue(30 + n, f"Opened {n}") for n in range(opened)]
                },
                f"{q}+is:issue+closed:{self.SPAN}&per_page=100": {
                    "items": [
                        issue(40 + n, f"Closed {n}", state="closed", state_reason="completed")
                        for n in range(closed)
                    ]
                },
                f"repos/{REPO}/releases": [
                    {
                        "tag_name": "v1.4.0",
                        "name": "v1.4.0",
                        "published_at": "2026-11-03T09:00:00Z",
                        "html_url": f"{SERVER}/{REPO}/releases/tag/v1.4.0",
                    }
                ],
            }
        )

    def test_the_first_of_the_month_sums_up_the_month_before(self):
        merged = [
            pull(12, "feat(api): ✨ add a flag", ["type: feature"]),
            pull(13, "fix(api): 🐛 fix it", ["type: bug"]),
            pull(20, "chore(promotion): 🚀 promote", ["type: release"]),
        ]
        fake = self.fake(merged, opened=4, closed=2)
        run(fake, "schedule", {}, POSTS="summary")
        (made,) = fake.made("createDiscussion")
        self.assertEqual((made["category"], made["title"]), ("C_gen", "November 2026 in x"))
        message = section(made["body"], "💬 Message")
        self.assertIn("#### 🔀 Changes merged (2)", message)
        self.assertIn("- Add a flag (#12)", message)
        self.assertIn("1 release and 2 changes merged, with 4 issues opened and 2 closed", message)
        self.assertNotIn("#20", message)
        self.assertIn("[v1.4.0]", message)
        # What the month's issues came to, not a copy of the list the links lead to.
        self.assertIn(
            "#### 🐞 Issues\n\nAll 2 closed were closed as done. All 4 opened are still open.",
            message,
        )
        self.assertNotIn("#30", message)
        self.assertNotIn("#40", message)
        self.assertIn("[person12](https://github.com/person12)", message)
        self.assertEqual(
            section(made["body"], "📍 When & Where"),
            "All of November 2026: November 1 to 30, 2026.",
        )
        self.assertIn("discussion-posts: summary 2026-11", made["body"])

    def test_a_quiet_month_gets_no_summary(self):
        fake = self.fake()
        fake.routes[f"repos/{REPO}/releases"] = []
        run(fake, "schedule", {}, POSTS="summary")
        self.assertEqual(fake.mutations, [])

    def test_other_days_post_no_summary(self):
        fake = self.fake([pull(12, "feat: ✨ x")])
        job = posts.Run(fake, {"REPOSITORY": REPO, "POSTS": "summary"})
        job.now = NOW.replace(day=2)
        with contextlib.redirect_stdout(io.StringIO()):
            job.main("schedule", {})
        self.assertEqual(fake.mutations, [])


class Sweep(unittest.TestCase):
    def node(self, number, kind, key, created, comments=(), **extra):
        return {
            "id": f"D_{number}",
            "number": number,
            "url": f"{SERVER}/{REPO}/discussions/{number}",
            "body": f"### A\n\nb\n\n<!-- discussion-posts: {kind} {key} -->",
            "createdAt": created,
            "isAnswered": False,
            "answerChosenAt": None,
            "comments": {"nodes": [{"createdAt": c} for c in comments]},
            **extra,
        }

    def closed(self, fake):
        return [(v["id"], v["reason"]) for v in fake.made("closeDiscussion")]

    def test_announcements_close_after_the_set_quiet_days(self):
        fake = FakeGitHub(
            discussions=[
                self.node(1, "release", "v1.0.0", "2026-10-01T00:00:00Z"),
                self.node(
                    2, "breaking", "pull-3", "2026-10-01T00:00:00Z", ["2026-11-20T00:00:00Z"]
                ),
                self.node(3, "summary", "2026-10", "2026-11-01T12:00:00Z"),
                {**self.node(4, "release", "v0.9.0", "2026-01-01T00:00:00Z"), "body": "by hand"},
            ]
        )
        run(fake, "schedule", {}, POSTS="close")
        self.assertEqual(self.closed(fake), [("D_1", "OUTDATED"), ("D_3", "OUTDATED")])
        (note, _) = fake.made("addDiscussionComment")
        self.assertIn("no new comments for 30 days", note["body"])

    def test_the_close_after_days_input_sets_the_wait(self):
        fake = FakeGitHub(discussions=[self.node(1, "policy", "pull-2", "2026-11-20T00:00:00Z")])
        run(fake, "schedule", {}, POSTS="close", CLOSE_AFTER_DAYS="7")
        self.assertEqual(self.closed(fake), [("D_1", "OUTDATED")])

    def test_an_answered_question_closes_once_quiet_and_an_open_one_stays(self):
        fake = FakeGitHub(
            discussions=[
                self.node(
                    1,
                    "question",
                    "issue-2",
                    "2026-09-01T00:00:00Z",
                    isAnswered=True,
                    answerChosenAt="2026-10-01T00:00:00Z",
                ),
                self.node(3, "question", "issue-4", "2026-09-01T00:00:00Z"),
            ]
        )
        run(fake, "schedule", {}, POSTS="close")
        self.assertEqual(self.closed(fake), [("D_1", "RESOLVED")])

    def test_help_and_idea_posts_follow_their_issue(self):
        fake = FakeGitHub(
            routes={
                f"repos/{REPO}/issues/2": issue(
                    2, "a", ["help wanted"], assignees=[{"login": "z"}]
                ),
                f"repos/{REPO}/issues/3": issue(3, "b", ["help wanted"]),
                f"repos/{REPO}/issues/4": issue(4, "c", [], state="closed"),
                f"repos/{REPO}/issues/5": issue(5, "d", state="closed", state_reason="not_planned"),
                f"repos/{REPO}/issues/6": issue(6, "e", state="closed", state_reason="completed"),
                f"repos/{REPO}/issues/7": issue(7, "f"),
            },
            discussions=[
                self.node(12, "help", "issue-2", "2026-11-30T00:00:00Z"),
                self.node(13, "help", "issue-3", "2026-11-30T00:00:00Z"),
                self.node(14, "help", "issue-4", "2026-11-30T00:00:00Z"),
                self.node(15, "idea", "issue-5", "2026-11-30T00:00:00Z"),
                self.node(16, "idea", "issue-6", "2026-11-30T00:00:00Z"),
                self.node(17, "idea", "issue-7", "2026-01-01T00:00:00Z"),
            ],
        )
        run(fake, "schedule", {}, POSTS="close")
        self.assertEqual(
            self.closed(fake),
            [
                ("D_12", "RESOLVED"),
                ("D_14", "RESOLVED"),
                ("D_15", "OUTDATED"),
                ("D_16", "RESOLVED"),
            ],
        )

    def test_a_help_post_closes_when_its_issue_stops_asking(self):
        fake = FakeGitHub(
            routes={f"repos/{REPO}/issues/2": issue(2, "a", ["type: bug"])},
            discussions=[self.node(12, "help", "issue-2", "2026-11-30T00:00:00Z")],
        )
        run(fake, "schedule", {}, POSTS="close")
        self.assertEqual(self.closed(fake), [("D_12", "OUTDATED")])

    def test_a_note_says_why_before_each_close(self):
        fake = FakeGitHub(discussions=[self.node(1, "release", "v1", "2026-01-01T00:00:00Z")])
        run(fake, "schedule", {}, POSTS="close")
        self.assertEqual(
            [n for n, _ in fake.mutations], ["addDiscussionComment", "closeDiscussion"]
        )


class Helpers(unittest.TestCase):
    def test_subject_drops_the_type_scope_emoji_and_number(self):
        self.assertEqual(posts.subject("feat(api)!: ✨ rename it (#12)"), "Rename it")
        self.assertEqual(posts.subject("fix: `x` breaks"), "`x` breaks")

    def test_demote_moves_headings_under_the_form_s_and_leaves_code_alone(self):
        text = "## A\n\n### B\n\n```\n# not a heading\n```"
        self.assertEqual(posts.demote(text), "#### A\n\n##### B\n\n```\n# not a heading\n```")
        self.assertEqual(posts.demote("##### Deep"), "##### Deep")

    def test_footers_keep_their_continuation_lines_and_stop_at_the_next_trailer(self):
        text = (
            "Title\n\nWhy.\n\nBREAKING CHANGE: the input is gone,\nso pass the other one.\n"
            "Signed-off-by: A <a@b>"
        )
        self.assertEqual(posts.footers(text), ["The input is gone, so pass the other one."])

    def test_sections_key_headings_without_emoji(self):
        found = posts.sections(PULL_BODY)
        self.assertIn("risk & rollback", found)
        self.assertTrue(found["summary"].startswith("Renames"))


class TrialFindings(unittest.TestCase):
    """What the live trial showed a post got wrong."""

    SIGNED = "Body text.\n\n---\n_Generated by [a tool](https://example.com)_\n"

    def test_a_closing_signature_is_dropped_but_a_rule_mid_text_stays(self):
        self.assertEqual(posts.strip_comments(self.SIGNED), "Body text.")
        kept = "One.\n\n---\n\nTwo, a whole paragraph."
        self.assertEqual(posts.strip_comments(kept), kept)
        note = "One.\n\n---\n_Thanks for reading._"
        self.assertEqual(posts.strip_comments(note), note)

    def test_rollback_steps_are_left_out_of_who_it_affects(self):
        risk = (
            "- Every caller that passes `token` fails.\n  It fails at once.\n"
            "- Roll back by reverting this pull request.\n* Rollback: revert it."
        )
        self.assertEqual(
            posts.for_readers(risk),
            "- Every caller that passes `token` fails.\n  It fails at once.",
        )
        self.assertEqual(posts.for_readers("- Revert it to undo."), "")

    def test_changes_group_by_label_then_by_title_type_in_a_set_order(self):
        pulls = [
            pull(4, "docs(api): 📝 explain it"),
            pull(3, "chore: 🔧 tidy", ["type: security"]),
            pull(2, "feat(api): ✨ add it"),
            pull(1, "update things"),
        ]
        self.assertEqual(
            [(name, [p["number"] for p in group]) for name, group in posts.grouped(pulls)],
            [("Features", [2]), ("Security", [3]), ("Docs", [4]), ("Other changes", [1])],
        )


@needs_yq
class TrialPosts(unittest.TestCase):
    def test_a_deprecation_title_does_not_say_it_twice(self):
        fake = FakeGitHub(
            routes={
                f"repos/{REPO}/commits/abc/pulls": [
                    pull(
                        9,
                        "refactor(api): ♻️ deprecate the v1 endpoints",
                        ["type: deprecation"],
                        sha="abc",
                    )
                ],
                f"repos/{REPO}/pulls/9/files": [],
                f"repos/{REPO}/releases": [],
            }
        )
        run(fake, "push", {"ref": "refs/heads/Development", "after": "abc", "commits": []})
        self.assertEqual(fake.made("createDiscussion")[0]["title"], "Deprecate the v1 endpoints")

    def test_a_help_post_quotes_the_issue_s_gist_and_drops_its_signature(self):
        fake = FakeGitHub()
        item = issue(
            1,
            "Add a dark theme",
            ["help wanted"],
            "### Details\n\nColors." + "\n\n---\n_Generated by x_",
        )
        run(fake, "issues", {"action": "labeled", "issue": item, "label": {"name": "help wanted"}})
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        self.assertIn("#### 📌 What it's about\n\n> Colors.\n\n", message)
        self.assertNotIn("### Details", message)
        self.assertNotIn("Generated by", message)

    def test_a_moved_bug_report_s_goal_is_what_it_expected_and_its_log_is_fenced_once(self):
        files, listing = issue_form_files()
        fake = FakeGitHub(files={**form_files(), **files})
        fake.routes[f"repos/{REPO}/contents/.github/ISSUE_TEMPLATE"] = listing
        body = (
            "### What Happened?\n\nIt stops.\n\n### What Did You Expect?\n\nA full file.\n\n"
            "### Any Error Or Log Output?\n\n```text\nError: EPIPE\n```"
        )
        item = issue(3, "Why?", ["type: bug"], body)
        run(fake, "issues", {"action": "labeled", "issue": item, "label": {"name": "question"}})
        post = fake.made("createDiscussion")[0]["body"]
        self.assertEqual(section(post, "🧭 What Are You Trying To Do?"), "A full file.")
        self.assertEqual(section(post, "🧾 Error Output"), "```text\nError: EPIPE\n```")

    def test_the_summary_thanks_others_but_not_the_owner(self):
        q = f"search/issues?q=repo:{REPO}"
        span = "2026-11-01..2026-11-30"
        owner = pull(12, "feat: ✨ x")
        owner["user"]["login"] = "tannergolden"
        fake = FakeGitHub(
            routes={
                f"{q}+is:pr+is:merged+base:Development+merged:{span}&per_page=100": {
                    "items": [owner, pull(13, "fix: 🐛 y")]
                },
                f"{q}+is:issue+created:{span}&per_page=100": {"items": []},
                f"{q}+is:issue+closed:{span}&per_page=100": {"items": []},
                f"repos/{REPO}/releases": [],
            }
        )
        run(fake, "schedule", {}, POSTS="summary")
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        thanks = message.split("#### 🙌 People\n\n", 1)[1].split("\n\n", 1)[0]
        self.assertTrue(thanks.startswith("Thanks to [person13]"), thanks)
        self.assertNotIn("[tannergolden]", thanks)


@needs_yq
class Entry(unittest.TestCase):
    """main() with a fake gh on the PATH, as the workflow runs it."""

    def test_main_reads_the_event_and_calls_gh_as_the_runner_has_it(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder, "gh.log")
            gh = Path(folder, "gh")
            gh.write_text(
                f"#!{sys.executable}\n"
                + textwrap.dedent(
                    f"""\
                    import json, sys
                    args = sys.argv[1:]
                    data = sys.stdin.read() if "--input" in args else ""
                    with open({str(log)!r}, "a") as out:
                        out.write(json.dumps([args, data]) + "\\n")
                    if args[-1] == "repos/{REPO}":
                        print(json.dumps([{{"default_branch": "Development"}}]))
                    elif args[1] == "graphql":
                        print(json.dumps({{"data": {{"repository": {{"discussions": {{
                            "pageInfo": {{"hasNextPage": False}}, "nodes": []}}}}}}}}))
                    """
                )
            )
            gh.chmod(0o755)
            event = Path(folder, "event.json")
            event.write_text(json.dumps({}))
            summary = Path(folder, "summary.md")
            env = {
                "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
                "GITHUB_EVENT_PATH": str(event),
                "GITHUB_EVENT_NAME": "schedule",
                "GITHUB_STEP_SUMMARY": str(summary),
                "REPOSITORY": REPO,
                "POSTS": "close",
            }
            done = subprocess.run(
                [sys.executable, "-I", str(SCRIPT)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            calls = [json.loads(line) for line in log.read_text().splitlines()]
            args, data = calls[0]
            self.assertEqual(args[:3], ["api", "graphql", "--input"])
            self.assertIn("states: [OPEN]", json.loads(data)["query"])
            self.assertIn("Nothing to post or close.", summary.read_text())

    def test_a_failed_gh_call_fails_the_run_with_its_error(self):
        with tempfile.TemporaryDirectory() as folder:
            gh = Path(folder, "gh")
            gh.write_text(
                f"#!{sys.executable}\nimport sys\nsys.stderr.write('HTTP 403')\nsys.exit(1)\n"
            )
            gh.chmod(0o755)
            event = Path(folder, "event.json")
            event.write_text("{}")
            env = {
                "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
                "GITHUB_EVENT_PATH": str(event),
                "GITHUB_EVENT_NAME": "schedule",
                "REPOSITORY": REPO,
                "POSTS": "close",
            }
            done = subprocess.run(
                [sys.executable, "-I", str(SCRIPT)], env=env, capture_output=True, text=True
            )
            self.assertEqual(done.returncode, 1)
            self.assertIn("::error title=Discussion posts::", done.stdout)
            self.assertIn("HTTP 403", done.stdout)


INFO = {
    "default_branch": "Development",
    "full_name": REPO,
    "description": "Saves and shares search filters",
    "topics": ["search", "filters"],
    "homepage": "https://x.example",
    "stargazers_count": 12,
    "forks_count": 3,
    "subscribers_count": 1,
}
GUIDE = "## 🧰 Setup\n\nx\n\n## Tests\n\ny\n\n## Commits\n\nz\n"


def rich(fake):
    """FAKE, with the details a real repository gives: its description, languages, contributing
    guide and the other issues that ask for help."""
    fake.routes[f"repos/{REPO}"] = INFO
    fake.routes[f"repos/{REPO}/languages"] = {"Python": 750, "Shell": 250}
    fake.routes[f"repos/{REPO}/community/profile"] = {
        "files": {
            "contributing": {
                "html_url": f"{SERVER}/tannergolden/.github/blob/Development/CONTRIBUTING.md",
                # GitHub's API link for an inherited guide names this repository's path.
                "url": f"https://api.github.com/repos/{REPO}/contents/.github/CONTRIBUTING.md",
            }
        }
    }
    fake.files["repos/tannergolden/.github/contents/CONTRIBUTING.md"] = GUIDE
    fake.routes[f"repos/{REPO}/issues?labels=help%20wanted&state=open&per_page=10"] = [
        issue(3, "Add a dark theme"),
        issue(40, "Add a high-contrast theme"),
        issue(41, "Not an issue", pull_request={}),
    ]
    return fake


def follows(test, body, slug):
    """Check BODY is exactly what GitHub makes of the SLUG form, submitted: every field and only
    those, in order, under their labels, each value the kind its field takes."""
    fields = form(slug).fields
    labels = [f["attributes"]["label"] for f in fields]
    outside, in_code = [], False
    for line in body.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            in_code = not in_code
        elif not in_code and re.match(r"^#{1,3} ", line):
            outside.append(line)
    test.assertEqual(outside, [f"### {label}" for label in labels])
    test.assertTrue(body.startswith(f"### {labels[0]}\n\n"))
    test.assertRegex(body, r"\n\n<!-- discussion-posts: [a-z]+ \S+ -->\Z")
    for field in fields:
        attributes = field["attributes"]
        value = section(body, attributes["label"])
        required = bool(field.get("validations", {}).get("required"))
        with test.subTest(slug=slug, field=field["id"]):
            if required:
                test.assertNotEqual(value, posts.NO_RESPONSE)
            if field["type"] == "input":
                test.assertNotIn("\n", value)
            elif field["type"] == "dropdown" and value != posts.NO_RESPONSE:
                test.assertIn(value, attributes["options"])
            elif field["type"] == "checkboxes":
                lines = value.split("\n")
                options = attributes["options"]
                test.assertEqual([line[6:] for line in lines], [o["label"] for o in options])
                for line, option in zip(lines, options, strict=True):
                    test.assertIn(line[:6], ("- [X] ", "- [ ] "))
                    if option.get("required"):
                        test.assertEqual(line[:6], "- [X] ")
            elif attributes.get("render") and value != posts.NO_RESPONSE:
                test.assertRegex(value, r"\A```\S*\n[\s\S]*\n```\Z")


BUG = (
    "### What Happened?\n\nThe export stops.\n\n### What Did You Expect?\n\nA full file.\n\n"
    "### Which Version?\n\nv0.1.0\non Linux\n\n### Any Error Or Log Output?\n\n"
    "```text\nError: EPIPE\n```"
)


@needs_yq
class FollowsTheForms(unittest.TestCase):
    """Every post, plain and with every detail, is laid out 1:1 as its form is."""

    def made(self):
        bodies = []
        # Release: the release's own discussion is filled in.
        fake = ReleasePost("run").fake()
        run(fake, "release", ReleasePost("run").event())
        bodies.append(("announcements", fake.made("updateDiscussion")[0]["body"]))
        # Breaking change, deprecation and policy change.
        change = ChangePosts("run")
        fake = change.fake([pull(12, "feat(api)!: ✨ rename it", body=PULL_BODY, sha="abc")])
        run(fake, "push", change.push())
        bodies += [("announcements", d["body"]) for d in fake.discussions]
        fake = change.fake(
            [pull(13, "docs: 📝 retire it", ["type: deprecation"], sha="abc")],
            files=[".github/SECURITY.md"],
        )
        run(fake, "push", change.push())
        bodies += [("announcements", d["body"]) for d in fake.discussions]
        # Help, idea and question, with every detail.
        issues = IssuePosts("run")
        fake = rich(issues.fake())
        item = issue(3, "Add a dark theme", ["help wanted"], "### Details\n\n`theme.css`")
        run(fake, "issues", issues.labeled(item, "help wanted"))
        feature = issue(4, "Saved filters", ["type: feature"], IssuePosts.FEATURE)
        run(fake, "issues", issues.labeled(feature, "type: discussion"))
        run(fake, "issues", issues.labeled(issue(5, "Why?", ["type: bug"], BUG), "question"))
        bodies += [(None, d["body"]) for d in fake.discussions]
        # Monthly summary.
        fake = MonthlySummary("run").fake([pull(12, "feat: ✨ x")], opened=2, closed=1)
        run(fake, "schedule", {}, POSTS="summary")
        bodies.append(("general", fake.made("createDiscussion")[0]["body"]))
        return bodies

    def test_every_post_has_every_field_of_its_form_in_order_and_nothing_else(self):
        bodies = self.made()
        kinds = [posts.MARKER_RE.search(body).group("kind") for _, body in bodies]
        self.assertEqual(
            kinds,
            ["release", "breaking", "deprecation", "policy", "help", "idea", "question", "summary"],
        )
        for slug, body in bodies:
            if slug is None:
                kind = posts.MARKER_RE.search(body).group("kind")
                slug = {"help": "general", "idea": "ideas", "question": "q-a"}[kind]
            follows(self, body, slug)

    def test_a_form_s_prefilled_text_default_option_and_one_line_input_are_kept(self):
        data = {
            "body": [
                {"type": "textarea", "id": "a", "attributes": {"label": "A", "value": "Hi"}},
                {
                    "type": "dropdown",
                    "id": "b",
                    "attributes": {"label": "B", "options": ["One", "Two"], "default": 1},
                },
                {"type": "input", "id": "c", "attributes": {"label": "C"}},
            ]
        }
        _, body = posts.Form("x", data).render("T", {"c": "two\nlines"})
        self.assertEqual(body, "### A\n\nHi\n\n### B\n\nTwo\n\n### C\n\ntwo lines")


@needs_yq
class PostDetails(unittest.TestCase):
    """Each post carries the facts a reader would otherwise go and look up."""

    def test_a_help_post_gives_the_gist_the_guide_and_other_issues_not_copies(self):
        issues = IssuePosts("run")
        fake = rich(issues.fake())
        item = issue(
            3,
            "Add a dark theme",
            ["help wanted"],
            "### Details\n\nThe colours are in `theme.css` and `src/ui/`; see `v1.2.0`.",
            created_at="2026-11-21T08:00:00Z",
            comments=2,
            reactions={"+1": 3},
            milestone={"title": "v2", "html_url": f"{SERVER}/{REPO}/milestone/1", "due_on": None},
        )
        run(fake, "issues", issues.labeled(item, "help wanted"))
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        self.assertIn("It has been waiting since November 21, 2026 (10 days ago).", message)
        self.assertIn(
            "#### 📌 What it's about\n\n> The colours are in `theme.css` and `src/ui/`; see "
            "`v1.2.0`.\n\nThe issue has the rest",
            message,
        )
        # The issue's facts are on the issue, and the project's on its page.
        self.assertNotIn("at a glance", message)
        self.assertNotIn("About the project", message)
        self.assertNotIn("12 stars", message)
        self.assertIn("for how changes are made here: it covers Setup, Tests and Commits.", message)
        others = message.split("#### 🙋 Other issues that need a hand\n\n", 1)[1]
        self.assertEqual(others, f"- [#40: Add a high-contrast theme]({SERVER}/{REPO}/issues/40)")
        links = section(fake.made("createDiscussion")[0]["body"], "🔗 Links")
        self.assertIn(f"- README: {SERVER}/{REPO}#readme", links)

    def test_an_idea_gives_its_interest_related_items_and_what_happens_next(self):
        issues = IssuePosts("run")
        fake = issues.fake()
        words = "+".join(posts.keywords("Saved search filters"))
        fake.routes[f"search/issues?q=repo:{REPO}+is:issue+in:title+{words}&per_page=6"] = {
            "items": [
                issue(4, "Saved search filters"),
                issue(9, "Share search filters", state="closed"),
            ]
        }
        fake.search[f"repo:{REPO} in:title " + " ".join(posts.keywords("Saved search filters"))] = [
            {
                "number": 2,
                "title": "Filters by name?",
                "url": f"{SERVER}/{REPO}/discussions/2",
                "isAnswered": True,
                "closed": False,
            }
        ]
        item = issue(4, "Saved search filters", ["type: feature"], IssuePosts.FEATURE, comments=1)
        item["reactions"] = {"+1": 5}
        run(fake, "issues", issues.labeled(item, "type: discussion"))
        body = fake.made("createDiscussion")[0]["body"]
        self.assertIn(
            "Interest so far on #4: 5 👍 reactions and 1 comment. A 👍 on this post counts too.",
            section(body, "👥 Who It Would Help"),
        )
        links = section(body, "🔗 Links & Examples")
        self.assertIn(
            f"- Issue [#9: Share search filters]({SERVER}/{REPO}/issues/9), closed\n"
            f"- Discussion [#2: Filters by name?]({SERVER}/{REPO}/discussions/2), answered",
            links,
        )
        self.assertNotIn("#4: Saved", links)
        # The issue stays open and is linked, so the post doesn't repeat what it shows.
        self.assertTrue(links.startswith(f"- From #4: {SERVER}/{REPO}/issues/4"))
        self.assertNotIn("at a glance", links)
        self.assertNotIn("Labels", links)
        self.assertEqual(section(body, "🔗 Links & Examples").count("Interest so far"), 0)
        self.assertIn("2. The maintainers weigh it up, and record the decision on #4.", links)

    def test_a_question_says_which_release_is_latest(self):
        issues = IssuePosts("run")
        fake = issues.fake()
        fake.routes[f"repos/{REPO}/releases"] = [
            {
                "tag_name": "v1.0.0",
                "published_at": "2026-11-30T09:00:00Z",
                "html_url": f"{SERVER}/{REPO}/releases/tag/v1.0.0",
            }
        ]
        run(fake, "issues", issues.labeled(issue(5, "Why?", ["type: bug"], BUG), "question"))
        run(fake, "issues", issues.labeled(issue(6, "How?", ["type: bug"], "x"), "question"))
        given, missing = (d["body"] for d in fake.made("createDiscussion"))
        self.assertEqual(
            section(given, "🖥️ Version And Setup"),
            "v0.1.0 on Linux (the latest release is v1.0.0, published November 30, 2026)",
        )
        self.assertEqual(
            section(missing, "🖥️ Version And Setup"),
            "Not given; the latest release is v1.0.0, published November 30, 2026.",
        )
        self.assertIn("**🔍 Where else to look**", section(given, "🔗 Related Links"))

    def test_a_release_gives_its_numbers_changes_people_and_downloads(self):
        release = ReleasePost("run")
        fake = release.fake()
        fake.routes[f"repos/{REPO}/releases/9"]["assets"] = [
            {"name": "x.zip", "browser_download_url": f"{SERVER}/x.zip", "size": 2516582}
        ]
        fake.routes[f"repos/{REPO}/compare/v1.4.0...v2.0.0"].update(
            total_commits=14,
            files=[{"additions": 100, "deletions": 20}, {"additions": 5, "deletions": 0}],
        )
        security = pull(13, "fix(api): 🔒 check the token's scope", ["type: security"])
        security["author_association"] = "FIRST_TIME_CONTRIBUTOR"
        fake.routes[f"repos/{REPO}/commits/sha13/pulls"] = [security]
        run(fake, "release", release.event())
        body = fake.made("updateDiscussion")[0]["body"]
        announcement = section(body, "📢 Announcement")
        self.assertIn(
            "#### 📊 At a glance\n\n"
            "- Published December 1, 2026, 30 days after v1.4.0 (November 1, 2026)\n"
            "- 2 pull requests from 2 people\n"
            "- 14 commits, 2 files changed: 105 lines added and 20 removed\n"
            "- 1 file to download, listed under Links",
            announcement,
        )
        self.assertIn(
            "#### 💥 Breaking changes\n\n**Rename the token input** "
            f"([#12]({SERVER}/{REPO}/pull/12)) by [person12](https://github.com/person12)\n\n"
            "Renames the `token` input to `app-token`",
            announcement,
        )
        self.assertIn("#### 🔒 Security fixes\n\n**Check the token's scope**", announcement)
        self.assertIn(
            "#### 🙌 Contributors\n\nThanks to [person12](https://github.com/person12) and "
            "[person13](https://github.com/person13) for the changes in it. "
            "[person13](https://github.com/person13) made their first contribution in #13.",
            announcement,
        )
        self.assertIn(
            "From #12:\n\n- Every caller that passes `token`", section(body, "👥 Who It Affects")
        )
        self.assertIn(
            f"- Downloads:\n  - [x.zip]({SERVER}/x.zip) (2.4 MB)", section(body, "🔗 Links")
        )

    def test_a_change_post_links_the_pull_request_and_lists_the_policies_it_changes(self):
        change = ChangePosts("run")
        fake = change.fake(
            [pull(12, "docs: 📝 tighten the policy", ["area: governance"], PULL_BODY, sha="abc")]
        )
        fake.routes[f"repos/{REPO}/pulls/12"] = {
            "user": {"login": "person12", "type": "User"},
            "merged_by": {"login": "keeper", "type": "User"},
            "merged_at": "2026-11-20T10:00:00Z",
            "base": {"ref": "Development"},
            "changed_files": 2,
            "additions": 70,
            "deletions": 4,
            "commits": 3,
        }
        fake.routes[f"repos/{REPO}/pulls/12/reviews"] = [
            {"state": "APPROVED", "user": {"login": "reviewer", "type": "User"}},
            {"state": "COMMENTED", "user": {"login": "other", "type": "User"}},
        ]
        fake.routes[f"repos/{REPO}/issues/7"] = {"title": "The policy is vague"}
        patch = "\n".join(f"+line {n}" for n in range(65))
        fake.routes[f"repos/{REPO}/pulls/12/files"] = [
            {
                "filename": "SECURITY.md",
                "status": "modified",
                "additions": 65,
                "deletions": 4,
                "patch": patch,
            },
            {"filename": "README.md", "status": "modified", "additions": 5, "deletions": 0},
        ]
        run(fake, "push", change.push())
        made = {
            posts.MARKER_RE.search(d["body"]).group("kind"): d["body"] for d in fake.discussions
        }
        announcement = section(made["policy"], "📢 Announcement")
        self.assertIn(
            "#### 🔄 What changes\n\nRenames the `token` input to `app-token`, so the name says "
            f"which token it takes.\n\nThe [pull request]({SERVER}/{REPO}/pull/12) has the full "
            "detail.",
            announcement,
        )
        self.assertIn(
            "#### 📄 The policies\n\n"
            f"- [The security policy]({SERVER}/{REPO}/blob/Development/SECURITY.md): 65 lines "
            f"added and 4 removed. [See exactly what changed]({SERVER}/{REPO}/pull/12/files).",
            announcement,
        )
        # What the pull request already shows stays there.
        for copied in ("```diff", "+line", "Size:", "Written by", "at a glance"):
            self.assertNotIn(copied, announcement)
        breaking = section(made["breaking"], "📢 Announcement")
        self.assertNotIn("Files it changes", breaking)
        self.assertNotIn("README.md", breaking)
        self.assertIn(
            f"- Issue it closes, #7: {SERVER}/{REPO}/issues/7",
            section(made["breaking"], "🔗 Links"),
        )
        self.assertIn("The latest release, v1.4.0, published November 1, 2026,", breaking)

    def test_the_summary_compares_months_and_says_who_took_part_and_what_comes_next(self):
        summary = MonthlySummary("run")
        newcomer = pull(13, "fix(api): 🐛 fix it", ["type: bug"])
        newcomer["author_association"] = "FIRST_TIME_CONTRIBUTOR"
        fake = rich(summary.fake([pull(12, "feat: ✨ add a flag"), newcomer], opened=1))
        q = f"search/issues?q=repo:{REPO}"
        october = "2026-10-01..2026-10-31"
        no_release = "-label%3A%22type%3A%20release%22"
        fake.routes.update(
            {
                f"{q}+is:pr+is:merged+base:Development+merged:{october}+{no_release}&per_page=1": {
                    "total_count": 5
                },
                f"{q}+is:issue+created:{october}&per_page=1": {"total_count": 3},
                f"{q}+is:issue+closed:{october}&per_page=1": {"total_count": 0},
                f"repos/{REPO}/commits?sha=Development&since=2026-11-01T00:00:00Z"
                "&until=2026-12-01T00:00:00Z&per_page=100": [{}] * 9,
                f"repos/{REPO}/commits?sha=Development&since=2026-10-01T00:00:00Z"
                "&until=2026-11-01T00:00:00Z&per_page=100": [{}] * 4,
                f"{q}+updated:{summary.SPAN}&sort=comments&order=desc&per_page=3": {
                    "items": [issue(30, "Busy", comments=8), issue(31, "Quiet", comments=0)]
                },
                f"repos/{REPO}/pulls": [
                    dict(pull(50, "feat: ✨ next thing"), created_at="2026-11-28T10:00:00Z")
                ],
                f"repos/{REPO}/milestones": [
                    {
                        "title": "v2",
                        "html_url": f"{SERVER}/{REPO}/milestone/1",
                        "open_issues": 3,
                        "closed_issues": 1,
                        "due_on": "2026-12-20T08:00:00Z",
                    }
                ],
            }
        )
        fake.search[f"repo:{REPO} created:{summary.SPAN}"] = 2
        run(fake, "schedule", {}, POSTS="summary")
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        self.assertIn(
            "#### 📊 In numbers\n\n| | November | October |\n| --- | ---: | ---: |\n"
            "| Releases | 1 | 0 |\n| Changes merged | 2 | 5 |\n| Issues opened | 1 | 3 |\n"
            "| Issues closed | 0 | 0 |\n| Commits to `Development` | 9 | 4 |\n"
            "| Discussions started | 2 | 0 |",
            message,
        )
        self.assertIn(
            "- Add a flag (#12) by [person12](https://github.com/person12), November 20", message
        )
        self.assertIn(
            f"#### 💬 Most discussed\n\n- [#30: Busy]({SERVER}/{REPO}/issues/30): 8 comments",
            message,
        )
        self.assertNotIn("Quiet", message)
        self.assertIn(
            "#### 🙌 People\n\nThanks to [asker](https://github.com/asker) (1 issue), "
            "[person12](https://github.com/person12) (1 change) and "
            "[person13](https://github.com/person13) (1 change) for taking part. A warm welcome "
            "to [person13](https://github.com/person13), whose first change here merged this "
            "month.",
            message,
        )
        self.assertIn(
            f"**🔃 Pull requests open (1)**\n\n- [#50: Next thing]({SERVER}/{REPO}/pull/50) by "
            "[person50](https://github.com/person50), open since November 28, 2026",
            message,
        )
        self.assertIn(
            f"- [v2]({SERVER}/{REPO}/milestone/1): 1 of 4 issues closed, due December 20, 2026",
            message,
        )
        self.assertNotIn("Saves and shares search filters", message)
        self.assertIn(f"- [#3: Add a dark theme]({SERVER}/{REPO}/issues/3)", message)


class AddsValue(unittest.TestCase):
    """A post links to what is already written elsewhere, and adds what readers can't get there:
    who is affected, what to do, what happens next, and what a month or release came to."""

    PROCESS_SUMMARY = (
        "A repository with no file of its own takes the default, so the files here reach anyone "
        "who opens a pull request. This pull request adds those defaults, one commit per file. "
        "Claude (Opus 5.5) wrote the commit messages and ran the checks under Validation. "
        "Eight commits:\n\n"
        "- `CODE_OF_CONDUCT.md`: start here.\n  - It covers each commit you sign.\n\n"
        "Left out: the forms, which come in the next pull request."
    )

    def test_a_summary_drops_what_it_says_about_the_pull_request_itself(self):
        self.assertEqual(
            posts.for_readers_summary(self.PROCESS_SUMMARY),
            "A repository with no file of its own takes the default, so the files here reach "
            "anyone who opens a pull request.\n\n"
            "- `CODE_OF_CONDUCT.md`: start here.\n  - It covers each commit you sign.",
        )

    def test_this_pull_request_becomes_this_change_when_the_rest_says_what_it_does(self):
        text = "Tags can't be taken back. This pull request adds the script that checks them."
        self.assertEqual(
            posts.for_readers_summary(text),
            "Tags can't be taken back. This change adds the script that checks them.",
        )

    def test_a_lead_is_the_first_paragraph_a_reader_needs(self):
        pull_ = pull(1, "feat: ✨ x", body="## Summary\n\n" + self.PROCESS_SUMMARY)
        self.assertEqual(
            posts.lead_of(pull_),
            "A repository with no file of its own takes the default, so the files here reach "
            "anyone who opens a pull request.",
        )
        listed_only = pull(2, "feat: ✨ y", body="## Summary\n\n- One.\n- Two.")
        self.assertEqual(posts.lead_of(listed_only), "")

    def test_who_it_affects_leaves_out_where_it_reaches_on_merge_and_the_steps_after(self):
        risk = (
            "- Reaches nothing on merge: no workflow calls it yet.\n"
            "- What could break: a caller that passes `token`.\n"
            "- No step after it merges.\n"
            "- Undo: a revert removes it."
        )
        self.assertEqual(
            posts.for_readers(risk), "- What could break: a caller that passes `token`."
        )

    def test_a_new_policy_is_linked_with_what_it_covers_not_copied(self):
        patch = "\n".join(
            [
                "@@ -0,0 +1,12 @@",
                "+<!-- title: x -->",
                "+# 📜 CODE OF CONDUCT",
                "+## 🤝 Our Pledge",
                "+```",
                "+## not a heading",
                "+```",
                "+### 1. Correction",
                "+## 📣 Reporting",
                "+## 🔗 See Also",
            ]
        )
        self.assertEqual(posts.outline(patch.split("\n")), ["Our Pledge", "Reporting"])
        change = ChangePosts("run")
        fake = change.fake([pull(12, "docs: 📝 add the code of conduct", sha="abc")])
        fake.routes[f"repos/{REPO}/pulls/12/files"] = [
            {
                "filename": "CODE_OF_CONDUCT.md",
                "status": "added",
                "additions": 160,
                "deletions": 0,
                "patch": patch,
            }
        ]
        run(fake, "push", change.push())
        (made,) = fake.made("createDiscussion")
        announcement = section(made["body"], "📢 Announcement")
        self.assertTrue(announcement.startswith("`x` has a new code of conduct as of "))
        self.assertIn(
            f"- [The code of conduct]({SERVER}/{REPO}/blob/Development/CODE_OF_CONDUCT.md): new, "
            "160 lines. It covers Our Pledge and Reporting.",
            announcement,
        )
        self.assertNotIn("CODE OF CONDUCT", announcement)
        follows(self, made["body"], "announcements")

    def test_the_first_release_holds_every_change_up_to_its_tag(self):
        release = ReleasePost("run")
        fake = release.fake()
        fake.routes[f"repos/{REPO}/releases"] = [
            {"tag_name": "v2.0.0", "published_at": "2026-12-01T09:00:00Z"}
        ]
        fake.routes[f"repos/{REPO}/releases/9"]["body"] = ""
        fake.routes[f"repos/{REPO}/commits?sha=v2.0.0&per_page=100&page=1"] = [
            {"sha": "sha20", "commit": {"message": "chore(promotion): 🚀 promote"}},
            {"sha": "sha13", "commit": {"message": "fix(api): 🐛 x\n\nWhy."}},
        ]
        run(fake, "release", release.event())
        body = fake.made("updateDiscussion")[0]["body"]
        announcement = section(body, "📢 Announcement")
        self.assertIn(
            "It is the first release. It holds 2 changes: 1 feature and 1 security fix.",
            announcement,
        )
        self.assertIn(
            "#### 📊 At a glance\n\n- 2 pull requests from 2 people\n- 2 commits", announcement
        )
        self.assertIn(f"- Check the token's scope ([#13]({SERVER}/{REPO}/pull/13))", announcement)
        links = section(body, "🔗 Links")
        self.assertIn(f"- Every commit in it: {SERVER}/{REPO}/commits/v2.0.0", links)
        self.assertNotIn("compare", links)
        follows(self, body, "announcements")

    def test_the_summary_names_the_author_once_when_one_person_wrote_every_change(self):
        summary = MonthlySummary("run")
        fake = summary.fake([pull(12, "feat: ✨ add a flag"), pull(14, "fix: 🐛 fix it")])
        for p in fake.routes[
            f"search/issues?q=repo:{REPO}+is:pr+is:merged+base:Development+merged:{summary.SPAN}"
            "&per_page=100"
        ]["items"]:
            p["user"] = {"login": "solo", "type": "User", "html_url": "https://github.com/solo"}
        run(fake, "schedule", {}, POSTS="summary")
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        self.assertIn(
            "These reached `Development`, all by [solo](https://github.com/solo). Those merged "
            "before v1.4.0 shipped in a release; the rest ship with the next one.",
            message,
        )
        self.assertIn("- Add a flag (#12), November 20", message)
        self.assertNotIn(") by [solo]", message)
        links = section(fake.made("createDiscussion")[0]["body"], "🔗 Links")
        self.assertIn("is%3Amerged+base%3ADevelopment+merged%3A", links)

    def test_a_month_without_a_release_says_which_is_the_latest(self):
        summary = MonthlySummary("run")
        fake = summary.fake([pull(12, "feat: ✨ add a flag")])
        fake.routes[f"repos/{REPO}/releases"][0]["published_at"] = "2026-10-03T09:00:00Z"
        run(fake, "schedule", {}, POSTS="summary")
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        self.assertIn(
            f"No release this month: the latest is [v1.4.0]({SERVER}/{REPO}/releases/tag/v1.4.0), "
            "published October 3, 2026.",
            message,
        )

    def test_an_issue_s_gist_is_its_first_paragraph_that_says_something(self):
        body = (
            "### Details\n\n_No response_\n\n### More\n\n- [x] Agreed\n\nIt fails. " + "Word " * 100
        )
        self.assertEqual(posts.excerpt(body, most=40), "It fails.")
        self.assertEqual(posts.excerpt("### Only\n\n_No response_"), "")
        long = "Word " * 30
        self.assertTrue(posts.excerpt(long, most=40).endswith("..."))


class Wording(unittest.TestCase):
    def test_a_cut_list_says_how_many_more_there_are(self):
        self.assertEqual(posts.more(10, 13, "issue"), "\n\nAnd 3 more issues.")
        self.assertEqual(posts.more(5, 6, "file"), "\n\nAnd 1 more file.")
        self.assertEqual(posts.more(5, 5, "file"), "")


if __name__ == "__main__":
    unittest.main()
