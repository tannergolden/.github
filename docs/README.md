<!--
title: '📚 DOCUMENTATION'
description: 'Every page on how this repository works, grouped like the standards, with what each covers and where to start. Read it to find the page on a health file, a form, a shared workflow or a caller.'
type: index
keywords: [dot-github, reusable workflows, callers, community health files, issue forms, documentation map]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📚 DOCUMENTATION

<a name="top"></a>

**Every page on how this repository's health files, forms, workflows and callers work.**

_The standards say what and why; these pages say how this repository does it._

</div>

---

## 💡 How To Read These

This is the account's `.github` repository. It serves the community health files and forms every
repository inherits, and holds the reusable workflows every repository calls. These pages explain
that machinery.

- **The rules live in the [standards][standards].** Each page links the standard it carries out
  without restating it, so rules change in one place.
- **The workflow files are the final word.** If a page and a `.github/` file disagree, the file wins
  and the same change fixes the page.
- **These pages describe; they set no rules.** The standards, the root [README](../README.md) and
  [AGENTS.md](../AGENTS.md) set what a change here must do.

---

## 🧭 Where To Start

| To                                       | Read                                                                                                                                                                                                                       |
| :--------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Learn what this repository does          | [How It Works](introduction/How-It-Works.md)                                                                                                                                                                               |
| Change a default file or a form          | [Community Health Files](distribution/Community-Health-Files.md), then [Forms & Templates](distribution/Forms-&-Templates.md)                                                                                              |
| Run the shared workflows in a repository | [Caller Layout](distribution/Caller-Layout.md)                                                                                                                                                                             |
| Look up a workflow's inputs or checks    | [Check Workflows](references/Check-Workflows.md), [Pull Request Workflows](references/Pull-Request-Workflows.md), [Triage Workflows](references/Triage-Workflows.md) or [Release Workflow](references/Release-Workflow.md) |
| Add or change a shared workflow          | [Maintaining This Repository](operations/Maintaining-This-Repository.md), then [Versioning & Rollout](distribution/Versioning-&-Rollout.md)                                                                                |

---

## 🌱 Introduction

What this repository is, and why it works the way it does.

| Document                                     | Covers                                                                                          |
| :------------------------------------------- | :---------------------------------------------------------------------------------------------- |
| [How It Works](introduction/How-It-Works.md) | Inherited health files beside called workflows, why each repository calls, and what is left out |

---

## 🌿 Distribution

How this repository's files and workflows reach every other repository.

| Document                                                         | Covers                                                                                                                                             |
| :--------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Community Health Files](distribution/Community-Health-Files.md) | Which files GitHub serves from here, from where, and when a repository's own file wins                                                             |
| [Forms & Templates](distribution/Forms-&-Templates.md)           | How the issue, discussion and vulnerability forms and the pull request template work, and their labels                                             |
| [Caller Layout](distribution/Caller-Layout.md)                   | One caller per event, this repository's own, and the blueprint every other repository copies                                                       |
| [Versioning & Rollout](distribution/Versioning-&-Rollout.md)     | How this repository is released and supported, what breaks a caller, what to do when a release goes wrong, and how a repository moves to a release |

---

## 🔧 Operations

How this repository is kept running.

| Document                                                                   | Covers                                                                                                     |
| :------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------- |
| [Maintaining This Repository](operations/Maintaining-This-Repository.md)   | Keeping pins and tools current, the labels and settings this repository relies on, and changing a workflow |
| [Repository Settings Workflow](operations/Repository-Settings-Workflow.md) | The one workflow started by hand: its token, setting it up, running it, and what it changes                |

---

## 📖 References

What to look up while you work: each reusable workflow's checks, inputs, permissions and triggers.

| Document                                                       | Covers                                                                                          |
| :------------------------------------------------------------- | :---------------------------------------------------------------------------------------------- |
| [Check Workflows](references/Check-Workflows.md)               | Secret scan, dependency review, sign-off, workflow and prose lint, license, hygiene, CI failure |
| [Pull Request Workflows](references/Pull-Request-Workflows.md) | Commit lint, branch flow, size and type labels on each pull request, and bot pull requests      |
| [Triage Workflows](references/Triage-Workflows.md)             | Needs info, issue status, merge conflicts, branch cleanup and stale items                       |
| [Release Workflow](references/Release-Workflow.md)             | The version tag check and the drafted release                                                   |

---

## 🔗 See Also

- [Community Health Defaults](../README.md): this repository's front page, with the rules every
  default follows and the rights reserved.
- [Agent Instructions](../AGENTS.md): how AI agents change this repository.
- [Standards Documentation][index]: every engineering rule on this account.

[standards]: https://github.com/tannergolden/standards/blob/HEAD/docs/README.md
[index]: https://github.com/tannergolden/standards/blob/HEAD/docs/README.md

---

<div align="center">

**One repository, and one page for each part of it.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
