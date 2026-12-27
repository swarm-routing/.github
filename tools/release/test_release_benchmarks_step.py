#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for reusable-release.yml's `benchmarks` step (swarm-routing/benchmarks#24).

The step's own `run:` script, read from the workflow, runs under bash with a
fake `gh`. An admitted protocol's release sends one `protocol-release` with its
repository, tag and commit; a repository no suite admits, a missing token and
any API failure send nothing, and none of them fails the release. A re-run that
found the release out (`published` is `kept`, #1361) sends nothing and prints
the command."""

import json
import pathlib
import subprocess
import sys
import tempfile

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/reusable-release.yml"
SUITES = {
    "global.toml": '[admitted.termite]\nrepo = "swarm-routing/Termite"\n',
    # the same entry as TOML allows it to be written
    "other.toml": '[admitted.ara]\n  repo="swarm-routing/ARA"  # compact\n',
    "inline.toml": 'admitted = { hopnet = { repo = "swarm-routing/HOPNET" } }\n',
}
FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
s = json.loads(os.environ["SUITES"])
path = next(x for x in a if x.startswith("repos/"))
if os.environ["FAIL"] and path.endswith(os.environ["FAIL"]):
    sys.exit("HTTP 500")
if not os.environ["GH_TOKEN"]:
    sys.exit("no token")
if path.endswith("/dispatches"):
    open(os.environ["SENT"], "a").write(" ".join(x for x in a if "=" in x) + "\\n")
elif path.endswith("/suites"):
    print("\\n".join(s))
else:
    print(s[path.rsplit("/", 1)[1]])
"""


def run(repo, token="t", fail="", published=""):
    """(exit code, the dispatches sent, the job summary)."""
    wf = yaml.safe_load(WORKFLOW.read_text())
    steps = wf["jobs"]["notify-org"]["steps"]
    script = next(s["run"] for s in steps if s.get("id") == "benchmarks")
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        (d / "gh").write_text(FAKE_GH)
        (d / "gh").chmod(0o755)
        (d / "sent").touch()
        env = {
            "PATH": f"{tmp}:/usr/bin:/bin:{pathlib.Path(sys.executable).parent}",
            "GH_TOKEN": token,
            "READ_TOKEN": "job",
            "PUBLISHED": published,
            "GITHUB_REPOSITORY": repo,
            "TAG": "v1.2.3",
            "COMMIT": "a" * 40,
            "GITHUB_STEP_SUMMARY": str(d / "summary"),
            "SUITES": json.dumps(SUITES),
            "FAIL": fail,
            "SENT": str(d / "sent"),
        }
        rc = subprocess.run(
            ["bash", "-e", "-c", script], env=env, capture_output=True, check=False
        ).returncode
        return rc, (d / "sent").read_text().splitlines(), (d / "summary").read_text()


def main():
    want = [
        "event_type=protocol-release client_payload[repository]={} "
        "client_payload[tag]=v1.2.3 client_payload[commit]=" + "a" * 40
    ]
    ok = True

    def check(name, got):
        nonlocal ok
        ok = ok and got
        print(f"{'ok  ' if got else 'FAIL'} {name}")

    for repo in (
        "swarm-routing/Termite",
        "swarm-routing/termite",
        "swarm-routing/ARA",
        "swarm-routing/HOPNET",
    ):
        rc, sent, _ = run(repo)
        check(f"{repo}: one event", rc == 0 and sent == [want[0].format(repo)])
    for repo in ("swarm-routing/swarm-core", "swarm-routing/Term"):
        rc, sent, text = run(repo)
        check(f"{repo}: not admitted, no event", rc == 0 and not sent and "No benchmark" in text)
    for token in ("t", ""):
        for published in ("", "kept"):
            rc, sent, text = run("swarm-routing/swarm-core", token=token, published=published)
            check(
                f"not admitted, token {token!r}, published {published!r}: no command",
                rc == 0 and not sent and "gh workflow" not in text and "No benchmark" in text,
            )
    payload = json.dumps(
        {"repository": "swarm-routing/Termite", "tag": "v1.2.3", "commit": "a" * 40},
        separators=(",", ":"),
    )
    for name, args, outcome in (
        ("no token", {"token": ""}, "run not started"),
        ("the list fails", {"fail": "/suites"}, "run not started"),
        ("a suite cannot be read", {"fail": "/global.toml"}, "run not started"),
        ("the dispatch fails", {"fail": "/dispatches"}, "run may not have started"),
        ("the release was out", {"published": "kept"}, "run not started by this re-run"),
    ):
        rc, sent, text = run("swarm-routing/Termite", **args)
        check(f"{name}: a warning, not a failure", rc == 0 and not sent and outcome in text)
        check(
            f"{name}: the summary has the whole command",
            f"payload='{payload}'" in text and "dry_run=false" in text,
        )
        check(
            f"{name}: the condition is stated only when the suites could not be read",
            ("Only if a suite" in text) == (args.get("fail") in ("/suites", "/global.toml")),
        )
    wf = yaml.safe_load(WORKFLOW.read_text())
    job = wf["jobs"]["notify-org"]
    limits = sum(s.get("timeout-minutes", 0) for s in job["steps"])
    check("the job outlasts its steps", job["timeout-minutes"] > limits)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
