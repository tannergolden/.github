<!--
title: '🔖 PULL REQUEST TRIAGE'
description: 'How the Pull Request Triage workflow sizes and labels each pull request and notes the version each promotion or hotfix leads to: what each job reads, writes and prints, and how to fix what it reports. Read it when a size, type or semver label or a version note looks wrong, or before you call the workflow or change it.'
type: reference
keywords: [size label, semver label, type label, version note, release preview, dependabot alerts, shipped paths, linguist-generated]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🔖 PULL REQUEST TRIAGE

<a name="top"></a>

**Sizes and labels each pull request, and notes the version a promotion or hotfix leads to.**

_Labels the release notes can sort by, and a version settled before anyone tags it._

</div>

---

## 💡 What It Does

Pull Request Triage, [`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml),
holds the jobs that label each pull request and comment on it. They run on the same events, so they
share one file and the Actions list stays short, as [Grouping Shared Jobs By Event][grouping] sets
out. Each job asks for its own permissions and reads its own inputs.

- **Size label** labels a topic branch's pull request by the lines a person reads, as
  [Sizing A Pull Request][sizing] and the [size labels][labels-size] set.
- **Type and semver labels** gives it the `type:` its title names and the one `semver:` label it
  calls for, as [Labeling A Pull Request][labels-pull-request] sets.
- **Release preview** comments on each promotion and hotfix pull request with the version to tag
  once it merges, as [Cutting A Release][cutting] sets. It runs after Type and semver labels,
  whatever that job ended in, so a hotfix's note reads the `semver:` label the run left.

Each job runs on a `pull_request` event, on the schedule, and when a person starts a run by hand.
In this repository, the 🔀 Pull Request and ⏰ Schedule callers call it, and both pass
`shipped-paths`, as [Callers](../references/Callers.md) shows. No ruleset requires its checks, as
[Required Checks](../operations/Repository-Settings-Workflow.md#required-checks) lists. This page
says how each job works, and the standards say why.

---

## 🔧 The Jobs

On a pull request event, each job handles that pull request. A scheduled run, or one a person starts
by hand, works through the open pull requests instead, as each job's section says.

Each job prints its warnings and errors under the title `Pull request size`, `Pull request labels`
or `Release preview`. It writes its own section of the run's summary, a failed call or checkout
included. Text from a title, a branch, a path or a label cannot add a link, a tag or a mention to
the summary. It shows as code, or with its Markdown escaped. A list longer than 50 stops there, and
the log holds every entry.

A label the repository lacks makes a job warn, add the rest and pass, as
[Coping With Every Repository][coping] sets out. Only a `404` from the lookup of a label means the
repository lacks it. Any other failed lookup stops the job, with an error that names the call. A
label another run removed first counts as gone, not as a failure. Other failed calls to GitHub stop
the job, unless its section says otherwise, and its summary keeps what it did before.

### Size Label

Size label lists the files the pull request changes through the API. It counts the lines a person
reads, lines added plus lines removed, and leaves these files out:

- **A lockfile** is any file whose name `lockfiles` lists, in any folder.
- **A generated file** is one that `.gitattributes` marks `linguist-generated`. On a pull request
  event, the job reads the attributes from its checkout, the pull request's merge into its base.
- **A file deleted whole** is left out whatever it holds.

The counted lines pick one of the five labels `size-labels` names, smallest first:

| Counted lines                 | Label                      |
| :---------------------------- | :------------------------- |
| Fewer than `small-at`         | The first in `size-labels` |
| `small-at` or more            | The second                 |
| `medium-at` or more           | The third                  |
| `large-at` or more            | The fourth                 |
| More than `extra-large-above` | The fifth, extra large     |

The job adds that label and removes any other size label the pull request carries. With
`fail-on-extra-large` on, an extra large pull request fails the check, so it is split, as
[Sizing A Pull Request][sizing] asks. The job still sets the label first, where its token may.

- **A promotion is not sized.** A pull request whose head is one of `long-lived-branches`, in this
  repository, carries changes already reviewed. The job passes, sets no label and leaves
  `size-label` empty. A fork's branch with a long-lived branch's name is a topic branch, and is
  sized.
- **Nor is a back-merge.** A pull request whose head is `chore/back-merge-<x>-<y>-<z>`, in this
  repository, brings the release branch's changes, already reviewed, back down after a hotfix, as
  [Hotfixes][hotfixes] sets out. The job passes it as it does a promotion. A fork's branch of that
  name is sized.
- **A pull request from a fork** holds a read-only token. The job reports the label it would set
  and leaves a notice, and the scheduled run sets the label. A pull request from Dependabot is
  sized and labeled at once, as any other.
- **On the schedule**, it sizes every open pull request but promotions and back-merges, a fork's
  included, and never fails on size. The checkout there is the default branch. So for each pull
  request, it fetches the commit that pull request's own run checks out. That is its merge into the
  base, or its head where GitHub keeps no merge. It reads `.gitattributes` from that commit, and
  from the checkout when it can fetch neither, with a notice. With pull requests turned off in the
  repository, it passes and says there are none to size.

Its run summary's heading gives the label and the lines counted. ⚠️ marks a label the repository
lacks or one left to the scheduled run, ➖ a promotion or a back-merge, and ❌ a failure. Below it,
the summary names the pull request and gives the lines counted and the files that hold them. It
gives the lines left out by kind, the thresholds, and what the job did to the label. A collapsed
table lists each file left out, with why and its lines. A scheduled run's summary counts the pull
requests sized and relabeled. It names the promotions and back-merges it passed over, and any pull
request it could not fetch. A row for each pull request gives its counted lines, the lines left out
and its label.

### Type And Semver Labels

Type and semver labels reads the pull request's title, description and labels. From a Conventional
Commits title, it sets these labels, and removes any other `semver:` label:

- **The type label** `type-labels` pairs with the title's type. A type the list leaves out adds
  none. [Discussion Posts](../operations/Discussion-Posts.md#discussion-posts) reads the security
  label as `type: security` alone, a name no input changes. So with `security` paired with another
  label, a release post gives a pull request that carries it no security urgency.
- **One `semver:` label**, by the first row below that holds.

| The pull request                                                                                                                                          | Takes           |
| :-------------------------------------------------------------------------------------------------------------------------------------------------------- | :-------------- |
| Has a `!` before its title's colon, or a description line that starts `BREAKING CHANGE:` or `BREAKING-CHANGE:`, its text on the same line after one space | `semver: major` |
| Has a `feat` title, or carries `type: deprecation` or takes it from an issue                                                                              | `semver: minor` |
| Has a title whose type `no-release-types` names, and changes no file `shipped-paths` matches                                                              | `semver: none`  |
| Has any other title, a `no-release-types` one that changes such a file included                                                                           | `semver: patch` |

The description is read as [Conventional Commits](Pull-Request-Checks.md#conventional-commits)
reads it, so a footer in an HTML comment or a code fence counts for nothing.

A title that is not a Conventional Commit gets no label. The job changes nothing, leaves a notice
and passes, and [Conventional Commits](Pull-Request-Checks.md#conventional-commits) says what is
wrong.

`shipped-paths` names what the repository ships, so a `docs`, `test` or `ci` title cannot hold back
a release. The job reads the files the pull request changes only for such a title, and only when
`shipped-paths` is set. A pattern's `*` matches across folders too, and a renamed file counts by its
previous path as well. When the files cannot be read, the job warns and takes the pull request to
ship one.

It also adds labels from places a title cannot show:

- **The issues it closes.** It takes each label `inherited-labels` names from the issues the pull
  request closes in this repository. An entry that ends in a colon, such as `area:`, takes every
  label that starts with it. That is how `type: accessibility` reaches a pull request. When the
  issues cannot be read, the job warns and takes no label from them. A label taken from an issue
  the pull request no longer closes stays until a person removes it.
- **Dependabot's alerts.** A pull request Dependabot opens takes the label `type-labels` pairs with
  `security` when it fixes a Dependabot alert. The job reads the packages and versions it moves from
  the metadata Dependabot writes in each commit message. Where that gives no version for a package,
  it reads one from a `bump <package> from <version> to <version>` title. It reads the
  repository's open and fixed alerts once a run.

A Dependabot pull request fixes an alert by either of these rules:

- **While open**, it moves a package to the first version an open alert names as fixed, a leading
  `v` aside.
- **Once merged**, an alert for a package it moves was fixed within a day after the merge.

With Dependabot alerts off, or unreadable, the job warns and labels no Dependabot pull request as a
security fix. When a pull request's commits cannot be read, it warns and goes by the title alone.

- **A changed title swaps the type label.** The job removes the type label of every other title
  type. So the previous title's label goes even when the run that saw the edit could not write. The
  security label and each label `inherited-labels` names stay, since an issue, an alert or the
  author can set them too. Each of those goes only on the edit that changes the title away from its
  type.
- **A promotion takes only the label `promotion-label` names**, which keeps it out of the release
  notes, since the pull requests it carries are labeled already. It gains no type or `semver:`
  label, and loses none. A fork's branch with a long-lived branch's name is labeled by its title.
  A back-merge, from `chore/back-merge-<x>-<y>-<z>` in this repository, takes that label the same
  way, so the hotfix it brings back stays out of the next release's notes. A fork's branch of that
  name is labeled by its title. Discussion Posts knows a promotion by `type: release` alone, a name
  no input changes. So with another label, or none, a release post and the monthly summary count
  each promotion as a change.
- **A pull request from a fork** holds a read-only token. The job lists the changes it would make
  and leaves a notice, and the scheduled run makes them. A pull request from Dependabot is labeled
  at once.
- **On the schedule**, it labels every open pull request, a fork's included, and every one merged
  since the date of the latest full release's commit. So the next release's notes sort them all,
  one merged after that commit but before the release was published included, once this run has
  passed since the last merge. It reads a merged
  pull request's issues only when its description names one after a closing keyword, such as
  `closes`. With no full release yet, every merged pull request counts. When the latest full
  release or its commit cannot be read, the job warns and labels only the open ones. With pull
  requests turned off in the repository, it passes and says there are none to label.

The 🔀 Pull Request caller also runs on an edit and on a label change, as
[Calling The Universal Workflows][calling] sets. So a retitle, or `type: deprecation` added by hand,
relabels the pull request at once.

Its run summary's heading counts the labels added and removed, or says they were right already. ⚠️
marks a label the repository lacks, a warning, a title that is no Conventional Commit, or changes
left to the scheduled run. Below it come the title as the job read it, how it parsed it, and the
`semver:` label with the rule that set it. Then the type label, the labels from closing issues, and
for Dependabot whether it fixes an alert. A list gives each change, or each change a read-only run
leaves, and the labels the pull request ends with. A scheduled run's summary counts the open and
merged pull requests it checked, and names the release it counted from. A row for each gives its
changes and its labels. The summary ends with each warning the run printed. A
warning about a read that failed ends with the error GitHub gave.

### Release Preview

Release preview comments on each promotion and hotfix pull request with the version to tag once it
merges, and the commands that tag it. It works the version out with
[`release-version.py`](../../.github/scripts/release-version.py), the script the release workflow
checks each tag with. It runs the copy at the commit the run took this workflow from, which GitHub
names in `job.workflow_sha`. So the note follows that commit's check, save for a draft release,
which it cannot see.

It writes a note on these pull requests, and on no other:

| Pull request                                                   | Leads to                     | Tagged on           |
| :------------------------------------------------------------- | :--------------------------- | :------------------ |
| From `development-branch` into `prerelease-branch`             | A release candidate          | `prerelease-branch` |
| From `prerelease-branch` into `release-branch`                 | A release                    | `release-branch`    |
| From any other branch of this repository into `release-branch` | A patch release, as a hotfix | `release-branch`    |

A pull request from a fork gets no note, whatever its branches. Dependabot's pull request into the
development branch is a topic pull request, so it gets none either. With `prerelease-branch` and
`release-branch` naming one branch, or where `prerelease-branch` does not exist, no pull request
counts as a hotfix. With either empty, no pull request gets a note. On a pull request event, the job
reads the branches from the event first. For a pull request they give no note, it ends there, before
it checks out the repository or looks for the script, and its summary says why. One whose base just
moved off `prerelease-branch` or `release-branch` goes on, so a note it had can say it no longer
applies.

Where the caller of [Release](Release.md#-calling-it) turns `allow-prerelease` off, the note on a
promotion into `prerelease-branch` still proposes a candidate, which Release refuses. So leave that
tag out.

The job reads the version tags from the checkout, and which of them have a release through the API.
The previous release is the highest version tag with a published release, candidates aside. A
promotion counts each commit since then by the `semver:` label of the pull request that
merged it. Where no pull request did, or it carries none, the commit counts by its own
message, and a title type `no-release-types` names counts as nothing, as the release workflow
counts it. A commit no pull request merged that changes a file `shipped-paths` matches counts as at
least a patch, whatever its title, as the pull request's label would. A hotfix counts as one change,
by its own labels and title.

The note steps up from the highest version tag, candidates aside. It takes the smallest step that
moves as far from the previous release as the changes call for, and reaches the version of any
candidate already released, as [Version Numbers][version-numbers] sets. A candidate counts on from
the last candidate of that version, a refused one included. A hotfix takes the next free patch, the
next patch with no released candidate, as [Releases & Versioning][releases] sets. A version with one
must ship that candidate's code. With only candidates tagged, or none, the next version is `0.1.0`,
or `1.0.0` once a candidate of it is released, as [Initial Development][initial] sets.

The note takes one of these headings:

| Heading                             | When                                                                                                            | It says                                                                                                                                                          |
| :---------------------------------- | :-------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Next version: <tag>`               | A version passes the release check                                                                              | What the merge makes, and the commands that tag the commit it leaves and push the tag                                                                            |
| `Hold: merge the hotfix back first` | A promotion lacks a commit the release branch holds, such as a hotfix                                           | Merge the release branch back into the development branch by pull request, with a merge commit, as [Hotfixes][hotfixes] sets out. Then promote it                |
| `Nothing to release`                | Every change since the previous release has a title type `no-release-types` names, or is labeled `semver: none` | It can merge without a tag                                                                                                                                       |
| `No version yet`                    | No version passes the release check, or a tag the note waits on has no published release, as below              | Why, such as a hotfix that calls for more than a patch, a pre-release branch that moved on from its last released candidate, or a draft release to publish first |
| `No version note`                   | A pull request that had a note is now no promotion or hotfix, as when its base moved                            | Why it gets no note now, and that the version it gave before no longer applies                                                                                   |

Below every heading but the hold and `No version note`, the note lists each change since the
previous release. It gives the step each counts as, and whether its label or its title set it, and
for a commit no pull request merged, when a shipped file it changes made it a patch. With no version
tagged yet, candidates aside, it says instead that no change is counted, and names the first
release. With a version tag in place, candidates aside, but none with
a published release, it says the next version steps past the highest instead, since it is no first
version. With only candidates tagged, and the note waiting on one with no published release, it says
the first version waits on that candidate. A commit's subject shows in the list with its Markdown
escaped and each mention broken by a zero-width space, and in the hold as code, so it cannot add a
link, a tag, a mention or a comment to the note.
[Versioning & Rollout](Versioning-&-Rollout.md#-cutting-a-release) covers the rest of cutting the
release.

- **One note per pull request.** The note is a comment marked `<!-- release-version-note -->`. Each
  run edits the comment `github-actions[bot]` left with that marker, leaves it alone when nothing
  changed, and adds one only when there is none. It never edits anyone else's comment, a person's or
  another app's, even one that quotes the marker.
- **A note that no longer applies says so.** When an open pull request's base moves, so that it is
  no promotion or hotfix, its note becomes `No version note`, which says why the version it gave no
  longer applies. One that had no note gets none, and a closed pull request keeps its note. The run
  for the event that moved the base does this, and when the base moved to the other of
  `prerelease-branch` and `release-branch`, so does the next scheduled run, or one a person starts
  by hand, which reads every open pull request into those two. A later event's run has no base
  change to go on. A caller that cancels a superseded run, as the
  [🔀 Pull Request caller](../references/Callers.md#-pull-request) does, cancels that run when
  another event, such as a push, follows before it ends. A note whose base is neither of the two
  then stays: run the cancelled run again, since its event still holds the base change, or delete
  the note.
- **A tag with no published release holds the note.** The release check counts a draft release once
  it has notes, as each draft it makes or fills in has, but the job cannot see one, so it cannot
  tell such a draft from a tag the check refused, even one with a build's draft. The note gives no
  version while one of these tags has no published release: the highest version tag, the highest
  once candidates are set aside, and the latest candidate of the version a release or hotfix makes.
  A promotion into `prerelease-branch` does not wait on the highest version tag when that ranks
  below the candidate it would give, since the candidate rises above that tag whether its release is
  a draft or it was refused. Once a version tag is in place, candidates aside, a hotfix does not
  wait on a later version's candidate, which the check does not measure a hotfix against. Whether
  any other tag's release is a draft changes nothing the check decides about the version the note
  gives, so it holds nothing.
- **It says what to do about the tag it waits on.** Publish the draft, or a release for a tag from
  before the repository had Release Tag, or delete a refused tag. Where no other repository pins
  this one's tags, a refused tag can stay, and the note names the next version past it. Dependabot
  would offer the refused tag to the others, as [Release](Release.md#-troubleshooting) says. The
  note names that version only when there is one, and when no other tag without a published release
  ranks above the previous release. With no previous release, it needs no other such tag at all. A
  draft with notes among them could refuse that version too.
- **On the schedule**, it reads every open pull request into `prerelease-branch` or
  `release-branch`, and brings the note of each promotion and hotfix up to date.
- **A failed read is tried again** after 10 seconds, then after 30, to ride out a brief outage. A
  `4xx` answer is not tried again, since it would come back the same.

When a pull request's head cannot be fetched, the job leaves a notice and writes no note for it.
When a note cannot be written, the job passes. A `403` that is no rate limit leaves a notice that
the token cannot comment, and any other failure a warning. The job fails when it cannot find or
check out the script, or when a git command or a read fails.

Its run summary's heading gives the version proposed, or why there is none, such as `on hold` or
`nothing to release`. ⚠️ marks a note to look at: one on hold, with no version yet, not written, or
missing for a head it could not fetch. Below it come what the pull request leads to and why, the
version it proposes, the previous release, and the step the changes call for. For a candidate before
the release branch exists, it says there is no hotfix to hold. It says what became of the note,
linked to it, and a table lists the changes that set the step. A scheduled run's summary
counts the notes and those to look at, and gives each promotion and hotfix a section. It names the
open pull requests that got no note, and says what became of a note one had that no longer applies.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`. Size label and Type and semver
labels tell a promotion by `long-lived-branches`, and a back-merge by its head branch's name.
Release preview reads `development-branch`, `prerelease-branch` and `release-branch` instead. Size
label reads the repository's `.gitattributes` files, and no other file of the repository changes a
job.

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: inputs -->

| Input                 | Type    | Default                                                                                  | Description                                                                                                                                                                                                                                                                                                                                                    |
| :-------------------- | :------ | :--------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `small-at`            | number  | `10`                                                                                     | The fewest counted lines that make a pull request small.                                                                                                                                                                                                                                                                                                       |
| `medium-at`           | number  | `50`                                                                                     | The fewest counted lines that make a pull request medium.                                                                                                                                                                                                                                                                                                      |
| `large-at`            | number  | `200`                                                                                    | The fewest counted lines that make a pull request large.                                                                                                                                                                                                                                                                                                       |
| `extra-large-above`   | number  | `1000`                                                                                   | The most counted lines one pull request may hold; more makes it extra large.                                                                                                                                                                                                                                                                                   |
| `fail-on-extra-large` | boolean | `false`                                                                                  | Fail the check when the pull request is extra large, so it is split.                                                                                                                                                                                                                                                                                           |
| `size-labels`         | string  | `size: extra small, size: small, size: medium, size: large, size: extra large`           | The five size labels from smallest to largest, comma-separated. Each must already exist in the repository. Any other count, empty included, fails the job.                                                                                                                                                                                                     |
| `lockfiles`           | string  | The list in [`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml) | Newline-separated file names left out of the count wherever they sit. Empty for none.                                                                                                                                                                                                                                                                          |
| `long-lived-branches` | string  | `Experimental, Development, Preview, Release`                                            | Comma-separated branches whose pull requests are promotions, which are not sized and take only promotion-label. Empty for none.                                                                                                                                                                                                                                |
| `type-labels`         | string  | The list in [`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml) | Newline-separated 'type=label' pairs: the label each title type adds. A type left out adds none, and empty adds none for any title. A Dependabot fix of an alert takes the label security pairs with, or type: security if security is left out.                                                                                                               |
| `no-release-types`    | string  | `docs, test, ci`                                                                         | Comma-separated title types that change nothing that ships, so take 'semver: none'. Release preview counts a commit with one, and no 'semver:' label, as no step, as Release's input of this name does. Pass both the same list. Empty for none.                                                                                                               |
| `promotion-label`     | string  | `type: release`                                                                          | The one label a promotion or a back-merge takes, which the release notes leave out. Discussion Posts knows one by 'type: release' alone. Empty for none.                                                                                                                                                                                                       |
| `inherited-labels`    | string  | `type: accessibility, type: security, type: deprecation, area:`                          | Comma-separated labels a pull request takes from the issues it closes. One that ends in a colon, such as 'area:', takes every label that starts with it. Empty for none.                                                                                                                                                                                       |
| `development-branch`  | string  | Empty                                                                                    | The branch topic pull requests merge into, which a promotion to the pre-release branch comes from. Empty uses the repository's default branch.                                                                                                                                                                                                                 |
| `prerelease-branch`   | string  | `Preview`                                                                                | The branch release candidates are tagged on. Empty, like an empty release-branch, puts no version note on any pull request.                                                                                                                                                                                                                                    |
| `release-branch`      | string  | `Release`                                                                                | The branch releases are tagged on, which hotfixes merge into.                                                                                                                                                                                                                                                                                                  |
| `shipped-paths`       | string  | Empty                                                                                    | Newline-separated file patterns for what the repository ships, such as src/\*\*. A pull request that changes a matching file takes at least 'semver: patch', whatever its title type, so a docs, test or ci title cannot hold back a release. Release preview counts a commit no pull request merged that changes one as at least a patch too. Empty for none. |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: outputs -->

- `size-label`: On a pull request event, the size label its counted lines call for; empty for a promotion or a back-merge and on other events.

<!-- end of generated block -->

---

## 🔐 Permissions

Each job asks only for what the table below shows. The calling job grants what its jobs ask for, as
[The Universal Rules][rules] set out. Each checkout keeps no credentials, so `gh` lends the job's
token to Size label's fetches on the schedule, and to Release preview's fetch of a head that moved
after the checkout, which a private repository needs.

A run that a pull request from a fork starts holds a read-only token, as
[Pull Requests From Forks][forks] sets out. Size label and Type and semver labels then report what
they would change, and their scheduled run makes the change. Release preview gives a fork's pull
request no note. A run that Dependabot starts holds what the calling job grants, as GitHub's page
_Troubleshooting Dependabot on GitHub Actions_ explains. So both label jobs label its pull request
at once.

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: jobs -->

| Job                    | ID                | Asks for                                                                                                                                                                                                                                                                                       |
| :--------------------- | :---------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Size label             | `pr-size`         | `contents: read`: read .gitattributes for generated files<br />`pull-requests: write`: add and remove the size label                                                                                                                                                                           |
| Type and semver labels | `pr-labels`       | `contents: read`: find the latest release's date<br />`issues: read`: read the labels of the issues a pull request closes<br />`pull-requests: write`: add and remove the type and semver labels<br />`vulnerability-alerts: read`: find the Dependabot alerts a Dependabot pull request fixes |
| Release preview        | `release-preview` | `contents: read`: read the version tags, the releases and the commits each promotion holds<br />`pull-requests: write`: read each change's semver label, and write the version note                                                                                                            |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its 🔀 Pull Request and ⏰ Schedule callers, at a release's version tag, as
[Pinning A Release][pinning] sets out. It needs no input. Pass `shipped-paths` where a `docs`,
`test` or `ci` title can change what the repository ships, as this repository's callers do. This is
the calling job, and its name is the first half of each check name, such as
`pull-request-triage / Size label`.

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: calling-job -->

```yaml
jobs:
  pull-request-triage:
    name: pull-request-triage
    permissions:
      contents: read # read .gitattributes for generated files; find the latest release's date; read the version tags, the releases and the commits each promotion holds
      issues: read # read the labels of the issues a pull request closes
      pull-requests: write # add and remove the size label; add and remove the type and semver labels; read each change's semver label, and write the version note
      vulnerability-alerts: read # find the Dependabot alerts a Dependabot pull request fixes
    uses: tannergolden/.github/.github/workflows/pull-request-triage.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                                                                                                | Because                                                                                                                             | Do this                                                                                                                                                                                                                                                                      |
| :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | :---------------------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `size-labels must name exactly five labels.`                                                                                                                                                | The `size-labels` input names more or fewer than five labels, so Size label sized nothing and failed                                | Pass five comma-separated size labels in `size-labels`, smallest first                                                                                                                                                                                                       |
| `The <input> line '<line>' holds a comma, but each line is one <entry>. Write one <entry> a line.`                                                                                          | A `lockfiles`, `type-labels` or `shipped-paths` line holds a comma: most likely two entries, read as one                            | Write one entry a line. A name or pattern that holds a comma on purpose matches as written                                                                                                                                                                                   |
| `The label '<label>' does not exist here, so none was added.` or `… so it was not added.`                                                                                                   | The repository lacks a label the job meant to add, so it added the rest and passed                                                  | Run the [settings workflow](../operations/Repository-Settings-Workflow.md), which creates each shared label a repository lacks, or create the label the input names                                                                                                          |
| `<n> counted lines is more than one pull request may hold. Split it.`                                                                                                                       | The counted lines pass `extra-large-above`, and the caller turns on `fail-on-extra-large`                                           | Split the pull request, as [Sizing A Pull Request][sizing] sets out                                                                                                                                                                                                          |
| `The head of #<n> could not be fetched, so the checkout's .gitattributes says which of its files are generated.`                                                                            | A scheduled run could fetch neither the pull request's merge nor its head, so the default branch's attributes stood in              | Check the row's count. The pull request's next event sizes it from its own checkout                                                                                                                                                                                          |
| `This run's token is read-only, so the scheduled run sets the label; it is <label>.` or `… sets the labels: <labels>.`                                                                      | The pull request comes from a fork, so the run changed no label and passed                                                          | Wait for the next scheduled run, which makes the change                                                                                                                                                                                                                      |
| `The title is not a Conventional Commit, so no label is set. The Conventional commits check says why.`                                                                                      | The title does not take the Conventional Commits form, so the job changed no label and passed                                       | Fix the title as [Conventional Commits](Pull-Request-Checks.md#conventional-commits) says. The edit runs the job again                                                                                                                                                       |
| `The files #<n> changes could not be read, so it is taken to ship one. …`                                                                                                                   | Reading the files of a pull request with a `no-release-types` title failed, so it took `semver: patch`                              | Read the error the warning ends with. Where GitHub did not answer, run the job again, or leave it to the scheduled run, which reads them again                                                                                                                               |
| `The issues #<n> closes could not be read, so it takes no label from them. …`                                                                                                               | The query for the issues the pull request closes failed                                                                             | Read the error the warning ends with. Where GitHub did not answer, run the job again, or leave it to the scheduled run, which reads them again                                                                                                                               |
| `The commits of #<n> could not be read, so only its title says what it updates. …`                                                                                                          | Reading the commits of a Dependabot pull request failed. A grouped update's title names no version, so its security fix goes unseen | Read the error the warning ends with. Where GitHub did not answer, run the job again, or leave it to the scheduled run, which reads them again                                                                                                                               |
| `The Dependabot alerts could not be read, so no Dependabot pull request is labeled as a security fix. …`                                                                                    | Dependabot alerts are off, or GitHub did not answer                                                                                 | Turn on Dependabot alerts, or read the error the warning ends with and run the job again                                                                                                                                                                                     |
| `The latest release could not be read, so merged pull requests were not labeled. …` or `The latest release's commit could not be read, …`                                                   | GitHub answered the read of the latest full release with an error other than a `404`, or the read of its commit with any error      | Read the error the warning ends with, and run the job again. Until a run reads both, only the open pull requests are labeled                                                                                                                                                 |
| `The call <call> failed: <error>`                                                                                                                                                           | GitHub answered a call with an error, other than a `404` for a label the repository lacks or another run removed, so the job failed | Run the job again. The summary lists what the run did before the call failed                                                                                                                                                                                                 |
| `git check-attr failed: <error>`                                                                                                                                                            | git could not read which files `.gitattributes` marks generated, so Size label failed                                               | Fix the cause git's error names, which the summary quotes, then run the job again                                                                                                                                                                                            |
| `Checking out the repository failed, so no pull request was sized; the step's log says why.` or `<step> failed, so no version was worked out and no note written; …`                        | A step before the job's main one failed, so that one never ran                                                                      | Read that step's log for the cause                                                                                                                                                                                                                                           |
| `GitHub did not name the repository and commit this workflow runs from.`                                                                                                                    | `job.workflow_repository` or `job.workflow_sha` came empty, so Release preview stopped rather than run a script from another place  | Run the job again. On GitHub Enterprise Server, check that its version sets both                                                                                                                                                                                             |
| `Hold: merge the hotfix back first`                                                                                                                                                         | The release branch holds a commit the promotion lacks, such as a hotfix                                                             | Merge the release branch back into the development branch by pull request, with a merge commit, as [Hotfixes][hotfixes] sets out. Then promote it                                                                                                                            |
| `No version yet`                                                                                                                                                                            | No version passes the release check, and the note says why                                                                          | Do what the note says, then let the next run bring it up to date                                                                                                                                                                                                             |
| `A hotfix is a patch release, but this change calls for a <step> one. …`                                                                                                                    | The hotfix's labels or title call for more than a patch                                                                             | Make the change on the development branch, and release it with the next promotion                                                                                                                                                                                            |
| `The pre-release branch holds changes <tag> was not validated with. …`                                                                                                                      | The pre-release branch moved on from the last candidate released for this version                                                   | Tag the candidate the note names on the pre-release branch, and validate it before this merges                                                                                                                                                                               |
| `<tag> is the highest version tag, but it has no published release. …`, `<tag> is the highest version tag, candidates aside, but …` or `<tag> is the latest candidate of v<version>, but …` | The tag's release is a draft with notes, which the job cannot see, or the release check refused the tag                             | Publish the draft, or a release for a tag from before the repository had Release Tag. For a refused tag, delete it, or, where no other repository pins this one's tags, keep it and tag the version the note names, if it names one. The next run brings the note up to date |
| `#<n>: its head could not be fetched.`                                                                                                                                                      | The pull request's head was not in the checkout, and fetching it failed, so it got no note                                          | Run the job again                                                                                                                                                                                                                                                            |
| `not written, since the token cannot comment: <error>`                                                                                                                                      | GitHub refused the comment with a `403` that is no rate limit, so the job left a notice and passed                                  | Read GitHub's error, which says why. Where it says `issue is locked`, unlock the pull request's conversation. Then run the job again. The note there stays as it was                                                                                                         |
| `#<n>: the note could not be written: <error>`                                                                                                                                              | Writing the note failed another way, such as on a server error, a rate limit or a note too long                                     | Run the job again. The note there stays as it was                                                                                                                                                                                                                            |
| `The command <command> failed: <error>`                                                                                                                                                     | A git command failed, or a read failed on each try, so Release preview stopped                                                      | Run the job again. The summary lists the notes worked out before it stopped                                                                                                                                                                                                  |
| `It stopped on an error: <error>`                                                                                                                                                           | The script met a fault of its own, and the log holds the traceback                                                                  | Read the traceback in the step's log                                                                                                                                                                                                                                         |

---

## 🔗 See Also

- [Pull Requests & Code Reviews][pull-requests]: how big a pull request may be, and when to split
  one.
- [Repository Labels][labels]: the size, type and semver labels, and who applies each.
- [Releases & Versioning][releases]: version numbers, tags, hotfixes and cutting a release.
- [Versioning & Rollout](Versioning-&-Rollout.md): how this repository chooses its version and cuts
  a release.
- [Universal Workflows][universal]: why these jobs share one file, and how a repository calls them.
- [Repository Settings Workflow](../operations/Repository-Settings-Workflow.md): how the shared
  labels reach every repository.
- [Callers](../references/Callers.md): which of this repository's callers run it, and what each
  grants.
- [Documentation](../README.md): every page about what this repository provides.

[hotfixes]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-hotfixes
[pull-requests]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md
[sizing]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-sizing-a-pull-request
[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[labels-pull-request]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#labeling-a-pull-request
[labels-size]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#size
[releases]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md
[version-numbers]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#-version-numbers
[initial]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#initial-development
[cutting]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#-cutting-a-release
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[coping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#coping-with-every-repository
[rules]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-the-universal-rules
[calling]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-calling-the-universal-workflows
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks

---

<div align="center">

**Every pull request sized and labeled, and every promotion told the version it makes.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
