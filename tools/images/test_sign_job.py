#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""The `sign` job of reusable-ns3-image.yml, run from the workflow's own text (#1364).

    test_sign_job.py

Takes the step that hands a pushed image over and the whole `sign` job out of the
workflow, evaluates their conditions and runs their scripts in order, with `docker`,
`cosign` and `gh` replaced by one fake registry. An action (`uses:`) is not run; an
attestation it would write is recorded. It shows that a re-run completes the digest
the `image` job pushed and nothing else, whatever the tag holds by then. It does not
show what GitHub does between attempts: a job that is not run again keeps its outputs
("Re-running workflows and jobs", docs.github.com). Needs PyYAML, as ci.yml's lint job.
"""

import json
import os
import re
import subprocess
import sys
import tempfile

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "reusable-ns3-image.yml")
OURS, FORGED = "sha256:" + "a" * 64, "sha256:" + "f" * 64
ALL = ["provenance", "sbom", "signature"]
FAKE = r"""#!/usr/bin/env python3
import json, os, re, sys
path, tool, args = os.environ["FAKE_REGISTRY"], os.path.basename(sys.argv[0]), sys.argv[1:]
reg = json.load(open(path))
digest = next((m[0] for a in args for m in [re.search("sha256:[0-9a-f]{64}", a)] if m), None)
has = reg["has"].setdefault(digest, []) if digest else []
def done(rc=0, out=""):
    json.dump(reg, open(path, "w"))
    print(out)
    sys.exit(rc)
if tool == "cosign" and args[0] == "sign":
    if reg["sign_fails"]:
        done(1)
    has.append("signature")
    done()
if tool == "cosign":
    done("signature" not in has)
if tool == "gh":
    there = has if "--bundle-from-oci" in args else has + reg["api"]
    done(("sbom" if "https://cyclonedx.org/bom" in args else "provenance") not in there)
if args[0] == "run":  # Trivy
    done(0, '{"components": []}')
if args[:3] == ["buildx", "imagetools", "create"]:
    reg["tags"][args[args.index("-t") + 1].rsplit(":", 1)[1]] = digest
    done()
if args[:3] == ["buildx", "imagetools", "inspect"]:
    found = digest or reg["tags"].get(args[3].rsplit(":", 1)[1])
    if not found:
        done(1, "ERROR: not found")
    labels = {"org.opencontainers.image.version": "v1.2.0-optimized"}
    done(0, json.dumps({"digest": found} if ".Manifest" in args[-1] else {"config": {"Labels": labels}}))
reg["other"].append(args)  # a build or a push
done(9)
"""


def evaluate(text, ctx):
    """A workflow expression, for the operators and functions these jobs use."""

    def value(m):
        if m[0][0] == "'":
            return m[0]
        v = ctx
        for part in m[0].split("."):
            v = v.get(part, "") if isinstance(v, dict) else ""
        return repr(v)

    text = re.sub(r"'[^']*'|\b(?:steps|inputs|github|matrix|needs|secrets)\.[\w.-]*\w", value, text)
    text = re.sub(r"!(?!=)", " not ", text.replace("&&", " and ").replace("||", " or "))
    names = {
        "format": lambda f, *a: re.sub(r"\{(\d)\}", lambda m: a[int(m[1])], f),
        "contains": lambda a, b: b in a,
        "failure": lambda: ctx["failed"],
        "cancelled": lambda: False,
        "always": lambda: True,
    }
    return eval(" ".join(text.split()), {"__builtins__": {}}, names)  # our own workflow's text


def fill(text, ctx):
    return re.sub(r"\$\{\{(.*?)\}\}", lambda m: str(evaluate(m[1], ctx)), str(text))


def run_steps(steps, job_env, ctx, work, env):
    """Runs them as the runner does; (did the job pass, the names that ran, the log)."""
    ran, log = [], ""
    ctx.update(steps={}, failed=False)
    for s in steps:
        cond = s.get("if", "True")
        status = re.search(r"\b(failure|always)\(\)", cond)
        if (ctx["failed"] and not status) or not evaluate(cond, ctx):
            continue
        ran.append(s.get("name", s.get("uses")))
        out = os.path.join(work, "output")
        open(out, "w").close()
        if "uses" in s:
            given = {k: fill(v, ctx) for k, v in s.get("with", {}).items()}
            if s["uses"].startswith("actions/attest@"):
                with open(env["FAKE_REGISTRY"]) as f:
                    reg = json.load(f)
                part = "sbom" if "sbom-path" in given else "provenance"
                reg["api"].append(part)
                if given.get("push-to-registry", "").lower() == "true":
                    reg["has"].setdefault(given["subject-digest"], []).append(part)
                with open(env["FAKE_REGISTRY"], "w") as f:
                    json.dump(reg, f)
        else:
            mine = {k: fill(v, ctx) for k, v in {**job_env, **s.get("env", {})}.items()}
            r = subprocess.run(
                ["bash", "-e", "-c", s["run"]],
                cwd=work,
                env={**env, **mine, "GITHUB_OUTPUT": out},
                capture_output=True,
                text=True,
            )
            log += r.stdout + r.stderr
            ctx["failed"] = ctx["failed"] or r.returncode != 0
        if s.get("id"):
            with open(out) as f:
                got = dict(line.split("=", 1) for line in f.read().splitlines())
            ctx["steps"][s["id"]] = {"outputs": got}
    return not ctx["failed"], ran, log


def main():
    with open(WORKFLOW, encoding="utf-8") as f:
        jobs = yaml.safe_load(f)["jobs"]
    failures = []

    def check(name, ok, detail=""):
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {detail}"))
        if not ok:
            failures.append(name)

    with tempfile.TemporaryDirectory() as work:
        tools = os.path.join(work, "bin")
        os.mkdir(tools)
        for name in ("docker", "cosign", "gh"):
            with open(os.path.join(tools, name), "w") as f:
                f.write(FAKE)
            os.chmod(os.path.join(tools, name), 0o755)
        os.symlink(ROOT, os.path.join(work, ".org"))
        path = os.path.join(work, "registry.json")
        env = {
            **os.environ,
            "PATH": tools + os.pathsep + os.environ["PATH"],
            "FAKE_REGISTRY": path,
            "GITHUB_REPOSITORY": "o/x",
            "GITHUB_STEP_SUMMARY": os.path.join(work, "summary"),
        }

        def context(attempt="1"):
            return {
                "inputs": {"push": True, "latest": True, "tag": "v1.2.0", "modules": "x=ns3"},
                "matrix": {"profile": "optimized"},
                "github": {"run_attempt": attempt, "actor": "a", "token": "t"},
            }

        # what the image job hands over, by its own step
        hand = next(s for s in jobs["image"]["steps"] if s.get("id") == "handed")

        def handed(digest="", reused=""):
            deps = "core=o/core@" + "c" * 40
            outputs = {
                "EXISTING": {"digest": reused},
                "PUSH": {"digest": digest},
                "RESOLVE": {"repo": "ghcr.io/o/x", "ns3": "3.48"},
                "BUILD": {"deps": deps, "revision": "d" * 40},
            }
            known = {k.lower(): {"outputs": v} for k, v in outputs.items()}
            given = {k: fill(v, {**context(), "steps": known}) for k, v in hand["env"].items()}
            out = os.path.join(work, "handed")
            open(out, "w").close()
            subprocess.run(
                ["bash", "-e", "-c", hand["run"]],
                env={**env, **given, "PROFILE": "optimized", "GITHUB_OUTPUT": out},
                check=True,
            )
            with open(out) as f:
                return dict(line.split("=", 1) for line in f.read().splitlines())

        def sign(outputs, has=(), tag=OURS, attempt="2", sign_fails=False, api=()):
            """(does the job start, did it pass, steps, log, registry after it)"""
            reg = {
                "tags": {"v1.2.0-optimized": tag},
                "has": {OURS: list(has)},
                "api": list(api),  # GitHub's record of an attestation, not in the registry
                "other": [],
                "sign_fails": sign_fails,
            }
            with open(path, "w") as f:
                json.dump(reg, f)
            job, ctx = jobs["sign"], context(attempt)
            image = {"steps": {hand["id"]: {"outputs": outputs}}}
            declared = {k: fill(v, image) for k, v in jobs["image"]["outputs"].items()}
            ctx["needs"] = {"image": {"outputs": declared}}
            starts = evaluate(job["if"], ctx)
            # `needs.image.outputs[...]`: an index by the matrix, resolved here
            text = json.dumps(job["steps"]).replace(
                "needs.image.outputs[format('pushed_{0}', matrix.profile)]",
                "needs.image.outputs.pushed_optimized",
            )
            passed, ran, log = run_steps(json.loads(text), job["env"], ctx, work, env)
            with open(path) as f:
                return starts, passed, ran, log, json.load(f)

        ours = handed(OURS)
        check(
            "the image job declares what it hands over, for every profile",
            set(ours) <= set(jobs["image"]["outputs"])
            and all(
                v == f"${{{{ steps.{hand['id']}.outputs.{k} }}}}"
                for k, v in jobs["image"]["outputs"].items()
                if k.startswith("pushed_")
            ),
        )
        starts, passed, ran, log, reg = sign(ours, attempt="1")
        check(
            "first attempt: signed, attested, rolling tags moved",
            starts
            and passed
            and sorted(reg["has"][OURS]) == ALL
            and reg["tags"]["latest"] == reg["tags"]["latest-optimized"] == OURS,
            (ran, log, reg),
        )
        starts, passed, ran, log, reg = sign(ours, attempt="1", sign_fails=True)
        check(
            "a failed signature: the job fails and says how to finish",
            not passed and "Re-run failed jobs" in log and "provenance" not in reg["has"][OURS],
            (ran, log),
        )
        for has in ((), ("signature",), ("sbom",), ("signature", "provenance"), ALL):
            starts, passed, ran, log, reg = sign(ours, has)
            check(
                f"re-run with {', '.join(has) or 'nothing'} there: completed once, same digest",
                starts
                and passed
                and sorted(reg["has"][OURS]) == ALL
                and reg["tags"]["v1.2.0-optimized"] == OURS
                and reg["tags"]["latest"] == OURS
                and not reg["other"],
                (ran, log, reg),
            )
        starts, passed, ran, log, reg = sign(ours, ["signature"], api=["provenance", "sbom"])
        check(
            "re-run after an attestation's upload to the registry failed: made again",
            passed and sorted(reg["has"][OURS]) == ALL,
            (ran, log, reg),
        )
        starts, passed, ran, log, reg = sign(ours, tag=FORGED)
        check(
            "another image on the tag is never signed, whatever its labels say",
            FORGED not in reg["has"]
            and FORGED not in (reg["tags"].get("latest"), reg["tags"].get("latest-optimized")),
            (ran, log, reg),
        )
        starts, _, _, _, _ = sign({})
        check("nothing handed over: the job does not start", not starts)
        other = {"pushed_debug": ours["pushed_optimized"]}
        starts, passed, ran, log, reg = sign(other)
        check(
            "only another profile handed over: this leg stops, nothing signed",
            starts
            and not passed
            and "handed over no optimized image" in log
            and not reg["has"][OURS],
            (ran, log, reg),
        )
        starts, passed, ran, log, reg = sign(handed(reused=OURS))
        check(
            "a reused image: nothing to sign, not a failure",
            not starts or (passed and not reg["has"][OURS]),
            (ran, log, reg),
        )
        bad = {"pushed_optimized": ours["pushed_optimized"].replace(OURS, "sha256:x\nREPO=y")}
        _, passed, ran, log, reg = sign(bad)
        check("a digest that is none stops it", not passed and not reg["has"][OURS], (ran, log))
    print(f"test_sign_job: {'ok' if not failures else f'{len(failures)} failed'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
