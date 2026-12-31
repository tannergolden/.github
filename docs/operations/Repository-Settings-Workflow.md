<!--
title: '⚙️ REPOSITORY SETTINGS WORKFLOW'
description: 'How the Settings workflow brings every repository the account owns in line with the settings standards: the token it reads, how to start it, what a run reads, reports and changes, and what to do when one fails. Read it before you run the workflow or change its script.'
type: guide
keywords: [repository settings, rulesets, required checks, labels, workflow_dispatch, fine-grained token, dry run]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# ⚙️ REPOSITORY SETTINGS WORKFLOW

<a name="top"></a>

**How one run brings the settings, labels and rulesets of every repository in line.**

_Read what would change, then apply it._

</div>

---

## 💡 What It Does

The **⚙️ Settings** workflow,
[`.github-settings.yml`](../../.github/workflows/.github-settings.yml), runs
[`repository-settings.py`](../../.github/scripts/repository-settings.py) against every repository
the account owns. These standards set every value it applies, and the reason for each. A change to
one takes effect only once the same value changes in that script and is merged here:

- [Repository Settings][repository-settings]: features, merging, Actions and security.
- [Branch Protection][branch-protection]: the rulesets, and the checks they require.
- [Repository Labels][repository-labels]: the labels every repository shares.

A person starts it by hand, as [Every Run Has A Cause][every-run] allows, and nothing calls it, so
no other repository holds a caller for it. A run reports what differs, and changes it only when its
mode says to apply. This page says how a run works, and the standards say what it sets.

---

## 🔐 The Token

`GITHUB_TOKEN` reaches only the repository its run belongs to, and can never change a repository's
settings. So the job reads a fine-grained personal access token instead,
`REPOSITORY_SETTINGS_TOKEN`, from the `repository-settings` environment, which only the default
branch may use.

| Token setting     | Value                                                                     |
| :---------------- | :------------------------------------------------------------------------ |
| Resource owner    | The account                                                               |
| Expiration        | A date, as [Security & Secrets][security] sets for every token            |
| Repository access | All repositories, so a repository created later needs no other token      |
| Administration    | Read and write: features, merging, Actions, security and rulesets         |
| Actions           | Read-only: a private repository's `release-signing` environment           |
| Contents          | Read and write: GitHub returns a repository's merge settings only with it |
| Environments      | Read and write: the copies of the release key                             |
| Issues            | Read and write: the labels                                                |
| Metadata          | Read-only, which GitHub adds to every token                               |

To set the token up, or to replace one that has expired:

1. Create the token under **Settings > Developer settings > Personal access tokens > Fine-grained
   tokens**, with the values above.
2. In this repository, open **Settings > Environments**, and create `repository-settings` if it is
   missing. Set its **Deployment branches and tags** to **Selected branches and tags**, with one
   rule of ref type **Branch** that names the default branch. A tag can share the branch's name,
   and a rule of ref type Branch never matches a tag. Before anyone else gets write access to this
   repository, also turn on **Required reviewers** and name yourself. Leave **Prevent self-review**
   off, so you can approve your own runs.
3. Save the token in that environment as the secret `REPOSITORY_SETTINGS_TOKEN`.

An environment secret reaches only the jobs that name its environment, and only on the branches the
environment allows, so no pull request's run can read it. Anyone with write access to this
repository can still start the workflow, and so change every repository the token reaches. With a
required reviewer, each run waits for your approval before it gets the token.

### The Release Key

A tag a workflow makes shows as Verified on GitHub only when the workflow signs it. So one SSH key,
which does nothing else, signs the releases of each repository. It is saved once, in this
repository, and an apply copies it to each repository's `release-signing` environment.

1. Make the key on your own computer. It has no passphrase, since a workflow cannot type one:

   ```bash
   ssh-keygen -t ed25519 -N "" -C "release key" -f release-key
   ```

2. Add the content of `release-key.pub` to your account under **Settings > SSH and GPG keys > New
   SSH key**, with the key type **Signing Key**. A signing key cannot log in or push.
3. Save the content of `release-key`, its first and last lines included, as the secret
   `RELEASE_SIGNING_KEY` in this repository's `repository-settings` environment.
4. Delete both files. GitHub never shows a secret again, so replacing the key starts from step 1.

To replace the key, make another, save it over the earlier one, and apply the settings: the run
copies it wherever the copy is older. Leave the earlier key on your account, since GitHub says a
commit stays Verified once its key is gone, and does not say so of a tag. If someone else may have
that key, remove it all the same: they could sign as you.

---

---

## 🚀 Running It

Only the owner starts a run. An AI agent asks them to.

1. In this repository, open **Actions > ⚙️ Settings > Run workflow**.
2. Leave **Use workflow from** on the default branch: from any other branch, or from a tag, the job
   is skipped.
3. Pick a **Mode**. To cover only some repositories, name them under **Repositories**.
4. Read the run's summary. Under a ruleset, a `Would set in ruleset …` line says which checks
   applying would start to require there. For an existing ruleset it also gives each part that would
   change, such as its branches or its number of approvals. No such line follows a created
   Experimental or Release tags ruleset, which requires no check, or an update that only takes rules
   out. A `Would remove` line names the required checks that applying the settings would take out of
   a ruleset. No job reports them in a run that counts for a pull request, as
   [Required Checks](#required-checks) sets out. When the summary says what you expect, run it again
   with **Apply the settings**.
5. Do what the summary's **Set by hand** list leaves to you.

| Mode                        | Reads             | Changes                                                              |
| :-------------------------- | :---------------- | :------------------------------------------------------------------- |
| Report what differs         | Every area below  | Nothing: the summary says what applying would change                 |
| Apply the settings          | Every area below  | Whatever differs, and the summary says what it did                   |
| List the rulesets to remove | Only the rulesets | Nothing: the summary lists the rulesets a removal would delete       |
| Remove the rulesets         | Only the rulesets | Deletes its rulesets but Release tags, found by name and by branches |

**Repositories** takes names separated by commas, such as `standards, .github`. Name a private
repository by the label a run gave it, such as `private repository 2`, so its name stays off the
public run page. An entry the run cannot find stops it before it reads or changes anything. The
error gives the entry's place in the list, not its text, which could hold a private repository's
name. A private repository named by its own name stops the run too, and that error gives only its
label. The run reads the input from its event, which the runner does not print, so the log never
shows the name.

The labels follow the order the private repositories were created in, the oldest first, with
archived ones and forks counted. So a number moves when an older one is deleted or changes
visibility: take the label from a report made just before.

- **Run it when you create a repository**, before its first issue or pull request. A form or a
  workflow adds only a label the repository already has. Run it again whenever one of the standards
  above changes, and the script with it. In a public repository that uses CodeQL default setup, run
  it once more after CodeQL's first analysis has finished: until default setup has found a language,
  the Integration ruleset leaves out code scanning, and the summary says so.
- **An apply puts back every value the standards set**, a stricter one included. That covers two
  approvals while one person can push, branches that must be up to date before they merge, and a
  stricter CodeQL threshold. It also covers Actions limited to the repository's own actions. To keep
  such a value, change the standard and the script with it.
- **Run it again once a repository gains a required job**, such as its first `lint`, `test` or
  `build`. No ruleset requires the job until an apply finds it on the default branch, so until then
  a failing test blocks no merge. That apply requires it in every ruleset at once, so apply right
  away only where nothing has been promoted into `Preview` yet. Otherwise wait until the job is on
  `Release`. Before that, a hotfix, or a candidate already on `Preview`, would wait on a check it
  cannot report. To require the job sooner, add its check to the Integration ruleset by hand. Either
  way, carry the job into `Experimental` on a topic branch cut from it as soon as the check is
  required. The Integration ruleset guards that branch too.
- **Run it again when someone gains or loses write access**, since how many people can push decides
  whether the rulesets ask for approvals. Before a second maintainer joins, turn on the required
  reviewer that [The Token](#-the-token) sets out. Once they can push, name them in
  [`CODEOWNERS`][code-owners] and bring that to `Experimental`, `Preview` and `Release`, then apply.
  GitHub reads the file from the branch a pull request merges into, and nobody can approve their own
  pull request. From then on, the other maintainer opens each promotion that changes a path
  `CODEOWNERS` keeps for the owner.
- **Rename a ruleset of the repository's own that has one of the run's names** before the first run:
  `Integration`, `Preview`, `Release`, `Experimental` or `Release tags`. Where it names one of the
  branches or tags the run's own does, the run takes it as its own. The default branch counts by
  its own name too. Where it names only others, the run leaves it, says so, and makes none by that
  name until it is renamed. It does the same where the ruleset holds the branches by `~ALL` or a
  pattern such as `refs/heads/Re*`.
- **One run at a time.** A run started while another is going waits for it, and a later start
  replaces any run still waiting.
- **A removal lasts until the next apply.** The next run that applies the settings to that
  repository creates its rulesets again. The removal leaves Release tags, which guards only version
  tags, so that run can still tell the repository was set up, and leaves who may open issues and
  pull requests as the owner set it. A removal deletes no ruleset of the repository's own. It notes
  one that has one of the run's names but none of the branches the run's own of that name guards.
- **After a removal, apply the settings again before a promotion merges.** With no ruleset to stop
  it, GitHub's automatic deletion takes `Preview` or `Experimental` once a promotion from it merges.
  Or turn that deletion off first, or restore the branch from the promotion's pull request.

---

## 🔧 What A Run Covers

A run covers every repository the account owns, in name order. It skips each archived repository
and each fork, as [Repository Settings][repository-settings] sets out, and says why in the summary.

Within each repository, it works through the areas below in order. An area that fails is reported
and the rest still run, and a repository that fails never stops the others.

| Area                 | What the run reads                                                                | Values from                                |
| :------------------- | :-------------------------------------------------------------------------------- | :----------------------------------------- |
| Features and merging | The repository, whether its wiki has pages, and whether it has projects           | [Repository Settings][repository-settings] |
| Actions              | Its Actions permissions, and the actions its default branch's workflows use       | [Repository Settings][repository-settings] |
| Security             | Each security feature, and whether a workflow of its own runs CodeQL              | [Repository Settings][repository-settings] |
| Labels               | Its labels, matched by name whatever their capitals                               | [Repository Labels][repository-labels]     |
| Rulesets             | Its rulesets, its default branch's workflows, its maintainers, and CodeQL's setup | [Branch Protection][branch-protection]     |
| Release key          | Its `release-signing` environment, and the date of the key there                  | [The Release Key](#the-release-key)        |
| Major approval       | The branches and the reviewers of its `major-release` environment                 | [Major Approval](#major-approval)          |

### Read From The Repository

Where a setting depends on the repository, the run reads it from the repository:

- **Wiki and projects** stay on where the repository uses them: a wiki with pages, or any project.
  Where the run cannot tell, it leaves the setting and says so. The token cannot see the projects
  the account owns, so the run turns projects on where it sees one linked, but never off. `git`
  answers the same for a private wiki with no pages as for one the token cannot read, so the run
  turns a private wiki off only once it has read another private wiki earlier in the run.
- **Who may open issues and pull requests.** The first run on a repository limits both to
  collaborators. Its Release tags ruleset shows that a run has set the repository up. From then on,
  the run takes an opening to everyone as the owner's, made by hand, and leaves it with a note.
- **Outside actions** that the default branch's workflows already use are allowed, each by its full
  path and `@*`, such as `gradle/actions/setup-gradle@*`. So are those that the repository's own
  composite actions call, at any depth. The run cannot see an action that an outside action or
  reusable workflow calls, or one a pull request brings in. GitHub refuses each until it is on the
  list, so add it by hand under **Settings > Actions > General**, by the same pattern. A run keeps
  it.
- **Pinned actions.** The run requires every action to be pinned to a full commit SHA, one that
  another action calls included. A workflow that uses an action by tag stops until it is pinned, or
  until a workflow lockfile locks the action to a commit. GitHub's page _Workflow dependency
  lockfiles_ explains that file.
- **Images.** GitHub refuses a `docker://` step under these settings, whatever the list holds. The
  run names each file with one, a workflow or a composite action of the repository's own. Run the
  image with `docker run` in a `run:` step instead.
- **CodeQL default setup** is off where a workflow on the default branch runs CodeQL's own analysis:
  the two never run side by side, and the workflow is the choice someone made. GitHub disables such
  a workflow when default setup is turned on. Where every one is disabled, the run leaves default
  setup as it is and says so. Where GitHub does not say whether one is, the run turns default setup
  off and its line says so. Then check on the **Actions** tab that the workflow is on.

Only a 404 for the default branch's `.github/workflows` folder means the branch has no workflows.
Where GitHub answers the folder, or a file in it, with any other error, or `yq` cannot parse a
file, the run reports an error and leaves the allowed actions, CodeQL default setup and the
rulesets as they are: the files it did read could leave out an action, a check or a CodeQL workflow
the rest hold. The same goes for the file of a composite action of the repository's own. A missing
folder is skipped, since a run can make it.

Every other feature takes one value. Issues, pull requests and discussions are on.

### Labels

The `LABELS` list in the script holds the shared labels, each with a name, a color and a
description. The run creates each one a repository lacks, and updates one that differs. It never
deletes a label, so any label of the repository's own stays.

The darker a `priority:`, `risk:`, `semver:` or `size:` label is, the more it weighs. Everywhere
else, a color only tells labels apart.

### Rulesets

The run makes five rulesets, as [Branch Protection][branch-protection] sets them: `Integration`,
`Preview`, `Release` and `Experimental` for the branches, and `Release tags` for the version tags.
How many people can push decides whether a pull request needs an approval, and the default branch's
workflows decide which [checks it requires](#required-checks). In a public repository, `Integration`
also requires code scanning once CodeQL checks each pull request: through a workflow that runs on
them, or through default setup once it has found a language. The run keeps a rule the repository
added, unless Branch Protection rules it out, and a line names each one it keeps or removes.

While `Archived` is the default branch, the rulesets that Branch Protection's archive steps disable
stay disabled. [Setting & Changing The Rulesets][setting-rulesets] says what the run keeps, corrects
and removes in each ruleset.

Where GitHub answers the list of rulesets, one of them, the list of collaborators or CodeQL default
setup with an error, the run reports it and leaves the rulesets as they are. These failures are
notes instead:

- A private repository's 403 for its rulesets, since GitHub Free gives it none. GitHub then deletes
  `Preview` or `Experimental` when a promotion from it merges: restore the branch from its pull
  request.
- A 403 or 404 for the collaborators, which leaves the count unknown: a ruleset the run creates gets
  one maintainer's reviews, and an existing one keeps its own.
- A failed check for classic branch protection, since the run only reports what that check finds.

### Release Key

Each repository keeps its copy of [the release key](#the-release-key) as the secret
`RELEASE_SIGNING_KEY` in an environment named `release-signing`. It is apart from any the project deploys to, since GitHub
reads `release` and `Release` as one name. The run makes that environment where there
is none, and lets only runs on `Preview` and `Release` use it, the branches releases are tagged on.
It takes any other branch or tag off the list, and keeps the environment's reviewers and wait timer.
The key goes in last, so where the run cannot limit the environment first, it copies nothing and
says so.

GitHub never gives a secret back, so the run cannot compare the copy with the key. It goes by their
dates, and copies the key where there is none or an older one.

`intelligence` gets no key, since its owner signs each of its releases by hand: its installer trusts
that signature alone. The run copies no key at all while this repository holds none, or holds one
that has a passphrase or is missing from the account's signing keys.

### Major Approval

A release of a major version waits until its owner approves it, in an environment named
`major-release`. The run makes that environment where there is none, with the account's owner as its
reviewer, and lets only runs on `Preview` and `Release` use it. Reviewers a person set are kept.

A private repository gets none, since GitHub gives a personal account no reviewers there, and
`intelligence` gets none, since its owner signs each release by hand.

### Required Checks

The rulesets require each check the default branch's workflows report on a pull request:

- **The jobs of the universal workflows that judge a change**, each named
  `<calling job> / <job name>`, such as `baseline-checks / Secret scan`: every job of Baseline
  Checks and Pull Request Checks, Prose lint and License check from Content Checks, and Dependency
  review in a public repository, since a personal account's private repository cannot run it. The
  run reads each job's name from `.github` at the commit or tag the call pins. Where the calling job
  has an expression in its name, or a matrix, it cannot name the checks. So it requires none of
  them, and says which shared jobs' checks those are. GitHub writes a matrix's values in a form its
  docs do not give. Where it cannot read that file, or reads it as holding no jobs, it reports an
  error and leaves the rulesets as they are. A shared job with a matrix is required under each name
  it reports, worked out as for a repository's own job below. One that calls a workflow in turn
  reports `<calling job> / <job> / <its job>` for each of that workflow's jobs, which the run does
  not read. So it requires none of its checks and says so. It does the same for a shared job with an
  expression in its name, or with a matrix it cannot work out.
- **The repository's own `lint`, `test` and `build` jobs.** A job reports under its `name:`, or its
  ID where it has none. Where a job whose ID is `lint`, `test` or `build` reports under another
  name, such as `Lint`, the run requires none of its checks and says so. A job with a matrix reports
  a check for each combination of its matrix, which the run works out from its lists and its
  `exclude` and `include` entries, as GitHub does. Where the job's name holds a matrix value, such
  as `${{ matrix.check }}`, each check takes the name with the value filled in, and the run requires
  each that comes out as `lint`, `test` or `build`. Any other name gets the combination's values
  after it in brackets, such as `test (3.12, ubuntu-24.04)`. Where the run cannot name a job's
  checks, it requires none of them and says so. That holds for a job that calls a workflow the run
  does not read, a matrix from an expression, and any value but a string, number or boolean. It
  holds for `include` entries too where the job's name holds no matrix value, since GitHub does not
  say which of their values it writes. A matrix job that its own `if:` skips reports one check under
  its plain name, never the names a ruleset requires. So put the condition on its steps.

The run requires no check of a workflow whose `pull_request` trigger filters by branch or path, or
whose `types` leave out `opened` or `synchronize`. Some pull requests never start it, so its check
could wait for good. The run says so where the workflow holds a `lint`, `test` or `build` job, or a
call to one of the shared workflows above.

Where none of the repository's own jobs is a `lint`, `test` or `build`, the run requires only the
shared checks. It names the other checks its jobs report on pull requests, until a ruleset requires
one of them.

An apply for any reason requires every such job on the default branch in every ruleset. So wait
until a job added since the last apply is on `Release`, as [Running It](#-running-it) says.

A check a ruleset requires beyond these, such as one the repository added, stays while a job reports
it where GitHub counts it: a job of a workflow on the default branch that runs on `push`,
`pull_request`, `pull_request_review`, `pull_request_target`, `deployment` or `deployment_status`. A
run on a push to a pull request's branch, say, reports on the pull request's head commit too. GitHub
counts a job's check for a pull request from a run on no other event, such as `schedule` or
`workflow_dispatch`, as its page _Troubleshooting required status checks_ says, so the run leaves
out a workflow on those alone. A workflow that only other workflows call reports under their calling
jobs' names. Where the run cannot know part of a check's name, it lets that part be anything: an
expression in a job's name, the values in brackets after the name of a matrix job whose checks it
cannot name or of a calling job with a matrix, and the job after `<calling job> /` for a workflow it
does not read.

A filtered workflow's jobs count as well, though some pull requests never get their checks. A push
limited to the long-lived branches, say, reports on a promotion's head commit, never on a topic
branch's. So the run names each check a ruleset still requires that only filtered workflows report.
It leaves out one whose workflow lists, under its `pull_request` trigger's `branches:`, every branch
the ruleset holds.

Where no job reports a required check, a pull request waits on it. An apply removes the check when
GitHub Actions is its source and its name is one the run gives:

- **`lint`, `test` or `build`**, alone or with values in brackets after it, such as `test (3.12)`
  once the matrix drops 3.12.
- **`<calling job> / <job>`, where that calling job, in a workflow that runs on pull requests, calls
  a shared workflow the run reads**, such as `baseline-checks / Gitleaks` once the call pins a
  release that renames that job.
- **`<calling job> / <job>`, where the job is one a ruleset requires from a shared workflow the run
  reads**, such as `checks / Prose lint` once the calling job is renamed `content-checks`.
- **Any name that holds an expression as a workflow writes it**, such as
  `Checks on ${{ github.base_ref }} / Secret scan`. GitHub fills the expression in, so no job that
  runs reports that name.

It removes only the last kind while it cannot know part of a check's name, as above. An exception is
the job after `<calling job> /` for a workflow it does not read, which holds nothing back. Where an
unknown part keeps it from removing a check, it names the first job whose checks it cannot name. Any
other check no job reports stays, and the run says a pull request waits on it. Of a check a ruleset
takes from another app it says nothing, since it cannot see whether that app reports it.

After a rename, swap the name as [Branch Protection][branch-protection] sets out: in each ruleset,
right before the pull request that brings the rename into its branch merges. Swapped sooner, it
holds every other pull request into that branch, a hotfix into `Release` included. Remove a check
only where its job is gone and no other app reports it.

GitHub applies every active ruleset of a branch at once, and the stricter rule wins. So the run
names each other active ruleset that holds a branch its own hold, with any check it requires that no
job reports. It never changes one: delete it where the run's own replace it.

The run also names each branch that keeps classic branch protection. Once an apply has made the
rulesets, delete that protection on each branch they hold. First add to the run's ruleset any demand
worth keeping, such as a required check of the repository's own. Convert it to a ruleset only on
another branch.

A step can also create a check run through the API, such as a test reporter's. GitHub's page
_Troubleshooting required status checks_ warns that one a step creates with `GITHUB_TOKEN` can stay
`Expected`, since a required check counts only each workflow's latest check suite: to require such a
result, report it as a commit status, create the check run with a GitHub App's token, or give it a
job of its own. The run counts only jobs, and GitHub Actions is the source of a check run made with
`GITHUB_TOKEN`, so where one takes a name the run gives, such as `test`, and no job reports that
name, an apply removes it.

---

## ✅ Reading A Run

Under its **Repository settings** heading, the summary says `Dry run: nothing was changed.` or
`Applied.`, then gives each repository a section of its own, with lines of these kinds:

| Line                            | Means                                                                  |
| :------------------------------ | :--------------------------------------------------------------------- |
| `Would …`                       | What applying would change                                             |
| `Did …`                         | What the run changed                                                   |
| `⚠️ …`                          | Something to read; the run still passes. The log shows it as a warning |
| `❌ …`                          | What failed; the run fails once every repository is done               |
| `Already in line.`              | Nothing differs                                                        |
| `Holds none of these rulesets.` | In list and remove modes, nothing to list or remove                    |
| `Skipped: …`                    | An archived repository or a fork, with the reason                      |

In report and apply modes, the summary ends with **Set by hand**: what the run leaves to the owner,
since GitHub offers no API for most of it, and the default branch moves only with the repository's
phase.

This repository's run logs are public, so the summary and the log name a private repository only as
`private repository` and a number, such as `private repository 2`:

- **Its lines count what they would name.** Where a public repository's line names a workflow file,
  branches, checks or the outside actions it allows, a private repository's says `a workflow`,
  `2 branches`, `1 check` or `2 outside actions`.
- **Its number stands in for its name** wherever GitHub's words in a note or an error hold it, alone
  or as `owner/name`. The address of a call that got no answer reads `an address on GitHub`, since
  it can hold a file's or a branch's name too.
- **The log masks its full name**, `owner/name`, but not its name alone. The runner hides a masked
  value wherever it appears, even inside other words, so a short name masked alone would leave gaps
  all through the log that show what it is.

---

## 🧯 Troubleshooting

| What you see                                                                         | Why                                                                    | What to do                                                                                   |
| :----------------------------------------------------------------------------------- | :--------------------------------------------------------------------- | :------------------------------------------------------------------------------------------- |
| The job shows as skipped                                                             | The run started from a tag, or a branch other than the default branch  | Start it again from the default branch                                                       |
| `The repository-settings environment holds no REPOSITORY_SETTINGS_TOKEN`             | The secret is missing from the environment                             | Save the token, as [The Token](#-the-token) sets out                                         |
| `❌ Could not list the account's repositories: …`                                    | GitHub refused the list, or the connection dropped                     | For `listing failed with 401`, replace the token. For any other reason, run it again         |
| A repository is missing from the summary                                             | The token does not reach it                                            | Give the token access to all repositories                                                    |
| `❌ could not read it (…)`                                                           | GitHub answered that repository's read with an error, or not at all    | A 403 or 404 points at the token; for any other reason, run it again                         |
| `❌ <change>: <code> <message>`, or `❌ <change>: GraphQL failed with <code>: …`     | GitHub refused that change                                             | For a 403 or 404, give the access [The Token](#-the-token) lists. A 200 or 422 says why      |
| `⚠️ could not read …, so it stays as it is`                                          | GitHub refused one read                                                | The note gives GitHub's answer, and the setting stays as it was                              |
| `⚠️ projects stay on, since the token cannot see …`                                  | A fine-grained token cannot see the projects a personal account owns   | Turn projects off by hand if no project is linked to the repository                          |
| `⚠️ the wiki stays on, since git answers 'not found' both for …`                     | A private wiki with no pages looks like one the token cannot read      | Turn the wiki off by hand if it has no pages                                                 |
| `❌ could not read the Actions permissions: …`, or `the labels: …`                   | GitHub answered that read with an error                                | A 403 or 404 points at the token; for any other code, run it again                           |
| `❌ could not read the allowed actions, so they stay as they are: …`                 | GitHub answered that read with an error                                | A 403 or 404 points at the token; for any other code, run it again                           |
| `❌ could not read …, so the allowed actions, CodeQL default setup and …`            | GitHub refused a workflow or action file, or `yq` cannot parse one     | Run it again. A line with no reason, or `yq exited with …`, needs a file fixed               |
| `❌ now allows selected actions only, but the list of them was not set, …`           | GitHub took the policy, not the list, so it blocks each outside action | Run **Apply the settings** again: until then, workflows that use one fail                    |
| `⚠️ GitHub refuses a docker:// step under these settings, …`                         | No list allows an image, so a workflow that runs such a step fails     | Run the image with `docker run` in a `run:` step                                             |
| A run fails, as GitHub says an action 'is not allowed in' the repository             | A pull request brings the action in, or another action calls it        | Add its full path and `@*` under **Settings > Actions > General**. A run keeps it            |
| `⚠️ … runs CodeQL but is disabled, so CodeQL default setup stays …`                  | Someone disabled the workflow, or GitHub did as default setup went on  | Enable it on the **Actions** tab, or delete its file to use default setup                    |
| `❌ could not read … from <repository> at …`                                         | GitHub could not give that shared workflow at the ref a call pins      | Run it again, or pin the call to the tag of a `.github` release that holds the workflow      |
| `❌ could not read rulesets, so they stay as they are`                               | GitHub answered the list of rulesets, or one of them, with an error    | Run it again. If it repeats, check the token's access                                        |
| `❌ could not read ruleset '…', so it stays: …`                                      | A removal could not tell whether the ruleset is the run's own          | Run it again                                                                                 |
| `❌ The release key was copied nowhere: …`                                           | The key saved here cannot sign, or GitHub did not answer               | Follow [The Release Key](#the-release-key) again, or run it again where GitHub gave an error |
| `❌ could not read the release-signing environment, so no key was copied: …`         | GitHub answered that read with an error                                | A 403 or 404 points at the token's Actions access; for any other code, run it again          |
| `❌ could not read whether the release-signing environment holds the release key, …` | GitHub answered that read with an error                                | A 403 points at the token's Environments access; for any other code, run it again            |
| `❌ could not read the major-release environment, so it stays as it is: …`           | GitHub answered that read with an error                                | A 403 or 404 points at the token's Actions access; for any other code, run it again          |
| `❌ could not count maintainers, so the rulesets stay as they are`                   | GitHub answered the collaborators list with an error, not 403 or 404   | Run it again                                                                                 |
| `⚠️ could not count maintainers (…), so a ruleset the run creates gets …`            | GitHub refused the collaborators list with 403 or 404                  | Check the token's access. Existing rulesets keep their reviews meanwhile                     |
| `⚠️ … filters its pull_request trigger by …, so the run requires none …`             | The workflow skips some pull requests, so its check could wait forever | Run it on every pull request, if its checks should be required                               |
| `⚠️ …, so the run cannot name its checks and requires none of them…: …`              | The run cannot tell how GitHub names them, as Required Checks sets out | List them by hand, as pull requests name them, and change the list with the job              |
| `⚠️ …, so the run requires none of its checks: …`                                    | A lint, test or build job reports under a name no ruleset requires     | Do what the note says: rename the job, or list its checks in the rulesets                    |
| `⚠️ ruleset '…' requires …, which no workflow on the default branch reports, …`      | Its job is renamed or gone, or another app reports it                  | After a rename, swap it as Required Checks says. Remove it only if its job is gone           |
| `⚠️ … reports a check under a name the run cannot work out, …`                       | The run cannot know part of that job's check names, so it removes none | Remove each check the `requires …` line names, only if no other app reports it               |
| `❌ could not read CodeQL default setup, so the rulesets stay as they are`           | GitHub answered a public repository's default setup with an error      | Run it again. If it repeats, check the token's access                                        |
| `⚠️ CodeQL default setup has found no language yet, …`                               | The rule needs results, and CodeQL's first analysis has not finished   | Start another run once that analysis has finished, to add code scanning                      |
| `⚠️ ruleset 'Integration' held code_scanning for CodeQL, …`                          | CodeQL analyses none of its pull requests, so the rule would hold each | Nothing: a run adds it again once CodeQL analyses each pull request                          |
| `⚠️ the rulesets require …, which some pull requests never get, …`                   | Each workflow that reports it now filters its trigger                  | Run it on every pull request, or take the check out of each ruleset                          |
| `⚠️ the rulesets require no check of the repository's own, such as …`                | None of its own jobs that run on pull requests is lint, test or build  | Name one that runs on every pull request so, or add its check to the rulesets by hand        |
| `⚠️ could not check … for classic branch protection (…)`                             | GitHub refused the protected branch list, or a branch's protection     | Run it again to check: nothing was changed from that read                                    |
| `⚠️ classic branch protection still holds …`                                         | A branch keeps its classic protection beside the rulesets              | Delete it where the rulesets hold the branch, as [set out above](#required-checks)           |
| `⚠️ ruleset '…' names none of the branches or tags the run's own …`                  | It has one of the run's names, but guards other branches or tags       | Rename it, as [Running It](#-running-it) says, then run again                                |
| `⚠️ … applies beside the run's own on each branch both hold, …`                      | Another active ruleset holds a branch the run's own hold               | Delete it where the run's own replace it, or keep both                                       |
| `The repositories input names …, which no repository of the account matches`         | The entry at that place in **Repositories** matches no repository      | Check the name, and name a private repository by its `private repository` label              |
| `The repositories input names private repository … by name, …`                       | **Repositories** names a private repository by its own name            | Write the label the error gives, such as `private repository 2`, in its place                |
| `⚠️ GitHub did not return '…', so the run sets it without comparing; …`              | The token may lack Contents: write                                     | Give the token Contents: read and write                                                      |

[repository-settings]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md
[branch-protection]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md
[setting-rulesets]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md#-setting--changing-the-rulesets
[code-owners]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#code-owners
[repository-labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[security]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md
[every-run]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#every-run-has-a-cause

---

<div align="center">

**Every repository, one reviewed run from its standards.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
