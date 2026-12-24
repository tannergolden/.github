<!--
title: '🛠️ CHANGING A UNIVERSAL WORKFLOW'
description: 'How to change a universal workflow in this repository: where it and its tests live, running the checks as CI runs them, adding a job, input, output or permission, the breaking-change check, the generated doc blocks and the pull request. Read it before you change a universal workflow.'
type: guide
keywords: [universal workflows, reusable workflows, workflow_call, breaking changes, doc blocks, unittest, ruff, actionlint]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🛠️ CHANGING A UNIVERSAL WORKFLOW

<a name="top"></a>

**How a change to a universal workflow is made, checked and documented here.**

_The workflow, its tests and its page change in one pull request._

</div>

---

## 💡 What This Covers

This page is for anyone who changes a universal workflow in this repository: the owner, an AI agent,
or a contributor. It takes the change step by step, from finding the files to the pull request that
carries it. An AI agent asks the owner for each step that merges, changes a ruleset or runs the
settings workflow.

The standard sets the rules a universal workflow follows: [The Universal Rules][rules],
[Coping With Every Repository][coping], [What A Repository May Change][may-change] and
[Changing A Universal Workflow][changing]. This page says how to carry them out here. These pages
own the rest:

- [Versioning & Rollout](Versioning-&-Rollout.md) sets out the breaking-change check in full, and
  how a change reaches other repositories through a release.
- [Pull Request Checks](Pull-Request-Checks.md) sets out the rules a pull request's commits, title,
  description and branch must pass.

---

## 🗂️ Where It Lives

| What                         | Where                                                                                                                                                                                      |
| :--------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| The universal workflows      | `.github/workflows/<name>.yml`: each file whose name does not start with a dot and that has a `workflow_call` trigger                                                                      |
| The scripts some of them run | `.github/scripts/`                                                                                                                                                                         |
| This repository's callers    | `.github/workflows/.github-<caller>.yml`, which call the universal workflows by local path, as [Callers](../references/Callers.md) shows                                                   |
| The tests                    | `tests/`: one or more `test_*.py` files for each workflow, `test_workflows.py` for rules across every workflow file, `test_docs.py` for the pages, and `test_fake_gh.py` for the fake `gh` |
| The pages                    | `docs/distribution/` or `docs/operations/`, one for each universal workflow, named after its `name:`                                                                                       |
| The required shared checks   | `CHECK_JOBS` in [`repository-settings.py`](../../.github/scripts/repository-settings.py): the jobs of each universal workflow that a ruleset requires                                      |

A workflow's tests run its steps as the workflow runs them, with the fake `gh` in
[`tests/fake_gh.py`](../../tests/fake_gh.py), so they need no network and no token. A test's route
answers a call with the JSON the API sends, and for a call with `--jq` the fake runs the filter on
it with `jq` and prints what `gh` would. Find the tests that read a workflow by its file name's
stem:

```bash
grep -l 'content-checks' tests/*.py
```

---

## 🧪 Running The Checks Locally

Every pull request here runs [🔀 Pull Request](../../.github/workflows/.github-pull-request.yml) and
[Integration](../../.github/workflows/.github-integration.yml). Integration's `test` and `lint` jobs
are this repository's own checks, and the caller's `baseline-checks` and `content-checks` jobs call
[Baseline Checks](Baseline-Checks.md) and [Content Checks](Content-Checks.md) from your branch. Run
the same commands before you push, from the repository's root.

1. **Install the tools** at the versions the workflow files pin, and check each download's SHA-256
   as the step that installs it does:

   | Tool              | Checks                                                                      | Pinned in                                                                         |
   | :---------------- | :-------------------------------------------------------------------------- | :-------------------------------------------------------------------------------- |
   | yq                | Nothing: it parses the workflow files                                       | Not pinned: the tests and `tests/doc_blocks.py` use the yq GitHub's runners carry |
   | jq                | Nothing: the fake `gh` in the tests runs each `--jq` filter with it         | Not pinned: the tests use the jq GitHub's runners carry                           |
   | Bash              | Nothing: the tests run each step's script with it                           | Not pinned: 5.1 or later, as GitHub's runners carry and macOS does not            |
   | GNU find and wc   | Nothing: steps the tests run call them                                      | Not pinned: the tests use the ones GitHub's runners carry                         |
   | ruff              | The Python in `.github/scripts/` and `tests/`                               | `RUFF_REQUIREMENT`, in the `lint` job of `.github-integration.yml`                |
   | actionlint        | Workflow syntax and expressions                                             | `ACTIONLINT_VERSION`, in the Workflow lint job of `baseline-checks.yml`           |
   | shellcheck        | Each `run:` script: actionlint runs it, and says nothing when it is missing | Not pinned: Workflow lint uses the shellcheck GitHub's runners carry              |
   | zizmor            | Workflow security flaws                                                     | `ZIZMOR_REQUIREMENT`, in the Workflow lint job of `baseline-checks.yml`           |
   | markdownlint-cli2 | Markdown structure                                                          | `IMAGE`, in the Run markdownlint step of `content-checks.yml`                     |
   | Prettier          | Markdown formatting                                                         | `PRETTIER_VERSION`, in the Run Prettier step of `content-checks.yml`              |
   | typos             | Spelling                                                                    | `TYPOS_REQUIREMENT`, in the Check spelling step of `content-checks.yml`           |
   | lychee            | Links and anchors                                                           | `LYCHEE_VERSION`, in the Check links step of `content-checks.yml`                 |

   The [README](../../README.md#-checks) says how to get Bash, `find` and `wc` on macOS. The
   runners' yq is mikefarah's, the Go one, so install that. The `yq` that pip installs is kislyuk's,
   a different tool that hands the YAML to jq as JSON. Away from CI, a test that parses workflow
   files skips when yq is missing, so a run without it passes without checking them.

2. **Run the tests** for the workflow you change first, then all of them as the `test` job does:

   ```bash
   python3 -m unittest discover --start-directory tests --pattern 'test_content_checks*.py'
   python3 -m unittest discover --start-directory tests --verbose
   ```

3. **Lint the Python** as the `lint` job does, without its `--output-format github`:

   ```bash
   ruff check --select E,F,B --line-length 100 .github/scripts tests
   ruff format --check --line-length 100 .github/scripts tests
   ```

4. **Run the breaking-change check** against the commit where your branch left the one it merges
   into, such as `Development`. So a change merged there since does not count as yours.
   [Checking The Interface](#-checking-the-interface) says what it reports:

   ```bash
   BASE="$(git merge-base origin/Development HEAD)" python3 -I .github/scripts/workflow-interface.py
   ```

5. **Lint the workflows** as Workflow lint does on a pull request here, offline and with the
   defaults of its zizmor inputs. zizmor also reads this repository's
   [`.github/zizmor.yml`](../../.github/zizmor.yml):

   ```bash
   actionlint -ignore 'unknown permission scope "vulnerability-alerts"' \
     -ignore 'property "workflow_(repository|sha)" is not defined in object type \{check_run_id:' \
     -ignore 'unexpected key "cache-mode" for "(workflow|job)" section' \
     -ignore 'specifying action "\$/[^"]+" in invalid format because ref is missing' \
     -ignore 'reusable workflow call "\$/[^"]+" at "uses" is not following the format'
   zizmor --offline --persona regular --min-severity low .
   ```

6. **Lint the Markdown** as Prose lint does. This repository holds no markdownlint configuration, so
   write the job's default one first. The commands read the files Git tracks, so add a page you
   create to Git before you run them. lychee runs with `--offline`, since Prose lint fetches no
   link to another site unless a caller passes `check-external-links: true`:

   ```bash
   dir="$(mktemp -d)"
   printf '{\n  "MD007": false,\n  "MD013": false,\n  "MD033": false,\n  "MD041": false\n}\n' > "$dir/.markdownlint.jsonc"
   git ls-files -z -- '*.md' | xargs -0 markdownlint-cli2 --config "$dir/.markdownlint.jsonc"
   git ls-files -z -- '*.md' | xargs -0 prettier --check --single-quote --
   git ls-files -z -- '*.md' | xargs -0 typos --force-exclude --
   git ls-files -z -- '*.md' | xargs -0 lychee --no-progress --root-dir "$PWD" --include-fragments --offline --
   ```

Prose lint's last check, for forbidden characters and banned phrases, is the job's own scan, with no
tool to run here. Read its result in the pull request's run summary.

---

## 🔧 Making The Change

Keep each change within [The Universal Rules][rules], and handle what differs between repositories
as [Coping With Every Repository][coping] sets out.

### Adding A Job

1. **Choose the group** whose events the job runs on, as [Grouping Shared Jobs By Event][grouping]
   sets out. `test_workflows.py` fails a job that skips on an event its callers start on, with
   `move it to a group that runs on the same events`.
2. **Write the job** with a `name:`, which names its check, a `timeout-minutes` and its own
   `permissions:`. Write each permission on a line of its own with the reason beside it, as
   `scope: level # why`. `tests/doc_blocks.py` reads the reasons from those lines, and fails on a
   block laid out another way, such as on one line.
3. **Pin every action and tool** it uses, as [The Universal Rules][rules] require and the other
   jobs in the file show.
4. **Add its ID to `CHECK_JOBS`** in `repository-settings.py` when it judges a change, so the
   rulesets require its check. Leave out a job that only labels. `test_workflows.py` fails when a
   job `CHECK_JOBS` names is missing from its workflow, unless its `RENAMED_JOBS` lists the ID: a
   renamed job's old ID stays in `CHECK_JOBS` while a repository still pins a release that has it.
   The rulesets require the check only after a settings run, whose timing step 5 of
   [Opening The Pull Request](#-opening-the-pull-request) sets.
5. **Write its tests** in the workflow's test file, covering each case it passes, warns on and fails
   on.

A job that asks for a permission, or a level, that no other job in its workflow asks for makes the
calling job grant more, which breaks each caller that does not. So does a wider `permissions:` block
at the top of the file, even where each job sets its own.

### Adding Or Changing An Input, Output Or Permission

1. **Give an input** a `description`, a `type` and, unless every caller must pass it, a `default`.
   The page's inputs table shows each of them, so write the description for a reader of that
   table. Pass the input to a `run:` step through `env:`. `test_workflows.py` fails a step whose
   script reads a name its `env:` does not set, or whose `env:` sets a name nothing reads.
2. **Give an output** a `description`, which the page's outputs list shows.
3. **Raise a permission** in the job's `permissions:`, then on each calling job in this repository's
   callers that calls the workflow, with the same reason beside it.
   [Callers](../references/Callers.md) shows which callers call it. A calling job grants what its
   workflow's jobs ask for, and the workflow can only lower it. `test_workflows.py` fails a calling
   job here that grants less, since GitHub would fail the run at its start.
4. **Run the breaking-change check** to see whether the change could break a caller.

### Renaming A Required Job

A job's `name:` names its check, so a changed `name:` on a job that `CHECK_JOBS` names renames a
check the rulesets require: here at once, and in each other repository once its pin moves. A changed
ID alone keeps the check's name, and [Checking The Interface](#-checking-the-interface) covers it.

1. **Mark the pull request breaking.** The breaking-change check flags the old name as removed or
   renamed. A repository whose rulesets require it waits on it once its pin moves, as
   [The Checks The Calls Report](Calling-The-Workflows.md#-the-checks-the-calls-report) sets out.
2. **Swap the name in the Integration ruleset right before you merge.** This repository's callers
   call the workflow by local path, so a pull request reports the name its merge with its base
   holds, and this one waits on the old name. Under **Require status checks to pass**, replace the
   old name with the changed one: adding the changed name alone leaves the pull request waiting.
   Never bypass the ruleset to land it, as [Setting & Changing The Rulesets][setting-rulesets] sets.
   Each other open pull request into the default branch then waits on the changed name until a push
   runs its checks again.
3. **Carry the rename into Experimental right after.** The Integration ruleset guards Experimental
   too, and no promotion reaches it, so each pull request into it reports only the old name and
   waits on the changed one. Merge into it a topic branch cut from it that holds the job's
   changed `name:`, with anything its own checks need beside it. Mark that pull request breaking,
   as in step 1: Experimental's breaking-change check flags the old name too. Its merge holds the
   rename, so it reports the changed name and can pass, as can each one after it.
4. **Swap it in the Preview and Release rulesets**, each right before the promotion that carries
   the rename into that branch merges. A promotion reports only the changed name, and a pull request
   into a branch without the rename, such as a hotfix into Release, only the old one.
5. **Run the [settings workflow](../operations/Repository-Settings-Workflow.md)** only once the
   rename is on Release. It requires the default branch's names in every ruleset, so an earlier run
   requires the changed name in Preview and Release before they report it. An apply covers every
   repository unless it names some, so name only those whose Release holds the rename.

### Raising A Pinned Tool

Dependabot moves the actions the workflows pin, but not the tools their steps download, nor the
Node.js major that Content Checks sets up. Check those by hand once a month, as
[Version Updates][version-updates] in Dependency Management sets for the pins no Dependabot entry
moves. Raise a tool that is behind in a `build` pull request of its own:

1. **Wait out the cooldown.** Take a release only once it is seven days old, the cooldown
   [`dependabot.yml`](../../.github/dependabot.yml) sets for the actions. Read its notes for a
   change in what the tool reports or in the settings it reads. Where it reports more than before,
   title the pull request `feat(<scope>)` in place of `build`, as
   [Choosing The Version](Versioning-&-Rollout.md#-choosing-the-version) sets. A check that finds
   more is a MINOR, so its candidate soaks.
2. **Take its checksum from the publisher**, so the pin matches what the publisher released rather
   than what reached you:

   | Tool                 | Published on    | Checksum to pin                                                                             |
   | :------------------- | :-------------- | :------------------------------------------------------------------------------------------ |
   | Gitleaks, actionlint | GitHub releases | The archive's line in the checksums file on the release                                     |
   | lychee               | GitHub releases | The `.sha256` file beside the archive on the release                                        |
   | zizmor, typos, ruff  | PyPI            | The SHA-256 PyPI lists for the `manylinux` `x86_64` wheel, which pip installs on the runner |
   | Prettier             | npm             | The tarball's SHA-256, once the tarball matches the SHA-512 npm lists as `dist.integrity`   |
   | markdownlint-cli2    | Docker Hub      | The digest of the tag's multi-platform image, not of one platform's                         |

3. **Change the version and its checksum together**, where step 1 of
   [Running The Checks Locally](#-running-the-checks-locally) says the tool is pinned. Gitleaks,
   which the local checks leave out, is pinned in the Install Gitleaks step of
   `baseline-checks.yml`.
4. **Update the tests that capture the tool's output.** They name the release whose output they
   hold, so `grep -rnF '<old version>' tests/` finds them. Run the raised release as its step runs
   it, and make each test hold what it prints and its version.
5. **Run every check** as [Running The Checks Locally](#-running-the-checks-locally) sets out, with
   the raised release installed. A test that still fails points to a step that must change with
   the tool.

The Set up Node.js step of `content-checks.yml` names only a major, in `node-version`. Each run
takes a release of that line, so a patch release needs no change. Move it to the next long-term
support line before the one it names leaves support.

---

## ✅ Checking The Interface

The `lint` job runs [`workflow-interface.py`](../../.github/scripts/workflow-interface.py) on every
pull request here. It compares each universal workflow's inputs, outputs, secrets, the permissions
its calling job must grant, its job names, and the IDs of the jobs `CHECK_JOBS` names, on the base
and on the head. It fails when a change could break a caller and the pull request does not say so.
A changed default only warns. A workflow the check cannot read fails it too, with an error that
names the file and the mistake.
[The Breaking-Change Check](Versioning-&-Rollout.md#-the-breaking-change-check) lists each change it
fails on, and why.

A required job's ID is part of the interface, though no caller writes it: the settings workflow
finds each check it requires by its job's ID, in the workflow file at each repository's pin. The
check reads `CHECK_JOBS` from the base's `repository-settings.py`.

The check cannot see some changes, such as these. Mark each one breaking yourself, as step 2 below
sets:

- **An input is read another way**, such as a list now split at newlines rather than commas. The
  check compares an input only by its type, whether it is required, and its default, and a call that
  passes the old form breaks.
- **An output holds something else**, such as a version that keeps its `v`. The check compares only
  the names of the outputs.
- **A job stops running on an event its callers start on**, or needs an `if:`, `needs:` or
  `concurrency:` they lack. A moved pin changes no caller, so the job is skipped there, or runs
  wrongly, until each caller changes.

A run that finds nothing prints
`No reusable workflow changed in a way that could break a caller.` A run that finds only changed
defaults passes too, but prints
`No change fails this check, but each changed default needs judging:` and lists them. Take step 1
below for each. When the check flags a change:

1. **Decide whether the change breaks a caller**, by the standard's
   [Changing A Universal Workflow][changing].
2. **Mark a breaking change** with a `!` before the colon of the pull request's title and a
   `BREAKING CHANGE:` footer in its Footers section. The check passes on either, but Conventional
   commits in [Pull Request Checks](Pull-Request-Checks.md#conventional-commits) requires both, as
   [Breaking Changes][breaking] sets.
3. **Or say why no caller breaks**, such as a renamed job that no ruleset requires, with a line in
   the description's Validation section that starts `Not breaking:` and gives the reason. Write it
   as a line of its own, never a list item.

Run it locally with the pull request's title and description to see how they pass it. `TITLE` and
`BODY` default to empty:

```bash
BASE="$(git merge-base origin/Development HEAD)" TITLE='docs(docs): x' BODY='' \
  python3 -I .github/scripts/workflow-interface.py
```

---

## 📝 Updating The Docs

Each universal workflow's page holds blocks that `tests/doc_blocks.py` writes from the workflow
file: its inputs, outputs, jobs with their permissions, and the calling job to copy.
[Callers](../references/Callers.md) holds one for each caller. Never edit between the markers.

1. **Write the blocks again** from the workflow files. Name a page after the command to write only
   that page's blocks:

   ```bash
   python3 tests/doc_blocks.py
   ```

   It prints `Wrote <page>` for each page it changes, or
   `Every generated block already matches its workflow file.`

2. **Review the difference** in `docs/`, as you would review the workflow change.
3. **Update the page's prose** to match: the section that sets out what each job does, and the
   Troubleshooting table for each failure or warning the change adds or rewords. Quote each
   message as the code prints it, with a placeholder such as `<name>`, or `…`, for each part the
   code fills in. To quote only part of a message, put `…` where the rest of it would be, at its
   start or its end.
4. **Give a universal workflow you add a page** in `docs/distribution/` or `docs/operations/`,
   named after its `name:` with each space as a hyphen, as Content Checks is `Content-Checks.md`.
   Add it to [Documentation](../README.md). Put a pair of marker lines for each block where
   Content Checks has that block, with the workflow's file name, such as `content-checks.yml`, in
   place of `<workflow file>`, then write the blocks as in step 1. A workflow with no outputs still
   gets the `outputs` block, which then reads `It sets no outputs.`

   ```markdown
   <!-- generated by tests/doc_blocks.py from <workflow file>: inputs -->
   <!-- end of generated block -->

   <!-- generated by tests/doc_blocks.py from <workflow file>: outputs -->
   <!-- end of generated block -->

   <!-- generated by tests/doc_blocks.py from <workflow file>: jobs -->
   <!-- end of generated block -->

   <!-- generated by tests/doc_blocks.py from <workflow file>: calling-job -->
   <!-- end of generated block -->
   ```

5. **Run the docs tests**, which fail on a block that no longer matches its workflow file, a caller
   missing from Callers, a universal workflow with no page or with a page that lacks one of its
   blocks, and a hand-written table the code no longer matches: a quoted message no workflow or
   script prints, a label that only one of [Labels](../references/Labels.md) and `LABELS` holds, or
   a calling job in [Calling The Workflows](Calling-The-Workflows.md) whose required checks differ
   from `CHECK_JOBS`:

   ```bash
   python3 -m unittest discover --start-directory tests --pattern 'test_docs.py'
   ```

---

## 🌿 Opening The Pull Request

Follow the [contributing guide](../../.github/CONTRIBUTING.md) and
[Pull Request Checks](Pull-Request-Checks.md). For a universal workflow, the steps are these:

1. **Branch from the default branch**, named `<type>/<topic>`, such as `feat/content-checks-input`.
2. **Commit each task on its own**, such as the workflow with its tests and its page. Title each
   commit `type(scope): emoji subject`, and sign it so GitHub shows it as **Verified**. Sign it off
   too, with `git commit -s`, as the person who answers for the change. An agent commits with that
   person's git identity, never its own, and a commit an AI shaped carries a `Co-Authored-By:` line
   too.
3. **Fill in the [pull request template](../../.github/pull_request_template.md)** in full. In
   Validation, give a line to each test file you add or change and each check you ran, such as
   ``- Pass on `1a2b3c4`: unit tests``, and end with the `Not verified:` line. Add the
   `Not breaking:` line there when the breaking-change check asks for one.
4. **Read the pull request's checks.** Its callers call the workflows by local path, so its checks
   run the workflows as your branch changes them. Pull Request Triage gives a change to a shipped
   file at least `semver: patch`, as
   [Choosing The Version](Versioning-&-Rollout.md#-choosing-the-version) sets out.
5. **Run the [settings workflow](../operations/Repository-Settings-Workflow.md)** only once a change
   to `CHECK_JOBS` is on Release, or at once where nothing has been promoted into Preview yet. A
   run sets the checks each ruleset requires, reading each job's name from this repository at the
   commit or tag the call pins. A renamed required job takes the steps in
   [Renaming A Required Job](#renaming-a-required-job). For an added one:
   - **An earlier run blocks other pull requests.** It requires the default branch's checks in every
     ruleset. A hotfix into Release, or a promotion of a candidate cut before the job, then waits
     on a check it cannot report.
   - **An apply covers every repository unless it names some**, so name only those whose Release
     holds the job.
   - **To require the check sooner, add it to the Integration ruleset by hand**, then carry the job
     into Experimental, which that ruleset guards too.

Other repositories take the change only when their pins move to a release that holds it.
[Cutting A Release](Versioning-&-Rollout.md#-cutting-a-release) sets out how this repository cuts
one.

---

## 🔗 See Also

- [Universal Workflows][universal]: the rules a universal workflow follows, and how a repository
  calls and pins one.
- [Versioning & Rollout](Versioning-&-Rollout.md): the breaking-change check, cutting a release, and
  how each repository moves to it.
- [Pull Request Checks](Pull-Request-Checks.md): the rules a pull request's commits, title and
  branch pass.
- [Callers](../references/Callers.md): which caller runs each workflow, and what it grants.
- [Conventional Commits][conventional]: how a title and footer mark a breaking change.
- [Pull Requests & Code Reviews][pr-validation]: the Validation section and its list.
- [Documentation](../README.md): every page about what this repository provides.

[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[rules]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-the-universal-rules
[coping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#coping-with-every-repository
[may-change]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#what-a-repository-may-change
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[changing]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-changing-a-universal-workflow
[conventional]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md
[breaking]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-breaking-changes
[version-updates]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md#version-updates
[pr-validation]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#validation
[setting-rulesets]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md#-setting--changing-the-rulesets

---

<div align="center">

**One file, its tests and its page, checked together.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
