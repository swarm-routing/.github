#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for org_sync.py against throwaway fixture repos. Exits non-zero on
the first failure; no pytest dependency."""

import contextlib
import email.message
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import org_sync  # noqa: E402

sys.path.insert(0, os.path.join(HERE, "..", "zenodo"))
import zenodo  # noqa: E402

ORG = org_sync.ORG
# the template pin (#586): no lock unless a test names a commit, so the
# fixtures render the same on a feature branch, a dirty tree and CI
REAL_ORG_COMMIT = org_sync.org_commit
org_sync.org_commit = lambda: (None, "self-test")


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        rc = org_sync.main(list(argv))
    return rc, out.getvalue()


def fresh():
    d = tempfile.mkdtemp()
    subprocess.run(["git", "-C", d, "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", d, "remote", "add", "origin", "https://github.com/swarm-routing/demo"],
        check=True,
    )
    return d


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def edit(d, path, old, new):
    p = os.path.join(d, path)
    text = read(p)
    assert old in text, (path, old)
    write(p, text.replace(old, new, 1))


def check(cond, msg):
    if not cond:
        sys.exit(f"FAIL: {msg}")
    print(f"ok    {msg}")


# 1. init on an empty repo creates everything, and check is then clean.
for kind in org_sync.KINDS:
    d = fresh()
    rc, _ = run("init", d, "--kind", kind, "--dual", "tools/")
    check(rc == 0, f"init --kind {kind} succeeds")
    check(run("check", d)[0] == 0, f"check is clean right after init ({kind})")
    check("differs" not in run("seeds", d)[1], f"every seed reads same right after init ({kind})")
    mk = read(os.path.join(d, "Makefile"))
    for t in org_sync.MAKE_TARGETS:
        assert f"\n{t}:" in mk, (kind, t)
    check(not re.search(r"@[A-Z_]+@", mk), f"no unrendered @PLACEHOLDER@ in the {kind} Makefile")

    lic = re.search(r"SPDX-License-Identifier: (.*)", mk).group(1)
    check(lic == "GPL-2.0-only", f"a partly dual repo's Makefile is GPL-2.0-only ({kind})")
    if kind == "protocol":
        for target in ("build", "test"):
            recipe = mk.split(f"\n{target}:", 1)[1].split("\n\n", 1)[0]
            check("if [ -d ns3 ]" in recipe, f"a protocol repo's {target} waits for ns3/")

# single dual-licensed files keep no trailing slash; directories get one
check(org_sync.dual_root("test/run.sh") == "test/run.sh", "a dual file root stays a file")
for root in ("./tools", ".github", ".github/", "tools"):
    check(org_sync.dual_root(root).endswith("/"), f"a dual directory root ends in / ({root})")
d = fresh()
run("init", d, "--kind", "container", "--dual", "tools/", "--dockerfile", "docker/Dockerfile")
check(
    "DOCKERFILE ?= docker/Dockerfile" in read(os.path.join(d, "Makefile")),
    "init --dockerfile reaches the seeded Makefile",
)

d = fresh()
run("init", d, "--kind", "python", "--dual", "")
check(
    "SPDX-License-Identifier: MIT OR GPL-2.0-only" in read(os.path.join(d, "Makefile")),
    "a fully dual repo's Makefile is dual",
)

# a python repo's make lint/format run ruff as reusable-python-ci.yml does (#997):
# the org ruff.toml unless the repo has its own config, and a warning off RUFF_VERSION
if shutil.which("make"):
    org_dir, bin_dir = tempfile.mkdtemp(), tempfile.mkdtemp()
    # an ORG_DIR whose fetch fails offline: make uses it as it is, no network
    subprocess.run(["git", "-C", org_dir, "init", "-q"], check=True)
    subprocess.run(
        ["git", "-C", org_dir, "remote", "add", "origin", os.path.join(org_dir, "none")],
        check=True,
    )
    os.makedirs(os.path.join(org_dir, "tools"))
    write(os.path.join(org_dir, "ruff.toml"), "")
    write(os.path.join(org_dir, "tools", "versions.env"), "RUFF_VERSION=9.9.9\n")
    ruff_log = os.path.join(bin_dir, "log")
    write(
        os.path.join(bin_dir, "ruff"),
        f'#!/bin/sh\n[ "$1" = --version ] && {{ echo "ruff $FAKE_RUFF"; exit 0; }}\n'
        f'echo "$*" >> "{ruff_log}"\n',
    )
    os.chmod(os.path.join(bin_dir, "ruff"), 0o755)

    def make(target, version):
        if os.path.exists(ruff_log):
            os.remove(ruff_log)
        env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", FAKE_RUFF=version)
        p = subprocess.run(
            ["make", "-s", target, f"ORG_DIR={org_dir}"],
            cwd=d,
            env=env,
            capture_output=True,
            text=True,
        )
        return p.returncode, p.stderr, read(ruff_log) if os.path.exists(ruff_log) else ""

    org_cfg = f"--config {os.path.join(org_dir, 'ruff.toml')}"
    rc, err, calls = make("lint", "9.9.9")
    check(
        rc == 0 and calls.splitlines() == [f"check {org_cfg} .", f"format --check {org_cfg} ."],
        "make lint passes the org ruff.toml in a repo without its own ruff config",
    )
    check("CI runs" not in err, "make lint says nothing at the org's RUFF_VERSION")
    rc, err, calls = make("format", "0.1.0")
    check(
        rc == 0 and calls.splitlines() == [f"format {org_cfg} ."],
        "make format passes the org ruff.toml too",
    )
    check(
        "ruff 0.1.0, CI runs 9.9.9: pip install ruff==9.9.9" in err,
        "a local ruff off RUFF_VERSION is named with the install command",
    )
    for own, text in (("ruff.toml", ""), ("pyproject.toml", "[tool.ruff]\n")):
        write(os.path.join(d, own), text)
        rc, _, calls = make("lint", "9.9.9")
        check(
            rc == 0 and calls.splitlines() == ["check .", "format --check ."],
            f"make lint keeps the repo's own ruff config ({own})",
        )
        os.remove(os.path.join(d, own))
    shutil.rmtree(org_dir)
    shutil.rmtree(bin_dir)

# the site badge names the project's page; the image badge only where it builds
da = fresh()
run("init", da, "--kind", "protocol", "--title", "ARA", "--dual", "core/", "--arena-id", "ARA")
rd = read(os.path.join(da, "README.md"))
check(
    "https://swarm-routing.github.io/projects/ARA/" in rd,
    "a protocol repo's badge row links its page on the site",
)
dn = fresh()
run("init", dn, "--kind", "protocol", "--title", "demo", "--dual", "core/")
check(
    "arena/" not in read(os.path.join(dn, "README.md"))
    and 'arena_id = ""' in read(os.path.join(dn, ".github/org-sync.toml")),
    "a new repo without --arena-id gets no arena badge until the site lists it",
)
cfg = {"kind": "protocol", "title": "ARA"}
check(org_sync.arena_id(cfg) == "ARA", "an adopted repo without [docs] uses its title")
check(
    "packages/container/package/ns3-dev" in rd,
    "a protocol repo's badge row links the ns3-dev image",
)
# quality badges (SonarQube Cloud, Codecov, CodeRabbit) and their seeds
check(
    "project_badges/measure?project=swarm-routing_demo&metric=alert_status" in rd
    and "metric=sqale_rating" in rd
    and "coderabbit/prs/github/swarm-routing/demo" in rd
    and "utm_campaign=swarm-routing%2Fdemo" in rd,
    "a protocol repo gets the four SonarQube Cloud badges and CodeRabbit's",
)
check("codecov.io" not in rd, "no Codecov badge until a workflow uploads coverage")
check(
    "sonar.projectKey=swarm-routing_demo" in read(os.path.join(da, "sonar-project.properties"))
    and "target: 80%" in read(os.path.join(da, ".codecov.yml")),
    "a protocol repo is seeded with sonar-project.properties and .codecov.yml",
)
# the class documentation (#883): the Doxyfile seed and the org's api-docs workflow
da_api = read(os.path.join(da, ".github/workflows/api-docs.yml"))
check(
    'PROJECT_NAME           = "ARA"' in read(os.path.join(da, "docs/api/Doxyfile"))
    and "reusable-doxygen.yml@" in da_api
    and 'doxyfile: "docs/api/Doxyfile"' in da_api
    and "@DOXYFILE@" not in da_api,
    "a protocol repo is seeded with docs/api/Doxyfile and gets api-docs.yml building it",
)
dx = fresh()
run("init", dx, "--kind", "protocol", "--dual", "core/")
# a top-level key: before the file's first table
write(
    os.path.join(dx, ".github/org-sync.toml"),
    '\ndoxyfile = "api/Doxyfile"\n' + read(os.path.join(dx, ".github/org-sync.toml")),
)
os.makedirs(os.path.join(dx, "api"), exist_ok=True)
write(os.path.join(dx, "api/Doxyfile"), 'PROJECT_NAME = "own"\n')
run("apply", dx)
check(
    read(os.path.join(dx, "api/Doxyfile")) == 'PROJECT_NAME = "own"\n'
    and 'doxyfile: "api/Doxyfile"' in read(os.path.join(dx, ".github/workflows/api-docs.yml")),
    "doxyfile names an own Doxyfile (AntHocNet's api/Doxyfile): kept, and the workflow builds it",
)
for bad in ('"../Doxyfile"', '"/etc/Doxyfile"', '"a b"', "3"):
    edit(dx, ".github/org-sync.toml", "\ndoxyfile = ", f"\ndoxyfile = {bad}\n# was ")
    try:
        refused = "doxyfile must be" in str(run("check", dx))
    except SystemExit as e:
        refused = "doxyfile must be" in str(e.code)
    check(refused, f"doxyfile = {bad} is refused")
    edit(dx, ".github/org-sync.toml", f"\ndoxyfile = {bad}\n# was ", "\ndoxyfile = ")
# the documentation standard (#1043, ADR-0007): the docs map and the profile's
# pages seeded, the README seed with the profile's skeleton, own pages kept
da_readme = read(os.path.join(da, "README.md"))
check(
    read(os.path.join(da, "docs/README.md")).startswith("<!-- docs/README.md stub")
    and read(os.path.join(da, "docs/architecture.md")).startswith("<!-- docs/architecture.md stub")
    and "Every parameter of ARA:" in read(os.path.join(da, "docs/configuration.md")),
    "a protocol repo is seeded with docs/README.md, docs/architecture.md, docs/configuration.md",
)
heads = [x for x in da_readme.splitlines() if x.startswith("## ")]
check(
    heads[:5]
    == ["## Status", "## Quick start", "## How it works", "## Configuration", "## Documentation"]
    and "<!-- README skeleton, `protocol` profile" in da_readme
    and "<!-- Below:" not in da_readme
    and "<!-- org-sync:begin develop -->" in da_readme,
    "a protocol repo's README seed carries the protocol skeleton before the managed sections",
)
dp = fresh()
run("init", dp, "--kind", "python")
check(
    os.path.isfile(os.path.join(dp, "docs/README.md"))
    and not os.path.exists(os.path.join(dp, "docs/architecture.md"))
    and not os.path.exists(os.path.join(dp, "docs/configuration.md"))
    and "## Configuration" not in read(os.path.join(dp, "README.md"))
    and "`tooling` profile" in read(os.path.join(dp, "README.md")),
    "a python repo (tooling profile) gets the docs map and the tooling skeleton only",
)
edit(dp, ".github/org-sync.toml", "[docs]\n", '[docs]\nprofile = "adapter"\n')
write(os.path.join(dp, "docs/README.md"), "# Own map\n")
run("apply", dp)
check(
    os.path.isfile(os.path.join(dp, "docs/architecture.md"))
    and os.path.isfile(os.path.join(dp, "docs/configuration.md"))
    and read(os.path.join(dp, "docs/README.md")) == "# Own map\n",
    "[docs] profile = adapter seeds the adapter's pages; an own docs/README.md is kept",
)
edit(dp, ".github/org-sync.toml", 'profile = "adapter"', 'profile = "daemon"')
try:
    refused = "[docs] profile must be one of" in str(run("check", dp))
except SystemExit as e:
    refused = "[docs] profile must be one of" in str(e.code)
check(refused, "an unknown [docs] profile is refused")
# the install guide (#884): a seed with the generated known-bugs table in its section
ia = read(os.path.join(da, "docs/install.md"))
kb = read(os.path.join(org_sync.TEMPLATES, "install/known-bugs.md"))
check(
    ia.startswith("# Install ")
    and "github.com/swarm-routing/demo.git" in ia
    and '"dependencies": ["<port>"]' in ia
    and "<!-- org-sync:begin known-bugs -->\n" + kb + "<!-- org-sync:end known-bugs -->" in ia,
    "a protocol repo is seeded with docs/install.md, the known-bugs table filled",
)
edit(da, "docs/install.md", "Each ID links its RCAPA", "Each ID links nothing")
check(
    run("check", da)[0] != 0,
    "a hand edit of the generated known-bugs table is drift",
)
run("apply", da)
check(
    "links nothing" not in read(os.path.join(da, "docs/install.md")),
    "apply restores the generated table",
)
# only a repository that builds on ns-3 carries the ns-3 register (#961)
kn = read(os.path.join(org_sync.TEMPLATES, "install/known-bugs-none.md"))
dc = fresh()
run("init", dc, "--kind", "c-cpp", "--dual", "")
ic = read(os.path.join(dc, "docs/install.md"))
check(
    "<!-- org-sync:begin known-bugs -->\n" + kn + "<!-- org-sync:end known-bugs -->" in ic
    and "NS3-001" not in ic
    and run("check", dc)[0] == 0,
    "a C++ repository not on ns-3 (the OMNeT++ adapter, the daemon) gets no ns-3 register",
)
# the ns3-dev badge says what the workflows do (#902): the daemon has none
check("ns3-dev" not in read(os.path.join(dc, "README.md")), "no ns3-dev image, no badge (#902)")
for line, what in (
    ("    uses: swarm-routing/.github/.github/workflows/reusable-ns3-ci.yml@main\n", "ns-3 CI"),
    ("    container: ghcr.io/swarm-routing/ns3-dev:latest-debug\n", "the image"),
):
    write(os.path.join(dc, ".github/workflows/x.yml"), "jobs:\n  a:\n" + line)
    run("apply", dc)
    check("[![Built on: ns3-dev]" in read(os.path.join(dc, "README.md")), f"badge: {what} (#902)")
write(os.path.join(dc, ".github/workflows/x.yml"), "# not reusable-ns3-ci.yml\njobs: {}\n")
run("apply", dc)
check("ns3-dev" not in read(os.path.join(dc, "README.md")), "a comment earns no badge (#902)")
os.remove(os.path.join(dc, ".github/workflows/x.yml"))
edit(dc, ".github/org-sync.toml", 'kind = "c-cpp"\n', 'kind = "c-cpp"\nns3 = true\n')
check(run("check", dc)[0] != 0, "ns3 = true on a C++ repository: the register is drift until apply")
run("apply", dc)
check(
    kb in read(os.path.join(dc, "docs/install.md")) and run("check", dc)[0] == 0,
    "ns3 = true: apply fills the ns-3 register",
)
edit(dc, ".github/org-sync.toml", "ns3 = true", 'ns3 = "yes"')
try:
    refused = "ns3 must be true or false" in str(run("check", dc))
except SystemExit as e:
    refused = "ns3 must be true or false" in str(e.code)
check(refused, 'ns3 = "yes" is refused')
edit(dc, ".github/org-sync.toml", 'ns3 = "yes"', "ns3 = false")
run("apply", dc)
check(
    kn in read(os.path.join(dc, "docs/install.md"))
    and kb not in read(os.path.join(dc, "docs/install.md")),
    "ns3 = false: apply replaces the register by the line that it does not apply",
)
# a block the seed gained after the repository was seeded is inserted, not a
# conflict (#961): under its heading when the repository has it, keeping the
# repository's own text there; else with its heading, before the seed's next one
ia = read(os.path.join(da, "docs/install.md"))
block = ia[ia.index("<!-- org-sync:begin known-bugs") : ia.index("<!-- org-sync:end known-bugs")]
block += "<!-- org-sync:end known-bugs -->\n"
own = "An OMNeT++ bug gets an RCAPA ticket first.\n"
write(os.path.join(da, "docs/install.md"), ia.replace(block, own))
run("apply", da)
check(
    read(os.path.join(da, "docs/install.md")) == ia.replace(block, block + "\n" + own)
    and run("check", da)[0] == 0,
    "a missing block under an existing heading is inserted there, the repository's text after it",
)
write(
    os.path.join(da, "docs/install.md"),
    ia.replace("## Known simulator bugs\n\n" + block + "\n", ""),
)
run("apply", da)
check(
    read(os.path.join(da, "docs/install.md")) == ia and run("check", da)[0] == 0,
    "a missing block and its heading are inserted before the seed's next heading",
)
write(
    os.path.join(da, "docs/install.md"),
    ia.replace("## Known simulator bugs\n\n" + block + "\n", "").replace(
        "## Troubleshooting", "## Help"
    ),
)
run("apply", da)
check(
    read(os.path.join(da, "docs/install.md")).endswith("## Known simulator bugs\n\n" + block),
    "with neither heading, the block and its heading go at the end",
)
write(os.path.join(da, "docs/install.md"), ia)
os.makedirs(os.path.join(da, ".github/workflows"), exist_ok=True)
with open(os.path.join(da, ".github/workflows/ci.yml"), "w") as f:
    f.write("    uses: swarm-routing/.github/.github/workflows/reusable-codecov.yml@main\n")
run("apply", da)
check(
    "codecov.io/gh/swarm-routing/demo/branch/main/graph/badge.svg"
    in read(os.path.join(da, "README.md")),
    "the Codecov badge appears once a workflow uploads coverage",
)
# the badges are a table, one row per group, a fixed order within a group (#415)
grouped = {k for _, kinds in org_sync.BADGE_GROUPS.values() for k in kinds}
every = set(org_sync.BASE_BADGES) | {k for ks in org_sync.KIND_BADGES.values() for k in ks}
check(
    every - {"sonar"} <= grouped and set(org_sync.SONAR_METRICS) <= grouped,
    "every badge kind belongs to a group",
)
block = re.search(r"<!-- org-sync:begin badges -->\n(.*?)<!-- org-sync:end badges -->", rd, re.S)
rows = block.group(1).splitlines()
check(
    rows[:2] == ["| Group | Badges |", "| --- | --- |"]
    and [r.split(" | ")[0] for r in rows[2:]]
    == ["| Build", "| Quality", "| Release", "| Trust", "| Stack", "| Community & docs"]
    and all(r.endswith(" |") and r.count(" | ") == 1 for r in rows[2:]),
    "a protocol repo's badges render as a two-column table, one row per group",
)
quality = next(r for r in rows if r.startswith("| Quality |"))
check(
    quality.index("alert_status") < quality.index("coderabbit")
    and "Build | [![Built on: ns3-dev]" in block.group(1)
    and "[![C++23]" in next(r for r in rows if r.startswith("| Stack |")),
    "each badge sits in its group: SonarQube before CodeRabbit in Quality, ns3-dev in Build, C++ in Stack",
)
db2 = fresh()
run("init", db2, "--kind", "protocol", "--dual", "core/")
edit(
    db2,
    ".github/org-sync.toml",
    'kind = "protocol"\n',
    'kind = "protocol"\nbadges = ["conventional", "licence", "codespaces"]\n',
)
os.makedirs(os.path.join(db2, ".devcontainer"))
with open(os.path.join(db2, ".github/org-sync.toml"), "a") as f:
    f.write(
        '\n[[extra_badges]]\ngroup = "quality"\nalt = "Core coverage"\n'
        'image = "https://img.shields.io/endpoint?url=x"\nlink = "https://example.org/ci"\n'
    )
run("apply", db2)
rows2 = read(os.path.join(db2, "README.md")).split("<!-- org-sync:begin badges -->\n")[1]
rows2 = rows2.split("<!-- org-sync:end badges -->")[0].splitlines()
check(
    rows2[2].startswith("| Quality | [![Core coverage](https://img.shields.io/endpoint?url=x)]")
    and rows2[3].startswith("| Release | [![Licence")
    and rows2[4].startswith("| Community & docs | [![Conventional Commits]")
    and "codespaces" not in "".join(rows2).lower()
    and len(rows2) == 5
    and run("check", db2)[0] == 0,
    "a repo's own badges list picks the badges, the groups order them; extra_badges join their"
    " group; no Codespaces badge even when listed and a .devcontainer exists; empty groups are left out",
)
edit(db2, ".github/org-sync.toml", 'group = "quality"', 'group = "misc"')
try:
    with contextlib.redirect_stderr(io.StringIO()):
        org_sync.load_config(db2)
    bad_extra = False
except SystemExit as e:
    bad_extra = "extra_badges" in str(e)
check(bad_extra, "an extra badge in an unknown group is a config error")
edit(db2, ".github/org-sync.toml", 'group = "misc"', 'group = "quality"')
edit(db2, ".github/org-sync.toml", "endpoint?url=x", "core coverage.svg")
try:
    with contextlib.redirect_stderr(io.StringIO()):
        org_sync.load_config(db2)
    bad_extra = False
except SystemExit as e:
    bad_extra = "extra_badges" in str(e)
check(bad_extra, "whitespace in an extra badge's image is a config error")
with open(os.path.join(da, ".github/workflows/ci.yml"), "w") as f:
    f.write(
        "      - uses: codecov/codecov-action@303a32d7a59b442fa8d48b6a1cc6825c09c847a5 # v7.1.1\n"
    )
run("apply", da)
check(
    "codecov.io/gh/swarm-routing/demo/branch/main/graph/badge.svg"
    in read(os.path.join(da, "README.md")),
    "codecov-action called directly (AntHocNet's quality.yml) also turns on the Codecov badge",
)
dz = fresh()
run("init", dz, "--kind", "protocol", "--dual", "core/")
with open(os.path.join(dz, ".github/org-sync.toml"), "a") as f:
    f.write("\n[quality]\nsonar = false\n")
os.remove(os.path.join(dz, "sonar-project.properties"))
run("apply", dz)
rz = read(os.path.join(dz, "README.md"))
check(
    "sonarcloud.io" not in rz
    and not os.path.exists(os.path.join(dz, "sonar-project.properties"))
    and os.path.exists(os.path.join(dz, ".codecov.yml")),
    "[quality] sonar = false: no SonarQube Cloud badges or properties seed, Codecov kept",
)
dq = fresh()
run("init", dq, "--kind", "container", "--dual", "")
rq = read(os.path.join(dq, "README.md"))
check(
    "hadolint" not in rq.lower() and not os.path.exists(os.path.join(dq, ".codecov.yml")),
    "a container repo gets no scanner badges before container-security.yml, and no C++ seeds",
)
os.makedirs(os.path.join(dq, ".github/workflows"), exist_ok=True)
with open(os.path.join(dq, ".github/workflows/container-security.yml"), "w") as f:
    f.write("name: Container Security\n")
run("apply", dq)
rq = read(os.path.join(dq, "README.md"))
check(
    "actions/workflows/container-security.yml/badge.svg" in rq
    and "check-runs/swarm-routing/demo/main?nameFilter=hadolint" in rq
    and "nameFilter=trivy-config" in rq
    and "metric=security_rating" in rq
    and "metric=bugs" not in rq,
    "a container repo's scanner badges are live: workflow, Hadolint and Trivy jobs, Sonar gate + security",
)
# OpenSSF Scorecard (#23): the caller workflow on every repo, its badge only with it
sc = os.path.join(dq, ".github/workflows/scorecard.yml")
check(
    "uses: swarm-routing/.github/.github/workflows/reusable-scorecard.yml@main" in read(sc)
    and "id-token: write" in read(sc)
    and "security-events: write" in read(sc),
    "init writes the Scorecard caller, granting what publish_results and SARIF need",
)
check(
    "api.securityscorecards.dev/projects/github.com/swarm-routing/demo/badge" in rq
    and "scorecard.dev/viewer/?uri=github.com/swarm-routing/demo" in rq,
    "the Scorecard badge links the repo's report on scorecard.dev",
)
dp = fresh()
run("init", dp, "--kind", "data", "--dual", "")
edit(
    dp, ".github/org-sync.toml", "\n[docs]", 'skip = [".github/workflows/scorecard.yml"]\n\n[docs]'
)
os.remove(os.path.join(dp, ".github/workflows/scorecard.yml"))
run("apply", dp)
check(
    not os.path.exists(os.path.join(dp, ".github/workflows/scorecard.yml"))
    and "securityscorecards" not in read(os.path.join(dp, "README.md"))
    and run("check", dp)[0] == 0,
    "a repo that skips the Scorecard workflow (a private one) gets no badge and stays clean",
)
# RCAPA (ADR-0003): the flow and template seeded, the open-RCAPA badge, ns-3 bugs only with the register
dr2 = fresh()
run("init", dr2, "--kind", "protocol", "--dual", "core/")
rr = read(os.path.join(dr2, "README.md"))
idx = read(os.path.join(dr2, "docs/rcapa/README.md"))
check(
    idx.startswith("# RCAPA: regressions in a release of swarm-routing/demo\n")
    and "## Index" in idx
    and "```mermaid" in idx
    and os.path.exists(os.path.join(dr2, "docs/rcapa/_template.md"))
    and "[docs/rcapa/README.md](docs/rcapa/README.md)" in rr,
    "init seeds docs/rcapa/ (the flow with the repo's name, the template) and the Develop section links it",
)
check(
    "[![Open RCAPA](https://img.shields.io/github/issues/swarm-routing/demo/rcapa"
    "?label=open%20RCAPA&color=blue)](https://github.com/swarm-routing/demo/blob/main/docs/rcapa/README.md)"
    in rr
    and "ns-3 bugs" not in rr,
    "the open-RCAPA badge counts the repo's rcapa issues; no ns-3 bugs badge without docs/ns3-bugs.md",
)
write(os.path.join(dr2, "docs/rcapa/README.md"), "# RCAPA: our own flow\n")
write(os.path.join(dr2, "docs/ns3-bugs.md"), "# ns-3 bugs\n")
run("apply", dr2)
rr = read(os.path.join(dr2, "README.md"))
check(
    read(os.path.join(dr2, "docs/rcapa/README.md")) == "# RCAPA: our own flow\n"
    and "/ns3-upstream?label=ns-3%20bugs&color=blue)](docs/ns3-bugs.md)" in rr
    and rr.index("open%20RCAPA") < rr.index("ns-3%20bugs")
    and run("check", dr2)[0] == 0,
    "the rcapa seed stays the repo's own; docs/ns3-bugs.md adds the ns-3 bugs badge after it",
)
# OpenSSF Best Practices (#23): the badge only with a bestpractices.dev project id
check(
    "bestpractices.dev" not in rq,
    "no Best Practices badge without bestpractices_project",
)
db = fresh()
run("init", db, "--kind", "protocol", "--dual", "core/")
edit(
    db,
    ".github/org-sync.toml",
    'kind = "protocol"\n',
    'kind = "protocol"\nbestpractices_project = "not-an-id"\n',
)
run("apply", db)
check(
    "bestpractices.dev" not in read(os.path.join(db, "README.md")),
    "a bestpractices_project that is not a project id renders no badge",
)
edit(db, ".github/org-sync.toml", '"not-an-id"', '"16656"')
run("apply", db)
rb = read(os.path.join(db, "README.md"))
check(
    "[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/16656/badge)]"
    "(https://www.bestpractices.dev/projects/16656)"
    in rb
    and rb.index("securityscorecards") < rb.index("bestpractices.dev")
    and run("check", db)[0] == 0,
    "bestpractices_project renders the Best Practices badge after Scorecard, and check is clean",
)

# vcpkg and pypi (#436): only when the config names the ports / the project
check(
    "vcpkg-registry" not in rq and "pypi" not in rq.lower(),
    "no vcpkg or PyPI badge without vcpkg_ports / pypi_project",
)
dv = fresh()
run("init", dv, "--kind", "protocol", "--dual", "core/")
edit(
    dv,
    ".github/org-sync.toml",
    'kind = "protocol"\n',
    'kind = "protocol"\nvcpkg_ports = ["swarm-core", "Not A Port", "trailing\\n"]\npypi_project = "ns3-tools"\n',
)
run("apply", dv)
rv = read(os.path.join(dv, "README.md"))
release_row = next(ln for ln in rv.splitlines() if ln.startswith("| Release |"))
check(
    "https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com"
    "%2Fswarm-routing%2Fvcpkg-registry%2Fmain%2Fports%2Fswarm-core%2Fvcpkg.json"
    "&query=%24%5B%22version-semver%22%5D&label=vcpkg%20swarm-core"
    in release_row
    and "(https://github.com/swarm-routing/vcpkg-registry/tree/main/ports/swarm-core)"
    in release_row
    and "Not A Port" not in rv
    and "trailing" not in rv
    and "[![PyPI](https://img.shields.io/pypi/v/ns3-tools?label=PyPI)](https://pypi.org/project/ns3-tools/)"
    in release_row
    and release_row.index("vcpkg") < release_row.index("PyPI") < release_row.index("Licence")
    and run("check", dv)[0] == 0,
    "vcpkg_ports and pypi_project render their badges in the Release row, before the licence; check is clean",
)

# badge-links: each badge's image and link, from a fake network (#8)
SVG, PAGE = "image/svg+xml", "text/html"
OK_SVG = (200, SVG, "<svg><title>release: v1.0.0</title></svg>")
asked = []


def badge_net(answers):
    def get(url):
        asked.append(url)
        base = url.split("?again=")[0].split("&again=")[0]
        got = answers.get(base, OK_SVG)
        return got.pop(0) if isinstance(got, list) else got

    return lambda url, image: org_sync.badge_fault_real(url, image, get, 0)


org_sync.badge_fault_real = org_sync.badge_fault
B = "https://b.example/"
db = fresh()
write(os.path.join(db, "LICENSING.md"), "x")
write(
    os.path.join(db, "README.md"),
    "[![outside](https://b.example/outside)](https://b.example/outside)\n"
    "<!-- org-sync:begin badges -->\n"
    f"| Release | [![ok]({B}ok?a=1)](LICENSING.md#x) [![none]({B}none?a=1)]({B}rel) "
    f"[![stale]({B}stale)]({B}gone) [![file]({B}ok?a=1)](nofile.md) [![shy]({B}ok?a=1)]({B}shy) |\n"
    "<!-- org-sync:end badges -->\n",
)
none = (200, SVG, "<title>release: no releases found</title>")
org_sync.badge_fault = badge_net(
    {
        B + "none?a=1": none,
        B + "stale": [(200, SVG, "<title>release: invalid</title>"), OK_SVG],
        B + "gone": (404, "", ""),
        B + "shy": (403, "", ""),
        # a page's own title is not a badge's
        B + "rel": (200, PAGE, "<title>Page not found, the band</title>"),
    }
)
rc, out = run("badge-links", db)
check(
    rc == 1
    and out.splitlines()
    == [
        f"dead    README.md: none: image {B}none?a=1: it reads 'release: no releases found'",
        f"dead    README.md: stale: link {B}gone: HTTP 404",
        "dead    README.md: file: link nofile.md: no such file",
        f"unread  README.md: shy: link {B}shy: HTTP 403",
        "org-sync badge-links: 8 targets, 3 dead, 1 unread",
    ]
    and not any("outside" in u for u in asked)
    and any(u.startswith(B + "none?a=1&again=") for u in asked)
    and any(u.startswith(B + "stale?again=") for u in asked),
    "badge-links names a dead image, link and file, asks twice, and only reports a refusal",
)
edit(db, "README.md", f" [![none]({B}none?a=1)]({B}rel)", "")
edit(db, "README.md", f"({B}gone)", f"({B}rel)")
edit(db, "README.md", "nofile.md", "a%20file.md?plain=1#x")
write(os.path.join(db, "a file.md"), "x")
org_sync.badge_fault = badge_net({B + "shy": (0, "", "")})
rc, out = run("badge-links", db)
check(
    rc == 0 and "shy: no answer" in out,
    "badge-links: a host that does not answer is not a dead badge",
)
edit(
    db,
    "README.md",
    f" [![shy]({B}ok?a=1)]({B}shy)",
    f" [![label]({B}label)]({B}both) [![login]({B}login)]({B}rel) [![both]({B}both)]({B}rel)",
)
org_sync.badge_fault = badge_net(
    {
        B + "label": (200, SVG, "<title>invalid-input tests: passing</title>"),
        B + "login": (200, PAGE, "<title>Sign in</title>"),
        B + "both": none,
    }
)
rc, out = run("badge-links", db)
check(
    rc == 1
    and out.splitlines()[:-1]
    == [
        f"dead    README.md: login: image {B}login: not an image but text/html",
        f"dead    README.md: both: image {B}both: it reads 'release: no releases found'",
    ],
    "badge-links: a badge's label is not its status, a page is no image, one URL is judged per use",
)
both_tables = (
    "<!-- org-sync:begin badges -->\n"
    f"[![file]({B}ok?a=1)](a%20file.md)\n"
    "<!-- org-sync:end badges -->\n"
)
write(os.path.join(db, "README.md"), both_tables)
os.makedirs(os.path.join(db, os.path.dirname(org_sync.PROFILE)), exist_ok=True)
write(os.path.join(db, org_sync.PROFILE), both_tables)
rc, out = run("badge-links", db)
check(
    rc == 1
    and out.splitlines()[:-1]
    == [f"dead    {org_sync.PROFILE}: file: link a%20file.md: no such file"],
    "badge-links: one relative link is looked up beside each file that has it",
)
org_sync.badge_fault = org_sync.badge_fault_real


class CutShort:  # a host that closes the connection inside the body
    status, headers = 200, email.message.Message()
    __enter__ = lambda self: self  # noqa: E731
    __exit__ = lambda self, *a: None  # noqa: E731

    def read(self, n):
        raise http.client.IncompleteRead(b"")


urlopen, org_sync.urllib.request.urlopen = (
    org_sync.urllib.request.urlopen,
    lambda *a, **k: CutShort(),
)
check(org_sync.fetch(B)[0] == 0, "badge-links: an answer cut short is no answer")
org_sync.urllib.request.urlopen = urlopen

# release, doi and cite: each only when its target exists
GH_DESC = (
    "The GitHub description: ant-colony routing over routing zones, a simulator-agnostic"
    " C++ core, little-endian wire helpers and an ns-3 contrib module on swarm-core."
)
dr = fresh()
run("init", dr, "--kind", "protocol", "--dual", "core/")
rr = read(os.path.join(dr, "README.md"))
check(
    "github/v/release" not in rr
    and "zenodo.org" not in rr
    and "CITATION.cff" not in rr
    and not os.path.exists(os.path.join(dr, "CITATION.cff")),
    "no release, DOI or cite badge and no CITATION.cff by default",
)
os.makedirs(os.path.join(dr, ".github/workflows"), exist_ok=True)
write(
    os.path.join(dr, ".github/workflows/release.yml"),
    "    uses: swarm-routing/.github/.github/workflows/reusable-release.yml@main\n",
)
write(
    os.path.join(dr, ".cz.toml"),
    '[tool.commitizen]\nversion = "0.1.0"\nversion_files = ["CITATION.cff:^version:"]\n',
)
run("apply", dr)
check(
    "github/v/release" not in read(os.path.join(dr, "README.md")),
    "no release badge before the first release: a release workflow, but no CHANGELOG.md (#8)",
)
write(os.path.join(dr, "CHANGELOG.md"), "## v0.1.0 (2026-01-01)\n")
# top-level keys, so before the [docs] table init wrote
edit(
    dr,
    ".github/org-sync.toml",
    'kind = "protocol"\n',
    'kind = "protocol"\ncitation = true\nzenodo_concept = "not-read-from-zenodo"\n',
)
write(
    os.path.join(dr, ".github/workflows/release-sync.yml"),
    "# every release, sent by swarm-routing/.github's reusable-release.yml, reaches the site\n",
)
os.remove(os.path.join(dr, ".github/workflows/release.yml"))
run("apply", dr)
check(
    "github/v/release" not in read(os.path.join(dr, "README.md")),
    "a workflow that only names reusable-release.yml in a comment gives no release badge (the site's)",
)
write(os.path.join(dr, ".github/workflows/release.yml"), "on: workflow_dispatch\n")
run("apply", dr)
check(
    "github/v/release" in read(os.path.join(dr, "README.md")),
    "a release.yml of the repository's own gives the release badge (AntHocNet's)",
)
write(
    os.path.join(dr, ".github/workflows/release.yml"),
    # the caller's push gate is the org's (#1012): apply adopts it
    "jobs:\n  release:\n"
    "    # Saves a runner on ordinary pushes; the workflow itself checks the PR.\n"
    "    if: ${{ github.event_name != 'push' }}\n"
    "    uses: swarm-routing/.github/.github/workflows/reusable-release.yml@main # the org's\n",
)
run("apply", dr)
rr = read(os.path.join(dr, "README.md"))
cff = read(os.path.join(dr, "CITATION.cff"))
check(
    "[![Release](https://img.shields.io/github/v/release/swarm-routing/demo?sort=semver&cacheSeconds=1800)]"
    "(https://github.com/swarm-routing/demo/releases)" in rr,
    "the release badge appears once a workflow calls reusable-release.yml (AntHocNet's form)",
)
check(
    "[![Cite](https://img.shields.io/badge/cite-CITATION.cff-blue)](CITATION.cff)" in rr,
    "citation = true seeds CITATION.cff, and the cite badge follows it",
)
check(
    "zenodo.org/badge" not in rr and "\ndoi:" not in cff,
    "a zenodo_concept that is not a record id renders no DOI",
)
check(
    'version: "0.1.0"\n' in cff
    and 'repository-code: "https://github.com/swarm-routing/demo"' in cff
    and 'orcid: "https://orcid.org/0009-0009-6436-8174"' in cff
    and "\nlicense: GPL-2.0-only\n" in cff
    and "  - MIT" not in cff
    and "abstract: >-\n  **Status: empty.**" in cff,
    "CITATION.cff: Commitizen's version, the repo URL, AntHocNet's author entry, GPL-2.0-only for a partly dual work",
)
try:
    import yaml  # optional: the CFF parses as YAML when PyYAML is there
except ImportError:
    yaml = None
if yaml:
    doc = yaml.safe_load(cff)
    check(doc["cff-version"] == "1.2.0" and doc["title"] == "demo", "CITATION.cff is valid YAML")
edit(dr, ".github/org-sync.toml", '"not-read-from-zenodo"', '"1234567"')
run("apply", dr)
rr = read(os.path.join(dr, "README.md"))
check(
    "[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.1234567.svg)]"
    "(https://doi.org/10.5281/zenodo.1234567)" in rr,
    "zenodo_concept renders the DOI badge",
)
check(
    "\ndoi:" not in read(os.path.join(dr, "CITATION.cff")),
    "a written CITATION.cff is the repo's own",
)
rc, out = run("reseed", "CITATION.cff", dr)
cff = read(os.path.join(dr, "CITATION.cff"))
check(
    rc == 0 and 'doi: "10.5281/zenodo.1234567"' in cff and zenodo.concept_from(cff) == "1234567",
    "reseed CITATION.cff writes the concept DOI once zenodo_concept is set, as zenodo.py reads it",
)
check(run("check", dr)[0] == 0, "check is clean with release, doi and cite")
# `zenodo = false` (#811): releases, but no Zenodo archive, so no DOI anywhere
edit(dr, ".github/org-sync.toml", 'kind = "protocol"\n', 'kind = "protocol"\nzenodo = false\n')
run("apply", dr)
rc, out = run("reseed", "CITATION.cff", dr)
rr, cff = read(os.path.join(dr, "README.md")), read(os.path.join(dr, "CITATION.cff"))
check(
    rc == 0
    and "zenodo.org/badge" not in rr
    and "10.5281/zenodo" not in rr
    and "\ndoi:" not in cff
    and "identifiers:" not in cff
    and "It has no DOI yet" not in rr
    and "archived on [Zenodo]" not in rr
    and "Its releases are not archived on Zenodo, so it has no DOI" in rr
    and "built by the org's release workflow." in rr,
    "zenodo = false: no DOI badge, no doi line, no pending DOI, even with a zenodo_concept",
)
check(run("check", dr)[0] == 0, "check is clean with zenodo = false")
edit(dr, ".github/org-sync.toml", "zenodo = false\n", 'zenodo = "no"\n')
try:
    rc = run("plan", dr)[0]
except SystemExit as e:
    rc = e.code
check("zenodo must be true or false" in str(rc), "zenodo must be a bool")
edit(dr, ".github/org-sync.toml", 'zenodo = "no"\n', "")
run("apply", dr)
run("reseed", "CITATION.cff", dr)
check(
    'doi: "10.5281/zenodo.1234567"' in read(os.path.join(dr, "CITATION.cff")),
    "without the opt-out the concept DOI is back",
)
with open(os.path.join(dr, ".github/org-sync.toml"), "a") as f:
    f.write(f'\n[settings]\ndescription = "{GH_DESC}"\n')
run("reseed", "CITATION.cff", dr)
cff = read(os.path.join(dr, "CITATION.cff"))
check(
    "abstract: >-\n  The GitHub description:" in cff
    and (not yaml or yaml.safe_load(cff)["abstract"] == GH_DESC),
    "the abstract is [settings] description, every hyphenated word whole",
)
write(os.path.join(dr, ".cz.toml"), '[tool.commitizen]\nversion = "1.20"\n')
edit(
    dr, ".github/org-sync.toml", 'kind = "protocol"\n', 'kind = "protocol"\ntitle = "Test @REPO@"\n'
)
run("reseed", "CITATION.cff", dr)
cff = read(os.path.join(dr, "CITATION.cff"))
check(
    'title: "Test @REPO@"\n' in cff
    and 'version: "1.20"\n' in cff
    and (not yaml or yaml.safe_load(cff)["version"] == "1.20"),
    "CITATION.cff: placeholders filled in one pass, the version quoted (1.20 stays a string)",
)
# Releases & citing (README section) and CITATION.cff references, from [[references]]
rr = read(os.path.join(dr, "README.md"))
check(
    "<!-- org-sync:begin citing -->\n## Releases & citing\n" in rr
    and rr.index("org-sync:end citing") < rr.index("## Contributing")
    and "| [`10.5281/zenodo.1234567`](https://doi.org/10.5281/zenodo.1234567) | **concept DOI**"
    in rr
    and "own **version DOI**" in rr
    and "citing the DOI helps just as much" in rr
    and "Please also cite" not in rr,
    "citation = true renders Releases & citing before Contributing: the concept DOI, no version rows",
)
REFS = """
[[references]]
type = "conference-paper"
title = "ARA-the ant-colony based routing algorithm for MANETs"
authors = ["G\u00fcne\u015f, Mesut", "Sorges, Udo", "Bouazizi, Imed"]
year = 2002
venue = "Proceedings. International Conference on Parallel Processing Workshop"
pages = "79-85"
publisher = "IEEE"
doi = "10.1109/ICPPW.2002.1039715"
role = "The algorithm this repository implements."

[[references]]
type = "thesis"
title = "A \\"quoted\\" thesis"
authors = ["Wang, Jianping"]
year = 2007
venue = "University of Manitoba"
thesis_type = "MSc thesis"
url = "https://hdl.handle.net/1993/20935"
no_doi = "a thesis in the university's repository."
role = "The primary source."
"""
with open(os.path.join(dr, ".github/org-sync.toml"), "a") as f:
    f.write(REFS)
write(os.path.join(dr, "docs/fidelity.md"), "# Fidelity\n")
rc, out = run("check", dr)
check(rc == 1 and "README.md#citing" in out, "a new reference is drift in the managed section")
run("apply", dr)
run("reseed", "CITATION.cff", dr)
rr = read(os.path.join(dr, "README.md"))
cff = read(os.path.join(dr, "CITATION.cff"))
check(
    "- M. G\u00fcne\u015f, U. Sorges, I. Bouazizi, *ARA-the ant-colony based routing algorithm for MANETs*, "
    "Proceedings. International Conference on Parallel Processing Workshop, pp. 79\u201385, 2002, "
    "[doi:10.1109/ICPPW.2002.1039715](https://doi.org/10.1109/ICPPW.2002.1039715). "
    "The algorithm this repository implements.\n"
    in rr
    and "<https://hdl.handle.net/1993/20935> (no DOI: a thesis in the university's repository). The primary source."
    in rr
    and "[docs/fidelity.md](docs/fidelity.md)" in rr,
    "README cites each reference with its doi.org link, or its page and why it has no DOI",
)
check(
    cff.rstrip().endswith(
        'notes: "The primary source. No DOI: a thesis in the university\'s repository."'
    )
    and '    doi: "10.1109/ICPPW.2002.1039715"\n' in cff
    and '    collection-title: "Proceedings. International Conference on Parallel Processing Workshop"\n'
    "    collection-type: proceedings\n"
    in cff
    and '    start: "79"\n    end: "85"\n    year: 2002\n' in cff
    and '    institution:\n      name: "University of Manitoba"\n' in cff
    and '      - family-names: "G\u00fcne\u015f"\n        given-names: "Mesut"\n' in cff
    and 'title: "A \\"quoted\\" thesis"' in cff,
    "CITATION.cff references: CFF keys per type, a DOI or a URL with the reason",
)
if yaml:
    refs = yaml.safe_load(cff)["references"]
    check(
        len(refs) == 2 and refs[1]["title"] == 'A "quoted" thesis' and refs[0]["year"] == 2002,
        "CITATION.cff references parse as YAML",
    )
check(run("check", dr)[0] == 0, "check is clean with references")

# docs/references.bib (#308): the seed, the bib's references, the bib over [[references]]
sys.path.insert(0, os.path.join(HERE, "..", "fidelity"))
import fidelity  # noqa: E402


def run_err(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = org_sync.main(list(argv))
        except SystemExit as e:
            rc = e.code
    return rc, out.getvalue(), err.getvalue()


# indexes (#963, #966): an Indexes row only for the indexes a repository opts into,
# each by the listing id the index issued, never owner/name
check(
    "| Indexes |" not in rq and "m8ven" not in rq and "| Indexes |" not in rb,
    "no indexes key: no Indexes row, nothing rendered",
)
di = fresh()
run("init", di, "--kind", "protocol", "--dual", "core/")
edit(
    di,
    ".github/org-sync.toml",
    'kind = "protocol"\n',
    'kind = "protocol"\nbestpractices_project = "16656"\n'
    'indexes = { m8ven-mcp = "swarm-routing-demo-abc123" }\n',
)
run("apply", di)
ri = read(os.path.join(di, "README.md")).splitlines()
groups = [ln.split(" | ")[0] for ln in ri if ln.startswith("| ") and " | " in ln]
check(
    "| Indexes | [![M8ven Score](https://m8ven.ai/badge/mcp/swarm-routing-demo-abc123)]"
    "(https://m8ven.ai/mcp/swarm-routing-demo-abc123?s=readme) |"
    in ri
    and "m8ven.ai/badge/mcp/swarm-routing/demo" not in "".join(ri)
    and groups.index("| Trust") + 1 == groups.index("| Indexes")
    and "bestpractices.dev" in next(ln for ln in ri if ln.startswith("| Trust |"))
    and run("check", di)[0] == 0,
    "indexes = { m8ven-mcp = <id> } renders the M8ven badge for that listing id in an Indexes"
    " row after Trust (Best Practices stays in Trust); check is clean",
)
edit(
    di,
    ".github/org-sync.toml",
    '{ m8ven-mcp = "swarm-routing-demo-abc123" }',
    '{ m8ven-mcp = { id = "swarm-routing-demo-abc123", variant = "verified" } }',
)
run("apply", di)
check(
    "| Indexes | [![M8ven Score](https://m8ven.ai/badge/mcp/swarm-routing-demo-abc123"
    "?variant=verified)](https://m8ven.ai/mcp/swarm-routing-demo-abc123?s=readme) |"
    in read(os.path.join(di, "README.md")).splitlines()
    and run("check", di)[0] == 0,
    'variant = "verified" adds ?variant=verified to the badge, the link unchanged; check is clean',
)
# verify_id (#968): the "M8ven Verified" badge M8ven issues a verified publisher,
# exactly its URLs, in place of the score badge
edit(
    di,
    ".github/org-sync.toml",
    'variant = "verified" }',
    'verify_id = "a770df99a2438405" }',
)
run("apply", di)
ri = read(os.path.join(di, "README.md")).splitlines()
check(
    "| Indexes | [![M8ven Verified](https://m8ven.ai/api/agent-verify/badge?id=a770df99a2438405)]"
    "(https://m8ven.ai/verified/verify?id=a770df99a2438405) |"
    in ri
    and "m8ven.ai/badge/mcp/" not in "".join(ri)
    and run("check", di)[0] == 0,
    "verify_id renders the M8ven Verified badge and link as M8ven issued them, no score"
    " badge; check is clean",
)
# glama (#990): Glama's score badge, link and alt text for the listing id, exactly
# as Glama's "GitHub badge" page gives them; with m8ven-mcp, one row in INDEXES
# order whatever the config's order
GLAMA = (
    "[![demo MCP server – quality and maintenance score on Glama]"
    "(https://glama.ai/mcp/servers/swarm-routing/demo/badges/score.svg)]"
    "(https://glama.ai/mcp/servers/swarm-routing/demo)"
)
edit(
    di,
    ".github/org-sync.toml",
    '{ m8ven-mcp = { id = "swarm-routing-demo-abc123", verify_id = "a770df99a2438405" } }',
    '{ glama = { id = "swarm-routing/demo" } }',
)
run("apply", di)
check(
    f"| Indexes | {GLAMA} |" in read(os.path.join(di, "README.md")).splitlines()
    and run("check", di)[0] == 0,
    "indexes = { glama = { id = <owner/name> } } renders Glama's score badge and listing link;"
    " check is clean",
)
edit(
    di,
    ".github/org-sync.toml",
    '{ glama = { id = "swarm-routing/demo" } }',
    '{ glama = "swarm-routing/demo", m8ven-mcp = { id = "swarm-routing-demo-abc123",'
    ' verify_id = "a770df99a2438405" } }',
)
run("apply", di)
check(
    "| Indexes | [![M8ven Verified](https://m8ven.ai/api/agent-verify/badge?id=a770df99a2438405)]"
    f"(https://m8ven.ai/verified/verify?id=a770df99a2438405) {GLAMA} |"
    in read(os.path.join(di, "README.md")).splitlines()
    and run("check", di)[0] == 0,
    "glama + m8ven-mcp render in one Indexes row in INDEXES order (m8ven-mcp first though the"
    " config names glama first); check is clean",
)
edit(
    di,
    ".github/org-sync.toml",
    '{ glama = "swarm-routing/demo", m8ven-mcp = { id = "swarm-routing-demo-abc123",'
    ' verify_id = "a770df99a2438405" } }',
    '{ m8ven-mcp = { id = "swarm-routing-demo-abc123", variant = "verified" } }',
)
good = 'indexes = { m8ven-mcp = { id = "swarm-routing-demo-abc123", variant = "verified" } }'
for bad, why, msg in (
    ('indexes = { no-such-index = "x" }', "an unknown index", "unknown index 'no-such-index'"),
    ('indexes = { m8ven-mcp = "Bad_ID" }', "an id outside [a-z0-9-]", "got m8ven-mcp = "),
    ('indexes = { m8ven-mcp = "-lead" }', "an id with a leading hyphen", "got m8ven-mcp = "),
    ('indexes = { m8ven-mcp = { variant = "verified" } }', "an entry with no id", "got m8ven-mcp"),
    (
        'indexes = { m8ven-mcp = { id = "a", variant = "gold" } }',
        "an unknown variant",
        "variant must be one of verified; got 'gold'",
    ),
    ('indexes = { m8ven-mcp = { id = "a", extra = 1 } }', "an unknown entry key", "got m8ven-mcp"),
    ('indexes = ["m8ven-mcp"]', "the old list form", "indexes must be a table"),
    ("indexes = { m8ven-mcp = 7 }", "a non-string id", "got m8ven-mcp = 7"),
    ('indexes = { glama = "swarm-mcp" }', "a Glama id without its namespace", "got glama = "),
    ('indexes = { glama = "a/b/c" }', "a Glama id with an extra segment", "got glama = "),
    (
        'indexes = { glama = { id = "a/b", variant = "verified" } }',
        "a variant Glama does not offer",
        "variant must be one of (none)",
    ),
    (
        'indexes = { glama = { id = "a/b", verify_id = "a770df99a2438405" } }',
        "a verify id Glama does not issue",
        "the index issues no verify badge",
    ),
    (
        'indexes = { m8ven-mcp = { id = "a", verify_id = "A770DF99A243840" } }',
        "a verify id outside [0-9a-f]{16}",
        "verify_id must match [0-9a-f]{16}",
    ),
    (
        'indexes = { m8ven-mcp = { id = "a", verify_id = 7 } }',
        "a non-string verify id",
        "verify_id must match",
    ),
    (
        'indexes = { m8ven-mcp = { id = "a", variant = "verified", verify_id = "a770df99a2438405" } }',
        "a variant with a verify id",
        "replaces variant",
    ),
):
    edit(di, ".github/org-sync.toml", good, bad)
    rc, _, _ = run_err("plan", di)
    check(rc not in (0, None) and msg in str(rc), f"{why} fails plan with the config message")
    edit(di, ".github/org-sync.toml", bad, good)

head = read(os.path.join(ORG, "templates", "references-header.bib"))
seed = "% org-sync:begin bib-header\n" + head + "% org-sync:end bib-header\n"
check(
    read(os.path.join(dr, "docs/references.bib")) == seed
    and fidelity.bib.parse(seed) == []
    and not fidelity.PRIVATE.search(seed),
    "the references.bib seed: a header alone, no entries, no private-library phrase",
)
db = tempfile.mkdtemp()
os.makedirs(os.path.join(db, "docs"))
write(os.path.join(db, "docs/references.bib"), seed)
check(fidelity.bib_check(db) == ([], []), "fidelity.py bib check passes on the seed alone")
for kind in org_sync.KINDS:
    dk = fresh()
    run("init", dk, "--kind", kind)
    check(
        read(os.path.join(dk, "docs/references.bib")) == seed
        and fidelity.bib_check(dk) == ([], []),
        f"init --kind {kind} seeds docs/references.bib, and bib check passes on the fresh repo",
    )

# the bib header is a managed section (#343): a changed template is drift, the
# entries and the repository's own comment lines survive apply, and an old
# unmarked header (the seed before #343) is adopted and replaced
db = fresh()
run("init", db, "--kind", "protocol")
entry = "@misc{X1,\n  title    = {T},\n  url      = {https://example.org/x},\n  keywords = {background}\n}\n"
own = "%\n% This repository's own note, below the org header.\n"
write(os.path.join(db, "docs/references.bib"), seed + own + entry)
check(run("check", db)[0] == 0, "bib-header: a bib with entries and its own lines is clean")
edit(db, "docs/references.bib", "% Roles, in `keywords`", "% Roles (edited), in `keywords`")
rc, out = run("check", db)
check(rc == 1 and "bib-header" in out, "bib-header: a hand edit of the header is drift")
real = org_sync.template


def changed_template(name):
    t = real(name)
    return t + "% a new org line\n" if name == "references-header.bib" else t


org_sync.template = changed_template
try:
    write(os.path.join(db, "docs/references.bib"), seed + own + entry)
    rc, out = run("check", db)
    check(rc == 1 and "bib-header" in out, "bib-header: a changed header template is drift")
    run("apply", db)
    got = read(os.path.join(db, "docs/references.bib"))
    check(
        got == seed.replace("% org-sync:end", "% a new org line\n% org-sync:end") + own + entry,
        "bib-header: apply takes the new header; the entries and own lines are unchanged",
    )
finally:
    org_sync.template = real
for text, what in (
    ("% Repository-specific citation instructions\n" + entry, "a comment of the repository's own"),
    (head.replace("% this header alone.\n", "") + entry, "a header without the seed's last line"),
    (entry, "no header at all"),
):
    write(os.path.join(db, "docs/references.bib"), text)
    rc, out = run("check", db)
    run("apply", db)
    check(
        rc == 1 and "bib-header" in out and read(os.path.join(db, "docs/references.bib")) == text,
        f"bib-header: {what} is not an old org header: a conflict, the file left as it is",
    )
old_head = head.replace("Roles, in", "Roles (an older wording), in")
for tail, what in ((entry, "entries"), (own + entry, "own lines and entries"), ("", "empty rest")):
    write(os.path.join(db, "docs/references.bib"), old_head + tail)
    rc, out = run("check", db)
    check(rc == 1 and "bib-header" in out, f"bib-header: an unmarked old header is drift ({what})")
    run("apply", db)
    check(
        read(os.path.join(db, "docs/references.bib")) == seed + tail and run("check", db)[0] == 0,
        f"bib-header: apply adopts an old header and replaces it, keeping the {what}",
    )

BIB = r"""% the header
@inproceedings{G02,
  author    = {Güneş, Mesut and Sorges, Udo and Bouazizi, Imed},
  title     = {{ARA} -- The Ant-Colony Based Routing Algorithm for {MANETs}},
  booktitle = {Proceedings. International Conference on Parallel Processing Workshop},
  pages     = {79--85},
  publisher = {IEEE},
  year      = {2002},
  doi       = {10.1109/ICPPW.2002.1039715},
  keywords  = {implemented},
}
@mastersthesis{W07,
  author   = {Jianping Wang},
  title    = {A thesis},
  school   = {University of Manitoba},
  year     = {2007},
  url      = {https://hdl.handle.net/1993/20935},
  note     = {The primary source.},
  keywords = {implemented, compared},
}
@software{ns3tools,
  author    = {Joppi, Daniel},
  title     = {ns3-tools},
  publisher = {Zenodo},
  year      = {2026},
  version   = {v0.1.0},
  doi       = {10.5281/zenodo.24136068},
  url       = {https://doi.org/10.5281/zenodo.24136068},
  keywords  = {tool},
}
@misc{runs,
  author   = {{swarm-routing}},
  title    = {Benchmark runs},
  year     = {2026},
  doi      = {10.5281/zenodo.1},
  keywords = {dataset},
}
@article{D05,
  author   = {Di Caro, Gianni},
  title    = {Background only},
  journal  = {J},
  year     = {2005},
  doi      = {10.1000/bg},
  keywords = {background},
}
"""
BIB = seed + BIB.removeprefix("% the header\n")  # a bib as org-sync seeds it (#343)
# toml-only: the render above is today's; the bib-only repo below gets the same shape
bo = fresh()
run("init", bo, "--kind", "protocol")
edit(bo, ".github/org-sync.toml", 'kind = "protocol"\n', 'kind = "protocol"\ncitation = true\n')
write(os.path.join(bo, "docs/references.bib"), BIB)
rc, out, err = run_err("apply", bo)
run("reseed", "CITATION.cff", bo)
rr = read(os.path.join(bo, "README.md"))
cff = read(os.path.join(bo, "CITATION.cff"))
check(rc == 0 and "redundant" not in err, "bib only: apply succeeds, no warning")
check(
    "- M. Güneş, U. Sorges, I. Bouazizi, *ARA -- The Ant-Colony Based Routing Algorithm "
    "for MANETs*, Proceedings. International Conference on Parallel Processing Workshop, "
    "pp. 79–85, 2002, [doi:10.1109/ICPPW.2002.1039715](https://doi.org/10.1109/ICPPW.2002.1039715). "
    "The work this repository implements.\n"
    in rr
    and "- J. Wang, *A thesis*, University of Manitoba, 2007, <https://hdl.handle.net/1993/20935> "
    "(no DOI: none registered). The primary source.\n"
    in rr
    and "- D. Joppi, *ns3-tools*, 2026, [doi:10.5281/zenodo.24136068]"
    "(https://doi.org/10.5281/zenodo.24136068). A tool this repository uses.\n"
    in rr
    and "- swarm-routing, *Benchmark runs*, 2026, [doi:10.5281/zenodo.1]" in rr
    and "Background only" not in rr
    and rr.index("*ARA") < rr.index("*A thesis*") < rr.index("*ns3-tools*"),
    "bib only: README cites the implemented, tool and dataset entries in file order, doi.org links",
)
check(
    '  - type: conference-paper\n    title: "ARA -- The Ant-Colony Based Routing Algorithm for MANETs"\n'
    in cff
    and '      - family-names: "Güneş"\n        given-names: "Mesut"\n' in cff
    and '    start: "79"\n    end: "85"\n    year: 2002\n    publisher:\n      name: "IEEE"\n'
    '    doi: "10.1109/ICPPW.2002.1039715"\n'
    in cff
    and "  - type: thesis\n" in cff
    and '    thesis-type: "Master\'s thesis"\n' in cff
    and '    url: "https://hdl.handle.net/1993/20935"\n    notes: "The primary source. No DOI: none registered."\n'
    in cff
    and "  - type: software\n" in cff
    and 'zenodo.24136068"\n    notes' in cff
    and "  - type: data\n" in cff
    and '  - type: data\n    title: "Benchmark runs"\n    authors:\n      - name: "swarm-routing"\n'
    in cff
    and "10.1000/bg" not in cff,
    "bib only: CITATION.cff references: CFF types, authors, DOI (url only without one), role as notes",
)
if yaml:
    check(len(yaml.safe_load(cff)["references"]) == 4, "bib only: CITATION.cff parses as YAML")
check(run("check", bo)[0] == 0, "bib only: check is clean")
check(fidelity.bib_check(bo)[0] == [], "bib only: fidelity.py bib check agrees with the render")

# the `adapter` role: a work built on this repository (swarm-core's ns-3 adapter).
# README lists it apart, never as work it builds on; CITATION.cff marks it, and
# its DOI is never taken for the repository's own
ad = fresh()
run("init", ad, "--kind", "protocol")
edit(ad, ".github/org-sync.toml", 'kind = "protocol"\n', 'kind = "protocol"\ncitation = true\n')
ADAPTER = r"""@software{SwarmCore,
  author    = {Joppi, Daniel Henrique},
  title     = {swarm-adapter-ns3},
  publisher = {Zenodo},
  year      = {2026},
  doi       = {10.5281/zenodo.24138628},
  note      = {Its ns-3 adapter.},
  keywords  = {adapter},
}
"""
write(os.path.join(ad, "docs/references.bib"), seed + ADAPTER)
run("apply", ad)
run("reseed", "CITATION.cff", ad)
rr = read(os.path.join(ad, "README.md"))
cff = read(os.path.join(ad, "CITATION.cff"))
check(
    "Please also cite" not in rr
    and "Works that build on it:\n\n- D. H. Joppi, *swarm-adapter-ns3*, 2026, "
    "[doi:10.5281/zenodo.24138628](https://doi.org/10.5281/zenodo.24138628). Its ns-3 adapter.\n"
    in rr,
    "adapter role: README lists it under its own heading, not as work it builds on",
)
check(
    '    notes: "Its ns-3 adapter."\n    keywords:\n      - "adapter"\n' in cff
    and zenodo.concept_from(cff) is None
    and run("check", ad)[0] == 0
    and fidelity.bib_check(ad)[0] == [],
    "adapter role: CITATION.cff marks it, it is not the repository's DOI, checks pass",
)
if yaml:
    check(
        yaml.safe_load(cff)["references"][0]["keywords"] == ["adapter"]
        and zenodo.cff_related(yaml.safe_load(cff))[0]["relation"] == "isRequiredBy",
        "adapter role: Zenodo gets isRequiredBy",
    )
write(
    os.path.join(ad, "docs/references.bib"),
    seed + ADAPTER.replace("keywords  = {adapter}", "keywords  = {tool, adapter}"),
)
run("apply", ad)
check(
    "Please also cite" not in read(os.path.join(ad, "README.md"))
    and "Works that build on it:" in read(os.path.join(ad, "README.md")),
    "adapter role: it wins after another role in keywords",
)

# citation-refs (#307): only CITATION.cff's references: block, from the bib
rc, out = run("citation-refs", bo, "--check")
check(rc == 0 and "up to date" in out, "citation-refs --check: a reseeded CITATION.cff is current")
LNCS = r"""@incollection{DD04,
  author    = {Di Caro, Gianni and Ducatelle, Frederick},
  title     = {AntHocNet},
  booktitle = {Parallel Problem Solving from Nature - PPSN VIII},
  series    = {Lecture Notes in Computer Science},
  pages     = {461--470},
  year      = {2004},
  doi       = {10.1007/978-3-540-30217-9_47},
  keywords  = {implemented},
}
@incollection{RH10,
  author    = {Riley, George F. and Henderson, Thomas R.},
  title     = {The ns-3 Network Simulator},
  booktitle = {Modeling and Tools for Network Simulation},
  year      = {2010},
  doi       = {10.1007/978-3-642-12331-3_2},
  keywords  = {tool},
}
@incollection{W09,
  author    = {Wang, J.},
  title     = {HOPNET},
  booktitle = {Proceedings of the 2009 Workshop on Ants},
  year      = {2009},
  doi       = {10.1000/w09},
  keywords  = {compared, implemented},
}
"""
cr = tempfile.mkdtemp()  # no .github/org-sync.toml: citation-refs reads none
os.makedirs(os.path.join(cr, "docs"))
write(os.path.join(cr, "docs/references.bib"), LNCS)
rc, out = run("citation-refs", cr)
check(rc == 0 and "no CITATION.cff" in out, "citation-refs: without CITATION.cff, nothing to do")
HEAD = '# a hand-written file\ncff-version: 1.2.0\ntitle: "X"\nauthors:\n  - name: "Y"\n'
TAIL = "# a trailing comment\nkeywords:\n  - ants\n"
old_refs = 'references:\n  - type: book\n    title: "stale"\n\n'
write(os.path.join(cr, "CITATION.cff"), HEAD + old_refs + TAIL)
rc, out = run("citation-refs", cr, "--check")
check(
    rc == 1
    and "drifted" in out
    and '-    title: "stale"' in out
    and read(os.path.join(cr, "CITATION.cff")) == HEAD + old_refs + TAIL,
    "citation-refs --check: stale references are drift, exit 1, nothing written",
)
rc, out = run("citation-refs", cr)
cff2 = read(os.path.join(cr, "CITATION.cff"))
block = org_sync.cff_references(org_sync.bib_references(cr))
check(
    rc == 0 and "rewritten" in out and cff2 == HEAD + block + "\n" + TAIL,
    "citation-refs: only the references: block changes, every other byte as it was",
)
check(run("citation-refs", cr, "--check")[0] == 0, "citation-refs: idempotent")
check(
    '  - type: conference-paper\n    title: "AntHocNet"\n' in cff2
    and '    collection-title: "Parallel Problem Solving from Nature - PPSN VIII"\n'
    "    collection-type: proceedings\n"
    in cff2
    and '  - type: book\n    title: "The ns-3 Network Simulator"\n' in cff2
    and '  - type: conference-paper\n    title: "HOPNET"\n' in cff2,
    "#331: an LNCS or proceedings @incollection is a conference-paper; a book chapter stays book",
)
if yaml:
    check(
        [r["type"] for r in yaml.safe_load(cff2)["references"]]
        == ["conference-paper", "book", "conference-paper"]
        and yaml.safe_load(cff2)["keywords"] == ["ants"],
        "citation-refs: the result parses as YAML, the keys after it intact",
    )
inner = 'references:\n  - type: book\n    title: "Old A"\n# between items\n  - type: book\n    title: "Old B"\n\n'
write(os.path.join(cr, "CITATION.cff"), HEAD + inner + TAIL)
run("citation-refs", cr)
check(
    read(os.path.join(cr, "CITATION.cff")) == HEAD + block + "\n" + TAIL,
    "citation-refs: a comment between items is inside the block, the one before a key outside",
)
for flow in ("references: []\n", 'references: [{type: book, title: "x"}]\n'):
    write(os.path.join(cr, "CITATION.cff"), HEAD + flow + TAIL)
    run("citation-refs", cr)
    check(
        read(os.path.join(cr, "CITATION.cff")) == HEAD + block + TAIL,
        f"citation-refs: a one-line flow value is replaced, not duplicated ({flow.strip()})",
    )
write(os.path.join(cr, "CITATION.cff"), HEAD)
run("citation-refs", cr)
check(
    read(os.path.join(cr, "CITATION.cff")) == HEAD + block,
    "citation-refs: a CITATION.cff without references: gets the block at its end",
)
write(
    os.path.join(cr, "docs/references.bib"),
    "@misc{B1, title = {t}, url = {https://e.org}, keywords = {background}}\n",
)
write(os.path.join(cr, "CITATION.cff"), HEAD + old_refs + TAIL)
run("citation-refs", cr)
check(
    read(os.path.join(cr, "CITATION.cff")) == HEAD + "\n" + TAIL,
    "citation-refs: no implemented, tool or dataset entry removes the block",
)
write(os.path.join(cr, "docs/references.bib"), seed)
write(os.path.join(cr, "CITATION.cff"), HEAD + old_refs + TAIL)
rc, out = run("citation-refs", cr, "--check")
check(
    rc == 0
    and "no entry" in out
    and read(os.path.join(cr, "CITATION.cff")) == HEAD + old_refs + TAIL,
    "citation-refs: with the seed bib (no entry) it leaves CITATION.cff alone",
)
# both: the bib wins, [[references]] is reported as redundant (and left in place)
toml_before = read(os.path.join(dr, ".github/org-sync.toml"))
readme_before = read(os.path.join(dr, "README.md"))
write(os.path.join(dr, "docs/references.bib"), BIB)
rc, out, err = run_err("check", dr)
check(
    rc == 1 and "README.md#citing" in out and "[[references]]" in err and "redundant" in err,
    "both: the bib wins (the citing section drifts) and [[references]] is reported redundant",
)
run_err("apply", dr)
rr = read(os.path.join(dr, "README.md"))
check(
    "*ns3-tools*" in rr
    and "a thesis in the university's repository" not in rr
    and read(os.path.join(dr, ".github/org-sync.toml")) == toml_before,
    "both: the README cites the bib's entries; [[references]] is not deleted",
)
write(os.path.join(dr, "docs/references.bib"), seed)
run_err("apply", dr)
check(
    read(os.path.join(dr, "README.md")) == readme_before,
    "toml only: with the seed (no entry), [[references]] renders byte-identically to before",
)
os.remove(os.path.join(dr, "docs/references.bib"))
# a bibliography that resolves outside is not an absent one: the README keeps its
# citations, and the conflict is reported (#102)
cited, far = read(os.path.join(dr, "README.md")), os.path.join(tempfile.mkdtemp(), "r.bib")
write(far, BIB)
os.symlink(far, os.path.join(dr, "docs/references.bib"))
rc, out = run("apply", dr)
check(
    rc == 1
    and "conflict  README.md#citing: cites docs/references.bib, which resolves outside" in out
    and read(os.path.join(dr, "README.md")) == cited,
    "a bibliography outside the repository is a conflict for the README's citations",
)
cff = read(os.path.join(dr, "CITATION.cff"))
write(os.path.join(dr, "CITATION.cff"), cff + "# mine\n")
for argv, code in ((("reseed", "CITATION.cff", dr), 2), (("citation-refs", dr, "--check"), None)):
    try:
        rc, out = run(*argv)
    except SystemExit as e:
        rc, out = None, str(e)
    check(
        rc == code
        and "docs/references.bib resolves outside the repository" in out
        and read(os.path.join(dr, "CITATION.cff")) == cff + "# mine\n",
        f"{argv[0]} leaves CITATION.cff alone when the bibliography is outside the repository",
    )
write(os.path.join(dr, "CITATION.cff"), cff)
os.remove(os.path.join(dr, "docs/references.bib"))
rc, out, err = run_err("plan", dr)
check(
    rc == 0 and "docs/references.bib" in out and "redundant" not in err,
    "toml only: without the bib, plan proposes the seed and gives no warning",
)
write(os.path.join(dr, "docs/references.bib"), seed)
# malformed: a clear error naming the file and the line
for bad, why in (
    ("@article{X,\n  title = {unclosed,\n", "unbalanced braces"),
    ("@article{X,\n  title = bare,\n}\n", "macro"),
    (
        "@article{X,\n  author = {A, B}, title = {T}, year = {2000}, doi = {not-a-doi},\n"
        "  keywords = {implemented},\n}\n",
        "not a DOI",
    ),
    (
        "@article{X,\n  title = {T}, year = {2000}, doi = {10.1/x}, keywords = {implemented},\n}\n",
        "author",
    ),
):
    write(os.path.join(bo, "docs/references.bib"), bad)
    rc, out, err = run_err("plan", bo)
    check(
        rc not in (0, None) and "docs/references.bib" in str(rc) + err and why in str(rc) + err,
        f"malformed bib refused: {why}",
    )
dd = fresh()
run("init", dd, "--kind", "data", "--dual", "tools/")
edit(
    dd,
    ".github/org-sync.toml",
    'kind = "data"\n',
    'kind = "data"\ncitation = true\ncitation_type = "dataset"\n',
)
run("apply", dd)
cff = read(os.path.join(dd, "CITATION.cff"))
rr = read(os.path.join(dd, "README.md"))
check(
    "\ntype: dataset\n" in cff
    and 'message: "If you use these data, please cite them using the metadata below."' in cff
    and "references:" not in cff
    and "To cite these data" in rr
    and "It has no DOI yet" in rr
    and "citing it helps just as much" in rr
    and "Releases](" not in rr,
    "citation_type = dataset: type and message; no concept yet: the citing section says so",
)
check(
    "\ntype: software\n" in read(os.path.join(dr, "CITATION.cff")),
    "the default citation_type is software",
)
for bad in (
    'citation_type = "paper"\n',
    '[[references]]\ntype = "article"\ntitle = "t"\nauthors = ["A, B"]\nyear = 2000\nrole = "r"\n',
    '[[references]]\ntype = "article"\ntitle = "t"\nauthors = ["A, B"]\nyear = 2000\nrole = "r"\n'
    'doi = "https://doi.org/10.1/x"\n',
    '[[references]]\ntype = "article"\ntitle = "t"\nauthors = ["A, B"]\nyear = 2000.5\nrole = "r"\n'
    'doi = "10.1/x"\n',
    '[[references]]\ntype = "article"\ntitle = "t"\nauthors = ["A, B"]\nyear = 2000\nrole = 7\n'
    'doi = "10.1/x"\n',
):
    db = fresh()
    os.makedirs(os.path.join(db, ".github"))
    write(os.path.join(db, ".github/org-sync.toml"), 'kind = "data"\ncitation = true\n' + bad)
    try:
        rc = run("plan", db)[0]
    except SystemExit as e:
        rc = e.code
    check(rc not in (0, None), "refused: " + bad.splitlines()[0])
# an existing README without Contributing: the section goes before Epics
de = fresh()
run("init", de, "--kind", "protocol")
edit(de, "README.md", "## Contributing", "## Epics\n\nx\n\n## Contributing")
edit(de, ".github/org-sync.toml", 'kind = "protocol"\n', 'kind = "protocol"\ncitation = true\n')
run("apply", de)
rr = read(os.path.join(de, "README.md"))
check(
    rr.index("org-sync:end citing -->\n\n## Epics") > 0 and run("check", de)[0] == 0,
    "the citing section is inserted before the first of Contributing, Epics, Licence",
)
# Develop (#490): every README links docs/development.md through a managed section
rr = read(os.path.join(de, "README.md"))
check(
    "<!-- org-sync:begin develop -->\n## Develop\n" in rr
    and "](docs/development.md)" in rr
    and rr.index("org-sync:end develop") < rr.index("org-sync:begin citing") < rr.index("## Epics"),
    "init writes the Develop section; with citing on, Develop comes first, then citing",
)
dd = fresh()
run("init", dd, "--kind", "data")
rd = read(os.path.join(dd, "README.md"))
s0 = rd.index("<!-- org-sync:begin develop -->")
e0 = rd.index("<!-- org-sync:end develop -->\n\n") + len("<!-- org-sync:end develop -->\n\n")
write(os.path.join(dd, "README.md"), rd[:s0] + rd[e0:])
guide = read(os.path.join(dd, "docs/development.md")) or ""
check(
    guide.startswith("# Developer guide\n")
    and "## Troubleshooting\n" in guide
    and "{repo}" not in guide
    and re.search(r'^cd "\$\(basename [^/\s]+/[^/\s)]+\)"$', guide, re.M) is not None
    and "/rules/branches/main" in guide,
    "init seeds docs/development.md, the link's target, its placeholders filled",
)
check(run("check", dd)[0] == 1, "a README without the Develop section drifts")
run("apply", dd)
rd2 = read(os.path.join(dd, "README.md"))
check(
    rd2.index("org-sync:end develop -->\n\n## Contributing") > 0 and run("check", dd)[0] == 0,
    "apply inserts the Develop section into an existing README, before Contributing",
)

dl = fresh()
run("init", dl, "--kind", "python", "--dual", "")
edit(dl, ".github/org-sync.toml", 'kind = "python"\n', 'kind = "python"\ncitation = true\n')
run("apply", dl)
cff = read(os.path.join(dl, "CITATION.cff"))
check(
    "license:\n  - MIT\n  - GPL-2.0-only\n" in cff and 'version: "0.0.0"\n' in cff,
    "a fully dual repo's CITATION.cff lists both licences; no .cz.toml reads 0.0.0",
)
da = fresh()
run("init", da, "--kind", "skills", "--dual", "")
rd = read(os.path.join(da, "README.md"))
check(
    "arena/" not in rd and "ns3-dev" not in rd, "the skills repo gets neither (no page, no image)"
)

# 2. An edit inside a managed section is drift; apply restores it.
edit(d, "AGENTS.md", "9. **Nothing shipped", "9. **Something shipped")
rc, out = run("check", d)
check(
    rc == 1 and "AGENTS.md#org-rules" in out,
    "an edit inside a managed section fails check, naming it",
)
check(
    "\n  -9. **Something shipped" in out and "\n  +9. **Nothing shipped" in out,
    "... and showing the edited line and the template's (#9)",
)
run("apply", d)
check(run("check", d)[0] == 0, "apply restores the managed section")

long = org_sync.drift_diff("a\n" * 50, "b\n" * 50)
check(len(long) == 41 and long[-1] == "... 63 more line(s)", "a long diff is cut, saying how much")
check(org_sync.drift_diff(None, "x") == [], "a missing file prints no diff")

# 3. Repo text outside the markers survives apply.
edit(d, "AGENTS.md", "## What this repo is\n", "## What this repo is\n\nLOCAL NOTE\n")
run("apply", d)
check("LOCAL NOTE" in read(os.path.join(d, "AGENTS.md")), "text outside the markers survives apply")

# 4. The Makefile is the repo's: its recipes may change, its target names may not.
edit(d, "Makefile", "python3 -m pytest -q", "python3 -m unittest")
check(run("check", d)[0] == 0, "changing a Makefile recipe is not drift")
edit(d, "Makefile", "\nshell:", "\nsh:")
rc, out = run("check", d)
check(
    rc == 1 and "missing standard target(s): shell" in out, "a missing standard target fails check"
)
edit(d, "Makefile", "\nsh:", "\nshell:")

# 5. An existing repo without markers: identical sections are adopted, a
#    diverged one is a conflict that apply leaves alone until forced.
d = fresh()
os.makedirs(os.path.join(d, ".github"))
write(os.path.join(d, ".github/org-sync.toml"), 'kind = "data"\n')
for f in ("AGENTS.md", "CLAUDE.md", "README.md"):
    write(os.path.join(d, f), read(os.path.join(ORG, f)))
rc, out = run("plan", d)
check(
    "adopt     AGENTS.md#org-rules" in out and "adopt     AGENTS.md#agent-defaults" in out,
    "unmarked org sections identical to the templates are adopted",
)
check("adopt     README.md#badges" in out, "the badge row is inserted after the title")
edit(d, "AGENTS.md", "7. **Keep bounded structures bounded**", "7. **Keep bounded things bounded**")
rc, out = run("apply", d)
check(
    rc == 1 and "conflict  AGENTS.md#org-rules" in out, "a diverged unmarked section is a conflict"
)
check(
    "Keep bounded things bounded" in read(os.path.join(d, "AGENTS.md")),
    "apply leaves a conflict untouched",
)
rc, out = run("conflicts", d)
check("-7. **Keep bounded things bounded**" in out, "conflicts prints the hunk")
run("apply", d, "--force", "AGENTS.md#org-rules")
check(run("check", d)[0] == 0, "apply --force resolves it")
agents = read(os.path.join(d, "AGENTS.md"))
check(
    "<!-- org-sync:begin skills -->\n## Agent skills" in agents
    and agents.index("## Agent skills") < agents.index("## Where to look"),
    "the skills section is inserted before the repository's own Where-to-look table",
)
gw_end = "<!-- org-sync:end git-workflow -->\n"
edit(
    d,
    "AGENTS.md",
    gw_end + agents[agents.index(gw_end) + len(gw_end) :].split("## Where to look")[0],
    gw_end + "\n",
)
edit(
    d, "AGENTS.md", "<!-- org-sync:end git-workflow -->\n\n", "<!-- org-sync:end git-workflow -->\n"
)
check(
    "<!-- org-sync:end git-workflow -->\n## Where to look" in read(os.path.join(d, "AGENTS.md")),
    "fixture: no blank line",
)
run("apply", d)
check(
    "## Agent skills" in read(os.path.join(d, "AGENTS.md"))
    and "<!-- org-sync:begin agent-defaults -->" in read(os.path.join(d, "AGENTS.md"))
    and run("check", d)[0] == 0,
    "the skills section is inserted when the heading has no blank line before it",
)

# 5b. The swarm-core dependencies section renders only where it is true
#     (swarm-routing/ns3-swarm-core#134): none without a pin, the commit-pin text
#     with SWARM_CORE_REF, the lock text with swarm-core.lock.
d = fresh()
run("init", d, "--kind", "protocol")
check(
    "org-sync:begin dependencies" not in read(os.path.join(d, "AGENTS.md")),
    "no swarm-core pin: no dependencies section",
)
os.makedirs(os.path.join(d, "core"), exist_ok=True)
write(
    os.path.join(d, "core/CMakeLists.txt"),
    'set(SWARM_CORE_REF "' + "a" * 40 + '" CACHE STRING "x")\n',
)
rc, out = run("plan", d)
check("adopt     AGENTS.md#dependencies" in out, "a commit pin: the section is planned")
run("apply", d)
agents = read(os.path.join(d, "AGENTS.md"))
check(
    "<!-- org-sync:begin dependencies -->\n## How this repository gets swarm-core" in agents
    and "fetches it with CMake\n  `FetchContent` at one commit" in agents
    and agents.index("## How this repository gets") < agents.index("## Golden rules")
    and run("check", d)[0] == 0,
    "a commit pin: the pin text, before the golden rules, and check passes",
)
write(os.path.join(d, "swarm-core.lock"), "SWARM_CORE_REPO=swarm-routing/ns3-swarm-core\n")
rc, out = run("check", d)
check(rc == 1 and "AGENTS.md#dependencies" in out, "a lock added: the section drifts")
run("apply", d)
agents = read(os.path.join(d, "AGENTS.md"))
check(
    "`swarm-core.lock` names one swarm-core release" in agents
    and "at one commit" not in agents
    and run("check", d)[0] == 0,
    "a lock: the lock text replaces the pin text",
)
check(
    "own ns-3 CI (it does not call" in agents
    and "canary-dependencies" not in agents
    and "- **Working against an unreleased swarm-core**" in agents,
    "a lock, no reusable-ns3-ci.yml caller (AntHocNet): no canary bullet (#560)",
)
os.makedirs(os.path.join(d, ".github/workflows"), exist_ok=True)
write(
    os.path.join(d, ".github/workflows/ns3.yml"),
    "jobs:\n  ci:\n    uses: swarm-routing/.github/.github/workflows/reusable-ns3-ci.yml@main\n",
)
rc, out = run("check", d)
check(rc == 1 and "AGENTS.md#dependencies" in out, "a reusable-ns3-ci.yml caller added: drifts")
run("apply", d)
agents = read(os.path.join(d, "AGENTS.md"))
check(
    "`canary-dependencies` names `@main`" in agents
    and "own ns-3 CI" not in agents
    and run("check", d)[0] == 0,
    "a lock and a reusable-ns3-ci.yml caller: the canary bullet",
)
write(os.path.join(d, "vcpkg.json"), '{"dependencies": ["swarm-core"]}\n')
rc, out = run("check", d)
check(rc == 1 and "AGENTS.md#dependencies" in out, "vcpkg.json added: the section drifts")
run("apply", d)
agents = read(os.path.join(d, "AGENTS.md"))
check(
    "through vcpkg in manifest mode" in agents
    and "`FetchContent`" not in agents
    and run("check", d)[0] == 0,
    "vcpkg mode (#489): the vcpkg text replaces the lock text",
)
# vcpkg mode with the adapter's own lock beside swarm-core.lock (AntHocNet,
# swarm-routing/AntHocNet#1218): the ns-3 module comes from swarm-adapter-ns3.lock
d = fresh()
run("init", d, "--kind", "protocol")
write(os.path.join(d, "swarm-core.lock"), "SWARM_CORE_REPO=swarm-routing/swarm-core\n")
write(os.path.join(d, "vcpkg.json"), '{"dependencies": ["swarm-core"]}\n')
os.makedirs(os.path.join(d, "core"), exist_ok=True)
write(os.path.join(d, "core/CMakeLists.txt"), "find_package(swarm-core CONFIG REQUIRED)\n")
write(os.path.join(d, "swarm-adapter-ns3.lock"), "ADAPTER_REPO=swarm-routing/swarm-adapter-ns3\n")
run("apply", d)
agents = read(os.path.join(d, "AGENTS.md"))
check(
    "through vcpkg in manifest mode" in agents
    and "`swarm-adapter-ns3.lock` (prefix `ADAPTER_`) names" in agents
    and "vcpkg has no ns-3 port, so the ns-3 build\n  keeps the release tag" not in agents
    and "own ns-3 CI (it does not call" in agents
    and run("check", d)[0] == 0,
    "vcpkg and the adapter's lock: the two-lock text, and check passes",
)
os.remove(os.path.join(d, "swarm-adapter-ns3.lock"))
rc, out = run("check", d)
check(rc == 1 and "AGENTS.md#dependencies" in out, "the adapter's lock removed: the vcpkg text")
# the ns-3 adapter (swarm-routing/swarm-adapter-ns3#258): a lock read by the root
# CMakeLists.txt, no core/: the adapter text, none of a protocol's pin places
d = fresh()
run("init", d, "--kind", "protocol")
write(os.path.join(d, "swarm-core.lock"), "SWARM_CORE_REPO=swarm-routing/swarm-core\n")
write(os.path.join(d, "CMakeLists.txt"), 'file(STRINGS "swarm-core.lock" lock)\n')
rc, out = run("check", d)
check(rc == 1 and "AGENTS.md#dependencies" in out, "an adapter lock: the section is planned")
run("apply", d)
agents = read(os.path.join(d, "AGENTS.md"))
check(
    "this is the ns-3 adapter of swarm-core's ports" in agents
    and "core/CMakeLists.txt" not in agents
    and "core-deps` (the licence" not in agents
    and "canary-dependencies" not in agents
    and run("check", d)[0] == 0,
    "the adapter layout: the adapter text, and check passes",
)
os.makedirs(os.path.join(d, "core"), exist_ok=True)
write(os.path.join(d, "core/CMakeLists.txt"), "file(STRINGS ../swarm-core.lock x)\n")
rc, out = run("check", d)
check(rc == 1 and "AGENTS.md#dependencies" in out, "a core/ added: the protocol's lock text")

# 6. The JSON item merges only the org's keys.
p = os.path.join(d, ".claude/settings.json")
write(p, '{"permissions": {"allow": ["Bash(ls)"]}}\n')
run("apply", d)
text = read(p)
check(
    '"Bash(ls)"' in text and "swarm-routing@swarm-routing" in text,
    "settings.json keeps the repo's keys and gains the org's",
)
write(
    p,
    '{"enabledPlugins": {"org-repo@swarm-routing": true, "tool@elsewhere": true},'
    ' "permissions": {"allow": ["Bash(ls)"]}}\n',
)
run("apply", d)
text = read(p)
check(
    "org-repo@swarm-routing" not in text
    and "swarm-routing@swarm-routing" in text
    and "tool@elsewhere" in text
    and '"Bash(ls)"' in text,
    "a plugin the org marketplace no longer ships is dropped; others are kept",
)
check(run("check", d)[0] == 0, "settings.json in sync after the rename")
write(
    p,
    '{"permissions": {"allow": ["Bash(ls)", "Bash(make check)"], "deny": ["Bash(rm:*)"]}}\n',
)
run("apply", d)
perms = json.loads(read(p))["permissions"]
check(
    perms["allow"][0] == "Bash(make check)"
    and perms["allow"].count("Bash(make check)") == 1
    and "Bash(ls)" in perms["allow"]
    and "Bash(rm:*)" in perms["deny"]
    and "Bash(gh release create:*)" in perms["deny"]
    and "Edit(.claude/settings.json)" in perms["deny"]
    and run("check", d)[0] == 0,
    "permissions.allow/deny are a union: the org's rules first, the repo's kept, no duplicate",
)


# the template's Bash rules, read as Claude Code reads them: a `*` is any text, a
# trailing ` *` or `:*` also matches the bare command
def rule_matches(rule, command):
    pat = rule[len("Bash(") : -1]
    if pat.endswith(":*"):
        pat = pat[:-2] + " *"
    if pat.endswith(" *") and "*" not in pat[:-2]:
        return command == pat[:-2] or command.startswith(pat[:-1])
    return re.fullmatch(".*".join(re.escape(x) for x in pat.split("*")), command) is not None


tmpl_deny = json.loads(read(os.path.join(ORG, "templates", "claude-settings.json")))["permissions"][
    "deny"
]


def denied(command):
    return any(r.startswith("Bash(") and rule_matches(r, command) for r in tmpl_deny)


check(
    all(
        denied(c)
        for c in (
            "git push --force",
            "git push -f origin topic",
            "git push origin --force topic",
            "git push origin -f topic",
            "git push origin --force-with-lease topic",
            "git push upstream --delete topic",
            "git push --delete origin topic",
            "git push origin -d topic",
            "git push origin +topic",
            "gh pr merge",
            "gh pr merge 12 --admin --squash",
            "gh release create v1",
        )
    )
    and not any(
        denied(c)
        for c in (
            "git push origin main",
            "git push -u origin claude/fix-force-push",
            "git push origin HEAD:topic",
            "gh pr merge 12 --auto --squash",
            "gh pr merge --auto --squash",
        )
    ),
    "the deny rules catch force/delete in any argument position, not ordinary pushes or --auto",
)

# a rule the template retires leaves with the refresh; the repository's own stay
pinr = tempfile.mkdtemp()
subprocess.run(["git", "init", "-q", pinr], check=True)
os.makedirs(os.path.join(pinr, "templates"))
oldtmpl = {
    "permissions": {"allow": ["Bash(old org)"], "deny": ["Bash(gh pr merge:*)", "Bash(org gone)"]}
}
write(os.path.join(pinr, "templates", "claude-settings.json"), json.dumps(oldtmpl))
genv = {
    **os.environ,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}
subprocess.run(["git", "-C", pinr, "add", "-A"], check=True)
subprocess.run(["git", "-C", pinr, "commit", "-qm", "old"], check=True, env=genv)
sha1 = subprocess.run(
    ["git", "-C", pinr, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
).stdout.strip()
shutil.copyfile(
    os.path.join(ORG, "templates", "claude-settings.json"),
    os.path.join(pinr, "templates", "claude-settings.json"),
)
subprocess.run(["git", "-C", pinr, "commit", "-qam", "new"], check=True, env=genv)
sha2 = subprocess.run(
    ["git", "-C", pinr, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
).stdout.strip()
saved_pin = org_sync.PIN_ORG
org_sync.PIN_ORG = pinr
try:
    d = fresh()
    run("init", d, "--kind", "data", "--title", "demo")
    p = os.path.join(d, ".claude/settings.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    os.makedirs(os.path.join(d, ".github"), exist_ok=True)
    write(
        p,
        json.dumps(
            {
                "permissions": {
                    "allow": ["Bash(old org)", "Bash(ls)"],
                    "deny": ["Bash(gh pr merge:*)", "Bash(org gone)", "Bash(rm:*)"],
                }
            }
        ),
    )
    write(os.path.join(d, ".github", "org-sync.lock"), f'commit = "{sha1}"\n')
    run("apply", d)  # refresh 1: from the old pin to today's templates
    perms = json.loads(read(p))["permissions"]
    check(
        "Bash(gh pr merge:*)" not in perms["deny"]
        and "Bash(org gone)" not in perms["deny"]
        and "Bash(old org)" not in perms["allow"]
        and "Bash(ls)" in perms["allow"]
        and "Bash(rm:*)" in perms["deny"]
        and "Bash(make check)" in perms["allow"],
        "a refresh drops the rules the previous template carried, keeps the repository's",
    )
    write(os.path.join(d, ".github", "org-sync.lock"), f'commit = "{sha2}"\n')
    before = read(p)
    run("apply", d)  # refresh 2: the pin is today's templates
    check(
        read(p) == before and run("check", d)[0] == 0,
        "a second refresh changes nothing and check accepts it",
    )
finally:
    org_sync.PIN_ORG = saved_pin


# 7. Header-check flags: dual roots normalized, the core include check whenever core/ is dual.
def ha(dual):
    return org_sync.header_args({"dual": dual})


check(
    ha(["./tools", "core"]) == "--dual tools/ --dual core/ --core core/",
    "dual roots are normalized to Git-relative prefixes",
)
check(
    ha([""]) == "--dual '' --core core/",
    "a whole-repo dual licence still gets the core include check",
)
check(ha(["tools/"]) == "--dual tools/", "no core check when core/ is not dual")

# 8. A multi-line recipe renders one tab-indented line per command (no `make -n` side effects).
mk = org_sync.render_makefile(
    {"kind": "container", "dual": ["tools/"], "title": "demo", "repo": "demo"}
)
check(
    "\t$(MAKE) build\n\ttest/run.sh local/" in mk,
    "the container test recipe builds and tests on separate lines",
)

# 9. A no-change update reads well under the 2 KB budget (skills#2).
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    for c in (["plan", "--json", d], ["apply", d], ["conflicts", d], ["check", d]):
        org_sync.main(c)
check(len(buf.getvalue()) < 2048, f"a no-change update prints {len(buf.getvalue())} bytes (< 2048)")

# 10. YAML sections use `#` markers: the org's CodeRabbit settings are managed,
# the repository's own path_instructions between them survive apply.
cr = os.path.join(d, ".coderabbit.yaml")
text = read(cr)
check(
    "# org-sync:begin coderabbit-head\n" in text and "# org-sync:end coderabbit-tail\n" in text,
    "a YAML file gets `#` section markers",
)
check("auto_incremental_review: false" in text, "the org's review budget is in the managed head")
own = '    - path: "src/**"\n      instructions: >-\n        LOCAL RULE\n'
edit(
    d,
    ".coderabbit.yaml",
    "# org-sync:begin coderabbit-tail\n",
    own + "# org-sync:begin coderabbit-tail\n",
)
edit(d, ".coderabbit.yaml", "auto_incremental_review: false", "auto_incremental_review: true")
rc, out = run("check", d)
check(rc == 1 and ".coderabbit.yaml#coderabbit-head" in out, "an edit in the YAML head is drift")
run("apply", d)
text = read(cr)
check(
    run("check", d)[0] == 0 and "LOCAL RULE" in text and "auto_incremental_review: false" in text,
    "apply restores the YAML head and keeps the repository's own instructions",
)

# A repository's own path_filters (swarm-routing/AntHocNet#838: generated data) are rendered
# into the head after the org's, as list entries, not hand edits.
toml = os.path.join(d, ".github/org-sync.toml")
write(toml, 'coderabbit_path_filters = ["!results/**", "!docs/*.png"]\n' + read(toml))
rc, out = run("check", d)
check(rc == 1 and ".coderabbit.yaml#coderabbit-head" in out, "a new path filter is drift")
run("apply", d)
text = read(cr)
check(
    run("check", d)[0] == 0
    and '  path_filters:\n    - "**/*.lock"\n' in text
    and '    - "!**/*.pdf"\n    - "!results/**"\n    - "!docs/*.png"\n  path_instructions:' in text
    and "LOCAL RULE" in text,
    "apply renders the repository's path filters after the org's, in order",
)
for bad in ('coderabbit_path_filters = "!results/**"\n', 'coderabbit_path_filters = ["a\\"b"]\n'):
    db = fresh()
    os.makedirs(os.path.join(db, ".github"))
    write(os.path.join(db, ".github/org-sync.toml"), bad + 'kind = "data"\n')
    try:
        rc = run("plan", db)[0]
    except SystemExit as e:
        rc = e.code
    check(rc not in (0, None), "refused: " + bad.strip())

# 11. Seeds: `seeds` reports each against today's render (information, exit 0);
# `reseed` takes today's render for one seed and refuses anything else (#91).
d = fresh()
run("init", d, "--kind", "protocol", "--title", "demo", "--dual", "core/")
rc, out = run("seeds", d)
check(
    rc == 0 and "same      SECURITY.md" in out and "differs" not in out and "missing" not in out,
    "right after init every seed reads same",
)
edit(
    d,
    ".github/org-sync.toml",
    'kind = "protocol"\n',
    'kind = "protocol"\ntrust_boundary = "The wire decoder is the only parser."\n',
)
rc, out = run("seeds", d)
check(
    rc == 0 and "differs   SECURITY.md (2 lines)" in out and "same      Makefile" in out,
    "a config change shows the seed it reaches as differs, with its line count",
)
check(run("check", d)[0] == 0, "a differing seed is not drift: check stays clean")
edit(
    d,
    "Makefile",
    "SPDX-License-Identifier: GPL-2.0-only",
    "SPDX-License-Identifier: MIT OR GPL-2.0-only",
)
rc, out = run("seeds", d)
check("differs   Makefile (2 lines)" in out, "an old Makefile header (#86) shows as differs")
edit(d, "SECURITY.md", "## Verifying what it ships", "LOCAL NOTE\n\n## Verifying what it ships")
rc, out = run("reseed", "SECURITY.md", d)
sec = read(os.path.join(d, "SECURITY.md"))
check(
    rc == 0
    and "+The wire decoder is the only parser." in out
    and "-LOCAL NOTE" in out
    and "reseeded  SECURITY.md" in out,
    "reseed prints the diff it writes",
)
check(
    "The wire decoder is the only parser." in sec
    and "LOCAL NOTE" not in sec
    and "<!-- org-sync:begin reporting -->\n## Reporting" in sec,
    "reseed writes today's render, its managed section filled in",
)
run("reseed", "Makefile", d)
rc, out = run("seeds", d)
check("differs" not in out and run("check", d)[0] == 0, "after reseed the seeds read same again")
for f in ("LICENSE", ".github/workflows/org-sync.yml", "core/x.h"):
    before = read(os.path.join(d, f)) if os.path.exists(os.path.join(d, f)) else None
    rc, out = run("reseed", f, d)
    after = read(os.path.join(d, f)) if os.path.exists(os.path.join(d, f)) else None
    check(rc == 2 and "is not a seed" in out and before == after, f"reseed refuses {f}")
outside = os.path.join(tempfile.mkdtemp(), "elsewhere.md")
write(outside, "NOT THE REPO'S\n")
os.remove(os.path.join(d, "SECURITY.md"))
os.symlink(outside, os.path.join(d, "SECURITY.md"))
rc, out = run("reseed", "SECURITY.md", d)
check(
    rc == 2 and "resolves outside the repository" in out and read(outside) == "NOT THE REPO'S\n",
    "reseed refuses a seed symlinked outside the repository, leaving the target unchanged",
)
os.remove(os.path.join(d, "SECURITY.md"))
run("reseed", "SECURITY.md", d)

# apply and init never write through a symlink out of the repository either
# (#102): a parent directory, a managed file, a dangling link; a link that
# stays inside is followed as before
away = tempfile.mkdtemp()
write(os.path.join(away, "org-sync.yml"), "NOT THE REPO'S\n")
flows, rabbit = os.path.join(d, ".github", "workflows"), os.path.join(d, ".coderabbit.yaml")
kept_flows, kept_rabbit = os.path.join(d, "kept-flows"), read(rabbit)
os.rename(flows, kept_flows)
os.symlink(away, flows)
os.remove(rabbit)
os.symlink(os.path.join(away, "rabbit.yaml"), rabbit)
for argv in (("apply", d), ("apply", d, "--force", "all")):
    rc, out = run(*argv)
    name = " ".join(argv[:1] + argv[2:])
    check(
        rc == 1
        and "conflict  .github/workflows/org-sync.yml: resolves outside the repository" in out
        and "conflict  .coderabbit.yaml" in out,
        f"{name} reports a path symlinked outside the repository as a conflict",
    )
    check(
        os.listdir(away) == ["org-sync.yml"]
        and read(os.path.join(away, "org-sync.yml")) == "NOT THE REPO'S\n",
        f"{name} writes and creates nothing outside the repository",
    )
check(run("check", d)[0] == 1, "check is red on a path symlinked outside the repository")
# what the config, the badges and the references read first is not read there either
for name in ("release.yml", "bad.yml", "references.bib"):
    with open(os.path.join(away, name), "wb") as f:
        f.write(b"\xff\xfe")
os.makedirs(os.path.join(d, "docs"), exist_ok=True)
refs_bib = os.path.join(d, "docs/references.bib")
if os.path.exists(refs_bib):
    os.remove(refs_bib)
os.symlink(os.path.join(away, "references.bib"), refs_bib)
acts = os.path.join(d, ".github", "actions")
os.makedirs(os.path.join(away, "acts", "x"))
with open(os.path.join(away, "acts", "x", "action.yml"), "wb") as f:
    f.write(b"\xff\xfe")
os.symlink(os.path.join(away, "acts"), acts)
for name, code in (("plan", 0), ("check", 1), ("apply", 1)):
    rc, out = run(name, d)
    lost = [
        p
        for p in (
            "docs/references.bib",
            ".github/workflows/release.yml",
            ".github/workflows/bad.yml",
            ".github/actions/x/action.yml",
        )
        if not re.search(re.escape(p) + r"\S*: .*resolves outside the repository", out)
    ]
    check(
        rc == code and not lost,
        f"{name}: a file outside the repository that is no text is a conflict, never read {lost}",
    )
os.remove(acts)
shutil.rmtree(os.path.join(away, "acts"))
os.remove(refs_bib)
for name in ("release.yml", "bad.yml", "references.bib"):
    os.remove(os.path.join(away, name))
os.remove(rabbit)
write(rabbit, kept_rabbit)
os.remove(flows)
os.symlink("../kept-flows", flows)
rc, out = run("apply", d)
check(rc == 0 and "resolves outside" not in out, "a symlink that stays inside is no conflict")
os.remove(flows)
os.rename(kept_flows, flows)
check(run("check", d)[0] == 0, "the fixture is as it was")
born = tempfile.mkdtemp()
os.symlink(away, os.path.join(born, ".github"))
why = run_err("init", born, "--kind", "python")[0]
check(
    "resolves outside the repository" in str(why) and os.listdir(away) == ["org-sync.yml"],
    "init writes nothing through a symlinked .github",
)
os.remove(os.path.join(d, "CONTEXT.md"))
adr = "docs/adr/0001-record-architecture-decisions.md"
edit(d, adr, "- **Date:** " + org_sync.datetime.date.today().isoformat(), "- **Date:** 2020-01-02")
rc, out = run("seeds", d)
check("missing   CONTEXT.md" in out, "a deleted seed reads missing")
check(f"same      {adr}" in out, "a dated seed keeps its own date: same")
rc, out = run("seeds", "--json", d)
check(
    '{"file":"CONTEXT.md","status":"missing","lines":0}' in out,
    "seeds --json gives file, status and lines",
)
run("reseed", "CONTEXT.md", d)
check(os.path.exists(os.path.join(d, "CONTEXT.md")), "reseed creates a missing seed")


# check --changed-only BASE (#159): on a PR or a merge group, only the drift the
# change brought in is red; drift a newer template left on the base is a warning.
def commit(d, msg):
    git = ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", msg], check=True)
    return subprocess.run(
        ["git", "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()


d = fresh()
run("init", d, "--kind", "python")
commit(d, "init")
# the templates moved on after the PR branched: main's managed text is now stale
edit(d, "AGENTS.md", "1. **Licensing per directory", "1. **Licensing (an older template)")
edit(d, "LICENSE", "GNU GENERAL PUBLIC LICENSE", "GNU GENERAL PUBLIC LICENCE (older)")
base = commit(d, "main before the template change")
check(run("check", d)[0] == 1, "plain check is red on a template change (push to main)")
os.makedirs(os.path.join(d, "src"))
write(os.path.join(d, "src/x.py"), "print(1)\n")
commit(d, "a PR that touches no managed file")
rc, out = run("check", "--changed-only", base, d)
WARN = "::warning title=org-sync::"
check(
    rc == 0
    and f"{WARN}AGENTS.md#org-rules: update" in out
    and f"{WARN}LICENSE: update" in out
    and "drift     " not in out,
    "--changed-only: a PR that touches no managed file passes, the base's drift a warning",
)
edit(d, "AGENTS.md", "## Where to look", "## Where to look (the repo's own heading)")
commit(d, "the PR edits AGENTS.md outside every managed section")
rc, out = run("check", "--changed-only", base, d)
check(rc == 0, "--changed-only: an edit in a managed file but outside its sections passes")
edit(d, "AGENTS.md", "CI hygiene.", "CI hygiene, edited by hand.")
commit(d, "the PR edits a managed section by hand")
rc, out = run("check", "--changed-only", base, d)
check(
    rc == 1 and "drift     AGENTS.md#org-rules" in out and f"{WARN}LICENSE" in out,
    "--changed-only: a PR that edits a managed section by hand is red (that section only)",
)
d2 = fresh()
run("init", d2, "--kind", "python")
base = commit(d2, "init")
text = read(os.path.join(d2, "AGENTS.md"))
write(
    os.path.join(d2, "AGENTS.md"),
    re.sub(r"(<!-- org-sync:begin agent-defaults -->\n)(.*\n)", r"\1", text),
)
commit(d2, "the PR deletes a line inside a managed section")
check(
    run("check", "--changed-only", base, d2)[0] == 1,
    "--changed-only: a deletion inside a section is red",
)
d3 = fresh()
run("init", d3, "--kind", "python")
base = commit(d3, "init")
edit(d3, "LICENSE", "GNU GENERAL PUBLIC LICENSE", "GNU GENERAL PUBLIC LICENCE")
os.remove(os.path.join(d3, "SECURITY.md"))
commit(d3, "the PR edits a managed file and deletes a seed")
rc, out = run("check", "--changed-only", base, d3)
check(
    rc == 1 and "drift     LICENSE" in out and "drift     SECURITY.md" in out,
    "--changed-only: a PR that edits a managed file or deletes a seed is red",
)

# #586: the base is rendered with every file the render reads, not only the
# managed ones: a vcpkg-mode repository (swarm-core.lock + vcpkg.json) whose
# dependencies section a newer template changed, and a PR that touches no
# managed file, passes (the base's tree without vcpkg.json rendered no
# dependencies section, so the drift read as the PR's own)
dv2 = fresh()
write(os.path.join(dv2, "swarm-core.lock"), "SWARM_CORE_TAG=v1.0.0\n")
write(os.path.join(dv2, "vcpkg.json"), '{"dependencies": ["swarm-core"]}\n')
run("init", dv2, "--kind", "protocol")
check(
    "<!-- org-sync:begin dependencies -->" in read(os.path.join(dv2, "AGENTS.md")),
    "vcpkg mode renders the dependencies section",
)
text = read(os.path.join(dv2, "AGENTS.md"))
write(
    os.path.join(dv2, "AGENTS.md"),
    re.sub(r"(<!-- org-sync:begin dependencies -->\n)", r"\1- an older template line\n", text),
)
base = commit(dv2, "main, rendered from an older dependencies template")
os.makedirs(os.path.join(dv2, "src"))
write(os.path.join(dv2, "src/x.cc"), "int x;\n")
commit(dv2, "a PR that touches no managed file")
rc, out = run("check", "--changed-only", base, dv2)
check(
    rc == 0 and f"{WARN}AGENTS.md#dependencies: update" in out,
    "--changed-only: the base is rendered in its own swarm-core mode (vcpkg.json, the lock)",
)

# hunk text that looks like a file header (`-- `/`++ ` lines) is content, not a path
d4 = fresh()
run("init", d4, "--kind", "python")
base = commit(d4, "init")
agents = read(os.path.join(d4, "AGENTS.md"))
head, rest = agents.split("\n", 1)
write(os.path.join(d4, "AGENTS.md"), head + "\n++ b/elsewhere.md\n" + rest)
edit(d4, "AGENTS.md", "CI hygiene.", "CI hygiene, edited by hand.")
commit(d4, "the PR adds a `++ ` line above a managed section and edits the section")
rc, out = run("check", "--changed-only", base, d4)
check(
    rc == 1 and "drift     AGENTS.md#org-rules" in out,
    "--changed-only: a `+++ ` line inside a hunk is not taken for a file header",
)
# HOPNET#32: a PR that only edits .github/org-sync.toml (a [settings] key) on a
# base that already drifts gets warnings, not a red check
d5 = fresh()
run("init", d5, "--kind", "python")
edit(d5, "LICENSE", "GNU GENERAL PUBLIC LICENSE", "GNU GENERAL PUBLIC LICENCE")
edit(d5, "AGENTS.md", "1. **Licensing per directory", "1. **Licensing (an older template)")
os.remove(os.path.join(d5, ".github/CODEOWNERS"))
base = commit(d5, "init, with drift on main")
with open(os.path.join(d5, ".github/org-sync.toml"), "a", encoding="utf-8") as f:
    f.write('\n[settings]\nrequired_checks = ["core-test"]\n')
commit(d5, "the PR edits .github/org-sync.toml only")
rc, out = run("check", "--changed-only", base, d5)
check(
    rc == 0
    and all(
        f"{WARN}{x}" in out
        for x in ("LICENSE: update", "AGENTS.md#org-rules: update", ".github/CODEOWNERS: create")
    )
    and "drift     " not in out,
    "--changed-only: a config-only PR on a drifting base passes with a warning per item",
)
check(run("check", d5)[0] == 1, "plain check on the same tree is still red (push to main)")
# the base's drift is judged on the merge base: a merge group's base_sha is the same call
edit(d5, "README.md", "\n## Licence", "\nA line of the repository's own.\n\n## Licence")
commit(d5, "a second queued PR in the merge group, touching no managed section")
rc, out = run("check", "--changed-only", base, d5)
check(
    rc == 0 and f"{WARN}LICENSE: update" in out and "drift     " not in out,
    "--changed-only on a merge group (several commits past its base) warns the same way",
)
# a config change whose render the PR did not apply is the PR's own drift
d6 = fresh()
run("init", d6, "--kind", "python")
base = commit(d6, "init, in sync")
cfgp = os.path.join(d6, ".github/org-sync.toml")
write(cfgp, 'badges = ["licence"]\n' + read(cfgp))
commit(d6, "the PR changes the badge list without running apply")
rc, out = run("check", "--changed-only", base, d6)
check(
    rc == 1 and "drift     README.md#badges" in out,
    "--changed-only: a config change whose render the PR did not apply is red",
)
# ... and stays red when other items already drift at the base
subprocess.run(["git", "-C", d6, "checkout", "-q", base], check=True)
edit(d6, "LICENSE", "GNU GENERAL PUBLIC LICENSE", "GNU GENERAL PUBLIC LICENCE")
base2 = commit(d6, "main with template drift")
write(cfgp, 'badges = ["licence"]\n' + read(cfgp))
commit(d6, "the PR changes the badge list without running apply")
rc, out = run("check", "--changed-only", base2, d6)
check(
    rc == 1 and "drift     README.md#badges" in out and f"{WARN}LICENSE: update" in out,
    "--changed-only: the PR's own drift is red, the base's beside it a warning",
)
# a PR that adds the config: nothing to compare against, every drift is its own
d7 = fresh()
write(os.path.join(d7, "x.txt"), "x\n")
base = commit(d7, "before org-sync")
run("init", d7, "--kind", "python")
edit(d7, "LICENSE", "GNU GENERAL PUBLIC LICENSE", "GNU GENERAL PUBLIC LICENCE")
commit(d7, "the PR adopts org-sync, with a hand edit")
rc, out = run("check", "--changed-only", base, d7)
check(
    rc == 1 and "drift     LICENSE" in out, "--changed-only: a base without a config warns nothing"
)


# Orphan blocks (#235): a block in a managed file whose section is skipped or not
# enabled (benchmarks#46/#47: a refresh rendered `citing` from a config the skip
# had already replaced) is drift; apply removes it only with --prune-orphans.
d8 = fresh()
run("init", d8, "--kind", "data")
cfgp = os.path.join(d8, ".github/org-sync.toml")
write(cfgp, "citation = true\n" + read(cfgp))
run("apply", d8)
check(
    "<!-- org-sync:begin citing -->" in read(os.path.join(d8, "README.md"))
    and run("check", d8)[0] == 0,
    "citation = true renders the citing section, in sync",
)
base = commit(d8, "main with the citing section")
write(cfgp, 'skip = ["README.md#citing"]\n' + read(cfgp))
commit(d8, "the PR skips the section and leaves its block")
rc, out = run("check", d8)
check(
    rc == 1
    and "drift     README.md#citing: orphan (orphan block citing in README.md" in out
    and "drop the skip" in out,
    "check reports a skipped section's block as an orphan, naming it and its file",
)
rc, out = run("plan", d8)
check("orphan    README.md#citing" in out, "plan lists the orphan")
check(
    '"item":"README.md#citing","status":"orphan","lines":' in run("plan", "--json", d8)[1],
    "plan --json lists the orphan with its line count",
)
rc, out = run("check", "--changed-only", base, d8)
check(
    rc == 1 and "drift     README.md#citing: orphan" in out,
    "--changed-only: an orphan the PR brings in (a new skip) is red, though the block was "
    "managed at the base",
)
orphaned = commit(d8, "main with the orphan (benchmarks after #46 and #47)")
edit(d8, "README.md", "\n## Contributing", "\nA line of the repository's own.\n\n## Contributing")
commit(d8, "a later PR that does not touch the block")
rc, out = run("check", "--changed-only", orphaned, d8)
check(
    rc == 0 and f"{WARN}README.md#citing: orphan" in out,
    "--changed-only: an orphan already at the base is a warning",
)
edit(d8, "README.md", "## Releases & citing", "## Releases and citing")
commit(d8, "a PR that edits the orphan block by hand")
check(
    run("check", "--changed-only", orphaned, d8)[0] == 1,
    "--changed-only: a PR that edits an orphan block is red",
)
before = read(os.path.join(d8, "README.md"))
rc, out = run("apply", d8)
check(
    rc == 1
    and "orphan    README.md#citing:" in out
    and read(os.path.join(d8, "README.md")) == before,
    "apply without --prune-orphans leaves the orphan and reports it (exit 1)",
)
rc, out = run("apply", d8, "--prune-orphans")
rr = read(os.path.join(d8, "README.md"))
check(
    rc == 0
    and "removed   README.md#citing (orphan)" in out
    and "org-sync:begin citing" not in rr
    and "Releases and citing" not in rr
    and "\n\n\n" not in rr
    and "A line of the repository's own." in rr
    and run("check", d8)[0] == 0,
    "apply --prune-orphans removes the block, its markers and one blank line; check is clean",
)
# a block of a section that is not enabled (citation off), in YAML too; the
# repository's own text around it and other files' blocks are left alone
d9 = fresh()
run("init", d9, "--kind", "python")
edit(
    d9,
    "AGENTS.md",
    "## Where to look",
    "<!-- org-sync:begin stale -->\nold\n<!-- org-sync:end stale -->\n\n## Where to look",
)
with open(os.path.join(d9, ".coderabbit.yaml"), "a", encoding="utf-8") as f:
    f.write("# org-sync:begin old\nold: 1\n# org-sync:end old\n")
write(os.path.join(d9, "notes.md"), "<!-- org-sync:begin x -->\nx\n<!-- org-sync:end x -->\n")
rc, out = run("check", d9)
check(
    rc == 1
    and "drift     AGENTS.md#stale: orphan" in out
    and "drift     .coderabbit.yaml#old: orphan" in out
    and "enable its item" in out
    and "notes.md" not in out
    and out.count("drift     ") == 2,
    "a block of a section that is not enabled is an orphan (Markdown and YAML markers); "
    "a file org-sync does not manage is not scanned",
)
run("apply", d9, "--prune-orphans")
check(
    run("check", d9)[0] == 0
    and "## Where to look" in read(os.path.join(d9, "AGENTS.md"))
    and "x\n" in read(os.path.join(d9, "notes.md")),
    "--prune-orphans clears both; the repository's own text stays",
)

# citation_message (#235): the repository's own CITATION.cff message, kept on reseed
dm = fresh()
run("init", dm, "--kind", "data")
msg = (
    "If you use these data, please cite the dataset version (its DOI) and the run directory, "
    "using the metadata below."
)
cfgp = os.path.join(dm, ".github/org-sync.toml")
write(
    cfgp, f'citation = true\ncitation_type = "dataset"\ncitation_message = "{msg}"\n' + read(cfgp)
)
run("apply", dm)
cff = os.path.join(dm, "CITATION.cff")
check(f'message: "{msg}"\n' in read(cff), "citation_message sets CITATION.cff's message")
edit(dm, "CITATION.cff", msg, "something else")
run("reseed", "CITATION.cff", dm)
check(
    f'message: "{msg}"\n' in read(cff) and "\ntype: dataset\n" in read(cff),
    "reseed CITATION.cff keeps citation_message",
)
for bad in (
    'citation_message = "a \\"quoted\\" word"\n',
    'citation_message = ""\n',
    "citation_message = 3\n",
    'citation_message = "a\\nb"\n',
):
    db = fresh()
    os.makedirs(os.path.join(db, ".github"))
    write(os.path.join(db, ".github/org-sync.toml"), 'kind = "data"\ncitation = true\n' + bad)
    try:
        rc = run("plan", db)[0]
    except SystemExit as e:
        rc = e.code
    check(rc not in (0, None), f"an invalid citation_message is refused: {bad.strip()}")

# CODEOWNERS (#31): a per-kind org section with `#` markers, last in the file,
# under the repository's own rules, which survive apply.
for kind, owned, unowned in (
    ("protocol", ("/core/", "*-header.*", "wire-format.md"), ("/runs/", "/skills/")),
    ("data", ("/runs/",), ("/core/", "*-header.*")),
    ("skills", ("/.claude-plugin/", "/skills/"), ("/core/",)),
):
    d = fresh()
    run("init", d, "--kind", kind, "--dual", "tools/")
    co = read(os.path.join(d, ".github/CODEOWNERS"))
    lines = [ln.split()[0] for ln in co.splitlines() if ln and not ln.startswith("#")]
    check(
        all(p in lines for p in owned + ("/LICENSING.md", "/.github/workflows/"))
        and not any(p in lines for p in unowned),
        f"CODEOWNERS covers the {kind} kind's invariant paths, and only its own",
    )
    check(
        co.rstrip("\n").endswith("# org-sync:end codeowners"),
        f"the org section ends the {kind} CODEOWNERS (the last match wins)",
    )
edit(
    d,
    ".github/CODEOWNERS",
    "# org-sync:begin codeowners\n",
    "/docs/ @someone\n# org-sync:begin codeowners\n",
)
edit(d, ".github/CODEOWNERS", "/skills/ ", "/skillz/ ")
rc, out = run("check", d)
check(
    rc == 1 and ".github/CODEOWNERS#codeowners" in out,
    "an edit in the CODEOWNERS org section is drift",
)
run("apply", d)
co = read(os.path.join(d, ".github/CODEOWNERS"))
check(
    run("check", d)[0] == 0 and "/docs/ @someone" in co and "/skills/ " in co,
    "apply restores the CODEOWNERS org section and keeps the repository's own rule",
)

with open(os.path.join(d, ".github/CODEOWNERS"), "a", encoding="utf-8") as f:
    f.write("/LICENSE @someone\n")
rc, out = run("check", d)
check(rc == 1 and "override it" in out, "a rule after the CODEOWNERS org section is drift")
d = fresh()
os.makedirs(os.path.join(d, ".github"))
write(os.path.join(d, ".github/CODEOWNERS"), "* @someone\n")
run("init", d, "--kind", "container")
co = read(os.path.join(d, ".github/CODEOWNERS"))
check(
    co.startswith("* @someone\n")
    and co.rstrip("\n").endswith("# org-sync:end codeowners")
    and run("check", d)[0] == 0,
    "an existing CODEOWNERS keeps its rules and gets the org section appended",
)

# a settings-only org-sync.toml (no kind, tools/repo-settings) manages nothing and is not an error
d = fresh()
os.makedirs(os.path.join(d, ".github"))
write(os.path.join(d, ".github/org-sync.toml"), '[settings]\ndescription = "x"\n')
for cmd in ("plan", "apply", "check", "conflicts", "seeds"):
    rc, out = run(cmd, d)
    check(rc == 0 and "settings only" in out, f"{cmd} on a settings-only config exits 0")
check(sorted(os.listdir(d)) == [".git", ".github"], "a settings-only config writes nothing")
check(
    run("plan", "--json", d)[1].strip() == '{"unchanged":0,"changes":[]}', "plan --json stays JSON"
)
check(run("seeds", "--json", d)[1].strip() == "[]", "seeds --json stays JSON")
# no kind and no [settings] is still an error (a typo must not pass as settings only)
write(os.path.join(d, ".github/org-sync.toml"), 'title = "x"\n')
try:
    rc = run("check", d)[0]
except SystemExit as e:
    rc = e.code
check(rc not in (0, None), "a config with neither kind nor [settings] is an error")

# #277: CLAUDE.md is the org's whole file; an old CLAUDE.md with its own text and
# an `org` block is replaced by `@AGENTS.md`, not reported or pruned as an orphan
d5 = fresh()
run("init", d5, "--kind", "python")
write(
    os.path.join(d5, "CLAUDE.md"),
    "# CLAUDE.md\n\n@AGENTS.md\n\nRepo text.\n\n<!-- org-sync:begin org -->\nold\n"
    "<!-- org-sync:end org -->\n",
)
rc, out = run("plan", d5)
check(
    "update    CLAUDE.md" in out and "orphan" not in out, "an old CLAUDE.md is an update, no orphan"
)
run("apply", d5, "--prune-orphans")
check(
    read(os.path.join(d5, "CLAUDE.md")) == "@AGENTS.md\n" and run("check", d5)[0] == 0,
    "apply leaves CLAUDE.md as the single import line",
)

# #318: `forms = true` manages each org form as a whole file; config.yml and a
# repository-only form stay the repository's
d6 = fresh()
run("init", d6, "--kind", "python")
forms = os.path.join(d6, ".github/ISSUE_TEMPLATE")
check(not os.path.exists(os.path.join(forms, "chore.yml")), "without the opt-in no form is managed")
edit(d6, ".github/org-sync.toml", 'kind = "python"', 'kind = "python"\nforms = true')
os.makedirs(forms, exist_ok=True)
write(os.path.join(forms, "config.yml"), "blank_issues_enabled: true\n")
write(os.path.join(forms, "image-request.yml"), "name: Image request\n")
run("apply", d6)
check(
    read(os.path.join(forms, "chore.yml")) == read(os.path.join(ORG, "ISSUE_TEMPLATE/chore.yml"))
    and run("check", d6)[0] == 0,
    "apply copies every org form and check is clean",
)
edit(d6, ".github/ISSUE_TEMPLATE/literature.yml", "name:", "name: old")
rc, out = run("check", d6)
check(rc == 1 and ".github/ISSUE_TEMPLATE/literature.yml" in out, "a changed org form is drift")
run("apply", d6)
check(
    read(os.path.join(forms, "config.yml")) == "blank_issues_enabled: true\n"
    and read(os.path.join(forms, "image-request.yml")) == "name: Image request\n"
    and run("check", d6)[0] == 0,
    "config.yml and a repository-only form are left alone",
)

# #748: `backstop_tick = MINUTE` manages backstop-tick.yml with the hourly cron
# at that minute; without the key it is not managed, a bad minute is refused
tick = os.path.join(d6, ".github/workflows/backstop-tick.yml")
check(not os.path.exists(tick), "without backstop_tick no tick workflow")
edit(d6, ".github/org-sync.toml", "forms = true", "forms = true\nbackstop_tick = 33")
run("apply", d6)
body = read(tick) or ""
check(
    "- cron: '33 * * * *'" in body
    and "@MINUTE@" not in body
    and "-f event_type=backstop-tick" in body
    and run("check", d6)[0] == 0,
    "backstop_tick renders the tick at its minute and check is clean",
)
edit(d6, ".github/org-sync.toml", "backstop_tick = 33", "backstop_tick = 13")
rc, out = run("check", d6)
check(rc == 1 and ".github/workflows/backstop-tick.yml" in out, "a changed minute is drift")
for bad in ("0", "60", "true", '"13"'):
    edit(d6, ".github/org-sync.toml", "backstop_tick = 13", f"backstop_tick = {bad}")
    rc, _, _ = run_err("plan", d6)
    check("backstop_tick must be" in str(rc), f"backstop_tick = {bad} is refused")
    edit(d6, ".github/org-sync.toml", f"backstop_tick = {bad}", "backstop_tick = 13")
# the tick the template sends is the one backstop.yml listens for: a renamed
# event type on either side would leave the ticks unheard
listener = read(os.path.join(ORG, ".github/workflows/backstop.yml")) or ""
check(
    "  repository_dispatch:\n    types: [backstop-tick]\n" in listener
    and "repos/swarm-routing/.github/dispatches" in body,
    "backstop.yml runs on the repository_dispatch the tick sends",
)

# #1207: a repository that runs benchmark cells gets the `ns3-image / pin`
# caller; one with no cell workflow, or with ns3-tools.lock (AntHocNet), none
pin_caller = os.path.join(d6, ".github/workflows/ns3-image-pin.yml")
run("apply", d6)
check(not os.path.exists(pin_caller), "no benchmark-cell.yml, no ns3-image pin caller")
write(os.path.join(d6, ".github/workflows/benchmark-cell.yml"), "name: cell\n")
run("apply", d6)
body = read(pin_caller) if os.path.exists(pin_caller) else ""
check(
    "uses: swarm-routing/.github/.github/workflows/reusable-ns3-image-pin.yml@" in body
    and "  ns3-image:\n" in body
    and run("check", d6)[0] == 0,
    "benchmark-cell.yml renders the ns3-image pin caller and check is clean",
)
edit(d6, ".github/workflows/ns3-image-pin.yml", "merge_group:", "")
rc, out = run("check", d6)
check(rc == 1 and ".github/workflows/ns3-image-pin.yml" in out, "an edited pin caller is drift")
run("apply", d6)
write(os.path.join(d6, "ns3-tools.lock"), "ROUTING_BENCH_TAG=v1.0.0\n")
check(
    not any(
        i[:2] == ("file", ".github/workflows/ns3-image-pin.yml")
        for i in org_sync.items(org_sync.load_config(d6))
    ),
    "ns3-tools.lock: the image moves by release, no pin caller managed",
)
os.remove(os.path.join(d6, "ns3-tools.lock"))
os.remove(os.path.join(d6, ".github/workflows/benchmark-cell.yml"))
os.remove(pin_caller)

# profile (#415): the org profile's badge table between its markers, the rest untouched
dp = tempfile.mkdtemp()
os.makedirs(os.path.join(dp, "profile"))
pf = os.path.join(dp, "profile/README.md")
write(
    pf, "# org\n\nIntro.\n\n<!-- org-sync:begin badges -->\n<!-- org-sync:end badges -->\n\nRest.\n"
)
rc, out = run("profile", dp, "--check")
check(rc == 1 and "drifted" in out, "profile --check: an empty badges section is drift")
rc, _ = run("profile", dp)
pr = read(pf)
titles = [
    "Main",
    "Platforms",
    "Containers",
    "Protocols",
    "Quality",
    "Trust",
    "Stack",
    "Open Tickets",
    "Community & docs",
]
rows = re.findall(r"^\| ([^|]+) \| ", pr, re.M)[2:]
check(
    rc == 0
    and pr.startswith("# org\n\nIntro.\n\n<!-- org-sync:begin badges -->\n| Group | Badges |\n")
    and pr.endswith("<!-- org-sync:end badges -->\n\nRest.\n")
    and rows == titles
    and "](#the-ai-first-engineering-model)" in pr
    and "[![Colony Arena](" in pr,
    "profile renders the grouped table between the markers, groups in order, the rest kept",
)
platforms = next(row for row in pr.splitlines() if row.startswith("| Platforms |"))
check(
    "[![ns-3](https://img.shields.io/badge/ns--3-Network_Simulator-1081c2)](https://www.nsnam.org/)"
    in platforms
    and "[![Browser: WebAssembly](https://img.shields.io/badge/Browser-WebAssembly-informational?logo=webassembly)]"
    "(https://swarm-routing.github.io/pipeline/)"
    in platforms,
    "profile retains the current platform badges and links",
)
tickets = next(row for row in pr.splitlines() if row.startswith("| Open Tickets |"))
ticket_badges = re.findall(r"\[!\[([^]]+)\]\(([^)]+)\)\]\(([^)]+)\)", tickets)
expected_tickets = [
    ("Open RCAPA", "rcapa", "rcapa", "darkred"),
    ("Open handoffs", "handoff", "handoffs", "green"),
    ("Open epics", "epic", "epics", "purple"),
    ("Open enhancements", "enhancement", "enhancements", "royalblue"),
    ("Open bugs", "bug", "bugs", "red"),
    ("Open chore", "chore", "chores", "yellow"),
    ("Open documentation", "documentation", "documentations", "green"),
    ("Open question", "question", "questions", "magenta"),
    ("Open verification", "verification", "verifications", "coral"),
    ("Open hold", "hold", "hold", "olive"),
]
check(len(ticket_badges) == len(expected_tickets), "profile renders all ticket badges")
for (alt, image, link), (name, label, badge_label, color) in zip(ticket_badges, expected_tickets):
    image_query = parse_qs(urlparse(image).query)
    link_query = parse_qs(urlparse(link).query)
    check(
        alt == name
        and set(image_query.get("query", [""])[0].split())
        == {"org:swarm-routing", f"label:{label}", "is:open", "is:issue"}
        and image_query.get("label") == [badge_label]
        and image_query.get("color") == [color]
        and set(link_query.get("q", [""])[0].split())
        == {"org:swarm-routing", f"label:{label}", "state:open", "is:issue"}
        and link_query.get("type") == ["issues"],
        f"profile {name} count and link select the same open issues",
    )
check(run("profile", dp, "--check")[0] == 0, "profile --check: today's render is current")
write(pf, "# org\n")
check(run("profile", dp)[0] == 1, "profile: no badges markers is an error")

# every template org-sync renders passes the private-library guard that each
# repository's references check applies to its text files (a template phrase
# such as "in the library's repository" turned every refresh PR red)
flagged = []
for root, _, files in os.walk(os.path.join(ORG, "templates")):
    for name in files:
        path = os.path.join(root, name)
        if fidelity.PRIVATE.search(read(path)):
            flagged.append(os.path.relpath(path, ORG))
check(not flagged, f"no template names the private paper library: {flagged}")

# 12. The template pin (#586): apply records the commit it rendered from in
# .github/org-sync.lock when it changes a file or the lock is missing, never
# otherwise, and never from a feature branch or a dirty tree.
SHA_A, SHA_B = "a" * 40, "b" * 40
# made-up commits: no history to read, so each is its own pin and no
# referenced workflow moved between them (section 12b tests both on real git)
REAL_CONTENT_PIN, REAL_REFS_MOVED = org_sync.content_pin, org_sync.refs_moved
org_sync.content_pin = lambda sha: sha
org_sync.refs_moved = lambda old, new: False
dk = fresh()
run("init", dk, "--kind", "data")
lock = os.path.join(dk, org_sync.LOCK)
check(not os.path.exists(lock), "no lock when the template commit cannot be named")
org_sync.org_commit = lambda: (SHA_A, "")
rc, out = run("apply", dk)
check(
    rc == 0 and f"create    {org_sync.LOCK}" in out and org_sync.read_lock(dk) == SHA_A,
    "a missing lock is written even when nothing else changed (the migration)",
)
# the workflow's own expression, read from it
wf = read(os.path.join(ORG, ".github", "workflows", "reusable-org-sync-check.yml"))
expr = re.search(r"sed -nE '([^']+)'", wf).group(1)
got = subprocess.run(["sed", "-nE", expr, lock], capture_output=True, text=True).stdout.strip()
check(
    got == SHA_A,
    "reusable-org-sync-check.yml reads the commit from the lock apply writes",
)
org_sync.org_commit = lambda: (SHA_B, "")
rc, out = run("apply", dk)
check(
    rc == 0 and "nothing to do" in out and org_sync.read_lock(dk) == SHA_A,
    "a newer commit that renders nothing new leaves the lock alone (no refresh PR)",
)
check(run("check", dk)[0] == 0, "the lock is not drift")
title = os.path.join(dk, ".github/workflows/pr-title.yml")
check(
    "  title:\n    uses: swarm-routing/.github/.github/workflows/reusable-pr-title.yml@" + SHA_A
    in read(title)
    and "  merge_group:" in read(title),
    "the PR-title caller keeps the required check's name, `title / title`, in the queue too (#131)",
)
write(os.path.join(dk, ".github/workflows/dco.yml"), "hand edit\n")
err = io.StringIO()
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
    rc = org_sync.main(["check", dk])
check(
    rc == 1
    and f"this repository pins {SHA_A[:12]}" in err.getvalue()
    and f"ORG_REF={SHA_A}" in err.getvalue(),
    "check names the pin when the templates are another commit (no re-apply on unrelated PRs)",
)
run("apply", dk)  # back in sync (the lock moves to SHA_B with it)
write(lock, 'commit = "' + SHA_A + '"\n')
write(os.path.join(dk, ".github/workflows/dco.yml"), "hand edit\n")
rc, out = run("apply", dk)
check(
    rc == 0
    and "update    .github/workflows/dco.yml" in out
    and f"update    {org_sync.LOCK}" in out
    and org_sync.read_lock(dk) == SHA_B,
    "an apply that changes a file moves the lock with it",
)
org_sync.org_commit = lambda: (None, "the templates are on branch topic, not main")
write(lock, 'commit = "' + SHA_A + '"\n')
write(os.path.join(dk, ".github/workflows/dco.yml"), "hand edit\n")
rc, out = run("apply", dk)
check(
    org_sync.read_lock(dk) == SHA_A
    and "update    .github/workflows/dco.yml" in out
    and "kept      .github/org-sync.lock: the templates are on branch topic" in out,
    "a feature-branch or dirty checkout keeps the lock and says why",
)
# a template that changes after the pin (#464, #586): the check, which runs the pinned
# commit's checkout, stays green until the refresh; the new templates see the drift
with tempfile.TemporaryDirectory() as td:
    ran = {}
    for name in ("pinned", "main"):
        shutil.copytree(ORG, os.path.join(td, name), ignore=shutil.ignore_patterns(".git"))
    with open(os.path.join(td, "main", "templates", "workflows", "dco.yml"), "a") as fh:
        fh.write("# merged after the pin\n")
    repo = os.path.join(td, "repo")
    os.makedirs(repo)
    for name, *cmd in (
        ("pinned", "init", repo, "--kind", "data"),
        ("pinned", "check", repo),
        ("main", "check", repo),
    ):
        tool = os.path.join(td, name, "tools", "org-sync", "org_sync.py")
        ran[name, cmd[0]] = subprocess.run(
            [sys.executable, "-I", tool, *cmd], capture_output=True, text=True
        )
    check(
        ran["pinned", "check"].returncode == 0
        and ran["main", "check"].returncode == 1
        and "dco.yml" in ran["main", "check"].stdout + ran["main", "check"].stderr,
        "a template merge turns no other repository's check red: it runs at the pin (#464)",
    )
# org_commit on a real git checkout: main and clean is a commit, a branch or a
# dirty template is not
with tempfile.TemporaryDirectory() as og:
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def og_git(*a):
        return subprocess.run(
            ["git", "-C", og, "-c", "user.name=t", "-c", "user.email=t@x", *a],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        ).stdout.strip()

    og_git("init", "-q", "-b", "main")
    os.makedirs(os.path.join(og, "templates"))
    write(os.path.join(og, "templates", "t"), "x\n")
    og_git("add", "-A")
    og_git("commit", "-q", "-m", "t")
    head = og_git("rev-parse", "HEAD")
    saved = org_sync.ORG
    org_sync.ORG = og
    try:
        on_main = REAL_ORG_COMMIT()
        og_git("checkout", "-q", "--detach")
        detached = REAL_ORG_COMMIT()
        write(os.path.join(og, "templates", "t"), "y\n")
        dirty = REAL_ORG_COMMIT()
        og_git("checkout", "-q", "--", ".")
        og_git("checkout", "-q", "-b", "topic")
        branch = REAL_ORG_COMMIT()
    finally:
        org_sync.ORG = saved
    check(
        on_main == (head, "")
        and detached == (head, "")
        and dirty[0] is None
        and "uncommitted" in dirty[1]
        and branch[0] is None
        and "topic" in branch[1],
        "org_commit: main or detached and clean names HEAD; a dirty tree or a branch does not",
    )
org_sync.org_commit = lambda: (None, "self-test")

# 12b. The org's own references (#716): every `uses: swarm-routing/.github/...`
# line names the lock's commit, in the managed workflows and in the
# repository's own; check fails on any other ref, `@main` included, once a
# lock pins one; a comment after the commit is not compared; third-party and
# commented-out lines are never touched.
org_sync.org_commit = lambda: (SHA_A, "")
dr = fresh()
run("init", dr, "--kind", "data")
run("apply", dr)
check(
    f"reusable-dco.yml@{SHA_A} # main\n" in read(os.path.join(dr, ".github/workflows/dco.yml"))
    and "@main" not in read(os.path.join(dr, ".github/workflows/dco.yml")),
    "a managed workflow calls swarm-routing/.github at the lock's commit",
)
org_sync.org_commit = lambda: (SHA_B, "")
check(
    run("apply", dr)[1].strip() == "org-sync: nothing to do" and org_sync.read_lock(dr) == SHA_A,
    "a newer commit with no referenced workflow changed moves no reference",
)
org_sync.refs_moved = lambda old, new: True
rc, out = run("apply", dr)
check(
    org_sync.read_lock(dr) == SHA_B
    and f"reusable-dco.yml@{SHA_B} # main\n" in read(os.path.join(dr, ".github/workflows/dco.yml")),
    "a referenced workflow that changed moves the lock and the references, nothing else new",
)
org_sync.refs_moved = lambda old, new: False
org_sync.org_commit = lambda: (SHA_A, "")
write(os.path.join(dr, org_sync.LOCK), 'commit = "' + SHA_A + '"\n')
run("apply", dr)
own = os.path.join(dr, ".github/workflows/ci.yml")
CHECKOUT = "actions/checkout@" + "c" * 40 + " # v7.0.1"
OLD_PIN = "d" * 40
write(
    own,
    "jobs:\n"
    "  py:\n"
    "    uses: swarm-routing/.github/.github/workflows/reusable-python-ci.yml@main\n"
    "  tok:\n"
    "    steps:\n"
    f"      - uses: {CHECKOUT}\n"
    f"      - uses: swarm-routing/.github/.github/actions/bot-token@{OLD_PIN}  # main 2026-11-13\n"
    "#     uses: swarm-routing/.github/.github/workflows/reusable-dco.yml@main\n",
)
rc, out = run("check", dr)
check(
    rc == 1 and "drift     .github/workflows/ci.yml: update" in out,
    "check fails on the repository's own workflow calling swarm-routing/.github at @main or another commit",
)
rc, out = run("plan", dr)
check(
    "update    .github/workflows/ci.yml: references to swarm-routing/.github" in out
    and org_sync.read_lock(dr) == SHA_A,
    "plan names the own workflow's references",
)
run("apply", dr)
got = read(own)
check(
    f"reusable-python-ci.yml@{SHA_A} # main\n" in got
    and f"      - uses: swarm-routing/.github/.github/actions/bot-token@{SHA_A} # main\n" in got
    and f"      - uses: {CHECKOUT}\n" in got
    and "#     uses: swarm-routing/.github/.github/workflows/reusable-dco.yml@main\n" in got
    and run("check", dr)[0] == 0,
    "apply pins the own workflow's references; third-party and commented lines stay",
)
write(own, got.replace(f"{SHA_A} # main\n", f"{SHA_A} # main@2026-11-22\n"))
check(run("check", dr)[0] == 0, "a reference's comment is not compared")
write(own, got.replace("reusable-python-ci.yml@" + SHA_A, "reusable-python-ci.yml@main"))
edit(dr, org_sync.CONFIG, 'kind = "data"', 'kind = "data"\nskip = [".github/workflows/ci.yml"]')
check(run("check", dr)[0] == 0, "a skipped own workflow keeps its references")
edit(dr, org_sync.CONFIG, 'skip = [".github/workflows/ci.yml"]\n', "")
# an org-managed workflow the repository replaced with its own (AntHocNet's pr-title.yml)
title = os.path.join(dr, ".github/workflows/pr-title.yml")
managed_title = read(title)
own_title = managed_title.replace("  title:\n", "  lint-title:\n")
write(own, got)
write(title, own_title.replace(f"@{SHA_A} # main", f"@{SHA_B} # main@2026-12-29"))
edit(
    dr, org_sync.CONFIG, 'kind = "data"', 'kind = "data"\nskip = [".github/workflows/pr-title.yml"]'
)
rc, out = run("check", dr)
run("apply", dr)
check(
    own_title != managed_title
    and rc == 1
    and "drift     .github/workflows/pr-title.yml: update" in out
    and read(title) == own_title
    and run("check", dr)[0] == 0,
    "a skipped org workflow keeps its own text, and its references move with the pin",
)
marked = own_title + "# org-sync:begin kept\n# its own\n# org-sync:end kept\n"
write(title, marked)
run("apply", dr, "--prune-orphans")
check(
    org_sync.block_names(marked, title) == ["kept"] and read(title) == marked,
    "…and pruning orphans leaves a block in it alone",
)
write(title, managed_title)
edit(dr, org_sync.CONFIG, 'skip = [".github/workflows/pr-title.yml"]\n', "")
org_sync.org_commit = lambda: (None, "self-test")
dn = fresh()
run("init", dn, "--kind", "data")
write(os.path.join(dn, ".github/workflows/own.yml"), read(own))  # ci.yml would add a badge
check(
    not os.path.exists(os.path.join(dn, org_sync.LOCK))
    and "reusable-dco.yml@main\n" in read(os.path.join(dn, ".github/workflows/dco.yml"))
    and run("check", dn)[0] == 0,
    "without a lock no commit is named: the templates' @main, own references left as they are",
)
check(
    'dependency-name: "swarm-routing/.github*"' in org_sync.render_dependabot(dr),
    "the dependabot seed leaves the org's own references to org-bot",
)

# the pins on a real history: content_pin moves only on a commit that changes
# what renders or what a reference names; refs_moved only on a referenced
# workflow or action; self_pin (`refs`, this repository's own references)
# skips a commit that changed nothing but those references
org_sync.content_pin, org_sync.refs_moved = REAL_CONTENT_PIN, REAL_REFS_MOVED
with tempfile.TemporaryDirectory() as og:
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def og_git(*a):
        return subprocess.run(
            ["git", "-C", og, "-c", "user.name=t", "-c", "user.email=t@x", *a],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        ).stdout.strip()

    def commit(path, text):
        os.makedirs(os.path.dirname(os.path.join(og, path)), exist_ok=True)
        write(os.path.join(og, path), text)
        og_git("add", "-A")
        og_git("commit", "-q", "-m", path)
        return og_git("rev-parse", "HEAD")

    og_git("init", "-q", "-b", "main")
    inner = "    uses: swarm-routing/.github/.github/actions/tok@main\n"
    reusable = "on:\n  workflow_call:\njobs:\n  x:\n" + inner
    c1 = commit(".github/workflows/reusable-x.yml", reusable)
    ca = commit(".github/actions/tok/action.yml", "runs: {using: composite, steps: []}\n")
    c2 = commit("templates/t", "x\n")
    c3 = commit("docs/notes.md", "docs\n")
    c4 = commit(".github/workflows/ci.yml", "on: push\n")  # not called by others
    c5 = commit(".github/workflows/reusable-x.yml", reusable.replace("@main", "@" + c2))
    c6 = commit(".github/workflows/reusable-x.yml", reusable.replace("x:\n", "y:\n"))
    c7 = commit(
        ".github/workflows/reusable-x.yml",
        reusable.replace("x:\n", "y:\n").replace("@main", "@" + c6),
    )
    c8 = commit("docs/notes.md", "more docs\n")
    ran = 'runs: {steps: [{run: python3 "$GITHUB_ACTION_PATH/../../../tools/checks/ran.py"}]}\n'
    commit("tools/checks/other.py", "1\n")
    c9 = commit(".github/actions/tok/action.yml", ran)
    c10 = commit("tools/checks/ran.py", "1\n")
    c11 = commit("tools/checks/other.py", "2\n")  # no action runs it
    saved = org_sync.ORG
    org_sync.ORG = og
    try:
        pins = [org_sync.content_pin(c) for c in (c3, c4, c5, c8)]
        moved = [org_sync.refs_moved(a, b) for a, b in ((c2, c4), (c1, c2), (c4, c5), (c7, c8))]
        ran_pins = [org_sync.content_pin(c) for c in (c9, c10, c11)]
        ran_moved = [org_sync.refs_moved(a, b) for a, b in ((c9, c10), (c10, c11))]
        selfs = [org_sync.self_pin(c) for c in (c5, c8)]
        date = og_git("show", "-s", "--format=%cs", c6)
        pinned = org_sync.pin_refs(inner, c6)
        sd = tempfile.mkdtemp()
        os.makedirs(os.path.join(sd, ".github", "workflows"))
        write(os.path.join(sd, ".github/workflows/reusable-x.yml"), reusable)
        rc_drift = run("refs", sd, "--rev", c8, "--check")[0]
        rc_write, out_write = run("refs", sd, "--rev", c8)
        rc_clean = run("refs", sd, "--rev", c8, "--check")[0]
        # org-bot's checkout is shallow: its history is fetched, or no pin is chosen
        org_sync.ORG = os.path.join(sd, "shallow")
        og_git("clone", "-q", "--depth", "1", f"file://{og}", org_sync.ORG)
        org_sync.org_git("remote", "set-url", "origin", os.path.join(sd, "gone"))
        lost = os.path.join(sd, "lost")
        os.makedirs(os.path.join(lost, ".github", "workflows"))
        write(os.path.join(lost, ".github/workflows/reusable-x.yml"), reusable)
        try:
            run("refs", lost)
            said = "no exit"
        except SystemExit as e:
            said = str(e)
        kept = read(os.path.join(lost, ".github/workflows/reusable-x.yml")) == reusable
        org_sync.org_git("remote", "set-url", "origin", f"file://{og}")
        pin_shallow = org_sync.self_pin(c11)
    finally:
        org_sync.ORG = saved
    check(
        pins == [c2, c2, c5, c7],
        f"content_pin: the newest commit that renders or is referenced: {pins}",
    )
    check(
        moved == [False, True, True, False],
        f"refs_moved: only a referenced workflow or action: {moved}",
    )
    check(
        ran_pins == [c9, c10, c10] and ran_moved == [True, False],
        f"a script an action runs moves the pin, another does not: {ran_pins} {ran_moved}",
    )
    check(selfs == [ca, c6], f"self_pin skips a commit that only moved its own references: {selfs}")
    check(
        pinned == f"    uses: swarm-routing/.github/.github/actions/tok@{c6} # main@{date}\n",
        "a reference names the commit and its date",
    )
    check(
        rc_drift == 1
        and rc_write == 0
        and "update    .github/workflows/reusable-x.yml" in out_write
        and f"tok@{c6} # main@" in read(os.path.join(sd, ".github/workflows/reusable-x.yml"))
        and rc_clean == 0,
        "refs: this repository's own references, --check then written at self_pin",
    )
    check(
        kept and "no pin chosen" in said,
        f"refs: a shallow checkout that cannot fetch its history writes nothing: {said}",
    )
    check(pin_shallow == c10, f"refs: a shallow checkout that can finds the pin: {pin_shallow}")

# 30. The shared parts of two seeds are managed sections (#615): the Makefile's
# org tooling (`org-tools`) and LICENSING.md's licence texts (`licence-texts`).
d = fresh()
run("init", d, "--kind", "python", "--title", "demo", "--dual", "tools/")
mk = read(os.path.join(d, "Makefile"))
body = read(os.path.join(ORG, "templates", "make", "org-tools.mk"))
check(
    mk.endswith(f"# org-sync:begin org-tools\n{body}# org-sync:end org-tools\n")
    and mk.count("org-sync-check:") == 1
    and mk.count("ORG_REF   ?=") == 1,
    "a seeded Makefile ends with the org-tools block, each org definition once",
)
lic = read(os.path.join(d, "LICENSING.md"))
check(
    "<!-- org-sync:begin licence-texts -->\nTexts: [`LICENSE`]" in lic and run("check", d)[0] == 0,
    "a seeded LICENSING.md has the licence-texts block, and check is clean",
)
# no dual-licensed part: no MIT text needed, and one that is there stays (#740)
check(
    "LICENSE-MIT" in lic and os.path.exists(os.path.join(d, "LICENSE-MIT")),
    "a dual root: LICENSING.md links LICENSE-MIT, which is seeded",
)
dg = fresh()
run("init", dg, "--kind", "c-cpp", "--title", "gpl")
check(
    "MIT" not in read(os.path.join(dg, "LICENSING.md")).split("licence-texts -->")[1]
    and not os.path.exists(os.path.join(dg, "LICENSE-MIT"))
    and run("check", dg)[0] == 0,
    "no dual root: no LICENSE-MIT and no link to it (#740)",
)
# the last dual root goes: the text follows, also where it was unmarked, and org-sync
# never deletes a licence file (an edited one, or one the licence check still asks for)
dl = fresh()
run("init", dl, "--kind", "c-cpp", "--dual", "core/", "--title", "was dual")
edit(dl, ".github/org-sync.toml", 'dual = ["core/"]', "dual = []")
marked = read(os.path.join(dl, "LICENSING.md"))
bare = re.sub(r"<!-- org-sync:(?:begin|end) licence-texts -->\n", "", marked)
mit = read(os.path.join(dl, "LICENSE-MIT"))
for what, text in (("marked", marked), ("unmarked", bare)):
    write(os.path.join(dl, "LICENSING.md"), text)
    run("apply", dl)
    now = read(os.path.join(dl, "LICENSING.md"))
    check(
        "(LICENSE-MIT)" in text
        and "(LICENSE-MIT)" not in now
        and "org-sync:begin licence-texts" in now
        and read(os.path.join(dl, "LICENSE-MIT")) == mit
        and run("check", dl)[0] == 0,
        f"dual emptied, {what} text: the MIT link goes, the file stays (#740)",
    )
# every text org-sync once wrote is recognised without its markers
now = read(os.path.join(dl, "LICENSING.md"))
block = "<!-- org-sync:begin licence-texts -->\n"
head, tail = now.split(block)
tail = tail.split("<!-- org-sync:end licence-texts -->\n")[1]
GPL_1227 = (  # its own copy, so that an entry dropped from the list fails here (#1418)
    "Text: [`LICENSE`](LICENSE) (GPL-2.0). No path here is dual-licensed, so none\n"
    "needs an MIT text. Each source file states its licence in its\n"
    "`SPDX-License-Identifier` line; CI checks it\n"
    "(`swarm-routing/.github` `cmd/check-headers`; locally `make headers`).\n"
)
for old in (*org_sync.ADOPT_PIECES[("LICENSING.md", "licence-texts")]["old"], GPL_1227):
    write(os.path.join(dl, "LICENSING.md"), head + old + tail)
    run("apply", dl)
    check(
        read(os.path.join(dl, "LICENSING.md")) == now,
        f"an old licensing text is replaced by the block: {old[:60]!r}",
    )

# a root vcpkg consumer (no core/) gets its own dependencies text (#894)
write(os.path.join(dg, "swarm-core.lock"), "SWARM_CORE_TAG=v2.0.0\n")
write(os.path.join(dg, "vcpkg.json"), '{"dependencies": ["swarm-core"]}')
write(os.path.join(dg, "CMakeLists.txt"), "find_package(swarm-core CONFIG REQUIRED)\n")
run("apply", dg)
agents = read(os.path.join(dg, "AGENTS.md"))
check(
    org_sync.swarm_core_mode(dg) == "vcpkg-root"
    and "manifest mode at the repository" in agents
    and "SWARM_CORE_DIR" not in agents
    and run("check", dg)[0] == 0,
    "a root vcpkg consumer gets the root dependencies section (#894)",
)
os.makedirs(os.path.join(dg, "core"))
write(os.path.join(dg, "core/CMakeLists.txt"), "find_package(swarm-core CONFIG REQUIRED)\n")
check(org_sync.swarm_core_mode(dg) == "vcpkg", "with a core/ it is the protocol's vcpkg mode")

# a template change to a shared target reaches the repository through apply (the
# refresh), and the repository's own recipes stay as they are
edit(d, "Makefile", "python3 -m pytest -q", "python3 -m unittest")
edit(d, "Makefile", '\tpython3 -I "$(ORG_DIR)/tools/org-sync/org_sync.py" check .', "\techo old")
rc, out = run("check", d)
check(rc == 1 and "Makefile#org-tools" in out, "an older org-tools block is drift")
run("apply", d)
mk = read(os.path.join(d, "Makefile"))
check(
    'org_sync.py" check .' in mk and "echo old" not in mk and "python3 -m unittest" in mk,
    "apply refreshes the org-tools block and keeps the repository's recipe",
)

# an old seed carries the org pieces unmarked: adopted when they are the org's text
OLD_VARS = org_sync.ADOPT_PIECES[("Makefile", "org-tools")]["old"][0]
ORG_TARGETS = (
    "org-tools:  # the same templates CI checks against: refreshed to ORG_REF every time\n"
    + "".join(ln + "\n" for ln in body.split("org-tools:  #", 1)[1].splitlines()[1:3])
)
SYNC_TARGET = (
    "org-sync-check: org-tools ## org-managed files match the org templates\n"
    '\tpython3 -I "$(ORG_DIR)/tools/org-sync/org_sync.py" check .\n'
)
OLD_MAKEFILE = (
    "# demo Makefile\n\nNS3_IMAGE ?= x\n"
    + OLD_VARS
    + "\n.DEFAULT_GOAL := help\n.PHONY: help org-sync-check org-tools\n\n"
    "help: ## list\n\t@echo help\n\n"
    + "".join(f"{t}: ## {t}\n\t@true\n" for t in ("build", "test", "lint", "format", "clean"))
    + "shell: ## shell\n\t@true\n\nci: check ## ci\n\n"
    + ORG_TARGETS
    + '\nheaders: org-tools ## licence headers\n\t"$(ORG_DIR)/tools/checks/check-headers.sh" .\n\n'
    + SYNC_TARGET
    + "\ncheck: headers org-sync-check ## all\n\nmine: ## a repo-only target\n\t@echo mine\n"
)
write(os.path.join(d, "Makefile"), OLD_MAKEFILE)
rc, out = run("plan", d)
check(
    "adopt     Makefile#org-tools: markers added; 3 org piece(s) replaced" in out,
    "plan adopts the old unmarked org pieces of a Makefile",
)
run("apply", d)
mk = read(os.path.join(d, "Makefile"))
check(
    "ORG_REF   ?= main" not in mk
    and mk.count("org-tools:") == 1
    and mk.count("org-sync-check:") == 1
    and mk.index("mine:") < mk.index("# org-sync:begin org-tools")
    and "\nci: check ## ci\n\nheaders:" in mk
    and "NS3_IMAGE ?= x\n\n.DEFAULT_GOAL" in mk
    and run("check", d)[0] == 0,
    "apply moves them into the block at the end, keeps the rest byte for byte, check is clean",
)
check(run("plan", d)[1].count("Makefile") == 0, "a second apply changes nothing")
# a piece the repository changed is never rewritten: a conflict, for a person
write(os.path.join(d, "Makefile"), OLD_MAKEFILE.replace("ORG_REF   ?= main", "ORG_REF   ?= v1"))
rc, out = run("apply", d)
check(
    rc == 1
    and "conflict  Makefile#org-tools" in out
    and "`ORG_REF   ?= v1`" in out
    and read(os.path.join(d, "Makefile"))
    == OLD_MAKEFILE.replace("ORG_REF   ?= main", "ORG_REF   ?= v1"),
    "an edited org piece is a conflict and the Makefile is left as it is",
)
write(
    os.path.join(d, "Makefile"),
    OLD_MAKEFILE.replace(SYNC_TARGET, "org-sync-check: ## mine\n\t@echo mine\n"),
)
rc, out = run("plan", d)
check(
    "conflict  Makefile#org-tools" in out and "`org-sync-check: ## mine`" in out,
    "a target of the repository's own under an org name is a conflict",
)
# a Makefile with none of the org pieces (AntHocNet's own) gets the block appended
write(os.path.join(d, "Makefile"), "# own\n\ncheck: ## all\n\t@true\n")
run("apply", d)
mk = read(os.path.join(d, "Makefile"))
check(
    mk.startswith("# own\n\ncheck: ## all\n\t@true\n\n# org-sync:begin org-tools\n"),
    "a Makefile with no org piece gets the block inserted at its end",
)

# LICENSING.md: the old seed's paragraph is the org's text, replaced in place
run("reseed", "Makefile", d)
lic = read(os.path.join(d, "LICENSING.md"))
s, e = org_sync.find_section(lic, "licence-texts", "LICENSING.md")
OLD_LIC = org_sync.ADOPT_PIECES[("LICENSING.md", "licence-texts")]["old"][0]
old_file = (
    lic[: s - len("<!-- org-sync:begin licence-texts -->\n")]
    + OLD_LIC
    + lic[e + len("<!-- org-sync:end licence-texts -->\n") :]
)
write(os.path.join(d, "LICENSING.md"), old_file)
run("apply", d)
check(
    read(os.path.join(d, "LICENSING.md")) == lic,
    "an old LICENSING.md paragraph is replaced by the block, in place",
)
own = "# Licensing\n\nOur own words. `tools/check.py` checks the headers.\n"
write(os.path.join(d, "LICENSING.md"), own)
rc, out = run("plan", d)
check(
    "LICENSING.md#licence-texts" not in out
    and run("apply", d)[0] == 0
    and read(os.path.join(d, "LICENSING.md")) == own
    and run("check", d)[0] == 0,
    "a LICENSING.md of the repository's own words is left unmanaged, not a conflict",
)
edited = old_file.replace("either licence", "either licence (ours)")
write(os.path.join(d, "LICENSING.md"), edited)
run("apply", d)
check(
    read(os.path.join(d, "LICENSING.md")) == edited,
    "an edited old paragraph is the repository's own: never rewritten",
)

# 31. Untouched seeds (#615): a seed still exactly as the pinned templates rendered
# it takes today's render with `apply --reseed-untouched`; an edited one never.
pin = tempfile.mkdtemp()
subprocess.run(["git", "init", "-q", pin], check=True)
for sub in ("templates", "tools/org-sync", "tools/fidelity"):
    shutil.copytree(
        os.path.join(ORG, sub), os.path.join(pin, sub), ignore=shutil.ignore_patterns("__pycache__")
    )
with open(os.path.join(pin, "templates", "SECURITY.md.in"), "a", encoding="utf-8") as f:
    f.write("\nAn older template's last line.\n")
git_env = {
    **os.environ,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}
subprocess.run(["git", "-C", pin, "add", "-A"], check=True)
subprocess.run(["git", "-C", pin, "commit", "-qm", "pin"], check=True, env=git_env)
sha = subprocess.run(
    ["git", "-C", pin, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
).stdout.strip()
saved_pin = org_sync.PIN_ORG
saved_token = os.environ.get("GH_TOKEN")
org_sync.PIN_ORG = pin


def pin_main(rev):  # only commits of the org's main are run
    ref = "refs/remotes/origin/main"
    subprocess.run(["git", "-C", pin, "update-ref", ref, rev], check=True)


pin_main(sha)
try:
    d = fresh()
    run("init", d, "--kind", "data", "--title", "demo")
    today = read(os.path.join(d, "SECURITY.md"))
    write(os.path.join(d, ".github", "org-sync.lock"), f'commit = "{sha}"\n')
    old = org_sync.pinned_render(d, "swarm-routing/demo", sha, "SECURITY.md")
    check(
        old is not None and old.endswith("An older template's last line.\n") and old != today,
        "the pinned render comes from the pinned commit's own templates",
    )
    write(os.path.join(d, "SECURITY.md"), old)
    rc, out = run("apply", d)
    check(
        read(os.path.join(d, "SECURITY.md")) == old, "without --reseed-untouched no seed is written"
    )
    rc, out = run("apply", d, "--reseed-untouched")
    check(
        rc == 0
        and f"reseeded  SECURITY.md (untouched since the pinned templates {sha[:12]})" in out
        and read(os.path.join(d, "SECURITY.md")) == today,
        "an untouched seed takes today's render",
    )
    write(os.path.join(d, "SECURITY.md"), old.replace("## Verifying", "Our note.\n\n## Verifying"))
    rc, out = run("apply", d, "--reseed-untouched")
    check(
        "reseeded" not in out and "Our note." in read(os.path.join(d, "SECURITY.md")),
        "a seed the repository edited is never written",
    )
    write(os.path.join(d, "SECURITY.md"), old)
    write(os.path.join(d, ".github", "org-sync.lock"), f'commit = "{"f" * 40}"\n')
    rc, out = run("apply", d, "--reseed-untouched")
    check(
        "reseeded" not in out and read(os.path.join(d, "SECURITY.md")) == old,
        "a pin that cannot be rendered leaves the seed alone",
    )
    os.remove(os.path.join(d, ".github", "org-sync.lock"))
    rc, out = run("apply", d, "--reseed-untouched")
    check(
        "reseeded" not in out and read(os.path.join(d, "SECURITY.md")) == old,
        "without a lock no seed is written",
    )

    # 31b. A line the repository wrote inside a section goes with an update (#1446):
    # plan and apply name it; a plain template update names none.
    agents = os.path.join(pin, "templates", "agents", "org-rules.md")
    write(agents, read(agents).replace("5. **Determinism.**", "5. **An older wording.**"))
    shutil.copytree(os.path.join(ORG, "ISSUE_TEMPLATE"), os.path.join(pin, "ISSUE_TEMPLATE"))
    tool = os.path.join(pin, "tools", "org-sync", "org_sync.py")  # one that refuses to see a token
    guard = 'if __name__ == "__main__":\n'
    write(tool, read(tool).replace(guard, guard + '    assert "GH_TOKEN" not in os.environ\n'))
    os.environ["GH_TOKEN"] = "not-for-the-pinned-tool"
    subprocess.run(["git", "-C", pin, "add", "-A"], check=True)
    subprocess.run(["git", "-C", pin, "commit", "-qm", "older rules"], check=True, env=git_env)
    sha = subprocess.run(
        ["git", "-C", pin, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    pin_main(sha)
    end = "<!-- org-sync:end org-rules -->"
    for forms in ("", "forms = true\n"):  # its forms are read from ISSUE_TEMPLATE/
        d = fresh()
        run("init", d, "--kind", "data", "--title", "demo")
        cfg_file = os.path.join(d, ".github", "org-sync.toml")
        write(cfg_file, read(cfg_file).replace('kind = "data"\n', 'kind = "data"\n' + forms))
        run("apply", d)
        path = os.path.join(d, "AGENTS.md")
        new = read(path)
        lock = os.path.join(d, ".github", "org-sync.lock")
        write(lock, f'commit = "{sha}"\n')
        plain = new.replace("5. **Determinism.**", "5. **An older wording.**")
        write(path, plain)
        _, planned = run("plan", d)
        rc, out = run("apply", d)
        check(
            "update    AGENTS.md#org-rules" in planned
            and "removed" not in planned + out
            and read(path) == new,
            f"a plain template update names no line {forms.strip()}",
        )
        mine = "10. **Ours.** Our own rule.\n```ours\n"
        write(path, plain.replace(end, mine + end))
        want = (
            "removed   AGENTS.md#org-rules: 2 line(s) not from the template:\n"
            "    | 10. **Ours.** Our own rule.\n    | ```ours\n"
        )
        _, planned = run("plan", d)
        _, as_json = run("plan", d, "--json")
        rows = {r["item"]: r for r in json.loads(as_json)["changes"]}
        rc, out = run("apply", d)
        check(
            want in planned
            and want in out
            and rows["AGENTS.md#org-rules"]["removed"] == mine.splitlines()
            and rc == 0
            and read(path) == new,
            f"plan and apply name the repository's own lines in a section {forms.strip()}",
        )
        _, out = run("apply", d)
        check("removed" not in out, "nothing left to name after the apply")
    write(path, plain.replace(end, "".join(f"own {i}\n" for i in range(60)) + end))
    _, out = run("plan", d)
    check(
        "60 line(s) not from" in out and "    | own 49\n    ... and 10 more\n" in out,
        "a long list is cut, its count is not",
    )
    write(path, plain.replace(end, "x" * 400 + "\n" + end))
    _, out = run("plan", d)
    check("    | " + "x" * 300 + " ...\n" in out, "a long line is cut")
    sections = [i for i in org_sync.items(org_sync.load_config(d)) if i[0] == "section"]
    for width in (400, 8):
        many = [(sections[0], ["y" * width] * 50, "")] * 40
        report = org_sync.lost_report(many)
        size, left = len("\n".join(report)), 40 * 51 - (len(report) - 1)
        check(
            org_sync.LOST_MAX - 400 < size <= org_sync.LOST_MAX
            and report[-1] == f"    ... and {left} more lines of this report",
            f"a long report is cut as a whole, its last line included ({width})",
        )
    write(path, plain.replace(end, mine + end))
    pin_main(f"{sha}^")
    _, out = run("plan", d)
    check(
        f"3 line(s) replaced, not compared: .github/org-sync.lock's commit {sha[:12]} is not on main"
        in out
        and org_sync.pinned_render(d, "swarm-routing/demo", sha, "SECURITY.md") is None,
        "a commit that is not on main is not run",
    )
    pin_main(sha)
    # the template's own line, indented: another meaning in Markdown, so another line
    rule = next(ln for ln in plain.splitlines() if ln.startswith("5. **An older"))
    write(path, plain.replace(end, f"    {rule}\n{end}"))
    _, out = run("plan", d)
    check(f"1 line(s) not from the template:\n    |     {rule[:99]}" in out, "an indent counts")
    # one line in two sections that both go; and one the file keeps outside them
    write(lock, f'commit = "{sha}"\n')
    end2 = "<!-- org-sync:end conventions -->"
    twice = plain.replace(end, "Ours twice.\n" + end).replace(end2, "Ours twice.\n" + end2)
    write(path, twice)
    _, planned = run("plan", d)
    write(path, twice + "Ours twice.\n")
    _, kept = run("plan", d)
    write(path, twice)
    _, out = run("apply", d)
    check(
        planned.count("    | Ours twice.\n") == out.count("    | Ours twice.\n") == 2
        and "removed" not in kept
        and "Ours twice." not in read(path),
        "a line in two replaced sections is named in both, one kept elsewhere in none",
    )
    item = next(i for i in org_sync.items(org_sync.load_config(d)) if i[3] == "org-rules")
    back = [(item, [rule, end], "")]
    check(
        org_sync.still_lost(back, d) == [(item, [rule], "")],
        "a line a later pass of apply brought back is not named",
    )
    write(lock, f'commit = "{sha}"\n')
    write(path, plain.replace(end, mine + end))
    write(lock, f'commit = "{"f" * 40}"\n')
    _, out = run("plan", d)
    check(
        "removed   AGENTS.md#org-rules: 3 line(s) replaced, not compared: .github/org-sync.lock's commit ffff"
        in out,
        "a pin that cannot be rendered: said, not guessed",
    )
    os.remove(lock)
    _, out = run("apply", d)
    check(
        "3 line(s) replaced, not compared: no .github/org-sync.lock" in out,
        "without a lock: said, not guessed",
    )
finally:
    org_sync.PIN_ORG = saved_pin
    os.environ.pop("GH_TOKEN", None)
    if saved_token is not None:
        os.environ["GH_TOKEN"] = saved_token

# the dependabot seed (#716): github-actions always, plus each manifest's
# directory; fixtures and vendored trees are not watched; an existing file stays
d = fresh()
for path in (
    "go.mod",
    "docker/ci-tools/Dockerfile",
    "requirements/ruff.txt",
    "tools/requirements/ci.txt",
    "docs/requirements-docs.txt",
    "docs/notes.txt",
    "python/pyproject.toml",
    "web/package.json",
    "test/fixtures/x/package.json",
    "vendor/y/go.mod",
):
    os.makedirs(os.path.dirname(os.path.join(d, path)) or d, exist_ok=True)
    write(os.path.join(d, path), "")
subprocess.run(["git", "-C", d, "add", "-A"], check=True)
check(
    org_sync.dependabot_entries(d)
    == [
        ("github-actions", "/"),
        ("pip", "/docs"),
        ("pip", "/python"),
        ("pip", "/requirements"),
        ("pip", "/tools/requirements"),
        ("gomod", "/"),
        ("docker", "/docker/ci-tools"),
        ("npm", "/web"),
    ],
    "dependabot watches github-actions and each manifest's directory, no fixture or vendor",
)
run("init", d, "--kind", "python", "--dual", "")
dep = read(os.path.join(d, ".github", "dependabot.yml"))
check(
    dep.startswith("# Dependabot version updates")
    and "package-ecosystem: npm\n    directory: /web\n" in dep
    and '- "github/codeql-action*"' in dep,
    "init seeds .github/dependabot.yml",
)
write(os.path.join(d, ".github", "dependabot.yml"), "version: 2\nupdates: []\n")
run("apply", d)
check(
    read(os.path.join(d, ".github", "dependabot.yml")) == "version: 2\nupdates: []\n",
    "an existing dependabot.yml is the repository's own",
)
check(org_sync.dependabot_entries(fresh()) == [("github-actions", "/")], "an empty repo: actions")

# the release caller's push gate (#1012): a caller of reusable-release.yml gets
# the org's gate on every commit of the push, adopted from the old head-only
# gate; the rest of the caller (its inputs, vcpkg-ports, its own jobs) and a
# release workflow of the repository's own are never touched
REL = ".github/workflows/release.yml"
HEAD_GATE = (
    "    if: \"${{ github.event_name != 'push' || "
    "startsWith(github.event.head_commit.message, 'chore(release): bump version ') }}\"\n"
)
PUSH_GATE = (
    "    if: \"${{ github.event_name != 'push' || "
    "contains(toJSON(github.event.commits.*.message), 'chore(release): bump version ') }}\"\n"
)
CALLER = (
    "name: Release\non:\n  workflow_dispatch:\n    inputs:\n"
    '      mode:\n        description: "the repository\'s own words"\n'
    "        type: choice\n        options: [dry-run, bump, release-notes]\n"
    "  push:\n    branches: [main]\njobs:\n  release:\n"
    "    # Saves a runner on ordinary pushes; the workflow itself checks the PR.@EXTRA@\n"
    "@GATE@"
    "    permissions: { contents: write }\n"
    "    uses: swarm-routing/.github/.github/workflows/reusable-release.yml@main\n"
    "    with:\n      mode: ${{ inputs.mode }}\n      vcpkg-ports: demo-core   # its own\n"
    "  image:\n    needs: release\n    if: ${{ needs.release.outputs.mode == 'release' }}\n"
    "    uses: swarm-routing/.github/.github/workflows/reusable-ns3-image.yml@main\n"
)


def caller(extra, gate):
    return CALLER.replace("@EXTRA@", extra).replace("@GATE@", gate)


gate_block = "# org-sync:begin release-gate\n" + read(
    os.path.join(ORG, "templates/release/gate.yml")
)
check(PUSH_GATE in gate_block, "release-gate: the template gates on every commit of the push")
dg = fresh()
run("init", dg, "--kind", "data")
os.makedirs(os.path.join(dg, ".github/workflows"), exist_ok=True)
for extra, gate, what in (
    ("", HEAD_GATE, "the head-only gate"),
    (" Any\n    # commit of the push, not only its head (#943).", PUSH_GATE, "a fixed gate"),
):
    old = caller(extra, gate)
    write(os.path.join(dg, REL), old)
    rc, out = run("check", dg)
    check(rc == 1 and "release-gate" in out, f"release-gate: {what} without markers is drift")
    run("apply", dg)
    got = read(os.path.join(dg, REL))
    head, _, tail = old.partition("    # Saves a runner")
    tail = tail.partition(gate)[2]
    check(
        got == head + gate_block + "# org-sync:end release-gate\n" + tail
        and "startsWith" not in got
        and run("check", dg)[0] == 0,
        f"release-gate: apply adopts {what}; the rest of the caller byte for byte, check clean",
    )
edit(dg, REL, "github.event.commits.*.message", "github.event.head_commit.message")
rc, out = run("check", dg)
check(rc == 1 and "release-gate" in out, "release-gate: a hand edit inside the markers is drift")
run("apply", dg)
check(PUSH_GATE in read(os.path.join(dg, REL)), "release-gate: apply restores the org's gate")
# no recognisable gate: a conflict, the file left as it is
odd = caller("", HEAD_GATE).replace("    # Saves a runner", "    # A runner")
write(os.path.join(dg, REL), odd)
rc, out = run("apply", dg)
check(
    rc == 1 and "release-gate" in out and read(os.path.join(dg, REL)) == odd,
    "release-gate: a caller without the recognisable gate is a conflict, left as it is",
)
# a release workflow of the repository's own (AntHocNet's): not a caller, not managed
own_rel = caller("", HEAD_GATE).replace(
    "    uses: swarm-routing/.github/.github/workflows/reusable-release.yml@main\n",
    "    runs-on: ubuntu-24.04   # not reusable-release.yml\n    steps: [{ run: make dist }]\n",
)
write(os.path.join(dg, REL), own_rel)
rc, out = run("plan", dg)
run("apply", dg)
check(
    "release-gate" not in out and read(os.path.join(dg, REL)) == own_rel,
    "release-gate: a release workflow of the repository's own is not managed",
)
named = own_rel.replace("make dist", "echo reusable-release.yml@main")
write(os.path.join(dg, REL), named)
rc, out = run("plan", dg)
check(
    "release-gate" not in out,
    "release-gate: a run: naming reusable-release.yml is no call, not managed",
)
# a folded `if: >-`: its deeper-indented lines are the gate's, never left behind
folded = caller(
    "",
    "    if: >-\n      ${{ github.event_name != 'push' ||\n"
    "          startsWith(github.event.head_commit.message, 'chore(release): bump version ') }}\n",
)
write(os.path.join(dg, REL), folded)
run("apply", dg)
got = read(os.path.join(dg, REL))
check(
    "head_commit" not in got
    and "# org-sync:end release-gate\n    permissions:" in got
    and run("check", dg)[0] == 0,
    "release-gate: a folded if: is adopted whole, the next key right after the block",
)
# --changed-only: an old gate already on the base is the base's drift, a warning
write(os.path.join(dg, REL), caller("", HEAD_GATE))


def gate_commit(msg):
    g = ["git", "-C", dg, "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*g, "add", "-A"], check=True)
    subprocess.run([*g, "commit", "-q", "-m", msg], check=True)
    return subprocess.run(
        ["git", "-C", dg, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()


base = gate_commit("main with a head-only gate")
write(os.path.join(dg, "notes.txt"), "a PR that touches no managed file\n")
gate_commit("the PR")
rc, out = run("check", "--changed-only", base, dg)
check(
    rc == 0 and "::warning title=org-sync::.github/workflows/release.yml#release-gate" in out,
    "release-gate: --changed-only reads the base's caller; its old gate is a warning",
)

# hosts (#260): the key is validated against HOSTS and the module directories,
# and docs/architecture.md's hosts x protocols table is rendered from the keys
dh = fresh()
run("init", dh, "--kind", "protocol", "--dual", "core/")
cfg_h = read(os.path.join(dh, ".github/org-sync.toml"))
check(
    '# hosts = ["ns3"]' in cfg_h and run("check", dh)[0] == 0,
    "init --kind protocol without ns3/: a commented hosts default, and check passes",
)
dh2 = fresh()
os.makedirs(os.path.join(dh2, "ns3"))
run("init", dh2, "--kind", "protocol", "--dual", "core/")
check(
    '\nhosts = ["ns3"]\n' in read(os.path.join(dh2, ".github/org-sync.toml"))
    and run("check", dh2)[0] == 0,
    'init --kind protocol with ns3/: hosts = ["ns3"], and check passes',
)


def refused_with(d, text):
    try:
        return text in str(run("check", d))
    except SystemExit as e:
        return text in str(e.code)


edit(dh2, ".github/org-sync.toml", 'hosts = ["ns3"]', 'hosts = ["ns3", "omnet"]')
err_h = io.StringIO()
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err_h):
    rc_h = org_sync.main(["check", dh2])
check(
    rc_h == 1
    and "hosts lists omnet, but the repository has no omnet/ module directory" in err_h.getvalue(),
    "check: a listed host without its module directory is refused",
)
# only check reads the tree for it: plan, and the base's or a pin's config that
# --changed-only and --reseed-untouched load in a tree without the directories
check(run("plan", dh2)[0] == 0, "plan: the host directories are check's, not load_config's")
edit(dh2, ".github/org-sync.toml", 'hosts = ["ns3", "omnet"]', 'hosts = ["ns3"]')


# the base declares hosts = ["ns3"] with ns3/ tracked and already drifts; an
# unrelated PR passes, the base's drift a warning (base_drift loads the base's
# config in a tree without ns3/, so the directory check must not be there)
def host_commit(msg):
    g = ["git", "-C", dh2, "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*g, "add", "-A"], check=True)
    subprocess.run([*g, "commit", "-q", "-m", msg], check=True)
    return subprocess.run(
        ["git", "-C", dh2, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()


write(os.path.join(dh2, "ns3/x.cc"), "\n")
host_commit("init with ns3/")
edit(dh2, "AGENTS.md", "1. **Licensing per directory", "1. **Licensing (an older template)")
base_h = host_commit("main before the template change")
write(os.path.join(dh2, "notes.txt"), "unrelated\n")
host_commit("an unrelated PR")
rc, out = run("check", "--changed-only", base_h, dh2)
check(
    rc == 0 and f"{WARN}AGENTS.md#org-rules: update" in out and "drift     " not in out,
    "--changed-only with hosts on the base: an unrelated PR passes, the base's drift a warning",
)
cfg_p = os.path.join(dh2, ".github/org-sync.toml")
for bad in ('["ns-3"]', '"ns3"', '["ns3", "ns3"]'):
    write(cfg_p, re.sub(r"(?m)^hosts = .*$", lambda _: "hosts = " + bad, read(cfg_p)))
    check(
        refused_with(dh2, "hosts must be a list of distinct host names"),
        f"hosts = {bad} is refused",
    )

dt = tempfile.mkdtemp()
os.makedirs(os.path.join(dt, "docs"))
arch = os.path.join(dt, "docs/architecture.md")
write(
    arch,
    "# arch\n\nIntro.\n\n<!-- org-sync:begin hosts -->\n<!-- org-sync:end hosts -->\n\nRest.\n",
)
cdir = tempfile.mkdtemp()
write(os.path.join(cdir, "ARA.toml"), 'kind = "protocol"\nhosts = ["ns3"]\n')
write(os.path.join(cdir, "AntHocNet.toml"), 'kind = "protocol"\nhosts = ["ns3", "routingd"]\n')
write(os.path.join(cdir, "POSANT.toml"), 'kind = "protocol"\n')
write(os.path.join(cdir, "swarm-routingd.toml"), 'kind = "c-cpp"\nhosts = []\n')
write(os.path.join(cdir, "settings-only.toml"), '[settings]\ndescription = "x"\n')
data_h = os.path.join(cdir, "repos.json")
write(
    data_h,
    '{"org": "swarm-routing", "repos": [{"name": "ARA"}, {"name": "POSANT"}, {"name": "AntHocNet"},'
    ' {"name": "swarm-routingd"}, {"name": "settings-only"}, {"name": "no-config"}]}',
)
hargs = ("hosts", dt, "--data", data_h, "--configs", cdir)
rc, out = run(*hargs, "--check")
check(
    rc == 1 and "stale" in out and "Intro" in read(arch), "hosts --check: an empty table is stale"
)
rc, out = run(*hargs)
got = read(arch)
want = (
    "| Protocol | ns-3 | Linux (swarm-routingd) | OMNeT++/INET |\n|---|---|---|---|\n"
    "| [AntHocNet](https://github.com/swarm-routing/AntHocNet) | yes | yes | — |\n"
    "| [ARA](https://github.com/swarm-routing/ARA) | yes | — | — |\n"
    "| [POSANT](https://github.com/swarm-routing/POSANT) | ? | ? | ? |\n"
)
check(
    rc == 0
    and "rewritten (3 protocols)" in out
    and want in got
    and "declares no `hosts` yet" in got
    and "swarm-routingd)" in got
    and "[swarm-routingd]" not in got
    and got.startswith("# arch\n\nIntro.\n\n<!-- org-sync:begin hosts -->\n<!-- Generated")
    and got.endswith("<!-- org-sync:end hosts -->\n\nRest.\n"),
    "hosts renders the protocols by name, a row per protocol, ? where undeclared, the rest kept",
)
check(run(*hargs, "--check")[0] == 0, "hosts --check: the render is up to date")
write(os.path.join(cdir, "POSANT.toml"), 'kind = "protocol"\nhosts = ["ns3"]\n')
check(run(*hargs, "--check")[0] == 1, "hosts --check: a changed key makes the table stale")
write(os.path.join(cdir, "POSANT.toml"), 'kind = "protocol"\nhosts = ["sim"]\n')
try:
    bad_key = "POSANT's .github/org-sync.toml: hosts must be" in str(run(*hargs, "--check"))
except SystemExit as e:
    bad_key = "POSANT's .github/org-sync.toml: hosts must be" in str(e.code)
check(bad_key, "hosts: an invalid key in a repository stops the render, naming it")
write(os.path.join(cdir, "POSANT.toml"), 'kind = "protocol"\n')
for bad in ("../x", "--jq"):
    write(data_h, '{"repos": [{"name": "%s"}]}' % bad)
    try:
        refused = "is not a repository name" in str(run(*hargs, "--check"))
    except SystemExit as e:
        refused = "is not a repository name" in str(e.code)
    check(refused, f"hosts: a listed name {bad!r} is refused, never a path or an option")
write(arch, "# arch\n")
check(run(*hargs)[0] == 1, "hosts: no markers, exit 1")
real = read(os.path.join(ORG, "docs/architecture.md"))
check(
    "<!-- org-sync:begin hosts -->" in real and "<!-- org-sync:end hosts -->" in real,
    "docs/architecture.md carries the hosts section's markers",
)

print("org-sync self-test: OK")
