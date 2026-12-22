"""The Type and semver labels job of Pull Request Triage: the semver label a pull request event
sets, run as the workflow runs it, with a fake gh that serves the pull request's files and records
the labels it adds."""

import base64
import http.server
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
import urllib.parse
from pathlib import Path

from fake_api import needs_yq
from fake_gh import referenced, route, run, step
from test_workflows import Context, runs

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "pull-request-triage.yml"

FAKE_GH = textwrap.dedent(
    """\
    import json, os, sys

    args = sys.argv[1:]
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps(args) + "\\n")
    if args[0] == "api":
        args = args[1:]
    path = next(a for a in args if a.startswith("repos/"))
    if path.endswith("/labels") and "--jq" in args:
        print("[]")
    elif "/files" in path:
        files = json.loads(os.environ["FAKE_FILES"])
        if files == "fail":
            sys.exit("gh: HTTP 502")
        print(json.dumps([files]))
    """
)


def workflow():
    out = subprocess.run(
        ["yq", "--output-format=json", ".", str(WORKFLOW)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)


def label_script():
    """The labels job's Python, as its step hands it to python3."""
    job = workflow()["jobs"]["pr-labels"]
    step = next(s for s in job["steps"] if s.get("name") == "Label by the title")
    run = step["run"]
    return run.split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0], step["env"]


@needs_yq
class ShippedPaths(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        bin_dir = Path(self.dir.name, "bin")
        bin_dir.mkdir()
        fake = bin_dir / "gh"
        fake.write_text(f"#!{sys.executable}\n{FAKE_GH}")
        fake.chmod(0o755)
        self.log = Path(self.dir.name, "gh.log")
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    def labels(self, title, files, shipped):
        """The labels the job adds to pull request 7 with this title, these changed files and
        these shipped-paths."""
        script, _ = label_script()
        self.log.write_text("")
        env = {
            "PATH": self.path,
            "FAKE_GH_LOG": str(self.log),
            "FAKE_FILES": json.dumps(files),
            "GITHUB_STEP_SUMMARY": str(Path(self.dir.name, "summary.md")),
            "REPOSITORY": "owner/repo",
            "EVENT": "pull_request",
            "NUMBER": "7",
            "HEAD_REF": "ci/topic",
            "READ_ONLY": "false",
            "TITLE": title,
            "OLD_TITLE": "",
            "BODY": "",
            "TYPE_LABELS": "ci=type: ci\nfeat=type: feature\ndocs=type: documentation",
            "NO_RELEASE": "docs, test, ci",
            "LONG_LIVED": "Experimental, Development, Preview, Release",
            "PROMOTION_LABEL": "type: release",
            "INHERITED": "",
            "SHIPPED": shipped,
        }
        run = subprocess.run(
            [sys.executable, "-I", "-c", script], env=env, capture_output=True, text=True
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.stdout = run.stdout
        added = set()
        for line in self.log.read_text().splitlines():
            args = json.loads(line)
            if "POST" in args:
                added.update(a.split("=", 1)[1] for a in args if a.startswith("labels[]="))
        return added

    def test_a_ci_title_on_a_shipped_file_takes_patch(self):
        files = [{"filename": ".github/workflows/release.yml"}]
        shipped = ".github/workflows/[!.]*.yml\n.github/scripts/*"
        self.assertEqual(
            self.labels("ci(release): 👷 a", files, shipped), {"semver: patch", "type: ci"}
        )

    def test_a_ci_title_on_files_nothing_ships_stays_none(self):
        files = [
            {"filename": ".github/workflows/.github-pull-request.yml"},
            {"filename": "README.md"},
        ]
        shipped = ".github/workflows/[!.]*.yml\n.github/scripts/*"
        self.assertEqual(self.labels("ci(x): 👷 a", files, shipped), {"semver: none", "type: ci"})

    def test_a_file_moved_out_of_the_shipped_paths_still_counts(self):
        files = [{"filename": "old/release.yml", "previous_filename": ".github/scripts/release.py"}]
        self.assertEqual(
            self.labels("docs(x): 📚 a", files, ".github/scripts/*"),
            {"semver: patch", "type: documentation"},
        )

    def test_an_unreadable_file_list_warns_and_counts_as_shipping(self):
        shipped = ".github/workflows/[!.]*.yml"
        self.assertEqual(self.labels("ci(x): 👷 a", "fail", shipped), {"semver: patch", "type: ci"})
        self.assertIn("::warning title=Pull request labels::The files #7 changes", self.stdout)

    def test_without_shipped_paths_the_files_are_never_read(self):
        files = [{"filename": ".github/workflows/release.yml"}]
        self.assertEqual(self.labels("ci(x): 👷 a", files, ""), {"semver: none", "type: ci"})
        self.assertNotIn("/files", self.log.read_text())

    def test_a_title_that_already_ships_does_not_read_the_files(self):
        files = [{"filename": "README.md"}]
        added = self.labels("feat(x): ✨ a", files, ".github/scripts/*")
        self.assertEqual(added, {"semver: minor", "type: feature"})
        self.assertNotIn("/files", self.log.read_text())


# A fake gh for Dependabot pull requests: it serves a pull request's commits, the repository's
# Dependabot alerts and, for a scheduled run, the open and merged pull requests, from FAKE_STATE.
FAKE_DEPENDABOT_GH = textwrap.dedent(
    """\
    import json, os, sys

    args = sys.argv[1:]
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps(args) + "\\n")
    state = json.loads(os.environ["FAKE_STATE"])
    path = next(a for a in args[1:] if a.startswith("repos/"))
    if path.endswith("/labels") and "--jq" in args:
        print("[]")
    elif "/commits" in path:
        print(json.dumps([[{"commit": {"message": m}} for m in state["commits"]]]))
    elif "/dependabot/alerts" in path:
        if state["alerts"] == "fail":
            sys.exit("gh: Dependabot alerts are disabled for this repository. (HTTP 403)")
        print(json.dumps([state["alerts"]]))
    elif path.endswith("/releases/latest"):
        sys.exit("gh: Not Found (HTTP 404)")
    elif "pulls?state=open" in path:
        print(json.dumps([state.get("open", [])]))
    elif "pulls?state=closed" in path:
        print(json.dumps(state.get("merged", [])))
    elif path == "repos/owner/repo":
        print(json.dumps({"has_pull_requests": True}))
    """
)

METADATA = """Bumps [{name}](https://example.com) from {old} to {new}.

---
updated-dependencies:
- dependency-name: {name}
  dependency-version: {new}
  dependency-type: direct:production
  update-type: version-update:semver-patch
...

Signed-off-by: dependabot[bot] <support@github.com>"""


def alert(name, patched, state="open", fixed_at=None):
    return {
        "state": state,
        "fixed_at": fixed_at,
        "dependency": {"package": {"name": name}},
        "security_vulnerability": {"first_patched_version": {"identifier": patched}},
    }


@needs_yq
class SecurityUpdates(unittest.TestCase):
    """A Dependabot pull request that fixes a Dependabot alert takes the security type."""

    TITLE = "chore(deps): 📦 bump lodash from 4.17.20 to 4.17.21"

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        bin_dir = Path(self.dir.name, "bin")
        bin_dir.mkdir()
        fake = bin_dir / "gh"
        fake.write_text(f"#!{sys.executable}\n{FAKE_DEPENDABOT_GH}")
        fake.chmod(0o755)
        self.log = Path(self.dir.name, "gh.log")
        self.path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"

    def run_job(self, state, event="pull_request", author="dependabot[bot]", title=TITLE):
        """The labels the job adds, by pull request number, with FAKE_STATE as STATE."""
        script, _ = label_script()
        self.log.write_text("")
        env = {
            "PATH": self.path,
            "FAKE_GH_LOG": str(self.log),
            "FAKE_STATE": json.dumps(state),
            "GITHUB_STEP_SUMMARY": str(Path(self.dir.name, "summary.md")),
            "REPOSITORY": "owner/repo",
            "EVENT": event,
            "NUMBER": "7",
            "AUTHOR": author,
            "HEAD_REF": "dependabot/npm_and_yarn/lodash-4.17.21",
            "READ_ONLY": "false",
            "TITLE": title,
            "OLD_TITLE": "",
            "BODY": "",
            "TYPE_LABELS": "chore=type: chore\nsecurity=type: security",
            "NO_RELEASE": "docs, test, ci",
            "LONG_LIVED": "Experimental, Development, Preview, Release",
            "PROMOTION_LABEL": "type: release",
            "INHERITED": "",
            "SHIPPED": "",
        }
        run = subprocess.run(
            [sys.executable, "-I", "-c", script], env=env, capture_output=True, text=True
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.stdout = run.stdout
        added = {}
        for line in self.log.read_text().splitlines():
            args = json.loads(line)
            if "POST" in args:
                number = next(a for a in args if a.startswith("repos/")).split("/")[4]
                added.setdefault(number, set()).update(
                    a.split("=", 1)[1] for a in args if a.startswith("labels[]=")
                )
        return added

    def commits(self, name="lodash", new="4.17.21"):
        return [METADATA.format(name=name, old="4.17.20", new=new)]

    def test_an_update_to_the_version_an_open_alert_names_as_fixed_is_a_security_fix(self):
        state = {"commits": self.commits(), "alerts": [alert("lodash", "4.17.21")]}
        self.assertEqual(
            self.run_job(state)["7"], {"semver: patch", "type: chore", "type: security"}
        )

    def test_a_v_before_the_version_still_matches(self):
        commits = self.commits(name="actions/checkout", new="4.2.2")
        state = {"commits": commits, "alerts": [alert("actions/checkout", "v4.2.2")]}
        self.assertIn("type: security", self.run_job(state)["7"])

    def test_an_update_past_the_fixed_version_is_a_version_update(self):
        state = {"commits": self.commits(new="4.18.0"), "alerts": [alert("lodash", "4.17.21")]}
        self.assertEqual(self.run_job(state)["7"], {"semver: patch", "type: chore"})

    def test_an_alert_for_another_package_does_not_count(self):
        state = {"commits": self.commits(), "alerts": [alert("left-pad", "4.17.21")]}
        self.assertNotIn("type: security", self.run_job(state)["7"])

    def test_the_title_gives_the_version_when_the_commits_do_not(self):
        state = {"commits": ["Bump lodash"], "alerts": [alert("lodash", "4.17.21")]}
        self.assertIn("type: security", self.run_job(state)["7"])

    def test_a_person_s_pull_request_never_reads_the_alerts(self):
        state = {"commits": self.commits(), "alerts": [alert("lodash", "4.17.21")]}
        self.assertNotIn("type: security", self.run_job(state, author="someone")["7"])
        self.assertNotIn("dependabot/alerts", self.log.read_text())

    def test_unreadable_alerts_warn_and_label_by_the_title(self):
        state = {"commits": self.commits(), "alerts": "fail"}
        self.assertEqual(self.run_job(state)["7"], {"semver: patch", "type: chore"})
        self.assertIn("::warning title=Pull request labels::The Dependabot alerts", self.stdout)

    def test_the_sweep_labels_a_merged_update_whose_alert_closed_with_the_merge(self):
        def pr(number, merged_at):
            return {
                "number": number,
                "title": self.TITLE,
                "body": "",
                "labels": [],
                "user": {"login": "dependabot[bot]"},
                "head": {"ref": "dependabot/x", "repo": {"full_name": "owner/repo"}},
                "updated_at": "2026-11-20T11:00:00Z",
                "merged_at": merged_at,
            }

        state = {
            "commits": self.commits(),
            "alerts": [
                alert("lodash", "4.17.21", state="fixed", fixed_at="2026-11-20T10:05:00Z"),
            ],
            # 8 merged just before the alert was fixed; 9 merged a week earlier, so the alert
            # was fixed by something else.
            "merged": [pr(8, "2026-11-20T10:00:00Z"), pr(9, "2026-11-13T10:00:00Z")],
        }
        added = self.run_job(state, event="schedule")
        self.assertIn("type: security", added["8"])
        self.assertNotIn("type: security", added["9"])
        # One run reads the alerts once, however many pull requests it labels.
        self.assertEqual(self.log.read_text().count("dependabot/alerts"), 1)


@needs_yq
class ReadOnlyRuns(unittest.TestCase):
    """Only a fork's run holds a read-only token: GitHub gives a run Dependabot starts what the
    caller's permissions ask for, so it labels its own pull request at once."""

    def read_only(self, env, head, actor):
        """Whether the step counts its token as read-only, as GitHub evaluates READ_ONLY."""
        pull_request = Context(head=Context(repo=Context(full_name=head)))
        github = Context(
            repository="owner/repo", actor=actor, event=Context(pull_request=pull_request)
        )
        return runs(env["READ_ONLY"], github)

    def test_only_a_fork_s_run_is_read_only(self):
        for job, name in (("pr-size", "Count and label"), ("pr-labels", "Label by the title")):
            _, env = step("pull-request-triage.yml", job, name)
            with self.subTest(job=job):
                self.assertFalse(self.read_only(env, "owner/repo", "dependabot[bot]"))
                self.assertFalse(self.read_only(env, "owner/repo", "someone"))
                self.assertTrue(self.read_only(env, "someone/repo", "someone"))


TYPE_LABELS = "feat=type: feature\nfix=type: bug\nperf=type: performance\nsecurity=type: security"
LABEL_ENV = {
    "REPOSITORY": "owner/repo",
    "EVENT": "pull_request",
    "NUMBER": "7",
    "HEAD_REF": "fix/x",
    "HEAD_REPOSITORY": "owner/repo",
    "READ_ONLY": "false",
    "TITLE": "fix(x): 🐛 a",
    "OLD_TITLE": "",
    "AUTHOR": "someone",
    "BODY": "",
    "TYPE_LABELS": TYPE_LABELS,
    "NO_RELEASE": "docs, test, ci",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
    "PROMOTION_LABEL": "type: release",
    "INHERITED": "type: accessibility, type: security, type: deprecation, area:",
    "SHIPPED": "",
}


def open_pull(number, title, labels, head="fix/x", repo="owner/repo"):
    return {
        "number": number,
        "title": title,
        "body": "",
        "labels": [{"name": name} for name in labels],
        "user": {"login": "someone"},
        "head": {"ref": head, "repo": {"full_name": repo}},
    }


def closing(*labels):
    """The answer to the query for the issues a pull request closes: one issue with these labels,
    or none without any."""
    nodes = [{"name": name} for name in labels]
    issue = {"repository": {"nameWithOwner": "owner/repo"}, "labels": {"nodes": nodes}}
    issues = [issue] if labels else []
    return {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": issues}}}}}


def label_routes(current=(), pulls=(), issue_labels=(), remove=None):
    """The fake gh's answers for the labels step: pull request 7's labels on an event, the open
    pull requests on a schedule, the issues each closes, and every label existing. remove answers
    a label's removal, which succeeds by default."""
    return [
        route(r"^repos/owner/repo$", {"has_pull_requests": True}),
        route(r"/issues/7/labels$", [{"name": name} for name in current]),
        route(r"/pulls\?state=open", [list(pulls)]),
        route(r"/pulls\?state=closed", []),
        route(r"^repos/owner/repo/labels/", {}),
        route(r"^graphql$", closing(*issue_labels), method="POST"),
        remove or route(r"/issues/\d+/labels/", method="DELETE"),
        route(r"/issues/\d+/labels$", method="POST"),
    ]


def changed(result):
    """The labels the step added and removed, by pull request number."""
    added, removed = {}, {}
    for args in result.calls:
        method = args[args.index("-X") + 1] if "-X" in args else "GET"
        path = next((a for a in args if a.startswith("repos/")), "")
        if method == "POST":
            number = path.split("/")[4]
            names = (a.split("=", 1)[1] for a in args if a.startswith("labels[]="))
            added.setdefault(number, set()).update(names)
        elif method == "DELETE":
            number, label = path.split("/")[4], path.split("/")[6]
            removed.setdefault(number, set()).add(urllib.parse.unquote(label))
    return added, removed


@needs_yq
class TitleSwaps(unittest.TestCase):
    """A title's type label goes once the title names another type, whichever run sees it."""

    def setUp(self):
        self.script, _ = step("pull-request-triage.yml", "pr-labels", "Label by the title")

    def test_a_scheduled_run_swaps_the_type_label_of_a_retitled_pull_request(self):
        # A fork's pull request retitled from feat to fix: its own run could not write.
        pull = open_pull(7, "fix(x): 🐛 a", ["type: feature", "semver: minor"], repo="someone/repo")
        routes = label_routes(pulls=[pull])
        result = run(self.script, {**LABEL_ENV, "EVENT": "schedule"}, routes)
        self.assertEqual(result.code, 0, result.log)
        added, removed = changed(result)
        self.assertEqual(added["7"], {"type: bug", "semver: patch"})
        self.assertEqual(removed["7"], {"type: feature", "semver: minor"})

    def test_an_event_without_the_old_title_still_swaps_the_type_label(self):
        # The edited run was cancelled by the push after it, which carries no old title.
        current = ["type: feature", "semver: minor"]
        result = run(self.script, LABEL_ENV, label_routes(current=current))
        self.assertEqual(result.code, 0, result.log)
        added, removed = changed(result)
        self.assertEqual(added["7"], {"type: bug", "semver: patch"})
        self.assertEqual(removed["7"], {"type: feature", "semver: minor"})

    def test_a_type_label_an_issue_or_the_author_adds_stays(self):
        # 'type: security' by hand, though this caller takes it from no issue, and
        # 'type: performance' from the issue it closes, which this run cannot read.
        current = ["type: bug", "semver: patch", "type: security", "type: performance"]
        env = {**LABEL_ENV, "INHERITED": "type: performance"}
        unreadable = route(
            r"^graphql$", method="POST", status=1, stderr="gh: Server Error (HTTP 502)"
        )
        routes = [unreadable, *label_routes(current=current)]
        result = run(self.script, env, routes)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(changed(result), ({}, {}))


@needs_yq
class BreakingFooters(unittest.TestCase):
    """A 'BREAKING CHANGE:' footer in the description takes 'semver: major', read as Pull Request
    Checks reads it, so one in an HTML comment or a code fence counts for nothing."""

    def setUp(self):
        self.script, _ = step("pull-request-triage.yml", "pr-labels", "Label by the title")

    def added(self, body):
        result = run(self.script, {**LABEL_ENV, "BODY": body}, label_routes())
        self.assertEqual(result.code, 0, result.log)
        return changed(result)[0]["7"]

    def test_a_footer_counts_only_where_a_reader_sees_it(self):
        footer = "BREAKING CHANGE: the foo input is renamed to bar"
        self.assertEqual(self.added(f"Why.\n\n{footer}"), {"type: bug", "semver: major"})
        for body in (f"Why.\n\n<!--\n{footer}\n-->", f"Why.\n\n```text\n{footer}\n```"):
            with self.subTest(body=body):
                self.assertEqual(self.added(body), {"type: bug", "semver: patch"})

    def test_an_opener_inside_a_line_hides_a_footer_only_up_to_a_close_in_its_paragraph(self):
        footer = "BREAKING CHANGE: the foo input is renamed to bar"
        # With no '-->' after it, or one only past a blank line, which ends its paragraph, the
        # '<!--' is text, and the footer shows.
        for body in (f"Why `<!--` matters.\n\n{footer}", f"Why <!-- a note\n\n{footer}\n-->"):
            with self.subTest(body=body):
                self.assertEqual(self.added(body), {"type: bug", "semver: major"})
        # A '-->' on a later line of its paragraph makes it a comment, which hides the footer.
        hidden = f"Why <!-- a note\n{footer}\n-->"
        self.assertEqual(self.added(hidden), {"type: bug", "semver: patch"})

    def test_a_body_of_unclosed_comment_openers_labels_fast(self):
        # Were each '<!--' to read ahead for its '-->', 10,000 of them would take seconds.
        for openers in ("<!--" * 10_000, "<!--\n" * 10_000, "a <!--" * 10_000, "a <!--\n" * 10_000):
            with self.subTest(openers=openers[:12]):
                start = time.monotonic()
                self.assertEqual(self.added("Why.\n\n" + openers), {"type: bug", "semver: patch"})
                self.assertLess(time.monotonic() - start, 1)


@needs_yq
class Deprecations(unittest.TestCase):
    """'type: deprecation' takes 'semver: minor' whatever the title's type, whether the pull request
    carries it or takes it from an issue it closes. Only a breaking change takes more."""

    def setUp(self):
        self.script, _ = step("pull-request-triage.yml", "pr-labels", "Label by the title")

    def added(self, title, current=(), issue_labels=()):
        """The labels the step adds to pull request 7 with this title, carrying these labels and
        closing an issue that carries those."""
        routes = label_routes(current=current, issue_labels=issue_labels)
        result = run(self.script, {**LABEL_ENV, "TITLE": title}, routes)
        self.assertEqual(result.code, 0, result.log)
        return changed(result)[0]["7"]

    def test_a_fix_carrying_a_deprecation_takes_minor(self):
        added = self.added("fix(x): 🐛 a", current=["type: deprecation"])
        self.assertEqual(added, {"type: bug", "semver: minor"})

    def test_a_docs_title_closing_a_deprecation_issue_takes_minor(self):
        # A docs title alone takes 'semver: none'; the deprecation it inherits outranks that.
        added = self.added("docs(x): 📝 a", issue_labels=["type: deprecation"])
        self.assertEqual(added, {"type: deprecation", "semver: minor"})

    def test_a_breaking_fix_carrying_a_deprecation_takes_major(self):
        added = self.added("fix(x)!: 🐛 a", current=["type: deprecation"])
        self.assertEqual(added, {"type: bug", "semver: major"})


@needs_yq
class ClosingIssues(unittest.TestCase):
    """A pull request takes each label inherited-labels names from the issues it closes, where an
    entry that ends in a colon takes every label that starts with it."""

    def test_an_issue_gives_its_area_and_security_labels_and_no_other(self):
        # 'type: security' is also the label a security title sets, yet it comes from the issue
        # beside the fix title's own type label.
        script, _ = step("pull-request-triage.yml", "pr-labels", "Label by the title")
        issue_labels = ["area: forms", "type: security", "priority: high"]
        result = run(script, LABEL_ENV, label_routes(issue_labels=issue_labels))
        self.assertEqual(result.code, 0, result.log)
        added = changed(result)[0]["7"]
        self.assertEqual(added, {"type: bug", "semver: patch", "area: forms", "type: security"})


SIZE_ENV = {
    "REPOSITORY": "owner/repo",
    "EVENT": "pull_request",
    "NUMBER": "7",
    "HEAD_REF": "feat/x",
    "HEAD_REPOSITORY": "owner/repo",
    "READ_ONLY": "false",
    "LOCKFILES": "package-lock.json",
    "LONG_LIVED": "Experimental, Development, Preview, Release",
    "SMALL_AT": "10",
    "MEDIUM_AT": "50",
    "LARGE_AT": "200",
    "EXTRA_LARGE_ABOVE": "1000",
    "FAIL_ON_EXTRA_LARGE": "false",
    "LABELS": "size: extra small, size: small, size: medium, size: large, size: extra large",
}


def changed_file(name, lines, status="added"):
    return {"filename": name, "status": status, "additions": lines, "deletions": 0}


def git(folder, *args):
    """git in folder, with an identity and no global settings."""
    env = {
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "HOME": str(folder),
        "PATH": os.environ["PATH"],
    }
    return subprocess.run(
        ["git", *args], cwd=folder, env=env, check=True, capture_output=True, text=True
    ).stdout


class SizeStep(unittest.TestCase):
    """Runs the size step in a checkout of its own, with the fake gh serving pull request 7's
    files and labels."""

    def setUp(self):
        self.script, _ = step("pull-request-triage.yml", "pr-size", "Count and label")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.origin = self.folder / "origin"
        self.origin.mkdir()
        git(self.origin, "init", "-q", "--object-format=sha256", "-b", "main")
        git(self.origin, "commit", "-q", "--allow-empty", "-m", "start")
        # As a run checks it out: the default branch alone, one commit deep.
        git(self.folder, "clone", "-q", "--depth=1", f"file://{self.origin}", "checkout")
        self.checkout = self.folder / "checkout"

    def size(self, files, current=(), routes=(), **env):
        routes = [
            *routes,
            route(r"/pulls/7/files", [list(files)]),
            route(r"/pulls/7$", {"labels": [{"name": name} for name in current]}),
            route(r"^repos/owner/repo/labels/", {}),
            route(r"/issues/\d+/labels/", method="DELETE"),
            route(r"/issues/\d+/labels$", method="POST"),
        ]
        return run(self.script, {**SIZE_ENV, **env}, routes, cwd=self.checkout)


@needs_yq
class ForkPromotions(SizeStep):
    """A fork's branch named like a long-lived branch is a topic branch, as on the schedule."""

    def test_a_fork_s_development_branch_is_sized(self):
        fork = dict(HEAD_REF="Development", HEAD_REPOSITORY="someone/repo", READ_ONLY="true")
        result = self.size([changed_file("a.py", 1500)], FAIL_ON_EXTRA_LARGE="true", **fork)
        self.assertEqual(result.code, 1, result.log)
        self.assertIn("::error title=Pull request size::1500 counted lines", result.log)
        self.assertEqual(result.outputs, "label=size: extra large\n")

    def test_this_repository_s_development_branch_is_a_promotion(self):
        result = self.size([changed_file("a.py", 1500)], HEAD_REF="Development")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("A promotion from Development carries changes already reviewed", result.log)
        self.assertEqual(result.outputs, "label=\n")

    def test_a_fork_s_development_branch_is_labeled_by_its_title(self):
        script, _ = step("pull-request-triage.yml", "pr-labels", "Label by the title")
        fork = dict(HEAD_REF="Development", HEAD_REPOSITORY="someone/repo", READ_ONLY="true")
        env = {**LABEL_ENV, "TITLE": "feat(x): ✨ a", **fork}
        result = run(script, env, label_routes())
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("Wants ['semver: minor', 'type: feature']", result.log)
        self.assertNotIn("type: release", result.log)


@needs_yq
class BackMerges(SizeStep):
    """A back-merge, from chore/back-merge-<x>-<y>-<z> in this repository, brings the release
    branch's reviewed changes back down after a hotfix: like a promotion, it is not sized and takes
    only the promotion label. A fork's branch of that name, or a branch named otherwise, is a topic
    branch."""

    HEAD = "chore/back-merge-1-4-1"
    TOPICS = (
        {"HEAD_REPOSITORY": "someone/repo", "READ_ONLY": "true"},
        {"HEAD_REF": "chore/back-merge-1-4"},
    )

    def setUp(self):
        super().setUp()
        self.labels, _ = step("pull-request-triage.yml", "pr-labels", "Label by the title")

    def test_a_back_merge_is_not_sized(self):
        files = [changed_file("a.py", 1500)]
        result = self.size(files, HEAD_REF=self.HEAD, FAIL_ON_EXTRA_LARGE="true")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            f"A back-merge from {self.HEAD} carries changes already reviewed, so it is not sized.",
            result.log,
        )
        self.assertEqual(result.outputs, "label=\n")
        self.assertEqual(changed(result), ({}, {}))
        self.assertEqual(
            result.summary,
            "### ➖ Size label: back-merge, not sized\n\n"
            f"[#7](https://github.com/owner/repo/pull/7) comes from `{self.HEAD}`, a back-merge "
            "branch of this repository, which brings the release branch's changes, already "
            "reviewed, back down: it is not sized.\n",
        )
        for env in self.TOPICS:
            with self.subTest(env=env):
                result = self.size(
                    files, **{"HEAD_REF": self.HEAD, **env}, FAIL_ON_EXTRA_LARGE="true"
                )
                self.assertEqual(result.code, 1, result.log)
                self.assertEqual(result.outputs, "label=size: extra large\n")

    def test_a_back_merge_takes_only_the_promotion_label(self):
        result = run(self.labels, {**LABEL_ENV, "HEAD_REF": self.HEAD}, label_routes())
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            f"A back-merge from {self.HEAD} brings back pull requests already labeled, so it takes "
            "only the promotion label.",
            result.log,
        )
        self.assertEqual(changed(result), ({"7": {"type: release"}}, {}))
        for env in self.TOPICS:
            with self.subTest(env=env):
                result = run(
                    self.labels, {**LABEL_ENV, "HEAD_REF": self.HEAD, **env}, label_routes()
                )
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("Wants ['semver: patch', 'type: bug']", result.log)
                self.assertNotIn("type: release", result.log)

    def test_a_scheduled_run_passes_over_a_back_merge_as_it_does_a_promotion(self):
        head = {"ref": self.HEAD, "sha": "f" * 64, "repo": {"full_name": "owner/repo"}}
        pulls = route(r"/pulls\?state=open", [[{"number": 7, "labels": [], "head": head}]])
        on = route(r"^repos/owner/repo$", {"has_pull_requests": True})
        result = self.size([], routes=[on, pulls], EVENT="schedule")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(f"#7: a back-merge from {self.HEAD}, not sized.", result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ➖ Size label: no open pull request to size\n\nEvery open pull request is a "
                "back-merge, which carries changes already reviewed, so none is sized.\n"
            ),
            result.summary,
        )
        self.assertIn(
            "- **Open pull requests:** 0 sized, 0 relabeled; back-merges, not sized: "
            "[#7](https://github.com/owner/repo/pull/7)\n",
            result.summary,
        )
        back_merge = open_pull(7, "fix(x): 🐛 a", [], head=self.HEAD)
        fork = open_pull(8, "fix(x): 🐛 a", [], head=self.HEAD, repo="someone/repo")
        routes = label_routes(pulls=[back_merge, fork])
        result = run(self.labels, {**LABEL_ENV, "EVENT": "schedule"}, routes)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            changed(result)[0], {"7": {"type: release"}, "8": {"type: bug", "semver: patch"}}
        )


class PrivateGit(http.server.BaseHTTPRequestHandler):
    """Serves the repositories in server.root over git's smart HTTP as GitHub serves a private
    one: only to x-access-token with server.token."""

    def do_GET(self):
        token = base64.b64encode(f"x-access-token:{self.server.token}".encode()).decode()
        if self.headers.get("Authorization") != f"Basic {token}":
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="GitHub"')
            self.end_headers()
            return
        path, _, query = self.path.partition("?")
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        cgi = {
            "PATH": os.environ["PATH"],
            "GIT_PROJECT_ROOT": str(self.server.root),
            "GIT_HTTP_EXPORT_ALL": "1",
            "REQUEST_METHOD": self.command,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "CONTENT_LENGTH": str(len(body)),
            "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
            "HTTP_GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
        }
        out = subprocess.run(
            ["git", "http-backend"], input=body, env=cgi, capture_output=True, check=True
        ).stdout
        head, _, content = out.partition(b"\r\n\r\n")
        headers = [line.split(": ", 1) for line in head.decode().split("\r\n") if line]
        self.send_response(next((int(v[:3]) for k, v in headers if k == "Status"), 200))
        for name, value in headers:
            if name != "Status":
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)

    do_POST = do_GET

    def log_message(self, *args):
        pass


@needs_yq
class ScheduledAttributes(SizeStep):
    """On a schedule, the checkout is the default branch, but a pull request's own .gitattributes
    says which of its files are generated."""

    def marks_its_own_files(self):
        """A branch on origin that marks gen/ generated and adds 500 lines there. Returns its
        head commit."""
        git(self.origin, "switch", "-q", "-c", "feat/gen")
        Path(self.origin, ".gitattributes").write_text("gen/** linguist-generated\n")
        Path(self.origin, "gen").mkdir()
        Path(self.origin, "gen", "data.txt").write_text("x\n" * 500)
        git(self.origin, "add", ".")
        git(self.origin, "commit", "-q", "-m", "feat: generated data")
        return git(self.origin, "rev-parse", "HEAD").strip()

    def sweep(self, head, *routes, files=None, **env):
        head = {"ref": "feat/gen", "sha": head, "repo": {"full_name": "owner/repo"}}
        pull = {"number": 7, "labels": [], "head": head}
        routes = [
            *routes,
            route(r"^repos/owner/repo$", {"has_pull_requests": True}),
            route(r"/pulls\?state=open", [[pull]]),
        ]
        files = files or [changed_file(".gitattributes", 1), changed_file("gen/data.txt", 500)]
        return self.size(files, routes=routes, EVENT="schedule", **env)

    def test_a_pull_request_s_own_attributes_leave_its_generated_files_out(self):
        result = self.sweep(self.marks_its_own_files())
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(changed(result)[0], {"7": {"size: extra small"}})

    def test_the_schedule_reads_the_merge_the_pull_request_s_own_run_checks_out(self):
        # The pull request adds 500 lines in gen/ and 500 in vendor/, which it marks generated.
        # The base marks gen/ generated after it branched. Only the merge, which the pull
        # request's own run checks out, holds both marks: not its head, nor the default branch.
        git(self.origin, "switch", "-q", "-c", "feat/gen")
        Path(self.origin, "gen").mkdir()
        Path(self.origin, "gen", "data.txt").write_text("x\n" * 500)
        Path(self.origin, "vendor").mkdir()
        Path(self.origin, "vendor", ".gitattributes").write_text("* linguist-generated\n")
        Path(self.origin, "vendor", "lib.js").write_text("x\n" * 500)
        git(self.origin, "add", ".")
        git(self.origin, "commit", "-q", "-m", "feat: generated data")
        head = git(self.origin, "rev-parse", "HEAD").strip()
        git(self.origin, "switch", "-q", "main")
        Path(self.origin, ".gitattributes").write_text("gen/** linguist-generated\n")
        git(self.origin, "add", ".")
        git(self.origin, "commit", "-q", "-m", "ci: mark gen generated")
        # GitHub keeps the merge of the head into the base at refs/pull/7/merge.
        git(self.origin, "switch", "-q", "--detach")
        git(self.origin, "merge", "-q", "--no-edit", head)
        git(self.origin, "update-ref", "refs/pull/7/merge", "HEAD")
        git(self.origin, "switch", "-q", "main")
        files = [
            changed_file("gen/data.txt", 500),
            changed_file("vendor/.gitattributes", 1),
            changed_file("vendor/lib.js", 500),
        ]
        # The pull request's own run checks out the merge, a scheduled one the default branch.
        git(self.checkout, "fetch", "-q", "--depth=1", "origin", "refs/pull/7/merge")
        git(self.checkout, "checkout", "-q", "FETCH_HEAD")
        own = self.size(files)
        git(self.checkout, "fetch", "-q", "--depth=1", "origin", "main")
        git(self.checkout, "checkout", "-q", "FETCH_HEAD")
        scheduled = self.sweep(head, files=files)
        self.assertEqual((own.code, scheduled.code), (0, 0), own.log + scheduled.log)
        self.assertEqual(changed(own)[0], {"7": {"size: extra small"}})
        self.assertEqual(changed(scheduled)[0], changed(own)[0])

    def test_a_private_repository_s_head_is_fetched_with_the_job_s_token(self):
        head = self.marks_its_own_files()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), PrivateGit)
        server.root, server.token = self.folder, "x"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/origin"
        git(self.checkout, "remote", "set-url", "origin", url)
        # gh answers git's call for a password with the job's token, and no one is there to type
        # one, as on a runner.
        credential = route(r"^$", "username=x-access-token\npassword=x\n")
        result = self.sweep(head, credential, GH_TOKEN="x", GIT_TERMINAL_PROMPT="0")
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(["auth", "git-credential", "get"], result.calls)
        self.assertNotIn("could not be fetched", result.log)
        self.assertEqual(changed(result)[0], {"7": {"size: extra small"}})

    def test_a_head_that_cannot_be_fetched_is_counted_by_the_checkout_s_attributes(self):
        self.marks_its_own_files()
        result = self.sweep("f" * 64)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "::notice title=Pull request size::The head of #7 could not be fetched", result.log
        )
        self.assertEqual(changed(result)[0], {"7": {"size: large"}})


GONE = "gh: Label does not exist (HTTP 404)"
FAILED = "gh: Server Error (HTTP 502)"


@needs_yq
class LabelsAlreadyGone(SizeStep):
    """Two runs on one pull request can race to remove a label: the second finds it gone, which
    is no failure. Any other failed removal still stops the job."""

    def removal(self, stderr):
        return route(r"/issues/\d+/labels/", method="DELETE", status=1, stderr=stderr)

    def test_the_size_label_another_run_removed_is_no_failure(self):
        files = [changed_file("a.py", 3)]
        result = self.size(files, ["size: small"], routes=[self.removal(GONE)])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(changed(result)[0], {"7": {"size: extra small"}})
        result = self.size(files, ["size: small"], routes=[self.removal(FAILED)])
        self.assertEqual(result.code, 1)
        removal = "repos/owner/repo/issues/7/labels/size%3A%20small"
        self.assertIn(f"gh api DELETE {removal} failed: {FAILED}", result.log)

    def test_a_type_or_semver_label_another_run_removed_is_no_failure(self):
        script, _ = step("pull-request-triage.yml", "pr-labels", "Label by the title")
        current = ["type: feature", "semver: minor"]
        result = run(script, LABEL_ENV, label_routes(current, remove=self.removal(GONE)))
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(changed(result)[0], {"7": {"type: bug", "semver: patch"}})
        result = run(script, LABEL_ENV, label_routes(current, remove=self.removal(FAILED)))
        self.assertEqual(result.code, 1)
        removal = "repos/owner/repo/issues/7/labels/semver%3A%20minor"
        self.assertIn(f"gh api DELETE {removal} failed: {FAILED}", result.log)


@needs_yq
class ScriptSource(unittest.TestCase):
    """Release Preview runs the release script from the commit the run resolved this workflow to,
    as the run's referenced workflows list it."""

    OWN = "someone/app " + "a" * 64
    SHARED = "tannergolden/.github " + "b" * 64
    REFUSED = (
        "::error title=Release preview::The run does not name one triage workflow to run the "
        "release script of"
    )

    def setUp(self):
        self.script, _ = step(
            "pull-request-triage.yml", "release-preview", "Find the commit this workflow runs from"
        )

    def source(self, *entries):
        """The step, for a run whose referenced workflows of this name give these entries."""
        routes = [route(r"/actions/runs/5$", referenced("pull-request-triage.yml", *entries))]
        return run(self.script, {"REPOSITORY": "someone/app", "RUN_ID": "5"}, routes)

    def test_the_caller_s_own_file_of_the_same_name_is_passed_over(self):
        result = self.source(self.OWN, self.SHARED)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.outputs, f"repository=tannergolden/.github\nsha={'b' * 64}\n")

    def test_one_entry_is_taken_and_any_other_choice_is_refused(self):
        self.assertEqual(self.source(self.OWN).outputs, f"repository=someone/app\nsha={'a' * 64}\n")
        other, own_again = "other/tools " + "c" * 64, "someone/app " + "d" * 64
        for entries in ((), (self.SHARED, other), (self.OWN, own_again)):
            with self.subTest(entries=entries):
                result = self.source(*entries)
                self.assertEqual(result.code, 1)
                # Every entry, sorted as the filter's unique sorts them, on the one line an
                # annotation shows.
                listed = ", ".join(sorted(entries)) or "none"
                self.assertIn(f"{self.REFUSED}: {listed}.\n", result.log)


@needs_yq
class Inputs(unittest.TestCase):
    def test_the_step_passes_the_shipped_paths_input(self):
        _, env = label_script()
        self.assertEqual(env["SHIPPED"], "${{ inputs.shipped-paths }}")
        inputs = workflow()["on"]["workflow_call"]["inputs"]
        self.assertEqual(inputs["shipped-paths"]["default"], "")


if __name__ == "__main__":
    unittest.main()
