<!--
title: '🛡️ SECURITY POLICY'
description: 'How to report a security vulnerability in this repository without making it public, and what happens next. Read it before you share anything about a vulnerability you found.'
type: guide
keywords: [vulnerability, private vulnerability reporting, coordinated disclosure, advisory, cve, safe harbor]
-->

<!-- markdownlint-disable MD041 -->

<div align="center">

# 🛡️ SECURITY POLICY

<a name="top"></a>

**How to report a vulnerability in this repository without making it public.**

_Report privately. Fix first. Disclose by agreement._

</div>

---

> [!NOTE]
> This is the **default security policy** for repositories owned by
> [@tannergolden](https://github.com/tannergolden). It applies to any repository without its own
> `SECURITY.md`. Where a repository ships its own, report a vulnerability as that one says.

---

## 💡 Overview

A vulnerability is a flaw that lets someone see, change or disrupt what they should not. Ideas that
only harden something belong in this repository's discussions or issues. A flaw in someone else's
code, such as a dependency, goes to its owner.

> [!IMPORTANT]
> **Never report a vulnerability in public**: not in an issue, discussion, pull request or commit.
> Anything public tells everyone, including people who would exploit it, before a fix exists, and
> deleting it later doesn't undo that.

---

## ✅ Supported Versions

Fixes land on this repository's default branch, so code used straight from it gets them once you
pull the latest changes. If this repository publishes releases, only the latest one gets security
fixes, unless it says otherwise. A fix ships in a new release rather than changing a published one,
so update to the latest release to stay covered.

A fork or other copy keeps a flaw until whoever maintains it applies the fix, and an archived
repository gets no fixes at all. Found a vulnerability in an older release or a copy? Report it if
the latest code still has it, or if you can't tell.

---

## 🔐 Reporting A Vulnerability

### 1. Submit The Report

Use GitHub's private vulnerability reporting: open this repository's **Security and quality** tab
and select **Report a vulnerability**. Only you and this repository's maintainers see the report.

If this repository doesn't offer it,
[report it in the owner's `.github` repository](https://github.com/tannergolden/.github/security/advisories/new)
instead, naming this repository. If you have no GitHub account, contact
[@tannergolden](https://github.com/tannergolden) through any contact listed on that profile, saying
only that you have a vulnerability to report, and you'll be given a private way to send it.

### 2. What To Include

- What is affected, such as the file, feature or version.
- How to reproduce the flaw, ideally from a fresh clone, with a proof of concept if you have one.
- What an attacker could do with it, and any workaround you know.

If the vulnerability is an exposed credential, say where it is, never what it is. If an AI tool
found it, confirm the flaw yourself before you report it, say so in the report, and never let the
tool post it anywhere public.

### 3. What Happens Next

[@tannergolden](https://github.com/tannergolden) answers in the report:

- **Within 2 days**: an acknowledgment that it arrived.
- **Within 7 days**: whether it is confirmed, and how severe it is.
- **Then a fix**: within 7 days for a critical flaw or one under attack, 30 for high, 60 for medium
  and 90 for low.

You'll be kept updated in the report while the fix is made, and may be asked to check it. Any delay
is agreed with you before its deadline. Say there when you plan to make the vulnerability public;
you may be asked for more time. It stays private until the fix ships or the date you agree on,
whichever comes first.

There is no bug bounty or other payment for reports.

### 4. Credit For Reporters

If this repository is public and users must act, such as by updating, the vulnerability is
published as a security advisory once the fix ships, and the advisory credits you unless you would
rather stay anonymous. Otherwise you're credited the same way where the fix is announced, such as in
the release notes. Say in the report how you'd like to be credited.

---

## 🚫 Please Don't

- Share details of the vulnerability before the fix ships or the date you agreed on.
- Test against systems you don't own, or in ways that degrade service for others.
- Use accounts that aren't yours, or access, change or keep others' data; if you reach any, stop
  there and say so in your report.
- Trick anyone into giving you access or information, by phishing or any other means.

If you make a good-faith effort to follow this policy,
[@tannergolden](https://github.com/tannergolden) will not take legal action against you or refer you
to law enforcement over your research. If someone else does,
[@tannergolden](https://github.com/tannergolden) will make clear that you acted under this policy.

---

## 🔧 Baseline Protections

Every repository on the account has:

- **Dependabot alerts and security updates**, which warn of a dependency with a known vulnerability
  or one that is malware, and open a pull request that moves it to a fixed version.
- **Secret scanning** of every pull request and every push to a long-lived branch, for committed
  credentials, once the repository calls the account's shared checks.

A public repository also turns on private vulnerability reporting, GitHub's secret scanning with
push protection, code scanning with CodeQL, and dependency review, which flags a vulnerable
dependency a pull request adds. The **Security and quality** tab shows what is active here.

---

## 🔗 See Also

- [Support](https://github.com/tannergolden/.github/blob/HEAD/.github/SUPPORT.md): where to ask a
  question or report a problem that is not a security flaw.
- [Contributing Guidelines](https://github.com/tannergolden/.github/blob/HEAD/.github/CONTRIBUTING.md):
  how to propose and make a change in this repository.
- [Code Of Conduct](https://github.com/tannergolden/.github/blob/HEAD/.github/CODE_OF_CONDUCT.md):
  how everyone taking part behaves, and how problems are reported.

---

<div align="center">

**Proactive security. Responsible disclosure.**

[↑ Back to Top](#top)

<br />

Built with ❤️ by [@tannergolden](https://github.com/tannergolden).

</div>
