#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for the checksum command a release's notes print (#1430):
reusable-release.yml's step "Release notes, with the verify commands", read
from the workflow, writes the notes of a fixture release, and the command in
them runs as a reader would run it. Exits non-zero when a case fails; no
pytest.

Covered: the command passes with the archive there, alone or beside the other
assets, and fails when the archive is missing, renamed or altered (with
`--ignore-missing` a missing one passed as long as the SBOM was there). No
instruction in CONTRIBUTING.md or a workflow uses `--ignore-missing`."""

import hashlib
import os
import pathlib
import re
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-release.yml"
STEP = "Release notes, with the verify commands"
ARCHIVE, SBOM = "demo-1.0.0.tar.gz", "demo-1.0.0.cdx.json"
FILES = {ARCHIVE: b"archive\n", SBOM: b"{}\n", ARCHIVE + ".sig": b"signature\n"}


def notes(tmp):
    """The notes the step writes for a release of FILES."""
    rel, meta = tmp / "release", tmp / "meta"
    rel.mkdir()
    meta.mkdir()
    (meta / "changes.md").write_text("## v1.0.0\n")
    (rel / "SHA256SUMS").write_text(
        "".join(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in sorted(FILES.items()))
    )
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["attest"]["steps"]
    script = next(s["run"] for s in steps if s.get("name") == STEP)
    env = {
        **os.environ,
        "REL": str(rel),
        "META": str(meta),
        "NAME": "demo",
        "VER": "1.0.0",
        "REPO": "swarm-routing/demo",
        "SIGNER": "signer",
        "GITHUB_RUN_ID": "1",
        "GITHUB_SERVER_URL": "https://github.com",
    }
    subprocess.run(["bash", "-e", "-c", script], env=env, check=True, capture_output=True)
    return (meta / "notes.md").read_text(), (rel / "SHA256SUMS").read_text()


def main():
    ok = True

    def check(name, good):
        nonlocal ok
        ok = ok and good
        print(f"{'ok  ' if good else 'FAIL'} {name}")

    with tempfile.TemporaryDirectory() as t:
        text, sums = notes(pathlib.Path(t))
    commands = [line for line in text.splitlines() if "sha256sum -c" in line]
    check("the notes print one checksum command", len(commands) == 1)
    everything = dict(FILES)
    gone = {n: b for n, b in FILES.items() if n != ARCHIVE}
    for name, files, want in (
        ("every asset there", everything, True),
        ("the archive missing", gone, False),
        ("the archive renamed", {**gone, "demo-1.0.0(1).tar.gz": FILES[ARCHIVE]}, False),
        ("the archive altered", {**everything, ARCHIVE: b"other\n"}, False),
        ("the archive alone", {ARCHIVE: FILES[ARCHIVE]}, True),
    ):
        with tempfile.TemporaryDirectory() as t:
            for n, b in files.items():
                (pathlib.Path(t) / n).write_bytes(b)
            (pathlib.Path(t) / "SHA256SUMS").write_text(sums)
            got = subprocess.run(
                ["bash", "-c", "\n".join(commands)],
                cwd=t,
                capture_output=True,
                text=True,
                check=False,
            )
        passed = got.returncode == 0 and f"{ARCHIVE}: OK" in got.stdout
        check(
            f"{name}: {'passes' if want else 'fails'}", passed == want and (want or got.returncode)
        )

    texts = [ROOT / "CONTRIBUTING.md", *(ROOT / ".github/workflows").glob("*.yml")]
    old = [p.name for p in texts if re.search(r"sha256sum.*--ignore-missing", p.read_text())]
    check(f"no instruction with --ignore-missing {old or ''}".rstrip(), not old)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
