<!--
title: '📣 DISCUSSION POSTS'
description: 'How the Discussion Posts workflow announces each full release in the discussions of a repository, sums up each month there and closes the posts nobody replies to any more: when it posts, which form it fills in, what each post says, when a post closes and how to fix a warning or a failure. Read it when a release or a month has no post, or before you call the workflow.'
type: reference
keywords: [announcements, release announcement, monthly summary, discussion category forms, discussion template, breaking change, deprecation, closing discussions]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📣 DISCUSSION POSTS

<a name="top"></a>

**Announces each full release, sums up each month, and closes each post once it is quiet.**

_A post says what a release or a month means for its readers, and links the rest._

</div>

---

## 💡 What It Does

[`discussion-posts.yml`](../../.github/workflows/discussion-posts.yml) holds one job, **Discussion
posts**. After each full release, it starts a discussion in Announcements that says what the release
holds, who it affects and whether they have to act.

A release candidate gets no post, since it asks nobody to update. Nor does a draft.

On the daily schedule, it does two things more. It sums up each month in General once the month is
over, and it closes each post nobody replies to any more.

This repository's [🚀 Release](../../.github/workflows/.github-release.yml) caller calls it once
[Release Publish](../distribution/Release-Publish.md) has published a full release. GitHub starts no
run for a release a workflow publishes, so the caller passes the tag as `release-tag`. The
[⏰ Schedule](../../.github/workflows/.github-schedule.yml) caller calls it each day.

A read that GitHub leaves unanswered, or answers with a `5xx`, is tried again after 10 seconds, then
after 30, to ride out a brief outage. A call that writes is never made twice.

---

## 📰 The Release Post

The title names the release and up to two kinds of change in it, such as
`🚀 v1.4.0 released: 3 features and 2 fixes`. What a reader has to act on comes first: breaking
changes with 💥, then security fixes with 🔒. A release of upkeep alone says `upkeep only`.

### What It Counts

The job lists the changes with the script that counts the version, so the post, the version and the
[release's notes](../distribution/Release-Draft.md#-the-notes) agree. It starts at the last full
release whose tag this one holds. A fix to an older line then follows that line's own last release.

A change falls in a kind by its `type:` label, or else by the type in its title:

- **It breaks something** when it is labeled `semver: major`, has a `!` in its title, or has a
  `BREAKING CHANGE:` footer in its description. A bot's description counts for nothing here, since
  it quotes the notes of what the bot updates.
- **It closes or hardens something** when it is labeled `type: security`.
- **It deprecates something** when it is labeled `type: deprecation`.

A first release breaks nothing and leaves nobody exposed, since nobody used one before it.

### What Each Field Says

| Field          | What the post puts there                                                                                                                                                 |
| :------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `kind`         | `A release`                                                                                                                                                              |
| `version`      | The tag                                                                                                                                                                  |
| `date`         | The day it was published, in UTC                                                                                                                                         |
| `announcement` | How many changes it holds, by kind. Then each change that breaks, secures or deprecates something, with its gist. Then the release in numbers, and thanks to who made it |
| `impact`       | Who it affects, and whether what they use keeps working                                                                                                                  |
| `urgency`      | `Action is required` for a breaking change, `Action is recommended` for a security change or a deprecation, and `No action is needed` for all else                       |
| `action`       | What to read or change, for each of those changes                                                                                                                        |
| `links`        | The release and its notes, every change since the release before, and each file to download                                                                              |
| `checklist`    | The required box, and the box that says who is affected                                                                                                                  |

- **The gist** is the first paragraph of the pull request's Summary, or else of its description. It
  leaves out what the paragraph says of the pull request itself, such as its number of commits.
- **What to do** about a breaking change is what its `BREAKING CHANGE:` footer says, or else to read
  its pull request.
- **Every change** is listed only where the release has no notes, since the notes list them all.
- **Thanks** go to each person whose pull request it holds, but for bots and the owner.

What a post copies shows as plain words and code. It can add no link and no mention, so a post
notifies nobody by name. A list stops at 50, and a post too long for GitHub leaves out the gists.

### A Vulnerability Fixed In Private

A security advisory's private fork merges with no pull request to show it. The post says that the
release fixes a vulnerability, and asks readers to update soon, when either holds:

- **A commit in it merged such a fork**, by the title GitHub gives that merge.
- **Its notes name the advisory**, such as `GHSA-xxxx-xxxx-xxxx`, in a person's own words. A pull
  request's title in the generated notes counts for nothing, since it may only mention one.

### A Discussion Somebody Linked

A person who publishes a release can have GitHub start a discussion for it. The post then goes there
as a reply, without the form's checkboxes, and the job starts no second discussion.

---

## 🗓️ The Monthly Summary

In the first 7 days of a month, the job sums up the month before in General, for anyone who was not
following along. It posts on the first of those days that finds no summary, so a run GitHub drops is
made up for. There is no switch for it.

The title gives the month and its size, such as
`🗓️ December 2026: 1 release and 82 changes merged`. The post fills the form's `kind`, `message`
and `links`, and its message holds:

- **In Numbers**: releases, changes merged, and issues opened and closed, beside the month before.
- **Releases**: each full release published that month.
- **What Changed**: each change readers notice, by the same kinds as in a release's post, with what
  breaks something first. Docs, dependencies and maintenance only give their number.
- **Most Discussed**: up to three issues and pull requests active since the month began, by their
  comments in all. One with a single comment is left out, as is a bot's.
- **Coming Up**: up to five open milestones and five open pull requests.
- **Help Wanted**: up to five open issues labeled `good first issue` or `help wanted`.
- **Contributors**: thanks to each person whose change merged or who opened an issue, but for bots
  and the owner.

A part with nothing in it is left out. A merged change counts whichever long-lived branch it went
into, and promotions and back-merges count for nothing.

A month gets no summary where it had no release, no change readers would notice, and nobody but the
owner and bots taking part. The run then says so.

---

## 📋 The Form

Each post fills in the discussion form of its category, as GitHub lays out one a person submits. The
form is the repository's own `.github/DISCUSSION_TEMPLATE/<category>.yml`, or else the one in its
owner's `.github` repository. The owner's defaults are
[`announcements.yml`](../../.github/DISCUSSION_TEMPLATE/announcements.yml) and
[`general.yml`](../../.github/DISCUSSION_TEMPLATE/general.yml).

A repository can write its own form, and the post follows it:

- **Fields match by `id`**, as named above, in any order and under any label. A field the job has
  nothing for keeps what the form prefills, or shows `_No response_`.
- **A dropdown** without the option the post wants gets `Something else`, with a warning, or else
  the form's default.
- **A checkbox list** has its required boxes ticked, since GitHub takes a form only with those.
- **The form's title** leads the post's own, and its labels go on the post. One the repository lacks
  is left off, with a warning.
- **A required field** the job has nothing for stops the post, with a warning that names the field.

A form GitHub reads from the repository the workflow comes from is read at the workflow's own
version. So its fields are always the ones the job knows.

---

## 🍂 Closing Quiet Posts

Each day, the job closes as outdated every post of its own, a monthly summary included, that has had
no new comment or reply for `close-after-days` days, 30 unless the caller sets it. So the
discussions still open are the ones people take part in. A note on the post says why it closed, and
that readers can still reply there.

- **Days count** from when the post went up, or from its latest comment or reply.
- **Only the job's own posts close.** A discussion somebody else started stays open, also one that
  got the post as a reply.
- **To keep a post open**, reply on it.
- **A post a maintainer opens again** stays open for as many days once more, since the note counts
  as a comment.

---

## 🔁 Runs Started Again

Each post ends with a hidden marker that names its release or month. A run started again finds the
post by it and starts no second one, also where somebody has closed the post or edited it. A marker
in what someone else wrote counts for nothing.

To have a post written again, delete it, then run the job again.

---

## 🎛️ Inputs & Outputs

<!-- generated by tests/doc_blocks.py from discussion-posts.yml: inputs -->

| Input                    | Type   | Default                                       | Description                                                                                                                              |
| :----------------------- | :----- | :-------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------- |
| `release-tag`            | string | Empty                                         | The tag of a release the calling workflow has just published, which starts no run of its own. Empty reads the event.                     |
| `announcements-category` | string | `announcements`                               | The slug of the category that release posts go in.                                                                                       |
| `general-category`       | string | `general`                                     | The slug of the category that the monthly summary goes in.                                                                               |
| `close-after-days`       | number | `30`                                          | Days without a new comment or reply before the daily run closes a post. 0 closes each at the next one, and a number below 0 closes none. |
| `long-lived-branches`    | string | `Experimental, Development, Preview, Release` | Comma-separated branches whose pull requests, from this repository, are promotions: the changes they carry count, and they do not.       |

<!-- end of generated block -->

---

## 🔐 Permissions

The job asks only for what the table below shows, and the calling job grants the same. Its checkout
keeps no credentials.

<!-- generated by tests/doc_blocks.py from discussion-posts.yml: jobs -->

| Job              | ID      | Asks for                                                                                                                                                                                                                                                                                                                             |
| :--------------- | :------ | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Discussion posts | `posts` | `contents: read`: read the forms, the releases and the commits they hold<br />`discussions: write`: post the release or the month, and close the posts that are done<br />`issues: read`: read the month's issues, and those that want help<br />`pull-requests: read`: read the merged pull requests, their labels and who set them |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from the caller that publishes its releases, as a job after the one that
publishes, with the tag as `release-tag`.
[`.github-release.yml`](../../.github/workflows/.github-release.yml) shows how. Call it at a release's version tag, as [Pinning A Release][pinning] sets out.

A repository whose releases a person publishes calls it on the `release` event instead, with
`types: [released]`. GitHub sends that once for each full release, also for one that was a
pre-release first.

The caller that runs on a daily schedule calls it too, as
[`.github-schedule.yml`](../../.github/workflows/.github-schedule.yml) does, and passes no tag.
Without that, no month is summed up, and posts stay open until a person closes them.

<!-- generated by tests/doc_blocks.py from discussion-posts.yml: calling-job -->

```yaml
jobs:
  discussion-posts:
    name: discussion-posts
    permissions:
      contents: read # read the forms, the releases and the commits they hold
      discussions: write # post the release or the month, and close the posts that are done
      issues: read # read the month's issues, and those that want help
      pull-requests: read # read the merged pull requests, their labels and who set them
    uses: tannergolden/.github/.github/workflows/discussion-posts.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                               | Because                                                                                  | Do this                                                                                         |
| :----------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------- | :---------------------------------------------------------------------------------------------- |
| `<tag> is a pre-release, and only a full release gets a post, …`                           | A candidate is not announced                                                             | Nothing                                                                                         |
| `The post is up already: …`                                                                | An earlier run posted it                                                                 | Nothing                                                                                         |
| `<month> had no release, no change readers would notice and nobody else taking part, …`    | Nothing happened that month for anyone to read of                                        | Nothing                                                                                         |
| `The month before is summed up in the first 7 days of a month.`                            | Any later day posts none                                                                 | Nothing                                                                                         |
| `Discussions is off in this repository, …`                                                 | The repository's settings turn it off                                                    | Nothing, or turn it on under **Settings › General › Features**, and run it again                |
| `The repository has no discussion category <category>, …`                                  | The category is named otherwise, or was deleted                                          | Create it, or pass its slug as `announcements-category` or `general-category`, and run it again |
| `There is no form for the category <category>, …`                                          | Neither the repository nor its owner's `.github` has a form of that name                 | Add one, and run it again                                                                       |
| `The form requires <fields>, which the job has nothing for, …`                             | The repository's own form asks for what only a person knows                              | Make the field optional, or give it an `id` the table above names                               |
| `The form's field <field> has no option <option>, …`, `The form's label <label> does not…` | The repository's own form differs from the default                                       | Add the option or the label, or leave it as it is                                               |
| `<file> cannot be read, so nothing was posted: <reason>`                                   | A form or `.github/versioning.yml` is not valid YAML, or is not laid out as it should be | Correct the file, and run it again                                                              |
| `A call to GitHub's discussions failed: <error>`                                           | GitHub's API failed, or the calling job grants no `discussions: write`                   | Grant it, or run the job again                                                                  |

[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release

---

<div align="center">

**A release nobody hears of helps nobody.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
