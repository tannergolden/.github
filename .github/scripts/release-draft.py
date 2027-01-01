"""Release draft: opens the draft release a merged promotion or hotfix leads to, with its version
and its notes, before anything is built or tagged.

release-version.py counts the version, by the branches as the merge left them. The notes list each
change since the last full release, sorted into the groups of .github/release.yml, the file GitHub
sorts its own notes by. GitHub's notes start at the release before, a candidate too, so those of a
first release would hold nothing, while these always hold what the version counts.

A full release ships the files of the candidate it was, so they are copied onto its draft, and the
caller builds only what no candidate built: a candidate itself, or a hotfix.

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
# What marks the notes as this job's, so a run started again writes them again. Notes a person wrote
# are left alone.
MARKER = "<!-- release-notes -->"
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
    if pull is None and branch == release and len(parents) > 1:
        # Merged by hand: only a promotion brings a candidate.
        promoted = any(tag.candidate for tag in tags_of("--points-at", parents[1]))
    head, tip = (prerelease, parents[1]) if promoted and not to_candidate else ("", commit)
    label = version.label_of(label["name"] for label in (pull or {"labels": []})["labels"])
    merged = version.Pull(0, branch, head, tip, label, commit if branch == release else "")
    tag, last, changes = version.lead_to(repo, merged, branches, settings)
    if wanted:
        tag = wanted[-1]
    if tag is None:
        return Landed(None, "nothing it holds changes what ships", last, changes)
    if not to_candidate and not promoted:
        changes = version.changes_since(repo, last, commit, long_lived, settings)
    tried = tags_of("--points-at", tip) if promoted and not to_candidate else []
    tried = [version.named(*one) for one in tried if one.candidate and one.core == tag.core]
    return Landed(tag, "", last, changes, tried[-1] if tried else "")


def groups(commit):
    """The groups .github/release.yml sorts notes into, as [(title, wanted, unwanted labels)], and
    the labels and authors it leaves out. None in place of the groups where it names none."""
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
    under = {title: [] for title, _, _ in listed} if listed else {None: []}
    for change in landed.changes:
        labels = {label["name"] for label in change.pull["labels"]} if change.pull else set()
        author = (change.pull.get("user") or {}).get("login", "ghost") if change.pull else None
        if labels & unwanted or author in authors:
            continue
        place = next(
            (
                title
                for title, wanted, barred in listed or [(None, {"*"}, set())]
                if (labels & wanted or "*" in wanted) and not labels & barred
            ),
            False,
        )
        if place is False:
            continue
        line = f"* {words(change.title)}"
        if change.pull:
            line += f" by @{author} in {semver.SERVER}/{repo}/pull/{change.number}"
        under[place].append(line)
    lines = [MARKER, "## What's Changed"]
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


def draft(repo, name, body, prerelease):
    """Opens the draft of this name, or brings the one a run left up to date. Returns the release
    and what became of it."""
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
    if found and found[0]["body"] and not found[0]["body"].startswith(MARKER):
        return found[0], "a draft with a person's notes, left as they are"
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
    return json.loads(r.stdout), "a draft of an earlier run, brought up to date" if found else (
        "opened"
    )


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
            get = ["gh", "api", "-H", "Accept: application/octet-stream", address]
            with open(path, "wb") as file:
                r = subprocess.run(get, stdout=file, stderr=subprocess.PIPE)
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
                r = subprocess.run(put, capture_output=True)
        if r.returncode:
            error = r.stderr.decode(errors="replace").strip() or f"exit code {r.returncode}"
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
        body = notes(repo, name, found, groups(commit))
        release, done = draft(repo, name, body, bool(found.tag.candidate))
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
            f"build={'false' if found.candidate else 'true'}\n"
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
    if copied:
        facts.append(("Files", f"{files or 'none'}, as {code(found.candidate)} has them"))
    semver.summary("✅", code(name), f"{code(name)} is ready to build, tag and publish.", facts)


if __name__ == "__main__":
    main()
