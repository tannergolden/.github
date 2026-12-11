<!-- markdownlint-disable MD041 -->

<div align="center">

# 🤖 Agent Instructions

<a name="top"></a>

**How AI agents change the defaults and shared workflows this repository serves.**

_Read first, check every change, and ask before anything goes live._

</div>

---

## 🚀 Start Here

This is the account's `.github` repository. GitHub serves each health file and form in `.github/`
to every repository on this account that lacks its own, private ones included, from the moment it
reaches the default branch, so one merge changes them all. Its reusable workflows in
`.github/workflows/` run in every repository that calls them, once that repository pins a release
with the change.

Two places hold what this page does not repeat:

- **The rules are in the [standards][standards].** They say what every repository must do and why;
  this repository carries some of them out for every repository at once, through its defaults and
  shared workflows.
- **How this repository works is in [`docs/`](docs/README.md)**: the health files and forms, each
  shared workflow, the callers and its releases.

The [README](README.md) holds the rules every default follows. The account's universal rules for
agents are in its Constitution, not repeated here.

---

## 📖 Read First

| Before you                              | Read                                                                                                                 |
| :-------------------------------------- | :------------------------------------------------------------------------------------------------------------------- |
| change any default                      | [Using It][using] in the README, then [Community Health Files](docs/distribution/Community-Health-Files.md)          |
| change a form or the template           | [Forms & Templates](docs/distribution/Forms-&-Templates.md), and GitHub's syntax pages under [GitHub's Pages][pages] |
| add or change a shared workflow         | [Universal Workflows][universal], then [Maintaining This Repository](docs/operations/Maintaining-This-Repository.md) |
| change a caller or the blueprint        | [Caller Layout](docs/distribution/Caller-Layout.md)                                                                  |
| tag, release or deprecate anything here | [Versioning & Rollout](docs/distribution/Versioning-&-Rollout.md)                                                    |
| add, move or remove a file              | [What's Here][here] in the README                                                                                    |
| restyle a document                      | [Document Styling & Formatting][styling]                                                                             |
| add or change a label                   | [Repository Labels][labels]                                                                                          |
| branch or commit                        | [Branching Strategy & Workflow][branching] and [Conventional Commits][commits]                                       |

---

## ✅ Checks

Run these from the root before every push. `uvx` comes with uv, and `pipx run` works the same way.

```bash
# Every change
npx --yes prettier --check --single-quote '**/*.md' '.github/*.yml' '.github/ISSUE_TEMPLATE/*.yml' '.github/DISCUSSION_TEMPLATE/*.yml' '.github/workflows/*.yml'
grep -rn --exclude-dir=.git "$(printf '\342\200\224')" . # lists any em dash; expect no output

# Each changed form: an issue form or VULNERABILITY_REPORT.yml, the chooser, a discussion form
uvx check-jsonschema --builtin-schema vendor.github-issue-forms <form.yml>
uvx check-jsonschema --builtin-schema vendor.github-issue-config .github/ISSUE_TEMPLATE/config.yml
uvx check-jsonschema --builtin-schema vendor.github-discussion <form.yml>

# Each changed workflow, as Workflow Lint runs them; baseline-checks.yml pins the versions
actionlint
uvx zizmor --offline .

# A change to .github/scripts/, tests/ or a workflow, as the test check runs them
python3 -m unittest discover --start-directory tests

# Every change to the Python, as the lint check runs them
uvx ruff@0.16.9 check --select E,F,B --line-length 100 .github/scripts tests
uvx ruff@0.16.9 format --check --line-length 100 .github/scripts tests
```

A change is done when these pass on its branch, this repository's own callers pass on its push, and
you have told the owner which changed forms to open on GitHub, since GitHub reports a form's
mistakes only there, when the file is edited or viewed.

---

## 📌 Always

- Start each change on its own branch from the default branch, named `<type>/<topic>`, with one
  commit per task.
- Never open a duplicate pull request, as [Opening A Pull Request][opening] says. Search the open and
  merged ones for the change first, push to the one that holds it, and fix a merged one's labels or
  body on it.
- Follow every rule under [Changing A Default][change] in the README.
- Update the table under [What's Here][here] in the same change that adds, moves or removes a file.
- Change the page in `docs/` that describes a workflow, form or caller in the same commit as it.
- Write the owner's handle as `[@tannergolden](https://github.com/tannergolden)`, never bare.
- If a form or workflow needs a label, list it for the owner: it must exist here and in each
  repository using the forms or workflow.

### Every Shared Workflow

A new or changed reusable workflow meets [Universal Workflows][universal], which holds the full
text. In short, it:

1. Knows nothing of the caller's code, and never builds, installs or runs it.
2. Needs no setup in the caller: it runs with no inputs, and every input has the standards' default,
   except one only the repository can answer, such as License Check's `expected-license`.
3. Uses no secrets, only the caller's `GITHUB_TOKEN`.
4. Opens with `permissions: {}`, and grants each job only what it needs, with a comment saying why.
5. Pins every action by full commit SHA with its version in a comment, and checks every download
   against its SHA-256.
6. Passes event and input values to a script only through `env:`, never as `${{ }}` inside `run:`.
7. Supports SHA-256 repositories only.

It also copes with a read-only token, as Dependabot's and a fork's runs hold, and with pull requests
or issues turned off, by saying so in a notice or warning rather than failing. It passes actionlint
and zizmor. It joins the group of shared jobs that runs on exactly its events, such as Baseline
Checks, or starts a group of its own if none does, never one whose events it would skip and never
behind an `if:` that skips it. Each caller of those events, `.github-<caller>.yml` here and the
same caller in the blueprint, calls the group. Only a caller's name starts with an emoji; a shared
workflow's name is plain.

---

## ✋ Ask First

- Opening a pull request into the default branch, or merging into it: a merge reaches every
  repository at once.
- Pushing a version tag or publishing a release: other repositories pin this repository's releases.
- Creating, renaming or deleting a label, here or in any other repository.
- Changing a setting here, such as visibility, Discussions and their categories, private
  vulnerability reporting, Actions permissions, rulesets, pull requests or topics: the defaults
  rely on some of them.
- Running the [Repository Settings Workflow][settings-workflow], or changing its token or
  environment: a run changes every repository on the account.
- Adding a file GitHub does not serve as a default, or anything outside `.github/`, `docs/` and
  `tests/` besides this page and the README.

---

## 🚫 Never

- Name, link or describe a private repository, in a file, branch, commit or message: this
  repository is public.
- Add a license, or a rights notice anywhere but the README.
- Name a file in `docs/` like a health file or template, such as `SECURITY.md`: GitHub reads those
  from `docs/` too.
- Write an em dash (U+2014); use a comma, colon, parentheses or a spaced hyphen instead.
- Give any workflow but `.github-settings.yml` a manual trigger (`workflow_dispatch`) or a secret:
  every other workflow runs on an event or a schedule, with `GITHUB_TOKEN` alone.

---

## 🔧 Overrides

- GIT-012: until `Development` exists here, pull requests go into the default branch.

[using]: README.md#-using-it
[pages]: README.md#-githubs-pages
[here]: README.md#-whats-here
[change]: README.md#changing-a-default
[settings-workflow]: docs/operations/Repository-Settings-Workflow.md
[standards]: https://github.com/tannergolden/standards/blob/HEAD/docs/README.md
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[styling]: https://github.com/tannergolden/standards/blob/HEAD/docs/technical/Document-Styling-&-Formatting.md
[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[branching]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md
[commits]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md
[opening]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-opening-a-pull-request

---

<div align="center">

**A merge here reaches every repository at once.**

[↑ Back to Top](#top)

</div>
