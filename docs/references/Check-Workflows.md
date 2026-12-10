<!--
title: '✅ CHECK WORKFLOWS'
description: 'Each reusable workflow that checks a change: what it checks, its check name, inputs, permissions and events, and how it behaves on a read-only run. Look it up before you call, configure or require one of these checks.'
type: reference
keywords: [secret scan, gitleaks, dependency review, sign-off, actionlint, zizmor, prose lint, license check]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# ✅ CHECK WORKFLOWS

<a name="top"></a>

**The gates every change passes: what each checks, and how a caller configures it.**

_A gate reads the change and judges it; it never runs it._

</div>

---

## 💡 What It Covers

These workflows are the gates every pull request passes, and every push to a long-lived branch, as
[Caller Layout](../distribution/Caller-Layout.md) sets out. Each gate only reads, so a run with a
read-only token, from Dependabot or a fork, checks exactly as any other. CI Failure, the one that
writes, acts only on a long-lived branch. Every input is optional unless its entry says
otherwise, and its default is the standards' value. Most live in a group with the other jobs that
run on the same events, and take their inputs through it; the group's calling job grants every
permission its jobs need.

| Workflow           | File                      | Check name                              | Acts on                         | Needs                                   |
| :----------------- | :------------------------ | :-------------------------------------- | :------------------------------ | :-------------------------------------- |
| Secret Scan        | `baseline-checks.yml`     | `baseline-checks / Gitleaks`            | Pull Request, Push and Schedule | `contents: read`                        |
| Workflow Lint      | `baseline-checks.yml`     | `baseline-checks / Workflow lint`       | Pull Request, Push and Schedule | `contents: read`                        |
| Repository Hygiene | `baseline-checks.yml`     | `baseline-checks / Repository hygiene`  | Pull Request, Push and Schedule | `contents: read`                        |
| Prose Lint         | `content-checks.yml`      | `content-checks / Prose lint`           | Pull Request and Push           | `contents: read`                        |
| License Check      | `content-checks.yml`      | `content-checks / License check`        | Pull Request and Push           | `contents: read`                        |
| Sign-off           | `pull-request-checks.yml` | `pull-request-checks / Sign-off`        | Pull Request                    | `contents: read`, `pull-requests: read` |
| Dependency Review  | `dependency-review.yml`   | `dependency-review / Dependency review` | Pull Request                    | `contents: read`                        |
| CI Failure         | `ci-failure.yml`          | `ci-failure / CI failure`               | Push, after every other check   | `actions: read`, `issues: write`        |

> [!NOTE]
> Workflow Lint and Prose Lint read the repository's own tool settings from the commit they check,
> so a pull request can loosen its own lint, as it can edit its own caller. Only Secret Scan reads
> its settings from the base commit. Review covers the rest.

---

## 🔍 The Workflows

### Secret Scan

Scans the commits an event adds for credentials with Gitleaks, for
[Security & Secrets][security]: a pull request's commits, a push's new commits, or the whole history
on a schedule or with `scan-full-history`. It refuses a repository that is not SHA-256. For a pull
request it takes `.gitleaks.toml` and `.gitleaksignore` from the base commit, and it ignores
`gitleaks:allow` comments, so a change cannot excuse its own secret. A finding fails the check and
names the file, line and commit, never the secret.

| Input               | Default | Sets                                                                      |
| :------------------ | :------ | :------------------------------------------------------------------------ |
| `config-path`       | Empty   | A Gitleaks configuration file; empty uses `.gitleaks.toml` when it exists |
| `scan-full-history` | `false` | Scan every commit on every branch and tag, whatever the event             |

Output: `leaks-found`, the number of findings.

### Dependency Review

Blocks a pull request that adds a dependency with a known vulnerability or a license outside the
allowlist, with GitHub's dependency review action, for [Dependency Management][dependencies].
GitHub reads the manifests itself, so it knows no language. It skips a private repository unless
`run-on-private` is set, since GitHub refuses there without a Code Security license.

| Input                         | Default                  | Sets                                            |
| :---------------------------- | :----------------------- | :---------------------------------------------- |
| `fail-on-severity`            | `low`                    | The lowest advisory severity that fails         |
| `fail-on-scopes`              | `runtime`                | The dependency scopes that can fail             |
| `allow-licenses`              | The standard's allowlist | The SPDX identifiers a new dependency may carry |
| `allow-dependencies-licenses` | Empty                    | Package URLs whose license the owner approved   |
| `run-on-private`              | `false`                  | Run on a private repository                     |

### Sign-off

Checks that every commit a pull request adds ends with `Signed-off-by:` naming its author's email,
for [Conventional Commits][commits]. Bots are held to it like people; for a bot whose sign-off
names another address, `bot-sign-offs` maps its login to that address. It skips merge commits,
passes a promotion, whose commits were checked when they merged, and fails a pull request of more
than 250 commits, the most the API lists for one.

| Input                     | Default                                       | Sets                                             |
| :------------------------ | :-------------------------------------------- | :----------------------------------------------- |
| `sign-off-exempt-authors` | Empty                                         | Logins whose commits are left out                |
| `bot-sign-offs`           | `dependabot[bot]=support@github.com`          | `login=email` pairs for a bot's sign-off address |
| `long-lived-branches`     | `Experimental, Development, Preview, Release` | The branches whose pull requests are promotions  |

The Dependabot address is the one its commits show; GitHub does not document it.

### Workflow Lint

Checks every file in `.github/workflows/`, those starting with a dot included, with actionlint for
syntax and expressions, and with zizmor for security flaws such as unpinned actions, injectable
expressions and excess permissions, for [Continuous Integration & Delivery][cid]. A
`.github/zizmor.yml` in the repository adjusts zizmor's audits.

| Input                 | Default   | Sets                                                           |
| :-------------------- | :-------- | :------------------------------------------------------------- |
| `zizmor-persona`      | `regular` | How strict zizmor is: `regular`, `pedantic` or `auditor`       |
| `zizmor-min-severity` | `low`     | The lowest severity that fails, from `informational` to `high` |

### Prose Lint

Checks Markdown against [Document Styling & Formatting][styling]: markdownlint for structure,
Prettier for layout, typos for spelling, lychee for every link and anchor, and its own pass for the
em dash and the banned phrases, outside code and link targets. A repository's own markdownlint,
Prettier, typos and lychee settings at its root adjust it. It runs none of the repository's code,
so it fails on a markdownlint or Prettier setting that would load code: a JavaScript or TypeScript
configuration file, a plugin, a custom rule or formatter, a shared Prettier package, or an
`extends` target that is not JSON or YAML.

| Input                   | Default                     | Sets                                                                                      |
| :---------------------- | :-------------------------- | :---------------------------------------------------------------------------------------- |
| `include`               | `**/*.md`                   | Globs of the files to check                                                               |
| `exclude`               | Empty                       | Globs to leave out; `node_modules` is always left out                                     |
| `markdownlint-config`   | Empty                       | A JSON or YAML markdownlint settings file; empty uses the repository's, or the standard's |
| `check-spelling`        | `true`                      | Check spelling with typos                                                                 |
| `check-links`           | `true`                      | Check links and anchors with lychee                                                       |
| `check-external-links`  | `true`                      | Also fetch links to other sites                                                           |
| `prettier-single-quote` | `true`                      | Check with Prettier's `--single-quote`                                                    |
| `forbidden-characters`  | The em dash                 | Characters that may not appear anywhere                                                   |
| `banned-phrases`        | The standard's banned words | Words and phrases that may not appear in prose                                            |

### License Check

Checks that the repository's own license is the one its owner chose, for
[Repository Hygiene][hygiene]: the SPDX identifier GitHub detects, or, for `none`, no license file
and a README that says no license is granted. Dependency licenses are Dependency Review's.

| Input              | Default               | Sets                                                    |
| :----------------- | :-------------------- | :------------------------------------------------------ |
| `expected-license` | Required              | The SPDX identifier the license must have, or `none`    |
| `rights-statement` | `all rights reserved` | With `none`, words the README must contain, in any case |

### Repository Hygiene

Checks the commit it checks out against [Repository Hygiene][hygiene]: the files every repository
holds at its root, the first rule of `.gitattributes`, the `[*]` rules of `.editorconfig`, one
`CODEOWNERS` at the root, no tracked file an ignore rule matches, nothing that is never committed,
no file over the size limit, and LF line endings. The license is License Check's.

| Input               | Default                                 | Sets                                              |
| :------------------ | :-------------------------------------- | :------------------------------------------------ |
| `required-files`    | The standard's root files               | Files every repository holds at its root          |
| `never-committed`   | Dependency folders, `.env` and OS files | Pathspec globs of files that are never committed  |
| `allowed-committed` | `**/.env.example`                       | Globs that `never-committed` leaves alone         |
| `max-file-bytes`    | `1000000`                               | The largest a tracked file may be outside Git LFS |

### CI Failure

Tracks a failing long-lived branch in an issue, for [Continuous Integration & Delivery][cid] and
[Repository Labels][labels]. Push runs it after every other check, with
`needs` on each and `if: always()`. The first failed run opens an issue titled after the workflow and
branch, each later failure adds a comment, and the first passing run closes it. With issues turned
off it warns and opens nothing.

| Input                 | Default                                       | Sets                                                 |
| :-------------------- | :-------------------------------------------- | :--------------------------------------------------- |
| `label`               | `ci: failure`                                 | The label the issue carries, added only if it exists |
| `long-lived-branches` | `Experimental, Development, Preview, Release` | The branches whose failures are tracked              |

---

## 🔗 See Also

- [Caller Layout](../distribution/Caller-Layout.md): the callers that run these.
- [Pull Request Workflows](Pull-Request-Workflows.md): the pull request rules and labels.
- [Continuous Integration & Delivery][cid]: the checks every change must pass.

[security]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md
[dependencies]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md
[commits]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md
[cid]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md
[styling]: https://github.com/tannergolden/standards/blob/HEAD/docs/technical/Document-Styling-&-Formatting.md
[hygiene]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md
[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md

---

<div align="center">

**Read the change, judge it, and never run it.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
