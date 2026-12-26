#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""The public C++ API of a swarm-core repository as a committed, generated record, and its guard.

    check-api-surface.py generate [--repo DIR] [--ns3-image IMAGE | --ns3-include DIR]
                                  [--swarm-core-dir DIR] [--experimental FILE] [-o FILE]
    check-api-surface.py check    [the same] [--base-snapshot FILE] [--title TITLE]
                                  [--body-file FILE] [--strict]
    check-api-surface.py --self-test
    check-api-surface.py --clang-version

The one copy, for swarm-routing/swarm-core and swarm-routing/swarm-adapter-ns3
(swarm-routing/swarm-adapter-ns3#272). Their workflows run it through the
action `.github/actions/api-surface`, pinned like every org workflow; locally
it is `$(ORG_DIR)/tools/checks/check-api-surface.py` after `make org-tools`.

`docs/api-surface.txt` of `--repo` (default: the current directory) lists
every item of the API that repository's `docs/api-policy.md` "What the API is"
defines, one per line, sorted. What it holds follows from what the repository has:

  - `core`, when it has its own `core/swarm-core-sources.cmake`: every name in
    namespace `swarm::core` (and `swarm::core::testbench`) declared by the
    headers listed there (`SWARM_CORE_HEADERS`,
    `SWARM_CORE_TESTBENCH_HEADERS`): classes and their public bases, public and
    protected members with their types, functions with their signatures and
    default arguments, enumerators with their values, constants with their
    initialisers, aliases. Namespaces `test` and `detail`, unnamed namespaces
    and private members are not API and are left out.
  - `ns3`, when its root `CMakeLists.txt` has a `build_lib(...)`, an ns-3
    module: the same for namespace `ns3` in the headers the module installs
    from `model/` and `helper/` (`HEADER_FILES`).
  - `typeid`, `attribute`, `trace`: every `TypeId` that module registers
    (`GetTypeId` in `model/*.cc`, `helper/*.cc`): its name, parent, group and
    constructor; each attribute's name, flags, initial value and checker; each
    trace source's name and callback signature. Help strings are not API.

A module needs an ns-3 tree: `--ns3-image` copies one's headers out of an
`ns3-dev` image with docker; `--ns3-include` names an ns-3 `build/include`
directly (inside the image, `/opt/ns-3/build/include`). Its headers include
swarm-core's, so it also needs a `core/`: `--swarm-core-dir`, else the
repository's own, else the release its `swarm-core.lock` names (downloaded, its
SHA256 checked). The primitives of a swarm-core that is not the repository's own
are not in its record: swarm-core records them.

Which items are experimental is the repository's own list, `--experimental`
(default: `docs/api-experimental.txt`, when it exists): one regular expression
per line, `#` comments, matched against a whole qualified name or the class or
namespace it is in (`ns3::X` covers `ns3::X::y`, not `ns3::Xy`).

The C++ part comes from clang's JSON AST (`clang++-18 -Xclang -ast-dump=json`):
`generate` and `check` need the pinned clang, `CLANG_VERSION` below, because
some spellings in the AST change between clang versions and the record must
not change with the machine; the action installs it from apt
(`--clang-version` prints it) and `CLANG` overrides it. `--self-test`'s fake
headers do not depend on the version, so it takes the pinned clang if present
and otherwise the newest `clang++-N` (or `clang++`) on PATH. One translation
unit holds every `core/` header, another every module header.

`check` regenerates the record and reports:

  - **stale**: the committed record differs from what the sources give. An
    addition is fine but must be committed: run `generate` and commit the file.
  - **breaking**: a line of the base record (`--base-snapshot`, the record on
    the PR's base) is gone from the committed one, i.e. an item was removed or
    changed. That is a breaking change (api-policy "Versions"), allowed only
    when the PR says so: a `!` before the colon of its Conventional Commit
    title (`feat!: ...`, `fix(core)!: ...`) or a `BREAKING CHANGE:` footer in
    its body (outside a fenced code block, where it is only an example).

Report-only until the v1.0.0 freeze: without `--strict` it prints each
finding as a GitHub warning and exits 0; with `--strict` it exits 1 on any
finding. Exit 2 when the generator itself cannot run.
"""

import argparse
import contextlib
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from unittest import mock

SNAPSHOT = "docs/api-surface.txt"
EXPERIMENTAL_LIST = "docs/api-experimental.txt"
# The one clang `generate` and `check` run (swarm-routing/swarm-adapter-ns3#173); the action installs it.
CLANG_VERSION = 18
HEADER = (
    '# The public API of swarm-core (docs/api-policy.md "What the API is"), one item per line.\n'
    "# Generated by tools/checks/check-api-surface.py generate; never edit by hand.\n"
    "# A removed or changed line is a breaking change (a major after 1.0); an added one is a minor.\n"
)
SKIP_NAMESPACES = {"test", "detail", ""}
FUNCTION_KINDS = {
    "FunctionDecl",
    "CXXMethodDecl",
    "CXXConstructorDecl",
    "CXXDestructorDecl",
    "CXXConversionDecl",
}
BREAKING_TITLE = re.compile(r"^[a-z]+(\([^)]*\))?!:")
BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE:", re.M)


# Experimental: in the record, marked, and outside the 1.0 SemVer promise
# (docs/api-policy.md "Experimental"; maintainer decision 2026-11-15,
# swarm-routing/swarm-adapter-ns3#160). A line of an experimental item starts
# with "experimental ", and the guard never reports its removal or change.
# Making a frozen item experimental removes its frozen line, so it reads as the
# breaking change it is.
EXPERIMENTAL_MARK = "experimental "
EXPERIMENTAL: list[re.Pattern[str]] = []  # set by load_experimental


def experimental(qname: str) -> bool:
    return any(p.match(qname) for p in EXPERIMENTAL)


class SurfaceError(Exception):
    pass


def load_experimental(path: Path | None) -> None:
    """The repository's experimental items: one regular expression per line."""
    EXPERIMENTAL.clear()
    if path is None:
        return
    for no, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            EXPERIMENTAL.append(re.compile(rf"(?:{line})(?:::|$)"))
        except re.error as e:
            raise SurfaceError(f"{path}:{no}: not a regular expression: {e}") from e


# --- the header lists ----------------------------------------------------------


CMAKE_TOKEN = re.compile(
    r'\\.|"(?:\\.|[^"\\])*"|\[(=*)\[.*?\]\1\]|#\[(=*)\[.*?\]\2\]|#[^\n]*', re.S
)


def cmake_code(text: str) -> str:
    """CMake text without its line and bracket comments (a `#` in a string is none)."""
    return CMAKE_TOKEN.sub(lambda m: "" if m[0][0] == "#" else m[0], text)


def cmake_list(text: str, name: str) -> list[str]:
    """The entries of `set(NAME ...)` in a CMake file, comments dropped."""
    text = cmake_code(text)
    m = re.search(r"set\(\s*" + re.escape(name) + r"\s+([^)]*)\)", text)
    if not m:
        raise SurfaceError(f"no set({name} ...)")
    return m.group(1).split()


def module_files(repo: Path, keyword: str, suffix: str) -> list[str]:
    """The model/ and helper/ files of build_lib's KEYWORD section in CMakeLists.txt."""
    text = cmake_code((repo / "CMakeLists.txt").read_text())
    text = text[text.find("build_lib(") :]
    m = re.search(keyword + r"\s+(.*?)(?=\n\s*[A-Z_]{4,}\s|\))", text, re.S)
    if not m:
        raise SurfaceError(f"CMakeLists.txt: no {keyword}")
    return [
        f for f in m.group(1).split() if f.startswith(("model/", "helper/")) and f.endswith(suffix)
    ]


def own_core(repo: Path) -> Path | None:
    """The repository's own core/, whose items are in its record; None without one."""
    core = repo / "core"
    return core if (core / "swarm-core-sources.cmake").is_file() else None


def has_module(repo: Path) -> bool:
    """Is the repository an ns-3 module (a build_lib in its root CMakeLists.txt)?"""
    cml = repo / "CMakeLists.txt"
    return cml.is_file() and "build_lib(" in cmake_code(cml.read_text())


def core_headers(core: Path) -> list[str]:
    """The headers a core/ exports, which the ns-3 module re-exports as ns3/<name>.h."""
    return cmake_list((core / "swarm-core-sources.cmake").read_text(), "SWARM_CORE_HEADERS")


LOCK = "swarm-core.lock"
RELEASE_URL = "https://github.com/{repo}/releases/download/{tag}/{asset}"


def read_lock(path: Path) -> dict[str, str]:
    vals = {}
    for line in path.read_text().splitlines():
        m = re.match(r"^SWARM_CORE_([A-Z0-9_]+)=(\S+)\s*$", line)
        if m:
            vals[m.group(1)] = m.group(2)
    for k in ("REPO", "TAG", "ASSET", "SHA256"):
        if k not in vals:
            raise SurfaceError(f"{path}: no SWARM_CORE_{k}")
    return vals


def swarm_core_from_lock(repo: Path, work: Path) -> Path:
    """swarm-core's core/ at the release the lock names: the tarball, checked by its SHA256."""
    lk = read_lock(repo / LOCK)
    url = RELEASE_URL.format(repo=lk["REPO"], tag=lk["TAG"], asset=lk["ASSET"])
    arc = work / "swarm-core-release.tar.gz"  # not ASSET: a lock may name a path outside WORK
    with urllib.request.urlopen(url, timeout=120) as r, arc.open("wb") as f:  # noqa: S310 (https)
        shutil.copyfileobj(r, f)
    got = hashlib.sha256(arc.read_bytes()).hexdigest()
    if got != lk["SHA256"]:
        raise SurfaceError(f"{lk['ASSET']} has SHA256 {got}, {LOCK} says {lk['SHA256']}")
    dest = work / "swarm-core-release"
    with tarfile.open(arc, "r:gz") as tar:
        members = [
            m
            for m in tar.getmembers()
            if (m.isfile() or m.isdir())
            and not m.name.startswith("/")
            and ".." not in m.name.split("/")
        ]
        tar.extractall(dest, members=members, filter="data")
    cores = [p.parent for p in dest.glob("*/core/swarm-core-sources.cmake")]
    if len(cores) != 1:
        raise SurfaceError(f"{lk['ASSET']} holds no single <top>/core/")
    return cores[0]


# --- clang's JSON AST, streamed -------------------------------------------------


# The oldest clang the self-test falls back to: the first that accepts -std=c++23.
MIN_FALLBACK_CLANG = 17


def newest_clang() -> str | None:
    """The newest `clang++-N` (N >= MIN_FALLBACK_CLANG) on PATH, else `clang++`, else
    None; an absolute path, since clang runs with another working directory."""
    found: dict[int, str] = {}
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or not Path(d).is_dir():
            continue
        for p in Path(d).glob("clang++-*"):
            m = re.fullmatch(r"clang\+\+-(\d+)", p.name)
            if m and int(m.group(1)) >= MIN_FALLBACK_CLANG and os.access(p, os.X_OK):
                found.setdefault(int(m.group(1)), os.path.abspath(p))
    if found:
        return found[max(found)]
    plain = shutil.which("clang++")
    if not plain:
        return None
    # an unversioned clang++ (often a link to some clang++-N) only if it is new enough
    try:
        out = subprocess.run(
            [plain, "--version"], capture_output=True, text=True, timeout=30
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"clang version (\d+)", out)
    return os.path.abspath(plain) if m and int(m.group(1)) >= MIN_FALLBACK_CLANG else None


def clang_binary(pinned: bool = True) -> str:
    """`CLANG`, else the pinned clang++-CLANG_VERSION; unpinned (the self-test), else the newest."""
    clang = os.environ.get("CLANG") or shutil.which(f"clang++-{CLANG_VERSION}")
    if not clang and not pinned:
        clang = newest_clang()
    if not clang:
        raise SurfaceError(
            f"clang++-{CLANG_VERSION} not found: generate and check need clang {CLANG_VERSION} so the"
            f" record does not change with the machine (Debian/Ubuntu: sudo apt-get install"
            f" clang-{CLANG_VERSION}; or set CLANG to its clang++)"
        )
    return clang


FILE_LINE = re.compile(r'^\s*"file": "(.*)",?$')


def top_level_namespaces(cmd: list[str], cwd: Path, wanted: set[str]):
    """Yield (file, node) for each top-level NamespaceDecl named in WANTED.

    The JSON dump of a translation unit with the standard library and ns-3 is
    about a gigabyte, so it is read line by line: clang pretty-prints it, each
    top-level declaration starts at `    {` and ends at `    }`, and a location
    names its file only when it differs from the previous one printed, so the
    file of a declaration is the last `"file"` line seen before it (an
    `includedFrom` file does not count). Only the namespaces asked for are
    parsed. The diagnostics go to a file: a pipe nobody reads meanwhile would
    block clang once full."""
    with tempfile.TemporaryFile("w+") as err:
        yield from _namespaces(cmd, cwd, wanted, err)


def _namespaces(cmd: list[str], cwd: Path, wanted: set[str], err):
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=err, text=True)
    current = ""
    chunk: list[str] | None = None
    chunk_file = ""
    in_loc = False
    previous = ""
    for line in proc.stdout:
        if '"file"' in line and previous.strip() != '"includedFrom": {':
            m = FILE_LINE.match(line)
            if m:
                current = json.loads('"' + m.group(1) + '"')
                if in_loc:
                    chunk_file = current
        if chunk is not None:
            chunk.append(line)
            if line.startswith('      "range"'):
                in_loc = False
            if line.rstrip().rstrip(",") == "    }":
                node = json.loads("".join(chunk).rstrip().rstrip(","))
                if node.get("kind") == "NamespaceDecl" and node.get("name") in wanted:
                    yield chunk_file, node
                chunk = None
                in_loc = False
        elif line.rstrip() == "    {":
            # The declaration's file is the current one unless its own loc names another.
            chunk, chunk_file, in_loc = [line], current, True
        previous = line
    if proc.wait() != 0:
        err.seek(0)
        raise SurfaceError("clang failed:\n" + err.read()[-4000:])


# --- rendering ------------------------------------------------------------------


def written(node: dict, src: bytes) -> str:
    """An initialiser or default argument as written in the header, whitespace
    collapsed: `numeric_limits<uint16_t>::max()` and `<uint32_t>` stay
    distinct, and nothing of the standard library's internals leaks in. Falls
    back to rendering the AST where the text cannot be cut out (a macro)."""
    r = node.get("range", {})
    b, e = r.get("begin", {}), r.get("end", {})
    if src and "offset" in b and "offset" in e and "tokLen" in e:
        start, end = b["offset"], e["offset"] + e["tokLen"]
        if 0 <= start < end <= len(src):
            return collapse_space(strip_comments(src[start:end].decode(errors="replace")))
    return expr(node)


def collapse_space(text: str) -> str:
    """Runs of whitespace as one space, outside string and character literals
    (`"a  b"` and `"a b"` are two values; swarm-routing/swarm-core#35), ends trimmed."""
    return "".join(
        part if part[:1] in "\"'" else re.sub(r"\s+", " ", part) for part in literal_split(text)
    ).strip()


def literal_end(text: str, i: int) -> int:
    """The index after the string or character literal whose quote is at I; I + 1
    for a digit separator (`1'000`), which opens none."""
    if text[i] == "'":
        k = i
        while k > 0 and (text[k - 1].isalnum() or text[k - 1] in "'_."):
            k -= 1
        if re.match(r"\.?\d", text[k:i]):  # the token is a number
            return i + 1
    j = i + 1
    while j < len(text) and text[j] != text[i]:
        j += 2 if text[j] == "\\" else 1
    return j + 1


def literal_split(text: str) -> list[str]:
    """TEXT cut into string and character literals and the code between them."""
    parts, i, n, last = [], 0, len(text), 0
    while i < n:
        c = text[i]
        if c in "\"'" and (j := literal_end(text, i)) > i + 1:
            parts += [text[last:i], text[i:j]]
            i = last = j
        else:
            i += 1
    parts.append(text[last:])
    return [p for p in parts if p]


def expr(node: dict) -> str:
    """A compact, deterministic rendering of an initialiser or default argument."""
    kind = node.get("kind", "")
    inner = node.get("inner", [])
    if kind == "CXXBoolLiteralExpr":
        return "true" if node.get("value") else "false"
    if "value" in node and kind in (
        "ConstantExpr",
        "IntegerLiteral",
        "FloatingLiteral",
        "CharacterLiteral",
        "StringLiteral",
        "CXXBoolLiteralExpr",
        "FixedPointLiteral",
    ):
        return str(node["value"])
    if kind == "CXXNullPtrLiteralExpr":
        return "nullptr"
    if kind == "DeclRefExpr":
        ref = node.get("referencedDecl", {})
        return ref.get("name", "?")
    if kind in ("UnaryOperator",):
        return node.get("opcode", "?") + "".join(expr(c) for c in inner)
    if kind in ("BinaryOperator", "CompoundAssignOperator"):
        return f" {node.get('opcode', '?')} ".join(expr(c) for c in inner)
    if kind == "MemberExpr":
        return "".join(expr(c) for c in inner) + "." + node.get("name", "?")
    if kind in ("CallExpr", "CXXMemberCallExpr", "CXXOperatorCallExpr"):
        parts = [expr(c) for c in inner]
        return (parts[0] if parts else "?") + "(" + ", ".join(parts[1:]) + ")"
    if kind in ("CXXTemporaryObjectExpr", "CXXFunctionalCastExpr"):
        # written by the author: Type{...} / Type(...)
        return node.get("type", {}).get("qualType", "") + "{" + ", ".join(leaves(node)) + "}"
    if kind in ("CXXConstructExpr", "InitListExpr"):
        # braces the standard library nests differently (std::array's inner
        # aggregate): flattened to the values, so the line does not depend on it
        return "{" + ", ".join(leaves(node)) + "}"
    if kind == "CXXDefaultArgExpr":
        return "default"
    # Casts, parentheses, materialisations: their operand says it.
    if inner:
        return ", ".join(expr(c) for c in inner)
    return kind


def leaves(node: dict) -> list[str]:
    out = []
    for c in node.get("inner", []):
        k = c.get("kind")
        if k in ("CXXConstructExpr", "InitListExpr") or (
            k
            in (
                "ImplicitCastExpr",
                "MaterializeTemporaryExpr",
                "CXXBindTemporaryExpr",
                "ExprWithCleanups",
            )
            and len(c.get("inner", [])) == 1
            and c["inner"][0].get("kind") in ("CXXConstructExpr", "InitListExpr")
        ):
            out += leaves(c if k in ("CXXConstructExpr", "InitListExpr") else c["inner"][0])
        elif k != "ImplicitValueInitExpr":
            out.append(expr(c))
    return out


def template_prefix(params: list[dict]) -> str:
    out = []
    for p in params:
        if p["kind"] == "TemplateTypeParmDecl":
            s = f"{p.get('tagUsed', 'typename')} {p.get('name', '')}".rstrip()
            if p.get("isParameterPack"):
                s += "..."
        elif p["kind"] == "NonTypeTemplateParmDecl":
            s = f"{p.get('type', {}).get('qualType', '?')} {p.get('name', '')}".rstrip()
        else:
            s = p["kind"]
        default = [c for c in p.get("inner", []) if c.get("kind") == "TemplateArgument"]
        if default:
            d = default[0]
            s += " = " + (
                d["type"]["qualType"]
                if "type" in d
                else ", ".join(expr(c) for c in d.get("inner", []))
            )
        out.append(s)
    return "template<" + ", ".join(out) + "> "


def specifiers(node: dict, src: bytes) -> str:
    """The source between a declaration's start and its name (where `explicit` is,
    which clang's JSON does not report)."""
    begin = node.get("range", {}).get("begin", {}).get("offset")
    name = node.get("loc", {}).get("offset")
    if begin is None or name is None or not src:
        return ""
    return src[begin:name].decode(errors="replace")


def is_final(node: dict) -> bool:
    """`final` on a class or a method: a consumer can no longer derive or override
    (swarm-routing/swarm-core#35)."""
    return any(c.get("kind") == "FinalAttr" for c in node.get("inner", []))


def function_line(area: str, qname: str, node: dict, access: str, tmpl: str, src: bytes) -> str:
    flags = [access] if access else []
    for key, word in (("virtual", "virtual"), ("constexpr", "constexpr")):
        if node.get(key):
            flags.append(word)
    if is_final(node):
        flags.append("final")
    if re.search(r"\bexplicit\b", specifiers(node, src)):
        flags.append("explicit")
    if node.get("storageClass") == "static":
        flags.append("static")
    sig = node.get("type", {}).get("qualType", "?")
    if node.get("pure"):
        sig += " = 0"
    if node.get("explicitlyDeleted"):
        sig += " = delete"
    if node.get("explicitlyDefaulted") == "default":
        sig += " = default"
    defaults = []
    params = [c for c in node.get("inner", []) if c.get("kind") == "ParmVarDecl"]
    for i, p in enumerate(params):
        if "init" in p and p.get("inner"):
            defaults.append(f"{i}={written(p['inner'][0], src)}")
    if defaults:
        sig += " [defaults " + "; ".join(defaults) + "]"
    head = f"{area} {tmpl}function {qname}"
    return f"{head} {' '.join(flags)}: {sig}" if flags else f"{head}: {sig}"


TEMPLATE_PARAMS = {"TemplateTypeParmDecl", "NonTypeTemplateParmDecl", "TemplateTemplateParmDecl"}


def walk(
    area: str,
    scope: str,
    nodes: list[dict],
    default_access: str,
    out: set[str],
    src: bytes,
    tmpl: str = "",
) -> None:
    access = default_access
    for node in nodes:
        kind = node.get("kind")
        if kind == "AccessSpecDecl":
            access = node["access"]
            continue
        if node.get("isImplicit") or "previousDecl" in node and kind in FUNCTION_KINDS:
            continue
        if access == "private":
            continue
        here = area
        if (
            node.get("name")
            and not area.startswith(EXPERIMENTAL_MARK)
            and experimental(f"{scope}::{node['name']}")
        ):
            here = EXPERIMENTAL_MARK + area  # the item and everything inside it
        if any(c.get("kind") == "DeprecatedAttr" for c in node.get("inner", [])) and node.get(
            "name"
        ):
            # its own line: deprecating is a minor change, so the item's line stays as it was
            out.add(f"{here} deprecated {scope}::{node['name']}")
        shown = access if default_access else ""
        name = node.get("name", "")
        qname = f"{scope}::{name}" if name else scope
        if kind == "NamespaceDecl":
            if name not in SKIP_NAMESPACES:
                walk(here, qname, node.get("inner", []), "", out, src)
        elif kind in (
            "CXXRecordDecl",
            "ClassTemplateSpecializationDecl",
            "ClassTemplatePartialSpecializationDecl",
        ):
            if not name:
                continue
            if not node.get("completeDefinition"):
                if kind == "CXXRecordDecl" and area.endswith("core"):
                    out.add(
                        f"{here} {tmpl}{node.get('tagUsed', 'class')} {qname}"
                        + (f" ({shown})" if shown else "")
                        + INCOMPLETE
                    )
                continue
            rec_tmpl = tmpl
            if kind != "CXXRecordDecl":
                # An explicit (or partial) specialisation, written at namespace
                # scope; the implicit instantiations nested in the
                # ClassTemplateDecl never get here. Its arguments are its identity.
                targs = [
                    c["type"]["qualType"]
                    if "type" in c
                    else str(c["value"])
                    if "value" in c
                    else ", ".join(expr(x) for x in c.get("inner", []))
                    for c in node.get("inner", [])
                    if c.get("kind") == "TemplateArgument"
                ]
                qname += "<" + ", ".join(targs) + ">"
                params = [c for c in node.get("inner", []) if c.get("kind") in TEMPLATE_PARAMS]
                rec_tmpl = template_prefix(params) if params else "template<> "
            tag = node.get("tagUsed", "class")
            bases = [
                f"{b.get('access', 'public')} {b['type']['qualType']}"
                for b in node.get("bases", [])
                if b.get("access", "public") != "private"
            ]
            if area.endswith("core"):
                out.add(DEFINED + qname)
            line = f"{here} {rec_tmpl}{tag} {qname}"
            if is_final(node):
                line += " final"
            if shown:
                line += f" ({shown})"
            if bases:
                line += " : " + ", ".join(bases)
            out.add(line)
            walk(
                here,
                qname,
                node.get("inner", []),
                "private" if tag == "class" else "public",
                out,
                src,
            )
        elif kind in ("ClassTemplateDecl", "FunctionTemplateDecl", "TypeAliasTemplateDecl"):
            params = [c for c in node.get("inner", []) if c["kind"] in TEMPLATE_PARAMS]
            rest = [c for c in node.get("inner", []) if c["kind"] not in TEMPLATE_PARAMS]
            rest = [c for c in rest if c["kind"] not in ("ClassTemplateSpecializationDecl",)]
            if kind == "FunctionTemplateDecl":
                rest = rest[:1]  # the pattern; the rest are implicit instantiations
            inner = [{"kind": "AccessSpecDecl", "access": access}] if default_access else []
            walk(here, scope, inner + rest, default_access, out, src, template_prefix(params))
        elif kind in FUNCTION_KINDS:
            out.add(function_line(here, qname, node, shown, tmpl, src))
        elif kind == "FieldDecl":
            line = f"{here} field {qname}"
            line += f" ({shown})" if shown else ""
            line += f": {node['type']['qualType']}"
            if node.get("inner") and node.get("hasInClassInitializer"):
                line += " = " + written(node["inner"][0], src)
            out.add(line)
        elif kind == "VarDecl":
            flags = [shown] if shown else []
            if node.get("constexpr"):
                flags.append("constexpr")
            if node.get("storageClass") == "static":
                flags.append("static")
            line = f"{here} {tmpl}var {qname}"
            line += f" ({' '.join(flags)})" if flags else ""
            line += f": {node['type']['qualType']}"
            if "init" in node and node.get("inner"):
                line += " = " + written(node["inner"][0], src)
            out.add(line)
        elif kind == "EnumDecl":
            scoped = node.get("scopedEnumTag", "")
            under = node.get("fixedUnderlyingType", {}).get("qualType", "")
            line = f"{here} enum{' ' + scoped if scoped else ''} {qname}"
            line += f" ({shown})" if shown else ""
            line += f" : {under}" if under else ""
            out.add(line)
            value = -1
            for c in node.get("inner", []):
                if c.get("kind") != "EnumConstantDecl":
                    continue
                consts = [x for x in c.get("inner", []) if x.get("kind") == "ConstantExpr"]
                value = int(consts[0]["value"]) if consts else value + 1
                enum_scope = qname if scoped or not name else scope
                out.add(f"{here} enumerator {enum_scope}::{c['name']} = {value}")
        elif kind in ("TypedefDecl", "TypeAliasDecl"):
            line = f"{here} {tmpl}alias {qname}"
            line += f" ({shown})" if shown else ""
            out.add(line + f" = {node['type']['qualType']}")
        elif kind == "UsingDecl":
            # `using Base::f;` can make a base member public: its removal is a change
            line = f"{here} using {scope}::{name}"
            out.add(line + (f" ({shown})" if shown else ""))
        # friends, static_asserts: not names a consumer calls


def source(work: Path, f: str) -> bytes:
    try:
        return (work / f).read_bytes()
    except OSError:
        return b""


def clang_base(pinned: bool = True) -> list[str]:
    clang = clang_binary(pinned)
    return [clang, "-x", "c++", "-std=c++23", "-fsyntax-only", "-Xclang", "-ast-dump=json"]


def core_surface(core: Path, work: Path, pinned: bool = True) -> set[str]:
    """The `core` lines: core/ alone, every public header, no ns-3."""
    out: set[str] = set()
    tu = work / "core-tu.cc"
    text = (core / "swarm-core-sources.cmake").read_text()
    headers = core_headers(core) + cmake_list(text, "SWARM_CORE_TESTBENCH_HEADERS")
    tu.write_text("".join(f'#include "{h}"\n' for h in headers))
    for f, ns in top_level_namespaces(
        clang_base(pinned) + ["-I", str(core), str(tu)], work, {"swarm"}
    ):
        walk("core", "swarm", ns.get("inner", []), "", out, source(work, f))
    return complete_only(out)


INCOMPLETE = " (incomplete)"
ACCESS = re.compile(r"(?: \((?:public|protected)\))? \(incomplete\)$")
DEFINED = "defined "  # walk's note of a type completed in core/, never part of a record


def complete_only(lines: set[str]) -> set[str]:
    """LINES without walk's notes, and without the forward declarations of a type
    that some header completes. Only core/ records the others: in the module's
    headers a forward declaration in namespace ns3 is as a rule ns-3's own type,
    not this API."""
    defined = {x.removeprefix(DEFINED) for x in lines if x.startswith(DEFINED)}
    return {
        x
        for x in lines
        if not x.startswith(DEFINED)
        and not (
            x.endswith(INCOMPLETE)
            and any(ACCESS.sub("", x).endswith(f" {name}") for name in defined)
        )
    }


def cxx_surface(repo: Path, include: Path, core: Path, work: Path, pinned: bool = True) -> set[str]:
    """The module's own headers (namespace ns3), as a consumer includes them:
    ns3/<name>.h, on an ns-3 tree (INCLUDE) and a swarm-core core/ (CORE), whose
    headers the module re-exports as ns3/<name>.h; their items are `core` lines
    (core_surface), of the repository that has that core/."""
    out: set[str] = set()
    base = clang_base(pinned)
    staged = work / "inc" / "ns3"
    staged.mkdir(parents=True, exist_ok=True)
    for h in core_headers(core):
        (staged / h).symlink_to(core / h)
    ours = module_files(repo, "HEADER_FILES", ".h")
    for h in ours:
        (staged / Path(h).name).symlink_to(repo / h)
    tu = work / "ns3-tu.cc"
    tu.write_text("".join(f'#include "ns3/{Path(h).name}"\n' for h in ours))
    mine = {str((repo / h).resolve()) for h in ours}
    cmd = base + ["-I", str(work / "inc"), "-I", str(include), str(tu)]
    for f, ns in top_level_namespaces(cmd, work, {"ns3"}):
        if str((work / f).resolve()) in mine:
            walk("ns3", "ns3", ns.get("inner", []), "", out, source(work, f))
    return out


# --- TypeId registrations -------------------------------------------------------


def split_args(text: str) -> list[str]:
    """Top-level comma-separated arguments, respecting (), template <>, {}, [] and
    strings. A `<` opens a template list right after a name (clang-format puts a
    space before the operator); a `>` closes one only when it is the innermost."""
    args, open_, cur, i = [], [], [], 0
    while i < len(text):
        c = text[i]
        if c in "\"'":
            j = literal_end(text, i)
            cur.append(text[i:j])
            i = j
            continue
        if c in "({[" or (
            c == "<" and text[i + 1 : i + 2] not in ("<", "=") and WORD.match(text[i - 1 : i])
        ):
            open_.append(c)
        elif c in ")}]":
            while open_ and open_.pop() == "<":  # an operator taken for a bracket
                pass
        elif c == ">" and open_[-1:] == ["<"] and text[i - 1 : i] != "-":
            open_.pop()
        if c == "," and not open_:
            args.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    if "".join(cur).strip():
        args.append("".join(cur))
    return [collapse_space(a) for a in args]


def strip_comments(text: str) -> str:
    """C++ comments replaced by a space; `//` or `/*` inside a string or
    character literal (a URL in a help string) is kept."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            j = literal_end(text, i)
            out.append(text[i:j])
            i = j
        elif text.startswith("//", i):
            j = text.find("\n", i)
            out.append(" ")
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            out.append(" ")
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


WORD = re.compile(r"\w+")


def skip_space(text: str, i: int) -> int:
    while i < len(text) and text[i].isspace():
        i += 1
    return i


def matching(text: str, i: int, opening: str, closing: str) -> int:
    """The index of the bracket closing the one at I."""
    depth = 0
    for j in range(i, len(text)):
        if text[j] == opening:
            depth += 1
        elif text[j] == closing:
            depth -= 1
            if depth == 0:
                return j
    raise SurfaceError(f"unbalanced {opening}{closing} at offset {i}")


def chain_calls(text: str, start: int) -> list[tuple[str, str, str]]:
    """The `.Name<targs>(args)` calls chained from START up to the closing `;`."""
    calls = []
    i = start
    while True:
        # `.Name`, optional `<targs>` (bracket-matched), then `(`; scanned by hand,
        # not by one regex, so a long chain costs linear time.
        i = skip_space(text, i)
        if i >= len(text) or text[i] != ".":
            break
        m = WORD.match(text, skip_space(text, i + 1))
        if not m:
            break
        name, i = m.group(0), skip_space(text, m.end())
        targs = ""
        if i < len(text) and text[i] == "<":
            close = matching(text, i, "<", ">")
            targs, i = text[i + 1 : close], skip_space(text, close + 1)
        if i >= len(text) or text[i] != "(":
            break
        depth, j = 1, i + 1
        open_at = j
        while depth and j < len(text):
            if text[j] in "\"'":
                j = literal_end(text, j)
                continue
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
            j += 1
        calls.append((name, " ".join(targs.split()), text[open_at : j - 1]))
        i = j
    return calls


def unquote(s: str) -> str:
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] == '"' else s


def typeid_surface(repo: Path) -> set[str]:
    out: set[str] = set()
    files = module_files(repo, "SOURCE_FILES", ".cc") + module_files(repo, "HEADER_FILES", ".h")
    start = re.compile(r'\bTypeId\s*\(\s*"(ns3::[\w:]+)"\s*\)')
    for f in files:
        text = strip_comments((repo / f).read_text())
        for m in start.finditer(text):
            tid = m.group(1)
            line = {"parent": "-", "group": "-", "constructor": "no"}
            for name, targs, args in chain_calls(text, m.end()):
                a = split_args(args)
                if name == "SetParent":
                    line["parent"] = targs or (a[0] if a else "-")
                elif name == "SetGroupName":
                    line["group"] = unquote(a[0])
                elif name == "AddConstructor":
                    line["constructor"] = "yes"
                elif name == "AddAttribute":
                    flags = ""
                    if len(a) > 2 and a[2].startswith(("TypeId::ATTR_", "ATTR_")):
                        flags = f" flags={a[2]}"
                        a = a[:2] + a[3:]
                    out.add(
                        f"attribute {tid}::{unquote(a[0])}{flags} initial={a[2]} checker={a[4]}"
                    )
                    if len(a) > 5:  # a support level: its own line, so deprecating is not a change
                        out.add(f"attribute-support {tid}::{unquote(a[0])} {a[5]}")
                elif name == "AddTraceSource":
                    out.add(f"trace {tid}::{unquote(a[0])} callback={unquote(a[3])}")
                    if len(a) > 4:
                        out.add(f"trace-support {tid}::{unquote(a[0])} {a[4]}")
            out.add(
                f"typeid {tid} parent={line['parent']} group={line['group']} constructor={line['constructor']}"
            )
    # the name is the second word of these lines: `attribute ns3::X::Name ...`
    return {EXPERIMENTAL_MARK + x if experimental(x.split()[1]) else x for x in out}


# --- the record and the check ---------------------------------------------------


IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/:@-]*$")


def ns3_include_from_image(image: str, work: Path) -> Path:
    """Copy an ns3-dev image's ns-3 headers to WORK and point its stubs there.

    ns-3's build/include/ns3/*.h are one-line stubs that include the header in
    /opt/ns-3/src by its absolute path; they are rewritten to the copy."""
    if not IMAGE.match(image):
        raise SurfaceError(f"not an image reference: {image!r}")
    dest = (work / "ns3tree").resolve()
    dest.mkdir()
    find = 'cd / && find opt/ns-3/src opt/ns-3/contrib opt/ns-3/build/include -name "*.h" 2>/dev/null | tar cf - -T -'
    docker = subprocess.Popen(
        ["docker", "run", "--rm", image, "bash", "-c", find], stdout=subprocess.PIPE
    )
    subprocess.run(["tar", "xf", "-", "-C", str(dest)], stdin=docker.stdout, check=True)
    if docker.wait() != 0:
        raise SurfaceError(f"could not copy the ns-3 headers out of {image}")
    include = dest / "opt" / "ns-3" / "build" / "include"
    for stub in (include / "ns3").glob("*.h"):
        if stub.is_symlink() or not stub.resolve().is_relative_to(dest):
            continue  # only the copied stubs themselves are rewritten
        text = stub.read_text()
        if '"/opt/ns-3/' in text:
            stub.write_text(text.replace('"/opt/ns-3/', f'"{dest}/opt/ns-3/'))
    return include


def generate(
    repo: Path, include: Path | None, core: Path | None, work: Path, pinned: bool = True
) -> str:
    """REPO's record. INCLUDE (ns-3's headers) and CORE (the core/ the module's
    headers include) are for a repository with an ns-3 module, else None."""
    lines: set[str] = set()
    own = own_core(repo)
    if own:
        lines |= core_surface(own, work, pinned)
    if has_module(repo):
        if include is None or core is None:
            raise SurfaceError(
                f"{repo} has an ns-3 module: name an ns-3 (--ns3-image or --ns3-include)"
            )
        lines |= cxx_surface(repo, include, core, work, pinned) | typeid_surface(repo)
    elif not own:
        raise SurfaceError(
            f"{repo} has neither core/swarm-core-sources.cmake nor an ns-3 module (build_lib)"
        )
    return HEADER + "".join(line + "\n" for line in sorted(lines))


def items(text: str) -> list[str]:
    return [line for line in text.splitlines() if line and not line.startswith("#")]


FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def outside_fences(body: str) -> str:
    """BODY without its fenced code blocks (``` or ~~~, closed by a fence of the
    same character at least as long, or by the end of the body; CommonMark), so
    a footer quoted as an example does not count (swarm-routing/swarm-core#35)."""
    out, fence = [], ""
    for line in body.splitlines():
        m = FENCE.match(line)
        if not fence:
            if m:
                fence = m.group(1)
            else:
                out.append(line)
        elif (
            m
            and m.group(1)[0] == fence[0]
            and len(m.group(1)) >= len(fence)
            and not line[m.end() :].strip()
        ):
            fence = ""
    return "\n".join(out)


def is_breaking(title: str, body: str) -> bool:
    return bool(BREAKING_TITLE.match(title.strip()) or BREAKING_FOOTER.search(outside_fences(body)))


def findings(generated: str, committed: str, base: str | None, title: str, body: str) -> list[str]:
    found = []
    if generated != committed:
        diff = "".join(
            difflib.unified_diff(
                committed.splitlines(True),
                generated.splitlines(True),
                "committed",
                "generated",
                n=0,
            )
        )
        found.append(
            f"{SNAPSHOT} is stale: regenerate it (`check-api-surface.py generate`; "
            f"docs/api-policy.md has this repository's command) and commit it.\n{diff}"
        )
    if base is not None:
        gone = sorted(
            x
            for x in set(items(base)) - set(items(committed))
            if not x.startswith(EXPERIMENTAL_MARK)
        )
        if gone and not is_breaking(title, body):
            found.append(
                f"{len(gone)} API item(s) removed or changed against the base, and the PR is not marked "
                "breaking (a `!` before the colon of its title, or a `BREAKING CHANGE:` footer in its body; "
                'docs/api-policy.md "Versions"):\n' + "\n".join(f"  - {g}" for g in gone)
            )
    return found


def report(found: list[str], strict: bool, compared: bool = True) -> int:
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    ok = (
        "the record is current; nothing removed or changed against the base"
        if compared
        else "the record is current; NOT compared with a base: none was given"
    )
    for f in found:
        first, _, rest = f.partition("\n")
        if strict:
            print(f"::error::{first}")
        else:
            print(f"::warning::{first} (report-only until the v1.0.0 freeze)")
        if rest:
            print(rest)
    if summary:
        with open(summary, "a") as fh:
            fh.write("## API surface\n\n")
            fh.write(
                "\n\n".join(f"```\n{f}\n```" for f in found)
                if found
                else f"{ok[0].upper()}{ok[1:]}.\n"
            )
    if not found:
        print(f"check-api-surface: ok ({ok})")
    return 1 if found and strict else 0


def main(argv: list[str]) -> int:
    if argv == ["--self-test"]:
        return self_test()
    if argv == ["--clang-version"]:
        print(CLANG_VERSION)
        return 0
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["generate", "check"])
    src = ap.add_mutually_exclusive_group()  # neither: a repository with no ns-3 module
    src.add_argument("--ns3-image")
    src.add_argument("--ns3-include", type=Path)
    ap.add_argument("-o", "--output", type=Path, help=f"default: REPO/{SNAPSHOT}")
    ap.add_argument("--base-snapshot", type=Path)
    ap.add_argument("--title", default="")
    ap.add_argument("--body-file", type=Path)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--repo", type=Path, default=Path("."))
    ap.add_argument(
        "--experimental",
        type=Path,
        help=f"the experimental items (default: REPO/{EXPERIMENTAL_LIST}, when it exists)",
    )
    ap.add_argument(
        "--swarm-core-dir",
        type=Path,
        help="the core/ an ns-3 module builds on (default: its own, else swarm-core.lock's release)",
    )
    args = ap.parse_args(argv)
    repo = args.repo.resolve()
    try:
        listed = repo / EXPERIMENTAL_LIST
        load_experimental(args.experimental or (listed if listed.is_file() else None))
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            include = core = None
            if args.ns3_include:
                include = args.ns3_include.resolve()
            elif args.ns3_image:
                include = ns3_include_from_image(args.ns3_image, work)
            if args.swarm_core_dir:
                core = args.swarm_core_dir.resolve()
            elif include and has_module(repo):
                core = own_core(repo) or swarm_core_from_lock(repo, work)
            text = generate(repo, include, core, work)
    except (SurfaceError, OSError, tarfile.TarError, subprocess.CalledProcessError) as e:
        print(f"check-api-surface: {e}", file=sys.stderr)
        return 2
    if args.mode == "generate":
        output = args.output or repo / SNAPSHOT
        output.write_text(text)
        print(f"check-api-surface: wrote {output} ({len(items(text))} items)")
        return 0
    committed = (repo / SNAPSHOT).read_text() if (repo / SNAPSHOT).exists() else ""
    base = (
        args.base_snapshot.read_text()
        if args.base_snapshot and args.base_snapshot.exists()
        else None
    )
    body = args.body_file.read_text() if args.body_file else ""
    return report(
        findings(text, committed, base, args.title, body), args.strict, compared=base is not None
    )


# --- self-test ------------------------------------------------------------------

FAKE_CORE = """
#pragma once
#include <cstdint>
namespace swarm::core {
struct Opaque;
int text_only(const char* s = "class swarm::core::Opaque text");
template <typename T> struct Outer {};
template <> struct Outer<int> { struct Opaque; struct Whole; struct Whole {}; };
template <typename T> class OpaqueOf;
class Table;  // completed below
enum class Kind : std::uint8_t { kA, kB = 5, kC };
inline constexpr std::uint8_t kWireVersion = 3;
using NodeAddress = std::uint32_t;
class Table {
  public:
    explicit Table(int cap = 4 * 2);
    virtual ~Table() = default;
    virtual int pick(double x) const = 0;
    static int count();
    int visible = 1;
  protected:
    void hook(NodeAddress a, bool b = true);
  private:
    int hidden_;
    void secret();
};
template <typename T, int N = 2> struct Ring { T v[N]; };
template <> struct Ring<bool, 1> { bool only; };
inline constexpr unsigned long kMax = static_cast<unsigned long>(sizeof(short)) /* bytes */ << 8;
struct Base { protected: void run(); };
struct FuzzyThing { int x; };
struct Derived : Base { public: using Base::run; };
template <typename T> T twice(T x) { return x + x; }
int free_fn(int a, int b = kWireVersion);
int spaced(const char* s = "a  b", char c = ' ');
struct Step { virtual ~Step(); virtual void step(); };
struct Sealed final : Step { void step() final; };
[[deprecated("use free_fn")]] int old_fn();
namespace detail { int nope(); }
namespace test { int nope_either(); }
}  // namespace swarm::core
"""
FAKE_TESTBENCH = """
#pragma once
#include "../swarm-fake.h"
namespace swarm::core::testbench { struct Rng { std::uint64_t next(); }; }
"""
FAKE_MODEL_H = """
#pragma once
#include "ns3/object.h"
#include "ns3/swarm-fake.h"
namespace ns3 {
constexpr uint32_t kSwarmCoreApiVersion = 2;
class Monitor : public Object {
  public:
    static TypeId GetTypeId();
    void Watch(swarm::core::NodeAddress a);
  protected:
    virtual void OnChange(bool up) {}
  private:
    int m_x;
};
}  // namespace ns3
"""
FAKE_MODEL_CC = """
#include "swarm-monitor.h"
namespace ns3 {
TypeId Monitor::GetTypeId() {
    static TypeId tid = TypeId("ns3::Monitor")
        .SetParent<Object>()
        .SetGroupName("SwarmCore")
        .AddConstructor<Monitor>()
        // a comment, ignored
        .AddAttribute("Url", "see https://example.org/x // not a comment", BooleanValue(true),
                      MakeBooleanAccessor(&Monitor::m_b), MakeBooleanChecker())
        .AddAttribute("Bracket", "a character literal", StringValue(std::string(1, ')')),
                      MakeStringAccessor(&Monitor::m_s), MakeStringChecker())
        .AddAttribute("Shifted", "an operator in the value", DoubleValue(1 << 3),
                      MakeDoubleAccessor(&Monitor::m_x), MakeDoubleChecker<double>())
        .AddAttribute("Alpha", "help, with a comma (and parens)",
                      DoubleValue(0.5), MakeDoubleAccessor(&Monitor::m_x),
                      MakeDoubleChecker<double>(0, 1))
        .AddTraceSource("Change", "help", MakeTraceSourceAccessor(&Monitor::m_t),
                        "ns3::Monitor::ChangeCallback")
        .AddTraceSource("Old", "help", MakeTraceSourceAccessor(&Monitor::m_o),
                        "ns3::Monitor::ChangeCallback", TypeId::SupportLevel::DEPRECATED, "use Change");
    return tid;
}
}  // namespace ns3
"""
FAKE_OBJECT = """
#pragma once
#include <cstdint>
namespace ns3 { using std::uint32_t; struct TypeId { TypeId(const char*); }; class Object { public: virtual ~Object(); }; }
"""


def make_fake(root: Path) -> None:
    (root / "core" / "testbench").mkdir(parents=True)
    (root / "model").mkdir()
    (root / "core" / "swarm-fake.h").write_text(FAKE_CORE)
    (root / "core" / "testbench" / "swarm-testbench.h").write_text(FAKE_TESTBENCH)
    # a fake swarm-core core/, as the release unpacks it
    (root / "core" / "swarm-core-sources.cmake").write_text(
        "set(SWARM_CORE_SOURCES\n)\nset(SWARM_CORE_HEADERS\n  swarm-fake.h  # one\n)\n"
        "set(SWARM_CORE_TESTBENCH_HEADERS\n  testbench/swarm-testbench.h\n)\n"
    )
    # the module: swarm-core's headers re-exported, by the release's directory
    (root / "CMakeLists.txt").write_text(
        "# build_lib(HEADER_FILES model/commented.h)\n#[[\nbuild_lib(HEADER_FILES model/gone.h)\n]]\n"
        "build_lib(\n  LIBNAME swarm-core\n  SOURCE_FILES\n    model/swarm-monitor.cc\n"
        "  HEADER_FILES\n    ${SWARM_CORE_HEADERS}\n    # model/swarm-old.h\n    model/swarm-monitor.h\n  LIBRARIES_TO_LINK ${libcore}\n)\n"
    )
    (root / "model" / "swarm-monitor.h").write_text(FAKE_MODEL_H)
    (root / "model" / "swarm-monitor.cc").write_text(FAKE_MODEL_CC)
    (root / "ns3inc" / "ns3").mkdir(parents=True)
    (root / "ns3inc" / "ns3" / "object.h").write_text(FAKE_OBJECT)


def clang_choice(bindir: Path) -> None:
    """Which clang each mode takes, on a PATH of fake clangs and without CLANG."""
    bindir.mkdir()
    saved = {k: os.environ.get(k) for k in ("PATH", "CLANG")}
    try:
        os.environ.pop("CLANG", None)
        os.environ["PATH"] = str(bindir)
        try:
            clang_binary()
            raise AssertionError("no clang at all must fail")
        except SurfaceError as e:
            assert f"clang++-{CLANG_VERSION} not found" in str(e), e
            assert f"apt-get install clang-{CLANG_VERSION}" in str(e), e
        for n in ("clang++-14", f"clang++-{CLANG_VERSION + 4}", "clang++-x", "clang++"):
            (bindir / n).write_text("#!/bin/sh\necho 'Ubuntu clang version 19.1.7'\n")
            (bindir / n).chmod(0o755)
        newest = os.path.abspath(bindir / f"clang++-{CLANG_VERSION + 4}")
        assert clang_binary(pinned=False) == newest, "unpinned: the newest clang++-N"
        cwd = os.getcwd()
        try:  # a relative PATH entry still gives an absolute path (clang runs elsewhere)
            os.chdir(bindir.parent)
            os.environ["PATH"] = bindir.name
            assert clang_binary(pinned=False) == newest, "absolute from a relative PATH"
        finally:
            os.chdir(cwd)
            os.environ["PATH"] = str(bindir)
        (bindir / f"clang++-{CLANG_VERSION + 4}").unlink()
        assert clang_binary(pinned=False) == os.path.abspath(bindir / "clang++"), (
            "clang++-14 predates -std=c++23: the plain clang++ (19) instead"
        )
        (bindir / "clang++").write_text("#!/bin/sh\necho 'clang version 14.0.0'\n")
        try:
            clang_binary(pinned=False)
            raise AssertionError("a plain clang++ older than 17 is no fallback")
        except SurfaceError:
            pass
        try:
            clang_binary()
            raise AssertionError("pinned: a newer clang is not the pinned one")
        except SurfaceError:
            pass
        (bindir / f"clang++-{CLANG_VERSION}").write_text("#!/bin/sh\n")
        (bindir / f"clang++-{CLANG_VERSION}").chmod(0o755)
        pinned = str(bindir / f"clang++-{CLANG_VERSION}")
        assert clang_binary() == pinned and clang_binary(pinned=False) == pinned
        os.environ["CLANG"] = "/opt/my/clang++"
        assert clang_binary() == "/opt/my/clang++" == clang_binary(pinned=False)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        make_fake(root)
        work = Path(tmp) / "work"
        work.mkdir()
        clang = clang_binary(pinned=False)
        if clang != shutil.which(f"clang++-{CLANG_VERSION}") and not os.environ.get("CLANG"):
            print(f"check-api-surface: no clang++-{CLANG_VERSION}, self-test under {clang}")
        listed = Path(tmp) / "experimental.txt"
        listed.write_text(
            "# comment\n\nswarm::core::Fuzzy\\w*  # a family\nns3::Monitor::Location\n"
        )
        load_experimental(listed)
        inc = root / "ns3inc"
        text = generate(root, inc, root / "core", work, pinned=False)
        got = set(items(text))
        expect = {
            "core enum class swarm::core::Kind : std::uint8_t",
            "core enumerator swarm::core::Kind::kA = 0",
            "core enumerator swarm::core::Kind::kB = 5",
            "core enumerator swarm::core::Kind::kC = 6",
            "core var swarm::core::kWireVersion (constexpr): const std::uint8_t = 3",
            "core alias swarm::core::NodeAddress = std::uint32_t",
            "core class swarm::core::Table",
            "core function swarm::core::Table::Table public explicit: void (int) [defaults 0=4 * 2]",
            "core function swarm::core::Table::~Table public virtual constexpr: void () = default",
            "core function swarm::core::Table::pick public virtual: int (double) const = 0",
            "core function swarm::core::Table::count public static: int ()",
            "core field swarm::core::Table::visible (public): int = 1",
            "core function swarm::core::Table::hook protected: void (NodeAddress, bool) [defaults 1=true]",
            "core template<typename T, int N = 2> struct swarm::core::Ring",
            "core field swarm::core::Ring::v (public): T[N]",
            "core template<typename T> function swarm::core::twice: T (T)",
            "core function swarm::core::free_fn: int (int, int) [defaults 1=kWireVersion]",
            "core struct swarm::core::testbench::Rng",
            "core function swarm::core::testbench::Rng::next public: std::uint64_t ()",
            "ns3 var ns3::kSwarmCoreApiVersion (constexpr): const uint32_t = 2",
            "ns3 class ns3::Monitor : public Object",
            "ns3 function ns3::Monitor::GetTypeId public static: TypeId ()",
            "ns3 function ns3::Monitor::Watch public: void (swarm::core::NodeAddress)",
            "ns3 function ns3::Monitor::OnChange protected virtual: void (bool)",
            "typeid ns3::Monitor parent=Object group=SwarmCore constructor=yes",
            "attribute ns3::Monitor::Alpha initial=DoubleValue(0.5) checker=MakeDoubleChecker<double>(0, 1)",
            "trace ns3::Monitor::Change callback=ns3::Monitor::ChangeCallback",
            "trace ns3::Monitor::Old callback=ns3::Monitor::ChangeCallback",
            "trace-support ns3::Monitor::Old TypeId::SupportLevel::DEPRECATED",
            "core function swarm::core::old_fn: int ()",
            "core template<> struct swarm::core::Ring<bool, 1>",
            "core field swarm::core::Ring<bool, 1>::only (public): bool",
            "core var swarm::core::kMax (constexpr): const unsigned long = static_cast<unsigned long>(sizeof(short)) << 8",
            "core struct swarm::core::Base",
            "experimental core struct swarm::core::FuzzyThing",
            "experimental core field swarm::core::FuzzyThing::x (public): int",
            "core function swarm::core::Base::run protected: void ()",
            "core struct swarm::core::Derived : public Base",
            "core using swarm::core::Derived::Base::run (public)",
            "attribute ns3::Monitor::Url initial=BooleanValue(true) checker=MakeBooleanChecker()",
            "attribute ns3::Monitor::Bracket initial=StringValue(std::string(1, ')')) checker=MakeStringChecker()",
            "core struct swarm::core::Opaque (incomplete)",
            "core function swarm::core::text_only: int (const char *) "
            '[defaults 0="class swarm::core::Opaque text"]',
            "core template<typename T> struct swarm::core::Outer",
            "core template<> struct swarm::core::Outer<int>",
            "core struct swarm::core::Outer<int>::Whole (public)",
            "core struct swarm::core::Outer<int>::Opaque (public) (incomplete)",
            "core template<typename T> class swarm::core::OpaqueOf (incomplete)",
            "attribute ns3::Monitor::Shifted initial=DoubleValue(1 << 3) checker=MakeDoubleChecker<double>()",
            "core deprecated swarm::core::old_fn",
            # whitespace inside a literal is kept: "a  b" and "a b" are two defaults (swarm-routing/swarm-core#35)
            "core function swarm::core::spaced: int (const char *, char) [defaults 0=\"a  b\"; 1=' ']",
            # `final` is recorded on a class and on a method (swarm-routing/swarm-core#35)
            "core struct swarm::core::Step",
            "core function swarm::core::Step::~Step public virtual: void () noexcept",
            "core function swarm::core::Step::step public virtual: void ()",
            "core struct swarm::core::Sealed final : public Step",
            "core function swarm::core::Sealed::step public final: void ()",
        }
        missing, extra = expect - got, got - expect
        # the destructor's spelling of noexcept varies with clang; accept either form
        for line in list(missing):
            alt = line.replace(" noexcept", "")
            if alt in extra:
                missing.discard(line)
                extra.discard(alt)
        assert not missing and not extra, f"missing {sorted(missing)}\nextra {sorted(extra)}"
        assert not any("hidden_" in g or "secret" in g or "nope" in g or "m_x" in g for g in got)
        # determinism: the same sources give the same bytes
        work2 = Path(tmp) / "work2"
        work2.mkdir()
        assert generate(root, inc, root / "core", work2, pinned=False) == text
        # core/ alone (swarm-core): its `core` lines and nothing else
        cases = Path(tmp) / "cases"
        shutil.copytree(root / "core", cases / "core-only" / "core")
        (cases / "w1").mkdir()
        alone = items(generate(cases / "core-only", None, None, cases / "w1", pinned=False))
        ns3_kinds = ("ns3 ", "typeid ", "attribute ", "trace ", "trace-support ")
        assert set(alone) == {x for x in got if not x.startswith(ns3_kinds)}
        # a module on another repository's core/ (swarm-adapter-ns3): no `core` line
        shutil.copytree(root, cases / "module", ignore=shutil.ignore_patterns("core", "ns3inc"))
        (cases / "w2").mkdir()
        module = generate(cases / "module", inc, root / "core", cases / "w2", pinned=False)
        assert set(items(module)) == got - set(alone)
        # a module without an ns-3 tree, and a directory with nothing to record: refused
        for bad, why in ((cases / "module", "name an ns-3"), (cases, "neither")):
            try:
                generate(bad, None, None, cases / "w2", pinned=False)
                raise AssertionError(f"{bad} must fail")
            except SurfaceError as e:
                assert why in str(e), e
        # the lock: its keys read, a missing one refused
        (root / LOCK).write_text(
            "# comment\nSWARM_CORE_REPO=o/r\nSWARM_CORE_TAG=v1.2.3\nSWARM_CORE_ASSET=a.tar.gz\nSWARM_CORE_SHA256=ab\n"
        )
        assert read_lock(root / LOCK)["TAG"] == "v1.2.3"
        (root / LOCK).write_text("SWARM_CORE_REPO=o/r\n")
        try:
            read_lock(root / LOCK)
            raise AssertionError("a lock without a tag must fail")
        except SurfaceError:
            pass
        # the check
        assert findings(text, text, text, "feat: x", "") == []
        added = text + "core function swarm::core::new_fn: int ()\n"
        assert findings(added, added, text, "feat: add", "") == [], "an addition is not breaking"
        stale = findings(text, added, text, "feat: add", "")
        assert len(stale) == 1 and "stale" in stale[0]
        removed = HEADER + "".join(f"{x}\n" for x in sorted(got) if "free_fn" not in x)
        f = findings(removed, removed, text, "feat: drop free_fn", "")
        assert len(f) == 1 and "free_fn" in f[0] and "not marked breaking" in f[0]
        assert findings(removed, removed, text, "feat!: drop free_fn", "") == []
        assert findings(removed, removed, text, "refactor(core)!: drop", "") == []
        assert (
            findings(removed, removed, text, "feat: drop", "text\n\nBREAKING CHANGE: free_fn goes")
            == []
        )
        assert (
            findings(removed, removed, text, "feat: drop", "text\n\nBREAKING-CHANGE: free_fn goes")
            == []
        )
        # a footer quoted inside a code fence is an example, not the PR's mark (swarm-routing/swarm-core#35)
        for fence in ("```", "~~~", "````"):
            quoted = f"how to mark one:\n\n{fence}text\nBREAKING CHANGE: say what\n{fence}\n"
            f = findings(removed, removed, text, "feat: drop", quoted)
            assert len(f) == 1 and "not marked breaking" in f[0], fence
            assert (
                findings(removed, removed, text, "feat: drop", quoted + "\nBREAKING CHANGE: x")
                == []
            )
        unclosed = "```\nBREAKING CHANGE: inside an unclosed fence\n"
        assert len(findings(removed, removed, text, "feat: drop", unclosed)) == 1
        # the list: a name and what is in it, never a longer name; a bad line refused
        assert experimental("swarm::core::FuzzyThing::x")
        assert experimental("ns3::Monitor::Location")
        assert not experimental("ns3::Monitor::LocationProvider")
        assert not experimental("ns3::Monitor")
        listed.write_text("ns3::(\n")
        try:
            load_experimental(listed)
            raise AssertionError("a line that is no regular expression must fail")
        except SurfaceError as e:
            assert "experimental.txt:1" in str(e), e
        load_experimental(None)
        assert not experimental("swarm::core::FuzzyThing")
        # an experimental item may go or change in any release; a frozen one made experimental may not
        no_exp = HEADER + "".join(f"{x}\n" for x in sorted(got) if "FuzzyThing" not in x)
        assert findings(no_exp, no_exp, text, "feat: drop", "") == []
        frozen = text.replace(
            "experimental core struct swarm::core::FuzzyThing",
            "core struct swarm::core::FuzzyThing",
        )
        f = findings(text, text, frozen, "feat: mark", "")
        assert len(f) == 1 and "FuzzyThing" in f[0]
        assert findings(removed, removed, None, "feat: drop", "") == [], (
            "no base record: nothing to compare"
        )
        with contextlib.redirect_stdout(io.StringIO()):
            assert report([], strict=True) == 0
            assert report(["x"], strict=False) == 0 and report(["x"], strict=True) == 1
        clang_choice(Path(tmp) / "bin")
        assert split_args('"a, b", F(1, 2), G<int, 3>()') == ['"a, b"', "F(1, 2)", "G<int, 3>()"]
        # operators are not template brackets; `>>` closes two of those
        for one in (
            "UintegerValue(1 << 3)",
            "UintegerValue(16 >> 2)",
            "BooleanValue(a < b)",
            "BooleanValue(a > b)",
            "BooleanValue(a <= b)",
            "BooleanValue(a >= b)",
            "UintegerValue(p->n)",
            "MakeX<std::vector<int>>(1, 2)",
            "MakeX<(8 >> 1), int>()",
            "1 << 3",
            "a < b",
            "p->n",
        ):
            assert split_args(f"{one}, MakeY<int, 2>(), 3") == [one, "MakeY<int, 2>()", "3"], one
        # a character literal is one, a digit separator is not
        assert split_args("F(','), ')', 1'000, 2'000'000") == [
            "F(',')",
            "')'",
            "1'000",
            "2'000'000",
        ]
        assert strip_comments("1'000 /* x */ 2'000") == "1'000   2'000"
        for number in ("1'000", "0x1.a'bp0", "0x.a'bp0", ".1'25", "1.5'0", "1e+1'0", "0b1'0"):
            assert split_args(f"V({number}), F()") == [f"V({number})", "F()"], number
        for char in ("')'", "u8')'", "L','", "'\\''"):
            assert split_args(f"V({char}), F()") == [f"V({char})", "F()"], char
        # a comment makes no module
        plain = Path(tmp) / "plain"
        plain.mkdir()
        (plain / "CMakeLists.txt").write_text("project(x)  # no build_lib( here\n")
        assert not has_module(plain)
        # nor does a `#[=[` inside a bracket argument open a comment
        (plain / "CMakeLists.txt").write_text("set(x [[#[=[ ]])\nbuild_lib(\n)\n# ]=]\n")
        assert has_module(plain)
        # more diagnostics than a pipe holds do not block the reader
        noisy = [sys.executable, "-c", "import sys; sys.stderr.write('w' * 300000); print('x')"]
        signal.signal(signal.SIGALRM, signal.default_int_handler)
        signal.alarm(20)
        try:
            assert list(top_level_namespaces(noisy, work, {"x"})) == []
        finally:
            signal.alarm(0)
        failing = [sys.executable, "-c", "import sys; sys.exit('the reason')"]
        try:
            list(top_level_namespaces(failing, work, {"x"}))
            raise AssertionError("a failing clang accepted")
        except SurfaceError as e:
            assert "the reason" in str(e), e
        # whitespace inside a literal is part of the value, elsewhere it is not
        assert split_args('StringValue("a  b"),\n    F(1,\n      2)') == [
            'StringValue("a  b")',
            "F(1, 2)",
        ]
        # the asset name of a lock never chooses where the download is written
        victim = Path(tmp) / "victim"
        victim.write_text("kept")
        evil = Path(tmp) / "evil"
        evil.mkdir()
        (evil / LOCK).write_text(
            "SWARM_CORE_REPO=x/y\nSWARM_CORE_TAG=v1\nSWARM_CORE_SHA256=0\n"
            f"SWARM_CORE_ASSET={victim}\n"
        )
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(b"x")):
            try:
                swarm_core_from_lock(evil, work)
                raise AssertionError("a wrong SHA256 accepted")
            except SurfaceError:
                pass
        assert victim.read_text() == "kept"
    print("check-api-surface: self-test ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
