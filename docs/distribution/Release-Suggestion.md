<!--
title: '🗳️ RELEASE SUGGESTION'
description: 'How the Release Suggestion workflow keeps one issue that names the next step of a release: when it offers one, what each step links to, how to put one off and what its run summary shows. Read it when an issue offers a release, or when none does and you expected one.'
type: reference
keywords: [release suggestion, release issue, promotion, release candidate, back-merge, hotfix, weekly release]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🗳️ RELEASE SUGGESTION

<a name="top"></a>

**Keeps one issue that names the next step of a release, with a link that takes it.**

_You decide each step, and nobody has to remember which one comes next._

</div>

---

## 💡 What It Does

[`release-suggestion.yml`](../../.github/workflows/release-suggestion.yml) holds one job, **Release
suggestion**. It reads the branches, the tags and the labels of the merged pull requests, works out
the next step, and keeps one issue that names it. The issue follows the release from the first
promotion to the last, and closes by itself once the release is out.

Each step that needs a pull request has a link that opens its page, with the title and the
description filled in. The job opens no pull request itself, since GitHub holds back the checks of
one a workflow opens. It merges nothing either.

This repository's [📤 Push](../../.github/workflows/.github-push.yml) caller runs it on each push to
`Development`, [🚀 Release](../../.github/workflows/.github-release.yml) runs it once a release run
ends, and [⏰ Schedule](../../.github/workflows/.github-schedule.yml) runs it daily. Closing or
reopening its issue runs it through [🔔 Tracking](../../.github/workflows/.github-tracking.yml).

A read that GitHub leaves unanswered, or answers with a `5xx`, is tried again after 10 seconds, then
after 30, to ride out a brief outage. A call that writes is never made twice.

---

## 🪜 The Steps

| The issue says                      | When                                                                               | The step                                       |
| :---------------------------------- | :--------------------------------------------------------------------------------- | :--------------------------------------------- |
| **Release …: changes wait**         | `development-branch` holds enough that ships, as [When It Offers][when] sets out   | Promote it into `prerelease-branch`            |
| **Release …: the candidate waits**  | The latest commit of `prerelease-branch` is a published candidate                  | Try it, then promote it into `release-branch`  |
| **Bring … back**                    | `release-branch` holds a hotfix that `development-branch` lacks                    | Merge it back, by the commands the issue gives |
| **Publish …, which no run has yet** | A promotion or a hotfix is merged, and its release run ended without publishing it | Read the run, then run it again or correct it  |

- **A hotfix comes first.** No promotion passes until `development-branch` holds the fix. A candidate
  that lacks it can no longer be released, so the issue then offers the promotion that takes its place.
- **While a candidate waits,** the issue also links a promotion of what has merged since. Its
  candidate takes the place of the one that waits.
- **While a release run is under way,** the issue stays as it is. A run counts as failed once it has
  ended, or two hours after the merge.
- **A comment tells you** each time the issue moves on to another step.

### Checks On An Open Promotion

A candidate, a hotfix or a skip can change whether an open promotion may merge. GitHub would run
[Next Version](Pull-Request-Triage.md#-next-version) again only on a push, so its old answer would
stand. The job works the answer out anew for each open promotion and hotfix, and starts that check
again where it differs. The new run then brings the pull request's note up to date too.

---

## 📅 When It Offers

A promotion into `prerelease-branch` is offered on Mondays, where either is true:

- **Five changes that ship** wait in `development-branch`. One labeled `semver: none` does not count.
- **One of them has waited four weeks.**

It is offered at once, on any day, where something presses:

- **A security fix waits**, by its label `type: security`.
- **A hotfix left the last candidate behind**, once the hotfix is merged back.
- **The last promotion published no candidate**, and `development-branch` has moved on since.

The other steps are named as soon as they are there. A run of ⏰ Schedule started by hand counts as
Monday's.

Nothing is offered before the first promotion into `prerelease-branch` is opened. Whoever owns the
repository decides what its first release holds.

---

## 🙅 Putting It Off

Close the issue to set its step aside. No reason is needed. The job says in a comment what the close
means, marks the issue **Closed as not planned**, and does not offer the same step again:

- **A promotion into `prerelease-branch`** comes back once five more changes that ship have merged, or
  a security fix has.
- **A candidate** loses its full release, as [Skipping A Candidate](#skipping-a-candidate) sets out.
- **A hotfix or a run that failed** is not brought up again, though a promotion still waits for it.

Only an administrator's close counts, made by hand. Where anyone else closes the issue, or a pull
request does as it merges, the job opens it again and says why.

The job reads what to do from its own mark in the issue, so the title and the text are its own to
write. The labels, the type and the assignee are yours: it sets them once, and never changes them.

### Skipping A Candidate

Closing the issue while a candidate waits skips that candidate's full release:

- **The candidate stays published** as a pre-release, with a note on top of its release notes that
  says who skipped it and when. Closed while the candidate is still being built, it is published all
  the same.
- **The check on its promotion fails.** [Next Version](Pull-Request-Triage.md#-next-version) refuses a
  promotion into `release-branch` while that candidate is the latest commit it holds.
- **Its number stays used,** and its changes go into the next candidate, which gets an issue of its own.
- **Reopening the issue undoes it,** unless a later candidate is out by then.

A candidate can also lose its place without a word from anyone. Where a later one is published while
it waits, the issue moves on to that one, and the earlier candidate's notes name it.

---

## 📋 The Issue

It fills in the [Feature Request](../../.github/ISSUE_TEMPLATE/Feature-Request.yml) form, with what
the release holds, what to do, whom it reaches and the latest version so far. It leaves out the
questions only a person can answer, and the boxes, which are a person's promise. Each point fits on
one line in a desktop window.

It has the type **Feature**, `status: ready` and `priority: medium`, or `priority: high` for a
security fix. A label or a type the repository lacks is left out. It is assigned to the repository's
owner, unless an organization owns the repository.

Where Issues is turned off, the step and its link are in the run's summary instead.

---

## 🎛️ Inputs

<!-- generated by tests/doc_blocks.py from release-suggestion.yml: inputs -->

| Input                 | Type   | Default                                       | Description                                                                                                                        |
| :-------------------- | :----- | :-------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------- |
| `long-lived-branches` | string | `Experimental, Development, Preview, Release` | Comma-separated branches whose pull requests, from this repository, are promotions: the changes they carry count, and they do not. |
| `development-branch`  | string | `Development`                                 | The branch changes merge into, and releases are promoted from.                                                                     |
| `prerelease-branch`   | string | `Preview`                                     | The branch release candidates are tagged on.                                                                                       |
| `release-branch`      | string | `Release`                                     | The branch full releases are tagged on, and hotfixes merge into.                                                                   |

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows, and the calling job grants the same. Its checkout
keeps no credentials.

<!-- generated by tests/doc_blocks.py from release-suggestion.yml: jobs -->

| Job                | ID        | Asks for                                                                                                                                                                                                                                                                                                                                                                                          |
| :----------------- | :-------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Release suggestion | `suggest` | `actions: write`: start the check on an open promotion again once its answer changes<br />`checks: read`: read what that check says<br />`contents: write`: read the branches and the tags, and note a skipped candidate in its release<br />`issues: write`: open, update and close the release's issue<br />`pull-requests: read`: read the merged pull requests, their labels and who set them |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it at a release's version tag, as [Pinning A Release][pinning] sets out, from
four callers:

- **On a push to `development-branch`**, so what presses is offered at once.
- **On a schedule**, daily, or on Mondays alone in a private repository, whose minutes are counted.
- **When an issue closes or reopens**, so putting a step off takes effect at once.
- **After the job that publishes a release**, in the same workflow, whether it passed or failed. A
  release a workflow publishes starts no run of its own.

<!-- generated by tests/doc_blocks.py from release-suggestion.yml: calling-job -->

```yaml
jobs:
  release-suggestion:
    name: release-suggestion
    permissions:
      actions: write # start the check on an open promotion again once its answer changes
      checks: read # read what that check says
      contents: write # read the branches and the tags, and note a skipped candidate in its release
      issues: write # open, update and close the release's issue
      pull-requests: read # read the merged pull requests, their labels and who set them
    uses: tannergolden/.github/.github/workflows/release-suggestion.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                       | Because                                                                                      | Do this                                                                                                           |
| :----------------------------------------------------------------- | :------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------- |
| `➖ Release suggestion: nothing to offer`                          | Too little waits, it is not Monday, or a person closed the issue of the step                 | Nothing. To offer what waits on another day, start ⏰ Schedule by hand                                            |
| `➖ Release suggestion: not started`                               | No promotion into `prerelease-branch` was ever opened                                        | Open the first one once the repository holds what its first release should                                        |
| `⏸️ Release suggestion: a release is on its way`                   | A promotion or a hotfix merged less than two hours ago, and is not out yet                   | Wait. The release run updates the issue as it ends                                                                |
| `⏸️ Release suggestion: cannot tell`                               | No version can be counted, for the reason the summary gives                                  | Follow the reason                                                                                                 |
| `.github/versioning.yml cannot be read, so no version was counted` | The settings file is not valid, or holds a key it does not have                              | Correct the file, as [Semver Labels](Pull-Request-Triage.md) sets out                                             |
| `Could not start Next version on #<number>: <error>`, as a warning | GitHub starts no job again while its run goes on, or a month after it ran                    | Nothing where the run goes on, since the daily run tries again. Else push a commit, or open the pull request anew |
| `The notes of <tag> could not be changed: <error>`, as a warning   | GitHub lets no workflow edit a release whose workflow files differ from the default branch's | Nothing. The issue counts, and the note is only for readers                                                       |
| `The call POST repos/<repository>/issues failed: <error>`          | GitHub refused the issue, or its API failed                                                  | Follow the error. A later run brings the issue up to date                                                         |

[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[when]: #-when-it-offers

---

<div align="center">

**One issue, one step at a time.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
