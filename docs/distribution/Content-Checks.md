<!--
title: '📝 CONTENT CHECKS'
description: 'How the Content Checks workflow runs Prose lint, License check and Merge conflict on each pull request and push: what each job reads, writes and fails on, what its run summary shows, and how to fix each failure. Read it when one of its checks fails, or before you call the workflow or change it.'
type: reference
keywords: [prose lint, license check, merge conflict, markdownlint, prettier, typos, lychee, spdx]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 📝 CONTENT CHECKS

<a name="top"></a>

**Checks a repository's Markdown and license, and labels each pull request that conflicts.**

_Plain words, the license the owner chose, and a conflict label that stays true._

</div>

---

## 💡 What It Does

The **Content Checks** workflow, [`content-checks.yml`](../../.github/workflows/content-checks.yml),
holds the jobs a repository runs on each pull request and push. They share one file because they
run on the same events, as [Grouping Shared Jobs By Event][grouping] sets out, so the Actions list
stays short. Each job runs on every pull request and every push to a branch, so none lists as
skipped, and each keeps its own permissions and inputs.

- **Prose lint** checks the Markdown against [Document Styling & Formatting][styling]: its
  structure, layout, spelling and links, and the writing rules no linter knows.
- **License check** checks that the repository's license is the one its owner chose, as
  [The License][license] sets out.
- **Merge conflict** keeps the conflict label true on each open pull request, as
  [Repository Labels][labels] sets.

In this repository, the 🔀 Pull Request and 📤 Push callers call it, as
[Callers](../references/Callers.md) shows. This page says how each job works, and the standards say
why.

---

## ✅ The Checks

### Prose Lint

Prose lint checks the files that `include` matches, every Markdown file the repository tracks unless
the caller names others. It leaves out what `exclude` matches, and every `node_modules` folder. It
also leaves out symbolic links, since the file a link leads to is checked under its own name: a file
`include` does not match stays unchecked, linked or not. Each line of either is one glob, read
without the spaces around it, and a line that holds a comma warns, since it is most likely two
globs. An `include` with no glob checks no file, and one whose globs match no tracked file checks
none and warns. Each check below runs whatever the others find, so one run reports every problem.
Only markdownlint and Prettier wait on Configuration, since they would read what it refuses:

| Check                  | Tool                                              | Fails on                                                      |
| :--------------------- | :------------------------------------------------ | :------------------------------------------------------------ |
| Configuration          | The job's own scan                                | A markdownlint or Prettier configuration that would load code |
| markdownlint           | markdownlint-cli2, in a container with no network | An error. Warnings alone pass, marked ⚠️ in the summary       |
| Prettier               | Prettier, with `--check`                          | A file Prettier would format another way, or cannot parse     |
| Spelling               | typos                                             | A misspelled word, in a file or in its name                   |
| Links                  | lychee, resolving `/` from the repository root    | A broken link or anchor                                       |
| Characters and phrases | The job's own scan                                | A forbidden character, or a banned phrase outside code        |

The repository's own files and the inputs change each check:

- **Configuration** reads each markdownlint and Prettier configuration the repository tracks, in any
  folder, each `package.json` and `package.yaml`, and the file `markdownlint-config` names, whatever
  its name or folder. It refuses a configuration written in JavaScript or TypeScript, and a
  `markdownlint-config` file whose name does not end in `.json`, `.jsonc`, `.yaml` or `.yml`. It
  also refuses one that loads plugins, custom rules or formatters, extends anything but a JSON or
  YAML file, or names a shared configuration package. A tagged YAML value, such as `!!str 123`,
  counts as a package name, since a tag can make a number a string. So does any value in a file with
  a `%TAG` directive, which renames the tags. A `package.yaml` that mentions prettier or holds a
  backslash is refused too, since the job cannot read one as Prettier does. The job runs none of the
  repository's code, as [What A Repository May Change][may-change] sets out. To keep a plugin for
  the repository's own code, leave it out of these files. Pass it to the repository's own format
  command with `--plugin`, or with `--config` and a file of another name, such as
  `tools/prettier-app.json`, that repeats the rules. A configuration in a folder `exclude` leaves
  out is read too.
- **markdownlint** reads the file `markdownlint-config` names. Without one, it reads the
  repository's own `.markdownlint-cli2` file at the root, ending in `.jsonc` or `.yaml`, or its
  `.markdownlint` file, ending in `.jsonc`, `.json`, `.yaml` or `.yml`. A `globs` setting there adds
  no file, since the inputs say which files are checked. Without those files, it uses the job's
  default: markdownlint's rules, with line length (MD013), inline HTML (MD033) and first-line
  heading (MD041) off. The indent of a nested list (MD007) is off too, since Prettier sets it.
- **Prettier** reads the repository's own Prettier configuration, takes the indent from its
  `.editorconfig` where that sets one, and checks with `--single-quote` unless
  `prettier-single-quote` is `false`.
- **Spelling** runs unless `check-spelling` is `false`. A `_typos.toml`, `typos.toml` or
  `.typos.toml` adds words and paths to leave alone. Where there is none, typos reads its table in
  `Cargo.toml`, or else in `pyproject.toml`.
- **Links** runs unless `check-links` is `false`. It checks each link to a file in the repository,
  written as a path, and each anchor, in the same file or another. By default it fetches no link to
  another site, so a merge never waits on one. A caller that wants links to other sites checked
  passes `check-external-links: true`, and lychee then fetches each one, in every file it checks, on
  every run. A link written as a full address counts as one to another site, even where it leads to
  the repository's own files. A `lychee.toml` or `.lycheeignore` at the root narrows it. Where there
  is no `lychee.toml`, lychee reads its settings in `Cargo.toml`, or else in `pyproject.toml`, or
  else in `package.json`. By default a `scheme` setting does not leave out links to files. A
  `preprocess` setting has no effect, since the program it names would be the repository's code. The
  job hands lychee the run's token, so checking links to GitHub does not hit GitHub's rate limit.
- **Characters and phrases** fails on a character from `forbidden-characters` anywhere in a file,
  code included: by default, the em dash (U+2014). The input holds its characters written together,
  so a comma or space between them is forbidden too. It fails on a phrase from `banned-phrases`,
  matched whole and in any case, outside fenced and inline code, link targets, HTML tags and bare
  URLs. It reads each line on its own, so inline code or a tag that runs over two lines counts as
  prose. The default list is Document Styling's [Plain Words][plain-words] and
  [Inclusive Words][inclusive-words], less the words that need a reader's judgment, which review
  checks. An empty `banned-phrases` turns the phrase check off. To allow a phrase the list bans,
  name it in `allowed-phrases`, one to a line and in any case. Each form of a word is an entry of
  its own, so name each form the files use. The summary names an entry that is not on the list, such
  as a mistyped one, since it allows nothing.

Spelling and the default phrases read English only. So leave a page in another language, such as
`README.fr.md`, out of every check with `exclude`. An `extend-exclude` in `_typos.toml` leaves it
out of spelling alone.

Each tool is pinned by hash: markdownlint-cli2's container image by digest, and the Prettier, typos
and lychee downloads by SHA-256. Docker Hub can refuse a pull for a while, so the job pulls the
image up to three times, 30 seconds apart, before markdownlint runs. The job reads text files,
fetches their links to other sites only where `check-external-links` is `true`, and changes nothing
in the repository. It runs the same way on a push, on a promotion, and on a pull request from a
fork or from Dependabot.

Its run summary opens with the result, such as `Prose lint: 3 problems in 2 files`. It then counts
the files by extension, gives the `include` and `exclude` globs, and lists the files in a collapsed
section. Each check then has a section with its tool's version, the configuration it read, and a
table of what it found. A check shows as off when its input turns it off, and as not run when
Configuration did not pass. A long list is cut short, and the log holds all of it.

### License Check

License check asks GitHub, through the API, which license it detects: at a pull request's merge
commit, or at the pushed commit on a push. It compares the answer with `expected-license`:

- **An SPDX identifier, such as `MIT`,** passes when GitHub detects exactly that identifier, case
  included. It fails when GitHub detects another license, or none. A call to GitHub that fails
  counts as no license, and the annotation and the summary quote its error. `NOASSERTION` is
  GitHub's answer for a license file it cannot match, such as an edited MIT text or a license
  outside its short list. A caller that passes `NOASSERTION` accepts any text GitHub cannot match.
- **`none`, in any case,** passes when GitHub detects no license and no license file sits at the
  root: no file whose name starts with `LICENSE`, `LICENCE` or `COPYING`, in any case. The README
  must also hold the words in `rights-statement`, in any case and over line breaks. The job reads
  the README it finds first in `.github`, the root, then `docs`, the order GitHub follows to show
  one. In a folder with more than one, such as a translation, it reads `README.md`, or else the
  first by name. A blank `rights-statement` fails, since every README would hold it.

It reads the README from the checkout, and checks the repository's own license alone: a dependency's
license is for Dependency Review to check. No configuration file changes it, only
`expected-license` and `rights-statement`. It changes nothing, and runs the same way on a promotion
and on a pull request from a fork or from Dependabot.

Its run summary gives the result, such as `License check: MIT`. It then names the license expected,
what GitHub detects and in which file, the license files at the root, and the commit checked. Where
`none` is expected, it also names the README it read. The summary is written however the check
ends, and says so when Check out fails before the check starts.

### Merge Conflict

Merge conflict keeps the label `conflict-label` names, `status: conflict` by default, true on each
open pull request. A pull request whose branch conflicts with its base carries it, and loses it once
the conflict is resolved. The job reads only what GitHub reports about each pull request, and writes
only that label. It finds the label in any letter case, as GitHub does. No configuration file
changes it, only `conflict-label`.

- **On a push to a branch**, it checks every open pull request into that branch, since moving the
  base is what makes most conflicts. On a push that deletes the branch, it checks nothing.
- **On a pull request**, a promotion included, it checks that pull request alone. GitHub starts no
  run while a pull request conflicts with its base. So one opened or pushed into conflict takes the
  label at the next push to that base.
- **On a pull request from a fork**, it checks nothing. The run's token is read-only, so it leaves a
  notice and passes, and the next push to the base labels the pull request.
- **On a pull request from Dependabot**, it checks and labels the pull request as any other.

A pull request conflicts when GitHub reports that it cannot merge, whatever its merge state, a draft
included. The job adds the label to each one that conflicts, and removes it from each one that no
longer does. GitHub works out in the background whether a pull request can merge. The job asks again
about each one it does not know yet, all together, for up to five minutes. So each push asks GitHub
about every open pull request into the branch, up to six times each. One still unknown, or one that
has closed, keeps its label as it is.

A conflict never fails the job: it passes, marked ⚠️, with the label set. It also passes, and
labels nothing, when the repository has pull requests turned off or no open pull request targets
the branch. It warns, and labels nothing, when the repository lacks the label, which must already
exist. Only a `404` for the label means it is missing. Any other error there fails the job, as an
error from another of its calls does, or a fault in the step. The summary then keeps what it did
before.

Its run summary names the event and the label, and the pull requests it added the label to or
removed it from. A table lists each pull request checked, in the order GitHub listed them. Each row
gives its title, whether it can merge, with GitHub's merge state such as `dirty`, and what the run
did to its label.

---

## 🎛️ Inputs & Outputs

Every input is optional unless the table says Required, and a caller passes one under `with:`. The
one Required, `expected-license`, takes the SPDX identifier of the repository's license, such as
`MIT` or `Apache-2.0`, or `none` where the repository grants no license. With `markdownlint-config`
empty, markdownlint reads the repository's own file at the root, and the other tools read theirs as
[Prose Lint](#prose-lint) sets out.

<!-- generated by tests/doc_blocks.py from content-checks.yml: inputs -->

| Input                   | Type    | Default                                                                        | Description                                                                                                                                                                                                                                                                                                                                                                                                                           |
| :---------------------- | :------ | :----------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `include`               | string  | `**/*.md`                                                                      | Newline-separated globs of the Markdown files to check. Empty checks none.                                                                                                                                                                                                                                                                                                                                                            |
| `exclude`               | string  | Empty                                                                          | Newline-separated globs to leave out, such as vendored or generated files. Empty for none. node_modules is always left out.                                                                                                                                                                                                                                                                                                           |
| `markdownlint-config`   | string  | Empty                                                                          | Path to a JSON or YAML markdownlint configuration file. Empty uses the repository's own when it has one at its root, and otherwise markdownlint's rules with line length (MD013) and inline HTML (MD033) off, as Document Styling sets, and first-line heading (MD041) off for every file, which Document Styling allows in place of each page's suppression. The indent of a nested list (MD007) is off too, since Prettier sets it. |
| `check-spelling`        | boolean | `true`                                                                         | Check spelling with typos. A \_typos.toml, typos.toml or .typos.toml in the repository adds words and paths to leave alone, or else typos' table in Cargo.toml or pyproject.toml.                                                                                                                                                                                                                                                     |
| `check-links`           | boolean | `true`                                                                         | Check links and anchors with lychee, resolving '/' from the repository root. A lychee.toml at the root narrows it, or else lychee's table in Cargo.toml or pyproject.toml, or its key in package.json. A .lycheeignore narrows it too.                                                                                                                                                                                                |
| `check-external-links`  | boolean | `false`                                                                        | Also fetch links to other sites. False checks only links within the repository.                                                                                                                                                                                                                                                                                                                                                       |
| `prettier-single-quote` | boolean | `true`                                                                         | Check with Prettier's --single-quote, which wants single quotes in front matter, link titles and the code blocks Prettier formats.                                                                                                                                                                                                                                                                                                    |
| `forbidden-characters`  | string  | `U+2014`                                                                       | Characters that may not appear anywhere in the checked files, written together: a comma or space between them is forbidden too. In YAML, "\u2014\u2013" forbids the em and en dashes. Empty for none. The default is the em dash (U+2014), which Document Styling forbids.                                                                                                                                                            |
| `banned-phrases`        | string  | The list in [`content-checks.yml`](../../.github/workflows/content-checks.yml) | Newline-separated words and phrases that may not appear outside code and link targets, matched whole and in any case. Empty turns the check off. The default is Document Styling's Plain Words and Inclusive Words lists. 'Leverage' as a noun, and 'simple', 'easy' and 'quick', need a reader's judgment, so review checks them.                                                                                                    |
| `allowed-phrases`       | string  | Empty                                                                          | Newline-separated entries to take out of banned-phrases, in any case, so a caller that allows one keeps the rest of the default list without a copy of it. Empty for none.                                                                                                                                                                                                                                                            |
| `expected-license`      | string  | Required                                                                       | The SPDX identifier the repository's license must have, such as MIT or Apache-2.0, or none for a repository that grants no license.                                                                                                                                                                                                                                                                                                   |
| `rights-statement`      | string  | `all rights reserved`                                                          | With expected-license none, words the README must contain, matched in any case and over line breaks, that tell readers no license is granted. A blank value fails.                                                                                                                                                                                                                                                                    |
| `conflict-label`        | string  | `status: conflict`                                                             | The label a conflicting pull request carries. It must already exist in the repository. Empty is not supported.                                                                                                                                                                                                                                                                                                                        |

<!-- end of generated block -->

<!-- generated by tests/doc_blocks.py from content-checks.yml: outputs -->

It sets no outputs.

<!-- end of generated block -->

---

## 🔐 Permissions

Each job asks only for what the table below shows. The calling job grants what its jobs ask for, as
[The Universal Rules][rules] set out. A run that a pull request from a fork starts carries a
read-only token. Prose lint and License check only read, so they run on it as on any other pull
request. Merge conflict cannot set a label with that token, so it leaves the pull request to the
next push to its base. A run that Dependabot starts holds what the calling job grants, as GitHub's
page _Troubleshooting Dependabot on GitHub Actions_ explains, so Merge conflict labels its pull
request as any other.

<!-- generated by tests/doc_blocks.py from content-checks.yml: jobs -->

| Job            | ID               | Asks for                                                                  |
| :------------- | :--------------- | :------------------------------------------------------------------------ |
| Prose lint     | `prose-lint`     | `contents: read`: check out the repository                                |
| License check  | `license-check`  | `contents: read`: check out the repository                                |
| Merge conflict | `merge-conflict` | `pull-requests: write`: read each pull request and set its conflict label |

<!-- end of generated block -->

---

## 📞 Calling It

Another repository calls it from its own callers for the same events, at a release's version tag, as
[Pinning A Release][pinning] sets out. This is the calling job, and its name is the first half of
each check name, such as `content-checks / Prose lint`. It must pass `expected-license`, which has
no default, since only the repository can state its license, as [The Universal Rules][rules] set
out.

<!-- generated by tests/doc_blocks.py from content-checks.yml: calling-job -->

```yaml
jobs:
  content-checks:
    name: content-checks
    permissions:
      contents: read # check out the repository
      pull-requests: write # read each pull request and set its conflict label
    uses: tannergolden/.github/.github/workflows/content-checks.yml@<version>
    with:
      expected-license: <expected-license>
```

In 🔀 Pull Request, add `if: github.event.pull_request.state == 'open'`, so it skips on a closed pull request. Leave it out of 📤 Push, where it would skip every run.

<!-- end of generated block -->

---

## 🧯 Troubleshooting

| The run says                                                                                                                      | Because                                                                                                                                                                | Do this                                                                                                                                                                                                                                                                                                                                                 |
| :-------------------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `<file> is a JavaScript or TypeScript configuration. …`                                                                           | A configuration in JavaScript or TypeScript is code, and the job runs none of the repository's code                                                                    | Rewrite it as a JSON or YAML file that sets rules only. To keep a plugin, see Configuration under [Prose Lint](#prose-lint)                                                                                                                                                                                                                             |
| `<file> is not a .json, .jsonc, .yaml or .yml file. …`                                                                            | `markdownlint-config` names a file that is not JSON or YAML, such as a `.cjs` file markdownlint would run                                                              | Name a JSON or YAML file that sets rules only                                                                                                                                                                                                                                                                                                           |
| `<file> loads plugins, custom rules or formatters. …` or `package.json sets a Prettier configuration that loads plugins. …`       | The configuration names `customRules`, `markdownItPlugins`, `outputFormatters` or `plugins`                                                                            | Remove those settings, and keep the rules alone. To keep a plugin, see Configuration under [Prose Lint](#prose-lint)                                                                                                                                                                                                                                    |
| `<file> extends <target>, which is not a JSON or YAML file. …`                                                                    | Its `extends` names a package or a code file                                                                                                                           | Extend a JSON or YAML file instead, or copy in the rules you need                                                                                                                                                                                                                                                                                       |
| `<file> names a shared configuration package. …` or `package.json names a shared Prettier configuration package. …`               | A `.prettierrc` file, or the `prettier` key of `package.json`, holds only the name of a package. In YAML, a tag before the value, or a `%TAG` directive, counts as one | Write the settings themselves in its place, with no tag before them. To keep a plugin the package loads, see Configuration under [Prose Lint](#prose-lint)                                                                                                                                                                                              |
| `package.yaml mentions prettier. …` or `package.yaml holds a backslash, which YAML can use to spell prettier. …`                  | The job cannot read a `package.yaml` as Prettier does, so it refuses any that could set Prettier's configuration                                                       | Move Prettier's settings to `.prettierrc.json`, and a manifest that lists prettier to `package.json`                                                                                                                                                                                                                                                    |
| `markdownlint: <n> problems in <m> files`                                                                                         | A file breaks a markdownlint rule                                                                                                                                      | Fix each line the summary's table lists, by the rule it names. Leave out a generated file with `exclude`, such as a `CHANGELOG.md` in the Keep a Changelog form, whose headings repeat                                                                                                                                                                  |
| `Not formatted as Prettier formats it`                                                                                            | Prettier would format the file another way                                                                                                                             | Format the file with Prettier, using the options the summary lists                                                                                                                                                                                                                                                                                      |
| `Prettier: <n> problems in <m> files`, with Prettier's own error                                                                  | Prettier cannot parse the file                                                                                                                                         | Fix the error the row quotes                                                                                                                                                                                                                                                                                                                            |
| `'<word>' should be <correction>.` or `'<word>' in the file name should be <correction>.`                                         | typos reads the word as a misspelling                                                                                                                                  | Correct the word or the file name; where the word is right, add it to `_typos.toml`                                                                                                                                                                                                                                                                     |
| `'<word>' is misspelled, and typos has no suggestion.` or `'<word>' in the file name is misspelled, and typos has no suggestion.` | The repository's typos configuration marks the word as never valid, so typos offers no correction                                                                      | Replace the word or rename the file. Where the word is right, remove the blank correction that marks it in the typos configuration                                                                                                                                                                                                                      |
| `typos failed with exit code <n>.`                                                                                                | typos could not run, such as on a broken configuration                                                                                                                 | Fix what the summary quotes from typos                                                                                                                                                                                                                                                                                                                  |
| `lychee exited with 2; the log above lists each broken link, or says why lychee could not run.`                                   | A link or an anchor is broken                                                                                                                                          | Fix or remove each link the summary lists; a `.lycheeignore` at the root narrows the check                                                                                                                                                                                                                                                              |
| `lychee exited with 2; …`, for a correct link to a heading that holds an emoji                                                    | The emoji holds a mark no one sees, U+FE0F or U+200D. GitHub keeps it in the anchor, as `%EF%B8%8F` or `%E2%80%8D`, and lychee drops it                                | Give the heading an emoji without the mark, or put `<a name="…"></a>` above it and link to that name. A link from another page that only drops the mark passes here and leads nowhere on GitHub                                                                                                                                                         |
| `lychee exited with <n>; …`, with a code other than 2                                                                             | lychee could not run, such as with code 3 on a broken configuration file                                                                                               | Fix what the summary quotes from lychee, such as `lychee.toml`                                                                                                                                                                                                                                                                                          |
| `U+2014 is not allowed; use a comma, colon, parentheses or a spaced hyphen.`                                                      | The line holds a character from `forbidden-characters`, in code or prose                                                                                               | Replace it with a comma, colon, parentheses or a spaced hyphen                                                                                                                                                                                                                                                                                          |
| `U+002C is not allowed; …` or `U+0020 is not allowed; …`                                                                          | `forbidden-characters` holds a comma or space, as when its characters are written as a list                                                                            | Write the characters together, with nothing between them                                                                                                                                                                                                                                                                                                |
| `'<phrase>': say it plainly.`                                                                                                     | The line holds a phrase from `banned-phrases`, outside code                                                                                                            | Say it in plain words. To name the phrase itself, put it in inline code. Where the repository needs the word, name it in `allowed-phrases`                                                                                                                                                                                                              |
| `<step> failed, so no check ran; its log says why.`                                                                               | Check out, Set up Node.js or List the files failed                                                                                                                     | Read that step's log for the cause                                                                                                                                                                                                                                                                                                                      |
| `Its step, <step>, stopped with exit code <n>: …` or `Its step, <step>, failed before it finished; …`                             | A tool could not run, or its step failed before the tool ran                                                                                                           | Fix the cause the summary quotes, or the step's log gives, such as a broken configuration file                                                                                                                                                                                                                                                          |
| `Its step, Run markdownlint, stopped with exit code <n>: …`, with the error `EROFS`                                               | The markdownlint configuration sets `fix: true`, but markdownlint sees the checkout read-only                                                                          | Take `fix` out of the configuration, and pass `--fix` when you run markdownlint-cli2 yourself                                                                                                                                                                                                                                                           |
| `Its step, Run markdownlint, could not pull markdownlint-cli2's image in three tries: …`                                          | Docker Hub refused or failed each of the three pulls, so markdownlint did not run                                                                                      | Run the job again later; the summary quotes Docker's last error, and `www.dockerstatus.com` lists outages                                                                                                                                                                                                                                               |
| `Its step, <step>, failed before it finished; …`, where the step's log shows a failed download                                    | npm holds Prettier, GitHub lychee and PyPI typos, and one may be down. With PyPI down, pip says `No matching distribution found`                                       | Run the job again later; `status.npmjs.org`, `www.githubstatus.com` and `status.python.org` list outages                                                                                                                                                                                                                                                |
| `Prose lint: include matches no file` or `No tracked file matches the include globs, so no file was checked.`                     | No tracked file matches any glob in `include`, such as a mistyped one, so the job checked nothing, and passes                                                          | Correct the globs the summary lists, one to a line                                                                                                                                                                                                                                                                                                      |
| `The <input> line '<line>' holds a comma, but each line is one glob. Write one glob a line.`                                      | A line of `include` or `exclude` holds a comma: most likely two globs, read as one that matches no file                                                                | Write one glob a line. A glob that holds a comma on purpose matches as written                                                                                                                                                                                                                                                                          |
| `Prose lint: no files to check`                                                                                                   | `include` names no glob, or `exclude` leaves out every file it matches, or it matches only symbolic links. The job passes                                              | Check the globs the summary lists, if files should have been checked                                                                                                                                                                                                                                                                                    |
| `GitHub detects no license file; the repository's license is <id>.`                                                               | GitHub detects no license at the commit checked                                                                                                                        | Add the license file at the root, as [The License][license] sets out                                                                                                                                                                                                                                                                                    |
| `The license call failed (<error>), which this check counts as no license; the repository's license is <id>.`                     | The call that asks GitHub for the license failed, such as with a server error, so the check could not tell                                                             | Run the job again; the error in the parentheses says why the call failed                                                                                                                                                                                                                                                                                |
| `GitHub detects the license as <id>, but the repository's license is <id>.`                                                       | The license file holds another license, or `expected-license` differs from GitHub's identifier, case included                                                          | Correct whichever is wrong: the license file, or the identifier the caller passes                                                                                                                                                                                                                                                                       |
| `GitHub detects the license as <id>, …`, with `NOASSERTION` as the identifier                                                     | GitHub found a license file and could not match its text to a license it knows                                                                                         | Restore the license's standard text, or pass `NOASSERTION` for a license GitHub does not know                                                                                                                                                                                                                                                           |
| `This repository grants no license, yet it holds <file>.`                                                                         | `expected-license` is `none`, but a license file sits at the root, or GitHub detects one                                                                               | Remove the license file, or pass its SPDX identifier in `expected-license`                                                                                                                                                                                                                                                                              |
| `The README must say '<words>', so readers know no license is granted.`                                                           | The README in `.github`, the root or `docs` lacks the words in `rights-statement`, or there is none                                                                    | Add the words to the README, as [The License][license] sets out                                                                                                                                                                                                                                                                                         |
| `rights-statement is blank, so any README would pass. …`                                                                          | The caller passes `rights-statement` with nothing in it but space                                                                                                      | Pass the words the README must say, or leave the input out for `all rights reserved`                                                                                                                                                                                                                                                                    |
| `License check: could not finish`                                                                                                 | Check out failed, or the check stopped before it reached a result                                                                                                      | Read the step's log for the cause                                                                                                                                                                                                                                                                                                                       |
| `The label '<label>' does not exist here, so none is set.`                                                                        | The repository lacks the conflict label, so the job checked no pull request, and passes                                                                                | Run the [settings workflow](../operations/Repository-Settings-Workflow.md), which creates each shared label a repository lacks                                                                                                                                                                                                                          |
| `A pull request from a fork is labeled on the next push to its base, since this run's token is read-only.`                        | The run a fork's pull request starts cannot set a label, and the job passes                                                                                            | Wait for the next push to the base, which checks the pull request                                                                                                                                                                                                                                                                                       |
| `#<n> conflicts, labeled` or `<k> of <n> pull requests conflict`                                                                  | GitHub reports that the branch cannot merge into its base, and the job passes                                                                                          | Rebase a topic branch onto its base and resolve the conflict there: GitHub's **Resolve conflicts** button adds a `Merge branch …` commit, which Conventional commits fails. On a `chore/back-merge-<x>-<y>-<z>` branch, make the merge of `Release` again on the current base, since a rebase drops it. The next run that checks it takes the label off |
| `#<n>: mergeability unknown, so its label is left as it is.`                                                                      | GitHub had not worked out whether it can merge when the job stopped asking, about a minute in for one pull request and five minutes at most for many                   | Wait for the next run that checks it, which sets the label                                                                                                                                                                                                                                                                                              |
| None of these checks start on a pull request                                                                                      | GitHub starts no run for a pull request while it conflicts with its base                                                                                               | Resolve the conflict and push, which starts them                                                                                                                                                                                                                                                                                                        |
| `The call <call> failed: <error>.`                                                                                                | GitHub answered a call with an error, such as anything but a `404` for the label, so the job failed                                                                    | Run the job again; the summary lists what the run did before the call failed                                                                                                                                                                                                                                                                            |
| `The call <call> failed: <error>.`, where the error names a rate limit                                                            | A repository's runs share 1,000 calls to GitHub an hour. With many pull requests open, about 20 merges within an hour can use them up                                  | Wait for the hour to end, then run the failed jobs again                                                                                                                                                                                                                                                                                                |
| `The step stopped on <error>: …`                                                                                                  | The step met a fault of its own, and the log holds the traceback                                                                                                       | Read the traceback in the step's log                                                                                                                                                                                                                                                                                                                    |

---

## 🔗 See Also

- [Document Styling & Formatting][styling]: the writing rules Prose lint checks, and the tools that
  check a document.
- [Repository Hygiene][hygiene]: the license file, or the README line, each repository holds.
- [Repository Labels][labels]: the `status: conflict` label, and who applies it.
- [Universal Workflows][universal]: why these jobs share one file, and how a repository calls them.
- [Repository Settings Workflow](../operations/Repository-Settings-Workflow.md): how the shared
  labels reach every repository.
- [Callers](../references/Callers.md): which of this repository's callers run it, and what each
  grants.
- [Documentation](../README.md): every page about what this repository provides.

[styling]: https://github.com/tannergolden/standards/blob/HEAD/docs/technical/Document-Styling-&-Formatting.md
[plain-words]: https://github.com/tannergolden/standards/blob/HEAD/docs/technical/Document-Styling-&-Formatting.md#plain-words
[inclusive-words]: https://github.com/tannergolden/standards/blob/HEAD/docs/technical/Document-Styling-&-Formatting.md#inclusive-words
[hygiene]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md
[license]: https://github.com/tannergolden/standards/blob/HEAD/docs/operations/Repository-Hygiene.md#the-license
[labels]: https://github.com/tannergolden/standards/blob/HEAD/docs/references/Repository-Labels.md
[universal]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md
[grouping]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#grouping-shared-jobs-by-event
[rules]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#-the-universal-rules
[may-change]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#what-a-repository-may-change
[pinning]: https://github.com/tannergolden/standards/blob/HEAD/docs/distribution/Universal-Workflows.md#pinning-a-release

---

<div align="center">

**Every pull request and push, read for its words, its license and its conflicts.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
