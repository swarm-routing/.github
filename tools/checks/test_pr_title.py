#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for reusable-pr-title.yml: its own shell steps, run with a stub `gh`.

The title is a lowercase Conventional Commit, and a branch commit's breaking
footer needs the title's `!` (#1482)."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-pr-title.yml"
# gh api --paginate PATH --jq FILTER: the fixture's commits through the real jq
GH = """#!/bin/bash
[ "$1 $2 $3 $4" = "api --paginate repos/o/r/pulls/7/commits?per_page=100 --jq" ] || exit 9
[ -s "$FIXTURE" ] || { echo "HTTP 403" >&2; exit 1; }
jq -r "$5" "$FIXTURE"
"""


def run(title, *messages, readable=True, count=1, types=""):
    """(exit code, stdout) of the job's steps on a PR with these commit messages."""
    doc = yaml.safe_load(WORKFLOW.read_text())
    default = doc[True]["workflow_call"]["inputs"]["types"]["default"]
    steps = [s["run"] for s in doc["jobs"]["title"]["steps"] if "run" in s]
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        (d / "gh").write_text(GH)
        (d / "gh").chmod(0o755)
        commits = [{"sha": f"{i}" * 40, "commit": {"message": m}} for i, m in enumerate(messages)]
        (d / "commits").write_text(json.dumps(commits) if readable else "")
        env = {
            "PATH": f"{tmp}:{os.environ['PATH']}",
            "FIXTURE": str(d / "commits"),
            "TITLE": title,
            "TYPES": types or default,
            "REPO": "o/r",
            "NUMBER": "7",
            "COMMITS": str(count),
        }
        out = ""
        for body in steps:
            r = subprocess.run(
                ["/bin/bash", "-e", "-c", body], env=env, capture_output=True, text=True
            )
            out += r.stdout
            if r.returncode:
                return r.returncode, out
        return 0, out


def main():
    footer = "fix(core): x\n\nBREAKING CHANGE: gone"
    bad = 0
    for name, got, code, said in (
        ("a plain title", run("fix(core): x", "fix(core): x\n\nwhy"), 0, "ok: fix(core): x"),
        ("a capital", run("fix(core): X", "fix(core): x"), 1, "not a lowercase"),
        ("no type", run("x", "x"), 1, "not a lowercase"),
        ("a footer, no `!`", run("fix(core): x", "test: y", footer), 1, "(1111111)"),
        ("two of them", run("fix: x", footer, footer), 1, "(0000000 1111111)"),
        ("a footer with `!`", run("fix(core)!: x", footer), 0, "ok: "),
        ("a footer, `!` without a scope", run("fix!: x", footer), 0, "ok: "),
        ("a `!` in the subject is no mark", run("fix: stop!: x", footer), 1, "(0000000)"),
        ("the hyphen form", run("fix: x", "x\n\nBREAKING-CHANGE: gone\r\n"), 1, "(0000000)"),
        ("prose is no footer", run("fix: x", "x\n\nno BREAKING CHANGE: here"), 0, "ok: "),
        ("commits not readable", run("fix: x", readable=False), 0, "::warning::"),
        ("a type with a hyphen", run("bug-fix!: x", footer, types="bug-fix"), 0, "ok: "),
        ("more commits than listed", run("fix: x", "x", count=251), 0, "::warning::"),
        ("as many as listed", run("fix: x", "x", count=250), 0, "ok: "),
        ("not readable, not needed", run("fix!: x", readable=False), 0, "ok: "),
    ):
        ok = (
            got[0] == code and said in got[1] and (said == "::warning::") == ("::warning" in got[1])
        )
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
        if not ok:
            print(f"     want {code} and {said!r}\n     have {got}")
            bad += 1
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
