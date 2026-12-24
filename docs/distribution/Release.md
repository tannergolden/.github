<!--
title: '🚀 RELEASE'
description: 'What the Release workflow checks on a pushed version tag, the GitHub release it drafts and how its notes are grouped, its outputs, and what its run summary shows. Read it when a tag is refused, or before you call the workflow or change it.'
type: reference
keywords: [version tag, semantic versioning, release candidate, signed tag, draft release, release notes, semver label, hotfix]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🚀 RELEASE

<a name="top"></a>

**Checks each pushed version tag against the release rules, then drafts its GitHub release.**

_Every version checked before anyone can pin it._

</div>

---

## 💡 What It Does

[`release.yml`](../../.github/workflows/release.yml) holds one job, **Release**. It checks a pushed
version tag against [Releases & Versioning][releases], then drafts the tag's GitHub release with
notes drawn from the merged pull requests. It reads how far each change moves the version from its
pull request's `semver:` label, or from its [Conventional Commits][conventional] title where it has
none. The job is alone in its group, so it keeps a file of its own, as
[Grouping Shared Jobs By Event][grouping] sets out.

This repository's [🏷️ Release Tag](../../.github/workflows/.github-release-tag.yml) caller calls it
on each pushed tag that matches `v*.*.*`, and on each published release, as
[Callers](../references/Callers.md) shows.

It builds nothing, uploads no assets and posts nothing to Discussions:
[Discussion Posts](../operations/Discussion-Posts.md) announces a full release once it
is published. [Versioning & Rollout](Versioning-&-Rollout.md) says how this repository cuts its own
release, and how a repository moves to one.

---

## 🔧 The Jobs

### Release

The job runs when its caller runs on a tag, such as a pushed version tag, or on a release event. On
a release event, every step but the summary skips, and the summary says the job checked nothing: it
runs only so the caller's later jobs can follow it. Anywhere else, such as a push to a branch, a
pull request or the schedule, the job is skipped. A promotion reaches it through the tag a person
pushes once the promotion merges. The promotion's pull request gets its version note from Pull
Request Triage, worked out with this job's script, as
[Choosing The Version](Versioning-&-Rollout.md#-choosing-the-version) sets out.

The job checks out the caller's repository with its full history and tags. It then checks out
[`release-version.py`](../../.github/scripts/release-version.py) at the commit the run took
`release.yml` from, which GitHub names in `job.workflow_sha`, so the script always matches the
workflow that runs it. Where GitHub names no commit, the job fails before it checks anything.

The version check reads the repository's version tags and their commits from the checkout. Through
the API, it reads which tags have a GitHub release, published or a draft with notes, and the tag's
signature. It also reads the labels of the pull request that merged each commit since the previous
release. Where a single parent could mark a hotfix, it also reads the pull request that left that
commit. It holds the tag to these rules, in this order, and refuses it at the first one it breaks:

- **The name is a version.** The tag is `v` and a Semantic Versioning 2.0.0 version, such as
  `v1.4.0`, with no build metadata, the part from a `+`, since [Tags][tags] puts nothing but the
  version in a tag. A pre-release must be a release candidate, `-rc.N` with N from 1, and is
  refused where `allow-prerelease` is off. The caller's `v*.*.*` filter lets through names that
  are no version, such as `v01.2.0`, so the name comes first: a tag pushed again, signed and on
  its branch, then has the right name too.
- **The tag is signed.** Where `require-signed-tag` is on, the tag is annotated, not lightweight,
  and GitHub shows its signature as Verified, as [Tags][tags] sets.
- **It sits on its branch.** A release's commit is on `release-branch`, and a candidate's on
  `prerelease-branch`. Where the repository has no such branch, the refusal says so.
- **A candidate holds every hotfix.** Its commit holds every commit on the release branch, merges
  aside, so a hotfix not yet merged back refuses it. Before the release branch exists, or where
  candidates and releases share one branch, there is no hotfix to hold, and the summary says so.
- **It rises above every release.** The version ranks above every version with a release,
  candidates included. Once there is a previous release, a release may still sit below a later
  version's released candidate, as a hotfix does while the next minor is a candidate.
- **A promotion lands by merge commit.** A squashed or rebased promotion copies the code alone,
  onto a commit with a single parent, as a hotfix's squash commit has. It leaves the release branch
  without the commits the candidates sit on. So a release with the code of its version's
  last released candidate must hold that candidate's commit too. Before any stable version has a
  release, there is no release to hotfix. Until then, where the pre-release branch exists and is
  not the release branch, a release's single-parent commit must be one that `prerelease-branch`
  holds. A commit the default branch holds passes too, where that branch is not the release
  branch, as when the release branch was made from it. Whatever its code, a release is refused on
  a commit that a pull request from `prerelease-branch` left when squashed or rebased. The check
  reads that pull request through the API, and stops if the read fails, rather than take the
  commit for a hotfix. It stops, too, where the answer lacks the commit the pull request left, as
  REST API version `2026-03-10` gives it. This comes before the rules for the version's step, so a
  squash is not taken for a hotfix.
- **It moves one step.** The version is one step from the highest stable version tag, with a
  release or without. One number goes up by one, and those after it reset to 0. A hotfix takes the
  next free patch instead, as the next rule sets. With no stable version tag yet, it is the first
  release, `v0.1.0` or `v1.0.0`, or `v1.0.0` alone once a candidate of it has a release.
- **A hotfix is a patch.** Where the release and pre-release branches differ, a release whose
  commit has a single parent is a hotfix's squash commit, not a promotion's merge commit. Before
  any stable version has a release, a single parent marks no hotfix: **A promotion lands by merge
  commit** says where its commit comes from. Where the pre-release branch does not exist, nothing
  is promoted from it. A single parent then marks neither a hotfix nor a squashed promotion, and
  the summary says why. A hotfix's version must be the next free patch, the next patch with no
  released candidate. A version with a released candidate must ship that candidate's code. With
  `v1.0.0` and `v1.0.1-rc.1` released, the hotfix is `v1.0.2`, as [Releases & Versioning][releases]
  sets, and the next candidate steps from it. A commit with the candidate's code, as after a
  fast-forward or a pushed squash, changes none of it, so it keeps `v1.0.1`. The commit check in
  **A promotion lands by merge commit** then applies, and `v1.0.2` is refused for its step.
- **Candidates count up.** A candidate's N is one more than the highest among its version's
  candidate tags, with a release or without.
- **A release holds its last candidate's code.** Where its version has released candidates, the
  release's tree matches that of the last one.
- **Its changes call for a release.** The version moves from the previous release by at least the
  step its changes call for, as set out below.

The step a tag needs comes from its changes:

- **The previous release** is the highest stable tag with a release, which the `previous-tag`
  output names. A tag that follows no stable release, the first release or a candidate before it,
  has none, so no change is counted.
- **The changes** are the commits the tag holds since the previous release, merges left out.
- **A change's step** is the largest `semver:` label on the pull request that merged it, by a squash
  or a merge commit. A promotion that carried it does not count.
- **A change with no `semver:` label**, or that no pull request merged, counts by its
  [Conventional Commits][conventional] title. A `!` before the colon, or a footer that marks a
  [breaking change][breaking], counts as a major, `feat` as a minor, and a type `no-release-types`
  names, by default `docs`, `test` or `ci`, as nothing. Any other type, or a title not in that form,
  counts as a patch.
- **A commit no pull request merged that changes a shipped file** counts as at least a patch,
  whatever its title, where `shipped-paths` matches the file, as Pull Request Triage labels a pull
  request that does. A pattern's `*` also matches across folders, and a renamed file counts by its
  old path too. The summary's table says so beside the change.
- **The step the tag needs** is the largest of them. While the previous release is below `1.0.0`, a
  breaking change counts as a minor and a feature as a patch, as [Initial Development][initial]
  sets.
- **A tag whose changes all count as nothing**, or that has none, is refused, since nothing that
  ships is no release. Otherwise the version must move from the previous release by at least that
  step, and may move further.

A tag with a published release, or a draft with notes, counts as released: the job writes notes
into each draft it makes or fills in. A tag without one, such as one this job refused, sets no
version to measure from, even where a build drafted its release, since that draft has no notes
until the job fills them in. It still holds its number while it exists: the next version steps
past it, and the next candidate counts on from it. The check cannot tell who wrote a draft's notes
or published a release. So one made by hand counts too, even on a tag this job refused.

So publish the draft this job leaves, and never type a version on GitHub's Releases page. GitHub
makes that version's tag itself as it publishes: a lightweight one, on the default branch unless you
pick another. This job refuses the tag, but the release is out. It is announced, its issues lose
`status: awaiting release`, and the next version counts from it. To undo one before anyone pins it,
delete the release, then its tag, as [Branch Protection][release-tags] sets out. Then push the
version again as a signed tag.

Publish a release by hand only for a tag that is pushed already, and only for one of two kinds: a
version from before the repository called this workflow, or one whose check runs out of API requests
however often you run it.
Never publish one for a tag this job refused for a rule it broke.

A repository that had versions before it called this workflow needs a published release to count
from. Tag its latest version with the `v`, such as `v2.3.0`, on the commit it was released from, and
publish a release for that tag. The callers are not on that commit, so no job checks the tag. Until
then, the check takes a version without the `v` for none, and the version note gives no version
while the tag has no release.

The check's reads through the API are tried again after 10 seconds, then after 30, to ride out a
brief outage. A `4xx` answer is not tried again, since it would come back the same. A read that
still fails stops the check, and gh's message goes to the log. Each read asks for REST API version
`2022-11-28`, which names the commit each pull request left. An answer without that commit stops the
check too, rather than drop a label in silence.

Once the tag passes, the job looks for a GitHub release on the tag:

- **The tag has no release yet.** The job creates one from the tag, titled with it, with GitHub's
  generated notes. It is a draft, or published, as `draft` sets, and marked as a pre-release when
  the tag is a candidate. The job names no target, so GitHub records the default branch as the
  release's target. The target is informational: GitHub creates the tag from a target only when
  the tag does not exist yet, and here the tag, pushed first, sets the code the release holds.
- **The caller's build drafted one with no notes.** The job fills in the draft's notes, and marks it
  as a pre-release when the tag is a candidate. The draft stays a draft for a person to publish,
  whatever `draft` says. The job sends the draft's tag with its notes, and fails if GitHub's answer
  names another tag. Published off its tag, a draft would make a tag of its own.

  GitHub refuses the job's token where the draft's target adds or changes a file under
  `.github/workflows/` compared with the default branch, since no `GITHUB_TOKEN` may change
  workflows. The call then fails with `Not Found (HTTP 404)` or
  `Resource not accessible by integration (HTTP 403)`, and the draft has no notes until a person
  fills them in. Until then, the version check counts the tag as one with no release.

- **Several drafts name the tag, and none is published.** Only one can be published, and the job
  cannot tell which holds the right files. So it changes none, and fails with each draft's address.
- **The release has notes, or is published.** The job leaves it as it is, and the log says
  `The release for <tag> already has notes or is published, so it is left as it is: <url>`.

A build adds its files with `gh release upload` to the draft already on the tag, with `--clobber` to
replace an earlier candidate's. It creates a draft only where the tag has none, since
`gh release create --draft` always makes another. A build that the tag's push starts goes in the 🏷️
Release Tag caller, as a job with `needs: release` that runs on the push only. The draft is then
there before the build looks for it.

The release is the one thing the job writes: it sets no label, opens no issue and posts no
comment. The notes list the pull requests merged since the previous release. A release with none
starts its notes at its version's first released candidate, where it has two or more: GitHub would
choose the start, and might take the last candidate, which holds the same code, so the notes would
list nothing. With one such candidate, or none, the job names GitHub no start tag, so GitHub chooses
where the notes start. The summary says where they start. Before you publish a first release that
had one candidate, check that its notes list its changes. If they do not, copy the candidate's notes
into the draft.

The notes group each pull request by its labels. One from a fork, or one Dependabot opened, can
merge before its labels are set. Only the scheduled run of Pull Request Triage then sets them. So
before you push a tag, look for one that merged since that run. If there is one, start the ⏰
Schedule caller by hand and let it finish.

GitHub sorts the notes into groups by the calling repository's own `.github/release.yml`, which it
never takes from the account's `.github` repository, as it would a community health file. The job
looks for `.github/release.yml` or `.github/release.yaml` on the tag and on the default branch.
Where neither holds one, the notes have no groups and list the promotions too, and the job warns.
This repository's [`.github/release.yml`](../../.github/release.yml) sorts them by label into the
groups [Release Notes & Changelog][notes] sets, and leaves the promotions out. Copy it to sort a
repository's notes the same way.

The job fails when it refuses the tag, or when a step cannot finish. It warns when the notes have no
groups, and when a `shipped-paths` line holds a comma, since each line is one pattern. Its last step
writes the run summary on every outcome but a cancelled run. The summary's heading gives an icon and
the outcome. ✅ means the tag passed, and its release was drafted, published, filled in or already
there. ⚠️ means the tag passed, but the notes the job wrote have no groups. ❌ means the tag was
refused, or the run could not finish. ➖ marks a release event, on which the job checks nothing.

Below the heading, a lead gives the check's result in a sentence, or the reason it refused the tag.
Then come its parts, each marked not run where an earlier step stopped the job:

- **Version check** names the tag, with its kind and commit, and says whether it is signed and
  Verified and on its branch. For a release it says whether it is a hotfix, and for a candidate
  whether it holds every hotfix. It names the previous release and the step the changes call for.
  A table lists each change it read, with its pull request, its labels and what it counts as, up to
  50, and the log lists the rest.
- **GitHub release** links the release, and says whether the job drafted, published or filled it
  in, or left it as it was. Where the job wrote the notes, it says where they start, and whether the
  release is marked as a pre-release. A Groups line says when no `.github/release.yml` sorts them.

Text from a tag or a commit shows as code, or with its Markdown escaped, and only an address on the
repository's own releases becomes a link.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`. No input groups the notes: GitHub
reads the groups from the repository's own `.github/release.yml`, as [Release](#release) sets out.
The check sets `version`, `previous-tag` and `bump` once the tag passes, and the release step sets
`release-url`.

On a release event neither step runs, so the job passes with all four empty. A later job there reads
the tag from `github.ref_name`, and `needs: release` does not show that the tag passed the check.

<!-- generated by tests/doc_blocks.py from release.yml: inputs -->

| Input                | Type    | Default          | Description                                                                                                                                                                                                                                                                |
| :------------------- | :------ | :--------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `release-branch`     | string  | `Release`        | The branch releases are tagged on: a release tag elsewhere is refused. Empty uses the repository's default branch.                                                                                                                                                         |
| `prerelease-branch`  | string  | `Preview`        | The branch release candidates, such as v1.5.0-rc.1, are tagged on: a candidate elsewhere is refused. Empty uses the release branch.                                                                                                                                        |
| `require-signed-tag` | boolean | `true`           | Refuse a tag that is lightweight, unsigned or not Verified by GitHub.                                                                                                                                                                                                      |
| `allow-prerelease`   | boolean | `true`           | Accept a pre-release version, such as v1.5.0-rc.1, and mark its release as one.                                                                                                                                                                                            |
| `draft`              | boolean | `true`           | Leave the release as a draft for a person to read and publish. False publishes it at once with the run's own token, so GitHub starts no workflow that runs on a published release, such as a deploy. A draft the repository's build made stays a draft either way.         |
| `no-release-types`   | string  | `docs, test, ci` | Comma-separated title types that change nothing that ships, as Pull Request Triage's input of this name sets: a commit with one, and no 'semver:' label, counts as no step. Pass both the same list. Empty for none.                                                       |
| `shipped-paths`      | string  | Empty            | Newline-separated file patterns for what the repository ships, such as src/\*\*. A commit no pull request merged that changes a matching file counts as at least a patch, whatever its title type, as Pull Request Triage labels a pull request that does. Empty for none. |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from release.yml: outputs -->

- `version`: The version the tag names, without its leading v. Empty on a release event.
- `previous-tag`: The previous stable release tag, empty when the tag follows no stable release, and on a release event.
- `bump`: How the version moved from the previous tag: major, minor or patch, or first when the tag follows no stable release. Empty on a release event.
- `release-url`: The address of the release. A draft's address is temporary: only people with push access can open it, and it stops working once the release is published, at releases/tag/\<tag>. Empty on a release event.

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows, and the calling job grants the same. The workflow
grants nothing by default. The job's one write is the release, which `contents: write` lets it
create or fill in, and it uses no secret. Each checkout sets `persist-credentials: false`, so no
later step reuses the token in Git, as [Tokens & Permissions][tokens] sets out. No pull request
starts the job, so no run of it holds the read-only token that a fork's pull request gets, as
[Pull Requests From Forks][forks] sets out.

<!-- generated by tests/doc_blocks.py from release.yml: jobs -->

| Job     | ID        | Asks for                                                                                                                                                                                                                                    |
| :------ | :-------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Release | `release` | `contents: write`: create the release, as a draft or published, or fill in a draft's notes<br />`pull-requests: read`: read each pull request the release holds, for its semver label, and the one that left a single-parent release commit |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its 🏷️ Release Tag caller, `release-tag.yml`, on each pushed version tag,
at a release's version tag, as [Pinning A Release][pinning] says. This is the calling job, and its
name is the first half of the job's check name, `release / Release`. It needs no input where tags
sit on `Release` and `Preview`, as [Tags][tags] sets: `release-branch` and `prerelease-branch`
default to them, as Pull Request Triage's inputs of those names do. A repository that passes
`shipped-paths` to Pull Request Triage passes the same patterns here, as this repository's caller
does, so a commit no pull request merged counts by the files it changes. One that passes
`no-release-types` to Pull Request Triage passes the same list here, so the version note and the
check count each title alike.

Where tags sit elsewhere, the table below says what a repository passes. An empty `release-branch`
uses the default branch, and an empty `prerelease-branch` the release branch.

| Where tags sit                                         | With neither input                                            | What to pass                                                          |
| :----------------------------------------------------- | :------------------------------------------------------------ | :-------------------------------------------------------------------- |
| Releases on `Release`, with no `Preview` or candidates | Each release is checked, with no hotfix counted               | Nothing                                                               |
| Both on `Release`                                      | Each candidate is refused, as it must sit on `Preview`        | `prerelease-branch: Release`                                          |
| Releases elsewhere, candidates on `Preview`            | Each release is refused, as it must sit on `Release`          | `release-branch` naming their branch, or empty for the default branch |
| Both on another branch, such as the default branch     | Each tag is refused, as it must sit on `Release` or `Preview` | Its name as both, or both empty for the default branch                |

[Branch flow](Pull-Request-Checks.md#branch-flow) refuses the promotion each of the first three rows
needs, since it passes one only between the four tiers. So where the rulesets require that check,
only the last row works as it stands, with the default branch. A repository that promotes into the
branch it tags takes up the four tiers first, and then passes neither input.

With `allow-prerelease` off, Pull Request Triage's note on a promotion into `prerelease-branch`
still proposes a candidate, which this job would refuse. So leave that tag out.

The rule **A hotfix is a patch** under [Release](#release) says when a release counts as a hotfix.
A repository that passes either branch to Pull Request Triage passes the same here, so the version
note and the check read the same branches.

<!-- generated by tests/doc_blocks.py from release.yml: calling-job -->

```yaml
jobs:
  release:
    name: release
    permissions:
      contents: write # create the release, as a draft or published, or fill in a draft's notes
      pull-requests: read # read each pull request the release holds, for its semver label, and the one that left a single-parent release commit
    uses: tannergolden/.github/.github/workflows/release.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

Each refusal prints as an `::error` titled `Release`, fails the job, and leads its summary. A
refused tag gets no release, but holds its number while it exists. Where a message names a version
to tag, it is the one that passes once the refused tag is deleted; left in place, the refused tag
moves the next version past it. [Tags][tags] sets out which to do.

Where other repositories pin this one's tags, as they pin `.github`'s, delete a refused tag before
it is seven days old. Once its cooldown passes, Dependabot can offer it to them, though it has no
release. After that, first move any pin already on it.

| The run says                                                                                                                                                                                                          | Because                                                                                                                                      | Do this                                                                                                                                                                                                                                                                                    |
| :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `<tag> is not 'v' followed by a Semantic Versioning 2.0.0 version, such as v1.4.0.`                                                                                                                                   | The tag's name is no version, such as `v01.2.0`, though the caller's `v*.*.*` filter let it through                                          | Push a tag named `v` and the version, such as `v1.4.0`                                                                                                                                                                                                                                     |
| `<tag> holds build metadata, the part from its +, but a tag is the version alone, such as v<version>.`                                                                                                                | The tag's version ends in build metadata, such as `+20261217`, which [Tags][tags] keeps out of a tag                                         | Delete the tag, and tag the version alone                                                                                                                                                                                                                                                  |
| `<tag> is a pre-release, and this repository does not release them.`                                                                                                                                                  | The tag is a pre-release, and the caller turns `allow-prerelease` off                                                                        | Tag the release version, with no `-rc.N`                                                                                                                                                                                                                                                   |
| `<tag> is not a release candidate: a pre-release is -rc.N, such as v<version>-rc.1.`                                                                                                                                  | The pre-release part is not `-rc.N` with N from 1, such as `-beta.1` or `-rc.0`                                                              | Tag the candidate as `-rc.N`, as [Pre-Releases][pre-releases] sets                                                                                                                                                                                                                         |
| `<tag> is a lightweight tag. Release tags are annotated and signed: git tag -s.`                                                                                                                                      | The tag is lightweight, and `require-signed-tag` is on                                                                                       | Delete the tag, after its release if GitHub's page made both, then tag the commit with `git tag -s`, as [Tags][tags] shows                                                                                                                                                                 |
| `GitHub does not show <tag> as Verified (<reason>).`                                                                                                                                                                  | The tag is not signed, or GitHub cannot verify its signature, for the reason it gives                                                        | For `gpgverify_unavailable` or `gpgverify_error`, GitHub could not check it just then: run the failed job again, and keep the tag. For any other reason, delete the tag, add the key you sign with to your GitHub account, as [Signed Commits][signed] sets out, and tag with `git tag -s` |
| `<tag> is not on <branch>, the branch a tag like it must sit on.`                                                                                                                                                     | The tag's commit is not on `release-branch`, for a release, or on `prerelease-branch`, for a candidate                                       | Tag the commit the merge left on that branch, as [Tags][tags] sets                                                                                                                                                                                                                         |
| `<tag> must sit on <branch>, but the repository has no such branch. Pass the branches it tags on as release-branch and prerelease-branch, or both empty for its default branch.`                                      | The branch the tag must sit on does not exist, as in a repository that tags on its default branch alone and passes neither input             | Pass `release-branch: ''` and `prerelease-branch: ''` to tag on the default branch, or pass the branches the repository tags on, or create them                                                                                                                                            |
| `<tag> lacks <n> hotfix commit(s) on the release branch, such as '<subject>'. Merge the release branch back into the development branch with a merge commit, not a squash, and promote it, then tag a new candidate.` | A hotfix on the release branch has not been merged back, or came back by a squash, so the candidate lacks its commit                         | Merge the release branch back with a merge commit, as [Hotfixes][branch-hotfixes] sets out, promote it, then tag the next candidate                                                                                                                                                        |
| `<tag> is not above <released>, which is released already. A version only grows, and is never reused.`                                                                                                                | A version with a release ranks the same as the tag, or above it                                                                              | Tag a version above `<released>`, one step from the highest stable version tag                                                                                                                                                                                                             |
| `<tag> does not hold the commit <candidate> was tagged on, as when its promotion was squashed or rebased. Promote with a merge commit, and tag that merge commit.`                                                    | The promotion was squashed or rebased: the release has the code of `<candidate>`, the last released candidate, but not its commit            | Delete the refused tag, push a merge commit over the squash with the ruleset off for that one push, as [Branching Strategy][squashed] sets out, and tag it                                                                                                                                 |
| `<tag> does not hold the commit <candidate> was tagged on, as when its promotion was squashed or rebased. Promote with a merge commit, and tag that merge commit.`                                                    | As above, but the squash must stay, as once something else has merged into the release branch after it                                       | Delete the refused tag, merge the release branch back as [Hotfixes][branch-hotfixes] sets out, promote it, then tag the next candidate. Promote that with a merge commit, and tag that merge commit                                                                                        |
| `<tag> does not hold the commit <candidate> was tagged on, as when its promotion was squashed or rebased. Promote with a merge commit, and tag that merge commit.`                                                    | The pre-release branch no longer holds the commit of `<candidate>`, as after an amend, so no promotion can bring it                          | Delete the refused tag, repair any squash as above, and release another candidate. Tag the release branch's merge commit if it holds that, or promote again                                                                                                                                |
| `<tag> would be the first release, but its commit has a single parent, as a squashed or rebased promotion leaves. Promote with a merge commit, and tag that merge commit.`                                            | No stable version has a release yet, and neither `prerelease-branch` nor the default branch, if not the release branch, holds its commit     | Delete the refused tag, then repair the promotion and tag its merge commit, as the rows above set out for a squash                                                                                                                                                                         |
| `<tag> is on the commit promotion #<n> left when it was squashed or rebased. Promote with a merge commit, and tag that merge commit.`                                                                                 | A pull request from `prerelease-branch` was squashed or rebased, which copies its code alone, whatever its candidates validated              | Delete the refused tag, then repair the promotion and tag its merge commit, as the rows above set out for a squash                                                                                                                                                                         |
| `<tag> would be the first release, which is v1.0.0, since a candidate of it is released already.`                                                                                                                     | No stable version tag exists yet, and a `v1.0.0` candidate has a release                                                                     | Tag `v1.0.0`                                                                                                                                                                                                                                                                               |
| `<tag> would be the first release, which is v0.1.0, or v1.0.0 when others already run it in production or build on its public API.`                                                                                   | No stable version tag exists yet, and the tag is not `v0.1.0`, `v1.0.0` or a candidate of either                                             | Tag `v0.1.0`, or `v1.0.0`, as [Initial Development][initial] sets. Where the repository had versions before this workflow, publish a release for its latest one first, as [Release](#release) says                                                                                         |
| `<tag> does not follow <highest> by one step: raise one number by one and reset the numbers after it to 0.`                                                                                                           | The version is not one step from `<highest>`, the highest stable version tag, with a release or without                                      | Tag the next major, minor or patch version after `<highest>`                                                                                                                                                                                                                               |
| `<tag> is on a hotfix, which is a patch release: tag v<version>.` The message adds `A candidate of v<patch> is released already, …` when the version passes over that patch                                           | The tag's commit has a single parent on the release branch, so it is a hotfix, and the version is not the next free patch                    | Tag the version the message names. Where releases and candidates share one branch, pass it as `prerelease-branch` too                                                                                                                                                                      |
| `<tag> is not the next candidate for <version>: tag v<version>-rc.<n>.`                                                                                                                                               | The candidate's N is not one more than the highest among its version's candidate tags                                                        | Tag the candidate the message names                                                                                                                                                                                                                                                        |
| `<tag> does not hold the code <candidate> was validated with. Tag a new candidate from the pre-release branch, and release that.`                                                                                     | The release's tree differs from that of `<candidate>`, the last released candidate, as when a change reached the pre-release branch after it | Delete the refused tag, tag a candidate on the pre-release branch and validate it, then tag the release                                                                                                                                                                                    |
| `Nothing since <previous> changes what ships (<n> commit(s), each <types>, or labeled 'semver: none'), so there is nothing to release.`                                                                               | No change since the previous release counts for a release: each has a title type `no-release-types` names, or a `semver: none` label         | Tag again once a change that ships has merged                                                                                                                                                                                                                                              |
| `<tag> holds no commit since <previous>, merges aside, so there is nothing to release.`                                                                                                                               | The tag adds only merge commits to the previous release, as when the release branch was merged back and promoted with no change since        | Tag again once a change that ships has merged                                                                                                                                                                                                                                              |
| `The shipped-paths line '<line>' holds a comma, but each line is one pattern. Write one pattern a line.`                                                                                                              | A line of `shipped-paths` holds a comma: most likely two patterns, read as one that matches no file                                          | Write one pattern a line. A pattern that holds a comma on purpose matches as written                                                                                                                                                                                                       |
| `The commits since <previous> call for a <step> release, but <tag> is a <step> one.`                                                                                                                                  | The version moves less far from the previous release than its changes call for                                                               | Tag a version that moves that far. The summary's table shows what each change counts as, and why. If it counts a change taken back since, edit that pull request first, as [Choosing The Version](Versioning-&-Rollout.md#-choosing-the-version) sets out                                  |
| `GitHub did not name the repository and commit this workflow runs from.`                                                                                                                                              | `job.workflow_repository` or `job.workflow_sha` came empty, so the job stopped rather than run a script from another place                   | Run the job again. On GitHub Enterprise Server, check that its version sets both                                                                                                                                                                                                           |
| `The notes are not sorted into groups and list the promotions too, since this repository has no .github/release.yml. Copy the one beside this workflow to sort them by label.`                                        | Neither the tag nor the default branch holds `.github/release.yml` or `.github/release.yaml`. The job still passes                           | Copy [`.github/release.yml`](../../.github/release.yml) into the repository for its next release, and sort this draft's notes by hand before you publish it                                                                                                                                |
| `<step> failed, so <tag> was not checked`                                                                                                                                                                             | A step before the check failed: checking out the repository, finding the commit this workflow runs from, or checking out the release script  | Read the step's log and fix its cause, then run the job again                                                                                                                                                                                                                              |
| `The command <command> failed: <error>`                                                                                                                                                                               | A command the check ran failed, such as a Git command, or a read through the API that failed on each try                                     | Read the error and fix its cause, or wait until the hour has passed where it names the rate limit, then run the job again. A release too large for that limit can be published by hand for its tag                                                                                         |
| `It stopped on an error: <error>` or `The version check stopped without a result; the step's log says why.`                                                                                                           | The check stopped before it could finish, on an error other than a failed command                                                            | Read the log of the step that verifies the tag, fix the cause, and run the job again                                                                                                                                                                                                       |
| `<tag> passed its check, but its release could not be drafted.`                                                                                                                                                       | Creating the release, or filling in its notes, failed. The summary quotes the call's error                                                   | Read the error and fix its cause, then run the job again                                                                                                                                                                                                                                   |
| `<tag> passed its check, but its release could not be drafted.`, with `Not Found (HTTP 404)` or `Resource not accessible by integration (HTTP 403)` from filling in its notes                                         | The build's draft targets a commit whose workflow files differ from the default branch's, and GitHub lets no `GITHUB_TOKEN` change it        | Set the draft's Previous tag to the previous release, or for a first release with two or more released candidates, to the first of them. Generate the notes and save, or use a person's token                                                                                              |
| `<n> drafts name <tag>, and only one can be published. Keep the one that holds the right files, delete the others, then run the job again: <addresses>`                                                               | Two or more drafts name the tag and none is published, as when a build runs `gh release create --draft` where a draft already waits          | Keep the draft with the right files, delete the others, and run the job again. Have the build upload to the draft on the tag, as [Release](#release) says                                                                                                                                  |
| `GitHub saved the notes of the draft for <tag>, but now names its tag '<other>'. Set the draft's tag to <tag> before you publish it, then run the job again: <address>`                                               | GitHub took the draft off its tag as it saved the notes, though the job sent the tag with them                                               | Edit the draft, choose `<tag>` as its tag and save, then run the job again. A run before that makes a second draft, without the build's files. Published as it is, it would get the tag `<other>`                                                                                          |

---

## 🔗 See Also

- [Releases & Versioning][releases]: version numbers, tags, release notes, and cutting a release.
- [Conventional Commits][conventional]: the titles a commit with no pull request is counted by.
- [Branching Strategy & Workflow][branching]: the branches a tag sits on, and how a hotfix merges
  back.
- [Universal Workflows][universal]: how a repository calls and pins this workflow.
- [Versioning & Rollout](Versioning-&-Rollout.md): how this repository cuts its own release, and how
  a repository moves to one.
- [Callers](../references/Callers.md): which of this repository's callers run it, and what each
  grants.
- [Documentation](../README.md): every page about what this repository provides.

[releases]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md
[initial]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#initial-development
[pre-releases]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#pre-releases
[tags]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#-tags
[notes]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#-release-notes--changelog
[conventional]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md
[breaking]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-breaking-changes
[signed]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-signed-commits
[branching]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md
[branch-hotfixes]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-hotfixes
[release-tags]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md#the-release-tags-ruleset
[squashed]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#when-a-promotion-is-squashed
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[tokens]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#tokens--permissions
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks

---

<div align="center">

**Each version earns its number, and a person publishes it.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
