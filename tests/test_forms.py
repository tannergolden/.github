"""Issue and discussion forms: every issue form, config.yml, every discussion category form and the
vulnerability report form hold only the keys and element types GitHub's syntax permits for their
kind, and set only labels LABELS holds. GitHub reports a form with a key it does not permit as
invalid and leaves off a label the repository lacks, so either fails here first."""

import json
import re
import subprocess
import unittest
from pathlib import Path

from fake_api import load
from fake_gh import needs_yq

ROOT = Path(__file__).resolve().parents[1]

ISSUE_FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"

DISCUSSION_FORMS = ROOT / ".github" / "DISCUSSION_TEMPLATE"

VULNERABILITY_FORM = ROOT / ".github" / "VULNERABILITY_REPORT.yml"

CHOOSER = ISSUE_FORMS / "config.yml"

# The attributes each element type must hold, then those it may, as Syntax For GitHub's Form Schema
# lists them.
ATTRIBUTES = {
    "markdown": ({"value"}, set()),
    "textarea": ({"label"}, {"description", "placeholder", "value", "render"}),
    "input": ({"label"}, {"description", "placeholder", "value"}),
    "dropdown": ({"label", "options"}, {"description", "multiple", "default"}),
    "checkboxes": ({"label", "options"}, {"description"}),
    "upload": ({"label"}, {"description"}),
}

# The keys each checkboxes option must hold, then those it may, as the schema lists them.
OPTION_KEYS = ({"label"}, {"required"})

# The validations each element type takes. A markdown element takes none, and no id either.
VALIDATIONS = {
    "textarea": {"required", "min_length"},
    "input": {"required", "min_length"},
    "dropdown": {"required"},
    "checkboxes": {"required"},
    "upload": {"required", "accept"},
}

# What each kind of form may hold: the top-level keys it must hold, those it may, and the element
# types its body may use. Syntax For Issue Forms and Syntax For Discussion Category Forms list the
# keys and take the element types from the form schema. A vulnerability report form takes the issue
# form syntax, as Configuring Private Vulnerability Reporting says, but that page names only five
# element types for it, without upload.
ISSUE_SYNTAX = (
    {"name", "description", "body"},
    {"assignees", "labels", "projects", "title", "type"},
    set(ATTRIBUTES),
)

DISCUSSION_SYNTAX = ({"body"}, {"labels", "title"}, set(ATTRIBUTES))

VULNERABILITY_SYNTAX = (
    ISSUE_SYNTAX[0],
    ISSUE_SYNTAX[1],
    {"checkboxes", "dropdown", "input", "markdown", "textarea"},
)


def read(path):
    """A form or config.yml, parsed by yq as the workflow tests parse a workflow file. A file that
    is missing, that yq cannot read or that holds no mapping of keys fails the test, naming it."""
    if not path.is_file():
        raise AssertionError(f"{path} is missing: check it out with the tests")
    parsed = subprocess.run(
        ["yq", "--output-format=json", ".", str(path)], capture_output=True, text=True
    )
    if parsed.returncode != 0:
        raise AssertionError(f"yq cannot read {path}: {parsed.stderr.strip()}")
    # yq prints nothing for an empty file.
    value = json.loads(parsed.stdout) if parsed.stdout.strip() else None
    if not isinstance(value, dict):
        raise AssertionError(f"{path} holds no mapping of keys, as every form and config.yml does")
    return value


def misfiled(form, body):
    """What sets BODY, the text of an issue a workflow opens, apart from one a person opens with
    FORM, a file of ISSUE_TEMPLATE: a heading the form has no field for or has elsewhere, a
    required question or an answer that is missing, or an option a dropdown does not offer. Ticking
    a box is a promise a person makes, so no box counts as missing."""
    asked = {
        element["attributes"]["label"]: element
        for element in read(ISSUE_FORMS / form)["body"]
        if element["type"] not in ("markdown", "checkboxes")
    }
    shown = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    start, *parts = re.split(r"^### (.+)$", shown, flags=re.M)
    said = {field: answer.strip() for field, answer in zip(parts[::2], parts[1::2], strict=True)}
    found = [f"text above the first heading: {start.strip()}"] if start.strip() else []
    found += [f"{field}: not a field of the form" for field in said if field not in asked]
    if not found and list(said) != [field for field in asked if field in said]:
        found.append("the fields are out of order")
    for field, element in asked.items():
        if (element.get("validations") or {}).get("required") and field not in said:
            found.append(f"{field}: required, and missing")
        if field in said and not said[field]:
            found.append(f"{field}: no answer")
        options = element["attributes"].get("options")
        if options and field in said and said[field] not in options:
            found.append(f"{field}: {said[field]} is not an option")
    return found


def wrapped(body):
    """The lines of BODY, the text of an issue a workflow opens, that GitHub would show on a second
    line at the width of a desktop window: those of over 120 characters, counted as they show, so a
    link as its text and no mark of bold, code or a list. A table, a log and a folded part have a
    width of their own."""
    text = re.sub(r"^(`{3,}).*?^\1$|^<details>.*?^</details>$", "", body, flags=re.M | re.S)
    shown = [
        re.sub(r"^\s*(?:-|\d+\.) |\[(?=.*\]\()|\]\([^)]*\)|\*\*|`", "", line)
        for line in text.splitlines()
    ]
    return [line for line in shown if len(line) > 120 and not line.startswith("|")]


def form_files():
    """Each form's path and the syntax its kind takes: every issue form but config.yml, every
    discussion category form, and the vulnerability report form."""
    found = []
    for folder, syntax in ((ISSUE_FORMS, ISSUE_SYNTAX), (DISCUSSION_FORMS, DISCUSSION_SYNTAX)):
        paths = [path for path in sorted(folder.glob("*.yml")) if path != CHOOSER]
        if not paths:
            raise AssertionError(f"no forms in {folder}: check them out with the tests")
        found += [(path, syntax) for path in paths]
    return found + [(VULNERABILITY_FORM, VULNERABILITY_SYNTAX)]


def labels(form):
    """The labels a form sets, which it may give as a list or as one comma-delimited string."""
    value = form.get("labels") or []
    return [label.strip() for label in value.split(",")] if isinstance(value, str) else value


def forms():
    """Each form's path, the syntax its kind takes, and the form, parsed."""
    return [(path, syntax, read(path)) for path, syntax in form_files()]


def unpermitted(form, syntax):
    """Each key or element type a form holds that its kind's syntax does not permit, and each key it
    lacks that the syntax requires, worded as GitHub's validation errors word them."""
    required, optional, types = syntax
    found = [f"required top level key {key} is missing" for key in sorted(required - set(form))]
    found += [f"{key} is not a permitted key" for key in sorted(set(form) - required - optional)]
    for n, element in enumerate(form.get("body") or []):
        at, kind = f"body[{n}]", element.get("type")
        if kind not in types:
            found.append(f"{at}: {kind} is not a valid input type")
            continue
        must, may = ATTRIBUTES[kind]
        own = {"type", "attributes"} | ({"id", "validations"} if kind in VALIDATIONS else set())
        attributes = element.get("attributes") or {}
        validations = set(element.get("validations") or {}) - VALIDATIONS.get(kind, set())
        found += [f"{at}: {key} is not a permitted key" for key in sorted(set(element) - own)]
        found += [
            f"{at}: required attribute key {key} is missing"
            for key in sorted(must - set(attributes))
        ]
        found += [
            f"{at}: {key} is not a permitted attribute"
            for key in sorted(set(attributes) - must - may)
        ]
        found += [f"{at}: {key} is not a permitted validation" for key in sorted(validations)]
        if kind == "checkboxes":
            found += unpermitted_options(at, attributes.get("options") or [])
    return found


def unpermitted_options(at, options):
    """Each key an option of the checkboxes element AT holds that the schema does not list, and each
    it lacks that the schema requires."""
    must, may = OPTION_KEYS
    found = []
    for m, option in enumerate(options):
        keys = set(option) if isinstance(option, dict) else set()
        found += [
            f"{at}: options[{m}]: required key {key} is missing" for key in sorted(must - keys)
        ]
        found += [
            f"{at}: options[{m}]: {key} is not a permitted key" for key in sorted(keys - must - may)
        ]
    return found


def fields(form):
    """A form's fields: every element but markdown, which GitHub does not submit."""
    return [element for element in form.get("body") or [] if element.get("type") != "markdown"]


@needs_yq
class Forms(unittest.TestCase):
    def test_every_form_holds_only_the_keys_github_permits(self):
        for path, syntax, form in forms():
            with self.subTest(form=path.name):
                self.assertEqual(
                    unpermitted(form, syntax), [], "GitHub reports the form as invalid"
                )

    def test_no_two_fields_of_a_form_share_an_id(self):
        for path, _, form in forms():
            ids = [field["id"] for field in fields(form) if "id" in field]
            with self.subTest(form=path.name):
                self.assertEqual(
                    sorted({i for i in ids if ids.count(i) > 1}), [], "give each field its own id"
                )

    def test_every_field_id_holds_only_letters_digits_hyphens_and_underscores(self):
        for path, _, form in forms():
            ids = [field["id"] for field in fields(form) if "id" in field]
            with self.subTest(form=path.name):
                self.assertEqual(
                    [i for i in ids if not re.fullmatch(r"[A-Za-z0-9_-]+", str(i))],
                    [],
                    "GitHub reads no other character in an id",
                )

    def test_every_label_a_form_sets_is_in_labels(self):
        """GitHub leaves off a label the repository lacks, and the settings workflow creates only
        the labels in LABELS."""
        known = {name for name, _, _ in load().LABELS}
        for path, _, form in forms():
            with self.subTest(form=path.name):
                self.assertEqual(
                    [label for label in labels(form) if label not in known],
                    [],
                    "add the label to LABELS first, as Repository Labels sets",
                )


@needs_yq
class IssueChooser(unittest.TestCase):
    def test_config_holds_only_the_keys_github_reads(self):
        config = read(CHOOSER)
        self.assertLessEqual(set(config), {"blank_issues_enabled", "contact_links"})
        for link in config.get("contact_links") or []:
            with self.subTest(link=link.get("name")):
                self.assertLessEqual(set(link), {"name", "url", "about"})

    def test_the_chooser_offers_no_blank_issue(self):
        self.assertIs(
            read(CHOOSER).get("blank_issues_enabled"),
            False,
            "the chooser offers the forms in place of a blank issue",
        )


if __name__ == "__main__":
    unittest.main()
