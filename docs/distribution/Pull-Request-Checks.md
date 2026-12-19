<!--
title: '🚦 PULL REQUEST CHECKS'
description: 'How the Pull Request Checks workflow judges each pull request: the sign-off on every commit, the title, description and commits against Conventional Commits, and the path its branch takes, with what each check reads, leaves out and reports. Read it when one of its checks fails, or before you call the workflow or change it.'
type: reference
keywords: [signed-off-by, dco, commit lint, conventional commits, commit title, branch naming, branch flow, required checks]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🚦 PULL REQUEST CHECKS

<a name="top"></a>

**Holds each pull request's commits, title and branch to the standards before it merges.**

_A finding is fixed on its branch, before the merge makes it final._

</div>

---

## 💡 What It Does

Pull Request Checks, [`pull-request-checks.yml`](../../.github/workflows/pull-request-checks.yml),
holds the jobs that judge a pull request's commits, title, description and branches. They run on
the same events, so they share one file and the Actions list stays short, as
[Grouping Shared Jobs By Event][grouping] sets out. Each job asks for its own permissions, and runs
only on a `pull_request` event.

This repository's 🔀 Pull Request caller, `.github-pull-request.yml`, calls it on each
`pull_request` event it takes: `opened`, `reopened`, `synchronize`, `edited`, `labeled` and
`unlabeled`. It passes no input, so every default holds, as [Callers](../references/Callers.md)
shows.

Each job reports a check that [Required Checks][required-checks] lists among those a merge needs:

- **Sign-off** checks that each commit the pull request adds ends with its author's
  `Signed-off-by:`, as [Sign-Off][sign-off] sets.
- **Conventional commits** checks the title, the description and each commit against
  [Conventional Commits][conventional].
- **Branch flow** checks the head branch's name, and that the pull request moves work along a path
  [Branching Strategy & Workflow][branching] allows.

---

## ✅ The Checks

Each job fails on any problem it finds, and prints each one as an `::error` line titled `Sign-off`,
`Conventional commits` or `Branch flow`. It also writes its own section of the run's summary, and
writes nothing else. Text from a commit, a title or a branch name cannot add a link, a tag or a
mention to the summary. It shows as code, or with its Markdown escaped. A list longer than 50 stops
there, and the log holds every entry.

Sign-off and Conventional commits list the pull request's commits through the API. A listing that
fails is tried again after 10 seconds, then after 30, to ride out a brief outage. A `4xx` answer is
not tried again, since it would come back the same.

### Sign-Off

Sign-off lists the commits the pull request adds through the API, and reads each one's message,
author email, author login and parents. It applies [Sign-Off][sign-off] this way:

- **The sign-off is the last line.** The job sets aside any `Co-authored-by:` lines at the end of
  the message, in any letter case, and reads the line above them. A sign-off anywhere else fails,
  and so does any other trailer below it. The error quotes the first line below the last sign-off
  that is not a co-author's.
- **It takes the form `Signed-off-by: Name <email>`.** A last line that starts `Signed-off-by:` in
  another form, such as one without its address, fails.
- **It names the author.** The address in its angle brackets must be the commit's author email, in
  any letter case. For a login in `bot-sign-offs`, the address set there passes too.

It checks every commit the pull request adds, merge commits included, except these:

- **Commits by an exempt login.** Each login in `sign-off-exempt-authors` is left out. The list is
  empty by default, so bots sign off like people.
- **A promotion's commits.** When the head branch is one of `long-lived-branches`, in the same
  repository as the base, the job passes without reading a commit. Its commits were checked when
  they merged. A fork's branch of the same name is no promotion, and its commits are checked.
- **The commits a back-merge brings from another long-lived branch.** When the head branch is
  `chore/back-merge-<x>-<y>-<z>`, in the same repository, the job compares the base with each other
  branch in `long-lived-branches`, as Conventional commits does. It leaves out each commit one of
  them holds, such as the hotfix from `Release`, which was checked when it merged there. A branch
  the repository lacks holds none. A branch it cannot compare leaves its commits to be checked, and
  the job warns. The back-merge's own commits, its merge commit included, are checked.

A merge commit needs its sign-off too: add it with `git merge --signoff`, since `-s` there picks a
merge strategy.

Dependabot signs off with an address other than its commit email. By default, `bot-sign-offs` names
that address for it, so its commits pass as they come. When a pull request holds more than 250
commits, the most the API lists, or listing them fails, the job checks nothing and fails.

Its summary's heading starts with the outcome. ✅ means every commit checked is signed off, and ❌
counts the problems. ➖ marks a promotion, or a pull request whose every commit is exempt or, on a
back-merge, already on another long-lived branch. ⚠️ means the API listed no commits, so none was
checked, or that a back-merge could not compare a branch but nothing failed. Only ❌ fails.
Below it, the summary names the pull request and its branch. It counts the commits checked out of
those listed, and says why any were left out. It lists the addresses a sign-off may name, and the
exempt accounts. A Problems table links each problem to its commit, and any warnings follow.

### Conventional Commits

Conventional commits holds the pull request's title and description, and each commit it adds, to
[Conventional Commits][conventional], as the account's standard narrows the specification. It reads
the title, description, author and branches from the event, and each commit's message and author
login through the API. The inputs set the types, the rules and the longest titles, and the
summary's **Rules** line shows what held on the run. It applies the standard this way:

- **A title** must take the form `<type>(<scope>): <emoji> <subject>`, with any `!` right before
  the colon. A title in another form is reported as such, and nothing else in it but its length is
  checked. Otherwise the job checks the type against `types` and the scope's kebab-case form. It
  fails a subject that starts with a capital or ends with a full stop.
- **The emoji** is the subject's first word, and must be one emoji: a keycap, a flag, a skin tone or
  a joined sequence counts as one. Two or more there fail. Each emoji starts with a character
  Unicode 18.0 marks `Emoji` or `Extended_Pictographic`, which takes in the code points Unicode
  keeps for emoji to come. So an emoji newer than the runner's Python passes, and a symbol that is
  no emoji, such as `°` or `─`, fails.
- **The length** counts every character of the title, its type, scope and emoji included, and an
  emoji can count as more than one. A commit title is held to `max-title-length`. The squash merge
  adds a space and `(#<number>)` to the pull request's title, so it is held to `max-title-length`
  less those characters, or to `max-pull-request-title-length` where that is lower. With the
  defaults, a pull request's title holds at most 65 characters up to pull request 999, and one
  fewer for each digit past three.
- **The description** is read as GitHub shows it. HTML comments, such as the template's guidance,
  are left out. A `<!--` that starts a line, after up to three spaces, hides all up to the next
  `-->`, or all that follows when none comes, as GitHub hides it. One later in a line that its
  line does not close hides up to a `-->` on a later line of its paragraph, and is text when there
  is none. A line in a code fence is code: it is never a footer, a heading or a line Validation
  reads, and a `<!--` in it hides nothing.
  [Pull Request Triage](Pull-Request-Triage.md#type-and-semver-labels) and the
  [breaking-change check](Versioning-&-Rollout.md#-the-breaking-change-check) read it the same way.
- **A breaking change** needs both a `!` and a `BREAKING CHANGE:` footer. In a commit, the footer
  must sit in the last paragraph, where every line reads `Key: value`, as the first of those lines.
  Each footer and trailer is one line, so a footer wrapped onto a second line fails as such.
  In the description, which is free-form until the squash merge, a line anywhere outside a comment
  or a code fence that starts `BREAKING CHANGE:` counts. A key written `BREAKING-CHANGE:` fails.
- **A body** is what a commit holds between its title and its trailers, so a commit with only those
  has none. The description must not be empty as GitHub shows it, so one of only HTML comments
  fails.
- **Validation** is the description's section under a heading that reads `Validation`, after any
  run of emoji and with or without a colon, as GitHub renders headings. `## Validation`,
  `## ✅ 🧪 Validation` and `### Validation:` each count, at any level from `#` to `######`, and
  so does `Validation` underlined with `===`, a level 1 heading, or `---`, a level 2 one.
  `**Validation**` does not, since bold text is no heading, and neither does a heading with a
  word before `Validation`, such as `### Input validation`. The section must take the shape
  [Validation][validation] sets, so a person, a bot or a script can write it
  and a script can read it back. It holds a list of at least one item, a line for each check, and
  each top-level item must read so, opened by `-` or `*` and a space:

  ```text
  ^- (Pass|Fail|Fixed|Pending|Skipped|Not run)( on (`[0-9a-f]{7,64}`(, `[0-9a-f]{7,64}`)*|Head))?: (.+)$
  ```

  The result word comes first, then where the check ran: `on` and each commit ID it ran on, 7 to 64
  lowercase hex characters in backticks, joined by a comma and a space, or `on Head` for a check
  that runs on the pull request itself. The check, with any detail, comes last, after a colon and a
  space, so its words are never taken for the commits. `Pass`, `Fail` and `Fixed` must say where
  they ran, `Pending` may, and `Skipped` and `Not run` name no commit and give the check and the
  reason after the colon, such as `- Not run: Prose lint, it needs a live token`. A line indented
  under an item, such as the rest of a long line, a `<details>` block or a nested list, belongs to
  it and is not read, and numbered steps are no items. A `Not breaking:` line must be a plain line
  in this section, not a list item, since the breaking-change check reads only such a line. The
  section's last line must start `Not verified:`. A rule such as `---` under it, after a blank line,
  is left out, but right under it, `---` makes the line a heading. The section runs to the next
  heading of its level or higher. A description with no Validation section is not checked, and
  `require-validation: false` turns the rule off.

- **A Validation table**, the layout the list replaces, still passes for now, with a warning, so
  callers' open pull requests need no edit. Its first table must have the columns `Check`,
  `Result` and `Ran on`, in that order, a delimiter row and at least one row of three cells, none
  empty, with a `|` inside a cell written `\|`. Each Result starts with one of the six words, with
  any detail after a colon, and each Ran on is a commit ID or `Head`. A section that holds both a
  table and a list item fails. A later change before `v1.0.0` stops accepting the table.

It checks every commit the pull request adds, merge commits included, except these:

- **A promotion's commits.** When the head branch is one of `long-lived-branches`, in the same
  repository, the job checks only the title and description.
- **Commits already on another long-lived branch.** The job compares the base with each other
  branch in `long-lived-branches`. It leaves out each commit one of them holds, which was checked
  when it merged there. A branch the repository lacks holds none. A branch it cannot compare leaves
  its commits to be checked, and the job warns. So a back-merge, from a
  `chore/back-merge-<x>-<y>-<z>` branch, has the commits it brings from `Release` left out, and
  its own, such as its merge commit, checked.
- **Commits by an exempt login.** Each login in `conventional-commits-exempt-authors` is left out,
  and its pull request title has no length limit, though its form is still checked. The list is
  empty by default.

A merge commit is held to the standard like any other. So bring a branch up to date by a rebase,
or by a merge whose message follows it. The message the **Update branch** button writes,
`Merge branch …`, fails. Bots follow the rules people do. Dependabot's settings give it
Conventional Commits titles, but it has no setting for the emoji, so `emoji-exempt-authors` lets
its commits leave the emoji out. Its pull request's title still needs one, since the squash merge
makes that title the commit.

When a pull request holds more than 250 commits, or listing them fails, the job checks nothing,
its title and description included, and fails.

Its summary's heading gives the outcome. ✅ means everything checked passes, ❌ counts the problems,
and ⚠️ means nothing failed but a branch could not be compared or Validation is a table, which
passes. Below it, the summary names the pull request with its head and base, and says whether the
title and the description pass. It counts the commits checked out of those listed, and says why any
were left out. It lists the rules in force and the exempt accounts. A Problems table says where each
problem is, `Title`, `Description` or a linked commit. Any warnings follow, then a collapsed list of
the commits checked, by title.

### Branch Flow

Branch flow checks that the pull request takes a path [How Work Moves][how-work-moves] allows, and
that its head branch is named as [Naming][naming] sets. It reads only the event: the head and base
branches, whether the head is in a fork, the default branch and the pull request's author. It calls
no API.

It follows the long-lived branches Branching Strategy & Workflow names: `Experimental`,
`Development`, `Preview`, `Release` and `Archived`. The default branch is `Experimental` until
development starts, then `Development` until the repository is archived, as
[The Default Branch By Phase][phases] sets, so `Preview` and `Release` never are. Where a repository
makes one the default anyway, it still takes no topic branch, and the error says it is the default.
It does not read `long-lived-branches`, since a list gives neither their order nor their roles. The
first rule that applies, in this order, judges the pull request, and the summary names it:

| Rule           | Applies when                                                      | Passes when                                                                                                                                                                    |
| :------------- | :---------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Archived`     | The base is `Archived`                                            | Never: `Archived` takes no pull requests                                                                                                                                       |
| `back-merge`   | The head is `chore/back-merge-<x>-<y>-<z>` in the same repository | The base is `Development`                                                                                                                                                      |
| `promotion`    | The head is a long-lived branch in the same repository            | It goes one tier up: `Experimental` into `Development` while `Experimental` is the default branch, or `Development` into `Preview` or `Preview` into `Release` while it is not |
| `hotfix`       | The head starts with `hotfix/`                                    | The base is `Release`                                                                                                                                                          |
| `topic branch` | Any other head, a fork's included                                 | The base is the default branch, `Experimental`, or a branch that is not long-lived, such as the topic branch it stacks on. Never `Preview` or `Release`                        |

It checks the names too:

- **A topic or hotfix branch** is named `<type>/<topic>`: a type from `types`, or `hotfix`, then
  lowercase words or digits joined by hyphens.
- **A back-merge branch** is named after the hotfix it brings back, with hyphens for the dots of
  its version: `chore/back-merge-1-4-1` for `v1.4.1`. The name passes whatever `types` holds.
- **A tool's branch** needs only to start with a type from `types` and a `/`, in lowercase. The rest
  holds the dependency's name and version. The tools are the logins in `tool-branch-authors`, which
  holds `dependabot[bot]` by default.
- **No branch**, head or base, takes a long-lived branch's name in other letter case.

Its summary's heading gives ✅ with the head, the base and the rule, or ❌ with the head, the base
and the count of problems. Below it, the summary states the rule in a sentence. It names the head,
marked when it comes from a fork, and the base, marked when it is the default branch. Then come the
rule's name, the tool that named the branch where one did, and each problem.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`, as the table below shows. No job
reads a file from the repository, so no configuration file changes a check.

<!-- generated by tests/doc_blocks.py from pull-request-checks.yml: inputs -->

| Input                                 | Type    | Default                                                                            | Description                                                                                                                                                                                                                                                                                                                                                                                                                                |
| :------------------------------------ | :------ | :--------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `sign-off-exempt-authors`             | string  | Empty                                                                              | Comma-separated logins whose commits are left out. Empty, the default, leaves out none: bots sign off like people.                                                                                                                                                                                                                                                                                                                         |
| `bot-sign-offs`                       | string  | `dependabot[bot]=support@github.com`                                               | Newline-separated 'login=email' pairs: the address a bot's sign-off names where it differs from the bot's commit email. Dependabot signs off as <support@github.com>. Empty for none.                                                                                                                                                                                                                                                      |
| `long-lived-branches`                 | string  | `Experimental, Development, Preview, Release`                                      | Comma-separated branches whose pull requests are promotions. Empty for none. A promotion's commits were checked when they merged, so Sign-off passes it and Conventional commits checks only its title and description. Conventional commits also leaves out any commit already on one of these branches, and so does Sign-off on a back-merge. Branch flow follows the branches Branching Strategy & Workflow names, whatever this lists. |
| `types`                               | string  | `feat, fix, docs, style, refactor, perf, test, build, ci, chore, revert, security` | Comma-separated commit types a title may use, and a topic branch's name may start with. Empty allows none, so every title fails.                                                                                                                                                                                                                                                                                                           |
| `require-scope`                       | boolean | `true`                                                                             | Every title names a scope.                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `require-emoji`                       | boolean | `true`                                                                             | Every title puts one emoji between the colon and the subject.                                                                                                                                                                                                                                                                                                                                                                              |
| `emoji-exempt-authors`                | string  | `dependabot[bot]`                                                                  | Comma-separated logins whose commits may leave out the emoji, because their tool has no setting for it. Their pull request titles still need one, since the squash merge makes that title the commit. Empty for none.                                                                                                                                                                                                                      |
| `max-title-length`                    | number  | `72`                                                                               | The longest a commit title may be, in characters, type, scope and emoji included.                                                                                                                                                                                                                                                                                                                                                          |
| `max-pull-request-title-length`       | number  | `65`                                                                               | The longest a pull request title may be. The squash merge adds ' (#\<number>)', so the title is also held to max-title-length less that suffix, whichever is lower: with the defaults, 65 characters up to pull request 999, and one fewer for each digit past three.                                                                                                                                                                      |
| `require-body`                        | boolean | `true`                                                                             | Every commit, and the pull request's description, has a body.                                                                                                                                                                                                                                                                                                                                                                              |
| `require-validation`                  | boolean | `true`                                                                             | A description with a Validation section lays it out as Pull Requests & Code Reviews sets: a list of one line per check, giving its result, where it ran and the check, and a closing 'Not verified:' line. A description without one is not checked. The table of Check, Result and Ran on that the list replaces passes with a warning until a later release.                                                                             |
| `conventional-commits-exempt-authors` | string  | Empty                                                                              | Comma-separated logins whose commits are left out, and whose pull request titles may be longer. Empty, the default, leaves out none: bots follow the same rules as people, and Dependabot's settings give it Conventional Commits titles. Their titles' form is still checked.                                                                                                                                                             |
| `tool-branch-authors`                 | string  | `dependabot[bot]`                                                                  | Comma-separated logins of tools that name their own branches from a setting, such as Dependabot's pull-request-branch-name. Their branch names must start with '\<type>/' and be in lowercase, as Dependency Management sets, since the rest holds the dependency's name and version. Empty for none.                                                                                                                                      |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from pull-request-checks.yml: outputs -->

It sets no outputs.

<!-- end of generated block -->

---

## 🔐 Permissions

Each job asks only for what the table below shows, and the calling job grants what they ask for.
Sign-off and Conventional commits read the commits through the API, and Branch flow reads only the
event. A run started by a pull request from a fork holds a read-only token, as
[Pull Requests From Forks][forks] sets out, and one Dependabot starts holds what the calling job
grants, as GitHub's [Troubleshooting Dependabot on GitHub Actions][dependabot-actions] explains. No
job writes or uses a secret, so each checks those pull requests as it checks any other.

<!-- generated by tests/doc_blocks.py from pull-request-checks.yml: jobs -->

| Job                  | ID                     | Asks for                                                                                                    |
| :------------------- | :--------------------- | :---------------------------------------------------------------------------------------------------------- |
| Sign-off             | `sign-off`             | `contents: read`: read the repository's commits<br />`pull-requests: read`: list the pull request's commits |
| Conventional commits | `conventional-commits` | `contents: read`: read the repository's commits<br />`pull-requests: read`: list the pull request's commits |
| Branch flow          | `branch-flow`          | Nothing                                                                                                     |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its 🔀 Pull Request caller, at a release's commit, as
[Pinning A Release][pinning] sets out. It needs no input. This is the calling job, and its
name is the first half of each check name, such as `pull-request-checks / Sign-off`. The caller
runs on an edit too, as [Calling The Universal Workflows][calling] sets, so a corrected title or
description is checked again.

<!-- generated by tests/doc_blocks.py from pull-request-checks.yml: calling-job -->

```yaml
jobs:
  pull-request-checks:
    name: pull-request-checks
    permissions:
      contents: read # read the repository's commits
      pull-requests: read # list the pull request's commits
    uses: tannergolden/.github/.github/workflows/pull-request-checks.yml@<release-commit> # <version>
```

In 🔀 Pull Request, add `if: github.event.pull_request.state == 'open'`, so it skips on a closed pull request.

<!-- end of generated block -->

---

## 🧯 Troubleshooting

Sign-off and Conventional commits start an error about a commit, the title or the description with
where it is: `Commit …:` or `Pull request:`. The quotes below leave that out. Fix a commit on
its branch, then push with `--force-with-lease`, as [Fixing A Commit][fixing] sets out. Fix a title
or description by editing the pull request, and its checks run again.

| The run says                                                                                            | Because                                                                                                                                                                                       | Do this                                                                                                                                                                                                                       |
| :------------------------------------------------------------------------------------------------------ | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `has no 'Signed-off-by:'; commit with -s`                                                               | The commit's message has no sign-off                                                                                                                                                          | Add the missing sign-off                                                                                                                                                                                                      |
| `has no 'Signed-off-by:'; merge with --signoff`                                                         | A merge commit's message has no sign-off                                                                                                                                                      | Add the missing sign-off. To merge again, use `git merge --signoff`                                                                                                                                                           |
| `'Signed-off-by:' is not at the end, beside the co-authors: … follows it`                               | A line other than `Co-authored-by:` follows the sign-off, a blank line splits the trailers, or the message is only the sign-off line                                                          | Remove the quoted line if it links an agent's session, which [Co-Authors][co-authors] forbids. Otherwise move the sign-off below it. Remove a blank line among the trailers, and write a title and body above a lone sign-off |
| `its sign-off, '…', is not 'Signed-off-by: Name <email>'`                                               | The last line starts `Signed-off-by:` but is in another form, such as one without its address                                                                                                 | Write it as `Signed-off-by: Name <email>`, with the author's email                                                                                                                                                            |
| `the sign-off names …, not the author's email …`                                                        | The sign-off names an address other than the commit's author email                                                                                                                            | Sign off with the address the commit is authored with. For a bot that signs off with another address, pass its `login=email` in `bot-sign-offs`                                                                               |
| `The bot-sign-offs line '…' holds a comma, but each line is one pair. Write one pair a line.`           | A line of `bot-sign-offs` holds a comma: most likely two pairs, read as one, so the first bot's address takes in the rest                                                                     | Write one `login=email` pair a line                                                                                                                                                                                           |
| `This pull request has … commits; at most 250 can be checked. Split it.`                                | It holds more commits than the API lists, so Sign-off and Conventional commits check nothing                                                                                                  | Split it into smaller pull requests, as [Sizing A Pull Request][sizing] sets out                                                                                                                                              |
| `❌ Sign-off: could not finish` or `❌ Conventional commits: could not finish`                          | Listing the pull request's commits through the API failed on each try, so the job checked nothing                                                                                             | Read gh's message, which the summary quotes, then run the job again                                                                                                                                                           |
| `title is not '<type>(<scope>): <subject>'`                                                             | The title does not take the form at all, such as `fix!(api): …` or a `Merge branch …` commit                                                                                                  | Write the title in the form [The Title][title] sets. Replace a `Merge branch …` commit by rebasing onto the base                                                                                                              |
| `title type '…' is not one of: …`                                                                       | The type is not in `types`                                                                                                                                                                    | Use a type the list names                                                                                                                                                                                                     |
| `title has no scope`                                                                                    | The title names no scope                                                                                                                                                                      | Add a kebab-case scope, such as `(auth)`                                                                                                                                                                                      |
| `title scope '…' is not a kebab-case noun`                                                              | The scope holds a capital, a space or a mark other than a hyphen                                                                                                                              | Write the scope in lowercase words or digits joined by hyphens                                                                                                                                                                |
| `title has no emoji between the colon and the subject`                                                  | The subject's first word is not one emoji, or starts with a symbol that is no emoji, such as `°`                                                                                              | Put one emoji and a space before the subject. On Dependabot's pull request, edit the title: only its commits may leave the emoji out                                                                                          |
| `title has … emoji between the colon and the subject, not one`                                          | The subject's first word holds two or more emoji                                                                                                                                              | Keep one emoji and drop the rest                                                                                                                                                                                              |
| `title has no subject`                                                                                  | Nothing follows the emoji                                                                                                                                                                     | Say what the change does after the emoji                                                                                                                                                                                      |
| `title subject starts with a capital`                                                                   | The subject's first character is a capital                                                                                                                                                    | Start the subject in lowercase                                                                                                                                                                                                |
| `title subject ends with a full stop`                                                                   | The subject ends with `.`                                                                                                                                                                     | Drop the full stop                                                                                                                                                                                                            |
| `title is … characters; the most is …`                                                                  | The title runs past `max-title-length` for a commit, or for the pull request the limit the summary's **Rules** line shows                                                                     | Shorten it. An emoji can count as more than one character, and from pull request 1000 its number takes more room                                                                                                              |
| `marks a breaking change with '!' but has no 'BREAKING CHANGE:' footer`                                 | The title has a `!`, but no footer says what breaks                                                                                                                                           | Add the footer, or drop the `!` if nothing breaks                                                                                                                                                                             |
| `has a 'BREAKING CHANGE:' footer but no '!' before the colon`                                           | A footer marks a break the title does not                                                                                                                                                     | Add the `!` right before the colon, or drop the footer                                                                                                                                                                        |
| `the 'BREAKING CHANGE:' footer is not the first footer`                                                 | Another trailer sits above it in the commit's last paragraph                                                                                                                                  | Move it to the top of the trailers                                                                                                                                                                                            |
| `has a line among its footers that is not 'Key: value'; each footer and trailer must be one line: '…'`  | The last paragraph holds a `BREAKING CHANGE:` footer and a line that is not `Key: value`, such as the rest of a wrapped footer                                                                | Write each footer and trailer on one line, and leave a blank line between the body and the footers                                                                                                                            |
| `writes 'BREAKING-CHANGE:'; the key is 'BREAKING CHANGE:', with a space`                                | The key holds a hyphen                                                                                                                                                                        | Write `BREAKING CHANGE:`, with a space                                                                                                                                                                                        |
| `has no body saying why`                                                                                | The commit holds only a title, or a title and its trailers                                                                                                                                    | Reword it with a body that says why, as [The Body][body] sets out                                                                                                                                                             |
| `the description is empty, and it is the record the squash commit links to`                             | The pull request has no description, or one of only HTML comments, which GitHub hides                                                                                                         | Write one, as [The Title & Body][title-body] sets out                                                                                                                                                                         |
| `the Validation section has no list; add a line for each test file and check you ran, …`                | The Validation section holds no list item and no table                                                                                                                                        | Add a line for each new or changed test file and each check run, as [Validation][validation] sets, such as `- Pass on Head: unit tests`                                                                                       |
| `a Validation item does not read '- <result> on <commits>: <check>'; …`                                 | A top-level list item in the section starts with another word, such as `Passed` or `pass`, opens with `+`, names a commit without backticks or in capitals, or puts no colon before the check | Start it with one of the six words, then `on` and the commit IDs in backticks, joined by a comma and a space, or `on Head`, then a colon, a space and the check                                                               |
| `a Validation item says … but not where it ran; …`                                                      | A `Pass`, `Fail` or `Fixed` item names no commit and not `Head`                                                                                                                               | Add where it ran after the word, such as `Pass on Head:`                                                                                                                                                                      |
| `a Validation item says … and names where it ran; …`                                                    | A `Skipped` or `Not run` item names a commit or `Head`, though it did not run                                                                                                                 | Take out where it ran, and give the check and the reason after the colon, such as `- Not run: Prose lint, it needs a live token`                                                                                              |
| `a Validation item names no check after ': '; …`                                                        | Nothing follows the colon, as in the template's bare item                                                                                                                                     | Name the check after the colon, with any detail after it                                                                                                                                                                      |
| `a Validation item says … with no check or reason; …`                                                   | A `Skipped` or `Not run` item has nothing after its colon                                                                                                                                     | Name the check and say why it did not run                                                                                                                                                                                     |
| `the Validation section holds both a list and a table; …`                                               | The section holds a table and an item in the list's form                                                                                                                                      | Keep the list and take the table out, writing any of its rows the list lacks as items                                                                                                                                         |
| `the Validation table's header is not 'Check \| Result \| Ran on'; name its three columns so: '…'`      | The first table's header names other columns, or puts them in another order                                                                                                                   | Head it `\| Check \| Result \| Ran on \|`                                                                                                                                                                                     |
| `the Validation table has no delimiter row; put '\| --- \| --- \| --- \|' under its header`             | The line under the header is not three cells of hyphens, so it is no table                                                                                                                    | Add the delimiter row under the header                                                                                                                                                                                        |
| `the Validation table has no row; add one for each test file and check you ran`                         | The table ends at its delimiter row                                                                                                                                                           | Add a row for each new or changed test file and each check run                                                                                                                                                                |
| `a Validation row has … cells, not 3; give it a Check, Result and Ran on, …`                            | The row has more or fewer than three cells, often from a `\|` in a cell's text                                                                                                                | Write a `\|` inside a cell with a backslash before it, and give the row three cells                                                                                                                                           |
| `a Validation row leaves … empty; fill in every cell: '…'`                                              | A cell of the row holds nothing, as in the template's empty row                                                                                                                               | Fill in each cell the error names                                                                                                                                                                                             |
| `a Validation row's Result does not start with Pass, Fail, Fixed, Pending, Skipped or Not run, …`       | The Result starts with another word, such as `Passed`, or puts no colon before its detail                                                                                                     | Start it with one of the six words, then a colon, a space and any detail, such as `Pass: 819 tests`                                                                                                                           |
| `a Validation row says … with no reason; give it after ': ': '…'`                                       | A `Skipped` or `Not run` result gives no reason                                                                                                                                               | Say why after the colon, such as `Not run: needs a live token`                                                                                                                                                                |
| `a Validation row's Ran on is neither a commit ID nor 'Head'; name the commit it ran on: '…'`           | The Ran on cell holds something else, such as `latest` or a branch name                                                                                                                       | Name the commit the row ran on, by its ID, or `Head` for a check on the pull request itself                                                                                                                                   |
| `the Validation section is a table, which Pull Requests & Code Reviews replaces with a list …`          | The section is laid out as a table of Check, Result and Ran on, the layout before the list, so the check warns and passes                                                                     | Write each row as an item of the list. The table passes until a later release stops accepting it                                                                                                                              |
| `'Not breaking:' is a list item in Validation; write it as a plain line, …`                             | A `-`, `*`, `+` or number comes before `Not breaking:`                                                                                                                                        | Write it as a line of its own that starts `Not breaking:`                                                                                                                                                                     |
| `the Validation section does not end with a plain 'Not verified:' line; end it with one …`              | Its last line is something else, such as a list item, a line wrapped from the one above, or the template's bare `Not verified:`                                                               | End it with one line that starts `Not verified:`, or `Not verified: nothing.`, close any line-start `<!--` above it with `-->`, as GitHub hides all after an unclosed one, and leave a blank line above any `---` under it    |
| `Could not compare the base with …, so the commits this pull request carries from it are checked too.`  | Comparing the base with that long-lived branch failed, and not because the branch is missing                                                                                                  | Leave it while the check passes. Otherwise run the job again, so the commits that branch holds are left out                                                                                                                   |
| `'…' is not '<type>/<topic>' in lowercase words joined by hyphens, such as feat/sign-in-page`           | The head branch's name breaks the form                                                                                                                                                        | Push the work to a branch named as [Naming][naming] sets, and open the pull request from it. Renaming a pull request's head branch closes it                                                                                  |
| `'…' starts with '…', which is not one of: …`                                                           | The name starts with a type the error does not list                                                                                                                                           | Push the work to a branch with a type the list names, and open the pull request from it                                                                                                                                       |
| `'…' must start with '<type>/' and be in lowercase; set the tool's branch name prefix`                  | A tool in `tool-branch-authors` named the branch without a type, or with a capital                                                                                                            | Set the tool's branch name prefix, as [Dependency Management][dependency-management] sets for Dependabot                                                                                                                      |
| `'…' differs from a long-lived branch's name only in letter case`                                       | The head or the base takes a long-lived branch's name in other letter case                                                                                                                    | Name a topic branch `<type>/<topic>`, and target a long-lived branch by its exact name                                                                                                                                        |
| `a hotfix branch merges into Release, not …`                                                            | A `hotfix/` branch targets a branch other than `Release`                                                                                                                                      | Change the base to `Release`, or move work that can wait to a `<type>/<topic>` branch                                                                                                                                         |
| `a back-merge branch merges into Development, not …`                                                    | A `chore/back-merge-<x>-<y>-<z>` branch of the same repository targets a branch other than `Development`                                                                                      | Change the base to `Development`                                                                                                                                                                                              |
| `a topic branch merges into …, or stacks on another topic branch, never into …`                         | A topic branch targets `Preview` or `Release`, or `Development` while another branch is the default                                                                                           | Change the base to a branch the message names. Put a fix for `Release` that cannot wait for the next promotion on a `hotfix/<topic>` branch. If the default branch is `Preview` or `Release`, make it `Development`           |
| `… does not merge into …: a promotion goes one tier up, and Release comes back into Development only …` | A long-lived branch targets a branch other than the tier above it, such as `Release` targeting `Development`                                                                                  | Change the base to the tier above, as [How Work Moves][how-work-moves] sets out. Bring a hotfix back into `Development` on a `chore/back-merge-<x>-<y>-<z>` branch, as [Hotfixes][hotfixes] sets out                          |
| `Experimental does not merge into Development once it is no longer the default branch: …`               | `Experimental` targets `Development` after development started, when it holds spikes                                                                                                          | Close it. Carry an idea proved on `Experimental` to `Development` on a topic branch cut from `Development`                                                                                                                    |
| `… does not merge into … while Experimental is the default branch: …`                                   | A promotion other than `Experimental` into `Development`, while `Experimental` is the default branch                                                                                          | Close it. When development starts, promote `Experimental` into `Development` first, as [The Default Branch By Phase][phases] sets out                                                                                         |
| `Archived takes no pull requests`                                                                       | The base is `Archived`                                                                                                                                                                        | Close the pull request                                                                                                                                                                                                        |

---

## 🔗 See Also

- [Conventional Commits][conventional]: the form of each title, body and trailer, and the sign-off.
- [Branching Strategy & Workflow][branching]: the long-lived branches, how topic branches are
  named, and the paths work takes between them.
- [Pull Requests & Code Reviews][pull-requests]: the title and description a squash merge makes
  into a commit.
- [Continuous Integration & Delivery][ci]: the checks a merge needs, and what a run for a fork
  holds.
- [Universal Workflows][universal]: how a repository calls and pins this workflow.
- [Dependency Management][dependency-management]: the settings that name Dependabot's branches.
- [Callers](../references/Callers.md): which of this repository's callers run it, and what each
  grants.
- [Documentation](../README.md): every page about what this repository provides.

[conventional]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md
[title]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-the-title
[body]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-the-body
[sign-off]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-sign-off
[co-authors]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#co-authors
[fixing]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-fixing-a-commit
[branching]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md
[how-work-moves]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-how-work-moves
[phases]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-the-default-branch-by-phase
[hotfixes]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#-hotfixes
[naming]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Branching-Strategy-&-Workflow.md#naming
[pull-requests]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md
[sizing]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-sizing-a-pull-request
[title-body]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-the-title--body
[validation]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#validation
[ci]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md
[required-checks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#required-checks
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[calling]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-calling-the-universal-workflows
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[dependency-management]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md#version-updates
[dependabot-actions]: https://docs.github.com/en/code-security/dependabot/troubleshooting-dependabot/troubleshooting-dependabot-on-github-actions

---

<div align="center">

**Every commit signed off, every title in form, every branch on its path.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
