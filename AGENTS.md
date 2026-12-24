<!-- markdownlint-disable MD041 -->

<div align="center">

# 🤖 Agent Instructions

<a name="top"></a>

**How an agent changes the files and workflows every repository on the account relies on.**

_What lands here reaches every repository, so it is checked here first._

</div>

---

## 🚀 Start Here

This is the account's public `.github` repository. The [README](README.md) says what it gives every
repository on the account, and links the standards behind it and the pages in `docs/`. Before you
change anything, know how far the change travels, as
[What A Release Holds](docs/distribution/Versioning-&-Rollout.md#-what-a-release-holds) sets out:

- **A community health file or form** in `.github/` reaches every repository without a copy of its
  own, private ones included, as soon as it merges into `Development`, the default branch.
- **A universal workflow, or a script in `.github/scripts/`,** reaches a repository once that
  repository's callers pin a release that holds it.
- **A setting, label or ruleset in `repository-settings.py`** reaches every repository at the
  owner's next run of the ⚙️ Settings workflow.

This repository's own callers, `.github/workflows/.github-<caller>.yml`, call the universal
workflows by local path, so the checks on a pull request here run each workflow as its branch
changes it.

---

## 📖 Read First

Read the page for each kind of change before you make it. Each page links the standard behind it.

| Before you change                                                                       | Read                                                                                                                                                                     |
| :-------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Anything, before your first commit or pull request                                      | The [contributing guide](.github/CONTRIBUTING.md) and the [pull request template](.github/pull_request_template.md)                                                      |
| A universal workflow in `.github/workflows/`, named without a leading dot, or its tests | [Changing A Universal Workflow](docs/distribution/Changing-A-Universal-Workflow.md), then the workflow's own page in [Documentation](docs/README.md)                     |
| A script in `.github/scripts/`, or its tests                                            | [Scripts](docs/references/Scripts.md), then the page of the workflow that runs it                                                                                        |
| A caller, `.github/workflows/.github-<caller>.yml`, or `.github-integration.yml`        | [Callers](docs/references/Callers.md)                                                                                                                                    |
| A file directly in `.github/`, such as `SECURITY.md` or `dependabot.yml`                | [Community Health Files](docs/references/Community-Health-Files.md)                                                                                                      |
| An issue form, a discussion form or `VULNERABILITY_REPORT.yml`                          | [Issue & Discussion Forms](docs/references/Issue-&-Discussion-Forms.md)                                                                                                  |
| The settings script, `repository-settings.py`, or `.github-settings.yml`                | [Repository Settings Workflow](docs/operations/Repository-Settings-Workflow.md)                                                                                          |
| A label, in `LABELS` or set by a form, workflow or script                               | [Labels](docs/references/Labels.md)                                                                                                                                      |
| A page in `docs/`, or the README                                                        | [Documentation](docs/README.md), [Updating The Docs](docs/distribution/Changing-A-Universal-Workflow.md#-updating-the-docs) and [Document Styling & Formatting][styling] |
| This file                                                                               | [Agent Instruction Files][agent-files]                                                                                                                                   |
| A release: a promotion, a version tag or a rollback                                     | [Versioning & Rollout](docs/distribution/Versioning-&-Rollout.md)                                                                                                        |

[styling]: https://github.com/tannergolden/standards/blob/HEAD/docs/technical/Document-Styling-&-Formatting.md
[agent-files]: https://github.com/tannergolden/standards/blob/HEAD/docs/introduction/Artificial-Intelligence.md#-agent-instruction-files

---

## ✅ Checks

The scripts need only Python's standard library, `git` and mikefarah's `yq`, the Go one GitHub's
runners carry. The tests need `jq` too, since the fake `gh` runs each `--jq` filter with it. They
also need the Bash, `find` and `wc` the README names under [Checks](README.md#-checks), which macOS
does not carry. `actionlint` needs `shellcheck` to check each `run:` script, and skips that silently
without it. Install each linter at the version a workflow file pins, as
[Running The Checks Locally](docs/distribution/Changing-A-Universal-Workflow.md#-running-the-checks-locally)
lists. Run every command from the root, before every push.

Run the tests of what you changed first, such as these for `content-checks.yml`:

```bash
python3 -m unittest discover --start-directory tests --pattern 'test_content_checks*.py'
```

Then run each command the README lists under [Checks](README.md#-checks), as the `test` and `lint`
jobs of [Integration](.github/workflows/.github-integration.yml) do. Then lint the workflows as
Workflow lint does:

```bash
actionlint -ignore 'unknown permission scope "vulnerability-alerts"' \
  -ignore 'property "workflow_(repository|sha)" is not defined in object type \{check_run_id:' \
  -ignore 'unexpected key "cache-mode" for "(workflow|job)" section' \
  -ignore 'specifying action "\$/[^"]+" in invalid format because ref is missing' \
  -ignore 'reusable workflow call "\$/[^"]+" at "uses" is not following the format'
zizmor --offline --persona regular --min-severity low .
```

Then lint the Markdown as Prose lint does. These read the files Git tracks, so add a page you create
to Git first:

```bash
dir="$(mktemp -d)"
printf '{\n  "MD007": false,\n  "MD013": false,\n  "MD033": false,\n  "MD041": false\n}\n' > "$dir/.markdownlint.jsonc"
git ls-files -z -- '*.md' | xargs -0 markdownlint-cli2 --config "$dir/.markdownlint.jsonc"
git ls-files -z -- '*.md' | xargs -0 prettier --check --single-quote --
git ls-files -z -- '*.md' | xargs -0 typos --force-exclude --
git ls-files -z -- '*.md' | xargs -0 lychee --no-progress --root-dir "$PWD" --include-fragments --offline --
```

A change is done when:

- **Every command exits 0, with mikefarah's `yq` on your `PATH`.** Without it, each test that
  parses a workflow file skips, and the run passes without checking them.
- **The interface check prints `No reusable workflow changed in a way that could break a caller.`**
  A run that finds only changed defaults passes with a list of them for you to judge. Any other
  change it lists passes only once the pull request marks it. For both, follow
  [Checking The Interface](docs/distribution/Changing-A-Universal-Workflow.md#-checking-the-interface)
  and [Ask First](#-ask-first).
- **Prose lint's scan for forbidden characters and banned phrases passes on the pull request.** No
  tool runs it locally, so report it as not run until the pull request's run summary shows it.

---

## 📌 Always

- **Change a file's page in the same commit as the file**, as [Read First](#-read-first) maps them,
  with a row in its Troubleshooting table for each failure or warning you add or reword.
- **Run `python3 tests/doc_blocks.py` after any change to `.github/workflows/`**, and commit the
  pages it writes in the same commit. Never edit between its markers by hand.
- **Write each permission on a line of its own, as `scope: level # why`**, in a universal workflow's
  job and on each calling job here that grants it. `doc_blocks.py` reads the reason from that
  comment, and fails on a block laid out another way, such as on one line.
- **Keep each script in `.github/scripts/` to Python's standard library**: no workflow installs a
  package for one.
- **Answer GitHub's API from a fake in every test**, as [`tests/fake_gh.py`](tests/fake_gh.py) and
  [`tests/fake_api.py`](tests/fake_api.py) do, so the tests need no network and no token.
- **Link one community health file from another by its full address**, under
  `https://github.com/tannergolden/.github/blob/HEAD/`: GitHub shows each file in other
  repositories, where a relative link breaks.

---

## ✋ Ask First

Beyond the approvals [Keeping Agents Safe][safe] requires, ask the owner before:

- **A change `workflow-interface.py` lists or warns on**, such as a renamed job or input, a new
  required input, a changed default or a raised permission. Say which callers it could break, and
  let the owner choose whether the pull request marks it breaking or says why no caller breaks.
- **A change to a value `repository-settings.py` applies**, such as a label in `LABELS` or a job in
  `CHECK_JOBS`: the owner's next run applies it to every repository. The standard that sets the
  value changes first.
- **Renaming or moving a community health file, a form or a universal workflow**: the files link
  each other by full address, and every caller names its workflow by path.
- **Adding an action, a downloaded tool or a container image to a universal workflow**: every
  repository that calls the workflow then runs it.
- **Changing a `##` heading or the Validation list in the pull request template**: Daily Upkeep
  lays out each bot's pull request by those headings, and Pull Request Checks fails a Validation
  section laid out another way. Both act at each repository's pin, so
  [Community Health Files](docs/references/Community-Health-Files.md) gives the order to
  change them in.

[safe]: https://github.com/tannergolden/standards/blob/HEAD/docs/introduction/Artificial-Intelligence.md#-keeping-agents-safe

---

## 🚫 Never

- **Run `repository-settings.py`, `discussion-posts.py` or `release-version.py` against GitHub**,
  or start the ⚙️ Settings workflow. The settings script needs the owner's token, which can change
  every repository's settings, and the other two have no mode that only reports. Try a change to
  any of them through its tests.
- **Name a private repository of the account** in a file, branch, commit, issue or pull request
  here, since everything here is public. Name one by the label a settings run gives it, such as
  `private repository 2`.
- **Add a `LICENSE` or `COPYING` file**: this repository grants no license, and License check runs
  here with `expected-license: none`.

---

## 🔧 Overrides

This repository departs from the [account's standards][standards] in these ways:

- **Code Style & Naming: a script in `.github/scripts/` joins words with hyphens**, not
  with `_`. Each workflow runs it by path, and no program imports it by name.
- **Continuous Integration & Delivery: no workflow lockfile.** Every action is pinned to a full
  commit instead, until a trial shows that a lockfile works here.
- **Environment & Technologies: no dev container**, since the scripts need only the few tools
  [Running The Checks Locally](docs/distribution/Changing-A-Universal-Workflow.md#-running-the-checks-locally)
  names.
- **Environment & Technologies: no file pins a Python version**, since the workflows run the scripts
  on the runner's own Python.
- **Code Style & Naming, until after `v1.0.0`: ruff takes its settings from the commands**, not
  from a committed file.
- **Testing Strategy, until after `v1.0.0`: the tests run in a fixed order.**

[standards]: https://github.com/tannergolden/standards

---

<div align="center">

**Its page before the change, every check before the push, a person before the release.**

[↑ Back to Top](#top)

</div>
