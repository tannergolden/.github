"""Workflow Interface: compares each reusable workflow's interface on a pull request's base and
head, and fails when a change could break a caller and the pull request does not say it is
breaking.

The interface of a reusable workflow is what a calling job depends on: its inputs, outputs and
secrets, the permissions the calling job must grant, and the names of its jobs, which name the
checks a caller's rulesets require. It also holds the IDs of the jobs that CHECK_JOBS in
repository-settings.py names: the settings workflow finds each check it requires by its job's ID,
in the workflow file at a repository's pin.

A pull request says it is breaking with a '!' before the colon of its title and a 'BREAKING CHANGE:'
footer in its description, as Conventional Commits in tannergolden/standards sets. This check counts
either mark, since Conventional commits in Pull Request Checks fails a pull request that has one
without the other, and the Type and semver labels job of Pull Request Triage turns either into
'semver: major'. A line in the description's Validation section that starts with 'Not breaking:'
and gives a reason passes a change the check would flag, such as renaming a job no caller requires,
and the run lists what it passed. The description is read as GitHub shows it, by the description
rule below, so a line in an HTML comment or a code fence counts for neither.

A promotion runs with PROMOTION=true. It carries only changes that topic pull requests brought,
and each was judged when it merged, so the run lists them and passes: judging them again would fail
a pull request that has no branch of its own to take a fix. A back-merge has one,
chore/back-merge-<x>-<y>-<z>, so it is judged as a topic pull request is.

Reads the workflow files with git and the yq GitHub's runners carry, and CHECK_JOBS from the base's
repository-settings.py with git; calls no API.
"""

import ast
import difflib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

LEVELS = {"none": 0, "read": 1, "write": 2}
BREAKING_TITLE = re.compile(r"^[a-z]+(?:\([^()]*\))?!: \S")
BREAKING_FOOTER = re.compile(r"^BREAKING CHANGE: \S", re.M)
NOT_BREAKING = re.compile(r"^Not breaking: *(\S.*)$", re.M)
# The settings script, whose CHECK_JOBS names the jobs each ruleset requires a check of.
SETTINGS = ".github/scripts/repository-settings.py"


def parse(text):
    """A workflow file's YAML as data, parsed by yq as on a runner. Raises ValueError with yq's
    reason where it cannot."""
    with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as f:
        f.write(text)
    try:
        r = subprocess.run(
            ["yq", "--output-format=json", ".", f.name], capture_output=True, text=True
        )
    finally:
        os.unlink(f.name)
    if r.returncode:
        # yq names the temporary file, which says nothing to the reader.
        said = " ".join(r.stderr.split()).removeprefix(f"Error: bad file '{f.name}': ")
        raise ValueError(said[:300] or f"yq exited with {r.returncode}")
    return json.loads(r.stdout) if r.stdout.strip() else None


def mapping(value, what):
    """VALUE, the part of a workflow file WHAT names, as a mapping, {} when it is left empty.
    Raises ValueError for anything else, which GitHub refuses too."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{what} is not a mapping")
    return value


def permissions(value):
    """A permissions: block as {scope: level}; read-all and write-all as the scope '*'. Raises
    ValueError for a level that is a list or a mapping."""
    if value in ("read-all", "write-all"):
        return {"*": LEVELS[value.split("-")[0]]}
    if not isinstance(value, dict):
        return {}
    for scope, level in value.items():
        if isinstance(level, (list, dict)):
            raise ValueError(f"permission '{scope}' is a block, not a level")
    return {scope: LEVELS.get(level, 0) for scope, level in value.items()}


def matrix(job):
    """JOB's matrix, or its whole strategy where one expression gives it. A matrix adds its values
    to each check's name, so it counts as part of the names."""
    strategy = job.get("strategy")
    return strategy.get("matrix") if isinstance(strategy, dict) else strategy


def interface(doc):
    """What a calling job depends on, or None for a workflow nobody can call. Raises ValueError
    for a mistake GitHub refuses the file for, such as a job with nothing under it."""
    if not isinstance(doc, dict):
        return None
    on = doc.get("on")
    if isinstance(on, str):
        on = {on: None}
    elif isinstance(on, list):
        if not all(isinstance(event, str) for event in on):
            raise ValueError("on lists a block where the name of an event belongs")
        on = dict.fromkeys(on)
    if not isinstance(on, dict) or "workflow_call" not in on:
        return None
    call = mapping(on["workflow_call"], "workflow_call")
    inputs = {}
    for name, spec in mapping(call.get("inputs"), "inputs").items():
        spec = mapping(spec, f"input '{name}'")
        inputs[name] = {
            "type": spec.get("type"),
            "required": bool(spec.get("required")),
            "default": spec.get("default"),
        }
    secrets = {
        name: bool(mapping(spec, f"secret '{name}'").get("required"))
        for name, spec in mapping(call.get("secrets"), "secrets").items()
    }
    # GitHub holds the calling job to the workflow's own block too, whatever its jobs set.
    granted = dict(permissions(doc.get("permissions")))
    jobs = mapping(doc.get("jobs"), "jobs")
    for job_id, job in jobs.items():
        if job is None:
            raise ValueError(f"job '{job_id}' has nothing under it")
        mapping(job, f"job '{job_id}'")
        # A job without its own block gets the workflow's, which is counted already.
        for scope, level in permissions(job.get("permissions")).items():
            granted[scope] = max(granted.get(scope, 0), level)
    return {
        "inputs": inputs,
        "outputs": set(mapping(call.get("outputs"), "outputs")),
        "secrets": secrets,
        "permissions": granted,
        "checks": {
            str(job.get("name") or job_id): json.dumps(matrix(job), sort_keys=True, default=str)
            for job_id, job in jobs.items()
        },
        # The settings workflow finds a job whose check a ruleset requires by its ID.
        "jobs": set(jobs),
    }


def level_name(level):
    return next(name for name, value in LEVELS.items() if value == level)


def quoted_lines(lines):
    """LINES quoted as a list in words: 'a', or 'a' and 'b', or 'a', 'b' and 'c'."""
    shown = [repr(line) for line in lines]
    return f"{', '.join(shown[:-1])} and {shown[-1]}" if len(shown) > 1 else shown[0]


def default_change(old, new):
    """How an input's default changed, in words. A default of more than one line, such as a list,
    gives only the lines added and removed: the whole of both would fill the warning."""
    both = isinstance(old, str) and isinstance(new, str)
    before, after = (old.splitlines(), new.splitlines()) if both else ([], [])
    if len(before) < 2 and len(after) < 2:
        return f"changed its default from {old!r} to {new!r}"
    added, removed = [], []
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    for tag, start, end, new_start, new_end in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            removed += before[start:end]
        if tag in ("replace", "insert"):
            added += after[new_start:new_end]
    if not added and not removed:
        return "changed only the line breaks of its default"
    parts = []
    if added:
        parts.append(f"adding the line{'s' * (len(added) > 1)} {quoted_lines(added)}")
    if removed:
        parts.append(f"removing the line{'s' * (len(removed) > 1)} {quoted_lines(removed)}")
    return "changed its default, " + ", and ".join(parts)


def compare(old, new, required_jobs=()):
    """The changes from old to new that could break a caller, and the ones to point out.
    REQUIRED_JOBS holds the IDs of the jobs CHECK_JOBS names in the workflow."""
    breaking, notes = [], []
    if new is None:
        return ["it can no longer be called: its workflow_call trigger is gone"], notes
    for name, spec in old["inputs"].items():
        now = new["inputs"].get(name)
        if now is None:
            breaking.append(f"input '{name}' is removed or renamed")
            continue
        if now["required"] and not spec["required"]:
            breaking.append(f"input '{name}' is now required")
        if now["type"] != spec["type"]:
            breaking.append(f"input '{name}' changed type from {spec['type']} to {now['type']}")
        if now["default"] != spec["default"]:
            notes.append(
                f"input '{name}' {default_change(spec['default'], now['default'])}: breaking if a "
                "caller that relied on it now fails, unless a check only finds more, which is minor"
            )
    for name, spec in new["inputs"].items():
        if name not in old["inputs"] and spec["required"]:
            breaking.append(f"input '{name}' is new and required")
    for name in sorted(old["outputs"] - new["outputs"]):
        breaking.append(f"output '{name}' is removed or renamed")
    for name, required in old["secrets"].items():
        if name not in new["secrets"]:
            breaking.append(f"secret '{name}' is removed or renamed")
        elif new["secrets"][name] and not required:
            breaking.append(f"secret '{name}' is now required")
    for name, required in new["secrets"].items():
        if name not in old["secrets"] and required:
            breaking.append(f"secret '{name}' is new and required")
    for scope, level in sorted(new["permissions"].items()):
        # read-all or write-all on the base already asked for every scope at that level.
        before = max(old["permissions"].get(scope, 0), old["permissions"].get("*", 0))
        if level > before:
            breaking.append(
                f"the calling job must now grant {scope}: {level_name(level)}, "
                f"not {level_name(before)}"
            )
    for name, matrix in sorted(old["checks"].items()):
        if name not in new["checks"]:
            breaking.append(f"job '{name}' is removed or renamed, which renames its check")
        elif new["checks"][name] != matrix:
            breaking.append(f"job '{name}' changed its matrix, which renames its checks")
    # A renamed ID keeps the check's name, but at each pin where the two differ the settings
    # workflow finds no job by the ID CHECK_JOBS names, so a ruleset it creates there goes without
    # the check. One that already requires it keeps it.
    for job_id in sorted((set(required_jobs) & old["jobs"]) - new["jobs"]):
        breaking.append(
            f"job ID '{job_id}' is removed or renamed, and the settings workflow finds its "
            "required check by that ID"
        )
    return breaking, notes


# The description rule: how a pull request's description reads, as GitHub shows it.
# pull-request-checks.yml, pull-request-triage.yml and workflow-interface.py each hold this block
# word for word, since no step of theirs can import a shared file, and test_workflow_interface.py
# fails when a copy differs.
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def description_lines(body):
    """BODY's lines as GitHub shows them, each with whether it sits in a code fence, the fence's
    own lines included. An HTML comment is taken out. A '<!--' its line does not close hides all
    up to the next '-->', or all that follows when none comes, where GitHub hides it: when it
    starts its line, after up to three spaces, or when a later line of its paragraph closes it.
    Any other is text, and so is a '<!--' in a code fence. No '<!--' reads ahead for its '-->',
    so a body of many of them stays quick."""
    raw = body.replace("\r\n", "\n").split("\n")
    # For each line, the next line from it on that holds '-->', and the next blank one, read once
    # from the end.
    closer, blank = [len(raw)] * (len(raw) + 1), [len(raw)] * (len(raw) + 1)
    for i in range(len(raw) - 1, -1, -1):
        closer[i] = i if "-->" in raw[i] else closer[i + 1]
        blank[i] = i if not raw[i].strip() else blank[i + 1]
    lines, fence, hidden = [], "", False
    for i, line in enumerate(raw):
        at = 0
        if hidden:
            # The comment runs to the first '-->', and the rest of that line shows.
            end = line.find("-->")
            if end < 0:
                continue
            at, hidden = end + 3, False
        else:
            m = FENCE.match(line)
            if m and not fence and m.group(1)[0] == "`" and "`" in line[m.end() :]:
                # A backtick fence's info string holds no backtick, so this line opens none.
                m = None
            if fence or m:
                # A fence ends at a line of its own mark alone, at least as long as the opening,
                # though spaces or tabs may follow it.
                if not fence:
                    fence = m.group(1)
                elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                    if not line.strip(" \t`~"):
                        fence = ""
                lines.append((line, True))
                continue
        kept = []
        while (start := line.find("<!--", at)) >= 0:
            kept.append(line[at:start])
            end = line.find("-->", start + 4)
            if end >= 0:
                at = end + 3
                continue
            # Unclosed on its line, it is a comment where it starts the line or its paragraph
            # closes it, and text anywhere else.
            at = start
            if (start <= 3 and not line[:start].strip(" ")) or closer[i + 1] < blank[i + 1]:
                hidden, at = True, len(line)
            break
        lines.append(("".join(kept) + line[at:], False))
    return lines


def description_text(body):
    """BODY's text as description_lines() gives it, less the lines in a code fence: the text a
    line such as a 'BREAKING CHANGE:' footer is looked for in."""
    return "\n".join(line for line, fenced in description_lines(body) if not fenced)


# End of the description rule.

# The description rule's Validation sections. pull-request-checks.yml and workflow-interface.py
# each hold this block word for word, and test_workflow_interface.py fails when a copy differs.
ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t](.*))?$")
UNDERLINE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
RULE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
# A list item, a quote, a table row or an HTML tag: it and the lines after it, up to a blank one,
# are no paragraph an underline could make a heading.
BLOCK = re.compile(r"^ {0,3}(?:[>|<]|(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$))")
# A Validation heading's text: the word, in any case, after any run of emoji, such as '✅ 🧪' or
# ':white_check_mark:', and before any colon. Each word before it is read on its own, so no
# pattern repeats a group, which could backtrack for long.
SHORTCODE = re.compile(r":\w[\w+-]*:")
SYMBOLS = re.compile(r"[^\w\s]*")
VALIDATION = re.compile(r"(?i:Validation)")


def names_validation(text):
    """Whether TEXT, a heading's text, names a Validation section."""
    text = (text[:-1] if text.endswith(":") else text).rstrip()
    emoji = text[:-10]
    if not VALIDATION.fullmatch(text[-10:]) or emoji[:1].isspace():
        return False
    if emoji and not emoji[-1].isspace():
        return False
    return all(SYMBOLS.fullmatch(SHORTCODE.sub("", word)) for word in emoji.split())


def headings(lines):
    """Each heading among LINES, as description_lines() gives them, as GitHub renders one: its
    first line, the line after it, its level and its text. A line that starts with one to six '#'
    is one, and so is a paragraph underlined with '=' for level 1 or '-' for level 2. A line in a
    code fence is never one."""
    found, start, carried = [], None, False
    for i, (line, fenced) in enumerate(lines):
        atx = None if fenced else ATX.match(line)
        if fenced or atx or not line.strip():
            start, carried = None, False
            if atx:
                # A run of '#' that ends the line after a space closes it, and is no part of it.
                text = (atx.group(2) or "").strip(" \t")
                bare = text.rstrip("#")
                text = bare.rstrip(" \t") if not bare or bare[-1] in " \t" else text
                found.append((i, i + 1, len(atx.group(1)), text))
        elif start is not None and UNDERLINE.match(line):
            text = " ".join(part.strip(" \t") for part, _ in lines[start:i])
            found.append((start, i + 1, 1 if line.strip()[0] == "=" else 2, text))
            start = None
        elif RULE.match(line):
            start, carried = None, False
        elif BLOCK.match(line):
            start, carried = None, True
        elif start is None and not carried and not line.startswith(("    ", "\t")):
            # Four spaces of indent start a code block, not a paragraph.
            start = i
    return found


def validation_sections(lines):
    """The lines of each Validation section among LINES, as description_lines() gives them: those
    after its heading up to the next heading of its level or higher."""
    found, sections = headings(lines), []
    for n, (_, after, level, text) in enumerate(found):
        if not names_validation(text):
            continue
        end = len(lines)
        for j in range(n + 1, len(found)):
            if found[j][2] <= level:
                end = found[j][0]
                break
        sections.append(lines[after:end])
    return sections


# End of the description rule's Validation sections.


def declared(title, body):
    """Whether the pull request says it is breaking: a '!' in its title, or a 'BREAKING CHANGE:'
    footer in its description as the description rule reads it. Conventional Commits marks a break
    with both, and either counts here, since Conventional commits in Pull Request Checks fails a
    pull request that has one without the other."""
    footer = BREAKING_FOOTER.search(description_text(body or ""))
    return bool(BREAKING_TITLE.match(title or "") or footer)


def not_breaking(body):
    """The reason a 'Not breaking:' line in the description's Validation section gives, as the
    description rule reads it, or None."""
    sections = validation_sections(description_lines(body or ""))
    text = "\n".join(line for section in sections for line, fenced in section if not fenced)
    found = NOT_BREAKING.search(text)
    return found.group(1) if found else None


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def exists(base, path):
    """Whether BASE holds PATH. A read that fails stops the check, as every git read here does,
    rather than count the path as missing."""
    return bool(git("ls-tree", "--full-tree", "--name-only", base, "--", path).strip())


def check_jobs(text):
    """CHECK_JOBS from TEXT, the settings script: {a workflow file's name without its extension:
    the IDs of its jobs whose checks the rulesets require}. Read as written, never run."""
    for node in ast.parse(text).body:
        names = [getattr(target, "id", "") for target in getattr(node, "targets", [])]
        if isinstance(node, ast.Assign) and names == ["CHECK_JOBS"]:
            return {name: set(ids) for name, ids in ast.literal_eval(node.value).items()}
    raise ValueError(f"{SETTINGS} sets no CHECK_JOBS")


class Unreadable(Exception):
    """A workflow file on the head that the check cannot read: its path, and why."""


def changes(base, folder):
    """{workflow path: (breaking, notes)} for each workflow on base that callers can call. Raises
    Unreadable for the first of them the head holds with a mistake in it."""
    found = {}
    git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")  # a base that is no commit fails
    # A base without the folder, such as a long-lived branch still at its empty first commit,
    # holds no workflow a caller could call, so no change can break one.
    if not exists(base, folder):
        return found
    # The jobs whose checks the base's settings script requires, by ID. It runs from the default
    # branch, so whichever ID its CHECK_JOBS names, a pin that holds the other has no job by it.
    required = check_jobs(git("show", f"{base}:{SETTINGS}")) if exists(base, SETTINGS) else {}
    for path in git("ls-tree", "--name-only", f"{base}:{folder}").split():
        if not path.endswith((".yml", ".yaml")):
            continue
        full = f"{folder}/{path}"
        old = interface(parse(git("show", f"{base}:{full}")))
        if old is None:
            continue
        head = Path(full)
        try:
            new = interface(parse(head.read_text())) if head.exists() else None
        except ValueError as e:
            raise Unreadable(full, str(e)) from None
        if not head.exists():
            found[full] = (["the workflow is removed or renamed"], [])
        else:
            found[full] = compare(old, new, required.get(Path(path).stem, ()))
    return found


# The names in each change come from the head's workflow files and a 'Not breaking:' reason from
# the description, both the pull request author's, so each is printed escaped.


def command_text(value):
    """VALUE as a workflow command's message, which a CR or LF would end. The runner reads each
    escape back."""
    return str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def command_property(value):
    """VALUE as a workflow command's property, such as file=, which a ':' or ',' would end."""
    return command_text(value).replace(":", "%3A").replace(",", "%2C")


def code(value):
    """Untrusted text as inline code: one line, fenced by more backticks than it holds."""
    value = " ".join(str(value).split()) or " "
    fence = "`" * (max((len(r) for r in re.findall(r"`+", value)), default=0) + 1)
    pad = " " if value[0] == "`" or value[-1] == "`" else ""
    return f"{fence}{pad}{value}{pad}{fence}"


def plain(value):
    """Untrusted text as plain words: one line, every Markdown and HTML character escaped, and
    the colon of a web address, which GitHub would make a link with the next backslash in it."""
    return re.sub(r"([\\`*_{}\[\]()<>#+\-.!|~@&]|:(?=//))", r"\\\1", " ".join(str(value).split()))


def logged(lines):
    """Untrusted text for the log, a line each with its control characters escaped. The runner
    reads a line that starts with :: as a workflow command, and ##[ anywhere in a line too, so
    commands stay stopped while the lines print, under a random token no line can hold."""
    token = secrets.token_hex(16)
    print(f"::stop-commands::{token}")
    for line in lines:
        print(re.sub(r"[\x00-\x1f\x7f]", lambda m: f"\\x{ord(m[0]):02x}", str(line)))
    print(f"::{token}::")


def write_summary(lines):
    with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a", encoding="utf-8") as out:
        out.write("\n".join(["### Workflow interface", "", *lines]) + "\n")


def main():
    base = os.environ["BASE"]
    # A description written on github.com ends its lines with CRLF.
    title = os.environ.get("TITLE", "")
    body = os.environ.get("BODY", "").replace("\r\n", "\n")
    folder = os.environ.get("WORKFLOWS", ".github/workflows")
    promotion = os.environ.get("PROMOTION") == "true"
    try:
        found = changes(base, folder)
    except Unreadable as e:
        path, reason = e.args
        where = command_property(path)
        said = command_text(f"the check cannot read this workflow: {reason}")
        print(f"::error file={where},title=Workflow interface::{said}")
        write_summary([f"The check cannot read {code(path)}: {plain(reason)}"])
        sys.exit(1)
    breaking = [(path, b) for path, (items, _) in found.items() for b in items]
    defaults = [(path, note) for path, (_, notes) in found.items() for note in notes]
    # A changed default fails nothing, so the run lists the defaults only where nothing else does.
    listed = breaking or defaults
    for path, note in defaults:
        where = command_property(path)
        print(f"::warning file={where},title=Workflow interface::{command_text(note)}")
    summary = []
    heading = None
    if not listed:
        print("No reusable workflow changed in a way that could break a caller.")
        summary.append("No change could break a caller.")
    elif promotion:
        heading = "A promotion: each change was judged on the topic pull request that brought it:"
        summary.append("A promotion, each change judged on the topic pull request that brought it:")
    elif declared(title, body):
        heading = "The pull request says it is breaking, so these changes are expected:"
        summary.append("Breaking, as the pull request says:")
    else:
        reason = not_breaking(body)
        if reason:
            heading = f"Passed as not breaking: {reason}"
            summary.append(f"Passed as not breaking ({plain(reason)}):")
        elif breaking:
            summary.append("Breaking, but the pull request does not say so:")
        else:
            heading = "No change fails this check, but each changed default needs judging:"
            summary.append(heading)
    for path, item in listed:
        summary.append(f"- {code(path)}: {plain(item)}")
    if listed:
        logged(([heading] if heading else []) + [f"- {path}: {item}" for path, item in listed])
    write_summary(summary)
    passed = promotion or declared(title, body) or not_breaking(body)
    if breaking and not passed:
        for path, item in breaking:
            where = command_property(path)
            print(f"::error file={where},title=Workflow interface::{command_text(item)}")
        print(
            "::error title=Workflow interface::These changes can break a caller. Mark the pull "
            "request breaking with a '!' before the title's colon and a 'BREAKING CHANGE:' footer, "
            "or, if no caller depends on what changed, add a line to the description's Validation "
            "section that starts with 'Not breaking:' and says why."
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
