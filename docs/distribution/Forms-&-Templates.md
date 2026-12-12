<!--
title: '📋 FORMS & TEMPLATES'
description: 'How the default issue forms, discussion forms, vulnerability report form and pull request template work, what labels they need, and how to check one. Read it before you add or change a form or the template.'
type: guide
keywords: [issue forms, discussion category forms, form schema, config.yml, vulnerability reporting, labels]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📋 FORMS & TEMPLATES

<a name="top"></a>

**How the default forms and the pull request template work, and the labels they rely on.**

_A form is only as good as the labels it can set._

</div>

---

## 💡 What It Covers

Every repository without forms of its own uses the forms here, as
[Community Health Files](Community-Health-Files.md) explains. This page covers how each kind
works; the files themselves hold their fields and wording. The forms carry out the triage in
[Repository Labels][labels], the template carries out [Pull Requests & Code Reviews][prs], and the
vulnerability form carries out [Security & Secrets][security].

Every form is YAML in GitHub's form schema: a `body` of fields, such as `markdown`, `input`,
`textarea`, `dropdown` and `checkboxes`, each with its `attributes` and, where a field must be
filled, `validations`. GitHub's pages _Syntax for GitHub's form schema_, _Syntax for issue forms_
and _Syntax for discussion category forms_ define every key.

---

## 🐛 Issue Forms

- **Each form is a file in `.github/ISSUE_TEMPLATE/`**, with a `name` and `description` for the
  chooser and `labels` for its issues.
- **Every form sends its issue to triage.** It sets the `type:` label of its kind and
  `status: needs triage`, so the owner sees each new issue and the
  [Triage Workflows](../references/Triage-Workflows.md) can move it on from there.
- **`config.yml` shapes the chooser.** It turns blank issues off, so every issue starts from a form,
  and adds contact links for what never belongs in an issue, such as a question for the discussions or
  a vulnerability for the security policy.
- **The forms go all or nothing.** A repository with one issue template or `config.yml` of its own
  uses none from here, so a repository that needs one change copies them all.

---

## 💬 Discussion Forms

- **Each form is a file in `.github/DISCUSSION_TEMPLATE/`** named for a category's slug, such
  as `q-a.yml` for Q&A. A form serves only the category whose slug matches its file name, so
  renaming or deleting a category means doing the same to its form.
- **Each repository runs its own forum** in its Discussions, and the forms serve them all, as
  they serve each repository's issues. A public repository's discussions are public, so each form
  asks posters to keep anything from a private repository out of them.
- **A discussion form may set labels too**, and each must exist here and in every repository that
  takes the forms.

---

## 🔐 Vulnerability Report Form

`.github/VULNERABILITY_REPORT.yml` is the form GitHub shows when someone reports a vulnerability
through private vulnerability reporting. It works only in a repository with that turned on. The
security policy sends reports here when a repository does not take them itself, so it stays on in
this repository. GitHub's page _Customizing the vulnerability reporting form_ defines its keys.

---

## 📝 Pull Request Template

- **`.github/pull_request_template.md` is pasted into every new pull request** in a repository
  without its own. It has no frontmatter, header or footer, as
  [Document Styling & Formatting][styling] sets for a file a tool reads first.
- **Each section is a Heading 2**, with a comment saying what goes there, so a reviewer reads every
  pull request in the same order: summary, linked work, validation, risk and rollback, and
  footers.
- **The Summary's comment gives its shape and its detail**: a paragraph on why that ends by
  counting the commits, a bullet per commit led by its emoji and `type(scope)`, where to start the
  review, and a closing `Left out:` line, each naming the files, cases, reasons, edges and docs it
  covers, as [Pull Requests & Code Reviews][prs] sets out. In a promotion, the merge commit of an
  earlier promotion or back-merge gets no bullet, since each commit it brought has one; the
  `Left out:` line names it, and the count is of bullets.
- **The Validation and Risk & Rollback comments give their shapes**: Validation lists the tests
  that pin the change, the checks it passed by name and result, any run against real input, any
  `Not breaking:` line, and a closing `Not verified:` line; Risk & Rollback says who the change
  reaches and when, what could break and the sign it did, the steps after it merges, and whether a
  revert is enough.
- **Every section asks only what a bot can answer too**, since a bot's pull request is laid out in
  the same sections. So each is answered in prose, with no checkbox or field only a person can
  fill, such as a risk level, and where a bot cannot know a part, it says so rather than guess. What to check before review sits in the guidance comment instead,
  and a section is added only with a way for Bot Pull Requests to fill it.
- **The squash commit is the title alone**, with the pull request's number, which links back to
  the description. So the description is the record a later reader follows the link to, and is
  written for them as much as for the reviewer, in Markdown, since GitHub renders it.
- **Footers come last**, one line each: `Closes:` names an issue GitHub closes once the pull request
  merges into the default branch, and `BREAKING CHANGE:` marks it as breaking for Commit Lint and
  Pull Request Labels. Its example lines sit in a list inside the comment, so one left behind never
  starts a line with `BREAKING CHANGE:`.
- **It ends with `Co-Authored-By:` and `Signed-off-by:`**, as each commit does: one co-author line
  for each person or AI that shaped the change, and the sign-off last. The squash commit holds only
  the title, so no trailer lands twice.
- **It names no tool, command or number that changes.** Size limits and review rules are linked
  from the standards, and the type is left to the title, which already sets the labels and the
  release notes.
- **[Bot Pull Requests](../references/Pull-Request-Workflows.md#bot-pull-requests) fills it in** for
  every bot's pull request. It finds each section by words in its heading: summary, link, validation
  or test, risk or rollback, and footer, and AI if a repository's own template has that section. It
  fills each from facts such as the change's files, checks and commits, fills Footers from the
  `BREAKING CHANGE:`, `Refs:` and `Closes:` lines the commits carry or leaves it out, says why a
  section it does not recognize is empty, and leaves the comments out, so a section added to the
  template later never breaks a bot's pull request.

---

## 🔖 Labels They Need

GitHub adds a label only where it already exists, and drops a missing one without a word. So every
label a form sets must exist in this repository and in each repository that takes the forms.

| Source            | Labels                                                    |
| :---------------- | :-------------------------------------------------------- |
| Each issue form   | The `type:` label of its kind, and `status: needs triage` |
| A discussion form | Any label it names                                        |
| `config.yml`      | None                                                      |

Take each label, with its color and description, from [Repository Labels][labels], and list it for
the owner when a form adds one: creating a label is the owner's call. The shared workflows need more
labels, listed in [Maintaining This
Repository](../operations/Maintaining-This-Repository.md#-labels-every-caller-needs).

---

## ✅ Checking A Form

1. **Run the schema checks** that [AGENTS.md](../../AGENTS.md) lists for each changed form, the
   chooser's `config.yml` included.
2. **Open each changed form on GitHub, on its branch, before it merges.** GitHub reports a form's
   mistakes only there, when the file is edited or viewed, and a merge puts the form in front of
   every repository at once.

---

## 🔗 See Also

- [Community Health Files](Community-Health-Files.md): how GitHub picks the files these sit beside.
- [Triage Workflows](../references/Triage-Workflows.md): what happens to an issue after its form.
- [Repository Labels][labels]: every label, and when to apply it.

[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[prs]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Pull-Requests-&-Code-Reviews.md
[security]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Security-&-Secrets.md
[styling]: https://github.com/tannergolden/standards/blob/HEAD/docs/technical/Document-Styling-&-Formatting.md

---

<div align="center">

**Every issue starts from a form, and every form ends in triage.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
