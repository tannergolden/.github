"""The release key: which repositories get it, who can read it there, when a run copies it again,
and which key it refuses to copy."""

import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from fake_api import DOT_GITHUB, OWNER, Account, Fake, area, base_routes, load, repo, run_main

SECRET = "RELEASE_SIGNING_KEY"
SAVED = "2027-01-02T10:00:00Z"  # when the key the run copies was saved
LIMITED = {"protected_branches": False, "custom_branch_policies": True}
PREVIEW = {"id": 1, "name": "Preview", "type": "branch"}
RELEASE = {"id": 2, "name": "Release", "type": "branch"}
PATH = f"repos/{OWNER}/x/environments/release-signing"
RULES = f"{PATH}/deployment-branch-policies"
COPY = ("SECRET", f"{OWNER}/x/release-signing/{SECRET}")


def make_key(passphrase=""):
    """A key made for this test alone: its private half and its public one."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "key")
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", passphrase, "-f", path], check=True
        )
        halves = []
        for name in (path, path + ".pub"):
            with open(name, encoding="utf-8") as file:
                halves.append(file.read())
    return halves


def release(rules=(PREVIEW, RELEASE), saved="2027-01-02T10:05:00Z", **environment):
    """A repository's routes, whose key environment allows RULES, with a key from SAVED."""
    routes = base_routes()
    environment = {"deployment_branch_policy": LIMITED, "protection_rules": [], **environment}
    routes["environments/release-signing"] = (200, environment)
    policies = {"total_count": len(rules), "branch_policies": list(rules)}
    routes["environments/release-signing/deployment-branch-policies"] = (200, policies)
    if saved:
        routes[f"environments/release-signing/secrets/{SECRET}"] = (200, {"updated_at": saved})
    return routes


class Copying(unittest.TestCase):
    def go(self, fake, apply=True, **data):
        m = load(apply=apply, key="the key")
        m.Repository.key_saved = SAVED
        return area(m, fake, repo(**data), "release_key")

    def test_a_repository_without_the_environment_gets_it_limited_before_the_key(self):
        fake = Fake()
        run = self.go(fake)
        self.assertEqual(
            run.changes,
            [
                "Did create the release-signing environment, for runs on named branches alone",
                "Did let runs on Preview use the release-signing environment",
                "Did let runs on Release use the release-signing environment",
                "Did copy the release key into the release-signing environment",
            ],
        )
        self.assertEqual(fake.writes(), [("PUT", PATH), ("POST", RULES), ("POST", RULES), COPY])
        sent = [body for method, _, body in fake.calls if method in ("PUT", "POST")]
        self.assertEqual(
            sent,
            [
                {"deployment_branch_policy": LIMITED},
                {"name": "Preview", "type": "branch"},
                {"name": "Release", "type": "branch"},
            ],
        )
        self.assertEqual(fake.secrets, [(f"{OWNER}/x", "release-signing", SECRET, "the key")])
        self.assertEqual(run.errors, [])

    def test_a_report_says_the_same_and_writes_nothing(self):
        fake = Fake()
        run = self.go(fake, apply=False)
        self.assertEqual(len(run.changes), 4)
        self.assertTrue(all(change.startswith("Would ") for change in run.changes))
        self.assertEqual(fake.writes(), [])

    def test_a_copy_as_new_as_the_key_stays(self):
        for saved in (SAVED, "2027-01-02T10:05:00Z"):
            with self.subTest(saved=saved):
                fake = Fake(release(saved=saved))
                run = self.go(fake)
                self.assertEqual((run.changes, run.errors, fake.writes()), ([], [], []))

    def test_a_copy_older_than_the_key_is_replaced(self):
        fake = Fake(release(saved="2026-12-31T23:59:59Z"))
        run = self.go(fake)
        self.assertEqual(run.changes, ["Did replace the release key with the one saved since"])
        self.assertEqual(fake.writes(), [COPY])

    def test_an_environment_every_branch_may_use_is_limited_and_keeps_its_protections(self):
        rules = [
            {"type": "wait_timer", "wait_timer": 30},
            {
                "type": "required_reviewers",
                "prevent_self_review": True,
                "reviewers": [{"type": "User", "reviewer": {"id": 7, "login": OWNER}}],
            },
            {"type": "branch_policy"},
        ]
        for policy in (None, {"protected_branches": True, "custom_branch_policies": False}):
            with self.subTest(policy=policy):
                fake = Fake(release(deployment_branch_policy=policy, protection_rules=rules))
                run = self.go(fake)
                self.assertEqual(
                    run.changes[0],
                    "Did limit the release-signing environment, for runs on named branches alone",
                )
                self.assertEqual(
                    next(body for method, _, body in fake.calls if method == "PUT"),
                    {
                        "deployment_branch_policy": LIMITED,
                        "wait_timer": 30,
                        "prevent_self_review": True,
                        "reviewers": [{"type": "User", "id": 7}],
                    },
                )
                self.assertEqual(fake.writes(), [("PUT", PATH), ("POST", RULES), ("POST", RULES)])

    def test_any_other_branch_or_tag_loses_the_environment(self):
        # A tag can have a branch's name.
        tag = {"id": 3, "name": "Release", "type": "tag"}
        other = {"id": 4, "name": "Development", "type": "branch"}
        fake = Fake(release(rules=(PREVIEW, tag, other)))
        run = self.go(fake)
        self.assertEqual(
            run.changes,
            [
                "Did keep Release out of the release-signing environment",
                "Did keep Development out of the release-signing environment",
                "Did let runs on Release use the release-signing environment",
            ],
        )
        self.assertEqual(
            fake.writes(), [("DELETE", f"{RULES}/3"), ("DELETE", f"{RULES}/4"), ("POST", RULES)]
        )
        private = self.go(Fake(release(rules=(PREVIEW, RELEASE, other))), public=False)
        self.assertEqual(
            private.changes, ["Did keep 1 branch or tag out of the release-signing environment"]
        )

    def test_the_key_goes_nowhere_the_run_could_not_limit(self):
        other = {"id": 4, "name": "Development", "type": "branch"}
        refused = (403, {"message": "Forbidden"})
        for method, routes in (
            ("PUT", None),
            ("POST", None),
            ("DELETE", release(rules=(PREVIEW, RELEASE, other), saved=None)),
        ):
            with self.subTest(method=method):
                fake = Fake(
                    routes, write_failures={(method, "environments/release-signing"): refused}
                )
                run = self.go(fake)
                self.assertTrue(run.errors)
                self.assertEqual(fake.secrets, [])

    def test_an_answer_it_cannot_read_copies_nothing(self):
        for route, said in (
            (
                "environments/release-signing",
                "could not read the release-signing environment, so no key was copied",
            ),
            (
                "environments/release-signing/deployment-branch-policies",
                "could not read the release-signing environment, so no key was copied",
            ),
            (
                f"environments/release-signing/secrets/{SECRET}",
                "could not read whether the release-signing environment holds the release key, "
                "so it was not copied",
            ),
        ):
            with self.subTest(route=route):
                routes = release()
                routes[route] = (403, {"message": "Forbidden"})
                fake = Fake(routes)
                run = self.go(fake)
                self.assertEqual((run.errors, fake.writes()), ([f"{said}: 403 Forbidden"], []))

    def test_a_repository_whose_owner_signs_by_hand_gets_none(self):
        fake = Fake()
        run = self.go(fake, name="intelligence", full_name=f"{OWNER}/intelligence")
        self.assertEqual((run.changes, fake.calls), ([], []))


class TheKeyItself(unittest.TestCase):
    HERE = f"environments/repository-settings/secrets/{SECRET}"

    @classmethod
    def setUpClass(cls):
        cls.private, cls.public = make_key()

    def go(self, key, signing=None, apply=True, **routes):
        m = load(repositories="a", apply=apply, key=key)
        signing = [{"key": self.public}] if signing is None else signing
        found = {
            **base_routes(),
            f"users/{OWNER}/ssh_signing_keys": (200, signing),
            self.HERE: (200, {"updated_at": SAVED}),
            **routes,
        }
        account = Account(routes=found)
        return *run_main(m, account), account.fake

    def test_a_key_of_the_account_is_copied_and_shown_nowhere(self):
        # As pasted from Windows, with no line at the end.
        code, summary, log, fake = self.go(self.private.strip().replace("\n", "\r\n"))
        self.assertEqual(code, 0)
        self.assertIn("- Did copy the release key into the release-signing environment\n", summary)
        self.assertEqual(
            fake.secrets, [(f"{OWNER}/a", "release-signing", SECRET, self.private.strip())]
        )
        said = summary + log + json.dumps(fake.calls)
        self.assertFalse([line for line in self.private.splitlines() if line in said])
        asked = [path for method, path, _ in fake.calls if path.endswith(self.HERE)]
        self.assertEqual(asked, [f"repos/{DOT_GITHUB}/{self.HERE}"])

    def test_gh_reads_the_key_from_its_input_and_a_failure_is_its_own_words(self):
        # A command's arguments show in the list of running programs.
        m = load()
        answer = mock.Mock(returncode=0, stderr="")
        with mock.patch.object(m.subprocess, "run", return_value=answer) as run:
            m.Api.set_secret(f"{OWNER}/a", "release-signing", SECRET, "the key")
            (command,), said = run.call_args
            self.assertEqual(
                command,
                ["gh", "secret", "set", SECRET, "--repo", f"{OWNER}/a", "--env", "release-signing"],
            )
            self.assertEqual(said["input"], "the key")
            answer.returncode, answer.stderr = 1, "failed to set secret:\nHTTP 403\n"
            with self.assertRaisesRegex(RuntimeError, "^failed to set secret: HTTP 403$"):
                m.Api.set_secret(f"{OWNER}/a", "release-signing", SECRET, "the key")

    def test_without_a_key_it_says_so_and_goes_on(self):
        code, summary, _, fake = self.go("")
        self.assertIn(f"No release key to copy: repository-settings holds no {SECRET}.\n", summary)
        self.assertIn(f"### {OWNER}/a\n", summary)
        self.assertFalse(
            [path for _, path, _ in fake.calls if "environments/release-signing" in path]
        )
        self.assertEqual(code, 0)

    def test_a_key_that_cannot_sign_is_copied_nowhere_and_fails_the_run(self):
        gone = (404, {"message": "Not Found"})
        listing = f"users/{OWNER}/ssh_signing_keys"
        for name, key, signing, routes, why in (
            ("no key", "nonsense", None, {}, "is no private SSH key, or it has a passphrase"),
            ("public half", self.public, None, {}, "is no private SSH key, or it has a passphrase"),
            ("passphrase", make_key("words")[0], None, {}, "or it has a passphrase"),
            ("not the account's", self.private, [], {}, "is not one of the account's signing keys"),
            ("unread keys", self.private, None, {listing: gone}, "signing keys: 404 Not Found"),
            ("unread date", self.private, None, {self.HERE: gone}, "it was saved: 404 Not Found"),
        ):
            with self.subTest(name=name):
                code, summary, log, fake = self.go(key, signing, **routes)
                self.assertIn("❌ The release key was copied nowhere: ", summary)
                self.assertIn(why, summary)
                self.assertIn("::error title=Repository settings::The release key was", log)
                self.assertIn(f"### {OWNER}/a\n", summary)
                self.assertEqual((fake.secrets, code), ([], 1))

    def test_a_removal_leaves_the_key_alone(self):
        account = Account()
        _, summary, _ = run_main(load(repositories="a", remove=True, key="the key"), account)
        self.assertNotIn("release key", summary)
        self.assertFalse([path for _, path, _ in account.fake.calls if "environments" in path])


class Approving(unittest.TestCase):
    """The environment a major version's release waits in."""

    path = f"repos/{OWNER}/x/environments/major-release"
    asks = {"type": "required_reviewers", "reviewers": [{"type": "User", "reviewer": {"id": 7}}]}

    def go(self, routes=None, apply=True, **data):
        self.fake = Fake(routes)
        return area(load(apply=apply), self.fake, repo(**data), "major_approval")

    def held(self, policy=LIMITED, rules=()):
        routes = base_routes()
        found = {"deployment_branch_policy": policy, "protection_rules": list(rules)}
        routes["environments/major-release"] = (200, found)
        policies = {"branch_policies": [PREVIEW, RELEASE]}
        routes["environments/major-release/deployment-branch-policies"] = (200, policies)
        return routes

    def sent(self):
        return [body for method, _, body in self.fake.calls if method == "PUT"]

    def test_a_public_repository_gets_it_with_the_owner_as_reviewer(self):
        routes = base_routes()
        del routes["environments/major-release"]
        run = self.go(routes)
        self.assertEqual(
            run.changes,
            [
                "Did create the major-release environment, for runs on named branches alone, which "
                f"{OWNER} approves",
                "Did let runs on Preview use the major-release environment",
                "Did let runs on Release use the major-release environment",
            ],
        )
        reviewers = [{"type": "User", "id": 42}]
        self.assertEqual(
            self.sent(), [{"deployment_branch_policy": LIMITED, "reviewers": reviewers}]
        )
        self.assertEqual(self.go(routes, apply=False).errors, [])
        self.assertEqual(self.fake.writes(), [])

    def test_one_that_asks_already_stays(self):
        run = self.go(self.held(rules=[self.asks]))
        self.assertEqual((run.changes, run.errors, self.fake.writes()), ([], [], []))

    def test_one_that_asks_nobody_gets_the_owner_and_keeps_the_rest(self):
        run = self.go(self.held(rules=[{"type": "wait_timer", "wait_timer": 5}]))
        said = f"Did have {OWNER} approve each run that uses the major-release environment"
        self.assertEqual(run.changes, [said])
        self.assertEqual(self.sent()[0]["reviewers"], [{"type": "User", "id": 42}])
        self.assertEqual(self.sent()[0]["wait_timer"], 5)

    def test_reviewers_a_person_set_stay_while_its_branches_are_limited(self):
        run = self.go(self.held(policy=None, rules=[self.asks]))
        self.assertIn("Did limit the major-release environment, for runs on", run.changes[0])
        self.assertEqual(self.sent()[0]["reviewers"], [{"type": "User", "id": 7}])

    def test_a_private_repository_and_one_signed_by_hand_get_none(self):
        for data in ({"public": False}, {"name": "intelligence"}):
            run = self.go(**data)
            self.assertEqual((run.changes, run.errors, self.fake.calls), ([], [], []))

    def test_one_that_cannot_be_read_stays(self):
        routes = base_routes()
        routes["environments/major-release"] = (403, {"message": "Forbidden"})
        run = self.go(routes)
        said = "could not read the major-release environment, so it stays as it is: 403"
        self.assertIn(said, run.errors[0])
        self.assertEqual(self.fake.writes(), [])


if __name__ == "__main__":
    unittest.main()
