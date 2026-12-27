#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for .github/actions/bot-token's inputs (#1409).

The inputs that narrow the App token are optional, empty by default and passed
on as they are: actions/create-github-app-token ignores an empty value, so a
caller without them gets the whole org's token as before. GitHub only warns of
an input an action does not have, so a misspelt one would leave a token wide:
every caller here gives only inputs the action has."""

import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
ACTION = "./.github/actions/bot-token"
OLD = ("app-id", "private-key", "fallback-token")


def main():
    ok = True

    def check(name, got, detail=""):
        nonlocal ok
        ok = ok and got
        print(f"{'ok  ' if got else 'FAIL'} {name}" + ("" if got else f"  {detail}"))

    action = yaml.safe_load((ROOT / ACTION / "action.yml").read_text())
    inputs = action["inputs"]
    narrow = [k for k in inputs if k not in OLD]
    check("the inputs of before are still there", set(OLD) <= set(inputs))
    check(
        "every input is optional and empty by default",
        all(v["required"] is False and v["default"] == "" for v in inputs.values()),
    )
    app = next(s for s in action["runs"]["steps"] if s.get("id") == "app")["with"]
    want = {
        "client-id": "${{ inputs.app-id }}",
        "private-key": "${{ inputs.private-key }}",
        "owner": "swarm-routing",
    } | {k: f"${{{{ inputs.{k} }}}}" for k in narrow}
    check("each narrowing input reaches the App token under its own name", app == want, app)

    callers = 0
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text())["jobs"].items():
            for step in job.get("steps", []):
                if step.get("uses") != ACTION:
                    continue
                callers += 1
                got = step["with"]
                extra = set(got) - set(inputs)
                check(f"{path.name} {name}: only inputs the action has", not extra, extra)
                perms = {k: v for k, v in got.items() if k.startswith("permission-")}
                check(
                    f"{path.name} {name}: read or write, and with a repository or not at all",
                    set(perms.values()) <= {"read", "write"}
                    and bool(perms) == bool(got.get("repositories")),
                    got,
                )
    check("the callers were found", callers > 0)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
