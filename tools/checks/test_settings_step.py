#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for the `[settings]` steps of reusable-org-sync-check.yml (#194):
their own shell and conditions, run in a small git repository with a stub in the
validator's place. Only a change under .github/ is judged, against the base of
the pull request or of the merge group; only exit 3 fails the check."""

import os
import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-org-sync-check.yml"
STUB = 'import os, sys\nprint("called:", *sys.argv[1:])\nsys.exit(int(os.environ["STUB_EXIT"]))\n'
BASE = "${{ github.event_name == 'merge_group' && github.event.merge_group.base_sha || 'HEAD^1' }}"


def git(repo, *args):
    who = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    r = subprocess.run(["git", "-C", repo, *who, *args], check=True, capture_output=True, text=True)
    return r.stdout.strip()


def commit(repo, path, text):
    f = pathlib.Path(repo) / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    git(repo, "add", path)
    git(repo, "commit", "-q", "-m", path)
    return git(repo, "rev-parse", "HEAD")


def main():
    job = next(iter(yaml.safe_load(WORKFLOW.read_text())["jobs"].values()))
    steps = {s.get("id") or s.get("name"): s for s in job["steps"]}
    detect, judge = steps["dotgithub"], steps["settings"]
    fetch = next(s for s in job["steps"] if s.get("with", {}).get("path") == "org-main")
    failures = []

    def check(name, ok, detail=""):
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
        if not ok:
            failures.append(name)

    only = "steps.dotgithub.outputs.changed == 'true'"
    check("the checkout and the check run only on a change", fetch["if"] == judge["if"] == only)
    check("a checkout that fails does not fail the job", fetch["continue-on-error"] is True)
    check(
        "the steps run on pull requests and merge groups, each with its base",
        detect["if"] == "github.event_name == 'pull_request' || github.event_name == 'merge_group'"
        and detect["env"]["BASE"] == judge["env"]["BASE"] == BASE,
        (detect["if"], detect["env"], judge["env"]),
    )

    with tempfile.TemporaryDirectory() as tmp:
        repo, tool = os.path.join(tmp, "repo"), pathlib.Path(tmp) / "org-main/tools/repo-settings"
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        tool.mkdir(parents=True)
        (tool / "repo_settings.py").write_text(STUB)

        def step(s, base, **env):
            out = pathlib.Path(tmp) / "output"
            out.write_text("")
            r = subprocess.run(
                ["bash", "-e", "-c", s["run"]],
                cwd=tmp,
                env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(out), "BASE": base, **env},
                capture_output=True,
                text=True,
            )
            return r.returncode, r.stdout, "changed=true" in out.read_text()

        first = commit(repo, "README.md", "a\n")

        def merged(path):
            """A pull request's merge commit, as actions/checkout leaves it: its base is HEAD^1."""
            git(repo, "checkout", "-q", "-B", "topic", first)
            commit(repo, path, "x\n")
            git(repo, "checkout", "-q", "--detach", first)
            git(repo, "merge", "-q", "--no-ff", "-m", "merge", "topic")

        merged("docs/a.md")
        rc, _, changed = step(detect, "HEAD^1")
        check("a change elsewhere is skipped", rc == 0 and not changed)
        merged(".github/org-sync.toml")
        rc, _, changed = step(detect, "HEAD^1")
        check("a change under .github/ is judged", rc == 0 and changed)
        # a merge group of two: the settings came in with the first of them
        git(repo, "checkout", "-q", "--detach", first)
        commit(repo, ".github/org-sync.toml", "y\n")
        commit(repo, "docs/b.md", "y\n")
        check("a merge group is judged from its base", step(detect, first)[2])
        check("…not from its last commit alone", not step(detect, "HEAD^1")[2])
        rc, _, changed = step(detect, "nosuch")
        check("a base that is not there is judged, never skipped", rc == 0 and changed)

        for code, private, want_rc, want in (
            (0, "false", 0, "called: validate repo --base B\n"),
            (0, "true", 0, "called: validate repo --base B --private\n"),
            (3, "false", 1, "::error::"),
            (1, "false", 0, "::warning::the [settings] check could not run (exit 1)"),
            (2, "false", 0, "::warning::the [settings] check could not run (exit 2)"),
        ):
            rc, out, _ = step(judge, "B", PRIVATE=private, STUB_EXIT=str(code))
            ok = rc == want_rc and want in out and (code != 0 or "::" not in out)
            check(f"validator exit {code}, private {private}: exit {want_rc}", ok, (rc, out))
        (tool / "repo_settings.py").unlink()
        rc, out, _ = step(judge, "B", PRIVATE="false", STUB_EXIT="0")
        check("no validator to run: a warning", rc == 0 and "::warning::" in out, (rc, out))
    print(f"test_settings_step: {'ok' if not failures else f'{len(failures)} failed'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
