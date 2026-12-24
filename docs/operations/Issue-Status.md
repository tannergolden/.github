<!--
title: '🔄 ISSUE STATUS'
description: 'How the Issue Status workflow keeps each issue's status label true as the pull requests that close it move: what each event changes, the holds a person sets, the daily catch-up, what a release takes off, and what a run reports. Read it when a status label looks wrong or a run fails, or before you call the workflow or change it.'
type: reference
keywords: [issue status, status labels, needs review, in progress, awaiting release, closing keywords, release tags, catch-up]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🔄 ISSUE STATUS

<a name="top"></a>

**Keeps each issue's status label true as the pull requests that close it move.**

_From the first review to the release that ships the fix, the issue says where it stands._

</div>

---

## 💡 What It Does

Issue Status, [`issue-status.yml`](../../.github/workflows/issue-status.yml), keeps the status
label of each issue true as the pull requests that close it move, as
[Repository Labels][who-applies] sets. Its events match no group's, so its job, **Issue status**,
keeps a file of its own, as [Grouping Shared Jobs By Event][grouping] sets out. It gives an issue:

- `status: needs review`, while a pull request that closes it is open for review.
- `status: in progress`, while those pull requests are drafts, or after they close unmerged.
- `status: awaiting release`, once a change merged here closes it.
- `status: needs triage`, once it reopens with no status label left and no open pull request that
  closes it.
- No status label, once a published release holds that change, or once it closes as not planned,
  as a duplicate or by hand, unless a workflow closes it with its own token, which starts no run.

It acts on pull request, issue and release events, on a pushed version tag, and on the schedule.
In this repository, [🔔 Tracking](../../.github/workflows/.github-tracking.yml) calls it when an
issue closes or reopens, and when a pull request opens, reopens, turns ready or draft, or closes.
[🏷️ Release Tag](../../.github/workflows/.github-release-tag.yml) calls it on a pushed version tag
and a published release, after its release job.
[⏰ Schedule](../../.github/workflows/.github-schedule.yml) calls it daily, and when a person runs it
by hand. None passes an input, as [Callers](../references/Callers.md) shows.

---

## 🔧 The Jobs

### Issue Status

The `status` job reads the event that started it, and sets the status label of each issue that
event touches. It reads issues and pull requests through the API, and on a release the Git history.
It writes nothing but issue labels and its run summary: it posts no comment and creates no label.
Each status it sets takes the place of every other label that starts with `status-prefix`, such as
the one triage set. So an issue carries one at a time. This page names each label by its default,
which a caller can change through the inputs below.

| Event                                                                                               | What the job does                                                                                                                                                                                                  |
| :-------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A pull request opened, reopened or marked ready, while open for review                              | Gives each open issue here that it closes `status: needs review`                                                                                                                                                   |
| A pull request opened or reopened as a draft, made a draft, or closed without merging               | Gives each open issue here that it closes `status: in progress`, unless another pull request open for review closes it too                                                                                         |
| A pull request merged                                                                               | Changes nothing: the issues it closes close too, and each one's own closed event sets its label                                                                                                                    |
| An issue closed as completed by a change merged here                                                | Gives it `status: awaiting release` in place of every other status label, a hold included                                                                                                                          |
| An issue closed as completed by hand, with no commit or pull request                                | Takes off every status label, a hold included, since the work is done and no release here ships it                                                                                                                 |
| An issue closed as completed any other way                                                          | Changes nothing, since no release here ships the change: a project's workflow, or a change from another repository, closed it                                                                                      |
| An issue closed for any other reason, such as not planned or a duplicate                            | Takes off every status label, a hold included, since no pull request will finish it                                                                                                                                |
| A close a workflow makes with its own token, such as Stale's or a question's                        | Nothing: that close starts no run, so the issue keeps its status labels                                                                                                                                            |
| An issue reopened                                                                                   | Takes off `status: awaiting release`, since its work goes on. Where an open pull request closes it, gives it the status the catch-up below would. Else, with no status label left, gives it `status: needs triage` |
| A full release published, a pre-release turned into one, or a tag pushed whose release is published | Takes every status label off each closed issue carrying `status: awaiting release` whose closing commit the tag holds                                                                                              |
| A prerelease, or a tag whose release is a draft or missing                                          | Changes nothing: a prerelease ships nothing, and a draft or missing release is not published yet                                                                                                                   |
| A release published or a tag pushed, with `release-label` empty                                     | Changes nothing: no issue waits for a release                                                                                                                                                                      |
| The schedule, or a person running the ⏰ Schedule caller by hand                                    | Runs the catch-up below                                                                                                                                                                                            |

On any other event or action, such as a push to a branch, the job is skipped. Where it acts but
has nothing to change, it passes, marked ➖, and its summary says why. It works by these rules:

- **Only open issues here count.** On a pull request's event and in the catch-up, the job leaves
  alone an issue that is closed, or that lives in another repository.
- **One pull request open for review is enough.** The job reads every other open pull request too,
  so one open for review keeps an issue in review while another that closes it turns draft or
  closes.
- **A person's hold stands until the work ends.** An issue marked `status: blocked` or
  `status: on hold` keeps its status labels as they are, and the summary lists it under
  **Kept by hand**. A reopen still takes `status: awaiting release` off, since no release waits to
  ship an open issue. A close by a change merged here, or as not planned, as a duplicate or by hand,
  ends the work and the hold with it. A change merged here closing it means the work is done, so it
  takes `status: awaiting release` in place of every other status label. A close as not planned, as
  a duplicate or by hand leaves nothing to wait for, so every status label comes off, unless a
  workflow made it with its own token, which starts no run.
- **Only a change made here waits for a release here.** An issue's closing commit is the merge
  commit of the pull request, or the commit, that closed it. An issue that a change from another
  repository closed keeps its labels, since no release here ships that change.

**The catch-up.** On the schedule, the job reads every open pull request and the open issues here
that each one closes. It gives each such issue the status its pull requests would set:
`status: needs review` while one is open for review, else `status: in progress`. That sets the
issues a read-only run left alone, such as a fork's. Then it reads each open issue carrying
`status: needs review`. One that no open pull request closes any more goes back to
`status: in progress`, as after its pull request closes unmerged. That covers a pull request that
closed in a run that could not write, or that dropped its closing keyword. In a repository with
pull requests turned off, the catch-up changes nothing and says so.

**A release takes the label off what it ships.** On a published full release, the job's first step
checks out the history. The job then lists the closed issues carrying `status: awaiting release`,
and finds the commit that closed each one. It asks Git whether the release's tag holds that commit.
Each issue whose closing commit the tag holds loses every status label, unless a hold keeps it.
Any other keeps its label for a later release. A prerelease ships nothing, so the job changes
nothing on one. With `release-label` empty, no issue waits for a release, so the job ends before it
lists any issue, and changes nothing. When you take a fix back before its release, reopen its
issue. The job asks only whether the tag holds the commit that closed it, not whether a later one
undid it.

**A pushed version tag can stand in for its release.** When the
[Release](../distribution/Release.md) workflow publishes a release at once, as its tag is
pushed, that publishing starts no run. So the job acts on the tag push too. It looks up the tag's
release, and handles a published full release as above. While the release is a draft or missing,
the job changes nothing, and says that publishing it runs the job again.

**So each release runs it.** A repository calls it on both events from 🏷️ Release Tag, the caller of
the Release workflow, and on neither from any other caller. Its calling job there runs after the
release job, so a release that job publishes at once is published before this job looks it up. A
draft a person publishes later runs the job on its own release events. A full release sends
`published` and `released`, whose runs go one at a time, and the second finds nothing left to take
off. A pre-release sends `published` alone, and a pre-release turned into a full release sends
`released` alone, which is why the caller names both.
[Cutting A Release](../distribution/Versioning-&-Rollout.md#-cutting-a-release) sets out how this
repository publishes one.

**Forks, Dependabot and promotions.** A pull request from a fork starts a run with a read-only
token, so the job sets no label. It leaves a notice and passes, and the catch-up sets the status of
the issues the pull request closes. The job handles a pull request from Dependabot, and a
promotion, as any other.

**When it warns or fails.** A label the job should add that the repository lacks stays off the
issue with a warning. The job then passes, marked ⚠️. Only a `404` from its lookup means the label
is missing: any other failed lookup fails the job, as below.

It fails, marked ❌, when:

- **`status-prefix` is empty.** Every label starts with an empty prefix, so each would count as a
  status label. The job stops before any call.
- **`review-label` is empty.** Every open issue would count as in review, so the catch-up would
  change its status. The job stops before any call.
- **A call to GitHub fails.** A `404` is no failure where the job takes off a label already gone, as
  when two runs take it off at once. Nor is one for a label the repository lacks, which warns as
  above, or for a tag that has no release.
- **The step meets an error it did not expect**, such as an answer it cannot read.
- **Checking out the history fails**, on a full release or a tag push. The job then changes no
  label.

**The run summary.** Its heading gives the outcome after `Issue status:`. ✅ means the run changed a
label, ⚠️ that a label was missing, ➖ that it changed none, and ❌ that it failed. A line below says
what the event asks for, and why nothing changed when nothing did. Then come the event and what the
run read, such as the pull request and how many open issues here it closes. On a release, these
lines count the closed issues carrying `status: awaiting release`, and those the release ships. On
a reopened issue, they name the open pull requests that close it. Then, where they apply:

- **Kept by hand** lists each issue a hold kept as it was, but for `status: awaiting release`,
  which a reopen takes off.
- **Missing label** names each label the repository lacks, and the issues left without it.
- **Changes** is a table of each issue whose labels changed, from what to what, and why: the pull
  request, commit or release behind it.

An issue that had its label already is no change. A run that stops on a failed call still lists
what it changed, and marks the issue that call left half changed. A list stops at 50 entries, and
the log holds every one, with each label the run put on or took off. A label's name, a tag or
another repository's name cannot add a link, an HTML tag or a mention to the summary. Each shows as
code, or with its Markdown escaped. A failed checkout skips the step that writes the summary, so a
last step writes one that says so.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`. Each names a label, or the start
every status label shares. `status-prefix` also names three labels no input holds: followed by
`blocked` or `on hold`, the two holds, and by `needs triage`, the one a reopened issue may take. A
label the job adds must already exist, since it creates none. It reads no configuration file.

<!-- generated by tests/doc_blocks.py from issue-status.yml: inputs -->

| Input            | Type   | Default                    | Description                                                                                                                                         |
| :--------------- | :----- | :------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------- |
| `review-label`   | string | `status: needs review`     | The label of an issue whose pull request is open and waiting for review. Empty fails the job, since every open issue would then count as in review. |
| `progress-label` | string | `status: in progress`      | The label of an issue someone is working on. Empty sets none.                                                                                       |
| `release-label`  | string | `status: awaiting release` | The label of a closed issue whose fix merged but has not shipped. Empty sets none, and a release then changes no label.                             |
| `status-prefix`  | string | `'status: '`               | The prefix every status label shares; an issue carries one at a time. Empty fails the job, since every label would count.                           |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from issue-status.yml: outputs -->

It sets no outputs.

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows, and the calling job grants the same. Its checkout
sets `persist-credentials: false`, so no later step reuses the token in Git, as
[Tokens & Permissions][tokens] sets out.

A run that a pull request from a fork starts holds a read-only token, whatever the caller grants,
as [Pull Requests From Forks][forks] sets out. The job takes a pull request whose head is in
another repository as a fork's, and makes no call. It leaves a notice and passes, and the daily
catch-up sets the issues' status. One that Dependabot starts holds what the calling job grants, as
GitHub's page _Troubleshooting Dependabot on GitHub Actions_ explains. So the job labels the issues
Dependabot's pull request closes as for any other.

<!-- generated by tests/doc_blocks.py from issue-status.yml: jobs -->

| Job          | ID       | Asks for                                                                                                                                                                                                      |
| :----------- | :------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Issue status | `status` | `contents: read`: read the commit that closed an issue, and the history a release holds<br />`issues: write`: set each issue's status label<br />`pull-requests: read`: read the issues a pull request closes |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its 🔔 Tracking, 🏷️ Release Tag and ⏰ Schedule callers, on the events
[Callers](../references/Callers.md) shows. Each calls it at a release's version tag, as
[Pinning A Release][pinning] sets out. It needs no input. This is the calling job, and its name is
the first half of the check's name: `issue-status`, then the job's own, `Issue status`. In
🏷️ Release Tag, the calling job also lists `release` under `needs:`, so it runs after the release
job, as [The Jobs](#-the-jobs) explains.

<!-- generated by tests/doc_blocks.py from issue-status.yml: calling-job -->

```yaml
jobs:
  issue-status:
    name: issue-status
    permissions:
      contents: read # read the commit that closed an issue, and the history a release holds
      issues: write # set each issue's status label
      pull-requests: read # read the issues a pull request closes
    uses: tannergolden/.github/.github/workflows/issue-status.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                                               | Because                                                                                                                                                         | Do this                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| :----------------------------------------------------------------------------------------------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `status-prefix must not be empty: every label starts with it, so each would count as a status label.`                                      | The caller passed an empty `status-prefix`, so the job stopped before any call, and failed                                                                      | Leave `status-prefix` out, or pass the start every status label shares                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `review-label must not be empty: with no label to go by, every open issue would count as in review.`                                       | The caller passed an empty `review-label`, so the job stopped before any call, and failed                                                                       | Leave `review-label` out, or pass the label an issue in review carries                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `The label '<label>' does not exist here, so none was added.`, or `Missing label: <label> does not exist here, so <issues> did not get it` | The repository lacks the label, so each issue listed went without it. The job passes, marked ⚠️                                                                 | Create the label: the [settings workflow](Repository-Settings-Workflow.md) creates each shared label a repository lacks. Then put it on each issue the summary lists                                                                                                                                                                                                                                                                                                                          |
| `❌ Issue status: could not finish`, with `The call <call> failed: <error>`                                                                | GitHub answered a call with an error other than a `404` the job expects. The log ends with `gh api <call> failed: <error>`                                      | Read the error, then run the job again, unless the issue has closed or reopened since: that event's own run set its label. The **Changes** table lists what the run changed before it failed, and marks the issue it left half changed. If the second run changes nothing, set the label by hand on that issue                                                                                                                                                                                |
| `❌ Issue status: could not finish`, with `The step stopped on an error: <error>`                                                          | The step met an error it did not expect, such as an answer it could not read                                                                                    | Read the traceback in the step's log                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `Checking out the history failed, so no issue's status was changed; that step's log says why.`                                             | On a full release or a tag push, the Check out the history step failed, so the job changed no label                                                             | Read that step's log, fix the cause, and run the job again                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `This run's token is read-only, as for a fork, so the issues' labels stay.`                                                                | A pull request from a fork started the run, and its token cannot set a label. The job passes                                                                    | Nothing: the daily catch-up sets the status of the issues it closes while it is open                                                                                                                                                                                                                                                                                                                                                                                                          |
| `It closes no open issue here.`                                                                                                            | The pull request names no open issue in this repository as one it closes. Or it goes into a branch other than the default one, where GitHub ignores the keyword | Add a keyword for each issue it closes to its description, such as `Closes: #123`, as [The Title & Body][title-body] sets. The next event on it, or the catch-up, sets their status. For a hotfix into `Release`, close each issue it fixes by hand once its release is published, as [Cutting A Release](../distribution/Versioning-&-Rollout.md#-cutting-a-release) sets out. A pull request stacked on another needs nothing more: its keyword counts once it goes into the default branch |
| `Kept by hand: <issues>: a person marked each one, so its status labels stay`                                                              | Each carries `status: blocked` or `status: on hold`, so the job kept every status label except the release label on a reopen                                    | Take the mark off once the work resumes. The next event, or the catch-up, then sets its status                                                                                                                                                                                                                                                                                                                                                                                                |
| `not closed by a change here, labels kept`                                                                                                 | The issue closed as completed, but by a project's workflow or by a change from another repository, which no release here ships                                  | Take off any status label that no longer holds, as [Status & Lifecycle][status-lifecycle] sets. The job leaves them to you                                                                                                                                                                                                                                                                                                                                                                    |
| `no published release yet, labels kept`                                                                                                    | A version tag was pushed, and its release is a draft, or there is none                                                                                          | Publish the release, as [Cutting A Release](../distribution/Versioning-&-Rollout.md#-cutting-a-release) sets out, which runs the job again                                                                                                                                                                                                                                                                                                                                                    |
| `a prerelease, labels kept`                                                                                                                | The release is a prerelease, which ships nothing                                                                                                                | Nothing: the full release that holds the fix takes the label off                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `no release label, labels kept`                                                                                                            | The caller passed an empty `release-label`, so no issue waits for a release, and the job changed no label                                                       | Nothing, if the repository marks no issue as awaiting a release. Else pass that label, or leave `release-label` out for `status: awaiting release`                                                                                                                                                                                                                                                                                                                                            |
| `Shipped in it: <k> of them, by their closing commit`, and an issue still carries `status: awaiting release`                               | The tag does not hold the commit that closed that issue, as for a fix merged after the tag                                                                      | Wait for a release that holds the fix, which takes the label off                                                                                                                                                                                                                                                                                                                                                                                                                              |
| The job shows as skipped                                                                                                                   | The caller ran it on an event or action it does not act on, such as a pull request's `synchronize`                                                              | Call it only on the events [The Jobs](#-the-jobs) lists, as the callers in [Callers](../references/Callers.md) do                                                                                                                                                                                                                                                                                                                                                                             |

---

## 🔗 See Also

- [Repository Labels][labels]: each status label, what it means, and who applies which.
- [Pull Requests & Code Reviews][title-body]: how a pull request links the issues it closes.
- [Universal Workflows][universal]: why this workflow keeps its own file, and how a repository calls
  and pins it.
- [Versioning & Rollout](../distribution/Versioning-&-Rollout.md): how a release of this repository
  is cut and published.
- [Repository Settings Workflow](Repository-Settings-Workflow.md): how the shared labels reach
  every repository.
- [Callers](../references/Callers.md): which of this repository's callers run it, and what each
  grants.
- [Documentation](../README.md): every page about what this repository provides.

[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[who-applies]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#-who-applies-which
[status-lifecycle]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#status--lifecycle
[title-body]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-the-title--body
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks
[tokens]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#tokens--permissions

---

<div align="center">

**Each issue tells where its fix stands, until a release ships it.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
