<!--
title: '🚦 PULL REQUEST CHECKS'
description: 'How the Pull Request Checks workflow judges each pull request by the sign-off on every commit, with what the check reads, leaves out and reports. Read it when the check fails, or before you call the workflow or change it.'
type: reference
keywords: [signed-off-by, dco, commit sign-off, co-authors, back-merge, required checks]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🚦 PULL REQUEST CHECKS

<a name="top"></a>

**Holds each pull request's commits to the standards before it merges.**

_A finding is fixed on its branch, before the merge makes it final._

</div>

---

## 💡 What It Does

Pull Request Checks, [`pull-request-checks.yml`](../../.github/workflows/pull-request-checks.yml),
holds the jobs that judge a pull request. Jobs that run on the same events share one file, so the
Actions list stays short, as [Grouping Shared Jobs By Event][grouping] sets out. Each job asks for
its own permissions, and runs only on a `pull_request` event.

This repository's 🔀 Pull Request caller, `.github-pull-request.yml`, calls it on each
`pull_request` event it takes: `opened`, `reopened`, `synchronize` and `edited`. It passes no input,
so every default holds.

It holds one job, which reports a check that [Required Checks][required-checks] lists among those a
merge needs:

- **Sign-off** checks that each commit the pull request adds ends with its author's
  `Signed-off-by:`, as [Sign-Off][sign-off] sets.

---

## ✅ The Checks

The job fails on any problem it finds, and prints each one as an `::error` line titled `Sign-off`.
It also writes its own section of the run's summary, and writes nothing else. Text from a commit or a
branch name cannot add a link, a tag or a mention to the summary. It shows as code, or with its
Markdown escaped. A list longer than 50 stops there, and the log holds every entry.

Sign-off lists the pull request's commits through the API. A listing that fails is tried again after
10 seconds, then after 30, to ride out a brief outage. A `4xx` answer is not tried again, since it
would come back the same.

### Sign-Off

Sign-off lists the commits the pull request adds through the API, and reads each one's message,
author email, author login and parents. It applies [Sign-Off][sign-off] this way:

- **The sign-off is the last line.** The job sets aside any `Co-authored-by:` lines at the end of
  the message, in any letter case, and reads the line above them. A sign-off anywhere else fails,
  and so does any other trailer below it. The error quotes the first line below the last sign-off
  that is not a co-author's.
- **It takes the form `Signed-off-by: Name <email>`.** A last line that starts `Signed-off-by:` in
  another form, such as one without its address, fails.
- **It names the author.** The address in its angle brackets must be the commit's author email, in
  any letter case. For a login in `bot-sign-offs`, the address set there passes too.
- **It cannot tell a person from an AI.** The job only compares the addresses, so a commit an AI
  authored and signed off as itself passes. Only a person can certify a change, so a reviewer sends
  such a commit back, to be made again as the person who answers for it.
- **No error shows a person's address.** The log and the summary are as public as the repository,
  and stay after a commit is fixed. So an address in a line an error quotes shows as `…@…`, and an
  error about two addresses that differ gives the command that shows both.

It checks every commit the pull request adds, merge commits included, except these:

- **Commits by an exempt login.** Each login in `sign-off-exempt-authors` is left out. The list is
  empty by default, so bots sign off like people.
- **A promotion's commits.** When the head branch is one of `long-lived-branches`, in the same
  repository as the base, the job passes without reading a commit. Its commits were checked when
  they merged. A fork's branch of the same name is no promotion, and its commits are checked.
- **The commits a back-merge brings from another long-lived branch.** When the head branch is
  `chore/back-merge-<x>-<y>-<z>`, in the same repository, the job compares the base with each other
  branch in `long-lived-branches`. It leaves out each commit one of
  them holds, such as the hotfix from `Release`, which was checked when it merged there. A branch
  the repository lacks holds none. A branch it cannot compare leaves its commits to be checked, and
  the job warns. The back-merge's own commits, its merge commit included, are checked.

A merge commit needs its sign-off too: add it with `git merge --signoff`, since `-s` there picks a
merge strategy.

Dependabot signs off with an address other than its commit email. By default, `bot-sign-offs` names
that address for it, so its commits pass as they come. When a pull request holds more than 250
commits, the most the API lists, or listing them fails, the job checks nothing and fails.

Its summary's heading starts with the outcome. ✅ means every commit checked is signed off, and ❌
counts the problems. ➖ marks a promotion, or a pull request whose every commit is exempt or, on a
back-merge, already on another long-lived branch. ⚠️ means the API listed no commits, so none was
checked, or that a back-merge could not compare a branch but nothing failed. Only ❌ fails.
Below it, the summary names the pull request and its branch. It counts the commits checked out of
those listed, and says why any were left out. It lists the addresses a sign-off may name, and the
exempt accounts. A Problems table links each problem to its commit, and any warnings follow.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`, as the table below shows. No job
reads a file from the repository, so no configuration file changes a check.

<!-- generated by tests/doc_blocks.py from pull-request-checks.yml: inputs -->

| Input                     | Type   | Default                                       | Description                                                                                                                                                                                                                          |
| :------------------------ | :----- | :-------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `sign-off-exempt-authors` | string | Empty                                         | Comma-separated logins whose commits are left out. Empty, the default, leaves out none: bots sign off like people.                                                                                                                   |
| `bot-sign-offs`           | string | `dependabot[bot]=support@github.com`          | Newline-separated 'login=email' pairs: the address a bot's sign-off names where it differs from the bot's commit email. Dependabot signs off as <support@github.com>. Empty for none.                                                |
| `long-lived-branches`     | string | `Experimental, Development, Preview, Release` | Comma-separated branches whose pull requests are promotions. Empty for none. A promotion's commits were checked when they merged, so Sign-off passes it. On a back-merge, it leaves out any commit already on one of these branches. |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from pull-request-checks.yml: outputs -->

It sets no outputs.

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows, and the calling job grants it. It reads the
commits through the API. A run started by a pull request from a fork holds a read-only token, as
[Pull Requests From Forks][forks] sets out, and one Dependabot starts holds what the calling job
grants, as GitHub's page _Troubleshooting Dependabot on GitHub Actions_ explains. The job neither
writes nor uses a secret, so it checks those pull requests as it checks any other.

<!-- generated by tests/doc_blocks.py from pull-request-checks.yml: jobs -->

| Job      | ID         | Asks for                                                                                                    |
| :------- | :--------- | :---------------------------------------------------------------------------------------------------------- |
| Sign-off | `sign-off` | `contents: read`: read the repository's commits<br />`pull-requests: read`: list the pull request's commits |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its 🔀 Pull Request caller, at a release's version tag, as
[Pinning A Release][pinning] sets out. It needs no input. This is the calling job, and its
name is the first half of each check name, such as `pull-request-checks / Sign-off`. The caller
runs on an edit too, as [Calling The Universal Workflows][calling] sets, so a changed base is
checked again.

<!-- generated by tests/doc_blocks.py from pull-request-checks.yml: calling-job -->

```yaml
jobs:
  pull-request-checks:
    name: pull-request-checks
    permissions:
      contents: read # read the repository's commits
      pull-requests: read # list the pull request's commits
    uses: tannergolden/.github/.github/workflows/pull-request-checks.yml@<version>
```

In 🔀 Pull Request, add `if: github.event.pull_request.state == 'open'`, so it skips on a closed pull request.

<!-- end of generated block -->

---

## 🧯 Troubleshooting

Sign-off starts an error about a commit with `Commit …:`, which the quotes below leave out. Fix a
commit on its branch, then push with `--force-with-lease`, as [Fixing A Commit][fixing] sets out.

| The run says                                                                                           | Because                                                                                                                              | Do this                                                                                                                                                                                                                       |
| :----------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `has no 'Signed-off-by:'; commit with -s`                                                              | The commit's message has no sign-off                                                                                                 | Add the missing sign-off. Where the commit has a `BREAKING CHANGE:` footer, take out the blank line this leaves below it                                                                                                      |
| `has no 'Signed-off-by:'; merge with --signoff`                                                        | A merge commit's message has no sign-off                                                                                             | Add the missing sign-off. To merge again, use `git merge --signoff`                                                                                                                                                           |
| `'Signed-off-by:' is not at the end, beside the co-authors: … follows it`                              | A line other than `Co-authored-by:` follows the sign-off, a blank line splits the trailers, or the message is only the sign-off line | Remove the quoted line if it links an agent's session, which [Co-Authors][co-authors] forbids. Otherwise move the sign-off below it. Remove a blank line among the trailers, and write a title and body above a lone sign-off |
| `its sign-off, '…', is not 'Signed-off-by: Name <email>'`                                              | The last line starts `Signed-off-by:` but is in another form, such as one without its address                                        | Write it as `Signed-off-by: Name <email>`, with the author's email                                                                                                                                                            |
| `the sign-off names another address than the commit's author email; compare them with git log …`       | The sign-off names an address other than the commit's author email                                                                   | Run the command to see both, then sign off with the address the commit is authored with. For a bot that signs off with another address, pass its `login=email` in `bot-sign-offs`                                             |
| `The bot-sign-offs line '…' holds a comma, but each line is one pair. Write one pair a line.`          | A line of `bot-sign-offs` holds a comma: most likely two pairs, read as one, so the first bot's address takes in the rest            | Write one `login=email` pair a line                                                                                                                                                                                           |
| `This pull request has … commits; at most 250 can be checked. Split it.`                               | It holds more commits than the API lists, so Sign-off checks nothing                                                                 | Split it into smaller pull requests, as [Sizing A Pull Request][sizing] sets out                                                                                                                                              |
| `❌ Sign-off: could not finish`                                                                        | Listing the pull request's commits through the API failed on each try, so the job checked nothing                                    | Read gh's message, which the summary quotes, then run the job again                                                                                                                                                           |
| `Could not compare the base with …, so the commits this pull request carries from it are checked too.` | Comparing the base with that long-lived branch failed, and not because the branch is missing                                         | Leave it while the check passes. Otherwise run the job again, so the commits that branch holds are left out                                                                                                                   |

[sign-off]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-sign-off
[co-authors]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#co-authors
[fixing]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-fixing-a-commit
[sizing]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-sizing-a-pull-request
[required-checks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#required-checks
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[calling]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-calling-the-universal-workflows
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release

---

<div align="center">

**Every commit signed off by the person who answers for it.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
