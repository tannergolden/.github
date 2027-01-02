"""Release draft: opens the draft release a merged promotion or hotfix leads to, with its version
and its notes, before anything is built or tagged.

release-version.py counts the version, by the branches as the merge left them. The notes are sorted
into the groups of .github/release.yml, the file GitHub sorts its own notes by. A full release's
list each change since the last full release. GitHub's would start at the release before, a
candidate too, so those of a first release would hold nothing. A candidate's list what is new since
the candidate before it, for the people who tried that one.

A full release ships the files of the candidate it was, so they are copied onto its draft, and the
caller builds only what no candidate built: a candidate itself, or a hotfix. The files of a release
that is out are never built again.

A run started again finds the draft of the first one, or the tag, and makes no second."""

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

spec = importlib.util.spec_from_file_location(
    "release_version", Path(__file__).with_name("release-version.py")
)
version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(version)
semver = version.semver
semver.JOB = "Release draft"
code, gh, git, Refused = semver.code, semver.gh, semver.git, version.Refused

GROUPS = (".github/release.yml", ".github/release.yaml")
# The first line of the notes: the commit they are for, and a hash of the rest. It tells a later run
# whether the draft is its own, and whether a person has changed the notes, which are left alone.
MARKER = "<!-- release-notes {} {} -->\n"
MARKED = re.compile(r"<!-- release-notes ([0-9a-f]{40,64}) ([0-9a-f]{12}) -->\n")
# GitHub refuses a release whose text is longer than 125,000 characters.
LIMIT = 120_000


class Landed(NamedTuple):
    """What a merge into the pre-release or the release branch leads to: the Tag, or None for no
    release, why there is none, the tag of the last full release, the changes since, and the tag of
    the candidate a full release was, empty for any other."""

    tag: version.Tag | None
    why: str = ""
    last: str | None = None
    changes: list = []
    candidate: str = ""


def merged_by(repo, commit, branch):
    """The pull request whose merge left this commit on the branch, or None."""
    pulls = version.latest_into(repo, branch)
    return next((pull for pull in pulls if pull["merge_commit_sha"] == commit), None)


def tags_of(*args):
    """The version tags a git tag command lists, the lowest first."""
    return sorted(tag for tag in map(version.parse, git("tag", *args).decode().split()) if tag)


def landed(repo, commit, branch, branches):
    """What the merge that left COMMIT on BRANCH leads to. Raises Refused."""
    prerelease, release, long_lived = branches
    to_candidate = branch == prerelease
    wanted = [tag for tag in tags_of("--points-at", commit) if bool(tag.candidate) == to_candidate]
    later = [tag for tag in tags_of("--contains", commit) if to_candidate or not tag.candidate]
    if later and not wanted:
        return Landed(None, f"{code(version.named(*later[0]))} holds this commit already")
    pull = merged_by(repo, commit, branch)
    parents = git("log", "-1", "--format=%P", commit).decode().split()
    promoted = pull and semver.carries(repo, pull, long_lived)
    if promoted and len(parents) < 2:
        raise Refused(
            "The promotion into {} was squashed, so the branch lacks the commits it promoted. Open "
            "the promotion again, and merge it with a merge commit.",
            branch,
        )
    settings = semver.read_settings(commit)
    if wanted and to_candidate:
        # Its version stands, whatever the release branch has got since.
        tag, tip = wanted[-1], f"refs/remotes/origin/{release}"
        _, last = version.last_release(tip, settings, below=tag.core)
        changes = version.changes_since(repo, last, commit, long_lived, settings)
        return Landed(tag, "", last, changes)
    if pull is None and branch == release and len(parents) > 1:
        # Merged by hand: only a promotion brings a candidate.
        promoted = any(tag.candidate for tag in tags_of("--points-at", parents[1]))
    head, tip = (prerelease, parents[1]) if promoted and not to_candidate else ("", commit)
    label = "patch"
    if branch == release and not promoted:
        label = version.hotfix_label(repo, pull, commit, settings)
    merged = version.Pull(0, branch, head, tip, label, commit if branch == release else "")
    tag, last, changes = version.lead_to(repo, merged, branches, settings)
    if wanted:
        tag = wanted[-1]
    if tag is None:
        return Landed(None, "nothing it holds changes what ships", last, changes)
    if not to_candidate and not promoted:
        changes = version.changes_since(repo, last, commit, long_lived, settings)
    # A hotfix that ships nothing itself can take out a promotion whose release failed.
    tried = [] if to_candidate else tags_of("--merged", commit)
    tried = [version.named(*one) for one in tried if one.candidate and one.core == tag.core]
    return Landed(tag, "", last, changes, tried[-1] if tried else "")


def noted(repo, found, commit):
    """FOUND as the notes tell of it: a candidate's start at the candidate before it, once there is
    one since the last full release. One that was never published told nobody of its changes."""
    if not found.tag.candidate:
        return found
    span = ["--merged", commit, *(["--no-merged", f"refs/tags/{found.last}"] if found.last else [])]
    for tag in reversed(tags_of(*span)):
        name = version.named(*tag)
        if tag.candidate and tag != found.tag:
            if gh(f"repos/{repo}/releases/tags/{name}", absent=True) is not None:
                since = set(git("rev-list", f"refs/tags/{name}..{commit}").decode().split())
                changes = [change for change in found.changes if change.commit in since]
                return found._replace(last=name, changes=changes)
    return found


def groups(commit):
    """The groups .github/release.yml sorts notes into, as [(title, wanted labels, unwanted labels,
    unwanted authors)], and the labels and authors it leaves out of all. None in place of the groups
    where it names none."""
    names = git("ls-tree", "--full-tree", "--name-only", commit, "--", *GROUPS).decode().split()
    if not names:
        return None, set(), set()
    path = names[-1]
    try:
        found = (semver.parse(git("cat-file", "blob", f"{commit}:{path}"), path) or {})["changelog"]
        skip = found.get("exclude") or {}
        listed = [
            (
                str(group["title"]),
                set(group["labels"]),
                set((group.get("exclude") or {}).get("labels") or []),
                set((group.get("exclude") or {}).get("authors") or []),
            )
            for group in found.get("categories") or []
        ]
        return listed or None, set(skip.get("labels") or []), set(skip.get("authors") or [])
    except (KeyError, TypeError, AttributeError):
        raise semver.Unreadable(path, "it is not laid out as GitHub's release notes are") from None


def words(title):
    """A title for the notes: its code spans stay, and in the rest no character starts Markdown or
    HTML, and no @ a mention."""
    parts = re.split(r"(`[^`]+`)", " ".join(title.split()))
    for at in range(0, len(parts), 2):
        parts[at] = re.sub(r"([\\`*_{}\[\]<>#|~])", r"\\\1", parts[at]).replace("@", "@\u200b")
    return "".join(parts)


def notes(repo, name, landed, sorting):
    """The release's notes, in the form GitHub gives its own."""
    listed, unwanted, authors = sorting
    under = {title: [] for title, *_ in listed} if listed else {None: []}
    for change in landed.changes:
        labels = {label["name"] for label in change.pull["labels"]} if change.pull else set()
        author = (change.pull.get("user") or {}).get("login", "ghost") if change.pull else None
        if labels & unwanted or author in authors:
            continue
        place = next(
            (
                title
                for title, wanted, barred, others in listed or [(None, {"*"}, set(), set())]
                if (labels & wanted or "*" in wanted)
                and not labels & barred
                and author not in others
            ),
            False,
        )
        if place is False:
            continue
        line = f"* {words(change.title)}"
        if change.pull:
            line += f" by @{author} in {semver.SERVER}/{repo}/pull/{change.number}"
        under[place].append(line)
    lines = ["## What's Changed"]
    for title, changes in under.items():
        if changes:
            lines += ["", *([f"### {title}"] if title else []), *changes]
    if not any(under.values()):
        lines += ["", "Nothing the notes list, as after changes to tests alone."]
    since = f"compare/{landed.last}...{name}" if landed.last else f"commits/{name}"
    end = f"**Full Changelog**: {semver.SERVER}/{repo}/{since}"
    text = "\n".join([*lines, "", end])
    if len(text) > LIMIT:
        kept = "\n".join(lines)[:LIMIT].rsplit("\n", 1)[0]
        text = f"{kept}\n\n…and more, which the full changelog lists.\n\n{end}"
    return text + "\n"


def hashed(text):
    """What tells two texts apart, but for the blank lines around them."""
    return hashlib.sha256(text.strip().encode()).hexdigest()[:12]


def draft(repo, name, text, prerelease, commit):
    """Opens the draft of this name for this commit, or brings the one a run left up to date.
    Returns the release and what became of it."""
    pages = json.loads(gh("--paginate", "--slurp", f"repos/{repo}/releases?per_page=100"))
    found = [release for page in pages for release in page if release["tag_name"] == name]
    out = next((release for release in found if not release["draft"]), None)
    if out:
        return out, "published already"
    if len(found) > 1:
        raise Refused(
            f"{len(found)} drafts name {{}}, and only one can be published. Keep the one that "
            "holds the right files, delete the others, then run the job again.",
            name,
        )
    done, digest = "opened", hashed(text)
    if found:
        done = "a draft of an earlier run, brought up to date"
        # GitHub's editor ends lines with CRLF.
        held = (found[0]["body"] or "").replace("\r\n", "\n")
        mark = MARKED.match(held)
        theirs = mark[2] != hashed(held[mark.end() :]) if mark else bool(held)
        if theirs and (not mark or mark[1] == commit):
            return found[0], "a draft with a person's notes, left as they are"
        if mark and mark[1] != commit:
            # A release of this version that failed left it, with the files of other code.
            for asset in found[0].get("assets") or []:
                gh("-X", "DELETE", f"repos/{repo}/releases/assets/{asset['id']}", absent=True)
            done = f"a draft made for {code(mark[1][:7])}, brought over without its files"
        if theirs:
            text, digest = held[mark.end() :], mark[2]
            done += " and with a person's notes, which are worth a check"
    body = MARKER.format(commit, digest) + text
    # The draft names no commit: GitHub refuses one for a commit whose workflow files differ from
    # the default branch's. It takes a draft off its tag where an update leaves the tag out.
    fields = {"tag_name": name, "name": name, "body": body, "draft": True, "prerelease": prerelease}
    method, path = ("PATCH", f"/{found[0]['id']}") if found else ("POST", "")
    r = subprocess.run(
        ["gh", "api", "-X", method, f"repos/{repo}/releases{path}", "--input", "-"],
        input=json.dumps(fields),
        capture_output=True,
        text=True,
    )
    if r.returncode:
        error = r.stderr.strip() or f"exit code {r.returncode}"
        semver.stop(
            f"The draft could not be written: {error}",
            f"The draft for {code(name)} could not be written: {code(error)}",
        )
    return json.loads(r.stdout), done


def copy(repo, name, release, candidate):
    """Copies the files of the candidate's release onto the draft, but for those already there.
    Returns how many the candidate has."""
    held = {asset["name"]: asset.get("digest") for asset in release.get("assets") or []}
    assets = json.loads(gh(f"repos/{repo}/releases/tags/{candidate}"))["assets"]
    for asset in assets:
        digest = asset.get("digest")
        if asset["name"] in held and digest and held[asset["name"]] == digest:
            continue
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, asset["name"])
            address = f"repos/{repo}/releases/assets/{asset['id']}"
            header = ("-H", "Accept: application/octet-stream")
            r = semver.call(*header, address, reads=True, into=path)
            with open(path, "rb") as file:
                got = f"sha256:{hashlib.file_digest(file, 'sha256').hexdigest()}"
            if not r.returncode and digest and got != digest:
                semver.stop(
                    f"{asset['name']} arrived damaged from {candidate}, so it was not copied.",
                    f"{code(asset['name'])} arrived damaged from {code(candidate)}, so it was not "
                    "copied. Run the job again.",
                )
            if not r.returncode:
                put = ["gh", "release", "upload", name, str(path), "--repo", repo, "--clobber"]
                r = subprocess.run(put, capture_output=True, text=True, errors="replace")
        if r.returncode:
            error = r.stderr.strip() or f"exit code {r.returncode}"
            semver.stop(
                f"{asset['name']} could not be copied from {candidate}: {error}",
                f"{code(asset['name'])} could not be copied from {code(candidate)}: {code(error)}",
            )
    return len(assets)


def main():
    env = os.environ
    repo, commit, branch = env["REPOSITORY"], env["COMMIT"], env["BRANCH"]
    long_lived = {name.strip() for name in env["LONG_LIVED"].split(",") if name.strip()}
    branches = (env["PRERELEASE_BRANCH"], env["RELEASE_BRANCH"], long_lived)
    link = f"[`{commit[:7]}`]({semver.SERVER}/{repo}/commit/{commit})"
    facts = [("Commit", f"{link} on {code(branch)}")]
    try:
        found = landed(repo, commit, branch, branches)
        if found.tag is None:
            lead = f"This merge leads to no release: {found.why}."
            print(lead)
            semver.summary("➖", "nothing to release", lead, facts)
            return
        name = version.named(*found.tag)
        told = noted(repo, found, commit)
        text = notes(repo, name, told, groups(commit))
        release, done = draft(repo, name, text, bool(found.tag.candidate), commit)
        copied = found.candidate and release["draft"]
        files = copy(repo, name, release, found.candidate) if copied else 0
    except Refused as refused:
        print(f"::error title={semver.JOB}::{semver.escaped(refused)}")
        lead = "This merge cannot be released as it is."
        semver.summary("❌", "refused", lead, [*facts, ("Problem", refused.marked)])
        sys.exit(1)
    except semver.Unreadable as e:
        path, reason = e.args
        semver.stop(
            f"{path} cannot be read, so nothing was drafted: {reason}",
            f"{code(path)} cannot be read, so nothing was drafted: {code(reason)}",
        )
    except subprocess.CalledProcessError as e:
        semver.stop_at(e)
    version.report(found.changes)
    print(f"{name}: {done}.")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(
            f"tag={name}\nversion={version.named(found.tag.core)[1:]}\n"
            f"prerelease={'true' if found.tag.candidate else 'false'}\n"
            f"previous-tag={found.last or ''}\nrelease-id={release['id']}\n"
            f"build={'true' if release['draft'] and not found.candidate else 'false'}\n"
        )
    # Only an address on this repository's releases becomes a link.
    ours = f"{semver.SERVER}/{repo}/releases/"
    shown = release["html_url"].startswith(ours) and re.fullmatch(
        r"[\w.~/%+:-]+", release["html_url"]
    )
    facts += [
        ("Release", f"[{code(name)}]({release['html_url']}), {done}" if shown else done),
        ("Last release", code(found.last) if found.last else "none yet"),
        ("Changes", f"{len(found.changes)}, in the notes by group"),
    ]
    if told.last != found.last:
        new = f"{len(told.changes)} new since {code(told.last)}, in the notes by group"
        facts[-1] = ("Changes", f"{len(found.changes)}, with {new}")
    if copied:
        facts.append(("Files", f"{files or 'none'}, as {code(found.candidate)} has them"))
    semver.summary("✅", code(name), f"{code(name)} is ready to build, tag and publish.", facts)


if __name__ == "__main__":
    main()
