"""Semver label: works out from the files a pull request changes, and its title where they cannot
say, how far it moves the version, and sets that 'semver:' label.

The version is counted from these labels, so the rules are strict. The first that holds decides:

1. Nothing it changes ships: 'semver: none'.
2. It breaks something the users of the last release rely on, or says it does: 'semver: minor'.
   Once that release is v1.0.0 or later, the check also fails until an administrator sets
   'semver: major' or the description gives a reason on a 'Not breaking:' line.
3. It adds something others can rely on, or its title is a feat: 'semver: minor'.
4. It changes anything else that ships: 'semver: patch'.

No file shows every break, such as an output that now holds something else. So once there is a full
release, the description of a change that ships also says what its users must change, or 'nothing',
on a line that starts with 'Users must change:'. Anything but 'nothing' breaks what they rely on.

.github/versioning.yml says what ships and what others rely on, and every changed file counts unless
that file lists it. A change of only comments counts for nothing in two places, where the format
leaves no doubt: workflow files and Python. A label an administrator set stands. A title that does
not match the files fails the check, as does a workflow file that cannot be read.

On the schedule it labels every open pull request, a fork's included, and each one merged since the
latest release that has no label.

Reads the files with git, from the merge of the pull request into its base that the job checks out,
or on the schedule from the head it fetches, and the last release's from its tag. It reads YAML with
the yq GitHub's runners carry, and runs none of the pull request's code."""

import ast
import fnmatch
import importlib.util
import io
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import textwrap
import tokenize
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

# The check this reports as. release-version.py, which shares the reports, sets its own.
JOB = "Semver label"
SETTINGS = ".github/versioning.yml"
# What ships nothing where the settings file does not say: GitHub's, the editor's and agents' files.
NOT_SHIPPED = [
    ".github/*",
    ".gitignore",
    ".gitattributes",
    ".editorconfig",
    ".gitkeep",
    "CODEOWNERS",
    "AGENTS.md",
    ".agents/*",
    ".vscode/*",
    ".idea/*",
]
LABELS = ("semver: none", "semver: patch", "semver: minor", "semver: major")
TITLE = re.compile(r"([a-z]+)(?:\([^()]*\))?!?: \S")
WORKFLOW = re.compile(r"\.github/workflows/[^/]+\.ya?ml")
# A page added for others to rely on may come with a docs title, and any other file needs a feat.
PAGE = re.compile(r"\.(?:md|mdx|rst|adoc|html?|txt|tex|ipynb|pdf|typ)", re.I)
NUMBER = re.compile(rb"\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?")
SERVER = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
# The checkout keeps no credentials, so gh lends a fetch the job's token.
FETCH = (
    *("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"),
    *("fetch", "--quiet", "--no-tags"),
)
BACK_MERGE = re.compile(r"chore/back-merge-[0-9]+-[0-9]+-[0-9]+")


class Unreadable(Exception):
    """A file the rules must read and cannot, with why."""


def git(*args):
    """The output of a git command, as bytes, since a path or a file may hold any."""
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def parse(data, path):
    """The YAML of the file at PATH as data. Raises Unreadable with yq's reason."""
    r = subprocess.run(["yq", "--output-format=json", ".", "-"], input=data, capture_output=True)
    if r.returncode:
        said = " ".join(r.stderr.decode(errors="replace").split())
        raise Unreadable(path, said.removeprefix("Error: bad file '-': ")[:300])
    try:
        return json.loads(r.stdout) if r.stdout.strip() else None
    except ValueError:
        raise Unreadable(path, "it holds more than one YAML document") from None


def read_settings(ref):
    """The settings file at REF, as {name: patterns}, {} where there is none."""
    if not git("ls-tree", "--full-tree", "--name-only", ref, "--", SETTINGS).strip():
        return {}
    found = parse(git("cat-file", "blob", f"{ref}:{SETTINGS}"), SETTINGS)
    if found is None:
        return {}
    if not isinstance(found, dict):
        raise Unreadable(SETTINGS, "it is not a list of settings, each with its name")
    for name in ("not-shipped", "offers", "version-files"):
        value = found.get(name, [])
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise Unreadable(SETTINGS, f"{name} is not a list of patterns")
    return found


def matches(path, patterns):
    """Whether PATH matches a pattern, whose * stands for any text, folders included."""
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def changed_files(before, after):
    """{path: (side before, side after)} for each file that differs between two commits. A side
    holds the file's mode and object ID, and is None where the file does not exist. A renamed file
    is one removed and one added."""
    fields = git("diff-tree", "-r", "-z", "--no-renames", before, after).split(b"\0")
    found = {}
    for info, path in zip(fields[::2], fields[1::2], strict=False):
        old_mode, new_mode, old, new, _ = info.decode().lstrip(":").split(" ")
        sides = ((old_mode, old), (new_mode, new))
        found[path.decode(errors="surrogateescape")] = tuple(
            None if mode == "000000" else (mode, blob) for mode, blob in sides
        )
    return found


def contents(side):
    """The bytes of one side of a changed file: b'' for a submodule, whose commit is elsewhere."""
    return b"" if side[0] == "160000" else git("cat-file", "blob", side[1])


def python_code(text):
    """A Python program as its tokens, less the comments, blank lines and layout that change
    nothing it does. A shebang, a coding line and a type comment stay. Raises an exception where
    TEXT is no Python."""
    ast.parse(text)
    kept = []
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT:
            if not re.match(r"#!|#.*coding[:=]|#\s*type:", token.string):
                continue
        elif token.type == tokenize.NL:
            continue
        layout = token.type in (tokenize.INDENT, tokenize.NEWLINE)
        kept.append((token.type, "" if layout else token.string))
    return kept


HERE_DOCUMENT = re.compile(r"(?<!<)<<-?\s*(['\"]?)(\w+)\1")


def script_code(script):
    """A run: script less its comments: each whole-line comment of the shell, outside any quote,
    and those of the Python a here-document hands to python3. A comment after a command stays,
    since only a shell can tell it from text."""
    try:
        return python_code(script)
    except (SyntaxError, ValueError):
        pass  # a shell's script, as most are
    kept, shell, lines, at = [], "", script.split("\n"), 0
    while at < len(lines):
        line = lines[at]
        at += 1
        if re.match(r"\s*#(?!!)", line):
            try:
                shlex.split(shell, comments=True)
                continue
            except ValueError:
                pass  # a quote is open here, so the line is part of a text
        kept.append(line)
        shell += line + "\n"
        opened = HERE_DOCUMENT.search(line)
        if not opened:
            continue
        end = at
        while end < len(lines) and lines[end].strip() != opened[2]:
            end += 1
        document = "\n".join(lines[at:end])
        at = end
        try:
            is_python = re.search(r"\bpython3?\b", line)
            kept.append(python_code(textwrap.dedent(document)) if is_python else document)
        except (SyntaxError, ValueError):
            kept.append(document)
    return kept


def workflow_code(value, key=None):
    """A workflow's data with each run: script less its comments. A number and a boolean keep their
    type, so 1 and true stay apart."""
    if isinstance(value, dict):
        return {name: workflow_code(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return [workflow_code(item) for item in value]
    if key == "run" and isinstance(value, str):
        return script_code(value)
    return (type(value).__name__, value)


def version_only(before, after):
    """Whether two states of a file differ in the version alone: one or two lines that speak of a
    version, each the same but for the number."""
    old, new = before.split(b"\n"), after.split(b"\n")
    pairs = [(a, b) for a, b in zip(old, new, strict=False) if a != b]
    return (
        len(old) == len(new)
        and len(pairs) <= 2
        and all(
            b"version" in a.lower() and NUMBER.sub(b"", a) == NUMBER.sub(b"", b) for a, b in pairs
        )
    )


def same(path, before, after):
    """Whether a changed file still does the same: only comments or layout differ. Any doubt makes
    it a change, and so does a new mode."""
    if before[0] != after[0]:
        return False
    if WORKFLOW.fullmatch(path):
        # A workflow that cannot be read stops the check, but one the base held so is a change.
        now = parse(contents(after), path)
        try:
            return workflow_code(parse(contents(before), path)) == workflow_code(now)
        except Unreadable:
            return False
    if path.endswith(".py"):
        try:
            return python_code(contents(before).decode()) == python_code(contents(after).decode())
        except (SyntaxError, ValueError, tokenize.TokenError):
            return False
    return False


def offered(doc):
    """What a workflow others call gives them, as names, or None for one nobody can call: its
    inputs, outputs, secrets and the checks its jobs report."""
    on = doc.get("on") if isinstance(doc, dict) else None
    on = (
        {on: None}
        if isinstance(on, str)
        else dict.fromkeys(map(str, on))
        if isinstance(on, list)
        else on
    )
    if not isinstance(on, dict) or "workflow_call" not in on:
        return None
    call = on["workflow_call"] if isinstance(on["workflow_call"], dict) else {}
    names = {
        f"{kind[:-1]} {name}"
        for kind in ("inputs", "outputs", "secrets")
        for name in call.get(kind) or {}
    }
    jobs = doc.get("jobs") if isinstance(doc.get("jobs"), dict) else {}
    # A new ID under the same name keeps the check, and a new name under the same ID renames it.
    return SimpleNamespace(
        names=names, jobs=jobs, checks={(job or {}).get("name", id) for id, job in jobs.items()}
    )


def adds_to_workflow(path, before, after):
    """What a changed workflow newly gives its callers, in words, or None."""
    now = offered(parse(contents(after), path)) if after else None
    if now is None:
        return None
    try:
        was = offered(parse(contents(before), path)) if before else None
    except Unreadable:
        was = None
    if was is None:
        return "a workflow others can call"
    found = sorted(now.names - was.names)
    if set(now.jobs) - set(was.jobs):
        found += sorted(f"check {name}" for name in now.checks - was.checks)
    return ", ".join(found) or None


def beside(name):
    """The script of this name beside this one, as a module. python3 -I looks for none there."""
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wi = beside("workflow-interface")


def given(side, path):
    """What the workflow in one side of a file gives those who call it, or None where nobody can
    call it. Raises Unreadable for a file GitHub refuses."""
    try:
        return wi.interface(parse(contents(side), path))
    except ValueError as e:
        raise Unreadable(path, str(e)) from None


def called(before, held, path):
    """What the base and the last release gave those who call this workflow, or None where either
    had nothing to call, as in a file GitHub refused."""
    try:
        both = given(before, path), given(held, path)
    except Unreadable:
        return None
    return both if all(both) else None


def find_breaks(settings, files, released):
    """The changes that take something from the users of the last release, and those only a person
    can judge, each as its path and the change in words. What no release holds yet cannot break,
    so a change counts only where both the base and the release had what it takes away."""
    found, notes = [], []
    if released is None:
        return found, notes
    # What shipped then is what the release's own settings say.
    settings_then = released.settings or settings
    not_shipped = settings_then.get("not-shipped", NOT_SHIPPED)
    offers = [*settings_then.get("offers", []), *settings.get("offers", [])]
    for path, (before, after) in sorted(files.items()):
        held = released.files.get(path)
        if not before or not held or matches(path, not_shipped):
            continue
        both = called(before, held, path) if WORKFLOW.fullmatch(path) else None
        if after is None:
            if both or matches(path, offers):
                found.append((path, "is removed or renamed"))
        elif both:
            now = given(after, path)
            here_and_since = (wi.compare(then, now) for then in both)
            for kept, here, since in zip((found, notes), *here_and_since, strict=True):
                broken = {touched for touched, _ in since}
                kept += [(path, words) for touched, words in here if touched in broken]
    return found, notes


def judge_breaks(settings, files, released, title, body, by_bot):
    """What a pull request breaks, and what it says of that: whether it is marked as breaking, the
    reason it gives for breaking nobody, or None, what its users must change, as users_change()
    gives it, and whether a break is left without a reason."""
    # A description written on github.com ends its lines with CRLF.
    body = (body or "").replace("\r\n", "\n")
    found, notes = find_breaks(settings, files, released)
    # A bot's description quotes the release notes of what it updates, footers included.
    marked = wi.declared(title, "" if by_bot else body)
    reason = wi.not_breaking(body)
    return SimpleNamespace(
        found=found,
        notes=notes,
        marked=marked,
        reason=reason,
        users=None if by_bot else wi.users_change(body),
        broken=bool(found and not reason),
    )


def work_out(settings, files, title, change=None):
    """The label the changed files and the title call for, where CHANGE is what
    judge_breaks() found. Returns the label, why in words, a problem with the title or None, and a
    row for each file: its path, and what it counts as."""
    not_shipped = settings.get("not-shipped", NOT_SHIPPED)
    offers, version_files = settings.get("offers", []), settings.get("version-files", [])
    kind = TITLE.match(title)
    kind = kind[1] if kind else None
    rows, shipped, added, pages = [], [], [], []
    for path, (before, after) in sorted(files.items()):
        if matches(path, not_shipped):
            rows.append((path, "ships nothing"))
        elif (
            before
            and after
            and matches(path, version_files)
            and before[0] == after[0]
            and version_only(contents(before), contents(after))
        ):
            rows.append((path, "only the version"))
        elif before and after and same(path, before, after):
            rows.append((path, "only comments or layout"))
        else:
            shipped.append(path)
            gives = adds_to_workflow(path, before, after) if WORKFLOW.fullmatch(path) else None
            if not gives and before is None and matches(path, offers):
                gives = "a file others rely on"
            if gives:
                is_page = PAGE.fullmatch(os.path.splitext(path)[1])
                (pages if is_page else added).append(path)
            rows.append((path, f"adds {gives}" if gives else "counts"))
    if change and change.broken:
        label, why = "semver: minor", "it breaks something others rely on"
    elif not shipped:
        label, why = "semver: none", "nothing it changes ships"
    elif change and change.marked:
        label, why = "semver: minor", "it says that it is a breaking change"
    elif change and change.users:
        label, why = "semver: minor", "it says that its users must change something"
    elif added or pages:
        label, why = "semver: minor", "it adds something others can rely on"
    elif kind == "feat":
        label, why = "semver: minor", "its title is a feat"
    else:
        label, why = "semver: patch", "it changes what ships and adds nothing others can rely on"
    problem = None
    if kind in ("feat", "fix", "perf") and not shipped:
        problem = (
            f"A {kind} title says that something users get has changed, but nothing this pull "
            "request changes ships. Give the title another type, such as docs, test, ci or chore."
        )
    elif added and kind != "feat":
        problem = f"It adds something others can rely on, {added[0]}, so its title must be a feat."
    elif pages and kind not in ("feat", "docs"):
        problem = (
            f"It adds a page others can rely on, {pages[0]}, so its title must be a feat or docs."
        )
    return label, why, problem, rows


# What follows sets the label and reports it. Paths, titles and labels are the pull request
# author's text, so each prints as code, or with commands stopped.


def code(value):
    """Untrusted text as inline code: one line, fenced by more backticks than it holds."""
    value = " ".join(str(value).encode(errors="replace").decode().split()) or " "
    fence = "`" * (max((len(r) for r in re.findall(r"`+", value)), default=0) + 1)
    pad = " " if value[0] == "`" or value[-1] == "`" else ""
    return f"{fence}{pad}{value}{pad}{fence}"


def cell(value):
    """Code going into a table cell: a pipe would end the cell, even inside a code span."""
    return value.replace("|", "\\|")


def escaped(value):
    """Text for a workflow command's message, on one line. The runner turns %25 back into %."""
    return " ".join(str(value).encode(errors="replace").decode().split()).replace("%", "%25")


def summary(icon, outcome, lead, facts=(), rows=(), table=()):
    lines = [f"### {icon} {JOB}: {outcome}", "", lead]
    if facts:
        lines += [""] + [f"- **{fact}:** {value}" for fact, value in facts]
    if table:
        lines += ["", *table]
    if rows:
        files = "file" if len(rows) == 1 else "files"
        lines += ["", f"<details><summary>{len(rows)} changed {files}</summary>", ""]
        lines += ["| File | Counts as |", "| --- | --- |"]
        lines += [
            f"| {cell(code(path))} | {cell(code(what)) if what.startswith('adds ') else what} |"
            for path, what in rows[:50]
        ]
        lines += ["", f"…and {len(rows) - 50} more, listed in the log."] if len(rows) > 50 else []
        lines += ["", "</details>"]
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        out.write("\n".join(lines) + "\n")


def logged(lines):
    """Outside text for the log. The runner reads a line that starts with :: as a workflow command,
    and ##[ anywhere in a line too, so commands stay stopped while the lines print, under a random
    token none can hold."""
    token = secrets.token_hex(16)
    print(f"::stop-commands::{token}")
    for line in lines:
        print(" ".join(str(line).encode(errors="replace").decode().split()))
    print(f"::{token}::")


def stop(message, lead):
    """Ends the job as failed, with the message as its error."""
    print(f"::error title={JOB}::{escaped(message)}")
    summary("❌", "could not finish", lead)
    sys.exit(1)


def stop_at(error):
    """Ends the job as failed on a git command that failed."""
    said = error.stderr.decode(errors="replace").strip()
    call = " ".join(
        next((error.cmd[i:] for i, a in enumerate(error.cmd) if a in ("fetch", "push")), error.cmd)
    )
    call = f"git {call.removeprefix('git ')}"
    stop(f"{call} failed: {said}", f"{code(call)} failed: {code(said)}")


def call(*args, reads, into=None, **options):
    """What gh answers an API call with, written to the file INTO where one is given. A call that
    only READS is made again after 10 seconds, then after 30, where the connection dropped or GitHub
    answered 5xx. Any other answer would come back the same, and a call that writes may have been
    carried out although its answer was lost."""
    for wait in (10, 30, 0):
        with open(into or os.devnull, "wb") as file:
            r = subprocess.run(
                ["gh", "api", *args],
                stdout=file if into else subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                **options,
            )
        # gh starts a line with its name where GitHub answered, and not where the connection failed.
        answered = re.search(r"^gh: (?!.*HTTP 5)", r.stderr, re.M)
        if not r.returncode or not reads or not wait or answered:
            return r
        print(f"A call to GitHub failed, and is made again in {wait} seconds.", file=sys.stderr)
        subprocess.run(["sleep", str(wait)], check=True)


def gh(*args, absent=False):
    """The answer to an API call. A failed one ends the job, but with absent a 404 gives None."""
    r = call(*args, reads=not {"-X", "-f", "-F", "--input"} & set(args))
    if r.returncode:
        if absent and "(HTTP 404)" in r.stderr:
            return None
        method = args[args.index("-X") + 1] if "-X" in args else "GET"
        made = f"{method} {next(a for a in args if a.startswith(('repos/', 'users/', 'graphql')))}"
        error = r.stderr.strip() or f"exit code {r.returncode}"
        stop(f"The call {made} failed: {error}", f"The call {code(made)} failed: {code(error)}")
    return r.stdout


def set_by_admin(repo, number):
    """The semver label an administrator set last and has not removed, or None."""
    admins, label = {}, None
    for page in json.loads(
        gh("--paginate", "--slurp", f"repos/{repo}/issues/{number}/events?per_page=100")
    ):
        for event in page:
            name = (event.get("label") or {}).get("name")
            if event["event"] not in ("labeled", "unlabeled") or name not in LABELS:
                continue
            login = (event.get("actor") or {}).get("login") or ""
            if login not in admins:
                # A bot has no role here, and its login ends in [bot], which no person's can.
                role = (
                    None
                    if not login or login.endswith("[bot]")
                    else gh(f"repos/{repo}/collaborators/{login}/permission", absent=True)
                )
                admins[login] = role is not None and json.loads(role)["permission"] == "admin"
            if admins[login]:
                label = name if event["event"] == "labeled" else None if name == label else label
    return label


def swap(repo, number, current, wanted):
    """Leaves WANTED as the pull request's one semver label, or none where it is None. Returns what
    it did, in words."""
    done, one = [], f"repos/{repo}/issues/{number}/labels"
    for label in LABELS:
        if label in current and label != wanted:
            # A label already gone, as when two runs race, needs no removing.
            gone = (
                gh("-X", "DELETE", f"{one}/{urllib.parse.quote(label, safe='')}", absent=True)
                is None
            )
            done.append(f"{code(label)} was already gone" if gone else f"removed {code(label)}")
    if wanted and wanted not in current:
        # Only a 404 says the label does not exist here. GitHub would create one it lacks.
        if gh(f"repos/{repo}/labels/{urllib.parse.quote(wanted, safe='')}", absent=True) is None:
            stop(
                f"The label '{wanted}' does not exist here. The settings workflow creates it.",
                f"The label {code(wanted)} does not exist here, so the version cannot be counted. "
                "The settings workflow creates it.",
            )
        gh("-X", "POST", one, "-f", f"labels[]={wanted}")
        done.append(f"added {code(wanted)}")
    return ", ".join(done) or "already right"


def pull_request_files(pull):
    """What the pull request changes, as changed_files() gives it, and the commit whose settings
    judge it. It fetches the head, a fork's included, and compares it with the commit it was cut
    from, so what its base gained since is no change of its own."""
    git(*FETCH, "origin", f"refs/pull/{pull['number']}/head")
    head = git("rev-parse", "FETCH_HEAD").decode().strip()
    # The base branch of a merged one holds the change, so its base is the merge's first parent.
    base = f"{pull['merge_commit_sha']}^1" if pull.get("merged_at") else pull["base"]["sha"]
    files = changed_files(git("merge-base", base, head).decode().strip(), head)
    return files, head if SETTINGS in files else "HEAD"


def carries(repo, pull, long_lived):
    """Whether a pull request is a promotion or a back-merge, which carries the changes of others.
    A fork's branch of such a name is neither."""
    head = pull["head"]["ref"]
    here = (pull["head"]["repo"] or {}).get("full_name") == repo
    return here and (head in long_lived or BACK_MERGE.fullmatch(head) is not None)


def judge(repo, pull, long_lived, released):
    """Labels one pull request on the schedule. Returns what it did, and what it called for, both
    in words, or None for a merged one that has its label or needs none."""
    number, current = pull["number"], {label["name"] for label in pull["labels"]}
    head, merged = pull["head"]["ref"], bool(pull.get("merged_at"))
    brings_others = carries(repo, pull, long_lived)
    if merged and (brings_others or current & set(LABELS)):
        return None
    if brings_others:
        kind = "promotion" if head in long_lived else "back-merge"
        return swap(repo, number, current, None), f"none: a {kind}"
    try:
        files, commit = pull_request_files(pull)
        settings, title = read_settings(commit), pull["title"]
        by_bot = (pull.get("user") or {}).get("type") == "Bot"
        change = judge_breaks(settings, files, released, title, pull.get("body"), by_bot)
        label, why, _, _ = work_out(settings, files, title, change)
    except Unreadable as e:
        return "none", f"{code(e.args[0])} cannot be read: {code(e.args[1])}"
    except subprocess.CalledProcessError as e:
        error = e.stderr.decode(errors="replace").strip()
        return "none", f"its changes could not be read: {code(error)}"
    chosen = set_by_admin(repo, number)
    if chosen:
        label, why = chosen, "an administrator set it"
    return swap(repo, number, current, label), f"{code(label)}, since {why}"


def latest_release(repo):
    """The latest full release as GitHub gives it, or None where there is none."""
    latest = gh(f"repos/{repo}/releases/latest", absent=True)
    return None if latest is None else json.loads(latest)


def last_release(latest, depth=()):
    """What the latest full release held: its tag, its files as {path: (mode, object ID)} and its
    settings, and whether it is v1.0.0 or later. None where there is no release."""
    if latest is None:
        return None
    tag = latest["tag_name"]
    git(*FETCH, *depth, "origin", f"refs/tags/{tag}")
    return what_it_held(tag, git("rev-parse", "FETCH_HEAD^{commit}").decode().strip())


def what_it_held(tag, commit):
    """What the release of this tag held, as last_release() gives it."""
    files = {}
    for entry in filter(None, git("ls-tree", "-r", "-z", commit).split(b"\0")):
        info, path = entry.split(b"\t", 1)
        mode, _, blob = info.decode().split(" ")
        files[path.decode(errors="surrogateescape")] = (mode, blob)
    try:
        settings = read_settings(commit)
    except Unreadable:
        settings = {}
    # A tag of another style tells no version, so its users count as those of a stable one.
    stable = not re.match(r"[^0-9]*0\.\d+\.\d+", tag)
    return SimpleNamespace(tag=tag, files=files, settings=settings, stable=stable)


def answer_to_breaks(change, label, released, chosen):
    """What a pull request that breaks something still needs: what to say, and whether the check
    fails until then. None where it needs nothing."""
    said = (change.marked or change.users) and label != "semver: none"
    if released is None or not (change.broken or said):
        return None
    breaks = f"It breaks something the users of {released.tag} rely on"
    if not released.stable:
        return (
            f"{breaks}. Before v1.0.0 the check lets it pass, but avoid it where you can.",
            False,
        )
    if chosen != "semver: major":
        ways = ["Make the change without breaking anything."]
        if change.broken:
            ways.append(
                "Or, where nobody depends on what changed, start a line of the description's "
                "Validation section with 'Not breaking:' and give the reason."
            )
        if change.marked:
            ways.append("A change that breaks nobody also takes no breaking mark.")
        if change.users:
            ways.append("One that asks nothing of its users says 'Users must change: nothing'.")
        ways.append("Otherwise an administrator has to set 'semver: major'.")
        return f"{breaks}, which takes a major version. {' '.join(ways)}", True
    if not change.marked:
        return (
            f"{breaks}, and the description does not say so. Put a '!' before the title's colon, "
            "and add a 'BREAKING CHANGE:' footer that says what breaks and why it has to.",
            True,
        )
    return None


def left_unsaid(change, label, released, by_bot):
    """What to say to a pull request that ships something and does not say what its users must
    change, or None. A breaking mark says so itself, a reason for breaking nobody says it is
    nothing, and nobody can ask a bot."""
    answered = change.marked or change.reason or change.users is not None
    if released is None or label == "semver: none" or by_bot or answered:
        return None
    return (
        f"It changes what ships, and does not say what the users of {released.tag} must change. "
        "Start a line of the description with 'Users must change:' and say it, or 'nothing'."
    )


def merged_after(repo, since):
    """Each pull request merged at the time SINCE or later, or every one where it is empty."""
    page, more, found = 1, True, []
    while more:
        closed = f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100"
        batch = json.loads(gh(f"{closed}&page={page}"))
        # Sorted by last update, which is never before the merge, so the rest are older.
        recent = [pull for pull in batch if pull["updated_at"] >= since]
        found += [pull for pull in recent if pull.get("merged_at") and pull["merged_at"] >= since]
        page, more = page + 1, len(recent) == 100
    return found


def merged_since(repo, latest, branch):
    """Each pull request the default branch may hold and the latest full release does not, and that
    release in words."""
    since, counted_from = "", "none yet, so every merged pull request counts"
    if latest is not None:
        # A change can merge while a release waits on its branch, before the release's own commit is
        # made. So the first commit the release lacks sets the date, where there is an earlier one.
        tag = latest["tag_name"]
        held, tip = (urllib.parse.quote(name, safe="") for name in (tag, branch))
        since = json.loads(gh(f"repos/{repo}/commits/{held}"))["commit"]["committer"]["date"]
        lacks = json.loads(
            gh(f"repos/{repo}/compare/{held}...{tip}?per_page=1", absent=True) or '{"commits": []}'
        )
        since = min([since, *(found["commit"]["committer"]["date"] for found in lacks["commits"])])
        counted_from = f"{code(tag)}, with what merged from {code(since)} on"
    return merged_after(repo, since), counted_from


def sweep(repo, long_lived):
    """Labels every open pull request, a fork's included, and each one merged since the latest full
    release that has no label, since the next version is counted from them."""
    about = json.loads(gh(f"repos/{repo}"))
    if about.get("has_pull_requests", True) is False:
        none = "This repository has pull requests turned off, so there are none to label."
        print(none)
        summary("➖", "pull requests turned off", none)
        return
    pages = json.loads(gh("--paginate", "--slurp", f"repos/{repo}/pulls?state=open&per_page=100"))
    pulls = [pull for page in pages for pull in page]
    latest = latest_release(repo)
    merged, counted_from = merged_since(repo, latest, about["default_branch"])
    try:
        released = last_release(latest)
    except subprocess.CalledProcessError as e:
        stop_at(e)
    rows, changed = [], 0
    for pull in pulls + merged:
        judged = judge(repo, pull, long_lived, released)
        if judged is None:
            continue
        done, called_for = judged
        where = " (merged)" if pull.get("merged_at") else ""
        logged([f"#{pull['number']}{where}: {done}; calls for {called_for}"])
        link = f"[#{pull['number']}]({SERVER}/{repo}/pull/{pull['number']}){where}"
        changed += "added" in done or "removed" in done
        rows.append(f"| {link} | {cell(done)} | {cell(called_for)} |")
    lead = (
        "Labeled each open pull request, and each one merged since the latest release that had "
        "no label, so the next version counts them all."
    )
    table = ["| Pull request | Change | Calls for |", "| --- | --- | --- |", *rows[:50]]
    if len(rows) > 50:
        table += ["", f"…and {len(rows) - 50} more, listed in the log."]
    summary(
        "✅" if rows else "➖",
        f"checked {len(rows)}, {changed} changed" if rows else "no pull request to label",
        lead if rows else "No pull request is open, and none merged without a label.",
        [
            ("Open", len(pulls)),
            ("Merged since the latest release", len(merged)),
            ("Latest release", counted_from),
        ],
        table=table if rows else (),
    )


def main():
    env = os.environ
    repo, number, title, head = (env[k] for k in ("REPOSITORY", "NUMBER", "TITLE", "HEAD_REF"))
    long_lived = {branch.strip() for branch in env["LONG_LIVED"].split(",") if branch.strip()}
    if env["EVENT"] != "pull_request":
        sweep(repo, long_lived)
        return
    pull = f"[#{number}]({SERVER}/{repo}/pull/{number})"
    current = {
        label["name"]
        for label in json.loads(gh(f"repos/{repo}/issues/{number}/labels?per_page=100"))
    }
    writes = env["READ_ONLY"] != "true"
    if env["HEAD_REPOSITORY"] == repo and (head in long_lived or BACK_MERGE.fullmatch(head)):
        kind = "promotion" if head in long_lived else "back-merge"
        done = swap(repo, number, current, None)
        summary(
            "➖",
            f"{kind}, no label",
            f"{pull} is a {kind}: the pull requests it carries hold their own labels, and each "
            "counts once.",
            [("Labels", done if done != "already right" else "none to remove")],
        )
        return
    by_bot = env["AUTHOR_TYPE"] == "Bot"
    try:
        # A merge GitHub has not made again since the last push would label the wrong change.
        if git("rev-parse", "HEAD^2").decode().strip() != env["HEAD_SHA"]:
            stop(
                "The checkout is not the merge of this pull request's latest commit.",
                "The checkout is not the merge of the latest commit, so no label was worked out.",
            )
        files = changed_files("HEAD^1", "HEAD")
        settings = read_settings("HEAD")
        released = last_release(latest_release(repo), ("--depth=1",))
        change = judge_breaks(settings, files, released, title, env["BODY"], by_bot)
        label, why, problem, rows = work_out(settings, files, title, change)
    except Unreadable as e:
        path, reason = e.args
        stop(
            f"{path} cannot be read, so no label was worked out: {reason}",
            f"{code(path)} cannot be read, so no label was worked out: {code(reason)}",
        )
    except subprocess.CalledProcessError as e:
        stop_at(e)
    if by_bot:
        # A bot writes its titles by its own rules, and nobody can ask it for another.
        problem = None
    logged([f"{path}: {what}" for path, what in rows])
    chosen = set_by_admin(repo, number)
    facts = [
        ("Pull request", pull),
        ("Title", code(title[:200])),
        ("Worked out", f"{code(label)}, since {why}"),
    ]
    if released:
        facts.append(("Last release", code(released.tag)))
    if change.found and change.reason and not change.marked:
        facts.append(("Not breaking", code(change.reason[:300])))
    if released and change.users is not None and label != "semver: none":
        facts.append(("Users must change", code(change.users[:300] or "nothing")))
    if chosen:
        facts.append(
            (
                "Set by hand",
                f"{code(chosen)}, by an administrator, so it stands until they remove it",
            )
        )
    wanted = chosen or label
    if writes:
        facts.append(("Label", swap(repo, number, current, wanted)))
    elif current & set(LABELS) != {wanted}:
        print(
            "::notice title=Semver label::This run's token is read-only, so the scheduled run sets "
            f"the label; it is {wanted}."
        )
        facts.append(
            (
                "Label",
                f"{code(wanted)}, left to the scheduled run, since the pull request comes from a "
                "fork and this run's token is read-only",
            )
        )
    lead = f"{pull} moves the version by {code(wanted)}."
    # Each change that breaks something, and each only a person can judge.
    judged = [(path, words, "breaking") for path, words in change.found]
    judged += [(path, words, "for you to judge") for path, words in change.notes]
    if judged:
        logged([f"{path}: {words} ({verdict})" for path, words, verdict in judged])
    for path, words in change.notes:
        print(f"::warning title=Semver label::{escaped(f'{path}: {words}')}")
    table = ["| File | Change | Verdict |", "| --- | --- | --- |"] if judged else []
    table += [f"| {cell(code(p))} | {cell(code(w))} | {verdict} |" for p, w, verdict in judged[:50]]
    if len(judged) > 50:
        table += ["", f"…and {len(judged) - 50} more, listed in the log."]
    problems = [problem] if problem else []
    outcome = "the title does not match the files"
    answer = answer_to_breaks(change, label, released, chosen)
    if answer:
        needs, fails = answer
        if fails:
            outcome = outcome if problem else "a breaking change needs an answer"
            problems.append(needs)
        else:
            print(f"::warning title=Semver label::{escaped(needs)}")
            facts.append(("Breaking", code(needs)))
    unsaid = left_unsaid(change, label, released, by_bot)
    if unsaid:
        outcome = outcome if problems else "what its users must change is not said"
        problems.append(unsaid)
    for at, said in enumerate(problems):
        print(f"::error title=Semver label::{escaped(said)}")
        facts.insert(2 + at, ("Problem", code(said)))
    if problems:
        summary("❌", outcome, lead, facts, rows, table)
        sys.exit(1)
    summary("✅", code(wanted), lead, facts, rows, table)


if __name__ == "__main__":
    main()
