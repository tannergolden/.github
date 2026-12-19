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

## 📚 Documentation

The [documentation](docs/README.md) says how each part of this repository works, and links to the
standard behind it. [Versioning & Rollout](docs/distribution/Versioning-&-Rollout.md) says what a
release holds and how each repository moves to one.

---

## 🚀 Releases

This repository follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html) (SemVer).
A repository calls the workflows at a release's version tag, such as `v1.2.0`.
[Versioning & Rollout](docs/distribution/Versioning-&-Rollout.md) sets out which changes break a
caller and so take the next MAJOR version.

Before a MINOR or MAJOR release, its candidate soaks in a repository that pins it, for at least 7
full days from its publication. The soak covers days 1 to 7 of a month, when the monthly summary
posts. So each [scheduled run](docs/references/Callers.md#-schedule), the monthly summary included,
runs on the candidate before its release. A fix means another candidate, which soaks again from its
own publication.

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
