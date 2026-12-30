#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""The age of a reused development image in reusable-ns3-image.yml (#385).

    test_reused_age.py

Runs the workflow's own "Tags never move" and "Summary" steps with a fake `docker`:
a reused `-dev` image shows its age, one older than 24 h also a warning, an age that
cannot be read stops nothing, and a release image gets neither. Needs PyYAML, as
ci.yml's lint job.
"""

import datetime
import json
import os
import subprocess
import sys
import tempfile

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "reusable-ns3-image.yml")
DIGEST = "sha256:" + "a" * 64
FAKE = (
    """#!/usr/bin/env python3
import os, sys
if ".Manifest" in sys.argv[-1]:
    print('{"digest": "%s"}')
elif os.environ["IMAGE_JSON"] == "fail":
    sys.exit("ERROR: 503")
else:
    print(os.environ["IMAGE_JSON"])
"""
    % DIGEST
)


def run(steps, repo, image):
    """The two steps in order; the exit code, the log and the job summary."""
    with tempfile.TemporaryDirectory() as tmp:
        fake = os.path.join(tmp, "docker")
        with open(fake, "w") as f:
            f.write(FAKE)
        os.chmod(fake, 0o755)
        out, summary = os.path.join(tmp, "out"), os.path.join(tmp, "summary")
        env = {
            **os.environ,
            "PATH": tmp + os.pathsep + os.environ["PATH"],
            "RUNNER_TEMP": tmp,
            "GITHUB_OUTPUT": out,
            "GITHUB_STEP_SUMMARY": summary,
            "GITHUB_REPOSITORY": "o/r",
            "IMAGE_JSON": image if isinstance(image, str) else json.dumps(image),
        }
        # Every variable of the step's own `env:`, so that a renamed one is found here.
        env.update({k: "" for s in steps for k in s["env"]})
        env.update(REPO=repo, TAG="c1-b1-optimized", SKIP_EXISTING="true", JOB_STATUS="success")
        log = ""
        for s in steps:
            r = subprocess.run(["bash", "-c", s["run"]], env=env, text=True, capture_output=True)
            log += r.stdout + r.stderr
            if r.returncode:
                return r.returncode, log, ""
            with open(out) as f:
                got = dict(line.rstrip("\n").split("=", 1) for line in f)
            env.update(REUSED=got["digest"], AGE=got.get("age", ""))
        with open(summary) as f:
            return 0, log, f.read()


def main():
    with open(WORKFLOW) as f:
        job = yaml.safe_load(f)["jobs"]["image"]
    steps = [s for s in job["steps"] if s.get("id") in ("existing", "result")]
    bad = 0

    def case(name, ok, detail):
        nonlocal bad
        bad += not ok
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n{detail}"))

    case(
        "the summary reads the step's age",
        steps[1]["env"]["AGE"] == "${{ steps.existing.outputs.age }}",
        steps[1]["env"],
    )
    now = datetime.datetime.now(datetime.timezone.utc)

    def made(hours):
        return {
            "created": (now - datetime.timedelta(hours=hours)).strftime(
                "%Y-%m-%dT%H:%M:%S.123456789Z"
            )
        }

    dev, release = "ghcr.io/o/r-dev", "ghcr.io/o/r"
    for name, repo, image, shown, warned in (
        ("a fresh one shows its age only", dev, made(5), "5 h ago)", False),
        ("one past 24 h is warned about", dev, made(30), "30 h ago. **Warning:**", True),
        (
            "an index is read by platform",
            dev,
            {"linux/amd64": made(30)},
            "30 h ago. **Warning:**",
            True,
        ),
        ("an unreadable age stops nothing", dev, "fail", "(age unknown)", False),
        ("an odd answer stops nothing", dev, "[]", "(age unknown)", False),
        ("a release image has no age", release, made(30), f"{DIGEST}`\n", False),
    ):
        rc, log, text = run(steps, repo, image)
        ok = (
            rc == 0
            and shown in text
            and ("::warning::" in log) == warned
            and ("Warning" in text) == warned
        )
        case(name, ok, f"exit {rc}\n{log}\n{text}")
    print("test_reused_age: " + ("ok" if not bad else f"{bad} failed"))
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
