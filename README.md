<!--
title: '🩺 COMMUNITY HEALTH DEFAULTS'
description: 'What this repository gives every repository on the account: the default community health files and forms GitHub serves, and the shared workflows each repository calls. Read it before you add, change or override a default, or call a workflow.'
type: index
keywords: [dot-github, community health files, inheritance, reusable workflows, callers, issue forms, discussion forms]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🩺 COMMUNITY HEALTH DEFAULTS

<a name="top"></a>

**The default community files and shared workflows behind every repository on this account.**

_What every repository shares is kept here once._

</div>

---

## 💡 What It Is

GitHub takes an account's defaults from its public **`.github`** repository. This one does two jobs
for every repository on the account:

- **It serves the defaults.** The code of conduct, the contributing and support guides, the
  security policy, the accessibility page, the issue, discussion and vulnerability report forms and
  the pull request template here are used by every repository that has no file of that kind, with
  nothing to copy. They stay here, outside each repository's files,
  history and clones.
- **It holds the shared workflows.** Reusable workflows check every change and keep issues and
  pull requests labeled, whatever the repository's language. GitHub inherits no workflow, so each
  repository runs them from a small caller of its own.

The [standards](https://github.com/tannergolden/standards) set the rules, and this repository
carries out the ones every repository shares. The [docs](docs/README.md) explain how.

Its [Discussions](https://github.com/tannergolden/.github/discussions) are the forum for every
repository on this account, where the defaults send questions and ideas.

---

## 🚀 Quick Start

- **To take the defaults**, do nothing: a repository without its own file of a kind uses the one
  here. It needs only the labels the forms set, as
  [Forms & Templates](docs/distribution/Forms-&-Templates.md#-labels-they-need) lists, or GitHub
  leaves them off.
- **To run the shared workflows**, copy the callers in
  [Caller Layout](docs/distribution/Caller-Layout.md#-the-caller-blueprint) and create the labels in
  [Maintaining This Repository](docs/operations/Maintaining-This-Repository.md#-labels-every-caller-needs).
- **To use a different file** in one repository, copy it to the same path there and edit it, as
  [Overriding A Default](docs/distribution/Community-Health-Files.md#-overriding-a-default)
  explains. That repository then stops following changes made here.

---

## 📖 Using It

### What The Defaults Rely On

Keep these true, or the defaults send people somewhere that doesn't work:

- **This repository stays public.** A private `.github` serves no defaults, and a public repository
  can call only public workflows.
- **Discussions stay on here**, with the Announcements, General, Ideas, Q&A and Show and tell
  categories the forms are named after, since the defaults send questions, ideas and some bug
  reports to them.
- **Private vulnerability reporting stays on here**, since the security policy sends reports here
  if a repository doesn't take them.
- **The [@tannergolden](https://github.com/tannergolden) profile lists a contact** the code of
  conduct, security policy and accessibility page give for private reports.
- **Each repository that takes the issue forms has their labels**, this one included.

[How GitHub Picks A File](docs/distribution/Community-Health-Files.md#-how-github-picks-a-file) sets
out GitHub's other rules, and
[Settings This Repository Relies On](docs/operations/Maintaining-This-Repository.md#-settings-this-repository-relies-on)
adds what the shared workflows need.

### Changing A Default

- **Be thorough, then cut.** Give readers everything they need to act on the first read, and
  nothing that could go stale.
- **Write as the repository it shows in.** A default reads as that repository's own file, so it
  says "this repository", not every repository on the account, and promises nothing a repository
  might not have, such as Issues or Discussions.
- **Keep private repositories out of the forum.** The defaults also serve private repositories,
  and the forum is public, so wherever a default sends people to the forum, it says what to do in
  a private one.
- **Keep the note that opens the first section of each document.** GitHub often links to this
  repository's copy of a default, so the note tells readers that "this repository" means the one
  they came from.
- **Link with absolute URLs**, so a link still works when GitHub shows the file from another
  repository.
- **Write nothing that dates.** No dates, version numbers, response times, names of buttons, tabs
  or menus, product names in examples, or claims about a repository's settings, so a default never
  needs editing because something changed.
- **Leave rights notices to this README.** Defaults also show in repositories with their own
  licenses, so no default states them.
- **Name each discussion form after its category.** GitHub uses a form only for the category whose
  slug matches its file name, so renaming or deleting a category means renaming or deleting its
  form.
- **Keep each form's labels here and in every repository that takes the forms.** A label a form sets
  must exist here and in the issue's repository, or GitHub leaves it off. Use labels from the
  standards' label registry, and create each one here too.
- **Check a form on GitHub before it merges**, as
  [Checking A Form](docs/distribution/Forms-&-Templates.md#-checking-a-form) sets out, since GitHub
  reports a form's mistakes only there.

### Changing A Workflow

A shared workflow runs in every repository that calls it, so it meets the rules in the standards'
[Universal Workflows](https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md)
before it lands here.
[Changing A Workflow](docs/operations/Maintaining-This-Repository.md#-changing-a-workflow) gives
the steps, and [Versioning & Rollout](docs/distribution/Versioning-&-Rollout.md) says how
repositories move to a later release.

---

## 📦 What's Here

The README and [AGENTS.md](AGENTS.md), the instructions for AI agents working here, sit at the root
beside `docs/`. Everything GitHub reads goes in `.github/`, at the path GitHub's documentation
gives for it.

| Path                                                          | What it holds                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| :------------------------------------------------------------ | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `.github/`                                                    | The default health files, forms and pull request template, listed in [What GitHub Serves][serves]                                                                                                                                                                                                                                                                                                                                                                              |
| `.github/workflows/`                                          | The reusable workflows, the `.github-<caller>.yml` callers that run them here, and `.github-settings.yml`, which applies the settings standards to every repository, as [How It Works][tree] maps                                                                                                                                                                                                                                                                              |
| `.github/scripts/`                                            | The scripts the workflows run: the settings workflow's, described in [Repository Settings Workflow](docs/operations/Repository-Settings-Workflow.md), the version checks of [Release](docs/references/Release-Workflow.md), which also give [Release Preview](docs/references/Pull-Request-Workflows.md#release-preview) the next version, and the **interface** check's, described in [What Breaks A Caller](docs/distribution/Versioning-&-Rollout.md#-what-breaks-a-caller) |
| `.github/dependabot.yml`                                      | Keeps the actions the workflows pin current                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `.github/zizmor.yml`                                          | zizmor's settings for this repository's own workflows                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `tests/`                                                      | The scripts' tests, which the `test` check runs on each pull request that changes the scripts, the workflows or them                                                                                                                                                                                                                                                                                                                                                           |
| `docs/`                                                       | How this repository works: its files, forms, workflows and callers, indexed in [Documentation](docs/README.md)                                                                                                                                                                                                                                                                                                                                                                 |
| `AGENTS.md`                                                   | How AI agents change this repository                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `.editorconfig`, `.gitattributes`, `.gitignore`, `CODEOWNERS` | The root files every repository holds, which Repository Hygiene checks                                                                                                                                                                                                                                                                                                                                                                                                         |

[serves]: docs/distribution/Community-Health-Files.md#-what-github-serves
[tree]: docs/introduction/How-It-Works.md#-whats-here

---

## 📚 GitHub's Pages

Where this README and GitHub's documentation disagree, GitHub's documentation is right. Look up
these pages there by title:

- _Creating a default community health file_: which files GitHub serves, and how it picks between
  copies.
- _Syntax for GitHub's form schema_: the fields forms are built from.
- _Syntax for issue forms_, _Syntax for discussion category forms_ and _Customizing the
  vulnerability reporting form_: each form's keys.
- _Reusing workflows_: how a caller runs a workflow kept in another repository.
- _About community profiles for public repositories_: the checklist of community files GitHub
  recommends.

---

## 📜 License

No license is granted: all rights reserved. Under GitHub's Terms of Service, other GitHub users can
still view and fork this public repository, as GitHub's page _Licensing a repository_ explains.

---

## 🔗 See Also

- [Documentation](docs/README.md): every page on how this repository's files, forms and workflows
  work.
- [AGENTS.md](AGENTS.md): how AI agents change the defaults and the workflows.
- [Contributing Guidelines](.github/CONTRIBUTING.md): how to propose and make a change here.
- [Security Policy](.github/SECURITY.md): how to report a vulnerability without making it public.
- [Standards Documentation](https://github.com/tannergolden/standards/blob/HEAD/docs/README.md):
  every engineering rule on this account.

---

<div align="center">

**Kept once, and used by every repository.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden). All rights reserved.

</div>
