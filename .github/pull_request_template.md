<!-- Fixing a security vulnerability? Stop here and report it privately, as the
[security policy](https://github.com/tannergolden/.github/blob/HEAD/.github/SECURITY.md) says. -->

<!--
The squash merge makes the title alone the commit, which links back here, so this description is
where a later reader finds why: write it for them as much as for the reviewer. A bot's pull
request is laid out in the same sections, so each one asks only for what a person or a bot can
answer.

- Answer every section in prose. Where one does not apply, write "None" and say why, rather than
  deleting it. Footers is the one exception: delete it when it holds no line.
- The title follows Conventional Commits: `type(scope): emoji subject`, with a `!` right before
  the colon for a breaking change. It names the change in the labels, the history and the release
  notes, so make it accurate.
- Hold one change, sized and titled as Pull Requests & Code Reviews sets out:
  https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-sizing-a-pull-request
- Open it as a draft until it is ready for review. Reviewers follow the same standard:
  https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-reviewing

Before you ask for review, check that:

- it holds one change, with a commit per task, each titled `type(scope): emoji subject`;
- the whole diff is reviewed and holds no accidental change;
- the checks CI runs pass, and tests cover each change in behavior;
- docs change along with what they describe;
- anything users or callers rely on that it removes, renames, retypes or tightens is marked
  breaking, with a `!` and a `BREAKING CHANGE:` footer;
- no secret or private data is in the diff, the history or the evidence;
- every commit is signed off by its author, never by an AI;
- each AI that shaped a commit is credited in that commit's `Co-Authored-By:` line and in
  Footers, and where the repository has an `AGENTS.md`, the work followed it.

Before you merge, read the title as the commit it becomes.
-->

## 📝 Summary

<!-- What changed and why, in this shape, as Pull Requests & Code Reviews sets out:
https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#the-summary

1. One paragraph on why: the problem as a chain of cause and effect, the decision it leads to and
   what changes as a result. End it by counting the commits, such as "Three commits:".
2. One bullet per commit, in the order they land: the commit's emoji and its `type(scope)` as code,
   then what it does and why. Where a commit does several things, give each a nested bullet.
3. In the bullet of the commit to read first, say where to start: the file, and where in it.
4. A closing line that starts "Left out:", naming what the change leaves alone on purpose and why,
   or "Left out: nothing."

Write it in full detail, so a reviewer who reads only the Summary could predict the diff: name each
file by its path and each workflow, job, script, input or setting as code; say what fails, warns
and passes, case by case; give the reason for each choice a reviewer could question; say how it
behaves at the edges; and name each doc it changes, by title and section.

Put the context here rather than behind a link, which a later reader may find broken or closed to
them. -->

## 🔗 Linked Work

<!-- The issue or discussion where this change was agreed, and any pull request it builds on or
needs first. Name each issue it closes in Footers, so GitHub closes it. -->

## ✅ Validation

<!-- How you know it works: what each new or changed test pins down, the steps a reviewer can
follow to see it work, and screenshots, clips or logs of a visible change, each described for
anyone who can't see it, with secrets and private data removed. A bug fix brings a test that
fails without it. -->

## 💥 Risk & Rollback

<!-- Who or what it changes, and what could break. Call out any change to dependencies, sign-in,
permissions, workflows, or code that handles secrets or private data. Name any step it needs
after merging, such as a migration, a setting or a flag, and how to undo it. -->

## 🧾 Footers

<!-- One line each, in this order, with no blank line between them. GitHub closes each issue
named in `Closes:` once this merges into the default branch, and a `BREAKING CHANGE:` line marks
the pull request as breaking. Leave out any that does not apply:

- `BREAKING CHANGE: <what breaks, and what a user does about it>`
- `Refs: #<issue it relates to>`
- `Closes: #<issue it finishes>`
- `Co-Authored-By: <name> <address>`, one for each person or AI that shaped a commit
- `Signed-off-by: <your name> <your no-reply address>`, always, as the last line

Conventional Commits sets out each one:
https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-footers--trailers
-->
