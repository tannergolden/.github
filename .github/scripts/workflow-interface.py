"""Workflow Interface: compares each reusable workflow's interface on a pull request's base and
head, and fails when a change could break a caller and the pull request does not say it is
breaking.

The interface of a reusable workflow is what a calling job depends on: its inputs, outputs and
secrets, the permissions the calling job must grant, and the names of its jobs, which name the
checks a caller's rulesets require. A pull request says it is breaking with a '!' before the colon
of its title or a 'BREAKING CHANGE:' footer in its description, as Conventional Commits sets, which
Pull Request Labels turns into 'semver: major'. A line in the description that starts with
'Not breaking:' and gives a reason passes a change the check would flag, such as renaming a job no
caller requires, and the run lists what it passed.

A promotion, or the back-merge, runs with PROMOTION=true. It carries only changes that topic pull
requests brought, and each was judged when it merged, so the run lists them and passes: judging
them again would fail a pull request that has no branch of its own to take a fix.

Reads the workflow files with git and the yq GitHub's runners carry; calls no API.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

LEVELS = {"none": 0, "read": 1, "write": 2}
BREAKING_TITLE = re.compile(r"^[a-z]+(?:\([^()]*\))?!: \S")
BREAKING_FOOTER = re.compile(r"^BREAKING CHANGE: \S", re.M)
NOT_BREAKING = re.compile(r"^Not breaking: *(\S.*)$", re.M)


def parse(text):
    """A workflow file's YAML as data, parsed by yq as on a runner."""
    with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as f:
        f.write(text)
    try:
        out = subprocess.run(
            ["yq", "--output-format=json", ".", f.name], check=True, capture_output=True, text=True
        ).stdout
    finally:
        os.unlink(f.name)
    return json.loads(out) if out.strip() else None


def permissions(value):
    """A permissions: block as {scope: level}; read-all and write-all as the scope '*'."""
    if value in ("read-all", "write-all"):
        return {"*": LEVELS[value.split("-")[0]]}
    if not isinstance(value, dict):
        return {}
    return {scope: LEVELS.get(level, 0) for scope, level in value.items()}


def interface(doc):
    """What a calling job depends on, or None for a workflow nobody can call."""
    if not isinstance(doc, dict):
        return None
    on = doc.get("on")
    if isinstance(on, str):
        on = {on: None}
    elif isinstance(on, list):
        on = dict.fromkeys(on)
    if not isinstance(on, dict) or "workflow_call" not in on:
        return None
    call = on["workflow_call"] or {}
    inputs = {
        name: {
            "type": (spec or {}).get("type"),
            "required": bool((spec or {}).get("required")),
            "default": (spec or {}).get("default"),
        }
        for name, spec in (call.get("inputs") or {}).items()
    }
    secrets = {
        name: bool((spec or {}).get("required"))
        for name, spec in (call.get("secrets") or {}).items()
    }
    granted = {}
    jobs = doc.get("jobs") or {}
    for job in jobs.values():
        # A job without its own block gets the workflow's, and asks for nothing more without one.
        wanted = permissions(job.get("permissions", doc.get("permissions")))
        for scope, level in wanted.items():
            granted[scope] = max(granted.get(scope, 0), level)
    return {
        "inputs": inputs,
        "outputs": set(call.get("outputs") or {}),
        "secrets": secrets,
        "permissions": granted,
        # A matrix adds its values to each check's name, so the matrix counts as part of the names.
        "checks": {
            str((job or {}).get("name") or job_id): json.dumps(
                ((job or {}).get("strategy") or {}).get("matrix"), sort_keys=True, default=str
            )
            for job_id, job in jobs.items()
        },
    }


def level_name(level):
    return next(name for name, value in LEVELS.items() if value == level)


def compare(old, new):
    """The changes from old to new that could break a caller, and the ones to point out."""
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
                f"input '{name}' changed its default from {spec['default']!r} to "
                f"{now['default']!r}: breaking if a caller that relied on it now fails"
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
    return breaking, notes


def declared(title, body):
    """Whether the pull request says it is breaking, as Conventional Commits marks it."""
    return bool(BREAKING_TITLE.match(title or "") or BREAKING_FOOTER.search(body or ""))


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def changes(base, folder):
    """{workflow path: (breaking, notes)} for each workflow on base that callers can call."""
    found = {}
    git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")  # a base that is no commit fails
    # A base without the folder, such as a long-lived branch still at its empty first commit,
    # holds no workflow a caller could call, so no change can break one.
    exists = subprocess.run(["git", "cat-file", "-e", f"{base}:{folder}"], capture_output=True)
    if exists.returncode:
        return found
    for path in git("ls-tree", "--name-only", f"{base}:{folder}").split():
        if not path.endswith((".yml", ".yaml")):
            continue
        full = f"{folder}/{path}"
        old = interface(parse(git("show", f"{base}:{full}")))
        if old is None:
            continue
        head = Path(full)
        new = interface(parse(head.read_text())) if head.exists() else None
        if not head.exists():
            found[full] = (["the workflow is removed or renamed"], [])
        else:
            found[full] = compare(old, new)
    return found


def main():
    base = os.environ["BASE"]
    # A description written on github.com ends its lines with CRLF.
    title = os.environ.get("TITLE", "")
    body = os.environ.get("BODY", "").replace("\r\n", "\n")
    folder = os.environ.get("WORKFLOWS", ".github/workflows")
    promotion = os.environ.get("PROMOTION") == "true"
    found = changes(base, folder)
    breaking = [(path, b) for path, (items, _) in found.items() for b in items]
    for path, (_, notes) in found.items():
        for note in notes:
            print(f"::warning file={path},title=Workflow interface::{note}")
    summary = ["### Workflow interface", ""]
    if not breaking:
        print("No reusable workflow changed in a way that could break a caller.")
        summary.append("No change could break a caller.")
    elif promotion:
        print("A promotion: each change was judged on the topic pull request that brought it:")
        summary.append("A promotion, each change judged on the topic pull request that brought it:")
    elif declared(title, body):
        print("The pull request says it is breaking, so these changes are expected:")
        summary.append("Breaking, as the pull request says:")
    else:
        reason = NOT_BREAKING.search(body or "")
        if reason:
            print(f"Passed as not breaking: {reason.group(1)}")
            summary.append(f"Passed as not breaking ({reason.group(1)}):")
        else:
            summary.append("Breaking, but the pull request does not say so:")
    for path, item in breaking:
        summary.append(f"- `{path}`: {item}")
        print(f"- {path}: {item}")
    with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a", encoding="utf-8") as out:
        out.write("\n".join(summary) + "\n")
    passed = promotion or declared(title, body) or NOT_BREAKING.search(body or "")
    if breaking and not passed:
        for path, item in breaking:
            print(f"::error file={path},title=Workflow interface::{item}")
        print(
            "::error title=Workflow interface::These changes can break a caller. Mark the pull "
            "request breaking with a '!' before the title's colon and a 'BREAKING CHANGE:' footer, "
            "or, if no caller depends on what changed, add a line to the description that starts "
            "with 'Not breaking:' and says why."
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
