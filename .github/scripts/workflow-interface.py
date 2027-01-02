"""Workflow interface: what a reusable workflow gives the jobs that call it, which changes to it
could break them, and how a pull request says whether a change does. semver-label.py reads it.

A calling job depends on a workflow's inputs, outputs and secrets, on the permissions it must grant,
and on the names of its jobs, which name the checks a caller's rulesets require.

A pull request says it is breaking with a '!' before the colon of its title and a 'BREAKING CHANGE:'
footer in its description, as Conventional Commits in tannergolden/standards sets. Either counts
here, since Conventional commits in Pull Request Checks fails a pull request that has one without
the other. A line in the description's Validation section that starts with 'Not breaking:' and gives
a reason says that a change breaks nobody, such as renaming a job no caller requires. A line that
starts with 'Users must change:' says what the change asks of its users, or 'nothing', since no file
shows a break such as an output that now holds something else. The description is read as GitHub
shows it, so a line in an HTML comment or a code fence counts for none of these."""

import difflib
import json
import re

LEVELS = {"none": 0, "read": 1, "write": 2}
BREAKING_TITLE = re.compile(r"^[a-z]+(?:\([^()]*\))?!: \S")
BREAKING_FOOTER = re.compile(r"^BREAKING CHANGE: \S", re.M)
NOT_BREAKING = re.compile(r"^Not breaking: *(\S.*)$", re.M)
# It may sit in a list, as the other lines on what a change reaches do.
USERS_CHANGE = re.compile(r"^(?:[-*+] +)?Users must change: *(\S.*)$", re.M)
# 'nothing', alone or before a reason, and not 'nothing but the name of an input'.
NOTHING = re.compile(r"(?:nothing|none)\s*(?:$|[.,:;(]|- )", re.I)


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


def compare(old, new):
    """The changes from OLD to NEW that could break a caller, and those only a person can judge.
    Each is what it touches, such as "input 'size'", and the change in words."""
    breaking, notes = [], []

    def breaks(touched, words):
        breaking.append((touched, f"{touched} {words}"))

    if new is None:
        return [("workflow", "it can no longer be called: its workflow_call trigger is gone")], []
    for name, spec in old["inputs"].items():
        touched, now = f"input '{name}'", new["inputs"].get(name)
        if now is None:
            breaks(touched, "is removed or renamed")
            continue
        if now["required"] and not spec["required"]:
            breaks(touched, "is now required")
        if now["type"] != spec["type"]:
            breaks(touched, f"changed type from {spec['type']} to {now['type']}")
        if now["default"] != spec["default"]:
            changed = default_change(spec["default"], now["default"])
            notes.append(
                (
                    touched,
                    f"{touched} {changed}: breaking if a caller that relied on it now fails, "
                    "unless a check only finds more, which is minor",
                )
            )
    for name, spec in new["inputs"].items():
        if name not in old["inputs"] and spec["required"]:
            breaks(f"input '{name}'", "is new and required")
    for name in sorted(old["outputs"] - new["outputs"]):
        breaks(f"output '{name}'", "is removed or renamed")
    for name, required in old["secrets"].items():
        if name not in new["secrets"]:
            breaks(f"secret '{name}'", "is removed or renamed")
        elif new["secrets"][name] and not required:
            breaks(f"secret '{name}'", "is now required")
    for name, required in new["secrets"].items():
        if name not in old["secrets"] and required:
            breaks(f"secret '{name}'", "is new and required")
    for scope, level in sorted(new["permissions"].items()):
        # read-all or write-all on the base already asked for every scope at that level.
        before = max(old["permissions"].get(scope, 0), old["permissions"].get("*", 0))
        if level > before:
            asked = f"{scope}: {level_name(level)}, not {level_name(before)}"
            breaking.append((f"permission {scope}", f"the calling job must now grant {asked}"))
    for name, matrix in sorted(old["checks"].items()):
        if name not in new["checks"]:
            breaks(f"job '{name}'", "is removed or renamed, which renames its check")
        elif new["checks"][name] != matrix:
            breaks(f"job '{name}'", "changed its matrix, which renames its checks")
    for job_id in sorted(old["jobs"] - new["jobs"]):
        gone = "is gone: breaking if anything finds the job by it, as the settings workflow does"
        notes.append((f"job ID '{job_id}'", f"job ID '{job_id}' {gone}"))
    return breaking, notes


# The step of Conventional commits in pull-request-checks.yml holds the two blocks below word for
# word, since it can import no file, and test_workflow_interface.py fails when a copy differs.

# The description rule: how a pull request's description reads, as GitHub shows it.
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

# The description rule's Validation sections.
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


def users_change(body):
    """What the first 'Users must change:' line of the description says the users of this change
    must change, as the description rule reads it: '' for nothing, and None without such a line."""
    found = USERS_CHANGE.search(description_text(body or ""))
    if not found:
        return None
    said = found.group(1).strip()
    return "" if NOTHING.match(re.sub(r"[`*_]", "", said)) else said
