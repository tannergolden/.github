<!--
title: '📝 RELEASE DRAFT'
description: 'How the Release Draft workflow turns a merged promotion or hotfix into a draft release: the version it gets, how its notes are written and grouped, what it refuses and what its run summary shows. Read it when a release does not open, or before you call the workflow.'
type: reference
keywords: [draft release, release notes, release candidate, hotfix, promotion, version tag, changelog, release.yml]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📝 RELEASE DRAFT

<a name="top"></a>

**Opens the draft of each release, with its version and its notes, as soon as its changes merge.**

_Nobody works out a version or writes a list of changes by hand._

</div>

---

## 💡 What It Does

[`release-draft.yml`](../../.github/workflows/release-draft.yml) holds one job, **Release draft**. It
runs on a push to `prerelease-branch` or `release-branch`, which is what merging a promotion or a
hotfix leaves. It counts the version, writes the notes, and opens a draft release that holds both.

Only people who can write to the repository see a draft. Nothing is tagged yet, so a build that
fails later publishes nothing and uses up no version. [Release Publish](Release-Publish.md) signs the
tag and publishes the draft.

This repository's [🚀 Release](../../.github/workflows/.github-release.yml) caller calls it. Releases
run one at a time there, on either branch, since each version is counted from the tags before it.

A read that GitHub leaves unanswered, or answers with a `5xx`, is tried again after 10 seconds, then
after 30, to ride out a brief outage. A call that writes is never made twice.

---

## 🔢 The Version

The job counts as [Next Version](Pull-Request-Triage.md#-next-version) sets out, with the same
script, so the draft gets the version the pull request's note gave:

- **A push to `prerelease-branch`** opens a candidate, such as `v1.4.0-rc.1`, marked as a
  pre-release.
- **A promotion into `release-branch`** opens the full release of the candidate it holds.
- **A hotfix** opens the next free patch.
- **A merge that changes nothing that ships** opens nothing, and the job passes.

It counts by the release branch as the merge left it. So a hotfix that merges while an earlier
release still waits in line does not hold that one up. An earlier release that failed is passed over,
and the next merge takes its changes out with its own. Where a later tag holds the commit already,
its changes are out, and the job opens nothing.

---

## 🗒️ The Notes

The notes list each change with its author and its pull request, in the form GitHub gives its own.
Promotions and back-merges are left out, since the changes they carry are listed already. A link to
the full changelog ends them. Where the list starts depends on the release:

- **A full release or a hotfix** lists each change since the last full release, whatever its
  candidates listed before it.
- **A candidate** lists what is new since the candidate before it, so somebody who tried that one
  sees what to try now. The first candidate after a full release starts at that release. A candidate
  that was tagged but never published is passed over, since nobody read its notes.

GitHub can write such notes itself, but it starts them all at the release before, a candidate too.
The notes of a full release would then list nothing its last candidate held.

The version still counts every change since the last full release, and the run's summary gives both
numbers.

### Groups

The groups come from the repository's own `.github/release.yml`, the file GitHub sorts its notes by:

- **A change goes in the first group** whose `labels` holds one of its labels, or holds `*`.
- **A group's own `exclude`** passes on a change with one of those labels, or by one of those
  authors, to the groups after it.
- **A change no group takes** is left out, such as one to tests alone in this repository.
- **The file's `exclude`** leaves out changes by label or by author.
- **Without the file**, the notes are one list.

A repository copies [`release.yml`](../../.github/release.yml) from this one. The [shared
labels][labels] it sorts by are the same in both.

### Files

A full release ships what its candidate shipped, so nobody gets a file that was never tried. The job
copies the candidate's files onto the draft, and `build` is `false`. A candidate and a hotfix have
none yet, so there `build` is `true`, and the repository's own job makes them, as
[A Project That Builds Or Deploys](Release-Publish.md#-a-project-that-builds-or-deploys) shows.

Files that go into a candidate hold the release's version, such as `1.4.0`, and never `-rc.1`. That
is what the `version` output gives.

### Runs Started Again

A run started again brings its draft up to date, and makes no second one. Notes a person has changed
in the draft are left as they are, and so is a release that is published, whose files are not built
again.

The first line of the notes, which GitHub doesn't show, holds the commit they are for. Where a
release failed and a later merge gets the same version, the job takes over the draft: it deletes the
files of the earlier commit and writes the notes again, but for those a person has changed. Without
that line, the job can't tell, so it leaves the whole draft to you.

---

## 🎛️ Inputs & Outputs

<!-- generated by tests/doc_blocks.py from release-draft.yml: inputs -->

| Input                 | Type   | Default                                       | Description                                                                                                                        |
| :-------------------- | :----- | :-------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------- |
| `long-lived-branches` | string | `Experimental, Development, Preview, Release` | Comma-separated branches whose pull requests, from this repository, are promotions: the changes they carry count, and they do not. |
| `prerelease-branch`   | string | `Preview`                                     | The branch release candidates are tagged on.                                                                                       |
| `release-branch`      | string | `Release`                                     | The branch full releases are tagged on, and hotfixes merge into.                                                                   |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from release-draft.yml: outputs -->

- `tag`: The tag the release gets, such as v1.4.0-rc.1. Empty where the merge leads to no release, so the caller's later jobs have nothing to do.
- `version`: The version a build writes into its files, such as 1.4.0. A candidate's has no -rc.N, since its files ship as the release's.
- `prerelease`: Whether the release is a candidate, true or false. Empty where the tag is.
- `previous-tag`: The tag of the full release before it, empty before a first one.
- `release-id`: The number GitHub's API knows the draft by.
- `build`: Whether the caller has files to build, true or false: true for a candidate and a hotfix, and false for the release a candidate became, whose files are on the draft already, and for one that is out. Empty where the tag is.

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows, and the calling job grants the same. Its checkout
keeps no credentials.

<!-- generated by tests/doc_blocks.py from release-draft.yml: jobs -->

| Job           | ID      | Asks for                                                                                                                                                                       |
| :------------ | :------ | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Release draft | `draft` | `contents: write`: open the draft release, and read the tags and the commits it holds<br />`pull-requests: read`: read the merged pull requests, their labels and who set them |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from a caller of its own, on pushes to the two branches, at a release's version
tag, as [Pinning A Release][pinning] sets out. It needs no input. Give the caller a `concurrency`
group with `queue: max`, as [`.github-release.yml`](../../.github/workflows/.github-release.yml)
shows. Without the key, GitHub keeps only the newest of the runs that wait, and drops a release.

<!-- generated by tests/doc_blocks.py from release-draft.yml: calling-job -->

```yaml
jobs:
  release-draft:
    name: release-draft
    permissions:
      contents: write # open the draft release, and read the tags and the commits it holds
      pull-requests: read # read the merged pull requests, their labels and who set them
    uses: tannergolden/.github/.github/workflows/release-draft.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                          | Because                                                                                           | Do this                                                                                                         |
| :-------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------ | :-------------------------------------------------------------------------------------------------------------- |
| `➖ Release draft: nothing to release`                                                                                | The merge holds only changes labeled `semver: none`, or a later tag holds it already              | Nothing. The summary says which                                                                                 |
| `The promotion into <branch> was squashed, …`                                                                         | A squash leaves the branch without the commits it promoted, which later versions are counted from | Open the promotion again, and merge it with **Create a merge commit**                                           |
| `It lacks a hotfix <branch> holds: <title>. …`, `The latest commit of <branch> is no release candidate, …` and others | The pull request had to wait, and merged all the same                                             | Do what [Pull Request Triage](Pull-Request-Triage.md#-troubleshooting) says for that message, and promote again |
| `<file> could not be copied from <candidate>: <error>`, `<file> arrived damaged from <candidate>, …`                  | GitHub's API failed, or cut the file short                                                        | Run the job again                                                                                               |
| `<n> drafts name <tag>, and only one can be published. …`                                                             | Someone made another draft of that name by hand                                                   | Keep the one that holds the right files, delete the others, then run the job again                              |
| `The draft could not be written: <error>`                                                                             | GitHub refused the draft, or its API failed                                                       | Follow the error, then run the job again                                                                        |
| `.github/release.yml cannot be read, so nothing was drafted: <reason>`                                                | The file is not valid YAML, or is not laid out as GitHub's release notes are                      | Correct the file on the development branch, and promote the fix                                                 |

[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release

---

<div align="center">

**A release starts with the merge that made it.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
