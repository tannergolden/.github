<!--
title: '🧱 BASELINE CHECKS'
description: 'How the Baseline Checks workflow scans for credentials, lints the workflows and checks the hygiene of a repository: what each job reads, what fails it, what its summary shows, and how to fix a failure. Read it when a baseline-checks check fails, or before you call or change the workflow.'
type: reference
keywords: [gitleaks, secret scanning, gitleaksignore, actionlint, zizmor, workflow lint, repository hygiene, line endings]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🧱 BASELINE CHECKS

<a name="top"></a>

**Scans for credentials, lints the workflows and checks the repository's hygiene.**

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
- **Workflow lint** checks the GitHub Actions files with actionlint and zizmor, as
  [Runners, Caches & Provenance][runners] asks.
- **Repository hygiene** checks the files Git tracks against [Repository Hygiene][hygiene].

Each reports a check that a merge needs, as [Required Checks][required-checks] lists. None builds,
installs or runs the repository's code, as [The Universal Rules][universal-rules] require.

In this repository, the `🔀 Pull Request`, `📤 Push` and `⏰ Schedule` callers each call it from a
calling job named `baseline-checks`.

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

The `workflow-lint` job checks the repository's GitHub Actions files with actionlint and zizmor,
each pinned and checked against its SHA-256 before it runs. It reads only YAML: the workflows under
`.github/`, every `action.yml` or `action.yaml`, and the Dependabot, pre-commit and zizmor
configuration files.

- **actionlint** runs first, for syntax and expression errors, on every `.yml` and `.yaml` file
  under `.github/workflows/`, hidden and nested ones too. It lets through what its pinned release
  predates: the `vulnerability-alerts` permission scope, `job.workflow_repository`,
  `job.workflow_sha`, the `cache-mode` key, the `queue` key of a `concurrency` group and the `$/`
  call described below. Candidate and release builds set `cache-mode` to `none`, as [Runners, Caches
  & Provenance][runners] asks. The step fails a `cache-mode` other than `none`, `read`, `write` or
  `write-only`, since zizmor skips a workflow that holds one. Where actionlint refuses other syntax that GitHub documents, let that through with
  an `ignore` pattern under `paths` in the repository's own `.github/actionlint.yaml`. It also
  checks each `run:` script with shellcheck, and reports each of its findings under the rule
  `shellcheck`, with shellcheck's code, such as `SC2086`, in the message. That shellcheck is the one
  the runner image carries: this workflow neither pins it nor checks it against a hash, so an image
  update can add findings. To keep a finding on purpose, put a `# shellcheck disable=<code>` line in
  the script, or an `ignore` pattern in that same file. Where a job's runner comes from a matrix,
  actionlint reads each script as Bash, so give a PowerShell step `shell: pwsh`.
- **zizmor** runs whatever actionlint found, and audits for security flaws: unpinned actions,
  injectable expressions, excess permissions and leaked credentials. `zizmor-persona` and
  `zizmor-min-severity` set how strict it is.

To keep a zizmor finding on purpose, end the line its annotation names with a comment of its own,
`# zizmor: ignore[<rule>]` and the reason. A `uses:` line that ends in a version comment takes this
one after it. For a line inside a `run:` script, put the comment on the `run:` line. A workflow that
runs on `workflow_run` or `issue_comment` always gets the finding `dangerous-triggers`, so review
it, then keep the finding on the trigger's line.

zizmor counts a workflow that a push to `Release` starts as one that publishes, so a dependency
cache there gets the finding `cache-poisoning`, and some setup actions cache by default. Turn the
cache off with `package-manager-cache: false` for `setup-node`, `cache: false` for `setup-go` or
`enable-cache: false` for `setup-uv`. For any action, `cache-mode: none` on the job does the same.
Where the workflow ships nothing, keep the finding on purpose instead, on the `uses:` line.

Write a call to the repository's own action or workflow with `$/`, such as
`uses: $/.github/actions/setup`: zizmor refuses the `./` form, as a finding of low severity.
actionlint does not check the inputs of a `$/` call, nor that the file it names is there. A
`zizmor-min-severity` of `medium` also lets a `./` call pass, with every other low finding.

zizmor counts only a 40-character ID as a commit pin, but `.github` is a SHA-256 repository, whose
commit IDs are 64 characters. So the step reads the `uses:` value that each `unpinned-uses` finding
names, and where it names the `.github` of the repository's owner, such as `tannergolden/.github`,
plain or quoted, judges its ref itself:

- **A full commit ID**, of 40 or 64 characters, passes: the step drops zizmor's `unpinned-uses`
  finding on it.
- **A release's version tag**, such as `v1.0.0`, or a candidate's, such as `v1.0.0-rc.4`, passes
  too, since only the owner can move one.
- **Any other ref**, such as a branch, fails with an `unpinned-uses` error of the step's own, even
  where the repository's zizmor configuration or an ignore comment lets it through. For this, the
  step also reads each job's or step's `uses:` of the owner's `.github` itself, in each `.yml` or
  `.yaml` file in `.github/workflows/` and each `action.yml` or `action.yaml`, and its error takes
  the place of zizmor's finding on the same `uses:`.

The step reads such a `uses:` written in block style, with its value on the same line after a space
or a tab, plain or quoted. A branch call written another way, as in flow style
(`call: {uses: <value>}`), as an alias (`uses: *w`), with an anchor or tag before the value, with
the value on a later line or split by a lone carriage return, fails on zizmor's finding alone, so it
passes where an ignore comment or a policy in the repository's zizmor configuration lets zizmor pass
it.

For the owner's other repositories, such as `tannergolden/<repository>`, the step only drops
zizmor's `unpinned-uses` finding, and adds no error of its own:

- **A reusable workflow** passes at a release's version tag or a full commit ID, by the rules above.
- **An action** passes at a full commit ID alone, of 40 or 64 characters, since the Actions setting
  that requires pinned actions refuses one at a tag.
- **At any other ref**, zizmor's finding stays, unless an ignore comment or the repository's zizmor
  configuration lets it pass.

Another owner's repository, its `.github` included, gets zizmor's findings as they are.

Each finding becomes an annotation at its file and line. actionlint's are errors. zizmor's are
errors at high severity, warnings at medium or low, and notices otherwise. A finding zizmor marks as
ignored gets no annotation and no row. A workflow zizmor cannot read is skipped with a warning,
which the summary flags with ⚠️, and which alone does not fail the job. The job fails on:

- An actionlint error.
- A zizmor finding at or above `zizmor-min-severity`.
- A `uses:` of the owner's `.github`, written as the step reads it, at a ref that is not a full
  commit ID or a release tag.
- A workflow or action file the step cannot read, such as one that is not UTF-8 text, or a folder
  it cannot list, since either could hold such a `uses:`.
- A `zizmor-persona` or `zizmor-min-severity` value the input does not take, which stops the step
  before zizmor runs.
- A tool, or the install, stopping before it finishes. zizmor counts as stopped when its output is
  no JSON list of findings, or lists none while its exit code, 11 to 14, says it found one.

Only `zizmor-online` changes how it runs, and of this repository's callers only `⏰ Schedule` turns
it on:

- **On the schedule, or a manual run of the `⏰ Schedule` caller**, zizmor also runs its online
  audits, which ask GitHub about each action a workflow uses, with the job's token. So a manual run
  lints as the schedule does, and either can fail on a tree that has not changed.
- **On any other call**, zizmor runs offline and asks GitHub nothing, so a pull request's result
  depends only on what it changes. A promotion, and a pull request from a fork or from Dependabot,
  run it as any other pull request does.

It writes nothing to the repository. Its summary gives the **Files checked**, the **actionlint**
version, and the **zizmor** version, persona, minimum severity, and `online` or `offline`. A folded
list names each file checked. A section for each tool then gives its outcome and a table of its
findings: file, line, rule and message, with each zizmor rule's severity.

### Repository Hygiene

The `hygiene` job checks the commit it checks out against [Repository Hygiene][hygiene]. It reads
only the files Git tracks, and writes nothing to the repository. It leaves `LICENSE` to License
Check, in Content Checks, since a repository without a license holds none. Each problem gets an
error annotation on its file, and on its line where the check knows it. The job fails on:

- A file `required-files` lists that the root lacks.
- A `CODEOWNERS` in `.github/` or `docs/`.
- A README directly in `.github/`, named `README` in any case, with any extension or none, which
  GitHub would show in place of the root's. One in `docs/` passes, since GitHub shows it only when
  the root has none.
- A `.gitattributes` whose first rule, past comments and blank lines, is not `* text=auto eol=lf`.
- An `.editorconfig` without `root = true` before its first section, or whose `[*]` section lacks
  `charset = utf-8`, `end_of_line = lf`, `insert_final_newline = true` or
  `trim_trailing_whitespace = true`.
- A `.gitattributes` or `.editorconfig` that starts with a byte order mark. In a checkout, Git takes
  the mark for part of the first line of `.gitattributes`, so a rule there covers nothing.
- A tracked file an ignore rule matches.
- A tracked file a `never-committed` glob matches, unless an `allowed-committed` glob also matches
  it.
- A tracked file larger than `max-file-bytes`, unless Git LFS holds it.
- A text file Git stores with CRLF or mixed line endings, unless its attributes set `eol=crlf`. The
  rule covers text files only, so it leaves alone a file whose attributes unset `text`, as `binary`
  and `-text` do: Git keeps such a file's bytes as they are.

Where `docs/README.md` holds the lines that Weekly Upkeep writes its index between,
it also checks the pages, and fails on:

- A top-level folder, or a folder below `docs/` at any depth, without a `README.md` that says what
  goes in it. `.github/` is the exception, since GitHub would show a README there in place of the
  root's.
- A page under `docs/` that does not open with its metadata, or whose metadata lacks a `title`, a
  `description` or a `type`.
- A page under `docs/` without a title, with one that differs from the `title` in its metadata, or
  with one outside a centered header.
- A page under `docs/` that does not end in a centered footer with a link back to `#top`.

Which commit it checks depends on the event:

- **On a pull request**, it checks the merge commit GitHub tests, not the pull request's head. A
  promotion, and a pull request from a fork or from Dependabot, are checked the same way.
- **On a push or the schedule**, it checks the commit it checks out, which the summary names with
  its branch.

Its summary names the commit it checked. It then gives the **Files tracked**, the files **Required
at the root**, the globs **Never committed** with their exceptions, and the **Size limit**. On a
problem, a **Problems** table gives each one's file, line and problem.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`. Where `config-path` is empty,
Gitleaks reads the repository's own `.gitleaks.toml`, as [What A Repository May Change][may-change]
allows. zizmor also reads the repository's own configuration file, such as `.github/zizmor.yml`.

<!-- generated by tests/doc_blocks.py from baseline-checks.yml: inputs -->

| Input                 | Type    | Default                                                                                     | Description                                                                                                                                                                                                                                                                                                     |
| :-------------------- | :------ | :------------------------------------------------------------------------------------------ | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `config-path`         | string  | Empty                                                                                       | Path, in the calling repository, to a Gitleaks configuration file. Empty uses .gitleaks.toml at the root when it exists, and Gitleaks' built-in rules otherwise.                                                                                                                                                |
| `scan-full-history`   | boolean | `false`                                                                                     | Scan every commit on every branch and tag, instead of only the commits this event adds. Scheduled runs always scan the full history.                                                                                                                                                                            |
| `long-lived-branches` | string  | `Experimental, Development, Preview, Release`                                               | Comma-separated branches whose pull requests are promotions. Their secret scan reads the configuration the pull request carries, not the base's. Empty for none.                                                                                                                                                |
| `zizmor-persona`      | string  | `regular`                                                                                   | How strict zizmor is: regular (few false positives), pedantic (also code smells) or auditor (everything).                                                                                                                                                                                                       |
| `zizmor-min-severity` | string  | `low`                                                                                       | The lowest severity zizmor reports and fails on, from informational to high.                                                                                                                                                                                                                                    |
| `zizmor-online`       | boolean | `false`                                                                                     | Also run zizmor's online audits, which ask GitHub about each action a workflow uses, such as whether a pinned commit is in its repository or a version has a known vulnerability. Off by default, so a pull request's result depends only on what it changes.                                                   |
| `required-files`      | string  | `README.md`<br />`.gitignore`<br />`.gitattributes`<br />`.editorconfig`<br />`CODEOWNERS`  | Newline-separated files every repository holds at its root. LICENSE is left to License Check, since a repository without a license holds none. Empty requires none.                                                                                                                                             |
| `never-committed`     | string  | `**/node_modules/**`<br />`**/.venv/**`<br />`**/.env`<br />`**/.env.*`<br />`**/.DS_Store` | Newline-separated Git pathspec globs of files that are never committed, such as dependency folders, local environment files and personal OS files. A glob matches from the root and its \* stays within one folder: start one with \*\*/ to match in any folder, and end a folder's with /\*\*. Empty for none. |
| `allowed-committed`   | string  | `**/.env.example`                                                                           | Newline-separated Git pathspec globs that never-committed leaves alone, such as the committed .env.example that names each variable. Each matches as a never-committed one does. Empty for none.                                                                                                                |
| `max-file-bytes`      | number  | `1000000`                                                                                   | The largest a tracked file may be, in bytes, unless Git LFS holds it. The default is GitHub's recommended 1 MB.                                                                                                                                                                                                 |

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
job only reads, and none uses a secret. The zizmor step is the only one that passes the token to a
tool, and only when `zizmor-online` is on.

<!-- generated by tests/doc_blocks.py from baseline-checks.yml: jobs -->

| Job                | ID              | Asks for                                   |
| :----------------- | :-------------- | :----------------------------------------- |
| Secret scan        | `secret-scan`   | `contents: read`: check out the repository |
| Workflow lint      | `workflow-lint` | `contents: read`: check out the repository |
| Repository hygiene | `hygiene`       | `contents: read`: check out the repository |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its callers for pull requests, pushes and the schedule, at a release's
version tag, as [Pinning A Release][pinning] sets out. It needs no input, though the `⏰ Schedule`
caller passes `zizmor-online: true`. This is the calling job, and its name is the first half of each
check, such as `baseline-checks / Secret scan`:

<!-- generated by tests/doc_blocks.py from baseline-checks.yml: calling-job -->

```yaml
jobs:
  baseline-checks:
    name: baseline-checks
    permissions:
      contents: read # check out the repository
    uses: tannergolden/.github/.github/workflows/baseline-checks.yml@<version>
```

In 🔀 Pull Request, add `if: github.event.pull_request.state == 'open' && !contains(github.event.action, 'label')`, so it skips on a closed pull request and on a changed label. Leave it out of 📤 Push and ⏰ Schedule, where it would skip every run.

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                                       | Because                                                                                                                           | Do this                                                                                                                                                                       |
| :--------------------------------------------------------------------------------------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `❌ Gitleaks: <n> leaks in <m> commits`                                                                                            | Gitleaks found a credential in a scanned commit, and each finding has an annotation                                               | Revoke each credential first, as [When A Secret Leaks][leaks] sets out, then drop it from a topic branch, or ignore it by its commit on a long-lived one                      |
| `… On a long-lived branch it stays in the history, so add <commit>:<file>:<rule>:<line> to .gitleaksignore. …`                     | The scan found a credential in a commit that a long-lived branch already holds                                                    | Revoke it, then merge the whole entry, its commit included, as [Secret Scan](#secret-scan) sets out                                                                           |
| `… If it is not a credential, add <file>:<rule>:<line> to .gitleaksignore; …`                                                      | The finding is a false positive or a test value                                                                                   | Merge the entry, or an allowlist for a value that recurs, into the base first, then push to this branch again: a re-run still reads the old base commit                       |
| `<path> is not in the base commit.` or `<path> does not exist.`                                                                    | `config-path` names a file missing from the commit the scan reads                                                                 | Correct `config-path`, or merge the file into the base first, then push to this branch again: a re-run still reads the old base commit                                        |
| `This pull request's <path> does not load, so once merged it would stop the scan of every pull request after it.`                  | Gitleaks cannot load the pull request's copy of its configuration, such as one with a regex that does not compile                 | Fix the file until Gitleaks loads it. Gitleaks' log, just above the error, says why                                                                                           |
| `This pull request's <path> holds no rules, so …` or `<path> holds no rules, so nothing was scanned. …`                            | The configuration has no rules of its own and leaves out the default ones, as one with only an allowlist does                     | Start it with `[extend]` and `useDefault = true`, as [Secret Scan](#secret-scan) sets out                                                                                     |
| `This pull request removes <path>, which config-path names, so once merged it would stop the scan of every pull request after it.` | The pull request deletes or moves the file the caller's `config-path` names                                                       | Keep the file. To move it, merge a copy at the target path first, then the `config-path` change, then the removal                                                             |
| `The base commit's <path> does not load, so this pull request is scanned with Gitleaks' default rules.`                            | The base's configuration does not load, such as one a newer Gitleaks rejects, so the scan uses the default rules                  | Fix the configuration in a pull request of its own. Until it merges, each pull request is scanned with the default rules                                                      |
| `The base commit's <path> holds no rules, so this pull request is scanned with Gitleaks' default rules. …`                         | The base's configuration holds only an allowlist, or nothing                                                                      | Give it `[extend]` and `useDefault = true` in a pull request of its own                                                                                                       |
| `Git cannot list the commits to scan (<range>), so none were scanned.`                                                             | Git could not list the range the event names, such as one with a commit the clone lacks                                           | Read Git's error in the step's log, beside the range the summary gives                                                                                                        |
| `Gitleaks failed with exit code <code>.`                                                                                           | Gitleaks stopped on an error, such as a configuration it cannot parse, and the summary quotes it                                  | Fix what the quoted line names                                                                                                                                                |
| `❌ actionlint: <n> problems in <m> files`                                                                                         | actionlint found a syntax or expression error in a workflow, or shellcheck, which it runs, found a problem in a `run:` script     | Fix each error at the file and line its annotation gives. Where the syntax is correct, or to keep a shellcheck finding, ignore it as [Workflow Lint](#workflow-lint) sets out |
| `❌ zizmor: <n> findings in <m> files`                                                                                             | zizmor found a flaw at or above `zizmor-min-severity`. On the schedule, an online audit can find one in an action a workflow uses | Fix each finding at the file and line its annotation gives. For a `cache-poisoning` finding, or to keep one on purpose, see [Workflow Lint](#workflow-lint)                   |
| `<repository> is called at <ref>, not at a full commit ID or a release tag`                                                        | A `uses:` of the owner's `.github` names a branch, or another ref that can move                                                   | Pin a release, as [Pinning A Release][pinning] sets out                                                                                                                       |
| `The Run zizmor step could not read <path>, so it could not check the calls to the owner's .github in it: <error>`                 | A workflow or action file is not UTF-8 text, or the step could not open a file or list a folder                                   | Save the file as UTF-8 text, or fix what the quoted error names                                                                                                               |
| `zizmor-persona must be regular, pedantic or auditor.` or `zizmor-min-severity must be informational, low, medium or high.`        | The caller passes a value the input does not take                                                                                 | Pass a value the message lists, or leave the input out                                                                                                                        |
| `zizmor could not read <file>, so it did not audit that workflow; …`                                                               | zizmor skipped a workflow it could not read, which alone does not fail the job                                                    | Read zizmor's warning in the step's log, which says why                                                                                                                       |
| `actionlint stopped: <error>` or `zizmor stopped: <error>`                                                                         | The tool stopped before it finished, and the summary quotes its error                                                             | Fix what the quoted line names                                                                                                                                                |
| `The <input> line '<line>' holds a comma, but each line is one <entry>. Write one <entry> a line.`                                 | A `required-files`, `never-committed` or `allowed-committed` line holds a comma: most likely two entries, read as one             | Write one entry a line. A name or glob that holds a comma on purpose matches as written                                                                                       |
| `<file> is missing from the repository's root`                                                                                     | `required-files` lists a file the commit does not hold at its root                                                                | Add the file at the root, as [What Every Repository Holds][holds] lists                                                                                                       |
| `CODEOWNERS belongs at the root alone; GitHub would read this copy first or ignore it`                                             | A `CODEOWNERS` sits in `.github/` or `docs/`                                                                                      | Keep one `CODEOWNERS`, at the root, as [Code Owners][code-owners] sets out                                                                                                    |
| `a README belongs at the root; GitHub would show this one in place of the root's`                                                  | A file named `README`, in any case and with any extension or none, sits directly in `.github/`                                    | Keep the README at the root, and move or remove this one, as [The README][readme] sets out                                                                                    |
| `<folder>/ needs a README.md that says what goes in it`                                                                            | The repository keeps a documentation index, and the folder has no `README.md`                                                     | Add one that says what belongs in the folder                                                                                                                                  |
| `<page>` with `its metadata needs a <field>`, `its heading and the title in its metadata differ` and the like                      | A page under `docs/` lacks a part that the index or its readers use                                                               | Add or correct the part the message names                                                                                                                                     |
| `the first rule must be '* text=auto eol=lf'`                                                                                      | Another rule comes first in `.gitattributes`                                                                                      | Make `* text=auto eol=lf` the first rule, as [Line Endings & File Types][line-endings] sets out                                                                               |
| `it needs 'root = true' before its first section` or `its [*] section needs '<key> = <value>'`                                     | `.editorconfig` lacks a line that [Editor Settings][editor-settings] gives every repository                                       | Add the line the message quotes                                                                                                                                               |
| `starts with a byte order mark; save it as UTF-8 without one`                                                                      | `.gitattributes` or `.editorconfig` holds a hidden mark before its first character, which some editors write                      | Save the file as UTF-8 without a byte order mark, sometimes called a BOM                                                                                                      |
| `is tracked although an ignore rule matches it`                                                                                    | Git tracks a file that an ignore rule matches                                                                                     | Untrack it with `git rm --cached <path>`, or re-include it with a `!` rule, as [When Something Slips Through][slips] sets out                                                 |
| `is never committed: dependency folders, local environment and OS files stay out of Git`                                           | A `never-committed` glob matches the file, and no `allowed-committed` glob does                                                   | Take it out of Git, as [What Never Gets Committed][never] sets out                                                                                                            |
| `is <size> bytes, over <limit>: a release asset, Git LFS or storage outside Git holds it. For text the source needs, …`            | The file is larger than `max-file-bytes`, and Git LFS does not hold it                                                            | Move it there, as [Large Files][large-files] sets out. Keep a lockfile in Git, and raise `max-file-bytes` in the `🔀 Pull Request`, `📤 Push` and `⏰ Schedule` callers       |
| `is stored with CRLF line endings; text files are stored with LF`                                                                  | Git stores a text file with CRLF, or mixed, line endings, and no `eol=crlf` attribute covers it                                   | Run `git add --renormalize .` and commit, as [When Something Slips Through][slips] sets out                                                                                   |
| `the command <command> failed with <error>.`                                                                                       | A Git command the hygiene check runs failed, and the summary quotes Git's error                                                   | Fix what Git's error names                                                                                                                                                    |
| `it stopped with <error>.`                                                                                                         | The hygiene check hit an error it does not expect, such as a `.gitattributes` or `.editorconfig` that is not UTF-8                | Read the traceback in the step's log, and save any such file as UTF-8                                                                                                         |
| `could not finish`, with `… log says why.`                                                                                         | A checkout, an install or the check itself stopped early. With PyPI down, pip says `No matching distribution found`               | Read the log of the step the summary names. If a download failed, run the job again later: `www.githubstatus.com` and `status.python.org` list outages of GitHub and PyPI     |

[scanning]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md#scanning-for-secrets
[leaks]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md#-when-a-secret-leaks
[required-checks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#required-checks
[tokens]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#tokens--permissions
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks
[runners]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#runners-caches--provenance
[hygiene]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md
[holds]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#-what-every-repository-holds
[readme]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#the-readme
[line-endings]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#line-endings--file-types
[editor-settings]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#editor-settings
[code-owners]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#code-owners
[never]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#-what-never-gets-committed
[large-files]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#large-files
[slips]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#-when-something-slips-through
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
