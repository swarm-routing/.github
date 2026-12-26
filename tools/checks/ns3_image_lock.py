#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""The org's one simulator pin: `ns3-image.lock`, written from the registry and
the harness's release, never typed (swarm-routing/.github#1206, epic #1205;
maintainer decision 2026-12-08, swarm-routing/.github#1197).

Every registered or published campaign of every protocol runs on one
`ghcr.io/swarm-routing/ns3-dev` image and one routing-bench commit. The lock
(`KEY=VALUE`, `#` comments, at the root of swarm-routing/.github) names them:

    NS3_VERSION=3.49                       the ns-3 release of the image
    NS3_IMAGE_REPO=ghcr.io/swarm-routing/ns3-dev
    NS3_IMAGE_PATCHES=none                 the sim-tools NS3-NNN patches the image
                                           carries (comma-separated), from its
                                           io.github.swarm-routing.ns3.patches label
    IMAGE_<PROFILE>_DIGEST=sha256:<64 hex> the image index `<ns3>-<profile>` names:
    IMAGE_<PROFILE>_REVISION=<40 hex>      the sim-containers commit that built it
                                           (PROFILE: OPTIMIZED for campaigns, DEBUG
                                           and SANITIZED for CI)
    IMAGE_<PROFILE>_TAG=<tag>              the immutable tag that names the digest:
                                           <ns3>-<profile>-<sha7>, or a rebuild's
                                           ...-<sha7>-r<run id>-<attempt>
                                           (swarm-routing/sim-containers#364). A lock
                                           written before the key has none of the three;
                                           readers take it when present
    ROUTING_BENCH_REPO=swarm-routing/sim-tools
    ROUTING_BENCH_TAG=vX.Y.Z               the sim-tools release the harness is
    ROUTING_BENCH_COMMIT=<40 hex>          (the commit the tag names; the release
    ROUTING_BENCH_VERSION=X.Y.Z             carries the NS3-001 guard, v1.1.3 on)
    ROUTING_BENCH_BUILD_COMMIT=<40 hex>    the commit the cells build: the release's
                                           commit, or a later commit of the repository
                                           until a release carries it

`render` writes a lock from the registry (anonymous ghcr.io token) and the
repository's tags (`git ls-remote`), every value read, never typed; an image whose
digest no immutable tag names is refused, by `bump` too. `verify`
checks a lock against them: each digest is served by the registry and its image
labels (profile, ns-3 version, revision, patches) agree with the lock, its
immutable tag, when the lock has one, still names it, the harness tag
names the commit, the release is one with the guard, and the build commit is the
release's or a descendant of it (the GitHub compare API). A tag that now names
another digest, or a newer harness release, is reported as `newer:` (`--stale
ignore|warn|fail`, default warn: a stale lock is the next bump's work, not a
finding). `latest` prints what `bump` would change. `bump` moves the lock to
what the registry and the repository say now (`--ns3 VERSION|latest` also moves
the ns-3 version); the build commit follows the release once the release carries
it, and a release that neither carries it nor descends from it is held. Nothing
here reads a secret: GH_TOKEN/GITHUB_TOKEN, when set, only raises the compare
API's rate limit. Stdlib only; one summary line per result (AntHocNet ADR-0014).
This is a Python tool beside release_lock.py and check-swarm-core-pin.py, which
org-bot and the reusable pin check run on the runner today; ADR-0002's gradual
migration (#531) takes the three together.

Usage:
  ns3_image_lock.py show LOCK
  ns3_image_lock.py verify LOCK [--stale ignore|warn|fail]
  ns3_image_lock.py latest LOCK [--ns3 VERSION|latest]
  ns3_image_lock.py bump LOCK [--ns3 VERSION|latest] [--build-commit SHA] [--write]
  ns3_image_lock.py render [--ns3 VERSION|latest] [--tag vX.Y.Z] [--build-commit SHA] [--write LOCK]
  ns3_image_lock.py --self-test

`--registry` (default https://ghcr.io), `--api` (default https://api.github.com)
and `--base` (default https://github.com, where `<base>/<repo>.git` lives) are
only ever those, or a local test server; the self-test passes one.
"""

from __future__ import annotations

import argparse
import hashlib
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

REGISTRY = "https://ghcr.io"
API = "https://api.github.com"
GITHUB = "https://github.com"
IMAGE_REPO = "ghcr.io/swarm-routing/ns3-dev"
IMAGE = "swarm-routing/ns3-dev"  # the registry's repository path
HARNESS_REPO = "swarm-routing/sim-tools"
PROFILES = ("optimized", "debug", "sanitized")
# the first sim-tools release with the NS3-001 AODV livelock guard
# (swarm-routing/sim-tools#322; maintainer decision 2026-12-08, #1197)
GUARD_SINCE = "v1.1.3"
HEX40 = re.compile(r"^[0-9a-f]{40}$")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
SEMVER = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
NS3_VERSION = re.compile(r"^\d+\.\d+$")
PATCHES = re.compile(r"^(none|NS3-\d{3,}(,NS3-\d{3,})*)$")
LABEL_PROFILE = "io.github.swarm-routing.ns3.profile"
LABEL_PATCHES = "io.github.swarm-routing.ns3.patches"
LABEL_VERSION = "org.opencontainers.image.version"
LABEL_REVISION = "org.opencontainers.image.revision"
ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)
KEYS = (
    ["NS3_VERSION", "NS3_IMAGE_REPO", "NS3_IMAGE_PATCHES"]
    + [f"IMAGE_{p.upper()}_{f}" for p in PROFILES for f in ("DIGEST", "REVISION")]
    + [f"ROUTING_BENCH_{f}" for f in ("REPO", "TAG", "COMMIT", "VERSION", "BUILD_COMMIT")]
)
# optional as a group: a lock written before them has none (sim-containers#364)
TAG_KEYS = [f"IMAGE_{p.upper()}_TAG" for p in PROFILES]
HEADER = """\
# The org's one simulator pin (swarm-routing/.github#1206, epic #1205; maintainer
# decision 2026-12-08, #1197): every registered or published campaign of every
# protocol runs on this ns3-dev image and this routing-bench commit. Written by
# tools/checks/ns3_image_lock.py from the registry and the harness's release,
# never typed; moved by `bump` in a PR. IMAGE_OPTIMIZED_DIGEST is the campaigns'
# image, DEBUG and SANITIZED are CI's. ROUTING_BENCH_BUILD_COMMIT is the commit
# the cells build: the release's, or a later one until a release carries it.
"""
MAX_TRIES = 3
MAX_TAG_PAGES = 50  # of 1000 tags each
MAX_RELEASES = 100  # the harness's releases read for the newest published one (one page)


class LockError(Exception):
    pass


def lock_keys(values):
    """The keys a lock with `values` is written with, each image's tag after its revision."""
    out = []
    for k in KEYS:
        out.append(k)
        tag = k.removesuffix("_REVISION") + "_TAG"
        if k.endswith("_REVISION") and tag in values:
            out.append(tag)
    return out


def tag_pattern(ns3, profile, revision):
    """The immutable tags an image of `revision` can have."""
    stem = re.escape(f"{ns3}-{profile}-{revision[:7]}")
    return re.compile(rf"{stem}(?:-r(\d+)-(\d+))?")


# --- the lock ----------------------------------------------------------------


def parse_text(text, name="lock"):
    """The lock's {key: value}; LockError names what is wrong."""
    values = {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not key or not value:
            raise LockError(f"{name}:{n}: not KEY=VALUE: {raw!r}")
        if key not in KEYS and key not in TAG_KEYS:
            raise LockError(f"{name}:{n}: unknown key {key}")
        if key in values:
            raise LockError(f"{name}:{n}: {key} given twice")
        values[key] = value
    missing = [k for k in KEYS if k not in values]
    if any(k in values for k in TAG_KEYS):
        missing += [k for k in TAG_KEYS if k not in values]
    if missing:
        raise LockError(f"{name}: missing {', '.join(missing)}")
    if not NS3_VERSION.match(values["NS3_VERSION"]):
        raise LockError(f"{name}: NS3_VERSION {values['NS3_VERSION']} is not X.Y")
    if values["NS3_IMAGE_REPO"] != IMAGE_REPO:
        raise LockError(f"{name}: NS3_IMAGE_REPO is not {IMAGE_REPO}")
    if not PATCHES.match(values["NS3_IMAGE_PATCHES"]):
        raise LockError(f"{name}: NS3_IMAGE_PATCHES is `none` or NS3-NNN,NS3-NNN")
    for p in PROFILES:
        d, r = (values[f"IMAGE_{p.upper()}_{f}"] for f in ("DIGEST", "REVISION"))
        if not DIGEST.match(d):
            raise LockError(f"{name}: IMAGE_{p.upper()}_DIGEST is not sha256:<64 hex>")
        if not HEX40.match(r):
            raise LockError(f"{name}: IMAGE_{p.upper()}_REVISION is not a 40-character commit")
        t = values.get(f"IMAGE_{p.upper()}_TAG")
        if t and not tag_pattern(values["NS3_VERSION"], p, r).fullmatch(t):
            raise LockError(
                f"{name}: IMAGE_{p.upper()}_TAG {t} is not "
                f"{values['NS3_VERSION']}-{p}-{r[:7]}[-r<run id>-<attempt>]"
            )
    if values["ROUTING_BENCH_REPO"] != HARNESS_REPO:
        raise LockError(f"{name}: ROUTING_BENCH_REPO is not {HARNESS_REPO}")
    tag, version = values["ROUTING_BENCH_TAG"], values["ROUTING_BENCH_VERSION"]
    if not SEMVER.match(tag):
        raise LockError(f"{name}: ROUTING_BENCH_TAG {tag} is not vX.Y.Z")
    if tag != f"v{version}":
        raise LockError(f"{name}: ROUTING_BENCH_VERSION {version} is not the tag's ({tag})")
    if version_key(tag) < version_key(GUARD_SINCE):
        raise LockError(
            f"{name}: ROUTING_BENCH_TAG {tag} predates the NS3-001 guard ({GUARD_SINCE})"
        )
    for k in ("ROUTING_BENCH_COMMIT", "ROUTING_BENCH_BUILD_COMMIT"):
        if not HEX40.match(values[k]):
            raise LockError(f"{name}: {k} is not a 40-character commit")
    return values


def text_of(values, header=HEADER):
    return header + "\n".join(f"{k}={values[k]}" for k in lock_keys(values)) + "\n"


def lock_path(path):
    """The real path of a lock below the current directory (a relative path only)."""
    here = os.path.realpath(os.getcwd())
    full = os.path.realpath(os.path.join(here, path))
    if os.path.isabs(path) or not full.startswith(here + os.sep):
        raise LockError(f"{path}: give the lock as a path below the current directory")
    return full


def read(path):
    full = lock_path(path)
    with open(full, encoding="utf-8") as f:
        text = f.read()
    return text, parse_text(text, os.path.basename(full))


def header_of(text):
    """The lock's leading comment block, kept by `bump`."""
    out = []
    for line in text.splitlines(keepends=True):
        if line.strip() and not line.lstrip().startswith("#"):
            break
        out.append(line)
    return "".join(out).rstrip("\n") + "\n" if out else HEADER


def version_key(tag):
    m = SEMVER.match(tag)
    return tuple(int(x) for x in m.groups()) if m else None


# --- the network: a registry, git, the compare API ---------------------------


class _NoCrossHostAuth(urllib.request.HTTPRedirectHandler):
    """The registry hands blobs to another host: the token stays behind."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if (
            new is not None
            and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc
        ):
            new.headers.pop("Authorization", None)
            new.unredirected_hdrs.pop("Authorization", None)
        return new


def checked(base, default, what):
    """`default`, or a 127.0.0.1 test server (the self-test); nothing else is read from."""
    base = base.rstrip("/")
    if (
        base != default
        and not base.startswith("http://127.0.0.1:")
        and not (what == "--base" and base.startswith("file:///"))
    ):
        raise LockError(f"{what} {base}: only {default} or a local test server")
    return base


def fetch(url, headers=None):
    """(status headers, body); LockError after MAX_TRIES for a server or network error."""
    last = ""
    for _ in range(MAX_TRIES):
        req = urllib.request.Request(url, headers=headers or {})
        try:
            with urllib.request.build_opener(_NoCrossHostAuth).open(req, timeout=60) as r:
                return dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise LockError(f"{url}: HTTP {e.code}") from None
            last = f"HTTP {e.code}"
        except (urllib.error.URLError, OSError) as e:
            last = str(e)
    raise LockError(f"{url}: {last}")


class Registry:
    def __init__(self, base=REGISTRY):
        self.base = checked(base, REGISTRY, "--registry")
        self.token = None

    def get(self, path, accept=None):
        if self.token is None:
            scope = urllib.parse.quote(f"repository:{IMAGE}:pull")
            _, body = fetch(f"{self.base}/token?service=ghcr.io&scope={scope}")
            self.token = json.loads(body).get("token") or ""
            if not self.token:
                raise LockError(f"{self.base}: no anonymous token for {IMAGE}")
        headers = {"Authorization": f"Bearer {self.token}"}
        if accept:
            headers["Accept"] = accept
        return fetch(f"{self.base}/v2/{IMAGE}/{path}", headers)

    def image(self, ref):
        """{digest, profile, version, revision, patches} of the image `ref` (a tag or a
        digest) names: the digest of its index, the labels of its linux/amd64 image."""
        _, body = self.get(f"manifests/{ref}", ACCEPT)
        digest = "sha256:" + hashlib.sha256(body).hexdigest()
        if ref.startswith("sha256:") and ref != digest:
            raise LockError(f"{IMAGE}@{ref}: the registry served {digest}")
        doc = json.loads(body)
        if doc.get("manifests"):
            amd = [
                m
                for m in doc["manifests"]
                if (m.get("platform") or {}).get("os") == "linux"
                and (m.get("platform") or {}).get("architecture") == "amd64"
            ]
            if not amd:
                raise LockError(f"{IMAGE}:{ref}: no linux/amd64 image")
            _, body = self.get(f"manifests/{amd[0]['digest']}", ACCEPT)
            doc = json.loads(body)
        cfg = (doc.get("config") or {}).get("digest")
        if not cfg:
            raise LockError(f"{IMAGE}:{ref}: no image config")
        _, blob = self.get(f"blobs/{cfg}")
        labels = (json.loads(blob).get("config") or {}).get("Labels") or {}
        return {
            "digest": digest,
            "profile": labels.get(LABEL_PROFILE, ""),
            "version": labels.get(LABEL_VERSION, ""),
            "revision": labels.get(LABEL_REVISION, ""),
            "patches": labels.get(LABEL_PATCHES, ""),
        }

    def digest(self, tag):
        """The digest `tag` names."""
        _, body = self.get(f"manifests/{tag}", ACCEPT)
        return "sha256:" + hashlib.sha256(body).hexdigest()

    def tag_names(self):
        """Every tag of the repository; the list comes in pages, by the Link header."""
        out, last = [], ""
        for _ in range(MAX_TAG_PAGES):
            after = f"&last={urllib.parse.quote(last)}" if last else ""
            headers, body = self.get(f"tags/list?n=1000{after}")
            page = json.loads(body).get("tags") or []
            out += page
            link = next((v for k, v in headers.items() if k.lower() == "link"), "")
            if 'rel="next"' not in link or not page:
                return out
            last = page[-1]
        raise LockError(f"{IMAGE}: more than {MAX_TAG_PAGES} pages of tags")

    def immutable_tag(self, names, ns3, profile, info):
        """The immutable tag in `names` that names the image `info`: the commit's own, else
        its earliest rebuild's; LockError when none does."""
        pattern = tag_pattern(ns3, profile, info["revision"])
        found = [m for m in map(pattern.fullmatch, names) if m]
        for m in sorted(found, key=lambda m: (int(m[1] or 0), int(m[2] or 0))):
            if self.digest(m[0]) == info["digest"]:
                return m[0]
        raise LockError(
            f"{IMAGE}:{ns3}-{profile}: no immutable tag ({ns3}-{profile}-"
            f"{info['revision'][:7]}[-r<run id>-<attempt>]) names {info['digest']}"
        )


def tags(base, repo):
    """{tag: commit}, annotated tags peeled (git ls-remote)."""
    url = f"{checked(base, GITHUB, '--base')}/{repo}.git"
    r = subprocess.run(["git", "ls-remote", "--tags", "--", url], capture_output=True, text=True)
    if r.returncode:
        raise LockError(f"git ls-remote {url}: {r.stderr.strip()}")
    out, peeled = {}, {}
    for line in r.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.startswith("refs/tags/"):
            name = ref[len("refs/tags/") :]
            (peeled if name.endswith("^{}") else out)[name.removesuffix("^{}")] = sha
    out.update(peeled)
    return out


def github_headers():
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def published(api, tag):
    """True when the harness repository has a published (not draft) release for `tag`: the
    release workflow pushes the tag before it creates the release, so a tag alone may be
    a release that failed half-way."""
    headers = github_headers() if api == API else {"Accept": "application/vnd.github+json"}
    try:
        _, body = fetch(f"{api}/repos/{HARNESS_REPO}/releases/tags/{tag}", headers)
    except LockError as e:
        if "HTTP 404" in str(e):
            return False
        raise
    return not json.loads(body).get("draft", False)


def published_tags(api):
    """The tags of the harness repository's published (not draft) releases, the newest
    MAX_RELEASES of them: the bound is on releases, so tags with no release (pushed by a
    release job that failed half-way) never hide a published one."""
    headers = github_headers() if api == API else {"Accept": "application/vnd.github+json"}
    _, body = fetch(f"{api}/repos/{HARNESS_REPO}/releases?per_page={MAX_RELEASES}", headers)
    return {r["tag_name"] for r in json.loads(body) if not r.get("draft") and r.get("tag_name")}


def newest_release(base, api):
    """(tag, commit) of the highest published vX.Y.Z release of the harness repository, at
    or past the guard: a tag that has a published release and that git also lists."""
    found = tags(base, HARNESS_REPO)
    released = published_tags(api)
    good = [
        t
        for t in found
        if t in released and version_key(t) and version_key(t) >= version_key(GUARD_SINCE)
    ]
    if not good:
        raise LockError(f"{HARNESS_REPO} has no published release from {GUARD_SINCE} on")
    tag = max(good, key=version_key)
    return tag, found[tag]


def carries(api, older, newer):
    """True when commit `newer` is `older` or has it in its history (the compare API)."""
    if older == newer:
        return True
    headers = github_headers() if api == API else {"Accept": "application/vnd.github+json"}
    _, body = fetch(f"{api}/repos/{HARNESS_REPO}/compare/{older}...{newer}", headers)
    return json.loads(body).get("status") in ("ahead", "identical")


# --- render, verify, bump ----------------------------------------------------


def ns3_version(reg, want):
    """The ns-3 version asked for: itself, or `latest` (what `latest-optimized` is)."""
    if want == "latest":
        return reg.image("latest-optimized")["version"]
    return want


def image_values(reg, ns3):
    """{key: value} of the three profiles at `ns3`, read from the registry."""
    out, patches = {"NS3_VERSION": ns3, "NS3_IMAGE_REPO": IMAGE_REPO}, set()
    names = reg.tag_names()
    for p in PROFILES:
        info = reg.image(f"{ns3}-{p}")
        for want, got, what in (
            (p, info["profile"], "profile"),
            (ns3, info["version"], "ns-3 version"),
        ):
            if got != want:
                raise LockError(f"{IMAGE}:{ns3}-{p}: its {what} label is {got!r}, not {want!r}")
        out[f"IMAGE_{p.upper()}_DIGEST"] = info["digest"]
        if not HEX40.match(info["revision"]):
            raise LockError(
                f"{IMAGE}:{ns3}-{p}: IMAGE_{p.upper()}_REVISION, its revision label, "
                f"is {info['revision']!r}, not a 40-character commit"
            )
        out[f"IMAGE_{p.upper()}_REVISION"] = info["revision"]
        out[f"IMAGE_{p.upper()}_TAG"] = reg.immutable_tag(names, ns3, p, info)
        patches.add(info["patches"] or "none")
    if len(patches) != 1:
        raise LockError(f"{IMAGE}:{ns3}-*: the profiles carry different patches: {sorted(patches)}")
    out["NS3_IMAGE_PATCHES"] = patches.pop()
    return out


def render(reg, base, api, ns3="latest", tag=None, build=None):
    """The lock's values: the images from the registry, the harness release (the
    newest, or `tag`) from git, the build commit the release's unless `build`."""
    ns3 = ns3_version(reg, ns3)
    values = image_values(reg, ns3)
    found = tags(base, HARNESS_REPO)
    if tag is None:
        tag, commit = newest_release(base, api)
    else:
        if not version_key(tag) or version_key(tag) < version_key(GUARD_SINCE):
            raise LockError(f"{tag}: a release from {GUARD_SINCE} on (the NS3-001 guard)")
        commit = found.get(tag)
        if commit is None:
            raise LockError(f"{HARNESS_REPO} has no tag {tag}")
        if not published(api, tag):
            raise LockError(f"{HARNESS_REPO} {tag} is a tag with no published release")
    build = build or commit
    if not carries(api, commit, build):
        raise LockError(f"build commit {build} is not {tag}'s commit or a descendant of it")
    values.update(
        ROUTING_BENCH_REPO=HARNESS_REPO,
        ROUTING_BENCH_TAG=tag,
        ROUTING_BENCH_COMMIT=commit,
        ROUTING_BENCH_VERSION=tag[1:],
        ROUTING_BENCH_BUILD_COMMIT=build,
    )
    return values


def verify(values, reg, base, api):
    """(problems, newer): the lock against the registry and the repository; `newer`
    lists what a bump would move."""
    problems, newer = [], []
    ns3 = values["NS3_VERSION"]
    for p in PROFILES:
        up = p.upper()
        digest, rev = values[f"IMAGE_{up}_DIGEST"], values[f"IMAGE_{up}_REVISION"]
        try:
            info = reg.image(digest)
        except LockError as e:
            problems.append(f"IMAGE_{up}_DIGEST: {e}")
            continue
        for key, want, got in (
            ("profile", p, info["profile"]),
            ("ns-3 version", ns3, info["version"]),
            ("revision", rev, info["revision"]),
            ("patches", values["NS3_IMAGE_PATCHES"], info["patches"] or "none"),
        ):
            if want != got:
                problems.append(
                    f"IMAGE_{up}_DIGEST: the image's {key} label is {got!r}, the lock says {want!r}"
                )
        pin = values.get(f"IMAGE_{up}_TAG")
        if pin:
            try:
                named = reg.digest(pin)
            except LockError as e:
                problems.append(f"IMAGE_{up}_TAG: {e}")
            else:
                if named != digest:
                    problems.append(f"IMAGE_{up}_TAG {pin} names {named}, the lock says {digest}")
        try:
            now = reg.image(f"{ns3}-{p}")["digest"]
        except LockError as e:
            problems.append(f"{ns3}-{p}: {e}")
        else:
            if now != digest:
                newer.append(f"{IMAGE}:{ns3}-{p} now names {now}, the lock says {digest}")
    tag, commit, build = (values[f"ROUTING_BENCH_{k}"] for k in ("TAG", "COMMIT", "BUILD_COMMIT"))
    named = tags(base, HARNESS_REPO).get(tag)
    if named is None:
        problems.append(f"{HARNESS_REPO} has no tag {tag}")
    elif named != commit:
        problems.append(f"{HARNESS_REPO} tag {tag} names {named}, the lock says {commit}")
    try:
        if not carries(api, commit, build):
            problems.append(
                f"ROUTING_BENCH_BUILD_COMMIT {build} is not {tag}'s commit or a descendant"
            )
    except LockError as e:
        problems.append(f"ROUTING_BENCH_BUILD_COMMIT: {e}")
    top, _ = newest_release(base, api)
    if version_key(top) > version_key(tag):
        newer.append(f"{HARNESS_REPO} release {top} is out, the lock says {tag}")
    return problems, newer


def bump(values, reg, base, api, ns3=None, build=None):
    """(new values, notes): the lock moved to what the registry and the repository say
    now. The build commit follows a release that carries it; a release that neither
    carries it nor descends from it is held (the lock stays one that verifies)."""
    new = dict(values)
    notes = []
    want = ns3 or values["NS3_VERSION"]
    new.update(image_values(reg, ns3_version(reg, want)))
    tag, commit = newest_release(base, api)
    cur_tag, cur_commit, cur_build = (
        values[f"ROUTING_BENCH_{k}"] for k in ("TAG", "COMMIT", "BUILD_COMMIT")
    )
    build = build or cur_build
    if build != cur_build and not carries(api, cur_commit, build):
        raise LockError(f"build commit {build} is not {cur_tag}'s commit or a descendant")
    if version_key(tag) > version_key(cur_tag):
        if carries(api, build, commit):  # the release has the build commit: follow it
            new.update(ROUTING_BENCH_TAG=tag, ROUTING_BENCH_COMMIT=commit)
            new.update(ROUTING_BENCH_VERSION=tag[1:], ROUTING_BENCH_BUILD_COMMIT=commit)
        elif carries(api, commit, build):  # the build commit is past it: it stays
            new.update(ROUTING_BENCH_TAG=tag, ROUTING_BENCH_COMMIT=commit)
            new.update(ROUTING_BENCH_VERSION=tag[1:], ROUTING_BENCH_BUILD_COMMIT=build)
        else:
            notes.append(f"ns3-image: held, {tag} neither carries {build[:7]} nor descends from it")
            new["ROUTING_BENCH_BUILD_COMMIT"] = build
    elif build != cur_build:
        new["ROUTING_BENCH_BUILD_COMMIT"] = build
    for k in lock_keys(new):
        if new[k] != values.get(k):
            notes.append(f"ns3-image: {k} {values.get(k, '(none)')} -> {new[k]}")
    return new, notes


# --- the command line ---------------------------------------------------------


def run(argv):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--self-test", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    for name in ("show", "verify", "latest", "bump", "render"):
        s = sub.add_parser(name)
        if name != "render":
            s.add_argument("lock")
        s.add_argument("--registry", default=REGISTRY)
        s.add_argument("--api", default=API)
        s.add_argument("--base", default=GITHUB)
        if name in ("latest", "bump", "render"):
            s.add_argument("--ns3", default=None, metavar="VERSION|latest")
        if name in ("bump", "render"):
            s.add_argument("--build-commit", default=None)
        if name == "bump":
            s.add_argument("--write", action="store_true")
        if name == "render":
            s.add_argument("--tag", default=None)
            s.add_argument("--write", default=None, metavar="LOCK")
        if name == "verify":
            s.add_argument("--stale", choices=("ignore", "warn", "fail"), default="warn")
    args = p.parse_args(argv)
    if args.self_test:
        return self_test()
    if not args.cmd:
        p.error("a command is required")
    if getattr(args, "build_commit", None) and not HEX40.match(args.build_commit):
        raise LockError("--build-commit: a 40-character commit")
    if getattr(args, "tag", None) and not SEMVER.match(args.tag):
        raise LockError("--tag: vX.Y.Z")
    reg = Registry(args.registry)
    api = checked(args.api, API, "--api")
    base = checked(args.base, GITHUB, "--base")
    if args.cmd == "render":
        values = render(reg, base, api, args.ns3 or "latest", args.tag, args.build_commit)
        text = text_of(values)
        parse_text(text, "rendered lock")
        if args.write:
            with open(lock_path(args.write), "w", encoding="utf-8") as f:
                f.write(text)
            print(
                f"ns3-image: wrote {args.write}: ns-3 {values['NS3_VERSION']}, "
                f"{values['ROUTING_BENCH_TAG']} build {values['ROUTING_BENCH_BUILD_COMMIT'][:7]}"
            )
        else:
            sys.stdout.write(text)
        return 0
    text, values = read(args.lock)
    if args.cmd == "show":
        sys.stdout.write(text)
        return 0
    if args.cmd == "verify":
        problems, newer = verify(values, reg, base, api)
        for line in problems:
            print(f"ns3-image: {line}")
        for line in newer if args.stale != "ignore" else []:
            print(f"ns3-image: newer: {line}")
        if problems or (newer and args.stale == "fail"):
            print(f"ns3-image: {args.lock} FAILS ({len(problems)} problems, {len(newer)} newer)")
            return 1
        print(
            f"ns3-image: {args.lock} verifies: ns-3 {values['NS3_VERSION']}, "
            f"{values['ROUTING_BENCH_TAG']}, build {values['ROUTING_BENCH_BUILD_COMMIT'][:7]}"
            + (f"; {len(newer)} newer" if newer else "")
        )
        return 0
    new, notes = bump(values, reg, base, api, args.ns3, getattr(args, "build_commit", None))
    for line in notes:
        print(line)
    moved = [k for k in lock_keys(new) if new[k] != values.get(k)]
    if not moved:
        print(f"ns3-image: {args.lock} is current")
        return 0
    # the candidate must parse before the lock is opened for writing, as `render` does
    out = text_of(new, header_of(text))
    parse_text(out, f"the bumped {args.lock}")
    if args.cmd == "bump" and args.write:
        with open(lock_path(args.lock), "w", encoding="utf-8") as f:
            f.write(out)
        print(f"ns3-image: wrote {args.lock}")
    else:
        print(f"ns3-image: {args.lock} would move {len(moved)} values (bump --write)")
    return 0


# --- self-test: a fake registry, a fake compare API, a local git repository ---


class FakeRegistry:
    """ghcr.io's anonymous token and manifest/blob endpoints, and GitHub's compare API,
    on 127.0.0.1; the content is a dict the test changes."""

    def __init__(self):
        self.objects = {}  # path -> bytes
        self.tags = {}  # (tag) -> index digest
        self.order = {}  # commit -> its history position, for compare
        self.status = {}  # (older, newer) -> a compare status that overrides the order
        self.unpublished = (
            set()
        )  # tags with no published release (a tag the release job pushed first)
        self.git_dir = None  # the harness fixture, whose tags the release list names
        self.hits = []
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                fake.hits.append(self.path)
                path = urllib.parse.urlsplit(self.path).path
                body = link = None
                if path == "/token":
                    body = json.dumps({"token": "anon"}).encode()
                elif path.startswith(f"/v2/{IMAGE}/"):
                    if self.headers.get("Authorization") != "Bearer anon":
                        self.send_response(401)
                        self.end_headers()
                        return
                    rest = path[len(f"/v2/{IMAGE}/") :]
                    kind, _, ref = rest.partition("/")
                    if kind == "manifests" and ref in fake.tags:
                        ref = fake.tags[ref]
                    body = fake.objects.get(f"{kind}/{ref}")
                    if rest == "tags/list":  # two tags a page, whatever `n` asks for
                        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                        names = list(fake.tags)
                        at = names.index(query["last"][0]) + 1 if "last" in query else 0
                        body = json.dumps({"tags": names[at : at + 2]}).encode()
                        if at + 2 < len(names):
                            link = f'</v2/{IMAGE}/tags/list?last={names[at + 1]}&n=2>; rel="next"'
                elif path == f"/repos/{HARNESS_REPO}/releases" and fake.git_dir:
                    # every tag of the fixture repository has a release, but the unpublished
                    listed = subprocess.run(
                        ["git", "tag", "-l"],
                        cwd=fake.git_dir,
                        capture_output=True,
                        text=True,
                        check=True,
                    ).stdout.split()
                    body = json.dumps(
                        [
                            {"tag_name": t, "draft": False}
                            for t in listed
                            if t not in fake.unpublished
                        ]
                    ).encode()
                elif path.startswith(f"/repos/{HARNESS_REPO}/releases/tags/"):
                    tag = path.rsplit("/", 1)[1]
                    if tag not in fake.unpublished:
                        body = json.dumps({"draft": False}).encode()
                elif path.startswith(f"/repos/{HARNESS_REPO}/compare/"):
                    a, _, b = path.rsplit("/", 1)[1].partition("...")
                    if (a, b) in fake.status:
                        body = json.dumps({"status": fake.status[(a, b)]}).encode()
                    elif a in fake.order and b in fake.order:
                        state = (
                            "identical"
                            if a == b
                            else ("ahead" if fake.order[b] > fake.order[a] else "behind")
                        )
                        body = json.dumps({"status": state}).encode()
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                # a test server's bytes are data, never a page (SonarQube S5131)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Length", str(len(body)))
                if link:
                    self.send_header("Link", link)
                self.end_headers()
                self.wfile.write(body)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def publish(self, ns3, profile, revision, patches="none", tag=True, pin=True):
        """A new image for `<ns3>-<profile>`; returns its index digest. With `pin` it gets
        an immutable tag: `-<sha7>`, or `-<sha7>-r<run id>-1` when another image has that."""
        labels = {
            LABEL_PROFILE: profile,
            LABEL_VERSION: ns3,
            LABEL_REVISION: revision,
            LABEL_PATCHES: patches,
        }
        cfg = json.dumps({"config": {"Labels": labels}, "salt": revision + profile}).encode()
        cfg_d = "sha256:" + hashlib.sha256(cfg).hexdigest()
        img = json.dumps({"config": {"digest": cfg_d}, "layers": []}).encode()
        img_d = "sha256:" + hashlib.sha256(img).hexdigest()
        att = json.dumps({"attestation": revision}).encode()
        att_d = "sha256:" + hashlib.sha256(att).hexdigest()
        idx = json.dumps(
            {
                "manifests": [
                    {"digest": att_d, "platform": {"os": "unknown", "architecture": "unknown"}},
                    {"digest": img_d, "platform": {"os": "linux", "architecture": "amd64"}},
                ]
            }
        ).encode()
        idx_d = "sha256:" + hashlib.sha256(idx).hexdigest()
        self.objects.update(
            {f"blobs/{cfg_d}": cfg, f"manifests/{img_d}": img, f"manifests/{att_d}": att}
        )
        self.objects[f"manifests/{idx_d}"] = idx
        if tag:
            self.tags[f"{ns3}-{profile}"] = idx_d
        if pin:
            name = f"{ns3}-{profile}-{revision[:7]}"
            if self.tags.get(name, idx_d) != idx_d:
                name += f"-r{900 + len(self.tags)}-1"
            self.tags[name] = idx_d
        return idx_d


def self_test():
    failures = []

    def check(name, cond, detail=""):
        print(
            ("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else "")
        )
        if not cond:
            failures.append(name)

    def raises(fn, text):
        try:
            fn()
        except LockError as e:
            return text in str(e)
        return False

    def git(*a, cwd):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    fake = FakeRegistry()
    with tempfile.TemporaryDirectory() as tmp:
        # the harness repository: v1.1.2 (no guard), v1.1.3, v1.2.0 (annotated), then main moves
        org = os.path.join(tmp, "git", "swarm-routing")
        work = os.path.join(org, "sim-tools.git")
        os.makedirs(work)
        git("init", "-q", "-b", "main", cwd=work)
        commits = {}
        for i, tag in enumerate(["v1.1.2", "v1.1.3", "v1.2.0", None, "v1.3.0"]):
            with open(os.path.join(work, "f"), "w") as f:
                f.write(str(i))
            git("add", "f", cwd=work)
            git("commit", "-q", "-m", f"c{i}", cwd=work)
            sha = git("rev-parse", "HEAD", cwd=work)
            fake.order[sha] = i
            commits[tag or "main"] = sha
            if tag == "v1.2.0":
                git("tag", "-a", "-m", tag, tag, cwd=work)  # annotated: ls-remote peels it
            elif tag:
                git("tag", tag, cwd=work)
        # v1.3.0 was cut before main moved on in this fixture: take it away until a test wants it
        git("tag", "-d", "v1.3.0", cwd=work)
        # a tag the release job pushed before it failed to publish: the highest, never chosen
        git("tag", "v1.9.0", commits["v1.3.0"], cwd=work)
        fake.unpublished.add("v1.9.0")
        fake.git_dir = work
        base = f"file://{tmp}/git"
        rev = {p: format(i + 1, "x") * 40 for i, p in enumerate(PROFILES)}
        for p in PROFILES:
            fake.publish("3.49", p, rev[p])
        fake.tags["latest-optimized"] = fake.tags["3.49-optimized"]
        reg = Registry(fake.url)
        api = fake.url
        # v1.2.0 is the newest tag: the build commit is main, past it (c3)
        values = render(reg, base, api, "3.49", None, commits["main"])
        text = text_of(values)
        check(
            "render: the images from the registry, the release from git, the build past it",
            values["ROUTING_BENCH_TAG"] == "v1.2.0"
            and values["ROUTING_BENCH_COMMIT"] == commits["v1.2.0"]
            and values["ROUTING_BENCH_BUILD_COMMIT"] == commits["main"]
            and values["IMAGE_DEBUG_DIGEST"] == fake.tags["3.49-debug"]
            and values["IMAGE_OPTIMIZED_REVISION"] == rev["optimized"]
            and values["NS3_IMAGE_PATCHES"] == "none",
        )
        check(
            "render: `latest` is the ns-3 version latest-optimized carries",
            render(reg, base, api, "latest")["NS3_VERSION"] == "3.49",
        )
        check("render: the text parses back to the same values", parse_text(text) == values)
        check(
            "render: each image's immutable tag, found by its digest past the first page",
            [values[k] for k in TAG_KEYS] == [f"3.49-{p}-{rev[p][:7]}" for p in PROFILES]
            and any("last=" in h for h in fake.hits),
        )
        # a lock written before the tag keys: read, written back as it was, verified
        old = {k: v for k, v in values.items() if k not in TAG_KEYS}
        check(
            "a lock without the tag keys parses, is written back without them and verifies",
            parse_text(text_of(old)) == old
            and "_TAG=3.49" not in text_of(old)
            and verify(old, reg, base, api) == ([], []),
        )
        got, notes = bump(old, reg, base, api)
        check(
            "bump: such a lock gets the three tags",
            all(got[k] == values[k] for k in TAG_KEYS)
            and sum("(none) ->" in n for n in notes) == 3,
            notes,
        )
        bad, _ = verify(
            dict(values, IMAGE_DEBUG_DIGEST=values["IMAGE_OPTIMIZED_DIGEST"]), reg, base, api
        )
        check(
            "verify: a tag that names another digest fails",
            any("IMAGE_DEBUG_TAG" in b and "names" in b for b in bad),
            bad,
        )
        # rebuilds of the same commit: the digest decides, the commit's tag stays the first's
        rebuilt = FakeRegistry()
        for p in PROFILES:
            rebuilt.publish("3.49", p, rev[p])
            rebuilt.publish("3.49", p, rev[p], patches="NS3-007")
        again = image_values(Registry(rebuilt.url), "3.49")
        check(
            "render: a rebuild's image has its -r<run id>-<attempt> tag",
            all(
                re.fullmatch(rf"3\.49-{p}-{rev[p][:7]}-r\d+-1", again[f"IMAGE_{p.upper()}_TAG"])
                for p in PROFILES
            ),
            again,
        )
        check(
            "render: a rebuild's tag parses back",
            parse_text(text_of({**values, **again})) == {**values, **again},
        )
        rebuilt.publish("3.49", "debug", rev["debug"], patches="NS3-009", pin=False)
        check(
            "render: an image no immutable tag names is refused",
            raises(lambda: image_values(Registry(rebuilt.url), "3.49"), "no immutable tag"),
        )
        rebuilt.server.shutdown()
        # more unpublished tags above the release than any tag-count bound would look at:
        # the bound is on releases, so v1.2.0 is still found
        hidden = [f"v1.9.{i}" for i in range(1, 12)]
        for t in hidden:
            git("tag", t, commits["v1.3.0"], cwd=work)
            fake.unpublished.add(t)
        check(
            "newest release: eleven unpublished higher tags never hide the published v1.2.0",
            newest_release(base, api) == ("v1.2.0", commits["v1.2.0"]),
        )
        for t in hidden:
            git("tag", "-d", t, cwd=work)
            fake.unpublished.discard(t)
        check(
            "render: no build commit is the release's",
            render(reg, base, api, "3.49")["ROUTING_BENCH_BUILD_COMMIT"] == commits["v1.2.0"],
        )
        check(
            "render: a tag with no published release is refused",
            raises(lambda: render(reg, base, api, "3.49", "v1.9.0"), "no published release"),
        )
        check(
            "render: a tag before the guard is refused",
            raises(lambda: render(reg, base, api, "3.49", "v1.1.2"), "NS3-001"),
        )
        check(
            "render: a build commit behind the release is refused",
            raises(
                lambda: render(reg, base, api, "3.49", "v1.2.0", commits["v1.1.3"]),
                "not v1.2.0's commit",
            ),
        )
        # parse refusals
        for name, bad, why in (
            ("a key twice", text + "NS3_VERSION=3.50\n", "given twice"),
            ("an unknown key", text + "FOO=1\n", "unknown key"),
            ("a missing key", text.replace("NS3_IMAGE_PATCHES=none\n", ""), "missing"),
            (
                "a short digest",
                text.replace(values["IMAGE_DEBUG_DIGEST"], "sha256:abc"),
                "not sha256",
            ),
            (
                "a typed tag",
                text.replace("ROUTING_BENCH_VERSION=1.2.0", "ROUTING_BENCH_VERSION=1.2.1"),
                "not the tag's",
            ),
            (
                "a tag before the guard",
                text.replace("v1.2.0", "v1.1.2").replace("1.2.0", "1.1.2"),
                "predates",
            ),
            (
                "one image's tag alone missing",
                text.replace(f"IMAGE_DEBUG_TAG={values['IMAGE_DEBUG_TAG']}\n", ""),
                "missing IMAGE_DEBUG_TAG",
            ),
            (
                "a rolling tag",
                text.replace(f"_TAG={values['IMAGE_DEBUG_TAG']}", "_TAG=3.49-debug"),
                "IMAGE_DEBUG_TAG 3.49-debug is not",
            ),
            (
                "a bad patch list",
                text.replace("PATCHES=none", "PATCHES=NS3-1"),
                "NS3_IMAGE_PATCHES",
            ),
        ):
            check(f"parse: {name} refused", raises(lambda b=bad: parse_text(b), why))
        os.chdir(tmp)
        check(
            "lock path: outside the working directory refused",
            raises(lambda: lock_path("../x.lock"), "below the current directory")
            and raises(lambda: lock_path("/etc/passwd"), "below the current directory"),
        )
        check(
            "base: only GitHub or a local server",
            raises(lambda: Registry("https://evil.example"), "only https://ghcr.io")
            and raises(lambda: checked("https://evil.example", API, "--api"), "only"),
        )
        with open("ns3-image.lock", "w") as f:
            f.write(text)

        def cli(*a):
            import contextlib
            import io

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                try:
                    rc = run([*a, "--registry", fake.url, "--api", api, "--base", base])
                except LockError as e:
                    print(f"error: {e}")
                    rc = 2
            return rc, out.getvalue()

        rc, out = cli("verify", "ns3-image.lock")
        check(
            "verify: a fresh lock verifies",
            rc == 0 and "verifies" in out and "newer" not in out,
            out,
        )
        # a registry label that disagrees
        bad = dict(old)  # no tag keys: with them it would not parse
        bad["IMAGE_DEBUG_REVISION"] = "f" * 40
        with open("bad.lock", "w") as f:
            f.write(text_of(bad))
        rc, out = cli("verify", "bad.lock")
        check(
            "verify: a revision the image does not carry fails",
            rc == 1 and "revision label" in out,
            out,
        )
        bad = dict(values, IMAGE_SANITIZED_DIGEST="sha256:" + "0" * 64)
        with open("bad.lock", "w") as f:
            f.write(text_of(bad))
        rc, out = cli("verify", "bad.lock")
        check(
            "verify: a digest the registry does not serve fails", rc == 1 and "HTTP 404" in out, out
        )
        bad = dict(values, ROUTING_BENCH_COMMIT=commits["v1.1.3"])
        with open("bad.lock", "w") as f:
            f.write(text_of(bad))
        rc, out = cli("verify", "bad.lock")
        check("verify: a tag that names another commit fails", rc == 1 and "names" in out, out)
        bad = dict(values, ROUTING_BENCH_BUILD_COMMIT=commits["v1.1.3"])
        with open("bad.lock", "w") as f:
            f.write(text_of(bad))
        rc, out = cli("verify", "bad.lock")
        check(
            "verify: a build commit behind the release fails",
            rc == 1 and "BUILD_COMMIT" in out,
            out,
        )
        # an image tag moves, a release appears
        new_idx = fake.publish("3.49", "debug", "e" * 40)
        git(
            "tag", "v1.3.0", commits["v1.3.0"], cwd=work
        )  # the fixture's last commit, past the build commit
        rc, out = cli("verify", "ns3-image.lock")
        check(
            "verify: a moved tag and a new release are `newer`, exit 0 by default; an unpublished tag is not",
            rc == 0
            and out.count("newer:") == 2
            and new_idx in out
            and "v1.3.0" in out
            and "v1.9.0" not in out,
            out,
        )
        rc, out = cli("verify", "ns3-image.lock", "--stale", "fail")
        check("verify --stale fail: the same findings are exit 1", rc == 1 and "FAILS" in out, out)
        rc, out = cli("verify", "ns3-image.lock", "--stale", "ignore")
        check("verify --stale ignore: silent", rc == 0 and "newer:" not in out, out)
        # bump: the digest follows the tag, the release is past the build commit's parent
        header = header_of(text)
        rc, out = cli("bump", "ns3-image.lock")
        check(
            "bump: reports what moves, writes nothing without --write",
            rc == 0
            and "IMAGE_DEBUG_DIGEST" in out
            and "would move" in out
            and open("ns3-image.lock").read() == text,
            out,
        )
        rc, out = cli("bump", "ns3-image.lock", "--write")
        moved = parse_text(open("ns3-image.lock").read())
        check(
            "bump --write: the debug digest, the release and the build commit follow, the comment stays",
            rc == 0
            and moved["IMAGE_DEBUG_DIGEST"] == new_idx
            and moved["IMAGE_DEBUG_REVISION"] == "e" * 40
            and moved["ROUTING_BENCH_TAG"] == "v1.3.0"
            and moved["ROUTING_BENCH_BUILD_COMMIT"] == commits["v1.3.0"]
            and moved["IMAGE_OPTIMIZED_DIGEST"] == values["IMAGE_OPTIMIZED_DIGEST"]
            and open("ns3-image.lock").read().startswith(header),
            out,
        )
        rc, out = cli("verify", "ns3-image.lock")
        check("bump: the bumped lock verifies", rc == 0 and "newer" not in out, out)
        kept = open("ns3-image.lock").read()
        rc, out = cli("bump", "ns3-image.lock", "--write", "--build-commit", commits["v1.1.3"])
        check(
            "bump: an explicit build commit behind the release is refused, the lock unchanged",
            rc == 2 and "not v1.3.0's commit" in out and open("ns3-image.lock").read() == kept,
            out,
        )
        rc, out = cli("bump", "ns3-image.lock", "--write")
        check("bump: a current lock is left alone", rc == 0 and "is current" in out, out)
        # a release that neither carries the build commit nor descends from it is held
        git("checkout", "-q", "-b", "side", commits["v1.1.3"], cwd=work)
        with open(os.path.join(work, "f"), "w") as f:
            f.write("side")
        git("commit", "-q", "-am", "side", cwd=work)
        side = git("rev-parse", "HEAD", cwd=work)
        git("tag", "v1.4.0", cwd=work)
        built = parse_text(open("ns3-image.lock").read())["ROUTING_BENCH_BUILD_COMMIT"]
        for pair in ((built, side), (side, built)):
            fake.status[pair] = "diverged"
        rc, out = cli("bump", "ns3-image.lock", "--write")
        check(
            "bump: a newer release that neither carries the build commit nor descends from it is held",
            rc == 0
            and "held" in out
            and parse_text(open("ns3-image.lock").read())["ROUTING_BENCH_TAG"] == "v1.3.0",
            out,
        )
        git("tag", "-d", "v1.4.0", cwd=work)
        # a replacement image with no revision label: the candidate does not parse, the lock stays
        kept = open("ns3-image.lock").read()
        for p in PROFILES:
            fake.publish("3.52", p, "" if p == "debug" else "b" * 40)
        rc, out = cli("bump", "ns3-image.lock", "--ns3", "3.52", "--write")
        check(
            "bump: a candidate that does not parse leaves the lock unchanged",
            rc == 2 and "IMAGE_DEBUG_REVISION" in out and open("ns3-image.lock").read() == kept,
            out,
        )
        # a new ns-3 release
        for p in PROFILES:
            fake.publish("3.50", p, "d" * 40)
        fake.publish("3.50", "optimized", "d" * 40, tag=False)
        rc, out = cli("bump", "ns3-image.lock", "--ns3", "3.50", "--write")
        moved = parse_text(open("ns3-image.lock").read())
        check(
            "bump --ns3: a new ns-3 release moves every profile",
            rc == 0
            and moved["NS3_VERSION"] == "3.50"
            and moved["IMAGE_OPTIMIZED_REVISION"] == "d" * 40,
            out,
        )
        # patches must agree across profiles
        fake.publish("3.51", "optimized", "c" * 40, patches="NS3-007")
        fake.publish("3.51", "debug", "c" * 40)
        fake.publish("3.51", "sanitized", "c" * 40)
        rc, out = cli("render", "--ns3", "3.51")
        check(
            "render: profiles with different patches are refused",
            rc == 2 and "different patches" in out,
            out,
        )
        for p in PROFILES:
            fake.publish("3.51", p, "c" * 40, patches="NS3-007,NS3-009")
        rc, out = cli("render", "--ns3", "3.51")
        check(
            "render: the patch list is the image's label",
            rc == 0 and "NS3_IMAGE_PATCHES=NS3-007,NS3-009" in out,
            out,
        )
        rc, out = cli("render", "--ns3", "3.51", "--write", "out.lock")
        check(
            "render --write: a file below the working directory",
            rc == 0 and parse_text(open("out.lock").read())["NS3_VERSION"] == "3.51",
            out,
        )
        rc, out = cli("show", "out.lock")
        check(
            "show: prints the lock",
            rc == 0 and out.startswith("# The org's one simulator pin"),
            out,
        )
    fake.server.shutdown()
    print(f"ns3_image_lock self-test: {'FAILED ' + str(len(failures)) if failures else 'ok'}")
    return 1 if failures else 0


def main():
    try:
        return run(sys.argv[1:])
    except LockError as e:
        print(f"ns3-image: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
