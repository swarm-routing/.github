#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for ns3-release.yml's steps (swarm-routing/sim-containers#93).

The own `run:` scripts of its `decide` and `benchmarks` steps, read from the
workflow, run under bash in a two-commit git repository with a fake `gh`; the
second only when the first says send, as the workflow's `if:` does. A push that raises the lock's
NS3_VERSION sends one `ns3-release` with the lock's ref and digest; the same
or an older version sends nothing; a dry run never sends; what cannot be
decided or sent fails a push and leaves the command to send it by hand."""

import json
import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/ns3-release.yml"
REPO = "ghcr.io/swarm-routing/ns3-dev"
D1, D2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
FAKE_GH = """#!/usr/bin/env python3
import os, sys
open(os.environ["SENT"], "a").write(" ".join(sys.argv[1:]) + "\\n")
sys.exit("HTTP 500" if os.environ["FAIL"] else 0)
"""


def lock(ns3, digest, tag="-optimized-abcdef1"):
    text = (
        f"# a comment\nNS3_VERSION={ns3}\nNS3_IMAGE_REPO={REPO}\nIMAGE_OPTIMIZED_DIGEST={digest}\n"
    )
    return text + (f"IMAGE_OPTIMIZED_TAG={ns3}{tag}\n" if tag else "")


def step(name):
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["notify"]["steps"]
    return next(s for s in steps if s.get("id") == name)


def run(old, new, send=True, before="HEAD~1", token="t", fail=""):
    """(exit code, the `gh` calls, the job summary) of the lock moving `old` -> `new`."""
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        work = d / "work"
        work.mkdir()

        def git(*a):
            return subprocess.run(
                ["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                cwd=work,
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()

        git("init", "-q")
        git("config", "commit.gpgsign", "false")
        git("remote", "add", "origin", str(work))
        for text in (old, new):
            (work / "ns3-image.lock").write_text(text)
            git("add", "ns3-image.lock")
            git("commit", "-q", "--allow-empty", "-m", "lock")
        (d / "gh").write_text(FAKE_GH)
        (d / "gh").chmod(0o755)
        (d / "sent").touch()
        (d / "summary").touch()
        (d / "output").touch()
        env = {
            "PATH": f"{tmp}:/usr/bin:/bin:{pathlib.Path(sys.executable).parent}",
            "GH_TOKEN": token,
            "BEFORE": git("rev-parse", before) if before.startswith("HEAD") else before,
            "SEND": str(send).lower(),
            "RUNNER_TEMP": tmp,
            "GITHUB_STEP_SUMMARY": str(d / "summary"),
            "GITHUB_OUTPUT": str(d / "output"),
            "FAIL": fail,
            "SENT": str(d / "sent"),
        }

        def script(name):
            cmd = ["bash", "-e", "-c", step(name)["run"]]
            return subprocess.run(cmd, cwd=work, env=env, capture_output=True, check=False)

        rc = script("decide").returncode
        out = dict(x.split("=", 1) for x in (d / "output").read_text().splitlines())
        if rc == 0 and out.get("send") == "true":
            env.update(REF=out["ref"], DIGEST=out["digest"], WHAT=out["what"])
            rc = script("benchmarks").returncode
        return rc, (d / "sent").read_text().splitlines(), (d / "summary").read_text()


def main():
    ok = True

    def check(name, got, detail=""):
        nonlocal ok
        ok = ok and got
        print(f"{'ok  ' if got else 'FAIL'} {name}" + ("" if got else f"  {detail}"))

    def event(ref):
        return [
            "api -X POST repos/swarm-routing/benchmarks/dispatches -f event_type=ns3-release "
            f"-f client_payload[ref]={ref} -f client_payload[digest]={D2}"
        ]

    old, new = lock("3.49", D1), lock("3.50", D2)
    for name, a, b, ref in (
        ("a new ns-3 release", old, new, f"{REPO}:3.50-optimized-abcdef1"),
        (
            "a rebuild's tag, from a lock with no tag key",
            lock("3.49", D1, None),
            lock("3.50", D2, "-optimized-abcdef1-r51800543087-2"),
            f"{REPO}:3.50-optimized-abcdef1-r51800543087-2",
        ),
        ("3.9 -> 3.50, by version", lock("3.9", D1), new, f"{REPO}:3.50-optimized-abcdef1"),
    ):
        got = run(a, b)
        check(f"{name}: one event", got[0] == 0 and got[1] == event(ref), got)
    for name, a, b in (
        ("a new image of the same release", old, lock("3.49", D2)),
        ("an older release (a revert)", new, old),
    ):
        got = run(a, b)
        check(
            f"{name}: nothing sent", got[0] == 0 and not got[1] and "nothing to send" in got[2], got
        )

    got = run(old, new, send=False, token="")
    check(
        "a pull request: says what the merge would send, sends nothing",
        got[0] == 0 and not got[1] and "Dry run" in got[2] and D2 in got[2],
        got,
    )
    got = run(old, old, send=False, before="", token="")
    check(
        "a dispatch: prints the current lock's payload, sends nothing",
        got[0] == 0 and not got[1] and "Dry run" in got[2] and D1 in got[2],
        got,
    )
    no_tag = lock("3.50", D2, None)
    got = run(old, no_tag, send=False)
    check("a dry run with no tag key: a warning, no failure", got[0] == 0 and not got[1], got)

    payload = json.dumps(
        {"ref": f"{REPO}:3.50-optimized-abcdef1", "digest": D2}, separators=(",", ":")
    )
    for name, b, args, calls, outcome in (
        ("no token", new, {"token": ""}, 0, "not sent"),
        ("the lock before is unknown", new, {"before": "0" * 40}, 0, "not sent"),
        ("the dispatch fails", new, {"fail": "1"}, 1, "may not have been sent"),
        ("no tag key", no_tag, {}, 0, "not sent"),
        ("a rolling tag", lock("3.50", D2, "-optimized"), {}, 0, "not sent"),
        ("another release's tag", new.replace("TAG=3.50", "TAG=3.49"), {}, 0, "not sent"),
        ("a short digest", lock("3.50", "sha256:abc"), {}, 0, "not sent"),
    ):
        got = run(old, b, **args)
        check(
            f"{name}: the push fails and says so",
            got[0] == 1 and len(got[1]) == calls and f"ns3-release {outcome}" in got[2],
            got,
        )
        if b is new:
            check(
                f"{name}: the summary has the whole command", f"payload='{payload}'" in got[2], got
            )

    wf = yaml.safe_load(WORKFLOW.read_text())
    job = wf["jobs"]["notify"]
    check("only the lock starts it on main", wf[True]["push"]["paths"] == ["ns3-image.lock"])
    check(
        "only a push sends, compared with the lock before it",
        step("decide")["env"]
        == {
            "BEFORE": "${{ github.event_name == 'push' && github.event.before"
            " || github.event.pull_request.base.sha }}",
            "SEND": "${{ github.event_name == 'push' }}",
        },
    )
    check(
        "the token is made only to send",
        all(step(s)["if"] == "steps.decide.outputs.send == 'true'" for s in ("bot", "benchmarks")),
    )
    narrowed = {k: v for k, v in step("bot")["with"].items() if k.startswith(("repo", "perm"))}
    check(
        "the token is for the benchmarks' contents alone",
        narrowed == {"repositories": "benchmarks", "permission-contents": "write"},
        narrowed,
    )
    check(
        "every push has its own group, so no event is replaced; a pull request's runs replace",
        wf["concurrency"]
        == {
            "group": "ns3-release-${{ github.event_name == 'pull_request' && github.ref"
            " || github.run_id }}",
            "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
        },
    )
    check(
        "the fetch ends before its step does",
        "timeout 60 git fetch" in step("decide")["run"] and step("decide")["timeout-minutes"] > 1,
    )
    check(
        "the job outlasts its steps",
        job["timeout-minutes"] > sum(s["timeout-minutes"] for s in job["steps"]),
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
