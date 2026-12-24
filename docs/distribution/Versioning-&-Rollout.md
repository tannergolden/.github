<!--
title: '🚢 VERSIONING & ROLLOUT'
description: 'What a release of this repository holds and what reaches every repository without one, how the breaking-change check catches a change that could break a caller, how a release is cut, and how each repository moves to it or back. Read it before you change a universal workflow, cut a release or move a pin.'
type: guide
keywords: [semantic versioning, breaking changes, workflow interface, release tags, pinning, dependabot, rollback]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🚢 VERSIONING & ROLLOUT

<a name="top"></a>

**What each release of this repository holds, and how every repository moves to it.**

_A repository moves when its pin does, and only then._

</div>

---

## 💡 What A Release Holds

A repository takes in this repository's work in these ways, and only one of them waits for a
release:

| What                                                                    | Reaches a repository                                                                                |
| :---------------------------------------------------------------------- | :-------------------------------------------------------------------------------------------------- |
| The universal workflows, and the scripts in `.github/scripts/` they run | When its callers' pins move to a release that holds the change                                      |
| The community health files GitHub serves from this repository           | As soon as the change reaches the default branch, in every repository without its own copy          |
| The shared settings, labels and rulesets                                | The next time the owner runs the [settings workflow](../operations/Repository-Settings-Workflow.md) |

So a release holds the universal workflows, each a file in `.github/workflows/` whose name does not
start with a dot, and the scripts in `.github/scripts/` that some of them check out at the commit
they run from. The callers named `.github-*.yml` run only in this repository, and ship nothing.

A version follows [Releases & Versioning][releases], including how a version before `1.0.0` counts a
change that breaks a caller, and [Changing A Universal Workflow][changing] sets which changes break
one.

---

## ✅ The Breaking-Change Check

The `lint` job of every pull request into this repository runs
[`workflow-interface.py`](../../.github/scripts/workflow-interface.py). It compares each universal
workflow on the pull request's base with the same file on its head, and fails when a change could
break a caller and the pull request does not say it is breaking. What it compares is what a calling
job depends on. It fails on each change below but the last two. It cannot see those, so mark them as
breaking by hand:

| A caller breaks when                                                                                                     | Since                                                                                                        |
| :----------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------- |
| A workflow is removed or renamed, or can no longer be called                                                             | Every call to it fails                                                                                       |
| An input or secret is removed or renamed, or becomes required                                                            | A call that passes it, or leaves it out, fails                                                               |
| A required input or secret is added                                                                                      | Every call that leaves it out fails                                                                          |
| An input changes type                                                                                                    | A call that passes the old type fails                                                                        |
| An output is removed or renamed                                                                                          | A caller that reads it gets nothing                                                                          |
| The calling job must grant a permission it did not, or a higher level                                                    | The call fails until each caller grants it                                                                   |
| A job is removed or renamed, or its matrix changes                                                                       | Its check is renamed, and a ruleset that requires the old name waits for a check that never comes            |
| A job ID that `CHECK_JOBS` names is removed or renamed                                                                   | The settings workflow finds each check to require by its job's ID, and skips one it cannot find              |
| An input is read another way, such as a list now split at newlines rather than commas, or an output holds something else | A value in the old form fails or means something else, and a caller that reads the output gets another value |
| A job stops running on an event its callers start on, or needs an `if:`, `needs:` or `concurrency:` they lack            | A moved pin changes no caller, so the job is skipped there, or runs wrongly, until each caller changes       |

A changed default fails nothing. The run warns instead, since the change breaks only a caller that
relied on the old default. A longer default list that only makes a check find more breaks no caller,
and counts as a MINOR, as [Choosing The Version](#-choosing-the-version) sets out.

A pull request the check flags passes in one of these ways, and the run lists each change it passed:

- **It says it is breaking**, with a `!` before the colon of its title and a `BREAKING CHANGE:`
  footer in its description, as [Conventional Commits][conventional] marks one. The check counts
  either mark, since [Conventional commits](Pull-Request-Checks.md#conventional-commits) fails a
  pull request that has one without the other. Pull Request Triage then labels it `semver: major`.
- **It says why no caller breaks**, with a line in its description's Validation section that starts
  `Not breaking:` and gives the reason, such as a renamed job that no ruleset requires.
  [Validation][pr-validation] asks for that line.
- **It is a promotion**, from one long-lived branch of this repository to another. Each change in
  it was judged on the topic pull request that brought it. A back-merge comes from a branch of its
  own, so it is judged as a topic pull request is: where the hotfix it brings back changed an
  interface, its description gives the hotfix's `Not breaking:` line again.

The check reads the description as
[Pull Request Checks](Pull-Request-Checks.md#conventional-commits) does, so a footer or a
`Not breaking:` line in an HTML comment or a code fence counts for nothing.

The names it lists come from the head's workflow files, and the reason from the description, so the
summary shows them with their Markdown escaped. The log lists them with workflow commands stopped,
and each warning and error escapes their line breaks, so none can run a workflow command.

A topic pull request runs the base's copy of the script, so a pull request that edits the script
cannot loosen the check on itself. A promotion runs the copy it carries.

---

## 🔢 Choosing The Version

Each pull request's `semver:` label says how far it moves the version:

- **Pull Request Triage sets the label** from the pull request's title, by the
  [bump table][version-numbers]. It is at least `semver: minor` when the pull request carries
  `type: deprecation`, and `semver: major` when it says it is breaking.
- **A change to a shipped file takes at least `semver: patch`**, whatever its title, so a `docs`,
  `test` or `ci` title cannot hold back a release. Here the shipped files are
  `.github/workflows/[!.]*.yml` and `.github/scripts/*`, which
  [`.github-pull-request.yml`](../../.github/workflows/.github-pull-request.yml) passes to Pull
  Request Triage. A script that only this repository's callers run errs toward a release.
  [`.github-release-tag.yml`](../../.github/workflows/.github-release-tag.yml) passes the same
  patterns to the release check, so a commit no pull request merged counts the same way.
- **A check that finds more is a MINOR**, as [Version Numbers][version-numbers] sets. It can come
  from a later version of a tool, an action Dependabot raises or a longer default list. Title its
  pull request `feat`, so its candidate soaks. Pull Request Triage takes off a `semver:` label the
  title does not call for, even one set by hand.
- **A promotion or hotfix pull request gets a version note.** Pull Request Triage's Release preview
  job works out the version the labels of the pull requests it holds lead to, and comments it there.
- **A change taken back before its release still counts.** The version, the notes and the release
  post read each merged pull request, not the code. The revert of an interface change takes a
  `Not breaking:` line, since a `!` would count too. Once the revert merges, finish
  by hand:
  - Retitle the pull request it takes back for what is left, such as
    `chore(<scope>): <emoji> <subject>, taken back by #12`, and take out its `BREAKING CHANGE:`
    footer. Pull Request Triage then sets the `semver:` label anew, and sets back one changed by
    hand.
  - Take off `type: security` or `type: deprecation` where it stays, first from the issue that pull
    request closed.
  - Reopen that issue. The release would otherwise mark it as shipped, since it holds the commit
    that closed it.

---

## 🚀 Cutting A Release

[Cutting A Release][cutting] sets the steps and [Tags][tags] the rules for each tag. In this
repository, they run as follows:

1. **Promote** `Development` into `Preview` by pull request, with a merge commit. Its version note
   proposes the candidate, such as `v1.2.0-rc.1`.
2. **Tag** that merge commit with the version, as a signed, annotated tag, and push it. Where a pull
   request from a fork or Dependabot merged since the last ⏰ Schedule run, first start that caller
   by hand and let it finish. Each change then has its labels.
   [🏷️ Release Tag](../../.github/workflows/.github-release-tag.yml) checks the tag and drafts a
   pre-release with its notes.
3. **Publish** the draft once you have written the summary that opens its notes, as
   [Release Notes & Changelog][notes] sets, and the rest reads right. A candidate starts no post in
   Discussions.
4. **Soak** the candidate of each MINOR or MAJOR release after `v1.0.0` in a repository that pins
   it, for the time the [README](../../README.md#-releases) states. A fix means another candidate
   from step 1, which soaks again from its own publication.
5. **Promote** `Preview` into `Release` by pull request. Copy the checklist from
   [Cutting A Release][cutting] to the end of its description's Risk & Rollback section, since
   Validation takes only its own list. Merge it with a merge commit: choose
   **Create a merge commit** from the merge button's menu. Then tag that merge commit as in step 2,
   with the release version, such as `v1.2.0`. 🏷️ Release Tag checks it and drafts the release. It
   refuses a release whose commit does not hold the last candidate's, as after a squash or a rebase.
6. **Publish** the release as in step 3. Where its notes list a change that was taken back, first
   edit that change's pull request, as [Choosing The Version](#-choosing-the-version) says. The
   announcement reads the pull requests, not the notes. The first stable release follows no stable
   release, so its notes start at its first released candidate, such as `v1.0.0-rc.1`. The
   discussion posts workflow then announces it in Announcements, and the issue status workflow takes
   `status: awaiting release` off each issue it ships.

The release notes group each pull request by its labels, as
[`.github/release.yml`](../../.github/release.yml) sets, and leave out the promotions and the
back-merges, which carry `type: release`. They also leave out a change labeled `type: refactor`,
`type: tests`, `type: ci` or `type: style` that no other label puts in a group. So the summary names
each input, job or required check such a change renames or removes, with its name before and after.

A [hotfix][hotfixes] repairs `Release` when the fix cannot wait for the next promotion. A
vulnerability fixed in private always ships as one, as [Handling Vulnerability Reports][reports]
sets out. Each hotfix comes back to `Development` at once, before anything else is promoted, by the
back-merge, which follows a hotfix only:

1. **Fix** the defect on `hotfix/<topic>`, cut from `Release`, and open a pull request into
   `Release`. Its version note proposes the next free patch, such as `v1.2.1`. With a candidate of
   `v1.2.1` released already, it is `v1.2.2`, since `v1.2.1` must ship that candidate's code.
2. **Squash** it into `Release`, then tag the squash commit with that version and publish the
   release, as steps 5 and 6 do for a promotion. Then close the issue it fixes by hand, since GitHub
   ignores `Closes:` in a pull request into `Release`. Do not name it in the back-merge's `Closes:`,
   or Issue Status marks it `status: awaiting release` until the next release.
3. **Cut** `chore/back-merge-<x>-<y>-<z>` from `Development`, named after the hotfix's version with
   hyphens for its dots, such as `chore/back-merge-1-2-1` for `v1.2.1`. Branch flow refuses a
   version's dots in a branch name, and a pull request from `Release` itself. Merge `Release` into
   it with `git merge --no-ff --signoff origin/Release`, resolve any conflict there, and write a
   Conventional title and body in the editor: Conventional commits checks this merge commit, and
   refuses git's default title, `Merge remote-tracking branch 'origin/Release' into …`. Then push
   it, as [Merging A Hotfix Back][merging-back] shows. Never rebase this branch, since a rebase
   drops the merge: fix the merge commit's message with `git commit --amend`.
4. **Merge** its pull request into `Development` with a merge commit: choose
   **Create a merge commit** from the merge button's menu. Pull Request Triage labels it
   `type: release` and leaves it unsized. Sign-off and Conventional commits leave out the commits it
   brings from `Release`, and check its own.

A promotion into `Preview` that lacks the fix gets a version note that says Hold instead of a
version, and 🏷️ Release Tag refuses a candidate that lacks it.

---

## 📌 Moving A Repository To A Release

Each repository calls every universal workflow at the version tag of a release, such as `v1.2.0`,
as [Pinning A Release][pinning] sets out:

- **Dependabot moves the pins.** Its version updates open a pull request in each repository that
  raises every pin's tag to a later release, as [Dependency Management][dependabot] sets out.
- **A security release does not wait for Dependabot.** When a release fixes a vulnerability, raise
  the pins by hand in every repository that calls these workflows, the same day. Dependabot's
  version updates propose a release only one to two weeks after it is out.
- **A pin update runs only part of the release it pins.** Its pull request runs the workflow files
  on its own branch, but only the 🔀 Pull Request and 🔔 Tracking callers start on it. So its checks
  show nothing of Branch Cleanup, CI Failure, Daily Upkeep, Discussion Posts or Release.
- **A moved pin changes nothing else in a caller.** Before you merge, compare each caller with this
  repository's at the release's tag. Copy what changed there in `on:`, `if:`, `needs:`,
  `concurrency:` and the permissions. The notes may not mention it, since they leave out some kinds
  of change, such as `ci`.
- **A person merges the pull request**, one repository at a time, after reading the release's notes
  and the pull request's checks. First add one emoji before the subject in its title: Dependabot
  leaves it out, and [Conventional commits](Pull-Request-Checks.md#conventional-commits) requires
  it. After the merge, start the ⏰ Schedule caller once by hand, to see its jobs pass at that
  release.
- **A renamed required check needs the rulesets swapped.** Where a release renames a required check,
  as its notes say, the pull request that moves the pins reports only the changed name. It waits on
  the old one until the rulesets swap it, in the order [Renaming A Required Job][renaming] sets out.
  In those steps, a topic branch that moves `Experimental`'s pins stands in for the one that renames
  the job. An apply of the settings workflow names the repository only once its `Release` holds the
  moved pins.
- **A required check a release adds waits for `Release` too.** An apply of the settings workflow
  requires it on every long-lived branch at once, so a hotfix would wait on a check it cannot
  report. Apply only once the repository's `Release` holds the moved pins, or at once where nothing
  has been promoted into `Preview` yet. To require the check sooner, add it to the Integration
  ruleset by hand. Either way, carry the moved pins into `Experimental` on a topic branch of its
  own.
- **A repository that has not moved keeps working.** Each release's commit stays, and its tag never
  moves. So an older pin runs as it always did until GitHub retires the runner image its jobs name,
  which it announces months ahead.

---

## 🧯 Rolling Back

[Rolling Back][rolling-back] sets the rules. Make each revert by hand: cut `revert/<topic>` from the
default branch, run `git revert -s` on the squash commit, and write its title and body as
[Reverts][reverts] sets. Open the pull request from that branch, not with GitHub's **Revert**
button, since Pull Request Checks refuses that button's branch name and commit title.

In this repository, the rules work as follows:

- **A repository goes back on its own.** Revert the pull request that moved its pins, so it runs the
  previous release again.
  - **Where the release renamed or added a required check**, the revert reports only the earlier
    names. Right before the revert merges, put those back in the Integration ruleset, and take the
    changed or added ones out. Do the same in each promotion ruleset right before the promotion that
    carries the revert. The Integration ruleset guards `Experimental` too, so right after the merge,
    carry the revert there on a topic branch of its own.
  - **Leave unmerged any pull request that moves it back to the broken release**, even once the fix
    is out. Dependabot offers the fix only once it is seven days old, and offers the broken release
    until then.
  - **Where the broken release is its first**, such as `v1.0.0`, it has none to go back to. Move its
    pins to the fix, such as `v1.0.1`, by hand once that is out.
- **This repository fixes forward.** Revert the cause on `Development`, or fix it, cut the next
  version, and mark the broken release as Rolling Back sets out. Each repository then moves to the
  fix as to any release, or sooner where a person raises its pins by hand.
- **A community health file has no release to go back to.** Revert the pull request that changed
  it, and every repository without its own copy shows the old version once the revert reaches the
  default branch.

---

## 🔗 See Also

- [Releases & Versioning][releases]: version numbers, tags, release notes, and rolling back.
- [Universal Workflows][universal]: how a repository pins this repository, and which changes break
  a caller.
- [Conventional Commits][conventional]: how a title and footer mark a breaking change.
- [Dependency Management][dependabot]: how Dependabot keeps every pin current.
- [Repository Settings Workflow](../operations/Repository-Settings-Workflow.md): how the shared
  settings, labels and rulesets reach every repository.
- [Documentation](../README.md): every page about what this repository provides.

[releases]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md
[version-numbers]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#-version-numbers
[tags]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#-tags
[cutting]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#-cutting-a-release
[hotfixes]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#hotfixes
[notes]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#-release-notes--changelog
[merging-back]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Git-Commands.md#merging-a-hotfix-back
[reports]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md#-handling-vulnerability-reports
[rolling-back]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#-rolling-back
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[changing]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-changing-a-universal-workflow
[renaming]: Changing-A-Universal-Workflow.md#renaming-a-required-job
[conventional]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md
[reverts]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#reverts
[pr-validation]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#validation
[dependabot]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md#github-actions

---

<div align="center">

**Released once, and taken up by each repository in its own time.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
