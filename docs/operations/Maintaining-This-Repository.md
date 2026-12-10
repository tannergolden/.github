<!--
title: '🔧 MAINTAINING THIS REPOSITORY'
description: 'How this repository keeps its pinned actions and tools current, which labels and settings its workflows rely on, and the steps for adding or changing a shared workflow. Read it before you raise a pin, create labels for a caller, or touch a workflow.'
type: guide
keywords: [dependabot, pinned actions, checksums, zizmor, labels, actions settings, new workflow]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🔧 MAINTAINING THIS REPOSITORY

<a name="top"></a>

**How this repository keeps its pins current, what it relies on, and how a workflow changes.**

_Every pin is current, every label exists, and every change lands with its page._

</div>

---

## 💡 What It Covers

This repository's workflows run in every repository, so they are kept to a higher bar than one
repository's own. This page covers the upkeep: the pins [Dependency Management][dependencies]
keeps current, the labels and settings the workflows assume, and the path a workflow change takes.
The rules a workflow meets are in [Universal Workflows][universal].

---

## 📌 Keeping Pins Current

**Actions** are pinned by full commit SHA with their version in a comment. `.github/dependabot.yml`
keeps them current:

- **It checks the `github-actions` ecosystem weekly**, and proposes a release only once it is a
  week old.
- **Minor and patch updates arrive together** in one pull request; each major update arrives alone.
- **Its titles start `build(deps):`** and its branches `build/`, in lowercase with hyphens, so they
  pass [Commit Lint](../references/Pull-Request-Workflows.md#commit-lint) and
  [Branch Flow](../references/Pull-Request-Workflows.md#branch-flow).

**Tools inside `run:` steps** are invisible to Dependabot. Each is pinned by version and hash
beside its check, and raised by hand, with the new hash, in a pull request of its own:

| Tool              | Workflow      | How the download is checked                                      |
| :---------------- | :------------ | :--------------------------------------------------------------- |
| Gitleaks          | Secret Scan   | The release archive's SHA-256, with `sha256sum --check --strict` |
| actionlint        | Workflow Lint | The release archive's SHA-256, with `sha256sum --check --strict` |
| zizmor            | Workflow Lint | `pip install --require-hashes` against its SHA-256               |
| typos             | Prose Lint    | `pip install --require-hashes` against its SHA-256               |
| lychee            | Prose Lint    | The release archive's SHA-256, with `sha256sum --check --strict` |
| markdownlint-cli2 | Prose Lint    | Its container image, pulled by digest and run with no network    |
| Prettier          | Prose Lint    | The npm package's SHA-256, with `sha256sum --check --strict`     |

Take a new checksum or digest from the tool's own release, never from a mirror or a fork, and
check it yourself before you commit it.

---

## 🔎 Linting This Repository

This repository's own callers run [Workflow Lint](../references/Check-Workflows.md#workflow-lint)
on every pull request and every push to a long-lived branch, so every workflow here passes actionlint
and zizmor before any repository can pin it.
`.github/zizmor.yml` turns off one audit, `self-repository`: it asks for `$/` in place of `./` in a
local `uses:`, which adds nothing for a reusable workflow, since GitHub resolves both to the
caller's own commit, and actionlint rejects `$/`. Turn it back on once actionlint accepts `$/`.

---

## 🔖 Labels Every Caller Needs

Every workflow but Stale checks that a label exists before it adds one, and warns when it does not;
Stale hands its labels to `actions/stale` as they are. So every caller, this one included, creates
these labels from [Repository Labels][labels]:

| Workflow or file    | Labels                                                                                                                                          |
| :------------------ | :---------------------------------------------------------------------------------------------------------------------------------------------- |
| Issue forms         | Each form's `type:` label, and `status: needs triage`                                                                                           |
| Pull Request Size   | `size: extra small`, `size: small`, `size: medium`, `size: large`, `size: extra large`                                                          |
| Pull Request Labels | A `type:` label for each title type, `semver: major`, `semver: minor`, `semver: patch` and `semver: none`; it reads `type: deprecation`         |
| Needs Info          | `status: needs info`, `status: stale` and `status: needs triage`                                                                                |
| Stale               | `status: needs info`, `status: stale`, and the exempt `pinned`, `status: blocked`, `status: on hold`, `priority: critical` and `priority: high` |
| Issue Status        | `status: needs review`, `status: in progress` and `status: awaiting release`                                                                    |
| Merge Conflict      | `status: conflict`                                                                                                                              |
| CI Failure          | `ci: failure`                                                                                                                                   |

Each workflow takes its labels as inputs, so the table holds the defaults. Creating, renaming or
deleting a label is the owner's call.

---

## 🔐 Settings This Repository Relies On

The settings the health files rely on, such as public visibility, Discussions and private
vulnerability reporting, are in the [README](../../README.md). The workflows add these, as
[Repository Settings][settings] and [Branch Protection][protection] set out, and the
[Repository Settings Workflow](Repository-Settings-Workflow.md) applies them:

- **Actions may run** `actions/checkout`, `actions/setup-node`, `actions/dependency-review-action`
  and `actions/stale`, the only actions the workflows use, each pinned by full commit SHA.
- **Release immutability is on**, so a published release's tag cannot move under a caller.
- **A tag ruleset on `v*.*.*`** blocks moving or deleting a tag before its release is published.
  Only a repository admin may bypass it. The bypass exempts them from every rule in it, so use it
  only to delete a tag [Release](../references/Release-Workflow.md) refused, which never had a
  release.
- **Issues are on**, so [CI Failure](../references/Check-Workflows.md#ci-failure) has somewhere to
  track a failing branch.
- **Discussions has an Announcements category**, where each published release starts its
  discussion, as [Release](../references/Release-Workflow.md#-what-it-links) sets out.

---

## 🧰 Changing A Workflow

1. **Check it against [Universal Workflows][universal]**, and the summary in
   [AGENTS.md](../../AGENTS.md). A workflow that needs the caller's code, setup or secrets belongs
   in the caller's own repository instead.
2. **Add it to the group of shared jobs that runs on exactly its events**, such as Baseline Checks,
   or start a group of its own with a plain name, called by local path from the caller of each of
   its events, and from the same callers in the
   [blueprint](../distribution/Caller-Layout.md#-the-caller-blueprint), never from a new caller.
   Every job in a group runs on every event that starts it, so none lists as a skipped check. A job
   that judges a change also joins `CHECK_JOBS` in the settings script, so rulesets require it.
3. **Describe it on its reference page in the same change**: what it checks, its inputs, the
   permissions its calling job grants, its events, and what it does on a read-only run or with a
   feature turned off.
4. **Mark a breaking change** as [Versioning &
   Rollout](../distribution/Versioning-&-Rollout.md#-what-breaks-a-caller) sets out.
5. **Let this repository's own callers run it on the pull request.** They call it by local path, so
   they test the changed version.

---

## 🔗 See Also

- [Caller Layout](../distribution/Caller-Layout.md): where a workflow is called from.
- [Versioning & Rollout](../distribution/Versioning-&-Rollout.md): how a change reaches other
  repositories.
- [Dependency Management][dependencies]: how every pin is chosen and kept current.

[dependencies]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[settings]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md
[protection]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md

---

<div align="center">

**Kept current here, so every caller can trust what it pins.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
