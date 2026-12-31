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

## 🔖 Releases

This repository follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html) (SemVer).
No version is chosen: each is counted from the `semver:` label every pull request carries, the first
release's too. That one goes out once the foundation is in place. The labels mean the same before
`v1.0.0` as after it.

Merging a promotion or a hotfix starts its release.
[Release Draft](docs/distribution/Release-Draft.md) opens it with its version and its notes, and
[Release Publish](docs/distribution/Release-Publish.md) waits for the checks after the merge, then
signs its tag and publishes it.
[Release Suggestion](docs/distribution/Release-Suggestion.md) keeps one issue that names the next
step, with a link to take it.
[Discussion Posts](docs/operations/Discussion-Posts.md) announces each full release in the
repository's discussions.

[`versioning.yml`](.github/versioning.yml) lists what does not ship. A change to those files alone
releases nothing.

---

## ✅ Checks

Run these from the root of a clone before you push. They are the checks the `test` and `lint` jobs
of [Integration](.github/workflows/.github-integration.yml) run on a pull request:

```bash
python3 -m unittest discover --start-directory tests --verbose
ruff check --select E,F,B --line-length 100 .github/scripts tests
ruff format --check --line-length 100 .github/scripts tests
```

They need Python 3.11 or later, Bash 5.1 or later, GNU's `find` and `wc`, `git`, `jq`, `yq`, and
`ruff` at the `lint` job's version. The runners' `yq` is mikefarah's, the Go one, so install
that: the one pip installs is kislyuk's, a different tool. Away from CI, each test that parses a
workflow file skips without `yq`, so the run passes without checking the workflows.

macOS carries Bash 3.2 and its own `find` and `wc`, and dozens of tests fail with them. There,
install Homebrew's `bash`, `findutils` and `coreutils`, and put the `gnubin` folder of the last two
first on your `PATH`.

---

## 📜 License

<!-- license: written from the license file, so change that file and not this block -->

No license is granted: all rights reserved.

| For you         | In short                                                                           |
| :-------------- | :--------------------------------------------------------------------------------- |
| **You may**     | View this repository, and fork it on GitHub, as GitHub's Terms of Service allow    |
| **You may not** | Copy, change, share or sell any of it, or use it in other work, without permission |
| **To ask**      | Contact [@tannergolden](https://github.com/tannergolden) before you use any of it  |

<!-- end of generated block -->

---

<div align="center">

**Kept once, and used by every repository.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden). All rights reserved.

</div>
