#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for org-bot.yml's canary-watch step (#1471): its own shell, run with
a stub `date` and `docker`. An hourly run calls the tool in every third hour
only, a dispatch of `release-sync` always; only the App's token may write."""

import os
import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/org-bot.yml"
STUBS = {
    "date": '[ "$*" = "-u +%-H" ] && echo "$HOUR"',
    "docker": """case "$*" in
  pull*) ;;
  *" list") echo canary-watch ;;
  *) all="$*"; echo "called: ${all#*img }" ;;
esac""",
}


def run(task, hour, source="app", dry="false", repos=""):
    """What the step prints; an exit code other than 0 raises."""
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["release-sync"]["steps"]
    script = next(s["run"] for s in steps if s.get("id") == "canary")
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in STUBS.items():
            f = pathlib.Path(tmp) / name
            f.write_text(f"#!/bin/bash\n{body}\n")
            f.chmod(0o755)
        env = {
            "PATH": f"{tmp}:{os.environ['PATH']}",
            "RUNNER_TEMP": tmp,
            "IMG": "img",
            "HOUR": str(hour),
            "TASK": task,
            "SOURCE": source,
            "DRY_RUN": dry,
            "REPOS": repos,
        }
        return subprocess.run(
            ["/bin/bash", "-e", "-c", script],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout


def main():
    bad = 0
    called, skipped, dry = "called: canary-watch\n", "every third hour, not now", "--dry-run"
    for name, out, want in (
        ("hourly at 08", run("hourly", 8), skipped),
        ("hourly at 09", run("hourly", 9), called),
        ("hourly at 00", run("hourly", 0), called),
        ("hourly at 23", run("hourly", 23), skipped),
        ("release-sync at 08", run("release-sync", 8), called),
        ("release-sync at 09", run("release-sync", 9), called),
        ("the fallback token only reads", run("hourly", 9, "fallback"), f"canary-watch {dry}\n"),
        ("a dry run", run("release-sync", 8, dry="true"), f"canary-watch {dry}\n"),
        ("named repositories", run("release-sync", 8, repos="ARA"), "canary-watch --repos ARA\n"),
    ):
        ok = want in out and ("called:" in out) == (want != skipped)
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
        if not ok:
            print(f"     want {want!r}\n     have {out!r}")
            bad += 1
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
