"""The Actions settings a run holds each repository to, the workflows and actions it reads to allow
the outside ones they use, and what a private repository's lines leave out."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_api import DEFAULT_BRANCH, OWNER, Fake, area, base_routes, files, load, repo
from fake_gh import needs_yq


def refusing_yq(folder, said):
    """A PATH whose yq refuses every file with SAID on stderr and exit code 1, as the runner's yq
    refuses a file that holds .inf."""
    bin_dir = Path(folder, "bin")
    bin_dir.mkdir()
    yq = bin_dir / "yq"
    yq.write_text(
        f"#!{sys.executable}\nimport sys\nsys.stdin.read()\nsys.exit({said!r})\n", encoding="utf-8"
    )
    yq.chmod(0o755)
    return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


class Actions(unittest.TestCase):
    def test_a_repository_in_line_changes_nothing(self):
        m = load()
        run = area(m, Fake(), repo(), "actions")
        self.assertEqual((run.changes, run.notes, run.errors), ([], [], []))

    def test_unreadable_reads_are_notes_and_retention_is_held(self):
        m = load()
        routes = base_routes()
        routes["actions/permissions/workflow"] = (403, {"message": "Forbidden"})
        routes["actions/permissions/fork-pr-contributor-approval"] = (500, {"message": "x"})
        routes["actions/permissions/artifact-and-log-retention"] = (200, {"days": 30})
        run = area(m, Fake(routes), repo(), "actions")
        self.assertIn("could not read the workflow token's permissions: 403 Forbidden", run.notes)
        self.assertIn("could not read who needs approval to run workflows: 500 x", run.notes)
        self.assertEqual(
            run.changes,
            ["Would keep checks, runs, statuses, artifacts and logs for GitHub's default 90 days"],
        )

    def test_a_write_token_and_loose_run_approval_are_tightened(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions/workflow"] = (
            200,
            {"default_workflow_permissions": "write", "can_approve_pull_request_reviews": True},
        )
        routes["actions/permissions/fork-pr-contributor-approval"] = (
            200,
            {"approval_policy": "first_time_contributors"},
        )
        fake = Fake(routes)
        run = area(m, fake, repo(), "actions")
        self.assertEqual(run.errors, [])
        self.assertEqual(
            run.changes,
            [
                "Did give the workflow token read access, never opening or approving pull requests",
                "Did require approval for every outside contributor's run",
            ],
        )
        self.assertEqual(
            {path.rsplit("/", 1)[1]: body for method, path, body in fake.calls if method == "PUT"},
            {
                "workflow": {
                    "default_workflow_permissions": "read",
                    "can_approve_pull_request_reviews": False,
                },
                "fork-pr-contributor-approval": {"approval_policy": "all_external_contributors"},
            },
        )

    def test_only_an_active_policy_allowing_pull_request_target_is_named(self):
        m = load()
        allows = [{"parameters": {"allowed_events": ["pull_request_target"]}}]
        routes = base_routes()
        routes["actions/policies"] = (
            200,
            {
                "policies": [
                    {"name": "on", "enforcement": "active", "rules": allows},
                    {"name": "off", "enforcement": "disabled", "rules": allows},
                ]
            },
        )
        run = area(m, Fake(routes), repo(), "actions")
        self.assertEqual(
            run.notes,
            [
                "Actions policy 'on' allows pull_request_target: check that one workflow truly "
                "needs it (Repository Settings)"
            ],
        )

    def test_a_failed_read_of_the_allowed_actions_never_blanks_them(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions/selected-actions"] = (500, {"message": "x"})
        fake = Fake(routes)
        run = area(m, fake, repo(), "actions")
        self.assertIn(
            "could not read the allowed actions, so they stay as they are: 500 x", run.errors
        )
        self.assertFalse(any(p.endswith("/selected-actions") for meth, p in fake.writes()))

    def test_all_actions_allowed_becomes_selected_actions_with_the_owner_s(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": True, "allowed_actions": "all"})
        fake = Fake(routes)
        area(m, fake, repo(), "actions")
        puts = {p.rsplit("/", 1)[1]: b for meth, p, b in fake.calls if meth == "PUT"}
        self.assertEqual(
            puts["permissions"],
            {"enabled": True, "allowed_actions": "selected", "sha_pinning_required": True},
        )
        self.assertEqual(
            puts["selected-actions"],
            {
                "github_owned_allowed": True,
                "verified_allowed": False,
                "patterns_allowed": [f"{OWNER}/*"],
            },
        )

    def test_a_line_says_where_an_apply_stops_allowing_verified_creators(self):
        m = load()
        routes = base_routes()
        routes["actions/permissions/selected-actions"][1]["verified_allowed"] = True
        run = area(m, Fake(routes), repo(), "actions")
        self.assertEqual(
            run.changes,
            [
                "Would allow GitHub's actions, plus the list as it is, and stop allowing verified "
                "creators"
            ],
        )
        # Actions is on already, so the line for the policy does not speak of it.
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": True, "allowed_actions": "all"})
        run = area(m, Fake(routes), repo(), "actions")
        self.assertIn("Would allow selected actions only, pinned by full commit SHA", run.changes)

    def test_a_line_says_where_an_apply_allows_more_than_the_repository_s_own_actions(self):
        routes = base_routes()
        routes["actions/permissions"][1]["allowed_actions"] = "local_only"
        run = area(load(), Fake(routes), repo(), "actions")
        self.assertIn(
            "Would allow selected actions, not the repository's own actions only, pinned by full "
            "commit SHA",
            run.changes,
        )

    def test_a_policy_set_without_its_list_says_what_that_blocks(self):
        # GitHub takes the list only once the policy allows selected actions, so a failure between
        # the two calls blocks every outside action the workflows use.
        said = (
            "now allows selected actions only, but the list of them was not set, so its workflows' "
            "outside actions are blocked: run Apply the settings again"
        )

        class Dropped(Fake):
            def call(self, method, path, body=None, accept=None):
                if method == "PUT" and path.endswith("/selected-actions"):
                    raise RuntimeError("unexpected EOF")
                return super().call(method, path, body, accept)

        refused = {("PUT", "selected-actions"): (502, {"message": "Server Error"})}
        for why, before, fakes, errors in (
            ("refused", "all", lambda r: Fake(r, write_failures=refused), 2),
            ("no answer", "all", Dropped, 2),
            # The list there before still holds.
            ("selected already", "selected", lambda r: Fake(r, write_failures=refused), 1),
            ("both set", "all", Fake, 0),
        ):
            with self.subTest(why=why):
                routes = base_routes()
                routes["actions/permissions"][1]["allowed_actions"] = before
                routes["actions/permissions/selected-actions"][1]["patterns_allowed"] = []
                run = load(apply=True).Repository(fakes(routes), repo(), "x")
                run.run()
                self.assertEqual(run.errors.count(said), 1 if errors == 2 else 0)
                self.assertEqual(len(run.errors), errors, run.errors)
        routes["actions/permissions"][1]["allowed_actions"] = "all"
        self.assertEqual(area(load(), Fake(routes), repo(), "actions").errors, [])

    def test_a_private_repository_skips_fork_approval_and_policies(self):
        m = load()
        fake = Fake()
        area(m, fake, repo(public=False), "actions")
        read = [p for _, p, _ in fake.calls]
        self.assertFalse(
            any("fork-pr-contributor-approval" in p or "actions/policies" in p for p in read)
        )


class WorkflowReads(unittest.TestCase):
    """Only a 404 for the workflows folder means the default branch has none. Any other failure to
    read the workflows is an error, and the allowed actions, CodeQL default setup and the rulesets,
    which they decide, stay as they are."""

    UNREAD = "so the allowed actions, CodeQL default setup and the rulesets stay as they are"

    def routes(self):
        """A repository a run would change in each of those: every action allowed, default setup
        off and no rulesets. Everything else is in line."""
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": True, "allowed_actions": "all"})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        routes["rulesets"] = (200, [])
        return routes

    def test_a_missing_workflows_folder_means_none(self):
        m = load(apply=True)
        routes = self.routes()
        routes["contents/.github/workflows"] = (404, {"message": "Not Found"})
        fake = Fake(routes)
        run = area(m, fake, repo())
        self.assertEqual(run.errors, [])
        self.assertEqual(
            {path.split("/x/", 1)[1] for _, path in fake.writes()},
            {
                "actions/permissions",
                "actions/permissions/selected-actions",
                "code-scanning/default-setup",
                "rulesets",
            },
        )

    def test_a_failed_listing_changes_nothing_the_workflows_decide(self):
        m = load(apply=True)
        routes = self.routes()
        routes["contents/.github/workflows"] = (502, {"message": "Server Error"})
        fake = Fake(routes)
        run = area(m, fake, repo())
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            [f"could not read the default branch's workflows, {self.UNREAD}: 502 Server Error"],
        )

    def test_a_file_that_cannot_be_fetched_changes_nothing_they_decide(self):
        m = load(apply=True)
        routes = self.routes()
        listed = [{"type": "file", "name": "ci.yml", "path": ".github/workflows/ci.yml"}]
        routes["contents/.github/workflows"] = (200, listed)
        routes["contents/.github/workflows/ci.yml"] = (502, {"message": "Server Error"})
        fake = Fake(routes)
        run = area(m, fake, repo())
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            [
                f"could not read .github/workflows/ci.yml on the default branch, {self.UNREAD}: "
                "502 Server Error"
            ],
        )

    def test_a_file_yq_cannot_parse_changes_nothing_they_decide(self):
        m = load(apply=True)
        workflow = f"{OWNER}/x/.github/workflows/ci.yml@{DEFAULT_BRANCH}"
        fake = Fake(self.routes(), files={workflow: "on: push\nenv:\n  LIMIT: .inf\n"})
        refused = "Error: json: unsupported value: +Inf"
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.dict(os.environ, {"PATH": refusing_yq(folder, refused)}),
        ):
            run = area(m, fake, repo())
        self.assertEqual(fake.writes(), [])
        self.assertEqual(
            run.errors,
            [
                f"could not read .github/workflows/ci.yml on the default branch, {self.UNREAD}: "
                f"yq exited with 1: {refused}"
            ],
        )


@needs_yq
class AllowedActions(unittest.TestCase):
    def test_outside_actions_and_reusable_workflows_already_run_are_allowed(self):
        m = load()
        reuse = """on: push
jobs:
  call:
    uses: someone/tools/.github/workflows/build.yml@abc
  step:
    runs-on: ubuntu-24.04
    steps:
      - uses: other/action/sub@abc
      - uses: actions/checkout@abc
      - uses: ./local-action
      - uses: docker://alpine:3
"""
        run = area(m, Fake(files=files(reuse=reuse)), repo(), "actions")
        self.assertEqual(
            run.changes,
            [
                "Would allow GitHub's actions, plus `other/action/sub@*`, "
                "`someone/tools/.github/workflows/build.yml@*`"
            ],
        )

    COMPOSITES = {
        ".github/actions/setup/action.yml": """runs:
  using: composite
  steps:
    - uses: astral-sh/setup-uv@abc
    - uses: ./.github/actions/deep
    - uses: ./.github/actions/setup
""",
        ".github/actions/deep/action.yaml": """runs:
  using: composite
  steps:
    - uses: oven-sh/setup-bun/sub@abc
    - uses: actions/cache@abc
    - run: echo done
""",
        "action.yml": "runs:\n  using: node24\n  main: index.js\n",
    }
    CALLS_THEM = """on: push
jobs:
  call:
    uses: ./.github/workflows/other.yml
  step:
    runs-on: ubuntu-24.04
    steps:
      - uses: $/.github/actions/setup
      - uses: ./
      - uses: ./made/in/the/run
"""

    def test_outside_actions_the_repository_s_own_actions_call_are_allowed(self):
        # At any depth. GitHub checks each against the list, and a folder that is missing from the
        # default branch is one a run makes or checks out.
        holds = {f"{OWNER}/x/{path}@{DEFAULT_BRANCH}": t for path, t in self.COMPOSITES.items()}
        fake = Fake(files={**files(ci=self.CALLS_THEM), **holds})
        run = area(load(), fake, repo(), "actions")
        self.assertEqual(run.errors, [])
        self.assertEqual(
            run.changes,
            [
                "Would allow GitHub's actions, plus `astral-sh/setup-uv@*`, "
                "`oven-sh/setup-bun/sub@*`"
            ],
        )
        asked = [path for _, path, _ in fake.calls if "actions/setup/action.yml" in path]
        self.assertEqual(len(asked), 1)

    def test_an_action_of_its_own_that_cannot_be_read_leaves_what_the_workflows_decide(self):
        # Before any write, since a list without its outside actions would block them.
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": True, "allowed_actions": "all"})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        routes["contents/.github/actions/setup/action.yml"] = (502, {"message": "Server Error"})
        for public, which in (
            (True, ".github/actions/setup/action.yml"),
            (False, "an action of its own"),
        ):
            with self.subTest(public=public):
                fake = Fake(routes, files=files(ci=self.CALLS_THEM))
                run = area(load(apply=True), fake, repo(public=public), "actions", "security")
                self.assertEqual(fake.writes(), [])
                self.assertEqual(
                    run.errors,
                    [
                        f"could not read {which} on the default branch, so the allowed "
                        "actions, CodeQL default setup and the rulesets stay as they are: 502 "
                        "Server Error"
                    ],
                )

    def test_a_workflow_or_composite_action_with_a_docker_step_gets_a_note(self):
        # GitHub refuses the step whatever the list holds, so an apply stops the workflow.
        image = (
            "on: push\njobs:\n  lint:\n    runs-on: x\n    steps:\n"
            "      - uses: docker://alpine:3\n      - uses: docker://alpine:3\n"
        )
        plain = "on: push\njobs:\n  use:\n    steps: [{uses: ./setup}]\n"
        holds = {
            f"{OWNER}/x/{folder}/action.yml@{DEFAULT_BRANCH}": (
                f"runs:\n  using: composite\n  steps: [{{uses: '{uses}'}}]\n"
            )
            for folder, uses in (("setup", "./deep"), ("deep", "docker://alpine:3"))
        }
        for public, which in (
            (True, ".github/workflows/a.yml, .github/workflows/b.yml, deep/action.yml"),
            (False, "3 files"),
        ):
            for apply in (False, True):
                with self.subTest(public=public, apply=apply):
                    fake = Fake(files={**files(a=image, b=image, plain=plain), **holds})
                    run = area(load(apply=apply), fake, repo(public=public), "actions")
                    self.assertEqual(run.changes, [])
                    self.assertEqual(
                        run.notes,
                        [
                            "GitHub refuses a docker:// step under these settings, so a workflow "
                            f"that runs one fails: in {which}, run the image with docker run in "
                            "a run: step instead (Repository Settings)"
                        ],
                    )


class PrivateNames(unittest.TestCase):
    """A private repository's workflows and the outside actions they use are its own, so the public
    summary and log count them and never name one."""

    def setUp(self):
        self.m = load()

    def private(self, routes=None, files=None):
        data = repo(public=False, full_name=f"{OWNER}/Hollow-Quince", name="Hollow-Quince")
        return self.m.Repository(Fake(routes, files=files), data, "private repository 3")

    def test_a_call_with_no_answer_shows_no_file_or_branch_name(self):
        # gh quotes the call's whole address where the connection drops. The default branch's name
        # is in each address that reads its workflows.
        workflow = ".github/workflows/deploy-to-staging.yml"
        listed = [{"type": "file", "name": "deploy-to-staging.yml", "path": workflow}]
        for dropped in (
            "contents/.github/workflows?ref=payroll",
            f"contents/{workflow}?ref=payroll",
        ):
            with self.subTest(dropped=dropped):
                routes = base_routes()
                routes["contents/.github/workflows"] = (200, listed)
                run = self.private(routes)
                run.repo["default_branch"] = "payroll"
                get = run.api.get

                def drop(path, accept=None, get=get, dropped=dropped):
                    if path.endswith(dropped):
                        raise RuntimeError(f'Get "https://api.github.com/{path}": unexpected EOF')
                    return get(path, accept)

                run.api.get = drop
                run.run()
                shown = "\n".join(run.changes + run.notes + run.errors)
                self.assertIn("Get an address on GitHub: unexpected EOF", shown)
                for name in ("payroll", "staging", "Quince", "github.com"):
                    self.assertNotIn(name, shown)

    @needs_yq
    def test_a_workflow_file_is_read_by_its_name_in_quotes(self):
        # gh refuses an address with a % of its own, on every run.
        name = "100%.yml"
        fake = Fake(files={f"{OWNER}/x/.github/workflows/{name}@{DEFAULT_BRANCH}": "on: push\n"})
        run = area(self.m, fake, repo(), "actions")
        self.assertEqual(run.errors, [])
        read = [path for _, path, _ in fake.calls if path.split("?")[0].endswith(".yml")]
        self.assertEqual(
            read,
            [f"repos/{OWNER}/x/contents/.github/workflows/100%25.yml?ref={DEFAULT_BRANCH}"],
        )

    def test_a_workflow_yq_cannot_parse_is_neither_named_nor_quoted(self):
        # yq's error can quote the file it refuses.
        workflow = f"{OWNER}/Hollow-Quince/.github/workflows/deploy-to-staging.yml"
        text = "on: push\nenv:\n  LIMIT: 99999999999999999999\n"
        run = self.private(files={f"{workflow}@{DEFAULT_BRANCH}": text})
        refused = 'Error: strconv.ParseInt: parsing "99999999999999999999": value out of range'
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.dict(os.environ, {"PATH": refusing_yq(folder, refused)}),
        ):
            run.actions()
        self.assertEqual(
            run.errors,
            [
                "could not read a workflow on the default branch, so the allowed actions, "
                "CodeQL default setup and the rulesets stay as they are"
            ],
        )

    @needs_yq
    def test_its_allowed_actions_line_names_only_the_owner_s_pattern(self):
        workflow = f"{OWNER}/Hollow-Quince/.github/workflows/build.yml@{DEFAULT_BRANCH}"
        uses = (
            "on: push\njobs:\n  build:\n    runs-on: x\n    steps:\n"
            "      - uses: other/action@abc\n"
        )
        for have, said in (
            ([], f"`{OWNER}/*` and 1 outside action"),
            ([f"{OWNER}/*", "other/action@*"], "the list as it is"),
        ):
            with self.subTest(have=have):
                routes = base_routes()
                routes["actions/permissions/selected-actions"] = (
                    200,
                    {
                        "github_owned_allowed": False,
                        "verified_allowed": False,
                        "patterns_allowed": have,
                    },
                )
                run = self.private(routes, files={workflow: uses})
                run.selected_actions(True)
                self.assertEqual(run.changes, [f"Would allow GitHub's actions, plus {said}"])


if __name__ == "__main__":
    unittest.main()
