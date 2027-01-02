<!--
title: '🤝 CONTRIBUTING GUIDELINES'
description: 'How to propose and make a change in this repository: asking first, branches, commits, tests, pull requests, reviews, signing off and working with AI. Read it before you start work on a change.'
type: guide
keywords: [pull requests, commits, branches, sign-off, conventional commits, code review, co-authored-by, artificial intelligence]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🤝 CONTRIBUTING GUIDELINES

<a name="top"></a>

**How to propose and make a change in this repository.**

_Small diffs. Green checks. Shared standards._

</div>

---

> [!NOTE]
> This is the **default contributing guide** for repositories owned by
> [@tannergolden](https://github.com/tannergolden). It applies to any repository without its own
> `CONTRIBUTING.md`. Where a repository ships its own, follow that one instead.

---

## 🎯 Our Philosophy

Small, frequent, careful changes that follow the patterns already here are the ones that land. Each
change should leave this repository more stable, secure and easy to maintain than it found it. A
large change nobody asked for is hard to review and likely to be turned down, so every line should
have a reason and, where it changes behavior, a test.

---

## 🚀 Getting Started

> [!IMPORTANT]
> **Ask before you build.** Ask for the change where the
> [support guide](https://github.com/tannergolden/.github/blob/HEAD/.github/SUPPORT.md) says, and
> wait for a yes before you write code. An issue labeled `help wanted` or `good first issue` already
> has one.

### 1. Propose The Change

If this repository has a license, what you submit is licensed under it too. If it has none and you
aren't a collaborator here, or you can't open a pull request, don't send code. Your request is the
contribution, and [@tannergolden](https://github.com/tannergolden) may make the change.

Found a security vulnerability? Don't fix it in public: a public issue, discussion, pull request or
commit shows everyone the flaw before a fix ships. Report it privately, as the
[security policy](https://github.com/tannergolden/.github/blob/HEAD/.github/SECURITY.md) says, and
offer there to help with the fix: it can be worked on with you in private.

Everyone taking part follows the
[code of conduct](https://github.com/tannergolden/.github/blob/HEAD/.github/CODE_OF_CONDUCT.md) in
every issue, discussion, pull request, review and commit.

### 2. Prepare Your Environment

- Read this repository's `AGENTS.md`, where it has one, then its `README.md`. Together they hold its
  own rules and the commands that set it up, lint, test and build it.
- Fork this repository, unless you can push to it.
- Set it up with the setup command its README lists. Every repository lists the same kinds of
  command, so the lint, test and build commands you run are the ones its checks run.

### 3. Branching

- **Start from the default branch and open the pull request into it.** Other long-lived branches
  take promotions, not topic branches, unless the change is a spike or a hotfix, as
  [Branching Strategy & Workflow](https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-topic-branches)
  sets out.
- **Name the branch `<type>/<topic>`**: a commit type below, then what the work is, as in
  `feat/sign-in-page` or `fix/login-error`.
- **Never name it after who or which tool made it.** Made-up names like
  `claude/quirky-keller-imeznx` say nothing about the work.

---

## 🧱 Development Standards

### Commit Messages

Every commit and pull request title follows [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/).
Where this repository automates releases, its tools read the titles to set the next version and
write the changelog, so the format matters.

- **Title**: `type(scope): emoji subject`, at most 72 characters. One emoji comes before the
  subject, any emoji that fits what this change does: the type already says what kind of change
  it is. Vary them, so a pull request's commits don't repeat one emoji down the list.
- **Type**: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`,
  `revert` or `security`.
- **Scope**: always present, a kebab-case noun naming the area changed, such as `auth` or `readme`.
- **Subject**: lowercase and imperative, with no full stop:
  `fix(auth): ⏰ reject expired reset tokens`.
- **Body**: always present, after a blank line, wrapped at 72 characters. It says why the change
  was made, not only what it does.
- **Breaking change**: a `!` before the title's colon, and a `BREAKING CHANGE:` footer saying what
  breaks.
- **Footers**, each on one line however long, with no blank line between them, in this order:
  `BREAKING CHANGE:`, `Refs:`, `Closes:`, then any `Co-Authored-By:` lines and your
  `Signed-off-by:`, in either order, last. With a `BREAKING CHANGE:` footer, `git commit -s` puts a
  blank line above your sign-off, so take it out.

### Before You Push

- **Lint, test and build** with the commands the README lists, and fix whatever fails.
- **Format with this repository's formatter**, which settles layout, so no review argues it.
- **Update the docs** in the same change when it affects how something is used or set up.
- **Leave anything people see at least as usable as before**, as the
  [accessibility page](https://github.com/tannergolden/.github/blob/HEAD/.github/ACCESSIBILITY.md)
  says.

### Test Policy

This is a rule, not a preference:

- **A change in behavior lands with its tests**, in the same pull request. A pull request without
  them will be asked to add them.
- **A bug fix lands with a test that fails without the fix.**
- **Never weaken a test to land a change** by deleting, skipping or loosening it. Fix a wrong test
  in its own commit that says why.
- **Say in the pull request how you tested the change**, and what behavior each new test checks.

### Coding Style

- **Follow the language's own style guide**, and the patterns already in this repository.
- **A name says what a thing is or does**, in its language's casing, with its unit where it has
  one, such as `timeout_seconds`.
- **A comment says why, not what**, and changes with its code. Delete code rather than comment it
  out: git keeps every version.
- **Fix what a linter reports**, or silence that one finding where it occurs, naming the rule and
  saying why.
- **A reformat or a refactoring goes in a pull request of its own**, ahead of the change that needs
  it.

### Writing Tests

- **One behavior to a test, named for it**, such as "rejects an expired token".
- **Test through the public interface**, as callers use the code, and check results, not calls.
- **Arrange, act, assert**: set up, do one thing, then check the result.
- **Double only what a test cannot run for real**, such as a remote service, the clock or
  randomness.
- **Keep each test independent and repeatable**: it builds its own data, and waits for a
  condition, never for a fixed time.

### Workflow Authoring

- **Every workflow runs on an event or a schedule**, never a manual trigger, except the account's
  settings workflow and the `⏰ Schedule` caller, as
  [Continuous Integration & Delivery](https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#every-run-has-a-cause)
  allows.
- **Grant nothing by default**: open with `permissions: {}`, and give each job only what it needs,
  with a comment that says why.
- **Pin every action from another repository to a full commit SHA**, with its version in a comment.
- **Never run a pull request's code in a run with secrets or a write token**, and pass untrusted
  text, such as a title, through `env:`.
- **Set `timeout-minutes` on every job that runs steps**, and call the README's commands rather
  than repeating their work in steps.

---

## 🤖 AI-Assisted Contributions

This is the AI policy for every repository that uses this guide. An AI agent reads it before its
first commit or post in a repository; a person using one should read it too.

**AI-assisted contributions are welcome when a person takes responsibility for them.** The rules
that follow from that:

- **A person owns the change.** Whoever opens the pull request has read what the AI produced,
  stands behind it, and answers for it in review. They have run and tested its code and can explain
  any line of it. The AI is a tool that person used, not the contributor, and
  [@tannergolden](https://github.com/tannergolden) may close or hide anything that reads as
  unreviewed AI output.
- **The person is the author and signs off.** Every commit is authored with that person's own git
  identity, never an AI's, and carries that person's `Signed-off-by:`. The sign-off certifies the
  Developer Certificate of Origin, which only a person can do, and it covers whatever an AI wrote,
  so submit only what you have the right to submit. An agent that finds `git config user.email`
  unset, or set to an AI, asks whose identity to use rather than guessing.
- **The AI is credited as a co-author.** Each commit an AI shaped carries a `Co-Authored-By:`
  trailer naming the model and its vendor's no-reply address, above or below the sign-off. A
  commit the person wrote alone carries none. That line is the only credit: no line links the
  agent's session, chat or run, such as a `Claude-Session:` trailer or a session URL.
- **The pull request says what the AI did.** Name each AI in the description's Footers, as the
  pull request template asks, and say in its Summary, in a sentence or two, what the AI wrote,
  changed or checked.
- **Agents read `AGENTS.md` before anything else and follow it.** Its rules apply to every agent
  working in the repository, alongside this guide. Where a repository has none, its README comes
  first.
- **An agent names its branch by the work**, `<type>/<topic>` like anyone else, never with a name
  its tool makes up, and never opens a pull request from a branch named that way.

A commit an AI helped with ends like this:

```text
Co-Authored-By: <model> <vendor no-reply address>
Signed-off-by: Your Name <ID+USERNAME@users.noreply.github.com>
```

---

## 🌿 The Pull Request Process

### 1. Opening The Pull Request

- **Keep it to one self-contained change.** Aim for fewer than 250 changed lines, think about
  splitting from 500, and split anything past about 1,000. Count the tests that come with a change
  at half, and leave out lockfiles and generated files. A change spread across many files is harder
  to review, so a mechanical one, such as a rename, goes on its own.
- **Make a commit for each task**, so a reviewer can step through the change. The squash merge
  lands them as one.
- **Review the whole diff yourself first**, as a reviewer would, and take out accidental changes.
  Open it as a draft while it is not ready.
- **Fill in the
  [pull request template](https://github.com/tannergolden/.github/blob/HEAD/.github/pull_request_template.md)
  in full.** The title follows the commit format, within 65 characters up to pull request 999 and
  one fewer for each digit past three. The body says what changed and why, how it was tested, the
  risk, what users must change, and the issues it closes, such as `Closes: #123`. One with no
  description may be closed.
- **Sign off every commit.** A `Signed-off-by:` line certifies the Developer Certificate of
  Origin: that you wrote the change or have the right to submit it. Git adds it from your git
  identity, so set `git config user.email` to your ID-based GitHub no-reply address,
  `ID+USERNAME@users.noreply.github.com`, before you run:

  ```bash
  git commit -s
  ```

- **Sign every commit too**, with an SSH or GPG key on your GitHub account, so GitHub shows it as
  **Verified**. Signing off does not do that, and a commit that is not Verified can block the merge.
  [Git Commands](https://github.com/tannergolden/standards/blob/HEAD/docs/references/Git-Commands.md#commit-signing-with-ssh)
  sets it up.

### 2. CI Gating

- **Every pull request runs the checks this repository has set up**, on the result of merging it
  into its base branch: its own lint, test and build, and the account's shared checks, such as the
  secret scan and the commit title check, where it calls them.
- **Every required check must pass before it merges.** Fix a failing check before you ask for
  review. A re-run tells you whether a failure is flaky; it never fixes one.

### 3. Review Etiquette

- **Expect a review before merge.** While one maintainer works alone, no approval is required, but
  required checks still gate merging.
- **Label each review comment**: `issue:` and an unanswered `question:` block the merge;
  `suggestion:`, `nit:` and `praise:` don't.
- **Comment on the code, never its author, and say why.**
- **Answer every comment**: fix it, or say why not. Push fixes to the same branch as further
  commits, not a new pull request.
- **A maintainer merges it** with a squash once its checks pass, its approvals are in and every
  conversation is resolved.

---

## 🔗 See Also

- [Support](https://github.com/tannergolden/.github/blob/HEAD/.github/SUPPORT.md): where to ask for
  a change, ask a question or report a problem.
- [Security Policy](https://github.com/tannergolden/.github/blob/HEAD/.github/SECURITY.md): how to
  report a vulnerability without making it public.
- [Code Of Conduct](https://github.com/tannergolden/.github/blob/HEAD/.github/CODE_OF_CONDUCT.md):
  how everyone taking part behaves, and how problems are reported.
- [Accessibility](https://github.com/tannergolden/.github/blob/HEAD/.github/ACCESSIBILITY.md): how
  to keep a change usable by everyone.
- [Governance](https://github.com/tannergolden/.github/blob/HEAD/.github/GOVERNANCE.md): who decides,
  and how a change is accepted.

---

<div align="center">

**Structured contributions. Predictable growth.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
