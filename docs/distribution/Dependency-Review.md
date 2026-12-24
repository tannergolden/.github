<!--
title: '📦 DEPENDENCY REVIEW'
description: 'What the Dependency Review workflow checks on a pull request, what fails it, when it runs and what its run summary shows. Read it when its check fails, or before you call it or change its inputs.'
type: reference
keywords: [dependency review, known vulnerabilities, license allowlist, spdx, package url, promotions, private repositories, openssf scorecard]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📦 DEPENDENCY REVIEW

<a name="top"></a>

**Fails a pull request that adds a known vulnerability or a license outside the allowlist.**

_What a pull request adds to its dependencies, checked before it merges._

</div>

---

## 💡 What It Does

[`dependency-review.yml`](../../.github/workflows/dependency-review.yml) holds one job,
**Dependency review**, which fails a pull request that adds a dependency with a known vulnerability
or a license outside the allowlist, as [Dependency Review][dm-review] sets. A private repository's
caller leaves the job out, as [Coping With Every Repository][coping] sets out. With a file of its
own, leaving it out drops no other job, as [Grouping Shared Jobs By Event][grouping] sets out.

It runs on pull requests. Of this repository's callers, only
[🔀 Pull Request](../../.github/workflows/.github-pull-request.yml) calls it, and it passes no
inputs, as [Callers](../references/Callers.md) shows.

---

## ✅ The Checks

### Dependency Review

The job runs the dependency review action, `actions/dependency-review-action`, on the dependency
changes between the pull request's base and head commits. GitHub reads the manifests and lockfiles
itself, so the job knows nothing of the repository's language, and checks out nothing.

The review needs the repository's dependency graph, which GitHub leaves off in a repository you
create. The [settings workflow](../operations/Repository-Settings-Workflow.md) turns it on with
**Apply the settings**. While the graph is off, every review fails, as `could not finish`.

GitHub can leave a manifest out without a warning, where a pull request changes several of one kind
in one folder. Workflow files and requirements files are examples. A lockfile among them is still
read. The action's own summary lists the files it read under **Scanned Files**, so review the
changes in any other by hand.

The review fails a pull request that adds a dependency, in a scope `fail-on-scopes` lists, with:

- **A known vulnerability**, in an advisory at or above the severity `fail-on-severity` names.
- **A license outside the allowlist**, one `allow-licenses` does not name, on a package
  `allow-dependencies-licenses` does not list.
- **A license the action cannot resolve**, on a package `allow-dependencies-licenses` does not list.

A dependency the action finds no license for does not fail the review. The summary counts it as an
unknown license, for you to look up before it merges, as the [License Policy][license-policy] sets.
A shared workflow the pull request calls counts as one, whatever license its repository has, since
GitHub's dependency graph names no repository for it. Those of `.github` need no look-up.

The action also shows the OpenSSF Scorecard of each dependency the pull request adds. It posts no
comment on the pull request, so the job writes nothing but its run summary.

On any event other than a pull request, the job is skipped. In a private repository it is skipped
too, since dependency review runs there only with GitHub Code Security or GitHub Advanced Security.
Only a GitHub Team or Enterprise plan can buy them, so no private repository of a personal account
can run it. [Dependency Review][dm-review] says how a private repository's reviewer checks a pull
request's dependencies without it.

A pull request from one of the `long-lived-branches`, in the repository itself, is a promotion.
Each dependency it carries passed review on its own pull request. An advisory published since then
is fixed on a pull request of its own, not on the promotion. So on a promotion:

- **A problem is reported, not failed.** The job's first step says so in its log, as in
  `A promotion from Development: findings are reported, not failed.`
- **The action's own failure is reported too**, once it has reported the changes, as on a license
  it cannot resolve.
- **A review that could not finish still fails**, as on an API error, since it reviewed nothing.

A pull request from a fork is never a promotion, even from a branch named like a long-lived one, so
a problem fails it. A pull request from Dependabot is reviewed like any other, so a problem fails it
too.

`Snapshot Warnings` in the action's own summary means GitHub holds a dependency snapshot for the
base and none for the pull request's commit. That is usual in a Go or Python repository. The review
still compares the manifests and lockfiles both commits hold, so with a committed lockfile there is
nothing to do.

The action writes its own summary of each change. The job's last step adds a summary of the
review, which never changes the result:

- **A heading**: `Dependency review:` and the result, after an icon: ✅ passed, ➖ nothing to
  review, ⚠️ passed with something to read, ❌ failed.
- **What it reviewed**: the pull request and its range of commits, each linked, and where to read
  more when the review did not pass cleanly.
- **Promotion**: whether the pull request is one, and so whether a problem fails the review.
- **Fails on**, on any other pull request: the lowest severity and the scopes that fail the review.
- **The counts**, once the action has reported the changes: dependencies added and removed,
  vulnerable changes, and license problems by kind.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`. The workflow passes the action no
configuration file: a repository changes the allowlist, or what fails the review, through these
inputs.

<!-- generated by tests/doc_blocks.py from dependency-review.yml: inputs -->

| Input                         | Type   | Default                                                                            | Description                                                                                                                                                                                                                                       |
| :---------------------------- | :----- | :--------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `fail-on-severity`            | string | `low`                                                                              | The lowest advisory severity that fails the review: low, moderate, high or critical. Dependency Management blocks a known vulnerability of any severity, so the default is low.                                                                   |
| `fail-on-scopes`              | string | `runtime`                                                                          | Comma-separated dependency scopes that can fail the review: runtime, development or unknown. Empty means runtime, the default.                                                                                                                    |
| `allow-licenses`              | string | `0BSD, Apache-2.0, BSD-2-Clause, BSD-3-Clause, BSL-1.0, ISC, MIT, Unlicense, Zlib` | Comma-separated SPDX identifiers a new dependency may carry. The default is the permissive allowlist of Dependency Management. Empty allows any license.                                                                                          |
| `allow-dependencies-licenses` | string | Empty                                                                              | Comma-separated package URLs, such as pkg:npm/example, whose license the owner approved even though it is outside the allowlist. A version in the URL is ignored: each covers every version of the package, whatever its license. Empty for none. |
| `long-lived-branches`         | string | `Experimental, Development, Preview, Release`                                      | Comma-separated branches whose pull requests, from this repository, are promotions. Their review reports without failing. Empty for none.                                                                                                         |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from dependency-review.yml: outputs -->

It sets no outputs.

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows, and the calling job grants the same. A run that
a pull request from a fork starts holds a read-only token, whatever the caller grants, as
[Pull Requests From Forks][forks] sets out. One that Dependabot starts holds what the calling job
grants, as GitHub's [Troubleshooting Dependabot on GitHub Actions][dependabot-actions] explains.
The job only reads, so it reviews either pull request as it reviews any other.

<!-- generated by tests/doc_blocks.py from dependency-review.yml: jobs -->

| Job               | ID       | Asks for                                           |
| :---------------- | :------- | :------------------------------------------------- |
| Dependency review | `review` | `contents: read`: compare the dependency manifests |

<!-- end of generated block -->

---

## 📞 Calling It

A public repository calls it from its 🔀 Pull Request caller, `pull-request.yml`, at a release's
version tag, as [Pinning A Release][pinning] sets out. The calling job below needs no input. Its
name is the first half of the check's name, `dependency-review / Dependency review`, which a public
repository requires, as [Dependency Review][dm-review] sets.

<!-- generated by tests/doc_blocks.py from dependency-review.yml: calling-job -->

```yaml
jobs:
  dependency-review:
    name: dependency-review
    permissions:
      contents: read # compare the dependency manifests
    uses: tannergolden/.github/.github/workflows/dependency-review.yml@<version>
```

In 🔀 Pull Request, add `if: github.event.pull_request.state == 'open'`, so it skips on a closed pull request.

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                 | Because                                                                                                                                     | Do this                                                                                                                                                                                                                                              |
| :----------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------ | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `❌ Dependency review: … problems in … changes`, and `Vulnerable changes:` is above 0                        | An added dependency has an advisory at or above the severity `fail-on-severity` names                                                       | Upgrade it to a version that fixes the advisory, or replace or remove it. The action's own summary lists each one                                                                                                                                    |
| `❌ Dependency review: … problems in … changes`, and `License problems:` counts some `outside the allowlist` | An added dependency's license is not one `allow-licenses` names                                                                             | Replace the dependency, or ask the owner to approve its license as the [License Policy][license-policy] sets, then add its package URL to the caller's `allow-dependencies-licenses`                                                                 |
| `❌ Dependency review: … problems in … changes`, and `License problems:` counts some `unresolved`            | The action could not resolve an added dependency's license                                                                                  | Identify the license by hand, as the [License Policy][license-policy] sets, then replace the dependency. Or, once its license is one the allowlist holds or the owner approves it, add its package URL to the caller's `allow-dependencies-licenses` |
| `❌ Dependency review: could not finish`, and `… failed before the action reported the changes`              | The action stopped before it reported the changes, as on an API error or with the repository's dependency graph off, so it reviewed nothing | Read the review step's log and the action's own summary, fix the cause, and run the job again. If the dependency graph is off, turn it on with the [settings workflow](../operations/Repository-Settings-Workflow.md) first                          |
| `The dependency review could not finish, so nothing was reviewed. The review step's log says why.`           | A promotion's review stopped before the action reported the changes, so even the promotion fails                                            | Read the review step's log, fix the cause, and run the job again                                                                                                                                                                                     |
| `❌ Dependency review: could not finish`, and `The action failed although it found no problem`               | The action failed after it reported the changes, with no problem found                                                                      | Read the review step's log, fix the cause, and run the job again                                                                                                                                                                                     |
| `❌ Dependency review: could not finish`, and `… did not run, since a step before it failed`                 | The step that finds whether the pull request is a promotion failed                                                                          | Read that step's log, fix the cause, and run the job again                                                                                                                                                                                           |
| `⚠️ Dependency review: … unknown licenses`                                                                   | The action found no license for an added dependency, as it never does for a shared workflow the pull request calls. The check passes        | Look up each license before the pull request merges, as the [License Policy][license-policy] sets. The shared workflows of `.github` need no look-up                                                                                                 |
| `⚠️ Dependency review: … problems, reported only`                                                            | A promotion's review found problems, and reports them without failing                                                                       | Fix each one on a pull request of its own, not on the promotion                                                                                                                                                                                      |
| `⚠️ Dependency review: failed, reported only`                                                                | A promotion's action failed once it had reported the changes, as on a license it could not resolve. The check passes                        | Read the action's log and its own summary, and fix the cause on a pull request of its own                                                                                                                                                            |
| `✅ Dependency review: no problems in … changes`, with fewer changes than the pull request makes             | GitHub left a changed manifest out of the comparison, as it can where several of one kind in one folder change. The check passes            | Find the files the action read under **Scanned Files** in its own summary, and review the changes in any other by hand                                                                                                                               |
| The job shows as skipped                                                                                     | The repository is private, or the event is not a pull request                                                                               | Leave the calling job out of a private repository's caller, and out of every caller but 🔀 Pull Request                                                                                                                                              |

---

## 🔗 See Also

- [Dependency Management][dm]: the vulnerability rules and the license allowlist the review carries
  out, and who approves an exception.
- [Universal Workflows][universal]: why a private repository's caller drops the job, and how a
  repository pins a release.
- [Security & Secrets][flaws]: the scans for flaws every change passes, which leave vulnerable
  dependencies to Dependency Management.
- [Callers](../references/Callers.md): which of this repository's callers run it, and what each
  grants.
- [Documentation](../README.md): every page about what this repository provides.

[dm]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md
[dm-review]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md#dependency-review
[license-policy]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md#-license-policy
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[coping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#coping-with-every-repository
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[flaws]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md#scanning-for-flaws
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks
[dependabot-actions]: https://docs.github.com/en/code-security/dependabot/troubleshooting-dependabot/troubleshooting-dependabot-on-github-actions

---

<div align="center">

**A dependency earns its place on the pull request that adds it.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
