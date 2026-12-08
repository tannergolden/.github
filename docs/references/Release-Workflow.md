<!--
title: '🚀 RELEASE WORKFLOW'
description: 'The reusable workflow the Release caller runs on a version tag: what it checks before drafting a release, its inputs, outputs and permissions. Look it up before you call it, tag a release, or add a build job after it.'
type: reference
keywords: [release, version tag, semantic versioning, signed tag, release notes, draft release]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🚀 RELEASE WORKFLOW

<a name="top"></a>

**What the release workflow checks on a version tag, and the release it drafts.**

_A tag is checked before anyone can ship it._

</div>

---

## 💡 What It Covers

`release.yml` checks a pushed version tag and drafts its GitHub release, for
[Releases & Versioning][releases]. The Release caller runs it on every `v*.*.*` tag, as
[Caller Layout](../distribution/Caller-Layout.md) sets out. It builds nothing and uploads no
assets: a job that does goes after it in the caller, with `needs: release`, so it runs only once the
tag passes.

| Check name          | Acts on    | Calling job grants |
| :------------------ | :--------- | :----------------- |
| `release / Release` | A tag push | `contents: write`  |

---

## ✅ What It Checks

The tag fails, and no release is drafted, unless:

1. **It is `v` and a Semantic Versioning 2.0.0 version**, such as `v1.4.0`. A pre-release, such as
   `v1.5.0-rc.1`, passes only while `allow-prerelease` is on, as it is by default.
2. **It is annotated and signed, and GitHub shows it as Verified**, while `require-signed-tag` is
   on.
3. **It sits on the release branch**, or a pre-release on the pre-release branch.
4. **It follows the previous stable release by exactly one step**, and that step is at least as
   large as the Conventional Commits since then call for, as [Releases & Versioning][releases]
   sets, before 1.0.0 included. A first release has nothing to follow.

---

## 📝 What It Drafts

- **A new release** gets notes GitHub generates from the merged pull requests since the previous
  release, and stays a draft for a person to read and publish, unless `draft` is off.
- **A draft the caller's build made before the tag existed**, with no notes yet, gets its notes
  filled in.
- **A release that already has notes, or is published**, is left as it is.

---

## 🔧 Inputs And Outputs

| Input                | Default            | Sets                                                       |
| :------------------- | :----------------- | :--------------------------------------------------------- |
| `release-branch`     | The default branch | The branch every release tag must sit on                   |
| `prerelease-branch`  | The release branch | The branch every pre-release tag must sit on               |
| `require-signed-tag` | `true`             | Refuse a tag that is lightweight, unsigned or not Verified |
| `allow-prerelease`   | `true`             | Accept a pre-release version, and mark its release as one  |
| `draft`              | `true`             | Leave the release as a draft; false publishes it at once   |

| Output         | Holds                                                       |
| :------------- | :---------------------------------------------------------- |
| `version`      | The version the tag names, without its `v`                  |
| `previous-tag` | The previous stable release tag, empty for a first release  |
| `bump`         | How the version moved: `major`, `minor`, `patch` or `first` |
| `release-url`  | The address of the release, draft or published              |

---

## 🔗 See Also

- [Versioning & Rollout](../distribution/Versioning-&-Rollout.md): how this repository releases
  itself with this workflow.
- [Caller Layout](../distribution/Caller-Layout.md#-the-caller-blueprint): the Release caller to
  copy.
- [Releases & Versioning][releases]: how every release is numbered, tagged and shipped.

[releases]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md

---

<div align="center">

**Checked, then drafted, then published by a person.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
