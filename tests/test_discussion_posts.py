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
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import fake_gh
from fake_api import needs_yq
from fake_gh import HOSTILE
from test_bot_pull_requests import DEPENDABOT_BODY, BotRun, bump

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "discussion-posts.py"
FORMS = ROOT / ".github" / "DISCUSSION_TEMPLATE"
REPO = "tannergolden/x"
SERVER = "https://github.com"
NOW = datetime.datetime(2026, 12, 1, 12, tzinfo=datetime.timezone.utc)


def load():
    spec = importlib.util.spec_from_file_location("discussion_posts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


posts = load()
# A day past the first week of the month, when the schedule closes posts but makes no summary.
SWEEP_DAY = NOW.replace(day=posts.CATCH_UP_DAYS + 1)


def missing(path):
    return subprocess.CalledProcessError(1, ["gh", "api", path], stderr="HTTP 404: Not Found")


def form_files(repo=REPO):
    """The real discussion forms, served as the repository's own."""
    return {
        f"repos/{repo}/contents/.github/DISCUSSION_TEMPLATE/{path.name}": path.read_text("utf-8")
        for path in FORMS.glob("*.yml")
    }


# The account the workflow's token posts as: its login as the viewer, and as the author of what it
# wrote, which the GraphQL API names without "[bot]".
VIEWER = "github-actions[bot]"
BOT = {"login": "github-actions"}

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
        self.reads = []
        # Whether GitHub refuses to edit a discussion, as it does with the workflow's token.
        self.edits_refused = False

    def get(self, path):
        self.reads.append(path)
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
            if name == "updateDiscussion" and self.edits_refused:
                raise subprocess.CalledProcessError(
                    1,
                    ["gh", "api", "graphql", "--input", "-"],
                    stderr="gh: Resource not accessible by integration\n",
                )
            self.mutations.append((name, variables))
            if name == "createDiscussion":
                number = 100 + len(self.mutations)
                made = {
                    "id": f"D_{number}",
                    "number": number,
                    "url": f"{SERVER}/{REPO}/discussions/{number}",
                }
                self.discussions.append(
                    {
                        **made,
                        "title": variables["title"],
                        "body": variables["body"],
                        "category": variables["category"],
                        "createdAt": NOW.isoformat(),
                        "comments": {"nodes": []},
                        "author": BOT,
                    }
                )
                return {"createDiscussion": {"discussion": made}}
            return {name: {}}
        if "viewer { login }" in query:
            return {"viewer": {"login": VIEWER}}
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
            # Newest first, 100 to a page, as GitHub answers.
            nodes = [d for d in self.discussions if d.get("category") == variables["category"]]
            nodes = sorted(nodes, key=lambda d: d.get("createdAt") or "", reverse=True)
            start = int(variables.get("after") or 0)
            more = start + 100 < len(nodes)
            page = {"hasNextPage": more, "endCursor": str(start + 100) if more else None}
            return {"repository": {"discussions": {"pageInfo": page, "nodes": nodes[start:][:100]}}}
        if "discussion(number" in query:
            found = next((d for d in self.discussions if d["number"] == variables["number"]), None)
            # Each comments field the query asks for, under its alias, as GitHub gives it: so
            # many first or last.
            asked = re.findall(r"(?:(\w+): )?comments\((first|last): (\d+)\)", query)
            if found and asked and "comments" in found:
                nodes = found["comments"]["nodes"]
                found = {key: value for key, value in found.items() if key != "comments"}
                for alias, end, count in asked:
                    some = nodes[: int(count)] if end == "first" else nodes[-int(count) :]
                    found[alias or "comments"] = {"nodes": some}
            return {"repository": {"discussion": found}}
        if "states: [OPEN]" in query:
            # In the order the test gives them, 100 to a page, as GitHub answers.
            nodes = [d for d in self.discussions if not d.get("closed")]
            start = int(variables.get("after") or 0)
            more = start + 100 < len(nodes)
            page = {"hasNextPage": more, "endCursor": str(start + 100) if more else None}
            return {"repository": {"discussions": {"pageInfo": page, "nodes": nodes[start:][:100]}}}
        raise AssertionError(f"unexpected query: {query}")

    def made(self, name):
        return [v for n, v in self.mutations if n == name]


def run(fake, event_name, event, now=NOW, **env):
    """Run the script's entry on EVENT as of NOW, and return the run and what it printed."""
    values = {"REPOSITORY": REPO, "SERVER_URL": SERVER}
    values.update(env)
    out = io.StringIO()
    with mock.patch.dict(os.environ, {}, clear=False), contextlib.redirect_stdout(out):
        os.environ.pop("GITHUB_STEP_SUMMARY", None)
        job = posts.Run(fake, values)
        job.now = now
        job.main(event_name, event)
    return job, out.getvalue()


def run_step(event_name, event, routes, **env):
    """Run the workflow's step as the runner runs it, on EVENT, with a fake gh that answers
    ROUTES, and return the run."""
    script, _ = fake_gh.step(
        "discussion-posts.yml", "discussion-posts", "Post and close discussions"
    )
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, ".discussion-posts").symlink_to(ROOT)
        Path(folder, "event.json").write_text(json.dumps(event), encoding="utf-8")
        values = {
            "REPOSITORY": REPO,
            "SERVER_URL": SERVER,
            "GITHUB_EVENT_NAME": event_name,
            "GITHUB_EVENT_PATH": str(Path(folder, "event.json")),
        }
        values.update(env)
        return fake_gh.run(script, values, routes, cwd=folder)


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

    def test_a_fitted_post_leaves_out_empty_optional_fields_and_the_checkboxes(self):
        values = {"kind": "A general discussion", "message": "Hello", "links": "- a link"}
        _, body = form("general").render("T", values, promises=False, fitted=True)
        self.assertEqual(
            body,
            "### 🏷️ What Kind Of Post Is It?\n\nA general discussion\n\n"
            "### 💬 Message\n\nHello\n\n### 🔗 Links\n\n- a link",
        )
        # A required field is still required.
        with self.assertRaises(posts.Missing):
            form("general").render("T", {"kind": "A general discussion"}, fitted=True)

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
        # GitHub reads one string of names with commas between them as a list too.
        self.assertEqual(posts.Form("x", {"labels": "bug, triage,"}).labels, ["bug", "triage"])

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
        "general": {"kind", "message", "links"},
    }
    OPTIONS = {
        ("announcements", "kind"): ["A release"],
        ("announcements", "urgency"): [
            "No action is needed",
            "Action is recommended",
            "Action is required",
        ],
        ("general", "kind"): ["A general discussion"],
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
        for slug, field, words in (("announcements", "checklist", ["who is affected"]),):
            labels = [o.lower() for o in form(slug).options(field)]
            for word in words:
                with self.subTest(word=word):
                    self.assertEqual(sum(word in label for label in labels), 1)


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
        # GitHub titles the discussion with the bare tag; the post retitles it by what it holds.
        self.assertEqual(
            update["title"], "💥 v2.0.0 released: 1 breaking change and 1 security fix"
        )
        body = update["body"]
        self.assertEqual(section(body, "🏷️ What Kind Of Announcement Is It?"), "A release")
        self.assertEqual(section(body, "🔖 Version"), "v2.0.0")
        self.assertEqual(section(body, "🚦 Do Readers Need To Act?"), "Action is required")
        announcement = section(body, "📢 Announcement")
        self.assertTrue(
            announcement.startswith(
                "**v2.0.0** of `x` is out, published on 1 December 2026. It holds 2 changes "
                "since v1.4.0: 1 security fix and 1 feature."
            )
        )
        self.assertIn("**It breaks compatibility.** Rename the token input (#12)", announcement)
        self.assertIn(
            "**It holds a security change** in #13. Read there what it closes or hardens, and "
            "update soon if it affects you.",
            announcement,
        )
        # The release page holds the notes; the post points there rather than copying them.
        self.assertNotIn("What's Changed", announcement)
        self.assertNotIn("What changed", announcement)
        self.assertEqual(
            section(body, "📅 When It Takes Effect"), "Now: it was published on 1 December 2026."
        )
        action = section(body, "✅ Action Needed")
        self.assertIn("- The `token` input is now `app-token`; rename it in each caller.", action)
        # What breaks comes before the update, and the rest stands on its own after it.
        self.assertIn(
            "if a step doesn't fit how you use it.\n\n"
            "- Read what #13 closes or hardens, and update to v2.0.0 soon if it affects you.",
            action,
        )
        self.assertTrue(action.startswith("Before you update to v2.0.0:"))
        links = section(body, "🔗 Links")
        self.assertIn(f"{SERVER}/{REPO}/compare/v1.4.0...v2.0.0", links)
        self.assertIn(f"- [Release and its notes]({SERVER}/{REPO}/releases/tag/v2.0.0)", links)
        self.assertNotIn("#12", links)
        self.assertNotIn("#20", links)
        self.assertIn("<!-- discussion-posts: release v2.0.0 -->", body)
        self.assertEqual(fake.made("createDiscussion"), [])

    def post(self, *held, notes="## What's Changed", loose=(), carriers=(), first=False):
        """The title and body of the post for a release that holds the pull requests HELD, each
        with a commit of its own, and a commit for each of the messages LOOSE that no pull request
        merged, though the promotions CARRIERS brought it along. NOTES are its release notes, and
        the FIRST release has none before it."""
        commits = [{"sha": p["merge_commit_sha"], "commit": {"message": p["title"]}} for p in held]
        commits += [{"sha": f"loose{i}", "commit": {"message": m}} for i, m in enumerate(loose)]
        fake = self.fake(
            extra_routes={
                f"repos/{REPO}/compare/v1.4.0...v2.0.0": {"commits": commits},
                f"repos/{REPO}/commits?sha=v2.0.0&per_page=100&page=1": commits,
                **{
                    f"repos/{REPO}/commits/loose{i}/pulls": list(carriers)
                    for i, _ in enumerate(loose)
                },
                **{f"repos/{REPO}/commits/{p['merge_commit_sha']}/pulls": [p] for p in held},
            }
        )
        fake.routes[f"repos/{REPO}/releases/9"]["body"] = notes
        if first:
            del fake.routes[f"repos/{REPO}/releases"][1:]
        run(fake, "release", self.event())
        (update,) = fake.made("updateDiscussion")
        return update["title"], update["body"]

    def test_an_advisory_s_fix_is_said_as_one_whatever_carries_the_security_label(self):
        advisory = "**`v2.0.0` fixes GHSA-abcd-1234-wxyz.** Update now."
        # A hotfix whose pull request says only what changes, and a hardening beside a fix merged in
        # private: both carry the label.
        fixed = pull(12, "fix(api): 🩹 read a title as text", ["type: bug", "type: security"])
        hardened = pull(12, "security(ci): 🔒 pin every action", ["type: security"])
        # A fix merged in private counts beside those labeled; one only the notes name does not.
        for held, loose, counted, holds in (
            (fixed, [], "1 security fix", "1 change since v1.4.0: 1 security fix."),
            (
                hardened,
                ["Merge commit from fork"],
                "2 security fixes",
                "2 changes since v1.4.0: 1 security fix and 1 change no pull request here shows.",
            ),
        ):
            with self.subTest(title=held["title"]):
                title, body = self.post(held, notes=advisory, loose=loose)
                self.assertEqual(title, f"🔒 v2.0.0 released: {counted}")
                announcement = section(body, "📢 Announcement")
                self.assertIn(f"It holds {holds}", announcement)
                self.assertIn(
                    "**It fixes a vulnerability.** Update soon, even if nothing else here matters "
                    "to you. Its notes, under Links, say more.",
                    announcement,
                )
                self.assertIn("#### 🔒 Security fixes", announcement)
                self.assertNotIn("closes or hardens", body)
                self.assertIn("is exposed to the vulnerability", section(body, "👥 Who It Affects"))
                self.assertEqual(
                    section(body, "✅ Action Needed"),
                    "- Update to v2.0.0 soon: it fixes a vulnerability.",
                )
        # With notes that name no advisory, the post points nobody to them.
        title, body = self.post(loose=["Merge commit from fork"])
        self.assertEqual(title, "🔒 v2.0.0 released: 1 security fix")
        self.assertEqual(section(body, "🚦 Do Readers Need To Act?"), "Action is recommended")
        announcement = section(body, "📢 Announcement")
        self.assertIn(
            "It holds 1 change since v1.4.0, which no pull request here shows.", announcement
        )
        self.assertNotIn("Its notes", announcement)
        # The opening counts it beside a change with no part in it.
        title, body = self.post(
            pull(12, "docs(api): 📝 explain it"), loose=["Merge commit from fork"]
        )
        self.assertEqual(title, "🔒 v2.0.0 released: 1 security fix")
        self.assertIn(
            "2 changes since v1.4.0: 1 docs change and 1 change no pull request here shows.",
            section(body, "📢 Announcement"),
        )
        # One that breaks something too is one change, and counts as a breaking one.
        title, body = self.post(
            loose=["Merge commit from fork\n\nBREAKING CHANGE: pass y.", "feat!: ✨ drop v1"]
        )
        self.assertEqual(title, "💥 v2.0.0 released: 2 breaking changes and a security fix")
        self.assertIn("It holds 2 changes since", section(body, "📢 Announcement"))

    def test_a_commit_only_promotions_carried_counts_as_one_no_pull_request_merged(self):
        carriers = [
            pull(20, "chore(promotion): 🚀 promote to Preview", ["type: release"]),
            pull(21, "chore(promotion): 🚀 promote to Release", ["type: release"]),
        ]
        docs = pull(12, "docs(api): 📝 explain it")
        for message, title in (
            ("Merge commit from fork", "🔒 v2.0.0 released: 1 security fix"),
            ("feat(api)!: ✨ drop v1", "💥 v2.0.0 released: 1 breaking change"),
        ):
            with self.subTest(message=message):
                shown, body = self.post(docs, loose=[message], carriers=carriers)
                self.assertEqual(shown, title)
                self.assertIn(
                    "2 changes since v1.4.0: 1 docs change and 1 change no pull request here "
                    "shows.",
                    section(body, "📢 Announcement"),
                )
        # A promotion's own commit is no change, whatever its title holds.
        carriers[0]["merge_commit_sha"] = "loose0"
        shown, _ = self.post(docs, loose=["chore(promotion)!: 🚀 promote"], carriers=carriers)
        self.assertEqual(shown, "🚀 v2.0.0 released: upkeep only")

    def test_an_advisory_a_generated_note_names_is_no_fix(self):
        chore = "chore(ci): 🧰 ignore GHSA-abcd-1234-wxyz in the scan"
        for who, end in (("sam", "\n"), ("dependabot[bot]", "\r\n")):
            with self.subTest(who=who):
                line = f"* {chore} by @{who} in {SERVER}/{REPO}/pull/12"
                notes = end.join(["## What's Changed", line, line, "", "**Full Changelog**: x"])
                title, body = self.post(pull(12, chore, ["type: chore"]), notes=notes)
                self.assertEqual(title, "🚀 v2.0.0 released: upkeep only")
                self.assertEqual(section(body, "🚦 Do Readers Need To Act?"), "No action is needed")
                self.assertNotIn("fixes a vulnerability", body)
                # A person's own words above that line still name one.
                title, _ = self.post(
                    pull(12, chore, ["type: chore"]),
                    notes=f"It fixes GHSA-abcd-1234-wxyz.{end}{notes}",
                )
                self.assertEqual(title, "🔒 v2.0.0 released: a security fix")

    def test_a_security_change_says_no_reader_is_exposed(self):
        title, body = self.post(pull(12, "security(ci): 🔒 pin every action", ["type: security"]))
        self.assertEqual(title, "🔒 v2.0.0 released: 1 security fix")
        self.assertNotIn("fixes a vulnerability", body)
        self.assertNotIn("is exposed", body)
        self.assertIn(
            "Anyone affected by what the security changes above close should update soon.",
            section(body, "👥 Who It Affects"),
        )
        # Nothing breaks, so there is nothing to change before the update.
        self.assertEqual(
            section(body, "✅ Action Needed"),
            "- Read what #12 closes or hardens, and update to v2.0.0 soon if it affects you.",
        )

    def test_the_title_counts_each_group_readers_notice(self):
        for title, labels, counted in (
            ("feat(api): ✨ mark v1 as going", ["type: deprecation"], "1 deprecation"),
            ("perf(api): ⚡ read it once", [], "1 performance change"),
            ("fix(ui): 🐛 name the field", ["type: accessibility"], "1 accessibility change"),
            ("Tidy things", [], "1 other change"),
            ("docs(api): 📝 explain it", [], "upkeep only"),
        ):
            with self.subTest(title=title):
                shown, _ = self.post(pull(12, title, labels))
                self.assertEqual(shown, f"🚀 v2.0.0 released: {counted}")

    def test_a_release_with_a_revert_makes_no_promise(self):
        revert = pull(12, "revert(api): ⏪ drop the flag", ["type: revert"], f"Refs: {'a' * 40}")
        fix = pull(13, "fix(api): 🐛 fix it")
        for held, words in (([revert], "1 revert"), ([revert, fix], "1 fix and 1 revert")):
            with self.subTest(held=len(held)):
                title, body = self.post(*held)
                self.assertEqual(title, f"🚀 v2.0.0 released: {words}")
                self.assertNotIn("Nothing in it changes", body)
        _, body = self.post(fix)
        self.assertIn("Nothing in it changes", section(body, "👥 Who It Affects"))

    def test_a_first_release_asks_nobody_to_act(self):
        title, body = self.post(
            pull(12, "feat(api)!: ✨ rename the token input", ["semver: major"], PULL_BODY),
            pull(13, "revert(api): ⏪ drop the flag", ["type: revert"], f"Refs: {'a' * 40}"),
            pull(14, "security(ci): 🔒 pin every action", ["type: security"]),
            notes="It fixes GHSA-abcd-1234-wxyz.",
            loose=["Merge commit from fork", "feat(api)!: ✨ drop v1"],
            first=True,
        )
        self.assertEqual(title, "🔒 v2.0.0 released: 1 security fix and 1 feature")
        self.assertEqual(section(body, "🚦 Do Readers Need To Act?"), "No action is needed")
        self.assertEqual(
            section(body, "👥 Who It Affects"), "Everyone who uses `x`, once they update to v2.0.0."
        )
        for words in ("fixes a vuln", "is exposed", "It holds a security", "It breaks compat"):
            self.assertNotIn(words, body)

    def test_a_break_no_pull_request_merged_counts_as_the_release_check_counts_it(self):
        title, body = self.post(
            pull(12, "feat(api)!: ✨ rename the token input", ["semver: major"], PULL_BODY),
            loose=["feat(api)!: ✨ drop v1\n\nCall v2.", "fix: 🐛 x\n\nBREAKING CHANGE: pass y."],
        )
        self.assertEqual(title, "💥 v2.0.0 released: 3 breaking changes")
        self.assertIn(
            "**It breaks compatibility.** Rename the token input (#12), Drop v1 (loose0) and X "
            "(loose1) change how it works",
            section(body, "📢 Announcement"),
        )
        self.assertIn(
            "It holds 3 changes since v1.4.0: 1 feature and 2 changes no pull request here shows.",
            section(body, "📢 Announcement"),
        )
        action = section(body, "✅ Action Needed")
        self.assertIn("- Drop v1 (loose0) breaks compatibility: read its message, and ask", action)
        self.assertIn("- Pass y.", action)
        self.assertNotIn("X (loose1)", action)
        # One a pull request brought in a merge commit of its own counts once, by that title.
        merged = pull(12, "feat(api)!: ✨ rename the token input", ["semver: major"], PULL_BODY)
        fake = self.fake(extra_routes={f"repos/{REPO}/commits/inner/pulls": [merged]})
        fake.routes[f"repos/{REPO}/compare/v1.4.0...v2.0.0"]["commits"].append(
            {"sha": "inner", "commit": {"message": "feat(api)!: ✨ rename the token input"}}
        )
        run(fake, "release", self.event())
        self.assertIn("released: 1 breaking change and", fake.made("updateDiscussion")[0]["title"])

    def test_the_glance_counts_people_only_where_one_took_part(self):
        for kind, line in (
            ("Bot", "- 1 pull request\n"),
            ("User", "- 1 pull request from 1 person\n"),
        ):
            with self.subTest(kind=kind):
                change = pull(12, "build(deps): 📦 bump x")
                change["user"] = {"login": "x[bot]" if kind == "Bot" else "x", "type": kind}
                _, body = self.post(change)
                self.assertIn(line, section(body, "📢 Announcement") + "\n")

    def test_a_footer_a_description_only_shows_breaks_nothing(self):
        footer = "BREAKING CHANGE: the v1 endpoints are gone; call v2 instead."
        for shown in (
            f"## Summary\n\nMark a break so:\n\n```text\n{footer}\n```",
            f"## Summary\n\nExplains it.\n\n<!-- An example:\n\n{footer}",
        ):
            with self.subTest(shown=shown):
                title, body = self.post(pull(12, "docs(guide): 📚 show a footer", body=shown))
                self.assertEqual(title, "🚀 v2.0.0 released: upkeep only")
                self.assertEqual(section(body, "🚦 Do Readers Need To Act?"), "No action is needed")
        # A real one still counts, after a comment's opener in a code span too.
        real = f"## Summary\n\nWhy `<!--` matters.\n\n{footer}\n\n<!-- a note -->"
        title, body = self.post(pull(12, "docs(guide): 📚 show a footer", body=real))
        self.assertEqual(title, "💥 v2.0.0 released: 1 breaking change")
        self.assertIn(
            "- The v1 endpoints are gone; call v2 instead.", section(body, "✅ Action Needed")
        )

    def test_a_code_block_in_a_breaking_change_s_points_keeps_the_post_whole(self):
        fields = [f["attributes"]["label"] for f in form("announcements").fields]
        for risk, kept in (
            (
                "- Callers of v1 fail.\n- To roll back, pin the last release:\n\n"
                "```yaml\nsteps:\n  - uses: owner/action@v1.4.0\n```",
                "- Callers of v1 fail.",
            ),
            (
                "- Move the old file first:\n\n```bash\n## Move the old file\nmv a b\n```",
                "- Move the old file first:\n\n```bash\n## Move the old file\nmv a b\n```",
            ),
        ):
            with self.subTest(risk=risk):
                body = f"## Summary\n\nDrops v1.\n\n## Risk & Rollback\n\n{risk}\n"
                _, posted = self.post(pull(12, "feat(api)!: ✨ drop v1", body=body))
                who = section(posted, "👥 Who It Affects")
                self.assertEqual(who.split("From #12:\n\n")[1], kept)
                # Every heading of the form is one to GitHub too: no code block swallows it.
                shown = posts.description_text(posted).split("\n")
                self.assertEqual([s[4:] for s in shown if s.startswith("### ")], fields)

    def test_a_bot_s_description_gives_its_gist_and_no_points(self):
        # As the real layout step writes it, and as Dependabot left it when it merged first.
        layout = BotRun("section")
        layout.setUp()
        self.addCleanup(layout.doCleanups)
        layout.section("📝 Summary", [bump("actions/checkout", "4.1.0", "4.2.0")])
        self.assertIn("<!-- Laid out by ", layout.written)
        gist = "Bumps [actions/checkout](https://github.com/actions/checkout) from 4.1.0 to 4.2.0."
        title = "build(deps)!: 📦 bump actions/checkout from 4.1.0 to 4.2.0"
        for body, lead in (
            (layout.written, "Bumps actions/checkout from 4.1.0 to 4.2.0. It changes "),
            (DEPENDABOT_BODY, gist),
        ):
            with self.subTest(body=body[:40]):
                bumped = pull(12, title, body=body)
                bumped["user"] = {"login": "dependabot[bot]", "type": "Bot"}
                _, posted = self.post(bumped)
                announcement = section(posted, "📢 Announcement")
                entry = announcement.split("#### 💥 Breaking changes\n\n")[1].split("\n\n")[1]
                self.assertTrue(entry.startswith(lead), entry)
                self.assertNotIn("\n", entry)
                for words in ("opened it", "notes are below", "&lt;", "Release notes"):
                    self.assertNotIn(words, entry)
                self.assertNotIn("From #12", section(posted, "👥 Who It Affects"))

    def test_a_release_with_no_linked_discussion_starts_one(self):
        fake = self.fake(discussion_url=None)
        run(fake, "release", self.event())
        (made,) = fake.made("createDiscussion")
        self.assertEqual(
            (made["category"], made["title"]),
            ("C_ann", "💥 v2.0.0 released: 1 breaking change and 1 security fix"),
        )

    def test_the_post_is_filled_in_from_the_form_once(self):
        # A form's title prefix, and a warning about an option it lacks, each come once, whether
        # the post starts a discussion or fills in the release's own.
        path = f"repos/{REPO}/contents/.github/DISCUSSION_TEMPLATE/announcements.yml"
        for url in (None, f"{SERVER}/{REPO}/discussions/5"):
            with self.subTest(linked=bool(url)):
                fake = self.fake(discussion_url=url)
                form_text = fake.files[path].replace("- A release\n", "- A new version\n")
                fake.files[path] = 'title: "[Release] "\n' + form_text
                _, out = run(fake, "release", self.event())
                (posted,) = fake.made("createDiscussion") + fake.made("updateDiscussion")
                self.assertEqual(
                    posted["title"],
                    "[Release] 💥 v2.0.0 released: 1 breaking change and 1 security fix",
                )
                self.assertEqual(out.count("option matches 'A release'"), 1, out)

    def test_a_reply_is_filled_in_from_the_form_once(self):
        # A reply under a discussion someone else linked is composed once, without the checkboxes,
        # so a warning about an option the form lacks comes once.
        path = f"repos/{REPO}/contents/.github/DISCUSSION_TEMPLATE/announcements.yml"
        fake = self.fake()
        fake.discussions[0].update(viewerCanUpdate=False, comments={"nodes": []})
        fake.files[path] = fake.files[path].replace("- A release\n", "- A new version\n")
        _, out = run(fake, "release", self.event())
        (reply,) = fake.made("addDiscussionComment")
        self.assertNotIn("- [X]", reply["body"])
        self.assertTrue(reply["body"].endswith("\n\n<!-- discussion-posts: release v2.0.0 -->"))
        self.assertEqual(out.count("option matches 'A release'"), 1, out)

    def tag_push(self, draft):
        fake = self.fake(discussion_url=None)
        release = dict(fake.routes[f"repos/{REPO}/releases/9"], draft=draft)
        fake.routes[f"repos/{REPO}/releases/tags/v2.0.0"] = release
        _, out = run(fake, "push", {"ref": "refs/tags/v2.0.0"})
        return fake, out

    def test_a_tag_push_announces_a_release_published_at_once(self):
        # A release this run's token published starts no run of its own, so the tag push's run
        # announces it.
        fake, _ = self.tag_push(draft=False)
        (made,) = fake.made("createDiscussion")
        self.assertEqual(made["category"], "C_ann")
        self.assertIn("<!-- discussion-posts: release v2.0.0 -->", made["body"])

    def test_a_tag_push_leaves_a_draft_for_its_publishing(self):
        fake, out = self.tag_push(draft=True)
        self.assertEqual(fake.mutations, [])
        self.assertIn("v2.0.0 has no published release yet", out)

    def test_a_pre_release_tag_push_says_it_gets_no_announcement(self):
        # A pre-release gets no post once published either, so the run says so rather than wait
        # for its release. A hyphen before any build metadata marks one, as the release workflow
        # reads a tag; a hyphen in build metadata alone does not.
        for tag in ("v2.0.0-rc.1", "v2.0.0-rc.1+build.5"):
            with self.subTest(tag=tag):
                fake = self.fake(discussion_url=None)
                _, out = run(fake, "push", {"ref": f"refs/tags/{tag}"})
                self.assertIn("A pre-release gets no announcement.", out)
                self.assertNotIn("has no published release yet", out)
                self.assertEqual([p for p in fake.reads if "/releases/tags/" in p], [])
                self.assertEqual(fake.mutations, [])
        _, out = run(self.fake(discussion_url=None), "push", {"ref": "refs/tags/v2.0.0+build-5"})
        self.assertIn("v2.0.0+build-5 has no published release yet", out)

    def test_a_tag_push_fails_when_github_will_not_say_whether_its_release_is_out(self):
        # Only a 404 means the tag has no release yet. A refused or failed read fails the run,
        # rather than passing for a release still to come and leaving a published one
        # unannounced.
        path = r"^repos/tannergolden/x/releases/tags/v2\.0\.0$"
        for code, message in (
            (404, None),
            (403, "Resource not accessible by integration"),
            (502, "Server Error"),
        ):
            with self.subTest(code=code):
                routes = (
                    []
                    if message is None
                    else [fake_gh.route(path, status=1, stderr=f"gh: {message} (HTTP {code})\n")]
                )
                done = run_step("push", {"ref": "refs/tags/v2.0.0"}, routes, POSTS="release")
                self.assertTrue(done.called("GET", "releases/tags/v2.0.0"))
                if message is None:
                    self.assertEqual(done.code, 0, done.log)
                    self.assertIn("v2.0.0 has no published release yet", done.log)
                else:
                    self.assertEqual(done.code, 1, done.log)
                    self.assertIn("::error title=Discussion posts::", done.log)
                    self.assertIn(f"(HTTP {code})", done.log)
                    self.assertNotIn("has no published release yet", done.log)

    def test_a_failed_call_s_error_reaches_the_run_whole(self):
        # GitHub reads %, CR and LF in a workflow command's message as escapes: a raw line break
        # would cut the error short, and a raw % could turn into another character. gh's error
        # reaches the script with each line break as LF, so CR is checked on its own.
        self.assertEqual(posts.escaped("50%\r\nx"), "50%25%0D%0Ax")
        path = r"^repos/tannergolden/x/releases/tags/v2\.0\.0$"
        stderr = "gh: 50% of requests failed (HTTP 502)\nretry later\n"
        routes = [fake_gh.route(path, status=1, stderr=stderr)]
        done = run_step("push", {"ref": "refs/tags/v2.0.0"}, routes, POSTS="release")
        self.assertEqual(done.code, 1, done.log)
        self.assertEqual(
            [line for line in done.log.split("\n") if line.startswith("::error")],
            [
                "::error title=Discussion posts::gh api GET "
                "repos/tannergolden/x/releases/tags/v2.0.0 failed: gh: 50%25 of requests failed "
                "(HTTP 502)%0Aretry later"
            ],
        )

    def test_a_failed_read_of_every_page_is_named_by_its_method_and_path(self):
        # A read of every page runs gh api --paginate --slurp <path>: the log names the call by
        # its method and path, as the summary does, not by its first three words.
        path = r"^repos/tannergolden/x/releases/9$"
        routes = [fake_gh.route(path, status=1, stderr="gh: Server Error (HTTP 502)\n")]
        done = run_step("release", self.event(), routes, POSTS="release")
        self.assertEqual(done.code, 1, done.log)
        self.assertEqual(
            [line for line in done.log.split("\n") if line.startswith("::error")],
            [
                "::error title=Discussion posts::gh api GET repos/tannergolden/x/releases/9 "
                "failed: gh: Server Error (HTTP 502)"
            ],
        )
        self.assertIn(
            "The call `gh api GET repos/tannergolden/x/releases/9` failed: "
            "`gh: Server Error (HTTP 502)`.",
            done.summary,
        )

    def test_a_tag_push_and_its_published_release_post_once(self):
        fake, _ = self.tag_push(draft=False)
        run(fake, "release", self.event())
        self.assertEqual(len(fake.made("createDiscussion")), 1)

    def test_a_branch_push_posts_nothing(self):
        fake = self.fake(discussion_url=None)
        run(fake, "push", {"ref": "refs/heads/Development"})
        self.assertEqual(fake.mutations, [])

    def test_the_title_names_the_two_kinds_of_change_that_matter_most(self):
        feature = pull(12, "feat(api): ✨ add a flag")
        other_feature = pull(14, "feat(api): ✨ add a second flag", sha="sha12")
        fix = pull(13, "fix(api): 🐛 keep the flag")
        security = pull(15, "fix(api): 🔒 check the token's scope", ["type: security"], sha="sha13")
        docs = pull(12, "docs(api): 📝 explain the flag")
        chore = pull(13, "chore(deps): 🔧 bump a tool")
        cases = [
            ([feature, other_feature], [fix], "🚀 v2.0.0 released: 2 features and 1 fix"),
            ([], [security], "🔒 v2.0.0 released: 1 security fix"),
            ([feature], [fix, security], "🔒 v2.0.0 released: 1 security fix and 1 feature"),
            ([docs], [chore], "🚀 v2.0.0 released: upkeep only"),
            ([], [], "🚀 v2.0.0 released"),
        ]
        for first, second, title in cases:
            with self.subTest(title=title):
                fake = self.fake(
                    extra_routes={
                        f"repos/{REPO}/commits/sha12/pulls": first,
                        f"repos/{REPO}/commits/sha13/pulls": second,
                    }
                )
                run(fake, "release", self.event())
                self.assertEqual(fake.made("updateDiscussion")[0]["title"], title)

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
        posted = {"body": "...\n\n<!-- discussion-posts: release v2.0.0 -->", "author": BOT}
        fake.discussions[0].update(viewerCanUpdate=False, comments={"nodes": [posted]})
        run(fake, "release", self.event())
        self.assertEqual(fake.mutations, [])

    def test_a_release_reply_after_100_comments_is_not_made_twice(self):
        # A re-run after a failed run can reply after people have commented: a run that repeats
        # finds the reply among the 100 newest comments.
        fake = self.fake()
        someone = {"body": "Thanks!", "author": {"login": "someone"}}
        posted = {"body": "...\n\n<!-- discussion-posts: release v2.0.0 -->", "author": BOT}
        comments = [someone] * 120 + [posted] + [someone] * 30
        fake.discussions[0].update(viewerCanUpdate=False, comments={"nodes": comments})
        _, out = run(fake, "release", self.event())
        self.assertEqual(fake.mutations, [])
        self.assertIn(f"The release post v2.0.0 is a reply on {SERVER}/{REPO}/discussions/5", out)

    def test_a_release_reply_before_100_comments_is_not_made_twice(self):
        # The job runs as the release is published, so its reply mostly comes before anyone
        # comments: a run that repeats finds it among the 100 oldest, however many follow it.
        fake = self.fake()
        someone = {"body": "Thanks!", "author": {"login": "someone"}}
        posted = {"body": "...\n\n<!-- discussion-posts: release v2.0.0 -->", "author": BOT}
        comments = [posted] + [someone] * 150
        fake.discussions[0].update(viewerCanUpdate=False, comments={"nodes": comments})
        _, out = run(fake, "release", self.event())
        self.assertEqual(fake.mutations, [])
        self.assertIn(f"The release post v2.0.0 is a reply on {SERVER}/{REPO}/discussions/5", out)

    def test_a_marker_counts_only_in_the_workflow_s_own_reply(self):
        # Someone's comment that copies the marker doesn't stand in for the release post.
        fake = self.fake()
        copied = {
            "body": "...\n\n<!-- discussion-posts: release v2.0.0 -->",
            "author": {"login": "someone"},
        }
        fake.discussions[0].update(viewerCanUpdate=False, comments={"nodes": [copied]})
        run(fake, "release", self.event())
        (reply,) = fake.made("addDiscussionComment")
        self.assertEqual(reply["id"], "D_5")
        self.assertTrue(reply["body"].endswith("<!-- discussion-posts: release v2.0.0 -->"))

    def test_a_filled_in_discussion_its_publisher_wrote_closes_when_quiet(self):
        # The release links the discussion its publisher wrote, and the post fills it in, so the
        # daily sweep closes it as the release post once it has been quiet.
        fake = self.fake()
        fake.discussions[0]["author"] = {"login": "publisher"}
        fake.routes[f"repos/{REPO}/releases/tags/v2.0.0"] = fake.routes[f"repos/{REPO}/releases/9"]
        run(fake, "release", self.event())
        (update,) = fake.made("updateDiscussion")
        quiet = (NOW - datetime.timedelta(days=40)).isoformat()
        fake.discussions[0].update(body=update["body"], createdAt=quiet, comments={"nodes": []})
        fake.mutations.clear()
        run(fake, "schedule", {}, now=SWEEP_DAY)
        self.assertEqual([v["id"] for v in fake.made("closeDiscussion")], ["D_5"])

    def test_a_post_someone_wrote_stays_open_when_its_release_links_another(self):
        # The marker names v2.0.0, but that release links discussion 7, so discussion 5 is not
        # its release post.
        fake = self.fake(discussion_url=f"{SERVER}/{REPO}/discussions/7")
        fake.routes[f"repos/{REPO}/releases/tags/v2.0.0"] = fake.routes[f"repos/{REPO}/releases/9"]
        fake.discussions[0].update(
            body="x\n\n<!-- discussion-posts: release v2.0.0 -->",
            author={"login": "someone"},
            createdAt=(NOW - datetime.timedelta(days=40)).isoformat(),
            comments={"nodes": []},
        )
        run(fake, "schedule", {}, now=SWEEP_DAY)
        self.assertEqual(fake.made("closeDiscussion"), [])
        self.assertIn(f"repos/{REPO}/releases/tags/v2.0.0", fake.reads)

    def test_a_pre_release_posts_nothing(self):
        fake = self.fake()
        run(fake, "release", self.event(prerelease=True))
        self.assertEqual(fake.mutations, [])

    def test_a_draft_posts_nothing_until_it_is_published(self):
        cases = [
            ({"draft": True}, "A draft gets no announcement until it is published."),
            ({"draft": True, "prerelease": True}, "A pre-release gets no announcement."),
        ]
        for extra, said in cases:
            with self.subTest(said=said):
                fake = self.fake()
                _, out = run(fake, "release", self.event(**extra))
                self.assertEqual(fake.mutations, [])
                self.assertEqual(out, said + "\n")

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

    def test_the_owner_s_form_serves_a_repository_without_its_own(self):
        fake = self.fake()
        fake.files = {k.replace(REPO, "tannergolden/.github"): v for k, v in fake.files.items()}
        run(fake, "release", self.event())
        self.assertEqual(len(fake.made("updateDiscussion")), 1)

    def test_the_release_post_is_skipped_when_announcements_is_missing(self):
        fake = self.fake()
        fake.categories = [c for c in CATEGORIES if c["slug"] != "announcements"]
        _, out = run(fake, "release", self.event())
        self.assertEqual(fake.mutations, [])
        self.assertIn("no discussion category 'announcements'", out)

    def promoted(self, first=False):
        """A fake release of three changes, #31 to #33, that two promotions brought, as Development
        reaches Release through Preview. Each promotion's commits hold the changes, the second's
        the first's merge too, and GitHub lists both promotions among each change's pull
        requests. The release compares with v1.4.0, or as the FIRST release reads its history."""
        fake = self.fake(discussion_url=None)
        changes = [pull(n, f"fix(api): 🐛 change {n}") for n in (31, 32, 33)]
        to_preview = pull(40, "chore(promotion): 🚀 promote to Preview", ["type: release"])
        to_release = pull(41, "chore(promotion): 🚀 promote to Release", ["type: release"])
        shas = ["sha31", "sha32", "sha33"]
        commits = [{"sha": sha, "commit": {"message": "x"}} for sha in [*shas, "sha40", "sha41"]]
        fake.routes.update(
            {
                f"repos/{REPO}/compare/v1.4.0...v2.0.0": {"commits": commits},
                f"repos/{REPO}/pulls/40/commits": [{"sha": sha} for sha in shas],
                f"repos/{REPO}/pulls/41/commits": [{"sha": sha} for sha in [*shas, "sha40"]],
                f"repos/{REPO}/commits/sha40/pulls": [to_preview, to_release],
                f"repos/{REPO}/commits/sha41/pulls": [to_release],
            }
        )
        for change in changes:
            fake.routes[f"repos/{REPO}/commits/{change['merge_commit_sha']}/pulls"] = [
                change,
                to_preview,
                to_release,
            ]
        if first:
            fake.routes[f"repos/{REPO}/releases"] = [
                {"tag_name": "v2.0.0", "published_at": "2026-12-01T09:00:00Z"}
            ]
            fake.routes[f"repos/{REPO}/commits?sha=v2.0.0&per_page=100&page=1"] = commits[::-1]
        return fake

    def test_each_commit_s_pull_requests_are_looked_up_once(self):
        # A release that two promotions brought reaches each change's commit three times: in the
        # release's own commits and in each promotion's. Each commit is looked up once, and each
        # promotion's commits read once, whether the release compares with the one before or, as
        # the first, reads its history.
        for first in (False, True):
            with self.subTest(first_release=first):
                fake = self.promoted(first)
                run(fake, "release", self.event())
                looked_up = [
                    p for p in fake.reads if re.fullmatch(r"repos/.+/commits/\w+/pulls", p)
                ]
                self.assertEqual(
                    sorted(looked_up),
                    [f"repos/{REPO}/commits/sha{n}/pulls" for n in (31, 32, 33, 40, 41)],
                )
                self.assertEqual(len(fake.reads), len(set(fake.reads)), fake.reads)
                (made,) = fake.made("createDiscussion")
                self.assertIn("It holds 3 changes", section(made["body"], "📢 Announcement"))

    def test_a_back_merge_brings_no_change_an_earlier_release_shipped(self):
        # v1.4.0 was a hotfix, #30, that a back-merge, #40, brought to Development after an older
        # promotion, #20. The release holds one feature of its own, #31, and the promotion, #41.
        # Each merge commit lists what it brought, the older releases' changes included.
        merges = {n: pull(n, f"chore: 🔀 merge {n}", ["type: release"]) for n in (20, 40, 41)}
        hotfix = pull(30, "security(api): 🔒 check the token", ["type: security"])
        old = pull(12, "feat(api)!: ✨ rename the token input", ["semver: major"], PULL_BODY)
        feature = pull(31, "feat(api): ✨ add a flag", ["type: feature"])
        fake = self.fake(
            discussion_url=None,
            extra_routes={
                f"repos/{REPO}/compare/v1.4.0...v2.0.0": {
                    "commits": [
                        {"sha": f"sha{n}", "commit": {"message": "x"}, "parents": [{}] * parents}
                        for n, parents in ((40, 2), (31, 1), (41, 2))
                    ]
                },
                f"repos/{REPO}/pulls/40/commits": [
                    {"sha": "sha20", "parents": [{}, {}]},
                    {"sha": "sha30", "parents": [{}]},
                ],
                f"repos/{REPO}/pulls/41/commits": [
                    {"sha": f"sha{n}", "parents": [{}]} for n in (12, 30, 31)
                ],
                **{
                    f"repos/{REPO}/commits/{p['merge_commit_sha']}/pulls": [p]
                    for p in (*merges.values(), hotfix, old, feature)
                },
            },
        )
        run(fake, "release", self.event())
        (made,) = fake.made("createDiscussion")
        self.assertEqual(made["title"], "🚀 v2.0.0 released: 1 feature")
        self.assertIn(
            "It holds 1 change since v1.4.0: 1 feature.", section(made["body"], "📢 Announcement")
        )
        self.assertEqual(section(made["body"], "🚦 Do Readers Need To Act?"), "No action is needed")
        # Read by the page, a comparison gives every commit, not the newest 250.
        self.assertIn(f"repos/{REPO}/compare/v1.4.0...v2.0.0?per_page=100", fake.reads)

    def test_a_pull_request_with_no_merge_commit_stops_the_run(self):
        # A later REST API version leaves the field out, so the script names the one it reads.
        bare = pull(12, "feat(api)!: ✨ rename the token input", ["semver: major"], PULL_BODY)
        del bare["merge_commit_sha"]
        fake = self.fake(extra_routes={f"repos/{REPO}/commits/sha13/pulls": [bare]})
        with self.assertRaisesRegex(RuntimeError, "#12 of sha13 with no merge_commit_sha"):
            run(fake, "release", self.event())
        self.assertEqual(fake.mutations, [])
        api = posts.GitHub()
        with mock.patch.object(api, "_gh", return_value="[[]]") as call:
            api.get("repos/o/r/releases")
        self.assertIn("X-GitHub-Api-Version: 2022-11-28", call.call_args.args)

    def test_the_post_compares_with_the_newest_of_the_earlier_releases(self):
        # Two stable releases came before, listed oldest first: the post compares with the newer.
        fake = self.fake()
        older = {"tag_name": "v1.3.0", "published_at": "2026-10-01T09:00:00Z"}
        fake.routes[f"repos/{REPO}/releases"].insert(1, older)
        run(fake, "release", self.event())
        (update,) = fake.made("updateDiscussion")
        announcement = section(update["body"], "📢 Announcement")
        self.assertIn("It holds 2 changes since v1.4.0:", announcement)
        self.assertIn(
            "- Published 1 December 2026, 30 days after v1.4.0 (1 November 2026)", announcement
        )
        links = section(update["body"], "🔗 Links")
        self.assertIn(f"{SERVER}/{REPO}/compare/v1.4.0...v2.0.0", links)
        self.assertNotIn("v1.3.0", update["body"])

    def test_a_commit_counts_only_the_pull_request_whose_merge_made_it(self):
        # A commit's pull requests can hold one whose merge made another commit: that one is not a
        # change of this release.
        fake = self.fake()
        merged_elsewhere = pull(14, "feat(api): ✨ add a flag", sha="sha99")
        fake.routes[f"repos/{REPO}/commits/sha13/pulls"].append(merged_elsewhere)
        run(fake, "release", self.event())
        (update,) = fake.made("updateDiscussion")
        self.assertEqual(
            update["title"], "💥 v2.0.0 released: 1 breaking change and 1 security fix"
        )
        self.assertIn(
            "It holds 2 changes since v1.4.0: 1 security fix and 1 feature.",
            section(update["body"], "📢 Announcement"),
        )
        self.assertNotIn("#14", update["body"])

    def test_each_sign_of_a_break_marks_a_breaking_change_on_its_own(self):
        # The label, a ! after the type and a BREAKING CHANGE footer each mark one. #12 in the
        # fake above carries all three.
        footer = "## 🧾 Footers\n\nBREAKING CHANGE: the `c` input is gone."
        changes = [
            pull(51, "feat(api): ✨ drop the a input", ["semver: major"]),
            pull(52, "feat(api)!: ✨ drop the b input"),
            pull(53, "feat(api): ✨ drop the c input", body=footer),
        ]
        commits = [{"sha": p["merge_commit_sha"], "commit": {"message": "x"}} for p in changes]
        routes = {f"repos/{REPO}/compare/v1.4.0...v2.0.0": {"commits": commits}}
        for change in changes:
            routes[f"repos/{REPO}/commits/{change['merge_commit_sha']}/pulls"] = [change]
        fake = self.fake(extra_routes=routes)
        run(fake, "release", self.event())
        (update,) = fake.made("updateDiscussion")
        self.assertEqual(update["title"], "💥 v2.0.0 released: 3 breaking changes")
        self.assertIn(
            "**It breaks compatibility.** Drop the a input (#51), Drop the b input (#52) and Drop "
            "the c input (#53) change how it works",
            section(update["body"], "📢 Announcement"),
        )

    def test_the_break_and_deprecation_labels_go_by_their_fixed_names(self):
        # Pull Request Triage gives semver: major and type: deprecation by those names, and the
        # release notes group by them, so the post reads them by those names too. The variables
        # the breaking-label and deprecation-label inputs set, empty or naming other labels,
        # change nothing.
        changes = [
            pull(61, "fix(api): 🐛 drop the a flag", ["semver: major"]),
            pull(62, "fix(api): 🐛 retire the b flag", ["type: deprecation"]),
            pull(63, "fix(api): 🐛 tidy the c flag", ["breaking", "deprecated"]),
        ]
        commits = [{"sha": p["merge_commit_sha"], "commit": {"message": "x"}} for p in changes]
        routes = {f"repos/{REPO}/compare/v1.4.0...v2.0.0": {"commits": commits}}
        for change in changes:
            routes[f"repos/{REPO}/commits/{change['merge_commit_sha']}/pulls"] = [change]
        renamed = {"BREAKING_LABEL": "breaking", "DEPRECATION_LABEL": "deprecated"}
        for env in ({}, {"BREAKING_LABEL": "", "DEPRECATION_LABEL": ""}, renamed):
            with self.subTest(env=env):
                fake = self.fake(extra_routes=routes)
                run(fake, "release", self.event(), **env)
                (update,) = fake.made("updateDiscussion")
                self.assertEqual(update["title"], "💥 v2.0.0 released: 1 breaking change and 1 fix")
                announcement = section(update["body"], "📢 Announcement")
                self.assertIn(
                    "**It breaks compatibility.** Drop the a flag (#61) changes how it works",
                    announcement,
                )
                self.assertIn(
                    "**It deprecates something.** What it deprecates still works, and goes in the "
                    "next major release: Retire the b flag (#62).",
                    announcement,
                )
                self.assertEqual(
                    section(update["body"], "🚦 Do Readers Need To Act?"), "Action is required"
                )

    def test_a_release_post_a_run_started_is_filled_in_again_on_a_rerun(self):
        # With no discussion linked to the release, a run that repeats finds the post an earlier
        # run started and fills it in with what the release holds now, rather than only noting
        # that it exists.
        fake = self.fake(discussion_url=None)
        run(fake, "release", self.event())
        started = fake.discussions[-1]
        retitled = "fix(api): 🔒 check the token's scopes"
        fake.routes[f"repos/{REPO}/commits/sha13/pulls"][0]["title"] = retitled
        run(fake, "release", self.event())
        self.assertEqual(len(fake.made("createDiscussion")), 1)
        updates = fake.made("updateDiscussion")
        self.assertEqual([u["id"] for u in updates], [started["id"]])
        self.assertIn("**Check the token's scopes** (", updates[0]["body"])

    def test_a_release_s_two_events_post_once_and_edit_nothing(self):
        # Publishing a full release sends published, then released. The second run finds the post
        # the first one made, which says all it would, so it leaves it alone. A post edited on
        # the web can have other line endings, and a box ticked there says nothing new.
        for ending in ("\n", "\r\n"):
            with self.subTest(ending=ending):
                fake = self.fake(discussion_url=None)
                fake.edits_refused = True
                run(fake, "release", self.event())
                post = fake.discussions[-1]
                self.assertIn("\n- [ ] ", post["body"])
                post["body"] = post["body"].replace("- [ ] ", "- [x] ").replace("\n", ending)
                fake.mutations.clear()
                job, out = run(fake, "release", self.event())
                self.assertEqual(fake.mutations, [])
                self.assertEqual((job.changes, job.skipped, job.warnings), ([], [], []))
                self.assertIn(f"The release post v2.0.0 is up to date: {post['url']}", out)

    def test_a_release_post_github_will_not_edit_warns_and_stays(self):
        # The post differs from what the release holds now, and GitHub refuses the edit: the run
        # warns, and starts no second post.
        fake = self.fake(discussion_url=None)
        fake.edits_refused = True
        run(fake, "release", self.event())
        post = fake.discussions[-1]
        retitled = "fix(api): 🔒 check the token's scopes"
        fake.routes[f"repos/{REPO}/commits/sha13/pulls"][0]["title"] = retitled
        fake.mutations.clear()
        job, out = run(fake, "release", self.event())
        self.assertEqual(fake.mutations, [])
        self.assertEqual(job.changes, [])
        self.assertIn("::warning title=Discussion posts::GitHub refused to edit the release", out)
        (warning,) = job.warnings
        self.assertIn(f"/discussions/{post['number']}", warning)

    def test_a_linked_discussion_github_will_not_edit_gets_the_post_as_a_reply(self):
        # GitHub can say the token may edit the discussion a person linked, and still refuse.
        for can in (True, None):
            with self.subTest(can=can):
                fake = self.fake()
                fake.edits_refused = True
                fake.discussions[0].update(viewerCanUpdate=can, comments={"nodes": []})
                run(fake, "release", self.event())
                (reply,) = fake.made("addDiscussionComment")
                self.assertEqual(reply["id"], "D_5")
                self.assertNotIn("- [X]", reply["body"])
                fake.discussions[0]["comments"]["nodes"].append(
                    {"body": reply["body"], "author": BOT}
                )
                run(fake, "release", self.event())
                self.assertEqual(len(fake.mutations), 1)

    def test_an_edit_that_fails_for_another_reason_fails_the_run(self):
        fake = self.fake()
        failed = subprocess.CalledProcessError(1, ["gh", "api", "graphql"], stderr="gh: HTTP 502")
        answer = fake.graphql

        def graphql(query, **variables):
            if "updateDiscussion" in query:
                raise failed
            return answer(query, **variables)

        fake.graphql = graphql
        with self.assertRaises(subprocess.CalledProcessError):
            run(fake, "release", self.event())


@needs_yq
class PostsInput(unittest.TestCase):
    def test_the_posts_input_turns_a_post_off(self):
        fake = ReleasePost("run").fake()
        run(fake, "release", ReleasePost("run").event(), POSTS="summary,close")
        self.assertEqual(fake.mutations, [])

    def test_the_posts_input_leaves_a_question_s_issue_as_it_is(self):
        item = issue(5, "Why?", ["question"], "x")
        fake = IssuePosts("run").fake(item)
        labeled = IssuePosts("run").labeled(item, "question")
        summary, _ = RunSummary("run").summary(fake, "issues", labeled, POSTS="release,summary")
        self.assertEqual((fake.mutations, fake.writes), ([], []))
        self.assertIn("The posts input leaves out questions, so the issue stays as it is.", summary)

    def test_an_unknown_post_fails_the_run(self):
        for gone in ("polls", "breaking", "policy", "help", "idea"):
            with self.subTest(post=gone), self.assertRaises(SystemExit):
                posts.Run(FakeGitHub(), {"REPOSITORY": REPO, "POSTS": f"release,{gone}"})


@needs_yq
class IssuePosts(unittest.TestCase):
    def fake(self, *now, comments=()):
        """A fake whose issues are NOW, as the run reads them again, each with COMMENTS."""
        fake = FakeGitHub(files={})
        for item in now:
            fake.routes[f"repos/{REPO}/issues/{item['number']}"] = item
            fake.routes[f"repos/{REPO}/issues/{item['number']}/comments"] = list(comments)
        return fake

    def labeled(self, item, label):
        return {"action": "labeled", "issue": item, "label": {"name": label}}

    def test_the_question_label_points_the_asker_to_q_a_and_closes_the_issue(self):
        item = issue(5, "Why does it crash?", ["type: bug", "question"], "It crashed.")
        fake = self.fake(item)
        _, out = run(fake, "issues", self.labeled(item, "question"))
        self.assertEqual(fake.mutations, [])
        comment, close = fake.writes
        self.assertEqual(comment[1], f"repos/{REPO}/issues/5/comments")
        where = f"{SERVER}/{REPO}/discussions/categories/q-a"
        self.assertIn(f"Please ask it in Q&A: {where}", comment[2]["body"])
        self.assertIn("you can mark the reply that answers you", comment[2]["body"])
        self.assertNotIn("It crashed.", comment[2]["body"])
        self.assertEqual(
            close,
            ("PATCH", f"repos/{REPO}/issues/5", {"state": "closed", "state_reason": "not_planned"}),
        )
        self.assertIn(f"Pointed #5 to Q&A and closed it: {where}", out)

    def test_the_question_label_matches_in_any_letter_case(self):
        # GitHub finds a label whatever the case, so the input's need not be the repository's.
        item = issue(5, "Why?", ["Question"], "x")
        fake = self.fake(item)
        run(fake, "issues", self.labeled(item, "Question"), QUESTION_LABEL="question")
        self.assertEqual([w[0] for w in fake.writes], ["POST", "PATCH"])

    def test_the_questions_category_input_picks_the_category(self):
        item = issue(5, "Why?", ["question"], "x")
        fake = self.fake(item)
        fake.categories = CATEGORIES + [{"id": "C_h", "slug": "help", "name": "Help"}]
        run(fake, "issues", self.labeled(item, "question"), QUESTIONS_CATEGORY="help")
        self.assertIn(
            f"Please ask it in Help: {SERVER}/{REPO}/discussions/categories/help",
            fake.writes[0][2]["body"],
        )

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

    def test_an_issue_closed_or_relabeled_since_the_event_is_left_alone(self):
        # The run reads the issue again before it acts, so a label taken off before the job
        # starts, or the issue closed meanwhile, leaves it as it is.
        asked = issue(5, "Why?", ["question"], "x")
        for now in (issue(5, "Why?", ["type: bug"], "x"), dict(asked, state="closed")):
            with self.subTest(labels=sorted(posts.labels_of(now)), state=now["state"]):
                fake = self.fake(now)
                _, out = run(fake, "issues", self.labeled(asked, "question"))
                self.assertEqual((fake.mutations, fake.writes), ([], []))
                self.assertIn("#5 is no longer an open issue labeled 'question'", out)

    def test_a_run_that_repeats_points_the_asker_there_once(self):
        # The comment carries a marker, so a run that repeats while the issue is still open, such
        # as a re-run of a job whose close failed, closes it without saying it twice.
        item = issue(5, "Why?", ["question"], "x")
        fake = self.fake(item)
        run(fake, "issues", self.labeled(item, "question"))
        comment, close = fake.writes
        self.assertTrue(comment[2]["body"].endswith("\n\n<!-- discussion-posts: question 5 -->"))
        posted = {"body": comment[2]["body"], "user": {"login": VIEWER, "type": "Bot"}}
        again = self.fake(item, comments=[posted])
        _, out = run(again, "issues", self.labeled(item, "question"))
        self.assertEqual(again.writes, [close])
        self.assertIn("#5 was pointed to Q&A already.", out)

    def test_a_marker_counts_only_in_the_workflow_s_own_comment(self):
        item = issue(5, "Why?", ["question"], "x")
        copied = {"body": "<!-- discussion-posts: question 5 -->", "user": {"login": "asker"}}
        fake = self.fake(item, comments=[copied])
        run(fake, "issues", self.labeled(item, "question"))
        comment, _ = fake.writes
        self.assertEqual(comment[1], f"repos/{REPO}/issues/5/comments")
        self.assertIn("<!-- discussion-posts: question 5 -->", comment[2]["body"])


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
        self.assertEqual(
            (made["category"], made["title"]),
            ("C_gen", "🗓️ November 2026: 1 release and 2 changes merged"),
        )
        message = section(made["body"], "💬 Message")
        self.assertIn("#### 🔀 Changes merged (2)", message)
        self.assertIn("- Add a flag (#12)", message)
        self.assertIn(
            "in November 2026 (1 to 30 November): 1 release and 2 changes merged, with 4 issues "
            "opened and 2 closed",
            message,
        )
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
        # Only the General form's fields that fit a report: not an event's date and place, and
        # not the promises the form asks of a person posting.
        self.assertIn("### 🔗 Links\n\n- [Changes merged](", made["body"])
        self.assertNotIn("📍 When & Where", made["body"])
        self.assertNotIn("☑️ Before You Post", made["body"])
        self.assertNotIn("_No response_", made["body"])
        self.assertIn("discussion-posts: summary 2026-11", made["body"])

    def test_a_quiet_month_gets_no_summary(self):
        fake = self.fake()
        fake.routes[f"repos/{REPO}/releases"] = []
        run(fake, "schedule", {}, POSTS="summary")
        self.assertEqual(fake.mutations, [])

    def owned(self, number, title, labels=()):
        """A merged pull request by the repository's owner."""
        made = pull(number, title, labels)
        made["user"]["login"] = "tannergolden"
        return made

    def bot(self, number, title, labels=()):
        made = pull(number, title, labels)
        made["user"] = {"login": "dependabot[bot]", "type": "Bot"}
        return made

    def quiet(self, merged, opened=()):
        """A fake month with MERGED and OPENED and no release."""
        fake = self.fake(merged)
        fake.routes[f"repos/{REPO}/releases"] = []
        q = f"search/issues?q=repo:{REPO}"
        fake.routes[f"{q}+is:issue+created:{self.SPAN}&per_page=100"] = {"items": list(opened)}
        return fake

    def test_the_summary_is_on_by_default(self):
        fake = self.fake([pull(12, "feat: ✨ x")])
        run(fake, "schedule", {})
        self.assertEqual(len(fake.made("createDiscussion")), 1)

    def test_the_posts_input_cannot_leave_the_summary_out(self):
        fake = self.fake([pull(12, "feat: ✨ x")])
        run(fake, "schedule", {}, POSTS="release,question,close")
        (made,) = fake.made("createDiscussion")
        self.assertTrue(made["title"].startswith("🗓️ November 2026: "), made["title"])

    def test_a_month_of_upkeep_by_the_owner_and_bots_gets_no_summary(self):
        merged = [
            self.owned(12, "chore: 🧰 tidy", ["type: chore"]),
            self.owned(13, "ci: 👷 cache", ["type: ci"]),
            self.owned(14, "docs: 📚 typo", ["type: documentation"]),
            self.bot(15, "chore(deps): 📦 bump x", ["type: chore"]),
        ]
        opened = [issue(30, "Note to self", user={"login": "tannergolden"})]
        fake = self.quiet(merged, opened)
        _, out = run(fake, "schedule", {})
        self.assertEqual(fake.mutations, [])
        self.assertIn(
            "November 2026 had 4 changes merged (Docs 1, Build and CI 1, Chores 2), 1 issue "
            "opened and 0 closed, with no release, no change readers would notice and nobody else "
            "taking part, so there is no summary.",
            out,
        )

    def test_a_month_of_docs_alone_gets_no_summary(self):
        fake = self.quiet([self.owned(12, "docs: 📚 reword", ["type: documentation"])])
        run(fake, "schedule", {})
        self.assertEqual(fake.made("createDiscussion"), [])

    def test_a_release_is_news_even_in_a_month_of_upkeep(self):
        fake = self.fake([self.owned(12, "chore: 🧰 tidy", ["type: chore"])])
        run(fake, "schedule", {})
        self.assertEqual(len(fake.made("createDiscussion")), 1)

    def test_a_change_readers_notice_is_news(self):
        for title, labels in [
            ("fix: 🐛 stop the crash", ["type: bug"]),
            ("feat: ✨ add a flag", []),
            ("revert: ⏪ undo the flag", ["type: revert"]),
            ("Update the thing", []),
        ]:
            with self.subTest(title):
                fake = self.quiet([self.owned(12, "chore: 🧰 tidy"), self.owned(13, title, labels)])
                run(fake, "schedule", {})
                self.assertEqual(len(fake.made("createDiscussion")), 1)

    def test_someone_else_taking_part_is_news(self):
        for merged, opened in [
            ([self.owned(12, "chore: 🧰 tidy")], [issue(30, "It breaks")]),
            ([pull(12, "docs: 📚 fix a link", ["type: documentation"])], []),
        ]:
            with self.subTest(merged=merged[0]["user"]["login"], opened=len(opened)):
                fake = self.quiet(merged, opened)
                run(fake, "schedule", {})
                self.assertEqual(len(fake.made("createDiscussion")), 1)

    def test_a_bot_taking_part_is_not_news(self):
        opened = [issue(30, "Weekly report", user={"login": "github-actions[bot]", "type": "Bot"})]
        fake = self.quiet([self.bot(12, "chore(deps): 📦 bump x", ["type: chore"])], opened)
        run(fake, "schedule", {})
        self.assertEqual(fake.made("createDiscussion"), [])

    def test_a_bot_shows_by_name_without_a_link_to_a_profile_it_lacks(self):
        bot = self.bot(15, "chore(deps): 📦 bump x", ["type: chore"])
        cases = [
            ([pull(12, "feat: ✨ add a flag"), bot], "- Bump x (#15) by dependabot\\[bot\\], "),
            ([bot], "These reached `Development`, all by dependabot\\[bot\\]. "),
        ]
        for merged, shown in cases:
            with self.subTest(shown=shown):
                fake = self.fake(merged)
                fake.routes[f"repos/{REPO}/pulls"] = [dict(bot, created_at="2026-11-28T10:00:00Z")]
                run(fake, "schedule", {}, POSTS="summary")
                message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
                self.assertIn(shown, message)
                self.assertIn(
                    f"- [#15: Bump x]({SERVER}/{REPO}/pull/15) by dependabot\\[bot\\], open since",
                    message,
                )
                self.assertNotIn(f"({SERVER}/dependabot", message)

    def test_a_new_summary_closes_the_one_before_it(self):
        fake = self.fake([pull(12, "feat: ✨ x")])
        marker = "<!-- discussion-posts: {} -->"
        fake.discussions = [
            {"id": "D_1", "number": 1, "url": "u1", "body": marker.format("summary 2026-10")},
            {"id": "D_2", "number": 2, "url": "u2", "body": marker.format("release v1.4.0")},
            {"id": "D_3", "number": 3, "url": "u3", "body": "by hand"},
        ]
        for discussion in fake.discussions:
            discussion["author"] = BOT
        run(fake, "schedule", {}, POSTS="summary")
        (made,) = fake.made("createDiscussion")
        self.assertIn("summary 2026-11", made["body"])
        self.assertEqual(fake.made("closeDiscussion"), [{"id": "D_1", "reason": "OUTDATED"}])
        note = fake.made("addDiscussionComment")[0]["body"]
        self.assertIn("The summary for November 2026 is up, so this one is closing:", note)
        self.assertIn(f"{SERVER}/{REPO}/discussions/", note)

    def test_a_summary_that_exists_takes_over_from_one_still_open(self):
        # A run that repeats, such as a re-run after the close of October's summary failed, posts
        # no second November summary, and closes October's as the run that posted it would have.
        fake = self.fake([pull(12, "feat: ✨ x")])
        marker = "<!-- discussion-posts: {} -->"
        fake.discussions = [
            {"id": "D_1", "number": 1, "url": "u1", "body": marker.format("summary 2026-10")},
            {
                "id": "D_2",
                "number": 2,
                "url": "u2",
                "body": marker.format("summary 2026-11"),
                "category": "C_gen",
            },
        ]
        for discussion in fake.discussions:
            discussion["author"] = BOT
        _, out = run(fake, "schedule", {}, POSTS="summary")
        self.assertEqual(fake.made("createDiscussion"), [])
        self.assertEqual(fake.made("closeDiscussion"), [{"id": "D_1", "reason": "OUTDATED"}])
        (note,) = fake.made("addDiscussionComment")
        self.assertEqual(
            note,
            {
                "id": "D_1",
                "body": "The summary for November 2026 is up, so this one is closing: u2. "
                "Everything in it still stands.",
            },
        )
        self.assertIn("The November 2026 summary is posted already: u2", out)
        self.assertFalse(any("search/issues" in path for path in fake.reads))

    def test_a_summary_past_the_100_newest_discussions_is_still_found(self):
        # A busy category: 150 newer discussions stand before this month's summary.
        fake = self.fake([pull(12, "feat: ✨ x")])
        newer = [
            {
                "id": f"D_{n}",
                "number": n,
                "url": f"u{n}",
                "body": "chatter",
                "category": "C_gen",
                "createdAt": f"2026-12-01T{n // 60:02d}:{n % 60:02d}:00Z",
                "author": {"login": "someone"},
            }
            for n in range(10, 160)
        ]
        posted = {
            "id": "D_2",
            "number": 2,
            "url": "u2",
            "body": "<!-- discussion-posts: summary 2026-11 -->",
            "category": "C_gen",
            "createdAt": "2026-11-30T23:00:00Z",
            "author": BOT,
        }
        fake.discussions = [*newer, posted]
        _, out = run(fake, "schedule", {}, POSTS="summary")
        self.assertEqual(fake.mutations, [])
        self.assertIn("The November 2026 summary is posted already", out)

    def test_a_marker_counts_only_in_a_post_the_workflow_wrote(self):
        # Anyone can copy a marker into a post of their own: theirs neither stands in for this
        # month's summary nor closes as an earlier one.
        fake = self.fake([pull(12, "feat: ✨ x")])
        marker = "<!-- discussion-posts: {} -->"
        fake.discussions = [
            {
                "id": "D_1",
                "number": 1,
                "url": "u1",
                "body": marker.format("summary 2026-11"),
                "category": "C_gen",
            },
            {"id": "D_2", "number": 2, "url": "u2", "body": marker.format("summary 2026-10")},
        ]
        for discussion in fake.discussions:
            discussion["author"] = {"login": "someone"}
        run(fake, "schedule", {}, POSTS="summary")
        (made,) = fake.made("createDiscussion")
        self.assertIn("discussion-posts: summary 2026-11", made["body"])
        self.assertEqual(fake.made("closeDiscussion"), [])

    def on_day(self, day, fake):
        job = posts.Run(fake, {"REPOSITORY": REPO, "POSTS": "summary"})
        job.now = NOW.replace(day=day)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            job.main("schedule", {})
        return out.getvalue()

    def test_a_summary_with_nowhere_to_go_stops_before_it_reads_the_month(self):
        # With no category or no form to post it with, the run says why at once rather than
        # after reading the whole month.
        for gone, why in (
            ("category", f"{REPO} has no discussion category 'general'"),
            ("form", "No form for the 'general' category"),
        ):
            with self.subTest(missing=gone):
                fake = self.fake([pull(12, "feat: ✨ x")])
                if gone == "category":
                    fake.categories = [c for c in CATEGORIES if c["slug"] != "general"]
                else:
                    fake.files = {}
                _, out = run(fake, "schedule", {}, POSTS="summary")
                self.assertEqual(fake.mutations, [])
                self.assertEqual([p for p in fake.reads if p != f"repos/{REPO}"], [])
                self.assertIn(f"{why}, so nothing is posted to it.", out)

    def test_a_missed_first_is_made_up_for_in_the_first_week(self):
        # GitHub can drop a busy day's scheduled run, and a run can fail: a later run that
        # week posts the summary the 1st's run did not.
        fake = self.fake([pull(12, "feat: ✨ x")])
        self.on_day(7, fake)
        (made,) = fake.made("createDiscussion")
        self.assertEqual(made["title"], "🗓️ November 2026: 1 release and 1 change merged")

    def test_a_posted_summary_is_not_counted_again(self):
        fake = self.fake([pull(12, "feat: ✨ x")])
        self.on_day(1, fake)
        reads = len(fake.reads)
        out = self.on_day(2, fake)
        self.assertEqual(len(fake.made("createDiscussion")), 1)
        self.assertIn("The November 2026 summary is posted already", out)
        self.assertFalse(any("search/issues" in path for path in fake.reads[reads:]))

    def test_later_days_post_no_summary(self):
        fake = self.fake([pull(12, "feat: ✨ x")])
        self.on_day(8, fake)
        self.assertEqual(fake.mutations, [])

    def test_the_help_list_holds_the_five_lowest_numbered_issues(self):
        # The two labels' lists hold six issues between them, #5 under both, and a pull request,
        # which is no issue to pick up.
        fake = self.fake([pull(12, "feat: ✨ x")])
        lists = {
            "help%20wanted": [
                issue(9, "Issue 9"),
                issue(2, "A pull request", pull_request={}),
                issue(5, "Issue 5"),
            ],
            "good%20first%20issue": [issue(n, f"Issue {n}") for n in (5, 7, 3, 4, 8)],
        }
        for label, items in lists.items():
            fake.routes[f"repos/{REPO}/issues?labels={label}&state=open&per_page=10"] = items
        run(fake, "schedule", {}, POSTS="summary")
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        self.assertIn(
            "These issues would welcome a hand:\n\n"
            + "\n".join(f"- [#{n}: Issue {n}]({SERVER}/{REPO}/issues/{n})" for n in (3, 4, 5, 7, 8))
            + "\n\nEvery issue labeled",
            message,
        )

    def test_an_empty_help_list_names_no_label_and_leaves_out_how_to_take_part(self):
        # Empty means none, as with question-label, not the default list: no issue is read for
        # it, and the summary has no section on taking part.
        fake = rich(self.fake([pull(12, "feat: ✨ x")]))
        run(fake, "schedule", {}, POSTS="summary", HELP_LABELS="")
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        self.assertNotIn("How to take part", message)
        self.assertEqual([path for path in fake.reads if "/issues?labels=" in path], [])


class Sweep(unittest.TestCase):
    def node(self, number, kind, key, created, comments=(), **extra):
        """An open automated post. Each of COMMENTS is when it was made, or that and when the
        newest reply under it was made, as the sweep reads them."""
        threads = [(c, ()) if isinstance(c, str) else c for c in comments]
        return {
            "id": f"D_{number}",
            "number": number,
            "url": f"{SERVER}/{REPO}/discussions/{number}",
            "body": f"### A\n\nb\n\n<!-- discussion-posts: {kind} {key} -->",
            "createdAt": created,
            "isAnswered": False,
            "answerChosenAt": None,
            "author": BOT,
            "comments": {
                "nodes": [
                    {"createdAt": at, "replies": {"nodes": [{"createdAt": r} for r in replies]}}
                    for at, replies in threads
                ]
            },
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
        run(fake, "schedule", {}, now=SWEEP_DAY)
        self.assertEqual(self.closed(fake), [("D_1", "OUTDATED"), ("D_3", "OUTDATED")])
        (note, _) = fake.made("addDiscussionComment")
        self.assertIn("no new comments or replies for 30 days", note["body"])

    def test_a_reply_keeps_a_post_open_as_a_comment_does(self):
        # GitHub lists a reply under the comment it answers, not among the discussion's comments,
        # so a post whose talk is all in replies is still being talked about.
        old, recent = "2026-10-01T00:00:00Z", "2026-11-25T00:00:00Z"
        fake = FakeGitHub(
            discussions=[
                self.node(1, "release", "v1.0.0", old, [(old, [recent]), old]),
                self.node(2, "summary", "2026-09", old, [(old, [old])]),
            ]
        )
        run(fake, "schedule", {}, now=SWEEP_DAY)
        self.assertEqual(self.closed(fake), [("D_2", "OUTDATED")])
        note = fake.made("addDiscussionComment")[0]["body"]
        self.assertIn("has had no new comments or replies for 30 days", note)

    def test_the_sweep_closes_only_posts_the_workflow_wrote(self):
        # A marker in a post someone else wrote, or one whose author's account is gone, does not
        # make it the workflow's to close.
        old = "2026-10-01T00:00:00Z"
        fake = FakeGitHub(
            discussions=[
                self.node(1, "release", "v1.0.0", old, author={"login": "someone"}),
                self.node(2, "summary", "2026-09", old, author=None),
                self.node(3, "release", "v0.9.0", old),
            ]
        )
        run(fake, "schedule", {}, now=SWEEP_DAY)
        self.assertEqual(self.closed(fake), [("D_3", "OUTDATED")])

    def test_the_close_after_days_input_sets_the_wait(self):
        fake = FakeGitHub(discussions=[self.node(1, "release", "v1.0.0", "2026-11-20T00:00:00Z")])
        run(fake, "schedule", {}, now=SWEEP_DAY, CLOSE_AFTER_DAYS="7")
        self.assertEqual(self.closed(fake), [("D_1", "OUTDATED")])

    def test_zero_days_closes_each_post_and_a_number_below_zero_none(self):
        for days, closed in (("0", [("D_1", "OUTDATED")]), ("-1", [])):
            with self.subTest(days=days):
                quiet = self.node(1, "release", "v1.0.0", "2026-01-01T00:00:00Z")
                fake = FakeGitHub(discussions=[quiet])
                job, _ = run(fake, "schedule", {}, now=SWEEP_DAY, CLOSE_AFTER_DAYS=days)
                self.assertEqual(self.closed(fake), closed)
                said = "close-after-days is below 0, so no post closes for being quiet."
                self.assertEqual(said in job.notes, not closed)

    def test_a_note_says_why_before_each_close(self):
        fake = FakeGitHub(discussions=[self.node(1, "release", "v1", "2026-01-01T00:00:00Z")])
        run(fake, "schedule", {}, now=SWEEP_DAY)
        self.assertEqual(
            [n for n, _ in fake.mutations], ["addDiscussionComment", "closeDiscussion"]
        )
        # A release can be withdrawn after its post, so the note doesn't vouch for it.
        note = fake.made("addDiscussionComment")[0]["body"]
        self.assertIn("no new comments or replies for 30 days", note)
        self.assertNotIn("still stands", note)

    def test_past_ten_pages_of_open_discussions_the_run_warns_once_that_it_read_only_some(self):
        # GitHub gives 100 open discussions to a page, and the run reads ten. A post on the fifth
        # closes, and one past the tenth stays open, so the run warns, once, though the month's
        # takeover and the sweep each read the pages.
        old = "2026-10-01T00:00:00Z"
        posted = self.node(1, "summary", "2026-11", "2026-12-01T00:00:00Z", category="C_gen")
        chatter = [
            {"id": f"D_{n}", "number": n, "url": f"u{n}", "body": "Hi", "author": {"login": "a"}}
            for n in range(1000, 1998)
        ]
        fake = FakeGitHub(
            discussions=[
                posted,
                *chatter[:498],
                self.node(2, "release", "v1.0.0", old),
                *chatter[498:],
                self.node(3, "release", "v0.9.0", old),
            ]
        )
        job, out = run(fake, "schedule", {}, now=NOW.replace(day=3))
        self.assertEqual(self.closed(fake), [("D_2", "OUTDATED")])
        self.assertEqual(
            [line for line in out.split("\n") if line.startswith("::warning")],
            [
                "::warning title=Discussion posts::More than 1,000 discussions are open, and the "
                "run reads only 1,000, so any of its posts among the rest stays open."
            ],
        )
        self.assertEqual(
            job.warnings,
            [
                "More than 1,000 discussions are open, and the run read only 1,000, so any of its "
                "posts among the rest stayed open."
            ],
        )


@contextlib.contextmanager
def within(seconds):
    """Fails the block if it runs longer than SECONDS. Python checks for signals while a regular
    expression runs, so the alarm stops one that would run for hours."""

    def late(signum, frame):
        raise AssertionError(f"took longer than {seconds} seconds")

    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


class Helpers(unittest.TestCase):
    def test_subject_drops_the_type_scope_emoji_and_number(self):
        self.assertEqual(posts.subject("feat(api)!: ✨ rename it (#12)"), "Rename it")
        self.assertEqual(posts.subject("fix: `x` breaks"), "`x` breaks")
        # Only an emoji goes: a mark a keyboard types is part of the title.
        for title, shown in (
            ("[core] Fix it", "[core] Fix it"),
            ("#123 Fix it", "#123 Fix it"),
            ("fix(env): 🐛 .env is read twice", ".env is read twice"),
            ("fix(env): 1️⃣ read it once", "Read it once"),
        ):
            with self.subTest(title=title):
                self.assertEqual(posts.subject(title), shown)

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

    def test_a_date_reads_day_month_year_as_document_styling_sets(self):
        self.assertEqual(posts.human_date("2026-12-06T09:00:00Z"), "6 December 2026")
        self.assertEqual(posts.day_of("2026-12-13"), "13 December")

    def test_a_title_shows_as_words_and_each_mention_in_it_is_broken(self):
        # The title that showed a post adding what a title wrote: a mention and an image, and a
        # bracket that closed the link the title stood in.
        self.assertEqual(
            posts.plain("fix] @alice ![x](https://t.example/p.png) [see"),
            "fix\\] \\@\u200balice \\!\\[x\\]\\(https\\://t\\.example/p\\.png\\) \\[see",
        )
        # An @ after a letter or a digit starts no mention, so an email address stays whole.
        self.assertEqual(posts.plain("from a@b.example"), "from a\\@b\\.example")

    def test_copied_text_keeps_its_markdown_but_no_mention_or_tag(self):
        self.assertEqual(
            posts.prose(
                "Thanks @alice, &#64;bob and @&#97;l: <img src=x> but **bold**, [a link](u), "
                "`<code>`, \\<b> and <https://x.example>, from a@b.example.\n"
                "```html\n<kept>\n```"
            ),
            "Thanks @\u200balice, @\u200bbob and @\u200b&#97;l: &lt;img src=x> but **bold**, "
            "[a link](u), `<code>`, &lt;b> and <https://x.example>, from a@b.example.\n"
            "```html\n<kept>\n```",
        )

    def test_copied_code_and_addresses_stay_as_written(self):
        # GitHub finds no mention in code or in an address, and a hidden character there would
        # break a command or a link someone copies out of the post.
        for written in (
            "Run `npm install @scope/pkg`, not `&#64;scope`, first.",
            "- Pin it:\n\n  ```sh\n  npm install @scope/pkg\n  ```",
            "See [`@scope/pkg`](https://www.npmjs.com/package/@scope/pkg 'npm').",
            "See <https://example.com/@name>.",
            "See https://example.com/@name and www.example.com/@name.",
        ):
            with self.subTest(written=written):
                self.assertEqual(posts.prose(written), written)
        # A mention in plain text, or in a link's text, is still broken.
        self.assertEqual(
            posts.prose("Thanks @alice for [@alice's fix](https://example.com/@alice)."),
            "Thanks @\u200balice for [@\u200balice's fix](https://example.com/@alice).",
        )

    def test_code_or_an_address_github_may_read_as_text_gets_its_mentions_broken(self):
        for written in (
            # A code span can run on to the next line, so these backticks pair differently.
            "`a\nb` @alice `c`",
            # A | splits a table's cell, even in code or a link.
            "| a | b |\n| - | - |\n| `x|@alice` | [y](z|@alice) |",
            # A fenced code block ends with the list item it is in.
            "- a\n  ```\n  b\n- @alice\n  ```",
            # Four spaces make indented code, not a fence.
            "    ```\n@alice",
            # A link can't hold a link, and a bracket that opens none starts none.
            "[<https://example.com>](@alice) and x](@alice)",
            # Emphasis splits a web address before GitHub links it.
            "https://example.com/_a_/@alice",
        ):
            with self.subTest(written=written):
                self.assertNotIn("@alice", posts.prose(written))

    def test_a_description_reads_by_the_rule_the_checks_use(self):
        def rule(path):
            start, end = "# The description rule: how", "# End of the description rule.\n"
            words = path.read_text("utf-8")
            self.assertEqual((words.count(start), words.count(end)), (1, 1))
            return words[words.index(start) : words.index(end)]

        self.assertEqual(rule(SCRIPT), rule(SCRIPT.with_name("workflow-interface.py")))

    @unittest.skipUnless(hasattr(signal, "setitimer"), "needs an alarm to stop a slow run")
    def test_a_long_or_crafted_line_is_read_in_seconds(self):
        # A pull request's description can hold any of these. A pattern that could split a line
        # more than one way, or read a run of backticks again for each backtick in it, took from
        # 7 seconds to hours on one of them, and the post waited for it.
        for written in (
            "-  " * 40 + "x",
            "1.   " * 30 + "x",
            "`" * 30000 + "a" * 30000 + "`",
            "x" + "`" * 30000 + "a" * 30000,
            "-" * 60000 + "x",
        ):
            with self.subTest(written=written[:10]), within(seconds=2):
                self.assertEqual(posts.prose(written), written)
        # A whole description of line breaks, comments never closed, a heading's spaces or a
        # link's took from 3 seconds to more than a minute.
        for written in (
            "x" + "\n" * 65000 + "y",
            "<!--" * 16000,
            "## a" + " " * 65000 + "b",
            "[a](" + " " * 65000 + "x",
        ):
            with self.subTest(written=written[:10]), within(seconds=2):
                posts.sections(written)
                posts.prose(posts.strip_comments(written))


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
            [("Security", [3]), ("Features", [2]), ("Docs", [4]), ("Other changes", [1])],
        )

    @needs_yq
    def test_changes_group_in_the_order_the_release_notes_check_labels(self):
        # The notes put a change in the first group whose label it carries, so a change with two
        # "type:" labels lands in the same group in a post as in the notes.
        notes = posts.parse_yaml((ROOT / ".github" / "release.yml").read_text("utf-8"))
        categories = [c["labels"] for c in notes["changelog"]["categories"]]

        def first(labels):
            # The first group of the notes that names one of LABELS, or after them all for a
            # group the notes leave out.
            named = (i for i, c in enumerate(categories) for k in labels if f"type: {k}" in c)
            return min(named, default=len(categories))

        order = [(first(labels), name) for name, labels, _ in posts.GROUPS]
        self.assertEqual(order, sorted(order, key=lambda o: o[0]))
        both = pull(1, "fix(form): 🐛 name the field", ["type: bug", "type: accessibility"])
        self.assertEqual(posts.group_of(both), "Accessibility")


@needs_yq
class TrialPosts(unittest.TestCase):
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
                        print(json.dumps({{"data": {{"repository": {{
                            "id": "R_1", "discussionCategories": {{"nodes": []}}, "discussions": {{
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
            # The run reads the real clock: on days 1 to 7 the monthly summary calls GitHub first.
            args, data = calls[-1]
            self.assertEqual(args[:3], ["api", "graphql", "--input"])
            self.assertIn("states: [OPEN]", json.loads(data)["query"])
            self.assertIn("so there is nothing to close.", summary.read_text())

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


def rich(fake):
    """FAKE, with the details a real repository gives: its description and the other issues that
    ask for help."""
    fake.routes[f"repos/{REPO}"] = INFO
    fake.routes[f"repos/{REPO}/issues?labels=help%20wanted&state=open&per_page=10"] = [
        issue(3, "Add a dark theme"),
        issue(40, "Add a high-contrast theme"),
        issue(41, "Not an issue", pull_request={}),
    ]
    return fake


def follows(test, body, slug, left_out=()):
    """Check BODY is exactly what GitHub makes of the SLUG form, submitted: every field and only
    those, in order, under their labels, each value the kind its field takes. LEFT_OUT names the
    fields, by id, a post that fills only the fields that fit it leaves out."""
    fields = [f for f in form(slug).fields if f.get("id") not in left_out]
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


@needs_yq
class FollowsTheForms(unittest.TestCase):
    """Every post, plain and with every detail, is laid out 1:1 as its form is."""

    def made(self):
        bodies = []
        # Release: the release's own discussion is filled in.
        fake = ReleasePost("run").fake()
        run(fake, "release", ReleasePost("run").event())
        bodies.append(("announcements", fake.made("updateDiscussion")[0]["body"]))
        # Monthly summary.
        fake = MonthlySummary("run").fake([pull(12, "feat: ✨ x")], opened=2, closed=1)
        run(fake, "schedule", {}, POSTS="summary")
        bodies.append(("general", fake.made("createDiscussion")[0]["body"]))
        return bodies

    # The fields each post leaves out: the summary fills only the General form's fields that fit
    # a report, so not an event's date and place, and not the promises asked of a person.
    LEFT_OUT = {"release": (), "summary": ("when", "checklist")}

    def test_every_post_has_every_field_of_its_form_in_order_and_nothing_else(self):
        bodies = self.made()
        kinds = [posts.MARKER_RE.search(body).group("kind") for _, body in bodies]
        self.assertEqual(kinds, ["release", "summary"])
        for kind, (slug, body) in zip(kinds, bodies, strict=True):
            follows(self, body, slug, self.LEFT_OUT[kind])

    def test_each_group_has_a_heading_and_each_link_a_name(self):
        _, listing = ReleasePost("run").post(
            pull(12, "feat: ✨ x"), pull(13, "fix: 🐛 y"), notes=""
        )
        fake = rich(MonthlySummary("run").fake([pull(12, "feat: ✨ x")], opened=2, closed=1))
        milestone = {"title": "v2", "html_url": f"{SERVER}/{REPO}/milestone/1", "open_issues": 1}
        coming = dict(pull(50, "feat: ✨ z"), created_at="2026-11-28T10:00:00Z")
        fake.routes[f"repos/{REPO}/pulls"] = [coming]
        fake.routes[f"repos/{REPO}/milestones"] = [milestone]
        run(fake, "schedule", {}, POSTS="summary")
        summary = fake.made("createDiscussion")[0]["body"]
        for body, headings in (
            (listing, ("✨ Features", "🐛 Fixes")),
            (summary, ("✨ Features", "🔃 Pull requests open (1)", "🎯 Milestones")),
        ):
            with self.subTest(headings=headings):
                for heading in headings:
                    self.assertIn(f"\n##### {heading}\n", body)
                self.assertNotRegex(body, r"(?m)^\*\*[^*]+\*\*$")
                self.assertNotRegex(body, r"(?<!\()https://")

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
        run(fake, "release", release.event())
        body = fake.made("updateDiscussion")[0]["body"]
        announcement = section(body, "📢 Announcement")
        self.assertIn(
            "#### 📊 At a glance\n\n"
            "- Published 1 December 2026, 30 days after v1.4.0 (1 November 2026)\n"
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
            "[person13](https://github.com/person13) for the changes in it.",
            announcement,
        )
        self.assertIn(
            "From #12:\n\n- Every caller that passes `token`", section(body, "👥 Who It Affects")
        )
        self.assertIn(
            f"- Downloads:\n  - [x.zip]({SERVER}/x.zip) (2.4 MB)", section(body, "🔗 Links")
        )

    def test_a_release_with_as_many_files_as_github_lists_says_at_least_that_many(self):
        # GitHub lists at most 300 of a comparison's changed files, so at 300 there may be more:
        # the post says at least 300, and leaves out the lines, which it can't count for the rest.
        for count, said in (
            (299, "- 400 commits, 299 files changed: 299 lines added and 598 removed\n"),
            (1, "- 400 commits, 1 file changed: 1 line added and 2 removed\n"),
            (300, "- 400 commits, at least 300 files changed\n"),
        ):
            with self.subTest(files=count):
                release = ReleasePost("run")
                fake = release.fake()
                fake.routes[f"repos/{REPO}/compare/v1.4.0...v2.0.0"].update(
                    total_commits=400, files=[{"additions": 1, "deletions": 2}] * count
                )
                run(fake, "release", release.event())
                announcement = section(fake.made("updateDiscussion")[0]["body"], "📢 Announcement")
                self.assertIn(said, announcement)
                self.assertEqual(announcement.count("lines added"), int(count == 299))

    def test_the_summary_compares_months_and_says_who_took_part_and_what_comes_next(self):
        summary = MonthlySummary("run")
        newcomer = pull(13, "fix(api): 🐛 fix it", ["type: bug"])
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
            "#### 📊 In numbers\n\n| Count | November | October |\n| --- | ---: | ---: |\n"
            "| Releases | 1 | 0 |\n| Changes merged | 2 | 5 |\n| Issues opened | 1 | 3 |\n"
            "| Issues closed | 0 | 0 |\n| Commits to `Development` | 9 | 4 |\n"
            "| Discussions started | 2 | 0 |",
            message,
        )
        self.assertIn(
            "- Add a flag (#12) by [person12](https://github.com/person12), 20 November", message
        )
        self.assertIn(
            "#### 💬 Most discussed\n\nOf the issues and pull requests updated in November, these "
            f"have the most comments in all:\n\n- [#30: Busy]({SERVER}/{REPO}/issues/30): 8 "
            "comments",
            message,
        )
        self.assertNotIn("Quiet", message)
        self.assertIn(
            "#### 🙌 People\n\nThanks to [asker](https://github.com/asker) (1 issue), "
            "[person12](https://github.com/person12) (1 change) and "
            "[person13](https://github.com/person13) (1 change) for taking part.",
            message,
        )
        self.assertIn(
            f"##### 🔃 Pull requests open (1)\n\n- [#50: Next thing]({SERVER}/{REPO}/pull/50) by "
            "[person50](https://github.com/person50), open since 28 November 2026",
            message,
        )
        self.assertIn(
            f"- [v2]({SERVER}/{REPO}/milestone/1): 1 of 4 issues closed, due 20 December 2026",
            message,
        )
        self.assertNotIn("Saves and shares search filters", message)
        self.assertIn(f"- [#3: Add a dark theme]({SERVER}/{REPO}/issues/3)", message)

    def test_the_summary_says_no_more_than_it_counted(self):
        # A release holds only what reached the branch it was cut from, GitHub counts an item's
        # comments over its whole life, and the open pull requests can run past one page.
        summary = MonthlySummary("run")
        fake = summary.fake([pull(12, "feat: ✨ add a flag")])
        busiest = f"search/issues?q=repo:{REPO}+updated:{summary.SPAN}&sort=comments&order=desc"
        fake.routes[f"{busiest}&per_page=3"] = {"items": [issue(30, "Busy", comments=8)]}
        fake.routes[f"repos/{REPO}/pulls"] = [
            dict(pull(n, f"feat: ✨ thing {n}"), created_at="2026-11-28T10:00:00Z")
            for n in range(200, 50, -1)
        ]
        whole = fake.get

        def first(path):
            # One page, as gh gives one without --paginate.
            found = whole(path)
            return found[:100] if isinstance(found, list) else found

        fake.first = first
        run(fake, "schedule", {}, POSTS="summary")
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        self.assertIn("Some may be in v1.4.0; the rest ship in a later release.", message)
        self.assertNotIn("shipped in a release", message)
        self.assertIn(
            "#### 💬 Most discussed\n\nOf the issues and pull requests updated in November, these "
            "have the most comments in all:\n\n- [#30: Busy]",
            message,
        )
        self.assertIn("##### 🔃 Pull requests open (150)\n", message)
        self.assertIn("And 145 more pull requests.", message)

    def test_a_month_without_a_release_says_its_changes_ship_in_a_later_one(self):
        # The next release may be a hotfix that holds none of them.
        summary = MonthlySummary("run")
        fake = summary.fake([pull(12, "feat: ✨ add a flag")])
        fake.routes[f"repos/{REPO}/releases"][0]["published_at"] = "2026-10-03T09:00:00Z"
        run(fake, "schedule", {}, POSTS="summary")
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        self.assertIn(
            "These reached `Development`, all by [person12](https://github.com/person12). They "
            "ship in a later release.",
            message,
        )
        self.assertNotIn("next release", message)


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

    def test_a_sentence_stays_or_goes_whole_and_stays_when_it_says_what_changes(self):
        for text, shown in (
            (
                "In this PR, the `token` input becomes `app-token`.",
                "In this change, the `token` input becomes `app-token`.",
            ),
            (
                "The pull request run had gaps of its own. This Pull Request closes them.",
                "The pull request run had gaps of its own. This change closes them.",
            ),
            ("Every commit now needs a body.",) * 2,
            (
                "It moves the tools: The next pull request moves Node.js. Nothing else changes.",
                "Nothing else changes.",
            ),
        ):
            with self.subTest(text=text):
                self.assertEqual(posts.for_readers_summary(text), shown)

    def test_a_lead_starts_with_any_word_or_mark_that_opens_a_sentence(self):
        for first in (
            "**Breaking**: the input is renamed.",
            "*Every* caller has to rename the input.",
            "1.5 is the new default.",
            "#12 asked for a flag.",
            "-1 now means no limit.",
        ):
            with self.subTest(first=first):
                body = f"## Summary\n\n---\n\n{first}\n\nThe old name was unclear."
                self.assertEqual(posts.lead_of(pull(1, "feat: ✨ x", body=body)), first)
        for heading in ("### Description", "# Rename\n\n## What"):
            with self.subTest(heading=heading):
                body = f"{heading}\n\nRenames the input.\n\nThe old name was unclear."
                self.assertEqual(
                    posts.lead_of(pull(1, "feat: ✨ x", body=body)), "Renames the input."
                )
        # An empty Summary gives no lead, rather than the text of the section after it.
        body = "## Summary\n\n## Linked Work\n\nCloses #7."
        self.assertEqual(posts.lead_of(pull(1, "feat: ✨ x", body=body)), "")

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

    @needs_yq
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
            "It is the first release. It holds 2 changes: 1 security fix and 1 feature.",
            announcement,
        )
        self.assertIn(
            "#### 📊 At a glance\n\n- 2 pull requests from 2 people\n- 2 commits", announcement
        )
        self.assertIn(f"- Check the token's scope ([#13]({SERVER}/{REPO}/pull/13))", announcement)
        links = section(body, "🔗 Links")
        self.assertIn(f"- [Every commit in it]({SERVER}/{REPO}/commits/v2.0.0)", links)
        self.assertNotIn("compare", links)
        follows(self, body, "announcements")

    @needs_yq
    def test_a_first_release_tagged_with_build_metadata_reads_its_history(self):
        # A query reads a + as a space, so the tag goes into the history read encoded. Read as
        # "v2.0.0 build.5", the tag named no commit, and the post listed no change.
        release = ReleasePost("run")
        fake = release.fake()
        tag = "v2.0.0+build.5"
        fake.routes[f"repos/{REPO}/releases/9"]["tag_name"] = tag
        fake.routes[f"repos/{REPO}/releases"] = [
            {"tag_name": tag, "published_at": "2026-12-01T09:00:00Z"}
        ]
        fake.routes[f"repos/{REPO}/commits?sha=v2.0.0%2Bbuild.5&per_page=100&page=1"] = [
            {"sha": "sha20", "commit": {"message": "chore(promotion): 🚀 promote"}},
            {"sha": "sha13", "commit": {"message": "fix(api): 🐛 x\n\nWhy."}},
        ]
        run(fake, "release", release.event())
        announcement = section(fake.made("updateDiscussion")[0]["body"], "📢 Announcement")
        self.assertIn(
            "It is the first release. It holds 2 changes: 1 security fix and 1 feature.",
            announcement,
        )
        self.assertIn(
            "#### 📊 At a glance\n\n- 2 pull requests from 2 people\n- 2 commits", announcement
        )

    @needs_yq
    def test_a_first_release_read_in_part_says_it_holds_at_least_what_was_read(self):
        # The first release's history is read up to five pages of 100 commits. When it goes on
        # past them, or a later page fails to read, the counts are of the commits read, not the
        # total.
        history = f"repos/{REPO}/commits?sha=v2.0.0&per_page=100"
        for failed, read in ((None, 500), (2, 100)):
            with self.subTest(failed_page=failed):
                release = ReleasePost("run")
                fake = release.fake()
                fake.routes[f"repos/{REPO}/releases"] = [
                    {"tag_name": "v2.0.0", "published_at": "2026-12-01T09:00:00Z"}
                ]
                for page in range(1, 7):
                    shas = [f"c{page}-{n}" for n in range(100)]
                    if page == 1:
                        shas[0] = "sha13"
                    if page != failed:
                        fake.routes[f"{history}&page={page}"] = [
                            {"sha": sha, "commit": {"message": "fix: 🐛 x"}} for sha in shas
                        ]
                    for sha in shas[1:] if page == 1 else shas:
                        fake.routes[f"repos/{REPO}/commits/{sha}/pulls"] = []
                run(fake, "release", release.event())
                announcement = section(fake.made("updateDiscussion")[0]["body"], "📢 Announcement")
                self.assertIn(
                    "It is the first release. It holds at least 1 change: 1 security fix.",
                    announcement,
                )
                self.assertIn(
                    f"- At least {read} commits; this post counts the changes in the newest "
                    f"{read}\n",
                    announcement,
                )
                self.assertNotIn(f"{history}&page=6", fake.reads)
        # Without the first page, the post would hold no change, so the run stops instead.
        release = ReleasePost("run")
        fake = release.fake()
        del fake.routes[f"repos/{REPO}/releases"][1:]
        with self.assertRaises(subprocess.CalledProcessError):
            run(fake, "release", release.event())
        self.assertEqual(fake.mutations, [])

    @needs_yq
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
            "These reached `Development`, all by [solo](https://github.com/solo). Some may be in "
            "v1.4.0; the rest ship in a later release.",
            message,
        )
        self.assertIn("- Add a flag (#12), 20 November", message)
        self.assertNotIn(") by [solo]", message)
        links = section(fake.made("createDiscussion")[0]["body"], "🔗 Links")
        self.assertIn("is%3Amerged+base%3ADevelopment+merged%3A", links)

    @needs_yq
    def test_a_month_without_a_release_says_which_is_the_latest(self):
        summary = MonthlySummary("run")
        fake = summary.fake([pull(12, "feat: ✨ add a flag")])
        fake.routes[f"repos/{REPO}/releases"][0]["published_at"] = "2026-10-03T09:00:00Z"
        run(fake, "schedule", {}, POSTS="summary")
        message = section(fake.made("createDiscussion")[0]["body"], "💬 Message")
        self.assertIn(
            f"No release in November: the latest is [v1.4.0]({SERVER}/{REPO}/releases/tag/v1.4.0), "
            "published 3 October 2026.",
            message,
        )


class Wording(unittest.TestCase):
    def test_a_cut_list_says_how_many_more_there_are(self):
        self.assertEqual(posts.more(10, 13, "issue"), "\n\nAnd 3 more issues.")
        self.assertEqual(posts.more(5, 6, "file"), "\n\nAnd 1 more file.")
        self.assertEqual(posts.more(5, 5, "file"), "")


@needs_yq
class OutsideText(unittest.TestCase):
    """Anyone can title an issue or a pull request, and write its description: a post shows a title
    as words, and keeps the Markdown of text it copies, but neither can add a tag or a mention."""

    # HOSTILE as a post shows it in a title, after its first letter: every mark escaped, and a
    # zero-width space after the @, so the mention links and notifies nobody.
    SHOWN = "\\]\\(https\\://evil\\.example\\)\\|\\<img src=x\\>\\@\u200bsomeone\\`"

    def check(self, body):
        """BODY holds no link to HOSTILE's address, no tag and no mention from it."""
        self.assertNotIn("evil.example", body)
        self.assertNotIn("@someone", body)
        self.assertIsNone(re.search(r"(?<!\\)<img", body), body)

    def test_every_title_in_a_release_post_shows_as_words(self):
        release = ReleasePost("run")
        fake = release.fake()
        # A release with no notes, so the post lists every change too.
        fake.routes[f"repos/{REPO}/releases/9"]["body"] = ""
        fake.routes[f"repos/{REPO}/commits/sha12/pulls"] = [
            pull(12, f"feat(api)!: ✨ {HOSTILE}", ["semver: major"])
        ]
        fake.routes[f"repos/{REPO}/commits/sha13/pulls"] = [
            pull(13, f"feat(api): ✨ {HOSTILE}", ["type: deprecation"])
        ]
        run(fake, "release", release.event())
        body = fake.made("updateDiscussion")[0]["body"]
        self.check(body)
        announcement = section(body, "📢 Announcement")
        for shown in (
            f"**It breaks compatibility.** X{self.SHOWN} (#12) changes how it works",
            f"still works, and goes in the next major release: X{self.SHOWN} (#13).",
            f"#### 💥 Breaking changes\n\n**X{self.SHOWN}** ([#12]({SERVER}/{REPO}/pull/12))",
            f"#### ⚠️ Deprecations\n\n**X{self.SHOWN}** ([#13]({SERVER}/{REPO}/pull/13))",
            f"- X{self.SHOWN} ([#12]({SERVER}/{REPO}/pull/12))",
            f"- X{self.SHOWN} ([#13]({SERVER}/{REPO}/pull/13))",
        ):
            self.assertIn(shown, announcement)
        action = section(body, "✅ Action Needed")
        self.assertIn(f"- X{self.SHOWN} (#12) breaks compatibility: its description", action)
        self.assertIn(f"deprecates before the next major release: X{self.SHOWN}.", action)

    def test_text_a_release_post_copies_keeps_its_markdown_but_no_mention_or_tag(self):
        release = ReleasePost("run")
        fake = release.fake()
        body = (
            "## 📝 Summary\n\n"
            "Renames `token` for @someone, as &#64;someone asked, <img src=x> and `<kept>`.\n\n"
            "## 💥 Risk & Rollback\n\n"
            "- Every caller <b>breaks</b> until @someone renames `<input>`.\n\n"
            "## 🧾 Footers\n\n"
            "BREAKING CHANGE: ask @someone, not <img src=x>, about `token`.\n"
        )
        fake.routes[f"repos/{REPO}/commits/sha12/pulls"] = [
            pull(12, "feat(api)!: ✨ rename the token input", ["semver: major"], body)
        ]
        run(fake, "release", release.event())
        posted = fake.made("updateDiscussion")[0]["body"]
        self.assertIn(
            "Renames `token` for @\u200bsomeone, as @\u200bsomeone asked, &lt;img src=x> and "
            "`<kept>`.",
            section(posted, "📢 Announcement"),
        )
        self.assertIn(
            "From #12:\n\n- Every caller &lt;b>breaks&lt;/b> until @\u200bsomeone renames "
            "`<input>`.",
            section(posted, "👥 Who It Affects"),
        )
        self.assertIn(
            "- Ask @\u200bsomeone, not &lt;img src=x>, about `token`.",
            section(posted, "✅ Action Needed"),
        )
        self.check(posted)
        self.assertNotIn("<b>", posted)

    def test_no_address_or_tag_in_outside_text_comes_through(self):
        # GitHub takes the backslash after an address into it, so a < that one escapes is live.
        title = "stop it, see https://a<a href=https://evil%2Eexample>the report"
        body = (
            "## Summary\n\nSee https://a.example/x\\<details open> here.\n\n"
            "BREAKING CHANGE: see https://a.example/x\\<img src=x>.\n"
        )
        release = ReleasePost("run")
        _, posted = release.post(pull(12, f"fix(api): 🐛 {title}", body=body), notes="")
        summary = MonthlySummary("run")
        fake = rich(summary.fake([pull(12, f"fix(api): 🐛 {title}")]))
        run(fake, "schedule", {}, POSTS="summary")
        for post in (posted, fake.made("createDiscussion")[0]["body"]):
            self.assertIn("see https\\://a\\<a href=https\\://evil%2Eexample\\>the report", post)
            self.assertNotIn("https://evil", post)
        # Copied text keeps its web address, and the tag after it shows as text.
        self.assertIn("See https://a.example/x&lt;details open> here.", posted)
        self.assertIn("- See https://a.example/x&lt;img src=x>.", posted)

    def test_a_marker_in_a_description_stands_in_for_no_post(self):
        # Once the comment inside it is out, the broken one around it is whole.
        planted = "`<!-<!-- x -->- discussion-posts: release v2.1.0 -->`"
        for body in (
            f"## Summary\n\nIt keeps {planted} here.",
            f"## Risk & Rollback\n\n- Callers of {planted} fail.",
            f"BREAKING CHANGE: it drops {planted}.",
        ):
            with self.subTest(body=body):
                _, posted = ReleasePost("run").post(pull(12, "feat(api)!: ✨ x", body=body))
                self.assertEqual(
                    [m["key"] for m in posts.MARKER_RE.finditer(posted)], ["v2.0.0"], posted
                )

    def test_every_title_and_milestone_in_a_summary_shows_as_words(self):
        summary = MonthlySummary("run")
        fake = rich(summary.fake([pull(12, f"feat: ✨ {HOSTILE}")]))
        q = f"search/issues?q=repo:{REPO}"
        fake.routes.update(
            {
                f"{q}+updated:{summary.SPAN}&sort=comments&order=desc&per_page=3": {
                    "items": [issue(30, HOSTILE, comments=8)]
                },
                f"repos/{REPO}/pulls": [
                    dict(pull(50, f"feat: ✨ {HOSTILE}"), created_at="2026-11-28T10:00:00Z")
                ],
                f"repos/{REPO}/milestones": [
                    {
                        "title": HOSTILE,
                        "html_url": f"{SERVER}/{REPO}/milestone/1",
                        "open_issues": 1,
                        "closed_issues": 0,
                    }
                ],
                f"repos/{REPO}/issues?labels=help%20wanted&state=open&per_page=10": [
                    issue(3, HOSTILE)
                ],
            }
        )
        run(fake, "schedule", {}, POSTS="summary")
        body = fake.made("createDiscussion")[0]["body"]
        self.check(body)
        message = section(body, "💬 Message")
        for shown in (
            f"- X{self.SHOWN} (#12), ",
            f"- [#30: x{self.SHOWN}]({SERVER}/{REPO}/issues/30): 8 comments",
            f"- [#50: X{self.SHOWN}]({SERVER}/{REPO}/pull/50) by ",
            f"- [x{self.SHOWN}]({SERVER}/{REPO}/milestone/1): 0 of 1 issues closed",
            f"- [#3: x{self.SHOWN}]({SERVER}/{REPO}/issues/3)",
        ):
            self.assertIn(shown, message)


# An issue or a post's discussion, linked as the run's summary links it.
def linked(number, kind="discussions"):
    return f"[#{number}]({SERVER}/{REPO}/{kind}/{number})"


# HOSTILE as the summary shows it: inside a code span, or with every mark escaped.
AS_CODE = "`` x](https://evil.example)|<img src=x>@someone` ``"
AS_TEXT = "x\\]\\(https\\://evil\\.example\\)\\|\\<img src=x\\>\\@someone\\`"
OLD = "2026-10-01T00:00:00Z"
Q_A = f"[Q\\&A]({SERVER}/{REPO}/discussions/categories/q-a)"


@needs_yq
class RunSummary(unittest.TestCase):
    """The summary each run writes: what ran it, what it posted, filled in, replied to and closed,
    each linked, what it skipped and why, and why there was nothing to do."""

    def summary(self, fake, event_name, event, raises=None, now=NOW, **env):
        """The summary the run writes for EVENT, and what it printed. RAISES is the error the run
        is to stop on, if any."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "summary.md")
            job = posts.Run(fake, {"REPOSITORY": REPO, "SERVER_URL": SERVER, **env})
            job.now = now
            with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(path)}):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    if raises:
                        with self.assertRaises(raises):
                            job.main(event_name, event)
                    else:
                        job.main(event_name, event)
            return path.read_text("utf-8"), out.getvalue()

    def release(self, discussion_url=None, **extra):
        """A fake GitHub with a release, and the event of its publishing."""
        fake = ReleasePost("run").fake(discussion_url=discussion_url)
        event = {"action": "published", **ReleasePost("run").event(tag_name="v2.0.0", **extra)}
        return fake, "release", event

    def form(self, fake, fields, labels=()):
        """FAKE, serving a release form with these FIELDS and LABELS: JSON, which is YAML too."""
        data = {"labels": list(labels), "body": list(fields)}
        path = f"repos/{REPO}/contents/.github/DISCUSSION_TEMPLATE/announcements.yml"
        fake.files[path] = json.dumps(data)
        return fake

    def question(self, now, comments=()):
        """The fake and summary of a run on the question label added to issue 5, which reads as
        NOW when the run reads it again, with COMMENTS."""
        asked = issue(5, "Why?", ["question"], "x")
        fake = IssuePosts("run").fake(now, comments=comments)
        summary, _ = self.summary(fake, "issues", IssuePosts("run").labeled(asked, "question"))
        return fake, summary

    def test_a_post_started_is_linked_beside_the_event_that_ran_it(self):
        summary, _ = self.summary(*self.release())
        self.assertEqual(
            summary,
            "### ✅ Discussion posts: posted 1 post\n\n"
            "Ran for the release `v2.0.0`.\n\n"
            "- **Event:** `release`, action `published`\n"
            "- **Posts:** release, question, summary and close\n"
            f"- **Forms:** `announcements` from `{REPO}` on `Development`\n\n"
            "#### Changes (1)\n\n"
            f"- Posted the release post `v2.0.0`: {linked(101)}.\n",
        )

    def test_a_discussion_filled_in_or_replied_on_is_linked(self):
        summary, _ = self.summary(*self.release(f"{SERVER}/{REPO}/discussions/5"))
        self.assertTrue(summary.startswith("### ✅ Discussion posts: filled in 1 post\n"))
        self.assertIn(f"- Filled in the release post `v2.0.0`: {linked(5)}.", summary)
        fake, _, event = self.release(f"{SERVER}/{REPO}/discussions/5")
        fake.discussions[0].update(viewerCanUpdate=False, comments={"nodes": []})
        summary, _ = self.summary(fake, "release", event)
        self.assertTrue(summary.startswith("### ✅ Discussion posts: replied on 1 discussion\n"))
        self.assertIn(
            f"- Replied with the release post `v2.0.0` on {linked(5)}, which the workflow can't "
            "edit.",
            summary,
        )

    def test_the_forms_fact_says_where_each_form_was_read(self):
        # A form in the repository the script came from is read at the script's commit.
        sha = "5cea41f5" * 8
        owner = "tannergolden/.github"
        cases = [
            (REPO, {}, f"`announcements` from `{REPO}` on `Development`"),
            (
                REPO,
                {"SCRIPT_REPOSITORY": REPO, "SCRIPT_SHA": sha},
                f"`announcements` from `{REPO}` at the workflow's commit `5cea41f55cea`",
            ),
            (owner, {}, f"`announcements` from `{owner}` on its default branch"),
            (
                owner,
                {"SCRIPT_REPOSITORY": owner, "SCRIPT_SHA": sha},
                f"`announcements` from `{owner}` at the workflow's commit `5cea41f55cea`",
            ),
        ]
        for repository, env, fact in cases:
            with self.subTest(fact=fact):
                fake, _, event = self.release()
                fake.files = form_files(repository)
                summary, _ = self.summary(fake, "release", event, **env)
                self.assertTrue(summary.startswith("### ✅ Discussion posts: posted 1 post\n"))
                self.assertIn(f"- **Forms:** {fact}\n", summary)

    def test_a_run_with_nothing_to_do_says_why(self):
        replied = ReleasePost("run").fake()
        ours = {"body": "<!-- discussion-posts: release v2.0.0 -->", "author": BOT}
        replied.discussions[0].update(viewerCanUpdate=False, comments={"nodes": [ours]})
        unpublished = ReleasePost("run").fake(discussion_url=None)
        draft = dict(unpublished.routes[f"repos/{REPO}/releases/9"], draft=True)
        unpublished.routes[f"repos/{REPO}/releases/tags/v2.0.0"] = draft
        labeled = IssuePosts("run").labeled
        cases = [
            (
                *self.release(prerelease=True),
                {},
                "Ran for the release `v2.0.0`. It is a pre-release, which gets no announcement.",
            ),
            (
                *self.release(draft=True),
                {},
                "Ran for the release `v2.0.0`. It is a draft, which gets no announcement until it "
                "is published.",
            ),
            (
                replied,
                "release",
                ReleasePost("run").event(tag_name="v2.0.0"),
                {},
                f"The release post `v2.0.0` is a reply on {linked(5)} already.",
            ),
            (
                unpublished,
                "push",
                {"ref": "refs/tags/v2.0.0"},
                {},
                "Ran for the push of the tag `v2.0.0`. No published release was found for it, so "
                "its post waits for one.",
            ),
            (
                FakeGitHub(),
                "push",
                {"ref": "refs/tags/v2.0.0-rc.1"},
                {},
                "Ran for the push of the tag `v2.0.0-rc.1`. It is a pre-release, which gets no "
                "announcement.",
            ),
            (
                FakeGitHub(),
                "push",
                {"ref": "refs/tags/v2.0.0"},
                {"POSTS": "question"},
                "The posts input leaves out release posts.",
            ),
            (
                FakeGitHub(),
                "issues",
                labeled(issue(7, "x", ["type: bug"]), "type: bug"),
                {},
                f"Ran for {linked(7, 'issues')}, labeled `type: bug`. Only the question label, "
                "`question`, calls for a post, so there is nothing to post.",
            ),
            (
                FakeGitHub(),
                "issues",
                labeled(issue(8, "x", state="closed"), "question"),
                {},
                "The issue is closed, so the label calls for nothing.",
            ),
            (
                FakeGitHub(),
                "push",
                {"ref": "refs/heads/Development"},
                {},
                "This event calls for no post.\n\n"
                "- **Event:** `push`, ref `refs/heads/Development`",
            ),
        ]
        for fake, event_name, event, env, why in cases:
            with self.subTest(why=why):
                summary, _ = self.summary(fake, event_name, event, **env)
                self.assertTrue(
                    summary.startswith("### ➖ Discussion posts: nothing to post or close\n\n"),
                    summary,
                )
                self.assertIn(why, summary)
                self.assertNotIn("####", summary)

    def test_a_skipped_post_warns_rather_than_saying_there_was_nothing_to_do(self):
        no_category, _, event = self.release()
        no_category.categories = [c for c in CATEGORIES if c["slug"] != "announcements"]
        no_form, _, _ = self.release()
        no_form.files = {}
        cases = [
            (no_category, "the repository has no discussion category `announcements`."),
            (no_form, "there is no form for the `announcements` category."),
        ]
        for fake, why in cases:
            with self.subTest(why=why):
                summary, _ = self.summary(fake, "release", event)
                self.assertTrue(summary.startswith("### ⚠️ Discussion posts: skipped 1 post\n"))
                self.assertIn(f"#### Skipped (1)\n\n- The release post `v2.0.0`: {why}\n", summary)
                self.assertNotIn("nothing to post", summary.lower())

    def test_a_form_the_workflow_cannot_fill_skips_the_post_and_names_the_fields(self):
        fake, _, event = self.release()
        field = {"type": "input", "id": "x", "attributes": {"label": HOSTILE}}
        self.form(fake, [{**field, "validations": {"required": True}}])
        summary, out = self.summary(fake, "release", event)
        self.assertEqual(fake.mutations, [])
        self.assertTrue(summary.startswith("### ⚠️ Discussion posts: skipped 1 post\n"))
        self.assertIn(
            "- The release post `v2.0.0`: the `announcements` form requires fields the workflow "
            f"has nothing for: {AS_TEXT}.",
            summary,
        )
        self.assertIn("::warning title=Discussion posts::Skipped the release post v2.0.0", out)

    def test_a_label_the_post_went_without_and_an_option_it_fell_back_on_are_warnings(self):
        fake, _, event = self.release()
        dropdown = {"label": "Kind", "options": ["Something else"]}
        self.form(fake, [{"type": "dropdown", "id": "kind", "attributes": dropdown}], ["news"])
        summary, out = self.summary(fake, "release", event)
        self.assertTrue(
            summary.startswith("### ⚠️ Discussion posts: posted 1 post and 2 warnings\n"), summary
        )
        self.assertIn(f"- Posted the release post `v2.0.0`: {linked(101)}.", summary)
        self.assertIn(
            "#### Warnings (2)\n\n"
            "- The form's label `news` does not exist here, so the post went without it.\n"
            '- The field "Kind" of the `announcements` form has no option "A release", so the '
            'post chose "Something else".\n',
            summary,
        )
        # The log warns as each happens; the summary says each once.
        self.assertIn("::warning title=Discussion posts::No 'Kind' option matches", out)
        self.assertIn("::warning title=Discussion posts::The form's label 'news' does not", out)

    def test_a_warning_escapes_the_text_from_github_so_it_stays_one_line(self):
        fake, _, event = self.release()
        label = "100% sure\r\n::error::injected"
        field = {"type": "input", "id": "x", "attributes": {"label": label}}
        self.form(fake, [{**field, "validations": {"required": True}}])
        _, out = self.summary(fake, "release", event)
        self.assertIn(
            "::warning title=Discussion posts::Skipped the release post v2.0.0: the "
            "'announcements' form requires 100%25 sure%0D%0A::error::injected.\n",
            out,
        )
        self.assertFalse([line for line in out.splitlines() if line.startswith("::error")])

    def test_a_label_lookup_that_fails_stops_the_run_rather_than_leave_the_label_off(self):
        fake, _, event = self.release()
        dropdown = {"label": "Kind", "options": ["A release"]}
        self.form(fake, [{"type": "dropdown", "id": "kind", "attributes": dropdown}], ["news"])
        path = f"repos/{REPO}/labels/news"
        get = fake.get

        def get_or_fail(asked):
            if asked == path:
                stderr = "gh: Server Error (HTTP 502)"
                raise subprocess.CalledProcessError(1, ["gh", "api", asked], stderr=stderr)
            return get(asked)

        fake.get = get_or_fail
        summary, out = self.summary(fake, "release", event, raises=subprocess.CalledProcessError)
        self.assertNotIn("does not exist", out + summary)
        self.assertTrue(summary.startswith("### ❌ Discussion posts: could not finish\n"), summary)
        self.assertIn(
            f"The call `gh api GET {path}` failed: `gh: Server Error (HTTP 502)`.", summary
        )
        self.assertEqual(fake.made("addLabelsToLabelable"), [])

    def test_a_post_or_a_reply_lists_each_of_the_form_s_warnings_once(self):
        # The post is composed once, as what it will be, so a warning about its form comes once.
        dropdown = {"label": "Kind", "options": ["Something else"]}
        fields = [{"type": "dropdown", "id": "kind", "attributes": dropdown}]
        for url, done in (
            (None, "posted 1 post"),
            (f"{SERVER}/{REPO}/discussions/5", "replied on 1 discussion"),
        ):
            with self.subTest(done=done):
                fake, _, event = self.release(url)
                fake.discussions[0].update(viewerCanUpdate=False, comments={"nodes": []})
                summary, _ = self.summary(self.form(fake, fields), "release", event)
                self.assertTrue(
                    summary.startswith(f"### ⚠️ Discussion posts: {done} and 1 warning\n"), summary
                )
                self.assertIn(
                    "#### Warnings (1)\n\n"
                    '- The field "Kind" of the `announcements` form has no option "A release", so '
                    'the post chose "Something else".\n',
                    summary,
                )

    def test_a_question_pointed_to_discussions_links_the_issue_and_the_category(self):
        _, summary = self.question(issue(5, "Why?", ["question"], "x"))
        self.assertTrue(
            summary.startswith(
                "### ✅ Discussion posts: pointed 1 question to discussions\n\n"
                f"Ran for {linked(5, 'issues')}, labeled `question`.\n\n"
                "- **Event:** `issues`, action `labeled`\n"
            )
        )
        self.assertIn(
            f"- Pointed {linked(5, 'issues')} to {Q_A} in a comment, and closed it as not planned.",
            summary,
        )

    def test_a_question_with_no_category_to_point_to_is_skipped_and_stays_open(self):
        fake = FakeGitHub(files={})
        fake.categories = [c for c in CATEGORIES if c["slug"] != "q-a"]
        item = issue(6, "Q", ["question"], "Body")
        summary, _ = self.summary(fake, "issues", IssuePosts("run").labeled(item, "question"))
        self.assertEqual(fake.writes, [])
        self.assertTrue(summary.startswith("### ⚠️ Discussion posts: skipped 1 post\n"))
        self.assertIn(
            f"- Pointing {linked(6, 'issues')} to discussions: the repository has no discussion "
            "category `q-a`, so the issue stays open.",
            summary,
        )

    def test_a_question_closed_or_relabeled_since_the_event_is_left_alone_and_says_so(self):
        asked = issue(5, "Why?", ["question"], "x")
        for now in (dict(asked, state="closed"), issue(5, "Why?", ["type: bug"], "x")):
            with self.subTest(state=now["state"], labels=sorted(posts.labels_of(now))):
                fake, summary = self.question(now)
                self.assertEqual(fake.writes, [])
                self.assertEqual(
                    summary,
                    "### ➖ Discussion posts: nothing to post or close\n\n"
                    f"Ran for {linked(5, 'issues')}, labeled `question`. {linked(5, 'issues')} is "
                    "no longer an open issue labeled `question`, so it is left alone.\n\n"
                    "- **Event:** `issues`, action `labeled`\n"
                    "- **Posts:** release, question, summary and close\n",
                )

    def test_a_question_an_earlier_run_pointed_there_closes_without_a_second_comment(self):
        ours = {
            "body": "Ask in Q&A.\n\n<!-- discussion-posts: question 5 -->",
            "user": {"login": VIEWER, "type": "Bot"},
        }
        fake, summary = self.question(issue(5, "Why?", ["question"], "x"), [ours])
        self.assertEqual([method for method, _, _ in fake.writes], ["PATCH"])
        self.assertTrue(
            summary.startswith("### ✅ Discussion posts: pointed 1 question to discussions\n")
        )
        self.assertIn(
            f"#### Changes (1)\n\n- Closed {linked(5, 'issues')} as not planned: a comment from "
            f"an earlier run points it to {Q_A} already.\n",
            summary,
        )

    def test_a_marker_someone_else_copied_stands_in_for_nothing(self):
        # Anyone can copy a marker into what they write: the run posts, replies, comments and
        # sweeps as if it were not there, and its summary says what it did.
        someone = {"login": "someone"}
        marker = "<!-- discussion-posts: {} -->"
        release, _, event = self.release()
        release.discussions.append(
            {
                "id": "D_7",
                "number": 7,
                "url": "u7",
                "body": marker.format("release v2.0.0"),
                "category": "C_ann",
                "author": someone,
            }
        )
        reply, _, _ = self.release(f"{SERVER}/{REPO}/discussions/5")
        copied = {"body": marker.format("release v2.0.0"), "author": someone}
        reply.discussions[0].update(viewerCanUpdate=False, comments={"nodes": [copied]})
        asked = issue(5, "Why?", ["question"], "x")
        question = IssuePosts("run").fake(
            asked, comments=[{"body": marker.format("question 5"), "user": {"login": "asker"}}]
        )
        month = MonthlySummary("run").fake([pull(12, "feat: ✨ x")])
        month.discussions = [
            {
                "id": "D_1",
                "number": 1,
                "url": "u1",
                "body": marker.format("summary 2026-11"),
                "category": "C_gen",
                "author": someone,
            },
            {
                "id": "D_2",
                "number": 2,
                "url": "u2",
                "body": marker.format("summary 2026-10"),
                "author": someone,
            },
        ]
        sweep = FakeGitHub(
            discussions=[Sweep("run").node(3, "release", "v1.0.0", OLD, author=someone)]
        )
        cases = [
            (release, "release", event, {}, f"Posted the release post `v2.0.0`: {linked(101)}."),
            (
                reply,
                "release",
                event,
                {},
                f"Replied with the release post `v2.0.0` on {linked(5)}, which the workflow "
                "can't edit.",
            ),
            (
                question,
                "issues",
                IssuePosts("run").labeled(asked, "question"),
                {},
                f"Pointed {linked(5, 'issues')} to {Q_A} in a comment, and closed it as not "
                "planned.",
            ),
            (
                month,
                "schedule",
                {},
                {"POSTS": "summary"},
                f"Posted the summary post `2026-11`: {linked(101)}.",
            ),
        ]
        for fake, event_name, event_of, env, change in cases:
            with self.subTest(change=change):
                summary, _ = self.summary(fake, event_name, event_of, **env)
                self.assertIn(f"#### Changes (1)\n\n- {change}\n", summary)
                self.assertNotIn("already", summary)
        summary, _ = self.summary(sweep, "schedule", {}, now=SWEEP_DAY, POSTS="close")
        self.assertEqual(sweep.mutations, [])
        self.assertIn("No release post or summary is open, so there is nothing to close.", summary)

    def test_a_new_summary_and_the_one_it_takes_over_from_are_linked(self):
        fake = MonthlySummary("run").fake([pull(12, "feat: ✨ x")])
        fake.discussions = [
            {
                "id": "D_1",
                "number": 1,
                "url": "u1",
                "body": "<!-- discussion-posts: summary 2026-10 -->",
                "author": BOT,
            }
        ]
        summary, _ = self.summary(fake, "schedule", {}, POSTS="summary")
        self.assertTrue(
            summary.startswith(
                "### ✅ Discussion posts: posted 1 post and closed 1 post\n\n"
                "Ran on the daily schedule. The posts input leaves out closing the posts that "
                "are done.\n\n"
                "- **Event:** `schedule`\n"
                "- **Posts:** summary\n"
                f"- **Forms:** `general` from `{REPO}` on `Development`\n\n"
            ),
            summary,
        )
        self.assertIn(
            "#### Changes (2)\n\n"
            f"- Posted the summary post `2026-11`: {linked(101)}.\n"
            f"- Closed {linked(1)} as outdated: the summary post `2026-10`, which the November "
            f"2026 summary, {linked(101)}, takes over from.\n",
            summary,
        )

    def test_a_summary_posted_already_and_the_one_it_takes_over_from_are_linked(self):
        # A later run finds the month's summary, and closes the one before it that the run which
        # posted it left open.
        fake = MonthlySummary("run").fake([pull(12, "feat: ✨ x")])
        fake.discussions = [
            {
                "id": f"D_{number}",
                "number": number,
                "url": f"{SERVER}/{REPO}/discussions/{number}",
                "body": f"<!-- discussion-posts: summary {key} -->",
                "category": "C_gen",
                "author": BOT,
            }
            for number, key in ((1, "2026-10"), (2, "2026-11"))
        ]
        summary, _ = self.summary(fake, "schedule", {}, now=NOW.replace(day=3), POSTS="summary")
        self.assertEqual(
            summary,
            "### ✅ Discussion posts: closed 1 post\n\n"
            f"Ran on the daily schedule. The November 2026 summary is posted already: {linked(2)}. "
            "The posts input leaves out closing the posts that are done.\n\n"
            "- **Event:** `schedule`\n"
            "- **Posts:** summary\n\n"
            "#### Changes (1)\n\n"
            f"- Closed {linked(1)} as outdated: the summary post `2026-10`, which the November "
            f"2026 summary, {linked(2)}, takes over from.\n",
        )

    def test_a_month_with_no_summary_says_why(self):
        month = MonthlySummary("run")
        empty = month.fake()
        empty.routes[f"repos/{REPO}/releases"] = []
        quiet = month.quiet([month.owned(12, "docs: 📚 reword", ["type: documentation"])])
        posted = month.fake([pull(12, "feat: ✨ x")])
        posted.discussions = [
            {
                "id": "D_2",
                "number": 2,
                "url": "u2",
                "body": "<!-- discussion-posts: summary 2026-11 -->",
                "category": "C_gen",
                "author": BOT,
            }
        ]
        # The form is read before the month is, so a run that reads the month says where the
        # form came from too.
        forms = f"- **Forms:** `general` from `{REPO}` on `Development`\n"
        cases = [
            (empty, NOW, "Nothing happened in November 2026, so there is no summary.", forms),
            (
                quiet,
                NOW,
                "November 2026 had 1 change merged (Docs 1), 0 issues opened and 0 closed, with "
                "no release, no change readers would notice and nobody else taking part, so "
                "there is no summary.",
                forms,
            ),
            (posted, NOW, f"The November 2026 summary is posted already: {linked(2)}.", ""),
            (
                month.fake([pull(12, "feat: ✨ x")]),
                NOW.replace(day=8),
                "No monthly summary is due: one posts only in the first 7 days of a month.",
                "",
            ),
        ]
        for fake, now, why, read in cases:
            with self.subTest(why=why):
                summary, _ = self.summary(fake, "workflow_dispatch", {}, now=now, POSTS="summary")
                self.assertEqual(
                    summary,
                    "### ➖ Discussion posts: nothing to post or close\n\n"
                    f"Ran by hand, to do what the daily schedule does. {why} The posts input "
                    "leaves out closing the posts that are done.\n\n"
                    "- **Event:** `workflow_dispatch`\n"
                    f"- **Posts:** summary\n{read}",
                )

    def test_a_summary_with_nowhere_to_go_is_skipped_before_the_month_is_read(self):
        for gone, why in (
            ("category", "the repository has no discussion category `general`"),
            ("form", "there is no form for the `general` category"),
        ):
            with self.subTest(missing=gone):
                fake = MonthlySummary("run").fake([pull(12, "feat: ✨ x")])
                if gone == "category":
                    fake.categories = [c for c in CATEGORIES if c["slug"] != "general"]
                else:
                    fake.files = {}
                summary, _ = self.summary(fake, "schedule", {}, POSTS="summary")
                self.assertEqual(
                    summary,
                    "### ⚠️ Discussion posts: skipped 1 post\n\n"
                    "Ran on the daily schedule. The posts input leaves out closing the posts that "
                    "are done.\n\n"
                    "- **Event:** `schedule`\n"
                    "- **Posts:** summary\n\n"
                    "#### Skipped (1)\n\n"
                    f"- The summary post `2026-11`: {why}.\n",
                )

    def test_the_sweep_says_what_it_closed_and_after_how_long(self):
        node = Sweep("run").node
        fake = FakeGitHub(
            discussions=[
                node(1, "release", "v1.0.0", OLD),
                node(3, "summary", "2026-10", "2026-11-08T12:00:00Z"),
            ]
        )
        summary, _ = self.summary(
            fake, "schedule", {}, now=SWEEP_DAY, POSTS="close", CLOSE_AFTER_DAYS="30"
        )
        self.assertTrue(summary.startswith("### ✅ Discussion posts: closed 2 posts\n"))
        self.assertIn("- **Close after:** 30 days with no new comment or reply\n", summary)
        self.assertIn(
            f"- Closed {linked(1)} as outdated: the release post `v1.0.0`, with no new comment "
            "or reply for 68 days.\n"
            f"- Closed {linked(3)} as outdated: the summary post `2026-10`, with no new comment "
            "or reply for 30 days.\n",
            summary,
        )

    def test_a_reply_keeps_a_post_open_and_the_summary_counts_from_it(self):
        # GitHub lists a reply under the comment it answers: the sweep counts it as activity, so
        # the summary counts a post's quiet days from its newest comment or reply.
        node = Sweep("run").node
        fake = FakeGitHub(
            discussions=[
                node(1, "release", "v1.0.0", OLD, [(OLD, ["2026-11-25T12:00:00Z"])]),
                node(2, "release", "v1.1.0", OLD, [(OLD, ["2026-10-20T00:00:00Z"])]),
            ]
        )
        summary, _ = self.summary(fake, "schedule", {}, now=SWEEP_DAY, POSTS="close")
        self.assertTrue(summary.startswith("### ✅ Discussion posts: closed 1 post\n"))
        self.assertIn(
            "#### Changes (1)\n\n"
            f"- Closed {linked(2)} as outdated: the release post `v1.1.0`, with no new comment "
            "or reply for 49 days.\n",
            summary,
        )
        fake = FakeGitHub(
            discussions=[node(1, "release", "v1.0.0", OLD, [(OLD, ["2026-11-25T12:00:00Z"])])]
        )
        summary, _ = self.summary(fake, "schedule", {}, now=SWEEP_DAY, POSTS="close")
        self.assertIn(
            "The one open release post or summary has not gone 30 days without a new comment or "
            "reply, so it stays open.",
            summary,
        )

    def test_a_sweep_that_closes_nothing_says_why(self):
        node = Sweep("run").node
        recent = "2026-11-25T12:00:00Z"
        cases = [
            ([], "No release post or summary is open, so there is nothing to close."),
            (
                [node(3, "summary", "2026-10", recent)],
                "The one open release post or summary has not gone 30 days without a new comment "
                "or reply, so it stays open.",
            ),
            (
                [node(3, "summary", "2026-10", recent), node(4, "release", "v1", recent)],
                "None of the 2 open release posts and summaries has gone 30 days without a new "
                "comment or reply, so none closed.",
            ),
        ]
        for found, why in cases:
            with self.subTest(why=why):
                fake = FakeGitHub(discussions=found)
                summary, _ = self.summary(fake, "schedule", {}, now=SWEEP_DAY, POSTS="close")
                self.assertTrue(
                    summary.startswith("### ➖ Discussion posts: nothing to post or close\n")
                )
                self.assertIn(
                    "No monthly summary is due: one posts only in the first 7 days of a month. "
                    f"{why}",
                    summary,
                )

    def test_a_long_list_stops_at_50_and_the_log_has_every_one(self):
        node = Sweep("run").node
        fake = FakeGitHub(discussions=[node(n, "release", f"v1.{n}", OLD) for n in range(1, 56)])
        summary, out = self.summary(fake, "schedule", {}, now=SWEEP_DAY, POSTS="close")
        self.assertTrue(summary.startswith("### ✅ Discussion posts: closed 55 posts\n"))
        self.assertIn("#### Changes (55)\n", summary)
        self.assertEqual(summary.count("\n- Closed "), 50)
        self.assertIn("as outdated: the release post `v1.50`", summary)
        self.assertNotIn("`v1.51`", summary)
        self.assertTrue(summary.endswith("\n\n…and 5 more, listed in the log.\n"))
        for number in (1, 51, 55):
            self.assertIn(f"Closed {SERVER}/{REPO}/discussions/{number} as outdated", out)

    def test_a_failed_call_says_which_and_what_the_run_finished_first(self):
        node = Sweep("run").node
        fake = FakeGitHub(
            discussions=[node(1, "release", "v1", OLD), node(2, "release", "v2", OLD)]
        )
        answer = fake.graphql

        def graphql(query, **variables):
            # The second close fails, after its note.
            if "closeDiscussion" in query and fake.made("closeDiscussion"):
                cmd = ["gh", "api", "graphql", "--input", "-"]
                raise subprocess.CalledProcessError(1, cmd, stderr="gh: Bad Gateway (HTTP 502)")
            return answer(query, **variables)

        fake.graphql = graphql
        summary, _ = self.summary(
            fake, "schedule", {}, raises=subprocess.CalledProcessError, now=SWEEP_DAY, POSTS="close"
        )
        self.assertEqual(
            summary,
            "### ❌ Discussion posts: could not finish\n\n"
            "Ran on the daily schedule. No monthly summary is due: one posts only in the first 7 "
            "days of a month. The call `gh api POST graphql` failed: `gh: Bad Gateway (HTTP "
            "502)`. It finished the changes below before it stopped.\n\n"
            "- **Event:** `schedule`\n"
            "- **Posts:** summary and close\n"
            "- **Close after:** 30 days with no new comment or reply\n\n"
            "#### Changes (2)\n\n"
            f"- Closed {linked(1)} as outdated: the release post `v1`, with no new comment or "
            "reply for 68 days.\n"
            f"- Commented on {linked(2)} that it closes as outdated, but it is still open: the "
            "release post `v2`, with no new comment or reply for 68 days.\n",
        )

    def test_a_close_that_fails_after_its_note_says_the_post_is_still_open(self):
        # The note is up, and counts as activity, so the sweep leaves the post open for another
        # wait: the summary says the note is up and the post still open.
        fake = FakeGitHub(discussions=[Sweep("run").node(1, "release", "v1", OLD)])
        answer = fake.graphql

        def graphql(query, **variables):
            if "closeDiscussion" in query:
                cmd = ["gh", "api", "graphql", "--input", "-"]
                raise subprocess.CalledProcessError(1, cmd, stderr="gh: Bad Gateway (HTTP 502)")
            return answer(query, **variables)

        fake.graphql = graphql
        summary, _ = self.summary(
            fake, "schedule", {}, raises=subprocess.CalledProcessError, now=SWEEP_DAY, POSTS="close"
        )
        self.assertEqual(fake.made("addDiscussionComment")[0]["id"], "D_1")
        self.assertEqual(
            summary,
            "### ❌ Discussion posts: could not finish\n\n"
            "Ran on the daily schedule. No monthly summary is due: one posts only in the first 7 "
            "days of a month. The call `gh api POST graphql` failed: `gh: Bad Gateway (HTTP "
            "502)`. It finished the changes below before it stopped.\n\n"
            "- **Event:** `schedule`\n"
            "- **Posts:** summary and close\n"
            "- **Close after:** 30 days with no new comment or reply\n\n"
            "#### Changes (1)\n\n"
            f"- Commented on {linked(1)} that it closes as outdated, but it is still open: the "
            "release post `v1`, with no new comment or reply for 68 days.\n",
        )

    def test_a_question_whose_close_fails_says_the_comment_is_up_and_the_issue_open(self):
        asked = issue(5, "Why?", ["question"], "x")
        fake = IssuePosts("run").fake(asked)
        write = fake.write

        def failing(method, path, fields):
            if method == "PATCH":
                cmd = ["gh", "api", "-X", "PATCH", path, "--input", "-"]
                raise subprocess.CalledProcessError(1, cmd, stderr="gh: Bad Gateway (HTTP 502)")
            return write(method, path, fields)

        fake.write = failing
        event = IssuePosts("run").labeled(asked, "question")
        summary, _ = self.summary(fake, "issues", event, raises=subprocess.CalledProcessError)
        self.assertEqual([method for method, _, _ in fake.writes], ["POST"])
        self.assertEqual(
            summary,
            "### ❌ Discussion posts: could not finish\n\n"
            f"Ran for {linked(5, 'issues')}, labeled `question`. The call "
            f"`gh api PATCH repos/{REPO}/issues/5` failed: `gh: Bad Gateway (HTTP 502)`. It "
            "finished the changes below before it stopped.\n\n"
            "- **Event:** `issues`, action `labeled`\n"
            "- **Posts:** release, question, summary and close\n\n"
            "#### Changes (1)\n\n"
            f"- Commented on {linked(5, 'issues')} to point it to {Q_A}, but it is still open.\n",
        )

    def test_a_release_s_own_discussion_someone_else_wrote_closes_as_its_post(self):
        # The release links the discussion its publisher wrote, which the release post fills in,
        # so the sweep closes it as the release post. Another with the same marker stays open.
        node = Sweep("run").node
        url = f"{SERVER}/{REPO}/discussions/5"
        fake = FakeGitHub(
            routes={
                f"repos/{REPO}/releases/tags/v1.0.0": {"tag_name": "v1.0.0", "discussion_url": url}
            },
            discussions=[
                node(5, "release", "v1.0.0", OLD, author={"login": "publisher"}),
                node(7, "release", "v1.0.0", OLD, author={"login": "someone"}),
            ],
        )
        summary, _ = self.summary(fake, "schedule", {}, now=SWEEP_DAY, POSTS="close")
        self.assertEqual(
            summary,
            "### ✅ Discussion posts: closed 1 post\n\n"
            "Ran on the daily schedule. No monthly summary is due: one posts only in the first 7 "
            "days of a month.\n\n"
            "- **Event:** `schedule`\n"
            "- **Posts:** summary and close\n"
            "- **Close after:** 30 days with no new comment or reply\n\n"
            "#### Changes (1)\n\n"
            f"- Closed {linked(5)} as outdated: the release post `v1.0.0`, with no new comment or "
            "reply for 68 days.\n",
        )

    def test_a_release_read_error_fails_the_run_and_says_which_read(self):
        # Only a 404 means the tag has no release yet: any other error stops the run.
        path = r"^repos/tannergolden/x/releases/tags/v2\.0\.0$"
        error = f"gh: Server Error (HTTP 502) {HOSTILE}\n"
        done = run_step(
            "push",
            {"ref": "refs/tags/v2.0.0"},
            [fake_gh.route(path, status=1, stderr=error)],
            POSTS="release",
        )
        self.assertEqual(done.code, 1, done.log)
        self.assertEqual(
            done.summary,
            "### ❌ Discussion posts: could not finish\n\n"
            "Ran for the push of the tag `v2.0.0`. The call "
            "`gh api GET repos/tannergolden/x/releases/tags/v2.0.0` failed: "
            "`` gh: Server Error (HTTP 502) x](https://evil.example)|<img src=x>@someone` ``. "
            "It stopped before it finished any change.\n\n"
            "- **Event:** `push`, ref `refs/tags/v2.0.0`\n"
            "- **Posts:** release and summary\n",
        )
        done = run_step("push", {"ref": "refs/tags/v2.0.0"}, [], POSTS="release")
        self.assertEqual(done.code, 0, done.log)
        self.assertEqual(
            done.summary,
            "### ➖ Discussion posts: nothing to post or close\n\n"
            "Ran for the push of the tag `v2.0.0`. No published release was found for it, so its "
            "post waits for one.\n\n"
            "- **Event:** `push`, ref `refs/tags/v2.0.0`\n"
            "- **Posts:** release and summary\n",
        )

    def test_a_graphql_error_or_a_bug_says_what_stopped_the_run(self):
        fake, _, event = self.release()

        def graphql(query, **variables):
            raise RuntimeError(f"Could not resolve to a Repository {HOSTILE}")

        fake.graphql = graphql
        summary, _ = self.summary(fake, "release", event, raises=RuntimeError)
        self.assertTrue(summary.startswith("### ❌ Discussion posts: could not finish\n\n"))
        self.assertIn(
            "A GraphQL call failed: `` Could not resolve to a Repository x](https://evil.example)|"
            "<img src=x>@someone` ``. It stopped before it finished any change.",
            summary,
        )
        fake, _, event = self.release()
        del fake.routes[f"repos/{REPO}/releases/9"]["tag_name"]
        summary, _ = self.summary(fake, "release", event, raises=KeyError)
        self.assertIn(
            "It stopped on `KeyError`: `'tag_name'`. The log has the traceback. It stopped before "
            "it finished any change.",
            summary,
        )

    def test_a_failed_command_is_named_by_its_method_and_path(self):
        cases = {
            (
                "gh",
                "api",
                "--paginate",
                "--slurp",
                "repos/o/r/releases",
            ): "gh api GET repos/o/r/releases",
            (
                "gh",
                "api",
                "-H",
                "Accept: x",
                "repos/o/r/contents/f",
            ): "gh api GET repos/o/r/contents/f",
            (
                "gh",
                "api",
                "-X",
                "PATCH",
                "repos/o/r/issues/5",
                "--input",
                "-",
            ): "gh api PATCH repos/o/r/issues/5",
            ("gh", "api", "graphql", "--input", "-"): "gh api POST graphql",
            ("yq", "--output-format=json", ".", "/tmp/form.yml"): "yq --output-format=json .",
        }
        for cmd, shown in cases.items():
            with self.subTest(shown=shown):
                error = subprocess.CalledProcessError(1, list(cmd), stderr="x")
                self.assertEqual(posts.call_of(error), shown)

    def test_outside_text_comes_out_as_code_or_escaped(self):
        asked = IssuePosts("run").fake(issue(5, "Why?", ["question"]))
        asked.categories = [{**c, "name": HOSTILE} if c["slug"] == "q-a" else c for c in CATEGORIES]
        labeled = IssuePosts("run").labeled
        cases = [
            (
                ReleasePost("run").fake(),
                "release",
                {"release": {"tag_name": HOSTILE, "prerelease": True}},
                {},
            ),
            (
                IssuePosts("run").fake(issue(7, "x", [HOSTILE])),
                "issues",
                labeled(issue(7, "x", [HOSTILE]), HOSTILE),
                {"QUESTION_LABEL": HOSTILE},
            ),
            (
                IssuePosts("run").fake(issue(7, "x")),
                "issues",
                labeled(issue(7, "x", [HOSTILE]), HOSTILE),
                {"QUESTION_LABEL": HOSTILE},
            ),
            (FakeGitHub(), "push", {"ref": f"refs/tags/{HOSTILE}"}, {"POSTS": "close"}),
            (FakeGitHub(), HOSTILE, {"action": HOSTILE}, {}),
            (asked, "issues", labeled(issue(5, "Why?", ["question"]), "question"), {}),
        ]
        for fake, event_name, event, env in cases:
            with self.subTest(event=event_name, env=env):
                summary, _ = self.summary(fake, event_name, event, **env)
                self.assertTrue(AS_CODE in summary or AS_TEXT in summary, summary)
                # Outside a code span it is only ever escaped, so it renders no link, tag or
                # mention.
                rest = re.sub(r"(?<![`\\])(`+)(?!`).+?(?<!`)\1(?!`)", "", summary)
                self.assertNotIn("evil.example", rest)
                self.assertIsNone(re.search(r"(?<!\\)(<img|@someone)", rest), rest)


@needs_yq
class RunStart(unittest.TestCase):
    """The steps before the script, and the script's own start, as the runner runs them: when one
    stops the run, it writes the job's one summary heading."""

    JOB = ("discussion-posts.yml", "discussion-posts")
    SAY_WHY = "Say why the script did not run"

    def test_the_script_s_summary_stands_in_when_a_step_before_it_fails(self):
        out = subprocess.run(
            ["yq", "--output-format=json", ".", str(fake_gh.WORKFLOWS / self.JOB[0])],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        steps = json.loads(out)["jobs"][self.JOB[1]]["steps"]
        self.assertEqual([s.get("id") for s in steps[:2]], ["source", "checkout"])
        self.assertEqual(steps[-1]["name"], self.SAY_WHY)
        self.assertEqual(
            steps[-1]["if"],
            "${{ !cancelled() && (steps.source.outcome == 'failure' || "
            "steps.checkout.outcome == 'failure') }}",
        )

    def say_why(self, **env):
        script, _ = fake_gh.step(*self.JOB, self.SAY_WHY)
        return fake_gh.run(script, env)

    def test_a_failed_search_for_the_script_s_commit_says_the_script_did_not_run(self):
        result = self.say_why(FOUND="failure", SOURCE="", SHA="")
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ❌ Discussion posts: could not finish\n\n"
            "Finding the commit this workflow runs from failed, so the script did not run, and "
            "nothing was posted or closed. That step's log says why.\n",
        )

    def test_a_failed_checkout_says_the_script_did_not_run(self):
        result = self.say_why(FOUND="success", SOURCE="tannergolden/standards", SHA="0abc" * 10)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ❌ Discussion posts: could not finish\n\n"
            "Checking out the script from `tannergolden/standards` at `0abc0abc0abc` failed, so "
            "nothing was posted or closed. The checkout step's log says why.\n",
        )

    def script(self, routes=(), **env):
        """The script run as the workflow runs it, on a scheduled run's event."""
        with tempfile.TemporaryDirectory() as folder:
            event = Path(folder, "event.json")
            event.write_text("{}", encoding="utf-8")
            values = {
                "GITHUB_EVENT_PATH": event,
                "GITHUB_EVENT_NAME": "schedule",
                "REPOSITORY": REPO,
                **env,
            }
            return fake_gh.run(f'"{sys.executable}" -I "{SCRIPT}"', values, routes)

    def test_unknown_posts_stop_the_run_before_it_starts_and_say_why(self):
        result = self.script(POSTS=f"close,{HOSTILE}")
        self.assertEqual(result.code, 1)
        self.assertEqual(result.calls, [])
        self.assertEqual(
            result.summary,
            "### ❌ Discussion posts: could not finish\n\n"
            "It could not start: ``Unknown posts: x](https://evil.example)|<img src=x>@someone`. "
            "Known: release, question, summary, close.``. Nothing was posted or closed.\n",
        )

    def test_a_failed_call_is_named_in_the_log_and_the_summary(self):
        found = fake_gh.route(
            r"^graphql$", method="POST", status=1, stderr="gh: Bad credentials (HTTP 401)"
        )
        result = self.script([found], POSTS="close")
        self.assertEqual(result.code, 1)
        self.assertIn(
            "::error title=Discussion posts::gh api POST graphql failed: gh: Bad credentials "
            "(HTTP 401)",
            result.log,
        )
        self.assertIn(
            "The call `gh api POST graphql` failed: `gh: Bad credentials (HTTP 401)`. It stopped "
            "before it finished any change.",
            result.summary,
        )

    def test_a_graphql_error_is_annotated_in_the_log_and_named_in_the_summary(self):
        said = {"errors": [{"message": "Something went wrong\n::warning::injected 100%"}]}
        result = self.script([fake_gh.route(r"^graphql$", said, method="POST")], POSTS="close")
        self.assertEqual(result.code, 1)
        self.assertIn(
            "::error title=Discussion posts::A GraphQL call failed: Something went wrong%0A"
            "::warning::injected 100%25\n",
            result.log,
        )
        self.assertNotIn("Traceback", result.log)
        self.assertIn(
            "A GraphQL call failed: `Something went wrong ::warning::injected 100%`. It stopped "
            "before it finished any change.",
            result.summary,
        )

    def test_an_unexpected_error_is_annotated_and_keeps_its_traceback(self):
        result = self.script(
            [fake_gh.route(r"^graphql$", "not JSON", method="POST")], POSTS="close"
        )
        self.assertEqual(result.code, 1)
        self.assertIn("::error title=Discussion posts::It stopped on JSONDecodeError: ", result.log)
        self.assertIn("Traceback", result.log)
        self.assertIn(
            "It stopped on `JSONDecodeError`: `Expecting value: line 1 column 1 (char 0)`. The log "
            "has the traceback.",
            result.summary,
        )


@needs_yq
class StepRuns(unittest.TestCase):
    """The workflow's step, run as the runner runs it, with a fake gh answering its calls."""

    def ago(self, days):
        moment = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
        return moment.isoformat().replace("+00:00", "Z")

    def post(self, number, comments, author=BOT):
        """An open release post AUTHOR made 90 days ago, with COMMENTS."""
        return {
            "id": f"D_{number}",
            "number": number,
            "url": f"{SERVER}/{REPO}/discussions/{number}",
            "body": f"x\n\n<!-- discussion-posts: release v1.{number}.0 -->",
            "createdAt": self.ago(90),
            "isAnswered": False,
            "answerChosenAt": None,
            "author": author,
            "comments": {"nodes": comments},
        }

    def sweep(self, *nodes):
        """Run the daily sweep on the open posts NODES. In a month's first week the run also
        makes the summary, which the repository's lack of categories skips with a warning."""
        found = {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": list(nodes)}
        repository = {"id": "R_1", "discussionCategories": {"nodes": []}, "discussions": found}
        answer = {"data": {"viewer": {"login": VIEWER}, "repository": repository}}
        return run_step("schedule", {}, [fake_gh.route(r"^graphql$", answer, method="POST")])

    def test_the_sweep_counts_a_reply_as_activity(self):
        # A reply two days old, under a comment from 60 days ago, keeps its post open.
        replied = [{"createdAt": self.ago(60), "replies": {"nodes": [{"createdAt": self.ago(2)}]}}]
        quiet = [{"createdAt": self.ago(60), "replies": {"nodes": []}}]
        done = self.sweep(self.post(1, replied), self.post(2, quiet))
        self.assertEqual(done.code, 0, done.log)
        self.assertIn(f"Closed {SERVER}/{REPO}/discussions/2 as outdated", done.log)
        self.assertNotIn("discussions/1 as", done.log)

    def test_the_sweep_closes_only_posts_the_workflow_wrote(self):
        quiet = [{"createdAt": self.ago(60), "replies": {"nodes": []}}]
        done = self.sweep(
            self.post(1, quiet, author={"login": "someone"}),
            self.post(2, quiet, author=None),
            self.post(3, quiet),
        )
        self.assertEqual(done.code, 0, done.log)
        self.assertIn(f"Closed {SERVER}/{REPO}/discussions/3 as outdated", done.log)
        self.assertNotIn("discussions/1 as", done.log)
        self.assertNotIn("discussions/2 as", done.log)

    def question(self, now, comments):
        """Run the step on the question label added to issue 5, which reads as NOW when the run
        reads it again, with COMMENTS."""
        asked = issue(5, "Why?", ["question"], "x")
        categories = {"nodes": [{"id": "C_qa", "slug": "q-a", "name": "Q&A"}]}
        answer = {
            "data": {
                "viewer": {"login": VIEWER},
                "repository": {"id": "R_1", "discussionCategories": categories},
            }
        }
        routes = [
            fake_gh.route(r"^graphql$", answer, method="POST"),
            fake_gh.route(r"^repos/tannergolden/x/issues/5$", [now]),
            fake_gh.route(r"^repos/tannergolden/x/issues/5/comments\?", [list(comments)]),
            fake_gh.route(r"^repos/tannergolden/x/issues/5/comments$", {}, method="POST"),
            fake_gh.route(r"^repos/tannergolden/x/issues/5$", {}, method="PATCH"),
        ]
        event = {"action": "labeled", "issue": asked, "label": {"name": "question"}}
        return run_step("issues", event, routes, POSTS="question")

    def test_a_question_is_read_again_and_pointed_to_q_a_once(self):
        asked = issue(5, "Why?", ["question"], "x")
        ours = {
            "body": "Ask in Q&A.\n\n<!-- discussion-posts: question 5 -->",
            "user": {"login": VIEWER, "type": "Bot"},
        }
        for case, now, comments, commented, closed in (
            ("still open and labeled", asked, [], True, True),
            ("closed since", dict(asked, state="closed"), [], False, False),
            ("label taken off", issue(5, "Why?", [], "x"), [], False, False),
            ("pointed there already", asked, [ours], False, True),
        ):
            with self.subTest(case):
                done = self.question(now, comments)
                self.assertEqual(done.code, 0, done.log)
                self.assertEqual(done.called("POST", "issues/5/comments"), commented)
                self.assertEqual(done.called("PATCH", "issues/5"), closed)

    def test_the_step_tells_the_script_which_commit_it_came_from(self):
        _, env = fake_gh.step(
            "discussion-posts.yml", "discussion-posts", "Post and close discussions"
        )
        self.assertEqual(env["SCRIPT_REPOSITORY"], "${{ job.workflow_repository }}")
        self.assertEqual(env["SCRIPT_SHA"], "${{ steps.checkout.outputs.commit }}")

    def test_a_form_from_the_script_s_repository_is_read_at_the_script_s_commit(self):
        # The owner's .github repository holds the script and the default forms. Called at a tag,
        # the script reads the forms there at its own commit: on the default branch, a form has
        # since gained a required field the script at that tag knows nothing of.
        sha = "5cea41f5" * 8
        at_tag = (FORMS / "announcements.yml").read_text("utf-8")
        newer = at_tag.rstrip("\n") + (
            "\n  - type: input\n    id: codename\n    attributes:\n      label: 🏷️ Codename\n"
            "    validations:\n      required: true\n"
        )
        release = {
            "id": 9,
            "tag_name": "v2.0.0",
            "name": "v2.0.0",
            "body": "",
            "html_url": f"{SERVER}/{REPO}/releases/tag/v2.0.0",
            "published_at": "2026-12-01T09:00:00Z",
            "draft": False,
            "prerelease": False,
        }
        made = {"id": "D_101", "number": 101, "url": f"{SERVER}/{REPO}/discussions/101"}
        answer = {
            "data": {
                "viewer": {"login": VIEWER},
                "repository": {
                    "id": "R_1",
                    "discussionCategories": {"nodes": CATEGORIES},
                    "discussions": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [],
                    },
                },
                "createDiscussion": {"discussion": made},
            }
        }
        x = r"^repos/tannergolden/x"
        forms = r"^repos/tannergolden/\.github/contents/\.github/DISCUSSION_TEMPLATE/"
        commit = {"sha": "s1", "commit": {"message": "fix: 🐛 x"}}
        routes = [
            fake_gh.route(r"^graphql$", answer, method="POST"),
            fake_gh.route(rf"{x}/releases/tags/v2\.0\.0$", release),
            fake_gh.route(rf"{x}/releases/9$", [release]),
            fake_gh.route(rf"{x}/releases$", [[release]]),
            fake_gh.route(rf"{x}/commits\?sha=v2\.0\.0&per_page=100&page=1$", [commit]),
            fake_gh.route(rf"{x}/commits/s1/pulls$", [[]]),
            fake_gh.route(rf"{x}$", [{"default_branch": "Development", "full_name": REPO}]),
            fake_gh.route(rf"{forms}announcements\.yml\?ref={sha}$", at_tag),
            fake_gh.route(rf"{forms}announcements\.yml$", newer),
        ]
        done = run_step(
            "push",
            {"ref": "refs/tags/v2.0.0"},
            routes,
            POSTS="release",
            SCRIPT_REPOSITORY="tannergolden/.github",
            SCRIPT_SHA=sha,
        )
        self.assertEqual(done.code, 0, done.log)
        self.assertTrue(done.called("GET", f"announcements.yml?ref={sha}"))
        self.assertIn(f"Posted release v2.0.0: {SERVER}/{REPO}/discussions/101", done.log)


if __name__ == "__main__":
    unittest.main()
