<!--
title: '🧩 HOW IT WORKS'
description: 'What this repository does for every other repository on the account: health files GitHub inherits, and reusable workflows each repository calls. Read it before you change either, or wonder why a repository needs a caller.'
type: guide
keywords: [dot-github, inheritance, reusable workflows, workflow_call, universal workflows]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🧩 HOW IT WORKS

<a name="top"></a>

**What this repository serves every repository, and why files and workflows arrive differently.**

_Health files are inherited; workflows are called._

</div>

---

## 💡 What It Is

`tannergolden/.github` does two jobs for every other repository on the account, and GitHub delivers
each one in its own way:

| Part                   | What it holds                                                                       | How a repository gets it                                                                          |
| :--------------------- | :---------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------ |
| Community health files | The code of conduct, contributing guide, security policy and the rest               | GitHub serves them to every repository that has none of its own                                   |
| Forms and templates    | Issue forms, discussion forms, the vulnerability form and the pull request template | The same inheritance, with the rules in [Forms & Templates](../distribution/Forms-&-Templates.md) |
| Reusable workflows     | The checks and upkeep every repository runs, whatever its language                  | Each repository calls them from a small caller of its own                                         |

The [standards][standards] are the engineering rules for every project. This repository is the
machinery that enforces some of them on every repository at once. A standard says what and why; this
repository's files carry it out, and these pages say how.

---

## 📞 Why Each Repository Calls

GitHub inherits health files from a `.github` repository, but never workflows. On a personal
account there is no way to run a central workflow in another repository without that repository
asking for it:

- **Rulesets that require a workflow** exist only for organizations and enterprises.
- **Workflow templates** come only from an organization's `.github` repository, and there only
  prefill a file the repository then holds.
- **Workflows are not community health files**, so no repository inherits one.

So each repository holds a caller: a workflow of its own whose jobs name a shared workflow with
`jobs.<id>.uses`, in the form `tannergolden/.github/.github/workflows/<file>.yml@<ref>`. The first
`.github` is this repository, the second its folder.
[Caller Layout](../distribution/Caller-Layout.md) gives the callers each repository copies, one for
each event.

A called workflow runs as part of the caller's run, so:

- **The `github` context is the caller's**, `github.repository`, `github.event` and `github.token`
  included; `env` is not passed in.
- **The caller sets the token's permissions** on the calling job, and the called workflow can only
  lower them.
- **A public repository can call only public workflows.** This repository stays public, so every
  repository can call it, and GitHub serves its health files only while it is public.
- **Reusable workflows sit directly in `.github/workflows/`**, since GitHub reads no subfolder
  there.

---

## ✅ What Belongs Here

A workflow lives in this repository only when it works the same in every repository, as
[Universal Workflows][universal] sets out: the standard states the rules, and where universal and
repository-specific workflows live. Every workflow here meets them in the same ways:

- **They read and never run.** They read Git history, Markdown, workflow files, labels, pull
  requests or what GitHub already works out, such as the dependency graph or the detected license.
- **They need almost no inputs.** Every input but License Check's `expected-license` has the
  standards' value as its default, so a caller passes one only where its repository differs. Only
  the repository can say which license it grants, so that one has no default.
- **They take only the caller's token**, open with `permissions: {}`, and grant each job what it
  needs, with a comment saying why.
- **They pin what they fetch**: actions by full commit SHA with a version comment, and each tool by
  version and SHA-256 checksum.
- **They cope with what a repository lacks**: a read-only token, a missing label, or pull requests
  or issues turned off, and warn rather than fail, as each reference page says.

What fails those rules stays in the repository that needs it:

| Left out                           | Why                                                                   |
| :--------------------------------- | :-------------------------------------------------------------------- |
| Code analysis, such as CodeQL      | It needs the repository's languages and build steps                   |
| Build, test and coverage           | They depend entirely on the project                                   |
| Formatting that commits            | It writes to the caller's branches and needs each project's formatter |
| Merging Dependabot's pull requests | A person merges into protected branches                               |
| OpenSSF Scorecard                  | Scorecard takes results only from a workflow in the repository itself |

Applying the standards' settings, labels and rulesets fails the rules too: it needs an administrator
token, which `GITHUB_TOKEN` can never be. It runs here instead, in one workflow that nothing calls
and a person starts, as
[Repository Settings Workflow](../operations/Repository-Settings-Workflow.md) sets out.

---

## 📦 What's Here

```text
tannergolden/.github
├── .github/
│   ├── <health files, forms and templates>   inherited by every repository
│   ├── dependabot.yml                        keeps the pinned actions current
│   ├── zizmor.yml                            zizmor's settings for this repository's own workflows
│   ├── scripts/
│   │   ├── release-version.py                the version checks, and the next version's note
│   │   ├── repository-settings.py            what the settings workflow runs
│   │   └── workflow-interface.py             the interface check: what could break a caller
│   └── workflows/
│       ├── .github-<caller>.yml              this repository's own callers, each named with an emoji
│       ├── .github-settings.yml              this repository's own: every repository's settings, by hand
│       └── <name>.yml                        the reusable workflows, grouped by the events that run them
├── docs/                                     these pages
├── tests/                                    the scripts' tests
├── .editorconfig                             with .gitattributes, .gitignore, CODEOWNERS and
├── .gitattributes                            README.md, the root files Repository Hygiene
├── .gitignore                                requires
├── AGENTS.md                                 instructions for AI agents working here
├── CODEOWNERS
└── README.md
```

- **A reusable workflow is named for what it does**, such as `baseline-checks.yml`, with no
  prefix, since callers type the name. Jobs that run on the same events share one file, so the
  Actions list stays short, and its name is plain.
- **A caller's name starts with its own emoji**, such as 🔀 Pull Request, so the Actions list sets
  the workflows that start runs apart from the ones they call.
- **This repository's own workflows start with `.github-`**, its name, to sort apart from reusable
  ones so none is called by mistake.
- **No caller meant for another repository lives here.** Their blueprint is in
  [Caller Layout](../distribution/Caller-Layout.md).

---

## 🔗 See Also

- [Community Health Files](../distribution/Community-Health-Files.md): which files GitHub serves
  from here, and when a repository's own file wins.
- [Caller Layout](../distribution/Caller-Layout.md): the callers that run this repository's
  workflows.
- [Universal Workflows][universal]: the rules a workflow meets to live here.
- [Continuous Integration & Delivery][cid]: the checks every change runs, and how a workflow is
  secured.

[standards]: https://github.com/tannergolden/standards/blob/HEAD/docs/README.md
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[cid]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md

---

<div align="center">

**Inherit what GitHub can serve; call what it cannot.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
