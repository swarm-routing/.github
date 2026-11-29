#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for reusable-release.yml's release notes in the build job
(#524, #1049): the block between `# notes:begin` and `# notes:end` of the
`bump` step's `run:` script, read from the workflow, runs under bash in a
real git repository with tools/release/release_notes.py. Exits non-zero on
the first failure; no pytest dependency.

The repository has two commits: the bump (`## v0.2.1` empty, Commitizen's
fixture-notes/CHANGELOG.docs-only.md) and, on top of it, the dispatch ref
(main, the same with its paragraph, fixture-notes/CHANGELOG.md), in a
working-directory below the root as a caller's may be. HEAD is the bump, as
the build job checks it out.

Covered: mode publish takes main's section when the bump's is empty; a push
release (PUBLISH empty) reads the bump commit only and fails; mode publish
with main's section empty too fails, as does a dispatch ref with no
CHANGELOG.md; the bump commit's own section wins over main's."""

import os
import shutil
import subprocess
import sys
import tempfile

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW = os.path.join(HERE, "..", "..", ".github", "workflows", "reusable-release.yml")
NOTES = os.path.join(HERE, "fixture-notes")
WD = "pkg"
TAG = "v0.2.1"


def block():
    wf = yaml.safe_load(open(WORKFLOW, encoding="utf-8"))
    run = next(s["run"] for s in wf["jobs"]["build"]["steps"] if s.get("id") == "bump")
    lines = run.splitlines()
    begin = next(i for i, ln in enumerate(lines) if ln.strip().startswith("# notes:begin"))
    end = next(i for i, ln in enumerate(lines) if ln.strip() == "# notes:end")
    return "\n".join(lines[begin : end + 1]) + "\n"


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", repo, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo, changelog, msg):
    path = os.path.join(repo, WD, "CHANGELOG.md")
    if changelog is None:
        os.remove(path)
    else:
        shutil.copy(os.path.join(NOTES, changelog), path)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


def run(script, bump_cl, main_cl, publish):
    """(exit code, stdout+stderr, changes.md or None) of the block on a fresh repo."""
    with tempfile.TemporaryDirectory() as d:
        repo = os.path.join(d, "repo")
        os.makedirs(os.path.join(repo, WD))
        git(repo, "init", "-q")
        git(repo, "config", "user.name", "t")
        git(repo, "config", "user.email", "t@example.invalid")
        bump = commit(repo, bump_cl, "chore(release): bump version 0.2.0 to 0.2.1")
        head = commit(repo, main_cl, "docs(changelog): the v0.2.1 paragraph")
        git(repo, "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", bump)
        tmp = os.path.join(d, "tmp")
        out = os.path.join(d, "out")
        os.makedirs(os.path.join(out, "meta"))
        os.makedirs(tmp)
        shutil.copy(os.path.join(HERE, "release_notes.py"), tmp)
        env = dict(
            os.environ,
            RUNNER_TEMP=tmp,
            OUT=out,
            WD=WD,
            RELEASE_SHA=bump,
            GITHUB_SHA=head,
            GITHUB_REF_NAME="main",
            PUBLISH="true" if publish else "",
            tag=TAG,
        )
        # As the step: cd "$WD", then the block, with GitHub's bash flags.
        p = subprocess.run(
            ["bash", "-e", "-o", "pipefail", "-c", 'cd "$WD"\n' + script],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
        )
        notes = os.path.join(out, "meta", "changes.md")
        text = open(notes, encoding="utf-8").read() if os.path.exists(notes) else None
        return p.returncode, p.stdout + p.stderr, text


def main():
    script = block()
    if "PUBLISH" not in script or "--fallback" not in script:
        print("FAIL the notes block no longer reads PUBLISH or passes --fallback")
        return 1
    with open(os.path.join(NOTES, "CHANGELOG.md"), encoding="utf-8") as fh:
        full = fh.read()
    want = full[full.index(f"## {TAG} ") :]
    want = want[: want.index("\n## ", 1) + 1]
    fails = []

    def expect(what, cond, log=""):
        print(("ok   " if cond else "FAIL ") + what)
        if not cond:
            fails.append(what)
            print(log)

    rc, log, text = run(script, "CHANGELOG.docs-only.md", "CHANGELOG.md", True)
    expect(
        "publish, bump section empty, main has it: main's section",
        rc == 0 and "notes: fallback" in log and text == want and "::notice::" in log,
        log,
    )
    rc, log, _ = run(script, "CHANGELOG.docs-only.md", "CHANGELOG.md", False)
    expect(
        "push release: the bump commit only, empty fails",
        rc == 1 and "has no paragraph" in log and "dispatch ref" not in log,
        log,
    )
    rc, log, _ = run(script, "CHANGELOG.docs-only.md", "CHANGELOG.docs-only.md", True)
    expect(
        "publish, both empty: fails, naming both commits",
        rc == 1 and "has no paragraph" in log and "(the dispatch ref)" in log,
        log,
    )
    rc, log, _ = run(script, "CHANGELOG.docs-only.md", None, True)
    expect("publish, no CHANGELOG.md on main: fails", rc == 1 and "has no paragraph" in log, log)
    rc, log, text = run(script, "CHANGELOG.md", "CHANGELOG.docs-only.md", True)
    expect(
        "publish: the bump commit's own section wins",
        rc == 0 and "notes: changelog" in log and text == want,
        log,
    )
    if fails:
        print(f"{len(fails)} failed")
        return 1
    print("all notes-step checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
