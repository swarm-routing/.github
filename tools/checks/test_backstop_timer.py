#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Tests backstop-timer.yml (#748): its guard step, run as written, and what keeps one waiter.

The 50-minute wait itself is GitHub's and only runs from main; here:
- the guard refuses to dispatch when the job hardly waited, and passes once it did;
- the guard runs before the token and the dispatch;
- a pull request's run has a concurrency group of its own, so it cannot replace the waiter.
"""

import datetime
import os
import pathlib
import subprocess
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/backstop-timer.yml"
GUARD = "Check that the environment made this job wait"


def guard(script, minutes):
    """The guard step's exit code when the backstop run ended `minutes` ago."""
    ended = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes)
    env = {"PATH": os.environ["PATH"], "ENDED": ended.strftime("%Y-%m-%dT%H:%M:%SZ")}
    return subprocess.run(
        ["bash", "-e", "-c", script], env=env, capture_output=True, check=False
    ).returncode


def main():
    wf = yaml.safe_load(WORKFLOW.read_text())
    job = wf["jobs"]["tick"]
    names = [s.get("name", "") for s in job["steps"]]
    script = job["steps"][names.index(GUARD)]["run"]
    group = wf["concurrency"]["group"]
    pr = "github.event.workflow_run.event == 'pull_request'"
    checks = {
        "no wait: refused": guard(script, 0) == 1,
        "39 minutes: refused": guard(script, 39) == 1,
        "41 minutes: passes": guard(script, 41) == 0,
        "50 minutes: passes": guard(script, 50) == 0,
        "the guard comes before the token and the dispatch": names.index(GUARD)
        < names.index("Bot token")
        < names.index("Run the backstop"),
        "the job waits in the backstop-timer environment": job["environment"]["name"]
        == "backstop-timer",
        "one waiter: a newer run replaces it": wf["concurrency"]["cancel-in-progress"] is True,
        "a pull request's run has a group of its own": group
        == "backstop-timer${{ " + pr + " && format('-{0}', github.run_id) || '' }}",
        "a pull request's run dispatches nothing": job["if"] == pr.replace("==", "!="),
    }
    for name, ok in checks.items():
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
