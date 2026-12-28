#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""A repository's README, AI files and docs/ against the org standard.

    check_docs.py [REPO_DIR] [--json] [--online]   PASS/WARN/SKIP/FAIL per check; exit 1 on a FAIL
    check_docs.py --self-test

The standard is AntHocNet's README and docs map (#94): a title and the
org-sync badge table (grouped, #415; a badge outside it, or one badge or one
metric twice, fails); an explanation near the top; a link to the project's page
on the site (https://swarm-routing.github.io/projects/<id>/), and to the ns-3
image when the repo builds with it; a layout block that matches the tree;
Epics, License and how-to-work-here sections; for a released repository (a
`v*` tag or `zenodo_concept`; none of the DOI checks with `zenodo = false`, #811), AntHocNet's citing: the DOI badge, CITATION.cff's
`doi:` equal to the concept, a README section on citing it, and for a protocol
a CITATION.cff reference per source with a DOI or the reason it has none;
AGENTS.md with the org's
sections (a settings-only org-sync.toml, `[settings]` and no `kind`, as this
repository's, skips the badge row and the org sections with a SKIP line:
org-sync manages nothing there, #320) and within its size budget (#277,
the org-sync sections a FAIL since #793, the repository's own text or a
settings-only file as a whole a WARN, each today's largest plus 10 %); CLAUDE.md
importing it; CONTEXT.md past its seed; a docs/ map
when docs/ holds more than ADRs; no broken relative link; a developer guide,
docs/development.md, with every `##` section of templates/development.md
(DEV_HEADINGS), linked from the README by org-sync's Develop section (#490:
each a FAIL). The documentation standard
(docs/documentation-standard.md, ADR-0007, #1043) is the area `standard`,
report-only (`STANDARD_LEVEL`): the README's sections for the repository's
profile, its own length, the profile's pages and their names, the
configuration table, figures and DOIs. The checks are what
a script can decide; whether the explanation is good is the reviewer's
(the docs-review skill).

The AI-files pass (#142) also checks the facts that AGENTS.md, CLAUDE.md and
CONTEXT.md state, outside the org-sync managed sections; each finding is a
WARN, so a stale fact never blocks CI:

    (a) a repo-relative path in backticks (or a CLAUDE.md link) exists, unless
        its line says planned or it names another repository's file;
    (b) a path marked planned that exists is stale;
    (c) --online: an issue written as open or blocking ("open #N", "blocked by",
        "until #N", "waits on", "Depends on", "exception (#N", "when #N closes",
        "#N (open)") is still open (`gh api`);
    (d) no hand-written rule contradicts an org rule (CONTRADICTIONS, each
        with its source);
    (e) a check called required is in `[settings] required_checks` or is a
        workflow job.

A repository tunes it in `.github/org-sync.toml`, all keys optional:

    [docs]
    arena_id = "ARA"        # its id in the site's projects.json (default: the repo name)
    uses_image = true       # links ghcr.io/swarm-routing/ns3-dev (default: protocol/c-cpp kinds)
    profile = "adapter"     # protocol | adapter | core | tooling | site | data (default: from the kind)

Stdlib only.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from urllib.parse import unquote, urlsplit

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "org-sync"))
from org_sync import BADGE_GROUPS  # noqa: E402  the README badge table's groups, one source

ORG_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
SITE = "https://swarm-routing.github.io/"
IMAGE = (
    "ghcr.io/swarm-routing/ns3-dev",
    "packages/container/package/ns3-dev",
    "swarm-routing/sim-containers",
    "swarm-routing/ns3-containers",  # its name until 2026-11-22 (#672)
)
AGENTS_HEADINGS = (
    "What this repo is",
    "Build & verify",
    "Golden rules",
    "Conventions",
    "Git workflow",
    "Agent skills",
    "Where to look",
)
# docs/development.md, the developer guide every repository has (#490): these
# `##` sections, from templates/development.md (the self-test keeps the two the
# same), and the README links it (org-sync's managed Develop section)
DEV_GUIDE = "docs/development.md"
DEV_HEADINGS = (
    "Prerequisites",
    "Get the code",
    "Dependencies",
    "Build",
    "Test",
    "Run",
    "Docker and dev containers",
    "Lint and format",
    "CI map",
    "Release",
    "Troubleshooting",
)
# What a session loads from AGENTS.md, in bytes (#277): today's largest plus
# 10 %, measured on every repository's main on 2026-11-13, a ratchet against
# growth: lower them when a file shrinks. The org-sync sections are a FAIL
# (#793; the self-test also renders templates/agents/ against it, so a template
# PR that outgrows it fails CI here); the other two warn.
AGENTS_ORG_BUDGET = 23_200  # the org-sync sections, a dependency section included (#793)
AGENTS_OWN_BUDGET = 16_300  # the repository's own text (AntHocNet's 14,810 the largest)
AGENTS_SETTINGS_ONLY_BUDGET = 27_700  # a settings-only repository's whole file (.github's 25,102)
ORG_SECTION = re.compile(r"<!-- org-sync:begin (\S+) -->.*?<!-- org-sync:end \1 -->\n?", re.S)
# a linked badge image, [![alt](image)](link), in the managed table or outside it
BADGE = re.compile(r"\[!\[([^\]]*)\]\(([^)\s]+)\)\]\(([^)\s]+)\)")
# any image: Markdown, linked or not, with or without a title, or an HTML <img>
# (src in double or single quotes), for the badges written by hand
ANY_IMAGE = re.compile(
    r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)"
    r"|<img\b[^>]*?\bsrc=(?:\"([^\"]+)\"|'([^']+)')"
)
# a fenced code block: ``` or ~~~, closed by the same character, at least as long
FENCE = re.compile(
    r"^ {0,3}(?P<f>(?P<c>[`~])(?P=c){2,})[^\n]*\n.*?(?:^ {0,3}(?P=f)(?P=c)*[ \t]*$|\Z)",
    re.S | re.M,
)
BADGE_HOST = re.compile(
    r"shields\.io|/badges?[/.?]|badge\.svg|/badge\b|zenodo\.org/badge|skills\.sh/b/"
    r"|sonarcloud\.io/api/project_badges/"
)
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
LAYOUT = re.compile(r"^([A-Za-z0-9_.][\w./-]*/)\s{2,}\S")


def read(repo, rel):
    try:
        with open(os.path.join(repo, rel), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def config(repo):
    cfg = {}
    text = read(repo, ".github/org-sync.toml")
    if text:
        cfg = tomllib.loads(text)
    d = cfg.get("docs", {})
    name = repo_slug(repo).split("/")[1]
    # the site's ids (site/hub/projects.json) where they differ from the title
    # (as org-sync's arena badge: the skills repo has no page; the site is the site)
    default_id = {".github": "org-commons", "swarm-routing.github.io": ""}.get(
        cfg.get("title", name), cfg.get("title", name)
    )
    if cfg.get("kind") == "skills":
        default_id = None
    concept = str(cfg.get("zenodo_concept", "")).strip()
    return {
        "kind": cfg.get("kind", ""),
        # [settings] and no kind: org-sync manages nothing here (#320)
        "settings_only": "settings" in cfg and not cfg.get("kind"),
        "zenodo_concept": concept if concept.isdigit() else "",
        # `zenodo = false` (#811): released, never archived on Zenodo, so no DOI
        "zenodo": cfg.get("zenodo", True) is not False,
        "references": cfg.get("references", []),
        "arena_id": d.get("arena_id", default_id),
        "uses_image": d.get("uses_image", cfg.get("kind") in ("protocol", "c-cpp")),
        # which README skeleton and docs pages the documentation standard asks for (#1043)
        "profile": d.get("profile", PROFILES.get(cfg.get("kind", ""), "")),
    }


class Report:
    def __init__(self):
        self.rows = []

    def add(self, level, area, msg, items=()):
        self.rows.append({"level": level, "area": area, "msg": msg, "items": list(items)})

    @property
    def fail(self):
        return any(r["level"] == "FAIL" for r in self.rows)

    def text(self):
        out = []
        for r in self.rows:
            out.append(f"{r['level']:5} {r['area']}: {r['msg']}")
            out += [f"        {i}" for i in r["items"][:12]]
            if len(r["items"]) > 12:
                out.append(f"        … and {len(r['items']) - 12} more")
        out.append("----")
        if self.fail:
            out.append("FAIL  fix before the docs PR")
        elif any(r["level"] == "WARN" for r in self.rows):
            out.append("WARN  review the warnings above")
        else:
            out.append("PASS  docs match the org standard")
        return "\n".join(out)


def org_section_bytes(text):
    """Bytes between org-sync markers, the markers included."""
    return sum(len(m.group(0).encode()) for m in ORG_SECTION.finditer(text))


def rendered_agents_sections():
    """The org-sync sections org_sync.py writes into an AGENTS.md, from this
    checkout's templates/agents/, with the largest dependency section: what the
    budget must hold in every repository (#793)."""
    base = os.path.join(ORG_ROOT, "templates", "agents")

    def block(name, fname):
        with open(os.path.join(base, fname), encoding="utf-8") as f:
            body = f.read()
        return f"<!-- org-sync:begin {name} -->\n{body}<!-- org-sync:end {name} -->\n"

    common = "".join(
        block(n, f"{n}.md")
        for n in ("org-rules", "conventions", "git-workflow", "skills", "agent-defaults")
    )
    deps = [block("dependencies", f) for f in os.listdir(base) if f.startswith("dependencies-")]
    return common + max(deps, key=lambda d: len(d.encode()), default="")


def check_agents_size(agents, cfg, r):
    """Fail when AGENTS.md's org-sync sections outgrow their budget (#793), warn
    for the repository's own text or a settings-only file (#277): every session
    loads it whole."""
    size = len(agents.encode())
    org = 0
    if cfg["settings_only"]:
        over = [f"whole file {size:,} B > {AGENTS_SETTINGS_ONLY_BUDGET:,}"]
        over = over if size > AGENTS_SETTINGS_ONLY_BUDGET else []
    else:
        org = org_section_bytes(agents)
        over = [f"own text {size - org:,} B > {AGENTS_OWN_BUDGET:,}"]
        over = over if size - org > AGENTS_OWN_BUDGET else []
    if org > AGENTS_ORG_BUDGET:
        r.add(
            "FAIL",
            "AGENTS.md",
            "org-sync sections over their budget (#793): shorten templates/agents/ in "
            "swarm-routing/.github, then refresh",
            [f"org-sync sections {org:,} B > {AGENTS_ORG_BUDGET:,}"],
        )
    if over:
        r.add("WARN", "AGENTS.md", "over its size budget (#277): move detail to docs/", over)
    elif org <= AGENTS_ORG_BUDGET:
        r.add("PASS", "AGENTS.md", f"within its size budget ({size:,} B)")


def layout_dirs(text):
    """Directories named in fenced layout blocks, with whether the line says planned
    (or the text declares the whole layout a plan, or the path untracked)."""
    whole_plan = re.search(r"layout below is the plan|is the plan;", text or "") is not None
    out, fenced = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
            continue
        m = LAYOUT.match(line) if fenced else None
        if m:
            low = line.lower()
            out.append(
                (
                    m.group(1),
                    whole_plan or "planned" in low or "(not yet" in low or "not tracked" in low,
                )
            )
    return out


# words that say nothing about a status, so sharing one is no agreement (#365)
STATUS_FILLER = frozenset("a an and are at by for from in is it its of on the this to with".split())


def status(text):
    """The first sentence after `**Status:`, on one line, and its words; the word a
    negation belongs to is `not <word>`, with `no` every word of its clause."""
    m = re.search(r"\*\*Status:(.+?)(?:\.(?=[\s*]|\Z)|\n\s*\n|\Z)", text or "", re.S)
    said = " ".join(re.sub(r"[*`]", "", m.group(1)).split()) if m else ""
    words, negated = set(), ""
    for w in re.findall(r"[a-z0-9][\w-]*|[,;:.()]", said.lower()):
        if w in ("not", "never", "no"):
            negated = w
        elif not w[0].isalnum() or w in ("and", "but"):
            negated = ""
        elif w != "yet" and w not in STATUS_FILLER:
            words.add(f"not {w}" if negated else w)
            negated = negated if negated == "no" else ""
    return said, words


def statuses_disagree(a, b):
    """No word in common, or one says `not <word>` where the other says `<word>`."""
    return not a & b or any(f"not {w}" in x and w not in x for x, y in ((a, b), (b, a)) for w in y)


def badge_table(r, block):
    """The managed badges are org-sync's table (#415): the `| Group | Badges |`
    head, then one row per group with a badge, in BADGE_GROUPS' order."""
    lines = block.strip("\n").splitlines()
    titles = [t for t, _ in BADGE_GROUPS.values()]
    rows = [re.fullmatch(r"\| ([^|]+) \| ([^|]+) \|", ln) for ln in lines[2:]]
    seen = [x.group(1) for x in rows if x]
    if (
        lines[:2] != ["| Group | Badges |", "| --- | --- |"]
        or not rows
        or not all(rows)
        or any(t not in titles for t in seen)
        or seen != sorted(seen, key=titles.index)
        or len(set(seen)) != len(seen)
        or not all(BADGE.search(x.group(2)) for x in rows)
    ):
        r.add(
            "FAIL",
            "README",
            "the badges are not org-sync's grouped table (run org_sync.py apply)",
        )
        return
    n = sum(len(BADGE.findall(x.group(2))) for x in rows)
    r.add("PASS", "README", f"badge table: {n} badge(s) in {len(rows)} group(s): {', '.join(seen)}")


def readme_badges(text):
    """Every badge image of a README, as (alt, image): Markdown (linked or not) or
    an HTML <img>; an image that is not a badge (a screenshot, a figure) and a
    code block are left alone."""
    text = FENCE.sub("", text)
    out = []
    for m in ANY_IMAGE.finditer(text):
        img = m.group(2) or m.group(3) or m.group(4)
        if BADGE_HOST.search(img):
            out.append((m.group(1) or "", img))
    return out


def hand_badges(text):
    """Badges written by hand outside the managed table, by alt text."""
    return [alt or img for alt, img in readme_badges(text)]


def badge_metric(img):
    """What a badge measures, so that two badges of one metric are seen as one
    too many: any coverage badge (Codecov, Coveralls, a shields endpoint or
    static badge about coverage, never a workflow badge named coverage.yml) is `coverage`,
    the release and the DOI are themselves, a static shields badge is its label
    (`runs on: ns-3` and `runs on: ns-3 · WebAssembly` are one), anything else its
    image URL."""
    u = urlsplit(img)
    host, path = (u.hostname or "").lower(), unquote(u.path).lower()
    shields = host == "img.shields.io"
    if host in ("codecov.io", "coveralls.io") or (
        shields and re.match(r"/(?:endpoint|badge)\b", path) and "coverage" in unquote(img).lower()
    ):
        return "coverage"
    if shields and path.startswith("/github/v/release/"):
        return "release"
    if host == "zenodo.org" and path.startswith("/badge/doi/"):
        return "doi"
    m = re.match(r"/badge/((?:[^-/]|--)+)-", u.path) if shields else None
    if m:
        return "shield: " + unquote(m.group(1)).replace("--", "-").replace("_", " ").lower()
    return img


def duplicate_badges(text):
    """Badges that repeat an image or a metric of an earlier one, by alt text."""
    seen, dup = {}, []
    for alt, img in readme_badges(text):
        key = badge_metric(img)
        if key in seen:
            dup.append(f"{alt or img} (repeats {seen[key]})")
        else:
            seen[key] = alt or img
    return dup


def check(repo, online=False, fetch=None):
    cfg = config(repo)
    r = Report()
    readme = read(repo, "README.md")
    agents = read(repo, "AGENTS.md")
    claude = read(repo, "CLAUDE.md")
    context = read(repo, "CONTEXT.md")

    # --- README -----------------------------------------------------------------
    if readme is None:
        r.add("FAIL", "README", "no README.md")
    else:
        lines = readme.splitlines()
        if not lines or not lines[0].startswith("# "):
            r.add("FAIL", "README", "the first line is not a `# Title`")
        m = re.search(
            r"<!-- org-sync:begin badges -->\n(.*?)<!-- org-sync:end badges -->", readme, re.S
        )
        if cfg["settings_only"]:
            r.add("SKIP", "README", "badge row: settings-only org-sync.toml, no templates managed")
        elif not m or "[![" not in m.group(1):
            r.add("FAIL", "README", "no org-sync badge row (run org_sync.py apply)")
        else:
            badge_table(r, m.group(1))
        if m and not cfg["settings_only"]:
            outside = hand_badges(readme[: m.start()] + readme[m.end() :])
            if outside:
                r.add(
                    "FAIL",
                    "README",
                    f"{len(outside)} badge(s) outside the org-sync table: give each a kind or an "
                    "[[extra_badges]] entry in .github/org-sync.toml and delete it (org_sync.py apply)",
                    outside,
                )
            dup = duplicate_badges(readme)
            if dup:
                r.add(
                    "FAIL",
                    "README",
                    f"{len(dup)} badge(s) repeat a badge or its metric: keep one (drop the kind from "
                    "`badges`, or the [[extra_badges]] entry, in .github/org-sync.toml)",
                    dup,
                )
        after = readme[m.end() :] if m else readme
        prose = [
            p
            for p in re.split(r"\n\s*\n", "\n".join(after.splitlines()[:30]))
            if p.strip() and not p.lstrip().startswith(("#", "```", "![", "<!--", "|", ">"))
        ]
        if not any(len(re.findall(r"[.!?](\s|$)", p)) >= 2 for p in prose):
            r.add("WARN", "README", "no explanation (a paragraph of 2+ sentences) near the top")
        arena = f"{SITE}projects/{cfg['arena_id']}/" if cfg["arena_id"] else SITE
        # the address until swarm-routing/swarm-routing.github.io#102; it redirects, and a README
        # that still has it passes until its org-sync refresh lands (#361)
        old = f"{SITE}arena/{cfg['arena_id']}/"
        game = f"{SITE}{cfg['arena_id']}/"
        if cfg["arena_id"] is None:
            pass  # no project page on the site (the skills repo)
        elif arena in readme or (cfg["arena_id"] and (game in readme or old in readme)):
            r.add("PASS", "README", "links its page on the site")
        else:
            r.add("WARN", "README", f"no link to its page on the site: {arena}")
        if cfg["uses_image"]:
            if any(i in readme for i in IMAGE):
                r.add("PASS", "README", "links the ns-3 image")
            else:
                r.add(
                    "WARN",
                    "README",
                    "builds with the org's ns-3 image but does not link it",
                    IMAGE[:1],
                )
        heads = [h.strip().lower() for h in re.findall(r"^#{2,3}\s+(.+)$", readme, re.M)]
        missing = []
        if not any(h.startswith("epics") for h in heads):
            missing.append("## Epics (epics.py readme)")
        if "LICENSING.md" not in readme and not any("licen" in h for h in heads):
            missing.append("a licence section linking LICENSING.md")
        if "AGENTS.md" not in readme and "CONTRIBUTING" not in readme:
            missing.append("how to work here (a link to AGENTS.md or CONTRIBUTING.md)")
        if missing:
            r.add("WARN", "README", "missing", missing)
        bad = [
            d
            for d, planned in layout_dirs(readme)
            if not planned and not os.path.isdir(os.path.join(repo, d))
        ]
        if bad:
            r.add(
                "WARN",
                "README",
                "layout names directories that do not exist (mark them planned)",
                bad,
            )
        (s_readme, w_readme), (s_agents, w_agents) = status(readme), status(agents)
        if w_readme and w_agents and statuses_disagree(w_readme, w_agents):
            said = f"status `{s_readme[:80]}` disagrees with AGENTS.md `{s_agents[:80]}`"
            r.add("WARN", "README", said)

    check_citation(repo, cfg, readme, r)

    # --- AI files ------------------------------------------------------------------
    if agents is None:
        r.add("FAIL", "AGENTS.md", "missing")
    else:
        heads = re.findall(r"^##\s+(.+)$", agents, re.M)
        lack = [h for h in AGENTS_HEADINGS if not any(x.strip().startswith(h) for x in heads)]
        if cfg["settings_only"]:
            r.add(
                "SKIP",
                "AGENTS.md",
                "org sections: settings-only org-sync.toml, no templates managed",
            )
        elif lack:
            r.add("FAIL", "AGENTS.md", "missing the org's sections", lack)
        else:
            r.add("PASS", "AGENTS.md", "has the org's sections")
        check_agents_size(agents, cfg, r)
        bad = [
            d
            for d, planned in layout_dirs(agents)
            if not planned and not os.path.isdir(os.path.join(repo, d))
        ]
        if bad:
            r.add(
                "WARN",
                "AGENTS.md",
                "layout names directories that do not exist (mark them planned)",
                bad,
            )
    if claude is None or "@AGENTS.md" not in claude:
        r.add("FAIL", "CLAUDE.md", "does not import @AGENTS.md")
    has_work = any(
        os.path.isdir(os.path.join(repo, d))
        for d in ("core", "ns3", "model", "python", "site", "docker", "tools", "skills", "runs")
    )
    if context and "Describe the repository here" in context and has_work:
        r.add("WARN", "CONTEXT.md", "still the seed placeholder although the repo has content")

    check_dev_guide(repo, readme, r)

    # --- docs/ ------------------------------------------------------------------
    docs = os.path.join(repo, "docs")
    pages = []
    if os.path.isdir(docs):
        for root, _, files in os.walk(docs):
            for f in files:
                if f.endswith(".md"):
                    pages.append(os.path.relpath(os.path.join(root, f), repo))
    non_adr = [p for p in pages if not p.startswith("docs/adr/")]
    docs_map = read(repo, "docs/README.md")
    if len([p for p in non_adr if p != "docs/README.md"]) > 1 and docs_map is None:
        r.add("WARN", "docs/", "more than one page and no docs/README.md map")
    linked = (docs_map or "") + (readme or "") + (agents or "")
    orphans = [
        p
        for p in non_adr
        if p != "docs/README.md"
        and os.path.basename(p) not in linked
        and p.removeprefix("docs/") not in linked
        and "/" not in p.removeprefix("docs/")
    ]
    if orphans:
        r.add(
            "WARN",
            "docs/",
            "pages linked from neither docs/README.md, README.md nor AGENTS.md",
            orphans,
        )
    adr_index = read(repo, "docs/adr/README.md")
    adrs = sorted(
        os.path.basename(p) for p in pages if re.match(r"docs/adr/\d{4}-", p) and "0000-" not in p
    )
    if adr_index is not None:
        lack = [a for a in adrs if a not in adr_index]
        if lack:
            r.add("WARN", "docs/adr", "ADRs missing from docs/adr/README.md", lack)
    check_rcapa(repo, readme, pages, r)
    check_standard(repo, cfg, readme, context, pages, r)

    # --- relative links -----------------------------------------------------------
    broken = []
    # the ADR template's links are placeholders (NNNN-title.md)
    for rel in [
        "README.md",
        "AGENTS.md",
        "CONTEXT.md",
        *(p for p in pages if not p.endswith("0000-template.md")),
    ]:
        text = read(repo, rel)
        # an unwritten org-sync stub's links are placeholders too; `standard` reports it
        if not text or is_stub(rel, text):
            continue
        text = re.sub(r"```.*?```", "", text, flags=re.S)
        # the badge row is checked on its own; its nested image links are URLs
        text = re.sub(
            r"<!-- org-sync:begin badges -->.*?<!-- org-sync:end badges -->", "", text, flags=re.S
        )
        for target in LINK.findall(text):
            if re.match(r"^[a-z]+:|^#|^mailto:", target):
                continue
            path = target.split("#")[0]
            if not path:
                continue
            full = os.path.normpath(os.path.join(repo, os.path.dirname(rel), path))
            if not os.path.exists(full):
                broken.append(f"{rel}: {target}")
    if broken:
        r.add("FAIL", "links", "relative links to missing files", broken)
    else:
        r.add("PASS", "links", "every relative link resolves")
    check_ai_facts(repo, r, online, fetch)
    return r


# --- the project's RCAPA flow (ADR-0003) -------------------------------------

RCAPA = "docs/rcapa/README.md"
# every repository has its docs/rcapa/README.md since the rollout (#538), so a
# missing page or README link fails (swarm-routing/.github ADR-0003)
RCAPA_LEVEL = "FAIL"
# image and package listings, not code repositories: no RCAPA page (maintainer
# decision 2026-11-16)
RCAPA_EXEMPT = ("swarm-routing/ns3-dev", "swarm-routing/packages")


def check_rcapa(repo, readme, pages, r):
    """docs/rcapa/README.md exists, the README links it, and it indexes every RCAPA."""
    if repo_slug(repo) in RCAPA_EXEMPT:
        r.add("SKIP", "rcapa", f"{repo_slug(repo)} is an image or package listing: no {RCAPA}")
        return
    index = read(repo, RCAPA)
    if index is None:
        r.add(
            RCAPA_LEVEL,
            "rcapa",
            f"no {RCAPA}: the project's RCAPA flow (org-sync seeds it from templates/rcapa/)",
        )
    else:
        if "TODO" in index:
            r.add("WARN", "rcapa", f"{RCAPA} still has the seed's TODO placeholders")
        files = sorted(
            os.path.basename(p) for p in pages if re.match(r"docs/rcapa/rcapa-[^/]+\.md$", p)
        )
        lack = [f for f in files if f not in index]
        if lack:
            r.add("WARN", "rcapa", f"RCAPAs missing from {RCAPA}'s index", lack)
        else:
            r.add("PASS", "rcapa", f"{RCAPA} exists and indexes every RCAPA")
    if readme is not None:
        if re.search(r"\]\((?:\./)?docs/rcapa/(?:README\.md)?(?:#[^)]*)?\)", FENCE.sub("", readme)):
            r.add("PASS", "rcapa", f"README links {RCAPA}")
        else:
            r.add(
                RCAPA_LEVEL,
                "rcapa",
                f"README does not link {RCAPA} (org-sync's Develop section: org_sync.py apply)",
            )


# --- the documentation standard (docs/documentation-standard.md, ADR-0007, #1043) ---

STANDARD = "swarm-routing/.github docs/documentation-standard.md"
# Report-only: a finding never fails a repository. A check becomes a FAIL only by
# its own PR, after every repository's gap issue for it is closed (ADR-0007).
STANDARD_LEVEL = "WARN"
# org-sync kind -> profile; `[docs] profile` in .github/org-sync.toml overrides it
PROFILES = {
    "protocol": "protocol",
    "c-cpp": "core",
    "python": "tooling",
    "container": "tooling",
    "skills": "tooling",
    "site": "site",
    "data": "data",
}
# the README's own sections, in the standard's order
README_SECTIONS = ("Status", "Quick start", "How it works", "Configuration", "Documentation")
README_REQUIRED = {
    "protocol": README_SECTIONS,
    "adapter": README_SECTIONS,
    "core": README_SECTIONS,
    "tooling": ("Status", "Quick start", "How it works", "Documentation"),
    "site": ("Status", "Quick start", "How it works", "Documentation"),
    "data": ("Status", "Quick start", "How it works", "Documentation"),
}
README_OWN_LINES = 200
DOCS_REQUIRED = {
    "protocol": ("docs/architecture.md", "docs/configuration.md"),
    "adapter": ("docs/architecture.md", "docs/configuration.md"),
    "core": ("docs/architecture.md", "docs/configuration.md"),
}
# a name the standard replaces -> the standard's name
DOCS_SYNONYMS = {
    "docs/config.md": "docs/configuration.md",
    "docs/parameters.md": "docs/configuration.md",
    "docs/design.md": "docs/architecture.md",
    "docs/glossary.md": "CONTEXT.md `## Glossary`",
    "docs/images": "docs/img/",
    "docs/figures": "docs/img/",
    "docs/assets": "docs/img/",
}
CONFIG_COLUMNS = ("default", "unit", "source")
IMG_DIRS = ("docs/img/", "docs/benchmarks/")
IMG_VECTOR = (".svg",)
IMG_RASTER = (".png", ".webp")
IMG_REFUSED = (".jpg", ".jpeg", ".gif")
IMG_SOURCE = (".drawio", ".puml", ".dot", ".mmd", ".py")
IMG_LIMIT = {".svg": 200_000, ".png": 300_000, ".webp": 300_000}
MANAGED_ANY = re.compile(r"<!-- (org-sync|epics):begin\b[^>]*-->.*?<!-- \1:end\b[^>]*-->\n?", re.S)
MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HTML_IMAGE = re.compile(r"<img\b[^>]*>", re.I)
ATTRIBUTE = re.compile(r"AddAttribute\s*\(\s*\"([^\"]+)\"")
DOI_LINK = re.compile(r"https?://(?:dx\.)?doi\.org/(10\.\d{4,9}/[^\s)\]>\"'`]+)", re.I)
API_DOCS = re.compile(r"swarm-routing\.github\.io/[^)\s]+/api/")
SKIP_DIRS = {".git", "build", "cmake-build", "node_modules", "third_party", "vendor"}


def table_rows(text):
    """The Markdown tables of a text: a list of (header cells, rows of cells), lower-cased headers."""
    out, lines = [], FENCE.sub("", text).splitlines()
    i = 0

    def cells(line):
        return [c.strip() for c in line.strip().strip("|").split("|")]

    while i < len(lines) - 1:
        rule = lines[i + 1].strip()  # the header's separator row: only | : - and spaces
        if (
            lines[i].lstrip().startswith("|")
            and "-" in rule
            and "|" in rule
            and set(rule) <= set("|:- ")
        ):
            head, rows = [c.lower() for c in cells(lines[i])], []
            i += 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append(cells(lines[i]))
                i += 1
            out.append((head, rows))
        else:
            i += 1
    return out


def image_refs(repo, rel, text):
    """(alt, repo-relative path) of every local image a Markdown page embeds; badges left out."""
    text = FENCE.sub("", text)
    text = re.sub(
        r"<!-- org-sync:begin badges -->.*?<!-- org-sync:end badges -->", "", text, flags=re.S
    )
    found = [(alt, url) for alt, url in MD_IMAGE.findall(text)]
    for tag in HTML_IMAGE.findall(text):
        src = re.search(r"src=[\"']([^\"']+)[\"']", tag)
        alt = re.search(r"alt=[\"']([^\"']*)[\"']", tag)
        if src:
            found.append((alt.group(1) if alt else "", src.group(1)))
    out = []
    for alt, url in found:
        if re.match(r"^[a-z][a-z0-9+.-]*:|^//|^#", url, re.I):
            continue
        path = unquote(url.split("#")[0].split("?")[0])
        full = os.path.normpath(os.path.join(os.path.dirname(rel), path))
        out.append((alt, full.replace(os.sep, "/")))
    return out


def ns3_attributes(repo):
    """The ns-3 attribute names a repository's own model/ sources register."""
    names = set()
    for root, dirs, files in os.walk(repo):
        # a comparator arm (AntHocNet's ns3/baselines/) is not this repository's configuration
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and d != "baselines"]
        if os.path.basename(root) != "model":
            continue
        for f in files:
            if f.endswith(".cc"):
                names.update(
                    ATTRIBUTE.findall(
                        read(repo, os.path.relpath(os.path.join(root, f), repo)) or ""
                    )
                )
    return names


def is_stub(rel, text):
    """Whether a file is still what org-sync seeded from templates/docs/ or the
    README skeleton (#1043): its stub comment is there, so its text is placeholders."""
    if rel == "README.md":
        return "<!-- README skeleton" in text
    return text.startswith(f"<!-- {rel} stub")


def check_standard(repo, cfg, readme, context, pages, r):
    """The documentation standard: README skeleton, docs/ names, the configuration table, figures."""
    area, level = "standard", STANDARD_LEVEL
    profile = cfg["profile"]
    if cfg["settings_only"] or not profile:
        r.add("SKIP", area, "no documentation profile (settings-only, or no org-sync kind)")
        return
    if profile not in README_REQUIRED:
        r.add(level, area, f"unknown `[docs] profile` `{profile}`", sorted(README_REQUIRED))
        return
    before = len(r.rows)

    # --- README: the profile's sections, in order; its own length; status in its section
    if readme is not None:
        body = FENCE.sub("", readme)
        heads = [h.lower() for h in dev_headings(readme)]
        at = {
            s: next((i for i, h in enumerate(heads) if h.startswith(s.lower())), None)
            for s in README_SECTIONS
        }
        lack = [f"## {s}" for s in README_REQUIRED[profile] if at[s] is None]
        if lack:
            r.add(
                level, area, f"README lacks the `{profile}` profile's sections ({STANDARD})", lack
            )
        found = [at[s] for s in README_SECTIONS if at[s] is not None]
        if found != sorted(found):
            r.add(
                level,
                area,
                "README's standard sections are out of order",
                [f"## {s}" for s in README_SECTIONS if at[s] is not None],
            )
        own = len([x for x in MANAGED_ANY.sub("", readme).splitlines() if x.strip()])
        if own > README_OWN_LINES:
            r.add(
                level,
                area,
                f"README has {own} lines of its own (limit {README_OWN_LINES}, managed sections and "
                "blank lines not counted): move reference material to docs/",
            )
        opening = body.split("\n## ", 1)[0]
        if re.search(r"\*\*(?:Release )?[Ss]tatus:?\*\*", opening):
            r.add(level, area, "README states its status in the opening: move it to `## Status`")
        dmap = read(repo, "docs/README.md") or ""
        if is_stub("docs/README.md", dmap):
            dmap = ""  # the stub's link is a placeholder
        text = "" if is_stub("README.md", readme) else readme  # so is the skeleton's
        if cfg["kind"] in ("protocol", "c-cpp") and not API_DOCS.search(text + dmap):
            r.add(
                level,
                area,
                "neither README.md nor docs/README.md links the class documentation "
                "(https://swarm-routing.github.io/<Project>/api/)",
            )

    # --- docs/: the profile's pages under the standard's names
    lack = [p for p in DOCS_REQUIRED.get(profile, ()) if not os.path.isfile(os.path.join(repo, p))]
    if lack:
        r.add(level, area, f"missing pages of the `{profile}` profile", lack)
    # org-sync seeds the stubs and the README skeleton (#1043); one still opening
    # with its stub comment is unwritten
    stubs = [
        p
        for p in ("README.md", "docs/README.md", *DOCS_REQUIRED.get(profile, ()))
        if is_stub(p, read(repo, p) or "")
    ]
    if stubs:
        r.add(level, area, "still the org-sync stub: replace the placeholders", stubs)
    other = [
        f"{p} -> {std}" for p, std in DOCS_SYNONYMS.items() if os.path.exists(os.path.join(repo, p))
    ]
    if other:
        r.add(level, area, "names the standard replaces", other)
    if context is not None:
        m = re.search(
            r"^## (?:\d+\.\s*)?Glossary[^\n]*\n(.*?)(?=(?:^## )|(?:\Z))", context, re.M | re.S
        )
        if not m or not m.group(1).strip():
            r.add(level, area, "CONTEXT.md has no `## Glossary`, or an empty one")

    # --- docs/configuration.md: one table, a default, a unit and a source per key
    conf = read(repo, "docs/configuration.md")
    if conf is not None:
        tables = [
            (h, rows)
            for h, rows in table_rows(conf)
            if all(any(c in x for x in h) for c in CONFIG_COLUMNS)
        ]
        if not tables:
            r.add(
                level,
                area,
                "docs/configuration.md has no table with the columns name, default, unit, source",
            )
        empty = []
        for head, rows in tables:
            cols = [i for i, x in enumerate(head) if "default" in x or "source" in x]
            for row in rows:
                if any(i >= len(row) or row[i] in ("", "?", "TODO") for i in cols):
                    empty.append(row[0] if row else "")
        if empty:
            r.add(level, area, "docs/configuration.md: keys with no default or no source", empty)
        absent = sorted(
            a for a in ns3_attributes(repo) if not re.search(rf"\b{re.escape(a)}\b", conf)
        )
        if absent:
            r.add(level, area, "ns-3 attributes missing from docs/configuration.md", absent)

    # --- figures: where they live, their format, size, source and alt text
    texts = {rel: read(repo, rel) or "" for rel in ["README.md", *pages]}
    refs = [(rel, alt, path) for rel, t in texts.items() for alt, path in image_refs(repo, rel, t)]
    outside = sorted(
        {
            p
            for _, _, p in refs
            if not p.startswith(IMG_DIRS) and os.path.isfile(os.path.join(repo, p))
        }
    )
    if outside:
        r.add(level, area, "embedded images outside docs/img/ (or docs/benchmarks/)", outside)
    noalt = sorted({f"{rel}: {p}" for rel, alt, p in refs if not alt.strip()})
    if noalt:
        r.add(level, area, "embedded images with no alt text", noalt)
    refused, big, nosource, unused = [], [], [], []
    used = {p for _, _, p in refs}
    for root, dirs, files in os.walk(os.path.join(repo, "docs")):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel_dir = os.path.relpath(root, repo).replace(os.sep, "/")
        manifest = (read(repo, f"{rel_dir}/README.md") or "") + (
            read(repo, "docs/img/README.md") or ""
        )
        for f in sorted(files):
            stem, ext = os.path.splitext(f)
            ext, rel = ext.lower(), f"{rel_dir}/{f}"
            if ext in IMG_REFUSED:
                refused.append(rel)
            if ext not in IMG_VECTOR + IMG_RASTER:
                continue
            size = os.path.getsize(os.path.join(root, f))
            if size > IMG_LIMIT[ext]:
                big.append(f"{rel}: {size // 1000} kB (limit {IMG_LIMIT[ext] // 1000} kB)")
            if not any(stem + e in files for e in IMG_SOURCE) and f not in manifest:
                nosource.append(rel)
            if rel.startswith("docs/img/") and rel not in used:
                unused.append(rel)
    if refused:
        r.add(
            level,
            area,
            "figure formats the standard does not take (SVG, else PNG or WebP)",
            refused,
        )
    if big:
        r.add(level, area, "figures over the size limit", big)
    if nosource:
        r.add(
            level,
            area,
            "figures with no source: a same-stem source file, or a row in the directory's README.md "
            "(or docs/img/README.md) naming the file and what regenerates it",
            nosource,
        )
    if unused:
        r.add(level, area, "figures in docs/img/ that no page embeds", unused)

    # --- researchers: a paper is linked by a DOI the bibliography holds
    bib = read(repo, "docs/references.bib")
    if bib is not None:
        known = bib.lower()
        stray = set()
        for rel, t in texts.items():
            for doi in DOI_LINK.findall(MANAGED_ANY.sub("", FENCE.sub("", t))):
                doi = doi.rstrip(".,;:").lower()
                # a Zenodo DOI is a release record, not literature
                if not doi.startswith("10.5281/zenodo.") and doi not in known:
                    stray.add(f"{rel}: {doi}")
        if stray:
            r.add(
                level,
                area,
                "DOIs linked but not in docs/references.bib (fidelity.py bib entry)",
                sorted(stray),
            )

    if len(r.rows) == before:
        r.add("PASS", area, f"matches the documentation standard (`{profile}` profile)")


# --- the developer guide (#490) ----------------------------------------------


def dev_headings(text):
    """The `##` headings of a Markdown text, outside fenced code blocks."""
    return [h.strip() for h in re.findall(r"^##\s+(.+)$", FENCE.sub("", text), re.M)]


def check_dev_guide(repo, readme, r):
    """docs/development.md exists, has every standard section, and the README links it."""
    guide = read(repo, DEV_GUIDE)
    if guide is None:
        r.add(
            "FAIL",
            "development",
            f"no {DEV_GUIDE}: start from swarm-routing/.github templates/development.md",
        )
    else:
        heads = [h.lower() for h in dev_headings(guide)]
        at = {
            h: next((i for i, x in enumerate(heads) if x.startswith(h.lower())), None)
            for h in DEV_HEADINGS
        }
        lack = [h for h in DEV_HEADINGS if at[h] is None]
        found = [at[h] for h in DEV_HEADINGS if at[h] is not None]
        if lack:
            r.add("FAIL", "development", f"{DEV_GUIDE} lacks standard sections", lack)
        elif found != sorted(found):
            r.add(
                "FAIL",
                "development",
                f"{DEV_GUIDE}'s standard sections are out of order (the template's order)",
                DEV_HEADINGS,
            )
        else:
            r.add("PASS", "development", f"{DEV_GUIDE} has every standard section")
    if readme is not None:
        if re.search(r"\]\((?:\./)?docs/development\.md(?:#[^)]*)?\)", FENCE.sub("", readme)):
            r.add("PASS", "development", f"README links {DEV_GUIDE}")
        else:
            r.add(
                "FAIL",
                "development",
                f"README does not link {DEV_GUIDE} (org-sync's Develop section: org_sync.py apply)",
            )


# --- citation: a released repository cites and is cited like AntHocNet --------


def release_tags(repo):
    try:
        out = subprocess.run(
            ["git", "tag", "-l", "v*"],
            cwd=os.path.abspath(repo),  # a directory, never a command-line argument
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return out.split()


def cff_references(text):
    """CITATION.cff's `references:` entries, each as its text (no YAML parser:
    stdlib only; the org-sync seed writes one `  - type:` line per entry)."""
    m = re.search(r"^references:\n((?:[ \t].*\n?|\n)*)", text, re.M)
    if not m:
        return []
    return [e for e in re.split(r"^  - ", m.group(1), flags=re.M) if e.strip()]


def check_citation(repo, cfg, readme, r):
    """A released repository (a `v*` tag, or `zenodo_concept`) has the DOI badge,
    a CITATION.cff whose `doi:` is the concept, a README section on citing it,
    and, for a protocol, a reference per source with a DOI or the reason it has
    none. The fixes are org-sync's: `citation = true` and `zenodo_concept`, then
    `org_sync.py apply` and `org_sync.py reseed CITATION.cff`."""
    concept, tags = cfg["zenodo_concept"], release_tags(repo)
    cff = read(repo, "CITATION.cff")
    if not concept and not cfg["kind"]:
        # a repository org-sync does not manage (AntHocNet): its CITATION.cff names the concept
        m = re.search(r'^doi:\s*"?10\.5281/zenodo\.(\d+)"?\s*$', cff or "", re.M)
        concept = m.group(1) if m else ""
    if not concept and not tags:
        return  # nothing released: nothing to cite yet
    if not cfg.get("zenodo", True):
        concept = ""  # a CITATION.cff and the citing section only, no DOI
        r.add("PASS", "citation", "no Zenodo archive (`zenodo = false`): no DOI badge expected")
    elif not concept:
        r.add(
            "WARN",
            "citation",
            f"released ({tags[-1]}) but no `zenodo_concept`: once Zenodo has archived it, "
            "read the concept id (zenodo.py status) and set it",
        )
    else:
        doi = f"10.5281/zenodo.{concept}"
        if f"zenodo.org/badge/DOI/{doi}.svg" in (readme or ""):
            r.add("PASS", "citation", "DOI badge")
        else:
            r.add("FAIL", "citation", "no DOI badge for the concept (org_sync.py apply)", [doi])
    if cff is None:
        r.add("FAIL", "citation", "no CITATION.cff (`citation = true`, org_sync.py apply)")
    elif concept:
        m = re.search(r"""^doi:\s*["']?([^"'\s]+)["']?\s*$""", cff, re.M)
        have = m.group(1) if m else None
        if have == f"10.5281/zenodo.{concept}":
            r.add("PASS", "citation", "CITATION.cff `doi:` is the concept DOI")
        else:
            r.add(
                "FAIL",
                "citation",
                f"CITATION.cff `doi:` is {have or 'missing'}, not the concept "
                f"10.5281/zenodo.{concept} (org_sync.py reseed CITATION.cff)",
            )
    # the citing section, to the next heading of its level or above, links CITATION.cff
    sections = re.split(r"^(?=#{1,3} )", readme or "", flags=re.M)
    if any(
        re.match(r"#{2,3} [^\n]*\bcit", sec, re.I) and "(CITATION.cff)" in sec for sec in sections
    ):
        r.add("PASS", "citation", "README says how to cite it")
    else:
        r.add(
            "FAIL",
            "citation",
            "README has no section on citing it that links CITATION.cff "
            "(`citation = true`, org_sync.py apply: Releases & citing)",
        )
    if cfg["kind"] != "protocol" or cff is None:
        return
    refs = cff_references(cff)
    if not refs:
        r.add(
            "WARN",
            "citation",
            "CITATION.cff cites no source this implements "
            "([[references]] in .github/org-sync.toml, then org_sync.py reseed CITATION.cff)",
        )
        return
    bad = [
        (re.search(r"^\s*title:\s*(.+)$", e, re.M) or re.search(r"(.+)", e)).group(1).strip()
        for e in refs
        if not re.search(r"^\s*doi:\s*\S", e, re.M)
        and not (re.search(r"^\s*url:\s*\S", e, re.M) and re.search(r"no doi", e, re.I))
    ]
    # every [[references]] work of .github/org-sync.toml reached CITATION.cff (a seed: reseed it)
    lack = [
        w.get("title", "?")
        for w in cfg["references"]
        if isinstance(w, dict)
        and not any((w.get("doi") or w.get("url") or "\0") in e for e in refs)
    ]
    if lack:
        r.add(
            "FAIL",
            "citation",
            "[[references]] missing from CITATION.cff (org_sync.py reseed CITATION.cff)",
            lack,
        )
    if bad:
        r.add(
            "FAIL",
            "citation",
            "references with neither a doi: nor the reason they have none (no_doi)",
            bad,
        )
    else:
        r.add("PASS", "citation", f"{len(refs)} reference(s), each with a DOI or the reason")


# --- AI files: their facts against the repository (#142) ------------------------

AI_FILES = ("AGENTS.md", "CLAUDE.md", "CONTEXT.md")
MANAGED = re.compile(r"<!-- org-sync:begin (\S+) -->.*?<!-- org-sync:end \1 -->", re.S)
TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "templates")
# the org's repositories: a path next to another one's name is that repository's
ORG_REPOS = (
    "AntHocNet",
    "ARA",
    "BeeAdHoc",
    "HOPNET",
    "Termite",
    "POSANT",
    "BeeSensor",
    "Q-Swarm",
    "benchmarks",
    "sim-containers",
    "swarm-core",
    "swarm-adapter-ns3",
    "swarm-adapter-omnet",
    "sim-tools",
    "swarm-routingd",
    "swarm-web-ui",
    # the names before the 2026-11-22 renames (#672), still in older text
    "ns3-containers",
    "ns3-swarm-core",
    "ns3-tools",
    "papers",
    "skills",
    "swarm-mcp",
    "swarm-routing.github.io",
    "vcpkg-registry",
    "ns3-upstream-report",
    ".github",
)
FOREIGN = re.compile(
    r"\b(?:swarm-routing|danieljoppi)/|\bns-3(?:'s|-dev)?\b|"
    r"\b(?:that|each|every|a|the|its|another) (?:site |protocol |other )?(?:repo|repository|protocol)'s"
    # a name inside a local path (`tools/swarm-mcp/`) is not another repository
    r"|\bthe site's\b|(?<![/\w])\b(?:"
    + "|".join(re.escape(r) for r in ORG_REPOS if not r.startswith("."))
    + r")\b"
)
# top-level directories a repo path may start with even when the directory is gone
KNOWN_TOP = {
    ".github",
    ".claude",
    "core",
    "ns3",
    "tools",
    "docs",
    "site",
    "python",
    "docker",
    "skills",
    "templates",
}
PLANNED_MARK = re.compile(r"\(planned|planned\)|\bplanned:", re.I)
NEGATED = re.compile(r"\b(?:no|never|not|cannot|can't|nothing)\b", re.I)
PLANNED = re.compile(r"planned|not yet|not tracked|will be|once \S+ exists|\(future", re.I)
# an issue reference written as open or blocking: right after one of these words
# (a list of references may sit between), or followed by "(open)" / "is open".
# The list is stripped token by token (opened_before), not by one regex: a
# repeated group over references backtracks exponentially (CodeQL).
OPEN_WORD = re.compile(
    r"(?:\bblocked (?:by|on)|\buntil|\bwaits? (?:on|for)|\bwaiting (?:on|for)|\bdepends on:?"
    r"|\bopen:?|\bgated (?:by|on)|\bexception|\bwhen)$",
    re.I,
)
LIST_SEP = re.compile(r"([\s,/*(])")  # one character: runs pop one at a time
LIST_TOKEN = re.compile(
    r"#\d+|[\w.-]+#\d+|and|or|"
    + "|".join(re.escape(r) for r in ORG_REPOS if not r.startswith(".")),
    re.I,
)
# issue states are read only from the org's public repositories
PRIVATE_REPOS = {"papers"}
SLUG = re.compile(r"^swarm-routing/[A-Za-z0-9_][\w-]*(?:\.[\w-]+)*$")
OPEN_AFTER = re.compile(
    r"^[\s)*]*(?:\(open\)|(?:is|stays|remains|still) open\b|(?:closes|is closed|is fixed|lands)\b)",
    re.I,
)
ISSUE_REF = re.compile(
    r"(?:\b(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)#|\b(?P<name>"
    + "|".join(re.escape(r) for r in ORG_REPOS if not r.startswith("."))
    + r")\s?#|(?<![\w/&])#)(?P<n>\d+)\b"
)
# hand-written text that an org rule has replaced: (pattern, what the org says, its source)
CONTRADICTIONS = (
    (
        re.compile(r"do not open a pull request unless", re.I),
        "every change goes through a PR to main, opened as soon as the branch is pushed",
        "CONTRIBUTING.md § Pull requests; templates/agents/git-workflow.md",
    ),
    (
        re.compile(
            r"\b(?:bot|org-bot|release|commitizen|workflow)s?\b[^.|;\n]{0,80}\bpush(?:es|ed|ing)?"
            r"(?: [\w`-]+){0,3}? (?:to|on) `?main`?|\bpush(?:es|ed|ing)?(?: [\w`-]+){0,3}? (?:to|on)"
            r" `?main`?[^.|;\n]{0,80}\b(?:bot|org-bot|release|commitizen)s?\b",
            re.I,
        ),
        "main takes no direct push, from a bot or a release either: the bump is a PR, the tag follows the merge",
        "CONTRIBUTING.md § Cutting a release; templates/rulesets/",
    ),
    (
        re.compile(
            r"\b(?:merge commit|rebase[- ]and[- ]merge|rebase[- ]merge)s? (?:is|are) (?:used|allowed|enabled)",
            re.I,
        ),
        "PRs are squash-merged, the only merge method enabled",
        "CONTRIBUTING.md § Pull requests",
    ),
)


def template_lines():
    """Every non-blank line of the org-sync templates: text copied from one is managed,
    even in a repository whose copy lost its markers."""
    out = set()
    for root, _, files in os.walk(TEMPLATES):
        for f in files:
            if f.endswith((".md", ".in")):
                with open(os.path.join(root, f), encoding="utf-8") as fh:
                    out.update(x.strip() for x in fh if len(x.strip()) > 20)
    return out


def hand_written(text, tlines):
    """`text` without the org-sync managed sections and template lines, line numbers kept."""
    text = MANAGED.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    return "\n".join("" if line.strip() in tlines else line for line in text.splitlines())


def git_config(repo):
    """The repository's git config text, read from disk (no git subprocess), also
    for a linked worktree (`.git` is a file naming its gitdir and commondir)."""
    dotgit = os.path.join(os.path.abspath(repo), ".git")
    gitdir = dotgit
    if os.path.isfile(dotgit):
        m = re.match(r"gitdir:[ \t]*(\S.*)", read(os.path.dirname(dotgit), ".git") or "")
        if not m:
            return ""
        gitdir = os.path.join(os.path.dirname(dotgit), m.group(1).strip())
        common = (read(gitdir, "commondir") or "").strip()
        if common:
            gitdir = os.path.join(gitdir, common)
    return read(gitdir, "config") or ""


def repo_slug(repo):
    """`swarm-routing/<name>`: `title` in org-sync.toml, else the origin remote's
    name, else the directory's (#365)."""
    title = tomllib.loads(read(repo, ".github/org-sync.toml") or "").get("title", "")
    if re.fullmatch(r"[\w.-]+", str(title)):
        return f"swarm-routing/{title}"
    url, section = "", ""
    for line in git_config(repo).splitlines():
        line = line.strip()
        if line.startswith("["):
            section = line
        elif section == '[remote "origin"]' and line.partition("=")[0].strip() == "url":
            url = line.partition("=")[2].strip()
    m = re.search(r"[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?$", url)
    if m and m.group(1) in ("swarm-routing", "danieljoppi"):
        return f"swarm-routing/{m.group(2)}"
    return f"swarm-routing/{os.path.basename(os.path.abspath(repo))}"


def opened_before(prefix):
    """Whether `prefix` (a clause up to an issue reference) ends in an OPEN_WORD,
    with only other references, `and`/`or` and separators after it."""
    words = LIST_SEP.split(prefix)
    while words and (
        not words[-1] or LIST_SEP.fullmatch(words[-1]) or LIST_TOKEN.fullmatch(words[-1])
    ):
        words.pop()
    return OPEN_WORD.search("".join(words)) is not None


def segments(line):
    """A line split into clauses (table cells, sentences, semicolons)."""
    return [s for s in re.split(r"\s\|\s|\|\s|\s\||(?<=[.;])\s+", line) if s.strip()]


def path_like(token):
    if not token or any(c in token for c in " <>{}*$…,:@=|\\\"'()") or "..." in token:
        return False
    if token.startswith(("/", "~", "-", "#", "http")) or "/" not in token:
        return False
    return bool(re.match(r"^\.?[A-Za-z0-9_][\w.-]*(/[\w.@+-]+)*/?$", token))


def stem_exists(repo, path):
    """`core/ant_message_codec`: a file with that stem somewhere under its top directory."""
    if "." in os.path.basename(path):
        return False
    stem, top = os.path.basename(path), os.path.join(repo, path.split("/")[0])
    if not os.path.isdir(top) or "/" not in path:
        return False
    for _, _, files in os.walk(top):
        if any(os.path.splitext(x)[0] == stem for x in files):
            return True
    return False


def job_names(repo):
    """Workflow job ids and `name:` values, read without a YAML parser."""
    names = set()
    wf = os.path.join(repo, ".github", "workflows")
    if not os.path.isdir(wf):
        return names
    for f in os.listdir(wf):
        text = read(repo, os.path.join(".github", "workflows", f)) or ""
        names.update(re.findall(r"^  ([\w-]+):\s*$", text, re.M))
        names.update(
            n.strip().strip("'\"") for n in re.findall(r"^[ \t]+name:[ \t]*(\S.*)$", text, re.M)
        )
    return names


def gh_issue(slug, n):
    """(state, closed_at) of an issue or PR, or None if it cannot be read."""
    try:
        out = subprocess.run(
            ["gh", "api", f"repos/{slug}/issues/{n}", "--jq", "[.state, .closed_at]"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode:
        return None
    try:
        state, closed = json.loads(out.stdout)
    except ValueError:
        return None
    return state, closed


def check_ai_facts(repo, r, online=False, fetch=None):
    fetch = fetch or gh_issue
    tlines = template_lines()
    slug = repo_slug(repo)
    name = slug.split("/")[1]
    texts = {f: read(repo, f) for f in AI_FILES}
    whole_plan = any(
        re.search(r"layout below is the plan|is the plan;", t or "") for t in texts.values()
    )
    missing, stale, refs, contra, checks = [], [], [], [], []
    cfg_text = read(repo, ".github/org-sync.toml")
    required = set()
    if cfg_text:
        required = set(tomllib.loads(cfg_text).get("settings", {}).get("required_checks", []))
    jobs = job_names(repo)

    # directories a layout block marks planned or untracked: paths under them are exempt
    exempt, layout_all = [], []
    for t in texts.values():
        for d, planned in layout_dirs(t or ""):
            layout_all.append(d)
            if planned:
                exempt.append(d)

    for f, text in texts.items():
        if not text:
            continue
        body = hand_written(text, tlines)
        para, fenced = "", False
        for no, line in enumerate(body.splitlines(), 1):
            if line.startswith("```"):
                fenced, para = not fenced, ""
                continue
            if not line.strip() or line.lstrip().startswith(("|", "#", "- ", "* ")) or fenced:
                para = ""  # a new paragraph, table row, heading or list item
            planned_line = PLANNED.search(line) is not None
            # (a)/(b): paths in backticks, a CLAUDE.md link, a layout line
            cands = [(m.start(), m.group(1).strip()) for m in re.finditer(r"`([^`\n]+)`", line)]
            if f == "CLAUDE.md":
                for m in LINK.finditer(line):
                    t = m.group(1).split("#")[0]
                    if t and not re.match(r"^[a-z]+:", t):
                        cands.append((m.start(), t))
            lay = LAYOUT.match(line) if fenced else None
            if lay:
                cands.append((0, lay.group(1)))
            for pos, tok in cands:
                if not (lay and tok == lay.group(1)) and not path_like(tok):
                    continue
                window = re.split(r"\s\|\s|\|\s|(?<=[.!?])\s+", para + " " + line[:pos])[-1]
                if any(m.group(0) != name for m in FOREIGN.finditer(window)):
                    continue  # another repository's (or ns-3's) file
                path = tok.rstrip("/")
                top = path.split("/")[0]
                exists = os.path.exists(os.path.join(repo, path)) or stem_exists(repo, path)
                if planned_line:
                    sub = any(x != tok and x.startswith(tok) for x in layout_all)
                    # the marker next to this path, not a sentence about markers
                    after = line[pos + len(tok) + 2 : pos + len(tok) + 47]
                    near = line[max(0, pos - 15) : pos] + re.split(r"[.;:](?:\*\*)?\s", after)[0]
                    if exists and (lay or PLANNED_MARK.search(near)) and not sub:
                        stale.append(f"{f}:{no}: `{tok}` is marked planned but exists")
                    continue
                if exists or any(path.startswith(e.rstrip("/")) for e in exempt):
                    continue
                top_exists = os.path.exists(os.path.join(repo, top))
                if not (top_exists or top in KNOWN_TOP):
                    continue
                if whole_plan and not top_exists:
                    continue  # the status says the layout is the plan
                missing.append(f"{f}:{no}: `{tok}`")
            for seg in segments(line):
                # (c): issues written as open or blocking
                qual = slug
                for m in ISSUE_REF.finditer(seg):
                    if m.group("owner"):
                        qual = f"{m.group('owner')}/{m.group('repo')}"
                    elif m.group("name"):
                        qual = f"swarm-routing/{m.group('name')}"
                    qual = qual.replace("danieljoppi/", "swarm-routing/")
                    if not SLUG.match(qual) or qual.split("/")[1] in PRIVATE_REPOS:
                        continue  # never read, or report, another owner's or a private issue
                    if opened_before(seg[: m.start()]) or OPEN_AFTER.match(seg[m.end() :]):
                        refs.append((f, no, qual, int(m.group("n")), seg.strip()))
                # (e): checks called required, named in the same clause
                if re.search(r"\brequired (?:status )?checks?\b|\bis (?:a )?required\b", seg, re.I):
                    for m in re.finditer(r"`([^`\n]+)`", seg):
                        c = m.group(1)
                        if (
                            path_like(c)
                            or not re.match(r"^[A-Za-z][\w .:/()-]*$", c)
                            or len(c) > 60
                        ):
                            continue
                        known = (
                            c in required
                            or c in jobs
                            or any(x.strip() in jobs for x in c.split("/"))
                        )
                        if not known and (required or jobs):
                            checks.append(f"{f}:{no}: `{c}`")
            # (d): contradictions with org rules
            for pat, says, source in CONTRADICTIONS:
                m = pat.search(line)
                if m and not (
                    pat is not CONTRADICTIONS[0][0]
                    and NEGATED.search(line[max(0, m.start() - 12) : m.end()])
                ):
                    contra.append(f"{f}:{no}: {line.strip()[:100]} — the org: {says} ({source})")
            para = (para + " " + line).strip()

    if missing:
        r.add(
            "WARN", "AI files", "paths that do not exist (fix them, or mark them planned)", missing
        )
    if stale:
        r.add("WARN", "AI files", "planned paths that exist (drop the planned marker)", stale)
    if contra:
        r.add("WARN", "AI files", "text that contradicts an org rule", contra)
    if checks:
        r.add(
            "WARN",
            "AI files",
            "checks called required that are neither in required_checks nor a workflow job",
            checks,
        )
    if not online:
        if refs:
            r.add(
                "INFO",
                "AI files",
                f"{len(refs)} issue reference(s) written as open not checked (offline; pass --online)",
            )
    else:
        closed, unread, seen = [], [], {}
        for f, no, qual, n, seg in refs:
            key = (qual, n)
            if key not in seen:
                seen[key] = fetch(qual, n)
            got = seen[key]
            ref = f"#{n}" if qual == slug else f"{qual}#{n}"
            if got is None:
                unread.append(f"{f}:{no}: {ref}")
            elif got[0] == "closed":
                closed.append(f"{f}:{no}: {ref} closed {(got[1] or '')[:10]} — {seg[:90]}")
        if closed:
            r.add("WARN", "AI files", "issues written as open or blocking that are closed", closed)
        if unread:
            r.add("INFO", "AI files", "issue references that could not be read", unread)
    if not (missing or stale or contra or checks):
        r.add("PASS", "AI files", "every path, planned marker, rule and check name holds")


# --- self-test -------------------------------------------------------------------------


def self_test():
    failures = []

    def expect(name, cond):
        if not cond:
            failures.append(name)

    # every org repository, the ones created on 2026-11-22 included, names another repository's path
    expect(
        "org repos",
        all(
            FOREIGN.search(f"see {r}")
            for r in ("swarm-adapter-omnet", "swarm-core", "sim-tools", "swarm-mcp")
        ),
    )
    # ... but not when the name is a directory of a local path (skills' tools/swarm-mcp/)
    expect("local path", FOREIGN.search("`tools/swarm-mcp/` uses ") is None)

    agents_ok = "# AGENTS.md\n\n" + "".join(f"## {h}\n\ntext\n\n" for h in AGENTS_HEADINGS)
    agents_ok = agents_ok.replace(
        "## What this repo is\n\ntext",
        "## What this repo is\n\n**Status: building.**\n\n```\ncore/   the core\nns3/   (planned) module\n```",
    )
    readme_ok = (
        "# ARA\n\n<!-- org-sync:begin badges -->\n| Group | Badges |\n| --- | --- |\n| Build | [![CI](https://x/b.svg)](https://x/a) |\n<!-- org-sync:end badges -->\n\n"
        "ARA is an ant-colony routing protocol for MANETs. It runs on ns-3 and in the browser. "
        "**Status: building.**\n\n"
        "See [its page](https://swarm-routing.github.io/projects/ARA/), the image "
        "`ghcr.io/swarm-routing/ns3-dev` and [AGENTS.md](AGENTS.md)\n\n"
        "Develop: [docs/development.md](docs/development.md)\n\n"
        "RCAPA: [docs/rcapa/README.md](docs/rcapa/README.md)\n\n"
        "## Status\n\nBuilding.\n\n## Quick start\n\nRun it.\n\n## How it works\n\nAnts.\n\n"
        "## Configuration\n\n[docs/configuration.md](docs/configuration.md)\n\n"
        "## Documentation\n\n[classes](https://swarm-routing.github.io/ARA/api/), "
        "[architecture](docs/architecture.md)\n\n"
        "```\ncore/   the core\n```\n\n## Epics\n\nx\n\n## License\n\n[LICENSING.md](LICENSING.md)\n"
    )
    conf_ok = (
        "# Configuration\n\n| Name | Default | Unit | Source |\n|---|---|---|---|\n"
        "| `HelloInterval` | 1 | s | [paper](https://doi.org/10.1000/ara) §3 |\n"
    )
    base = {
        "README.md": readme_ok,
        "AGENTS.md": agents_ok,
        "CLAUDE.md": "@AGENTS.md\n",
        "CONTEXT.md": "# CONTEXT\n\n## Current state\n\nBuilding.\n\n## Glossary\n\n- ant: a packet\n",
        "LICENSING.md": "x\n",
        ".github/org-sync.toml": 'kind = "protocol"\ntitle = "ARA"\n',
        "core/a.cc": "x\n",
        "docs/README.md": "# Map\n\n[fidelity](fidelity.md) [architecture.md](architecture.md) "
        "[configuration.md](configuration.md)\n",
        "docs/architecture.md": "# Architecture\n",
        "docs/configuration.md": conf_ok,
        "docs/references.bib": "@article{ara, doi = {10.1000/ara}}\n",
        "docs/fidelity.md": "# F\n",
        DEV_GUIDE: "# Developer guide\n\n" + "".join(f"## {h}\n\ntext\n\n" for h in DEV_HEADINGS),
        "docs/adr/README.md": "| [0001](0001-x.md) | x |\n",
        "docs/rcapa/README.md": "# RCAPA\n\n| ID | RCAPA |\n|----|-------|\n",
        "docs/adr/0001-x.md": "# x\n",
    }

    def repo(changes=None, drop=(), **kw):
        d = tempfile.mkdtemp()
        files = {**base, **(changes or {})}
        for p, t in files.items():
            if p in drop:
                continue
            os.makedirs(os.path.dirname(os.path.join(d, p)) or d, exist_ok=True)
            with open(os.path.join(d, p), "w") as f:
                f.write(t)
        return check(d, **kw)

    def has(rep, level, needle):
        return any(x["level"] == level and needle in x["msg"] for x in rep.rows)

    ok = repo()
    expect(
        "a standard repo passes clean",
        not ok.fail and not any(x["level"] == "WARN" for x in ok.rows),
    )
    # --- the documentation standard (#1043): report-only, a finding never fails
    expect("the standard passes", has(ok, "PASS", "matches the documentation standard"))

    def std(rep, needle, item=None):
        return any(
            x["area"] == "standard"
            and x["level"] == STANDARD_LEVEL
            and needle in x["msg"]
            and (item is None or any(item in i for i in x["items"]))
            for x in rep.rows
        )

    r = repo({"README.md": readme_ok.replace("## Quick start\n\nRun it.\n\n", "")})
    expect("a missing README section is reported", std(r, "lacks the `protocol`", "## Quick start"))
    expect("... and never fails", not r.fail)
    r = repo(
        {
            "README.md": readme_ok.replace("## Configuration\n\n[docs", "## Parameters\n\n[docs"),
            ".github/org-sync.toml": 'kind = "python"\ntitle = "ARA"\n',
        }
    )
    expect("tooling needs no Configuration section", not std(r, "lacks the"))
    r = repo(
        {
            "README.md": readme_ok.replace("## Configuration\n\n[docs", "## Parameters\n\n[docs"),
            ".github/org-sync.toml": 'kind = "python"\ntitle = "ARA"\n[docs]\nprofile = "adapter"\n',
        }
    )
    expect("`[docs] profile` overrides the kind", std(r, "lacks the `adapter`", "## Configuration"))
    r = repo({".github/org-sync.toml": 'kind = "protocol"\ntitle = "ARA"\n[docs]\nprofile = "x"\n'})
    expect("an unknown profile is reported", std(r, "unknown `[docs] profile`"))
    r = repo(
        {
            "README.md": readme_ok.replace("## Status\n\nBuilding.\n\n", "").replace(
                "## Documentation", "## Status\n\nBuilding.\n\n## Documentation"
            )
        }
    )
    expect("sections out of order are reported", std(r, "out of order"))
    r = repo({"README.md": readme_ok.replace("```\ncore/", "```\n" + "x\n" * 201 + "core/")})
    expect(
        "a heading in a code block is no section; long READMEs are reported",
        std(r, "lines of its own"),
    )
    r = repo(
        {
            "README.md": readme_ok
            + "\n<!-- org-sync:begin citing -->\n"
            + "x\n" * 201
            + "<!-- org-sync:end citing -->\n"
        }
    )
    expect("managed sections do not count toward the length", not std(r, "lines of its own"))
    r = repo({"README.md": readme_ok.replace("**Status: building.**", "**Status:** building.")})
    expect("status in the opening is reported", std(r, "status in the opening"))
    r = repo(
        {
            "README.md": readme_ok.replace(
                "https://swarm-routing.github.io/ARA/api/", "docs/fidelity.md"
            )
        }
    )
    expect("no class documentation link is reported", std(r, "class documentation"))
    r = repo(drop=("docs/configuration.md",))
    expect("a missing profile page is reported", std(r, "missing pages", "docs/configuration.md"))
    r = repo({"docs/architecture.md": "<!-- docs/architecture.md stub. Replace -->\n# A\n"})
    expect(
        "an unwritten stub is reported", std(r, "still the org-sync stub", "docs/architecture.md")
    )
    r = repo({"README.md": readme_ok + "<!-- README skeleton, `protocol` profile -->\n"})
    expect(
        "an unwritten README skeleton is reported", std(r, "still the org-sync stub", "README.md")
    )
    expect("a written page is not a stub", not std(repo(), "still the org-sync stub"))
    r = repo(
        {"docs/architecture.md": "<!-- docs/architecture.md stub -->\n[x](../<path/to/file.h>)\n"}
    )
    expect("a stub's placeholder links are not broken links", not has(r, "FAIL", "relative links"))
    r = repo(
        {
            "README.md": readme_ok.replace(
                "https://swarm-routing.github.io/ARA/api/", "docs/fidelity.md"
            ),
            "docs/README.md": "<!-- docs/README.md stub -->\n(https://swarm-routing.github.io/ARA/api/)\n",
        }
    )
    expect("the stub map's class documentation link does not count", std(r, "class documentation"))
    r = repo({"docs/design.md": "# D\n", "docs/images/a.txt": "x\n"})
    expect(
        "replaced names are reported with the standard's",
        std(r, "names the standard replaces", "docs/design.md -> docs/architecture.md")
        and std(r, "names the standard replaces", "docs/images -> docs/img/"),
    )
    r = repo(
        {
            "CONTEXT.md": "# CONTEXT\n\n## Current state\n\nBuilding.\n\n## Glossary\n\n## Open questions\n"
        }
    )
    expect("an empty glossary is reported", std(r, "Glossary"))
    r = repo(
        {"docs/configuration.md": "# Configuration\n\n| Name | Default |\n|---|---|\n| a | 1 |\n"}
    )
    expect(
        "a configuration table without unit and source is reported",
        std(r, "no table with the columns"),
    )
    r = repo({"docs/configuration.md": conf_ok + "| `Ttl` | 3 | hops | |\n"})
    expect("a key with no source is reported", std(r, "no default or no source", "`Ttl`"))
    r = repo(
        {
            "ns3/ara/model/ara.cc": '.AddAttribute("HelloInterval", "x")\n.AddAttribute(\n  "AntTtl", "x")\n',
            "third_party/gpsr/model/gpsr.cc": '.AddAttribute("Vendored", "x")\n',
            "ns3/baselines/aomdv/model/aomdv.cc": '.AddAttribute("Vendored", "x")\n',
        }
    )
    expect(
        "an ns-3 attribute missing from the table is reported; a vendored or baseline one is not",
        std(r, "ns-3 attributes missing", "AntTtl")
        and not std(r, "ns-3 attributes missing", "HelloInterval")
        and not std(r, "ns-3 attributes missing", "Vendored"),
    )
    fig = {
        "docs/architecture.md": "# Architecture\n\n![The layers, core under adapter](img/layers.svg)\n",
        "docs/img/layers.svg": "<svg/>\n",
        "docs/img/layers.puml": "@startuml\n",
    }
    r = repo(fig)
    expect(
        "a figure with its source and alt text passes",
        has(r, "PASS", "matches the documentation standard"),
    )
    r = repo({k: v for k, v in fig.items() if not k.endswith(".puml")})
    expect(
        "a figure with no source is reported",
        std(r, "figures with no source", "docs/img/layers.svg"),
    )
    r = repo(
        {
            **{k: v for k, v in fig.items() if not k.endswith(".puml")},
            "docs/img/README.md": "| layers.svg | `make figures` | the layers |\n",
        }
    )
    expect("a manifest row is a source", not std(r, "figures with no source"))
    r = repo({**fig, "docs/architecture.md": "# Architecture\n\n![](img/layers.svg)\n"})
    expect("empty alt text is reported", std(r, "no alt text", "docs/img/layers.svg"))
    r = repo(
        {
            **fig,
            "docs/architecture.md": '# Architecture\n\n<img src="img/layers.svg" width="400">\n',
        }
    )
    expect("an <img> with no alt is reported", std(r, "no alt text"))
    r = repo({**fig, "docs/architecture.md": "# Architecture\n"})
    expect("an unused figure is reported", std(r, "no page embeds", "docs/img/layers.svg"))
    r = repo(
        {
            "docs/architecture.md": "# Architecture\n\n![The layers](pics/layers.png)\n",
            "docs/pics/layers.png": "x" * 300_001,
            "docs/pics/layers.py": "x\n",
            "docs/pics/photo.jpg": "x\n",
        }
    )
    expect(
        "a figure elsewhere, over the limit or a JPEG is reported",
        std(r, "outside docs/img/", "docs/pics/layers.png")
        and std(r, "over the size limit", "docs/pics/layers.png")
        and std(r, "formats the standard does not take", "docs/pics/photo.jpg"),
    )
    r = repo(
        {
            "docs/architecture.md": "# Architecture\n\n[AODV](https://doi.org/10.1000/aodv). "
            "[ARA](https://doi.org/10.1000/ARA), [us](https://doi.org/10.5281/zenodo.1)\n"
        }
    )
    expect(
        "a DOI outside the bibliography is reported; one in it and a Zenodo record are not",
        std(r, "not in docs/references.bib", "10.1000/aodv")
        and not std(r, "not in docs/references.bib", "10.1000/ara")
        and not std(r, "not in docs/references.bib", "zenodo"),
    )
    r = repo({".github/org-sync.toml": "[settings]\nrequired_checks = []\n"})
    expect(
        "a settings-only repository skips the standard", has(r, "SKIP", "no documentation profile")
    )
    r = repo(
        {
            "README.md": readme_ok.replace(
                "<!-- org-sync:begin badges -->\n| Group | Badges |\n| --- | --- |\n| Build | [![CI](https://x/b.svg)](https://x/a) |\n<!-- org-sync:end badges -->\n",
                "",
            )
        }
    )
    expect("no badge row fails", has(r, "FAIL", "badge row"))
    expect(
        "org-sync's table passes with its groups",
        has(ok, "PASS", "badge table: 1 badge(s) in 1 group(s): Build"),
    )
    table = "| Group | Badges |\n| --- | --- |\n| Build | [![CI](https://x/b.svg)](https://x/a) |\n"
    for name, bad in (
        ("a badge row that is not a table", "[![CI](https://x/b.svg)](https://x/a)\n"),
        ("an unknown group", table.replace("| Build |", "| Misc |")),
        (
            "groups out of order",
            table + "| Quality | [![codecov](https://x/c.svg)](https://x/c) |\n"
            "| Build | [![CI](https://x/d.svg)](https://x/d) |\n",
        ),
        ("a row without a badge", table + "| Trust | soon |\n"),
        ("a third column", table.replace("(https://x/a) |", "(https://x/a) | extra |")),
    ):
        r = repo({"README.md": readme_ok.replace(table, bad)})
        expect(f"{name} fails", has(r, "FAIL", "not org-sync's grouped table"))
    r = repo(
        {
            "README.md": readme_ok.replace(
                "<!-- org-sync:end badges -->\n",
                "<!-- org-sync:end badges -->\n[![Sponsor](https://img.shields.io/github/sponsors/x)]"
                "(https://github.com/sponsors/x)\n[![Screenshot](docs/shot.png)](docs/shot.png)\n",
            )
        }
    )
    expect(
        "a hand-written badge outside the table fails, naming it; a linked screenshot does not",
        has(r, "FAIL", "1 badge(s) outside the org-sync table")
        and any(x["items"] == ["Sponsor"] for x in r.rows if x["level"] == "FAIL"),
    )
    for name, after in (
        (
            "an unlinked badge after the table",
            "![Top language](https://img.shields.io/github/languages/top/x)\n",
        ),
        (
            "an HTML badge after the table",
            '<a href="#"><img src="https://img.shields.io/badge/a-b-blue" alt="A"></a>\n',
        ),
    ):
        r = repo(
            {
                "README.md": readme_ok.replace(
                    "<!-- org-sync:end badges -->\n", "<!-- org-sync:end badges -->\n" + after
                )
            }
        )
        expect(f"{name} fails", has(r, "FAIL", "1 badge(s) outside the org-sync table"))
    cov = "[![codecov](https://codecov.io/gh/x/y/branch/main/graph/badge.svg)](https://codecov.io/gh/x/y)"
    ns3 = "[![Runs on ns-3](https://img.shields.io/badge/runs%20on-ns--3-informational)](https://www.nsnam.org)"
    for name, row, item in (
        ("the same badge twice", f"| Quality | {cov} {cov} |\n", "codecov (repeats codecov)"),
        (
            "two coverage badges (Codecov and a coverage endpoint)",
            f"| Quality | {cov} [![Core coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fx%2Fcoverage.json)](https://x) |\n",
            "Core coverage (repeats codecov)",
        ),
        (
            "two badges of one shields label",
            f"| Stack | {ns3} [![Simulators](https://img.shields.io/badge/runs%20on-ns--3%20%C2%B7%20WebAssembly-informational)](#) |\n",
            "Simulators (repeats Runs on ns-3)",
        ),
    ):
        r = repo({"README.md": readme_ok.replace(table, table + row)})
        expect(
            f"{name} fails, naming the repeat",
            has(r, "FAIL", "repeat a badge or its metric")
            and any(item in x["items"] for x in r.rows if x["level"] == "FAIL"),
        )
    expect("one badge per metric passes", not has(ok, "FAIL", "repeat a badge"))
    ci_cov = (
        "[![CI](https://github.com/x/y/actions/workflows/coverage.yml/badge.svg)]"
        "(https://github.com/x/y/actions/workflows/coverage.yml)"
    )
    r = repo(
        {
            "README.md": readme_ok.replace(table, table + f"| Quality | {cov} |\n").replace(
                "[![CI](https://x/b.svg)](https://x/a)", ci_cov
            )
        }
    )
    expect(
        "a CI badge of a coverage.yml workflow beside Codecov is no repeat",
        not has(r, "FAIL", "repeat a badge"),
    )
    bugs = (
        "[![Bugs](https://sonarcloud.io/api/project_badges/measure?project=x&metric=bugs)]"
        "(https://sonarcloud.io/summary/new_code?id=x)"
    )
    r = repo({"README.md": readme_ok.replace(table, table + f"| Quality | {bugs} {bugs} |\n")})
    expect("the same Sonar badge twice fails", has(r, "FAIL", "repeat a badge or its metric"))
    for name, after in (
        ("a Sonar badge after the table", bugs + "\n"),
        (
            "a titled Markdown badge after the table",
            '![A](https://img.shields.io/badge/a-b-blue "t")\n',
        ),
        (
            "an HTML badge in single quotes after the table",
            "<img src='https://img.shields.io/badge/a-b-blue'>\n",
        ),
    ):
        r = repo(
            {
                "README.md": readme_ok.replace(
                    "<!-- org-sync:end badges -->\n", "<!-- org-sync:end badges -->\n" + after
                )
            }
        )
        expect(f"{name} fails", has(r, "FAIL", "1 badge(s) outside the org-sync table"))
    for fence in ("```", "~~~", "````"):
        example = f"{fence}md\n![Example](https://img.shields.io/badge/e-x-blue)\n```\n{fence}\n"
        r = repo(
            {
                "README.md": readme_ok.replace(
                    "<!-- org-sync:end badges -->\n", "<!-- org-sync:end badges -->\n\n" + example
                )
            }
        )
        expect(
            f"a badge inside a {fence} fence (even holding a shorter or other fence) is code, not a badge",
            not has(r, "FAIL", "outside the org-sync table"),
        )
    r = repo(drop=("README.md",))
    expect("no README fails", has(r, "FAIL", "no README.md"))
    r = repo({"README.md": "ARA\n\n" + readme_ok})
    expect("a README not starting with a title fails", has(r, "FAIL", "`# Title`"))
    r = repo(drop=("AGENTS.md",))
    expect(
        "no AGENTS.md fails",
        any(
            x["level"] == "FAIL" and x["area"] == "AGENTS.md" and x["msg"] == "missing"
            for x in r.rows
        ),
    )
    r = repo(drop=("CLAUDE.md",))
    expect("no CLAUDE.md fails", has(r, "FAIL", "@AGENTS.md"))
    r = repo(
        {
            "README.md": readme_ok.replace(
                "ARA is an ant-colony routing protocol for MANETs. It runs on ns-3 and in the browser. ",
                "",
            )
        }
    )
    expect("no explanation warns", has(r, "WARN", "no explanation"))
    r = repo(
        {
            "README.md": readme_ok.replace(
                "https://swarm-routing.github.io/projects/ARA/", "https://example.org"
            ).replace("https://swarm-routing.github.io/ARA/api/", "https://example.org/api/")
        }
    )
    expect("no site link warns", has(r, "WARN", "page on the site"))
    r = repo(
        {
            "README.md": readme_ok.replace(
                "https://swarm-routing.github.io/projects/ARA/",
                "https://swarm-routing.github.io/arena/ARA/",
            )
        }
    )
    expect(
        "the page's old address still passes (it redirects, #361)",
        has(r, "PASS", "links its page on the site"),
    )
    r = repo({"README.md": readme_ok.replace("`ghcr.io/swarm-routing/ns3-dev`", "the image")})
    expect("a protocol repo without the image link warns", has(r, "WARN", "ns-3 image"))
    r = repo(
        {
            ".github/org-sync.toml": 'kind = "data"\ntitle = "ARA"\n',
            "README.md": readme_ok.replace("`ghcr.io/swarm-routing/ns3-dev`", "x"),
        }
    )
    expect("a data repo needs no image link", not has(r, "WARN", "ns-3 image"))
    r = repo(
        {"README.md": readme_ok.replace("core/   the core", "core/   the core\nweb/   the site")}
    )
    expect("a layout dir that does not exist warns", has(r, "WARN", "layout names"))
    r = repo({"AGENTS.md": agents_ok.replace("ns3/   (planned) module", "ns3/   module")})
    expect("an unmarked missing AGENTS layout dir warns", has(r, "WARN", "layout names"))
    expect("…and a planned one does not (base)", not has(ok, "WARN", "layout names"))
    r = repo({"README.md": readme_ok.replace("## Epics\n\nx\n\n", "")})
    expect("a missing Epics section warns", has(r, "WARN", "missing"))
    r = repo({"README.md": readme_ok.replace("**Status: building.**", "**Status: empty.**")})
    expect("a status that disagrees with AGENTS.md warns", has(r, "WARN", "disagrees"))
    # the sentence counts, not its first word (#365)
    for line, agree in (
        ("**Status:** the core is building in `core/`.", True),
        ("**Status:** the org's Phase 3;\nthe core is building.", True),
        ("**Status:** the core is empty.", False),
        ("**Status:** the core is not yet building.", False),
        ("**Status:** the core is building, not released.", True),
    ):
        r = repo({"README.md": readme_ok.replace("**Status: building.**", line)})
        expect(f"{line} agrees: {agree}", has(r, "WARN", "disagrees") != agree)
    # the name is the origin remote's, whatever the directory is called (#365)
    for origin, page in (("", "/projects/tmp"), (".github", "/projects/org-commons/")):
        r = repo(
            {
                ".github/org-sync.toml": "[settings]\n",
                ".git/config": f'[remote "origin"]\n\turl = https://github.com/swarm-routing/{origin}\n',
                "README.md": "# x\n",
            }
        )
        expect(f"origin `{origin}`: the site page is {page}", has(r, "WARN", page))
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, ".git"))
        os.makedirs(os.path.join(tmp, ".github"))
        for rel, body in (
            (".git/config", '[remote "origin"]\n\turl = https://github.com/swarm-routing/old\n'),
            (".github/org-sync.toml", 'title = "new"\n'),
        ):
            with open(os.path.join(tmp, rel), "w", encoding="utf-8") as f:
                f.write(body)
        expect("the title goes before the origin's name", repo_slug(tmp) == "swarm-routing/new")
    same = [
        status(f"**Status:** building; {x}.")[1] for x in ("no known bugs", "no bugs are known")
    ]
    expect("a negation in another word order agrees", not statuses_disagree(*same))
    tests = [status(f"**Status:** building; {x}.")[1] for x in ("no tests", "tests")]
    expect("no tests is not tests", statuses_disagree(*tests))
    r = repo({"AGENTS.md": agents_ok.replace("## Agent skills", "## Skills")})
    expect("a missing AGENTS section fails", has(r, "FAIL", "org's sections"))
    # #490: docs/development.md with the standard sections, linked from the README
    expect(
        "the developer guide passes (base)",
        has(ok, "PASS", "has every standard section") and has(ok, "PASS", "README links"),
    )
    r = repo(drop=(DEV_GUIDE,))
    expect("a missing docs/development.md fails", has(r, "FAIL", "no docs/development.md"))
    r = repo({DEV_GUIDE: base[DEV_GUIDE].replace("## CI map\n", "## CI\n")})
    expect(
        "a guide missing a standard section fails, naming it",
        any(x["level"] == "FAIL" and "CI map" in x["items"] for x in r.rows),
    )
    r = repo({DEV_GUIDE: base[DEV_GUIDE].replace("## Release\n", "```\n## Release\n```\n")})
    expect("a heading inside a code block does not count", has(r, "FAIL", "lacks standard"))
    r = repo({DEV_GUIDE: base[DEV_GUIDE].replace("## Build\n", "## Build and install\n")})
    expect("a standard heading may go on (Build and install)", not r.fail)
    r = repo({"README.md": readme_ok.replace("[docs/development.md](docs/development.md)", "x")})
    expect("a README that does not link the guide fails", has(r, "FAIL", "does not link"))
    r = repo(
        {
            "README.md": readme_ok.replace(
                "[docs/development.md](docs/development.md)",
                "\n```\n[docs/development.md](docs/development.md)\n```\n",
            )
        }
    )
    expect("a link inside a code block does not count", has(r, "FAIL", "does not link"))
    swapped = base[DEV_GUIDE].replace("## Build\n", "## @@\n").replace("## Test\n", "## Build\n")
    r = repo({DEV_GUIDE: swapped.replace("## @@\n", "## Test\n")})
    expect("standard sections out of order fail", has(r, "FAIL", "out of order"))
    extra = base[DEV_GUIDE].replace("## Run\n", "## Our own section\n\nx\n\n## Run\n")
    expect("a repository's own section between them passes", not repo({DEV_GUIDE: extra}).fail)
    with open(os.path.join(ORG_ROOT, "templates", "development.md"), encoding="utf-8") as f:
        expect(
            "templates/development.md has exactly DEV_HEADINGS, in order",
            tuple(dev_headings(f.read())) == DEV_HEADINGS,
        )
    with open(os.path.join(ORG_ROOT, "templates", "readme-develop.md"), encoding="utf-8") as f:
        expect(
            "org-sync's Develop section passes the README link check",
            re.search(r"\]\(docs/development\.md\)", f.read()) is not None,
        )
    # #277, #793: AGENTS.md's size budget (org-sync sections FAIL; own text, settings-only WARN)
    expect("…a small AGENTS.md is within its budget", has(ok, "PASS", "size budget"))
    big = "x" * (AGENTS_OWN_BUDGET + 1)
    r = repo({"AGENTS.md": agents_ok + big + "\n"})
    expect("own text over its budget warns", has(r, "WARN", "size budget") and not r.fail)
    org_block = (
        "<!-- org-sync:begin rules -->\n"
        + "y" * AGENTS_ORG_BUDGET
        + "\n<!-- org-sync:end rules -->\n"
    )
    r = repo({"AGENTS.md": agents_ok + org_block})
    expect("org-sync sections over their budget fail", has(r, "FAIL", "over their budget"))
    r = repo({"AGENTS.md": agents_ok + org_block.replace("y" * 1000, "y" * 10)})
    expect(
        "…sections under it pass, own text unchanged",
        not r.fail and has(r, "PASS", "size budget") and not has(r, "WARN", "size budget"),
    )
    rendered = rendered_agents_sections()
    expect(
        f"templates/agents/ render under the org budget ({org_section_bytes(rendered):,} B "
        f"<= {AGENTS_ORG_BUDGET:,}, the largest dependency section included)",
        "org-sync:begin dependencies" in rendered
        and 0 < org_section_bytes(rendered) <= AGENTS_ORG_BUDGET,
    )
    settings = {".github/org-sync.toml": "[settings]\nmerge_queue = true\n"}
    r = repo({**settings, "AGENTS.md": agents_ok + "z" * AGENTS_SETTINGS_ONLY_BUDGET})
    expect(
        "a settings-only AGENTS.md over its whole-file budget warns", has(r, "WARN", "size budget")
    )
    # a settings-only repository (the template source) skips both adopter checks (#320)
    bare = {
        "README.md": readme_ok.replace(
            "<!-- org-sync:begin badges -->\n| Group | Badges |\n| --- | --- |\n| Build | [![CI](https://x/b.svg)](https://x/a) |\n<!-- org-sync:end badges -->\n",
            "",
        ),
        "AGENTS.md": agents_ok.replace("## Agent skills", "## Skills"),
    }
    r = repo({**bare, ".github/org-sync.toml": "[settings]\nmerge_queue = true\n"})
    expect(
        "a settings-only repo skips the badge row and the org sections",
        has(r, "SKIP", "badge row")
        and has(r, "SKIP", "org sections")
        and not has(r, "FAIL", "badge row")
        and not has(r, "FAIL", "org's sections"),
    )
    r = repo({**bare, ".github/org-sync.toml": 'kind = "protocol"\ntitle = "ARA"\n[settings]\n'})
    expect(
        "…an adopter with [settings] still fails both",
        has(r, "FAIL", "badge row") and has(r, "FAIL", "org's sections"),
    )
    r = repo({"CLAUDE.md": "nothing\n"})
    expect("CLAUDE.md without @AGENTS.md fails", has(r, "FAIL", "@AGENTS.md"))
    r = repo({"CONTEXT.md": "**Status: empty.** Describe the repository here.\n"})
    expect("a seed CONTEXT.md in a repo with code warns", has(r, "WARN", "seed placeholder"))
    r = repo({"docs/extra.md": "# E\n"})
    expect("an orphan docs page warns", has(r, "WARN", "linked from neither"))
    r = repo({"docs/second.md": "# S\n"}, drop=("docs/README.md",))
    expect("two docs pages and no map warns", has(r, "WARN", "no docs/README.md"))
    r = repo({})
    expect(
        "the rcapa flow and the README's link pass",
        has(r, "PASS", "indexes every RCAPA") and has(r, "PASS", "README links docs/rcapa"),
    )
    r = repo({}, drop=("docs/rcapa/README.md",))
    expect("no docs/rcapa/README.md fails", has(r, "FAIL", "no docs/rcapa"))
    r = repo(
        {".github/org-sync.toml": 'kind = "protocol"\ntitle = "ns3-dev"\n'},
        drop=("docs/rcapa/README.md",),
    )
    expect(
        "an exempt listing (ns3-dev) skips the rcapa checks",
        has(r, "SKIP", "image or package listing") and not has(r, "FAIL", "docs/rcapa"),
    )
    r = repo({"docs/rcapa/rcapa-x.md": "# AHN-001\n"})
    expect("an RCAPA missing from the index warns", has(r, "WARN", "missing from docs/rcapa"))
    r = repo({"docs/rcapa/README.md": "# RCAPA\n\n| Published as | TODO |\n"})
    expect("the seed's TODOs warn", has(r, "WARN", "TODO placeholders"))
    r = repo(
        {"README.md": readme_ok.replace("RCAPA: [docs/rcapa/README.md](docs/rcapa/README.md)", "")}
    )
    expect(
        "a README without the link to docs/rcapa fails", has(r, "FAIL", "does not link docs/rcapa")
    )
    r = repo({"docs/adr/0002-y.md": "# y\n"})
    expect("an ADR missing from the index warns", has(r, "WARN", "missing from docs/adr"))
    r = repo({"README.md": readme_ok + "\n[gone](docs/gone.md)\n"})
    expect("a broken relative link fails", has(r, "FAIL", "relative links"))
    r = repo({"README.md": readme_ok + "\n```\n[not a link](nowhere.md)\n```\n"})
    expect("a link inside a code block is ignored", not has(r, "FAIL", "relative links"))

    r = repo(
        {
            "AGENTS.md": agents_ok.replace("ns3/   (planned) module", "ns3/   module").replace(
                "**Status: building.**", "**Status: building.** The layout below is the plan."
            )
        }
    )
    expect("a layout the text calls the plan does not warn", not has(r, "WARN", "layout names"))
    r = repo(
        {
            "AGENTS.md": agents_ok.replace(
                "ns3/   (planned) module", "web/   (not tracked) fetched by CI"
            )
        }
    )
    expect("an untracked layout dir does not warn", not has(r, "WARN", "layout names"))
    r = repo(
        {"README.md": readme_ok.replace("**Status: building.**", "**Status: building;** more soon")}
    )
    expect("status punctuation does not count as a disagreement", not has(r, "WARN", "disagrees"))
    r = repo({"docs/adr/0000-template.md": "Name it [NNNN-title.md](NNNN-title.md)\n"})
    expect("the ADR template's placeholder link is ignored", not has(r, "FAIL", "relative links"))

    # --- citation: a released repository (zenodo_concept or a v* tag) ---
    expect(
        "an unreleased repo has no citation rows", not any(x["area"] == "citation" for x in ok.rows)
    )
    badge = "[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.42.svg)](https://doi.org/10.5281/zenodo.42)\n"
    cited = {
        ".github/org-sync.toml": 'kind = "protocol"\ntitle = "ARA"\nzenodo_concept = "42"\n',
        "README.md": readme_ok.replace(
            "<!-- org-sync:end badges -->", badge + "<!-- org-sync:end badges -->"
        )
        + "\n## Releases & citing\n\nUse [CITATION.cff](CITATION.cff).\n",
        "CITATION.cff": 'cff-version: 1.2.0\ndoi: "10.5281/zenodo.42"\nreferences:\n'
        '  - type: article\n    title: "Paper"\n    doi: "10.1/x"\n'
        '  - type: thesis\n    title: "Thesis"\n    url: "https://h/1"\n'
        '    notes: "The source. No DOI: a thesis."\n',
    }

    def cites(**changes):
        return repo({**cited, **changes})

    r = cites()
    expect(
        "a released repo citing like AntHocNet passes",
        not any(x["area"] == "citation" and x["level"] != "PASS" for x in r.rows)
        and has(r, "PASS", "DOI badge")
        and has(r, "PASS", "concept DOI")
        and has(r, "PASS", "how to cite")
        and has(r, "PASS", "2 reference(s)"),
    )
    r = cites(**{"README.md": cited["README.md"].replace(badge, "")})
    expect("a released repo without the DOI badge fails", has(r, "FAIL", "no DOI badge"))
    r = cites(
        **{
            ".github/org-sync.toml": cited[".github/org-sync.toml"] + "zenodo = false\n",
            "README.md": cited["README.md"].replace(badge, ""),
            "CITATION.cff": cited["CITATION.cff"].replace('doi: "10.5281/zenodo.42"\n', ""),
        }
    )
    expect(
        "zenodo = false: no DOI badge or doi expected, the citing section still is (#811)",
        has(r, "PASS", "zenodo = false")
        and has(r, "PASS", "how to cite")
        and not any(
            x["area"] == "citation" and x["level"] != "PASS" and "DOI" in x["msg"] for x in r.rows
        ),
    )
    r = cites(**{"CITATION.cff": cited["CITATION.cff"].replace("zenodo.42", "zenodo.41")})
    expect("a CITATION.cff doi that is not the concept fails", has(r, "FAIL", "not the concept"))
    r = repo({**cited}, drop=("CITATION.cff",))
    expect("a released repo without CITATION.cff fails", has(r, "FAIL", "no CITATION.cff"))
    r = cites(**{"README.md": cited["README.md"].replace("## Releases & citing", "## Releases")})
    expect("a README with no citing section fails", has(r, "FAIL", "no section on citing"))
    r = cites(**{"CITATION.cff": cited["CITATION.cff"].replace("No DOI: a thesis.", "")})
    expect(
        "a reference with neither a doi nor its reason fails",
        any(x["level"] == "FAIL" and x["items"] == ['"Thesis"'] for x in r.rows),
    )
    configured = cited[".github/org-sync.toml"] + (
        '[[references]]\ntitle = "Paper"\ndoi = "10.1/x"\n'
        '[[references]]\ntitle = "Other"\ndoi = "10.1/y"\n'
    )
    r = cites(**{".github/org-sync.toml": configured})
    expect(
        "a configured reference missing from CITATION.cff fails",
        any(x["level"] == "FAIL" and x["items"] == ["Other"] for x in r.rows),
    )
    r = cites(**{".github/org-sync.toml": configured.split('[[references]]\ntitle = "Other"')[0]})
    expect("configured references all in CITATION.cff pass", not has(r, "FAIL", "missing from"))
    r = cites(**{"CITATION.cff": cited["CITATION.cff"].replace('    url: "https://h/1"\n', "")})
    expect("a no-DOI reference without its url fails", has(r, "FAIL", "neither a doi"))
    r = cites(
        **{
            "CITATION.cff": cited["CITATION.cff"].replace(
                '"10.5281/zenodo.42"', "'10.5281/zenodo.42'"
            )
        }
    )
    expect("a single-quoted concept doi passes", has(r, "PASS", "concept DOI"))
    r = cites(
        **{
            "README.md": cited["README.md"]
            .replace("Use [CITATION.cff](CITATION.cff).", "Ask us.")
            .replace("## Epics", "[cite](CITATION.cff)\n\n## Epics")
        }
    )
    expect(
        "a CITATION.cff link outside the citing section fails",
        has(r, "FAIL", "no section on citing"),
    )
    r = cites(**{"CITATION.cff": 'cff-version: 1.2.0\ndoi: "10.5281/zenodo.42"\n'})
    expect("a protocol citing no source warns", has(r, "WARN", "cites no source"))
    r = cites(
        **{
            ".github/org-sync.toml": cited[".github/org-sync.toml"].replace("protocol", "data"),
            "CITATION.cff": 'cff-version: 1.2.0\ndoi: "10.5281/zenodo.42"\n',
        }
    )
    expect("a non-protocol repo needs no references", not has(r, "WARN", "cites no source"))
    d = tempfile.mkdtemp()
    for p, t in {**base, ".github/org-sync.toml": 'kind = "data"\ntitle = "ARA"\n'}.items():
        os.makedirs(os.path.dirname(os.path.join(d, p)) or d, exist_ok=True)
        with open(os.path.join(d, p), "w") as f:
            f.write(t)
    git = [
        "git",
        "-C",
        d,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "-c",
        "commit.gpgsign=false",
    ]
    subprocess.run(["git", "init", "-q", d], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    subprocess.run([*git, "tag", "v0.1.0"], check=True)
    r = check(d)
    expect(
        "a tagged repo without zenodo_concept warns, and needs CITATION.cff and a citing section",
        has(r, "WARN", "no `zenodo_concept`")
        and has(r, "FAIL", "no CITATION.cff")
        and has(r, "FAIL", "no section on citing"),
    )

    # --- AI files: facts (#142) ---
    def ai(extra, **kw):
        return repo({"AGENTS.md": agents_ok + "\n" + extra + "\n", **kw.pop("files", {})}, **kw)

    expect("the AI-files pass reports PASS on the base", has(ok, "PASS", "every path"))
    r = ai("Run `tools/gone.py` first.")
    expect("(a) a missing path warns", has(r, "WARN", "paths that do not exist"))
    r = ai("Read `core/a.cc` first.")
    expect("(a) an existing path does not warn", not has(r, "WARN", "paths that do not exist"))
    r = ai("Then `ns3/model/x.cc` (planned) will hold it.")
    expect("(a) a planned path does not warn", not has(r, "WARN", "paths that do not exist"))
    r = ai("The source is AntHocNet `tools/bench/x.py`.")
    expect("(a) another repository's path does not warn", not has(r, "WARN", "do not exist"))
    r = ai("<!-- org-sync:begin rules -->\nRun `tools/gone.py`.\n<!-- org-sync:end rules -->")
    expect("(a) a managed section is not checked", not has(r, "WARN", "do not exist"))
    r = repo({"CLAUDE.md": "@AGENTS.md\n\nSee [the ADR](docs/adr/0009-gone.md).\n"})
    expect("(a) a CLAUDE.md link to a missing file warns", has(r, "WARN", "do not exist"))
    r = ai("`core/` (planned) holds the algorithm.")
    expect("(b) a planned path that exists warns", has(r, "WARN", "planned paths that exist"))
    r = ai(
        "**Status: `core/` in progress.** Directories marked (planned) do not exist yet: "
        "update this file in the PR that creates each."
    )
    expect("(b) a marker far from the path does not warn", not has(r, "WARN", "planned paths"))
    r = ai("`ns3/` (planned) holds the module.")
    expect("(b) a planned path that is missing does not warn", not has(r, "WARN", "planned paths"))

    calls = []

    def fake(state):
        def fetch(slug, n):
            calls.append((slug, n))
            return (state, "2026-10-01T00:00:00Z" if state == "closed" else None)

        return fetch

    extra = "The image move is blocked by #5 and swarm-routing/ns3-tools#7."
    r = ai(extra, online=True, fetch=fake("closed"))
    expect("(c) a closed blocker warns", has(r, "WARN", "closed"))
    expect(
        "(c) each reference is fetched once, cross-repo ones in their repo",
        len(calls) == 2 and calls[1] == ("swarm-routing/ns3-tools", 7),
    )
    r = ai(extra, online=True, fetch=fake("open"))
    expect("(c) an open blocker does not warn", not has(r, "WARN", "closed"))
    calls.clear()
    r = ai(extra)
    expect(
        "(c) offline: not checked, with a note",
        not calls and has(r, "INFO", "pass --online"),
    )
    calls.clear()
    r = ai("The idea came from #5, now history.", online=True, fetch=fake("closed"))
    expect("(c) a reference not written as open is not fetched", not calls)

    calls.clear()
    r = ai("Blocked by papers #12 and other/repo#3.", online=True, fetch=fake("closed"))
    expect("(c) a private or another owner's issue is never read", not calls)
    calls.clear()
    r = ai(
        "Temporary exception (AntHocNet #843, option A); revert it when #9 closes.",
        online=True,
        fetch=fake("open"),
    )
    expect(
        "(c) an exception and a when-closes reference are read",
        sorted(n for _, n in calls) == [9, 843] and ("swarm-routing/AntHocNet", 843) in calls,
    )
    import time

    t0 = time.monotonic()
    ai(
        "Depends on "
        + " ".join(f"{i}#{i}#" for i in range(40))
        + "x "
        + "#1, " * 40
        + "for details."
    )
    ai("until " + "\t#9" * 60 + " x #13 and " + "90#" * 60)
    expect("(c) a long reference list ends in plain text quickly", time.monotonic() - t0 < 2)

    r = ai("- Do not open a pull request unless explicitly asked.")
    expect("(d) a rule the org replaced warns", has(r, "WARN", "contradicts an org rule"))
    r = ai("The release bot pushes the bump to `main`.")
    expect("(d) a bot pushing to main warns", has(r, "WARN", "contradicts an org rule"))
    r = ai("The release bot opens a PR; no workflow pushes to `main`.")
    expect("(d) a negated push does not warn", not has(r, "WARN", "contradicts"))
    r = ai("- **Always open a PR to `main`** once the branch is pushed — every change is")
    expect("(d) the org's own wording does not warn", not has(r, "WARN", "contradicts"))

    wf = {
        ".github/workflows/ci.yml": "name: ci\njobs:\n  gate:\n    name: CI gate\n"
        "  other:\n    name:\n      Not a name\n"
    }
    cfg = 'kind = "protocol"\ntitle = "ARA"\n[settings]\nrequired_checks = ["lint"]\n'
    r = ai(
        "The one required check is `CI gate`.",
        files={**wf, ".github/org-sync.toml": cfg},
    )
    expect("(e) a required check that is a job does not warn", not has(r, "WARN", "required"))
    r = ai(
        "The one required check is `CI gaet`.",
        files={**wf, ".github/org-sync.toml": cfg},
    )
    expect("(e) a required check that does not exist warns", has(r, "WARN", "called required"))
    r = ai("The one required check is `Not a name`.", files={**wf, ".github/org-sync.toml": cfg})
    expect("(e) a `name:` value on the next line is not a job name", has(r, "WARN", "required"))
    r = ai("The required check is `lint`.", files={".github/org-sync.toml": cfg})
    expect("(e) a check in required_checks does not warn", not has(r, "WARN", "called required"))

    for f in failures:
        print(f"FAIL: {f}")
    print(f"check_docs self-test: {'ok' if not failures else f'{len(failures)} failed'}")
    return 1 if failures else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("repo", nargs="?", default=".")
    p.add_argument("--json", action="store_true")
    p.add_argument(
        "--online", action="store_true", help="check issue references with gh api (GH_TOKEN)"
    )
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args(argv)
    if a.self_test:
        return self_test()
    rep = check(a.repo, online=a.online)
    print(json.dumps(rep.rows, indent=1) if a.json else rep.text())
    return 1 if rep.fail else 0


if __name__ == "__main__":
    sys.exit(main())
