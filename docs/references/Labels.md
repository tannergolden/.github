<!--
title: '🏷️ LABELS'
description: 'Each shared label, with the form, workflow or script that sets, removes or reads it, on what event, and how the settings workflow keeps the set in every repository. Read it before you change a label, an issue form or a workflow that labels.'
type: reference
keywords: [labels, issue forms, pull request triage, issue status, release notes, stale, merge conflict, repository settings]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🏷️ LABELS

<a name="top"></a>

**Which form, workflow or script sets, removes and reads each shared label.**

_The standard says what a label means; this page says what acts on it._

</div>

---

## 💡 What It Covers

Every repository on the account carries the shared labels that
[Repository Labels][repository-labels] sets out, and the standard says what each one means and when
a person applies it. This page is for whoever changes a label, an issue form or a workflow that
labels: it says, for each label, what in this repository touches it.

- **One table for each group**, grouped as the standard groups them. Each row gives what sets the
  label, what removes it and what reads it, and links the page that explains each job. `None` means
  no form, workflow or script here does.
- **A job names its label by an input**, such as `conflict-label`, and the rows give the label that
  input names by default. A caller that passes another name moves the job to that label, so pass it
  in each caller of that workflow. Write the name as the repository does, capitals included, since
  some jobs compare it letter for letter.
- **Another `status-prefix` reaches further than Issue Status.** Also pass Daily Upkeep its label
  inputs, `exempt-labels` included. Give `status: needs triage` its changed name in the
  repository's own issue forms too.
- **Discussion Posts knows a promotion by `type: release` alone**, a name no input changes. With
  another `promotion-label`, or none, a release post and the monthly summary count each promotion
  as a change.
- **Each job but Stale checks that a label exists before it adds it.** Where the repository lacks
  it, the job adds none and warns, so run the settings workflow before a repository's first issue
  or pull request.
- **A run on a pull request from a fork changes no label**, since its token is read-only. Size
  label and Type and semver labels leave the change to the scheduled run, Merge conflict to the next
  push to the base, and Issue Status to its scheduled catch-up.

---

## ⚙️ How Every Repository Gets Them

The **⚙️ Settings** workflow runs
[`repository-settings.py`](../../.github/scripts/repository-settings.py) against every repository
the account owns, and its labels area keeps the shared set in each one.
[Repository Settings Workflow](../operations/Repository-Settings-Workflow.md) says how to start a
run and read its summary.

- **The `LABELS` list is the set**, each entry a name, a color and a description, following
  [The Shared Labels][shared-labels].
- **The `labels()` method reads every label** the repository has, and matches each entry to one by
  name, with case ignored.
- **A missing label is created** with the entry's name, color and description.
- **A label that differs is updated**: where its name's case, its color or its description differs
  from the entry, the run sets all three from the entry. A color differing only in case is in line.
- **Any other label stays.** The method creates and updates, and never deletes one.
- **Rename a label a workflow uses in step with the pins.** Release the workflows with the changed
  name first, then rename the label in each repository as its pin moves. Run the settings workflow
  with the changed `LABELS` entry only after the last one, since it creates any name a repository
  lacks.

In the run's summary, each change reads as `create label` or `update label` with the name, after
`Would` in a dry run and `Did` when applying. A repository whose labels cannot be read reports
`could not read the labels`, and its other areas still run. The `Labels` tests in
[`tests/test_areas.py`](../../tests/test_areas.py) check each of these.

---

## 🔧 The Jobs That Label

Each job below runs on the events its workflow's `if:` lines allow, and
[Callers](Callers.md) shows which caller here starts it on which event.

| Job                                   | Workflow                                                                                                                                           | Runs on                                                                                                                                                                                                     | Tests                                                                    |
| :------------------------------------ | :------------------------------------------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------- |
| [Size label][size]                    | [`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml)                                                                       | `pull_request`, `schedule`, `workflow_dispatch`                                                                                                                                                             | [`test_pull_request_labels.py`](../../tests/test_pull_request_labels.py) |
| [Type and semver labels][type-semver] | [`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml)                                                                       | `pull_request`, `schedule`, `workflow_dispatch`                                                                                                                                                             | [`test_pull_request_labels.py`](../../tests/test_pull_request_labels.py) |
| [Release preview][release-preview]    | [`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml)                                                                       | `pull_request`, `schedule`, `workflow_dispatch`                                                                                                                                                             | [`test_release_version.py`](../../tests/test_release_version.py)         |
| [Merge conflict][merge-conflict]      | [`content-checks.yml`](../../.github/workflows/content-checks.yml)                                                                                 | `pull_request`, and `push` to a branch                                                                                                                                                                      | [`test_content_checks.py`](../../tests/test_content_checks.py)           |
| [Author answered][author-answered]    | [`daily-upkeep.yml`](../../.github/workflows/daily-upkeep.yml)                                                                                     | `schedule`, `workflow_dispatch`                                                                                                                                                                             | [`test_daily_upkeep.py`](../../tests/test_daily_upkeep.py)               |
| [Stale][stale]                        | [`daily-upkeep.yml`](../../.github/workflows/daily-upkeep.yml)                                                                                     | After Author answered                                                                                                                                                                                       | [`test_daily_upkeep.py`](../../tests/test_daily_upkeep.py)               |
| [Issue Status][issue-status]          | [`issue-status.yml`](../../.github/workflows/issue-status.yml)                                                                                     | `pull_request`: `opened`, `reopened`, `ready_for_review`, `converted_to_draft`, `closed`; `issues`: `closed`, `reopened`; `release`: `published`, `released`; a tag `push`; `schedule`; `workflow_dispatch` | [`test_issue_status.py`](../../tests/test_issue_status.py)               |
| [CI Failure][ci-failure]              | [`ci-failure.yml`](../../.github/workflows/ci-failure.yml)                                                                                         | `push` to a branch                                                                                                                                                                                          | [`test_ci_failure.py`](../../tests/test_ci_failure.py)                   |
| [Discussion Posts][discussion-posts]  | [`discussion-posts.yml`](../../.github/workflows/discussion-posts.yml), running [`discussion-posts.py`](../../.github/scripts/discussion-posts.py) | `issues`: `labeled`; `release`: `published`, `released`; a tag `push`; `schedule`; `workflow_dispatch`                                                                                                      | [`test_discussion_posts.py`](../../tests/test_discussion_posts.py)       |
| [Release][release]                    | [`release.yml`](../../.github/workflows/release.yml), running [`release-version.py`](../../.github/scripts/release-version.py)                     | A tag `push`                                                                                                                                                                                                | [`test_release_version.py`](../../tests/test_release_version.py)         |

Release preview runs `release-version.py` too, and both read the `semver:` labels through it.
GitHub sorts the notes Release generates by [`.github/release.yml`](../../.github/release.yml),
which the tables call the release notes.

---

## 📋 The Labels

### Priority

[Priority][priority] holds the urgency labels. A person sets them at triage.

| Label                | Set by | Removed by | Read by                                                            |
| :------------------- | :----- | :--------- | :----------------------------------------------------------------- |
| `priority: critical` | None   | None       | [Stale][stale], through `exempt-labels`: the item never goes stale |
| `priority: high`     | None   | None       | [Stale][stale], through `exempt-labels`: the item never goes stale |
| `priority: medium`   | None   | None       | None                                                               |
| `priority: low`      | None   | None       | None                                                               |

### Semantic Versioning

[Semantic Versioning][semver] holds the version step each pull request calls for. Type and semver
labels gives each pull request one, by its title, a breaking-change footer, the `shipped-paths` it
changes and any `type: deprecation`. It does so on the pull request's own event, and daily for each
open pull request and each merged since the last release. A promotion or a back-merge takes none.

| Label           | Set by                                | Removed by                                                                 | Read by                                                                                                                                                                                                          |
| :-------------- | :------------------------------------ | :------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `semver: major` | [Type and semver labels][type-semver] | [Type and semver labels][type-semver], when another `semver:` label is due | [Release][release] and [Release preview][release-preview], through `release-version.py`; [Discussion Posts][discussion-posts], for a release post, to find breaking changes; the release notes: Breaking Changes |
| `semver: minor` | [Type and semver labels][type-semver] | [Type and semver labels][type-semver], when another `semver:` label is due | [Release][release] and [Release preview][release-preview], through `release-version.py`                                                                                                                          |
| `semver: patch` | [Type and semver labels][type-semver] | [Type and semver labels][type-semver], when another `semver:` label is due | [Release][release] and [Release preview][release-preview], through `release-version.py`                                                                                                                          |
| `semver: none`  | [Type and semver labels][type-semver] | [Type and semver labels][type-semver], when another `semver:` label is due | [Release][release] and [Release preview][release-preview], through `release-version.py`, which refuses a release when every change is `semver: none` or has a title type `no-release-types` names                |

### Risk

[Risk][risk] holds how likely a change is to break something. A pull request's author sets it.

| Label            | Set by | Removed by | Read by |
| :--------------- | :----- | :--------- | :------ |
| `risk: critical` | None   | None       | None    |
| `risk: high`     | None   | None       | None    |
| `risk: medium`   | None   | None       | None    |
| `risk: low`      | None   | None       | None    |
| `risk: none`     | None   | None       | None    |

### Status & Lifecycle

[Status & Lifecycle][status] holds where an issue or pull request stands. When Issue Status sets a
status on an issue, it takes off every other label that starts with `status-prefix`. An issue
marked `status: blocked` or `status: on hold` keeps its labels until a change merged here closes
it, or it closes as not planned, as a duplicate or by hand, which takes every status label off,
unless a workflow closes it with its own token, which starts no run.
A reopen still takes `status: awaiting release` off, as no release waits to ship an open issue. An
issue that reopens with no status label takes `status: needs triage`, unless an open pull request
that closes it sets another.

| Label                      | Set by                                                                                                                                                                                                                                                    | Removed by                                                                                                                                                                                                                                                                                                                 | Read by                                                                                                                                                                         |
| :------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `status: needs triage`     | Every issue form, as the issue opens; [Author answered][author-answered], through `triage-label`, on an issue whose author answered; [Issue Status][issue-status], on an issue reopened with no status label left and no open pull request that closes it | [Issue Status][issue-status], as it sets another status, and on an issue closed as not planned, as a duplicate or by hand, but a close a workflow makes with its own token, such as a question's, starts no run                                                                                                            | None                                                                                                                                                                            |
| `status: ready`            | None                                                                                                                                                                                                                                                      | [Issue Status][issue-status], as it sets another status, and on an issue closed as not planned, as a duplicate or by hand                                                                                                                                                                                                  | None                                                                                                                                                                            |
| `status: needs info`       | None                                                                                                                                                                                                                                                      | [Author answered][author-answered], through `waiting-label`, once the author comments; [Issue Status][issue-status], as it sets another status, and on an issue closed as not planned, as a duplicate or by hand, but a close a workflow makes with its own token, such as Stale's, starts no run                          | [Author answered][author-answered], to find what waits on its author; [Stale][stale], which handles only items carrying it                                                      |
| `status: in progress`      | [Issue Status][issue-status], through `progress-label`: while only drafts close the issue, once its pull request closes unmerged, or when no open pull request closes an issue in review                                                                  | [Issue Status][issue-status], as it sets another status, and on an issue closed as not planned, as a duplicate or by hand                                                                                                                                                                                                  | None                                                                                                                                                                            |
| `status: needs review`     | [Issue Status][issue-status], through `review-label`, while a pull request open for review closes the issue                                                                                                                                               | [Issue Status][issue-status], as it sets another status, and on an issue closed as not planned, as a duplicate or by hand                                                                                                                                                                                                  | [Issue Status][issue-status], daily, to find an issue in review that no open pull request closes                                                                                |
| `status: blocked`          | None                                                                                                                                                                                                                                                      | [Issue Status][issue-status], once a change merged here closes the issue, or it closes as not planned, as a duplicate or by hand                                                                                                                                                                                           | [Issue Status][issue-status], which leaves the issue's status labels as they are, though a reopen takes off `status: awaiting release`; [Stale][stale], through `exempt-labels` |
| `status: on hold`          | None                                                                                                                                                                                                                                                      | [Issue Status][issue-status], once a change merged here closes the issue, or it closes as not planned, as a duplicate or by hand                                                                                                                                                                                           | [Issue Status][issue-status], which leaves the issue's status labels as they are, though a reopen takes off `status: awaiting release`; [Stale][stale], through `exempt-labels` |
| `status: conflict`         | [Merge conflict][merge-conflict], through `conflict-label`, on a pull request that conflicts with its base                                                                                                                                                | [Merge conflict][merge-conflict], once the pull request no longer conflicts                                                                                                                                                                                                                                                | [Merge conflict][merge-conflict], to add or remove it only where it is wrong                                                                                                    |
| `status: stale`            | [Stale][stale], through `stale-label`, on an item quiet for `days-before-stale` days                                                                                                                                                                      | [Stale][stale], with `remove-stale-when-updated`; [Author answered][author-answered], once the author comments; [Issue Status][issue-status], as it sets another status, and on an issue closed as not planned, as a duplicate or by hand, but a close a workflow makes with its own token, such as Stale's, starts no run | None                                                                                                                                                                            |
| `status: awaiting release` | [Issue Status][issue-status], through `release-label`, on an issue that a change merged here closed as completed                                                                                                                                          | [Issue Status][issue-status], when a published release that is not a prerelease holds the issue's closing commit, or when the issue reopens                                                                                                                                                                                | [Issue Status][issue-status], to find the closed issues a release may ship                                                                                                      |

### Continuous Integration

[Continuous Integration][ci] holds the label of the issue that tracks a failing workflow.

| Label         | Set by                                                                                                                                       | Removed by | Read by                                      |
| :------------ | :------------------------------------------------------------------------------------------------------------------------------------------- | :--------- | :------------------------------------------- |
| `ci: failure` | [CI Failure][ci-failure], through `failure-label`, on the issue it opens at the first failed `push` run on a branch in `long-lived-branches` | None       | [CI Failure][ci-failure], to find that issue |

CI Failure finds its open issue by its title among the issues it opened, and lists only the issues
with the label when the label exists. It closes the issue at the first passing run with the label
still on, unless only a re-run passes at a commit that failed.

### Size

[Size][size-labels] holds the size of a pull request. Size label gives each pull request one, from
the lines a person reads, through `size-labels`, and takes off any other size label as it does. It
runs on the pull request's own event, and daily for every open pull request. A promotion or a
back-merge is not sized.

| Label               | Set by             | Removed by                                   | Read by |
| :------------------ | :----------------- | :------------------------------------------- | :------ |
| `size: extra small` | [Size label][size] | [Size label][size], when another size is due | None    |
| `size: small`       | [Size label][size] | [Size label][size], when another size is due | None    |
| `size: medium`      | [Size label][size] | [Size label][size], when another size is due | None    |
| `size: large`       | [Size label][size] | [Size label][size], when another size is due | None    |
| `size: extra large` | [Size label][size] | [Size label][size], when another size is due | None    |

### Change Types

[Change Types][types] holds the kind of work. Type and semver labels sets the `type:` a pull
request's title names, through `type-labels`, and takes off one an earlier title set. It also
copies `type: accessibility`, `type: security`, `type: deprecation` and every `area:` label from
the issues a pull request closes, through `inherited-labels`. Discussion Posts groups the changes
in a release post and in the monthly summary by `type:` label, or else by the title's type.

| Label                 | Set by                                                                                                                          | Removed by                                                                            | Read by                                                                                                                                                                                                        |
| :-------------------- | :------------------------------------------------------------------------------------------------------------------------------ | :------------------------------------------------------------------------------------ | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `type: security`      | [Type and semver labels][type-semver]: a `security` title, an issue it closes, or a Dependabot pull request that fixes an alert | [Type and semver labels][type-semver], when an edited title drops the `security` type | The release notes: Security Fixes; [Discussion Posts][discussion-posts], for a release post's urgency and its groups                                                                                           |
| `type: tests`         | [Type and semver labels][type-semver], from a `test` title                                                                      | [Type and semver labels][type-semver], when the title names another type              | The release notes, which leave it out; [Discussion Posts][discussion-posts], for its groups                                                                                                                    |
| `type: documentation` | The Documentation Report form; [Type and semver labels][type-semver], from a `docs` title                                       | [Type and semver labels][type-semver], when the title names another type              | The release notes: Documentation; [Discussion Posts][discussion-posts], for its groups                                                                                                                         |
| `type: chore`         | [Type and semver labels][type-semver], from a `chore` title                                                                     | [Type and semver labels][type-semver], when the title names another type              | The release notes: Maintenance; [Discussion Posts][discussion-posts], for its groups                                                                                                                           |
| `type: refactor`      | [Type and semver labels][type-semver], from a `refactor` title                                                                  | [Type and semver labels][type-semver], when the title names another type              | The release notes, which leave it out; [Discussion Posts][discussion-posts], for its groups                                                                                                                    |
| `type: performance`   | The Performance Report form; [Type and semver labels][type-semver], from a `perf` title                                         | [Type and semver labels][type-semver], when the title names another type              | The release notes: Performance; [Discussion Posts][discussion-posts], for its groups                                                                                                                           |
| `type: discussion`    | None                                                                                                                            | None                                                                                  | None                                                                                                                                                                                                           |
| `type: release`       | [Type and semver labels][type-semver], through `promotion-label`, as the one label a promotion or a back-merge takes            | None                                                                                  | The release notes, which leave it out; [Discussion Posts][discussion-posts], which counts the pull requests it brings in its place and leaves it out of the monthly counts                                     |
| `type: accessibility` | The Accessibility Report form; [Type and semver labels][type-semver], from an issue it closes                                   | None                                                                                  | The release notes: Accessibility; [Discussion Posts][discussion-posts], for its groups                                                                                                                         |
| `type: bug`           | The Bug Report form; [Type and semver labels][type-semver], from a `fix` title                                                  | [Type and semver labels][type-semver], when the title names another type              | The release notes: Fixes; [Discussion Posts][discussion-posts], for its groups                                                                                                                                 |
| `type: feature`       | The Feature Request form; [Type and semver labels][type-semver], from a `feat` title                                            | [Type and semver labels][type-semver], when the title names another type              | The release notes: Features; [Discussion Posts][discussion-posts], for its groups                                                                                                                              |
| `type: feedback`      | The Feedback Report form                                                                                                        | None                                                                                  | None                                                                                                                                                                                                           |
| `type: build`         | [Type and semver labels][type-semver], from a `build` title                                                                     | [Type and semver labels][type-semver], when the title names another type              | The release notes: Maintenance; [Discussion Posts][discussion-posts], for its groups                                                                                                                           |
| `type: ci`            | [Type and semver labels][type-semver], from a `ci` title                                                                        | [Type and semver labels][type-semver], when the title names another type              | The release notes, which leave it out; [Discussion Posts][discussion-posts], for its groups                                                                                                                    |
| `type: style`         | [Type and semver labels][type-semver], from a `style` title                                                                     | [Type and semver labels][type-semver], when the title names another type              | The release notes, which leave it out; [Discussion Posts][discussion-posts], for its groups                                                                                                                    |
| `type: revert`        | [Type and semver labels][type-semver], from a `revert` title                                                                    | [Type and semver labels][type-semver], when the title names another type              | The release notes: Reverts; [Discussion Posts][discussion-posts], for its groups                                                                                                                               |
| `type: deprecation`   | [Type and semver labels][type-semver], from an issue it closes                                                                  | None                                                                                  | [Type and semver labels][type-semver], which then gives `semver: minor`; the release notes: Deprecations; [Discussion Posts][discussion-posts], for a release post's urgency and Action Needed, and its groups |

The issue forms are in [`.github/ISSUE_TEMPLATE`](../../.github/ISSUE_TEMPLATE), and each sets its
`type:` label with `status: needs triage`. The discussion forms set no label. The
🔀 Pull Request caller runs on `labeled` and `unlabeled` because `type: deprecation` moves the
`semver:` label.

### Technical Areas

[Technical Areas][areas] holds the parts of the project a change touches. Type and semver labels
copies each `area:` label from the issues a pull request closes, through `inherited-labels`.

| Label                  | Set by                                                         | Removed by | Read by |
| :--------------------- | :------------------------------------------------------------- | :--------- | :------ |
| `area: infrastructure` | [Type and semver labels][type-semver], from an issue it closes | None       | None    |
| `area: dx`             | [Type and semver labels][type-semver], from an issue it closes | None       | None    |
| `area: governance`     | [Type and semver labels][type-semver], from an issue it closes | None       | None    |
| `area: frontend`       | [Type and semver labels][type-semver], from an issue it closes | None       | None    |
| `area: backend`        | [Type and semver labels][type-semver], from an issue it closes | None       | None    |
| `area: mobile`         | [Type and semver labels][type-semver], from an issue it closes | None       | None    |
| `area: ui/ux`          | [Type and semver labels][type-semver], from an issue it closes | None       | None    |
| `area: database`       | [Type and semver labels][type-semver], from an issue it closes | None       | None    |
| `area: api`            | [Type and semver labels][type-semver], from an issue it closes | None       | None    |
| `area: analytics`      | [Type and semver labels][type-semver], from an issue it closes | None       | None    |
| `area: i18n`           | [Type and semver labels][type-semver], from an issue it closes | None       | None    |

### GitHub Defaults & Community

[GitHub Defaults & Community][defaults] holds GitHub's own labels and a few more. Dependabot adds
`dependencies` itself, as [Who Applies Which][who-applies] says; nothing here sets it.

The settings workflow describes `question` by what adding it does, in place of GitHub's
`Further information is requested`, since Discussion Posts points the issue to Q&A and closes it:
an issue that lacks details takes `status: needs info` instead. It also darkens `accessibility`
from GitHub's `#f143ab` to `#c21c7a`, since GitHub's light theme writes the label's name in white,
which reads at 3.43:1 on the first, under the 4.5:1 that text needs, and at 5.61:1 on the second.

| Label              | Set by | Removed by | Read by                                                                                                                                                       |
| :----------------- | :----- | :--------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `accessibility`    | None   | None       | None                                                                                                                                                          |
| `bug`              | None   | None       | None                                                                                                                                                          |
| `documentation`    | None   | None       | None                                                                                                                                                          |
| `duplicate`        | None   | None       | None                                                                                                                                                          |
| `enhancement`      | None   | None       | None                                                                                                                                                          |
| `good first issue` | None   | None       | [Discussion Posts][discussion-posts], through `help-labels`: the monthly summary lists open issues carrying it                                                |
| `help wanted`      | None   | None       | [Discussion Posts][discussion-posts], through `help-labels`: the monthly summary lists open issues carrying it                                                |
| `invalid`          | None   | None       | None                                                                                                                                                          |
| `question`         | None   | None       | [Discussion Posts][discussion-posts], through `question-label`, on the `issues` `labeled` event: it points the author to Q&A and closes the issue, label kept |
| `wontfix`          | None   | None       | None                                                                                                                                                          |
| `dependencies`     | None   | None       | The release notes: Dependencies                                                                                                                               |
| `regression`       | None   | None       | None                                                                                                                                                          |
| `upstream`         | None   | None       | None                                                                                                                                                          |
| `pinned`           | None   | None       | [Stale][stale], through `exempt-labels`: the item never goes stale                                                                                            |

---

## 🔗 See Also

- [Repository Labels][repository-labels]: what each label means, and who applies it.
- [Repository Settings Workflow](../operations/Repository-Settings-Workflow.md): how a run creates
  and corrects the labels in every repository.
- [Callers](Callers.md): which caller starts each job on which event.
- [Documentation](../README.md): every page about what this repository provides.

[size]: ../distribution/Pull-Request-Triage.md#size-label
[type-semver]: ../distribution/Pull-Request-Triage.md#type-and-semver-labels
[release-preview]: ../distribution/Pull-Request-Triage.md#release-preview
[merge-conflict]: ../distribution/Content-Checks.md#merge-conflict
[author-answered]: ../operations/Daily-Upkeep.md#author-answered
[stale]: ../operations/Daily-Upkeep.md#stale
[issue-status]: ../operations/Issue-Status.md#issue-status
[ci-failure]: ../distribution/CI-Failure.md#ci-failure
[discussion-posts]: ../operations/Discussion-Posts.md#discussion-posts
[release]: ../distribution/Release.md#release
[repository-labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[who-applies]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#-who-applies-which
[shared-labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#-the-shared-labels
[priority]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#priority
[semver]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#semantic-versioning
[risk]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#risk
[status]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#status--lifecycle
[ci]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#continuous-integration
[size-labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#size
[types]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#change-types
[areas]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#technical-areas
[defaults]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#github-defaults--community

---

<div align="center">

**One set of labels, and one place to see what acts on each.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
