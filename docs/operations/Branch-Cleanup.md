<!--
title: '✂️ BRANCH CLEANUP'
description: 'How the Branch Cleanup workflow deletes the branch of a pull request closed without merging: which branches it keeps, what it reads, when it warns or fails, and what its summary shows. Read it when a branch-cleanup check fails or warns, when a branch you expected gone stays, or before you call the workflow or change it.'
type: reference
keywords: [branch cleanup, delete branch, closed pull request, unmerged branch, long-lived branches, stacked pull requests, restore branch, automatically delete head branches]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# ✂️ BRANCH CLEANUP

<a name="top"></a>

**Deletes the branch of a pull request closed without merging, once nothing else uses it.**

_If the work returns, the pull request can restore its branch._

</div>

---

## 💡 What It Does

Branch Cleanup, [`branch-cleanup.yml`](../../.github/workflows/branch-cleanup.yml), deletes the
[topic branch][topic] of a pull request closed without merging, as
[Keeping Branches Clean][keeping] sets. It holds the **Branch cleanup** job, which runs only when a
pull request closes. No group of shared jobs runs on that event, so the job keeps a file of its
own, as [Grouping Shared Jobs By Event][grouping] sets out.

A merged branch is not the job's to delete. The repository's **Automatically delete head branches**
setting removes a topic branch once it merges, as [Merging & Commits][merging] sets. The job also
keeps each branch that something else still needs, such as a [long-lived branch][long-lived], and
its summary says why.

Of this repository's callers, only
[🏁 Pull Request Closed](../../.github/workflows/.github-pull-request-closed.yml) calls it, on
`pull_request` `closed`. It passes no input, so every default holds, as
[Callers](../references/Callers.md) shows.

---

## 🔧 The Jobs

### Branch Cleanup

Its step, **Delete the unmerged branch**, reads the event: the pull request's number, its head
branch and commit, the repository that holds that branch, and whether it merged. It also reads who
closed the pull request, and the repository's default branch. Through the API, it reads only the
repository's open pull requests and the commit the branch points to. It writes nothing but the
deletion and its run summary.

Every closed pull request runs the job, merged or not, so its check passes rather than shows as
skipped. On any other event, the job is skipped. In two cases GitHub starts no run, so the branch
stays:

- **The pull request conflicts with its base as it closes.** Delete its branch by hand, with
  **Delete branch** on the pull request.
- **A workflow run closes it with its own token.** That is how the Stale job of
  [Daily Upkeep](Daily-Upkeep.md#stale) closes a pull request that waited on its author, and
  [Keeping Branches Clean][keeping] lets the branch of one closed as stale stay. Its author can
  reopen the pull request and carry on.

The step works through these rules in order, and the first that applies ends the job. Each leaves
the branch where it is, and names its outcome in the summary's heading:

1. **A fork's branch stays**, merged or not, as `a fork's branch, left alone`. It lives in the fork,
   which this run cannot change. A branch whose fork was deleted counts as one too, and the summary
   says it lives in `a deleted fork`.
2. **A long-lived branch stays**, merged or not, as `long-lived branch, kept`, when
   `long-lived-branches` names it.
3. **The default branch stays**, merged or not, as `default branch, kept`, whatever its name.
4. **A merged branch is left to the repository's setting**, as `merged, left to GitHub`. Where
   **Automatically delete head branches** is off, the branch stays.
5. **A Dependabot-closed pull request's branch is left to Dependabot**, as `left to Dependabot`,
   since Dependabot deletes the branches of the pull requests it closes itself. The job goes by who
   closed the pull request, so a Dependabot pull request that a person closes is judged like any
   other.
6. **A branch an open pull request uses stays**, as `in use, kept`. It is the base of an open pull
   request, such as one [stacked on it][stacking], or the head of an open pull request from this
   repository. The closed pull request counts too, if it is reopened before the job lists the open
   ones.

Then the step looks the branch up:

- **A branch already gone passes**, as `already gone`: the lookup answered 404.
- **A branch that has moved stays**, as `moved, kept`: it points at a commit other than the one the
  pull request closed at.
- **Any other branch is deleted**, and the heading says `deleted <branch>`. If the work returns,
  restore the branch from the pull request.

Only a 404 says a branch is gone, so the job fails on any other failed lookup, as `lookup failed`.
A deletion can fail too:

- **It finds the branch gone** when GitHub answers 404, or 422 with `Reference does not exist`. The
  job passes, as `already gone`.
- **GitHub refuses it** with any other 422. The branch stays, and the job passes with a warning, as
  `deletion refused, kept`.
- **Any other failure**, such as a 403 or a 502, fails the job, as `deletion failed`.

The job also fails, as `could not finish`, when listing the open pull requests fails, and the
summary names the call. A failed listing, lookup or deletion prints an `::error` titled
`Branch cleanup`, and a refusal a `::warning`, each with GitHub's answer.
[Troubleshooting](#-troubleshooting) says what to do about each.

On a promotion, the head is a long-lived branch, so it shows as `long-lived branch, kept`, merged or
not. The rulesets keep GitHub's automatic deletion from removing a tier, such as `Preview`, as
[The Rulesets][rulesets] sets, so the job does not say GitHub removes it. A branch with another
name may have none, and a repository without rulesets has none for any branch. Where no ruleset
holds the head and it is not the default branch, GitHub deletes it when its pull request merges, if
the repository deletes head branches. That pull request can restore it.

The run's summary has a heading with `Branch cleanup:` and the outcome, after an icon: ✅ deleted,
➖ left in place or already gone, ⚠️ GitHub refused the deletion, and ❌ failed. Only ❌ fails the
job. Below the heading, a line says why, as the log does. Where open pull requests use the branch,
it links each one. Then come:

- **Pull request**: its number, linked, and whether it merged or closed without merging.
- **Branch**: its name, the fork that holds it if any, and the first 12 characters of the commit
  the pull request closed at.
- **Closed by**: who closed the pull request, linked to their account, or to its app for a bot.

A branch name shows as code, and so does a login GitHub could not have given. Neither can add a
link, a tag or a mention to the summary.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`, as the table below shows. The job
reads no file from the repository, so no configuration file changes which branches it keeps.

<!-- generated by tests/doc_blocks.py from branch-cleanup.yml: inputs -->

| Input                 | Type   | Default                                                 | Description                                                                                                             |
| :-------------------- | :----- | :------------------------------------------------------ | :---------------------------------------------------------------------------------------------------------------------- |
| `long-lived-branches` | string | `Experimental, Development, Preview, Release, Archived` | Comma-separated branches that are never deleted. Empty for none, though the default branch is never deleted either way. |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from branch-cleanup.yml: outputs -->

It sets no outputs.

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows, and the calling job grants the same. It calls
the API with the run's own token. A run for a pull request from a fork gets a read-only token, as
[Pull Requests From Forks][forks] sets out. The job needs no more there, since it leaves a fork's
branch alone before it calls the API. It stops before the API too when Dependabot closes its own
pull request, so a run Dependabot starts needs no write either.

<!-- generated by tests/doc_blocks.py from branch-cleanup.yml: jobs -->

| Job            | ID        | Asks for                                                                                              |
| :------------- | :-------- | :---------------------------------------------------------------------------------------------------- |
| Branch cleanup | `cleanup` | `contents: write`: delete the branch<br />`pull-requests: read`: find other pull requests that use it |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its 🏁 Pull Request Closed caller, `pull-request-closed.yml`, at a
release's version tag, as [Pinning A Release][pinning] sets out. It needs no input. This is the
calling job, and its name is the first half of the check's name, `branch-cleanup / Branch cleanup`.

<!-- generated by tests/doc_blocks.py from branch-cleanup.yml: calling-job -->

```yaml
jobs:
  branch-cleanup:
    name: branch-cleanup
    permissions:
      contents: write # delete the branch
      pull-requests: read # find other pull requests that use it
    uses: tannergolden/.github/.github/workflows/branch-cleanup.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                   | Because                                                                                                                                                                                              | Do this                                                                                                                                                                                              |
| :--------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `<branch>: looking it up failed: <answer>`     | Looking the branch up failed with an answer other than a 404, the one answer that says it is gone. The job fails, the summary says `lookup failed`, and the branch stays                             | Read GitHub's answer in the error, fix its cause, and run the job again                                                                                                                              |
| `<branch>: deleting it failed: <answer>`       | The deletion failed with an answer other than a 404 or a 422, such as a 403 or a 502, which does not show whether the branch went. The job fails, and the summary says `deletion failed`             | Read GitHub's answer in the error, fix its cause, and run the job again                                                                                                                              |
| `<branch> stays: deleting it failed: <answer>` | GitHub answered the deletion with a 422 other than `Reference does not exist`: it will not delete the branch, and its answer says why. The job passes, and the summary says `deletion refused, kept` | Read why in GitHub's answer. If the repository keeps the branch, add it to the caller's `long-lived-branches`, keeping the branches the default names. Otherwise fix the cause and run the job again |
| `gh api <call> failed: <answer>`               | Listing the repository's open pull requests failed, so the job decided nothing, and the branch stays. The job fails, and the summary says `could not finish` and `The call <call> failed: <answer>`  | Read GitHub's answer in the error, fix its cause, and run the job again                                                                                                                              |
| No run shows, and the branch stays             | The pull request conflicted with its base as it closed, or a workflow run closed it with its own token, as the Stale job does. GitHub starts no run for either                                       | After a conflict, use **Delete branch** on the pull request. Leave the branch of one closed as stale, so its author can carry on                                                                     |
| The job shows as skipped                       | A caller ran it on an event other than a pull request closing                                                                                                                                        | Call it only from the 🏁 Pull Request Closed caller, on `pull_request` `closed`                                                                                                                      |

---

## 🔗 See Also

- [Repository Hygiene][hygiene]: how branches, issues and pull requests are cleaned up.
- [Branching Strategy & Workflow][branching]: the long-lived branches, topic branches, and stacking
  one pull request on another.
- [Repository Settings][settings]: the setting that deletes a branch once it merges.
- [Branch Protection][protection]: the rulesets that block deleting a long-lived branch.
- [Continuous Integration & Delivery][ci]: what a run for a pull request from a fork holds.
- [Universal Workflows][universal]: how a repository calls and pins this workflow.
- [Callers](../references/Callers.md): which of this repository's callers run it, and what each
  grants.
- [Documentation](../README.md): every page about what this repository provides.

[hygiene]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md
[keeping]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#-keeping-branches-clean
[branching]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md
[long-lived]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-the-long-lived-branches
[topic]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-topic-branches
[stacking]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#stacking-on-unmerged-work
[settings]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md
[merging]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md#-merging--commits
[protection]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md
[rulesets]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md#-the-rulesets
[ci]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release

---

<div align="center">

**An unmerged branch goes with its pull request, unless something still needs it.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
