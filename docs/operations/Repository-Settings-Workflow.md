<!--
title: '⚙️ REPOSITORY SETTINGS WORKFLOW'
description: 'How the Settings workflow brings every repository the account owns in line with the settings standards: the token it reads, how to start it, what a run reads, reports and changes, and what to do when one fails. Read it before you run the workflow or change its script.'
type: guide
keywords: [repository settings, rulesets, merge settings, labels, workflow_dispatch, fine-grained token, dry run]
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
- [Branch Protection][branch-protection]: the rulesets.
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
| Contents          | Read and write: GitHub returns a repository's merge settings only with it |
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

---

## 🚀 Running It

Only the owner starts a run. An AI agent asks them to.

1. In this repository, open **Actions > ⚙️ Settings > Run workflow**.
2. Leave **Use workflow from** on the default branch: from any other branch, or from a tag, the job
   is skipped.
3. Pick a **Mode**. To cover only some repositories, name them under **Repositories**.
4. Read the run's summary. For a ruleset that exists, a `Would set in ruleset …` line gives each
   part that would change, such as its branches or its number of approvals. No such line follows a
   created ruleset, or an update that only takes rules out. When the summary says what you expect,
   run it again with **Apply the settings**.
5. Do what the summary's **Set by hand** list leaves to you.

| Mode                | Changes                                              |
| :------------------ | :--------------------------------------------------- |
| Report what differs | Nothing: the summary says what applying would change |
| Apply the settings  | Whatever differs, and the summary says what it did   |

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
  above changes, and the script with it.
- **An apply puts back every value the standards set**, a stricter one included, such as two
  approvals while one person can push, or Actions limited to the repository's own actions. To keep
  such a value, change the standard and the script with it.
- **Run it again when someone gains or loses write access**, since how many people can push decides
  whether the rulesets ask for approvals. Before a second maintainer joins, turn on the required
  reviewer that [The Token](#-the-token) sets out. Once they can push, name them in
  [`CODEOWNERS`][code-owners] and bring that to `Experimental`, `Preview` and `Release`, then apply.
  GitHub reads the file from the branch a pull request merges into, and nobody can approve their own
  pull request. From then on, the other maintainer opens each promotion that changes a path
  `CODEOWNERS` keeps for the owner.
- **Rename a ruleset of the repository's own that has one of the run's names** before the first run:
  `Integration`, `Preview`, `Release`, `Experimental` or `Release tags`. The run takes a ruleset
  with one of those names as its own, and brings it in line.
- **One run at a time.** A run started while another is going waits for it, and a later start
  replaces any run still waiting.

---

## 🔧 What A Run Covers

A run covers every repository the account owns, in name order. It skips each archived repository
and each fork, as [Repository Settings][repository-settings] sets out, and says why in the summary.

Within each repository, it works through the areas below in order. An area that fails is reported
and the rest still run, and a repository that fails never stops the others.

| Area                 | What the run reads                                                          | Values from                                |
| :------------------- | :-------------------------------------------------------------------------- | :----------------------------------------- |
| Features and merging | The repository, whether its wiki has pages, and whether it has projects     | [Repository Settings][repository-settings] |
| Actions              | Its Actions permissions, and the actions its default branch's workflows use | [Repository Settings][repository-settings] |
| Security             | Each security feature, and whether a workflow of its own runs CodeQL        | [Repository Settings][repository-settings] |
| Labels               | Its labels, matched by name whatever their capitals                         | [Repository Labels][repository-labels]     |
| Rulesets             | Its rulesets, and how many people can push to it                            | [Branch Protection][branch-protection]     |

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
file, the run reports an error and leaves the allowed actions and CodeQL default setup as they are:
the files it did read could leave out an action or a CodeQL workflow the rest hold. The same goes
for the file of a composite action of the repository's own. A missing folder is skipped, since a
run can make it.

Every other feature takes one value. Issues, pull requests and discussions are on.

### Labels

The `LABELS` list in the script holds the shared labels, each with a name, a color and a
description. The run creates each one a repository lacks, and updates one that differs. It never
deletes a label, so any label of the repository's own stays.

### Rulesets

The run makes five rulesets, as [Branch Protection][branch-protection] sets them: `Integration`,
`Preview`, `Release` and `Experimental` for the branches, and `Release tags` for the version tags.
How many people can push decides whether a pull request needs an approval. The run keeps a rule the
repository added, unless Branch Protection rules it out, and a line names each one it keeps or
removes.

While `Archived` is the default branch, the rulesets that Branch Protection's archive steps disable
stay disabled.

Where GitHub answers the list of rulesets, one of them, or the list of collaborators with an error,
the run reports it and leaves the rulesets as they are. These failures are notes instead:

- A private repository's 403 for its rulesets, since GitHub Free gives it none. GitHub then deletes
  `Preview` or `Experimental` when a promotion from it merges: restore the branch from its pull
  request.
- A 403 or 404 for the collaborators, which leaves the count unknown: a ruleset the run creates gets
  one maintainer's reviews, and an existing one keeps its own.

---

## ✅ Reading A Run

Under its **Repository settings** heading, the summary says `Dry run: nothing was changed.` or
`Applied.`, then gives each repository a section of its own, with lines of these kinds:

| Line               | Means                                                                  |
| :----------------- | :--------------------------------------------------------------------- |
| `Would …`          | What applying would change                                             |
| `Did …`            | What the run changed                                                   |
| `⚠️ …`             | Something to read; the run still passes. The log shows it as a warning |
| `❌ …`             | What failed; the run fails once every repository is done               |
| `Already in line.` | Nothing differs                                                        |
| `Skipped: …`       | An archived repository or a fork, with the reason                      |

The summary ends with **Set by hand**: what the run leaves to the owner, since GitHub offers no API
for most of it, and the default branch moves only with the repository's phase.

This repository's run logs are public, so the summary and the log name a private repository only as
`private repository` and a number, such as `private repository 2`:

- **Its lines count what they would name.** Where a public repository's line names a workflow file,
  branches or the outside actions it allows, a private repository's says `a workflow`, `2 branches`
  or `2 outside actions`.
- **Its number stands in for its name** wherever GitHub's words in a note or an error hold it, alone
  or as `owner/name`. The address of a call that got no answer reads `an address on GitHub`, since
  it can hold a file's or a branch's name too.
- **The log masks its full name**, `owner/name`, but not its name alone. The runner hides a masked
  value wherever it appears, even inside other words, so a short name masked alone would leave gaps
  all through the log that show what it is.

---

## 🧯 Troubleshooting

| What you see                                                                     | Why                                                                    | What to do                                                                              |
| :------------------------------------------------------------------------------- | :--------------------------------------------------------------------- | :-------------------------------------------------------------------------------------- |
| The job shows as skipped                                                         | The run started from a tag, or a branch other than the default branch  | Start it again from the default branch                                                  |
| `The repository-settings environment holds no REPOSITORY_SETTINGS_TOKEN`         | The secret is missing from the environment                             | Save the token, as [The Token](#-the-token) sets out                                    |
| `❌ Could not list the account's repositories: …`                                | GitHub refused the list, or the connection dropped                     | For `listing failed with 401`, replace the token. For any other reason, run it again    |
| A repository is missing from the summary                                         | The token does not reach it                                            | Give the token access to all repositories                                               |
| `❌ could not read it (…)`                                                       | GitHub answered that repository's read with an error, or not at all    | A 403 or 404 points at the token; for any other reason, run it again                    |
| `❌ <change>: <code> <message>`, or `❌ <change>: GraphQL failed with <code>: …` | GitHub refused that change                                             | For a 403 or 404, give the access [The Token](#-the-token) lists. A 200 or 422 says why |
| `⚠️ could not read …, so it stays as it is`                                      | GitHub refused one read                                                | The note gives GitHub's answer, and the setting stays as it was                         |
| `⚠️ projects stay on, since the token cannot see …`                              | A fine-grained token cannot see the projects a personal account owns   | Turn projects off by hand if no project is linked to the repository                     |
| `⚠️ the wiki stays on, since git answers 'not found' both for …`                 | A private wiki with no pages looks like one the token cannot read      | Turn the wiki off by hand if it has no pages                                            |
| `❌ could not read the Actions permissions: …`, or `the labels: …`               | GitHub answered that read with an error                                | A 403 or 404 points at the token; for any other code, run it again                      |
| `❌ could not read the allowed actions, so they stay as they are: …`             | GitHub answered that read with an error                                | A 403 or 404 points at the token; for any other code, run it again                      |
| `❌ could not read …, so the allowed actions and CodeQL default setup …`         | GitHub refused a workflow or action file, or `yq` cannot parse one     | Run it again. A line with no reason, or `yq exited with …`, needs a file fixed          |
| `❌ now allows selected actions only, but the list of them was not set, …`       | GitHub took the policy, not the list, so it blocks each outside action | Run **Apply the settings** again: until then, workflows that use one fail               |
| `⚠️ GitHub refuses a docker:// step under these settings, …`                     | No list allows an image, so a workflow that runs such a step fails     | Run the image with `docker run` in a `run:` step                                        |
| A run fails, as GitHub says an action 'is not allowed in' the repository         | A pull request brings the action in, or another action calls it        | Add its full path and `@*` under **Settings > Actions > General**. A run keeps it       |
| `⚠️ … runs CodeQL but is disabled, so CodeQL default setup stays …`              | Someone disabled the workflow, or GitHub did as default setup went on  | Enable it on the **Actions** tab, or delete its file to use default setup               |
| `❌ could not read rulesets, so they stay as they are`                           | GitHub answered the list of rulesets, or one of them, with an error    | Run it again. If it repeats, check the token's access                                   |
| `❌ could not count maintainers, so the rulesets stay as they are`               | GitHub answered the collaborators list with an error, not 403 or 404   | Run it again                                                                            |
| `⚠️ could not count maintainers (…), so a ruleset the run creates gets …`        | GitHub refused the collaborators list with 403 or 404                  | Check the token's access. Existing rulesets keep their reviews meanwhile                |
| `The repositories input names …, which no repository of the account matches`     | The entry at that place in **Repositories** matches no repository      | Check the name, and name a private repository by its `private repository` label         |
| `The repositories input names private repository … by name, …`                   | **Repositories** names a private repository by its own name            | Write the label the error gives, such as `private repository 2`, in its place           |
| `⚠️ GitHub did not return '…', so the run sets it without comparing; …`          | The token may lack Contents: write                                     | Give the token Contents: read and write                                                 |

[repository-settings]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md
[branch-protection]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Branch-Protection.md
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
