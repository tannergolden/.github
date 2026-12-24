"""Pull Request Checks: the summary each job writes, Sign-off, Conventional commits and Branch flow,
run as the workflow runs each step with a fake gh: the outcome, what was checked, each problem
where it is, the cut of a long list, and outside text escaped."""

import re
import unittest

from fake_api import needs_yq
from fake_gh import HOSTILE, route, run, step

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
    return f"[`{sha(n)[:12]}`]({SERVER}/owner/repo/pull/12/commits/{sha(n)})"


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
            f"compare them with `git log -1 --format='%ae%n%b' {sha(3)[:12]}` |\n"
            f"| {link(4)} | the sign-off names another address than the commit's author email, or "
            "`support@github.com`, set for `dependabot[bot]`; compare them with "
            f"`git log -1 --format='%ae%n%b' {sha(4)[:12]}` |\n",
            result.summary,
        )
        assert_escaped(self, result.summary)
        # The annotations are as they were.
        self.assertIn(f"::error title=Sign-off::Commit {sha(1)[:12]}: has no", result.log)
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
                f"::error title=Sign-off::Commit {sha(n)[:12]}: its sign-off, '{line}', is not "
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
            f"::error title=Sign-off::Commit {sha(3)[:12]}: has no 'Signed-off-by:'; merge with "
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
        self.assertNotIn(sha(1)[:12], result.summary)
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


LINT_ENV = {
    "REPOSITORY": "owner/repo",
    "NUMBER": "12",
    "COMMITS": "1",
    "HEAD_REF": "fix/auth",
    "HEAD_REPOSITORY": "owner/repo",
    "BASE_REF": "Development",
    "BASE_SHA": BASE_SHA,
    "TITLE": "fix(auth): 🐛 accept early tokens",
    "BODY": "Accepts tokens issued a moment early.",
    "PR_AUTHOR": "ada",
    "TYPES": "feat, fix",
    "REQUIRE_SCOPE": "true",
    "REQUIRE_EMOJI": "true",
    "EMOJI_EXEMPT": "dependabot[bot]",
    "MAX_LENGTH": "72",
    "MAX_PR_LENGTH": "65",
    "REQUIRE_BODY": "true",
    "REQUIRE_VALIDATION": "true",
    "EXEMPT": "",
    "LONG_LIVED": LONG_LIVED,
    "GITHUB_SERVER_URL": SERVER,
}
RULES = (
    "- **Rules:** types `feat`, `fix`; scope required; emoji required, not in commits by "
    "`dependabot[bot]` on their own pull requests; body required; validation list checked where "
    "the section is present; titles at most 72 characters, a pull request's at most 65; commits by "
    "`dependabot[bot]` on their own pull requests may start with a capital and run longer\n"
)


def commit(n, title="fix(auth): 🐛 accept early tokens", body="Why it changes.", login="ada"):
    """Commit N as the API lists it for the Conventional commits step."""
    return listed_commit(n, f"{title}\n\n{body}".rstrip(), login=login)


@needs_yq
class ConventionalCommits(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(
            WORKFLOW, "conventional-commits", "Check the title, description and commits"
        )

    def check(self, commits=(), status=0, stderr="", routes=(), **env):
        found = [route(COMMITS, listed(*commits), status=status, stderr=stderr), *routes]
        return run(self.script, {**LINT_ENV, **env}, found)

    def test_the_exempt_logins_come_from_conventional_commits_exempt_authors(self):
        _, env = step(WORKFLOW, "conventional-commits", "Check the title, description and commits")
        self.assertEqual(env["EXEMPT"], "${{ inputs.conventional-commits-exempt-authors }}")

    def test_a_clean_pull_request_passes_and_lists_the_commits_checked(self):
        result = self.check([commit(1)])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ✅ Conventional commits: title, description and 1 commit pass\n\n"
            f"Checked the title, description and commits of {PULL} against Conventional "
            "Commits, as the account's standard narrows it.\n\n"
            f"- **Pull request:** {PULL}, from `fix/auth` into `Development`\n"
            "- **Title:** passes\n"
            "- **Description:** passes\n"
            "- **Commits checked:** 1 of 1\n" + RULES + "- **Exempt accounts:** none\n\n"
            "<details><summary>1 commit checked</summary>\n\n"
            f"- {link(1)} fix\\(auth\\): 🐛 accept early tokens\n\n"
            "</details>\n",
        )

    def test_each_problem_names_where_it_is(self):
        commits = [
            commit(1, "fix(auth)!: 🐛 drop old tokens", ""),
            commit(2, login="ci-bot"),
        ]
        result = self.check(commits, TITLE="fix: 🐛 Accept early tokens", BODY="", EXEMPT="ci-bot")
        self.assertEqual(result.code, 1)
        self.assertTrue(result.summary.startswith("### ❌ Conventional commits: 6 problems\n"))
        self.assertIn(
            "- **Title:** 2 problems\n"
            "- **Description:** 1 problem\n"
            "- **Commits checked:** 1 of 2; left out: 1 by exempt accounts\n",
            result.summary,
        )
        self.assertIn(
            "- **Exempt accounts:** `ci-bot`: their commits are left out and their pull request "
            "titles have no length limit\n",
            result.summary,
        )
        self.assertIn(
            "| Where | Problem |\n"
            "| --- | --- |\n"
            "| Title | has no scope |\n"
            "| Title | subject starts with a capital |\n"
            "| Description | the description is empty, and it is the record the squash commit "
            "links to |\n"
            f"| {link(1)} | marks a breaking change with '\\!' but has no 'BREAKING CHANGE:' "
            "footer |\n"
            f"| {link(1)} | marks a breaking change that the pull request's title, all the squash "
            "merge keeps, does not; add '\\!' and a 'BREAKING CHANGE:' footer there, or drop this "
            "mark if nothing breaks |\n"
            f"| {link(1)} | has no body saying why |\n",
            result.summary,
        )
        self.assertIn("<details><summary>1 commit checked</summary>", result.summary)
        self.assertIn(
            "::error title=Conventional commits::Pull request: title has no scope\n"
            "::error title=Conventional commits::Pull request: title subject starts with a "
            "capital\n",
            result.log,
        )

    def test_each_wrong_validation_line_shows_in_its_row(self):
        # The message for an item in another form is over 200 characters before it quotes the line,
        # so rows cut there were all the same. One wrong only in its spacing has the longest one.
        lines = ["- [x] unit tests pass", "- lint passes", f"-  Pass on Head: {'x' * 80}"]
        section = "\n".join(lines)
        body = f"Why.\n\n## Validation\n\n{section}\n\nNot verified: nothing.\n"
        result = self.check([commit(1)], BODY=body)
        self.assertEqual(result.code, 1)
        rows = [row for row in result.summary.split("\n") if row.startswith("| Description |")]
        ends = [
            "and the check: '\\- \\[x\\] unit tests pass' |",
            "and the check: '\\- lint passes' |",
            "its spacing is wrong: use single plain spaces, and none before the dash |",
        ]
        self.assertEqual(len(rows), len(ends), result.summary)
        for row, end in zip(rows, ends, strict=True):
            self.assertTrue(row.endswith(end), row)

    def test_a_longer_number_leaves_the_title_less_room(self):
        # The squash merge adds ' (#<number>)' to the title, and the commit it makes holds at most
        # 72 characters: up to pull request 999 that leaves the 65 the input sets, and from 1000,
        # one fewer.
        title = "fix(auth): 🐛 accept tokens issued a moment early by a quick clock"
        self.assertEqual(len(title), 65)
        for number, room in (("999", 65), ("1000", 64)):
            with self.subTest(number=number):
                commits = route(rf"pulls/{number}/commits", listed(commit(1)))
                result = run(self.script, {**LINT_ENV, "NUMBER": number, "TITLE": title}, [commits])
                self.assertEqual(result.code, 0 if room == 65 else 1, result.log)
                self.assertIn(
                    f"titles at most 72 characters, a pull request's at most {room};",
                    result.summary,
                )
        self.assertIn("| Title | is 65 characters; the most is 64 |\n", result.summary)
        self.assertIn(
            "::error title=Conventional commits::Pull request: title is 65 characters; the most "
            "is 64\n",
            result.log,
        )

    def test_a_commit_title_may_be_longer_than_a_pull_request_s(self):
        # A commit's title is held to max-title-length alone, since no squash merge adds a number.
        title = "fix(auth): 🐛 accept tokens issued a moment early by a quick clock "
        for length, code in ((70, 0), (72, 0), (73, 1)):
            with self.subTest(length=length):
                result = self.check([commit(1, title.ljust(length, "x"))])
                self.assertEqual(result.code, code, result.log)

    def test_a_tool_s_commit_may_start_with_a_capital_and_run_long(self):
        # Dependabot picks the case and the length itself, and a person can edit only its pull
        # request's title, which keeps every rule.
        long = "build(deps): Bump tannergolden/.github/.github/workflows/baseline-checks.yml"
        self.assertEqual(len(long), 76)
        env = {"TYPES": "build", "PR_AUTHOR": "dependabot[bot]"}
        good = "build(deps): 📦 bump the workflows group"
        result = self.check([commit(1, long, login="dependabot[bot]")], TITLE=good, **env)
        self.assertEqual(result.code, 0, result.log)
        # Its other rules hold, and a person's commit keeps them all. So does one that claims to be
        # the tool's, with its email address as the author, on a person's pull request.
        result = self.check([commit(1, f"{long}.", login="dependabot[bot]")], TITLE=good, **env)
        self.assertIn(f"| {link(1)} | title subject ends with a full stop |\n", result.summary)
        self.assertTrue(result.summary.startswith("### ❌ Conventional commits: 1 problem\n"))
        for login, opened_by in (("ada", "dependabot[bot]"), ("dependabot[bot]", "ada")):
            with self.subTest(login=login, opened_by=opened_by):
                listed = commit(1, long, login=login)
                result = self.check([listed], TITLE=good, **{**env, "PR_AUTHOR": opened_by})
                self.assertEqual(result.code, 1)
                for problem in (
                    "is 76 characters; the most is 72",
                    "has no emoji between the colon and the subject",
                    "subject starts with a capital",
                ):
                    self.assertIn(f"| {link(1)} | title {problem} |\n", result.summary)
        title = "build(deps): 📦 Bump the workflows group ".ljust(66, "x")
        result = self.check([commit(1, long, login="dependabot[bot]")], TITLE=title, **env)
        self.assertEqual(result.code, 1)
        self.assertIn(
            "| Title | is 66 characters; the most is 65 |\n"
            "| Title | subject starts with a capital |\n",
            result.summary,
        )

    def test_an_exempt_account_s_title_has_no_length_limit(self):
        title = "fix(auth): 🐛 accept early tokens ".ljust(85, "x")
        result = self.check([commit(1)], TITLE=title, PR_AUTHOR="ci-bot", EXEMPT="ci-bot")
        self.assertEqual(result.code, 0, result.log)
        result = self.check([commit(1)], TITLE=title, EXEMPT="ci-bot")
        self.assertEqual(result.code, 1)
        self.assertIn("| Title | is 85 characters; the most is 65 |\n", result.summary)

    def test_a_promotion_checks_only_its_title_and_description(self):
        result = self.check(HEAD_REF="Development", TITLE="chore(promotion): 🚀 promote")
        self.assertEqual((result.code, result.calls), (1, []))
        self.assertTrue(result.summary.startswith("### ❌ Conventional commits: 1 problem\n\n"))
        self.assertIn(
            f"`Development` is a long-lived branch, so {PULL} is a promotion: its commits were "
            "checked when they merged, and only its title and description were checked here.",
            result.summary,
        )
        self.assertIn("| Title | type 'chore' is not one of: feat, fix |", result.summary)
        result = self.check(HEAD_REF="Development")
        self.assertEqual((result.code, result.calls), (0, []))
        self.assertTrue(
            result.summary.startswith("### ✅ Conventional commits: title and description pass\n")
        )
        self.assertIn(
            "- **Commits checked:** none: a promotion's commits were checked when they merged\n",
            result.summary,
        )
        self.assertNotIn("<details>", result.summary)

    def test_a_long_lived_list_written_over_lines_names_each_promotion(self):
        # A YAML block scalar gives the list its line breaks, and one at its end.
        written = "Experimental, Development,\nPreview, Release\n"
        for head in ("Experimental", "Preview", "Release"):
            with self.subTest(head):
                result = self.check(HEAD_REF=head, LONG_LIVED=written)
                self.assertEqual((result.code, result.calls), (0, []))
                self.assertIn(
                    "- **Commits checked:** none: a promotion's commits were checked when they "
                    "merged\n",
                    result.summary,
                )

    def test_a_branch_that_joins_two_long_lived_names_is_no_promotion(self):
        # Git allows a comma in a branch's name, and one splits the list of long-lived branches.
        result = self.check([commit(1, body="")], HEAD_REF="Development,Preview")
        self.assertEqual(result.code, 1)
        self.assertIn(f"| {link(1)} | has no body saying why |\n", result.summary)

    def test_too_many_commits_or_a_failed_listing_checks_nothing_and_says_why(self):
        result = self.check(COMMITS="300")
        self.assertEqual((result.code, result.calls), (1, []))
        self.assertIn(
            "::error title=Conventional commits::This pull request has 300 commits", result.log
        )
        self.assertTrue(
            result.summary.startswith(
                "### ❌ Conventional commits: 300 commits, more than can be checked\n\n"
                f"{PULL} has 300 commits, and the API lists at most 250 of a pull request's "
                "commits, so none was checked, and neither were its title and description."
            )
        )
        result = self.check(status=1, stderr="gh: Bad credentials (HTTP 401)")
        self.assertEqual(result.code, 1)
        self.assertIn("gh: Bad credentials (HTTP 401)", result.log)
        self.assertFalse(result.called("GET", "/compare/"))
        # Only a 5xx is tried again.
        self.assertEqual((len(result.calls), result.waits), (1, []))
        self.assertTrue(
            result.summary.startswith(
                "### ❌ Conventional commits: could not finish\n\n"
                f"Listing the commits of {PULL} failed, so nothing was checked, its title and "
                "description included: `gh: Bad credentials (HTTP 401)`\n"
            )
        )

    def test_a_listing_error_in_the_log_cannot_run_a_workflow_command(self):
        tokens = []
        for _ in range(2):
            result = self.check(status=1, stderr=GH_FORGED)
            self.assertEqual(result.code, 1)
            self.assertIn("y ##[warning]Forged (HTTP 502)", result.log)
            tokens.append(only_stopped(self, result.log))
        self.assertNotEqual(*tokens)

    def test_a_brief_outage_is_tried_again(self):
        outage = route(COMMITS, status=1, stderr=OUTAGE, times=1)
        result = run(self.script, LINT_ENV, [outage, route(COMMITS, listed(commit(1)))])
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(result.waits, ["10"])
        self.assertEqual(sum(COMMITS in " ".join(call) for call in result.calls), 2)
        self.assertNotIn(OUTAGE, result.log)
        self.assertTrue(result.summary.startswith("### ✅ Conventional commits: "))

    def test_an_outage_that_lasts_fails_after_three_tries(self):
        result = self.check(status=1, stderr=OUTAGE)
        self.assertEqual(result.code, 1)
        self.assertEqual((len(result.calls), result.waits), (3, ["10", "30"]))
        self.assertEqual(result.log.count(OUTAGE), 1)
        self.assertTrue(result.summary.startswith("### ❌ Conventional commits: could not finish"))

    def test_a_commit_already_on_another_long_lived_branch_is_left_out(self):
        # Commit 1 reached Experimental first, so it was checked when it merged there.
        compared = route(
            rf"/compare/{BASE_SHA}\.\.\.Experimental\?",
            {"commits": [{"sha": sha(1)}, {"sha": sha(9)}]},
        )
        commits = [commit(1, body=""), commit(2)]
        result = self.check(commits, routes=[compared], COMMITS="2")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ✅ Conventional commits: title, description and 1 commit pass\n\n"
                f"Checked the title, description and commits of {PULL} against Conventional "
                "Commits, as the account's standard narrows it. A commit already on another "
                "long-lived branch was checked when it merged there, so it is left out.\n"
            ),
            result.summary,
        )
        self.assertIn(
            "- **Commits checked:** 1 of 2; left out: 1 already on another long-lived branch\n",
            result.summary,
        )
        self.assertIn(
            f"<details><summary>1 commit checked</summary>\n\n- {link(2)} ", result.summary
        )
        self.assertNotIn(sha(1)[:12], result.summary)
        self.assertIn("checked when they merged there: 1", result.log)

    def test_a_branch_that_cannot_be_compared_is_a_warning(self):
        # Its commits are checked too, so the check can still pass, and the summary names the
        # branch as the annotation does.
        name = "x](https://evil.example)|<img>@someone`"
        failed = route(r"/compare/", status=1, stderr="gh: Server Error (HTTP 502)")
        result = self.check([commit(1)], routes=[failed], LONG_LIVED=f"Development, {name}")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ⚠️ Conventional commits: title, description and 1 commit pass, 1 branch "
                "not compared\n"
            ),
            result.summary,
        )
        self.assertIn(
            "#### Warnings (1)\n\n- Could not compare the base with "
            "`` x](https://evil.example)|<img>@someone` ``, so the commits this pull request "
            "carries from it were checked too.\n",
            result.summary,
        )
        assert_escaped(self, result.summary)
        self.assertIn(
            f"::warning title=Conventional commits::Could not compare the base with {name},",
            result.log,
        )
        result = self.check([commit(1, body="")], routes=[failed])
        self.assertEqual(result.code, 1)
        self.assertTrue(result.summary.startswith("### ❌ Conventional commits: 1 problem\n"))
        self.assertIn("#### Warnings (3)\n", result.summary)

    def test_long_lists_stop_at_50_and_the_log_has_every_one(self):
        commits = [commit(n, f"fix(auth): 🐛 change {n}", "") for n in range(1, 56)]
        result = self.check(commits, COMMITS="55")
        self.assertEqual(result.code, 1)
        self.assertIn("#### Problems (55)\n", result.summary)
        self.assertEqual(result.summary.count("| has no body saying why |"), 50)
        self.assertIn("<details><summary>55 commits checked</summary>", result.summary)
        self.assertIn("change 50\n", result.summary)
        self.assertNotIn("change 51", result.summary)
        self.assertEqual(result.summary.count("…and 5 more, listed in the log."), 2)
        self.assertEqual(result.log.count("::error title=Conventional commits::"), 55)
        self.assertIn(f"{sha(55)[:12]} fix(auth): 🐛 change 55", result.log)

    def test_a_title_listed_in_the_log_cannot_run_a_workflow_command(self):
        # The runner reads a CR as the start of a new line, which could pass for a workflow
        # command, and runs a ##[ command anywhere in a line: each title the log lists stays on
        # one line, and commands stay stopped while the list prints.
        forged = [
            "fix(auth): 🐛 x\r::warning title=Forged::Injected",
            "fix(auth): 🐛 x\x1b[31m ##[warning]Forged",
        ]
        commits = [commit(n) for n in range(1, 51)] + [commit(51, forged[0]), commit(52, forged[1])]
        tokens = []
        for _ in range(2):
            result = self.check(commits, COMMITS="52", HEAD_REPOSITORY="someone/fork")
            self.assertEqual(result.code, 0, result.log)
            self.assertIn(
                f"{sha(51)[:12]} fix(auth): 🐛 x ::warning title=Forged::Injected\n", result.log
            )
            # A control character that is no whitespace shows as its code, so none can color or
            # hide part of the log.
            self.assertIn(
                f"{sha(52)[:12]} fix(auth): 🐛 x\\x1b[31m ##[warning]Forged\n", result.log
            )
            tokens.append(only_stopped(self, result.log))
        # A new token each run, so no title can name the one that resumes commands.
        self.assertNotEqual(*tokens)

    def test_outside_text_is_escaped(self):
        scope = "x]|<img src=x>@someone`"
        commits = [
            commit(1, f"fix(auth): 🐛 add {HOSTILE}"),
            commit(2, f"fix({scope}): 🐛 add it"),
        ]
        env = {"HEAD_REF": HOSTILE, "BASE_REF": HOSTILE, "TITLE": HOSTILE, "COMMITS": "2"}
        result = self.check(commits, **env)
        self.assertEqual(result.code, 1)
        self.assertIn(
            f"- **Pull request:** {PULL}, from {AS_CODE} into {AS_CODE}\n", result.summary
        )
        self.assertIn(
            f"| {link(2)} | title scope 'x\\]\\|\\<img src=x\\>\\@someone\\`' is not a "
            "kebab\\-case noun |",
            result.summary,
        )
        self.assertIn(
            f"- {link(1)} fix\\(auth\\): 🐛 add x\\]\\(https\\://evil\\.example\\)\\|\\<img "
            "src=x\\>\\@someone\\`\n",
            result.summary,
        )
        assert_escaped(self, result.summary)

    def test_a_tag_mention_link_or_heading_in_a_title_is_escaped(self):
        # A scope is quoted in its problem, and a title shows in the commits checked: a tag, a
        # mention, a cell's end, a link or a line break in either is escaped.
        scope = "<img src=https://evil.example/p.png> @someone|x`"
        commits = [
            commit(1, f"fix(auth): 🐛 add {FORGED}", f"Why.\n\nSigned-off-by: Ada <{FORGED}>"),
            commit(2, f"fix(auth): 🐛 add {HOSTILE}"),
        ]
        env = {"TITLE": f"fix({scope}): 🐛 add a flag", "COMMITS": "2", "HEAD_REF": HOSTILE}
        result = self.check(commits, **env)
        self.assertEqual(result.code, 1)
        self.assertIn(
            "| Title | scope '\\<img src=https\\://evil\\.example/p\\.png\\> \\@someone\\|x\\`' is "
            "not a kebab\\-case noun |\n",
            result.summary,
        )
        self.assertIn(
            f"- {link(1)} fix\\(auth\\): 🐛 add \\[review\\]\\(https\\://evil\\.example\\) \\# "
            "Forged heading\n"
            f"- {link(2)} fix\\(auth\\): 🐛 add x\\]\\(https\\://evil\\.example\\)\\|\\<img "
            "src=x\\>\\@someone\\`\n",
            result.summary,
        )
        # The summary is read as Markdown reads it, a lone CR ending a line, so a forged heading
        # would start a line.
        self.assertNotRegex(result.summary, r"(?m)^#+ Forged")
        assert_escaped(self, result.summary)


FLOW_ENV = {
    "HEAD_REF": "feat/sign-in",
    "SAME_REPOSITORY": "true",
    "BASE_REF": "Development",
    "DEFAULT_BRANCH": "Development",
    "PR_AUTHOR": "ada",
    "TYPES": "feat, fix, build",
    "TOOLS": "dependabot[bot]",
}


@needs_yq
class BranchFlow(unittest.TestCase):
    def setUp(self):
        self.script, _ = step(WORKFLOW, "branch-flow", "Check the branch name and the path")

    def check(self, **env):
        return run(self.script, {**FLOW_ENV, **env})

    def test_a_topic_branch_into_the_default_branch_passes(self):
        result = self.check()
        self.assertEqual(result.code, 0, result.log)
        self.assertEqual(
            result.summary,
            "### ✅ Branch flow: `feat/sign-in` into `Development`, a topic branch\n\n"
            "A topic branch, named `<type>/<topic>`, merges into the default branch, "
            "`Development`, into Experimental for a spike, or into the topic branch it stacks "
            "on; never into Preview or Release.\n\n"
            "- **Head:** `feat/sign-in`\n"
            "- **Base:** `Development`, the default branch\n"
            "- **Rule:** topic branch\n",
        )

    def test_each_path_names_the_rule_it_follows(self):
        cases = [
            ("Development", "Preview", "promotion", "A promotion goes one tier up"),
            (
                "chore/back-merge-1-4-1",
                "Development",
                "back-merge",
                "The back-merge is the one path back down",
            ),
            ("hotfix/token-expiry", "Release", "hotfix", "A hotfix branch, named"),
            ("feat/spike", "Experimental", "topic branch", "A topic branch, named"),
        ]
        for head, base, rule, lead in cases:
            with self.subTest(rule=rule):
                result = self.check(HEAD_REF=head, BASE_REF=base)
                self.assertEqual(result.code, 0, result.log)
                self.assertTrue(
                    result.summary.startswith(
                        f"### ✅ Branch flow: `{head}` into `{base}`, a {rule}\n\n{lead}"
                    ),
                    result.summary,
                )
                self.assertIn(f"- **Rule:** {rule}\n", result.summary)

    def test_a_wrong_path_or_name_lists_each_problem(self):
        cases = [
            (
                {"BASE_REF": "Release"},
                "1 problem, `feat/sign-in` into `Release`",
                "- a topic branch merges into the default branch, Development, into Experimental "
                "for a spike, or stacks on another topic branch, never into Release: only a "
                "hotfix goes into Release",
            ),
            (
                {"HEAD_REF": "Preview", "BASE_REF": "Development"},
                "1 problem, `Preview` into `Development`",
                "- Preview does not merge into Development: a promotion goes one tier up, and "
                "Release comes back into Development only on a "
                "chore/back\\-merge\\-\\<x\\>\\-\\<y\\>\\-\\<z\\> branch",
            ),
            (
                {"HEAD_REF": "Development", "SAME_REPOSITORY": "false", "BASE_REF": "Development"},
                "1 problem, `Development` into `Development`",
                "- 'Development' is not '\\<type\\>/\\<topic\\>' in lowercase words joined by "
                "hyphens, such as feat/sign\\-in\\-page",
            ),
            (
                {"BASE_REF": "Archived"},
                "1 problem, `feat/sign-in` into `Archived`",
                "- Archived takes no pull requests",
            ),
            (
                {"HEAD_REF": "hotfix/token-expiry"},
                "1 problem, `hotfix/token-expiry` into `Development`",
                "- a hotfix branch merges into Release, not Development",
            ),
            (
                {"HEAD_REF": "misc/sign-in"},
                "1 problem, `misc/sign-in` into `Development`",
                "- 'misc/sign\\-in' starts with 'misc', which is not one of: hotfix, build, feat, "
                "fix",
            ),
            (
                {"BASE_REF": "development"},
                "1 problem, `feat/sign-in` into `development`",
                "- 'development' differs from a long\\-lived branch's name only in letter case",
            ),
        ]
        for env, outcome, row in cases:
            with self.subTest(outcome=outcome):
                result = self.check(**env)
                self.assertEqual(result.code, 1)
                self.assertTrue(
                    result.summary.startswith(f"### ❌ Branch flow: {outcome}\n"), result.summary
                )
                self.assertIn(f"#### Problems (1)\n\n{row}\n", result.summary)
                self.assertIn("::error title=Branch flow::", result.log)
        result = self.check(HEAD_REF="Development", SAME_REPOSITORY="false")
        self.assertIn("- **Head:** `Development`, from a fork\n", result.summary)

    def test_the_back_merge_comes_from_its_own_branch_into_development(self):
        # Release comes back down on a branch cut from Development and named after the hotfix's
        # version, whatever the types list holds; Release itself merges into no other branch.
        cases = [
            (
                {"HEAD_REF": "Release", "BASE_REF": "Development"},
                "promotion",
                "- Release does not merge into Development: a promotion goes one tier up, and "
                "Release comes back into Development only on a "
                "chore/back\\-merge\\-\\<x\\>\\-\\<y\\>\\-\\<z\\> branch",
            ),
            (
                {"HEAD_REF": "chore/back-merge-1-4-1", "BASE_REF": "Preview"},
                "back-merge",
                "- a back\\-merge branch merges into Development, not Preview",
            ),
        ]
        for env, rule, row in cases:
            with self.subTest(head=env["HEAD_REF"]):
                result = self.check(**env)
                self.assertEqual(result.code, 1)
                self.assertIn(f"- **Rule:** {rule}\n", result.summary)
                self.assertIn(f"#### Problems (1)\n\n{row}\n", result.summary)
        # A fork's branch of that name, or a name that is not the version's three numbers, is a
        # topic branch.
        for env in (
            {"HEAD_REF": "chore/back-merge-1-4-1", "SAME_REPOSITORY": "false"},
            {"HEAD_REF": "chore/back-merge-1-4"},
            {"HEAD_REF": "chore/back-merge-1-4-1-more"},
        ):
            with self.subTest(env=env):
                result = self.check(**env, TYPES="chore, fix")
                self.assertEqual(result.code, 0, result.log)
                self.assertIn("- **Rule:** topic branch\n", result.summary)

    def test_experimental_is_promoted_only_while_it_is_the_default(self):
        # Experimental is promoted once, as development starts, before Development becomes the
        # default. In development and once completed, it holds spikes and is never promoted.
        promotion = {"HEAD_REF": "Experimental", "BASE_REF": "Development"}
        for default in ("Development", "Release"):
            with self.subTest(default=default):
                result = self.check(**promotion, DEFAULT_BRANCH=default)
                self.assertEqual(result.code, 1)
                self.assertIn(
                    "#### Problems (1)\n\n- Experimental does not merge into Development once it "
                    "is no longer the default branch: it is promoted only once, as development "
                    "starts\n",
                    result.summary,
                )
        result = self.check(**promotion, DEFAULT_BRANCH="Experimental")
        self.assertEqual(result.code, 0, result.log)
        self.assertTrue(
            result.summary.startswith(
                "### ✅ Branch flow: `Experimental` into `Development`, a promotion\n\n"
                "A promotion goes one tier up: Experimental into Development once, while it is the "
                "default branch, as development starts; after that, Development into Preview and "
                "Preview into Release.\n"
            ),
            result.summary,
        )

    def test_nothing_else_is_promoted_while_experimental_is_the_default(self):
        # In the Experimental phase, work lands on Experimental and nothing is promoted until
        # Experimental itself is, as development starts.
        for head, base in (("Development", "Preview"), ("Preview", "Release")):
            with self.subTest(head=head):
                result = self.check(HEAD_REF=head, BASE_REF=base, DEFAULT_BRANCH="Experimental")
                self.assertEqual(result.code, 1)
                self.assertIn(
                    f"#### Problems (1)\n\n- {head} does not merge into {base} while Experimental "
                    "is the default branch: the one promotion before development starts is "
                    "Experimental into Development\n",
                    result.summary,
                )
                for default in ("Development", "Release"):
                    result = self.check(HEAD_REF=head, BASE_REF=base, DEFAULT_BRANCH=default)
                    self.assertEqual(result.code, 0, result.log)

    def test_the_topic_rule_names_each_place_once_whatever_the_default(self):
        # Experimental as the default takes spikes as the default branch, and Preview or Release
        # as the default still takes no topic branch, so neither is offered.
        cases = {
            "Experimental": (
                "merges into the default branch, `Experimental`, or into the topic branch it "
                "stacks on; never into Preview or Release.",
                "Release",
                "- a topic branch merges into the default branch, Experimental, or stacks on "
                "another topic branch, never into Release: only a hotfix goes into Release",
            ),
            "Release": (
                "merges into Experimental for a spike, or into the topic branch it stacks on; "
                "never into Preview or Release, even as the default branch.",
                "Release",
                "- a topic branch merges into Experimental for a spike, or stacks on another "
                "topic branch, never into Release, though it is the default branch: only a "
                "hotfix goes into Release",
            ),
            "Preview": (
                "merges into Experimental for a spike, or into the topic branch it stacks on; "
                "never into Preview or Release, even as the default branch.",
                "Preview",
                "- a topic branch merges into Experimental for a spike, or stacks on another "
                "topic branch, never into Preview, though it is the default branch: only the "
                "promotion from Development goes into Preview",
            ),
        }
        for default, (lead, base, row) in cases.items():
            with self.subTest(default=default):
                result = self.check(DEFAULT_BRANCH=default, BASE_REF=base)
                self.assertEqual(result.code, 1)
                self.assertIn(
                    f"\n\nA topic branch, named `<type>/<topic>`, {lead}\n\n", result.summary
                )
                self.assertIn(f"#### Problems (1)\n\n{row}\n", result.summary)
        # Experimental takes a spike whichever branch is the default.
        for default in ("Experimental", "Development", "Preview", "Release"):
            with self.subTest(spike=default):
                result = self.check(DEFAULT_BRANCH=default, BASE_REF="Experimental")
                self.assertEqual(result.code, 0, result.log)

    def test_a_tool_s_branch_needs_only_its_type_and_lowercase(self):
        result = self.check(
            HEAD_REF="build/npm_and_yarn/lodash-4.17.21", PR_AUTHOR="dependabot[bot]"
        )
        self.assertEqual(result.code, 0, result.log)
        self.assertIn(
            "`dependabot[bot]` names its own branches, so its branch needs only to start with "
            "`<type>/` and be in lowercase.",
            result.summary,
        )
        self.assertIn("- **Named by:** `dependabot[bot]`, a tool\n", result.summary)

    def test_a_tool_s_branch_without_its_type_or_in_capitals_fails(self):
        # The start of a tool's branch name is still held to the form: a type from the list,
        # then a slash, and lowercase throughout.
        prefix = (
            "must start with '<type>/' and be in lowercase; set the tool's branch name prefix and "
            "case"
        )
        default = "dependabot/npm_and_yarn/lodash-4.17.21"
        cases = {
            "deps/Bump-x": f"'deps/Bump-x' {prefix}",
            "Deps/x": f"'Deps/x' {prefix}",
            "build/nuget/Newtonsoft.Json-13.0.3": f"'build/nuget/Newtonsoft.Json-13.0.3' {prefix}",
            # The name Dependabot gives a branch when its ecosystem has no entry in dependabot.yml.
            default: f"'{default}' starts with 'dependabot'; set the tool's branch name prefix to "
            "one of: build, feat, fix",
        }
        for head, problem in cases.items():
            with self.subTest(head=head):
                result = self.check(HEAD_REF=head, PR_AUTHOR="dependabot[bot]")
                self.assertEqual(result.code, 1)
                self.assertTrue(
                    result.summary.startswith(
                        f"### ❌ Branch flow: 1 problem, `{head}` into `Development`\n"
                    ),
                    result.summary,
                )
                self.assertIn("- **Named by:** `dependabot[bot]`, a tool\n", result.summary)
                self.assertIn(f"::error title=Branch flow::{problem}\n", result.log)
        # The summary shows the remedy whole, whatever the list of types.
        types = "feat, fix, docs, style, refactor, perf, test, build, ci, chore, revert, security"
        result = self.check(HEAD_REF=default, PR_AUTHOR="dependabot[bot]", TYPES=types)
        self.assertIn(
            "; set the tool's branch name prefix to one of: build, chore, ", result.summary
        )

    def test_a_branch_name_cannot_change_its_annotation(self):
        # Git allows % in a branch name, and the runner decodes %25, %0D and %0A in a command's
        # message, so the name is escaped: feat/x%0Ay would otherwise split its annotation.
        result = self.check(HEAD_REF="feat/x%0Ay")
        self.assertEqual(result.code, 1)
        self.assertIn(
            "::error title=Branch flow::'feat/x%250Ay' is not '<type>/<topic>' in lowercase words "
            "joined by hyphens, such as feat/sign-in-page\n",
            result.log,
        )

    def test_a_hostile_branch_name_shows_as_code_or_escaped(self):
        result = self.check(HEAD_REF=HOSTILE)
        self.assertEqual(result.code, 1)
        self.assertTrue(
            result.summary.startswith(
                f"### ❌ Branch flow: 1 problem, {AS_CODE} into `Development`"
            )
        )
        self.assertIn(f"- **Head:** {AS_CODE}\n", result.summary)
        assert_escaped(self, result.summary)


if __name__ == "__main__":
    unittest.main()
