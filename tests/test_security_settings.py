"""The security settings a run holds each repository to, and whether CodeQL runs from its default
setup or from a workflow of the repository's own."""

import unittest

from fake_api import OWNER, Fake, area, base_routes, files, load, repo
from fake_gh import needs_yq

CODEQL = """on:
  pull_request:
  push:
jobs:
  analyze:
    runs-on: ubuntu-24.04
    steps:
      - uses: github/codeql-action/init@abc
      - uses: github/codeql-action/analyze@abc
"""
UPLOAD_ONLY = """on: push
jobs:
  scan:
    runs-on: ubuntu-24.04
    steps:
      - uses: github/codeql-action/upload-sarif@abc
"""


class Security(unittest.TestCase):
    def test_toggles_that_are_off_are_turned_on(self):
        m = load()
        routes = base_routes()
        routes["automated-security-fixes"] = (200, {"enabled": False})
        routes["vulnerability-alerts"] = (404, {"message": "Not Found"})
        routes["private-vulnerability-reporting"] = (200, {"enabled": False})
        run = area(m, Fake(routes), repo(), "security")
        self.assertEqual(
            run.changes,
            [
                "Would turn on Dependabot alerts and the dependency graph",
                "Would turn on Dependabot security updates",
                "Would turn on private vulnerability reporting",
            ],
        )

    def test_release_immutability_that_is_on_is_turned_off(self):
        m = load()
        routes = base_routes()
        routes["immutable-releases"] = (200, {"enabled": True, "enforced_by_owner": False})
        run = area(m, Fake(routes), repo(), "security")
        self.assertEqual(run.changes, ["Would turn off release immutability"])

    def test_applying_turns_release_immutability_off_with_a_delete(self):
        m = load(apply=True)
        routes = base_routes()
        routes["immutable-releases"] = (200, {"enabled": True, "enforced_by_owner": False})
        fake = Fake(routes)
        run = area(m, fake, repo(), "security")
        self.assertEqual(run.changes, ["Did turn off release immutability"])
        self.assertEqual(
            [call for call in fake.writes() if call[1].endswith("/immutable-releases")],
            [("DELETE", f"repos/{OWNER}/x/immutable-releases")],
        )

    def test_release_immutability_that_is_off_stays_off(self):
        for answer in [(200, {"enabled": False}), (404, {"message": "Not Found"})]:
            with self.subTest(answer=answer):
                m = load(apply=True)
                routes = base_routes()
                routes["immutable-releases"] = answer
                fake = Fake(routes)
                run = area(m, fake, repo(), "security")
                self.assertEqual(run.changes, [])
                self.assertEqual(fake.writes(), [])

    def test_an_unreadable_toggle_is_a_note(self):
        m = load()
        routes = base_routes()
        routes["immutable-releases"] = (500, {"message": "x"})
        run = area(m, Fake(routes), repo(), "security")
        self.assertEqual(run.changes, [])
        self.assertIn("could not read release immutability", run.notes)

    def test_a_private_repository_skips_reporting_and_code_scanning(self):
        m = load()
        routes = base_routes()
        routes["private-vulnerability-reporting"] = (404, {"message": "Not Found"})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(routes)
        run = area(m, fake, repo(public=False), "security")
        self.assertEqual(run.changes, [])
        self.assertFalse(
            any(
                "private-vulnerability-reporting" in p or "code-scanning" in p
                for _, p, _ in fake.calls
            )
        )


class CodeScanning(unittest.TestCase):
    def test_default_setup_is_turned_on_where_no_workflow_runs_codeql(self):
        m = load()
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        run = area(m, Fake(routes), repo(), "code_scanning")
        self.assertEqual(run.changes, ["Would turn on CodeQL default setup"])

    def test_open_pull_requests_get_the_fork_note(self):
        m = load()
        run = area(m, Fake(), repo(open_pull_requests=True), "code_scanning")
        self.assertEqual(len(run.notes), 1)
        self.assertTrue(
            run.notes[0].startswith(
                "accepts pull requests from forks, which CodeQL default setup skips"
            )
        )

    def test_collaborator_only_pull_requests_get_no_fork_note(self):
        m = load()
        self.assertEqual(area(m, Fake(), repo(), "code_scanning").notes, [])

    def test_actions_turned_on_comes_before_default_setup(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": False})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(routes)
        run = m.Repository(fake, repo(), "x")
        run.run()
        writes = [(method, path) for method, path, _ in fake.calls if method != "GET"]
        self.assertLess(
            writes.index(("PUT", f"repos/{OWNER}/x/actions/permissions")),
            writes.index(("PATCH", f"repos/{OWNER}/x/code-scanning/default-setup")),
        )
        self.assertIn("Did turn on CodeQL default setup", run.changes)

    def test_default_setup_waits_while_actions_stays_off(self):
        m = load(apply=True)
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": False})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(
            routes,
            write_failures={("PUT", "actions/permissions"): (409, {"message": "Disabled"})},
        )
        run = m.Repository(fake, repo(), "x")
        run.run()
        self.assertFalse(any(v != "GET" and "code-scanning" in path for v, path, _ in fake.calls))
        self.assertIn(
            "Actions is off, so CodeQL default setup stays as it is until a run turns Actions on",
            run.notes,
        )

    def test_a_dry_run_shows_default_setup_where_actions_is_off(self):
        m = load()
        routes = base_routes()
        routes["actions/permissions"] = (200, {"enabled": False})
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        run = m.Repository(Fake(routes), repo(), "x")
        run.run()
        self.assertIn(
            "Would turn Actions on, and allow selected actions only, pinned by full commit SHA",
            run.changes,
        )
        self.assertIn("Would turn on CodeQL default setup", run.changes)

    def test_an_unreadable_default_setup_is_a_note(self):
        m = load()
        routes = base_routes()
        routes["code-scanning/default-setup"] = (403, {"message": "Forbidden"})
        run = area(m, Fake(routes), repo(), "code_scanning")
        self.assertEqual(run.changes, [])
        self.assertEqual(run.notes, ["could not read CodeQL default setup: 403 Forbidden"])


@needs_yq
class CodeQLWorkflow(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_a_codeql_workflow_turns_default_setup_off(self):
        # Where GitHub gives no state for it, the line says so, since a disabled one scans nothing.
        unread = ", though GitHub did not say whether it is on"
        for answer, more in (
            ((200, {"state": "active"}), ""),
            ((200, {}), unread),
            ((404, {"message": "Not Found"}), unread),
        ):
            with self.subTest(answer=answer):
                routes = base_routes()
                routes["actions/workflows/codeql.yml"] = answer
                fake = Fake(routes, files=files(codeql=CODEQL))
                run = area(self.m, fake, repo(), "code_scanning")
                self.assertEqual(
                    run.changes,
                    [
                        "Would turn off CodeQL default setup, since .github/workflows/codeql.yml "
                        f"runs CodeQL itself{more}"
                    ],
                )

    def test_default_setup_stays_as_it_is_beside_a_disabled_codeql_workflow(self):
        # GitHub disables the workflow when default setup is turned on, and turning that off again
        # would leave nothing that scans the repository.
        name = ".github/workflows/codeql.yml"
        for state in ("disabled_manually", "disabled_inactivity", "disabled_fork"):
            for setup, stays in (
                ("configured", "on"),
                ("not-configured", "off, and nothing scans the repository"),
            ):
                with self.subTest(state=state, setup=setup):
                    routes = base_routes()
                    routes["code-scanning/default-setup"] = (200, {"state": setup})
                    routes["actions/workflows/codeql.yml"] = (200, {"state": state})
                    fake = Fake(routes, files=files(codeql=CODEQL))
                    run = area(load(apply=True), fake, repo(), "code_scanning")
                    self.assertEqual(fake.writes(), [])
                    self.assertEqual(
                        run.notes,
                        [
                            f"{name} runs CodeQL but is disabled, so CodeQL default setup stays "
                            f"{stays}: enable the workflow on the Actions tab, or delete its file "
                            "to use default setup"
                        ],
                    )

    def test_one_codeql_workflow_that_is_not_disabled_turns_default_setup_off(self):
        # An answer that gives no state counts as not disabled, and the line says so.
        off, on = (200, {"state": "disabled_manually"}), (200, {"state": "active"})
        none = (404, {"message": "Not Found"})
        for first, answer, more in (
            (off, on, ""),
            (none, on, ""),
            (off, none, ", though GitHub did not say whether it is on"),
        ):
            with self.subTest(first=first, answer=answer):
                routes = base_routes()
                routes["actions/workflows/codeql.yml"] = first
                routes["actions/workflows/scan.yml"] = answer
                fake = Fake(routes, files=files(codeql=CODEQL, scan=CODEQL))
                run = area(self.m, fake, repo(), "code_scanning")
                self.assertEqual(run.notes, [])
                self.assertEqual(
                    run.changes,
                    [
                        "Would turn off CodeQL default setup, since .github/workflows/codeql.yml, "
                        f".github/workflows/scan.yml runs CodeQL itself{more}"
                    ],
                )

    def test_with_default_setup_off_a_codeql_workflow_needs_nothing(self):
        routes = base_routes()
        routes["code-scanning/default-setup"] = (200, {"state": "not-configured"})
        fake = Fake(routes, files=files(codeql=CODEQL))
        run = area(self.m, fake, repo(open_pull_requests=True), "code_scanning")
        self.assertEqual((run.changes, run.notes), ([], []))

    def test_uploading_another_tool_s_results_is_not_codeql(self):
        run = area(
            self.m,
            Fake(files=files(scan=UPLOAD_ONLY)),
            repo(),
            "code_scanning",
        )
        self.assertEqual(run.changes, [])
        self.assertEqual(run.advanced_codeql(), [])


if __name__ == "__main__":
    unittest.main()
