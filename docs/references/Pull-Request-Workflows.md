<!--
title: '⚖️ PULL REQUEST WORKFLOWS'
description: 'Each reusable workflow that holds pull requests to the rules: commit and branch rules, size and type labels, the next version's note, and bot descriptions, with inputs, permissions, events and read-only behavior. Look it up before you call or configure one.'
type: reference
keywords: [commit lint, conventional commits, branch flow, pull request size, semver labels, release preview, next version, dependabot, bot pull requests]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# ⚖️ PULL REQUEST WORKFLOWS

<a name="top"></a>

**The pull request rules and labels: what each workflow checks or sets, and its inputs.**

_What a read-only run cannot label, the daily sweep labels._

</div>

---

## 💡 What It Covers

These workflows hold every pull request to the account's commit, branch and review rules, and keep
its labels true, as [Caller Layout](../distribution/Caller-Layout.md) sets out. The Pull Request
caller runs them on each change to a pull request's commits, title, base or labels, and the
Schedule caller runs the label and bot sweeps once a day. Each lives in a group with the other
jobs that run on the same events, and takes its inputs through it; the group's calling job grants
every permission its jobs need.

| Workflow            | File                      | Check name                                     | Acts on                    | Needs                                                     |
| :------------------ | :------------------------ | :--------------------------------------------- | :------------------------- | :-------------------------------------------------------- |
| Commit Lint         | `pull-request-checks.yml` | `pull-request-checks / Conventional commits`   | `pull_request`             | `contents: read`, `pull-requests: read`                   |
| Branch Flow         | `pull-request-checks.yml` | `pull-request-checks / Branch flow`            | `pull_request`             | Nothing                                                   |
| Pull Request Size   | `pull-request-triage.yml` | `pull-request-triage / Size label`             | `pull_request`, `schedule` | `contents: read`, `pull-requests: write`                  |
| Pull Request Labels | `pull-request-triage.yml` | `pull-request-triage / Type and semver labels` | `pull_request`, `schedule` | `contents: read`, `issues: read`, `pull-requests: write`  |
| Release Preview     | `pull-request-triage.yml` | `pull-request-triage / Release preview`        | `pull_request`, `schedule` | `actions: read`, `contents: read`, `pull-requests: write` |
| Bot Pull Requests   | `daily-upkeep.yml`        | `daily-upkeep / Bot pull requests`             | `schedule`                 | `checks: read`, `contents: read`, `pull-requests: write`  |

A run for a pull request from a fork, or one Dependabot starts, holds a read-only token. The two
checks only read, so they behave the same. The labeling workflows and Release Preview report what
they would set, and the daily sweep sets it on every open pull request. With pull requests turned off, a sweep stops at
once.

---

## 🔍 The Workflows

### Commit Lint

Checks a pull request's title and description, and every commit it adds, against [Conventional
Commits][commits] and [Pull Requests & Code Reviews][prs]: a known type, a kebab-case scope, a
lowercase subject with no full stop, a body, and a breaking change marked by both `!` and a first
`BREAKING CHANGE:` footer. The squash merge makes the title the whole commit, linked to the
description, so both meet the same rules, with a shorter title so the merge's `(#123)` still fits. A
promotion's commits were checked when they merged, so only its title and description are. Merge
commits meet the same rules, so the **Update branch** button's `Merge branch ...` fails: bring a
branch up to date by a rebase or a merge whose message follows them. Over 250 commits fail, as the
API lists no more. Bots meet the same rules.

| Input                           | Default                                       | Sets                                            |
| :------------------------------ | :-------------------------------------------- | :---------------------------------------------- |
| `types`                         | The standard's twelve types                   | The commit types a title may use                |
| `require-scope`                 | `true`                                        | Every title names a scope                       |
| `max-title-length`              | `72`                                          | The longest commit title, emoji included        |
| `max-pull-request-title-length` | `65`                                          | The longest pull request title                  |
| `require-body`                  | `true`                                        | Every commit, and the description, has a body   |
| `commit-lint-exempt-authors`    | Empty                                         | Logins whose commits are left out               |
| `long-lived-branches`           | `Experimental, Development, Preview, Release` | The branches whose pull requests are promotions |

### Branch Flow

Checks that a pull request moves work along a path [Branching Strategy & Workflow][branching]
allows, reading only the head and base branch names. A topic branch is `<type>/<topic>` in
lowercase words joined by hyphens, and merges into the default branch, into `Experimental` for a
spike, or stacks on another topic branch, never into `Preview` or `Release`. A `hotfix/` branch
merges into `Release`, the one exception, whichever branch is the default. A promotion goes one tier
up, and only `Release` merges back, into `Development`. No branch takes a long-lived branch's name
in another letter case, and `Archived` takes no pull requests. The long-lived branches are fixed in
the workflow.

| Input                 | Default                     | Sets                                                                                     |
| :-------------------- | :-------------------------- | :--------------------------------------------------------------------------------------- |
| `types`               | The standard's twelve types | The types a topic branch may start with                                                  |
| `tool-branch-authors` | `dependabot[bot]`           | Tools that name their own branches; theirs need only start `<type>/` and be in lowercase |

### Pull Request Size

Labels a topic branch's pull request by the lines a person reads, for
[Pull Requests & Code Reviews][prs] and [Repository Labels][labels]: lines added plus lines removed,
leaving out lockfiles, files `.gitattributes` marks `linguist-generated`, and files deleted whole.
It replaces any other size label. A promotion is not sized.

| Input                 | Default                                       | Sets                                               |
| :-------------------- | :-------------------------------------------- | :------------------------------------------------- |
| `small-at`            | `10`                                          | The fewest counted lines that make it small        |
| `medium-at`           | `50`                                          | The fewest that make it medium                     |
| `large-at`            | `200`                                         | The fewest that make it large                      |
| `extra-large-above`   | `1000`                                        | The most one pull request may hold                 |
| `fail-on-extra-large` | `false`                                       | Fail the check on an extra large pull request      |
| `labels`              | The five `size:` labels                       | The size labels, smallest first                    |
| `lockfiles`           | Common lockfiles                              | File names left out of the count wherever they sit |
| `long-lived-branches` | `Experimental, Development, Preview, Release` | The branches whose pull requests are promotions    |

Output: `size-label`, the label a pull request's counted lines call for.

### Pull Request Labels

Sets the `type:` label a pull request's title names and the one `semver:` label it calls for, for
[Repository Labels][labels]: `semver: major` for a `!` or a `BREAKING CHANGE:` footer,
`semver: minor` for `feat` or a `type: deprecation` label, `semver: none` for a type that ships
nothing, and `semver: patch` otherwise. A pull request that changes a file `shipped-paths` names
takes at least `semver: patch`, whatever its title, so a `docs`, `test` or `ci` title cannot keep
a shipped change out of the next release; when its changed files can't be read, it takes
`semver: patch` and the run warns. A changed title swaps the type label it set. A title that is not
a Conventional Commit gets no labels, and Commit Lint says why. A promotion carries
pull requests already labeled, so it takes only `type: release`, which keeps it out of the release
notes.
The scheduled run labels every open pull request and every one merged since the latest release, or
every merged one before the first release, so the next release's notes sort them all. That catches
a pull request merged before a run could write its labels, such as Dependabot's or a fork's.

A pull request also takes the labels `inherited-labels` names from the issues in its repository it
closes, such as `type: accessibility` from an Accessibility Report, which no title shows. It only
adds them, and an inherited `type: deprecation` moves it to `semver: minor`. A merged pull request
is asked about its issues only when its description names one with a closing keyword.

| Input                 | Default                                                         | Sets                                                                                                             |
| :-------------------- | :-------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------- |
| `type-labels`         | One `type:` label for each of the twelve types                  | `type=label` pairs: the label each title type adds                                                               |
| `no-release-types`    | `docs, test, ci`                                                | The types that take `semver: none`                                                                               |
| `long-lived-branches` | `Experimental, Development, Preview, Release`                   | The branches whose pull requests are promotions                                                                  |
| `promotion-label`     | `type: release`                                                 | The one label a promotion takes; empty for none                                                                  |
| `inherited-labels`    | `type: accessibility, type: security, type: deprecation, area:` | The labels taken from closed issues; `area:` takes every `area:` label; empty for none                           |
| `shipped-paths`       | Empty, for none                                                 | Newline-separated patterns for the files the repository ships, such as `src/**`; `*` also matches across folders |

### Release Preview

Comments on each promotion and hotfix pull request with the version to tag once it merges, for
[Releases & Versioning][releases], so no one works it out by hand. A promotion to the pre-release
branch leads to the next release candidate, one to the release branch to the release, and a hotfix
into the release branch to the next patch. The note gives the tag and the commands that make and
push it, signed, on the branch the merge leaves it on, and lists each change since the previous
release with the step it calls for: its pull request's `semver:` label, or its title where no pull
request merged it. A hotfix counts by its own title and labels.

It works the version out with `release-version.py`, the script the
[Release Workflow](Release-Workflow.md) checks each tag with, at the same commit as this workflow,
so the tag it gives passes those checks. In its place, the note says:

- **Hold** when the release branch has a hotfix the pull request lacks, with the steps to merge it
  back first.
- **Nothing to release** when every change is `semver: none`.
- **No version yet** when a promotion to the release branch holds changes its last candidate was
  not validated with, so a new candidate comes first, or a hotfix calls for more than a patch.

The note is one comment, updated in place on each run and never repeated. It cannot see a draft
release, as its token only reads, so it counts a tag whose release is still a draft as refused
until it is published, and gives a version past it. Publish every candidate before promoting to the
release branch: the tag check sees a draft candidate, so it can refuse the release the note gives
until that candidate is published. A pull request from a fork, or any other into
the two branches, gets no note. Empty `prerelease-branch` or `release-branch` turns it off.

| Input                | Default                       | Sets                                                        |
| :------------------- | :---------------------------- | :---------------------------------------------------------- |
| `development-branch` | Empty, for the default branch | The branch a promotion to the pre-release branch comes from |
| `prerelease-branch`  | `Preview`                     | The branch candidates are tagged on                         |
| `release-branch`     | `Release`                     | The branch releases are tagged on, and hotfixes merge into  |

### Bot Pull Requests

Lays out each open bot pull request in the pull request template's sections, for
[Pull Requests & Code Reviews][prs], since a bot has no setting for its description. It finds each
section by heading and fills it from facts about the change, so each reads like a person's:

| Section         | Filled from                                                                                                                                                                                                                                                                                                                                          |
| :-------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Summary         | In the shape [Pull Requests & Code Reviews][prs] sets: why the bot opened it, its first paragraph or else the title, and the files, ending with a count of the commits; a bullet per commit, led by any emoji the bot wrote and its `type(scope)`, the first marked as where to start; and a `Left out:` line for what the bot's configuration skips |
| Linked Work     | The issues its commits name in `Refs:` and `Closes:`, or None with the reason                                                                                                                                                                                                                                                                        |
| Validation      | The checks that run on it, and the release notes, changelog and commits the bot links                                                                                                                                                                                                                                                                |
| Risk & Rollback | The workflows, dependencies, ownership and secret files it changes; the version jump; any breaking change; how to undo it                                                                                                                                                                                                                            |
| Footers         | The `BREAKING CHANGE:`, `Refs:`, `Closes:`, `Co-Authored-By:` and `Signed-off-by:` lines its commits carry, each once, last, or left out                                                                                                                                                                                                             |

It keeps a checklist a repository's own template may have, says why any other section is empty,
and folds the bot's own notes after the sections. It leaves out the template's guidance comments
and wraps its own prose at 72 characters, as a commit body is wrapped. The
template is the repository's own, or else the owner's default from its `.github` repository; with
neither, it does nothing.

A marker holding the head commit keeps it from laying out a pull request twice; when new commits
arrive, it lays it out again from the bot's own notes. It leaves alone a bot that filled in every
section itself, and a pull request with no check started in its first hour waits for the next
run. It runs only on a schedule, since a bot's own runs hold a read-only token.

| Input  | Default              | Sets                                                    |
| :----- | :------------------- | :------------------------------------------------------ |
| `bots` | Empty, for every bot | The logins of the bots whose pull requests are laid out |

---

## 🔗 See Also

- [Caller Layout](../distribution/Caller-Layout.md): the callers that run these.
- [Forms & Templates](../distribution/Forms-&-Templates.md#-pull-request-template): the template
  Bot Pull Requests fills in.
- [Release Workflow](Release-Workflow.md): the checks a version tag meets, which Release Preview
  works the next version out from.
- [Triage Workflows](Triage-Workflows.md): what keeps issues and pull requests true to their state.

[commits]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md
[prs]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md
[branching]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md
[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[releases]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md

---

<div align="center">

**Every pull request read the same way, and labeled the same way.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
