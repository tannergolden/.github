<!--
title: '📞 CALLER LAYOUT'
description: 'How repositories run the shared workflows: one caller per event, each running every job it holds, this repository calling its own by local path, and the blueprint every other repository copies, pinned by full commit SHA. Read it before you add callers to a repository or require their checks.'
type: guide
keywords: [caller workflow, workflow_call, uses, pin, commit sha, required checks, check names, blueprint]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📞 CALLER LAYOUT

<a name="top"></a>

**How each repository runs this repository's workflows: one caller per event, pinned to one
release.**

_One caller per event, and every job in it runs._

</div>

---

## 💡 What It Covers

A repository runs this repository's workflows through callers of its own, since GitHub never
inherits a workflow ([How It Works](../introduction/How-It-Works.md#-why-each-repository-calls)).
This page sets out those callers. [Universal Workflows][universal] sets where universal and
repository-specific workflows live, and [Continuous Integration & Delivery][cid] sets the checks,
permissions and pinning every workflow follows.

---

## 📂 One Caller Per Event

Every repository holds the same eight callers, one for each event, and each holds only jobs that run
on every event it starts on:

| Caller              | Runs on                                                               | Calls                                                                                                                                                                                    |
| :------------------ | :-------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Pull Request        | A pull request opened, reopened, pushed to, edited or relabeled       | Secret Scan, Dependency Review, Sign-off, Workflow Lint, Prose Lint, License Check, Repository Hygiene, Commit Lint, Branch Flow, Pull Request Size, Pull Request Labels, Merge Conflict |
| Pull Request State  | A pull request opened, reopened, marked ready, made a draft or closed | Issue Status                                                                                                                                                                             |
| Pull Request Closed | A pull request closed                                                 | Branch Cleanup                                                                                                                                                                           |
| Push                | A push to a long-lived branch                                         | Secret Scan, Workflow Lint, Prose Lint, License Check, Repository Hygiene, Merge Conflict, then CI Failure                                                                               |
| Schedule            | A daily schedule                                                      | Secret Scan, Workflow Lint, Repository Hygiene, Needs Info then Stale, Issue Status, Pull Request Size, Pull Request Labels, Bot Pull Requests                                           |
| Issues              | An issue closed                                                       | Issue Status                                                                                                                                                                             |
| Release Published   | A release published                                                   | Issue Status                                                                                                                                                                             |
| Release             | A pushed `v*.*.*` tag                                                 | Release                                                                                                                                                                                  |

- **Every job in a caller runs on every event that starts it.** A job its `if:` skips still lists as
  a check, and a check two events run, such as a push and a pull request, lists twice. So a pull
  request shows each check once, and none as skipped.
- **A topic branch is checked through its pull request.** Push runs only on the long-lived branches
  [Branching Strategy & Workflow][branching] names, so a push to a topic branch runs nothing. A
  promotion pull request's head is the tip of a long-lived branch, so that pull request lists Push's checks as well as its own.
- **Pull Request runs on `edited` and label changes too**, so a title or base changed after the
  last push is checked again before the squash merge, and `type: deprecation` moves the semver
  label. Its concurrency group is the pull request's number, so the next event on it cancels any run still in
  progress.
- **A new shared workflow joins the caller of each event it acts on**, never a caller of its own,
  and never with an `if:` that would skip it on some of the events that start that caller.
- **A repository's own workflows**, such as its build and tests, stay in files of their own beside
  these.

The [reference pages](../README.md#-references) give each workflow's events, inputs and
permissions.

---

## 🏠 This Repository's Own Callers

This repository's own callers are the same eight, as `.github/workflows/.github-<event>.yml`, such
as `.github-pull-request.yml`, named for the repository to sort apart from the reusable workflows.
Each calls its siblings by local path:

```yaml
uses: ./.github/workflows/secret-scan.yml
```

GitHub resolves a local path to the same commit as the caller, so a pull request is checked by the
versions it changes, and a broken workflow fails here before any repository can pin it. They hold
the same jobs as the blueprint below, with `expected-license: none`, since this repository grants
no license. For now, Prose Lint also takes `check-external-links: false`, since the links into the
standards return 404 until they are published there.

`.github-settings.yml` sits beside them, but it is no caller: it calls no shared workflow, nothing
calls it, and it runs only when a person starts it, as
[Repository Settings Workflow](../operations/Repository-Settings-Workflow.md) sets out.

---

## 📋 The Caller Blueprint

All other repositories copy these files to `.github/workflows/` and `zizmor.yml` to `.github/`. Only
the parts in angle brackets change:

- **`<release-commit>`** is the full commit SHA of the `.github` release the repository runs, and
  **`<version>`** that release's tag, such as `v1.0.0`, in the comment beside it. Every reference
  to `tannergolden/.github` in one repository names the same release.
- **`<license>`** is the repository's SPDX license identifier, such as `MIT`, or `none` for a
  repository that grants no license.
- **The long-lived branches** in Push and Release follow [Branching Strategy & Workflow][branching];
  a repository whose branches differ changes them and says why in a comment.
- **A private repository on a personal account drops the `dependency-review` job.** GitHub cannot
  run dependency review there, so the job would only list as a skipped check.

Everything else takes the shared workflows' defaults. Pass an input only where the repository
differs, and say why in a comment.

> [!WARNING]
> `tannergolden/.github` is a SHA-256 repository, so its commit IDs are 64 characters. GitHub
> resolves one in `uses:`. Whether its policy requiring a full commit ID counts one is untested.
> [Versioning & Rollout](Versioning-&-Rollout.md#-open-questions) tracks it, with the fallback if
> it does not.

<details>
<summary>.github/workflows/pull-request.yml</summary>

```yaml
name: Pull Request

# Every gate a pull request passes before it merges, as Continuous Integration & Delivery sets:
# the shared checks, its commits and title, the path its branch takes, its labels, and whether it
# conflicts with its base. It runs on 'edited' too, so a title or base changed after the last push
# is checked again before the squash merge, and on label changes, since 'type: deprecation' moves
# the semver label. Every job runs on every event here, so no check shows as skipped.
# It calls the shared workflows in tannergolden/.github, pinned to one release.

on:
  pull_request:
    types: [opened, reopened, synchronize, edited, labeled, unlabeled]

permissions: {}

concurrency:
  # One group per pull request, so its next event cancels the run it supersedes.
  group: ${{ github.workflow }}-${{ github.event.pull_request.number }}
  cancel-in-progress: true

jobs:
  secret-scan:
    name: secret-scan
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/secret-scan.yml@<release-commit> # <version>

  dependency-review:
    name: dependency-review
    permissions:
      contents: read # compare the dependency manifests
    uses: tannergolden/.github/.github/workflows/dependency-review.yml@<release-commit> # <version>

  sign-off:
    name: sign-off
    permissions:
      contents: read # read the repository's commits
      pull-requests: read # list the pull request's commits
    uses: tannergolden/.github/.github/workflows/sign-off.yml@<release-commit> # <version>

  workflow-lint:
    name: workflow-lint
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/workflow-lint.yml@<release-commit> # <version>

  prose-lint:
    name: prose-lint
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/prose-lint.yml@<release-commit> # <version>

  license-check:
    name: license-check
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/license-check.yml@<release-commit> # <version>
    with:
      expected-license: <license>

  hygiene:
    name: hygiene
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/hygiene.yml@<release-commit> # <version>

  commit-lint:
    name: commit-lint
    permissions:
      contents: read # read the repository's commits
      pull-requests: read # list the pull request's commits
    uses: tannergolden/.github/.github/workflows/commit-lint.yml@<release-commit> # <version>

  branch-flow:
    name: branch-flow
    permissions: {}
    uses: tannergolden/.github/.github/workflows/branch-flow.yml@<release-commit> # <version>

  pr-size:
    name: pr-size
    permissions:
      contents: read # read .gitattributes for generated files
      pull-requests: write # set the size label
    uses: tannergolden/.github/.github/workflows/pr-size.yml@<release-commit> # <version>

  pr-labels:
    name: pr-labels
    permissions:
      contents: read # find the latest release's date
      issues: read # read the labels of the issues a pull request closes
      pull-requests: write # set the type and semver labels
    uses: tannergolden/.github/.github/workflows/pr-labels.yml@<release-commit> # <version>

  merge-conflict:
    name: merge-conflict
    permissions:
      pull-requests: write # read each pull request and set its conflict label
    uses: tannergolden/.github/.github/workflows/merge-conflict.yml@<release-commit> # <version>
```

</details>

<details>
<summary>.github/workflows/pull-request-state.yml</summary>

```yaml
name: Pull Request State

# Moves the status label of each issue a pull request closes as the pull request opens, turns
# draft or ready, and closes.
# It calls the shared workflows in tannergolden/.github, pinned to one release.

on:
  pull_request:
    types: [opened, reopened, ready_for_review, converted_to_draft, closed]

permissions: {}

concurrency:
  # One group per pull request, so its next change of state cancels the run it supersedes.
  group: ${{ github.workflow }}-${{ github.event.pull_request.number }}
  cancel-in-progress: true

jobs:
  issue-status:
    name: issue-status
    permissions:
      contents: read # read the history a release holds
      issues: write # set each issue's status label
      pull-requests: read # read the issues a pull request closes
    uses: tannergolden/.github/.github/workflows/issue-status.yml@<release-commit> # <version>
```

</details>

<details>
<summary>.github/workflows/pull-request-closed.yml</summary>

```yaml
name: Pull Request Closed

# Deletes the branch of a pull request closed unmerged, once nothing else uses it. A merged
# pull request's branch is left to GitHub's automatic deletion.
# It calls the shared workflows in tannergolden/.github, pinned to one release.

on:
  pull_request:
    types: [closed]

permissions: {}

concurrency:
  # One group per pull request; a pull request closes once, so nothing is cancelled.
  group: ${{ github.workflow }}-${{ github.event.pull_request.number }}
  cancel-in-progress: false

jobs:
  branch-cleanup:
    name: branch-cleanup
    permissions:
      contents: write # delete the branch
      pull-requests: read # find other pull requests that use it
    uses: tannergolden/.github/.github/workflows/branch-cleanup.yml@<release-commit> # <version>
```

</details>

<details>
<summary>.github/workflows/push.yml</summary>

```yaml
name: Push

# Checks every commit that lands on a long-lived branch, and tracks a failure there in an issue.
# A topic branch is checked through its pull request, so its pushes run nothing here and its
# pull request shows each check once. A promotion's head is a long-lived branch's tip, so its
# pull request also lists the checks this push ran. Pushes also relabel the open pull requests
# a change to their base puts in conflict.
# It calls the shared workflows in tannergolden/.github, pinned to one release.

on:
  push:
    branches: [Experimental, Development, Preview, Release]

permissions: {}

concurrency:
  # One group per commit, so every commit that lands is checked, and none is cancelled.
  group: ${{ github.workflow }}-${{ github.sha }}
  cancel-in-progress: false

jobs:
  secret-scan:
    name: secret-scan
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/secret-scan.yml@<release-commit> # <version>

  workflow-lint:
    name: workflow-lint
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/workflow-lint.yml@<release-commit> # <version>

  prose-lint:
    name: prose-lint
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/prose-lint.yml@<release-commit> # <version>

  license-check:
    name: license-check
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/license-check.yml@<release-commit> # <version>
    with:
      expected-license: <license>

  hygiene:
    name: hygiene
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/hygiene.yml@<release-commit> # <version>

  merge-conflict:
    name: merge-conflict
    permissions:
      pull-requests: write # read each pull request and set its conflict label
    uses: tannergolden/.github/.github/workflows/merge-conflict.yml@<release-commit> # <version>

  ci-failure:
    name: ci-failure
    needs:
      - secret-scan
      - workflow-lint
      - prose-lint
      - license-check
      - hygiene
    # Runs after every check, whatever their results.
    if: always()
    permissions:
      actions: read # read the results of this run's other jobs
      issues: write # open, comment on and close the tracking issue
    uses: tannergolden/.github/.github/workflows/ci-failure.yml@<release-commit> # <version>
```

</details>

<details>
<summary>.github/workflows/schedule.yml</summary>

```yaml
name: Schedule

# The daily sweeps: scans the whole history for secrets and the workflows and root files for
# drift, hands an item back to triage once its author answers, then closes what is left waiting,
# and catches up the labels and issue statuses that runs with a read-only token, as Dependabot's
# and a fork's are, left alone. The sweeps run on a schedule, since a comment trigger would run
# with the commenter's input.
# It calls the shared workflows in tannergolden/.github, pinned to one release.

on:
  schedule:
    - cron: '13 5 * * *'

permissions: {}

jobs:
  secret-scan:
    name: secret-scan
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/secret-scan.yml@<release-commit> # <version>

  workflow-lint:
    name: workflow-lint
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/workflow-lint.yml@<release-commit> # <version>

  hygiene:
    name: hygiene
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/hygiene.yml@<release-commit> # <version>

  needs-info:
    name: needs-info
    permissions:
      issues: write # swap an issue's labels
      pull-requests: write # swap a pull request's labels
    uses: tannergolden/.github/.github/workflows/needs-info.yml@<release-commit> # <version>

  stale:
    name: stale
    # After the Needs Info sweep, so an item whose author has just answered is not marked stale.
    needs: needs-info
    if: always()
    permissions:
      issues: write # mark and close stale issues
      pull-requests: write # mark and close stale pull requests
    uses: tannergolden/.github/.github/workflows/stale.yml@<release-commit> # <version>

  issue-status:
    name: issue-status
    permissions:
      contents: read # read the history a release holds
      issues: write # set each issue's status label
      pull-requests: read # read the issues a pull request closes
    uses: tannergolden/.github/.github/workflows/issue-status.yml@<release-commit> # <version>

  pr-size:
    name: pr-size
    permissions:
      contents: read # read .gitattributes for generated files
      pull-requests: write # set the size label
    uses: tannergolden/.github/.github/workflows/pr-size.yml@<release-commit> # <version>

  pr-labels:
    name: pr-labels
    permissions:
      contents: read # find the latest release's date
      issues: read # read the labels of the issues a pull request closes
      pull-requests: write # set the type and semver labels
    uses: tannergolden/.github/.github/workflows/pr-labels.yml@<release-commit> # <version>

  bot-pull-requests:
    name: bot-pull-requests
    permissions:
      checks: read # name the checks that run on each pull request
      contents: read # read the pull request template
      pull-requests: write # rewrite a bot's pull request description
    uses: tannergolden/.github/.github/workflows/bot-pull-requests.yml@<release-commit> # <version>
```

</details>

<details>
<summary>.github/workflows/issues.yml</summary>

```yaml
name: Issues

# Marks an issue closed as completed with the status its fix has reached.
# It calls the shared workflows in tannergolden/.github, pinned to one release.

on:
  issues:
    types: [closed]

permissions: {}

jobs:
  issue-status:
    name: issue-status
    permissions:
      contents: read # read the history a release holds
      issues: write # set each issue's status label
      pull-requests: read # read the issues a pull request closes
    uses: tannergolden/.github/.github/workflows/issue-status.yml@<release-commit> # <version>
```

</details>

<details>
<summary>.github/workflows/release-published.yml</summary>

```yaml
name: Release Published

# Marks each issue a published release ships as released.
# It calls the shared workflows in tannergolden/.github, pinned to one release.

on:
  release:
    types: [published]

permissions: {}

jobs:
  issue-status:
    name: issue-status
    permissions:
      contents: read # read the history a release holds
      issues: write # set each issue's status label
      pull-requests: read # read the issues a pull request closes
    uses: tannergolden/.github/.github/workflows/issue-status.yml@<release-commit> # <version>
```

</details>

<details>
<summary>.github/workflows/release.yml</summary>

```yaml
name: Release

# Checks each version tag against Semantic Versioning and drafts its release.
# It calls the shared workflows in tannergolden/.github, pinned to one release.
# A job that builds and uploads assets goes after it, with needs: release.

on:
  push:
    tags: ['v*.*.*']

permissions: {}

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: false

jobs:
  release:
    name: release
    permissions:
      contents: write # draft the release, or fill in its notes
    uses: tannergolden/.github/.github/workflows/release.yml@<release-commit> # <version>
    with:
      release-branch: Release
      prerelease-branch: Preview
```

</details>

<details>
<summary>.github/zizmor.yml</summary>

```yaml
# zizmor's settings for this repository's workflows.
rules:
  unpinned-uses:
    config:
      policies:
        # The shared workflows are pinned to a full commit ID, as Continuous Integration & Delivery
        # requires. Their IDs are 64 characters (SHA-256), which zizmor does not count as a pin, so
        # this lets those pins through. Every other reference keeps zizmor's default.
        tannergolden/.github/*: ref-pin
```

</details>

The `zizmor.yml` lets a 64-character pin to `tannergolden/.github` through, and only to it. The cost
is that [Workflow Lint](../references/Check-Workflows.md#workflow-lint) would no longer catch a tag
in place of a commit on a reference to it, so review catches that.

---

## ✅ Check Names

A called workflow's check reports as `<calling job's name> / <called job's name>`, such as
`secret-scan / Gitleaks`. The blueprint names each calling job after its job ID, so the check names
read the same in every repository; each reference page lists them.

- **Require a check by the name a run reported.** Copy each name from the repository's first run
  before adding it to a branch ruleset, as [Branch Protection][protection] sets out. A required
  check whose name never reports blocks every merge.
- **Every check a pull request needs runs on every pull request**, since Pull Request skips no job,
  so a required check always reports. Push and Schedule run some of the same workflows under the
  same check names, on the commits a pull request does not check, such as a long-lived branch's tip
  after a merge.
- **Renaming a calling job or a called job renames the check**, so every ruleset that requires it
  changes in the same step. In this repository, renaming a called job is a breaking change
  ([Versioning & Rollout](Versioning-&-Rollout.md#-what-breaks-a-caller)).

---

## 🔗 See Also

- [Versioning & Rollout](Versioning-&-Rollout.md): which release to pin, and how to move to the
  next.
- [Check Workflows](../references/Check-Workflows.md): the gates the callers run.
- [Universal Workflows][universal]: the rules a shared workflow and its callers meet.
- [Continuous Integration & Delivery][cid]: the required checks, and how actions are pinned.

[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[cid]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md
[branching]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md
[protection]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md

---

<div align="center">

**Four small callers, one pinned release, the same checks everywhere.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
