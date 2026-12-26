#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for reusable-release.yml's step "Publish the release" (#1361):
its `run:` script, read from the workflow, runs under bash with a fake `gh`
that keeps a release in a directory and, as GitHub does, refuses to change the
assets of an immutable one. Exits non-zero when a case fails; no pytest.

Covered: no release (created with every asset); a mutable release and a draft
left by a cut-off upload (completed, and published); an immutable release: the
same assets pass with nothing uploaded and the published files handed to the
later jobs, a .tar.gz with other timestamps passes by its contents, and one
with another file, a changed asset, a missing asset, an asset this run did not
build and a published file that fails SHA256SUMS each fail, named."""

import hashlib
import io
import os
import subprocess
import sys
import tarfile
import tempfile

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW = os.path.join(HERE, "..", "..", ".github", "workflows", "reusable-release.yml")

# `gh` over $FAKE: assets/ (the release exists when it does), state, log
GH = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE/log"
state="$(cat "$FAKE/state")"
case "$1 $2" in
  "release view") [ "$state" != none ] ;;
  "release create")
    mkdir -p "$FAKE/assets"; echo immutable > "$FAKE/state"
    for a in "$@"; do case "$a" in */release/*) cp "$a" "$FAKE/assets/" ;; esac; done ;;
  "release upload")
    if [ "$state" = immutable ]; then
      echo "HTTP 422: Validation Failed: Cannot delete asset from an immutable release" >&2; exit 1
    fi
    for a in "$@"; do case "$a" in */release/*) cp "$a" "$FAKE/assets/" ;; esac; done ;;
  "release edit")
    case "$*" in *--draft=false*) [ "$state" = draft ] && echo immutable > "$FAKE/state" ;; esac; true ;;
  "release download")
    while [ "$1" != --dir ]; do shift; done
    cp "$FAKE"/assets/* "$2/" ;;
  "api repos/swarm-routing/demo/releases/tags/v1.0.0")
    case "$state" in
      immutable) echo true ;; mutable) echo false ;;
      *) echo '{"message":"Not Found"}'; echo "HTTP 404" >&2; exit 1 ;;
    esac ;;
  *) echo "fake gh: $*" >&2; exit 9 ;;
esac
"""


def publish_job():
    with open(WORKFLOW, encoding="utf-8") as f:
        return yaml.safe_load(f)["jobs"]["publish"]["steps"]


def tgz(files, mtime):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for name, text in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mtime = len(text), mtime
            t.addfile(info, io.BytesIO(text.encode()))
    return out.getvalue()


def release(attempt, **assets):
    """The files of one attempt: the caller's, and what the workflow writes."""
    files = {
        "demo-1.0.0.whl": b"wheel",
        "demo-1.0.0.tar.gz": tgz({"demo/a.py": "a = 1\n"}, attempt),
        "demo-1.0.0.cdx.json": b'{"serialNumber": "%d"}' % attempt,
    }
    files.update({k.replace("__", "."): v for k, v in assets.items()})
    files = {k: v for k, v in files.items() if v is not None}
    sums = "".join(f"{hashlib.sha256(v).hexdigest()}  {k}\n" for k, v in sorted(files.items()))
    files["SHA256SUMS"] = sums.encode()
    files["demo-1.0.0.sigstore.json"] = b"signature %d" % attempt
    return files


def write(d, files):
    os.makedirs(d)
    for name, data in files.items():
        with open(os.path.join(d, name), "wb") as f:
            f.write(data)


def read(d):
    out = {}
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        with open(os.path.join(d, name), "rb") as f:
            out[name] = f.read()
    return out


def run(script, state, published, rebuilt):
    """(exit code, output, the release's files, the run's files, GITHUB_OUTPUT, gh's calls)"""
    with tempfile.TemporaryDirectory() as d:
        fake, tmp, bin_ = (os.path.join(d, x) for x in ("fake", "tmp", "bin"))
        os.makedirs(fake)
        os.makedirs(bin_)
        if published is not None:
            write(os.path.join(fake, "assets"), published)
        with open(os.path.join(fake, "state"), "w") as f:
            f.write(state)
        gh = os.path.join(bin_, "gh")
        with open(gh, "w") as f:
            f.write(GH)
        os.chmod(gh, 0o755)
        write(os.path.join(tmp, "rel", "release"), rebuilt)
        write(os.path.join(tmp, "rel", "meta"), {"notes.md": b"notes"})
        env = {
            "PATH": bin_ + os.pathsep + os.environ["PATH"],
            "FAKE": fake,
            "RUNNER_TEMP": tmp,
            "TAG": "v1.0.0",
            "GITHUB_REPOSITORY": "swarm-routing/demo",
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_OUTPUT": os.path.join(d, "output"),
            "GITHUB_STEP_SUMMARY": os.path.join(d, "summary"),
        }
        r = subprocess.run(
            ["bash", "-e", "-c", script], env=env, cwd=d, capture_output=True, text=True
        )
        output = ""
        if os.path.exists(env["GITHUB_OUTPUT"]):
            with open(env["GITHUB_OUTPUT"]) as f:
                output = f.read()
        with open(os.path.join(fake, "log")) as f:
            log = f.read()
        return (
            r.returncode,
            r.stdout + r.stderr,
            read(os.path.join(fake, "assets")),
            read(os.path.join(tmp, "rel", "release")),
            output,
            log,
        )


def main():
    failures = []

    def check(name, cond, detail=""):
        print(f"{'ok  ' if cond else 'FAIL'} {name}")
        if not cond:
            failures.append(name)
            print(detail)

    steps = publish_job()
    names = [s.get("name") for s in steps]
    step = steps[names.index("Publish the release")]
    script = step["run"]
    first, again = release(1), release(2)

    rc, out, assets, _, output, _ = run(script, "none", None, first)
    check("no release: created with every asset", rc == 0 and assets == first, out)
    check("no release: the artifact is not replaced", "published=" not in output, output)

    for state in ("mutable", "draft"):
        part = {k: v for k, v in first.items() if k != "SHA256SUMS"}
        rc, out, assets, _, _, log = run(script, state, part, again)
        check(f"{state}: assets completed", rc == 0 and assets == again, out)
        check(f"{state}: left published", "--draft=false" in log, log)

    rc, out, assets, files, output, log = run(script, "immutable", first, again)
    check("immutable, same assets: passes", rc == 0 and "published=kept" in output, out)
    check("immutable: nothing uploaded or edited", "upload" not in log and "edit" not in log, log)
    check("immutable: the later jobs get the published files", files == first == assets, out)
    check(
        "immutable: a .tar.gz with other timestamps passes by its contents",
        first["demo-1.0.0.tar.gz"] != again["demo-1.0.0.tar.gz"]
        and "::notice::demo-1.0.0.tar.gz: the same files" in out,
        out,
    )

    other = tgz({"demo/a.py": "a = 2\n"}, 2)
    extra = tgz({"demo/a.py": "a = 1\n", "demo/b.py": ""}, 2)
    for name, rebuilt, want in (
        ("a changed asset", {"demo-1__0__0__whl": b"other"}, "demo-1.0.0.whl differs"),
        ("a .tar.gz with a changed file", {"demo-1__0__0__tar__gz": other}, "tar.gz differs"),
        ("a .tar.gz with one more file", {"demo-1__0__0__tar__gz": extra}, "tar.gz differs"),
        ("an asset not published", {"new__zip": b"z"}, "new.zip is not in the published"),
        ("an asset not rebuilt", {"demo-1__0__0__whl": None}, "demo-1.0.0.whl is in the published"),
    ):
        rc, out, assets, _, output, log = run(script, "immutable", first, release(2, **rebuilt))
        check(
            f"immutable, {name}: fails with its name",
            rc != 0 and "::error::" in out and want in out and "published=" not in output,
            out,
        )
    broken = dict(first, **{"demo-1.0.0.whl": b"tampered"})
    rc, out, *_ = run(script, "immutable", broken, dict(again, **{"demo-1.0.0.whl": b"tampered"}))
    check("immutable: published files that fail SHA256SUMS stop the run", rc != 0, out)

    up = steps[names.index("The published files, for the later jobs")]
    check(
        "the artifact is replaced only for a kept release, under the build's name",
        "steps.publish.outputs.published == 'kept'" in up["if"]
        and step["id"] == "publish"
        and up["with"]["overwrite"] is True
        and up["with"]["name"] == "${{ needs.build.outputs.artifact }}",
    )
    print(f"release publish-step self-test: {f'{len(failures)} failed' if failures else 'ok'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
