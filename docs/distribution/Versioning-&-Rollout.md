<!--
title: '🏷️ VERSIONING & ROLLOUT'
description: 'How this repository is released, what counts as a breaking change for the repositories that call it, and how a repository adopts or moves to a release. Read it before you release this repository or change the release a repository pins.'
type: guide
keywords: [release, semantic versioning, immutable release, pin, breaking change, upgrade, rollout]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🏷️ VERSIONING & ROLLOUT

<a name="top"></a>

**How this repository is released, what breaks a caller, and how a repository moves to a release.**

_Every repository runs a release it chose, and moves when it chooses._

</div>

---

## 💡 What It Covers

Other repositories pin this repository's workflows to one of its releases, so a change here reaches
them only when each one moves its pin. This page covers how those releases are made and adopted.
This repository follows [Releases & Versioning][releases] like any repository, and pins as
[Continuous Integration & Delivery][cid] requires of every reusable workflow from another
repository.

---

## 🚀 Releasing This Repository

1. **The change reaches `Release`** along the branch flow of
   [Branching Strategy & Workflow][branching], checked by this repository's own callers.
2. **The owner pushes a signed, annotated `v<major>.<minor>.<patch>` tag** on `Release`, or a
   pre-release tag on `Preview`.
3. **🏷️ Release Tag checks the tag** with [Release](../references/Release-Workflow.md) and
   drafts the GitHub release with notes from the merged pull requests.
4. **The owner reads and publishes the draft.** With release immutability on, a published release's
   tag can no longer move or be deleted, so the version in a caller's comment stays true to the
   commit it pins.

A tag ruleset on `v*.*.*` blocks moving or deleting a tag before its release is published, since
immutability starts only then. A repository admin may bypass it, which exempts them from every rule
in it, so the bypass is used for one thing only: to delete a tag 🏷️ Release Tag refused, which never
had a release, so its version can be tagged again on the right commit. Leaving it in place works
too, since the next tag moves past it. Both settings are listed in [Maintaining This
Repository](../operations/Maintaining-This-Repository.md#-settings-this-repository-relies-on).

There is no moving tag such as `v1`. A tag can move under every caller at once; a commit cannot.

---

## 💥 What Breaks A Caller

A change that can turn a passing caller red, or stop it running, is a breaking change. Mark it
with a `!` and a `BREAKING CHANGE:` footer, as [Conventional Commits][commits] sets, so the release
moves by the step [Releases & Versioning][releases] calls for. A reusable workflow's interface is
everything a calling job depends on:

| Part                 | Breaking                                                                     | Not breaking                                 |
| -------------------- | ---------------------------------------------------------------------------- | -------------------------------------------- |
| **The workflow**     | Removing or renaming it, or removing its `workflow_call` trigger             | Adding one                                   |
| **Inputs**           | Removing or renaming one, adding or making one required, changing its type   | Adding an optional one                       |
| **Defaults**         | A change that makes a repository that passed now fail                        | A change no caller can see                   |
| **Outputs**          | Removing or renaming one                                                     | Adding one                                   |
| **Secrets**          | Removing or renaming one, or adding or making one required                   | Adding an optional one                       |
| **Permissions**      | Asking the calling job for a scope or level it did not grant                 | Asking for less                              |
| **Job names**        | Renaming or removing a job, or changing its matrix, which renames its checks | Adding a job                                 |
| **Runner and tools** | Dropping a runner or tool version a caller's steps rely on                   | Moving to a newer runner the callers can use |
| **Deprecation**      | Removing the deprecated part, in the next major release                      | Marking it deprecated, which is a minor step |

The **lint** check on every pull request here compares each reusable workflow on the base with its
copy on the head. It is one of the own checks the rulesets require, so a red run blocks the merge.
It fails when a change to a workflow, its inputs, outputs, secrets, permissions or job names could
break a caller and the pull request is not marked breaking. It points out a changed default without
failing, since only a reader can tell whether a caller relies on it, and it cannot see runners,
tools or deprecations: a reviewer judges those.

When the check flags a change that breaks no caller, such as renaming a job no ruleset requires
yet, add a line to the pull request's description that starts with `Not breaking:` and gives the
reason. The run passes and lists what it let through, so the reason stays on the record.

---

## 🔄 Moving A Repository To A Release

1. **Read the release notes** from the release it pins to the one it moves to, for breaking changes
   and the labels or inputs they need.
2. **Change every reference to `tannergolden/.github` in its callers in one pull request**: each
   `@<release-commit>` to the new release's full commit SHA, and each `# <version>` comment to its
   tag.
3. **Let the pull request's own run prove it.** Every caller runs on its pull request, so a new
   check that fails shows before the merge.
4. **Update the branch rulesets** if a check name changed, in the same step as the merge.

A repository adopting the shared workflows for the first time follows [Caller
Layout](Caller-Layout.md), creates the labels in [Maintaining This
Repository](../operations/Maintaining-This-Repository.md#-labels-every-caller-needs), and copies its
required check names from its first run.

---

## ❓ Open Questions

GitHub does resolve a 64-character SHA-256 commit ID in `uses:`: a call to Hygiene pinned that way
started and ran, tested on 2026-12-06. These are not yet settled, so nothing here should rest on
them:

| Question                                                                                              | Where it matters                                                                                                                                                                                            |
| :---------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Whether GitHub's policy requiring actions pinned to a full commit ID counts a 64-character SHA-256 ID | Every caller pin, once the settings workflow turns the policy on. If it does not, the fallback is the immutable release's full tag, such as `@v1.0.0`, which needs the owner's override of the pinning rule |
| Whether Dependabot updates a 64-character pin to `tannergolden/.github` when it releases              | Every caller's updates. If it does not, each caller's pin is bumped by hand after each release                                                                                                              |
| Whether Dependabot always signs off as `support@github.com`, as its commits show                      | [Sign-off](../references/Check-Workflows.md#sign-off)'s default for Dependabot; GitHub does not document the address                                                                                        |
| Whether a calling job's `permissions:` can raise the token of a run Dependabot starts                 | The workflows treat a run Dependabot starts as read-only, as they treat a fork's                                                                                                                            |

---

## 🔗 See Also

- [Caller Layout](Caller-Layout.md): the callers that hold the pins.
- [Release Workflow](../references/Release-Workflow.md): how a tag is checked and its release
  drafted.
- [Releases & Versioning][releases]: how every release on the account is numbered and shipped.

[releases]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md
[cid]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md
[branching]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md
[commits]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md

---

<div align="center">

**A release pins a commit, and the comment says which.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
