<!--
title: '📚 DOCUMENTATION'
description: 'Every page about what this repository provides, grouped by the part of the work it covers, with where to start for a task. Read it to find the page you need.'
type: index
keywords: [table of contents, documentation map, where to start, universal workflows, repository settings, releases]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📚 DOCUMENTATION

<a name="top"></a>

**Every page about what this repository provides, and what each one covers.**

_How each part works here, and which standard says why._

</div>

---

## 💡 How To Read These

These pages say how this repository's workflows, scripts and files work. The
[standards](https://github.com/tannergolden/standards/blob/HEAD/docs/README.md) set the rules they
carry out, and each page links to the standard behind it rather than repeating it.

---

## 🧭 Where To Start

| To                                                               | Read                                                                                    |
| :--------------------------------------------------------------- | :-------------------------------------------------------------------------------------- |
| Bring every repository's settings in line                        | [Repository Settings Workflow](operations/Repository-Settings-Workflow.md)              |
| Release this repository, or move a repository to one             | [Versioning & Rollout](distribution/Versioning-&-Rollout.md)                            |
| See what runs on an event, and what it is granted                | [Callers](references/Callers.md)                                                        |
| Call the universal workflows from a repository                   | [Calling The Workflows](distribution/Calling-The-Workflows.md)                          |
| Change a universal workflow, or add one                          | [Changing A Universal Workflow](distribution/Changing-A-Universal-Workflow.md)          |
| Fix a check that failed, such as `baseline-checks / Secret scan` | The page for its first half, such as [Baseline Checks](distribution/Baseline-Checks.md) |

---

## 🌿 Distribution

How a change to this repository is checked, released and taken up.

| Document                                                                       | Covers                                                                                                                                                               |
| :----------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Calling The Workflows](distribution/Calling-The-Workflows.md)                 | Adding the callers and the files beside them, pinning each call to a release, granting each calling job, the checks they report, Dependabot, and checking the result |
| [Changing A Universal Workflow](distribution/Changing-A-Universal-Workflow.md) | Where a workflow and its tests live, running the checks locally, adding a job or input, the interface check, and docs                                                |
| [Versioning & Rollout](distribution/Versioning-&-Rollout.md)                   | What a release holds, the breaking-change check, cutting a release, and moving a repository to it or back                                                            |
| [Baseline Checks](distribution/Baseline-Checks.md)                             | Secret scan, Workflow lint and Repository hygiene: what each reads and fails on, and how to fix a failure                                                            |
| [Content Checks](distribution/Content-Checks.md)                               | Prose lint, License check and Merge conflict: what each reads and fails on, and how to fix a failure                                                                 |
| [Pull Request Checks](distribution/Pull-Request-Checks.md)                     | Sign-off, Conventional commits and Branch flow: the rules each applies, and how to fix a failure                                                                     |
| [Dependency Review](distribution/Dependency-Review.md)                         | What fails the review, how a promotion and a private repository differ, and how to fix a failure                                                                     |
| [Pull Request Triage](distribution/Pull-Request-Triage.md)                     | Size label, Type and semver labels and Release preview: what each sets or notes, and how to fix what it reports                                                      |
| [Release](distribution/Release.md)                                             | The rules a version tag must pass, the release it drafts and how its notes are grouped, and each refusal                                                             |
| [CI Failure](distribution/CI-Failure.md)                                       | The issue that tracks a failing long-lived branch: when it opens, grows and closes, and how to fix a failure                                                         |

---

## 🔧 Operations

How every repository on the account is kept in line.

| Document                                                                   | Covers                                                                                                |
| :------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------- |
| [Repository Settings Workflow](operations/Repository-Settings-Workflow.md) | Its token, starting a run, what a run reads and changes, reading its summary, and failures            |
| [Discussion Posts](operations/Discussion-Posts.md)                         | The release post, the question pointer, the monthly summary, when posts close, and each warning       |
| [Daily Upkeep](operations/Daily-Upkeep.md)                                 | Handing answered items back to triage, closing stale ones, laying out bot pull requests, and failures |
| [Branch Cleanup](operations/Branch-Cleanup.md)                             | Which branches of closed pull requests it deletes or keeps, when it warns or fails, and its summary   |
| [Issue Status](operations/Issue-Status.md)                                 | What moves an issue's status label, the holds a person sets, the daily catch-up, and each failure     |

---

## 📖 References

What to look up: tables of what each file holds, what reads it, and where it is set out.

| Document                                                           | Covers                                                                                                                |
| :----------------------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------- |
| [Callers](references/Callers.md)                                   | Each caller's events, the workflows it calls, and what each calling job grants and passes                             |
| [Community Health Files](references/Community-Health-Files.md)     | Each default file served to the account's repositories, how GitHub picks it, and how a repository replaces it         |
| [Issue & Discussion Forms](references/Issue-&-Discussion-Forms.md) | Each issue, discussion and vulnerability report form: its fields, what it sets, and what a repository needs for it    |
| [Labels](references/Labels.md)                                     | Each shared label, with the form, workflow or script that sets, removes or reads it, and how every repository gets it |
| [Scripts](references/Scripts.md)                                   | Each script in `.github/scripts`: what runs it and on what event, what it reads and writes, its tests, and local runs |

---

## 🔗 See Also

- [Repository Defaults](../README.md): what this repository gives every repository on the account.
- [Standards](https://github.com/tannergolden/standards/blob/HEAD/docs/README.md): every rule these
  pages carry out.

---

<div align="center">

**How it works, kept beside the files that do the work.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
