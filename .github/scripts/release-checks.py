"""Release checks: waits for the workflows a merge started on the branch, and stops the release
where one of them did not pass.

It counts the runs GitHub lists for the commit on that branch: the repository's own, which a push
starts, and those GitHub runs itself, such as code scanning. Checks of other apps are left out,
since some never finish. Of a workflow that ran twice, the later run counts, so running a failed one
again clears it. A run that was cancelled proves nothing, and stops the release too."""

import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "semver_label", Path(__file__).with_name("semver-label.py")
)
semver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(semver)
semver.JOB = "Release checks"
code, gh = semver.code, semver.gh

STARTED_BY = ("push", "dynamic")
PASSED = ("success", "skipped", "neutral")
# Seconds between two looks at the runs.
PAUSE = 20


def started(repo, commit, branch, own):
    """The latest run of each workflow the merge started, this one left out."""
    query = f"head_sha={commit}&per_page=100"
    pages = json.loads(gh("--paginate", "--slurp", f"repos/{repo}/actions/runs?{query}"))
    found = [run for page in pages for run in page["workflow_runs"]]
    mine = {run["workflow_id"] for run in found if run["id"] == own}
    latest = {}
    for run in sorted(found, key=lambda run: run["run_number"]):
        if run["head_branch"] == branch and run["event"] in STARTED_BY:
            if run["workflow_id"] not in mine:
                latest[run["workflow_id"]] = run
    return list(latest.values())


def listed(repo, runs):
    """The runs as a list for the summary, each with what became of it."""
    page = f"{semver.SERVER}/{repo}/actions/runs"
    return ", ".join(
        f"[{code(run['name'] or run['path'])}]({page}/{run['id']})"
        f" ({(run['conclusion'] or run['status']).replace('_', ' ')})"
        for run in runs
    )


def unapproved(repo, name):
    """Whether the tag is a major version's, which a person has to approve, and nobody has yet: no
    tag of that version is on a signature GitHub verifies. Anyone who can push can make a tag, so
    that an earlier candidate is there proves nothing."""
    full = name.partition("-")[0]
    if not re.fullmatch(r"v[1-9]\d*\.0\.0", full):
        return False
    pages = json.loads(gh("--paginate", "--slurp", f"repos/{repo}/git/matching-refs/tags/{full}"))
    for ref in (ref for page in pages for ref in page):
        ours = re.fullmatch(rf"refs/tags/{re.escape(full)}(-rc\.\d+)?", ref["ref"])
        if ours and ref["object"]["type"] == "tag":
            tag = json.loads(gh(f"repos/{repo}/git/tags/{ref['object']['sha']}"))
            if tag["verification"]["verified"]:
                return False
    return True


def main():
    env = os.environ
    repo, commit, branch = env["REPOSITORY"], env["COMMIT"], env["BRANCH"]
    limit = float(env["WAIT_MINUTES"])
    end = time.monotonic() + limit * 60
    facts = [
        ("Commit", f"[`{commit[:7]}`]({semver.SERVER}/{repo}/commit/{commit}) on {code(branch)}")
    ]
    while True:
        runs = started(repo, commit, branch, int(env["RUN_ID"]))
        ended = [run for run in runs if run["status"] == "completed"]
        failed = [run for run in ended if run["conclusion"] not in PASSED]
        waiting = [run for run in runs if run not in ended]
        if failed or not waiting or time.monotonic() >= end:
            break
        print(f"Waiting for {len(waiting)} of {len(runs)} runs.", flush=True)
        time.sleep(PAUSE)
    if failed or waiting:
        problem = "did not pass" if failed else f"did not finish within {limit:g} minutes"
        print(
            f"::error title={semver.JOB}::{len(failed or waiting)} of {len(runs)} runs {problem}."
        )
        lead = "Nothing was tagged. Once these runs pass, run this job again."
        facts.append(("Failed" if failed else "Unfinished", listed(repo, failed or waiting)))
        semver.summary("❌", problem, lead, facts)
        sys.exit(1)
    lead = "The merge started no other workflow."
    if runs:
        lead = "Every workflow the merge started passed."
        facts.append(("Runs", listed(repo, runs)))
    asks = unapproved(repo, env["TAG"])
    if asks:
        facts.append(("Approval", f"{code(env['TAG'])} is a major version, so it waits for one"))
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"approval={'true' if asks else 'false'}\n")
    print(lead)
    semver.summary("✅", "passed", lead, facts)


if __name__ == "__main__":
    main()
