<!--
title: '⚙️ REPOSITORY SETTINGS WORKFLOW'
description: 'How the one workflow started by hand brings every repository on the account in line with the settings standards: the token it needs, setting it up, running it, and what it changes and leaves alone. Read it before you set it up or run it.'
type: guide
keywords: [repository settings, rulesets, labels, administration token, fine-grained token, environment secret, workflow_dispatch, dry run]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# ⚙️ REPOSITORY SETTINGS WORKFLOW

<a name="top"></a>

**How one workflow, started by hand, holds every repository to the settings standards.**

_Set once in the standards, applied everywhere from here._

</div>

---

## 💡 What It Covers

`.github/workflows/.github-settings.yml` brings every repository the account owns in line with three
standards: [Repository Settings][settings], [Branch Protection][protection] and
[Repository Labels][labels]. Its script, `.github/scripts/repository-settings.py`, reads each
repository's settings, rulesets and labels, reports what differs, and changes it when the run is
told to.

- **It is the one workflow on the account started by hand.** Every other workflow runs on an event
  or a schedule, so nothing depends on someone remembering it. This one changes settings
  account-wide, so a person runs it after reading what it would change.
- **Nothing calls it.** It has no `workflow_call` trigger, and no caller names it. It runs here, on
  this repository's default branch, and reaches the other repositories through the API.
- **It is the one workflow here that holds a secret.** The shared workflows take none, as
  [Universal Workflows][universal] sets out, because they run in every repository. This one runs
  only here, and [Why It Needs A Token](#-why-it-needs-a-token) says why it cannot work without one.

The standards say what each setting is and why. This page says how the workflow applies them.

---

## 🔑 Why It Needs A Token

`GITHUB_TOKEN` can never change a repository's settings: it has no administration permission, and
reaches only its own repository. So the workflow reads a fine-grained personal access token,
`REPOSITORY_SETTINGS_TOKEN`, from the `repository-settings` environment.

- **The environment keeps the token from every other workflow.** Only a job naming it, on a branch
  it allows, can read the token.
- **Only the reviewed workflow uses it.** The job runs only on the default branch, so a workflow
  edited on a topic branch never reads the token. A change to the workflow or its script lands by
  pull request first.
- **The token can do what the account's owner can do in every repository**, so it is treated like
  that owner's password: kept in the environment alone, never in a file, a log or a message, and
  revoked at once if it leaks, as [Security & Secrets][secrets] sets out.

The token needs these repository permissions, on all of the account's repositories:

| Permission         | Access         | What it is for                                                                                                                                      |
| :----------------- | :------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Administration** | Read and write | Features, merging, security features, Actions settings and rulesets                                                                                 |
| **Contents**       | Read and write | Reading the workflows that name the required checks. GitHub returns the merge settings only to a token that can write contents. The run writes none |
| **Issues**         | Read and write | Creating and correcting labels                                                                                                                      |
| **Discussions**    | Read-only      | Counting discussions, to keep the tab on where a repository uses it                                                                                 |
| **Metadata**       | Read-only      | Required by every token                                                                                                                             |

---

## 🧰 Setting It Up

The account's owner sets this up once, before the first run, in three parts: the token, the
environment, then the secret that joins them. GitHub Free offers environments only in a public
repository, so this one stays public: in a private repository on Free, GitHub ignores the
environment's secrets.

### Names And Settings

Spell the environment and the secret exactly as below: the workflow finds each by its name. The
token's name is only a label for you.

| Where           | Field                      | Use                                                                 |
| :-------------- | :------------------------- | :------------------------------------------------------------------ |
| **Token**       | **Token name**             | `repository-settings`                                               |
|                 | **Description**            | The paragraph in [Description To Paste](#description-to-paste)      |
|                 | **Resource owner**         | Your account, `tannergolden`                                        |
|                 | **Expiration**             | **30 days**, GitHub's default; never **No expiration**              |
|                 | **Repository access**      | **All repositories**                                                |
|                 | **Repository permissions** | Administration, Contents and Issues: **Read and write**             |
|                 |                            | Discussions and Metadata: **Read-only**                             |
|                 | **Account permissions**    | None                                                                |
| **Environment** | Name                       | `repository-settings`                                               |
|                 | **Deployment branches**    | **Selected branches and tags**                                      |
|                 | Branch rules               | `Experimental`, `Development`, `Preview` and `Release`, each a rule |
|                 | **Required reviewers**     | Off                                                                 |
|                 | **Wait timer**             | Off                                                                 |
| **Secret**      | Name, in the environment   | `REPOSITORY_SETTINGS_TOKEN`                                         |
|                 | Value                      | The token                                                           |

### Description To Paste

Paste this paragraph into the token's **Description** field, so anyone who finds the token later
knows what it is for:

```text
Used by the ⚙️ Settings workflow in tannergolden/.github to apply the settings standards to every repository. Stored only as REPOSITORY_SETTINGS_TOKEN in its repository-settings environment. Delete it at once if it leaks.
```

GitHub gives an environment no description field, in its settings page or its API, so the
environment's purpose is written here and in the workflow's opening comment.

### 1. Create The Token

1. From your profile picture, open **Settings > Developer settings > Personal access tokens >
   Fine-grained tokens**, and choose **Generate new token**.
2. Fill in the form:
   - **Token name**: `repository-settings`, so you can tell it from your other tokens.
   - **Description**: paste the paragraph from [Description To Paste](#description-to-paste).
   - **Resource owner**: your account, `tannergolden`.
   - **Expiration**: **30 days**, the default GitHub offers. Never choose **No expiration**: a
     token that never expires stays dangerous long after anyone remembers it. Note the date, and
     replace the token before it, as [Replacing The Token](#replacing-the-token) says.
   - **Repository access**: **All repositories**, so the token also reaches a repository created
     later.
   - **Repository permissions**: set these five, and leave every other one at **No access**:
     - **Administration**: **Read and write**
     - **Contents**: **Read and write**
     - **Issues**: **Read and write**
     - **Discussions**: **Read-only**
     - **Metadata**: **Read-only**, which GitHub sets for every token
   - **Account permissions**: none.
3. Choose **Generate token**, then copy it. GitHub shows it only this once, so go straight on to
   [step 3](#3-add-the-token-as-a-secret), and never paste it into a file, a chat or a message.

[Why It Needs A Token](#-why-it-needs-a-token) says what each permission is for.

### 2. Create The Environment

1. In this repository, open **Settings > Environments**, and choose **New environment**.
2. Name it `repository-settings`, and choose **Configure environment**.
3. Leave **Required reviewers** and **Wait timer** off. You start every run yourself, and a dry run
   changes nothing, so neither adds a check.
4. Under **Deployment branches and tags**, choose **Selected branches and tags**. Then add a rule for
   each of the four long-lived branches, `Experimental`, `Development`, `Preview` and `Release`:
   choose **Add deployment branch or tag rule**, set **Ref type** to **Branch**, enter the branch's
   name exactly, and choose **Add rule**.

The job runs only from the default branch, and the four rules follow it through each phase of the
repository, whichever branch it is. No topic branch can reach the token.

### 3. Add The Token As A Secret

1. On the same page, under **Environment secrets**, choose **Add secret**.
2. Name it `REPOSITORY_SETTINGS_TOKEN`, paste the token as its value, and choose **Add secret**.

Add it under **Environment secrets**, not **Environment variables** or the repository's own secrets:
a variable's value shows to anyone who can open the settings, and the job reads the secret only
from this environment.

Or set it from a terminal with `gh`, which asks for the value rather than taking it as an argument,
so it stays out of your shell history:

```bash
gh secret set REPOSITORY_SETTINGS_TOKEN --env repository-settings --repo tannergolden/.github
```

### 4. Check It

Run the workflow in **Report what differs** mode, as Running It below sets out. A run whose summary
lists every repository on the account can read with the token. If it stops,
[When A Run Fails](#-when-a-run-fails) says why.

### Replacing The Token

Before the token expires, create a new one with the same settings, set it as the secret again, then
delete the old one in **Fine-grained tokens**. An expired token stops a run at its first read,
changing nothing. If the token leaks, delete it at once and create another, as
[Security & Secrets][secrets] sets out.

---

## ▶️ Running It

1. Open this repository's **Actions** tab, choose **⚙️ Settings**, then **Run workflow**, on
   the default branch.
2. Leave **Mode** on **Report what differs**. The run reads every repository and lists what it
   would change in its summary, changing nothing.
3. Read the summary. Where a change looks wrong, fix the standard or the repository first.
4. Run it again in **Apply the settings** mode. The summary then lists what it changed.

| Mode                            | What it does                                                         |
| :------------------------------ | :------------------------------------------------------------------- |
| **Report what differs**         | Lists what differs from the standards, changing nothing: the default |
| **Apply the settings**          | Changes what differs, and lists what it changed                      |
| **List the rulesets to remove** | Lists the rulesets the next mode would delete, changing nothing      |
| **Remove the rulesets**         | Deletes the rulesets the workflow creates, as set out below          |

To try a change on one repository before the rest, or to bring one back in line, name it in
**Repositories**, such as `tannergolden/template`. Separate several with commas. Name a private
repository by its number in an earlier summary, such as `private repository 2`: the run's log shows
what you type, and the log is public. A name that matches no repository stops the run before it
reads anything. Leave the field empty to cover every repository.

Run it after a change to one of the three standards lands here, after creating a repository, and
whenever a repository may have drifted. A repository with nothing to change or report reads
"Already in line"; one with only ⚠️ notes needs no change either.

A second run after the first apply finishes the code scanning rule: default setup finds a
repository's languages after the first run turns it on, and the rule waits for them.

### Removing The Rulesets

To lift the rulesets at once, when a ruleset itself is wrong, such as one that requires a check
nothing reports, run the workflow in **Remove the rulesets** mode. Never use it to land a
pull request a rule rightly blocks: fix what the rule found, as Branch Protection sets out.

It deletes the five rulesets it creates (Integration, Preview, Release, Experimental and Release
tags) and reads or changes nothing else: merge settings, labels, security and Actions settings stay
as they are, and so does any other ruleset a repository holds. It finds them by name, so a ruleset
made by hand under one of those names goes too. **List the rulesets to remove** shows what it would
delete first, and **Repositories** limits it to the repositories named.

The next run in **Apply the settings** mode creates them again, so correct the standard or the
repository first. That run also limits issues and pull requests to collaborators again, since a
repository without these rulesets counts as one no run has set up. Until then, release tags can be
moved, though release immutability still locks the tag of a published release.

---

## 🔧 What It Sets

Each repository the account owns, except an archived repository or a fork, gets the following:

| Area                  | What the run sets                                                                                                                                                                                                                                                                                                                                                        |
| :-------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Features**          | Issues and pull requests on, open to collaborators only, the first time a run sets the repository up; an opening the owner makes by hand afterwards stays, and is noted. Wiki, projects and discussions on only where the repository uses them, and discussions always on here, for the account's forum                                                                  |
| **Merging & commits** | Squash merges and merge commits with the pull request's title as their default message; no rebase merging; update branch, auto-merge, branch deletion and web sign-off on                                                                                                                                                                                                |
| **Actions**           | Selected actions only, pinned by full commit SHA: GitHub's, the account's own, and each outside action and reusable workflow the default branch already runs. The workflow token reads only and never approves. Checks, runs, statuses, artifacts and logs kept for GitHub's default 90 days. On a public repository, every outside contributor's run waits for approval |
| **Security**          | Dependabot alerts, which turn on the dependency graph, and security updates; release immutability. On a public repository, also private vulnerability reporting, secret scanning, push protection and CodeQL default setup, which waits for Actions to be on, or default setup off where the repository runs CodeQL from a workflow of its own                           |
| **Labels**            | Every shared label, created where missing, and corrected where its name, color or description differs. A repository's own labels stay                                                                                                                                                                                                                                    |
| **Rulesets**          | The Integration, Preview, Release, Experimental and Release tags rulesets, created where missing and corrected where they differ                                                                                                                                                                                                                                         |

Some values come from the repository itself:

- **The required checks** are the ones its default branch's workflows report on a pull request:
  every shared check that judges a change (secret scan, sign-off, commit lint, workflow lint, prose
  lint, license check, hygiene, branch flow and, on a public repository, dependency review), named
  as its callers report them, and its own `lint`, `test` and `build` jobs. The shared checks that
  only set labels are never required, even when they share a group with checks that are, as Merge
  Conflict does in Content Checks, since the script chooses them job by job. A workflow that filters its
  `pull_request` trigger by branch or path is left out, and the summary says so: it skips some pull
  requests, and its check would then wait on them forever. A repository with none gets rulesets
  without the status checks rule.
- **The reviews** follow its maintainers: with one, no approval is required, even where a higher
  count was set, since a lone maintainer cannot approve their own pull request; with two or more,
  at least one approval, code owner review and approval of the last push by someone other than its
  pusher.
- **The phase** follows its default branch. While `Archived` is the default, the Preview, Release
  and Experimental rulesets the owner disabled to archive it stay disabled, and none is created.
- **The code scanning rule** joins the Integration ruleset on a public repository once CodeQL
  default setup has found a language, or once the repository's own CodeQL workflow runs on pull
  requests.
- **Fork pull requests** need a CodeQL workflow. Default setup skips pull requests from forks, so a
  public repository whose owner opened pull requests to everyone is listed until it runs CodeQL from
  a workflow of its own (advanced setup), as [Security & Secrets][secrets] sets out.

---

## 🧱 What It Leaves Alone

The run changes only what the standards set, and reports what it finds beside it:

- **A repository's own additions stay.** A label, a ruleset, an extra rule in a ruleset, an extra
  required check, or a higher approval count where approvals are required is kept, and listed. A
  required check no workflow reports is listed too, since a pull request would wait on it.
- **Except what Branch Protection rules out.** A run removes linear history from any ruleset,
  since it refuses promotions' merge commits; code scanning from the Preview and Release rulesets,
  since a missing analysis would hold a promotion or a hotfix; and any rule but deletion from the
  Experimental ruleset, since the Integration ruleset holds `Experimental` to pull requests. It also resets each ruleset's bypass list and the branches it targets, which
  the standard fixes: the repository admin role bypasses the Integration and Release tags rulesets,
  and nothing bypasses the others.
- **New rulesets are listed with a reminder** that they require signed commits, so the owner checks
  that every bot opening pull requests in the repository makes Verified commits first.
- **Classic branch protection is reported, never deleted.** Convert it to a ruleset, then delete
  it, as [Branch Protection][protection] sets out.
- **On a public repository, an active Actions policy allowing `pull_request_target`** is reported,
  so someone confirms a workflow needs it. GitHub's default rule blocks the event everywhere else.
- **An allowed-actions pattern already set** stays. If the run cannot read the list, it changes
  nothing there and reports an error, rather than replace the list with only what it found.
- **A setting the run cannot read** is listed (⚠️), never passed over, so "Already in line" means
  every setting was read and matched.
- **What the run leaves to the owner** is listed at the end of each summary, to set by hand:
  Dependabot malware alerts, the account's own **Code security** settings and push protection,
  which have no API; each repository's **About** box; and the default branch, which moves only with
  the repository's phase, as [Branching Strategy & Workflow][branching] sets out.
- **Rulesets without GitHub Pro, secret scanning, CodeQL and dependency review are skipped** on a
  private repository, which cannot have them on a personal account.

---

## 🔒 Private Repositories In The Log

This repository is public, so its workflow logs are too. The run names a private repository only
by a number, such as `private repository 2`, in its log and its summary, and masks each private
repository's name before it prints anything, in case an error message repeats one. The numbers
follow the order the private repositories were created in, so they stay the same from run to run
until one is deleted or made public, which moves the numbers after it.

Never add a step that prints a repository's name, and never turn on debug logging for this
workflow.

---

## 🧪 Changing The Script

The tests in `tests/` drive the script against a fake GitHub API, with no network and no token.
Run them from the root before you push a change to the script:

```bash
python3 -m unittest discover --start-directory tests
```

The `test` check runs them on every pull request that changes `.github/scripts/`,
`.github/workflows/` or `tests/`, and passes without running them on any other, so the rulesets
can require it as this repository's own `test` job. Away from a runner, the tests that read
workflow files skip without yq; on a runner they always run. A change in what the script does
comes with a test that fails without it.

The `lint` check lints and format-checks the Python with ruff 0.16.9 on every pull request, after
it compares the reusable workflows' interfaces, and still runs when that comparison fails. Run the
same two commands before you push:

```bash
ruff check --select E,F,B --line-length 100 .github/scripts tests
ruff format --check --line-length 100 .github/scripts tests
```

## 🧯 When A Run Fails

The summary lists each repository with what it changed, what it noticed (⚠️) and what failed (❌).

| Symptom                                                        | Why                                                                     | What to do                                                                   |
| :------------------------------------------------------------- | :---------------------------------------------------------------------- | :--------------------------------------------------------------------------- |
| The job is skipped                                             | It ran from a branch other than the default                             | Run it from the default branch                                               |
| The run stops at once, naming the missing secret               | The environment holds no `REPOSITORY_SETTINGS_TOKEN`                    | Set it up as [Setting It Up](#-setting-it-up) describes                      |
| The run stops at its first read with `listing failed with 401` | The token expired or was revoked                                        | Create a token and set the secret again                                      |
| A setting fails with 403                                       | The token lacks a permission, or the plan lacks the feature             | Check the token's permissions against the table; a plan limit stays as it is |
| GitHub did not return a setting, so it was set                 | The token cannot write contents, so GitHub withholds the merge settings | Grant **Contents: Read and write**                                           |
| A ruleset requires a check no workflow reports                 | A job was renamed or removed                                            | Rename or remove the check in the ruleset, as Branch Protection sets out     |
| One repository reads `could not read it`                       | GitHub or the network failed on its first read                          | Run it again; the run carries on with every other repository                 |

---

## 🔗 See Also

- [Maintaining This Repository](Maintaining-This-Repository.md): the labels and settings this
  repository's workflows rely on.
- [Repository Settings][settings]: each setting, and why.
- [Branch Protection][protection]: each ruleset, and why.
- [Repository Labels][labels]: each shared label, and when it applies.
- [Security & Secrets][secrets]: how a secret is kept, and what to do when one leaks.

[settings]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md
[protection]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md
[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[secrets]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md
[branching]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md

---

<div align="center">

**One run, started by hand, and every repository matches its standards.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
