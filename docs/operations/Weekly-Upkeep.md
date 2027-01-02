<!--
title: '📇 WEEKLY UPKEEP'
description: 'How the Weekly Upkeep workflow keeps the documentation index in step with the pages: the lines the index goes between, where each row comes from, how to run it by hand, the issue that links the pull request, and each warning. Read it before you add the index to a README, call the workflow or change it, or when an index is wrong.'
type: reference
keywords: [weekly upkeep, documentation index, docs readme, generated index, folder readme, status, pull request link]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📇 WEEKLY UPKEEP

<a name="top"></a>

**Keeps the index of the documentation in step with its pages, once a week.**

_You open each pull request with one link._

</div>

---

## 💡 What It Does

[`weekly-upkeep.yml`](../../.github/workflows/weekly-upkeep.yml) reads every page under `docs/` on
the default branch, and brings up to date what follows from them. It holds one job, **Documentation
index**, which writes the index of `docs/` from what each page says of itself.

A job that works once a week goes here. One that a pull request, a push or an issue runs too has a
workflow of its own.

It never writes to a long-lived branch, and opens no pull request itself. A pull request a workflow
opens needs a setting that also lets workflows approve pull requests, which
[Repository Settings][settings] keeps off, and its checks wait for a person. So the job leaves its
change on a branch, and one issue holds a link. You open the pull request with it, and its checks
run at once.

Of this repository's callers, only [⏰ Schedule](../../.github/workflows/.github-schedule.yml) calls
it. On its daily run the job does its work on Mondays, in UTC, and passes at once on other days, as
`waits for Monday`. So a page that changes often asks for one pull request a week, not one a day. A
caller whose cron names its days gets the work done in each of its runs. To have it sooner,
[start the caller by hand](#-running-it-by-hand).

A read that GitHub leaves unanswered, or answers with a `5xx`, is tried again after 10 seconds, then
after 30, to ride out a brief outage. A call that writes is never made twice.

---

## 📝 Adding The Index

Put these two lines where the index goes, in `docs/README.md`:

```markdown
<!-- documentation index: written from the pages, so change a page and not this block -->
<!-- end of generated block -->
```

The next run fills in the block. Everything outside it stays yours, such as the introduction and a
table of where to start. The `README.md` of a folder below `docs/` can hold the two lines too, for
an index of that folder alone. A README without them is left as it is.

---

## 🗂️ Where Each Row Comes From

To change the index, change the page a row comes from. The next run writes over a change made
inside the block.

| In the index                       | Comes from                                                                                                                             |
| :--------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------- |
| A page's name                      | Its file name, with a space for each `-` and `_`                                                                                       |
| What it covers                     | Its `description:`, up to the first colon or full stop. Without one, the bold line under its title                                     |
| `Draft:`, `Accepted:` and the like | Its `status:`: `draft`, `deprecated` or `archived`, and on a decision `Proposed`, `Accepted`, `Rejected`, `Superseded` or `Deprecated` |
| A section's heading                | The emoji and the words in the `title:` of the folder's `README.md`, or 📁 and the folder's name                                       |
| A section's opening line           | The bold line under the title of the folder's `README.md`, and a link to it                                                            |
| The order                          | The alphabet, for the pages of a folder and for the folders                                                                            |

Only Markdown files count, and a link to a file elsewhere is not read. A folder with neither a page
nor a `README.md` gets no section.

---

## 🚀 Running It By Hand

Start it to have an index now, or after a run that failed:

1. **Start the caller.** Open the **Actions** tab, select **⏰ Schedule**, then **Run workflow** on
   the default branch. The caller's other sweeps run too, and act only on what is due.
2. **Open the pull request.** A job that has a change leaves an issue, named in the table under
   [The Job](#-the-job). Follow its link, then select **Create pull request**.
3. **Merge it** once its checks pass and the pages read well. The issue closes with it.

On a computer, the script writes the index straight to your files and calls no API. Run it from the
root of a clone:

```bash
python3 .github/scripts/weekly-upkeep.py
```

---

## 🔧 The Job

The job checks out the default branch and compares its part with what the pages say. What it does
next depends on what it finds:

- **There is nothing for it here**: it passes with a notice, as `none here`, and calls no API.
- **Everything is right**: it passes, as `up to date`. It closes its issue if that is open, and
  deletes its branch if no pull request uses it.
- **Something is out of date**: it offers the fresh one, as below, and passes, as `out of date`.

To offer a change, it works through these steps:

1. **It looks for a pull request already open from its branch.** With one open, it changes nothing,
   as `waiting for its pull request`. The run after the merge writes any later change.
2. **It checks who made the branch's last commit.** When a person did, it warns and stops there, as
   `branch in use`, so nobody's work is lost.
3. **It puts its change on the branch**, in one commit on top of the default branch, made and signed
   off by `github-actions[bot]`. A branch that already holds the same commit stays.
4. **It opens or reopens its issue.** There is only ever one, found by its title and by the bot that
   opened it. It reads as a Documentation Report, with its labels and its
   type, and a person who owns the repository is assigned it. It lists each file with
   the lines it gains and loses, says what brought that about and what it costs a reader, and shows
   the lines themselves, up to 20,000 characters of them. The fix is a link that opens the pull
   request with the title and the description filled in, and the merge closes the issue.

| Job                 | Its branch                 | Its issue                                        |
| :------------------ | :------------------------- | :----------------------------------------------- |
| Documentation index | `docs/documentation-index` | 📚 The index in `docs/` does not match its pages |

Each commit's title takes an emoji that none of the last hundred commits' titles holds, while one is
left. A page with neither a `description:` nor a bold line gets an empty row and a warning.

---

## 🎛️ Inputs & Outputs

<!-- generated by tests/doc_blocks.py from weekly-upkeep.yml: inputs -->

It takes no inputs.

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from weekly-upkeep.yml: outputs -->

It sets no outputs.

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows, and the calling job grants the same. It calls the
API with the run's own token.

<!-- generated by tests/doc_blocks.py from weekly-upkeep.yml: jobs -->

| Job                 | ID                    | Asks for                                                                                                                                                                                                               |
| :------------------ | :-------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Documentation index | `documentation-index` | `contents: write`: put the fresh index on a branch of its own<br />`issues: write`: keep the issue that links the pull request to open<br />`pull-requests: read`: find the pull request already open from that branch |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its ⏰ Schedule caller, `schedule.yml`, at a release's version tag, as
[Pinning A Release][pinning] sets out. This is the calling job.

<!-- generated by tests/doc_blocks.py from weekly-upkeep.yml: calling-job -->

```yaml
jobs:
  weekly-upkeep:
    name: weekly-upkeep
    permissions:
      contents: write # put the fresh index on a branch of its own
      issues: write # keep the issue that links the pull request to open
      pull-requests: read # find the pull request already open from that branch
    uses: tannergolden/.github/.github/workflows/weekly-upkeep.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                             | Because                                                                             | Do this                                                                          |
| :----------------------------------------------------------------------- | :---------------------------------------------------------------------------------- | :------------------------------------------------------------------------------- |
| `No README under docs/ holds the lines the index goes between.`          | No `README.md` under `docs/` holds the block                                        | Add the two lines, as [Adding The Index](#-adding-the-index) shows               |
| `<page> has no description, so its row says nothing.`                    | The page has neither a `description:` nor a bold line                               | Give the page a `description:`                                                   |
| `<readme> has the line that starts the index, but not '<line>' after it` | The block's last line is gone, so the job cannot tell where it ends. The job fails  | Put the line back                                                                |
| `The branch <branch> ends in a commit this workflow did not make, …`     | A person committed to the job's branch                                              | Merge the branch through a pull request, or delete it                            |
| `#<number> has no type, since GitHub did not take it: <answer>`          | A call to GitHub for the issue's type failed. The issue is open, and the job passes | Read GitHub's answer, then set the type on the issue by hand                     |
| `This repository has issues turned off, …`                               | The job has no issue to keep the link in                                            | Open the link from the run's summary, or turn issues on                          |
| `<method> <path>: <answer>`                                              | A call to GitHub failed. The job fails, and the summary says `could not finish`     | Read GitHub's answer and fix its cause. The next run finishes what this one left |

---

[settings]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release

---

<div align="center">

**Describe a page well, and the rest follows.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
