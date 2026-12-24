<!--
title: '📜 SCRIPTS'
description: 'Each script in .github/scripts: what it does, the workflow, job and event that run it, the environment it reads, what it writes, its tests, and how to run it locally. Read it before you change a script, or run one outside Actions.'
type: reference
keywords: [scripts, python, environment variables, run summary, gh, yq, unittest, local runs]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📜 SCRIPTS

<a name="top"></a>

**What each script in `.github/scripts` does, what runs it, and how to test it.**

_Each script runs at the commit of the workflow that runs it._

</div>

---

## 💡 How The Scripts Run

The scripts in [`.github/scripts`](../../.github/scripts) hold the logic of Discussion Posts, the
release check, the version note, the Settings workflow and the breaking-change check. Every other
job holds its logic in its own steps. This page is for anyone who changes a script, or meets one in
a run's log. Each is one Python file that imports only the standard library. The scripts reach
GitHub through `gh` and the repository through `git`, and read YAML with mikefarah's `yq`, the Go
one GitHub's runners carry.

- **A step runs each script with `python3 -I`, and passes every value through `env:`**, as
  [The Universal Rules][universal-rules] require. So a script reads environment variables and takes
  no arguments.
- **A universal workflow runs the script beside it.** Discussion Posts, Release and Pull Request
  Triage's Release preview job check out only `.github/scripts`, from the repository and commit
  their own workflow file came from. GitHub names the two in `job.workflow_repository` and
  `job.workflow_sha`. So a caller pinned to a release runs that release's script, as
  [Pinning A Release][pinning] sets out. Each job first checks that neither value is empty, since
  the checkout would then take the caller's own code.
- **A script that only this repository runs comes from its own checkout.** The Settings workflow
  checks out `.github/scripts` at the commit it runs from. The `lint` job of a topic pull request
  runs the base's copy of `workflow-interface.py`, so the pull request cannot loosen the check on
  itself, as
  [The Breaking-Change Check](../distribution/Versioning-&-Rollout.md#-the-breaking-change-check)
  sets out.
- **Every script is tested and linted on each pull request and each push to a long-lived
  branch.** The `test` job of
  [`.github-integration.yml`](../../.github/workflows/.github-integration.yml) runs every test in
  `tests/`: on a pull request when a script, test, workflow, form, page, the pull request template
  or `.github/release.yml` changes, and on every push. Its `lint` job checks `.github/scripts` and
  `tests` with ruff.

---

## 📜 The Scripts

Each workflow's page owns its inputs, permissions and troubleshooting, and the last column links
it. [Callers](Callers.md) shows which caller runs each workflow on which event.

| Script                                                                   | What it does                                                                                                                                                                                                                                        | Run by                                                                                                                                                                                                                                                   | On                                                                                                                                                                                                                                                                                                           | Details                                                                                                              |
| :----------------------------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------- |
| [`discussion-posts.py`](../../.github/scripts/discussion-posts.py)       | Posts each published release in Announcements and a monthly summary in General, and closes each automated post once it has served its purpose. Points an issue labeled as a question to Q&A, and closes the issue                                   | [`discussion-posts.yml`](../../.github/workflows/discussion-posts.yml), job `Discussion posts`, step `Post and close discussions`                                                                                                                        | `release` (`published`), a `push` of a `v*.*.*` tag, `issues` (`labeled`), `schedule` and `workflow_dispatch`                                                                                                                                                                                                | [Discussion Posts](../operations/Discussion-Posts.md)                                                                |
| [`release-version.py`](../../.github/scripts/release-version.py)         | Checks a pushed version tag against the version rules and the changes it releases, before the release is drafted. With `MODE` set to `preview`, it works out the version each promotion or hotfix pull request leads to, and notes it there instead | [`release.yml`](../../.github/workflows/release.yml), job `Release`, step `Verify the tag`<br />[`pull-request-triage.yml`](../../.github/workflows/pull-request-triage.yml), job `Release preview`, step `Write the version note`, with `MODE: preview` | Release: a `push` of a `v*.*.*` tag; on `release` the step skips<br />Release preview: each `pull_request` event the Pull Request caller runs on, `schedule` and `workflow_dispatch`; for a pull request that gets no note, the step skips, unless its base just moved off the pre-release or release branch | [Release](../distribution/Release.md)<br />[Release Preview](../distribution/Pull-Request-Triage.md#release-preview) |
| [`repository-settings.py`](../../.github/scripts/repository-settings.py) | Reads every repository the account owns, reports how its settings, labels and rulesets differ from the standards, and changes them when told to apply. In the ruleset modes, it instead lists or deletes the run's rulesets except Release tags     | [`.github-settings.yml`](../../.github/workflows/.github-settings.yml), job `Repository settings`, step `Apply the settings`                                                                                                                             | `workflow_dispatch`, from the default branch only                                                                                                                                                                                                                                                            | [Repository Settings Workflow](../operations/Repository-Settings-Workflow.md)                                        |
| [`workflow-interface.py`](../../.github/scripts/workflow-interface.py)   | Compares each reusable workflow on a pull request's base with the same file on its head, and fails when a change could break a caller and the pull request does not say it is breaking                                                              | [`.github-integration.yml`](../../.github/workflows/.github-integration.yml), job `lint`, step `Compare each reusable workflow's interface with the base`                                                                                                | `pull_request`: `opened`, `reopened`, `synchronize`, `edited`; on a `push`, the step skips                                                                                                                                                                                                                   | [The Breaking-Change Check](../distribution/Versioning-&-Rollout.md#-the-breaking-change-check)                      |

---

## 📥 What Each Reads

The step that runs a script sets these variables, apart from those the runner sets itself, which
start with `GITHUB_` or `RUNNER_`. A variable named after a workflow input carries that input.

| Script                   | Environment variables                                                                                                                                                                                                                                                                                                                                                                                                                                   | Token                                                                                                                                                                                 | Also reads                                                                                                                                                                                                     |
| :----------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `discussion-posts.py`    | `GITHUB_EVENT_NAME` and `GITHUB_EVENT_PATH`, which pick the work<br />`REPOSITORY` and `SERVER_URL`<br />`SCRIPT_REPOSITORY` and `SCRIPT_SHA`, the commit the script came from<br />One for each input: `POSTS`, `ANNOUNCEMENTS_CATEGORY`, `GENERAL_CATEGORY`, `QUESTIONS_CATEGORY`, `HELP_LABELS`, `QUESTION_LABEL`, `CLOSE_AFTER_DAYS`                                                                                                                | The job's token in `GH_TOKEN`, with the grants [Discussion Posts](../operations/Discussion-Posts.md#-permissions) lists                                                               | The event, and through `gh` the repository's discussion forms, releases, pull requests, issues and discussions. A form in the repository the script came from is read at `SCRIPT_SHA`                          |
| `release-version.py`     | Tag check: `TAG`, `RELEASE_BRANCH`, `PRERELEASE_BRANCH`, `DEFAULT_BRANCH`, `REQUIRE_SIGNED`, `ALLOW_PRERELEASE`, and `GITHUB_OUTPUT`<br />Preview: `MODE`, `NUMBER`, `DEVELOPMENT_BRANCH`, `PRERELEASE_BRANCH`, `RELEASE_BRANCH`; with no `NUMBER`, every open pull request into either branch<br />Both: `REPOSITORY`, `SHIPPED`, `NO_RELEASE`, and `RUNNER_TEMP`, the folder where the steps around it leave and take their part of the job's summary | The job's token in `GH_TOKEN`, with the grants [Release](../distribution/Release.md#-permissions) and [Pull Request Triage](../distribution/Pull-Request-Triage.md#-permissions) list | The version tags and commits in the caller's checkout, with `git`, and through `gh` the releases, the tag's signature, and the pull request that merged each commit                                            |
| `repository-settings.py` | `OWNER`, the account<br />`DOT_GITHUB_REPOSITORY`, this repository<br />`APPLY` and `REMOVE_RULESETS`, from the mode<br />`GITHUB_EVENT_PATH`, the event, for the `repositories` input, which an `env:` block would print in the log                                                                                                                                                                                                                    | `REPOSITORY_SETTINGS_TOKEN` in `GH_TOKEN`, as [The Token](../operations/Repository-Settings-Workflow.md#-the-token) sets out. Without it, the script stops at once                    | Through `gh`, each repository's settings, labels, rulesets and default branch's workflows, and the job names of this repository's workflows at the commit each call pins. Whether a wiki has pages, with `git` |
| `workflow-interface.py`  | `BASE`, the base commit, which it needs: in the `lint` job, the first parent of the merge commit GitHub tests<br />`TITLE` and `BODY`, the pull request's<br />`PROMOTION`, `true` for a promotion<br />`WORKFLOWS`, the folder to compare, `.github/workflows` unless set                                                                                                                                                                              | None: it calls no API                                                                                                                                                                 | Each workflow file at `BASE`, with `git`, and the same file in the working tree, both parsed with `yq`. `CHECK_JOBS` from `repository-settings.py` at `BASE`, with `git`                                       |

---

## 📤 What Each Writes

Each script writes its part of the run summary to the file `GITHUB_STEP_SUMMARY` names, and none
when it is unset.

| Script                   | Run summary                                                                                                                                                | Outputs and log                                                                                      | Changes on GitHub                                                                                                                                                                                                |
| :----------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `discussion-posts.py`    | `Discussion posts:` and its outcome: what the run posted and closed, what it skipped and why, or what stopped it                                           | A warning for each post skipped                                                                      | Starts, fills in, comments on and closes discussions. Comments on an issue labeled as a question, and closes it                                                                                                  |
| `release-version.py`     | Tag check: its part, in `release-check.json` under `RUNNER_TEMP`, which the job's summary step writes out<br />Preview: `Release preview:` and its outcome | Tag check: `version`, `previous-tag`, `bump` (job outputs too) and `notes-start`, to `GITHUB_OUTPUT` | Tag check: none, since the next step drafts the release<br />Preview: adds the version note to each promotion or hotfix pull request, or brings it up to date, and edits a note that no longer applies to say so |
| `repository-settings.py` | `Repository settings`, a section for each repository, then `Set by hand`                                                                                   | Masks each private repository's full name before it prints anything; a warning for each `⚠️` line    | In `Apply the settings`, whatever differs. In `Remove the rulesets`, deletes the run's rulesets except Release tags. The report and list modes change nothing                                                    |
| `workflow-interface.py`  | `Workflow interface`, with each change that could break a caller, or each changed default where there is none                                              | A warning for each changed default                                                                   | None: the run fails when a change could break a caller and the pull request does not say so                                                                                                                      |

---

## 🧪 Tests

Each test answers GitHub's API from a fake, or calls none, so the tests need no network and no
token. Away from CI, a test that parses workflow files skips when `yq` is missing. The runners' `yq`
is mikefarah's, the Go one, so install that: the one pip installs is kislyuk's, a different tool.

| Script                   | Tests                                                                                                                                                                                                                                                                                                                                           | What they cover                                                                                                                                                                      |
| :----------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `discussion-posts.py`    | [`test_discussion_posts.py`](../../tests/test_discussion_posts.py)                                                                                                                                                                                                                                                                              | Each post the script makes, read against the real discussion forms, with a fake GitHub that records every write                                                                      |
| `release-version.py`     | [`test_release_version.py`](../../tests/test_release_version.py)<br />[`test_release_summary.py`](../../tests/test_release_summary.py)<br />[`test_pull_request_triage_summary.py`](../../tests/test_pull_request_triage_summary.py)                                                                                                            | Which version tags it accepts, why it refuses others, and the version notes. The Release job's summary, and Release preview's failed setup steps, run as the workflows run each step |
| `repository-settings.py` | [`test_areas.py`](../../tests/test_areas.py), [`test_rulesets.py`](../../tests/test_rulesets.py), [`test_workflows.py`](../../tests/test_workflows.py), [`test_options.py`](../../tests/test_options.py), [`test_classic_protection.py`](../../tests/test_classic_protection.py), with the fake API in [`fake_api.py`](../../tests/fake_api.py) | Each settings area, each ruleset, the checks read from the workflow files, which repositories a run reads and how it exits, and classic branch protection                            |
| `workflow-interface.py`  | [`test_workflow_interface.py`](../../tests/test_workflow_interface.py)<br />[`test_promotions.py`](../../tests/test_promotions.py)                                                                                                                                                                                                              | Which changes count as breaking and when the check passes them, on a real SHA-256 repository. Which copy of the script the `lint` step runs                                          |

---

## 💻 Running One Locally

Run every command from the root of a clone, with the tools the README names under
[Checks](../../README.md#-checks) on your `PATH`.

1. Run a script's tests, by the file names in the table above:

   ```bash
   python3 -m unittest discover --start-directory tests --pattern 'test_release_version.py'
   ```

2. Run every test, as the `test` job does:

   ```bash
   python3 -m unittest discover --start-directory tests --verbose
   ```

3. Check the workflows in your working tree against a base commit. It needs no token, and
   prints `No reusable workflow changed in a way that could break a caller.` when nothing breaks:

   ```bash
   BASE=HEAD~1 TITLE='docs(x): change' python3 -I .github/scripts/workflow-interface.py
   ```

4. Run the settings script only with a token of your own in `GH_TOKEN`, with the access
   [The Token](../operations/Repository-Settings-Workflow.md#-the-token) lists. Leave `APPLY`
   unset, and the run reports what differs and changes nothing. It reads the `repositories` input
   from the event file `GITHUB_EVENT_PATH` names, and covers every repository without one. The
   report goes to the file `GITHUB_STEP_SUMMARY` names, which the last command prints:

   ```bash
   event="$(mktemp)" summary="$(mktemp)"
   echo '{"inputs": {"repositories": "<repository>"}}' > "$event"
   OWNER=<owner> DOT_GITHUB_REPOSITORY=<owner>/.github GITHUB_EVENT_PATH="$event" \
     GITHUB_STEP_SUMMARY="$summary" python3 -I .github/scripts/repository-settings.py
   cat "$summary"
   ```

`discussion-posts.py` and `release-version.py` have no mode that only reports, and work on the
repository `REPOSITORY` names. Try a change to either through its tests, which run each step as the
workflow does, with a fake `gh`.

---

## 🔗 See Also

- [Universal Workflows][universal]: the rules a universal workflow and its steps meet, and how a
  repository pins a release.
- [Versioning & Rollout](../distribution/Versioning-&-Rollout.md): how a change to a script reaches
  each repository with a release.
- [Callers](Callers.md): which caller runs each workflow, on which event, with which grants.
- [Documentation](../README.md): every page about what this repository provides.

[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[universal-rules]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-the-universal-rules
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release

---

<div align="center">

**Every script tested on each pull request, and shipped with each release.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
