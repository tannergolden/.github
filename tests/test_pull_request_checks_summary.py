"""Pull Request Checks: the summary the Sign-off job writes, run as the workflow runs the step with
a fake gh: the outcome, what was checked, each problem where it is, the cut of a long list, and
outside text escaped."""

import re
import unittest

from fake_gh import HOSTILE, needs_yq, route, run, step

WORKFLOW = "pull-request-checks.yml"

SERVER = "https://github.com"

PULL = f"[#12]({SERVER}/owner/repo/pull/12)"

LONG_LIVED = "Experimental, Development, Preview, Release"

COMMITS = r"pulls/12/commits"

BASE_SHA = "b" * 64

# HOSTILE as a code span: the summary shows outside text this way, or with every mark escaped.
AS_CODE = "`` x](https://evil.example)|<img src=x>@someone` ``"

# Outside text with a link, and a line break that would start a heading.
FORGED = "[review](https://evil.example)\r# Forged heading"


def sha(n):
    return f"{n:02x}" * 20


def link(n):
    """Commit N as a summary links it."""
    return f"[`{sha(n)[:7]}`]({SERVER}/owner/repo/pull/12/commits/{sha(n)})"


def listed(*commits):
    """The pull request's commits as the API lists them, in one page."""
    return list(commits)


def listed_commit(n, message, email="ada@example.com", login="ada", parents=1):
    """Commit N as the API lists a pull request's commits."""
    return {
        "sha": sha(n),
        "parents": [{"sha": sha(200 + p)} for p in range(parents)],
        "commit": {"message": message, "author": {"name": "Ada", "email": email}},
        "author": {"login": login},
    }


def rendered(summary):
    """SUMMARY with its code spans taken out: what is left renders as Markdown."""
    return re.sub(r"(?<![`\\])(`+)(?!`).+?(?<!`)\1(?!`)", "", summary)


def assert_escaped(test, summary):
    """Outside text renders no link, tag or mention, and no table row gains a cell."""
    rest = rendered(summary)
    test.assertNotIn("evil.example", rest)
    test.assertIsNone(re.search(r"(?<!\\)(<img|@someone)", rest), rest)
    # GitHub links a bare address, and takes the backslash that escapes a tag after it into the
    # link, so only the links the summary writes itself keep a plain '://'.
    test.assertIsNone(re.search(r"(?<!\\)://", rest.replace(f"]({SERVER}/", "")), rest)
    for row in summary.split("\n"):
        if row.startswith("| ") and not row.startswith("| ---"):
            test.assertEqual(len(re.findall(r"(?<!\\)\|", row)), 3, row)


def commands(log):
    """The workflow commands a runner would run from a step's log, by name: a line that starts with
    :: once its leading space is trimmed, or one that holds ##[ anywhere. Once stop-commands runs,
    only the token it names runs, which resumes them."""
    ran, token = [], None
    for line in re.split(r"\r\n|\r|\n", log):
        line = line.lstrip()
        if line.startswith("::") and "::" in line[2:]:
            info, data = line[2:].split("::", 1)
        elif "##[" in line and "]" in line.split("##[", 1)[1]:
            info, data = line.split("##[", 1)[1].split("]", 1)
        else:
            continue
        name = info.split(" ", 1)[0]
        if token is None or name == token:
            ran.append(name)
            token = data if name == "stop-commands" else None
    return ran


def only_stopped(test, log):
    """Asserts the log runs only stop-commands and the token that resumes them, and returns it."""
    ran = commands(log)
    test.assertEqual(len(ran), 2, ran)
    test.assertEqual(ran[0], "stop-commands", ran)
    test.assertRegex(ran[1], r"^[0-9a-f]{32}$")
    return ran[1]


# What gh says when a call fails can quote what the API sent: a command in each form.
GH_FORGED = "gh: x\r::warning title=Forged::Injected\ny ##[warning]Forged (HTTP 502)"

# What gh said when GitHub had no server free to list a pull request's commits.
OUTAGE = (
    "gh: No server is currently available to service your request. Sorry about that. Please "
    "try resubmitting your request and contact us if the problem persists. (HTTP 503)"
)

SIGN_OFF_ENV = {
    "REPOSITORY": "owner/repo",
    "NUMBER": "12",
    "COMMITS": "4",
    "HEAD_REF": "fix/auth",
    "HEAD_REPOSITORY": "owner/repo",
    "BASE_REF": "Development",
    "BASE_SHA": BASE_SHA,
    "EXEMPT": "ci-bot",
    "BOT_SIGN_OFFS": "dependabot[bot]=support@github.com",
    "LONG_LIVED": LONG_LIVED,
    "GITHUB_SERVER_URL": SERVER,
}


def signed(n, trailer="Signed-off-by: Ada <ada@example.com>", **extra):
    """Commit N, ending with TRAILER, as the API lists it for the Sign-off step."""
    message = f"fix(auth): 🐛 accept early tokens\n\nWhy.\n\n{trailer}".rstrip()
    return listed_commit(n, message, **extra)


@needs_yq
class SignOff(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(WORKFLOW, "sign-off", "Check every commit's sign-off")

    def check(self, commits=None, status=0, stderr="", **env):
        found = [route(COMMITS, listed(*(commits or [])), status=status, stderr=stderr)]
        return run(self.script, {**SIGN_OFF_ENV, **env}, found)

    def test_signed_commits_pass_and_say_what_was_checked_and_left_out(self):
        merge = signed(3, parents=2)
        result = self.check([signed(1), signed(2), merge, signed(4, "", login="ci-bot")])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ✅ Sign-off: 3 commits signed off\n\n"
            f"Checked that each commit {PULL} adds ends with a `Signed-off-by:` naming its "
            "author, beside any `Co-Authored-By:` lines, which certifies the Developer "
            "Certificate of Origin. A merge commit is held to it too, and commits by exempt "
            "accounts are left out.\n\n"
            f"- **Pull request:** {PULL}, from `fix/auth`\n"
            "- **Commits checked:** 3 of 4; left out: 1 by exempt accounts\n"
            "- **Sign-off must name:** the commit's author email, or for `dependabot[bot]`, "
            "`support@github.com`\n"
            "- **Exempt accounts:** `ci-bot`\n",
        )

    def test_a_bot_sign_off_line_with_a_comma_is_warned_about(self):
        # Each line is one pair, so a comma most likely joins two, and the second then becomes
        # part of the first's address.
        pairs = "dependabot[bot]=support@github.com, x[bot]=50%@example.com\ny[bot]=y@example.com"
        result = self.check([signed(1)], BOT_SIGN_OFFS=pairs)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "::warning title=Sign-off::The bot-sign-offs line 'dependabot[bot]=support@github.com, "
            "x[bot]=50%25@example.com' holds a comma, but each line is one pair. Write one pair a "
            "line.\n",
            result.log,
        )
        self.assertEqual(result.log.count("holds a comma"), 1, result.log)

    def test_each_problem_is_a_row_linked_to_its_commit(self):
        commits = [
            signed(1, ""),
            signed(2, "Signed-off-by: Ada <ada@example.com>\nReviewed-by: Bo <bo@example.com>"),
            signed(3, email=HOSTILE),
            signed(4, "Signed-off-by: Bot <bot@example.com>", login="dependabot[bot]"),
        ]
        result = self.check(commits)
        self.assertEqual(result.code, 1)
        self.assertTrue(result.summary.startswith("### ❌ Sign-off: 4 problems in 4 commits\n"))
        self.assertIn(
            "#### Problems (4)\n\n"
            "| Commit | Problem |\n"
            "| --- | --- |\n"
            f"| {link(1)} | has no `Signed-off-by:`; commit with `-s` |\n"
            f"| {link(2)} | its `Signed-off-by:` is not at the end, beside the co-authors: "
            "`Reviewed-by: Bo <…@…>` follows it |\n"
            f"| {link(3)} | the sign-off names another address than the commit's author email; "
            f"compare them with `git log -1 --format='%ae%n%b' {sha(3)[:7]}` |\n"
            f"| {link(4)} | the sign-off names another address than the commit's author email, or "
            "`support@github.com`, set for `dependabot[bot]`; compare them with "
            f"`git log -1 --format='%ae%n%b' {sha(4)[:7]}` |\n",
            result.summary,
        )
        assert_escaped(self, result.summary)
        # The annotations are as they were.
        self.assertIn(f"::error title=Sign-off::Commit {sha(1)[:7]}: has no", result.log)
        self.assertEqual(result.log.count("::error title=Sign-off::"), 4)

    def test_a_malformed_sign_off_at_the_end_is_named_as_malformed(self):
        # The sign-off is where it belongs but lacks its <email>, so the problem is its form.
        commits = [
            signed(1, "Signed-off-by: Ada"),
            signed(2, "Signed-off-by: Ada <ada@example.com>\nCo-Authored-By: Bo <bo@example.com>"),
            signed(3, "Signed-off-by: Ada ada@example.com\nCo-Authored-By: Bo <bo@example.com>"),
        ]
        result = self.check(commits)
        self.assertEqual(result.code, 1)
        self.assertTrue(result.summary.startswith("### ❌ Sign-off: 2 problems in 3 commits\n"))
        for n, line in ((1, "Signed-off-by: Ada"), (3, "Signed-off-by: Ada …@…")):
            self.assertIn(
                f"| {link(n)} | its sign-off, `{line}`, is not `Signed-off-by: Name <email>` |\n",
                result.summary,
            )
            self.assertIn(
                f"::error title=Sign-off::Commit {sha(n)[:7]}: its sign-off, '{line}', is not "
                "'Signed-off-by: Name <email>'\n",
                result.log,
            )
        self.assertNotIn("not at the end", result.summary)

    def test_a_merge_commit_signs_off_like_any_other(self):
        # Conventional Commits has every commit sign off, a merge included. git merge's -s picks a
        # strategy, so a merge is told to use --signoff.
        result = self.check([signed(1), signed(3, "Merge", parents=2)])
        self.assertEqual(result.code, 1)
        self.assertTrue(result.summary.startswith("### ❌ Sign-off: 1 problem in 2 commits\n"))
        self.assertIn(
            f"| {link(3)} | has no `Signed-off-by:`; merge with `--signoff` |\n", result.summary
        )
        self.assertIn(
            f"::error title=Sign-off::Commit {sha(3)[:7]}: has no 'Signed-off-by:'; merge with "
            "--signoff\n",
            result.log,
        )
        result = self.check([signed(1), signed(3, parents=2)])
        self.assertEqual(result.code, 0, result.log)
        self.assertIn("- **Commits checked:** 2 of 2\n", result.summary)

    def test_a_bot_s_address_set_in_capitals_still_matches(self):
        # The sign-off's address is read in lowercase, so the one set for the bot is too.
        bot = signed(
            1, "Signed-off-by: dependabot[bot] <support@github.com>", login="dependabot[bot]"
        )
        result = self.check([bot], BOT_SIGN_OFFS="dependabot[bot]=Support@GitHub.com")
        self.assertEqual(result.code, 0, result.log)

    def test_a_long_problem_list_stops_at_50_and_the_log_has_every_one(self):
        result = self.check([signed(n, "") for n in range(1, 56)], COMMITS="55")
        self.assertEqual(result.code, 1)
        self.assertIn("#### Problems (55)\n", result.summary)
        self.assertEqual(result.summary.count("| has no `Signed-off-by:`"), 50)
        self.assertTrue(result.summary.endswith("\n\n…and 5 more, listed in the log.\n"))
        self.assertEqual(result.log.count("::error title=Sign-off::"), 55)

    def test_a_promotion_has_nothing_to_check(self):
        result = self.check(HEAD_REF="Development")
        self.assertEqual((result.code, result.calls), (0, []))
        self.assertEqual(
            result.summary,
            "### ➖ Sign-off: a promotion, nothing to check\n\n"
            f"`Development` is a long-lived branch, so {PULL} is a promotion: its commits were "
            "checked when they merged into it.\n\n"
            f"- **Pull request:** {PULL}, from `Development`\n"
            "- **Long-lived branches:** `Experimental`, `Development`, `Preview`, `Release`\n",
        )

    def test_a_long_lived_list_written_over_lines_names_each_promotion(self):
        # A YAML block scalar gives the list its line breaks, and one at its end.
        written = "Experimental, Development,\nPreview, Release\n"
        for head in ("Experimental", "Preview", "Release"):
            with self.subTest(head):
                result = self.check(HEAD_REF=head, LONG_LIVED=written)
                self.assertEqual((result.code, result.calls), (0, []))
                self.assertTrue(
                    result.summary.startswith("### ➖ Sign-off: a promotion, nothing to check\n"),
                    result.summary,
                )

    def test_a_branch_that_joins_two_long_lived_names_is_no_promotion(self):
        # Git allows a comma in a branch's name, and one splits the list of long-lived branches.
        result = self.check([signed(1, "")], HEAD_REF="Development,Preview", COMMITS="1")
        self.assertEqual(result.code, 1)
        self.assertIn(
            f"| {link(1)} | has no `Signed-off-by:`; commit with `-s` |\n", result.summary
        )

    def back_merge(self, commits, *routes, **env):
        """Runs the step for a back-merge, chore/back-merge-1-4-1 into Development, with each
        other long-lived branch's comparison with the base answered by ROUTES, or not found."""
        listing = route(COMMITS, listed(*commits))
        env = {"HEAD_REF": "chore/back-merge-1-4-1", "COMMITS": str(len(commits)), **env}
        return run(self.script, {**SIGN_OFF_ENV, **env}, [listing, *routes])

    def test_a_back_merge_leaves_out_the_commits_already_on_release(self):
        # A hotfix's squash commit and an earlier promotion's merge commit, already on Release,
        # were checked when they merged there, unsigned as GitHub may make them; the back-merge's
        # own merge commit is checked.
        carried = [signed(1, ""), signed(2, "Merge", parents=2)]
        on_release = {"commits": [{"sha": sha(1)}, {"sha": sha(2)}]}
        release = route(r"/compare/b{64}\.\.\.Release\?", on_release)
        result = self.back_merge([*carried, signed(3, parents=2)], release)
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ✅ Sign-off: 1 commit signed off\n\n"
            f"Checked that each commit {PULL} adds ends with a `Signed-off-by:` naming its "
            "author, beside any `Co-Authored-By:` lines, which certifies the Developer "
            "Certificate of Origin. A merge commit is held to it too, and commits by exempt "
            "accounts are left out. `chore/back-merge-1-4-1` is a back-merge, so each commit it "
            "carries that is already on another long-lived branch is left out: it was checked "
            "when it merged there.\n\n"
            f"- **Pull request:** {PULL}, from `chore/back-merge-1-4-1`\n"
            "- **Commits checked:** 1 of 3; left out: 2 already on another long-lived branch\n"
            "- **Sign-off must name:** the commit's author email, or for `dependabot[bot]`, "
            "`support@github.com`\n"
            "- **Exempt accounts:** `ci-bot`\n",
        )
        # Each other long-lived branch is compared with the base, which is left alone.
        compared = [a.split("...")[1] for call in result.calls for a in call if "/compare/" in a]
        self.assertEqual(
            compared,
            ["Experimental?per_page=100", "Preview?per_page=100", "Release?per_page=100"],
        )
        # Its own merge commit, unsigned, still fails. A branch cut from Release, against the
        # Hotfixes steps, adds no commit of its own, so it leaves nothing to check.
        result = self.back_merge([*carried, signed(3, "Merge", parents=2)], release)
        self.assertEqual(result.code, 1)
        self.assertTrue(result.summary.startswith("### ❌ Sign-off: 1 problem in 1 commit\n"))
        self.assertIn(
            f"| {link(3)} | has no `Signed-off-by:`; merge with `--signoff` |\n", result.summary
        )
        self.assertNotIn(sha(1)[:7], result.summary)
        result = self.back_merge(carried, release)
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ➖ Sign-off: every commit left out\n\n"
                f"Every commit {PULL} adds is already on another long-lived branch, so none was "
                "checked.\n"
            ),
            result.summary,
        )

    def test_only_a_back_merge_from_this_repository_leaves_out_commits(self):
        # A fork's branch of the same name, a topic branch, or a branch whose name runs on past the
        # version is compared with nothing, so each commit it carries is checked.
        release = route(r"/compare/", {"commits": [{"sha": sha(1)}]})
        for env in (
            {"HEAD_REPOSITORY": "someone/repo"},
            {"HEAD_REF": "fix/auth"},
            {"HEAD_REF": "chore/back-merge-1-4-1-more"},
        ):
            with self.subTest(env=env):
                result = self.back_merge([signed(1, ""), signed(3, parents=2)], release, **env)
                self.assertEqual(result.code, 1)
                self.assertFalse(result.called("GET", "/compare/"), result.calls)
                self.assertIn(
                    f"| {link(1)} | has no `Signed-off-by:`; commit with `-s` |\n", result.summary
                )
                self.assertNotIn("is a back-merge", result.summary)

    def test_a_branch_a_back_merge_cannot_compare_leaves_its_commits_checked(self):
        failed = route(
            r"/compare/b{64}\.\.\.Release\?", status=1, stderr="gh: Server Error (HTTP 502)"
        )
        result = self.back_merge([signed(1), signed(3, parents=2)], failed)
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "::warning title=Sign-off::Could not compare the base with Release, so the commits "
            "this pull request carries from it are checked too.\n",
            result.log,
        )
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Sign-off: 2 commits signed off, 1 branch not compared\n"
            ),
            result.summary,
        )
        self.assertTrue(
            result.summary.endswith(
                "\n\n#### Warnings (1)\n\n- Could not compare the base with `Release`, so the "
                "commits this pull request carries from it were checked too.\n"
            ),
            result.summary,
        )

    def test_a_run_that_checks_no_commit_says_why(self):
        cases = [
            ([signed(4, "", login="ci-bot")], "### ➖ Sign-off: every commit exempt\n\n"),
            ([], "### ⚠️ Sign-off: no commits checked\n\n"),
        ]
        whys = [
            f"Every commit {PULL} adds is by an exempt account, so none was checked.",
            f"The API listed no commits for {PULL}, so none was checked.",
        ]
        for (commits, heading), why in zip(cases, whys, strict=True):
            with self.subTest(why=why):
                result = self.check(commits)
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(result.summary.startswith(heading + why + "\n"), result.summary)

    def test_too_many_commits_fail_before_any_is_listed(self):
        result = self.check(COMMITS="251")
        self.assertEqual((result.code, result.calls), (1, []))
        self.assertIn("::error title=Sign-off::This pull request has 251 commits", result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ❌ Sign-off: 251 commits, more than can be checked\n\n"
                f"{PULL} has 251 commits, and the API lists at most 250 of a pull request's "
                "commits, so none was checked."
            )
        )

    def test_a_failed_listing_fails_and_says_why(self):
        result = self.check(status=1, stderr="gh: Not Found (HTTP 404)")
        self.assertEqual(result.code, 1)
        self.assertIn("gh: Not Found (HTTP 404)", result.log)
        # Only a 5xx is tried again.
        self.assertEqual((len(result.calls), result.waits), (1, []))
        self.assertTrue(
            result.summary.startswith(
                "### ❌ Sign-off: could not finish\n\n"
                f"Listing the commits of {PULL} failed, so none was checked: "
                "`gh: Not Found (HTTP 404)`\n"
            )
        )

    def test_a_brief_outage_is_tried_again(self):
        # A 5xx, an error page gh cannot read as JSON, and a dropped connection, each once.
        failures = [
            OUTAGE,
            "invalid character '<' looking for beginning of value",
            'Get "https://api.github.com/repos/owner/repo/pulls/12/commits": EOF',
        ]
        for stderr in failures:
            with self.subTest(stderr=stderr):
                outage = route(COMMITS, status=1, stderr=stderr, times=1)
                listing = route(COMMITS, listed(signed(1)))
                result = run(self.script, SIGN_OFF_ENV, [outage, listing])
                self.assertEqual(result.code, 0, result.log)
                self.assertEqual((len(result.calls), result.waits), (2, ["10"]))
                self.assertNotIn(stderr, result.log)
                self.assertTrue(result.summary.startswith("### ✅ Sign-off: "), result.summary)

    def test_an_outage_that_lasts_fails_after_three_tries(self):
        result = self.check(status=1, stderr=OUTAGE)
        self.assertEqual(result.code, 1)
        self.assertEqual((len(result.calls), result.waits), (3, ["10", "30"]))
        self.assertEqual(result.log.count(OUTAGE), 1)
        self.assertTrue(result.summary.startswith("### ❌ Sign-off: could not finish\n"))

    def test_a_listing_error_in_the_log_cannot_run_a_workflow_command(self):
        tokens = []
        for _ in range(2):
            result = self.check(status=1, stderr=GH_FORGED)
            self.assertEqual(result.code, 1)
            self.assertIn("y ##[warning]Forged (HTTP 502)", result.log)
            tokens.append(only_stopped(self, result.log))
        self.assertNotEqual(*tokens)

    def test_a_fork_and_its_branch_show_as_code(self):
        cases = [("someone/fork", " in `someone/fork`"), ("", " in a deleted fork")]
        for fork, where in cases:
            with self.subTest(fork=fork):
                result = self.check([signed(1)], HEAD_REF=HOSTILE, HEAD_REPOSITORY=fork)
                self.assertIn(
                    f"- **Pull request:** {PULL}, from {AS_CODE}{where}\n", result.summary
                )
                assert_escaped(self, result.summary)

    def test_a_malformed_sign_off_shows_as_code_on_one_line(self):
        # A sign-off in another form is quoted, so it could carry a link, or a line break to start
        # a heading: each shows as code, on one line. An address is never quoted at all.
        commits = [
            signed(1, f"Signed-off-by: Ada {FORGED}"),
            signed(2, f"Signed-off-by: Ada <{FORGED}>"),
            signed(3, email=HOSTILE),
        ]
        result = self.check(commits, COMMITS="3", HEAD_REF=HOSTILE)
        self.assertEqual(result.code, 1)
        self.assertIn(
            f"| {link(1)} | its sign-off, `Signed-off-by: Ada [review](https://evil.example) # "
            "Forged heading`, is not `Signed-off-by: Name <email>` |\n",
            result.summary,
        )
        self.assertEqual(result.summary.count("names another address than"), 2)
        self.assertEqual(result.summary.count("evil.example"), 2, result.summary)
        # The summary is read as Markdown reads it, a lone CR ending a line, so a forged heading
        # would start a line.
        self.assertNotRegex(result.summary, r"(?m)^#+ Forged")
        assert_escaped(self, result.summary)

    def test_the_line_after_a_sign_off_shows_as_code_on_one_line(self):
        # The line below a sign-off is quoted, so it could carry a link, a tag, a cell's end or a
        # line break that starts a heading: each shows as code, on one line.
        commits = [
            signed(1, f"Signed-off-by: Ada <ada@example.com>\n{HOSTILE}"),
            signed(2, f"Signed-off-by: Ada <ada@example.com>\n{FORGED}"),
        ]
        result = self.check(commits, COMMITS="2")
        self.assertEqual(result.code, 1)
        self.assertIn(
            f"| {link(1)} | its `Signed-off-by:` is not at the end, beside the co-authors: "
            "`` x](https://evil.example)\\|<img src=x>@someone` `` follows it |\n"
            f"| {link(2)} | its `Signed-off-by:` is not at the end, beside the co-authors: "
            "`[review](https://evil.example) # Forged heading` follows it |\n",
            result.summary,
        )
        self.assertNotRegex(result.summary, r"(?m)^#+ Forged")
        assert_escaped(self, result.summary)


if __name__ == "__main__":
    unittest.main()
