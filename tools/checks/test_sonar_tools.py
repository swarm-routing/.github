#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for the tool install in reusable-ns3-ci.yml's SonarQube step (#364).

The step's own lines, read from the workflow, run against stub commands: the
analysis is report-only, so a mirror outage skips it; an install that fails with
the package index there fails the job."""

import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-ns3-ci.yml"
START = "if ! { command -v unzip"
# apt-get fails its first $BAD_UPDATES updates, and every install when $BAD_INSTALL is set
STUBS = {
    "apt-get": """echo "$1" >> "$DIR/calls"
[ "$1" = update ] || exit "${BAD_INSTALL:-0}"
[ "$(grep -c update "$DIR/calls")" -gt "$BAD_UPDATES" ]""",
    "timeout": 'shift; exec "$@"',
    "sleep": ":",
}


def run(tools, bad_updates=0, bad_install=""):
    """(exit code, apt-get calls, what the step wrote to GITHUB_OUTPUT, its stdout)."""
    script = next(
        s["run"]
        for job in yaml.safe_load(WORKFLOW.read_text())["jobs"].values()
        for s in job.get("steps", [])
        if START in s.get("run", "")
    )
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        for name, body in {**STUBS, **dict.fromkeys(tools, ":")}.items():
            (d / name).write_text(f"#!/bin/bash\n{body}\n")
            (d / name).chmod(0o755)
        (d / "grep").symlink_to("/usr/bin/grep")
        env = {
            "PATH": tmp,
            "DIR": tmp,
            "GITHUB_OUTPUT": str(d / "output"),
            "BAD_UPDATES": str(bad_updates),
            "BAD_INSTALL": bad_install,
        }
        body = "set -euo pipefail\nkey=k\n" + script[script.index(START) :]
        r = subprocess.run(
            ["/bin/bash", "-e", "-o", "pipefail", "-c", body],
            env=env,
            capture_output=True,
            text=True,
        )
        calls = (d / "calls").read_text().split() if (d / "calls").exists() else []
        output = (d / "output").read_text() if (d / "output").exists() else ""
        return r.returncode, calls, output.strip(), r.stdout


def main():
    bad = 0
    ok, skip = "run=true", "run=false"
    for name, got, code, calls, output in (
        ("tools present", run(["unzip", "curl", "gpg"]), 0, [], ok),
        ("one missing", run(["unzip", "curl"]), 0, ["update", "install"], ok),
        ("index back after two tries", run([], 2), 0, ["update"] * 3 + ["install"], ok),
        ("no index", run([], 9), 0, ["update"] * 3, skip),
        ("install fails", run([], 0, "100"), 100, ["update", "install"], ""),
    ):
        want = (code, calls, output, output == skip)
        have = (*got[:3], "::warning::SonarQube Cloud analysis skipped" in got[3])
        print(f"{'ok  ' if have == want else 'FAIL'} {name}")
        if have != want:
            print(f"     want {want}\n     have {have}")
            bad += 1
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
