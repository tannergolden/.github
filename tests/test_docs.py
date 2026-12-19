"""Docs: each block in docs/ that doc_blocks.py writes matches the workflow file it comes from, so a
page never shows an input, a permission or a caller the files no longer hold, and every universal
workflow has a page that holds a block of each kind from it.

The hand-written tables are checked against the code too: each message a table quotes is one its
workflow or script prints, Labels lists the labels LABELS holds, and the table of the checks the
calls report names the jobs of each workflow that CHECK_JOBS requires."""

import bisect
import difflib
import functools
import re
import unittest
from unittest import mock

import doc_blocks
from fake_api import load, needs_yq

PAGE = doc_blocks.DOCS / "distribution" / "Example.md"
# The kinds of block a universal workflow's page holds from its workflow file. The caller blocks
# are in Callers.
WORKFLOW_BLOCKS = ("inputs", "outputs", "jobs", "calling-job")

# The tables that quote what a run prints, by the heading of their first column: the code spans in
# that column are the messages.
QUOTES = {"The run says", "What you see", "Line", "Heading"}
# The workflow whose messages a page quotes, for a page whose generated blocks name none.
PRINTED_BY = {
    "Calling-The-Workflows.md": ".github-settings.yml",
    "Repository-Settings-Workflow.md": ".github-settings.yml",
}
# A placeholder, such as <tag> or <calling job>, or an ellipsis: in a message, either stands for
# any text.
PLACEHOLDER = re.compile(r"<[^<>\s]+(?: [^<>\s]+)*>|…")
# GitHub's own error, as gh quotes it after a failed call, such as Not Found (HTTP 404). A page
# quotes it beside the message that carries it, and no file here prints it. Add GitHub's words
# here when a page quotes another of its errors.
GITHUB_ERROR = re.compile(r"(?:Not Found|Resource not accessible by integration) \(HTTP [0-9]{3}\)")
# A file's text as its language reads it: a YAML folded scalar is one line, Python's adjacent
# string literals are one, the plural() each workflow defines prints the count and the noun with
# an s, or the plural given, and a string added to an expression in parentheses holds its value.
FOLDED = re.compile(r"^( *)([\w-]+): >-?\n((?:\1  .*\n)+)", re.M)
ADJACENT = re.compile(r"""["'][ \t]*\n[ \t]*[rRfFbBuU]{0,2}["']""")
PLURAL = re.compile(
    r"""\{?\bplural\((?:[^()]|\([^()]*\))*?,\s*(["'])(.+?)\1(?:\s*,\s*(["'])(.+?)\3)?\s*\)\}?"""
)
ADDED = re.compile(r"""(["'])[ \t]*\+[ \t]*(\((?:[^()\n]|\([^()\n]*\))*\))""")
# Text the code prints none of: the body of the plural() a workflow defines, which would take any
# string as its noun, so a count's noun is the one its call gives, a string the code compares a
# value with, and a key: a string in a subscript, such as f["File"], or before the colon of a dict
# literal.
DEFINED = re.compile(r"^( *)def plural\(.*\n(?:\1[ \t]+\S.*\n)*", re.M)
COMPARED = re.compile(
    r"""(["'])[^"'\n]*\1[ \t]*(?:==|!=)(?:[ \t]*(["'])[^"'\n]*\2)?"""
    r"""|(?:==|!=)[ \t]*(["'])[^"'\n]*\3"""
)
SUBSCRIPT = re.compile(r"""(?<=[\w\])])\[[ \t]*(["'])[^"'\n]*\1[ \t]*\]""")
KEY = re.compile(r"""(?<=[{,\s])(["'])\w+\1(?=:[ \t])""")
# A workflow command's own text before the message it shows, such as ::error title=Links::.
COMMAND = re.compile(r"^::[a-z][a-z-]*(?: [^:]*)?::")
# A value the code fills in as it runs: a GitHub expression, a Python f-string field, a shell
# variable or command, or a printf conversion.
FILLED_IN = re.compile(
    r"\$\{\{[^}]*\}\}|\{[^{}\n]*(?:\{[^{}\n]*\}[^{}\n]*)*\}"
    r"|\$\{[^}\n]*\}|\$\((?:[^()\n]|\([^()\n]*\))*\)|\$[A-Za-z_][A-Za-z0-9_]*|\$[0-9@*#?]"
    r"|%[0-9.]*[sd]"
)
# A string a file holds: one in quotes, or a YAML value written plain.
QUOTED = re.compile(r"""(?<!\w)[rRfFbBuU]{0,2}(["'])((?:\\.|(?!\1)[^\\\n])*)\1""")
PLAIN = re.compile(r"""^[ \t]*(?:- )?[\w-]+:[ \t]+([^\s|>"'#].*?)[ \t]*$""", re.M)
# A value the code works out as it runs, so the file need not hold it: a number, such as 2, 1,000
# or the 002C of U+002C.
RUN_VALUE = re.compile(r"[0-9][0-9A-F,.]*")
# How a placeholder stands in a message, a value the code fills in in a string, a line break a
# string writes as \n, which no message spans, and what a string holds past an end of a message.
GAP, FILLED, BREAK, EDGE = "\x01", "\x00", "\x02", "\x03"
# A run of punctuation and spaces, with no letter, digit or icon.
PUNCTUATION = r"[ -/:-@\[-`{-~]*"


def render(kind, text, name="example.yml"):
    """A block rendered from a workflow file's text, as the page above would show it."""
    return doc_blocks.render(name, kind, PAGE, text, doc_blocks.parse(text)).strip("\n")


def cells(row):
    """A table row's cells, without their padding."""
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", row.strip())[1:-1]]


def reusable(inputs="", jobs="  check:\n    name: Check\n    permissions: {}\n"):
    """A reusable workflow's text, with the inputs and jobs given."""
    block = f"    inputs:\n{inputs}" if inputs else ""
    return f"on:\n  workflow_call:\n{block}permissions: {{}}\njobs:\n{jobs}"


def string_input(name, description, default=None):
    """An optional string input's lines; a default given as a list is written one item a line."""
    lines = f"      {name}:\n        description: {description}\n        type: string\n"
    if isinstance(default, list):
        return lines + "        default: |-\n" + "".join(f"          {item}\n" for item in default)
    if default is not None:
        return lines + f"        default: {default}\n"
    return lines


def table_rows(page, headings):
    """The rows of each hand-written table on a page whose first column has one of HEADINGS, as
    their line numbers and cells. A generated block's tables are left out."""
    inside, heading = False, None
    for number, line in enumerate(page.read_text("utf-8").splitlines(), 1):
        inside = (inside or bool(doc_blocks.START.match(line))) and line != doc_blocks.END
        if inside or not line.startswith("|"):
            heading = None
        elif heading is None:
            heading = cells(line)[0]
        elif heading in headings and not re.fullmatch(r"[|:\- ]+", line):
            yield number, cells(line)


def code_spans(cell):
    """The code spans in a table cell, with each escaped pipe as the pipe it shows."""
    return [m[2].strip().replace("\\|", "|") for m in re.finditer(r"(`+)(.+?)\1(?!`)", cell)]


def looked_up(message):
    """Whether a quoted message is looked up: a span with no space names a key, a file or a word
    in a message rather than quoting one, and GitHub's own errors come from no file here."""
    return bool(re.search(r"\s", message)) and not GITHUB_ERROR.fullmatch(message)


def printers(page):
    """The files that print a page's messages: the workflow its blocks come from, or the one
    PRINTED_BY names, then each script that workflow runs."""
    text = page.read_text("utf-8")
    names = [PRINTED_BY[page.name]] if page.name in PRINTED_BY else []
    names += [match["source"] for match in doc_blocks.blocks(text) if match["kind"] != "caller"]
    found = []
    for name in dict.fromkeys(names):
        workflow = doc_blocks.WORKFLOWS / name
        runs = re.findall(r"python3 -I \S*?\.github/scripts/([\w.-]+\.py)", workflow.read_text())
        found += [workflow, *(doc_blocks.ROOT / ".github" / "scripts" / name for name in runs)]
    return list(dict.fromkeys(found))


@functools.cache
def printer(path):
    return Printer(path.read_text("utf-8"))


class Printer:
    """What a workflow or script can print, read from its text."""

    def __init__(self, text):
        text = FOLDED.sub(lambda m: f"{m[0]}{m[1]}{m[2]}: {' '.join(m[3].split())}\n", text)
        text = KEY.sub("", SUBSCRIPT.sub("[]", text))
        text = COMPARED.sub("", DEFINED.sub("", text))
        text = PLURAL.sub(plural, ADJACENT.sub("", text))
        # A summary's bold shows as plain text.
        self.text = ADDED.sub(r"{\2}\1", text).replace("\\n", BREAK).replace("**", "")
        found = {
            COMMAND.sub("", part) for string in strings(self.text) for part in string.split(BREAK)
        }
        self.strings = sorted(found)
        self.plain = {string for string in found if FILLED not in string}
        self.plain_text = "\n".join(sorted(self.plain))
        # Each string with values and text of its own, with its text before its first value and
        # after its last.
        self.filled = [
            (string, string.split(FILLED)[0], string.split(FILLED)[-1])
            for string in sorted(found - self.plain)
            if string.replace(FILLED, "")
        ]
        self.values = {}

    def prints(self, message):
        """Whether the file prints MESSAGE: its pieces between placeholders stand in order in one
        string the file holds, or it lines up with all of one, each value that string fills in
        standing for a value the file can fill in (see value), and an … at an end for the rest."""
        text = EDGE + PLACEHOLDER.sub(GAP, message) + EDGE
        return self.in_order(message) or self.value(text, 3)

    def in_order(self, message):
        """Whether the pieces of MESSAGE between its placeholders stand in order in one string the
        file holds, its first and last words whole."""
        pieces = PLACEHOLDER.split(message)
        patterns = []
        for index, piece in enumerate(pieces):
            pattern = re.escape(piece)
            if index == 0 and piece[:1].isalnum():
                pattern = r"(?<!\w)" + pattern
            if index == len(pieces) - 1 and piece[-1:].isalnum():
                pattern += r"(?!\w)"
            patterns.append(re.compile(pattern))
        longest = max(pieces, key=len)
        return any(longest in string and in_turn(string, patterns) for string in self.strings)

    def value(self, run, depth):
        """Whether RUN, part of a message, can be a value the code fills in: a placeholder, alone or
        joined to others by punctuation, as in <file>:<rule>:<line>, a number, a word in capitals
        the file holds in lower case, or all of one string the file holds, where each value that
        string fills in is such a value, DEPTH levels down."""
        key = (run, depth)
        if key not in self.values:
            self.values[key] = False
            core = run.strip(EDGE)
            self.values[key] = (
                not run.strip(" " + GAP + EDGE)
                and run.strip(" ") != ""
                or GAP in run
                and not telling(run)
                or bool(RUN_VALUE.fullmatch(core))
                or telling(run)
                and (
                    core.isalpha()
                    and core.isupper()
                    and self.holds(core.lower())
                    or run in self.plain
                    or (GAP in run or EDGE in run)
                    and self.plainly(run)
                    or depth > 0
                    and any(
                        lines_up(run, string, lambda i, k: self.value(run[i:k], depth - 1))
                        for string in self.candidates(run)
                    )
                )
            )
        return self.values[key]

    def plainly(self, run):
        """Whether RUN lines up with all of a string without values, its placeholders as
        lines_up() lets them stand."""
        parts = re.split(f"([{GAP}{EDGE}])", run)
        pattern = ""
        for index, part in enumerate(parts):
            if part == EDGE:
                pattern += PUNCTUATION
            elif part == GAP:
                free = (
                    all(parts[index - 1 : index + 2 : 2])
                    or index > 1
                    and parts[index - 2 : index] == [EDGE, ""]
                    or parts[index + 1 : index + 3] == ["", EDGE]
                )
                pattern += "[^\n]*" if free else f"(?:{PLACEHOLDER.pattern}|{PUNCTUATION})"
            elif part:
                if index and parts[index - 1] == EDGE and part[0].isalnum():
                    pattern += r"(?<!\w)"
                pattern += re.escape(part)
                if index + 1 < len(parts) and parts[index + 1] == EDGE and part[-1].isalnum():
                    pattern += r"(?!\w)"
        return re.search(f"^{pattern}$", self.plain_text, re.M) is not None

    def candidates(self, run):
        """The strings with values whose text before their first value and after their last
        agree with how RUN starts and ends."""
        parts = re.split(f"[{GAP}{EDGE}]", run)
        head, tail = parts[0], parts[-1]
        for string, first, last in self.filled:
            if (head.startswith(first) or first.startswith(head)) and (
                tail.endswith(last) or last.endswith(tail)
            ):
                yield string

    def holds(self, word):
        return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", self.text) is not None


def in_turn(string, patterns):
    """Whether each of PATTERNS matches in STRING after the one before it."""
    at = 0
    for pattern in patterns:
        found = pattern.search(string, at)
        if not found:
            return False
        at = found.end()
    return True


def plural(match):
    """What a call of plural() prints, as a string where the call stands outside one."""
    words = "{count} " + (match[4] or match[2] + "s")
    return words if match[0].startswith("{") else f'f"{words}"'


def strings(text):
    """The strings a file's text holds, with their values as FILLED: each in quotes, also inside
    a value, and each YAML value written plain."""
    for match in FILLED_IN.finditer(text):
        yield from strings(match[0][1:-1])
    filled = FILLED_IN.sub(FILLED, text)
    yield from (match[2] for match in QUOTED.finditer(filled))
    yield from (match[1] for match in PLAIN.finditer(filled))


def lines_up(text, line, value):
    """Whether TEXT, part of a message, lines up with all of LINE, a string the file holds. Text
    of its own lines up as it stands, and at least some of it does. A value of LINE takes
    nothing, or a run of TEXT cut between words that value(start, end) accepts. EDGE, like any
    other placeholder, takes only a run with no letter, digit or icon of LINE's own, such as a
    value or punctuation, or a placeholder LINE writes as one; a placeholder between text that
    lines up on both sides may also take any run. A placeholder beside EDGE, the … a page writes
    where the rest of a message would be, takes any run of LINE from a word's edge, up to its
    end. A value beside an end of the message may run on past it."""
    n, m = len(text), len(line)
    cut, places, spaces, told = cuts(text), spots(line), spots(text), tells(line)
    known = {}

    def match(i, j, shown):
        if (i, j, shown) not in known:
            known[i, j, shown] = rest(i, j, shown)
        return known[i, j, shown]

    def rest(i, j, shown):
        while i < n and j < m and text[i] == line[j]:
            i, j, shown = i + 1, j + 1, True
        if i == n:
            return shown and line[j:].strip(FILLED) == ""
        if text[i] in (GAP, EDGE):
            # A page quoting part of a message writes … where the rest would be, so an end of the
            # message takes no word of LINE, and a placeholder beside an end takes any run.
            free = text[i] == GAP and EDGE in (text[i - 1 : i], text[i + 1 : i + 2])
            edge = text[i] == EDGE or free
            if edge and i and j < m and inside(text[i - 1], line[j]):
                return False
            before = i and j and line[j - 1] == text[i - 1]
            written = PLACEHOLDER.match(line, j)
            ends = [m] if i + 1 == n else [j, *after(places, (text[i + 1], FILLED), j)]
            if free and text[i + 1 :] == EDGE:
                ends.append(m)
            for k in ends:
                if edge and 0 < k < m and i + 1 < n and inside(line[k - 1], text[i + 1]):
                    continue
                if not (
                    free
                    or told[k] == told[j]
                    or written
                    and k == written.end()
                    or before
                    and k < m
                    and i + 1 < n
                    and line[k] == text[i + 1]
                ):
                    continue
                if match(i + 1, k, shown):
                    return True
        if j == m or line[j] != FILLED:
            return False
        if match(i, j + 1, shown):
            return True
        if i not in cut:
            return False
        if j + 1 == m:
            ends = [n]
        elif line[j + 1] == FILLED:
            ends = [k for k in cut if k > i]
        else:
            ends = [k for k in [*after(spaces, (line[j + 1], GAP, EDGE), i + 1), n] if k in cut]
        # A value beside an end of the message may run on past it.
        return any(
            match(k, j + 1, shown)
            and value(i - (text[i - 1 : i] == EDGE), k + (text[k : k + 1] == EDGE))
            for k in ends
        )

    return match(0, 0, False)


@functools.cache
def cuts(text):
    """Where part of a message can be cut between words: its ends, and each place a letter or
    digit does not meet another."""
    n = len(text)
    return frozenset(
        k for k in range(n + 1) if k in (0, n) or not (text[k - 1] + text[k]).isalnum()
    )


@functools.cache
def spots(text):
    """Where each character stands in a text, in order."""
    found = {}
    for index, char in enumerate(text):
        found.setdefault(char, []).append(index)
    return found


@functools.cache
def tells(line):
    """How many letters, digits and icons a line holds before each place in it."""
    counts = [0]
    for char in line:
        counts.append(counts[-1] + telling(char))
    return counts


def after(places, chars, start):
    """The places, from START on, where one of CHARS stands, given spots() of a text."""
    for char in chars:
        found = places.get(char, ())
        yield from found[bisect.bisect_left(found, start) :]


def telling(text):
    """Whether text holds a letter, a digit or a symbol outside ASCII, such as an icon."""
    return any(char.isalnum() or not char.isascii() for char in text)


def inside(before, after):
    """Whether two characters side by side stand inside one word."""
    return before.isalnum() and after.isalnum()


@needs_yq
class Pages(unittest.TestCase):
    """The blocks in docs/ against the files in .github/workflows."""

    def test_each_block_matches_the_workflow_file_it_comes_from(self):
        checked = 0
        for page in doc_blocks.pages():
            text = page.read_text("utf-8")
            for match in doc_blocks.blocks(text):
                checked += 1
                where = (
                    f"{page.relative_to(doc_blocks.ROOT)}, {match['kind']} from {match['source']}"
                )
                with self.subTest(where):
                    expected = doc_blocks.render(match["source"], match["kind"], page)
                    diff = "".join(
                        difflib.unified_diff(
                            match["body"].splitlines(keepends=True),
                            expected.splitlines(keepends=True),
                            "on the page",
                            "from the workflow file",
                        )
                    )
                    if diff:
                        self.fail(
                            f"{where}: the block no longer matches. Run python3 "
                            f"tests/doc_blocks.py to write it again, and review the difference:"
                            f"\n{diff}"
                        )
        self.assertGreater(checked, 0, "docs/ holds no generated blocks, so nothing was checked")

    def test_every_caller_has_a_block_in_the_callers_reference(self):
        text = (doc_blocks.DOCS / "references" / "Callers.md").read_text("utf-8")
        shown = {match["source"] for match in doc_blocks.blocks(text) if match["kind"] == "caller"}
        self.assertEqual(shown, set(doc_blocks.callers()))

    def test_every_universal_workflow_has_a_page(self):
        found = doc_blocks.universal()
        self.assertIn("release.yml", found, "found no universal workflows to check")
        for name in found:
            with self.subTest(name):
                self.assertIsNotNone(
                    doc_blocks.documented(name),
                    f"{name} has no page: add one to docs/ named after its name:, as Content "
                    f"Checks is docs/distribution/Content-Checks.md",
                )

    def test_each_universal_workflow_s_page_holds_a_block_of_each_kind_from_it(self):
        for name in doc_blocks.universal():
            found = doc_blocks.documented(name)
            if found is None:
                continue  # test_every_universal_workflow_has_a_page names it
            page = found[1]
            where = page.relative_to(doc_blocks.ROOT)
            held = {
                match["kind"]: match["body"].strip()
                for match in doc_blocks.blocks(page.read_text("utf-8"))
                if match["source"] == name
            }
            outputs = doc_blocks.call(doc_blocks.workflow(name)[1]).get("outputs")
            for kind in WORKFLOW_BLOCKS:
                with self.subTest(f"{where}, {kind} from {name}"):
                    self.assertIn(
                        kind,
                        list(held),
                        f"{where} has no {kind} block from {name}: add its marker lines, as step 4 "
                        f"of Updating The Docs in Changing A Universal Workflow shows, then run "
                        f"python3 tests/doc_blocks.py",
                    )
                    if kind == "outputs" and not outputs:
                        # A workflow with no outputs still has the block, saying so.
                        self.assertEqual(held[kind], "It sets no outputs.")


@needs_yq
class Inputs(unittest.TestCase):
    def test_a_required_input_shows_required_in_place_of_a_default(self):
        text = reusable(
            "      license:\n        description: The license.\n"
            "        type: string\n        required: true\n"
        )
        row = render("inputs", text).splitlines()[2]
        self.assertEqual(cells(row), ["`license`", "string", "Required", "The license."])

    def test_an_input_without_a_default_shows_the_default_github_gives(self):
        text = reusable(
            string_input("name", "A name.")
            + "      strict:\n        description: Be strict.\n        type: boolean\n"
        )
        rows = [cells(row) for row in render("inputs", text).splitlines()[2:]]
        self.assertEqual(rows[0], ["`name`", "string", "Empty", "A name."])
        self.assertEqual(rows[1], ["`strict`", "boolean", "`false`", "Be strict."])

    def test_a_short_list_shows_each_line_and_a_long_one_points_to_the_file(self):
        # A newline list shows one entry a line, so it never reads as a comma-separated one.
        many = [f"item-{n}" for n in range(doc_blocks.LONGEST_LIST + 1)]
        text = reusable(
            string_input("short", "Few.", ["item-0", "item-1"])
            + string_input("long", "Many.", many)
            + string_input("commas", "Comma-separated.", "'item-0, item-1'")
        )
        rows = [cells(row) for row in render("inputs", text).splitlines()[2:]]
        self.assertEqual(rows[0][2], "`item-0`<br />`item-1`")
        self.assertEqual(
            rows[1][2], "The list in [`example.yml`](../../.github/workflows/example.yml)"
        )
        self.assertEqual(rows[2][2], "`item-0, item-1`")

    def test_a_character_outside_ascii_shows_as_its_code_point(self):
        block = render("inputs", reusable(string_input("forbidden", "Characters.", "\u2014")))
        self.assertEqual(cells(block.splitlines()[2])[2], "`U+2014`")
        self.assertNotIn("\u2014", block)

    def test_a_pipe_in_a_description_is_escaped_so_the_row_keeps_its_cells(self):
        block = render("inputs", reusable(string_input("mode", "One of a | b.")))
        self.assertEqual(cells(block.splitlines()[2])[3], "One of a \\| b.")

    def test_a_description_escapes_what_markdown_would_read_as_markup(self):
        description = "Reads _typos.toml, src/** and '<type>/', not snake_case."
        block = render("inputs", reusable(string_input("paths", description)))
        self.assertEqual(
            cells(block.splitlines()[2])[3],
            "Reads \\_typos.toml, src/\\*\\* and '\\<type>/', not snake_case.",
        )

    def test_an_address_in_a_description_becomes_a_link_rather_than_a_bare_one(self):
        description = "Signs off as support@github.com, or see https://example.com/a_b."
        block = render("inputs", reusable(string_input("bots", description)))
        self.assertEqual(
            cells(block.splitlines()[2])[3],
            "Signs off as <support@github.com>, or see <https://example.com/a_b>.",
        )


@needs_yq
class CallingJob(unittest.TestCase):
    def test_it_grants_the_highest_level_any_job_asks_with_their_reasons(self):
        jobs = (
            "  one:\n    permissions:\n      contents: read # check out the repository\n"
            "      issues: read # read the issues\n"
            "  two:\n    permissions:\n      issues: write # label the issues\n"
        )
        block = render("calling-job", reusable(jobs=jobs))
        self.assertIn("      contents: read # check out the repository\n", block)
        self.assertIn("      issues: write # label the issues\n", block)

    def test_it_calls_the_workflow_at_a_release_tag(self):
        line = "    uses: tannergolden/.github/.github/workflows/example.yml@<version>\n"
        self.assertIn(line, render("calling-job", reusable()))

    def test_a_required_input_is_passed_as_a_placeholder(self):
        text = reusable(
            "      license:\n        description: The license.\n"
            "        type: string\n        required: true\n"
        )
        self.assertIn("    with:\n      license: <license>\n", render("calling-job", text))

    def test_a_permission_written_inline_fails_rather_than_lose_its_reason(self):
        jobs = "  one:\n    permissions: { contents: read }\n"
        with self.assertRaisesRegex(ValueError, "one to a line"):
            render("calling-job", reusable(jobs=jobs))


@needs_yq
class Caller(unittest.TestCase):
    def test_a_list_passed_shows_below_its_input_one_entry_a_line(self):
        text = (
            "on: push\npermissions: {}\njobs:\n  release:\n"
            "    uses: ./.github/workflows/release.yml\n    with:\n      release-branch: Release\n"
            "      shipped-paths: |-\n        src/**\n        lib/**\n"
        )
        row = cells(render("caller", text, ".github-example.yml").splitlines()[-1])
        self.assertEqual(
            row[3], "`release-branch`: `Release`<br />`shipped-paths`:<br />`src/**`<br />`lib/**`"
        )


@needs_yq
class ClosedPullRequestGuard(unittest.TestCase):
    """A 🔀 Pull Request job that gates the merge skips a closed pull request. Its workflow's page
    says so below the calling job, which leaves the guard out, since 📤 Push and ⏰ Schedule call
    some of the same workflows with the same job; and the caller's block notes it."""

    GATES = ("baseline-checks", "dependency-review", "pull-request-checks", "content-checks")

    def test_each_gate_s_page_says_to_guard_its_calling_job_in_the_pull_request_caller(self):
        for gate in self.GATES:
            name = f"{gate}.yml"
            _, page = doc_blocks.documented(name)
            block = doc_blocks.render(name, "calling-job", page).strip("\n")
            job, _, line = block.partition("```\n\n")
            with self.subTest(gate):
                self.assertNotIn("if:", job)
                self.assertTrue(
                    line.startswith(f"In 🔀 Pull Request, add `if: {doc_blocks.OPEN_ONLY}`"),
                    f"no line on the guard below the calling job: {line!r}",
                )

    def test_the_pull_request_caller_s_block_notes_each_gate_skips_a_closed_pull_request(self):
        page = doc_blocks.DOCS / "references" / "Callers.md"
        block = doc_blocks.render(".github-pull-request.yml", "caller", page)
        gates = "`baseline-checks`, `dependency-review`, `pull-request-checks` and `content-checks`"
        self.assertIn(f"- {gates} skip on a closed pull request.", block)

    def test_a_pull_request_job_guarded_another_way_fails_rather_than_be_explained_wrongly(self):
        real = doc_blocks.workflow

        def guarded_another_way(name):
            text, doc = real(name)
            if name != doc_blocks.PULL_REQUEST_CALLER:
                return text, doc
            job = {**doc["jobs"]["baseline-checks"], "if": "github.event.action != 'labeled'"}
            return text, {**doc, "jobs": {**doc["jobs"], "baseline-checks": job}}

        _, page = doc_blocks.documented("baseline-checks.yml")
        with mock.patch.object(doc_blocks, "workflow", guarded_another_way):
            with self.assertRaisesRegex(ValueError, "runs it with"):
                doc_blocks.render("baseline-checks.yml", "calling-job", page)


class Markers(unittest.TestCase):
    def test_a_start_marker_without_an_end_marker_fails(self):
        text = "<!-- generated by tests/doc_blocks.py from example.yml: inputs -->\n\nOld text.\n"
        with self.assertRaisesRegex(ValueError, "no end marker"):
            doc_blocks.blocks(text)

    def test_an_unknown_kind_fails_and_names_the_kinds(self):
        with self.assertRaisesRegex(ValueError, "inputs, outputs"):
            doc_blocks.render("example.yml", "tables", PAGE, reusable(), {})


class Messages(unittest.TestCase):
    """Each message a hand-written table quotes, against the workflow or script that prints it."""

    def test_each_quoted_message_is_one_its_workflow_or_script_prints(self):
        checked = 0
        for page in doc_blocks.pages():
            quoted = [
                (number, message)
                for number, row in table_rows(page, QUOTES)
                for message in code_spans(row[0])
                if looked_up(message)
            ]
            where = page.relative_to(doc_blocks.ROOT)
            files = printers(page) if quoted else []
            if quoted and not files:
                self.fail(f"{where} quotes messages but names no workflow: add it to PRINTED_BY")
            for number, message in quoted:
                checked += 1
                with self.subTest(f"{where}:{number}"):
                    found = [printer(path) for path in files]
                    if not any(file.in_order(message) for file in found) and not any(
                        file.prints(message) for file in found
                    ):
                        self.fail(
                            f"{where}:{number}: no file prints `{message}`; read "
                            f"{', '.join(path.name for path in files)}. Quote what the code prints "
                            f"now, with a placeholder such as <name> or … for a value it fills "
                            f"in, and … where the rest would be if you quote only part of it"
                        )
        self.assertGreater(checked, 0, "no table quotes a message, so nothing was checked")

    def test_a_placeholder_or_an_ellipsis_stands_for_any_text(self):
        file = Printer('echo "::error::Tag $TAG is not a release: $(why "$TAG")"\n')
        self.assertTrue(file.prints("Tag <tag> is not a release: …"))
        self.assertFalse(file.prints("Tag <tag> is no release: …"))

    def test_the_pieces_of_a_message_stand_in_one_string(self):
        # The comment and another string hold the old words, and no string holds them all.
        file = Printer(
            "# The branch passes only on a re-run.\n"
            'print(f"{branch} succeeds only on a re-run")\n'
            'state = "passes"\n'
        )
        self.assertTrue(file.prints("<branch> succeeds only on a re-run"))
        self.assertFalse(file.prints("<branch> passes only on a re-run"))
        # Punctuation between two placeholders is a piece too.
        named = Printer("print(f\"'{head}' is not '<type>-<topic>', such as feat-x\")\n")
        self.assertTrue(named.prints("'…' is not '<type>-<topic>', such as feat-x"))
        self.assertFalse(named.prints("'…' is not '<type>/<topic>', such as feat-x"))

    def test_an_end_of_a_message_takes_no_word_of_the_string_around_it(self):
        file = Printer(
            'print(f"the command {command} failed with {status}.")\n'
            'print(f"{reason}, labels kept by hand")\n'
            'command, reason = "Gitleaks", "a prerelease"\n'
        )
        self.assertFalse(file.prints("Gitleaks failed with <status>."))
        self.assertFalse(file.prints("a prerelease, labels kept"))
        # A page quoting part of a message writes … where the rest would be.
        self.assertTrue(file.prints("… Gitleaks failed with <status>."))
        self.assertTrue(file.prints("a prerelease, labels kept …"))

    def test_an_ellipsis_stands_for_no_part_of_a_value_inside_a_message(self):
        file = Printer(
            'role = "the highest version tag, candidates aside"\n'
            'print(f"{tag} is {role}, but it has no release.")\n'
        )
        self.assertTrue(file.prints("<tag> is the highest version tag, candidates aside, but …"))
        self.assertFalse(file.prints("… candidates aside, but …"))
        self.assertFalse(file.prints("<tag> is the highest …"))

    def test_a_workflow_command_s_own_text_is_no_part_of_its_message(self):
        file = Printer(
            'message="The run names no workflow"\n'
            'echo "::error title=Discussion posts::${message}: ${listed}."\n'
        )
        self.assertTrue(file.prints("The run names no workflow: <entries>."))

    def test_a_message_split_over_lines_reads_as_its_language_joins_it(self):
        python = Printer(
            'print(\n    "The notes are not grouped, "\n    f"as {name} has none."\n)\n'
        )
        self.assertTrue(python.prints("The notes are not grouped, as <repository> has none."))
        added = Printer('typo = f"\'{word}\'" + ("" if line else " in the file name")\n')
        self.assertTrue(added.prints("'<word>' in the file name"))
        yaml = Printer("  message: >-\n    The notes are not\n    grouped.\n")
        self.assertTrue(yaml.prints("The notes are not grouped."))

    def test_a_count_reads_as_plural_prints_it(self):
        file = Printer("words = f\"{plural(len(found), 'problem')} in {plural(files, 'file')}\"\n")
        self.assertTrue(file.prints("<n> problems in <m> files"))
        self.assertFalse(file.prints("<n> errors in <m> files"))

    def test_a_count_s_noun_is_the_one_its_plural_call_gives(self):
        file = Printer(
            "def plural(number, word):\n"
            "    return f\"{number} {word}{'' if number == 1 else 's'}\"\n"
            'words = plural(len(found), "secret")\n'
            'print("leaks")\n'
        )
        self.assertTrue(file.prints("<n> secrets"))
        # plural()'s own template would take any string the file holds as its noun.
        self.assertFalse(file.prints("<n> leaks"))
        # A string the code compares a value with prints nothing, so it gives no noun either.
        compared = Printer('if outcome == "leaks":\n    print(f"{count} {words}")\n')
        self.assertFalse(compared.prints("<n> leaks"))
        # Nor does a key, in a subscript or a dict literal.
        keyed = Printer('print(f"{count} {words}")\nfound = {"leaks": report["secrets"]}\n')
        self.assertFalse(keyed.prints("<n> leaks"))
        self.assertFalse(keyed.prints("<n> secrets"))

    def test_a_value_the_code_fills_in_stands_for_one_the_file_holds(self):
        file = Printer(
            'icon, words = "❌", "could not finish"\n'
            'name = "Dependency review"\n'
            'out.write(f"### {icon} {name}: {words}")\n'
            'print(f"lychee exited with {status}; U+{ord(char):04X} is not allowed.")\n'
        )
        self.assertTrue(file.prints("❌ Dependency review: could not finish"))
        self.assertFalse(file.prints("❌ Dependency audit: could not finish"))
        self.assertFalse(file.prints("❌ Dependency review: did not finish"))
        self.assertTrue(file.prints("lychee exited with 2; U+002C is not allowed."))
        self.assertFalse(file.prints("lychee exited with two; U+002C is not allowed."))

    def test_a_value_inside_a_message_is_all_of_a_string_the_file_holds(self):
        file = Printer('words = "could not finish in time"\nprint(f"{name}: {words}.")\n')
        self.assertTrue(file.prints("<name>: could not finish in time."))
        self.assertFalse(file.prints("<name>: could not finish."))
        # A page quoting the start of a message writes … in place of the rest.
        self.assertFalse(file.prints("<name>: could not finish"))
        self.assertTrue(file.prints("<name>: could not finish …"))

    def test_placeholders_joined_by_punctuation_stand_for_one_value(self):
        file = Printer(
            'print(f"If it is not one, add {entry} to the list.")\n'
            'words = "It stopped on"\n'
            'print(f"{words} {name}{shown}.")\n'
        )
        self.assertTrue(file.prints("If it is not one, add <file>:<rule>:<line> to the list."))
        self.assertTrue(file.prints("It stopped on <error>: <detail>."))
        self.assertFalse(file.prints("It stopped at <error>: <detail>."))

    def test_a_line_made_of_values_joins_only_values_the_file_holds_as_they_stand(self):
        # owner/.github could only be the first line's value, and the file holds .github as a
        # string but not owner, so that line cannot build it.
        file = Printer(
            'path = f"{owner}/{name}"\n'
            'print(f"could not read {path} from {repository} at {ref}")\n'
            'checkout = ".github"\n'
        )
        self.assertTrue(file.prints("could not read … from <repository> at …"))
        self.assertFalse(file.prints("could not read … from owner/.github at …"))

    def test_a_name_and_github_s_own_error_are_not_looked_up(self):
        self.assertFalse(looked_up("uses:"))
        self.assertFalse(looked_up("Not Found (HTTP 404)"))
        self.assertTrue(looked_up("could not finish"))
        self.assertTrue(looked_up("could not read it (HTTP 404)"))


class Labels(unittest.TestCase):
    """The tables of the Labels reference against LABELS, the labels the settings workflow keeps
    in every repository."""

    def test_the_labels_reference_lists_each_label_once(self):
        page = doc_blocks.DOCS / "references" / "Labels.md"
        listed = [(code_spans(row[0]) or [row[0]])[0] for _, row in table_rows(page, {"Label"})]
        self.assertCountEqual(
            listed,
            [name for name, _, _ in load().LABELS],
            "Labels.md and LABELS in repository-settings.py differ: list each label once",
        )


@needs_yq
class RequiredChecks(unittest.TestCase):
    """The table of the checks the calls report, on Calling The Workflows, against CHECK_JOBS and
    the name of each job in the workflow files."""

    def test_each_calling_job_lists_the_jobs_the_rulesets_require_and_the_rest(self):
        settings = load()
        page = doc_blocks.DOCS / "distribution" / "Calling-The-Workflows.md"
        listed = set()
        for number, row in table_rows(page, {"Calling job"}):
            with self.subTest(f"{page.name}:{number}"):
                calling = code_spans(row[0])
                if not calling:
                    # The repository's own jobs, which a ruleset requires by their IDs.
                    self.assertEqual(set(code_spans(row[1])), settings.OWN_CHECKS)
                    continue
                listed.add(calling[0])
                jobs = doc_blocks.workflow(f"{calling[0]}.yml")[1].get("jobs") or {}
                required = settings.CHECK_JOBS.get(calling[0], set())
                for cell, wanted in ((row[1], True), (row[2], False)):
                    names = [
                        doc_blocks.prose((job or {}).get("name") or job_id)
                        for job_id, job in jobs.items()
                        if (job_id in required) == wanted
                    ]
                    phrase = doc_blocks.joined(names) if names else "None"
                    # A cell may add why after a comma, as in a public repository.
                    self.assertRegex(cell, rf"^{re.escape(phrase)}(, .+)?$")
        self.assertLessEqual(
            set(settings.CHECK_JOBS), listed, "a workflow CHECK_JOBS names has no row"
        )


if __name__ == "__main__":
    unittest.main()
