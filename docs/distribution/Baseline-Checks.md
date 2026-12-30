<!--
title: '🧱 BASELINE CHECKS'
description: 'How the Baseline Checks workflow scans for credentials and lints the workflows: what each job reads, what fails it, what its summary shows, and how to fix a failure. Read it when a baseline-checks check fails, or before you call or change the workflow.'
type: reference
keywords: [gitleaks, secret scanning, gitleaksignore, actionlint, workflow lint]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🧱 BASELINE CHECKS

<a name="top"></a>

**Scans for credentials and lints the workflows.**

_Each check reads the repository, and never runs its code._

</div>

---

## 💡 What It Does

Baseline Checks, [`baseline-checks.yml`](../../.github/workflows/baseline-checks.yml), holds the
checks a caller runs on every pull request, every push to a long-lived branch and its schedule,
daily unless a private repository chooses once a week. They run on the same events, so they share one
file and keep the Actions list short, as [Grouping Shared Jobs By Event][grouping] sets out. Every job
runs each time a caller calls the workflow, so none lists as skipped, and each keeps its own
permissions and inputs.

- **Secret scan** runs Gitleaks over the commits to find credentials, as
  [Scanning For Secrets][scanning] requires of every pull request.
- **Workflow lint** checks the GitHub Actions workflows with actionlint, as
  [Runners, Caches & Provenance][runners] asks.

Each reports a check that a merge needs, as [Required Checks][required-checks] lists. None builds,
installs or runs the repository's code, as [The Universal Rules][universal-rules] require.

In this repository, the `🔀 Pull Request` and `📤 Push` callers each call it from a calling job named
`baseline-checks`.

---

## ✅ The Checks

Each job writes its own part of the run summary: a heading with its outcome, then what it checked
and the settings it ran with. A list or table there stops at 50 entries, then says
`…and <n> more, listed in the log.`, and the log lists every one. GitHub shows only the first ten
annotations of a kind that a step writes, and the log holds the rest too.

### Secret Scan

The `secret-scan` job checks out the full history and installs Gitleaks, pinned and checked against
its SHA-256. It reads only Git history, and scans a SHA-256 or a SHA-1 repository the same way, as
[The Universal Rules][universal-rules] set. Gitleaks reads the configuration file
`config-path` chooses, and `.gitleaksignore`, which lists findings that are not credentials, or that
are revoked ones a long-lived branch keeps in its history. The scan ignores a `gitleaks:allow`
comment, since it sits in the change itself.

Which commits it scans, and which copy of those files it reads, depend on the event:

- **On a pull request**, it scans the commits the pull request adds, from its base commit to its
  head. It reads both files from the base commit, so a pull request cannot weaken its own scan.
- **On a promotion**, it reads both files from the merge it checks out instead. That copy came only
  through topic pull requests already judged. The base's copy changes only through the promotion
  itself, so a fault in it could never be fixed. A pull request counts as a promotion when its head
  branch is in the same repository and `long-lived-branches` names it. A branch whose name joins two
  of them with a comma is a topic branch.
- **On a back-merge**, from a `chore/back-merge-<x>-<y>-<z>` branch, it scans as on any other pull
  request, with the base's files. The back-merge has a branch of its own to take a fix, and an
  exception by name would let any branch so named weaken its own scan.
- **On a pull request from a fork or from Dependabot**, it scans as on any other pull request. A
  fork's pull request never counts as a promotion, whatever its branch is called.
- **On a push**, it scans the commits the push added, with the checked-out commit's files. A push
  that creates a branch or tag, or moves one from a commit the clone lacks, scans the commits no
  other branch holds. A push that deletes one has nothing to scan, and passes. When several branches
  are pushed together for the first time, each run leaves the commits they share to the others, and
  none scans them. So start the `⏰ Schedule` caller once by hand, which scans the full history.
- **On the schedule**, or with `scan-full-history`, it scans every commit on every branch and tag.
- **On a manual run**, `workflow_dispatch`, it scans every commit too, so a manual run of the
  `⏰ Schedule` caller scans as the schedule does.
- **On any other event**, which names no range of commits, it scans the full history, with a
  notice that says so.

On a pull request, it also tries the configuration the pull request would merge, when that copy
differs from the base's. Once merged, a copy Gitleaks cannot load, or the loss of the file
`config-path` names, would stop the scan of every pull request after it, the fix included. A copy
that holds no rules, such as one with only an allowlist, would fail every push, promotion and
scheduled scan. So each of these fails the scan now. A base copy that does not load, such as one a
newer Gitleaks rejects, or that holds no rules, gives way to Gitleaks' default rules with a warning,
so the pull request that fixes it can merge. No pull request can loosen the default rules.

Each merge's own changes are scanned too, such as a conflict resolution. The step counts the commits
before Gitleaks runs, since Gitleaks reports no leaks when its own `git log` fails. So a range Git
cannot list fails the scan. The job fails on:

- A finding, with an error annotation at its file and line that names its rule and commit, and the
  entries that can ignore it.
- A `config-path` that names a missing file.
- A pull request whose copy of the configuration does not load, or that removes the file
  `config-path` names.
- A configuration that holds no rules, in the pull request's copy or in the checked-out commit.
- A range of commits that Git cannot list.
- Gitleaks stopping on an error, or any step stopping before the scan ends.

A finding's annotation gives two entries for `.gitleaksignore`, so add the one that fits:

- **For what is not a credential**, `<file>:<rule>:<line>`: Gitleaks' fingerprint without its
  commit. It matches that rule at that line of that file in any commit, so it still matches after a
  squash merge or a rebase gives the change another commit, if the value stays on the same line. If
  it moves, as when a later commit of the pull request adds lines above it, the scan of the push
  fails again, and its annotation gives another entry. The same happens to a value added while
  resolving a merge's conflict: Gitleaks names its file with `b/` in front there, but not in the
  commit a squash merge makes, which is no merge.
- **For a revoked credential in a long-lived branch's history**,
  `<commit>:<file>:<rule>:<line>`: the whole fingerprint. [When A Secret Leaks][leaks] keeps such a
  credential in the history, so only an entry clears the scan. Since this one names the commit, a
  live value on that line later still fails. On a topic branch, rewrite the branch to drop the
  credential instead.

A value that recurs, such as a test token in many files, goes in an `[[allowlists]]` table in the
configuration instead. A configuration made for one keeps Gitleaks' default rules only when it
starts with `[extend]` and `useDefault = true`: without them it holds no rules, and the scan refuses
it.

A topic pull request reads both files from its base commit, so an entry or an allowlist added on its
own branch has no effect yet. Merge it into the base in a pull request of its own, then push to this
branch again: a re-run still reads the old base commit.

It writes nothing to the repository: its results go to annotations, its summary and the
`leaks-found` output. Its summary says what it scanned, and why when it scanned the full history.
It then gives the **Range**, **Commits in range**, **Commits scanned**, **Configuration** and
**Ignore file**, each file with where it came from, and the Gitleaks version. When the base's
configuration does not load or holds no rules, **Configuration** names the default rules and says
why. **Commits scanned** is Gitleaks' own count, which leaves out commits that add no lines. On a
leak, a **Findings** table gives each one's rule, file, line and commit. It never gives the author,
email or secret, since the summary is as public as the repository.

### Workflow Lint

The `workflow-lint` job checks the repository's workflows with actionlint, pinned and checked
against its SHA-256 before it runs. It reads every `.yml` and `.yaml` file under
`.github/workflows/`, hidden and nested ones too.

actionlint finds syntax and expression errors. It lets through what its pinned release predates: the
`vulnerability-alerts` permission scope, `job.workflow_repository`, `job.workflow_sha`, the
`cache-mode` key, and a call to the repository's own action or workflow with `$/`, such as
`uses: $/.github/actions/setup`. It does not check the inputs of such a call, nor that the file it
names is there.

- **For other syntax that GitHub documents and actionlint refuses**, let it through with an `ignore`
  pattern under `paths` in the repository's own `.github/actionlint.yaml`.
- **On `cache-mode`**, the step fails a value other than `none`, `read`, `write` or `write-only`
  itself. Candidate and release builds set it to `none`, as [Runners, Caches & Provenance][runners]
  asks.
- **On each `run:` script**, it runs shellcheck, and reports its findings under the rule
  `shellcheck`, with shellcheck's code, such as `SC2086`, in the message. That shellcheck is the one
  the runner image carries: this workflow neither pins it nor checks it against a hash, so an image
  update can add findings. To keep a finding on purpose, put a `# shellcheck disable=<code>` line in
  the script, or an `ignore` pattern in that same file. Where a job's runner comes from a matrix,
  actionlint reads each script as Bash, so give a PowerShell step `shell: pwsh`.

Each finding becomes an error annotation at its file and line. The job fails on:

- An actionlint error.
- A `cache-mode` that GitHub does not take.
- actionlint, or the install, stopping before it finishes.

It writes nothing to the repository. Its summary gives the **Files checked** and the **actionlint**
version. A folded list names each file checked. A section then gives the outcome and a table of the
findings: file, line, rule and message.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`. Where `config-path` is empty,
Gitleaks reads the repository's own `.gitleaks.toml`, as [What A Repository May Change][may-change]
allows.

<!-- generated by tests/doc_blocks.py from baseline-checks.yml: inputs -->

| Input                 | Type    | Default                                       | Description                                                                                                                                                      |
| :-------------------- | :------ | :-------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `config-path`         | string  | Empty                                         | Path, in the calling repository, to a Gitleaks configuration file. Empty uses .gitleaks.toml at the root when it exists, and Gitleaks' built-in rules otherwise. |
| `scan-full-history`   | boolean | `false`                                       | Scan every commit on every branch and tag, instead of only the commits this event adds. Scheduled runs always scan the full history.                             |
| `long-lived-branches` | string  | `Experimental, Development, Preview, Release` | Comma-separated branches whose pull requests are promotions. Their secret scan reads the configuration the pull request carries, not the base's. Empty for none. |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from baseline-checks.yml: outputs -->

- `leaks-found`: The number of findings, 0 when the scan is clean. Empty when the scan did not finish.

<!-- end of generated block -->

---

## 🔐 Permissions

Each job asks only for what the table below shows, and the calling job grants the same. The
workflow grants nothing by default. Each checkout sets `persist-credentials: false`, so no later
step reuses the token in Git, as [Tokens & Permissions][tokens] sets out.

A pull request from a fork runs with a read-only token and no secrets, as
[Pull Requests From Forks][forks] sets out. One from Dependabot holds what the calling job grants,
and only Dependabot's own secrets, as GitHub's page
_Troubleshooting Dependabot on GitHub Actions_ explains. Neither costs this workflow anything: every
job only reads, and none uses a secret.

<!-- generated by tests/doc_blocks.py from baseline-checks.yml: jobs -->

| Job           | ID              | Asks for                                   |
| :------------ | :-------------- | :----------------------------------------- |
| Secret scan   | `secret-scan`   | `contents: read`: check out the repository |
| Workflow lint | `workflow-lint` | `contents: read`: check out the repository |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its callers for pull requests, pushes and the schedule, at a release's
version tag, as [Pinning A Release][pinning] sets out. It needs no input. This is the calling job, and
its name is the first half of each check, such as `baseline-checks / Secret scan`:

<!-- generated by tests/doc_blocks.py from baseline-checks.yml: calling-job -->

```yaml
jobs:
  baseline-checks:
    name: baseline-checks
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/baseline-checks.yml@<version>
```

In 🔀 Pull Request, add `if: github.event.pull_request.state == 'open'`, so it skips on a closed pull request. Leave it out of 📤 Push, where it would skip every run.

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                                       | Because                                                                                                                       | Do this                                                                                                                                                                       |
| :--------------------------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `❌ Gitleaks: <n> leaks in <m> commits`                                                                                            | Gitleaks found a credential in a scanned commit, and each finding has an annotation                                           | Revoke each credential first, as [When A Secret Leaks][leaks] sets out, then drop it from a topic branch, or ignore it by its commit on a long-lived one                      |
| `… On a long-lived branch it stays in the history, so add <commit>:<file>:<rule>:<line> to .gitleaksignore. …`                     | The scan found a credential in a commit that a long-lived branch already holds                                                | Revoke it, then merge the whole entry, its commit included, as [Secret Scan](#secret-scan) sets out                                                                           |
| `… If it is not a credential, add <file>:<rule>:<line> to .gitleaksignore; …`                                                      | The finding is a false positive or a test value                                                                               | Merge the entry, or an allowlist for a value that recurs, into the base first, then push to this branch again: a re-run still reads the old base commit                       |
| `<path> is not in the base commit.` or `<path> does not exist.`                                                                    | `config-path` names a file missing from the commit the scan reads                                                             | Correct `config-path`, or merge the file into the base first, then push to this branch again: a re-run still reads the old base commit                                        |
| `This pull request's <path> does not load, so once merged it would stop the scan of every pull request after it.`                  | Gitleaks cannot load the pull request's copy of its configuration, such as one with a regex that does not compile             | Fix the file until Gitleaks loads it. Gitleaks' log, just above the error, says why                                                                                           |
| `This pull request's <path> holds no rules, so …` or `<path> holds no rules, so nothing was scanned. …`                            | The configuration has no rules of its own and leaves out the default ones, as one with only an allowlist does                 | Start it with `[extend]` and `useDefault = true`, as [Secret Scan](#secret-scan) sets out                                                                                     |
| `This pull request removes <path>, which config-path names, so once merged it would stop the scan of every pull request after it.` | The pull request deletes or moves the file the caller's `config-path` names                                                   | Keep the file. To move it, merge a copy at the target path first, then the `config-path` change, then the removal                                                             |
| `The base commit's <path> does not load, so this pull request is scanned with Gitleaks' default rules.`                            | The base's configuration does not load, such as one a newer Gitleaks rejects, so the scan uses the default rules              | Fix the configuration in a pull request of its own. Until it merges, each pull request is scanned with the default rules                                                      |
| `The base commit's <path> holds no rules, so this pull request is scanned with Gitleaks' default rules. …`                         | The base's configuration holds only an allowlist, or nothing                                                                  | Give it `[extend]` and `useDefault = true` in a pull request of its own                                                                                                       |
| `Git cannot list the commits to scan (<range>), so none were scanned.`                                                             | Git could not list the range the event names, such as one with a commit the clone lacks                                       | Read Git's error in the step's log, beside the range the summary gives                                                                                                        |
| `Gitleaks failed with exit code <code>.`                                                                                           | Gitleaks stopped on an error, such as a configuration it cannot parse, and the summary quotes it                              | Fix what the quoted line names                                                                                                                                                |
| `❌ actionlint: <n> problems in <m> files`                                                                                         | actionlint found a syntax or expression error in a workflow, or shellcheck, which it runs, found a problem in a `run:` script | Fix each error at the file and line its annotation gives. Where the syntax is correct, or to keep a shellcheck finding, ignore it as [Workflow Lint](#workflow-lint) sets out |
| `actionlint stopped: <error>`                                                                                                      | The tool stopped before it finished, and the summary quotes its error                                                         | Fix what the quoted line names                                                                                                                                                |
| `could not finish`, with `… log says why.`                                                                                         | A checkout, an install or the check itself stopped early. With PyPI down, pip says `No matching distribution found`           | Read the log of the step the summary names. If a download failed, run the job again later: `www.githubstatus.com` and `status.python.org` list outages of GitHub and PyPI     |

[scanning]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md#scanning-for-secrets
[leaks]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md#-when-a-secret-leaks
[required-checks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#required-checks
[tokens]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#tokens--permissions
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks
[runners]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#runners-caches--provenance
[universal-rules]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-the-universal-rules
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[may-change]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#what-a-repository-may-change
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release

---

<div align="center">

**The same baseline in every repository, on every change and on a schedule.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
