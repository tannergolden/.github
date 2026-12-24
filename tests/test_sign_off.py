"""Sign-off: the step that checks every commit a pull request adds, run as the workflow runs it,
against commits whose sign-off sits in each place Conventional Commits allows or forbids. The
sign-off and the co-author lines may come in either order, since GitHub's squash merge writes its
sign-off above the co-authors it gathers; every other trailer goes above them, and the error quotes
one found below. Commit text reaches the error lines escaped, so it cannot start a workflow command
of its own."""

import unittest

from fake_api import needs_yq
from fake_gh import route, run, step

AUTHOR = "Ada Example <ada@example.com>"
SIGN_OFF = f"Signed-off-by: {AUTHOR}"
CO_AUTHOR = "Co-Authored-By: Claude <noreply@anthropic.com>"
GITHUB_CO_AUTHOR = "Co-authored-by: Claude <noreply@anthropic.com>"


def message(*trailers):
    return "\n".join(["fix(auth): 🐛 accept early tokens", "", "Why.", "", *trailers])


@needs_yq
class SignOffPlace(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(
            "pull-request-checks.yml", "sign-off", "Check every commit's sign-off"
        )

    def check(self, text, email="ada@example.com"):
        """Runs the step on one commit with this message, by an author with this email, which
        the fake gh lists as the API does."""
        commit = {
            "sha": "a" * 64,
            "parents": [{"sha": "b" * 64}],
            "commit": {"message": text, "author": {"name": "Ada Example", "email": email}},
            "author": {"login": "ada"},
        }
        env = {
            "REPOSITORY": "owner/repo",
            "HEAD_REPOSITORY": "owner/repo",
            "HEAD_REF": "fix/auth",
            "NUMBER": "1",
            "COMMITS": "1",
            "EXEMPT": "",
            "BOT_SIGN_OFFS": "",
            "LONG_LIVED": "Experimental, Development, Preview, Release",
        }
        return run(self.script, env, [route(r"/pulls/1/commits\?", [commit])])

    def test_the_sign_off_may_come_before_or_after_the_co_authors(self):
        cases = {
            "the sign-off alone": message(SIGN_OFF),
            "the sign-off below a co-author": message(CO_AUTHOR, SIGN_OFF),
            "the sign-off above a co-author": message(SIGN_OFF, CO_AUTHOR),
            "the sign-off as GitHub's squash merge writes it": message(SIGN_OFF, GITHUB_CO_AUTHOR),
            "the sign-off between two co-authors": message(CO_AUTHOR, SIGN_OFF, GITHUB_CO_AUTHOR),
            "a footer above both": message("Closes: #1", SIGN_OFF, CO_AUTHOR),
        }
        for case, text in cases.items():
            with self.subTest(case):
                done = self.check(text)
                self.assertEqual(done.code, 0, done.log)

    def test_any_other_trailer_below_the_sign_off_fails(self):
        for case, text in {
            "a footer below the sign-off": message(SIGN_OFF, "Closes: #1"),
            "a footer below the co-author below the sign-off": message(
                SIGN_OFF, CO_AUTHOR, "Closes: #1"
            ),
        }.items():
            with self.subTest(case):
                done = self.check(text)
                self.assertEqual(done.code, 1, done.log)
                self.assertIn("'Signed-off-by:' is not at the end", done.log)

    def test_the_line_below_the_sign_off_is_quoted(self):
        # The first line below the sign-off that is not a co-author's is the one to move above
        # it, or to remove when it links an agent's session, which Conventional Commits forbids.
        session = "Claude-Session: https://claude.ai/code/session_0123"
        cases = {
            "a session link below the sign-off": (message(SIGN_OFF, session), f"'{session}'"),
            "a session link below a co-author below the sign-off": (
                message(SIGN_OFF, CO_AUTHOR, session),
                f"'{session}'",
            ),
            "a blank line between the sign-off and a co-author": (
                message(SIGN_OFF, "", CO_AUTHOR),
                "a blank line",
            ),
            "a footer below the last of two sign-offs": (
                message(SIGN_OFF, "Refs: #2", SIGN_OFF, "Closes: #1"),
                "'Closes: #1'",
            ),
        }
        for case, (text, quoted) in cases.items():
            with self.subTest(case):
                done = self.check(text)
                self.assertEqual(done.code, 1, done.log)
                self.assertIn(
                    "::error title=Sign-off::Commit aaaaaaaaaaaa: 'Signed-off-by:' is not at the "
                    f"end, beside the co-authors: {quoted} follows it\n",
                    done.log,
                )

    def test_co_authors_alone_are_no_sign_off(self):
        done = self.check(message(CO_AUTHOR))
        self.assertEqual(done.code, 1, done.log)
        self.assertIn("has no 'Signed-off-by:'", done.log)

    def test_a_sign_off_above_a_co_author_still_names_the_author(self):
        done = self.check(message(SIGN_OFF, CO_AUTHOR), email="someone@example.com")
        self.assertEqual(done.code, 1, done.log)
        self.assertIn("names another address than the commit's author email", done.log)

    def test_no_email_address_reaches_the_log_or_the_summary(self):
        # Both are as public as the repository, and stay once the commit is mended, so a private
        # address in a sign-off, an author or another trailer is never copied there.
        private = "ada.private@home.example"
        command = "git log -1 --format='%ae%n%b' aaaaaaaaaaaa"
        cases = {
            "the author's": (message(SIGN_OFF), private, command),
            "the sign-off's": (message(f"Signed-off-by: Ada <{private}>"), "a@b.example", command),
            "a sign-off's in another form": (
                message(f"Signed-off-by: Ada {private}"),
                "ada@example.com",
                "'Signed-off-by: Ada …@…', is not",
            ),
            "a sign-off's with an @ doubled": (
                message("Signed-off-by: Ada ada@@private.example"),
                "ada@example.com",
                "'Signed-off-by: Ada …@…', is not",
            ),
            "a sign-off's with a second @": (
                message("Signed-off-by: Ada <ada@home@private.example>"),
                "a@b.example",
                command,
            ),
            "one with a second @ below it": (
                message(SIGN_OFF, "Reviewed-by: Bo <bo@home@private.example>"),
                "ada@example.com",
                "<…@…>' follows it",
            ),
            "another person's below it": (
                # Cut at 200 characters before the address is taken out, it would end in part of it.
                message(SIGN_OFF, f"Reviewed-by: {'Bo ' * 58}<{private}>"),
                "ada@example.com",
                "<…@…>' follows it",
            ),
        }
        for case, (text, email, said) in cases.items():
            with self.subTest(case):
                done = self.check(text, email=email)
                self.assertEqual(done.code, 1, done.log)
                self.assertIn(said, done.log.replace("%25", "%"))
                for printed in (done.log, done.summary):
                    self.assertNotIn("private", printed)
                    self.assertNotIn("ada@example.com", printed)

    def test_commit_text_cannot_start_a_workflow_command(self):
        # The runner ends a command at a carriage return as at a line feed, and its message
        # turns %0A back into a line feed.
        done = self.check(message(SIGN_OFF, "Refs: x\r::warning title=Forged::cr%0A"))
        self.assertEqual(done.code, 1, done.log)
        commands = [line for line in done.log.splitlines() if line.startswith("::")]
        self.assertEqual(
            commands,
            [
                "::error title=Sign-off::Commit aaaaaaaaaaaa: 'Signed-off-by:' is not at the end, "
                "beside the co-authors: 'Refs: x%0D::warning title=Forged::cr%250A' follows it"
            ],
        )


if __name__ == "__main__":
    unittest.main()
