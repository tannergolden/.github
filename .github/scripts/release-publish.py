"""Release publish: signs the tag of a drafted release and publishes the draft.

GitHub does not sign a tag a workflow makes, so the job signs it with a key kept for releases, as
the account that key belongs to. Nothing is published until GitHub itself verifies the tag. Before
the job tags anything, it counts the version again: a label changed since the draft was opened would
otherwise go out under the wrong number.

A run started again finds the tag, or the published release, and carries on from there. So does one
where a person signed the tag."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "release_draft", Path(__file__).with_name("release-draft.py")
)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
version, semver = release.version, release.semver
semver.JOB = "Release publish"
code, gh, git, Refused = semver.code, semver.gh, semver.git, version.Refused

SECRET = "RELEASE_SIGNING_KEY"
# How long GitHub may take to know a tag that was just pushed, in tries and seconds between them.
TRIES, PAUSE = 5, 3


def signer(login):
    """The account a tag is signed as, and the public halves of the signing keys it has."""
    account = json.loads(gh(f"users/{login}"))
    pages = json.loads(gh("--paginate", "--slurp", f"users/{login}/ssh_signing_keys?per_page=100"))
    return account, [key["key"].split()[:2] for page in pages for key in page]


def sign(name, commit, key, login):
    """Signs the tag on this commit and pushes it. Raises Refused where the key cannot sign it."""
    if not key.strip():
        raise Refused(
            "{} is not signed yet, since this repository holds no {}. Save the key in its release "
            "environment, or sign the tag yourself, then run the job again.",
            name,
            SECRET,
        )
    account, known = signer(login)
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "key")
        with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "w", encoding="utf-8") as file:
            # A secret can lose its last line break, and ssh-keygen refuses a key without one.
            file.write(key.strip() + "\n")
        # With an empty passphrase given, a key that has one fails rather than asks for it.
        r = subprocess.run(
            ["ssh-keygen", "-y", "-P", "", "-f", path], capture_output=True, text=True
        )
        if r.returncode:
            raise Refused("{} is no private SSH key, or it has a passphrase.", SECRET)
        if r.stdout.split()[:2] not in known:
            raise Refused(
                "{} is not one of the signing keys of {}, so GitHub would not verify a tag it "
                "signs.",
                SECRET,
                login,
            )
        identity = {
            "user.name": account.get("name") or login,
            "user.email": f"{account['id']}+{account['login']}@users.noreply.github.com",
            "gpg.format": "ssh",
            "gpg.ssh.program": "ssh-keygen",
            "user.signingkey": path,
        }
        given = [part for item in identity.items() for part in ("-c", "=".join(item))]
        git(*given, "tag", "-s", "-m", f"Release {name[1:]}", name, commit)
    # The checkout keeps no credentials, so the push asks gh for the job's own token.
    helper = f"credential.{semver.SERVER}.helper=!gh auth git-credential"
    git("-c", "credential.helper=", "-c", helper, "push", "-q", "origin", f"refs/tags/{name}")


def verified(repo, name):
    """Whether GitHub verifies the tag, and the reason it gives."""
    for left in reversed(range(TRIES)):
        answer = gh(f"repos/{repo}/git/ref/tags/{name}", absent=left > 0)
        if answer:
            break
        time.sleep(PAUSE)
    ref = json.loads(answer)["object"]
    if ref["type"] != "tag":
        return False, "not signed"
    answer = json.loads(gh(f"repos/{repo}/git/tags/{ref['sha']}"))["verification"]
    return answer["verified"], answer["reason"]


def latest(repo, name):
    """Whether this version is the latest release once it is out: a full one, with none higher out
    already, as there is where a release that failed is finished after a later one."""
    tag = release.version.parse(name)
    found = None if tag.candidate else gh(f"repos/{repo}/releases/latest", absent=True)
    other = release.version.parse(json.loads(found)["tag_name"]) if found else None
    return not tag.candidate and not (other and other.core > tag.core)


def publish(repo, number, name):
    """Publishes the draft and returns the release. The tag is there, so GitHub makes none."""
    fields = {
        "tag_name": name,
        "draft": False,
        "prerelease": "-" in name,
        "make_latest": "true" if latest(repo, name) else "false",
    }
    r = subprocess.run(
        ["gh", "api", "-X", "PATCH", f"repos/{repo}/releases/{number}", "--input", "-"],
        input=json.dumps(fields),
        capture_output=True,
        text=True,
    )
    if r.returncode:
        error = r.stderr.strip() or f"exit code {r.returncode}"
        semver.stop(
            f"The release could not be published: {error}",
            f"{code(name)} is tagged, but its release could not be published: {code(error)}",
        )
    return json.loads(r.stdout)


def drafted(repo, number, name, commit):
    """The release the draft job opened, still a draft of this name for this commit, or published.
    Raises Refused."""
    found = json.loads(gh(f"repos/{repo}/releases/{number}", absent=True) or "null")
    if not found or found["tag_name"] != name:
        raise Refused("The draft of {} is gone, or names another tag. Run every job again.", name)
    mark = release.MARKED.match((found["body"] or "").replace("\r\n", "\n"))
    if found["draft"] and mark and mark[1] != commit:
        raise Refused(
            "The draft of {} is for {} now, so its notes and files are not this commit's. Run "
            "every job again.",
            name,
            mark[1][:7],
        )
    return found


def main():
    env = os.environ
    # Taken out of the environment, so no command the job starts holds it.
    key = env.pop(SECRET, "")
    repo, commit, branch, name = env["REPOSITORY"], env["COMMIT"], env["BRANCH"], env["TAG"]
    long_lived = {part.strip() for part in env["LONG_LIVED"].split(",") if part.strip()}
    branches = (env["PRERELEASE_BRANCH"], env["RELEASE_BRANCH"], long_lived)
    link = f"[`{commit[:7]}`]({semver.SERVER}/{repo}/commit/{commit})"
    facts = [("Commit", f"{link} on {code(branch)}")]
    try:
        found = drafted(repo, env["RELEASE_ID"], name, commit)
        tagged = git("tag", "--points-at", commit, "--list", name).strip()
        if not tagged:
            counted = release.landed(repo, commit, branch, branches).tag
            now = version.named(*counted) if counted else "no release"
            if now != name:
                raise Refused(
                    "The labels count to {} now, and the draft is {}. Run every job again.",
                    now,
                    name,
                )
            sign(name, commit, key, env["SIGNER"] or repo.partition("/")[0])
        good, reason = verified(repo, name)
        if not good:
            raise Refused(
                "GitHub does not verify the tag {}: {}. Delete it, sign it again with a key GitHub "
                "knows, then run the job again.",
                name,
                reason,
            )
        done = "published already"
        if found["draft"]:
            found, done = publish(repo, found["id"], name), "published"
    except Refused as refused:
        print(f"::error title={semver.JOB}::{semver.escaped(refused)}")
        semver.summary(
            "❌", "refused", "Nothing was published.", [*facts, ("Problem", refused.marked)]
        )
        sys.exit(1)
    except semver.Unreadable as e:
        path, reason = e.args
        semver.stop(
            f"{path} cannot be read, so nothing was published: {reason}",
            f"{code(path)} cannot be read, so nothing was published: {code(reason)}",
        )
    except subprocess.CalledProcessError as e:
        semver.stop_at(e)
    print(f"{name}: {done}.")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"release-url={found['html_url']}\n")
    facts += [
        ("Release", f"[{code(name)}]({found['html_url']}), {done}"),
        ("Tag", "signed" if not tagged else "signed by an earlier run or by a person"),
    ]
    lead = "It is out, on a tag GitHub shows as **Verified**."
    semver.summary("✅", code(name), lead, facts)


if __name__ == "__main__":
    main()
