<!--
title: '🧹 DAILY UPKEEP'
description: 'How the Daily Upkeep workflow hands answered items back to triage, warns about and closes items left waiting on their authors, and lays out each bot pull request in the template: what each job reads, writes and reports, and how to fix a failure. Read it when you meet a label, comment or description it wrote, or when one of its jobs fails.'
type: reference
keywords: [needs info, stale issues, triage, actions/stale, bot pull requests, dependabot, pull request template, scheduled workflows]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🧹 DAILY UPKEEP

<a name="top"></a>

**Hands answered items back to triage, closes silent ones, and lays out bots' pull requests.**

_The daily sweep for what waits on an author, and for what a bot opens._

</div>

---

## 💡 What It Does

Daily Upkeep, [`daily-upkeep.yml`](../../.github/workflows/daily-upkeep.yml), holds the jobs a
caller runs on its schedule, daily unless a private repository
[chooses once a week](../distribution/Calling-The-Workflows.md#-adding-the-callers). They run on the same
events, so they share one file and keep the Actions list short, as
[Grouping Shared Jobs By Event][grouping] sets out. Each job keeps its own permissions and inputs,
and none lists as skipped on a scheduled or manual run.

- **Author answered** hands an item that waits on its author back to triage once its author
  comments, as [Repository Labels][who-applies] sets.
- **Stale** warns about, then closes, an item that waits on its author and sees no activity, as
  [Repository Hygiene][hygiene-stale] and [Repository Labels][stale-labels] set.
- **Bot pull requests** lays out each bot's pull request description in the template's sections,
  as [Pull Requests & Code Reviews][title-body] asks of every pull request.

In this repository, the ⏰ Schedule caller calls it from the calling job `daily-upkeep`, daily and
when a person runs the caller by hand. It passes no input, as
[Callers](../references/Callers.md) shows. This page says how each job works, and the standards say
why.

---

## 🔧 The Jobs

A caller runs these jobs on its schedule or by hand, never on a pull request's events. So a run
holds what the calling job grants, even for a pull request from a fork or from Dependabot. Stale
runs after Author answered, whatever its result, and Bot pull requests runs on its own, so a failed
job stops no other.

Each job writes its own section of the run summary, under a heading that gives its outcome after an
icon. ✅ means it acted, ➖ that it changed nothing, ⚠️ that something is left for you, and ❌ that
it failed. Text from a title, login or label shows as code or with its Markdown escaped, so it
cannot add a link, tag or mention. A list stops at 50 entries, then says
`…and <n> more, listed in the log.`, and the log holds every one.

### Author Answered

Author answered lists every open issue and pull request that carries `waiting-label`, and reads
each one's label events for the last time that label went on. Then it reads the comments in the
item's conversation for one its author wrote after that.

- **An answer hands the item back.** The job takes off the labels `waiting-label` and `stale-label`
  name, where the item carries them. An issue also takes `triage-label`, unless it has that label
  already or the input is empty. A pull request takes no triage label, since its review state shows
  where it stands. The job compares label names in any letter case, as GitHub does.
- **A half-done item is found again.** The triage label goes on first and `waiting-label` comes off
  last. The job lists items by `waiting-label`, so after a failed call the next run finishes them.
- **Only its author's comment in the conversation is an answer.** A comment from anyone else, or
  one its author wrote before the label went on, leaves the item waiting. The job reads only labels,
  label events and the conversation's comments. So a pushed commit is no answer, and on a pull
  request, neither is a review or a reply in a review thread.
- **A missing triage label warns.** Where the repository lacks the label `triage-label` names, the
  answered issue takes none. The job warns, with the title `Author answered`, and passes. A lookup
  that fails any other way fails the job.
- **An item it cannot date keeps waiting.** Where no label event records `waiting-label` going on
  under that name, as after the label is renamed, no answer can be dated. The job leaves the item
  as it is, and its summary warns. [Stale](#stale) can still close it, even where its author has
  answered.

It runs on the schedule, not on each comment. A comment event hands a write token to a run anyone
can start, as [Pull Requests From Forks][forks] warns. So an answer waits for the next run. On any
event but `schedule` or `workflow_dispatch`, the job is skipped. In a repository with issues turned
off, it stops with a note and passes. It finds waiting items through issues, so a waiting pull
request there stays as it is too.

An empty `waiting-label`, or one of only spaces, fails the job before any call, with an error titled
`Author answered`. With no label to go by, no item can be told apart as waiting on its author, and
[Stale](#stale) would act on every quiet item, so Stale fails on it too.

A call that GitHub answers with an error stops the job, and fails it. The exceptions are these 404s.
One from the lookup of the triage label means the label is missing. One from taking a label off
means it is gone already, as when a person took it off after the run listed the item: the job goes
on, and the **Handed back** table says `<label> was gone already`. Each change is noted as its call
goes through, so the summary still shows what the run changed before it stopped.

Its summary's heading gives the outcome, such as how many items went back to triage. The summary
names the waiting and triage labels it used, and counts the items it checked, answered and left
waiting. A **Handed back** table gives each item, when it began to wait, who answered and when, and
what changed. A folded list gives each item left waiting, and why.

### Stale

Stale runs the `actions/stale` action, pinned to a commit, which does the work. The job hands it the
workflow's inputs, and the action touches only issues and pull requests:

- **It handles only items waiting on their author**, those that carry `waiting-label`. It skips an
  item that carries a label from `exempt-labels`, whose default follows
  [When An Item Goes Stale][stale-labels].
- **It marks an item stale** after `days-before-stale` days without activity, with `stale-label`
  and a comment. The comment says when the item closes and asks for a comment in reply.
- **It closes the item** after `days-before-close` more days without activity, with a comment that
  says why. An issue closes as not planned, and a pull request's comment says its branch is kept.
  Each one says to comment again to have the item reopened.
- **Before the warning, any activity starts the count again.**
- **After the warning, a pushed commit does not save an item.** A person's comment does. So does an
  event GitHub records on the item, such as a force push, a changed title or a label that is not in
  `exempt-labels`. Each takes `stale-label` off the item, which keeps `waiting-label` until its
  author answers. A push, a review, an edited description or a bot's comment only puts the close
  off.
- **Exempting an item already marked stops the close but leaves `stale-label` on.** So does taking
  `waiting-label` off it. Take `stale-label` off by hand too.
- **`-1` means never.** With `days-before-stale` at `-1`, it marks no item stale, and with
  `days-before-close` at `-1`, it closes none. The summary then says `never`, and the comment on an
  item marked stale does not say when it closes.

An empty `waiting-label`, or one of only spaces, fails the job before the action runs, with an error
titled `Stale`. The action trims its inputs and reads an empty `only-labels` as no filter at all, so
it would otherwise warn about and close every quiet item, not only those waiting on their author.

It runs after Author answered, whatever its result, so an item that job handed back is with triage
before Stale looks at it. Unlike the other jobs, it checks no event. So call the workflow
only from a schedule, or a manual run of one, as the workflow's header asks.

The job sets `cache-mode: none`, so `actions/stale` saves no place in the Actions cache between
runs. Deleting a saved place takes an `actions` permission, which the job does not ask for. In a
public repository it could still find one, and every later run would then skip the items that place
covers. So a run that `operations-per-run` cuts short starts again from the newest item the next
day. That matters only for a backlog larger than one run's operations.

Its summary's heading gives the outcome, such as how many items it marked stale and closed. The
summary lists the waiting label, the thresholds, the exempt labels and the operations limit it ran
with. Then it lists each item the action reports it marked stale or closed, by number and title. A
comment, label or close the action could not make shows as an error in its step's log, as the
summary says. If the action fails, the job fails, and the summary says it could not finish. With an
empty `waiting-label`, it says `no waiting label`, and that the action did not run.

### Bot Pull Requests

Bot pull requests lays out the description of each open pull request a bot opened, in the pull
request template's sections. Every pull request follows its template, a bot's included, as
[The Title & Body][title-body] sets out, but a bot has no setting for its description. With
`bot-authors` empty, the job takes every account GitHub marks as a bot; otherwise, only the logins
`bot-authors` names. It reads only pull requests, their checks and the template, and writes only the
description.

It reads `pull_request_template.md`, in lowercase or capitals, from the repository's `.github/`
folder, its root, then `docs/`. Failing those, it reads the same places in the owner's `.github`
repository, the order GitHub follows. It splits the template at each `##` heading, and fills each
section by its heading's words:

- **Summary** takes the shape [The Summary][summary] sets. Its opening paragraph says why the bot
  opened it and what it does, from the bot's own first paragraph or else its title. It names up to
  five of the files it changes, and ends with a count such as `One commit:`. A bullet follows for
  each commit: any emoji right after its title's `type(scope):`, then that `type(scope)`, then what
  it does. The first bullet adds `Start the review here.`, and a closing `Left out:` line names what
  the bot or its configuration leaves out.
- **Linked Work** points to Footers when a commit carries a `Refs:` or `Closes:` line, and
  otherwise says `None:` and why.
- **Validation** takes the shape [Validation][validation] sets, which Conventional commits checks
  in [Pull Request Checks](../distribution/Pull-Request-Checks.md). A sentence says the checks run
  on the pull request and its checks list shows each result. A list then gives a line to each check
  on the head commit, all but its own, such as
  ``- Pending on `1a2b3c4d5e6f`: `lint`, its checks list shows the result``: `Pending`, since
  results change after it writes, on the head commit's first 12 characters, then the check's name
  as code. It writes each line in the form Conventional commits reads, and its tests run what it
  writes through that check. A sentence names the bot's release notes, changelog or commits
  where its notes hold them, and a `Not verified:` line, kept on one line, ends it with what those
  checks leave to the reviewer.
- **Risk & Rollback** takes the shape [Risk & Rollback][risk] sets. It names the branch the change
  takes effect on, and whether it changes a dependency, workflow, ownership or secret file. Where it
  knows none of the files of a dependency update, it says so. It names each major version jump, or
  else each minor or patch one, that the title or the bot's first paragraph gives, and any breaking
  change, and says how to undo it. Where the job cannot see something, such as a step after the
  merge, it says so.
- **Footers** holds the `BREAKING CHANGE:`, `Refs:`, `Closes:`, `Co-Authored-By:` and
  `Signed-off-by:` lines the commits carry, each once, in that order. With none, it is left out, as
  the template asks.

A section whose heading holds the word AI says `None:`, and that the bot's notes say how it made
the change. Another section that holds a checklist keeps it, for the reviewer. Any other section
the job has no facts for says `None:`, and that a reviewer can add it. The template's guidance
comments are left out, and prose is wrapped at 72 characters, as a commit body is. The bot's own
description follows the sections, folded under `<bot>'s notes`, and Footers comes last.

A pull request counts as a dependency update when its title starts `<type>(deps)` or
`<type>(deps-dev)`, or when Dependabot or Renovate opened it. So does one that changes dependency
files alone. Its Summary then says the bot keeps a dependency current, as
[Keeping Dependencies Current][updates] sets out. Risk & Rollback says how to stop the bot opening
it again.

The layout opens with a comment that names the head commit it was laid out from:
`<!-- Laid out by Daily Upkeep's Bot pull requests job at <commit>. -->`. A comment that starts
`<!-- End of the Bot Pull Requests layout.` closes it. What a person writes above the first comment
or below the second stays each time the job lays it out again. Add it once the job has laid the
description out: before that, the job cannot tell it from the bot's own text.

In the fold, a comment that starts `<!-- The bot's own notes.` opens the bot's notes, which run to
the end of the fold. The job finds the notes by that comment, whatever the fold's summary says, and
in a layout from before it, by the summary `<bot>'s notes`.

> [!IMPORTANT]
> Anything written between the two comments is written over when the job lays the description out
> again, except the bot's notes in their fold. Without the closing comment, the layout runs to the
> end of the description. Where the fold holds neither the comment that opens the notes nor that
> summary, the job cannot find the notes, so it leaves the description as it is, and warns.

For each bot's pull request, the first row below that holds decides what the job does:

| When                                                                                                                         | The job                                                    |
| :--------------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------- |
| Its opening comment names its head commit, and its layout holds a Validation list or no Validation section                   | Leaves it alone, laid out already                          |
| It has an opening comment, and its fold holds neither the comment that opens the bot's notes nor the summary `<bot>'s notes` | Leaves it alone, and warns, since it cannot find the notes |
| It has no opening comment, and its description holds every `##` heading of the template but Footers                          | Leaves it alone, since the bot filled in the template      |
| No check has started on its head commit, and it opened or got that commit under an hour ago                                  | Waits for a later run                                      |
| Its opening comment names another commit, or its layout holds a Validation section but no Validation list                    | Lays it out again, from the bot's notes in the fold        |
| Anything else                                                                                                                | Lays it out                                                |

The template says to delete Footers when it holds no line, so a description without it still counts
as filled in. A template with no `##` heading but Footers leaves alone every pull request not laid
out before. The hour counts from the later of its opening and its head commit's committer date, so a
commit pushed to an older pull request waits for its checks too. After that hour, a pull request
with no check is laid out all the same. Validation then says that no check ran on it. Its one line
reads `- Not run: its checks, none started within an hour`, and the section ends
`Not verified: all of it, since no check ran on it.`

A Validation list holds a line that starts with a hyphen, a space and one of the result words,
then any `on` and the commits, then a colon, as the job writes it. A layout from before Validation
took its list holds a table of Check, Result and Ran on, or, from before that, the checks as
bullets. Conventional commits fails both, so the job lays it out again, even at the same head
commit. The job edits a description with the run's own token, and an edit made with that token
starts no run, so Conventional commits keeps the result it gave the description before. A re-run
judges the description as it was, so it gives the same result. Once the job has laid the description
out, edit the pull request's title or description instead, which starts another run.

It runs on the schedule, so its run holds what the calling job grants, whoever opened the pull
request, and it can write the description. On any event but `schedule` or `workflow_dispatch`, the
job is skipped. In a repository with pull requests turned off, it stops with a note and passes. With
no template in either place, it leaves a notice, lays out nothing and passes. Only a 404 counts as
no template in that place, so the job tries the next one. A read that fails any other way stops the
job, and fails it.

GitHub refuses a description over 65,536 characters, and a bot may write notes near that. Where the
whole would pass that limit, the job cuts the bot's notes at a line. It closes any code fence or
HTML block the cut leaves open. A line then says
`Cut here to fit GitHub's limit on a description's length.`, and that the description's edit
history keeps all of the notes. Nothing else is cut, so text a person wrote above or below the
layout counts in full.

GitHub may refuse a description the job writes. That holds back only that pull request: the job
warns, goes on to the rest, then fails with an error that names each one refused. The next run
tries them again. A failed read of the repository, its pull requests, or a pull request's commits,
files or checks stops the job at once, and fails it.

Its summary's heading gives the outcome, such as how many it laid out. The summary names the bots
it looked for and the template it used. It counts the open pull requests, and the bots' among them
by result. A table gives each bot's pull request, who opened it, and what the run did: laid out,
laid out again and why, left alone and why, waiting, or refused. The heading is marked ⚠️ when the
run left a description as it was because it could not find the bot's notes.

---

## 🎛️ Inputs & Outputs

Every input is optional, and a caller passes one under `with:`. The label inputs default to the
labels [Repository Labels][labels] sets, and the day counts to those
[Closing Stale Issues & Pull Requests][hygiene-stale] sets. Bot pull requests also reads the pull
request template, the repository's own or its owner's, as [Bot Pull Requests](#bot-pull-requests)
sets out.

<!-- generated by tests/doc_blocks.py from daily-upkeep.yml: inputs -->

| Input                | Type   | Default                                                                    | Description                                                                                                                                                                     |
| :------------------- | :----- | :------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `waiting-label`      | string | `status: needs info`                                                       | The label an item waiting on its author carries. Only items carrying it can go stale. Empty fails Author answered and Stale, since Stale would otherwise act on any quiet item. |
| `stale-label`        | string | `status: stale`                                                            | The label Stale sets on an item gone quiet, and takes off once its author answers. Empty is not supported.                                                                      |
| `triage-label`       | string | `status: needs triage`                                                     | The label an issue takes once its author answers. Empty sets none. A pull request takes none, since its review state shows where it stands.                                     |
| `days-before-stale`  | number | `30`                                                                       | Quiet days before an item waiting on its author is marked stale.                                                                                                                |
| `days-before-close`  | number | `14`                                                                       | Days after the stale warning before the item closes.                                                                                                                            |
| `exempt-labels`      | string | `pinned,status: blocked,status: on hold,priority: critical,priority: high` | Comma-separated labels that keep an item from going stale. Empty for none.                                                                                                      |
| `operations-per-run` | number | `100`                                                                      | The most API operations one run may spend, so a large backlog cannot exhaust the rate limit.                                                                                    |
| `bot-authors`        | string | Empty                                                                      | Comma-separated logins of the bots whose pull requests are laid out; empty for every bot.                                                                                       |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from daily-upkeep.yml: outputs -->

It sets no outputs.

<!-- end of generated block -->

---

## 🔐 Permissions

Each job asks only for what the table below shows. The calling job grants what its jobs ask for,
as [The Universal Rules][rules] set out. No pull request starts this workflow: its caller runs
on the schedule or by hand, and that run holds what the calling job grants. So each job labels,
closes or lays out a pull request from a fork or from Dependabot as it does any other. A run that a
fork's pull request started would hold a read-only token, as [Coping With Every Repository][coping]
sets out.

<!-- generated by tests/doc_blocks.py from daily-upkeep.yml: jobs -->

| Job               | ID                  | Asks for                                                                                                                                                                                  |
| :---------------- | :------------------ | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Author answered   | `needs-info`        | `issues: write`: swap an issue's labels<br />`pull-requests: write`: swap a pull request's labels                                                                                         |
| Stale             | `stale`             | `issues: write`: label, comment on and close stale issues<br />`pull-requests: write`: label, comment on and close stale pull requests                                                    |
| Bot pull requests | `bot-pull-requests` | `checks: read`: name the checks that run on each pull request<br />`contents: read`: read the pull request template<br />`pull-requests: write`: rewrite a bot's pull request description |

<!-- end of generated block -->

---

## 📞 Calling It

A repository calls it from its ⏰ Schedule caller, at a release's version tag, as
[Pinning A Release][pinning] sets out. It needs no input. This is the calling job, and its name is
the first half of each job's name in a run, such as `daily-upkeep / Stale`. The caller runs on its
schedule and by `workflow_dispatch`, as [What A Caller Holds][caller-holds] allows. Author answered
and Bot pull requests run on no other event.

<!-- generated by tests/doc_blocks.py from daily-upkeep.yml: calling-job -->

```yaml
jobs:
  daily-upkeep:
    name: daily-upkeep
    permissions:
      checks: read # name the checks that run on each pull request
      contents: read # read the pull request template
      issues: write # swap an issue's labels; label, comment on and close stale issues
      pull-requests: write # swap a pull request's labels; label, comment on and close stale pull requests; rewrite a bot's pull request description
    uses: tannergolden/.github/.github/workflows/daily-upkeep.yml@<version>
```

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                                                              | Because                                                                                                                                                                                                                                                | Do this                                                                                                                                                                                                                    |
| :-------------------------------------------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `waiting-label must not be empty: with no label to go by, Stale would warn about and close every quiet item.`                                             | The caller passed an empty `waiting-label`, or one of only spaces. Author answered stopped before any call, and Stale before `actions/stale` ran. Both failed, and each summary says `no waiting label`                                                | Leave `waiting-label` out, or pass the label an item waiting on its author carries, `status: needs info` by default                                                                                                        |
| `The label '<label>' does not exist here, so none was added.`, and `<label> does not exist here, so no answered issue got it: …`                          | The repository lacks the label `triage-label` names, so an answered issue took none. Author answered still passes                                                                                                                                      | Create the label if it is missing, then put it on each issue the summary's table names. Where it is a shared label, the [settings workflow](Repository-Settings-Workflow.md) creates it                                    |
| `No record shows when <label> went on <items> under that name, as after the label is renamed, …`                                                          | No label event records `waiting-label` going on under that name, so Author answered cannot tell an answer from an earlier comment. Each item keeps waiting, and Stale can still close it                                                               | Read each item it names before Stale closes it. Where its author has answered, change its labels as the job would. Otherwise take `waiting-label` off and put it on again, so a later run can date it                      |
| `This repository has issues turned off, so nothing is handed back to triage.`                                                                             | Author answered finds waiting items through issues, so it checks nothing, and passes                                                                                                                                                                   | Take the waiting and stale labels off a waiting pull request yourself, once its author answers                                                                                                                             |
| `This issue waits on its author and has had no activity for <n> days. …`                                                                                  | The issue carries `waiting-label` and saw no activity for `days-before-stale` days, so Stale marked it with `stale-label`                                                                                                                              | Answer the question in a comment. Once its author has commented, the next run hands it back to triage                                                                                                                      |
| `This pull request waits on its author and has had no activity for <n> days. …`                                                                           | The pull request carries `waiting-label` and saw no activity for `days-before-stale` days, so Stale marked it with `stale-label`                                                                                                                       | Make the change, and say so in a comment in its conversation, since a pushed commit, a review or a reply in a review thread hands nothing back. Once its author has commented there, the next run takes both labels off    |
| `Closed as not planned: it waited on its author with no answer. Reply with the details asked for and it can be reopened.`                                 | The issue saw no activity for `days-before-close` days after the warning                                                                                                                                                                               | Reply with the details asked for, so it can be reopened                                                                                                                                                                    |
| `Closed: it waited on its author with no reply here. Its branch is kept. Say so in a comment here when the work returns, and it can be reopened.`         | The pull request saw no activity for `days-before-close` days after the warning                                                                                                                                                                        | Say in a comment that the work returns, so it can be reopened. Reopening it yourself takes triage or write access                                                                                                          |
| `actions/stale stopped on an error before it reported what it marked or closed.`                                                                          | The action failed, which failed Stale                                                                                                                                                                                                                  | Read the log of the step Warn about and close stale items, which holds the error and each item the action reached first. Fix the cause, then run the caller again by hand                                                  |
| `actions/stale did not run, so nothing was marked stale or closed.`                                                                                       | The step Warn about and close stale items did not run                                                                                                                                                                                                  | Read the job's log for why, then run the caller again by hand                                                                                                                                                              |
| `No more operations left`                                                                                                                                 | The action spent `operations-per-run` and stopped, and the next run starts again from the newest item                                                                                                                                                  | Wait for the next run. If it recurs each day, pass a larger `operations-per-run`, so a run reaches the oldest items                                                                                                        |
| `#<n> was not laid out: <error>`, and `GitHub refused the description the run wrote for <items>, so …`                                                    | GitHub refused the description Bot pull requests wrote, so that pull request keeps the one it had. The run goes on to the rest                                                                                                                         | Read GitHub's error, which says why. A `403` means GitHub would not let the token edit that pull request. Where it says `body is too long`, shorten the text a person wrote above or below the layout                      |
| `Not laid out, as GitHub refused the update: <numbers>. The warnings above say why.`                                                                      | GitHub refused at least one description, so the job failed once it had tried every pull request                                                                                                                                                        | Fix the cause each warning gives. The next run tries again, or run the caller again by hand                                                                                                                                |
| `#<n> was not laid out again: the bot's notes cannot be found, since its fold holds neither the comment that opens them nor the summary '<bot>'s notes'.` | The fold of the bot's notes holds neither the comment that opens them nor the summary `<bot>'s notes`, as after a person edits it. Bot pull requests cannot tell the notes from the rest, so it leaves the description as it is, and passes, marked ⚠️ | Put the comment that starts `<!-- The bot's own notes.` back at the start of the notes, in the fold. Or replace the layout, from its first comment to its last, with the bot's notes alone. The next run lays it out again |
| `Neither this repository nor its owner has a pull request template, so nothing is laid out.`                                                              | Bot pull requests found no template in the repository or in the owner's `.github` repository, and passes                                                                                                                                               | Add a pull request template, as [The Title & Body][title-body] sets out                                                                                                                                                    |
| ``the template has no `## ` sections to lay out``                                                                                                         | The template holds no `##` heading, so the job has no section to fill, and leaves each pull request alone                                                                                                                                              | Give the template a `##` heading for each section                                                                                                                                                                          |
| `Waiting: no check has started, and it opened or got its head commit under an hour ago, so it waits for a later run`                                      | It opened or got its head commit under an hour ago, and no check has started on that commit yet                                                                                                                                                        | Wait for a later run, which lays it out with or without checks                                                                                                                                                             |
| `could not finish`, with `The call <call> failed: <error>`                                                                                                | GitHub answered one of the job's calls with an error, so Author answered or Bot pull requests stopped, and failed. The log ends `gh api <call> failed: <error>`                                                                                        | Read the error, and run the caller again by hand once its cause is gone. The summary lists what the run did before it stopped                                                                                              |
| `The step stopped on an error: <error>`                                                                                                                   | The step met a fault of its own, and the log holds the traceback                                                                                                                                                                                       | Read the traceback in the step's log                                                                                                                                                                                       |

---

## 🔗 See Also

- [Repository Labels][labels]: the waiting, stale and triage labels, and who applies each one.
- [Repository Hygiene][hygiene-stale]: when an item that waits on its author goes stale, and when
  it closes.
- [Pull Requests & Code Reviews][pull-requests]: the description every pull request carries, and
  the shape of its Summary, Validation and Risk & Rollback.
- [Universal Workflows][universal]: why these jobs share one file, and how a repository calls and
  pins it.
- [Continuous Integration & Delivery][ci]: what a run started by a fork, by Dependabot or by a
  comment holds.
- [Repository Settings Workflow](Repository-Settings-Workflow.md): how the shared
  labels reach every repository.
- [Callers](../references/Callers.md): which of this repository's callers run it, and what each
  grants.
- [Documentation](../README.md): every page about what this repository provides.

[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[rules]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-the-universal-rules
[coping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#coping-with-every-repository
[caller-holds]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#what-a-caller-holds
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[who-applies]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#-who-applies-which
[stale-labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#when-an-item-goes-stale
[hygiene-stale]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#-closing-stale-issues--pull-requests
[pull-requests]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md
[title-body]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#-the-title--body
[summary]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#the-summary
[validation]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#validation
[risk]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md#risk--rollback
[updates]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Dependency-Management.md#-keeping-dependencies-current
[ci]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md
[forks]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Continuous-Integration-&-Delivery.md#pull-requests-from-forks

---

<div align="center">

**On schedule, what waits on an author moves on, and what a bot opens reads like the rest.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
