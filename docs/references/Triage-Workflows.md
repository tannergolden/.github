<!--
title: '🚦 TRIAGE WORKFLOWS'
description: 'Each reusable workflow that keeps issues and pull requests true to their state, with inputs, permissions, events, and what each does on a read-only run or with a feature turned off. Look it up before you call or configure one.'
type: reference
keywords: [needs info, issue status, merge conflict, branch cleanup, stale, status labels, triage]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🚦 TRIAGE WORKFLOWS

<a name="top"></a>

**The upkeep of issues and pull requests: what each workflow changes, and when.**

_An item's labels say where it stands, so they change when it moves._

</div>

---

## 💡 What It Covers

These workflows move an issue or pull request's labels as its state changes, hand answered items
back to triage, and close or clean up what was left behind, for [Repository Labels][labels] and
[Repository Hygiene][hygiene]. As [Caller Layout](../distribution/Caller-Layout.md) sets out, each
runs in the caller of every event it acts on, and in no other. Needs Info, Stale and Merge
Conflict each live in a group with the other jobs that run on the same events, and take their
inputs through it; the group's calling job grants every permission its jobs need.

| Workflow       | File                 | Check name                        | Acts on                                                                                                                                   | Needs                                                    |
| :------------- | :------------------- | :-------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------- |
| Needs Info     | `daily-upkeep.yml`   | `daily-upkeep / Author answered`  | `schedule`                                                                                                                                | `issues: write`, `pull-requests: write`                  |
| Issue Status   | `issue-status.yml`   | `issue-status / Issue status`     | A pull request opened, reopened, marked ready, made a draft or closed; an issue closed as completed; a release published; the daily sweep | `contents: read`, `issues: write`, `pull-requests: read` |
| Merge Conflict | `content-checks.yml` | `content-checks / Merge conflict` | A push to a long-lived branch, or a pull request event, unless Dependabot started it                                                      | `pull-requests: write`                                   |
| Branch Cleanup | `branch-cleanup.yml` | `branch-cleanup / Branch cleanup` | Any closed pull request; it deletes the branch only of one from this repository closed unmerged, unless Dependabot closed it              | `contents: write`, `pull-requests: read`                 |
| Stale          | `daily-upkeep.yml`   | `daily-upkeep / Stale`            | Whatever the caller runs it on: the daily sweep, after Needs Info                                                                         | `issues: write`, `pull-requests: write`                  |

---

## 🔍 The Workflows

### Needs Info

Hands an item back once its author answers. An issue or pull request labeled as waiting on its
author loses that label and the stale label once the author has since commented, and an issue
regains the triage label, so it does not go stale while the owner owes the next move. It runs as a
sweep, not on each comment, since a comment event hands a write token to a run anyone can start.

| Input           | Default                | Sets                                               |
| :-------------- | :--------------------- | :------------------------------------------------- |
| `waiting-label` | `status: needs info`   | The label of an item waiting on its author         |
| `stale-label`   | `status: stale`        | The label Stale sets                               |
| `triage-label`  | `status: needs triage` | The label an answered issue takes; empty sets none |

### Issue Status

Keeps each issue's one `status:` label true as the pull request that closes it moves. The issue
reads `status: needs review` while that pull request is open for review, `status: in progress`
while it is a draft or after it closes unmerged, and `status: awaiting release` once a merged
change closes it. A published release that holds the change removes the status label. An issue
closed by hand keeps its labels, and a pre-release changes none.

The daily sweep catches up: each open pull request's issues take the status its own events would
have set, `status: needs review` if any pull request that closes the issue is open for review, and
`status: in progress` if all of them are drafts. A pull request from a fork or Dependabot runs with
a read-only token, so this is how its issues get their status. An issue already right is left
alone.

| Input            | Default                    | Sets                                                |
| :--------------- | :------------------------- | :-------------------------------------------------- |
| `review-label`   | `status: needs review`     | An issue whose pull request awaits review           |
| `progress-label` | `status: in progress`      | An issue someone is working on                      |
| `release-label`  | `status: awaiting release` | A closed issue whose fix has merged but not shipped |
| `status-prefix`  | `'status: '`               | The prefix every status label shares                |

### Merge Conflict

Keeps the conflict label true: a pull request whose branch conflicts with its base carries it, and
loses it once the conflict is resolved. A push rechecks every open pull request into that branch,
since a moved base causes most conflicts; a pull request event rechecks that pull request. It waits
briefly for GitHub to work out if a pull request can merge, and leaves the label alone if GitHub
cannot yet say.

| Input            | Default            | Sets                                         |
| :--------------- | :----------------- | :------------------------------------------- |
| `conflict-label` | `status: conflict` | The label a conflicting pull request carries |

### Branch Cleanup

Deletes the topic branch of a pull request closed without merging, for
[Repository Hygiene][hygiene]. The repository's setting deletes merged branches, and GitHub can
restore a deleted branch from its pull request. It keeps the long-lived branches, any branch another
open pull request uses as its head or base, a branch that moved after the pull request closed, and
every branch in a fork. It runs on every closed pull request and says in its summary why it kept a
branch, so its check passes rather than lists as skipped.

| Input                 | Default                                                 | Sets                                |
| :-------------------- | :------------------------------------------------------ | :---------------------------------- |
| `long-lived-branches` | `Experimental, Development, Preview, Release, Archived` | The branches that are never deleted |

### Stale

Warns about, then closes, issues and pull requests that wait on their author and see no activity,
with GitHub's stale action. Only items with the waiting label can go stale; the exempt labels keep
an item open whatever its age. An issue closes as not planned, and a pull request's branch is kept.
Daily Upkeep runs it after Needs Info, so an item whose author has just answered is not marked
stale.

| Input                | Default                                                                                | Sets                                           |
| :------------------- | :------------------------------------------------------------------------------------- | :--------------------------------------------- |
| `days-before-stale`  | `30`                                                                                   | Quiet days before the stale warning            |
| `days-before-close`  | `14`                                                                                   | Days after the warning before the item closes  |
| `waiting-label`      | `status: needs info`                                                                   | The label an item needs before it can go stale |
| `stale-label`        | `status: stale`                                                                        | The label a stale item takes                   |
| `exempt-labels`      | `pinned`, `status: blocked`, `status: on hold`, `priority: critical`, `priority: high` | Labels that keep an item from going stale      |
| `operations-per-run` | `100`                                                                                  | The most API calls one run may make            |

---

## 🧯 Read-Only Runs And Turned-Off Features

| Workflow       | On a run Dependabot or a fork starts                                                                     | With pull requests or issues turned off            |
| :------------- | :------------------------------------------------------------------------------------------------------- | :------------------------------------------------- |
| Needs Info     | Never runs there: it is a sweep                                                                          | Reads no setting first                             |
| Issue Status   | Leaves the issues' labels as they are, with a notice; the daily sweep sets them                          | The sweep stops at once when pull requests are off |
| Merge Conflict | Passes without acting, with a notice for a fork; the next push to the base labels the pull request       | A push stops at once when pull requests are off    |
| Branch Cleanup | Skips a fork's branch, and a pull request Dependabot closed, since Dependabot deletes that branch itself | Reads no setting first                             |
| Stale          | Never runs there: it is a sweep                                                                          | Left to GitHub's stale action                      |

---

## 🔗 See Also

- [Caller Layout](../distribution/Caller-Layout.md): the callers that run these.
- [Forms & Templates](../distribution/Forms-&-Templates.md): the forms that send each new issue to
  triage.
- [Repository Labels][labels]: what each status label means, and who sets it.

[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[hygiene]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md

---

<div align="center">

**Labels that follow the work, so nobody has to.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
