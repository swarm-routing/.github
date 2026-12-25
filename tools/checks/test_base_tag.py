#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for reusable-benchmark-cell.yml's step "The base's immutable tag"
(swarm-routing/sim-containers#364).

The step's own script, read from the workflow, runs against a fake registry:
`<version>-<profile>-<sha7>` and a rebuild's `...-r<run id>-<attempt>` are
found by the base's digest; a rolling or candidate tag never is."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-benchmark-cell.yml"
D1, D2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
# loaded by the step's python3 through PYTHONPATH: the registry is $TAGS, {tag: digest}
FAKE = """import io, json, os, urllib.request
class R(io.BytesIO):
    headers = {}
def urlopen(req, timeout=None):
    url = req if isinstance(req, str) else req.full_url
    tags = json.loads(os.environ["TAGS"])
    if "/token" in url:
        return R(b'{"token": "t"}')
    if "/tags/list" in url:
        return R(json.dumps({"tags": list(tags)}).encode())
    r = R()
    r.headers = {"docker-content-digest": tags[url.rsplit("/", 1)[1]]}
    return r
urllib.request.urlopen = urlopen
"""


def base_ref(tags):
    """The BASE_REF the step writes for a base image of digest D1."""
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    script = next(
        s["run"]
        for job in steps.values()
        for s in job.get("steps", [])
        if s.get("name") == "The base's immutable tag"
    )
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        (d / "sitecustomize.py").write_text(FAKE)
        env = {
            "PATH": f"{pathlib.Path(sys.executable).parent}:/usr/bin:/bin",
            "PYTHONPATH": tmp,
            "GITHUB_ENV": str(d / "env"),
            "BUILD": "false",
            "BASE_TAG": "ghcr.io/o/ns3-dev:3.49-optimized",
            "BASE_DIGEST": D1,
            "NS3_VERSION": "3.49",
            "NS3_BUILD_PROFILE": "optimized",
            "TAGS": json.dumps(tags),
        }
        r = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
        if r.returncode:
            return r.stdout + r.stderr
        return (d / "env").read_text().strip().removeprefix("BASE_REF=ghcr.io/o/ns3-dev:")


def main():
    failed = 0
    old, new = "3.49-optimized-75e1a86", "3.49-optimized-75e1a86-r51800543087-2"
    rolling = "3.49-optimized"
    for name, tags, want in (
        ("the commit's tag", {rolling: D1, old: D1}, old),
        ("a rebuild's tag, the commit's first build beside it", {old: D2, new: D1}, new),
        ("another digest's tags are not taken", {old: D2, new: D2}, rolling),
        (
            "a tag of another form is not taken",
            {t: D1 for t in (rolling, old + "-r12", old + "-r12-x", old + "-rc-1", new + "-dev")},
            rolling,
        ),
        ("another profile's tag is not taken", {"3.49-debug-75e1a86-r1-1": D1}, rolling),
    ):
        got = base_ref(tags)
        ok = got == want
        failed += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f": {got!r}, not {want!r}"))
    return 1 if failed else 0


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main())
