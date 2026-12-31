<!--
title: '🔖 PULL REQUEST TRIAGE'
description: 'How the Pull Request Triage workflow sizes each pull request: what it counts, what it leaves out, what its run summary shows, and how to fix what it reports. Read it when a size label looks wrong, or before you call the workflow or change it.'
type: reference
keywords: [size label, counted lines, changed files, tests, lockfile, linguist-generated, split]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🔖 PULL REQUEST TRIAGE

<a name="top"></a>

**Labels each pull request by its size.**

_The lines a person reads, so a reviewer knows what to expect before opening it._

</div>

---

## 💡 What It Does

The **Pull Request Triage** workflow,
[`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml), holds one job, **Size
label**. It labels a topic branch's pull request by the lines a person reads, and by how many files
hold them, as [Sizing A Pull Request][sizing] and the [size labels][labels-size] set.

In this repository, the 🔀 Pull Request and ⏰ Schedule callers call it, with no inputs. No ruleset
requires its check, as [Required
Checks](../operations/Repository-Settings-Workflow.md#required-checks) lists. This page says how the
job works, and the standards say why.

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

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`. The job tells a promotion by
`long-lived-branches`, and a back-merge by its head branch's name. It reads the repository's
`.gitattributes` files, and no other file of the repository changes it.

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: inputs -->

| Input                 | Type    | Default                                                                                  | Description                                                                                                                                                |
| :-------------------- | :------ | :--------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `small-at`            | number  | `50`                                                                                     | The fewest counted lines that make a pull request small.                                                                                                   |
| `medium-at`           | number  | `100`                                                                                    | The fewest counted lines that make a pull request medium.                                                                                                  |
| `large-at`            | number  | `250`                                                                                    | The fewest counted lines that make a pull request large.                                                                                                   |
| `extra-large-at`      | number  | `500`                                                                                    | The fewest counted lines that make a pull request extra large.                                                                                             |
| `medium-files-at`     | number  | `20`                                                                                     | The fewest counted files that make a pull request at least medium.                                                                                         |
| `large-files-at`      | number  | `50`                                                                                     | The fewest counted files that make a pull request at least large.                                                                                          |
| `split-above`         | number  | `1000`                                                                                   | The most counted lines before the job asks for a split. 0 never asks.                                                                                      |
| `require-split`       | boolean | `false`                                                                                  | Fail the check, rather than warn, on a pull request past split-above.                                                                                      |
| `size-labels`         | string  | `size: extra small, size: small, size: medium, size: large, size: extra large`           | The five size labels from smallest to largest, comma-separated. Each must already exist in the repository. Any other count, empty included, fails the job. |
| `lockfiles`           | string  | The list in [`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml) | Newline-separated file names left out of the count wherever they sit. Empty for none.                                                                      |
| `long-lived-branches` | string  | `Experimental, Development, Preview, Release`                                            | Comma-separated branches whose pull requests are promotions, which are not sized. Empty for none.                                                          |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: outputs -->

- `size-label`: On a pull request event, the size label its counted lines call for; empty for a promotion or a back-merge and on other events.

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows. The calling job grants what it asks for, as [The
Universal Rules][rules] set out. The checkout keeps no credentials, so `gh` lends the job's token to
its fetches on the schedule, which a private repository needs.

A run that a pull request from a fork starts holds a read-only token, as [Pull Requests From
Forks][forks] sets out, so the scheduled run sets that label. A run that Dependabot starts holds
what the calling job grants, as GitHub's page _Troubleshooting Dependabot on GitHub Actions_
explains, so the job labels its pull request at once.

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: jobs -->

| Job        | ID        | Asks for                                                                                                             |
| :--------- | :-------- | :------------------------------------------------------------------------------------------------------------------- |
| Size label | `pr-size` | `contents: read`: read .gitattributes for generated files<br />`pull-requests: write`: add and remove the size label |

<!-- end of generated block -->

---

## 📞 Calling It

Another repository calls it from its own callers for pull requests and for the schedule, at a
release's version tag, as [Pinning A Release][pinning] sets out. It needs no input. This is the
calling job, and its name is the first half of the check's name, `pull-request-triage / Size label`.

<!-- generated by tests/doc_blocks.py from pull-request-triage.yml: calling-job -->

```yaml
jobs:
  pull-request-triage:
    name: pull-request-triage
    permissions:
      contents: read # read .gitattributes for generated files
      pull-requests: write # add and remove the size label
    uses: tannergolden/.github/.github/workflows/pull-request-triage.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                     | Because                                                                                                                             | Do this                                                                                                                                                             |
| :--------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `size-labels must name exactly five labels.`                                                                     | The `size-labels` input names more or fewer than five labels, so Size label sized nothing and failed                                | Pass five comma-separated size labels in `size-labels`, smallest first                                                                                              |
| `The lockfiles line '<line>' holds a comma, but each line is one file name. Write one file name a line.`         | A `lockfiles` line holds a comma: most likely two names, read as one                                                                | Write one name a line. A name that holds a comma on purpose matches as written                                                                                      |
| `The label '<label>' does not exist here, so none was added.`                                                    | The repository lacks the label the job meant to add, so it passed without one                                                       | Run the [settings workflow](../operations/Repository-Settings-Workflow.md), which creates each shared label a repository lacks, or create the label the input names |
| `<n> counted lines is more than <limit>, past which a pull request is hard to review. …`                         | The counted lines pass `split-above`. With `require-split` on, the check fails too                                                  | Split the pull request, as [Sizing A Pull Request][sizing] sets out                                                                                                 |
| `The head of #<n> could not be fetched, so the checkout's .gitattributes says which of its files are generated.` | A scheduled run could fetch neither the pull request's merge nor its head, so the default branch's attributes stood in              | Check the row's count. The pull request's next event sizes it from its own checkout                                                                                 |
| `This run's token is read-only, so the scheduled run sets the label; it is <label>.`                             | The pull request comes from a fork, so the run changed no label and passed                                                          | Wait for the next scheduled run, which makes the change                                                                                                             |
| `The call <call> failed: <error>`                                                                                | GitHub answered a call with an error, other than a `404` for a label the repository lacks or another run removed, so the job failed | Run the job again. The summary lists what the run did before the call failed                                                                                        |
| `git check-attr failed: <error>`                                                                                 | git could not read which files `.gitattributes` marks generated, so Size label failed                                               | Fix the cause git's error names, which the summary quotes, then run the job again                                                                                   |
| `Checking out the repository failed, so no pull request was sized; the step's log says why.`                     | The checkout failed, so the job sized nothing                                                                                       | Read that step's log for the cause                                                                                                                                  |

[hotfixes]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-hotfixes
[sizing]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-sizing-a-pull-request
[labels-size]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#size
[coping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#coping-with-every-repository
[rules]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-the-universal-rules
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks

---

<div align="center">

**Every pull request sized by what a person has to read.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
