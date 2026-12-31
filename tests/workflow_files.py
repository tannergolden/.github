"""What the tests share to read a workflow file and to judge a condition in it as GitHub does."""

import json
import re
import subprocess
from types import SimpleNamespace


def read(path):
    """A workflow file of this repository, parsed."""
    parsed = subprocess.run(
        ["yq", "--output-format=json", ".", str(path)], capture_output=True, text=True, check=True
    )
    return json.loads(parsed.stdout)


class Context(SimpleNamespace):
    """A context object that reads a missing property as null, as GitHub's expressions do."""

    def __getattr__(self, name):
        return None


def runs(condition, github, inputs=None, status="success", steps=None, needs=None):
    """Whether a job's `if:` lets it run, for the small part of GitHub's expression syntax the
    workflows here use: comparisons, `!`, `&&`, `||`, contains(), startsWith(), endsWith(),
    format(), fromJSON() and the status functions, after the jobs before it ended in this
    status: success, failure or cancelled.
    A condition that names no status function gets success() added, as GitHub adds it. A step's
    condition reads the outputs of the steps before it from STEPS, and a job's the results of
    the jobs before it from NEEDS."""
    text = "success()" if condition is None else str(condition).strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2]
    if not re.search(r"\b(?:always|success|failure|cancelled)\(\)", text):
        text = f"success() && ({text})"
    # An input's or a job's name may hold a hyphen, which Python would read as a minus.
    text = re.sub(r"\b(inputs|needs)\.([a-z]+-[a-z-]*)", r"getattr(\1, '\2')", text)
    # A changed base names the one before it `from`, a word Python keeps for itself.
    text = re.sub(r"([\w.]+)\.from\b", r"getattr(\1, 'from')", text)
    swaps = {"&&": " and ", "||": " or ", "!": " not "}
    python = re.sub(r"'[^']*'|&&|\|\||!(?!=)", lambda m: swaps.get(m.group(0), m.group(0)), text)
    names = {
        "getattr": getattr,
        "github": github,
        "inputs": inputs or Context(),
        "steps": steps or Context(),
        "needs": needs or Context(),
        "always": lambda: True,
        "success": lambda: status == "success",
        "failure": lambda: status == "failure",
        "cancelled": lambda: status == "cancelled",
        "fromJSON": json.loads,
        "contains": lambda within, item: item in (within or ""),
        "startsWith": lambda text, start: (text or "").startswith(start),
        "endsWith": lambda text, end: (text or "").endswith(end),
        # {0} takes the first value, and null reads as an empty string.
        "format": lambda text, *values: text.format(*("" if v is None else v for v in values)),
        "true": True,
        "false": False,
        "null": None,
    }
    return bool(eval(f"({python})", {"__builtins__": {}}, names))
