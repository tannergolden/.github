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
[Releases & Versioning][releases]. The Release caller runs it on every `v*.*.*` tag, and on each
release once it is published, as
[Caller Layout](../distribution/Caller-Layout.md) sets out. It builds nothing and uploads no
assets: a job that does goes after it in the caller, with `needs: release` and
`if: github.event_name == 'push'`, so it runs only once the tag passes, and not again when the
release is published.

| Check name          | Acts on                            | Calling job grants                                        |
| :------------------ | :--------------------------------- | :-------------------------------------------------------- |
| `release / Release` | A tag push, or a release published | `actions: read`, `contents: write`, `pull-requests: read` |

---

## ✅ What It Checks

A tag with a GitHub release, draft or published, has passed these checks; one without a release
was refused. The tag fails, and no release is drafted, unless:

1. **It is `v` and a Semantic Versioning 2.0.0 version**, such as `v1.4.0`. A pre-release is a
   release candidate, `-rc.` and a number, such as `v1.5.0-rc.1`, and passes only while
   `allow-prerelease` is on, as it is by default.
2. **It is annotated and signed, and GitHub shows it as Verified**, while `require-signed-tag` is
   on.
3. **It sits on the release branch**, or a candidate on the pre-release branch.
4. **It rises above every released version**, so a version never goes back, and no candidate
   comes after its own release. A stable version only has to rise above the stable releases, so a
   hotfix can ship while the next version is still a candidate.
5. **It moves one step from the highest stable version tag**: one number up by one, the numbers after it
   reset to `0`. A first release is `v0.1.0`, or `v1.0.0`. A refused tag left in place still
   holds its number, so the next tag moves past it.
6. **It moves from the previous release by at least the step its changes call for**, as
   [Releases & Versioning][releases] sets, a breaking change and a feature one step smaller before
   `1.0.0`. Each commit since the previous release counts by the `semver:` label of the pull
   request that merged it, which [Pull Request Labels](Pull-Request-Workflows.md#pull-request-labels)
   sets from its title and which also counts a deprecation. A commit no pull request merged counts
   by its Conventional Commits title. When nothing ships, every change `docs`, `test` or `ci` or labelled
   `semver: none`, there is nothing to release, and the tag fails.
7. **A candidate is the next one for its version**, counting up from `rc.1`, refused ones
   included, **and holds every hotfix on the release branch**. A hotfix not yet merged back fails
   it, with the steps to merge it back.
8. **A hotfix is a patch.** A tag on a commit with one parent on the release branch is a hotfix's
   squash commit, not a promotion's merge. Where the release and pre-release branches are the same
   branch, every commit has one parent, so no tag counts as a hotfix.
9. **A release holds its last candidate's code**: its tree matches the latest released candidate
   of the same version, so it ships what the pre-release branch validated.

The checks are in `release-version.py`, in `.github/scripts/` beside the workflow. The job finds
the commit the caller pinned in the run's list of the workflows it calls, which `actions: read`
reads, and checks out the script at that commit, so a release of the workflow and its script are
always one. [Release Preview](Pull-Request-Workflows.md#release-preview) runs the same script on
each promotion and hotfix pull request, and comments with the tag that passes these checks once it
merges.

---

## 📝 What It Drafts

- **A new release** gets notes GitHub generates from the merged pull requests since the previous
  release, and stays a draft for a person to read and publish, unless `draft` is off.
- **A draft the caller's build made before the tag existed**, with no notes yet, gets its notes
  filled in.
- **A release that already has notes, or is published**, is left as it is.

---

## 💬 What It Links

Each release starts a discussion in the `release-discussion-category`, Announcements by default, so
callers can ask about it in one place. A draft can't hold one: GitHub starts no discussion when a
draft that names a category is published. So the caller also runs this workflow when a release is
published, and that run only links the discussion. A release published at once, with `draft` off,
gets its discussion in the same run, since a release this run's token publishes starts no new run.

GitHub links a discussion once, so a release whose discussion was started by hand keeps it. A link
that fails warns and passes, since the release is already out: the warning says to check that
Discussions is on and the category exists. An empty category starts none.

---

## 🔧 Inputs And Outputs

| Input                         | Default            | Sets                                                                                      |
| :---------------------------- | :----------------- | :---------------------------------------------------------------------------------------- |
| `release-branch`              | The default branch | The branch every release tag must sit on                                                  |
| `prerelease-branch`           | The release branch | The branch every pre-release tag must sit on                                              |
| `require-signed-tag`          | `true`             | Refuse a tag that is lightweight, unsigned or not Verified                                |
| `allow-prerelease`            | `true`             | Accept a pre-release version, and mark its release as one                                 |
| `draft`                       | `true`             | Leave the release as a draft; false publishes it at once                                  |
| `release-discussion-category` | `Announcements`    | The Discussions category each published release starts a discussion in; empty starts none |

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
