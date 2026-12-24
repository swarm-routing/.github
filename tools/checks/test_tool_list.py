#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Tests how the ns3-image workflows ask the ci-tools image for its tools.

`docker run ... list | grep -q TOOL` under pipefail fails when grep closes the
pipe before docker has written the rest, and the check then read "no such tool"
and passed without checking. Here the bump step of ns3-image-check.yml runs as
written, with a fake docker whose list is longer than a pipe holds:
- a lock that moves the image is a bump;
- an image without the tool fails the step;
- no workflow pipes `docker run` into `grep -q`.
"""

import pathlib
import re
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
PIPED = re.compile(r"docker run[^\n]*\|\s*grep -\w*q")
FAKE_DOCKER = """#!/usr/bin/env bash
case "$*" in
  *" list") [ -z "$NO_TOOL" ] && echo ns3-image-check
            for ((i = 0; i < 20000; i++)); do echo "another-tool-$i"; done ;;
  *" bump "*) echo bump=true ;;
esac
"""
FAKE_GIT = "#!/usr/bin/env bash\nexit 0\n"


def bump_step(no_tool):
    """(exit code, GITHUB_OUTPUT) of the bump step."""
    wf = yaml.safe_load((WORKFLOWS / "ns3-image-check.yml").read_text())
    script = next(s["run"] for s in wf["jobs"]["bump"]["steps"] if s.get("id") == "bump")
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        (d / "bin").mkdir()
        for name, text in (("docker", FAKE_DOCKER), ("git", FAKE_GIT)):
            (d / "bin" / name).write_text(text)
            (d / "bin" / name).chmod(0o755)
        (d / "ns3-image.lock").write_text("ROUTING_BENCH_BUILD_COMMIT=x\n")
        env = {
            "PATH": f"{d / 'bin'}:/usr/bin:/bin",
            "EVENT": "pull_request",
            "SAME_REPO": "true",
            "BASE": "b",
            "IMG": "img",
            "RUNNER_TEMP": tmp,
            "GITHUB_OUTPUT": str(d / "out"),
            "NO_TOOL": "1" if no_tool else "",
        }
        rc = subprocess.run(
            ["bash", "-e", "-c", script], cwd=tmp, env=env, capture_output=True, check=False
        ).returncode
        out = d / "out"
        return rc, out.read_text().split() if out.exists() else []


def main():
    rc, out = bump_step(no_tool=False)
    gone, _ = bump_step(no_tool=True)
    piped = [p.name for p in sorted(WORKFLOWS.glob("*.yml")) if PIPED.search(p.read_text())]
    checks = {
        "a bump is found whatever the list's length": rc == 0 and "bump=true" in out,
        "an image without the tool fails": gone == 1,
        f"no workflow pipes docker run into grep -q {piped}": not piped,
    }
    for name, ok in checks.items():
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
