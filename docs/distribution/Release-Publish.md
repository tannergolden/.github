<!--
title: '📮 RELEASE PUBLISH'
description: 'How the Release Publish workflow waits for the checks after a merge, signs the tag of a drafted release and publishes it: the key it signs with and who it signs as, the checks it makes first, how a run started again carries on, and what each failure means. Read it when a release stays a draft, or before you call the workflow.'
type: reference
keywords: [publish release, build job, deploy job, major version, approval, signed tag, verified tag, SSH signing key, release-signing environment, draft release, latest release]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📮 RELEASE PUBLISH

<a name="top"></a>

**Waits for the checks after a merge, signs the tag of its release, and publishes it.**

_Nobody tags a release by hand, and none goes out on a failed check or an unsigned tag._

</div>

---

## 💡 What It Does

[`release-publish.yml`](../../.github/workflows/release-publish.yml) takes the draft
[Release Draft](Release-Draft.md) opened. Its first job, **Release checks**, waits for the workflows
the merge started. **Major approval** then holds a major version until its owner says yes.
**Release publish** comes last, and works in this order:

1. **It counts the version again.** A label changed since the draft was opened would otherwise go out
   under the wrong number, so the job stops where the two differ.
2. **It signs the tag** on the commit the merge left, and pushes it.
3. **It asks GitHub whether the tag is Verified,** and stops where it is not.
4. **It publishes the draft.** A candidate goes out as a pre-release, and a full release becomes the
   latest one. One that is finished after a higher version went out does not.

The caller runs it after its own build. A build that fails then leaves no tag, publishes nothing and
uses up no version.

### The Wait

A pull request's checks run on what the merge would leave, and those after the merge run on what it
did. The wait covers the second kind:

- **What counts:** each workflow a push to the branch started for this commit, and those GitHub runs
  itself, such as code scanning. Checks of other apps are left out, since some never finish.
- **What passes:** a run that succeeded or was skipped. One that failed or was cancelled stops the
  release at once, before anything is tagged.
- **How long:** `wait-minutes`, an hour unless the caller sets another number. GitHub ends any job
  after six hours.
- **To carry on:** run the failed workflow again, then this job. Of a workflow that ran twice, the
  later run counts.

A failure the code itself causes needs a fix of its own, which goes out with the next release.

### A Major Version

A major version says that something people rely on has changed, and once it is out it cannot be taken
back. So the first candidate of one, such as `v2.0.0-rc.1`, waits for a person. Any later one does
too, and the full release, while no tag of that version is on a signature GitHub verifies:

- **GitHub asks** the reviewers of the repository's `major-release` environment, by email and on the
  run's page. The workflow waits up to 30 days for them.
- **Approving it** lets the release go on. The version is counted again first, in case a label changed
  meanwhile. The tag is then signed, so later candidates and the full release need no second approval.
- **Rejecting it** ends the run, and nothing is tagged. Change the label that made it a major, then
  run every job again.
- **Where the environment has no reviewers,** GitHub asks nobody, so the job stops instead. A private
  repository on a personal account cannot have any. Sign the tag yourself there, and run the job
  again: a tag GitHub verifies counts as the approval.

Other releases wait in line behind one that waits for its approval, a hotfix too. Reject the major to
let them pass.

### Runs Started Again

A run started again carries on where the last one stopped. A tag that is there already is kept and
verified, and a release that is out is left alone. The same holds where a person signed the tag, so a
repository without a key can still have its releases published by this job.

A read that GitHub leaves unanswered, or answers with a `5xx`, is tried again after 10 seconds, then
after 30, to ride out a brief outage. A call that writes is never made twice.

---

## 🔑 The Key

GitHub does not sign a tag a workflow makes, so the job signs with an SSH key of its own:

- **It comes from the repository's `release-signing` environment,** as the secret `RELEASE_SIGNING_KEY`. Let
  only the pre-release and release branches use that environment, and deploy to one of another name, so no deploy can read the key.
- **It is a key for releases alone,** added to the account as a signing key and not as one to log in
  with. Someone who got hold of it could sign as that account, but not push.
- **It has no passphrase,** since nobody is there to type one.
- **The tag is signed as `signer`,** the repository's owner unless the caller names another account,
  under the address GitHub gives that account for commits it keeps private.

The job checks that the key is one of that account's signing keys before it tags anything. It writes
the key to a file only it can read, and deletes the file once the tag is signed. GitHub lists no
deployment for the environment, since the job deploys nothing.

---

## 🎛️ Inputs & Outputs

<!-- generated by tests/doc_blocks.py from release-publish.yml: inputs -->

| Input                 | Type   | Default                                       | Description                                                                                                                        |
| :-------------------- | :----- | :-------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------- |
| `tag`                 | string | Required                                      | The tag of the draft, as Release Draft gives it.                                                                                   |
| `release-id`          | string | Required                                      | The draft's number, as Release Draft gives it.                                                                                     |
| `signer`              | string | Empty                                         | The account the tag is signed as, which holds the key's public half as a signing key. Empty for the repository's owner.            |
| `wait-minutes`        | number | `60`                                          | How long the workflows the merge started may take before the release stops.                                                        |
| `long-lived-branches` | string | `Experimental, Development, Preview, Release` | Comma-separated branches whose pull requests, from this repository, are promotions: the changes they carry count, and they do not. |
| `prerelease-branch`   | string | `Preview`                                     | The branch release candidates are tagged on.                                                                                       |
| `release-branch`      | string | `Release`                                     | The branch full releases are tagged on, and hotfixes merge into.                                                                   |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from release-publish.yml: outputs -->

- `release-url`: The address of the published release.

<!-- end of generated block -->

---

## 🔐 Permissions

Each job asks only for what the table below shows, and the calling job grants them all. Their
checkouts keep no credentials.

<!-- generated by tests/doc_blocks.py from release-publish.yml: jobs -->

| Job             | ID         | Asks for                                                                                                                                                |
| :-------------- | :--------- | :------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Release checks  | `checks`   | `actions: read`: read the runs the merge started<br />`contents: read`: check out the script, and read the tags of a major version                      |
| Major approval  | `approval` | `actions: read`: read who approved the run<br />`contents: read`: read the tag a person signed in place of an approval                                  |
| Release publish | `publish`  | `contents: write`: push the signed tag, and publish the draft<br />`pull-requests: read`: count the version again from the merged pull requests' labels |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it in the workflow that calls Release Draft, at the same version tag, and passes
the draft's `tag` and `release-id` on. It passes `RELEASE_SIGNING_KEY` by name, since GitHub gives an
environment's secret to a shared workflow only then. Skip the job where the tag is empty, as
[`.github-release.yml`](../../.github/workflows/.github-release.yml) does.

<!-- generated by tests/doc_blocks.py from release-publish.yml: calling-job -->

```yaml
jobs:
  release-publish:
    name: release-publish
    permissions:
      actions: read # read the runs the merge started; read who approved the run
      contents: write # push the signed tag, and publish the draft
      pull-requests: read # count the version again from the merged pull requests' labels
    uses: tannergolden/.github/.github/workflows/release-publish.yml@<version>
    with:
      tag: <tag>
      release-id: <release-id>
    secrets:
      RELEASE_SIGNING_KEY: ${{ secrets.RELEASE_SIGNING_KEY }}
```

<!-- end of generated block -->

---

## 🏗️ A Project That Builds Or Deploys

A release published by a workflow starts no other workflow, by GitHub's own rule. So a project's
build and deploy jobs go in the same workflow, between and after the two shared ones:

```yaml
jobs:
  release-draft:
    # As Release Draft's page shows

  build:
    needs: release-draft
    if: needs.release-draft.outputs.build == 'true'
    runs-on: ubuntu-24.04
    permissions:
      contents: write # add the files to the draft
    steps:
      - uses: actions/checkout@<commit> # <version>
        with:
          persist-credentials: false
      - run: ./build.sh "$VERSION"
        env:
          VERSION: ${{ needs.release-draft.outputs.version }}
      - run: gh release upload "$TAG" dist/* --clobber
        env:
          GH_TOKEN: ${{ github.token }}
          GH_REPO: ${{ github.repository }}
          TAG: ${{ needs.release-draft.outputs.tag }}

  release-publish:
    needs: [release-draft, build]
    if: ${{ !cancelled() && !failure() && needs.release-draft.outputs.tag != '' }}
    # The rest as above

  deploy:
    needs: [release-draft, release-publish]
    if: >-
      ${{ !cancelled() && !failure() && needs.release-publish.result == 'success'
      && needs.release-draft.outputs.prerelease == 'false' }}
    # The project's own steps, such as to a registry, a store or a website
```

- **`build` is skipped for a full release,** whose files come from its candidate. GitHub then skips
  the jobs after it too, unless their `if` says otherwise, so those two name `!cancelled()` and
  `!failure()`.
- **The build comes before the tag.** For a Go module and others installed by tag, the tag is the
  publication, so a build that fails must leave none.
- **`deploy` runs for full releases alone.** To try candidates on a test site, add a job of its own
  for `prerelease == 'true'`.
- **A website that deploys from a branch** goes live at the merge, before the checks and the tag. Turn
  that off, and use the `deploy` job.
- **A project with nothing to build or deploy** needs neither job.

---

## 🧯 Troubleshooting

| The run says                                                                     | Because                                                                              | Do this                                                                                                         |
| :------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------- |
| `❌ Release checks: did not pass`                                                | A workflow the merge started failed or was cancelled. The summary links it           | Run that workflow again if the cause has passed, then this job. Otherwise fix it, and promote the fix           |
| `❌ Release checks: did not finish within <n> minutes`                           | A workflow still runs, or waits for an approval                                      | Let it finish, then run this job again. Raise `wait-minutes` where it always takes longer                       |
| `❌ Major approval: nobody approved it`                                          | The version is a major, and the `major-release` environment has no reviewers         | Add yourself to it as a required reviewer, or sign and push the tag yourself, then run the job again            |
| `<tag> is not signed yet, since this repository holds no RELEASE_SIGNING_KEY. …` | The `release-signing` environment has no key, or the caller does not pass it         | Save the key there and pass it by name, or sign and push the tag yourself. Then run the job again               |
| `RELEASE_SIGNING_KEY is no private SSH key, or it has a passphrase.`             | The secret holds the public half, was cut short, or needs a passphrase               | Save the whole private half of a key without one, then run the job again                                        |
| `RELEASE_SIGNING_KEY is not one of the signing keys of <account>, …`             | The key's public half is not on that account, or is there only to log in with        | Add it to the account as a signing key, then run the job again                                                  |
| `The labels count to <version> now, and the draft is <tag>. …`                   | A `semver:` label changed after the draft was opened                                 | Run every job of the run again, delete the draft of the earlier number                                          |
| `The draft of <tag> is gone, or names another tag. …`                            | Someone deleted the draft or changed its tag                                         | Run every job of the run again                                                                                  |
| `The draft of <tag> is for <commit> now, …`                                      | This release failed, and a later merge that got the same version took over its draft | Run the later merge's run again, which releases both. To release this one alone, run every job of its run again |
| `GitHub does not verify the tag <tag>: <reason>. …`                              | A person pushed a tag without a signature GitHub knows, or the key left the account  | Delete the tag, sign it again, then run the job again. Deleting a version tag takes an administrator            |
| `<tag> is tagged, but its release could not be published: <error>`               | GitHub refused the draft, or its API failed                                          | Follow the error, then run the job again                                                                        |

---

<div align="center">

**A version is public only once it can be verified.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
