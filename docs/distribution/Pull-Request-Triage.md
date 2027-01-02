<!--
title: '🔖 PULL REQUEST TRIAGE'
description: 'How the Pull Request Triage workflow labels each pull request by its size, its type and how far it moves the version: what each job reads, sets and leaves alone, what its run summary shows, and how to fix what it reports. Read it when a label looks wrong, or before you call the workflow or change it.'
type: reference
keywords: [size label, type label, semver label, breaking change, next version, version note, release candidate, start-from, versioning.yml, counted lines, lockfile, linguist-generated, split, closing issues, dependabot alerts, promotion]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🔖 PULL REQUEST TRIAGE

<a name="top"></a>

**Labels each pull request by its size, its type and its version change.**

_So a reviewer knows what to expect, and the next version and its notes come from the labels._

</div>

---

## 💡 What It Does

The **Pull Request Triage** workflow,
[`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml), holds the jobs that
label each pull request:

- **Size label** labels a topic branch's pull request by the lines a person reads, and by how many
  files hold them, as [Sizing A Pull Request][sizing] and the [size labels][labels-size] set.
- **Type label** gives it the `type:` label its title calls for, those it takes from the issues it
  closes, and the security label where Dependabot fixes an alert, as [Labeling A Pull
  Request][labels-pull-request] sets.
- **Semver label** says how far it moves the version, by what its changed files ship, as [Semantic
  Versioning][labels-version] sets.
- **Next version** counts the version a promotion or a hotfix leads to from those labels, so nobody
  chooses one, and keeps a note of it there.

In this repository, the 🔀 Pull Request and ⏰ Schedule callers call it, with no inputs. No ruleset
requires its checks, as [Required
Checks](../operations/Repository-Settings-Workflow.md#required-checks) lists. This page says how
each job works, and the standards say why.

A read that GitHub leaves unanswered, or answers with a `5xx`, is tried again after 10 seconds, then
after 30, to ride out a brief outage. A call that writes is never made twice.

---

## 📏 Size Label

### What It Counts

The job lists the files the pull request changes through the API. It counts lines added plus lines
removed, and leaves these files out:

- **A lockfile** is any file whose name `lockfiles` lists, in any folder.
- **A generated file** is one that `.gitattributes` marks `linguist-generated`. On a pull request
  event, the job reads the attributes from its checkout, the pull request's merge into its base.
- **A file deleted whole** is left out whatever it holds.

GitHub lists the first 3,000 files of a pull request, so the job sizes a larger one by those.

**A test counts at half** where the pull request changes anything else that counts, since a test is
read faster next to the change it tests. In a pull request of tests alone, each counts in full. The
job tells a test in any language by its path:

- **Its folder**, such as `tests`, `spec`, `__tests__` or `App.Tests`
- **Its name**, such as `test_a.py`, `a_test.go`, `a.spec.ts` or `FooTest.java`
- **Its ending**: `.snap`, `.bats` or `.feature`

A Markdown, reStructuredText or AsciiDoc file is a document wherever it is, so it counts in full. So
does a data file, such as `test.yml`, outside a folder of tests, since its name may mean a workflow.

### The Label It Sets

The counted lines and files pick one of the five labels `size-labels` names, smallest first:

| Label       | Counted lines            | Or counted files          |
| :---------- | :----------------------- | :------------------------ |
| Extra small | Fewer than `small-at`    |                           |
| Small       | `small-at` or more       |                           |
| Medium      | `medium-at` or more      | `medium-files-at` or more |
| Large       | `large-at` or more       | `large-files-at` or more  |
| Extra large | `extra-large-at` or more |                           |

The larger of the two wins. Files alone never make a pull request extra large, since a rename across
many files is quick to read. The job adds the label and removes any other size label the pull
request carries, so one set by hand lasts until the next run.

Past `split-above` counted lines, the job warns and asks for a split. With `require-split` on, the
check fails instead. The job still sets the label first, where its token may.

### Which Pull Requests It Sizes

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

### What It Reports

The run summary's heading gives the label and the lines counted, and the files where they raised the
label. ⚠️ marks a pull request past `split-above`, a label the repository lacks, or one left to the
scheduled run. ➖ marks a promotion or a back-merge, and ❌ a failure.

Below it, the summary gives the lines counted, the files that hold them, and the test lines counted
at half. It gives the lines left out by kind, the thresholds, and what the job did to the label. A
collapsed table lists each file left out, with why and its lines.

A scheduled run's summary counts the pull requests sized and relabeled. It names the promotions and
back-merges it passed over, and any pull request it could not fetch. A row for each pull request
gives its counted lines and files, the lines left out and its label.

Text from a branch, a path or a label shows as code, so it cannot add a link, a tag or a mention. A
list longer than 50 stops there, and the log holds every entry.

A label the repository lacks makes the job warn and pass, as [Coping With Every Repository][coping]
sets out. Only a `404` from the lookup of a label means the repository lacks it, and a label another
run removed first counts as gone. Any other failed call stops the job, with an error that names the
call, and the summary keeps what the job did before.

---

## 🏷️ Type Label

The job gives a pull request the `type:` label its title calls for, as [Labeling A Pull
Request][labels-pull-request] sets, so the release notes sort it into the right group.

### Where Its Labels Come From

- **The title.** `type-labels` pairs each Conventional Commits type with a label, so a `fix` title
  gives `type: bug`. A type the list leaves out adds none.
- **The issues it closes.** It takes each label `inherited-labels` names from the issues the pull
  request closes in this repository. An entry that ends in a colon, such as `area:`, takes every
  label that starts with it. An issue carries no `type:` label, so its type counts as the one of
  that name. That is how a fix for an issue of type Accessibility gets `type: accessibility`.
- **Dependabot's alerts.** A pull request from Dependabot takes the label `type-labels` pairs with
  `security` when it fixes an alert, by one of these rules:
  - **While open**, it moves a package to the first version an open alert names as fixed, a leading
    `v` aside.
  - **Once merged**, an alert for a package it moves was fixed within a day after the merge.

The job reads which packages a pull request moves from the metadata Dependabot writes in each commit
message. Where that gives no version, it reads one from a `bump <package> from <version> to
<version>` title.

A title that is no Conventional Commit changes nothing. The job leaves a notice and passes, and
[Conventional Commits](Pull-Request-Checks.md#conventional-commits) says what is wrong.

### Which Labels It Removes

A changed title swaps the label. The job removes the type label of every other title type, so the
previous one goes even where the run that saw the edit could not write.

A person or an issue can also set `type: security`, or a label `inherited-labels` names. So each of
those stays until an edit changes the title away from its type. A label taken from an issue the pull
request no longer closes stays until a person removes it.

### Promotions And Back-Merges

A promotion carries pull requests that are labeled already, so it takes one label, which the release
notes leave out:

| The pull request                                                   | Takes              |
| :----------------------------------------------------------------- | :----------------- |
| A promotion into `prerelease-branch`, to try its release candidate | `prerelease-label` |
| Any other promotion, or a back-merge                               | `promotion-label`  |

One moved to another base swaps the one for the other. A fork's branch with such a name is labeled
by its title.

### Forks And The Schedule

- **A pull request from a fork** holds a read-only token. The job lists the changes it would make and
  leaves a notice, and the scheduled run makes them. A pull request from Dependabot is labeled at
  once.
- **On the schedule**, it labels every open pull request, a fork's included. It also reads each one
  merged from the first commit the latest full release lacks, or every one before a first release.
  Those only gain what they lack, so the release notes sort them all, and one whose type a person
  corrected keeps that type. With pull requests turned off in the repository, the job passes and
  says so.

### What The Summary Shows

The run summary's heading counts the changes, or says the labels were right already. ⚠️ marks a
label the repository lacks, a warning, a title that is no Conventional Commit, or a fork's pull
request whose labels are not set. ❌ marks a failed call, with its error.

Below it come the title, the type label, the labels from closing issues and the labels the pull
request ends with, then a list of the changes and of any warnings.

When the closing issues, the alerts or Dependabot's commits cannot be read, the job warns, goes by
what it could read and passes. A repository with Dependabot alerts off is one such case.

A scheduled run's summary counts the open and merged pull requests it checked, and names the release
it counted from. A row for each gives its changes and the labels it ends with.

---

## 🧮 Semver Label

The job gives a pull request the one `semver:` label that says how far it moves the version, as
[Semantic Versioning][labels-version] sets. The version is counted from these labels, so the job
goes by the files that change, and by the title only where they cannot say.

### How It Decides

The first rule that holds gives the label:

| The pull request                                                               | Takes           |
| :----------------------------------------------------------------------------- | :-------------- |
| Changes nothing that ships                                                     | `semver: none`  |
| Breaks something others rely on, as [Breaking Changes](#breaking-changes) says | `semver: minor` |
| Adds something others can rely on, or has a `feat` title                       | `semver: minor` |
| Changes anything else that ships                                               | `semver: patch` |

It never works out `semver: major`, since only an administrator picks a major version.

Others can rely on a file `offers` lists, and on a workflow other repositories call. In such a
workflow, a new input, output, secret or check counts as an addition.

### What Ships

Every changed file counts, unless one of these holds:

- **`not-shipped` lists it**, in the repository's `.github/versioning.yml`.
- **Only the version in it changed**, and `version-files` lists it.
- **Only comments or layout changed**, in a workflow file or a Python file. Any other format counts
  whatever changed in it, since a comment there may be what a reader gets.

A changed file mode counts, and a renamed file is one removed and one added. The repository's
[`.github/versioning.yml`](../../.github/versioning.yml) shows the three lists. In a pattern, `*`
stands for any text, folders included. Without the file, only the files that serve GitHub, an editor
or an AI agent count for nothing.

### Breaking Changes

A change breaks something when it takes away what the last release gave its users. The job compares
the pull request with the latest full release, so anything not released yet can still be renamed or
removed freely. These break:

- **A file `offers` lists**, or a workflow others call, that is removed or renamed.
- **An input or a secret** that is removed, renamed or newly required, or an input of another type.
- **An output** that is removed or renamed.
- **A permission** the calling job must newly grant.
- **A job** that is removed, or whose name or matrix changes, since a caller's rulesets require its
  check by name.

A `!` in the title or a `BREAKING CHANGE:` footer counts as a break too, since an author can know of
one no file shows. A bot's footer does not, as it quotes the notes of what it updates.

| The last release | What a break does                              |
| :--------------- | :--------------------------------------------- |
| None yet         | Only sets the label of one marked as breaking  |
| Before v1.0.0    | Warns, and the check passes                    |
| v1.0.0 or later  | Fails the check until one of the answers below |

- **Make the change without breaking anything**, such as with a new input beside the old one.
- **Say why it breaks nobody**, on a line of the description's Validation section that starts with
  `Not breaking:`, such as a job no caller requires. The label then follows the other rules.
- **An administrator sets `semver: major`.** The title then needs its `!`, and the description a
  `BREAKING CHANGE:` footer that says what breaks and why it has to.

#### What Users Must Change

No file shows every break, such as an output that now holds something else, or a setting that is no
longer read. So once there is a full release, the description of each pull request that changes what
ships says what its users must change, on a line of its own or in a list:

```markdown
Users must change: nothing, since the input keeps its default.
```

- **`nothing`, with or without a reason,** lets the other rules decide.
- **Anything else is a break**, with the label and the answers above.
- **Without the line, the check fails.** A breaking mark or a `Not breaking:` reason says it too, and
  a bot is never asked.

#### What It Only Points Out

A changed default and a changed job ID are only pointed out, since a person has to judge them. The
scheduled run labels by these rules and fails no pull request.

### When It Fails

A breaking change without an answer fails, and so does a change that ships and does not say what its
users must change, as above. The title and the files also have to agree, since the release notes go
by the title:

- **A `feat`, `fix` or `perf` that ships nothing** needs another type, such as `docs` or `ci`.
- **An addition others can rely on** needs a `feat` title. An added page may have a `docs` title.

The job sets the label first, then fails until the title is right. A bot's title is never held to
this. A workflow file that cannot be read fails the job too, with no label set.

### A Label Set By Hand

A `semver:` label an administrator sets stands, whatever the files say, until an administrator
removes it. The job swaps one that anyone else sets, a bot included, for the label it works out.

### Which Pull Requests It Labels

- **A topic branch's pull request**, while it is open. Once merged, its label stays as it is.
- **A promotion or a back-merge takes none**, and loses one it carries. The pull requests it brings
  hold their own labels, and each counts once.
- **A pull request from a fork** holds a read-only token. The job reports the label it calls for and
  leaves a notice, and the scheduled run sets it.
- **On the schedule**, it labels every open pull request, a fork's included. It also labels each one
  merged from the first commit the latest full release lacks that has no `semver:` label, or every
  such one before a first release, so the next version counts them all. It changes no label a merged
  one has, and never fails on a title. With pull requests turned off in the repository, it passes
  and says so.

### What Its Summary Shows

The run summary's heading gives the label, or ❌ and what is wrong. Below it come the title, the
label worked out with the reason, what users must change, and any label set by hand. A table lists
each breaking change and each one to judge, and a collapsed table says what each changed file counts
as.

A scheduled run's summary counts the open and merged pull requests, and names the release it counted
from. A row for each one judged gives its change and the label it calls for, or why its files could
not be read.

---

## 🔢 Next Version

The job runs on a pull request that leads to a release: a promotion into `prerelease-branch` or
`release-branch`, and a hotfix. On any other it is skipped, a fork's included. Its run summary
and a note on the pull request give the version.

### How It Counts

The count starts at the last release, the highest `vX.Y.Z` tag `release-branch` holds, or at v0.0.0
before a first one. It goes through the pull requests merged since, in the order they merged:

| Label           | What it does to the version                               |
| :-------------- | :-------------------------------------------------------- |
| `semver: none`  | Nothing                                                   |
| `semver: patch` | Raises the last number                                    |
| `semver: minor` | Raises the middle number, and sets the last to 0          |
| `semver: major` | Makes it the next `X.0.0`, once for all the release holds |

So two features and then three fixes take v0.4.0 to v0.6.3. Each pull request counts once, whichever
branch it merged into first. Promotions, back-merges and a repository's first commit count for
nothing.

A promotion or a back-merge needs a merge commit, since a squash loses the changes it carries. One
that was squashed counts as a single change, by its files, until a merge commit brings the changes
after all.

### What Each Pull Request Leads To

- **A promotion into `prerelease-branch`** leads to a candidate, such as `v0.6.3-rc.1`. Its version
  never goes below an earlier candidate's. [Which Candidate It Is](#which-candidate-it-is) tells how
  `-rc.N` counts.
- **A promotion into `release-branch`** leads to the version of the published candidate it holds. The
  check fails where a person [skipped](Release-Suggestion.md#skipping-a-candidate) that one.
- **A hotfix** leads to the next patch no tag has taken, a candidate's included. Where the release
  branch holds a promotion whose release failed, the hotfix counts from that one's version, and
  releases both. One that ships nothing itself then goes out under that version.
- **Where every change counts as nothing**, it leads to no release, and the check passes.

### Which Candidate It Is

`-rc.N` counts the candidates of one minor version, the one that waits for its full release. So a
patch raises both the version and `N`, and a minor starts `N` at 1 again. After `v0.58.0-rc.1`:

| What merged since   | Next candidate | Its full release |
| ------------------- | -------------- | ---------------- |
| One `semver: patch` | `v0.58.1-rc.2` | `v0.58.1`        |
| Two `semver: patch` | `v0.58.2-rc.2` | `v0.58.2`        |
| Only `semver: none` | `v0.58.0-rc.2` | `v0.58.0`        |
| One `semver: minor` | `v0.59.0-rc.1` | `v0.59.0`        |
| One `semver: major` | `v1.0.0-rc.1`  | `v1.0.0`         |

A full release starts `N` at 1 again too, a hotfix of the same minor version included. So after
`v0.58.2`, a patch leads to `v0.58.3-rc.1`.

### Labels It Checks Again

The job works each label out once more, by the settings in force when that change merged. The note names
each one the files disagree with, and it can still be changed before the promotion merges. The
label counts until then.

- **An administrator's choice stands** where someone else changes or removes the label after the
  merge. Only a change to what the files call for goes unseen.
- **A `semver: major` nobody with that role chose** counts for nothing: the files decide instead.
- **A change with no label,** or a commit no pull request merged, counts by its files. A hotfix is a
  patch at most.

### The Note

The job keeps one comment on the pull request, and edits it in place. The comment gives the version,
which way to merge, any label to check, and each change with what it counts as. Where the pull
request has to wait, as for a hotfix not merged back, it says what to do.

The count can change after the last push, so other runs bring every open note up to date: one when a
`semver:` label changes on a merged pull request, and the scheduled one. Where a candidate, a hotfix
or a skip changes the answer, [Release Suggestion](Release-Suggestion.md#checks-on-an-open-promotion)
starts the check again. Where a pull request's base
moves to another branch, its note says it leads to no release.

### Tags Of Another Style

A tag such as `2026.12.1` gives no number to count from, so the check fails once and asks for one. In
`.github/versioning.yml`, set `start-from` to the version that release stands for:

```yaml
start-from: v3.1.4
```

The first `vX.Y.Z` tag on `release-branch` takes over from it.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`. Every job tells a promotion by
`long-lived-branches`, and a back-merge by its head branch's name. Size label reads the repository's
`.gitattributes` files, and Semver label its `.github/versioning.yml` and the files of its latest
full release. Next version reads its tags, and `start-from` in the same settings.

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: inputs -->

| Input                 | Type    | Default                                                                                  | Description                                                                                                                                                                                                                                                                         |
| :-------------------- | :------ | :--------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `small-at`            | number  | `50`                                                                                     | The fewest counted lines that make a pull request small.                                                                                                                                                                                                                            |
| `medium-at`           | number  | `100`                                                                                    | The fewest counted lines that make a pull request medium.                                                                                                                                                                                                                           |
| `large-at`            | number  | `250`                                                                                    | The fewest counted lines that make a pull request large.                                                                                                                                                                                                                            |
| `extra-large-at`      | number  | `500`                                                                                    | The fewest counted lines that make a pull request extra large.                                                                                                                                                                                                                      |
| `medium-files-at`     | number  | `20`                                                                                     | The fewest counted files that make a pull request at least medium.                                                                                                                                                                                                                  |
| `large-files-at`      | number  | `50`                                                                                     | The fewest counted files that make a pull request at least large.                                                                                                                                                                                                                   |
| `split-above`         | number  | `1000`                                                                                   | The most counted lines before the job asks for a split. 0 never asks.                                                                                                                                                                                                               |
| `require-split`       | boolean | `false`                                                                                  | Fail the check, rather than warn, on a pull request past split-above.                                                                                                                                                                                                               |
| `size-labels`         | string  | `size: extra small, size: small, size: medium, size: large, size: extra large`           | The five size labels from smallest to largest, comma-separated. Each must already exist in the repository. Any other count, empty included, fails the job.                                                                                                                          |
| `lockfiles`           | string  | The list in [`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml) | Newline-separated file names left out of the count wherever they sit. Empty for none.                                                                                                                                                                                               |
| `long-lived-branches` | string  | `Experimental, Development, Preview, Release`                                            | Comma-separated branches whose pull requests are promotions, which are not sized, take no semver label and take only their own type label. Empty for none.                                                                                                                          |
| `type-labels`         | string  | The list in [`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml) | Newline-separated 'type=label' pairs: the label each title type adds. A type left out adds none, and empty adds none for any title. A Dependabot fix of an alert takes the label security pairs with, or type: security if security is left out.                                    |
| `inherited-labels`    | string  | `type: accessibility, area:`                                                             | Comma-separated labels a pull request takes from the issues it closes. One that ends in a colon, such as 'area:', takes every label that starts with it. An issue's type counts as the label of its name, so one of type Accessibility gives 'type: accessibility'. Empty for none. |
| `prerelease-branch`   | string  | `Preview`                                                                                | The branch release candidates are tagged on. Empty for none.                                                                                                                                                                                                                        |
| `release-branch`      | string  | `Release`                                                                                | The branch full releases are tagged on, and hotfixes merge into.                                                                                                                                                                                                                    |
| `prerelease-label`    | string  | `type: pre-release`                                                                      | The one label a promotion into prerelease-branch takes, which the release notes leave out. Empty for none.                                                                                                                                                                          |
| `promotion-label`     | string  | `type: release`                                                                          | The one label any other promotion and a back-merge take, which the release notes leave out. Empty for none.                                                                                                                                                                         |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: outputs -->

- `size-label`: On a pull request event, the size label its counted lines call for; empty for a promotion or a back-merge and on other events.

<!-- end of generated block -->

---

## 🔐 Permissions

Each job asks only for what the table below shows. The calling job grants what they all ask for, as
[The Universal Rules][rules] set out. No checkout keeps credentials, so `gh` lends the job's token
to the fetches of Size label and Semver label on the schedule, which a private repository needs.

A run that a pull request from a fork starts holds a read-only token, as [Pull Requests From
Forks][forks] sets out, so the scheduled run sets its labels. A run that Dependabot starts holds
what the calling job grants, as GitHub's page _Troubleshooting Dependabot on GitHub Actions_
explains, so every job labels its pull request at once.

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: jobs -->

| Job          | ID           | Asks for                                                                                                                                                                                                                                                                                                                               |
| :----------- | :----------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Size label   | `pr-size`    | `contents: read`: read .gitattributes for generated files<br />`pull-requests: write`: add and remove the size label                                                                                                                                                                                                                   |
| Type label   | `pr-type`    | `contents: read`: find the first commit the latest release lacks<br />`issues: read`: read the labels and types of the issues a pull request closes<br />`pull-requests: write`: add and remove the type label and those from the issues<br />`vulnerability-alerts: read`: find the Dependabot alerts a Dependabot pull request fixes |
| Semver label | `pr-semver`  | `contents: read`: read the files each pull request changes, the versioning settings and the last release<br />`pull-requests: write`: read who set each semver label, and add and remove them                                                                                                                                          |
| Next version | `pr-version` | `contents: read`: read the version tags, the releases and the commits the pull request holds<br />`issues: read`: read whether a person skipped the candidate's full release<br />`pull-requests: write`: read the merged pull requests and their labels, and keep the version note                                                    |

<!-- end of generated block -->

---

## 📞 Calling It

Another repository calls it from its own callers for pull requests and for the schedule, at a
release's version tag, as [Pinning A Release][pinning] sets out. It needs no input. A caller for
pull requests runs on `edited` too, so a changed title swaps the labels at once. It also runs on
`labeled` and `unlabeled`, so a `semver:` label set by hand is judged at once, in a concurrency
group of its own, as [`.github-pull-request.yml`](../../.github/workflows/.github-pull-request.yml)
shows. A pull request can open and be labeled in the same second, and a run cancelled then can leave
its checks standing. This is the calling job, and its name is the first half of each check's name,
such as `pull-request-triage / Type label`.

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: calling-job -->

```yaml
jobs:
  pull-request-triage:
    name: pull-request-triage
    permissions:
      contents: read # read .gitattributes for generated files; find the first commit the latest release lacks; read the files each pull request changes, the versioning settings and the last release; read the version tags, the releases and the commits the pull request holds
      issues: read # read the labels and types of the issues a pull request closes; read whether a person skipped the candidate's full release
      pull-requests: write # add and remove the size label; add and remove the type label and those from the issues; read who set each semver label, and add and remove them; read the merged pull requests and their labels, and keep the version note
      vulnerability-alerts: read # find the Dependabot alerts a Dependabot pull request fixes
    uses: tannergolden/.github/.github/workflows/pull-request-triage.yml@<version>
```

In 🔀 Pull Request, add `if: ${{ !contains(github.event.action, 'label') || startsWith(github.event.label.name, 'semver: ') }}`, so a changed label runs it only for a `semver:` label.

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                     | Because                                                                                                                                     | Do this                                                                                                                                                             |
| :--------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------ | :------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `size-labels must name exactly five labels.`                                                                     | The `size-labels` input names more or fewer than five labels, so Size label sized nothing and failed                                        | Pass five comma-separated size labels in `size-labels`, smallest first                                                                                              |
| `The lockfiles line '<line>' holds a comma, but each line is one file name. Write one file name a line.`         | A `lockfiles` line holds a comma: most likely two names, read as one                                                                        | Write one name a line. A name that holds a comma on purpose matches as written                                                                                      |
| `The label '<label>' does not exist here, so none was added.` or `… so it was not added.`                        | The repository lacks the label the job meant to add, so it passed without one                                                               | Run the [settings workflow](../operations/Repository-Settings-Workflow.md), which creates each shared label a repository lacks, or create the label the input names |
| `<n> counted lines is more than <limit>, past which a pull request is hard to review. …`                         | The counted lines pass `split-above`. With `require-split` on, the check fails too                                                          | Split the pull request, as [Sizing A Pull Request][sizing] sets out                                                                                                 |
| `The head of #<n> could not be fetched, so the checkout's .gitattributes says which of its files are generated.` | A scheduled run could fetch neither the pull request's merge nor its head, so the default branch's attributes stood in                      | Check the row's count. The pull request's next event sizes it from its own checkout                                                                                 |
| `This run's token is read-only, so the scheduled run sets the label; it is <label>.`                             | The pull request comes from a fork, so the run changed no label and passed                                                                  | Wait for the next scheduled run, which makes the change                                                                                                             |
| `The title is not a Conventional Commit, so no label is set. The Conventional commits check says why.`           | The title does not take the Conventional Commits form, so Type label changed nothing and passed                                             | Correct the title, and its `edited` event sets the labels                                                                                                           |
| `This run's token is read-only, so the scheduled run sets the labels: <labels>.`                                 | The pull request comes from a fork, so Type label changed nothing and passed                                                                | Wait for the next scheduled run, which makes the changes                                                                                                            |
| `The issues #<n> closes could not be read, so it takes no label from them. …`                                    | The query for the issues the pull request closes failed                                                                                     | Run the job again                                                                                                                                                   |
| `The Dependabot alerts could not be read, so no Dependabot pull request is labeled as a security fix. …`         | Dependabot alerts are off, or GitHub did not answer                                                                                         | Turn the alerts on in the repository's settings, or run the job again                                                                                               |
| `The commits of #<n> could not be read, so only its title says what it updates. …`                               | GitHub answered the read of a Dependabot pull request's commits with an error                                                               | Run the job again                                                                                                                                                   |
| `The type-labels line '<line>' holds a comma, but each line is one pair. Write one pair a line.`                 | A `type-labels` line holds a comma: most likely two pairs, read as one                                                                      | Write one pair a line                                                                                                                                               |
| `A <type> title says that something users get has changed, but nothing this pull request changes ships. …`       | The title is a `feat`, `fix` or `perf`, and every changed file counts for nothing                                                           | Give the title another type, or take the file off `not-shipped` where it does ship                                                                                  |
| `It adds something others can rely on, <path>, so its title must be a feat.` or `It adds a page …`               | A file `offers` lists is new, or a called workflow gives its callers something more                                                         | Give the title the type the message names                                                                                                                           |
| `It breaks something the users of <tag> rely on, which takes a major version. …`                                 | A breaking change with no answer yet, and the last release is v1.0.0 or later                                                               | Give one of the answers under [Breaking Changes](#breaking-changes)                                                                                                 |
| `It breaks something the users of <tag> rely on, and the description does not say so. …`                         | An administrator set `semver: major`, but the title has no `!` and the description no `BREAKING CHANGE:` footer                             | Add both, and say what breaks and why                                                                                                                               |
| `It breaks something the users of <tag> rely on. Before v1.0.0 the check lets it pass, …`                        | A breaking change before v1.0.0, so the check passed                                                                                        | Avoid the break where you can                                                                                                                                       |
| `It changes what ships, and does not say what the users of <tag> must change. …`                                 | The description has no [`Users must change:`](#what-users-must-change) line, or one left empty                                              | Add the line, and say what they must change, or `nothing`                                                                                                           |
| `<path>: input '<name>' changed its default …` or `<path>: job ID '<id>' is gone: …`                             | A change that only a person can judge, so the check passed                                                                                  | Decide whether anyone who relied on it now fails                                                                                                                    |
| `git fetch … failed: <error>`                                                                                    | The last release's tag could not be fetched, so no label was worked out                                                                     | Run the job again. If the tag is gone, restore it or delete its release                                                                                             |
| `<path> cannot be read, so no label was worked out: …`                                                           | A workflow file or `.github/versioning.yml` is not valid YAML, GitHub refuses the workflow, or the settings hold something other than lists | Fix the file at the place the error names                                                                                                                           |
| `The label '<label>' does not exist here. The settings workflow creates it.`                                     | The repository lacks a `semver:` label, and the version cannot be counted without it, so the job failed                                     | Run the [settings workflow](../operations/Repository-Settings-Workflow.md), then run the job again                                                                  |
| `The checkout is not the merge of this pull request's latest commit.`                                            | GitHub had not merged the last push into the base again when the run started                                                                | Push again, or close and reopen the pull request                                                                                                                    |
| `The call <call> failed: <error>`                                                                                | GitHub answered a call with an error, other than a `404` for a label the repository lacks or another run removed, so the job failed         | Run the job again. The summary lists what the run did before the call failed                                                                                        |
| `It lacks a hotfix <branch> holds: <title>. …`                                                                   | A hotfix has not been merged back, so the next release would lose it                                                                        | Merge the release branch back into the development branch with a merge commit, then promote that                                                                    |
| `The full release of <tag> was skipped, by closing its issue. …`                                                 | An administrator closed the issue that offered the candidate's promotion                                                                    | Reopen the issue to release it, or promote a later candidate                                                                                                        |
| `The latest commit of <branch> is no release candidate, …` or `<tag> is not published yet. …`                    | A promotion into `release-branch` holds no published candidate, so nobody has tried what it would release                                   | Wait until the candidate is published                                                                                                                               |
| `A hotfix is a patch, and this one is labeled semver: <label>. …`                                                | The hotfix adds or breaks something                                                                                                         | Make the change on the development branch, and release it with the next promotion                                                                                   |
| `Nothing is released yet, so <branch> holds nothing to fix.`                                                     | A topic pull request goes into `release-branch` before a first release                                                                      | Change its base to the development branch                                                                                                                           |
| `The last release is <tag>, which is no version such as v1.4.0, …`                                               | The tags have another style, and the settings do not say where to count from                                                                | Set `start-from`, as [Tags Of Another Style](#tags-of-another-style) shows                                                                                          |
| `The count leads to <version>, but a tag of that name is already there, …`                                       | A version tag sits on a commit `release-branch` does not hold                                                                               | Merge that commit into the branch, or remove the tag                                                                                                                |
| `There is no branch <branch> here, and a release is made on it.`                                                 | The repository lacks `release-branch`                                                                                                       | Create the branch, or name the right one in the input                                                                                                               |
| `#<number>: the note could not be written: <error>`                                                              | GitHub refused the comment, as on a locked conversation, so the version stands in the run summary alone                                     | Unlock the conversation, or follow the error, then re-run the job                                                                                                   |
| `<n> of the changes may have the wrong label. The summary says why.`                                             | The files of those changes call for another label, so the check passed with a warning                                                       | Correct each label that is wrong before the promotion merges                                                                                                        |
| `git check-attr failed: <error>`                                                                                 | git could not read which files `.gitattributes` marks generated, so Size label failed                                                       | Fix the cause git's error names, which the summary quotes, then run the job again                                                                                   |
| `<step> failed, so no label was worked out; the step's log says why.`                                            | A checkout, or finding the commit this workflow runs from, failed before Semver label could start                                           | Read that step's log for the cause                                                                                                                                  |
| `Checking out the repository failed, so no pull request was sized; the step's log says why.`                     | The checkout failed, so the job sized nothing                                                                                               | Read that step's log for the cause                                                                                                                                  |

[hotfixes]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-hotfixes
[sizing]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-sizing-a-pull-request
[labels-pull-request]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#labeling-a-pull-request
[labels-version]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#semantic-versioning
[labels-size]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#size
[coping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#coping-with-every-repository
[rules]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-the-universal-rules
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks

---

<div align="center">

**Every pull request labeled the same way, whoever opens it.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
