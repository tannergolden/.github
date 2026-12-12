<!--
title: '🩺 REPOSITORY DEFAULTS'
description: 'What this repository gives every repository on the account: the default community health files and forms GitHub serves, and the shared workflows each repository calls. Read it before you add, change or override a default, or call a workflow.'
type: index
keywords: [dot-github, community health files, inheritance, reusable workflows, callers, issue forms, discussion forms]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🩺 REPOSITORY DEFAULTS

<a name="top"></a>

**The default community files and shared workflows behind every repository on this account.**

_What every repository shares is kept here once._

</div>

---

## 💡 What It Is

GitHub takes an account's defaults from its public **`.github`** repository. This one does two jobs
for every repository on the account:

- **It serves the defaults.** GitHub uses a community health file kept here, such as a code of
  conduct or a security policy, for every repository that has no file of that kind.
- **It holds the shared workflows.** Reusable workflows check every change, whatever the
  repository's language. GitHub inherits no workflow, so each repository runs them from a small
  caller of its own.

The [standards](https://github.com/tannergolden/standards) set the rules, and this repository
carries out the ones every repository shares.

---

## 🔢 Versions

Each release is tagged on the `Release` branch and numbered by
[Semantic Versioning](https://semver.org/). Before the first major version, a change that breaks a
caller raises the minor number and any other change the patch number.

---

## 📜 License

No license is granted: all rights reserved. Under GitHub's Terms of Service, other GitHub users can
still view and fork this public repository, as GitHub's page _Licensing a repository_ explains.

---

<div align="center">

**Kept once, and used by every repository.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden). All rights reserved.

</div>
