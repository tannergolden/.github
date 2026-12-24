<!--
title: '🩺 COMMUNITY HEALTH FILES'
description: 'Each default file this repository serves to the account's repositories: what it holds, whether GitHub serves it as a default, and how a repository replaces it with its own. Read it before you change a default, or before you give a repository its own copy.'
type: reference
keywords: [community health files, dot-github, default files, issue forms, discussion forms, pull request template, security policy, overrides]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🩺 COMMUNITY HEALTH FILES

<a name="top"></a>

**What each default file holds, and how a repository replaces it with its own.**

_Kept once here, and shown in every repository without its own._

</div>

---

## 💡 How The Defaults Work

The files directly in `.github/` are the account's defaults. GitHub shows each one in every
repository the account owns that has no file of that type, whatever that repository's visibility,
as long as this repository is public ([Creating a default community health file][gh-defaults]).
[Repository Settings][settings-covers] keeps it public for that reason. A repository holds its own
copy only where it needs something different, as [Community Health Files][hygiene-health] sets out.

This page is for the account's owner, for AI agents working in any repository on the account, and
for anyone who meets one of these files in a repository that does not hold it.

- **Nothing is copied.** A default never appears in another repository's file browser, Git history,
  clones or downloads ([GitHub][gh-defaults]). That is why GitHub takes no default license, and
  why [The License][hygiene-license] never comes from here.
- **A change reaches every repository at once.** It takes effect when it reaches this repository's
  default branch, with no release, as
  [Versioning & Rollout](../distribution/Versioning-&-Rollout.md) sets out.
- **Each file works from anywhere.** Every Markdown file here but the pull request template opens
  with a note that says whose file it is, and that a repository's own copy wins. Each links the
  others it names by full address, under `https://github.com/tannergolden/.github/blob/HEAD/`, so
  a link works from whichever repository shows it.

---

## 📋 The Files

Each row is a file or folder directly in [`.github/`](../../.github/). The last column says whether
GitHub serves it to repositories without their own, and the page that says so.

| File                                                                 | Holds                                                                                                                                                                                                                                                  | Served as a default                                                                                                                        |
| :------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------- |
| [`ACCESSIBILITY.md`](../../.github/ACCESSIBILITY.md)                 | The accessibility aim, where to report a barrier in public or in private, what a change keeps usable, and what a reporter can expect                                                                                                                   | Yes ([GitHub][gh-defaults])                                                                                                                |
| [`CODE_OF_CONDUCT.md`](../../.github/CODE_OF_CONDUCT.md)             | The behavior expected and the behavior not allowed, how to report a problem privately, and the steps of enforcement, adapted from the Contributor Covenant                                                                                             | Yes ([GitHub][gh-defaults])                                                                                                                |
| [`CONTRIBUTING.md`](../../.github/CONTRIBUTING.md)                   | How to propose and make a change: asking first, branches, commit messages, tests, the AI policy and the pull request process                                                                                                                           | Yes. GitHub links it to anyone who opens an issue or pull request in a repository without its own ([GitHub][gh-defaults])                  |
| [`FUNDING.yml`](../../.github/FUNDING.yml)                           | The links behind the Sponsor button: the owner's GitHub Sponsors account. A repository shows the button only once its **Sponsorships** feature is on ([GitHub][gh-funding])                                                                            | Yes, and only from `.github/` ([GitHub][gh-defaults])                                                                                      |
| [`GOVERNANCE.md`](../../.github/GOVERNANCE.md)                       | Who runs the account's repositories, how decisions are made, how changes land, and how someone becomes a maintainer                                                                                                                                    | No. GitHub does not use it as a default for other repositories ([GitHub][gh-dot-github]), so the contributing guide links to it by address |
| [`SECURITY.md`](../../.github/SECURITY.md)                           | How to report a vulnerability privately, what to include, response times, safe harbor and the protections every repository has. Where a repository does not offer private vulnerability reporting, it asks for the report here, naming that repository | Yes ([GitHub][gh-defaults])                                                                                                                |
| [`SUPPORT.md`](../../.github/SUPPORT.md)                             | Where to ask a question, report a problem or request a change, which form or discussion category fits each, and what help to expect                                                                                                                    | Yes ([GitHub][gh-defaults])                                                                                                                |
| [`VULNERABILITY_REPORT.yml`](../../.github/VULNERABILITY_REPORT.yml) | The form a private vulnerability report fills in, in place of GitHub's built-in form                                                                                                                                                                   | Yes, and only from `.github/` ([GitHub][gh-vuln-form])                                                                                     |
| [`pull_request_template.md`](../../.github/pull_request_template.md) | The sections of every pull request description, comments that say how to fill in each one, and the checks to make before asking for review                                                                                                             | Yes, as a pull request template ([GitHub][gh-defaults])                                                                                    |
| [`ISSUE_TEMPLATE/`](../../.github/ISSUE_TEMPLATE/)                   | The issue forms, and `config.yml`, which turns off blank issues and links to the support guide and the security policy                                                                                                                                 | Yes, as one folder ([GitHub][gh-defaults])                                                                                                 |
| [`DISCUSSION_TEMPLATE/`](../../.github/DISCUSSION_TEMPLATE/)         | A form for each discussion category, named for the category's slug: `announcements.yml`, `general.yml`, `ideas.yml` and `q-a.yml`                                                                                                                      | Yes ([GitHub][gh-defaults])                                                                                                                |

[Issue & Discussion Forms](Issue-&-Discussion-Forms.md) lists each form's fields, and the labels
each issue form sets.

---

## 🧩 The Forms

The form folders and `VULNERABILITY_REPORT.yml` shape what a person can post, not only what
they read:

- **Issue forms set labels.** Each sets its own `type:` label and `status: needs triage`, as
  [Who Applies Which][labels-who] lists. GitHub needs a label a form sets to exist in this
  repository and in every repository that uses the form ([GitHub][gh-defaults]). The
  [settings workflow](../operations/Repository-Settings-Workflow.md) creates the shared labels in
  each repository.
- **Blank issues are off.** With `blank_issues_enabled: false`, people with the Read or Triage role
  see only the configured templates. People with write access still see a blank issue, marked
  **Maintainers only** ([Configuring issue templates][gh-issue-config]).
- **Discussion forms match their category by file name.** A form for the Announcements category is
  `announcements.yml`, after the category's slug
  ([Creating discussion category forms][gh-discussion-forms]).
- **A vulnerability report form GitHub cannot read falls back.** If GitHub cannot parse or validate
  it, reporters see GitHub's built-in form ([GitHub][gh-vuln-form]).

---

## 🔁 Replacing A Default

A repository replaces a default by holding its own file of that type. GitHub looks in the
repository first, and uses the file here only when it finds none ([GitHub][gh-defaults]).

| File                                                                                     | Where a repository's own copy goes                                                                                                                                  | What it replaces                                                                                |
| :--------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------ | :---------------------------------------------------------------------------------------------- |
| `ACCESSIBILITY.md`, `CODE_OF_CONDUCT.md`, `CONTRIBUTING.md`, `SECURITY.md`, `SUPPORT.md` | `.github/`, the root or `docs/`. GitHub takes the first it finds in that order, and looks here in the same order ([GitHub][gh-defaults])                            | The default of that type                                                                        |
| `pull_request_template.md`                                                               | `.github/`, the root or `docs/`, or a `PULL_REQUEST_TEMPLATE/` folder in any of them to hold several templates ([Creating a pull request template][gh-pr-template]) | The default template                                                                            |
| `FUNDING.yml`                                                                            | `.github/FUNDING.yml`, and nowhere else ([GitHub][gh-defaults])                                                                                                     | The default sponsor links                                                                       |
| `VULNERABILITY_REPORT.yml`                                                               | `.github/VULNERABILITY_REPORT.yml` or `.github/VULNERABILITY_REPORT.yaml` ([GitHub][gh-vuln-form])                                                                  | The default form, since a repository's own takes precedence                                     |
| `ISSUE_TEMPLATE/`                                                                        | `.github/ISSUE_TEMPLATE/`, with any valid issue template or `config.yml`                                                                                            | Every default issue form and `config.yml` at once ([GitHub][gh-defaults])                       |
| `DISCUSSION_TEMPLATE/`                                                                   | `.github/DISCUSSION_TEMPLATE/`, a form named for each category's slug ([GitHub][gh-discussion-forms])                                                               | Not stated by GitHub. Discussion Posts takes it in place of the default for that category alone |
| `GOVERNANCE.md`                                                                          | Wherever the repository chooses: GitHub serves no default ([GitHub][gh-dot-github])                                                                                 | This one, for that repository, as the note in this one says                                     |

Before you give a repository its own copy:

- **Hold one only where the repository needs something different**, as
  [Community Health Files][hygiene-health] sets out, so a change here keeps reaching it.
- **Keep an accessibility report among its own issue forms**, as [Reports & Fixes][a11y-reports]
  requires, since GitHub then serves none of the forms here.
- **Replace the defaults that link the one you replace.** A default the repository still takes
  links the account's copy by full address, and that copy's note tells the reader to follow the
  repository's own. To find each one, search `.github/` here for the name of the file you replace.
  So a repository with its own `SECURITY.md`, `SUPPORT.md`, `ACCESSIBILITY.md` or `CONTRIBUTING.md`
  keeps its own `ISSUE_TEMPLATE/` too, whose links point at its own copies. One with its own
  `SECURITY.md` keeps its own copy of each of these it takes from here, since each links the
  account's:
  - [`pull_request_template.md`](../../.github/pull_request_template.md)
  - [`CONTRIBUTING.md`](../../.github/CONTRIBUTING.md)
  - [`GOVERNANCE.md`](../../.github/GOVERNANCE.md), which a repository takes only through a link,
    such as the contributing guide's
  - [`SUPPORT.md`](../../.github/SUPPORT.md)
  - [`config.yml`](../../.github/ISSUE_TEMPLATE/config.yml) and each issue form in
    `ISSUE_TEMPLATE/`
  - [`general.yml`](../../.github/DISCUSSION_TEMPLATE/general.yml),
    [`ideas.yml`](../../.github/DISCUSSION_TEMPLATE/ideas.yml) and
    [`q-a.yml`](../../.github/DISCUSSION_TEMPLATE/q-a.yml) in `DISCUSSION_TEMPLATE/`

---

## 🤖 Files The Workflows Read

Some universal workflows read these files at run time. Each takes the repository's own copy, and
falls back to the one here only where GitHub would:

| File                             | Read by                                                                                                  | Which copy it takes                                                                                                                                   |
| :------------------------------- | :------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pull_request_template.md`       | [Daily Upkeep](../operations/Daily-Upkeep.md)'s Bot pull requests job, to lay out each bot's description | The repository's `.github/`, root, then `docs/`, in lowercase or capitals, then the same places here. Its summary names the template it used          |
| `DISCUSSION_TEMPLATE/<slug>.yml` | [Discussion Posts](../operations/Discussion-Posts.md), to fill in each post                              | The repository's own form for the category, on its default branch, or else the one here. A form here is read at the commit the workflow runs from     |
| `.github/release.yml`            | [Release](../distribution/Release.md), to sort the release notes into groups                             | The repository's own only, on the tag or the default branch: GitHub never takes it from here. Without one, the notes have no groups and the job warns |

---

## 🏠 Files For This Repository Only

These files in `.github/` configure this repository alone. A copy here configures no other
repository, so each repository that wants one holds its own:

| File                                             | Holds                                                                                                                                                           | Why it reaches no other repository                                                                                                                                                                                                                                      |
| :----------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`dependabot.yml`](../../.github/dependabot.yml) | Weekly updates of the actions this repository's workflows pin, a week after each release, with `build` titles and branches, and minor and patch updates grouped | GitHub reads it in its own repository only: one here configures no other ([GitHub][gh-dot-github]). Each repository sets its own, as [Version Updates][dependabot] sets out                                                                                             |
| [`release.yml`](../../.github/release.yml)       | The groups the release notes sort pull requests into, by label, with the promotions left out                                                                    | GitHub reads it in its own repository only ([GitHub][gh-dot-github]). [Release](../distribution/Release.md) says to copy it to sort another repository's notes the same way                                                                                             |
| [`zizmor.yml`](../../.github/zizmor.yml)         | zizmor's settings for this repository's own workflows, which turn off its `self-repository` rule                                                                | zizmor reads the configuration file of the repository it checks, as [Baseline Checks](../distribution/Baseline-Checks.md) says. Another repository needs none for its calls here, which [Workflow lint](../distribution/Baseline-Checks.md#workflow-lint) judges itself |

---

## ✏️ Changing A Default

- **Change it here, by pull request.** Every repository without its own copy shows the change once
  it merges into the default branch, as
  [Versioning & Rollout](../distribution/Versioning-&-Rollout.md) sets out.
- **Undo it with a revert.** A default has no release to go back to, so a revert that reaches the
  default branch puts the previous version back everywhere, as
  [Rolling Back](../distribution/Versioning-&-Rollout.md#-rolling-back) sets out.
- **Keep each file's name and place.** The files, and the contact links in
  [`config.yml`](../../.github/ISSUE_TEMPLATE/config.yml), link each other by full address, so a
  renamed or moved file leaves those links broken in every repository.
- **Release the check before you change what it judges.** The template's Validation list and the
  contributing guide's title, commit and branch rules change everywhere on merge.
  [Pull Request Checks](../distribution/Pull-Request-Checks.md) judges them at each repository's
  pin. So first release a check that takes both forms, and move every repository's pins to it. Only
  then change the file. Dropping the earlier form later is a breaking change, since a repository's
  own template may still use it.
- **Add a label before a form sets it.** Change the shared labels first, as
  [Adding & Changing Labels][labels-changing] sets out, then have the owner run the settings
  workflow.

---

## 🔗 See Also

- [Repository Hygiene][hygiene-health]: which files every repository holds, and which come from
  here.
- [Issue & Discussion Forms](Issue-&-Discussion-Forms.md): the fields of each form.
- [Versioning & Rollout](../distribution/Versioning-&-Rollout.md): what reaches a repository when.
- [Security & Secrets][taking-reports]: how vulnerability reports arrive and are handled.
- [Pull Requests & Code Reviews][pr-body]: the parts every pull request description holds.
- [Repository Labels][labels-who]: the labels the issue forms set.
- [Documentation](../README.md): every page about what this repository provides.

[hygiene-health]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#community-health-files
[hygiene-license]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#the-license
[settings-covers]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md#-what-it-covers
[a11y-reports]: https://github.com/tannergolden/standards/blob/HEAD/docs/technical/Accessibility.md#-reports--fixes
[labels-who]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#-who-applies-which
[labels-changing]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#-adding--changing-labels
[taking-reports]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md#taking-reports
[pr-body]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-the-title--body
[dependabot]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md#version-updates
[gh-defaults]: https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/creating-a-default-community-health-file
[gh-dot-github]: https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-dot-github-directories-and-repositories
[gh-vuln-form]: https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository#customizing-the-vulnerability-reporting-form
[gh-funding]: https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/displaying-a-sponsor-button-in-your-repository
[gh-pr-template]: https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/creating-a-pull-request-template-for-your-repository
[gh-issue-config]: https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/configuring-issue-templates-for-your-repository
[gh-discussion-forms]: https://docs.github.com/en/discussions/managing-discussions-for-your-community/creating-discussion-category-forms

---

<div align="center">

**Written once here, and shown wherever a repository has none of its own.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
