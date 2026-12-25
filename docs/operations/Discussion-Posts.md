<!--
title: '📣 DISCUSSION POSTS'
description: 'How the Discussion Posts workflow announces each release, points a question asked as an issue to Q&A, sums up the month and closes the posts that are done: the form each post fills, what it adds and links, what its summary shows, and how to fix a warning or a failure. Read it when you meet one of its posts or comments, when a run warns or fails, or before you call or change the workflow.'
type: reference
keywords: [announcements, release announcement, monthly summary, question label, q&a, discussion category forms, discussion template, closing discussions]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📣 DISCUSSION POSTS

<a name="top"></a>

**Announces releases, points questions to Q&A, sums up the month, and closes what is done.**

_Each post adds what readers can't find elsewhere, and links the rest._

</div>

---

## 💡 What It Does

Discussion Posts, [`discussion-posts.yml`](../../.github/workflows/discussion-posts.yml), posts to a
repository's discussions what its own activity calls for. It closes each post it made once that
post has served its purpose, so the forum keeps up without anyone copying news into it. Its job,
Discussion posts, acts on the event that starts it:

- **A published release**, but not a pre-release, gets a post in Announcements, as
  [Cutting A Release][cutting] sets for publishing.
- **An issue that takes the question label** gets a comment pointing its author to Q&A, then
  closes, as [Repository Labels][question] sets for that label.
- **The daily schedule** sums up the month before in General during the first week of a month, and
  closes each automated post that is done.

[Repository Settings][features] turns Discussions on in every repository, so each runs its own
forum, and these posts keep it current. The job's events match no group's, so it has a file of its
own. Each event's caller calls it, as [Grouping Shared Jobs By Event][grouping] sets out.

In this repository, these callers call it, each from a calling job named `discussion-posts`, and
none passes an input, as [Callers](../references/Callers.md) shows:

- **⏰ Schedule**, on the daily schedule at 12:41 pm UTC, and when a person runs it by hand.
- **💬 Issue Labeled**, on each issue labeled.
- **🏷️ Release Tag**, on each version tag pushed and each release published, after its `release`
  job.

---

## 🔧 The Jobs

### Discussion Posts

The job runs [`discussion-posts.py`](../../.github/scripts/discussion-posts.py), the script beside
the workflow, from the workflow's own commit, which GitHub names in `job.workflow_sha`. It checks
out only `.github/scripts` at that commit, so a caller pinned to a release runs that release's
script. The script then picks the work from the event:

| Event                             | What the job does                                                                       |
| :-------------------------------- | :-------------------------------------------------------------------------------------- |
| `release`                         | Posts the release in Announcements, unless it is a draft or a pre-release               |
| `push` of a tag                   | The same, when the Release workflow published the tag's release at once                 |
| `issues`, action `labeled`        | Points the issue to Q&A and closes it, when the label is the one `question-label` names |
| `schedule` or `workflow_dispatch` | Sums up the month before in a month's first week, then closes the posts that are done   |
| Any other                         | Nothing, and the run's summary says `This event calls for no post.`                     |

Each post fills in its category's discussion form, read at run time, as GitHub lays out a form a
person submits:

- **The form** is the repository's own `.github/DISCUSSION_TEMPLATE/<slug>.yml` on its default
  branch, or else the same file in its owner's `.github` repository. A form in the repository the
  workflow comes from is read at the workflow's commit instead. So a caller pinned to a release
  gets the forms that match its script. This repository's posts use
  [`announcements.yml`](../../.github/DISCUSSION_TEMPLATE/announcements.yml) and
  [`general.yml`](../../.github/DISCUSSION_TEMPLATE/general.yml), read at the workflow's commit.
- **Fields match by id**, such as `urgency`, so a form can reword or reorder its fields, or add
  optional ones, and the posts follow. The body shows each field in the form's order under its
  label, with `_No response_` where one is empty.
- **A dropdown** takes the option the post wants. Where the form lacks it, the post takes
  `Something else`, with a warning, or else the form's default option.
- **A checkbox list** has every required box ticked, as GitHub submits a form only once those are.
  A post holds only what the repository already shows, so it adds nothing private. The job ticks
  an optional box only when it makes that promise true itself. So the box about checking an AI
  tool's work stays empty.
- **The form's title prefix and labels** carry over: the prefix leads the post's title, and a post
  the job starts takes the labels. A label the repository lacks is left off, with a warning. Only
  a 404 means it lacks one: any other error reading a label fails the run.
- **A required field with nothing to fill it** skips the post, with a warning that names the field.
  So does a required dropdown that offers neither the option the post wants nor `Something else`,
  and sets no default.

No post uses the Ideas or Q&A form: the job points a question to Q&A, and its author asks it there.

**On a published release**, the job posts in Announcements, the category `announcements-category`
names, as the form's `A release`. A pre-release gets no post, since a candidate is not announced, as
[Cutting A Release][cutting] sets out, and the summary says
`It is a pre-release, which gets no announcement.` A draft gets no post until it is published, which
starts the run that posts it, and the summary says
`It is a draft, which gets no announcement until it is published.` The post covers the pull requests
merged since the previous published release that is not a pre-release. A promotion or a back-merge,
labeled `type: release`, is no change of its own. Each commit it brings counts where the previous
release does not hold it. One that was squashed by mistake stands for the pull requests it carries,
which the job finds from its commits.

A first release has no release before it, so the job reads the commits up to its tag, up to five
pages of 100. Where the history runs on past them, or a later page fails to read, the post says it
holds at least what it counted. Where the first page fails, the run does too, rather than post a
release with no change in it. GitHub lists at most 300 of the files a comparison changes, so a
release with 300 says `at least 300 files changed`, and leaves out the lines added and removed.

A pull request breaks compatibility when it carries `semver: major`, has a `!` before its title's
colon, or has a breaking-change footer in its description. A commit that no pull request merged does
by the `!` or the footer of its own message. The job reads a description as
[Pull Request Checks](../distribution/Pull-Request-Checks.md#conventional-commits) does, so a footer
or a heading in an HTML comment or a code fence counts for nothing. A pull request deprecates
something when it carries `type: deprecation`, and closes or hardens something when it carries
`type: security`. These are the names
[Pull Request Triage](../distribution/Pull-Request-Triage.md#type-and-semver-labels) gives by
default and the release notes group by, and no input changes them. So where a repository's
`type-labels` pairs `security` with another label, the post gives a pull request with that label no
security urgency, highlight, section, line on who it affects or step.

A first release breaks nothing and leaves nobody exposed, since no one held a release before it. So
its post asks nobody to act over either, and each change counts in its group alone.

A later release fixes a vulnerability when one of its commits merged an advisory's temporary private
fork, or when its notes name an advisory, such as `GHSA-xxxx-xxxx-xxxx`. The post then says so in
place of the softer words for `type: security`. A line GitHub generates in the notes names none,
since a pull request's title may mention an advisory the release does not fix. So name the advisory
in your own words before you publish the release, and only where the release fixes it.

The post counts what no pull request shows where it tells readers of it: a breaking commit, or the
merge of an advisory's fork. The opening gives those as
`<number> changes no pull request here shows`. The title counts each such merge as a security fix,
or as a breaking change where it breaks something.

A change taken back before the release counts too, until its pull request is edited as
[Choosing The Version](../distribution/Versioning-&-Rollout.md#-choosing-the-version) sets out. If
the post is out by then, edit it, or delete it and run the job again, which posts it anew.

The post fills each field of the form by its id:

| Field          | What the release post puts there                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| :------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `kind`         | `A release`                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `version`      | The release's tag                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `date`         | `Now: it was published on <date>.`                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `announcement` | What it holds, by kind of change, leading with what breaks, a vulnerability it fixes or its security changes, and what it deprecates. Then the days since the release before, the pull requests and people behind it, the commits and lines changed, and the files to download. Then a section on each breaking change, security fix and deprecation, with its pull request's lead. It lists every change only when the release has no notes, and thanks each contributor but the owner |
| `impact`       | Who it affects: everyone on an earlier version once they update. Then what a breaking change, a vulnerability or a security change means for them, or that nothing in it changes how existing use works. A first release, or one that holds a revert, makes no promise that existing use stays the same. A breaking pull request adds the points of its Risk & Rollback section meant for readers                                                                                       |
| `urgency`      | `Action is required` for a breaking pull request, a breaking commit no pull request merged, or a breaking-change footer in a commit message or a description, `Action is recommended` for a vulnerability fixed, a security change or a deprecation, and `No action is needed` otherwise                                                                                                                                                                                                |
| `action`       | What to do before updating: each breaking-change footer, and each breaking change without one, with where to read what to change. Then, each on its own, the vulnerability to update for or each security change to read, and what to move off before the next major release. Otherwise, that nothing is needed                                                                                                                                                                         |
| `links`        | The release, and its notes where it has some. Then every change since the release before, or every commit for a first release, and each file to download with its size. Then `Questions about this release, or trouble updating?`, which asks readers to reply there                                                                                                                                                                                                                    |
| `checklist`    | The required box, and the box that says the post names who is affected                                                                                                                                                                                                                                                                                                                                                                                                                  |

The title names the release and up to two kinds of change, in this order: breaking changes, security
fixes, features and fixes, then the other groups readers notice, which the monthly summary below
lists. It reads `<emoji> <name> released: <kinds>`, with 💥 for a breaking change, 🔒 for a security
fix and 🚀 otherwise. A release whose changes are all upkeep reads `upkeep only` in their place, and
one that holds no change ends at `released`.

A person who publishes a release can link a discussion to it. The job then fills in that
discussion, its title included, rather than start a second. Where GitHub refuses the job's token the
edit, the job posts the release post as a reply under it, without the form's checkboxes, and only
once: a run that repeats finds the reply among the discussion's 100 oldest or 100 newest comments.

**On a pushed tag**, the job posts the tag's release the same way, when the
[Release](../distribution/Release.md) workflow published it at once. A release that run's
token publishes starts no run of its own, so the 🏷️ Release Tag caller calls this job after its
`release` job. A tag with a pre-release part, such as `v1.0.0-rc.4`, gets no post, and the summary
says `It is a pre-release, which gets no announcement.` Any other tag whose release is missing or
still a draft gets no post yet, and the summary says
`No published release was found for it, so its post waits for one.` Publishing the draft then
starts the run that posts it. Only a 404 means the release is not out yet. Any other error reading
it fails the run, so a published release is never left unannounced.

Each post, reply and question comment ends with a hidden marker,
`<!-- discussion-posts: <kind> <key> -->`, whose key is the tag, the issue's number or the month. A
run that repeats finds it among the category's discussions, which it reads 100 at a time from the
newest until it finds the marker or reaches the oldest, so nothing is posted twice. It leaves a
summary, a reply or a comment as it is, and a release post that is up to date. Publishing a full
release starts two runs, so the second finds the first one's post and changes nothing. A box someone
ticked in the post since counts as no change. Where the release holds something else by then, the
job tries to edit its post. GitHub can refuse the workflow's token that edit, even of its own post.
The run then warns, and the post stays as it was.

A marker counts only in what the job's own account wrote, or in the discussion a release links to.
So a copy someone else pastes stands in for nothing, and never closes as an automated post. One in
text the post copies is broken, so it names no post either.

**On an issue that takes the label `question-label` names**, in any letter case, the job points it
to Q&A, which `questions-category` names, and closes it as not planned. It reads the issue again
first, and leaves alone one that has closed or lost the label since. Its comment opens
`Thanks for asking.`, links the category, and says `This issue closes as not planned.` It copies
nothing from the issue. The job starts no discussion for the question. The asker does, so they can
mark the reply that answers them, which only a discussion's author or a maintainer can.

- **Any other label**, a closed issue, or a pull request calls for nothing.
- **Without the Q&A category**, the issue stays open, and the summary lists the question as
  skipped.
- **A run that repeats**, such as a re-run after the close failed, finds its comment by its marker.
  It closes the issue without a second one.

**On the daily schedule**, or when a person runs ⏰ Schedule by hand, the job sums up the month
before. Then it closes the posts that are done.

The first run of a month that finds no summary yet, up to the 7th in UTC, posts one in General, the
category `general-category` names. The later days make up for a run GitHub dropped or that failed,
and on any other day the summary says `No monthly summary is due`. Every caller gets the summary,
since the `posts` input can't leave it out. The job reads what the month brought: pull requests
merged into the default branch, leaving out promotions, issues opened and closed, and full releases
published. So it counts neither a hotfix nor what merged into `Experimental` before `Development`
was the default branch.

A month with nothing in it gets no summary, and the run says
`Nothing happened in <month>, so there is no summary.` Nor does a month with no release, no change
in a group readers notice and nobody but the owner and bots taking part. The groups readers notice
are features, fixes, security, performance, accessibility, deprecations, reverts and changes in no
group. Docs, refactors, tests, build and CI, style and chores are upkeep.

The summary fills only the General form's fields that fit a report: `kind`, as
`A general discussion`, then `message` and `links`. It leaves out the rest, such as an event's date
and place and the promises the form asks of a person. Its title gives the month with its releases
and changes, and its message holds:

- **In numbers**: the month beside the one before, from releases and changes merged to commits and
  discussions started.
- **Releases**: each full release published that month. A pre-release is left out, as it gets no
  post. In a month with none, a line after Coming up names the latest full release, if there is one.
- **Changes merged**: each change by group, with its author and day. The groups follow the release
  notes' order, so a change labeled both `type: bug` and `type: accessibility` shows under
  Accessibility, as it does there. Merged is not released, so it names the month's releases that
  may hold some, and says the rest ship in a later release.
- **Issues**: what the closed ones were closed as, and how many of those opened are still open.
- **Most discussed**: up to three issues or pull requests updated that month with the most
  comments in all.
- **People**: thanks to each person but the owner whose change merged or who opened an issue. Delete
  spam rather than close it, since a closed issue still counts here and its author is thanked.
- **Coming up**: the open pull requests, listing up to five, and up to five open milestones.
- **How to take part**: up to five open issues labeled with one of `help-labels`, and a link to
  every issue labeled with the first. With `help-labels` empty, the summary leaves it out.

Its `links` lead to the month's merged changes, issues opened and closed, discussions started and
releases. Once posted, the summary closes each earlier summary still open, even when `posts` leaves
out `close`, after a note that opens `The summary for <month> is up, so this one is closing` and
links the summary that takes over. A later run that finds the summary posted already closes any
earlier one still open the same way, such as one left open by a run that stopped before closing it.

Then, unless `posts` leaves out `close`, the job closes each automated post that is done. A release
post or a summary closes as outdated after `close-after-days` quiet days, with no comment or reply.
With 0, each closes at the next daily run, and with a number below 0, none closes for being quiet. A
note goes up first, which says `This <what> has had no new comments or replies for <days>`. The
quiet days count from the post's start, its chosen answer, or its newest comment or reply. For
those, the job reads the post's ten newest comments and the newest reply under each. It closes only
posts its own account wrote, and a release's linked discussion that the release post filled in. It
finds them among the open discussions, which it reads 100 at a time, up to 1,000, as it does to find
the summaries a later one takes over from. With more open, it warns that it read only 1,000, and a
post among the rest stays open.

Each group in a post has a heading of its own, so a screen reader can move between them, and each
link has a name.

Each post adds what readers can't get where the facts already live, and links the rest. It gives
the gist of a pull request, never a copy of its description, its diff or the release notes:

- **A pull request's lead** is the first paragraph of its Summary section, or else of its
  description. It drops sentences about how the pull request was made, such as its commits or the AI
  that helped. It also drops a note on what the pull request leaves out, and ends at its first line
  of HTML.
- **A breaking pull request's Risk & Rollback points** reach `impact`, without those for
  maintainers. These are how to roll back, where the change reaches on merge, and any step after the
  merge. A description that Bot pull requests laid out adds no points.
- **The release notes** stay on the release page, which the post links. The post lists every change
  only when the release has no notes.
- **A person** shows as a link to their profile, not a mention. A bot, such as `dependabot[bot]`,
  has no profile at its name, so it shows by name, without a link.
- **A title**, of an issue, a pull request or a milestone, shows with its Markdown and each web
  address escaped, so it can't add a link, an image or a tag.
- **Text the post copies**, a lead, a Risk & Rollback point or a breaking-change footer, keeps its
  Markdown, but an HTML tag in it shows as text, outside code.
- **A mention** in a title or in copied text gets a zero-width space after its `@`, so nobody is
  notified. An `@` after a letter or a digit, as in an email address, starts no mention, so it
  stays as it is.
- **Code and addresses** in copied text stay as written, so a command or a link still works when
  copied: code spans, fenced code blocks, the address of a link or an image, and web addresses.
  GitHub finds no mention in them. Where GitHub might read one as text, such as a code span that
  may end on a later line, its mentions get the space too.

A post warns rather than fails when the repository lacks its category, its form or a label the form
names. So does a post whose form lacks a dropdown option it wants, or asks for what the job can't
give, and a release post GitHub refuses to edit. The run fails when a call it needs fails, or the
script stops on an error. A call for a detail, such as a count or the open pull requests in the
monthly summary, leaves that detail out instead. It also fails when the script can't start, such as
on an unknown post in `posts`. Its summary then says what the run did before it stopped. When a
close fails after its note or comment, the summary says the item is still open.

Its run summary's heading gives the outcome:

- ✅ with what the run posted, filled in, replied on, pointed or closed.
- ⚠️ with that, and the posts it skipped or the warnings it gave.
- ➖ with `nothing to post or close`.
- ❌ with `could not finish`.

A sentence below says what started the run, and why any part had nothing to do. Facts follow: the
**Event**, the **Posts** the run could make, and **Close after** on a scheduled or by-hand run that
closes posts. The **Forms** it read show each with its repository and the commit or branch. Sections
list the **Changes**, each linked to its discussion or issue, the posts **Skipped** and why, and the
**Warnings**. A list stops at 50, then says `…and <n> more, listed in the log.`, and the log holds
every one. Text from GitHub, such as a label, a category's name or an error, shows as code or with
its Markdown escaped. So it can't add a link, a tag or a mention. In the log, each warning and error
escapes its line breaks, so such text stays on its line and can't run a workflow command.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`. The discussion forms shape each
post instead of an input: the repository's own, or else its owner's, as
[Discussion Posts](#discussion-posts) sets out.

<!-- generated by tests/doc_blocks.py from discussion-posts.yml: inputs -->

| Input                    | Type   | Default                        | Description                                                                                                                                                              |
| :----------------------- | :----- | :----------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `posts`                  | string | Empty                          | Comma-separated posts to make: release, question and close. Empty makes all of them. The monthly summary is always made, whatever this lists; naming summary is allowed. |
| `announcements-category` | string | `announcements`                | The slug of the category for release posts.                                                                                                                              |
| `general-category`       | string | `general`                      | The slug of the category for the monthly summary.                                                                                                                        |
| `questions-category`     | string | `q-a`                          | The slug of the category a question asked as an issue is pointed to.                                                                                                     |
| `help-labels`            | string | `help wanted,good first issue` | Comma-separated labels of the issues the monthly summary lists as wanting a hand. Empty for none.                                                                        |
| `question-label`         | string | `question`                     | The label that points an issue's author to Q&A and closes the issue. Empty for none.                                                                                     |
| `close-after-days`       | number | `30`                           | Days with no new comment or reply before a release post or a monthly summary closes. 0 closes each at the next daily run, and a number below 0 closes none.              |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from discussion-posts.yml: outputs -->

It sets no outputs.

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows. The calling job grants the same, even where an
event leaves one unused, as [Callers](../references/Callers.md) notes beside each. The workflow
grants nothing by default and uses no secret. The script reaches GitHub through `gh` with the job's
token, and the checkout keeps no credentials. Its callers run it on releases, tags, labeled issues
and the schedule, never on a pull request, and on one it would post nothing. So it never meets the
read-only token of a run that a fork starts, as [Coping With Every Repository][coping] sets out.

<!-- generated by tests/doc_blocks.py from discussion-posts.yml: jobs -->

| Job              | ID                 | Asks for                                                                                                                                                                                                                                                                                                                        |
| :--------------- | :----------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Discussion posts | `discussion-posts` | `contents: read`: read the forms, the releases and the commits they hold<br />`discussions: write`: start, fill in, comment on and close the posts<br />`issues: write`: point a question's author to Q&A, and close the issue<br />`pull-requests: read`: read the labels and description of each pull request a release holds |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its ⏰ Schedule, 💬 Issue Labeled and 🏷️ Release Tag callers. Each calls
it at a release's version tag, as [Pinning A Release][pinning] sets out. It needs no input. In
🏷️ Release Tag, the calling job needs the `release` job, so a release that job publishes at once is
announced from the tag push. This is the calling job, and its name is the first half of the job's
name in a run, `discussion-posts / Discussion posts`:

<!-- generated by tests/doc_blocks.py from discussion-posts.yml: calling-job -->

```yaml
jobs:
  discussion-posts:
    name: discussion-posts
    permissions:
      contents: read # read the forms, the releases and the commits they hold
      discussions: write # start, fill in, comment on and close the posts
      issues: write # point a question's author to Q&A, and close the issue
      pull-requests: read # read the labels and description of each pull request a release holds
    uses: tannergolden/.github/.github/workflows/discussion-posts.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                                                                              | Because                                                                                                                                                                                                                                                                                        | Do this                                                                                                                                                                                                                                                                                                                          |
| :------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GitHub did not name the repository and commit this workflow runs from.`                                                                                                  | `job.workflow_repository` or `job.workflow_sha` came empty, so the job stopped rather than run a script from another place                                                                                                                                                                     | Run the job again. On GitHub Enterprise Server, check that its version sets both                                                                                                                                                                                                                                                 |
| `Finding the commit this workflow runs from failed, so the script did not run, and nothing was posted or closed.`                                                         | The first step stopped, on the error above                                                                                                                                                                                                                                                     | Do what the row above says                                                                                                                                                                                                                                                                                                       |
| `Checking out the script from <repository> at <commit> failed, so nothing was posted or closed.`                                                                          | Checking out `.github/scripts` at the workflow's commit failed                                                                                                                                                                                                                                 | Read the checkout step's log, then re-run the job                                                                                                                                                                                                                                                                                |
| `It could not start: <error>. Nothing was posted or closed.`                                                                                                              | The script stopped before it read anything, such as on `Unknown posts: <names>`, when `posts` names a post the job does not make                                                                                                                                                               | Pass `posts` only the posts its description names, or leave it empty                                                                                                                                                                                                                                                             |
| `The call <call> failed: <error>.`, with `<call> failed: <error>` in the log                                                                                              | A call failed, and the summary and the log name it and quote its error. A request to GitHub shows by its method and path, such as `gh api GET repos/<owner>/<repo>/releases/<id>`, and yq reading a form by its command. On a pushed tag, any answer about its release but a 404 stops the run | Fix what the error names, such as a form yq can't read, then re-run the job. A run that repeats posts nothing twice                                                                                                                                                                                                              |
| `A GraphQL call failed: <error>.`, in the summary and the log                                                                                                             | GitHub's GraphQL API answered a read or a change with an error, which the summary quotes                                                                                                                                                                                                       | Fix what the error names, then re-run the job                                                                                                                                                                                                                                                                                    |
| `It stopped on <error>: <detail>. The log has the traceback.`, with `It stopped on <error>: <detail>` in the log                                                          | The script stopped on an error it does not expect                                                                                                                                                                                                                                              | Read the traceback in the step's log. A fix to the script reaches a repository with the release its pins move to, as [Versioning & Rollout](../distribution/Versioning-&-Rollout.md) sets out                                                                                                                                    |
| `<repository> has no discussion category <slug>, so nothing is posted to it.`, or `the repository has no discussion category <slug>` in the summary                       | The repository has no category with the slug the post's category input names, so the post is skipped. A question's issue stays open                                                                                                                                                            | Check that Discussions is on, as [Features][features] sets, and that the category exists. Then re-run the job, which makes the post. It makes a monthly summary only in a month's first seven days. Or pass the slug of the category to use, which counts from the next event, since a re-run keeps the caller it first ran with |
| `No form for the <slug> category, so nothing is posted to it.`, or `there is no form for the <slug> category` in the summary                                              | Neither the repository nor its owner's `.github` repository holds `.github/DISCUSSION_TEMPLATE/<slug>.yml`                                                                                                                                                                                     | Add the form to the repository, then re-run the job, which makes the post. It makes a monthly summary only in a month's first seven days. For every repository without one, add it to the owner's `.github` repository, where it works only from the release the caller's pin moves to                                           |
| `Skipped the <post> post <key>: the <slug> form requires <fields>.`, or `form requires fields the workflow has nothing for: <fields>` in the summary                      | The form requires a field the job has nothing for, or a dropdown option it can't pick                                                                                                                                                                                                          | Make the field optional, or give it a value the post can keep: prefilled text, or a default option in a dropdown the repository added. In a dropdown the post fills, put back the option it wants. Then re-run the job. A fix in the owner's `.github` works only from the release the caller's pin moves to                     |
| `No <label> option matches <value>; using <option>.`, or `The field <label> of the <slug> form has no option <value>, so the post chose <option>.` in the summary         | A dropdown lacks the option the post wants, such as `A release`, so the post took `Something else`                                                                                                                                                                                             | Put the option back in the form's dropdown, worded as the summary quotes it                                                                                                                                                                                                                                                      |
| `The form's label <label> does not exist, so the post goes without it.`, or `The form's label <label> does not exist here, so the post went without it.` in the summary   | The form's `labels` names a label the repository lacks                                                                                                                                                                                                                                         | Create the label in the repository, and put it on this post by hand, since a re-run adds no label. Or take it out of the form                                                                                                                                                                                                    |
| `GitHub refused to edit the release post <tag>, so it stays as it was.`                                                                                                   | The release changed after its post went up, such as when a pull request it holds took another title or label, and GitHub refused the workflow's token the edit                                                                                                                                 | Edit the post by hand, or delete it and re-run the job, which posts it anew                                                                                                                                                                                                                                                      |
| `Commented on <issue> to point it to <category>, but it is still open.`                                                                                                   | The comment went up, then closing the issue failed, and the run stopped                                                                                                                                                                                                                        | Re-run the job: it finds its comment, and closes the issue without a second one                                                                                                                                                                                                                                                  |
| `Commented on <post> that it closes as <reason>, but it is still open: <why>.`                                                                                            | The note went up, then closing the post failed. The note counts as activity, so the post waits `close-after-days` days again                                                                                                                                                                   | Close the post by hand, or leave it for a later run                                                                                                                                                                                                                                                                              |
| `More than 1,000 discussions are open, and the run reads only 1,000, so any of its posts among the rest stays open.`, or the same with `read` and `stayed` in the summary | The job reads up to 1,000 open discussions, 100 at a time, to find its release posts and summaries, and more are open. One of them among the rest is not closed when it goes quiet, nor when a later summary takes over from it                                                                | Close the discussions that are done until 1,000 or fewer are open. Until then, close a quiet release post or summary by hand                                                                                                                                                                                                     |

---

## 🔗 See Also

- [Releases & Versioning][releases]: cutting a release, and the discussion that publishing it
  starts.
- [Repository Settings][repository-settings]: Discussions on in every repository, and the forum
  each runs.
- [Repository Labels][repository-labels]: the `question` label, and what to do with an issue that
  carries it.
- [Universal Workflows][universal]: how a repository calls and pins this workflow.
- [Versioning & Rollout](../distribution/Versioning-&-Rollout.md): how this repository cuts the
  releases its posts announce.
- [Callers](../references/Callers.md): which of this repository's callers run it, and what each
  grants.
- [Documentation](../README.md): every page about what this repository provides.

[releases]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md
[cutting]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Releases-&-Versioning.md#-cutting-a-release
[repository-settings]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md
[features]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md#-features
[repository-labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[question]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#github-defaults--community
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[coping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#coping-with-every-repository
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release

---

<div align="center">

**The forum keeps up with the work, and nobody copies the news into it.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
