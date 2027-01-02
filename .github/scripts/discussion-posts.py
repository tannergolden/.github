"""Discussion posts: announces each full release in the repository's discussions, so its readers
learn of it, what it changes for them and whether they have to act. On the daily schedule, it sums
up each month once it is over, for anyone who was not following along, and closes each post nobody
has replied to for a while, so what is open is what people still talk about.

A post fills in its category's own discussion form, as GitHub lays out one a person submits: the
repository's form, or else its owner's default. Each field is found by its id, so a form can reword
or reorder its fields and the post follows.

A release's changes are those release-version.py counts, so the post, the version and the notes
agree. The post sums them up, gives the gist of each a reader has to act on, and links the rest. It
leaves the full list to the notes, but for a release that has none.

A month's are the pull requests merged in it, each told by the same rules.

A hidden marker names the release or the month in each post, so a run started again makes no second
one."""

import collections
import datetime
import importlib.util
import json
import os
import re
import subprocess
import urllib.parse
from pathlib import Path
from typing import NamedTuple

spec = importlib.util.spec_from_file_location(
    "release_draft", Path(__file__).with_name("release-draft.py")
)
draft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(draft)
version, semver, words = draft.version, draft.semver, draft.words
semver.JOB = "Discussion posts"
code, gh, git = semver.code, semver.gh, semver.git

MARKER = "<!-- discussion-posts: {} {} -->"
# GitHub refuses a post longer than 65,536 characters.
LIMIT = 60_000
# The most changes one list of a post shows.
SHOWN = 50
# The days of a month in which the month before is summed up, so a run GitHub drops on the 1st is
# made up for.
CATCH_UP = 7
# What marks an issue that wants someone to take it, in the order a post shows them.
HELP = ("good first issue", "help wanted")
# What GitHub shows for a field left empty, and the option a dropdown falls back to.
NO_RESPONSE = "_No response_"
FALLBACK = "Something else"
FENCED = re.compile(r"\A(`{3,}|~{3,})[^\n]*\n(?P<inner>.*)\n\1[ \t]*\Z", re.DOTALL)
# What leads a title before its subject's first word: a type and a scope, then any emoji. A keycap
# starts with a digit and the information sign is a letter, so both are named.
HEADER = re.compile(r"^(?P<type>[a-z]+)(?:\([^()]*\))?!?: ")
# The commit GitHub writes when it merges the private fork of a security advisory, an advisory's ID,
# and a line GitHub or release-draft.py generates in a release's notes.
ADVISORY_MERGE = re.compile(r"Merge (?:commit from fork|pull request from GHSA-)")
ADVISORY = re.compile(r"\bGHSA(?:-[0-9a-z]{4}){3}\b", re.I)
GENERATED = re.compile(r"^[*-] .* by @\S+ in https?://\S+/pull/\d+\s*$", re.M)
# A breaking-change footer, up to a blank line or the next footer.
FOOTER = re.compile(r"^BREAKING CHANGE: (.+(?:\n(?![A-Za-z-]+: ).+)*)", re.M)
# How a line that belongs to no paragraph starts: a list, a quote, a table, HTML or a rule.
NOT_PROSE = re.compile(
    r"\s*(?:(?:[-*+]|\d{1,9}[.)])(?:\s|$)|[>|]|<[A-Za-z/!]|(?:[-*_]\s*){3,}$)|\s{4}|\t"
)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z`*\[(_])")
# A sentence about the pull request itself, or how it was made, and not about what it changes.
PROCESS = re.compile(
    r"\b(?:this|that|next|previous|later|earlier|another)\s+(?:pull request|PR)\b"
    r"|^\w+\s+commits?\b|\b(?:Claude|Copilot|ChatGPT|Codex|Gemini)\b",
    re.I,
)
EMOJI_LEAD = re.compile(r"^(?:[#*0-9]\ufe0f?\u20e3|\u2139\ufe0f?|[^\w\x21-\x7e])+")


class Group(NamedTuple):
    """A kind of change: what one and many are called, the labels and the title types that put a
    change in it, and whether readers notice it."""

    one: str
    many: str
    labels: tuple
    types: tuple
    noticed: bool = True


SECURITY = Group("security fix", "security fixes", ("type: security",), ("security",))
DEPRECATION = Group("deprecation", "deprecations", ("type: deprecation",), ())
FEATURE = Group("feature", "features", ("type: feature",), ("feat",))
FIX = Group("fix", "fixes", ("type: bug",), ("fix",))
OTHER = Group("other change", "other changes", (), ())
# In the order .github/release.yml sorts the notes, so a change with two labels counts here as it
# does there. A label comes before a title, which a label may correct.
GROUPS = (
    SECURITY,
    DEPRECATION,
    Group("accessibility change", "accessibility changes", ("type: accessibility",), ()),
    FEATURE,
    FIX,
    Group("performance change", "performance changes", ("type: performance",), ("perf",)),
    Group("revert", "reverts", ("type: revert",), ("revert",)),
    Group("docs change", "docs changes", ("type: documentation",), ("docs",), False),
    Group("dependency update", "dependency updates", ("dependencies",), (), False),
    Group(
        "maintenance change",
        "maintenance changes",
        tuple(f"type: {kind}" for kind in ("build", "ci", "chore", "refactor", "tests", "style")),
        ("build", "ci", "chore", "refactor", "test", "style"),
        False,
    ),
    OTHER,
)


class Skipped(Exception):
    """Why nothing is posted, in Markdown, and whether somebody has to see to it."""

    def __init__(self, why, warns=True):
        super().__init__(why)
        self.warns = warns

    def said(self, done):
        """It as a sentence, where DONE is what was not done, such as posted."""
        why = str(self)
        return f"{why[0].upper()}{why[1:]}, so nothing was {done}."


def graphql(query, **variables):
    """The answer to a GraphQL call. A failed one ends the job."""
    body = json.dumps({"query": query, "variables": variables})
    reads = not query.startswith("mutation")
    r = semver.call("graphql", "--input", "-", reads=reads, input=body)
    if r.returncode:
        error = r.stderr.strip() or f"exit code {r.returncode}"
        semver.stop(
            f"A call to GitHub's discussions failed: {error}",
            f"A call to GitHub's discussions failed: {code(error)}",
        )
    return json.loads(r.stdout)["data"]


def plural(count, one, many=None):
    return f"{count} {one if count == 1 else many or one + 's'}"


def listed(items):
    """Items as a sentence lists them: a, b and c."""
    *most, last = items
    return f"{', '.join(most)} and {last}" if most else last


def human_date(stamp):
    """A time from GitHub as a reader says its date, such as 13 December 2026."""
    day = datetime.date.fromisoformat(stamp[:10])
    return f"{day.day} {day:%B} {day.year}"


def size(count):
    """A file's size as a reader says it, such as 2.4 MB."""
    for unit in ("bytes", "KB", "MB"):
        if count < 1024:
            return f"{count:.0f} bytes" if unit == "bytes" else f"{count:.1f} {unit}"
        count /= 1024
    return f"{count:.1f} GB"


def readable(markdown):
    """Markdown a post copies, as one line of words: code spans stay, a link leaves its text, bold
    goes, and nothing in it adds a link, a tag or a mention."""
    parts = re.split(r"(`[^`]+`)", " ".join(markdown.split()))
    for at in range(0, len(parts), 2):
        parts[at] = re.sub(r"!?\[([^\[\]]*)\](?:\([^()\s]*\)|\[[^\[\]]*\])", r"\1", parts[at])
        parts[at] = parts[at].replace("**", "")
    return words("".join(parts))


class Form:
    """A category's discussion form, and how GitHub lays out a post made with it."""

    def __init__(self, data, slug):
        try:
            self.prefix = data.get("title") or ""
            labels = data.get("labels") or []
            self.labels = labels.split(",") if isinstance(labels, str) else list(labels)
            self.fields = [field for field in data["body"] if field["type"] != "markdown"]
        except (AttributeError, KeyError, TypeError):
            raise semver.Unreadable(f"{slug}.yml", "it is not laid out as a form is") from None
        self.warnings = []

    def render(self, title, values, reply=False):
        """The title and the body of a post that fills the form with VALUES, by field id.

        The body holds every field but the notes to the author, in the form's order, under its
        label. A field with no value keeps what the form prefills. A dropdown takes its value where
        the form offers it, or else 'Something else', or its default. A checkbox list ticks each
        required box, since GitHub takes a form only with those ticked, and each whose label holds
        one of the words its value lists. A REPLY leaves the lists out, since they are promises a
        form asks of a post. A required field nothing fills raises Skipped."""
        sections, missing = [], []
        for field in self.fields:
            about = field.get("attributes") or {}
            label = str(about.get("label", ""))
            value, kind = values.get(field.get("id")), field["type"]
            if kind == "checkboxes" and reply:
                continue
            if kind == "checkboxes":
                boxes = [
                    (
                        box["label"],
                        box.get("required") or any(word in box["label"] for word in value or []),
                    )
                    for box in about.get("options") or []
                ]
                shown = "\n".join(f"- [{'X' if ticked else ' '}] {box}" for box, ticked in boxes)
            elif kind == "dropdown":
                shown = self.choose(label, about, value)
            else:
                shown = (value or str(about.get("value") or "")).strip()
                if kind == "input":
                    shown = " ".join(shown.split())
                if shown and about.get("render"):
                    inner = FENCED.match(shown)
                    inner = inner["inner"] if inner else shown
                    marks = "```"
                    while marks in inner:
                        marks += "`"
                    shown = f"{marks}{about['render']}\n{inner}\n{marks}"
            if not shown and (field.get("validations") or {}).get("required"):
                missing.append(label)
            sections.append(f"### {label}\n\n{shown or NO_RESPONSE}")
        if missing:
            fields = listed([code(label) for label in missing])
            raise Skipped(f"the form requires {fields}, which the job has nothing for")
        return self.prefix + title, "\n\n".join(sections)

    def choose(self, label, about, value):
        """The option of a dropdown the post takes, or an empty text."""
        options = [str(option) for option in about.get("options") or []]
        if value in options:
            return value
        if value and FALLBACK in options:
            self.warnings.append(
                f"The form's field {code(label)} has no option {code(value)}, so the post chose "
                f"{code(FALLBACK)}."
            )
            return FALLBACK
        default = about.get("default")
        return options[default] if isinstance(default, int) and default < len(options) else ""


def form_of(repo, slug, source):
    """The form of the category: the repository's own, or else its owner's default. The one in the
    repository the script came from, SOURCE, is read beside the script, so its fields are the ones
    the script knows."""
    path = f".github/DISCUSSION_TEMPLATE/{slug}.yml"
    for home in dict.fromkeys((repo, f"{repo.split('/')[0]}/.github")):
        if home.lower() == source.lower():
            file = Path(__file__).resolve().parents[2] / path
            data = file.read_bytes() if file.is_file() else None
        else:
            raw = ("-H", "Accept: application/vnd.github.raw", f"repos/{home}/contents/{path}")
            data = gh(*raw, absent=True)
            data = data.encode() if data is not None else None
        if data is not None:
            return Form(semver.parse(data, path), slug), home
    raise Skipped(f"there is no form for the category {code(slug)}")


def forum(repo):
    """What a post needs of the repository's discussions: the repository's ID, the ID of each
    category by its slug, and the login of the account the job posts as."""
    owner, name = repo.split("/")
    found = graphql(
        """query($owner: String!, $name: String!) {
          viewer { login }
          repository(owner: $owner, name: $name) {
            id
            hasDiscussionsEnabled
            discussionCategories(first: 100) { nodes { id slug } }
          }
        }""",
        owner=owner,
        name=name,
    )
    home = found["repository"]
    if not home["hasDiscussionsEnabled"]:
        raise Skipped("Discussions is off in this repository", warns=False)
    categories = {each["slug"]: each["id"] for each in home["discussionCategories"]["nodes"]}
    return home["id"], categories, found["viewer"]["login"]


def named(categories, slug, warns=True):
    """The ID of the category with this slug."""
    if slug not in categories:
        raise Skipped(f"the repository has no discussion category {code(slug)}", warns)
    return categories[slug]


# What tells how long a post has been quiet. A reply shows under the comment it answers, and not
# among the post's own comments.
TALK = "comments(last: 20) { nodes { createdAt replies(last: 1) { nodes { createdAt } } } }"


def posts_of(repo, category, me, marker, still_open=False):
    """The discussions of the category that this job's own account wrote with the marker, the newest
    first, 100 to a call. Those still open come with what was said in them."""
    owner, name = repo.split("/")
    # A bot's login ends in [bot] as the viewer, but not as an author.
    mine, after = {me, me.removesuffix("[bot]")}, None
    states, talk = ("states: [OPEN],", TALK) if still_open else ("", "")
    while True:
        page = graphql(
            f"""query($owner: String!, $name: String!, $category: ID!, $after: String) {{
              repository(owner: $owner, name: $name) {{
                discussions(first: 100, after: $after, categoryId: $category, {states}
                            orderBy: {{field: CREATED_AT, direction: DESC}}) {{
                  pageInfo {{ hasNextPage endCursor }}
                  nodes {{ id number body createdAt author {{ login }} {talk} }}
                }}
              }}
            }}""",
            owner=owner,
            name=name,
            category=category,
            after=after,
        )["repository"]["discussions"]
        for post in page["nodes"]:
            if marker in post["body"] and (post["author"] or {}).get("login") in mine:
                yield post
        if not page["pageInfo"]["hasNextPage"]:
            return
        after = page["pageInfo"]["endCursor"]


def start(repo, repository, category, title, body, labels):
    """Starts a discussion with the form's labels. Returns it, and a warning for each label the
    repository lacks."""
    post = graphql(
        """mutation($repository: ID!, $category: ID!, $title: String!, $body: String!) {
          createDiscussion(input: {repositoryId: $repository, categoryId: $category,
                                   title: $title, body: $body}) {
            discussion { id number }
          }
        }""",
        repository=repository,
        category=category,
        title=title,
        body=body,
    )["createDiscussion"]["discussion"]
    ids, warnings = [], []
    for label in filter(None, (str(label).strip() for label in labels)):
        found = gh(f"repos/{repo}/labels/{urllib.parse.quote(label, safe='')}", absent=True)
        if found is None:
            warnings.append(f"The form's label {code(label)} does not exist here.")
        else:
            ids.append(json.loads(found)["node_id"])
    if ids:
        graphql(
            """mutation($id: ID!, $labels: [ID!]!) {
              addLabelsToLabelable(input: {labelableId: $id, labelIds: $labels}) {
                clientMutationId
              }
            }""",
            id=post["id"],
            labels=ids,
        )
    return post, warnings


def linked(repo, number, me, marker):
    """A discussion somebody linked to the release, and whether a comment of this job's own account
    holds the marker, among the first 100 or the last 100."""
    owner, name = repo.split("/")
    found = graphql(
        """query($owner: String!, $name: String!, $number: Int!) {
          repository(owner: $owner, name: $name) {
            discussion(number: $number) {
              id
              number
              first: comments(first: 100) { nodes { body author { login } } }
              last: comments(last: 100) { nodes { body author { login } } }
            }
          }
        }""",
        owner=owner,
        name=name,
        number=number,
    )["repository"]["discussion"]
    replies = [*found["first"]["nodes"], *found["last"]["nodes"]]
    mine = {me, me.removesuffix("[bot]")}
    return found, any(
        marker in reply["body"] and (reply["author"] or {}).get("login") in mine
        for reply in replies
    )


def comment(discussion, body):
    graphql(
        """mutation($id: ID!, $body: String!) {
          addDiscussionComment(input: {discussionId: $id, body: $body}) { comment { id } }
        }""",
        id=discussion,
        body=body,
    )


def close(discussion):
    graphql(
        """mutation($id: ID!) {
          closeDiscussion(input: {discussionId: $id, reason: OUTDATED}) { discussion { id } }
        }""",
        id=discussion,
    )


def quiet_days(post):
    """The days since a post was made, or since anyone last commented on it or replied there."""
    times = [post["createdAt"]]
    for said in post["comments"]["nodes"]:
        times += [said["createdAt"], *(reply["createdAt"] for reply in said["replies"]["nodes"])]
    # GitHub writes each time in one form, so the latest sorts last.
    return (datetime.datetime.now(datetime.UTC) - datetime.datetime.fromisoformat(max(times))).days


def previous(repo, release):
    """The full release that went out last before this one, of those whose tag this one's commit
    holds, or None. So a fix to an older line follows that line's own last release."""
    tag = release["tag_name"]
    held = set(git("tag", "--merged", f"refs/tags/{tag}").decode().split()) - {tag}
    pages = json.loads(gh("--paginate", "--slurp", f"repos/{repo}/releases?per_page=100"))
    full = [
        each
        for page in pages
        for each in page
        if each["tag_name"] in held and not each["draft"] and not each["prerelease"]
    ]
    return max(full, key=lambda each: each["published_at"], default=None)


def group_of(change):
    """The Group a change falls in, by its labels, or else by its title. The merge of a security
    advisory's private fork has no pull request to say so."""
    if change.pull is None and ADVISORY_MERGE.match(change.title):
        return SECURITY
    labels = {label["name"] for label in change.pull["labels"]} if change.pull else set()
    header = HEADER.match(change.title)
    kind = header["type"] if header else None
    return next(
        (group for group in GROUPS if labels.intersection(group.labels)),
        next((group for group in GROUPS if kind in group.types), OTHER),
    )


def by_bot(change):
    return (change.pull.get("user") or {}).get("type") == "Bot"


def description(change):
    """What a change says of itself: its pull request's description, or its commit's. A bot's
    quotes the notes of what it updates, breaking changes included, so it counts for nothing."""
    if change.pull is None:
        return git("log", "-1", "--format=%b", change.commit).decode(errors="replace")
    return "" if by_bot(change) else change.pull.get("body") or ""


def breaks(change):
    """Whether a change is marked as breaking: by its label, its title or its description."""
    return change.label == "major" or semver.wi.declared(change.title, description(change))


def footers(change):
    """What the breaking-change footers of a change say."""
    return [
        readable(said) for said in FOOTER.findall(semver.wi.description_text(description(change)))
    ]


def lead_of(change):
    """The gist of a change: the first paragraph of its pull request's Summary, or else of the
    whole description, without what it says of the pull request itself."""
    if change.pull is None:
        return ""
    lines = semver.wi.description_lines(description(change))
    headings = semver.wi.headings(lines)
    summary = [after for _, after, _, text in headings if re.search(r"\bsummary\W*$", text, re.I)]
    starts = {start for start, _, _, _ in headings}
    paragraph = []
    for at in range(summary[0] if summary else 0, len(lines)):
        line, fenced = lines[at]
        plain = line.strip() and not fenced and at not in starts and not NOT_PROSE.match(line)
        if plain:
            paragraph.append(line)
        elif paragraph or summary and at in starts:
            break
    said = SENTENCE.split(" ".join(" ".join(paragraph).split()))
    return readable(" ".join(each for each in said if not PROCESS.search(each)))


def subject(change):
    """A change's title for readers: without its type, scope and emoji, and capitalized."""
    title = HEADER.sub("", change.title)
    title = EMOJI_LEAD.sub("", title).strip() or title
    return words(title[:1].upper() + title[1:])


class Post:
    """What every post says in the same way: where a change is, a list of them, and who to thank."""

    def __init__(self, repo):
        self.repo, self.name = repo, repo.split("/")[1]

    def link(self, change):
        """Where a reader finds a change: its pull request, or its commit."""
        home = f"{semver.SERVER}/{self.repo}"
        if change.pull:
            return f"[#{change.number}]({home}/pull/{change.number})"
        return f"[`{change.commit[:7]}`]({home}/commit/{change.commit})"

    def points(self, changes, brief=True, most=SHOWN):
        """A list of changes, each with its gist unless BRIEF, and no more than MOST of them."""
        lines = []
        for change in changes[:most]:
            gist = "" if brief else lead_of(change)
            lines.append(f"- {subject(change)} ({self.link(change)}){': ' + gist if gist else ''}")
        if len(changes) > most:
            lines.append(f"- And {len(changes) - most} more, which the links below lead to.")
        return "\n".join(lines)

    def thanks(self, users, reason):
        """A section that thanks each of the users but the owner, or an empty text."""
        owner = self.repo.split("/")[0].lower()
        logins = {user["login"] for user in users}
        thanked = [login for login in sorted(logins, key=str.lower) if login.lower() != owner]
        if not thanked:
            return ""
        shown = listed([f"[{login}]({semver.SERVER}/{login})" for login in thanked[:SHOWN]])
        more = f" and {len(thanked) - SHOWN} more" if len(thanked) > SHOWN else ""
        return f"#### 🙌 Contributors\n\nThanks to {shown}{more} {reason}."


class Release(Post):
    """A release, the one before it, and what it holds."""

    def __init__(self, repo, release, before, changes):
        super().__init__(repo)
        self.tag, self.page = release["tag_name"], release["html_url"]
        self.title, self.published = release["name"] or self.tag, release["published_at"]
        self.before = before["tag_name"] if before else None
        self.changes = changes
        # Nobody held a release before the first, so it breaks nothing and leaves nobody exposed.
        self.breaking = [change for change in changes if before and breaks(change)]
        self.security = self.of(SECURITY) if before else []
        self.deprecated = self.of(DEPRECATION)
        notes = semver.wi.description_text(release.get("body") or "").strip()
        self.has_notes = bool(notes)
        # A person who names an advisory in the notes says that the release fixes it. A generated
        # line only gives a pull request's title.
        self.vulnerable = False
        if before:
            span = f"refs/tags/{self.before}..refs/tags/{self.tag}"
            titles = git("log", "--format=%s", span).decode(errors="replace").splitlines()
            named = ADVISORY.search(GENERATED.sub("", notes))
            self.vulnerable = bool(named or any(map(ADVISORY_MERGE.match, titles)))
        self.files = release.get("assets") or []
        self.last_day = before["published_at"] if before else None
        people = [
            each.pull["user"]
            for each in changes
            if each.pull and each.pull.get("user") and not by_bot(each)
        ]
        self.people = {user["login"]: user for user in people}

    def of(self, group):
        """Its changes of one kind, but for those that break something."""
        rest = [change for change in self.changes if change not in self.breaking]
        return [change for change in rest if group_of(change) == group]

    def headline(self):
        """The post's title: the release, and up to two kinds of change in it, those a reader has to
        act on first, then features and fixes."""
        counts = collections.Counter(group_of(c) for c in self.changes if c not in self.breaking)
        found = [plural(len(self.breaking), "breaking change")] if self.breaking else []
        if self.vulnerable and not counts[SECURITY]:
            found.append("a security fix")
        for group in (*(SECURITY, FEATURE, FIX), *GROUPS):
            if counts[group] and group.noticed:
                found.append(plural(counts.pop(group), group.one, group.many))
        emoji = "💥" if self.breaking else "🔒" if self.security or self.vulnerable else "🚀"
        what = listed(found[:2]) if found else "upkeep only" if self.changes else ""
        return f"{emoji} {self.title} released" + (f": {what}" if what else "")

    def glance(self):
        """The release in numbers."""
        tag, facts = f"refs/tags/{self.tag}", []
        if self.before:
            days = [datetime.date.fromisoformat(d[:10]) for d in (self.last_day, self.published)]
            wait = plural((days[1] - days[0]).days, "day")
            facts.append(f"Out {wait} after {words(self.before)}")
        pulls = [each for each in self.changes if each.pull]
        if pulls:
            people = f" from {plural(len(self.people), 'person', 'people')}" if self.people else ""
            facts.append(plural(len(pulls), "pull request") + people)
        if self.before:
            stat = git("diff", "--shortstat", f"refs/tags/{self.before}", tag).decode()
            files, added, gone = (
                int((re.search(rf"(\d+) {word}", stat) or [0, 0])[1])
                for word in ("file", "insertion", "deletion")
            )
            facts.append(
                f"{plural(files, 'file')} changed, with {plural(added, 'line')} added and {gone} "
                "removed"
            )
        if self.files:
            facts.append(f"{plural(len(self.files), 'file')} to download, under Links")
        return "\n".join(f"- {fact}" for fact in facts)

    def announcement(self, brief):
        told = [f"**{words(self.title)}** of {code(self.name)} is out."]
        if not self.before:
            told[0] += " It is the first release."
        if self.changes:
            counts = collections.Counter(map(group_of, self.changes))
            kinds = listed([plural(counts[g], g.one, g.many) for g in GROUPS if counts[g]])
            since = f" since {words(self.before)}" if self.before else ""
            told[0] += f" It holds {plural(len(self.changes), 'change')}{since}: {kinds}."
        if self.vulnerable:
            told.append(
                "**It fixes a vulnerability.** Update soon, even if nothing else here matters to "
                "you."
            )
        for changes, lead in (
            (self.breaking, "**It breaks compatibility.** Read these before you update:"),
            (self.security, "**It closes or hardens something.** Update soon if it affects you:"),
            (
                self.deprecated,
                "**It deprecates something.** What it deprecates still works, and goes in a later "
                "release:",
            ),
        ):
            if changes:
                told.append(f"{lead}\n\n{self.points(changes, brief)}")
        glance = self.glance()
        if glance:
            told.append(f"#### 📊 At A Glance\n\n{glance}")
        # The release's notes list every change. Without them, only this does.
        if self.changes and not self.has_notes:
            told.append(f"#### 📝 What Changed\n\n{self.points(self.changes)}")
        told.append(self.thanks(self.people.values(), "for the changes in it"))
        return "\n\n".join(filter(None, told))

    def impact(self):
        if not self.before:
            return f"Everyone who starts to use {code(self.name)}. No release came before it."
        told = f"Everyone who uses {code(self.name)}, once they update to {words(self.tag)}."
        if self.breaking:
            return (
                f"{told} Whoever relies on what the breaking changes above remove or change has to "
                "change their own code or settings. Until they update, the version they use works "
                "as before."
            )
        if self.vulnerable:
            return f"{told} Until they update, they are exposed to the vulnerability it fixes."
        return f"{told} Nothing in it is marked as breaking, so what you use should keep working."

    def urgency(self):
        if self.breaking:
            return "Action is required"
        if self.security or self.deprecated or self.vulnerable:
            return "Action is recommended"
        return "No action is needed"

    def action(self):
        steps = []
        for each in self.breaking[:SHOWN]:
            said = " ".join(footers(each))
            if said:
                steps.append(f"- Before you update, for {self.link(each)}: {said}")
            else:
                steps.append(
                    f"- Before you update, read what {self.link(each)} breaks, and change what "
                    "uses it."
                )
        if self.vulnerable:
            steps.append(f"- Update to {words(self.tag)} soon: it fixes a vulnerability.")
        steps += [
            f"- Read what {self.link(each)} closes or hardens, and update soon if it affects you."
            for each in self.security[:SHOWN]
            if each.pull
        ]
        steps += [
            f"- Move off what {self.link(each)} deprecates." for each in self.deprecated[:SHOWN]
        ]
        return "\n".join(steps) or f"None. Update to {words(self.tag)} when it suits you."

    def links(self):
        home, tag = f"{semver.SERVER}/{self.repo}", urllib.parse.quote(self.tag)
        if self.before:
            span = f"compare/{urllib.parse.quote(self.before)}...{tag}"
            every = f"- [Every change since {words(self.before)}]({home}/{span})"
        else:
            every = f"- [Every commit in it]({home}/commits/{tag})"
        about = "The release and its notes" if self.has_notes else "The release"
        files = "".join(
            f"\n- [{words(file['name'])}]({file['browser_download_url']}), {size(file['size'])}"
            for file in self.files[:SHOWN]
        )
        return (
            f"- [{about}]({self.page})\n{every}{files}\n\n"
            "Questions about this release, or trouble updating? Reply here."
        )

    def values(self, brief=False):
        """What the post puts in each field of the form, by the field's id. A BRIEF one leaves out
        the gist of each change."""
        return {
            "kind": "A release",
            "version": self.tag,
            "date": f"Now: it was published on {human_date(self.published)}.",
            "announcement": self.announcement(brief),
            "impact": self.impact(),
            "urgency": self.urgency(),
            "action": self.action(),
            "links": self.links(),
            "checklist": ["who is affected"],
        }


def paged(path):
    """Every item of a list GitHub gives in pages."""
    return [each for page in json.loads(gh("--paginate", "--slurp", path)) for each in page]


def today():
    return datetime.datetime.now(datetime.UTC).date()


class Month(Post):
    """A month of a repository, from the day START up to END, beside the month before it."""

    def __init__(self, repo, start, end, long_lived):
        super().__init__(repo)
        self.start, self.end = start, end
        self.before = (start - datetime.timedelta(days=1)).replace(day=1)
        about = json.loads(gh(f"repos/{repo}"))
        self.long_lived, self.default = long_lived, about["default_branch"]
        self.had_before = about["created_at"] < start.isoformat()
        self.has_pulls = about.get("has_pull_requests", True) is not False
        self.has_issues = about["has_issues"]
        since = f"{self.before}T00:00:00Z"
        merged = semver.merged_after(repo, since) if self.has_pulls else []
        self.merged = sorted(
            (pull for pull in merged if self.counts(pull)), key=lambda pull: pull["merged_at"]
        )
        # GitHub lists each pull request among the issues too.
        active = f"repos/{repo}/issues?state=all&since={since}&per_page=100"
        self.active = paged(active) if self.has_issues else []
        self.releases = [
            each
            for each in paged(f"repos/{repo}/releases?per_page=100")[::-1]
            if not each["draft"] and not each["prerelease"]
        ]
        self.out = self.within(self.releases, "published_at")
        self.opened = self.within(self.issues(), "created_at")
        self.closed = self.within(self.issues(), "closed_at")
        self.changes = list(map(self.change, self.within(self.merged, "merged_at")))
        self.breaking = [change for change in self.changes if breaks(change)]
        rest = [change for change in self.changes if change not in self.breaking]
        self.groups = [(g, [each for each in rest if group_of(each) == g]) for g in GROUPS]
        takers = [each.pull for each in self.changes] + self.opened
        self.people = [
            each["user"] for each in takers if each.get("user") and each["user"]["type"] != "Bot"
        ]

    def counts(self, pull):
        """Whether a merged pull request is a change of its own: no promotion or back-merge, nor
        one merged into another topic branch."""
        lands = pull["base"]["ref"] in {self.default, *self.long_lived}
        return lands and not semver.carries(self.repo, pull, self.long_lived)

    def change(self, pull):
        """A pull request as the posts tell of one."""
        names = [label["name"] for label in pull["labels"]]
        label = next((name.split()[1] for name in names if name in semver.LABELS), "")
        return version.Change(pull["number"], pull["title"], label, "", None, pull)

    def issues(self):
        return [each for each in self.active if "pull_request" not in each]

    def within(self, items, field, start=None, end=None):
        """The items whose time in FIELD falls in the month, or from START up to END."""
        first, after = (day.isoformat() for day in (start or self.start, end or self.end))
        return [each for each in items if first <= (each.get(field) or "") < after]

    def worth_telling(self):
        """Whether anyone but those who keep the repository up would want to read of it."""
        owner = self.repo.split("/")[0].lower()
        noticed = self.breaking or any(found for group, found in self.groups if group.noticed)
        others = any(user["login"].lower() != owner for user in self.people)
        return bool(self.out or noticed or others)

    def sums(self):
        """The month in a few words, such as 1 release and 12 changes merged."""
        released = [plural(len(self.out), "release")] if self.out else []
        return listed([*released, f"{plural(len(self.changes), 'change')} merged"])

    def numbers(self):
        """The month in numbers, beside the month before where the repository was there by then."""
        rows = [("Releases", self.releases, "published_at")]
        if self.has_pulls:
            rows.append(("Changes merged", self.merged, "merged_at"))
        if self.has_issues:
            rows += [("Issues opened", self.issues(), "created_at")]
            rows += [("Issues closed", self.issues(), "closed_at")]
        table = [["Count", f"{self.start:%B}"], ["---", "---:"]]
        table += [[name, len(self.within(items, field))] for name, items, field in rows]
        if self.had_before:
            table[0].append(f"{self.before:%B}")
            table[1].append("---:")
            for row, (_, items, field) in zip(table[2:], rows, strict=True):
                row.append(len(self.within(items, field, self.before, self.start)))
        return "\n".join(f"| {' | '.join(map(str, row))} |" for row in table)

    def changed(self, most):
        """The changes readers notice, by kind, then how many of each other kind there were."""
        told = ["A merged change reaches you with the first release made after it."]
        kinds = [("breaking changes", self.breaking)]
        kinds += [(group.many, found) for group, found in self.groups if group.noticed]
        for name, found in kinds:
            if found:
                head = f"##### {name.capitalize()} ({len(found)})"
                told.append(f"{head}\n\n{self.points(found, most=most)}")
        quiet = [
            plural(len(found), group.one, group.many)
            for group, found in self.groups
            if found and not group.noticed
        ]
        if quiet:
            told.append(f"Behind the scenes: {listed(quiet)}.")
        return "\n\n".join(told)

    def linked(self, items):
        return "\n".join(
            f"- [#{each['number']}: {words(each['title'])}]({each['html_url']})" for each in items
        )

    def discussed(self):
        """Up to three issues and pull requests with the most comments, of those active since the
        month began. GitHub counts the comments of a whole life, the notes of workflows included,
        so one comment is no talk yet."""
        found = [
            each
            for each in self.active
            if each["comments"] > 1
            and (each.get("user") or {}).get("type") != "Bot"
            and each["created_at"] < self.end.isoformat()
            and each["updated_at"] >= self.start.isoformat()
        ]
        return sorted(found, key=lambda each: -each["comments"])[:3]

    def coming(self):
        """The milestones that are open, and the pull requests, but for promotions."""
        told, milestones = [], []
        if self.has_issues:
            due_first = "state=open&sort=due_on&direction=asc&per_page=5"
            milestones = json.loads(gh(f"repos/{self.repo}/milestones?{due_first}"))
        for each in milestones:
            closed = each["closed_issues"]
            done = f"{closed} of {plural(closed + each['open_issues'], 'issue')} closed"
            due = f", due {human_date(each['due_on'])}" if each.get("due_on") else ""
            told.append(f"- [{words(each['title'])}]({each['html_url']}): {done}{due}")
        pulls = []
        if self.has_pulls:
            pulls = json.loads(gh(f"repos/{self.repo}/pulls?state=open&per_page=100"))
            pulls = [each for each in pulls if self.counts(each)]
        if pulls:
            told.append(self.points(list(map(self.change, pulls[:5]))))
        if len(pulls) > 5:
            more = f"{semver.SERVER}/{self.repo}/pulls"
            told.append(f"- And [{plural(len(pulls) - 5, 'more pull request')}]({more})")
        return "\n".join(told)

    def wanted(self):
        """Up to five open issues that want someone to take them."""
        found = {}
        for label in HELP if self.has_issues else ():
            labeled = f"state=open&labels={urllib.parse.quote(label)}&per_page=10"
            for each in json.loads(gh(f"repos/{self.repo}/issues?{labeled}")):
                if "pull_request" not in each:
                    found.setdefault(each["number"], each)
        return self.linked(list(found.values())[:5])

    def message(self, most):
        issues = (
            f", with {plural(len(self.opened), 'issue')} opened and {len(self.closed)} closed"
            if self.opened or self.closed
            else ""
        )
        told = [
            f"Here is what happened in {code(self.name)} in {self.start:%B} {self.start.year}: "
            f"{self.sums()}{issues}.",
            f"#### 📊 In Numbers\n\n{self.numbers()}",
        ]
        if self.out:
            releases = "\n".join(
                f"- [{words(each['name'] or each['tag_name'])}]({each['html_url']}), published on "
                f"{human_date(each['published_at'])}"
                for each in self.out[:SHOWN]
            )
            told.append(f"#### 🚀 Releases\n\n{releases}")
        if self.changes:
            told.append(f"#### 📝 What Changed\n\n{self.changed(most)}")
        talked = self.discussed()
        if talked:
            since = human_date(str(self.start))
            told.append(
                f"#### 💬 Most Discussed\n\nOf what was active since {since}, these have the most "
                f"comments:\n\n{self.linked(talked)}"
            )
        for head, found in (("🔜 Coming Up", self.coming()), ("🤝 Help Wanted", self.wanted())):
            if found:
                told.append(f"#### {head}\n\n{found}")
        told.append(self.thanks(self.people, "for taking part"))
        return "\n\n".join(filter(None, told))

    def links(self):
        home = f"{semver.SERVER}/{self.repo}"
        span = f"{self.start}..{self.end - datetime.timedelta(days=1)}"

        def search(words, kind, where):
            return f"- [{words}]({home}/{where}?q={urllib.parse.quote(f'{kind}:{span}')})"

        found = []
        if self.has_pulls:
            found.append(search("Every change merged", "is:pr is:merged merged", "pulls"))
        if self.has_issues:
            found.append(search("Every issue opened", "is:issue created", "issues"))
            found.append(search("Every issue closed", "is:issue closed", "issues"))
        found.append(f"- [Every release]({home}/releases)")
        return "\n".join(found) + "\n\nQuestions or ideas about any of it? Reply here."

    def values(self, most):
        """What the post puts in each field of the form, by the field's id, with no more than MOST
        changes of each kind."""
        return {
            "kind": "A general discussion",
            "message": self.message(most),
            "links": self.links(),
        }


def finished(body, marker):
    """The body of a post with its marker. Text the post copies brings no marker of its own."""
    body = body.replace("<!-- discussion-posts:", "<!-- discussion-posts\u200b:")
    return f"{body}\n\n{marker}"


def summarize(repo, env, facts):
    """Posts the summary of the month before, once it is over. Returns what announce() does."""
    day = today()
    if day.day > CATCH_UP:
        when = f"the first {CATCH_UP} days of a month"
        return "nothing to post", f"The month before is summed up in {when}.", []
    after = day.replace(day=1)
    first = (after - datetime.timedelta(days=1)).replace(day=1)
    name, slug = f"{first:%B} {first.year}", env["GENERAL_CATEGORY"]
    repository, categories, me = forum(repo)
    category = named(categories, slug, warns=False)
    marker = MARKER.format("summary", f"{first:%Y-%m}")
    link = f"[#{{0}}]({semver.SERVER}/{repo}/discussions/{{0}})"
    post = next(posts_of(repo, category, me, marker), None)
    if post:
        up = link.format(int(post["number"]))
        return "nothing to post", f"The summary of {name} is up already: {up}.", []
    long_lived = {branch.strip() for branch in env["LONG_LIVED"].split(",") if branch.strip()}
    month = Month(repo, first, after, long_lived)
    if not month.worth_telling():
        why = "no release, no change readers would notice and nobody else taking part"
        return "nothing to post", f"{name} had {why}, so it gets no summary.", []
    form, home = form_of(repo, slug, env["SCRIPT_REPOSITORY"])
    title = f"🗓️ {name}: {month.sums()}"
    for most in (20, 5):
        headline, body = form.render(title, month.values(most))
        if len(body) <= LIMIT:
            break
    body = finished(body, marker)
    post, warnings = start(repo, repository, category, headline, body, form.labels)
    facts += [("Month", name), ("Form", f"{code(slug)} of {code(home)}")]
    lead = f"Posted the summary of {name}, {link.format(int(post['number']))}, in {code(slug)}."
    return f"posted the summary of {name}", lead, form.warnings + warnings


def announce(repo, tag, env, facts):
    """Posts a release, unless its post is up. Returns the outcome, a sentence on it, and the
    warnings, and adds to FACTS what the summary shows. Raises Skipped."""
    release = json.loads(gh(f"repos/{repo}/releases/tags/{urllib.parse.quote(tag, safe='')}"))
    if release["draft"] or release["prerelease"]:
        kind = "draft" if release["draft"] else "pre-release"
        raise Skipped(f"{code(tag)} is a {kind}, and only a full release gets a post", warns=False)
    slug = env["ANNOUNCEMENTS_CATEGORY"]
    repository, categories, me = forum(repo)
    category = named(categories, slug)
    marker = MARKER.format("release", tag)
    link = f"[#{{0}}]({semver.SERVER}/{repo}/discussions/{{0}})"
    post = next(posts_of(repo, category, me, marker), None)
    if post:
        return "nothing to post", f"The post is up already: {link.format(int(post['number']))}.", []
    # Somebody who linked a discussion to the release gets the post there, as a reply.
    talk, url = None, release.get("discussion_url")
    if url:
        talk, there = linked(repo, int(url.rstrip("/").rsplit("/", 1)[1]), me, marker)
        if there:
            up = link.format(int(talk["number"]))
            return "nothing to post", f"The post is up already, as a reply on {up}.", []
    form, home = form_of(repo, slug, env["SCRIPT_REPOSITORY"])
    before = previous(repo, release)
    last, head = before["tag_name"] if before else None, f"refs/tags/{tag}"
    long_lived = {name.strip() for name in env["LONG_LIVED"].split(",") if name.strip()}
    changes = version.changes_since(repo, last, head, long_lived, semver.read_settings(head))
    facts += [
        ("Last release", code(last) if last else "none"),
        ("Changes", str(len(changes))),
        ("Form", f"{code(slug)} of {code(home)}"),
    ]
    told = Release(repo, release, before, changes)
    title, body = form.render(told.headline(), told.values(), reply=bool(talk))
    if len(body) > LIMIT:
        title, body = form.render(told.headline(), told.values(brief=True), reply=bool(talk))
    body = finished(body, marker)
    if talk:
        comment(talk["id"], body)
        lead = f"Replied on {link.format(int(talk['number']))}, which the release links."
        return "posted the release", lead, form.warnings
    post, warnings = start(repo, repository, category, title, body, form.labels)
    lead = f"Posted {link.format(int(post['number']))} in {code(slug)}."
    return "posted the release", lead, form.warnings + warnings


def sweep(repo, env, facts):
    """Closes each post that has been quiet long enough. Returns what announce() does. A repository
    with neither category has no post either, so it needs no warning each day."""
    days = int(float(env["CLOSE_AFTER_DAYS"]))
    if days < 0:
        return "nothing to close", f"{code('close-after-days')} is below 0, so no post closes.", []
    _, categories, me = forum(repo)
    # Closing one moves the pages, so each list is read to its end first.
    posts = []
    for kind, slug in (
        ("release", env["ANNOUNCEMENTS_CATEGORY"]),
        ("summary", env["GENERAL_CATEGORY"]),
    ):
        if slug in categories:
            marker = f"<!-- discussion-posts: {kind} "
            posts += posts_of(repo, categories[slug], me, marker, still_open=True)
    done = [post for post in posts if quiet_days(post) >= days]
    for post in done:
        # The note comes second. A run cut short between the two leaves the post closed without it,
        # where a note alone would count as something said, and keep the post open.
        close(post["id"])
        comment(
            post["id"],
            f"This post has had no new comment or reply for {plural(days, 'day')}, so it "
            "is closed to keep the open discussions current. You can still reply here with a "
            "question about it.",
        )
    facts += [("Open posts", str(len(posts))), ("Closes after", f"{plural(days, 'quiet day')}")]
    if not done:
        return "nothing to close", "No open post has been quiet long enough to close.", []
    shown = [
        f"[#{int(p['number'])}]({semver.SERVER}/{repo}/discussions/{p['number']})" for p in done
    ]
    more = f" and {len(shown) - SHOWN} more" if len(shown) > SHOWN else ""
    return f"closed {plural(len(done), 'post')}", f"Closed {listed(shown[:SHOWN])}{more}.", []


def daily(repo, env, facts):
    """Closes what is done, then sums up the month. Returns what announce() does, for both."""
    outcomes = []
    for work, done in ((sweep, "closed"), (summarize, "posted")):
        try:
            outcomes.append(work(repo, env, facts))
        except Skipped as skipped:
            lead = skipped.said(done)
            outcomes.append((f"nothing {done}", lead, [lead] if skipped.warns else []))
    did = [outcome for outcome, _, _ in outcomes if not outcome.startswith("nothing")]
    leads = dict.fromkeys(lead for _, lead, _ in outcomes)
    warnings = [warning for _, _, found in outcomes for warning in found]
    return listed(did) if did else "nothing to post or close", " ".join(leads), warnings


def main():
    env = os.environ
    repo, tag = env["REPOSITORY"], env["TAG"]
    facts = [("Release", code(tag))] if tag else []
    try:
        outcome, lead, warnings = (
            announce(repo, tag, env, facts) if tag else daily(repo, env, facts)
        )
        icon = "⚠️" if warnings else "➖" if outcome.startswith("nothing") else "✅"
    except Skipped as skipped:
        outcome, lead = "nothing posted", skipped.said("posted")
        icon, warnings = ("⚠️", [lead]) if skipped.warns else ("➖", [])
    except semver.Unreadable as e:
        path, reason = e.args
        semver.stop(
            f"{path} cannot be read, so nothing was posted: {reason}",
            f"{code(path)} cannot be read, so nothing was posted: {code(reason)}",
        )
    except subprocess.CalledProcessError as e:
        semver.stop_at(e)
    semver.logged([lead])
    for warning in warnings:
        print(f"::warning title={semver.JOB}::{semver.escaped(warning)}")
    facts += [("Warning", warning) for warning in warnings if warning != lead]
    semver.summary(icon, outcome, lead, facts)


if __name__ == "__main__":
    main()
