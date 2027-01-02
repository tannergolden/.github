"""Weekly Upkeep: the index the script writes from the pages, and how it offers the result,
against a fake GitHub that keeps real git objects, so every tree and commit is one git accepts."""

import contextlib
import datetime
import importlib.util
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import fake_gh
from fake_gh import needs_yq
from test_forms import misfiled, wrapped

SCRIPT = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "weekly-upkeep.py"
REPO = "owner/repo"
SERVER = "https://github.com"
HOME = f"{SERVER}/{REPO}"


def load():
    spec = importlib.util.spec_from_file_location("weekly_upkeep", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


index = load()
JOB = index.JOBS["documentation-index"]
EMPTY = f"# Documentation\n\nBefore.\n\n{index.START}\n{index.END}\n\nAfter.\n"


def page(description="", title="", bold="", **fields):
    lines = [f"title: '{title}'"] if title else []
    lines += [f"description: '{description}'"] if description else []
    lines += [f"{name}: {value}" for name, value in fields.items()]
    return "<!--\n" + "\n".join(lines or ["type: guide"]) + f"\n-->\n\n# Page\n\n{bold}\n"


class Docs(unittest.TestCase):
    """A folder with pages, and what the script writes for it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, files):
        for path, text in files.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_bytes(text.encode("utf-8"))

    def block(self, files, path="docs/README.md"):
        self.write({"docs/README.md": EMPTY, **files})
        text = index.written(self.root).fresh[path]
        return text.split(index.START)[1].split(index.END)[0]


class Block(Docs):
    def test_a_row_comes_from_the_file_name_and_the_start_of_the_description(self):
        for description, covers in {
            "How to call it: the job, its inputs.": "How to call it",
            "How to call it. Read it first.": "How to call it",
            "How to call it.": "How to call it",
            "What v1.2 at 12:41 holds": "What v1.2 at 12:41 holds",
            "Each of this repository''s callers: more": "Each of this repository's callers",
            "Each of this repository's callers: more": "Each of this repository's callers",
            "One | two <b>": r"One \| two &lt;b>",
        }.items():
            with self.subTest(description):
                block = self.block({"docs/Calling-The-Thing.md": page(description)})
                row = f"| [Calling The Thing](Calling-The-Thing.md) | {covers} |"
                self.assertIn(row, re.sub(r" +\|", " |", block))

    def test_a_description_in_double_quotes_or_none_reads_as_yaml_does(self):
        for line, covers in (
            (r'"A \"quoted\" word: more"', 'A "quoted" word'),
            ("Plain words", "Plain words"),
        ):
            with self.subTest(line):
                block = self.block({"docs/A.md": f"<!--\ndescription: {line}\n-->\n"})
                self.assertIn(covers, block)

    def test_a_page_with_no_description_falls_back_to_its_bold_line_then_warns(self):
        self.write(
            {
                "docs/README.md": EMPTY,
                "docs/A.md": page(bold="**What it says, with [a link](B.md).**"),
                "docs/B.md": page(),
            }
        )
        found = index.written(self.root)
        self.assertIn("What it says, with a link ", found.fresh["docs/README.md"])
        self.assertEqual(found.silent, ["docs/B.md"])

    def test_each_decision_shows_where_it_stands(self):
        for status in ("Proposed", "Accepted", "Rejected", "Superseded", "Deprecated"):
            with self.subTest(status):
                block = self.block({"docs/ADR-0001-X.md": page("Use X", status=status)})
                self.assertIn(f"{status}: Use X", block)

    def test_a_status_shows_before_what_a_page_covers(self):
        block = self.block({"docs/A.md": page("How it works", status="deprecated")})
        self.assertIn("Deprecated: How it works", block)
        self.assertNotIn("Current", self.block({"docs/A.md": page("How", status="current")}))

    def test_a_folder_s_readme_gives_its_section_the_emoji_and_the_opening_line(self):
        block = self.block(
            {
                "docs/operations/README.md": page(title="⚙️ OPERATIONS", bold="**What runs here.**"),
                "docs/operations/Clean-Up.md": page("How it cleans up"),
                "docs/plain/Note.md": page("A note"),
                "docs/plain/deep-down/Other.md": page("Another"),
                "docs/images/logo.svg": "<svg/>",
            }
        )
        self.assertIn(
            "## ⚙️ Operations\n\nWhat runs here. [Operations index](operations/README.md)\n\n|",
            block,
        )
        self.assertIn("## 📁 Plain\n\n|", block)
        self.assertIn("## 📁 Plain / Deep Down\n\n|", block)
        self.assertIn("[Other](plain/deep-down/Other.md)", block)
        self.assertNotIn("Images", block)
        self.assertEqual(block.count("\n---\n"), 2)

    def test_a_section_is_called_what_its_folder_s_readme_is_titled(self):
        block = self.block(
            {
                "docs/adrs/README.md": page(title="⚖️ DECISION RECORDS"),
                "docs/adrs/old-ones/README.md": page(title="📦 Past API choices"),
                "docs/guides/README.md": page(title="GUIDES FOR ALL"),
            }
        )
        self.assertIn("## ⚖️ Decision Records\n", block)
        self.assertIn("## 📦 Decision Records / Past API Choices\n", block)
        self.assertIn("## 📁 Guides\n", block)

    def test_pages_sort_by_name_whatever_their_case_and_no_readme_is_a_row(self):
        block = self.block({f"docs/{n}.md": page(n) for n in ("b", "A", "C-d")})
        self.assertEqual(re.findall(r"\]\((.+?)\)", block), ["A.md", "b.md", "C-d.md"])

    def test_a_name_that_markdown_would_read_as_markup_stays_a_link(self):
        block = self.block({"docs/Q&A (old) [x] | 100%.md": page("Answers")})
        self.assertIn(
            r"[Q&A (old) \[x\] \| 100%](Q&A%20%28old%29%20%5Bx%5D%20%7C%20100%25.md)", block
        )

    def test_everything_outside_the_block_stays_and_a_second_pass_changes_nothing(self):
        self.write({"docs/README.md": EMPTY, "docs/A.md": page("One")})
        text = index.written(self.root).fresh["docs/README.md"]
        self.assertTrue(text.startswith("# Documentation\n\nBefore.\n\n"))
        self.assertTrue(text.endswith("\n\nAfter.\n"))
        self.write({"docs/README.md": text})
        self.assertEqual(index.written(self.root).fresh, {})

    def test_a_readme_keeps_its_line_endings(self):
        self.write({"docs/README.md": EMPTY.replace("\n", "\r\n"), "docs/A.md": page("One")})
        text = index.written(self.root).fresh["docs/README.md"]
        self.assertEqual(text.count("\n"), text.count("\r\n"))
        self.write({"docs/README.md": text})
        self.assertEqual(index.written(self.root).fresh, {})

    def test_a_folder_s_readme_can_hold_an_index_of_its_own(self):
        files = {"docs/research/README.md": EMPTY, "docs/research/A.md": page("One")}
        self.assertIn("[A](A.md)", self.block(files, "docs/research/README.md"))

    def test_a_readme_without_the_block_is_left_alone(self):
        self.write({"docs/README.md": "# Mine\n", "docs/A.md": page("One"), "README.md": EMPTY})
        self.assertEqual(index.written(self.root), ([], {}, []))

    def test_no_docs_folder_holds_no_index(self):
        self.assertEqual(index.written(self.root).held, [])

    def test_a_block_with_no_pages_says_so(self):
        self.assertIn("None yet.", self.block({}))

    def test_a_start_line_without_its_end_stops_the_run(self):
        self.write({"docs/README.md": f"{index.START}\nAll the rest.\n"})
        with self.assertRaisesRegex(ValueError, "docs/README.md has the line that starts"):
            index.written(self.root)

    def test_a_link_to_a_file_elsewhere_is_not_read(self):
        (self.root / "docs").mkdir()
        (self.root / "secret").write_text(page("Secret"), "utf-8")
        (self.root / "docs" / "A.md").symlink_to(self.root / "secret")
        self.assertNotIn("Secret", self.block({}))


class GitHub:
    """A repository on GitHub, as the calls the script makes see it, with its git data real."""

    def __init__(self, folder, files, **about):
        self.git_dir = Path(folder)
        self.about = {"default_branch": "Development", "has_issues": True, **about}
        self.issues, self.pulls, self.calls, self.fails = [], [], [], {}
        self.waits = []
        self.labels = set(index.REPORT_LABELS)
        self.types = ["Bug", index.REPORT_TYPE]
        self.git("init", "-q", "--bare", f"--object-format={self.about.pop('ids', 'sha256')}")
        self.base = self.commit(self.tree(files), "docs(x): 📇 start", [], "ada@example.com")
        self.git("update-ref", "refs/heads/Development", self.base)

    def git(self, *args, data=None):
        who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in self.who.items()}
        env = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull, **who}
        r = subprocess.run(
            ["git", *args], cwd=self.git_dir, env=env, input=data, capture_output=True, check=True
        )
        return r.stdout.decode("utf-8").strip()

    who = {"NAME": "x", "EMAIL": "x@example.com"}

    def tree(self, files, under=None):
        """The tree that holds FILES, over those of the tree UNDER."""
        have = {}
        if under:
            for line in self.git("ls-tree", "-r", "-z", under).split("\0"):
                if line:
                    meta, path = line.split("\t")
                    have[path] = meta.split()[2]
        for path, text in files.items():
            have[path] = self.git("hash-object", "-w", "--stdin", data=text.encode("utf-8"))
        return self.nested(have)

    def nested(self, have):
        here, below = [], {}
        for path, sha in have.items():
            first, _, rest = path.partition("/")
            if rest:
                below.setdefault(first, {})[rest] = sha
            else:
                here.append(f"100644 blob {sha}\t{first}\0")
        here += [f"040000 tree {self.nested(sub)}\t{name}\0" for name, sub in below.items()]
        return self.git("mktree", "-z", data="".join(here).encode("utf-8"))

    def commit(self, tree, message, parents, email):
        self.who = {"NAME": email.split("@")[0], "EMAIL": email}
        above = [arg for parent in parents for arg in ("-p", parent)]
        return self.git("commit-tree", tree, *above, data=message.encode("utf-8"))

    def head(self, branch=JOB.branch):
        found = self.git("for-each-ref", "--format=%(objectname)", f"refs/heads/{branch}")
        return found or None

    def show(self, sha, path):
        return self.git("show", f"{sha}:{path}")

    def shown(self, issue):
        """ISSUE as GitHub gives it: a label is more than its name."""
        return {**issue, "labels": [{"name": name} for name in issue["labels"]]}

    def answer(self, method, path, body):
        """The answer to one call, or None for a 404."""
        path, _, query = path.removeprefix(f"repos/{REPO}").partition("?")
        query = dict(urllib.parse.parse_qsl(query))
        if (method, path) == ("GET", ""):
            return {"private": False, **self.about}
        if (method, path) == ("GET", "/pulls"):
            return [p for p in self.pulls if query["head"] == f"owner:{p['branch']}"]
        if (method, path) == ("GET", "/issues"):
            return [self.shown(i) for i in self.issues if i["user"]["login"] == query["creator"]]
        if path == "/issue-types":
            return [{"name": name} for name in self.types]
        if path.startswith("/labels/"):
            name = urllib.parse.unquote(path.removeprefix("/labels/"))
            return {"name": name} if name in self.labels else None
        if (method, path) == ("GET", "/commits"):
            titles = self.git("log", "--format=%s", query["sha"]).split("\n")
            return [{"commit": {"message": title}} for title in titles]
        if (method, path) == ("POST", "/issues"):
            number = len(self.issues) + len(self.pulls) + 1
            assert set(body["labels"]) <= self.labels, "GitHub makes a label it lacks"
            user = {"login": index.BOT}
            self.issues.append({"number": number, "state": "open", "user": user, **body})
            return self.shown(self.issues[-1])
        if method == "PATCH" and path.startswith("/issues/"):
            issue = next(i for i in self.issues if i["number"] == int(path.split("/")[-1]))
            issue.update(body)
            return issue
        if (method, path) == ("POST", "/git/trees"):
            files = {f["path"]: f["content"] for f in body["tree"]}
            return {"sha": self.tree(files, body["base_tree"])}
        if (method, path) == ("POST", "/git/commits"):
            args = body["tree"], body["message"], body["parents"], index.BOT_EMAIL
            return {"sha": self.commit(*args)}
        if (method, path) == ("POST", "/git/refs"):
            self.git("update-ref", body["ref"], body["sha"], "")
            return {}
        if found := re.fullmatch(r"/git/commits/([0-9a-f]+)", path):
            sha = found[1]
            shown = self.git("show", "-s", "--format=%T%n%P%n%ae%n%B", sha).split("\n", 3)
            parents = [{"sha": p} for p in shown[1].split()]
            author = {"email": shown[2]}
            tree = {"sha": shown[0]}
            message = shown[3]
            return dict(sha=sha, tree=tree, parents=parents, author=author, message=message)
        branch = path.removeprefix("/git/refs/heads/").removeprefix("/git/ref/heads/")
        tip = self.head(branch)
        if not tip:
            return None
        if method == "GET":
            return {"object": {"sha": tip}}
        if method == "PATCH":
            assert body["force"] is True
            self.git("update-ref", f"refs/heads/{branch}", body["sha"])
            return {}
        assert method == "DELETE", (method, path)
        self.git("update-ref", "-d", f"refs/heads/{branch}")
        return {}

    def run(self, args, **given):
        """Stands in for subprocess.run on a gh call, or on the sleep before one is made again."""
        if args[0] == "sleep":
            self.waits.append(args[1])
            return subprocess.CompletedProcess(args, 0)
        assert args[:3] == ["gh", "api", "-X"], args
        method, path = args[3], args[4]
        self.calls.append((method, path.partition("?")[0]))
        for (verb, part), status in self.fails.items():
            if verb == method and part in path:
                return subprocess.CompletedProcess(args, 1, "", f"gh: No (HTTP {status})")
        body = json.loads(given["input"]) if "--input" in args else None
        found = self.answer(method, path, body)
        if found is None:
            return subprocess.CompletedProcess(args, 1, "", "gh: Not Found (HTTP 404)")
        found = [found] if "--slurp" in args else found
        said = "" if method == "DELETE" else json.dumps(found)
        return subprocess.CompletedProcess(args, 0, said, "")

    def writes(self):
        return [call for call in self.calls if call[0] != "GET"]


STALE = {"docs/README.md": EMPTY, "docs/A.md": page("One: more"), "docs/B.md": page("Two")}


class Runs(Docs):
    """Runs of the script on a checkout, against a pretend GitHub."""

    def github(self, files=STALE, **about):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.write(files)
        subprocess.run(["git", "init", "-q", "."], cwd=self.root, check=True)
        return GitHub(folder.name, files, **about)

    def go(self, github, code=0, job="documentation-index", cron="", event="schedule"):
        """One run of the script on the checkout, against GITHUB. Gives its log and summary."""
        github.calls.clear()
        summary = self.root / "summary.md"
        summary.write_text("", "utf-8")
        env = {
            "JOB": job,
            "SCHEDULE": cron,
            "GITHUB_EVENT_NAME": event,
            "REPOSITORY": REPO,
            "SERVER_URL": SERVER,
            "BASE_SHA": github.base,
            "GITHUB_STEP_SUMMARY": str(summary),
        }
        log, status, before = io.StringIO(), 0, os.getcwd()
        real = subprocess.run
        fake = mock.patch.object(
            subprocess,
            "run",
            lambda args, **k: (github.run if args[0] in ("gh", "sleep") else real)(args, **k),
        )
        os.chdir(self.root)
        try:
            with mock.patch.dict(os.environ, env), fake, contextlib.redirect_stdout(log):
                index.main()
        except SystemExit as stopped:
            status = stopped.code
        finally:
            os.chdir(before)
        self.assertEqual(status, code, log.getvalue())
        text = summary.read_text("utf-8")
        self.assertEqual(text.count("### "), 1 + text.count("#### "), "one heading for the job")
        return log.getvalue(), text

    def merge(self, github):
        """The person opens the pull request and merges it: GitHub closes the issue it names and
        deletes the branch."""
        sha = github.head()
        tree = github.git("rev-parse", f"{sha}^{{tree}}")
        title = github.git("show", "-s", "--format=%s", sha)
        github.base = github.commit(tree, title, [github.base], "ada@example.com")
        github.git("update-ref", "refs/heads/Development", github.base)
        github.git("update-ref", "-d", f"refs/heads/{JOB.branch}")
        for issue in github.issues:
            issue["state"] = "closed"
        self.write({"docs/README.md": github.show(github.base, "docs/README.md") + "\n"})

    def link(self, issue):
        address = re.search(
            r"\[Open the pull request\]\((https://github.com/\S+)\)", issue["body"]
        )[1]
        where, _, query = address.partition("?")
        return address, where, dict(urllib.parse.parse_qsl(query))


class Offers(Runs):
    def test_a_stale_index_waits_on_a_branch_with_one_issue_that_links_its_pull_request(self):
        for ids in ("sha256", "sha1"):
            with self.subTest(ids):
                github = self.github(ids=ids)
                before = (self.root / "docs/README.md").read_bytes()
                _, summary = self.go(github)
                sha = github.head()
                self.assertEqual(github.git("rev-parse", f"{sha}^"), github.base)
                changed = github.git("diff", "--name-only", github.base, sha)
                self.assertEqual(changed, "docs/README.md")
                self.assertIn("| [A](A.md)", github.show(sha, "docs/README.md"))
                self.assertEqual(before, (self.root / "docs/README.md").read_bytes())
                [issue] = github.issues
                self.assertEqual((issue["title"], issue["state"]), (JOB.issue, "open"))
                _, where, query = self.link(issue)
                self.assertEqual(
                    where, f"{SERVER}/{REPO}/compare/Development...docs/documentation-index"
                )
                self.assertEqual(query["title"], github.git("show", "-s", "--format=%s", sha))
                self.assertIn(f"Pass on `{sha[:7]}`", query["body"])
                self.assertIn(f"Closes: #{issue['number']}", query["body"])
                self.assertIn("\n\nUsers must change: nothing, since ", query["body"])
                self.assertIn("out of date", summary)
                self.assertEqual(github.git("fsck", "--strict"), "")

    def test_the_commit_is_the_bot_s_and_signed_off_by_it(self):
        github = self.github()
        self.go(github)
        body = github.git("show", "-s", "--format=%B", github.head()).strip()
        self.assertEqual(body.split("\n")[-1], f"Signed-off-by: {index.BOT} <{index.BOT_EMAIL}>")

    @needs_yq
    def test_the_issue_reads_as_the_documentation_report_form_and_takes_its_label(self):
        found = index.Found(["docs/A.md"], {"docs/A.md": "x"}, ["docs/B.md"])
        for job in index.JOBS.values():
            with self.subTest(job.name):
                offer = index.Offer.__new__(index.Offer)
                offer.job, offer.default, offer.base = job, "Development", "a" * 40
                offer.server, offer.repo = SERVER, REPO
                body = offer.said(found, "https://github.com/x")
                self.assertEqual(misfiled("Documentation-Report.yml", body), [])
                self.assertEqual(wrapped(body), [])
                for words in (job.stale, job.why, job.cost, job.left, job.doubt):
                    self.assertIn(words, body)
        for labels in ([*index.REPORT_LABELS], ["priority: low"], []):
            with self.subTest(labels=labels):
                github = self.github()
                github.labels = set(labels)
                self.go(github)
                self.assertEqual(github.issues[0]["labels"], labels)

    def test_the_issue_takes_the_form_s_type_where_its_owner_has_it(self):
        for types, given in (([index.REPORT_TYPE], index.REPORT_TYPE), (["Bug"], None), ([], None)):
            with self.subTest(types):
                github = self.github()
                github.types = types
                _, summary = self.go(github)
                self.assertEqual(github.issues[0].get("type"), given)
                self.assertIn("out of date", summary)

    def test_a_later_run_keeps_the_type_and_the_assignee_a_person_chose(self):
        github = self.github()
        self.go(github)
        [issue] = github.issues
        issue.update(type={"name": "Task"}, assignees=[])
        offer = index.Offer.__new__(index.Offer)
        offer.job, offer.path, offer.repo = JOB, f"repos/{REPO}", REPO
        with mock.patch.object(subprocess, "run", github.run):
            offer.sort(github.shown(issue))
        self.assertEqual((issue["type"], issue["assignees"]), ({"name": "Task"}, []))

    def test_the_issue_is_assigned_to_the_owner_unless_that_is_an_organization(self):
        for owner, given in (
            ({"login": "ada", "type": "User"}, ["ada"]),
            ({"login": "acme", "type": "Organization"}, []),
            (None, []),
        ):
            with self.subTest(owner):
                github = self.github(owner=owner)
                self.go(github)
                self.assertEqual(github.issues[0]["assignees"], given)

    def test_a_type_github_refuses_warns_and_the_issue_opens_all_the_same(self):
        github = self.github()
        github.fails = {("GET", "/issue-types"): 403}
        log, _ = self.go(github)
        self.assertIn("::warning title=Documentation index::#1 has no type, since GitHub did", log)
        self.assertIn("Open the pull request", github.issues[0]["body"])

    def test_the_issue_shows_each_file_with_its_link_and_the_lines_that_change(self):
        github = self.github()
        with mock.patch.dict(os.environ, {"GITHUB_RUN_ID": "77"}):
            self.go(github)
        body = github.issues[0]["body"]
        self.assertIn(
            f"| [`docs/README.md`]({SERVER}/{REPO}/blob/{github.base}/docs/README.md) | ", body
        )
        self.assertIn("\n```diff\n--- docs/README.md\n+++ docs/README.md\n@@", body)
        self.assertIn("\n+| [A](A.md)", body)
        self.assertIn(f"in [this run]({SERVER}/{REPO}/actions/runs/77).", body)

    def test_the_lines_shown_stay_short_enough_for_an_issue_and_inside_their_fence(self):
        fresh = {"docs/A.md": "````\nx\n````\n"}
        fresh |= {f"docs/{n}.md": "word " * 1000 for n in range(300)}
        with mock.patch.object(index, "SHOWN", 12_000):
            counts, shown = index.changes(fresh)
        self.assertEqual(len(counts), 301)
        self.assertEqual(counts["docs/A.md"], (3, 0))
        self.assertTrue(shown.startswith("```````diff\n--- docs/A.md\n"))
        self.assertIn("The 298 files left out here", shown)
        offer = index.Offer.__new__(index.Offer)
        offer.job, offer.default = JOB, "Development"
        offer.base, offer.server, offer.repo = "a" * 64, SERVER, REPO
        body = offer.said(index.Found([], fresh, []), "https://github.com/" + "x" * 8000)
        self.assertIn("…and 251 more", body)
        self.assertLess(len(body), 65_536)

    def test_a_second_run_with_nothing_changed_since_leaves_the_branch(self):
        github = self.github()
        self.go(github)
        sha, body = github.head(), github.issues[0]["body"]
        self.go(github)
        self.assertEqual((github.head(), github.issues[0]["body"]), (sha, body))
        self.assertNotIn(("POST", f"repos/{REPO}/git/commits"), github.calls)
        self.assertEqual(len(github.issues), 1)

    def test_a_page_changed_since_writes_the_branch_again_on_the_present_base(self):
        github = self.github()
        self.go(github)
        first = github.head()
        files = {**STALE, "docs/C.md": page("Three")}
        self.write(files)
        github.base = github.commit(github.tree(files), "x", [github.base], "ada@example.com")
        self.go(github)
        self.assertNotEqual(github.head(), first)
        self.assertEqual(github.git("rev-parse", f"{github.head()}^"), github.base)
        self.assertIn("| [C](C.md)", github.show(github.head(), "docs/README.md"))
        self.assertIn(github.head()[:7], self.link(github.issues[0])[2]["body"])

    def test_a_commit_that_leaves_every_file_as_it_was_still_moves_the_branch_onto_it(self):
        github = self.github()
        self.go(github)
        tree = github.git("rev-parse", f"{github.base}^{{tree}}")
        github.base = github.commit(tree, "empty", [github.base], "ada@example.com")
        self.go(github)
        self.assertEqual(github.git("rev-parse", f"{github.head()}^"), github.base)

    def test_once_merged_it_is_up_to_date_and_the_next_change_reopens_the_same_issue(self):
        github = self.github()
        self.go(github)
        title = github.git("show", "-s", "--format=%s", github.head())
        self.merge(github)
        _, summary = self.go(github)
        self.assertIn("✅ Documentation index: up to date", summary)
        self.assertEqual(github.writes(), [])
        files = {"docs/README.md": (self.root / "docs/README.md").read_text("utf-8")}
        files.update({**STALE, "docs/C.md": page("Three"), **files})
        self.write(files)
        tree = github.tree(files)
        github.base = github.commit(tree, "docs(c): 🧭 x", [github.base], "ada@example.com")
        self.go(github)
        [issue] = github.issues
        self.assertEqual(issue["state"], "open")
        self.assertNotEqual(github.git("show", "-s", "--format=%s", github.head()), title)

    def test_an_index_brought_up_to_date_by_hand_closes_the_issue_and_removes_the_branch(self):
        github = self.github()
        self.go(github)
        text = github.show(github.head(), "docs/README.md") + "\n"
        self.write({"docs/README.md": text})
        _, summary = self.go(github)
        self.assertEqual(github.issues[0]["state"], "closed")
        self.assertIsNone(github.head())
        self.assertIn("Its issue is closed.", summary)

    def test_an_open_pull_request_is_left_alone(self):
        github = self.github()
        self.go(github)
        github.pulls.append({"number": 7, "branch": JOB.branch})
        self.write({"docs/C.md": page("Three")})
        _, summary = self.go(github)
        self.assertEqual(github.writes(), [])
        self.assertIn("[#7](https://github.com/owner/repo/pull/7)", summary)

    def test_a_person_s_commit_on_the_branch_is_never_overwritten_or_deleted(self):
        github = self.github()
        self.go(github)
        tip = github.head()
        theirs = github.commit(github.tree({"x": "y"}), "mine", [tip], "ada@example.com")
        github.git("update-ref", f"refs/heads/{JOB.branch}", theirs)
        self.write({"docs/C.md": page("Three")})
        log, _ = self.go(github)
        self.assertIn("::warning title=Documentation index::The branch", log)
        self.assertEqual((github.head(), github.writes()), (theirs, []))
        self.write({"docs/README.md": index.written(self.root).fresh["docs/README.md"]})
        self.go(github)
        self.assertEqual(github.head(), theirs)

    def test_each_issue_has_a_title_of_its_own_that_starts_with_the_form_s_emoji(self):
        titles = [job.issue for job in index.JOBS.values()]
        self.assertEqual(len(set(titles)), len(titles))
        self.assertEqual([t for t in titles if not t.startswith("📚 ")], [])

    def test_another_s_issue_or_a_pull_request_with_the_title_is_not_taken_for_its_own(self):
        github = self.github()
        given = {"state": "open", "labels": []}
        github.issues += [
            {"number": 1, "title": JOB.issue, "user": {"login": "ada"}, **given},
            {
                "number": 2,
                **given,
                "title": JOB.issue,
                "user": {"login": index.BOT},
                "pull_request": {},
            },
        ]
        self.go(github)
        self.assertEqual([i["number"] for i in github.issues], [1, 2, 3])

    def test_with_issues_off_the_summary_holds_the_link(self):
        github = self.github(has_issues=False)
        log, summary = self.go(github)
        self.assertIn("::warning", log)
        self.assertIn("/compare/Development...docs/documentation-index?quick_pull=1", summary)
        self.assertNotIn("Closes", urllib.parse.unquote(summary))
        self.write({"docs/README.md": index.written(self.root).fresh["docs/README.md"]})
        self.go(github)
        self.assertNotIn("issues", str(github.calls))

    def test_each_title_takes_an_emoji_no_recent_title_holds_then_the_one_unused_longest(self):
        github = self.github()
        offer = mock.Mock(path=f"repos/{REPO}", base="x", job=JOB)
        for used, chosen in (
            ("", JOB.emoji[0]),
            (JOB.emoji[0], JOB.emoji[1]),
            (JOB.emoji, JOB.emoji[-1]),
            (JOB.emoji[1:] + JOB.emoji[0], JOB.emoji[0]),
        ):
            with self.subTest(used):
                commits = [{"commit": {"message": f"docs(x): {e} y\n\n📇"}} for e in used]
                with mock.patch.object(index, "api", return_value=commits):
                    title = index.Offer.title(offer)
                self.assertEqual(title.split()[1], chosen)
                self.assertLessEqual(len(title), 65)
        self.go(github)
        self.assertNotIn("📇", github.git("show", "-s", "--format=%s", github.head()))

    def test_the_link_stays_short_enough_to_open_however_much_changed(self):
        long = "a" * 80
        files = {f"docs/{long}{n}/README.md": EMPTY for n in range(40)}
        files.update({f"docs/{long}{n}/é.md": page() for n in range(40)})
        github = self.github(files)
        self.go(github)
        address, _, _ = self.link(github.issues[0])
        self.assertLess(len(address), 8000)
        for part in github.issues[0]["body"].split("say nothing:"):
            self.assertIn("- …and 30 more", part)
            self.assertEqual(part.count("\n- `docs/"), 10)

    def test_a_repository_without_the_block_passes_and_calls_nothing(self):
        github = self.github({"docs/README.md": "# Mine\n"})
        for job in index.JOBS:
            with self.subTest(job):
                log, summary = self.go(github, job=job)
                self.assertIn(f"::notice title={index.JOBS[job].name}::", log)
                self.assertIn(f"{index.JOBS[job].name}: none here", summary)
                self.assertEqual(github.calls, [])

    def test_a_daily_schedule_waits_for_monday_and_calls_nothing(self):
        github = self.github()
        for day, waits in ((28, False), (29, True)):
            date = datetime.date(2026, 12, day)
            with self.subTest(date=date), mock.patch.object(index, "today", return_value=date):
                _, summary = self.go(github, cron="41 12 * * *")
                self.assertEqual("Documentation index: waits for Monday" in summary, waits)
                self.assertEqual(github.calls == [], waits)

    def test_only_a_daily_schedule_waits(self):
        sunday = datetime.date(2026, 12, 27)
        week = [sunday + datetime.timedelta(n) for n in range(7)]
        for cron, worked in (
            ("41 12 * * *", 1),
            ("0 */6 * * *", 1),
            ("41 12 * * 3", 7),
            ("41 12 * * 1-5", 7),
            ("41 12 1 * *", 7),
            ("", 7),
        ):
            with self.subTest(cron=cron):
                self.assertEqual(sum(not index.waits(cron, day) for day in week), worked)

    def test_a_refused_call_fails_the_run_and_names_the_call(self):
        for call in (("POST", "/git/refs"), ("POST", "/issues"), ("GET", "/git/ref/heads")):
            with self.subTest(call):
                github = self.github()
                github.fails = {call: 403}
                log, summary = self.go(github, code=1)
                self.assertIn(f"::error title=Documentation index::{call[0]} repos/{REPO}", log)
                self.assertIn("❌ Documentation index: could not finish", summary)

    def test_a_read_that_fails_in_passing_is_made_again_and_a_write_is_not(self):
        for call, waits in ((("GET", "/git/ref/heads"), ["10", "30"]), (("POST", "/issues"), [])):
            with self.subTest(call):
                github = self.github()
                github.fails = {call: 502}
                self.go(github, code=1)
                self.assertEqual(github.waits, waits)

    def test_a_run_that_stopped_halfway_is_finished_by_the_next(self):
        github = self.github()
        github.fails = {("PATCH", "/issues/"): 502}
        self.go(github, code=1)
        github.fails = {}
        self.go(github)
        self.assertEqual(len(github.issues), 1)
        self.assertIn("quick_pull=1", github.issues[0]["body"])

    def test_on_a_computer_it_writes_the_files_and_calls_nothing(self):
        github = self.github()
        with mock.patch.dict(os.environ, {"PATH": os.environ["PATH"]}, clear=True):
            r = subprocess.run(
                ["python3", "-I", str(SCRIPT)], cwd=self.root, capture_output=True, text=True
            )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("written: docs/README.md", r.stdout)
        self.assertEqual(index.written(self.root).fresh, {})
        self.assertEqual(github.calls, [])


@needs_yq
class Workflow(unittest.TestCase):
    STEPS = {
        "documentation-index": "Write the index",
    }

    def test_the_step_hands_the_script_what_it_reads(self):
        read = set(re.findall(r'environ\["(\w+)"\]', SCRIPT.read_text("utf-8")))
        self.assertEqual(set(self.STEPS), set(index.JOBS))
        for job, name in self.STEPS.items():
            with self.subTest(job):
                _, env = fake_gh.step("weekly-upkeep.yml", job, name)
                self.assertEqual(set(env), (read - {"GITHUB_STEP_SUMMARY"}) | {"GH_TOKEN"})
                self.assertEqual(env["JOB"], job)

    def test_a_failed_checkout_gives_the_job_its_one_heading(self):
        for job, about in index.JOBS.items():
            with self.subTest(job):
                name = "Say why the script did not run"
                script, _ = fake_gh.step("weekly-upkeep.yml", job, name)
                result = fake_gh.run(script, {})
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(
                    result.summary.startswith(f"### ❌ {about.name}: could not finish\n")
                )


if __name__ == "__main__":
    unittest.main()
