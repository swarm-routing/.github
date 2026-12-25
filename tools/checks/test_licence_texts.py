#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Tests reusable-licence-check.yml's "Licence texts present" step (#740).

The step's own `run:` script, read from the workflow, runs in small git
repositories: LICENSE-MIT is required where LICENSING.md names it or a file
carries the dual licence, and nowhere else."""

import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-licence-check.yml"
GPL = {"LICENSE": "GNU GENERAL PUBLIC LICENSE\n", "LICENSING.md": "GPL-2.0-only\n"}
SPDX = "SPDX-License-Identifier: "
DUAL = SPDX + "MIT OR GPL-2.0-only\n"


def run(files):
    """The step's exit code in a repository of these files."""
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["licence"]["steps"]
    script = next(s["run"] for s in steps if s.get("name") == "Licence texts present")
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            (pathlib.Path(tmp) / name).write_text(text)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        subprocess.run(["git", "-C", tmp, "add", "-A"], check=True)
        return subprocess.run(
            ["bash", "-e", "-c", script], cwd=tmp, capture_output=True, check=False
        ).returncode


def main():
    mit = {"LICENSE-MIT": "MIT\n"}
    linked = {"LICENSING.md": "[`LICENSE-MIT`](LICENSE-MIT)\n"}
    ok = True
    for name, files, want in (
        ("GPL only: no MIT text needed", {**GPL, "a.cc": f"// {SPDX}GPL-2.0-only\n"}, 0),
        ("GPL only: a kept MIT text passes", {**GPL, **mit}, 0),
        ("a dual file needs the MIT text", {**GPL, "a.cc": "// " + DUAL}, 1),
        ("a dual script needs it too", {**GPL, "a.sh": "#!/bin/sh\n# " + DUAL}, 1),
        ("a dual file with it passes", {**GPL, **mit, "a.cc": "// " + DUAL}, 0),
        ("LICENSING.md links it, no code yet", {**GPL, **linked}, 1),
        ("linked and there", {**GPL, **linked, **mit}, 0),
        ("docs that quote the dual line need none", {**GPL, "b.md": DUAL}, 0),
        ("LICENSE missing", {"LICENSING.md": "x\n"}, 1),
        ("LICENSING.md missing", {"LICENSE": GPL["LICENSE"]}, 1),
        ("LICENSE is not the GPL", {**GPL, "LICENSE": "x\n"}, 1),
    ):
        got = run(files)
        ok = ok and got == want
        print(f"{'ok  ' if got == want else 'FAIL'} {name}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
