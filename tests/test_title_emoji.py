"""Title emoji: a title may lead its subject with any emoji, not only one Unicode files as a
symbol. Keycaps such as 1️⃣, and ‼️, ℹ️ or ↔️, start with a digit, a punctuation mark, a letter
or a math sign, and the check takes each of them. It knows an emoji by the Unicode properties Emoji
and Extended_Pictographic, not by Python's own Unicode data, so it takes an emoji newer than the
Python that runs it, and refuses a symbol that is no emoji. A title that ends at its emoji, as
GitHub sends one it has trimmed, is told it has no subject."""

import unittest

from fake_gh import needs_yq, route, run, step

# One emoji whose first code point is each kind Unicode files an emoji under, besides a symbol,
# and a few of the longest sequences: a skin tone, a tag flag, a two-letter flag and joined pairs.
# Then a lone regional indicator and a lone skin tone, each an emoji too, and U+1FAE9, an emoji
# Unicode 16.0 added, which the Python that runs the check may not know.
EMOJI = ["🐛", "1️⃣", "#️⃣", "‼️", "ℹ️", "↔️", "〰️", "◽", "🧑🏽‍🔬", "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "🇺🇸", "🙂‍↔️", "❤️‍🔥"]
EMOJI += ["🇦", "🏽", "\U0001fae9"]
# A first word that is not an emoji, though some are made of what an emoji can hold, and two
# symbols that are no emoji: a degree sign and a box-drawing line.
NOT_EMOJI = ["1", "#", "*", "^", "a️", "add", "°", "─"]
# Two emoji with nothing between them, where the title takes one: two symbols, two flags, a
# keycap and a symbol, and a joined sequence with a symbol after it that U+200D does not join.
TWO_EMOJI = ["🐛🐛", "✅🐛", "❤️🔥", "🇺🇸🇬🇧", "1️⃣2️⃣", "🧑🏽‍🔬🔬"]


@needs_yq
class TitleCheck(unittest.TestCase):
    """The Conventional commits step of pull-request-checks.yml, run on the pull request's title."""

    def setUp(self):
        self.script, _ = step(
            "pull-request-checks.yml",
            "conventional-commits",
            "Check the title, description and commits",
        )

    def lint(self, title):
        """Runs the step on a pull request with this title and no commit listed, so only the title
        can fail."""
        env = {
            "REPOSITORY": "owner/repo",
            "HEAD_REPOSITORY": "owner/repo",
            "HEAD_REF": "fix/something",
            "LONG_LIVED": "Development",
            "BASE_REF": "Development",
            "BASE_SHA": "0" * 64,
            "NUMBER": "1",
            "COMMITS": "1",
            "TITLE": title,
            "BODY": "Why.",
            "PR_AUTHOR": "someone",
            "TYPES": "feat, fix, docs",
            "REQUIRE_SCOPE": "true",
            "REQUIRE_EMOJI": "true",
            "EMOJI_EXEMPT": "",
            "MAX_LENGTH": "72",
            "MAX_PR_LENGTH": "65",
            "REQUIRE_BODY": "true",
            "REQUIRE_VALIDATION": "true",
            "EXEMPT": "",
        }
        return run(self.script, env, [route(r"/pulls/1/commits", [])])

    def test_any_emoji_leads_the_subject(self):
        for emoji in EMOJI:
            with self.subTest(emoji=emoji):
                done = self.lint(f"docs(readme): {emoji} explain the flag")
                self.assertEqual(done.code, 0, done.log)

    def test_a_word_that_is_not_an_emoji_still_fails(self):
        for word in NOT_EMOJI:
            with self.subTest(word=word):
                done = self.lint(f"docs(readme): {word} explain the flag")
                self.assertNotEqual(done.code, 0, done.log)
                self.assertIn("has no emoji between the colon and the subject", done.log)

    def test_an_emoji_with_no_subject_after_it_is_still_an_emoji(self):
        # GitHub trims a pull request's title, so one that ends at its emoji has no space after it.
        done = self.lint("docs(readme): ✨")
        self.assertNotEqual(done.code, 0, done.log)
        self.assertIn("title has no subject", done.log)
        self.assertNotIn("has no emoji", done.log)

    def test_two_emoji_fail_as_two(self):
        for word in TWO_EMOJI:
            with self.subTest(word=word):
                done = self.lint(f"docs(readme): {word} explain the flag")
                self.assertNotEqual(done.code, 0, done.log)
                self.assertIn("has 2 emoji between the colon and the subject, not one", done.log)


if __name__ == "__main__":
    unittest.main()
