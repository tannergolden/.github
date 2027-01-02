<!-- Fixing a security vulnerability? Stop here and report it privately, as the
[security policy](https://github.com/tannergolden/.github/blob/HEAD/.github/SECURITY.md) says. -->

<!--
The squash merge makes the title alone the commit, which links back here, so this description is
where a later reader finds why: write it for them as much as for the reviewer. A bot's pull
request is laid out in the same sections, so each one asks only for what a person or a bot can
answer.

- Answer every section in the shape its comment gives. Where one does not apply, write "None" and
  say why, rather than deleting it. Two differ. Validation always keeps its list and its last
  line, such as "- Not run: the tests, since only a comment changed" and "Not verified: nothing."
  Footers goes when it holds no line.
- The title follows Conventional Commits: `type(scope): emoji subject`, with a `!` right before
  the colon for a breaking change. It names the change in the labels, the history and the release
  notes, so make it accurate.
- Hold one change, sized and titled as Pull Requests & Code Reviews sets out:
  https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-sizing-a-pull-request
- Open it as a draft until it is ready for review. Reviewers follow the same standard:
  https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-reviewing

Before you ask for review, check that:

- it holds one change, with a commit per task, each titled `type(scope): emoji subject`, with an
  emoji that fits what that commit does rather than one repeated on every commit;
- the whole diff is reviewed and holds no accidental change;
- the checks CI runs pass, and tests cover each change in behavior;
- docs change along with what they describe;
- anything users or callers rely on that it removes, renames, retypes or tightens is marked
  breaking, with a `!` and a `BREAKING CHANGE:` footer;
- no secret or private data is in the diff, the history or the evidence;
- every commit shows as Verified on GitHub, and is signed off by its author, never by an AI;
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
   then what it does and why. Where a commit does several things, give each a nested bullet. In a
   promotion, give no bullet to the merge commit of an earlier promotion or back-merge: its commits
   have their own. Name it under "Left out:" and count bullets, not commits.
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

<!-- How you know it works, in this shape, as Pull Requests & Code Reviews sets out, so a person, a
bot or a script can write it and a script can read it back:
https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#validation

1. A sentence or two on what the evidence shows, such as "The new tests fail on `Development` and
   pass here, and every check passed on the commit that will merge."
2. A list below, one short line for each new or changed test file and each check run: a test
   file by its path and what it pins down, a check by its name, never "all checks". Each line
   reads `- <result> on <commits>: <check>`, such as
   "- Pass on `1a2b3c4`, `5d6e7f8`: unit tests, 819 tests" or
   "- Not run: Prose lint, it needs a live token". The fixed parts come first, so the check's own
   words are never taken for the commits. Conventional commits checks each line.
   - The result comes first, one of six words: Pass, Fail, Fixed (it fails without the change and
     passes with it, and you saw both), Pending (not finished, so the checks list shows the
     result), Skipped or Not run. A bug fix's test reads "Fixed".
   - Then where it ran: "on" and each commit it ran on, by the first 7 characters of its ID in
     backticks, joined by a comma and a space, the commit that will merge among them, or "on Head"
     for a check that runs on the pull request itself. Pass, Fail and Fixed say where they ran,
     and Pending may. Skipped and Not run name no commit, and give the reason after the check.
   - The check comes last, after a colon and a space, with any short detail. Put longer detail on
     the lines under it, indented two spaces, such as a <details> block; they belong to the line
     above.
3. Where tests alone do not show it, after the list: numbered steps a reviewer can follow and
   what each shows, a dry run and what it printed, or screenshots and clips described for anyone
   who can't see them, with secrets and private data removed.
4. A line of its own, never a list item, that starts "Not breaking:" and gives the reason, where
   the breaking-change check asks for one.
5. Last, a line of its own that starts "Not verified:", naming what nobody checked and why, or
   "Not verified: nothing." -->

- Pass on Head:

Not verified:

## 💥 Risk & Rollback

<!-- What could go wrong and what to do if it does, as bullets in this order, as Pull Requests &
Code Reviews sets out:
https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#risk--rollback

1. Who it reaches, and when it takes effect: on merge, at the next release, or on a workflow's
   next run. A shared workflow or default reaches every repository that calls or inherits it.
2. What could break, and the sign that it did, such as a red check or a missing label. Call out
   any change to dependencies, sign-in, permissions, workflows, or code that handles secrets or
   private data.
3. Each step after it merges, such as a setting, a migration or a run, and who does it, or
   "No step after it merges."
4. How to undo it: whether a revert is enough, and if not, what a revert leaves behind, such as a
   setting, a label, a release or a message, and how to put each back.

Last, a line of its own that starts "Users must change:" and says what the people and repositories
that use this must change because of it, or "nothing". Anything else is a breaking change, and needs
its marks as well. The Semver label check reads this line once there is a full release, where the
change ships something. -->

Users must change:

## 🧾 Footers

<!-- One line each, in this order, with no blank line between them. GitHub closes each issue
named in `Closes:` once this merges into the default branch, and a `BREAKING CHANGE:` line marks
the pull request as breaking. Leave out any that does not apply:

- `BREAKING CHANGE: <what breaks, and what a user does about it>`
- `Refs: #<issue it relates to>`
- `Closes: #<issue it finishes>`
- `Co-Authored-By: <name> <address>`, one for each person or AI that shaped a commit
- `Signed-off-by: <your name> <your no-reply address>`, always, above or below the co-authors

Conventional Commits sets out each one:
https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Conventional-Commits.md#-footers--trailers
-->
