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

Start with [Calling The Workflows](docs/distribution/Calling-The-Workflows.md) to call the workflows
from a repository, or with [Community Health Files](docs/references/Community-Health-Files.md) to
replace a default.

---

## 💬 Getting Help

- **Ask a question or suggest a change** in this repository's
  [Discussions](https://github.com/tannergolden/.github/discussions), as the
  [support guide](.github/SUPPORT.md) says.
- **Report a vulnerability privately**, as the [security policy](.github/SECURITY.md) says, never in
  an issue or a discussion.
- **[@tannergolden](https://github.com/tannergolden) maintains it.**

---

## 🚀 Releases

This repository follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html) (SemVer).
A repository calls the workflows at a release's version tag, such as `v1.2.0`.
[Versioning & Rollout](docs/distribution/Versioning-&-Rollout.md) sets out which changes break a
caller and so take the next MAJOR version.

Before each MINOR or MAJOR release after `v1.0.0`, its candidate soaks in a repository that pins it,
for at least 7 full days from its publication. The soak covers days 1 to 7 of a month, when the
monthly summary posts. So each [scheduled run](docs/references/Callers.md#-schedule), the monthly
summary included, runs on the candidate before its release. A fix means another candidate, which
soaks again from its own publication.

---

## ✅ Checks

Run these from the root of a clone before you push. They are the checks the `test` and `lint` jobs
of [Integration](.github/workflows/.github-integration.yml) run on a pull request:

```bash
python3 -m unittest discover --start-directory tests --verbose
ruff check --select E,F,B --line-length 100 .github/scripts tests
ruff format --check --line-length 100 .github/scripts tests
BASE="$(git merge-base origin/Development HEAD)" python3 -I .github/scripts/workflow-interface.py
```

They need Python 3.11 or later, Bash 5.1 or later, GNU's `find` and `wc`, `git`, `jq`, `yq`, and
`ruff` at the `lint` job's version. The runners' `yq` is mikefarah's, the Go one, so install
that: the one pip installs is kislyuk's, a different tool. Away from CI, each test that parses a
workflow file skips without `yq`, so the run passes without checking the workflows.

macOS carries Bash 3.2 and its own `find` and `wc`, and dozens of tests fail with them. There,
install Homebrew's `bash`, `findutils` and `coreutils`, and put the `gnubin` folder of the last two
first on your `PATH`.

The last command compares each shared workflow on `BASE` with your working tree. `BASE` is the
commit where your branch left `Development`, so a change merged there since does not count as yours.
Unlike the `lint` job, it runs your working tree's script, not the base's copy, and reads no pull
request title or description. So a change the check lists fails here even once the pull request
marks it. [Checking The Interface][interface] explains the check and how to give it the title and
description.

[Scripts](docs/references/Scripts.md#-running-one-locally) shows how to run one script's tests.
[Running The Checks Locally][checks-locally] adds the workflow and Markdown checks a pull request
also runs, and the version each tool is pinned to.

[interface]: docs/distribution/Changing-A-Universal-Workflow.md#-checking-the-interface
[checks-locally]: docs/distribution/Changing-A-Universal-Workflow.md#-running-the-checks-locally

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
