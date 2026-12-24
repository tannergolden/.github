<!--
title: '📝 ISSUE & DISCUSSION FORMS'
description: 'Each issue form, discussion category form and the vulnerability report form this repository serves: what each asks, what it sets, what a repository needs for it to work, and which workflows read what it sets. Read it before you change a form, or when an issue, discussion or report arrives without the labels or category you expect.'
type: reference
keywords: [issue forms, discussion category forms, config.yml, vulnerability report, labels, discussion categories, triage, community health files]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📝 ISSUE & DISCUSSION FORMS

<a name="top"></a>

**What each form asks, what it sets, and what a repository needs for it.**

_One set of forms, served to every repository without its own._

</div>

---

## 💡 What The Forms Cover

This repository holds the forms people fill in to open an issue, start a discussion or report a
vulnerability, and the file that sets what the issue chooser offers. Read it when you change a
form, when you set a repository up, or when an item arrives without the labels or category you
expect. Each section has one table per form, with a row per field in the form's order. A form's
`markdown` blocks are left out, since GitHub does not submit them, as
[GitHub's form schema][gh-schema] says.

| File                                                                           | What it is                                      |
| :----------------------------------------------------------------------------- | :---------------------------------------------- |
| [`.github/ISSUE_TEMPLATE/*.yml`](../../.github/ISSUE_TEMPLATE)                 | The issue forms, one for each kind of report    |
| [`.github/ISSUE_TEMPLATE/config.yml`](../../.github/ISSUE_TEMPLATE/config.yml) | What the issue chooser offers besides the forms |
| [`.github/DISCUSSION_TEMPLATE/*.yml`](../../.github/DISCUSSION_TEMPLATE)       | The discussion category forms, one per category |
| [`.github/VULNERABILITY_REPORT.yml`](../../.github/VULNERABILITY_REPORT.yml)   | The form of a private vulnerability report      |

---

## 🗂️ Where GitHub Finds Them

- **Each kind has its own place.** GitHub reads issue forms and `config.yml` from
  `.github/ISSUE_TEMPLATE`, discussion category forms from `.github/DISCUSSION_TEMPLATE`, and the
  vulnerability report form from the `.github` folder, as
  [Creating A Default Community Health File][gh-default] lists.
- **This repository serves them to the account.** The same page says GitHub uses the forms in the
  account's `.github` repository as defaults, and that this repository must be public.
- **A repository's own issue forms replace all of these.** Once a repository holds valid issue
  templates or configuration in its own `.github/ISSUE_TEMPLATE`, GitHub uses none of the
  defaults, as [Creating A Default Community Health File][gh-default] says. So such a repository
  needs its own accessibility report, as [Reports & Fixes][a11y-reports] sets.
- **A repository's own vulnerability report form takes precedence** over this one, as
  [Configuring Private Vulnerability Reporting][gh-pvr] says.
- **GitHub enforces a required field only in a public repository**, as the `required` key of
  [GitHub's form schema][gh-schema] says. In a private repository, the Required columns below are
  a request, not a rule.
- **Only collaborators open issues** until the owner opens them to everyone, as
  [Features][settings-features] sets. Anyone else reaches the owner through discussions.

---

## 🐛 Issue Forms

Every issue form sets its own `type:` label and `status: needs triage`, and nothing else: no `title`
prefix, no `type`, no `assignees`. GitHub adds a form's labels to each issue opened with it, and
leaves off any label the repository lacks, as [Syntax For Issue Forms][gh-issue-syntax] says.
[Labels](Labels.md) says what each label means to the workflows.

| Form                    | File                                                                                | Labels it sets                                | Title prefix, type, assignees |
| :---------------------- | :---------------------------------------------------------------------------------- | :-------------------------------------------- | :---------------------------- |
| ♿ Accessibility Report | [`Accessibility-Report.yml`](../../.github/ISSUE_TEMPLATE/Accessibility-Report.yml) | `type: accessibility`, `status: needs triage` | None                          |
| 🐛 Bug Report           | [`Bug-Report.yml`](../../.github/ISSUE_TEMPLATE/Bug-Report.yml)                     | `type: bug`, `status: needs triage`           | None                          |
| 📚 Documentation Report | [`Documentation-Report.yml`](../../.github/ISSUE_TEMPLATE/Documentation-Report.yml) | `type: documentation`, `status: needs triage` | None                          |
| ✨ Feature Request      | [`Feature-Request.yml`](../../.github/ISSUE_TEMPLATE/Feature-Request.yml)           | `type: feature`, `status: needs triage`       | None                          |
| 💡 Feedback Report      | [`Feedback-Report.yml`](../../.github/ISSUE_TEMPLATE/Feedback-Report.yml)           | `type: feedback`, `status: needs triage`      | None                          |
| ⚡ Performance Report   | [`Performance-Report.yml`](../../.github/ISSUE_TEMPLATE/Performance-Report.yml)     | `type: performance`, `status: needs triage`   | None                          |

Each form opens by naming the forms that fit other reports better, and sends a security
vulnerability to the [security policy](../../.github/SECURITY.md). Every form ends with
**☑️ Before You Submit**, whose required box asks the author to leave out private information.

### Accessibility Report

Links the [accessibility page](../../.github/ACCESSIBILITY.md), which lists private ways to report
a barrier.

| Field                              | Id          | Kind                      | Required  |
| :--------------------------------- | :---------- | :------------------------ | :-------- |
| 🔎 Before You Start                | `search`    | Checkboxes                | First box |
| 📍 Where Is It?                    | `location`  | Long text                 | Yes       |
| 🧭 What Were You Trying To Do?     | `task`      | Long text                 | Yes       |
| 🚧 What Got In The Way?            | `barrier`   | Long text                 | Yes       |
| 🚦 How Much Does It Stop You?      | `impact`    | Dropdown                  | Yes       |
| 💡 What Would Work Better For You? | `better`    | Long text                 | No        |
| ♿ What Do You Use To Get Around?  | `assistive` | Dropdown, several choices | No        |
| 🧰 What Is Your Setup?             | `setup`     | Long text                 | No        |
| 🔁 How Can Someone Else Find It?   | `steps`     | Long text                 | No        |
| 📐 Which Guideline Does It Fail?   | `guideline` | One line                  | No        |
| 💬 Anything Else?                  | `context`   | Long text                 | No        |
| ☑️ Before You Submit               | `checklist` | Checkboxes                | First box |

### Bug Report

| Field                           | Id            | Kind                      | Required  |
| :------------------------------ | :------------ | :------------------------ | :-------- |
| 🔎 Before You Start             | `search`      | Checkboxes                | First box |
| 🐛 What Happened?               | `actual`      | Long text                 | Yes       |
| ✅ What Did You Expect?         | `expected`    | Long text                 | Yes       |
| 🚦 How Much Does It Affect You? | `impact`      | Dropdown                  | Yes       |
| 🔀 Is There A Workaround?       | `workaround`  | Long text                 | No        |
| 🔁 How Can It Be Reproduced?    | `steps`       | Long text                 | Yes       |
| 📆 How Often Does It Happen?    | `frequency`   | Dropdown                  | Yes       |
| 🔖 Which Version?               | `version`     | One line                  | Yes       |
| ⏪ Did It Work Before?          | `regression`  | Dropdown                  | Yes       |
| 🖥️ Where Does It Happen?        | `surface`     | Dropdown, several choices | No        |
| 🧰 What Are You Running It On?  | `environment` | Long text                 | No        |
| 📜 Any Error Or Log Output?     | `logs`        | Long text, shown as code  | No        |
| 💬 Anything Else?               | `context`     | Long text                 | No        |
| 🙋 Would You Like To Help?      | `help`        | Checkboxes                | No        |
| ☑️ Before You Submit            | `checklist`   | Checkboxes                | First box |

### Documentation Report

| Field                         | Id          | Kind                      | Required  |
| :---------------------------- | :---------- | :------------------------ | :-------- |
| 🔎 Before You Start           | `search`    | Checkboxes                | First box |
| 📍 Where Is It?               | `location`  | Long text                 | Yes       |
| 🔖 Which Version Of The Docs? | `version`   | One line                  | No        |
| 🏷️ What's Wrong With It?      | `kind`      | Dropdown, several choices | Yes       |
| 📝 What's The Problem?        | `problem`   | Long text                 | Yes       |
| ⏳ What Did It Cost You?      | `impact`    | Long text                 | No        |
| ✏️ What Should It Say?        | `fix`       | Long text                 | No        |
| 💬 Anything Else?             | `context`   | Long text                 | No        |
| 🙋 Would You Like To Help?    | `help`      | Checkboxes                | No        |
| ☑️ Before You Submit          | `checklist` | Checkboxes                | First box |

### Feature Request

Sends an idea still taking shape to the Ideas category of the repository's discussions.

| Field                               | Id             | Kind                      | Required  |
| :---------------------------------- | :------------- | :------------------------ | :-------- |
| 🔎 Before You Start                 | `search`       | Checkboxes                | First box |
| 🎯 What Problem Would This Solve?   | `problem`      | Long text                 | Yes       |
| 🚦 How Much Would It Matter To You? | `importance`   | Dropdown                  | Yes       |
| 🔀 What Else Did You Consider?      | `alternatives` | Long text                 | No        |
| 💡 What Should Change?              | `proposal`     | Long text                 | Yes       |
| 🏁 How Would You Know It Works?     | `criteria`     | Long text                 | No        |
| ⚠️ What Could It Affect?            | `tradeoffs`    | Long text                 | No        |
| 🧩 Which Part Would It Change?      | `surface`      | Dropdown, several choices | No        |
| 🔖 Which Version Are You Using?     | `version`      | One line                  | No        |
| 💬 Anything Else?                   | `context`      | Long text                 | No        |
| 🙋 Would You Like To Help?          | `help`         | Checkboxes                | No        |
| ☑️ Before You Submit                | `checklist`    | Checkboxes                | First box |

### Feedback Report

| Field                            | Id            | Kind                      | Required  |
| :------------------------------- | :------------ | :------------------------ | :-------- |
| 🔎 Before You Start              | `search`      | Checkboxes                | First box |
| 🧭 What Were You Trying To Do?   | `goal`        | Long text                 | Yes       |
| 🚧 What Got In The Way?          | `obstacle`    | Long text                 | Yes       |
| 🚦 How Much Did It Hold You Up?  | `impact`      | Dropdown                  | Yes       |
| 📆 How Often Do You Run Into It? | `frequency`   | Dropdown                  | No        |
| 💡 What Would Make It Better?    | `improvement` | Long text                 | No        |
| 🔀 How Do You Get Around It Now? | `workaround`  | Long text                 | No        |
| 🖥️ Where Do You Use It?          | `surface`     | Dropdown, several choices | No        |
| 🔖 Which Version?                | `version`     | One line                  | No        |
| 💬 Anything Else?                | `context`     | Long text                 | No        |
| ☑️ Before You Submit             | `checklist`   | Checkboxes                | First box |

### Performance Report

| Field                           | Id             | Kind                      | Required  |
| :------------------------------ | :------------- | :------------------------ | :-------- |
| 🔎 Before You Start             | `search`       | Checkboxes                | First box |
| 🐢 What Is Slow?                | `slow`         | Long text                 | Yes       |
| 👀 What Do You Notice?          | `symptom`      | Dropdown, several choices | Yes       |
| ✅ What Did You Expect?         | `expected`     | Long text                 | Yes       |
| 🚦 How Much Does It Affect You? | `impact`       | Dropdown                  | Yes       |
| 🔁 How Can It Be Reproduced?    | `steps`        | Long text                 | Yes       |
| 📆 How Often Is It Slow?        | `frequency`    | Dropdown                  | Yes       |
| 🔖 Which Version?               | `version`      | One line                  | Yes       |
| ⏪ Was It Faster Before?        | `regression`   | Dropdown                  | Yes       |
| 📏 What Did You Measure?        | `measurements` | Long text                 | No        |
| 🧰 What Are You Running It On?  | `environment`  | Long text                 | No        |
| 💬 Anything Else?               | `context`      | Long text                 | No        |
| 🙋 Would You Like To Help?      | `help`         | Checkboxes                | No        |
| ☑️ Before You Submit            | `checklist`    | Checkboxes                | First box |

### The Issue Chooser

[`config.yml`](../../.github/ISSUE_TEMPLATE/config.yml) sets `blank_issues_enabled: false`, so the
chooser offers the forms and its links instead of a blank issue. A person with write access still
sees a blank issue, marked **Maintainers only**, as
[Configuring Issue Templates][gh-issue-config] says.

| Link                      | Goes to                                          | Says                                                          |
| :------------------------ | :----------------------------------------------- | :------------------------------------------------------------ |
| 💬 Questions & Ideas      | The [support guide](../../.github/SUPPORT.md)    | Ask, or talk an idea through, in the repository's discussions |
| 🔐 Security Vulnerability | The [security policy](../../.github/SECURITY.md) | Report it privately, never in a public issue                  |

---

## 💬 Discussion Category Forms

Each form's file name must be the slug of a discussion category, as
[Creating Discussion Category Forms][gh-discussion-forms] says, and a form may set a `title` and
`labels` as well as its `body`, as [Syntax For Discussion Category Forms][gh-discussion-syntax]
lists. None of these forms sets a title or labels, so a post takes neither.

| Form                                                                       | Category slug   | What it is for                                         | Filled in by a workflow                |
| :------------------------------------------------------------------------- | :-------------- | :----------------------------------------------------- | :------------------------------------- |
| [`announcements.yml`](../../.github/DISCUSSION_TEMPLATE/announcements.yml) | `announcements` | What is changing, who it affects, and whether to act   | Yes, for each release post             |
| [`general.yml`](../../.github/DISCUSSION_TEMPLATE/general.yml)             | `general`       | Anything that fits no other category                   | Yes, for each monthly summary          |
| [`ideas.yml`](../../.github/DISCUSSION_TEMPLATE/ideas.yml)                 | `ideas`         | An idea talked through before it becomes a request     | No                                     |
| [`q-a.yml`](../../.github/DISCUSSION_TEMPLATE/q-a.yml)                     | `q-a`           | A question, whose best reply the asker marks as answer | No: questions asked as issues go there |

[Discussion Posts](../operations/Discussion-Posts.md) fills in the Announcements and General forms,
matching each field by its id, so a form can reword or reorder its fields, but must keep those ids
and the dropdown options the posts choose, which that page lists.

### Announcements

| Field                               | Id             | Kind       | Required  |
| :---------------------------------- | :------------- | :--------- | :-------- |
| 🏷️ What Kind Of Announcement Is It? | `kind`         | Dropdown   | Yes       |
| 🔖 Version                          | `version`      | One line   | No        |
| 📅 When It Takes Effect             | `date`         | One line   | No        |
| 📢 Announcement                     | `announcement` | Long text  | Yes       |
| 👥 Who It Affects                   | `impact`       | Long text  | No        |
| 🚦 Do Readers Need To Act?          | `urgency`      | Dropdown   | Yes       |
| ✅ Action Needed                    | `action`       | Long text  | No        |
| 🔗 Links                            | `links`        | Long text  | No        |
| ☑️ Before You Post                  | `checklist`    | Checkboxes | First box |

### General

Takes problem reports, an accessibility barrier included, from anyone who can't open an issue in
the repository, as the [support guide](../../.github/SUPPORT.md) and the
[accessibility page](../../.github/ACCESSIBILITY.md) say.

| Field                       | Id          | Kind       | Required        |
| :-------------------------- | :---------- | :--------- | :-------------- |
| 🏷️ What Kind Of Post Is It? | `kind`      | Dropdown   | Yes             |
| 💬 Message                  | `message`   | Long text  | Yes             |
| 📍 When & Where             | `when`      | One line   | No              |
| 🔗 Links                    | `links`     | Long text  | No              |
| ☑️ Before You Post          | `checklist` | Checkboxes | First two boxes |

### Ideas

| Field                         | Id             | Kind       | Required        |
| :---------------------------- | :------------- | :--------- | :-------------- |
| 🏷️ What Kind Of Idea Is It?   | `kind`         | Dropdown   | Yes             |
| 🎯 Problem                    | `problem`      | Long text  | Yes             |
| 👥 Who It Would Help          | `impact`       | Long text  | No              |
| 🔀 Workarounds & Alternatives | `alternatives` | Long text  | No              |
| 💡 Idea                       | `idea`         | Long text  | Yes             |
| 🏁 How You'd Know It Worked   | `success`      | Long text  | No              |
| 🔗 Links & Examples           | `links`        | Long text  | No              |
| 🙋 What Are You Looking For?  | `looking`      | Checkboxes | No              |
| ☑️ Before You Post            | `checklist`    | Checkboxes | First two boxes |

### Q&A

| Field                         | Id          | Kind                     | Required        |
| :---------------------------- | :---------- | :----------------------- | :-------------- |
| 🏷️ What Is It About?          | `topic`     | Dropdown                 | Yes             |
| ❓ Question                   | `question`  | Long text                | Yes             |
| 🧭 What Are You Trying To Do? | `goal`      | Long text                | Yes             |
| 🔍 What You Tried             | `tried`     | Long text                | No              |
| ⚠️ What Happened Instead?     | `happened`  | Long text                | No              |
| 🪜 Steps Or A Small Example   | `example`   | Long text                | No              |
| 🧾 Error Output               | `output`    | Long text, shown as code | No              |
| 🖥️ Version And Setup          | `version`   | One line                 | No              |
| 🔗 Related Links              | `links`     | Long text                | No              |
| ☑️ Before You Post            | `checklist` | Checkboxes               | First two boxes |

---

## 🔐 Vulnerability Report Form

[`VULNERABILITY_REPORT.yml`](../../.github/VULNERABILITY_REPORT.yml) sets what a reporter fills in
through private vulnerability reporting, which only a public repository offers, as
[Configuring Private Vulnerability Reporting][gh-pvr] says. The same page says it uses the issue
form syntax, that a form GitHub cannot parse falls back to GitHub's own, and that a report sent
through the API must hold the form's required sections. It sets no labels, and asks a reporter to
name the repository when reporting here for another of the owner's. The
[security policy](../../.github/SECURITY.md) says where to report and what happens next.

| Field               | Id           | Kind      | Required |
| :------------------ | :----------- | :-------- | :------- |
| Summary             | `summary`    | Long text | Yes      |
| Steps To Reproduce  | `steps`      | Long text | Yes      |
| Impact              | `impact`     | Long text | Yes      |
| Proof Of Concept    | `proof`      | Long text | No       |
| Suggested Fix       | `fix`        | Long text | No       |
| Disclosure & Credit | `disclosure` | Long text | No       |

---

## 🧱 What A Repository Needs

| Need                     | Where it comes from                                                                                                                                                                              |
| :----------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| The labels the forms set | `LABELS` in [`repository-settings.py`](../../.github/scripts/repository-settings.py): the [settings workflow](../operations/Repository-Settings-Workflow.md) creates each one a repository lacks |
| Discussions turned on    | The same script turns Discussions on in every repository it applies the settings to                                                                                                              |
| A category for each form | GitHub's default categories: Announcements, General, Ideas, Polls, Q&A and Show and tell, as [Managing Categories For Discussions][gh-categories] lists. The script creates none                 |
| Show and tell deleted    | By hand: `BY_HAND` in the script lists `Each repository's Discussions category Show and tell, deleted: no form serves it.`                                                                       |

- **Run the settings workflow before a repository's first issue**, since an issue form leaves off
  a label the repository lacks, as [Adding & Changing Labels][labels-changing] sets out.
- **Polls stays, though no form serves it**: a poll is started there, and GitHub supports no
  category form for polls, as [Creating Discussion Category Forms][gh-discussion-forms] says.
- **A category with another slug serves no form.** Give the repository its own copy of the form,
  named for the slug, as [Replacing A Default](Community-Health-Files.md#-replacing-a-default) sets
  out. Then pass the slug to the Discussion Posts inputs `announcements-category`,
  `general-category` or `questions-category`, whose defaults are the slugs above.

---

## 🔄 Workflows That Read What A Form Sets

| Workflow                                                      | What it reads                                          | What it does with it                                                                                          |
| :------------------------------------------------------------ | :----------------------------------------------------- | :------------------------------------------------------------------------------------------------------------ |
| [Issue Status](../operations/Issue-Status.md)                 | Every label starting with `status-prefix`              | Replaces `status: needs triage`, with every other status label, as a pull request that closes the issue moves |
| [Daily Upkeep](../operations/Daily-Upkeep.md)                 | `waiting-label` and `triage-label`                     | Gives `status: needs triage` back to an issue whose author answers, and warns where the repository lacks it   |
| [Pull Request Triage](../distribution/Pull-Request-Triage.md) | `inherited-labels` on the issues a pull request closes | Copies `type: accessibility` from an Accessibility Report to the pull request that fixes it                   |
| [Discussion Posts](../operations/Discussion-Posts.md)         | The categories and forms of each slug it posts to      | Fills in the Announcements and General forms, and points an issue labeled `question` to the Q&A category      |

How triage moves an issue from `status: needs triage` on is set out in
[Triaging An Issue][labels-triage].

---

## ✏️ Changing A Form

- **Change a form and its table here together.** The tests in
  [`test_forms.py`](../../tests/test_forms.py) read every form, `config.yml` and this page. They
  fail when a form or `config.yml` holds a key its syntax page does not list, or a form an element
  type its kind does not take: an issue or discussion form takes each type
  [GitHub's form schema][gh-schema] lists, `upload` included, and the vulnerability report form
  only those [Configuring Private Vulnerability Reporting][gh-pvr] names. They fail too when a
  form gives two fields one id, writes an id with a character GitHub refuses, or sets a label
  `LABELS` lacks; when a field's label, id, kind or Required cell differs from its row here; when
  an issue form's name or labels differ from the table under Issue Forms; and when `config.yml`
  offers a blank issue or other links than [The Issue Chooser](#the-issue-chooser) lists.
- **Keep the ids Discussion Posts fills in.** The `FormContract` tests in
  [`test_discussion_posts.py`](../../tests/test_discussion_posts.py) read the real forms. They fail
  when a field or dropdown option the script fills is missing, or a field's label does not lead
  with an emoji.
- **A change to a form runs the tests.** The `test` job of
  [Integration](../../.github/workflows/.github-integration.yml) runs them when a pull request
  changes `.github/ISSUE_TEMPLATE/`, `.github/DISCUSSION_TEMPLATE/` or
  `.github/VULNERABILITY_REPORT.yml`, and on every push to a long-lived branch.
- **The tests read the files, not the forms GitHub shows**, so open a changed form on GitHub once
  the change reaches the default branch.
- **Add a label to a form only once it is in `LABELS`**, and change it in
  [Repository Labels][labels-who] first, so every repository has it.

---

## 🔗 See Also

- [Repository Labels][labels-who]: who applies which label, the forms included.
- [Accessibility][a11y-reports]: how a barrier is reported and fixed.
- [Repository Settings][settings-features]: Issues, Discussions and the Show and tell category.
- [Security & Secrets][security-reports]: how a vulnerability report is taken.
- [Labels](Labels.md): what each label means to the workflows.
- [Discussion Posts](../operations/Discussion-Posts.md): how the posts fill in the forms.
- [Repository Settings Workflow](../operations/Repository-Settings-Workflow.md): how the labels
  reach every repository.
- [Documentation](../README.md): every page about what this repository provides.

[labels-who]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#-who-applies-which
[labels-triage]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#triaging-an-issue
[labels-changing]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md#-adding--changing-labels
[a11y-reports]: https://github.com/tannergolden/standards/blob/HEAD/docs/technical/Accessibility.md#-reports--fixes
[settings-features]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Settings.md#-features
[security-reports]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md#taking-reports
[gh-default]: https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/creating-a-default-community-health-file
[gh-issue-config]: https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/configuring-issue-templates-for-your-repository
[gh-issue-syntax]: https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-issue-forms
[gh-schema]: https://docs.github.com/en/communities/using-templates-to-encourage-useful-issues-and-pull-requests/syntax-for-githubs-form-schema
[gh-discussion-forms]: https://docs.github.com/en/discussions/managing-discussions-for-your-community/creating-discussion-category-forms
[gh-discussion-syntax]: https://docs.github.com/en/discussions/managing-discussions-for-your-community/syntax-for-discussion-category-forms
[gh-categories]: https://docs.github.com/en/discussions/managing-discussions-for-your-community/managing-categories-for-discussions
[gh-pvr]: https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository

---

<div align="center">

**Every report starts on a form, with the labels triage needs.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
