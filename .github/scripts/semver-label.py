"""Semver label: works out from the files a pull request changes, and its title where they cannot
say, how far it moves the version, and sets that 'semver:' label.

The version is counted from these labels, so the rules are strict. The first that holds decides:

1. Nothing it changes ships: 'semver: none'.
2. It adds something others can rely on, or its title is a feat: 'semver: minor'.
3. It changes anything else that ships: 'semver: patch'.

.github/versioning.yml says what ships and what others rely on, and every changed file counts unless
that file lists it. A change of only comments counts for nothing in two places, where the format
leaves no doubt: workflow files and Python. A label an administrator set stands. A title that does
not match the files fails the check, as does a workflow file that cannot be read.

On the schedule it labels every open pull request, a fork's included, and each one merged since the
latest release that has no label.

Reads the files with git, from the merge of the pull request into its base that the job checks out,
or on the schedule from the head it fetches,
and YAML with the yq GitHub's runners carry. Runs none of the pull request's code."""

import ast
import fnmatch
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
from types import SimpleNamespace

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


def work_out(settings, files, title):
    """The label the changed files and the title call for. Returns the label, why in words, a
    problem with the title or None, and a row for each file: its path, and what it counts as."""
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
    if not shipped:
        label, why = "semver: none", "nothing it changes ships"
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
    lines = [f"### {icon} Semver label: {outcome}", "", lead]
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
    print(f"::error title=Semver label::{escaped(message)}")
    summary("❌", "could not finish", lead)
    sys.exit(1)


def gh(*args, absent=False):
    """The answer to an API call. A failed one ends the job, but with absent a 404 gives None."""
    r = subprocess.run(["gh", "api", *args], capture_output=True, text=True)
    if r.returncode:
        if absent and "(HTTP 404)" in r.stderr:
            return None
        method = args[args.index("-X") + 1] if "-X" in args else "GET"
        call = f"{method} {next(a for a in args if a.startswith('repos/'))}"
        error = r.stderr.strip() or f"exit code {r.returncode}"
        stop(f"The call {call} failed: {error}", f"The call {code(call)} failed: {code(error)}")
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
    # The checkout keeps no credentials, so gh lends this fetch the job's token.
    helper = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")
    git(*helper, "fetch", "--quiet", "--no-tags", "origin", f"refs/pull/{pull['number']}/head")
    head = git("rev-parse", "FETCH_HEAD").decode().strip()
    # The base branch of a merged one holds the change, so its base is the merge's first parent.
    base = f"{pull['merge_commit_sha']}^1" if pull.get("merged_at") else pull["base"]["sha"]
    files = changed_files(git("merge-base", base, head).decode().strip(), head)
    return files, head if SETTINGS in files else "HEAD"


def judge(repo, pull, long_lived):
    """Labels one pull request on the schedule. Returns what it did, and what it called for, both
    in words, or None for a merged one that has its label or needs none."""
    number, current = pull["number"], {label["name"] for label in pull["labels"]}
    head, merged = pull["head"]["ref"], bool(pull.get("merged_at"))
    here = (pull["head"]["repo"] or {}).get("full_name") == repo
    carries = here and (head in long_lived or BACK_MERGE.fullmatch(head))
    if merged and (carries or current & set(LABELS)):
        return None
    if carries:
        kind = "promotion" if head in long_lived else "back-merge"
        return swap(repo, number, current, None), f"none: a {kind}"
    try:
        files, settings = pull_request_files(pull)
        label, why, _, _ = work_out(read_settings(settings), files, pull["title"])
    except Unreadable as e:
        return "none", f"{code(e.args[0])} cannot be read: {code(e.args[1])}"
    except subprocess.CalledProcessError as e:
        error = e.stderr.decode(errors="replace").strip()
        return "none", f"its changes could not be read: {code(error)}"
    chosen = set_by_admin(repo, number)
    if chosen:
        label, why = chosen, "an administrator set it"
    return swap(repo, number, current, label), f"{code(label)}, since {why}"


def merged_since_release(repo):
    """Each pull request merged since the latest full release, and that release in words."""
    since, counted_from, found = "", "none yet, so every merged pull request counts", []
    latest = gh(f"repos/{repo}/releases/latest", absent=True)
    if latest is not None:
        # The release holds no pull request merged after its tag's commit was made. The release's
        # own dates can be hours later.
        tag = json.loads(latest)["tag_name"]
        commit = json.loads(gh(f"repos/{repo}/commits/{urllib.parse.quote(tag, safe='')}"))
        since = commit["commit"]["committer"]["date"]
        counted_from = f"{code(tag)}, counted from its commit's date, {code(since)}"
    page, more = 1, True
    while more:
        closed = f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100"
        batch = json.loads(gh(f"{closed}&page={page}"))
        # Sorted by last update, which is never before the merge, so the rest are older.
        recent = [pull for pull in batch if pull["updated_at"] >= since]
        found += [pull for pull in recent if pull.get("merged_at") and pull["merged_at"] >= since]
        page, more = page + 1, len(recent) == 100
    return found, counted_from


def sweep(repo, long_lived):
    """Labels every open pull request, a fork's included, and each one merged since the latest full
    release that has no label, since the next version is counted from them."""
    if json.loads(gh(f"repos/{repo}")).get("has_pull_requests", True) is False:
        none = "This repository has pull requests turned off, so there are none to label."
        print(none)
        summary("➖", "pull requests turned off", none)
        return
    pages = json.loads(gh("--paginate", "--slurp", f"repos/{repo}/pulls?state=open&per_page=100"))
    pulls = [pull for page in pages for pull in page]
    merged, counted_from = merged_since_release(repo)
    rows, changed = [], 0
    for pull in pulls + merged:
        judged = judge(repo, pull, long_lived)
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
    try:
        # A merge GitHub has not made again since the last push would label the wrong change.
        if git("rev-parse", "HEAD^2").decode().strip() != env["HEAD_SHA"]:
            stop(
                "The checkout is not the merge of this pull request's latest commit.",
                "The checkout is not the merge of the latest commit, so no label was worked out.",
            )
        files = changed_files("HEAD^1", "HEAD")
        label, why, problem, rows = work_out(read_settings("HEAD"), files, title)
    except Unreadable as e:
        path, reason = e.args
        stop(
            f"{path} cannot be read, so no label was worked out: {reason}",
            f"{code(path)} cannot be read, so no label was worked out: {code(reason)}",
        )
    except subprocess.CalledProcessError as e:
        error = e.stderr.decode(errors="replace").strip()
        call = " ".join(e.cmd[:2])
        stop(f"{call} failed: {error}", f"{code(call)} failed: {code(error)}")
    if env["AUTHOR_TYPE"] == "Bot":
        # A bot writes its titles by its own rules, and nobody can ask it for another.
        problem = None
    logged([f"{path}: {what}" for path, what in rows])
    chosen = set_by_admin(repo, number)
    facts = [
        ("Pull request", pull),
        ("Title", code(title[:200])),
        ("Worked out", f"{code(label)}, since {why}"),
    ]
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
    if problem:
        print(f"::error title=Semver label::{escaped(problem)}")
        facts.insert(2, ("Problem", code(problem)))
        summary("❌", "the title does not match the files", lead, facts, rows)
        sys.exit(1)
    summary("✅", code(wanted), lead, facts, rows)


if __name__ == "__main__":
    main()
