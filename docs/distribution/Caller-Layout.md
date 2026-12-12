<!--
title: '📞 CALLER LAYOUT'
description: 'How repositories run the shared workflows: six callers, each named with its own emoji and running every job it holds, shared workflows grouped by the events that run them, this repository calling its own by local path, and the blueprint every other repository copies, pinned by full commit SHA. Read it before you add callers to a repository or require their checks.'
type: guide
keywords: [caller workflow, workflow_call, uses, pin, commit sha, required checks, check names, blueprint, workflow groups, actions list]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📞 CALLER LAYOUT

<a name="top"></a>

**How each repository runs this repository's workflows: six callers, pinned to one release.**

_Every job in a caller runs on every event that starts it._

</div>

---

## 💡 What It Covers

A repository runs this repository's workflows through callers of its own, since GitHub never
inherits a workflow ([How It Works](../introduction/How-It-Works.md#-why-each-repository-calls)).
This page sets out those callers and how the shared workflows they call are grouped. [Universal
Workflows][universal] sets where universal and repository-specific workflows live, and [Continuous
Integration & Delivery][cid] sets the checks, permissions and pinning every workflow follows.

---

## 📂 The Callers

Every repository holds the same six callers, and each holds only jobs that run on every event it
starts on:

| Caller                 | Runs on                                                                                                        | Calls                                                                                        |
| :--------------------- | :------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------- |
| 🔀 Pull Request        | A pull request opened, reopened, pushed to, edited or relabeled                                                | Baseline Checks, Dependency Review, Pull Request Checks, Content Checks, Pull Request Triage |
| 🏁 Pull Request Closed | A pull request closed                                                                                          | Branch Cleanup                                                                               |
| 📤 Push                | A push to a long-lived branch                                                                                  | Baseline Checks, Content Checks, then CI Failure                                             |
| ⏰ Schedule            | A daily schedule                                                                                               | Baseline Checks, Daily Upkeep, Issue Status, Pull Request Triage                             |
| 🔔 Tracking            | An issue closed, a pull request opened, reopened, marked ready, made a draft or closed, or a release published | Issue Status                                                                                 |
| 🏷️ Release Tag         | A pushed `v*.*.*` tag, or a release published                                                                  | Release                                                                                      |

- **Every job in a caller runs on every event that starts it.** A job its `if:` skips still lists as
  a check, and a check two events run, such as a push and a pull request, lists twice. So a pull
  request shows each check once, and none as skipped. A job with nothing to do on an event, such
  as Merge Conflict on Dependabot's pull request, passes with a note saying why.
- **Only callers carry an emoji.** Each caller's name starts with its own emoji, and every
  workflow it calls has a plain name, so the Actions list sets the callers that start runs apart
  from the shared workflows they call.
- **A topic branch is checked through its pull request.** Push runs only on the long-lived branches
  [Branching Strategy & Workflow][branching] names, so a push to a topic branch runs nothing. A
  promotion pull request's head is the tip of a long-lived branch, so that pull request lists
  Push's checks as well as its own.
- **Pull Request runs on `edited` and label changes too**, so a title or base changed after the
  last push is checked again before the squash merge, and `type: deprecation` moves the semver
  label. Its concurrency group is the pull request's number, so the next event on it cancels any
  run still in progress.
- **Tracking keeps an issue's status label true** on three kinds of event. Its concurrency group is
  the event and the item, so a pull request's next change of state cancels the run it supersedes,
  and no issue's or release's run is cancelled.
- **A repository's own workflows**, such as its build and tests, stay in files of their own beside
  these.

---

## 🧩 Shared Workflows Grouped by Event

GitHub's Actions list shows every workflow file in `.github/workflows`, the reusable ones included.
So the shared jobs that run on the same events share one file, and the list stays short:

| Shared workflow     | Holds                                                   | Runs on                                |
| :------------------ | :------------------------------------------------------ | :------------------------------------- |
| Baseline Checks     | Secret Scan, Workflow Lint, Repository Hygiene          | Pull requests, pushes and the schedule |
| Content Checks      | Prose Lint, License Check, Merge Conflict               | Pull requests and pushes               |
| Pull Request Checks | Sign-off, Commit Lint, Branch Flow                      | Pull requests                          |
| Pull Request Triage | Pull Request Size, Pull Request Labels, Release Preview | Pull requests and the schedule         |
| Daily Upkeep        | Needs Info then Stale, Bot Pull Requests                | The schedule                           |
| Dependency Review   | Dependency Review                                       | Pull requests, in a public repository  |
| CI Failure          | CI Failure                                              | Pushes, after the checks               |
| Issue Status        | Issue Status                                            | The schedule and Tracking's events     |
| Branch Cleanup      | Branch Cleanup                                          | A pull request closed                  |
| Release             | Release                                                 | A pushed version tag                   |

- **A group holds only jobs that run on all of its events.** Grouping jobs whose events differ
  would skip some of them on every run, and each skipped job lists as a check.
- **A new shared job joins the group whose events match its own**, and through it every caller of
  those events. A job whose events match no group starts a group of its own, called from the
  caller of each of its events, never a caller of its own.
- **Dependency Review stays apart from Pull Request Checks**, since a private repository on a
  personal account leaves it out.
- **Each member keeps its own job ID inside its group**, such as `secret-scan` in Baseline Checks,
  so the reference pages describe each one as before.

The [reference pages](../README.md#-references) give each workflow's events, inputs and
permissions.

---

## 🏠 This Repository's Own Callers

This repository's own callers are the same six, as `.github/workflows/.github-<caller>.yml`, such
as `.github-pull-request.yml`, the prefix sorting the files apart from the reusable workflows. Each
calls its siblings by local path:

```yaml
uses: ./.github/workflows/baseline-checks.yml
```

GitHub resolves a local path to the same commit as the caller, so a pull request is checked by the
versions it changes, and a broken workflow fails here before any repository can pin it. They hold
the same jobs as the blueprint below, with `expected-license: none`, since this repository grants
no license. For now, Content Checks also takes `check-external-links: false`, since the links into
the standards return 404 until they are published there. Pull Request also runs the scripts'
tests, which pass without running when neither the scripts, their tests nor the workflows they read
changed, and the **lint** check, which fails a pull request that could break a caller without
saying so, as [What Breaks A Caller](Versioning-&-Rollout.md#-what-breaks-a-caller) sets out, or
whose Python fails ruff.

`.github-settings.yml`, named ⚙️ Settings, sits beside them, but it is no caller: it calls no shared
workflow, nothing calls it, and it runs only when a person starts it, as
[Repository Settings Workflow](../operations/Repository-Settings-Workflow.md) sets out. It is the one
workflow besides the callers with an emoji, since a person picks it from the Actions list to start
it.

---

## 📋 The Caller Blueprint

All other repositories copy these files to `.github/workflows/` and `zizmor.yml` to `.github/`. Only
the parts in angle brackets change:

- **`<release-commit>`** is the full commit SHA of the `.github` release the repository runs, and
  **`<version>`** that release's tag, such as `v1.0.0`, in the comment beside it. Every reference
  to `tannergolden/.github` in one repository names the same release.
- **`<license>`** is the repository's SPDX license identifier, such as `MIT`, or `none` for a
  repository that grants no license.
- **The long-lived branches** in Push and Release Tag follow [Branching Strategy &
  Workflow][branching]; a repository whose branches differ changes them and says why in a comment.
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
name: 🔀 Pull Request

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
  baseline-checks:
    name: baseline-checks
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/baseline-checks.yml@<release-commit> # <version>

  dependency-review:
    name: dependency-review
    permissions:
      contents: read # compare the dependency manifests
    uses: tannergolden/.github/.github/workflows/dependency-review.yml@<release-commit> # <version>

  pull-request-checks:
    name: pull-request-checks
    permissions:
      contents: read # read the repository's commits
      pull-requests: read # list the pull request's commits
    uses: tannergolden/.github/.github/workflows/pull-request-checks.yml@<release-commit> # <version>

  content-checks:
    name: content-checks
    permissions:
      contents: read # check out the repository
      pull-requests: write # read each pull request and set its conflict label
    uses: tannergolden/.github/.github/workflows/content-checks.yml@<release-commit> # <version>
    with:
      expected-license: <license>

  pull-request-triage:
    name: pull-request-triage
    permissions:
      actions: read # find the commit of the triage workflow, to run its release script
      contents: read # read .gitattributes, the version tags, the releases and their commits
      issues: read # read the labels of the issues a pull request closes
      pull-requests: write # set the size, type and semver labels, and the version note
    uses: tannergolden/.github/.github/workflows/pull-request-triage.yml@<release-commit> # <version>
```

</details>

<details>
<summary>.github/workflows/pull-request-closed.yml</summary>

```yaml
name: 🏁 Pull Request Closed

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
name: 📤 Push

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
  baseline-checks:
    name: baseline-checks
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/baseline-checks.yml@<release-commit> # <version>

  content-checks:
    name: content-checks
    permissions:
      contents: read # check out the repository
      pull-requests: write # read each pull request and set its conflict label
    uses: tannergolden/.github/.github/workflows/content-checks.yml@<release-commit> # <version>
    with:
      expected-license: <license>

  ci-failure:
    name: ci-failure
    needs:
      - baseline-checks
      - content-checks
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
name: ⏰ Schedule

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
  baseline-checks:
    name: baseline-checks
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/baseline-checks.yml@<release-commit> # <version>

  daily-upkeep:
    name: daily-upkeep
    permissions:
      checks: read # name the checks that run on each pull request
      contents: read # read the pull request template
      issues: write # swap an issue's labels, and mark and close stale issues
      pull-requests: write # the same for pull requests, and rewrite a bot's description
    uses: tannergolden/.github/.github/workflows/daily-upkeep.yml@<release-commit> # <version>

  issue-status:
    name: issue-status
    permissions:
      contents: read # read the history a release holds
      issues: write # set each issue's status label
      pull-requests: read # read the issues a pull request closes
    uses: tannergolden/.github/.github/workflows/issue-status.yml@<release-commit> # <version>

  pull-request-triage:
    name: pull-request-triage
    permissions:
      actions: read # find the commit of the triage workflow, to run its release script
      contents: read # read .gitattributes, the version tags, the releases and their commits
      issues: read # read the labels of the issues a pull request closes
      pull-requests: write # set the size, type and semver labels, and the version note
    uses: tannergolden/.github/.github/workflows/pull-request-triage.yml@<release-commit> # <version>
```

</details>

<details>
<summary>.github/workflows/tracking.yml</summary>

```yaml
name: 🔔 Tracking

# Keeps each issue's status label true as its work moves: when a pull request that closes it opens,
# turns draft or ready, or closes; when the issue closes as completed; and when a published release
# ships its fix.
# It calls the shared workflows in tannergolden/.github, pinned to one release.

on:
  issues:
    types: [closed]
  pull_request:
    types: [opened, reopened, ready_for_review, converted_to_draft, closed]
  release:
    types: [published]

permissions: {}

concurrency:
  # One group per event and item, so a pull request's next change of state cancels the run it
  # supersedes, and an issue's or a release's run never cancels another event's.
  group: >-
    ${{ github.workflow }}-${{ github.event_name }}-${{ github.event.pull_request.number
    || github.event.issue.number || github.event.release.id }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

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
<summary>.github/workflows/release-tag.yml</summary>

```yaml
name: 🏷️ Release Tag

# Checks each version tag against Semantic Versioning and drafts its release, and starts a
# discussion for each release once it is published.
# It calls the shared workflows in tannergolden/.github, pinned to one release.
# A job that builds and uploads assets goes after it, with needs: release and
# if: github.event_name == 'push', so publishing the release does not run it again.

on:
  push:
    tags: ['v*.*.*']
  release:
    types: [published]

permissions: {}

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: false

jobs:
  release:
    name: release
    permissions:
      actions: read # find the commit of the release workflow, to run its script
      contents: write # draft the release, fill in its notes, or link its discussion
      pull-requests: read # read the semver label of each pull request the release holds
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
`baseline-checks / Gitleaks`. The blueprint names each calling job after the shared workflow it
calls, so the check names read the same in every repository; each reference page lists them.

- **Require a check by the name a run reported.** Copy each name from the repository's first run
  before adding it to a branch ruleset, as [Branch Protection][protection] sets out. A required
  check whose name never reports blocks every merge.
- **Every check a pull request needs runs on every pull request**, since Pull Request skips no job,
  so a required check always reports. Push and Schedule run some of the same workflows under the
  same check names, on the commits a pull request does not check, such as a long-lived branch's tip
  after a merge.
- **Renaming a calling job or a called job renames the check**, and so does moving a job to
  another group, so every ruleset that requires it changes in the same step. In this repository, renaming a called job is a breaking change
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

**Six small callers, one pinned release, the same checks everywhere.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
