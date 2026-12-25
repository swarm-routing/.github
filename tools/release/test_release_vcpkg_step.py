#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for reusable-release.yml's `vcpkg` job's render step (#939).

The step's own `run:` script, read from the workflow, runs under the runner's
bash flags with a fake `port_bump.py` and `sleep`: a GitHub rate limit is
waited out a bounded number of times, any other failure fails at once, and the
script gets the job's token."""

import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-release.yml"
LIMIT = "port_bump: cannot read o/r's description: HTTP Error 403: rate limit exceeded"
FAKE_BUMP = """import os, pathlib, sys
d = pathlib.Path(os.environ["STATE"])
open(d / "calls", "a").write(" ".join(sys.argv[1:]) + "\\n")
fails = (d / "fails").read_text().splitlines()
if sys.argv[1] == "bump" and fails:
    (d / "fails").write_text("\\n".join(fails[1:]))
    sys.exit(fails[0])
"""


def step():
    wf = yaml.safe_load(WORKFLOW.read_text())
    return next(s for s in wf["jobs"]["vcpkg"]["steps"] if "port_bump.py bump" in s.get("run", ""))


def run(fails, ports="a-port"):
    """(exit code, port_bump.py's calls, the waits, the output)."""
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        (d / "tools").mkdir()
        (d / "tools/port_bump.py").write_text(FAKE_BUMP)
        (d / "sleep").write_text('#!/bin/sh\necho "$1" >> "$STATE/waits"\n')
        (d / "sleep").chmod(0o755)
        (d / "fails").write_text("\n".join(fails))
        for name in ("calls", "waits"):
            (d / name).touch()
        subprocess.run(["git", "init", "-q", tmp], check=True)
        env = {
            "PATH": f"{tmp}:{pathlib.Path(sys.executable).parent}:/usr/bin:/bin",
            "STATE": tmp,
            "RUNNER_TEMP": tmp,
            "PORTS": ports,
            "TAG": "v1.2.3",
        }
        r = subprocess.run(
            ["bash", "-e", "-c", step()["run"]],
            cwd=tmp,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return (
            r.returncode,
            (d / "calls").read_text().splitlines(),
            (d / "waits").read_text().split(),
            r.stdout,
        )


def main():
    ok = True

    def check(name, got):
        nonlocal ok
        ok = ok and got
        print(f"{'ok  ' if got else 'FAIL'} {name}")

    one = "bump --port a-port --tag v1.2.3"
    rc, calls, waits, _ = run([], "a-port b-port")
    check(
        "each port is bumped once, then checked",
        rc == 0 and calls == [one, one.replace("a-port", "b-port"), "check"] and not waits,
    )
    rc, calls, waits, _ = run([LIMIT, "port_bump: HTTP Error 429: Too Many Requests"])
    check(
        "a rate limit is waited out",
        rc == 0 and calls == [one] * 3 + ["check"] and waits == ["30", "60"],
    )
    rc, calls, waits, out = run([LIMIT] * 9)
    check(
        "a lasting rate limit fails after four tries and names the recovery",
        rc == 1 and calls == [one] * 4 and len(waits) == 3 and "Re-run failed jobs" in out,
    )
    rc, calls, waits, _ = run(["port_bump: no ports/a-port and no templates/a-port"])
    check("any other failure fails at once", rc == 1 and calls == [one] and not waits)
    rc, calls, _, _ = run([], "a;b")
    check("a value that is no port name runs nothing", rc == 1 and not calls)
    check(
        "the script reads GitHub with the job's token",
        step().get("env", {}).get("GH_TOKEN") == "${{ github.token }}",
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
