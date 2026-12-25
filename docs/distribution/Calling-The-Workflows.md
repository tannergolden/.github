<!--
title: '📞 CALLING THE WORKFLOWS'
description: 'How another repository on the account calls the universal workflows: the callers and other files it holds, pinning each call to a release, what each calling job grants, the checks the calls report, and how Dependabot moves the pins. Read it before you set up the callers of a repository, or change one.'
type: guide
keywords: [caller workflows, workflow_call, pinning, permissions, required checks, dependabot, reusable workflows]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📞 CALLING THE WORKFLOWS

<a name="top"></a>

**How a repository on the account calls this repository's workflows, at a release it chooses.**

_Short callers with no logic of their own, each call pinned to a release._

</div>

---

## 💡 What It Covers

This page is for anyone setting up another repository on the account to call the universal
workflows: the account's owner, an AI agent, or someone who found a caller and wants to change it.
It gives the steps in order, from the first caller file to a run that shows every check passing.

A SHA-1 repository follows the same steps as a SHA-256 one. The universal workflows support SHA-256
repositories, and SHA-1 where nothing more is needed, as [The Universal Rules][universal-rules] set
out: each accepts an object ID of 40 or 64 characters, so one path serves both.

- **[Calling The Universal Workflows][calling]** sets the rules a caller meets, and
  [Grouping Shared Jobs By Event][grouping] why one caller calls several workflows.
- **[Callers](../references/Callers.md)** shows each of this repository's callers, the model for
  yours.
- **Each workflow's page** lists its inputs, its permissions and the calling job to copy.
- **[Versioning & Rollout](Versioning-&-Rollout.md)** says what a release holds, how one is cut,
  and how a repository moves its pins to one or back.

---

## 📂 Adding The Callers

A repository holds one caller for each kind of event, and each caller calls the workflows for that
event.

First choose the release to pin, as [Pinning Each Call](#-pinning-each-call) sets out, and open this
page at its tag, in GitHub's branch menu. Its links then lead to that release's callers and pages.
The default branch can hold an input no release has yet, or leave out a permission the release still
asks for.

Then copy each caller from this repository's caller of the same name:

| Caller                 | File in the repository    | Copy from                                                                                    | Calls                                                                                                                                                                                                                                     |
| :--------------------- | :------------------------ | :------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 🔀 Pull Request        | `pull-request.yml`        | [`.github-pull-request.yml`](../../.github/workflows/.github-pull-request.yml)               | [Baseline Checks](Baseline-Checks.md), [Dependency Review](Dependency-Review.md), [Pull Request Checks](Pull-Request-Checks.md), [Content Checks](Content-Checks.md), [Pull Request Triage](Pull-Request-Triage.md)                       |
| 🏁 Pull Request Closed | `pull-request-closed.yml` | [`.github-pull-request-closed.yml`](../../.github/workflows/.github-pull-request-closed.yml) | [Branch Cleanup](../operations/Branch-Cleanup.md)                                                                                                                                                                                         |
| 📤 Push                | `push.yml`                | [`.github-push.yml`](../../.github/workflows/.github-push.yml)                               | [Baseline Checks](Baseline-Checks.md), [Content Checks](Content-Checks.md), [CI Failure](CI-Failure.md)                                                                                                                                   |
| ⏰ Schedule            | `schedule.yml`            | [`.github-schedule.yml`](../../.github/workflows/.github-schedule.yml)                       | [Baseline Checks](Baseline-Checks.md), [Daily Upkeep](../operations/Daily-Upkeep.md), [Issue Status](../operations/Issue-Status.md), [Pull Request Triage](Pull-Request-Triage.md), [Discussion Posts](../operations/Discussion-Posts.md) |
| 🔔 Tracking            | `tracking.yml`            | [`.github-tracking.yml`](../../.github/workflows/.github-tracking.yml)                       | [Issue Status](../operations/Issue-Status.md)                                                                                                                                                                                             |
| 💬 Issue Labeled       | `issue-labeled.yml`       | [`.github-issue-labeled.yml`](../../.github/workflows/.github-issue-labeled.yml)             | [Discussion Posts](../operations/Discussion-Posts.md)                                                                                                                                                                                     |
| 🏷️ Release Tag         | `release-tag.yml`         | [`.github-release-tag.yml`](../../.github/workflows/.github-release-tag.yml)                 | [Release](Release.md), [Discussion Posts](../operations/Discussion-Posts.md), [Issue Status](../operations/Issue-Status.md)                                                                                                               |

1. **Create** each file in the repository's `.github/workflows/`, named as the second column,
   without the `.github-` prefix this repository's callers carry.
2. **Copy** the caller's `name:`, `on:`, `permissions: {}` and `concurrency:` from this repository's
   file. The name keeps its emoji, as [Names In The Actions List][names] asks, and the concurrency
   group cancels runs as [Callers](../references/Callers.md) describes for each caller.
3. **Copy** each calling job with its ID, its `name:`, and any `needs:` and `if:`, such as the
   `if: always()` that runs `ci-failure` after a failed check, or the
   `if: github.event.pull_request.state == 'open'` that skips a gate on a closed pull request. Copy
   a job's own `concurrency:` too, which the 🏷️ Release Tag caller's `discussion-posts` job has, so
   a tag's push and its release wait for each other and make one post. Take its `permissions:` and
   `uses:` from the steps below.
4. **Leave out** [`.github-integration.yml`](../../.github/workflows/.github-integration.yml),
   which runs this repository's own `lint` and `test`. Another repository runs its own `lint`,
   `test` and `build` from a workflow of its own, as [Lint, Test & Build][lint-test-build] sets
   out.
5. **End** each workflow of the repository's own that runs on a push to a long-lived branch, such as
   the one that runs its `lint`, `test` and `build`, with a `ci-failure` job that calls
   [CI Failure](CI-Failure.md), as [Continuous Integration & Delivery][ci-tracking] sets out. The
   job comes last: its `needs:` names every other job of the workflow, `if: always()` runs it after
   a failure too, and it grants `actions: read` and `issues: write`, as
   [Calling It](CI-Failure.md#-calling-it) shows. On a pull request it is skipped, and lists as one
   skipped check that no ruleset requires.
6. **Leave out** `dependency-review` in a private repository, as
   [Dependency Review](Dependency-Review.md) explains. Its file holds only that job, so nothing else
   goes with it. Put it back on every long-lived branch before the repository goes public, as
   [Going Public][going-public] sets out, since no run says it is missing. A template that public
   repositories are made from keeps it.
7. **Choose** how often the ⏰ Schedule caller runs. Keep its daily cron, or in a private repository,
   name one day of the week, such as `41 12 * * 1` for Mondays, as [What A Caller Holds][holds]
   allows.

   A private repository's runs draw on the account's Actions minutes, and GitHub bills each job at
   least one whole minute. So a pull request costs it about 13 minutes when it opens, and 12 for
   each later push or edit. Each push to a long-lived branch costs 7, and each scheduled run 11. A
   daily cron alone comes to about 335 minutes a month, and a weekly one to about 48.

   All the account's private repositories share one monthly allowance, which GitHub's page _GitHub
   Actions billing_ gives, so prefer the weekly cron where there are several. Once it is used up,
   GitHub bills for more or starts none of their jobs. The payment method and budgets under the
   account's **Settings > Billing & Licensing** decide which.

   A weekly cron delays what the caller's jobs do:
   - **The monthly summary** in Discussions still posts, since a weekly run always falls in a
     month's first seven days. If that run fails, or GitHub drops it, run the caller by hand by the
     7th, in UTC, or the month before gets no summary.
   - **Each other sweep acts up to a week late.** Items their authors answered go back to triage,
     stale items are marked and closed, bot pull requests are laid out, forks' pull requests are
     sized and labeled and the issues they close get their status, each open promotion's or
     hotfix's version note catches up, and the automated discussion posts that are done close that
     much later. A pull request from Dependabot is still labeled at once.
   - **The full-history secret scan and Workflow lint's online audits run weekly.** Only this
     caller turns on `zizmor-online`, so no other run makes those audits.

8. **List** the repository's own long-lived branches under the 📤 Push caller's `branches:`, as this
   repository's caller lists its own. Where they differ from the default,
   `Experimental, Development, Preview, Release`, pass the same list as `long-lived-branches` to
   each job that calls a workflow that takes it: `baseline-checks`, `pull-request-checks`,
   `pull-request-triage` and `dependency-review` in each caller, and `ci-failure` in the 📤 Push
   caller and in each workflow of the repository's own. Pass `branch-cleanup` the list with
   `Archived` added, the final branch of a repository no longer maintained, so it never deletes that
   branch either. Two kinds of repository need more:
   - **One that tags anywhere but on `Release` and `Preview`** also passes `release-branch` and
     `prerelease-branch` to `release` and `pull-request-triage`, as
     [Release's Calling It](Release.md#-calling-it) sets out.
   - **One that promotes one branch into another** first takes up the four tiers that
     [The Long-Lived Branches][long-lived] names, with `Development` as its default branch. Branch
     flow passes a promotion only between them. GitHub deletes any other branch when its pull
     request merges, since the rulesets guard only them and the default branch.
9. **Pass** under `with:` only the inputs the repository needs, each named on its workflow's page.
   Where more than one caller calls a workflow, pass an input in each of them, with the same value.
   It counts only in the caller that passes it, so the ⏰ Schedule caller's run would undo what the
   others set. `zizmor-online` is the exception, which only the ⏰ Schedule caller passes.
   `content-checks` must pass `expected-license`, since only the repository can state its license.
   The values this repository passes, such as `shipped-paths`, describe this repository, so read the
   page before you copy one.

[What A Caller Holds][holds] sets what else a caller may hold, and what it never does.

---

## 📌 Pinning Each Call

Each call names the version tag of a published release of this repository, such as `v1.0.0`, as
[Pinning A Release][pinning] sets out. [Actions From Other Repositories][actions-pins] requires a
full commit SHA, and the tag is an exception to it that only the account's owner grants, for the
reusable workflows of the account's own repositories alone. This repository is a SHA-256 repository,
so its commit IDs are 64 characters, and Dependabot moves a commit pin of at most 40 characters, so
it cannot move one of them. A release's tag never moves, so the pin still names one release.

1. **Choose** a published release on this repository's **Releases** page, and take its tag, such as
   `v1.0.0`, or a candidate's, such as `v1.0.0-rc.4`, to try a version before its release. Never
   pin a tag that moves, such as `v1`, or a branch.
2. **Write** each `uses:` with the owner's path, an `@` and the tag, with no comment after it, as
   the **Calling It** section of each workflow's page shows:

   ```yaml
   jobs:
     baseline-checks:
       name: baseline-checks
       permissions:
         contents: read # check out the repository
       uses: tannergolden/.github/.github/workflows/baseline-checks.yml@<version>
   ```

3. **Never call by local path.** A `uses:` such as `./.github/workflows/baseline-checks.yml`
   resolves to the caller's own commit, so it works only in this repository, and the
   [settings workflow](../operations/Repository-Settings-Workflow.md) counts such a call's checks
   only here.

The settings workflow allows every action and workflow of the account, `tannergolden/*`, and turns
on the Actions setting that requires each action pinned to a full commit SHA. GitHub applies it to
actions alone, and lets a reusable workflow be called at a tag, so these calls run.

---

## 🔐 Granting Each Calling Job

A calling job grants what the jobs of its workflow ask for, and the workflow can only lower it.

1. **Copy** the `permissions:` block from the **Calling It** section of each workflow's page, with
   the comment beside each permission, as [Tokens & Permissions][tokens] asks.
2. **Grant all of it**, even a permission a job leaves unused on one event. This repository's
   💬 Issue Labeled caller grants `contents: read` for that reason, as its comment says.
3. **Grant no more.** Keep `permissions: {}` at the top of the caller, and grant on each calling job
   only what its page lists.
4. **Check the grants when a pin moves.** A release whose jobs ask for more is a breaking change,
   and its calls fail until each caller grants it, as the breaking-change table in
   [Versioning & Rollout](Versioning-&-Rollout.md#-the-breaking-change-check) shows. Check the rest
   of the caller too, such as its `on:` and each job's `if:`, as
   [Moving A Repository To A Release](Versioning-&-Rollout.md#-moving-a-repository-to-a-release)
   sets out.

---

## ✅ The Checks The Calls Report

A called job reports its check as `<calling job> / <job name>`, such as
`baseline-checks / Secret scan`. So keep each calling job's ID and `name:` as this repository's
callers have them: the calling job's name is the first half of each check a ruleset requires.

| Calling job           | Jobs whose checks the rulesets require                           | Jobs reported but not required                         |
| :-------------------- | :--------------------------------------------------------------- | :----------------------------------------------------- |
| `baseline-checks`     | Secret scan, Workflow lint and Repository hygiene                | None                                                   |
| `content-checks`      | Prose lint and License check                                     | Merge conflict, which sets a label                     |
| `pull-request-checks` | Sign-off, Conventional commits and Branch flow                   | None                                                   |
| `dependency-review`   | Dependency review, in a public repository                        | None                                                   |
| `pull-request-triage` | None                                                             | Size label, Type and semver labels and Release preview |
| `issue-status`        | None                                                             | Issue status, which sets an issue's status label       |
| `branch-cleanup`      | None                                                             | Branch cleanup, once the pull request closes           |
| `ci-failure`          | None                                                             | CI failure, which a pull request skips                 |
| The repository's own  | `lint`, `test` and `build`, a check for every matrix combination | Any other job of its own                               |

[Required Checks][required-checks] in Branch Protection says why a pull request merges only once
these pass, and why a check that only labels a change is never required. The settings workflow names
them from each workflow on the default branch that runs on `pull_request`, reading each called job's
name from this repository at the release the call pins, as
[Required Checks on the settings workflow's page][settings-checks] sets out. So:

- **A renamed calling job renames its checks.** A ruleset that requires the earlier name waits for a
  check that never comes. An apply of the settings workflow takes the earlier name out only once no
  caller reports it. So rename the job in every caller that holds it, the 📤 Push caller included.
- **A filtered trigger drops its checks.** A caller whose `pull_request` trigger filters by branch
  or path, or whose `types` leave out `opened` or `synchronize`, skips some pull requests. So a run
  of the settings workflow requires none of its checks.
- **A skipped calling job drops its checks.** One whose `if:` is false reports a single skipped
  check under its own name, such as `content-checks`, and none named `<calling job> / <job name>`.
  The pull request then waits for the ones a ruleset requires. So give a gate's calling job no `if:`
  that can be false on an open pull request, such as one that skips drafts or Dependabot.
- **A pin can rename a check too.** A release that renames or moves a job is a breaking change, as
  [Versioning & Rollout](Versioning-&-Rollout.md#-the-breaking-change-check) shows.

---

## 🤖 Letting Dependabot Move The Pins

1. **Add** `.github/dependabot.yml` with a `github-actions` entry, such as this one. Its first group
   holds this repository's workflows, whatever the step to the release, since a repository moves all
   its pins together:

   ```yaml
   version: 2
   updates:
     - package-ecosystem: 'github-actions'
       directory: '/'
       schedule:
         interval: 'weekly'
       # A release must be a week old before Dependabot proposes it.
       cooldown:
         default-days: 7
       # Titles read build(deps): and become the squash commit.
       commit-message:
         prefix: 'build'
         include: 'scope'
       # Branches start with build/, in lowercase with hyphens.
       pull-request-branch-name:
         prefix: 'build'
         word-separator: '-'
         branch-name-case: 'lowercase'
       # Every pin of a workflow from tannergolden/.github moves in one pull request. Other minor
       # and patch updates arrive together, and each other major update arrives alone. A group's
       # name is one short word, since Dependabot builds the title from it.
       groups:
         workflows:
           patterns: ['tannergolden/.github/*']
         actions:
           patterns: ['*']
           exclude-patterns: ['tannergolden/.github/*']
           update-types: ['minor', 'patch']
   ```

   The file also holds an entry for every other kind of pin the repository has, such as an `npm`
   entry for its packages. Each takes the same schedule, cooldown, commit message and branch name
   settings, as [Version Updates][version-updates] in Dependency Management sets out.

2. **List** every folder that holds a composite action under `directories`, if the repository has
   one, as [GitHub Actions][dm-actions] in Dependency Management sets out.
3. **Keep** each pin on a release's tag. Dependabot raises the tag to each later release in a pull
   request. A pin on a candidate, such as `v1.2.0-rc.1`, is raised to a later candidate too. It
   never moves a pin to one of this repository's commits, whose IDs are 64 characters, so change
   such a pin to a release's tag by hand.
4. **Merge** Dependabot's pull request as
   [Moving A Repository To A Release](Versioning-&-Rollout.md#-moving-a-repository-to-a-release)
   sets out, and go back to a release as
   [Rolling Back](Versioning-&-Rollout.md#-rolling-back) sets out.

---

## 📦 Files A Repository Holds

Beside its callers, a repository holds the files its checks look for. Add each it lacks in the pull
request that adds the callers, or before it:

- **The root files**, as [What Every Repository Holds][root-files] sets out. Baseline Checks fails
  when one is missing, and holds each to the rules its
  [Repository Hygiene](Baseline-Checks.md#repository-hygiene) section lists:
  - `README.md`, and no README directly in `.github/`.
  - `.gitignore`, whose rules match no file Git tracks.
  - `.gitattributes`, whose first rule is `* text=auto eol=lf`.
  - `.editorconfig`, with `root = true` and the `[*]` settings that section names.
  - `CODEOWNERS`, at the root alone, not in `.github/` or `docs/`.
- **A license, or the words that grant none.** A licensed repository holds `LICENSE` at its root
  and passes the license's SPDX identifier, such as `MIT`, as `expected-license` to Content Checks.
  One without a license holds no license file, passes `expected-license: none`, and says
  `All rights reserved.` in its README's footer, as [The License][license] sets out and
  [License Check](Content-Checks.md#license-check) reads it.
- **`.github/dependabot.yml`**, with the `github-actions` entry that
  [Letting Dependabot Move The Pins](#-letting-dependabot-move-the-pins) gives, and one for every
  other kind of pin the repository has.
- **`.github/release.yml`**, where the repository calls Release: a copy of
  [this repository's `release.yml`](../../.github/release.yml). It sorts the release notes into
  groups and leaves the promotions out. GitHub never takes it from the account's `.github`
  repository, as [the Release job](Release.md#release) sets out.
- **Its own pull request template, if it keeps one.** Conventional commits, in Pull Request Checks,
  fails a description whose Validation section is laid out otherwise than its
  [Conventional Commits](Pull-Request-Checks.md#conventional-commits) section sets out, and GitHub
  starts each description from the template on the default branch. So before the pull request
  that adds the callers, merge a change that lays out the template's Validation section as
  [this repository's template](../../.github/pull_request_template.md) does, or deletes the
  template so the repository takes that one, unless
  [Replacing A Default](../references/Community-Health-Files.md#-replacing-a-default) says it keeps
  its own.

---

## 🔍 Checking The Result

An AI agent prepares the callers and opens each pull request. It asks the owner to run the
⚙️ Settings workflow, with its **Repositories** field filled in, and to merge.

A repository made from the account's template already holds the callers, so its first apply can
require the checks at once.

1. **Run** the ⚙️ Settings workflow in this repository before the pull request that adds the
   callers, with **Repositories** naming the repository and **Mode** on **Report what differs**, as
   [Running It](../operations/Repository-Settings-Workflow.md#-running-it) sets out. Name a private
   repository by the label a run gave it, such as `private repository 2`, since its own name stops
   the run.
2. **Read** its summary for what it would change, and make the repository's own workflows ready for
   it. Applying the settings turns on GitHub's rule that every action be pinned to a full commit
   SHA, so first pin the actions in them. It also makes the workflow token read-only by default and
   stops it opening pull requests. So give each job that writes its own `permissions:`, and expect a
   workflow that opens pull requests with that token to fail.
3. **Run** it again with **Apply the settings**. A report changes nothing. Only this run creates the
   labels the callers' jobs set, such as the size labels, and turns on the dependency graph that
   Dependency Review needs. Until the callers reach the default branch, it may warn that the
   rulesets leave the status checks rule out.
4. **Allow** by hand each action or reusable workflow of another owner that the callers' pull
   request adds. Leave out GitHub's own, and any that a workflow on the default branch uses already.
   GitHub refuses a workflow that uses one missing from the list of allowed actions. Add it under
   **Settings > Actions > General**, by its full path and `@*`, such as `pnpm/action-setup@*`. A run
   adds only those the default branch uses, as [Read From The Repository][outside-actions] sets out.
5. **Open** a pull request that adds the callers. It runs the workflow files on its own branch, so
   its checks show each check of the 🔀 Pull Request caller, named as the table above shows. Only the
   `ci-failure / CI failure` check of a workflow of the repository's own shows as skipped.
6. **Merge** it once every check passes.
7. **Run** the settings workflow again, on **Report what differs** and then on
   **Apply the settings**. It reads the callers from the default branch, so after the merge, its
   rulesets require the checks the table above lists. A pull request already open then waits on them
   until a push to it runs them.
8. **Carry** the callers into each other long-lived branch, with the workflow that runs the
   repository's own `lint`, `test` and `build`. The rulesets now require their checks there too:
   - **`Experimental`** gets no promotion, so merge into it a topic branch cut from it that holds
     those workflows and the files they check.
   - **`Preview` and `Release`** get them with the next promotions. Until then, a hotfix into
     `Release` adds them itself. A candidate already on `Preview` waits for another promotion of
     `Development`, which brings them.
9. **Run** the ⏰ Schedule caller once by hand, with **Run workflow** on the repository's **Actions**
   tab, to see its sweeps pass before their first scheduled run.
10. **Publish** a release for the latest version, if the repository had versions before it called
    Release. Do it before the next version tag. Tag that version with a `v`, such as `v2.3.0`, on
    the commit it was released from, and publish a release for that tag.
    [The Release job](Release.md#release) counts the next version from it.

A `lint`, `test` or `build` job added later is required only after another apply. An apply requires
it on every long-lived branch at once. So wait until the job is on `Release`, or apply at once where
nothing has been promoted into `Preview` yet. To require it sooner, add its check to the integration
ruleset by hand. Either way, carry the job into `Experimental` as in step 8.
[Running It](../operations/Repository-Settings-Workflow.md#-running-it) says when else to run the
settings workflow.

---

## 🧯 Troubleshooting

| What you see                                                                                                      | Why                                                                                                                                                               | What to do                                                                                                                                                                                    |
| :---------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ⚠️ `no workflow on the default branch reports a required check, so the rulesets leave the status checks rule out` | The callers have not reached the default branch                                                                                                                   | Merge the pull request that adds them, then run the settings workflow again                                                                                                                   |
| ⚠️ `… filters its pull_request trigger by …, so …`                                                                | The caller skips some pull requests, so its check could wait forever                                                                                              | Run the caller on every pull request                                                                                                                                                          |
| ⚠️ `ruleset '<name>' requires <check>, which no workflow on the default branch reports, …`                        | A calling job was removed, or the run could not name every check, so it removed none                                                                              | Remove the check from the ruleset                                                                                                                                                             |
| A pull request waits on every check                                                                               | The callers reached its base branch after its last push, or have not reached it, or its last commit's message holds `[skip ci]` or another of GitHub's skip words | Rebase a topic branch onto its base and push it, or push a commit without the word. Where the base holds no callers yet, add them, and the files they check, on the pull request's own branch |
| A checkout step fails with "No url found for submodule path '<path>' in .gitmodules"                              | The repository tracks a folder that is a Git repository of its own                                                                                                | Run `git rm --cached <path>` and add the folder to `.gitignore`, or add it with `git submodule add <url> <path>`                                                                              |
| A call fails after its pin moves                                                                                  | The release asks the calling job for a permission it does not grant, or no longer takes an input the call passes                                                  | Grant and pass what the workflow's page lists, as [Granting Each Calling Job](#-granting-each-calling-job) sets out                                                                           |
| Workflow lint fails on a `uses:` of `.github`                                                                     | The call names a branch, or another ref that is not a release's commit or tag                                                                                     | Pin a release, as [Pinning A Release][pinning] sets out                                                                                                                                       |

---

## 🔗 See Also

- [Universal Workflows][universal]: which workflows every repository calls, and the rules a caller
  meets.
- [Callers](../references/Callers.md): each of this repository's callers, what it calls, and what
  each calling job grants and passes.
- [Versioning & Rollout](Versioning-&-Rollout.md): what a release holds, how one is cut, and how a
  repository moves its pins to one or back.
- [Branch Protection][branch-protection]: the rulesets that require the checks callers report.
- [Dependency Management][dm-actions]: how Dependabot keeps every pin current.
- [Repository Settings Workflow](../operations/Repository-Settings-Workflow.md): how a run names
  the checks each ruleset requires.
- [Documentation](../README.md): every page about what this repository provides.

[settings-checks]: ../operations/Repository-Settings-Workflow.md#required-checks
[outside-actions]: ../operations/Repository-Settings-Workflow.md#read-from-the-repository
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[universal-rules]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-the-universal-rules
[calling]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-calling-the-universal-workflows
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[holds]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#what-a-caller-holds
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[names]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#names-in-the-actions-list
[lint-test-build]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#lint-test--build
[long-lived]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-the-long-lived-branches
[ci-tracking]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#required-checks
[actions-pins]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#actions-from-other-repositories
[tokens]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#tokens--permissions
[branch-protection]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md
[required-checks]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md#-required-checks
[dm-actions]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md#github-actions
[version-updates]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md#version-updates
[root-files]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#-what-every-repository-holds
[going-public]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md#going-public
[license]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#the-license

---

<div align="center">

**Every repository calls the same workflows, at the release it chose.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
