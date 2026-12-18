"""Issue and discussion forms: every issue form, config.yml, every discussion category form and the
vulnerability report form hold only the keys and element types GitHub's syntax permits for their
kind, set only labels LABELS holds, and match their tables on Issue & Discussion Forms. GitHub
reports a form with a key it does not permit as invalid and leaves off a label the repository lacks,
so either fails here first."""

import json
import re
import subprocess
import unittest
from pathlib import Path

from fake_api import load, needs_yq

ROOT = Path(__file__).resolve().parents[1]
ISSUE_FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"
DISCUSSION_FORMS = ROOT / ".github" / "DISCUSSION_TEMPLATE"
VULNERABILITY_FORM = ROOT / ".github" / "VULNERABILITY_REPORT.yml"
CHOOSER = ISSUE_FORMS / "config.yml"
PAGE = ROOT / "docs" / "references" / "Issue-&-Discussion-Forms.md"
# A default file links another by its full address, since a relative link breaks in each repository
# GitHub serves it to.
FULL_ADDRESS = "https://github.com/tannergolden/.github/blob/HEAD/"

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
# The words the page's tables use for a field's kind, and for the boxes of a checkboxes field that
# must be ticked, by their places. A form that needs other words needs them here and on the page.
KINDS = {
    "textarea": "Long text",
    "input": "One line",
    "dropdown": "Dropdown",
    "checkboxes": "Checkboxes",
    "upload": "File upload",
}
TICKED = {(): "No", (1,): "First box", (1, 2): "First two boxes"}
FIELDS = ["Field", "Id", "Kind", "Required"]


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


def labels(form):
    """The labels a form sets, which it may give as a list or as one comma-delimited string."""
    value = form.get("labels") or []
    return [label.strip() for label in value.split(",")] if isinstance(value, str) else value


def row(field):
    """A field as its row in the page's table: its label, id, kind and Required cell."""
    attributes = field.get("attributes") or {}
    kind = KINDS.get(field.get("type"), field.get("type"))
    if attributes.get("multiple"):
        kind += ", several choices"
    if attributes.get("render"):
        kind += ", shown as code"
    if field.get("type") == "checkboxes":
        options = attributes.get("options") or []
        ticked = tuple(n for n, option in enumerate(options, 1) if option.get("required"))
        required = TICKED.get(ticked, f"boxes {list(ticked)}")
    else:
        required = "Yes" if (field.get("validations") or {}).get("required") else "No"
    return [attributes.get("label"), field.get("id", ""), kind, required]


def tables(header):
    """Each table on the page whose first row is HEADER, as the heading above it and its rows of
    cells, with a code span that fills a cell unwrapped."""
    found, heading, rows = [], None, None
    for line in PAGE.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
        if not line.startswith("|"):
            rows = None
        elif cells == header:
            rows = []
            found.append((heading, rows))
        elif rows is not None and not re.fullmatch(r":?-+:?", cells[0]):
            rows.append([re.sub(r"^`([^`]*)`$", r"\1", cell) for cell in cells])
    return found


def slug(text):
    """TEXT as a slug, as GitHub makes one of a discussion category's name: lowercase, with each run
    of other characters, an emoji included, as one hyphen."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def names(heading, path):
    """Whether a heading names the form at PATH: read as a slug, it starts with the file's name, as
    Bug Report names Bug-Report.yml, Q&A names q-a.yml and Vulnerability Report Form names
    VULNERABILITY_REPORT.yml."""
    return re.match(rf"{re.escape(slug(path.stem))}(?:-|$)", slug(heading or "")) is not None


def target(cell):
    """The file a cell's link points to, from the repository's root."""
    link = re.search(r"\]\(([^)]+)\)", cell)[1]
    return (PAGE.parent / link).resolve().relative_to(ROOT).as_posix()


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

    def test_each_form_s_fields_match_its_table_on_the_page(self):
        found = tables(FIELDS)
        for path, _, form in forms():
            matched = [rows for heading, rows in found if names(heading, path)]
            with self.subTest(form=path.name):
                self.assertEqual(len(matched), 1, "give the form one table, under its own heading")
                self.assertEqual(
                    matched[0],
                    [row(field) for field in fields(form)],
                    "give each field a row, in the form's order, with its label, id, kind and "
                    "Required as the form has them",
                )

    def test_each_table_of_fields_on_the_page_names_a_form(self):
        paths = [path for path, _ in form_files()]
        for heading, _ in tables(FIELDS):
            with self.subTest(heading=heading):
                self.assertTrue(
                    any(names(heading, path) for path in paths),
                    "drop the table of a form that is gone, or head it with the form's file name",
                )

    def test_the_issue_forms_table_gives_each_form_s_name_and_labels(self):
        found = tables(["Form", "File", "Labels it sets", "Title prefix, type, assignees"])
        self.assertEqual(len(found), 1, "the page lists the issue forms in one table")
        listed = [
            [name, re.search(r"`([^`]+)`", file)[1], *rest] for name, file, *rest in found[0][1]
        ]
        expected = [
            [
                form.get("name"),
                path.name,
                ", ".join(f"`{label}`" for label in labels(form)),
                # The page has words only for a form that sets none of these.
                ", ".join(f"`{key}`" for key in ("title", "type", "assignees") if key in form)
                or "None",
            ]
            for path, _, form in forms()
            if path.parent == ISSUE_FORMS
        ]
        self.assertCountEqual(listed, expected)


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
            "the page says the chooser offers the forms and its links in place of a blank issue",
        )

    def test_the_chooser_links_what_the_page_lists(self):
        config = read(CHOOSER)
        found = tables(["Link", "Goes to", "Says"])
        self.assertEqual(len(found), 1, "the page lists the chooser's links in one table")
        self.assertEqual(
            [[link.get("name"), link.get("url")] for link in config.get("contact_links") or []],
            [[name, FULL_ADDRESS + target(goes_to)] for name, goes_to, _ in found[0][1]],
            "link each file the page names, in its order, by its full address",
        )


if __name__ == "__main__":
    unittest.main()
