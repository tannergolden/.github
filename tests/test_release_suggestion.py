"""release-suggestion.py: the issue that names the next step of a release, from the first promotion
to the published release, a hotfix and a failed run included."""

import importlib.util
import re
import sys
import unittest
import urllib.parse
from pathlib import Path

from fake_gh import git, method_of, needs_yq, route, run, step
from release_repository import LONG_LIVED, Repository, date
from test_forms import misfiled, wrapped
from workflow_files import Context, read, runs

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = "release-suggestion.yml"
SCRIPT = ROOT / ".github" / "scripts" / "release-suggestion.py"
spec = importlib.util.spec_from_file_location("release_suggestion", SCRIPT)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

HOUR, DAY = 60 * 60, 24 * 60 * 60
# A line of a Validation section, as Pull Request Checks reads one.
ITEM = re.compile(r"- (?:Pass on `[0-9a-f]{7}`|Pending): \S.*")


@needs_yq
class Job(Repository, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = read(ROOT / ".github" / "workflows" / WORKFLOW)
        cls.job = cls.workflow["jobs"]["suggest"]
        script, cls.step_env = step(WORKFLOW, "suggest", "Name the next step of the release")
        cls.script = script.replace(
            "python3 -I .release-workflow/.github/scripts/release-suggestion.py",
            f"{sys.executable} -I {SCRIPT}",
        ).replace('NOW="$(date +%s)" ', "")

    def setUp(self):
        super().setUp()
        self.issues, self.said, self.runs, self.notes = [], [], 0, {}
        self.admins = {"ada"}
        self.checks, self.again = {}, []
        self.about = {"owner": {"login": "ada", "type": "User"}, "has_issues": True}

    def now(self, later=0):
        """The time of the last commit, and LATER seconds more."""
        return 1_790_000_000 + self.clock + later

    def monday(self):
        """Noon on the first Monday after the day of the last commit."""
        days = self.now() // DAY + 1
        return (days + (4 - days) % 7) * DAY + 12 * HOUR

    def suggest(self, event="schedule", branch="Development", now=None, routes=(), commit=""):
        """Runs the step over a clone of the repository, and does to the issues what it asks."""
        self.runs += 1
        clone = self.clone.with_name(f"clone-{self.runs}")
        git(clone.parent, "clone", "-q", str(self.origin), clone.name)
        listed = self.pulls[::-1]
        into = [pull for pull in listed if pull["base"]["ref"] == "Preview"]
        by_state = {
            state: [issue for issue in self.issues[::-1] if issue["state"] == state]
            for state in ("open", "closed")
        }
        result = run(
            self.script,
            {
                "REPOSITORY": "owner/repo",
                "EVENT": event,
                "BRANCH": branch,
                "COMMIT": commit or self.git("rev-parse", branch).strip(),
                "LONG_LIVED": LONG_LIVED,
                "DEVELOPMENT_BRANCH": "Development",
                "PRERELEASE_BRANCH": "Preview",
                "RELEASE_BRANCH": "Release",
                "NOW": str(self.monday() if now is None else now),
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
                *(
                    route(
                        rf"/pulls\?state=open&base={base}&",
                        [pull for pull in self.opened if pull["base"]["ref"] == base],
                    )
                    for base in ("Preview", "Release")
                ),
                *(
                    route(rf"/commits/{commit}/check-runs", {"check_runs": checks})
                    for commit, checks in self.checks.items()
                ),
                route(r"/actions/jobs/\d+/rerun$", {}, method="POST"),
                route(r"/pulls\?state=closed.*&page=1$", listed),
                route(r"/pulls\?state=all&base=Preview&head=owner%3ADevelopment&", into),
                *self.label_events(),
                *(
                    route(
                        rf"/releases/tags/{re.escape(name)}$",
                        {"id": number, "body": self.notes.get(name, "What changed"), "assets": []},
                    )
                    for number, name in enumerate(sorted(self.published), 1)
                ),
                route(r"/releases/\d+$", {}, method="PATCH"),
                *(
                    route(rf"/issues/{issue['number']}$", issue)
                    for issue in self.issues
                    if issue.get("closed_by")
                ),
                route(r"graphql$", self.closer(), method="POST"),
                *(
                    route(rf"/collaborators/{name}/permission$", {"permission": "admin"})
                    for name in self.admins
                ),
                route(r"/collaborators/\w+/permission$", {"permission": "write"}),
                route(r"/releases/tags/", status=1, stderr="gh: Not Found (HTTP 404)"),
                route(r"/commits/\w+/pulls", []),
                *(route(rf"/issues\?state={state}&", found) for state, found in by_state.items()),
                route(r"/labels/", {}),
                route(r"/issue-types$", [{"name": "Bug"}, {"name": "Feature"}]),
                route(r"/issues$", {"number": 40 + len(self.issues)}, method="POST"),
                route(r"/issues/\d+", {}, method="PATCH"),
                route(r"/issues/\d+/(comments|labels)$", {}, method="POST"),
                route(r"repos/owner/repo$", self.about),
            ],
            cwd=clone,
        )
        for call in result.calls:
            path = next((a for a in call if a.startswith("repos/")), "")
            fields = [
                a.partition("=")[::2]
                for flag, a in zip(call, call[1:], strict=False)
                if flag == "-f"
            ]
            if method_of(call[1:]) == "GET":
                continue
            if "/releases/" in path:
                name = sorted(self.published)[int(path.rpartition("/")[2]) - 1]
                self.notes[name] = dict(fields)["body"]
                continue
            if path.endswith("/rerun"):
                self.again.append(path)
                continue
            if path.endswith("/labels") or "graphql" in call:
                continue
            if path.endswith("/issues"):
                more = {"number": 40 + len(self.issues), "state": "open", "closed_at": None}
                self.issues.append({**more, "sent": fields, **dict(fields)})
                continue
            issue = next(i for i in self.issues if f"/{i['number']}" in path)
            if path.endswith("/comments"):
                self.said.append(dict(fields)["body"])
                continue
            issue.update(fields)
            if dict(fields).get("state") == "closed":
                issue["closed_at"] = issue["closed_at"] or date(self.now())
            if dict(fields).get("state") == "open":
                issue["closed_at"] = None
        return result

    def close(self, by="ada", closer=None):
        """A person closes the open issue, or CLOSER does, as a pull request does as it merges."""
        self.issue.update(
            state="closed", closed_at=date(self.now()), closed_by={"login": by}, closer=closer
        )

    def closer(self):
        """What GitHub's GraphQL gives of the last issue a person closed."""
        found = [issue.get("closer") for issue in self.issues if issue.get("closed_by")]
        nodes = [{"closer": found[-1] if found else None}]
        return {"data": {"repository": {"issue": {"timelineItems": {"nodes": nodes}}}}}

    def promotion(self, says):
        """An open promotion of Preview into Release, whose Next version ended as SAYS."""
        commit = self.git("rev-parse", "Preview").strip()
        head = {"ref": "Preview", "sha": commit, "repo": {"full_name": "owner/repo"}}
        self.opened = [{"number": 9, "base": {"ref": "Release"}, "head": head, "labels": []}]
        names = (("Next version", says), ("Semver label", "failure"), ("Next version", None))
        self.checks[commit] = [
            {
                "id": 70 + n,
                "name": f"pull-request-triage / {name}",
                "conclusion": conclusion,
                "app": {"slug": "github-actions"},
            }
            for n, (name, conclusion) in enumerate(names)
        ]
        self.again = []

    def skipped(self):
        """A candidate whose issue an administrator closed."""
        self.begin()
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.1.1-rc.1")
        self.names("✨ Release `v0.1.1`: `v0.1.1-rc.1` waits in `Preview`", "push", "Preview")
        self.close()
        return self.names(None, "issues")

    @property
    def issue(self):
        found = [issue for issue in self.issues if issue["state"] == "open"]
        self.assertLessEqual(len(found), 1)
        return found[0] if found else None

    def names(self, title, *args, **kwargs):
        """Checks that the run leaves an open issue of this title, or none where it is None."""
        result = self.suggest(*args, **kwargs)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(self.issue and self.issue["title"], title, result.summary)
        for each in self.issues:
            self.assertEqual(misfiled("Feature-Request.yml", each["body"]), [])
            self.assertEqual(wrapped(each["body"]), [])
        self.assertEqual([line for said in self.said for line in wrapped(said)], [])
        return result

    def filled(self, base, head):
        """What the issue's link for this pull request fills in, as GitHub reads it."""
        found = re.search(rf"\]\((\S+/compare/{base}\.\.\.{head}\?\S+)\)", self.issue["body"])
        self.assertLess(len(found[1]), 8000)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(found[1]).query)
        self.assertEqual((query.pop("quick_pull"), query.pop("assignees")), (["1"], ["ada"]))
        self.assertEqual(set(query), {"title", "body"})
        body = query["body"][0]
        self.assertEqual(
            re.findall(r"^## \S+ (.+)$", body, re.M),
            ["Summary", "Linked Work", "Validation", "Risk & Rollback"],
        )
        validation = body.partition("Validation\n\n")[2].partition("\n\n## ")[0]
        *items, unsure = [line for line in validation.splitlines() if line]
        self.assertTrue(items and all(map(ITEM.fullmatch, items)), items)
        self.assertRegex(unsure, r"^Not verified: \S")
        self.assertIn(f"\n\n#{self.issue['number']} names each step of this release.\n", body)
        return query["title"][0], body

    def begin(self):
        """A first release, so the repository offers the next ones."""
        self.topic("minor", "feat(x): ✨ first")
        self.merge("Development", "Preview")
        self.tag("v0.1.0-rc.1")
        self.merge("Preview", "Release")
        self.tag("v0.1.0")

    def waiting(self, count, label="patch"):
        for _ in range(count):
            self.topic(label)

    def test_these_tests_set_what_the_step_reads(self):
        read_here = set(re.findall(r'env\["(\w+)"\]', SCRIPT.read_text(encoding="utf-8")))
        self.assertEqual((set(self.step_env) - {"GH_TOKEN"}) | {"NOW"}, read_here)

    def test_a_release_from_the_offer_to_the_end(self):
        self.begin()
        self.waiting(4)
        self.topic("none", "docs: 📝 a", {"docs/a.md": "a"})
        self.names(None)
        self.topic("minor", "feat(x): ✨ last")
        self.names(None, now=self.monday() + DAY)
        self.names(None, "push")
        self.names("✨ Release `v0.2.0`: 6 changes wait in `Development`")
        sent = self.issue["sent"]
        self.assertEqual(
            [value for name, value in sent if name in ("labels[]", "assignees[]", "type")],
            ["priority: medium", "status: ready", "ada", "Feature"],
        )
        title, body = self.filled("Preview", "Development")
        self.assertEqual(title, "chore(promotion): 🚀 promote Development to Preview")
        self.assertIn("holds 6 changes that `Preview` does not", body)
        self.assertIn("Its pull requests: #4, #5, #6, #7, #8, #9.", body)
        # The issue follows what merges, without a word, and stays as it is while a release runs.
        self.topic("patch")
        self.names("✨ Release `v0.2.1`: 7 changes wait in `Development`", "push")
        self.merge("Development", "Preview")
        result = self.names("✨ Release `v0.2.1`: 7 changes wait in `Development`", now=self.now())
        self.assertIn("### ⏸️ Release suggestion: a release is on its way\n", result.summary)
        self.assertEqual(self.said, [])

        self.tag("v0.2.1-rc.1")
        self.names("✨ Release `v0.2.1`: `v0.2.1-rc.1` waits in `Preview`", "push", "Preview")
        self.assertIn("`v0.2.1-rc.1` is published.", self.said[-1])
        title, body = self.filled("Release", "Preview")
        self.assertEqual(title, "chore(promotion): 🚀 promote Preview to Release")
        self.assertIn("releases it as `v0.2.1`, with the 7 changes merged since `v0.1.0`.", body)
        tip = self.git("rev-parse", "Preview")[:7]
        self.assertIn(f"\n- Pass on `{tip}`: the candidate `v0.2.1-rc.1`, built,", body)
        # What merges meanwhile can go along, with a candidate of its own.
        self.assertNotIn("more along first", self.issue["body"])
        self.topic("patch")
        self.names("✨ Release `v0.2.1`: `v0.2.1-rc.1` waits in `Preview`", "push")
        self.assertIn("**Or take 1 change more along first:**", self.issue["body"])
        self.assertIn(
            "publishes the candidate `v0.2.2-rc.1`", self.filled("Preview", "Development")[1]
        )

        self.merge("Preview", "Release")
        self.tag("v0.2.1")
        result = self.names(None, "push", "Release")
        self.assertRegex(
            self.said[-1], r"^\[`v0\.2\.1`\]\(\S+/releases/tag/v0\.2\.1\) is published"
        )
        self.assertEqual(self.issues[0]["state_reason"], "completed")
        self.assertIn("### ➖ Release suggestion: nothing to offer\n", result.summary)
        self.assertEqual(len(self.issues), 1)

    def test_nothing_is_offered_before_the_first_promotion_is_opened(self):
        self.waiting(9)
        result = self.names(None)
        self.assertIn("### ➖ Release suggestion: not started\n", result.summary)
        opened = route(r"/pulls\?state=all&", [{"number": 10}])
        self.names("✨ Release `v0.0.9`: 9 changes wait in `Development`", routes=[opened])
        self.assertIn("**Last release:** none yet", self.suggest(routes=[opened]).summary)

    def test_one_change_that_waited_four_weeks_is_enough(self):
        self.begin()
        self.topic("patch")
        self.names(None, now=self.monday() + 21 * DAY)
        self.names(
            "✨ Release `v0.1.1`: 1 change waits in `Development`", now=self.monday() + 28 * DAY
        )

    def test_a_run_by_hand_counts_as_monday_s(self):
        self.begin()
        self.waiting(5)
        self.names(None, now=self.monday() - DAY)
        self.names(
            "✨ Release `v0.1.5`: 5 changes wait in `Development`",
            "workflow_dispatch",
            now=self.monday() - DAY,
        )

    def test_a_security_fix_is_offered_at_once(self):
        self.begin()
        self.topic("patch")
        self.pulls[-1]["labels"].append({"name": "type: security"})
        self.names("✨ Release `v0.1.1`: 1 change waits in `Development`", "push")
        self.assertIn(("labels[]", "priority: high"), self.issue["sent"])
        self.assertIn("A security fix waits in `Development`", self.issue["body"])
        self.assertIn("I can't use it for my purpose without this", self.issue["body"])

    def test_closing_an_offer_puts_it_off(self):
        self.begin()
        self.waiting(5)
        self.names("✨ Release `v0.1.5`: 5 changes wait in `Development`")
        self.close()
        self.waiting(4)
        self.names(None)
        self.names(None, now=self.monday() + 60 * DAY)
        self.topic("patch")
        self.names("✨ Release `v0.1.10`: 10 changes wait in `Development`")
        self.close()
        self.topic("patch")
        self.pulls[-1]["labels"].append({"name": "type: security"})
        self.names("✨ Release `v0.1.11`: 11 changes wait in `Development`", "push")

    def test_closing_a_candidate_s_issue_skips_its_full_release(self):
        result = self.skipped()
        self.assertIn("- **Closed by hand:** #40, set aside\n", result.summary)
        mark = "<!-- release-suggestion: release v0.1.1-rc.1 closed -->\n"
        self.assertTrue(self.issues[0]["body"].startswith(mark))
        self.assertEqual(self.issues[0]["state_reason"], "not_planned")
        self.assertIn(
            "`ada` skipped this release. `v0.1.1-rc.1` stays a pre-release, and is never released "
            "as `v0.1.1`.",
            self.said[-1],
        )
        note = self.notes["v0.1.1-rc.1"]
        self.assertRegex(note, r"\n> Skipped by `ada` on \d+ September 2026: .* See \[#40\]\(")
        self.assertTrue(note.endswith("\n\nWhat changed"))
        # It is seen to once, and its changes go out with the next candidate, in its own issue.
        said = len(self.said)
        self.names(None)
        self.assertEqual(len(self.said), said)
        self.waiting(5)
        self.names("✨ Release `v0.1.6`: 5 changes wait in `Development`")
        self.assertEqual(self.issue["number"], 41)

    def test_the_check_on_an_open_promotion_runs_again_once_its_answer_changes(self):
        self.begin()
        self.topic("patch")
        self.merge("Development", "Preview")
        self.promotion("failure")
        self.suggest("push", "Preview", now=self.now(60))
        self.assertEqual(self.again, [])
        rerun = ["repos/owner/repo/actions/jobs/70/rerun"]
        # Its candidate is out, so it may merge now.
        self.tag("v0.1.1-rc.1")
        result = self.suggest("push", "Preview")
        self.assertEqual(self.again, rerun)
        self.assertIn("- **Checked again:** #9, since the answer has changed\n", result.summary)
        self.promotion("success")
        self.suggest()
        self.assertEqual(self.again, [])
        # A hotfix holds it back again.
        self.topic("patch", "fix(x): 🐛 urgent", {"src/b.js": "b"}, base="Release")
        self.tag("v0.1.2")
        self.suggest("push", "Release")
        self.assertEqual(self.again, rerun)

    def test_a_check_github_will_not_start_again_is_no_failure(self):
        self.begin()
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.1.1-rc.1")
        self.promotion("failure")
        no = route(r"/rerun$", method="POST", status=1, stderr="gh: already running (HTTP 403)")
        result = self.suggest("push", "Preview", routes=[no])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("Could not start Next version on #9: gh: already running", result.log)
        # A head pushed since the checkout, or one in a fork, is left to its own run.
        for head in ({"sha": "0" * 40}, {"repo": {"full_name": "eve/repo"}}, {"repo": None}):
            self.promotion("failure")
            self.opened[0]["head"].update(head)
            self.suggest()
            self.assertEqual(self.again, [])

    def test_reopening_the_issue_undoes_the_skip(self):
        self.skipped()
        self.promotion("success")
        self.suggest("issues")
        self.assertEqual(len(self.again), 1)
        self.promotion("failure")
        self.issues[0].update(state="open", closed_at=None)
        self.names("✨ Release `v0.1.1`: `v0.1.1-rc.1` waits in `Preview`", "issues")
        self.assertEqual(len(self.again), 1)
        self.assertNotIn(" closed -->", self.issue["body"])
        self.assertEqual(self.notes["v0.1.1-rc.1"], "What changed")

    def test_an_issue_reopened_too_late_closes_again(self):
        self.skipped()
        self.waiting(5)
        self.merge("Development", "Preview")
        self.tag("v0.1.6-rc.1")
        self.names("✨ Release `v0.1.6`: `v0.1.6-rc.1` waits in `Preview`", "push", "Preview")
        self.issues[0].update(state="open", closed_at=None)
        self.names("✨ Release `v0.1.6`: `v0.1.6-rc.1` waits in `Preview`", "issues")
        self.assertEqual(
            (self.issue["number"], self.said[-1]), (41, "#41 names the next step now.")
        )
        self.assertIn("Skipped by", self.notes["v0.1.1-rc.1"])

    def test_a_skipped_issue_reopened_beside_an_offer_wins(self):
        self.skipped()
        self.waiting(5)
        self.names("✨ Release `v0.1.6`: 5 changes wait in `Development`")
        self.issues[0].update(state="open", closed_at=None)
        self.suggest("issues")
        self.assertEqual(self.issue["number"], 40)

    def test_only_an_administrator_s_own_close_counts(self):
        self.begin()
        self.waiting(5)
        title = "✨ Release `v0.1.5`: 5 changes wait in `Development`"
        self.names(title)
        for close, said in (
            ({"by": "bob"}, "`bob` closed this, and only an administrator can"),
            ({"by": "stale[bot]"}, "`stale[bot]` closed this, and only an administrator can"),
            (
                {"closer": {"__typename": "PullRequest", "number": 9}},
                "#9 closed this as it merged, and only a person can",
            ),
            ({"closer": {"__typename": "Commit"}}, "A commit closed this as it merged"),
        ):
            with self.subTest(said):
                self.close(**close)
                result = self.names(title, "issues")
                self.assertIn(said, self.said[-1])
                self.assertIn("#40, opened again", result.summary)
                self.assertTrue(result.called("POST", "/issues/40/labels"))

    def test_an_issue_closed_while_its_candidate_is_built_skips_that_one(self):
        self.begin()
        self.waiting(5)
        self.suggest()
        self.topic("patch")
        self.merge("Development", "Preview")
        self.close()
        result = self.names(None, "issues", now=self.now(60))
        self.assertIn("a release is on its way", result.summary)
        self.assertIn("release v0.1.6-rc.1 closed", self.issues[0]["body"])
        self.tag("v0.1.6-rc.1")
        self.names(None, "push", "Preview")
        # A run GitHub dropped is made up for by the next one, though the candidate is out by then.
        self.issues[0]["body"] = self.issues[0]["body"].replace(
            "release v0.1.6-rc.1 closed", "promote v0.1.5-rc.1"
        )
        self.names(None)
        self.assertIn("release v0.1.6-rc.1 closed", self.issues[0]["body"])
        self.assertIn("Skipped by", self.notes["v0.1.6-rc.1"])

    def test_a_later_candidate_takes_the_place_of_one_that_waits(self):
        self.begin()
        for number, name in ((1, "v0.1.1-rc.1"), (2, "v0.1.2-rc.1")):
            self.topic("patch")
            self.merge("Development", "Preview")
            self.tag(name)
            self.names(
                f"✨ Release `v0.1.{number}`: `{name}` waits in `Preview`", "push", "Preview"
            )
        self.assertIn(
            "It takes the place of `v0.1.1-rc.1`, which is never released.", self.said[-1]
        )
        self.assertIn("\n> `v0.1.2-rc.1` takes its place.\n", self.notes["v0.1.1-rc.1"])
        self.assertNotIn("v0.1.2-rc.1", self.notes)

    def test_notes_github_keeps_a_workflow_from_are_no_failure(self):
        self.begin()
        self.topic("patch")
        self.merge("Development", "Preview")
        self.tag("v0.1.1-rc.1")
        self.suggest("push", "Preview")
        self.close()
        no = route(r"/releases/\d+$", method="PATCH", status=1, stderr="gh: Forbidden (HTTP 403)")
        result = self.suggest("issues", routes=[no])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("::warning title=Release suggestion::The notes of v0.1.1-rc.1", result.log)

    def test_a_hotfix_goes_back_first(self):
        self.begin()
        self.topic("minor", "feat(x): ✨ b")
        self.merge("Development", "Preview")
        self.tag("v0.2.0-rc.1")
        self.names("✨ Release `v0.2.0`: `v0.2.0-rc.1` waits in `Preview`", "push", "Preview")
        self.topic("patch", "fix(x): 🐛 urgent", {"src/b.js": "b"}, base="Release")
        self.tag("v0.1.1")
        self.names("✨ Bring `v0.1.1` back into `Development`", "push", "Release")
        self.assertIn("`v0.1.1` went out as a hotfix, and has to go back first.", self.said[-1])
        self.assertIn(
            "   git switch --no-track -c chore/back-merge-0-1-1 origin/Development\n",
            self.issue["body"],
        )
        title, _ = self.filled("Development", "chore%2Fback-merge-0-1-1")
        self.assertEqual(title, "chore(back-merge): 🪢 merge the v0.1.1 hotfix back")

        # The commands it gives do what they say.
        clone = self.origin.parent / "person"
        git(self.origin.parent, "clone", "-q", self.origin, "person")
        commands = re.search(r"```bash\n(.*?)```", self.issue["body"], re.S)[1]
        person = (
            "GIT_COMMITTER_NAME=a GIT_COMMITTER_EMAIL=a@example.com "
            "GIT_AUTHOR_NAME=a GIT_AUTHOR_EMAIL=a@example.com"
        )
        done = run(f"set -e; export {person}\n{commands}", {}, cwd=clone)
        self.assertEqual(done.code, 0, done.log)
        self.assertRegex(
            self.git("log", "-1", "--format=%B", "chore/back-merge-0-1-1"),
            r"^chore\(back-merge\): 🪢 merge the v0\.1\.1 hotfix back\n\n.*\n\nSigned-off-by: a <",
        )

        self.merge("chore/back-merge-0-1-1", "Development")
        self.names("✨ Release `v0.2.0`: the hotfix in `v0.1.1` waits in `Development`", "push")
        self.assertIn("`v0.2.0-rc.1` lacks the hotfix in `v0.1.1`", self.issue["body"])
        self.assertIn(
            "publishes the candidate `v0.2.0-rc.2`", self.filled("Preview", "Development")[1]
        )
        self.merge("Development", "Preview")
        self.tag("v0.2.0-rc.2")
        self.names("✨ Release `v0.2.0`: `v0.2.0-rc.2` waits in `Preview`", "push", "Preview")
        self.assertEqual(len(self.issues), 1)

    def test_a_hotfix_with_nothing_else_waiting_closes_its_issue(self):
        self.begin()
        self.topic("patch", "fix(x): 🐛 urgent", {"src/b.js": "b"}, base="Release")
        self.tag("v0.1.1")
        self.names("✨ Bring `v0.1.1` back into `Development`", "push", "Release")
        self.merge("Release", "Development")
        self.names(None, "push")
        self.assertEqual(self.said[-1], "`Development` holds `v0.1.1` again.")

    def test_a_run_that_published_nothing(self):
        self.begin()
        self.topic("patch")
        self.merge("Development", "Preview")
        self.names(None, now=self.now(HOUR))
        self.names("✨ Publish `v0.1.1-rc.1`, which no run has yet", "push", "Preview")
        self.assertIn("/actions?query=branch%3APreview)", self.issue["body"])
        # A fix that ships nothing, such as one to the build, is enough to offer it again.
        self.topic("none", "ci: 👷 a", {".github/a.yml": "a"})
        self.names(
            "✨ Release `v0.1.1`: 1 change waits in `Development`", "push", now=self.now(3 * HOUR)
        )
        self.assertIn(
            "The last promotion into `Preview` published no candidate.", self.issue["body"]
        )
        self.merge("Development", "Preview")
        self.tag("v0.1.1-rc.1")
        self.merge("Preview", "Release")
        self.names("✨ Publish `v0.1.1`, which no run has yet", "push", "Release")
        self.assertIn("correct it with a hotfix into `Release`", self.issue["body"])
        self.tag("v0.1.1")
        self.names(None, "push", "Release")

    def test_a_later_merge_waits_for_a_run_of_its_own(self):
        self.begin()
        self.topic("patch")
        self.merge("Development", "Preview")
        first = self.git("rev-parse", "Preview").strip()
        self.tag("v0.1.1-rc.1")
        self.topic("patch", "fix(x): 🐛 b", {"src/b.js": "b"})
        self.merge("Development", "Preview")
        result = self.suggest("push", "Preview", self.now(HOUR), commit=first)
        self.assertIn("Release suggestion: a release is on its way\n", result.summary)
        self.assertEqual(self.issues, [])
        self.names("✨ Publish `v0.1.2-rc.1`, which no run has yet", "push", "Preview")

    def test_with_issues_off_the_step_is_in_the_summary(self):
        self.about["has_issues"] = False
        self.begin()
        self.assertIn("nothing to offer", self.names(None).summary)
        self.waiting(5)
        result = self.names(None)
        self.assertIn("### ✅ Release suggestion: Release `v0.1.5`: 5 changes wait", result.summary)
        self.assertIn("/compare/Preview...Development?quick_pull=1&", result.summary)
        self.assertFalse(result.called("POST", "issues"))

    def test_what_a_repository_lacks_is_left_out(self):
        self.about["owner"] = {"login": "acme", "type": "Organization"}
        self.begin()
        self.waiting(5)
        gone = {"status": 1, "stderr": "gh: Not Found (HTTP 404)"}
        self.suggest(routes=[route(r"/labels/", **gone), route(r"/issue-types$", **gone)])
        self.assertEqual([name for name, _ in self.issue["sent"]], ["title", "body"])
        self.assertNotIn("&assignees=", self.issue["body"])

    def test_an_issue_that_says_it_already_is_left_alone(self):
        self.begin()
        self.waiting(5)
        self.suggest()
        self.issue["body"] = self.issue["body"].replace("\n", "\r\n")
        result = self.suggest()
        self.assertIn("up to date already", result.summary)
        self.assertFalse(result.called("PATCH", "issues"))

    def test_an_issue_of_another_workflow_or_person_is_not_its_own(self):
        self.begin()
        self.waiting(5)
        self.issues.append(
            {"number": 40, "state": "open", "title": "a", "body": "a", "closed_at": None}
        )
        result = self.suggest()
        self.assertTrue(
            any("creator=github-actions%5Bbot%5D" in a for c in result.calls for a in c)
        )
        self.assertEqual([issue["number"] for issue in self.issues], [40, 41])

    def test_an_offer_with_nothing_left_closes(self):
        self.begin()
        self.waiting(5)
        self.suggest()
        for pull in self.pulls[-5:]:
            pull["labels"] = [{"name": "semver: none"}]
        self.names(None, "push")
        self.assertEqual(self.issues[0]["state_reason"], "not_planned")

    def test_tags_of_another_style_name_no_step(self):
        self.waiting(5)
        self.git("switch", "-q", "Release")
        self.git("tag", "-a", "-m", "a", "2026.12.1", "Release")
        result = self.names(None)
        self.assertIn("### ⏸️ Release suggestion: cannot tell\n", result.summary)

    def test_a_call_that_fails_fails_the_job(self):
        self.begin()
        self.waiting(5)
        no = route(r"/issues$", method="POST", status=1, stderr="gh: Bad Gateway (HTTP 502)")
        result = self.suggest(routes=[no])
        self.assertEqual(result.code, 1)
        self.assertIn("The call `POST repos/owner/repo/issues` failed", result.summary)

    def test_a_link_for_hundreds_of_changes_still_works(self):
        change = release.version.Change(12345, "a" * 200, "patch", "its label", None, None)
        writer = release.Writer(
            "o" * 39 + "/" + "r" * 100, "Development", "Preview", "Release", "o" * 39, "v1.0.0"
        )
        step = release.Step("promote", "v1.2.0-rc.1", [change] * 900, [change] * 900)
        self.assertLess(len(writer.into_prerelease(step, 12345)), 8000)
        self.assertIn(" and 750 more", release.numbers([change] * 900))
        self.assertLess(len(writer.issue(step, 12345)[1]), 65_536)

    def test_it_runs_on_what_its_callers_send(self):
        ours = Context(
            user=Context(login="github-actions[bot]"),
            body="<!-- release-suggestion: promote v0.1.0-rc.1 -->",
        )
        for event, issue, expected in (
            ("push", None, True),
            ("schedule", None, True),
            ("workflow_dispatch", None, True),
            ("pull_request", None, False),
            ("issues", ours, True),
            ("issues", Context(user=Context(login="ada"), body=ours.body), False),
            ("issues", Context(user=ours.user, body="a"), False),
        ):
            github = Context(event_name=event, event=Context(issue=issue))
            self.assertEqual(runs(self.job["if"], github), expected, (event, issue))

    def test_a_failed_setup_step_gives_the_job_its_heading(self):
        script, _ = step(WORKFLOW, "suggest", "Summarize a failed setup step")
        for outcomes, said in (
            (("failure", "skipped"), "Checking out the repository failed"),
            (("success", "failure"), "Finding the commit this workflow runs from failed"),
            (("success", "success"), "Checking out the release script failed"),
        ):
            with self.subTest(said):
                result = run(script, dict(zip(("CHECKOUT", "SOURCE"), outcomes, strict=True)), [])
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("### ❌ Release suggestion: could not finish\n", result.summary)
                self.assertIn(said, result.summary)


if __name__ == "__main__":
    unittest.main()
