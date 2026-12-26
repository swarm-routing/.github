#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""swarm-core's core/ keeps up with the C++ standard of the ns-3 release it supports.

    check-cxx-standard.py [--ns3 /opt/ns-3] <swarm-core>/core/CMakeLists.txt
    check-cxx-standard.py --self-test

The one copy, for swarm-routing/swarm-core (its own core/) and
swarm-routing/swarm-adapter-ns3 (the core/ of the release its swarm-core.lock
names, whose standard every module linking ${libswarm-core} inherits), run by
their `cxx-standard` checks through the action `.github/actions/cxx-standard`
(swarm-routing/swarm-adapter-ns3#272).

The rule (their docs/api-policy.md "C++ standard", swarm-routing/swarm-adapter-ns3#141): core/ targets the standard
ns-3 itself requires, its CMAKE_CXX_STANDARD_MINIMUM in
build-support/macros-and-definitions.cmake (C++23 from ns-3.46). This reads
that minimum from an ns-3 tree (in CI, the ns3-dev image's /opt/ns-3) and
fails when core/CMakeLists.txt's `set(CMAKE_CXX_STANDARD N)`, or the
`cxx_std_N` compile feature it gives swarm_core PUBLIC or INTERFACE (what a
consumer inherits; a PRIVATE one counts for nothing), is missing or below it,
or when the two disagree. A standard above ns-3's minimum passes:
the rule is a floor, so swarm-core may move first. Exit 0 when it holds, 1
when it does not, 2 on a file it cannot read.
"""

import re
import sys
import tempfile
from pathlib import Path

MINIMUM = re.compile(r"^\s*set\(CMAKE_CXX_STANDARD_MINIMUM\s+(\d+)\s*\)", re.M)
STANDARD = re.compile(r"^\s*set\(CMAKE_CXX_STANDARD\s+(\d+)\s*\)", re.M)
FEATURES = re.compile(r"\btarget_compile_features\(([^)]*)\)")
FEATURE = re.compile(r"cxx_std_(\d+)")
TOKEN = re.compile(
    r"""\\.|"(?P<quoted>(?:\\.|[^"\\])*)"|#\[(=*)\[.*?\]\2\]|#[^\n]*|\[(=*)\[.*?\]\3\]""", re.S
)


def uncommented(text: str) -> str:
    """CMake text without its comments and without what a quoted or bracket argument
    holds, none of which is a command; a quoted number stays, without its quotes."""

    def keep(m: re.Match) -> str:
        if m["quoted"] is not None:
            return m["quoted"] if m["quoted"].isdigit() else '""'
        return m[0] if m[0][0] == "\\" else ""

    return TOKEN.sub(keep, text)


def year(standard: int) -> int:
    """The year of C++N, to order standards by: C++98 is older than C++11."""
    return standard + (1900 if standard >= 90 else 2000)


def ns3_minimum(ns3: Path) -> int:
    macros = ns3 / "build-support" / "macros-and-definitions.cmake"
    found = MINIMUM.findall(uncommented(macros.read_text()))
    if not found:
        raise ValueError(f"{macros}: no set(CMAKE_CXX_STANDARD_MINIMUM N)")
    return int(found[0])


def core_standards(cmakelists: Path) -> tuple[int, list[int]]:
    text = uncommented(cmakelists.read_text())
    found = STANDARD.findall(text)
    if len(found) != 1:
        raise ValueError(
            f"{cmakelists}: expected one set(CMAKE_CXX_STANDARD N), found {len(found)}"
        )
    return int(found[0]), inherited_features(text)


def inherited_features(text: str) -> list[int]:
    """The cxx_std_N features swarm_core gives PUBLIC or INTERFACE, what a consumer
    inherits; a PRIVATE one, or one on another target, does not reach it (swarm-routing/swarm-core#36)."""
    out = []
    for call in FEATURES.findall(text):
        target, *args = call.split() or [""]
        if target != "swarm_core":
            continue
        scope = None
        for arg in args:
            if arg in ("PUBLIC", "PRIVATE", "INTERFACE"):
                scope = arg
            elif scope in ("PUBLIC", "INTERFACE") and (m := FEATURE.fullmatch(arg)):
                out.append(int(m.group(1)))
    return out


def problems(minimum: int, standard: int, features: list[int]) -> list[str]:
    out = []
    if year(standard) < year(minimum):
        out.append(f"CMAKE_CXX_STANDARD {standard} is below ns-3's minimum C++{minimum}")
    if not features:
        out.append(
            "no PUBLIC or INTERFACE cxx_std_N compile feature on swarm_core: "
            "a consumer would not inherit the standard"
        )
    for n in features:
        if n != standard:
            out.append(f"cxx_std_{n} differs from CMAKE_CXX_STANDARD {standard}")
    return out


def check(ns3: Path, cmakelists: Path) -> int:
    try:
        minimum = ns3_minimum(ns3)
        standard, features = core_standards(cmakelists)
    except (OSError, ValueError) as e:
        print(f"check-cxx-standard: {e}", file=sys.stderr)
        return 2
    bad = problems(minimum, standard, features)
    for p in bad:
        print(f"check-cxx-standard: FAIL: {cmakelists}: {p}", file=sys.stderr)
    if bad:
        print(
            "check-cxx-standard: core/ must target the C++ standard of the ns-3 release swarm-core "
            "supports (docs/api-policy.md); raise it in a minor release, with an issue in each consumer",
            file=sys.stderr,
        )
        return 1
    print(f"check-cxx-standard: OK: core/ at C++{standard}, ns-3 requires C++{minimum}")
    return 0


def self_test() -> int:
    def tree(root: Path, minimum: str | None, core: str) -> tuple[Path, Path]:
        ns3 = root / "ns-3"
        (ns3 / "build-support").mkdir(parents=True)
        macros = "set(CMAKE_CXX_STANDARD_REQUIRED ON)\n"
        if minimum is not None:
            macros = f"  set(CMAKE_CXX_STANDARD_MINIMUM {minimum})\n" + macros
        (ns3 / "build-support" / "macros-and-definitions.cmake").write_text(macros)
        cm = root / "CMakeLists.txt"
        cm.write_text(core)
        return ns3, cm

    def core(
        std: str, feature: str | None, scope: str = "PUBLIC", target: str = "swarm_core"
    ) -> str:
        text = f"project(x)\nset(CMAKE_CXX_STANDARD {std})\nset(CMAKE_CXX_STANDARD_REQUIRED ON)\n"
        if feature is not None:
            text += f"target_compile_features({target} {scope} cxx_std_{feature})\n"
        return text

    cases = [
        ("equal", "23", core("23", "23"), 0),
        ("above the minimum", "20", core("23", "23"), 0),
        ("below the minimum", "23", core("20", "20"), 1),
        ("feature below the standard", "23", core("23", "20"), 1),
        ("no feature", "23", core("23", None), 1),
        ("an INTERFACE feature is inherited", "23", core("23", "23", "INTERFACE"), 0),
        ("a PRIVATE feature is not inherited", "23", core("23", "23", "PRIVATE"), 1),
        ("a feature on another target", "23", core("23", "23", target="swarm_core_test"), 1),
        (
            "a PRIVATE feature on another target is not one",
            "23",
            core("23", "23") + "target_compile_features(swarm_core_test PRIVATE cxx_std_20)\n",
            0,
        ),
        (
            "a feature over several lines",
            "23",
            core("23", None) + "target_compile_features(\n  swarm_core\n  PUBLIC\n  cxx_std_23)\n",
            0,
        ),
        (
            "a feature after another in its scope",
            "23",
            core("23", None)
            + "target_compile_features(swarm_core PUBLIC cxx_constexpr cxx_std_23)\n",
            0,
        ),
        (
            "a PUBLIC feature after a PRIVATE section",
            "23",
            core("23", None)
            + "target_compile_features(swarm_core PRIVATE cxx_std_20 PUBLIC cxx_std_23)\n",
            0,
        ),
        (
            "a PRIVATE feature after a PUBLIC section is not one",
            "23",
            core("23", None)
            + "target_compile_features(swarm_core PUBLIC cxx_constexpr PRIVATE cxx_std_23)\n",
            1,
        ),
        ("ns-3 declares no minimum", None, core("23", "23"), 2),
        ("two standards in core/", "23", core("23", "23") + "set(CMAKE_CXX_STANDARD 20)\n", 2),
        ("a feature in a comment is not one", "23", "# cxx_std_20\n" + core("23", "23"), 0),
        (
            "a commented-out feature is missing",
            "23",
            core("23", None) + "# target_compile_features(x PUBLIC cxx_std_23)\n",
            1,
        ),
        (
            "a feature in a bracket comment is missing",
            "23",
            core("23", None) + "#[[\ntarget_compile_features(swarm_core PUBLIC cxx_std_23)\n]]\n",
            1,
        ),
        (
            "a bracket comment with = ends at its own bracket",
            "23",
            core("23", None)
            + "#[=[ ]]\ntarget_compile_features(swarm_core PUBLIC cxx_std_23)\n]=]\n",
            1,
        ),
        (
            "a bracket opened inside a line comment is not one",
            "23",
            "# see #[[ below\n" + core("23", "23") + "# ]]\n",
            0,
        ),
        (
            "ns-3's minimum in a bracket comment is not one",
            "20)\n#[[\nset(CMAKE_CXX_STANDARD_MINIMUM 26)\n]]\nset(X 1",
            core("20", "20"),
            0,
        ),
        (
            "ns-3's minimum only in a bracket comment",
            "[[x]])\n#[[\nset(CMAKE_CXX_STANDARD_MINIMUM 23)\n]]\nset(X 1",
            core("23", "23"),
            2,
        ),
        ("a quoted standard", "23", core('"23"', "23"), 0),
        ("a quoted standard below", "23", core('"20"', "20"), 1),
        ("two standards, one quoted", "23", core("23", "23") + 'set(CMAKE_CXX_STANDARD "20")\n', 2),
        ("ns-3's minimum quoted", '"23"', core("20", "20"), 1),
        (
            "a feature in a bracket argument is missing",
            "23",
            core("23", None)
            + "set(x [[\ntarget_compile_features(swarm_core PUBLIC cxx_std_23)\n]])\n",
            1,
        ),
        (
            "a feature in a quoted argument is missing",
            "23",
            core("23", None)
            + 'set(x "\ntarget_compile_features(swarm_core PUBLIC cxx_std_23)\n")\n',
            1,
        ),
        ("a # in a quoted argument is no comment", "23", 'set(x "#[[")\n' + core("23", "23"), 0),
        ("C++98 is older than C++23", "23", core("98", "98"), 1),
        ("C++23 is newer than C++98", "98", core("23", "23"), 0),
        (
            "a standard in a comment is not one",
            "23",
            "# set(CMAKE_CXX_STANDARD 17)\n" + core("23", "23"),
            0,
        ),
    ]
    failed = 0
    for name, minimum, text, want in cases:
        with tempfile.TemporaryDirectory() as d:
            ns3, cm = tree(Path(d), minimum, text)
            got = check(ns3, cm)
        if got != want:
            print(f"self-test FAIL: {name}: exit {got}, want {want}", file=sys.stderr)
            failed += 1
    print(f"check-cxx-standard self-test: {len(cases) - failed}/{len(cases)} passed")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    if argv == ["--self-test"]:
        return self_test()
    ns3 = Path("/opt/ns-3")
    if argv[:1] == ["--ns3"] and len(argv) >= 2:
        ns3, argv = Path(argv[1]), argv[2:]
    if len(argv) != 1 or argv[0].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    return check(ns3, Path(argv[0]))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
