<!--
title: '🩺 COMMUNITY HEALTH FILES'
description: 'Which default files GitHub serves from this repository to every repository on the account, from which path and branch, and when the repository has a file that wins. Read it before you add, move or override a default.'
type: guide
keywords: [dot-github, default files, inheritance, override, precedence, code of conduct, security policy]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🩺 COMMUNITY HEALTH FILES

<a name="top"></a>

**Which defaults GitHub serves from here, from where, and when a repository's own file wins.**

_Served from one branch of one public repository, to every repository without its own._

</div>

---

## 💡 What It Covers

GitHub takes an account's default community health files from a public repository named `.github`.
Every repository on the account with no file of a kind shows the one here, with nothing copied: the
default never enters that repository's files, history or clones.

It carries out the Community Health Files rules of [Repository Hygiene][hygiene]. The rules every
default follows when it is written, such as writing as the repository it shows in and linking with
absolute URLs, are in the [README](../../README.md). This page covers how GitHub picks and serves
the files. Where it and GitHub's page _Creating a default community health file_ disagree, GitHub's
page is right.

---

## 📦 What GitHub Serves

Every file sits in `.github/`, which GitHub reads first, at the path GitHub's documentation gives
for it.

| File                               | What it does                                                    |
| :--------------------------------- | :-------------------------------------------------------------- |
| `.github/ACCESSIBILITY.md`         | How to report an accessibility barrier, and what happens next   |
| `.github/CODE_OF_CONDUCT.md`       | How everyone behaves, and how problems are reported and handled |
| `.github/CONTRIBUTING.md`          | How to propose and make a change, using AI included             |
| `.github/SECURITY.md`              | How to report a vulnerability privately, and what happens next  |
| `.github/SUPPORT.md`               | Where to ask a question or report a problem                     |
| `.github/FUNDING.yml`              | The links behind the Sponsor button                             |
| `.github/pull_request_template.md` | The starting text of every pull request                         |
| `.github/VULNERABILITY_REPORT.yml` | The form for private vulnerability reports                      |
| `.github/ISSUE_TEMPLATE/`          | The issue forms, and `config.yml` for the chooser's links       |
| `.github/DISCUSSION_TEMPLATE/`     | One form for each forum category that takes one                 |

[Forms & Templates](Forms-&-Templates.md) covers the last four.

---

## 🔀 How GitHub Picks A File

1. **This repository must stay public.** GitHub serves no defaults from a private `.github`. From a
   public one, it serves them to every repository on the account, private ones included.
2. **Only the default branch counts.** GitHub reads issue and pull request templates and discussion
   forms only from there, so a change goes live for every repository the moment it merges. Treat
   every other file the same way.
3. **A repository's own file wins.** Where a file of that kind exists in the repository's
   `.github/`, root or `docs/`, GitHub reads that one, in that order, and ignores the default.
4. **Issue templates go all or nothing.** A repository with its own valid issue template or
   `ISSUE_TEMPLATE/config.yml` uses none here.
5. **Forms sit only in `.github/`.** Issue and discussion forms are read from `.github/` alone, here
   and in a repository overriding them.

> [!IMPORTANT]
> GitHub also reads health files from `docs/`, so a page there named like one, such as
> `docs/SECURITY.md`, could be taken for a health file. That is why the pages in this repository's
> `docs/` have other names.

---

## 🚫 What Is Not Inherited

- **Governance.** GitHub serves no default `GOVERNANCE.md`, so `.github/GOVERNANCE.md` covers
  every repository from here, and the contributing guide links to it.
- **A license.** GitHub serves no default license, so a repository that grants one adds its own,
  and [License Check](../references/Check-Workflows.md#license-check) checks it.
- **Workflows.** Each repository calls them, as [How It Works](../introduction/How-It-Works.md)
  explains.
- **Labels.** A form or a workflow can only apply a label the repository already has, so every
  repository that takes the forms creates their labels, as [Forms & Templates](Forms-&-Templates.md)
  lists.
- **Settings**, such as Discussions, private vulnerability reporting or Sponsorships, which the
  defaults point to but cannot turn on.

---

## 🔧 Overriding A Default

To give one repository something different, copy the file to the same path in that repository and
edit it there. From then on that repository no longer follows changes here, so override only what
truly differs, and keep the copy's links absolute so they still work.

Deleting the copy hands that kind of file back to the default.

---

## 🔗 See Also

- [Forms & Templates](Forms-&-Templates.md): how the forms and the pull request template work.
- [How It Works](../introduction/How-It-Works.md): this repository's two jobs.
- [Repository Hygiene][hygiene]: the files every repository holds at its root.
- [Document Styling & Formatting][styling]: how every default is written and laid out.

[hygiene]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md
[styling]: https://github.com/tannergolden/standards/blob/HEAD/docs/technical/Document-Styling-&-Formatting.md

---

<div align="center">

**Write the default once, and override it only where a repository differs.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
