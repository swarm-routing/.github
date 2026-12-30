#!/usr/bin/env bash
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
#
# A core and its tests in Release with -fPIC, as vcpkg's x64-linux toolchain
# compiles the port (#922). Run by action.yml, from the repository's root:
#
#   core-release.sh SOURCE [TOOLCHAIN [INSTALLED_DIR [WARNINGS_AS_ERRORS]]]
#   core-release.sh --self-test     # needs cmake and a C++ compiler
#
# A composite step takes no timeout-minutes, so each command has its own cap.
set -euo pipefail

build() {  # SOURCE [TOOLCHAIN [INSTALLED_DIR [WARNINGS_AS_ERRORS]]]
  local out=build/core-release args=(-DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS=-fPIC)
  if [ -n "${2:-}" ]; then
    args+=("-DCMAKE_TOOLCHAIN_FILE=$2" "-DVCPKG_INSTALLED_DIR=$(realpath -m "${3:-build/vcpkg_installed}")")
  fi
  case ${4:-false} in
    false) args+=(-UCMAKE_COMPILE_WARNING_AS_ERROR) ;;  # a run with true leaves it in the cache
    true)
      # CMake before 3.24 ignores the variable, and the build would only look strict
      cmake --help-variable CMAKE_COMPILE_WARNING_AS_ERROR > /dev/null
      args+=(-DCMAKE_COMPILE_WARNING_AS_ERROR=ON) ;;
    *) echo "core-release: warnings-as-errors is true or false, not '$4'" >&2; exit 2 ;;
  esac
  timeout 300 cmake -S "$1" -B "$out" "${args[@]}"
  timeout 600 cmake --build "$out" -j "$(nproc)"
  timeout 300 ctest --test-dir "$out" --output-on-failure --no-tests=error
}

self_test() {
  local tmp
  tmp=$(mktemp -d)
  # shellcheck disable=SC2064  # tmp is this call's
  trap "rm -rf '$tmp'" EXIT
  try() {  # name want(pass|fail) source-text cmake-line [toolchain [warnings-as-errors]]; the log is $tmp/log
    local got=pass
    rm -rf "$tmp/repo"; mkdir -p "$tmp/repo/core"
    printf '%s\n' "$3" > "$tmp/repo/core/t.cc"
    printf '%s\n' 'cmake_minimum_required(VERSION 3.20)' 'project(t LANGUAGES CXX)' 'enable_testing()' \
      'add_executable(t t.cc)' "target_compile_options(t PRIVATE -Wall $own)" "$4" > "$tmp/repo/core/CMakeLists.txt"
    (cd "$tmp/repo"; "$self" core "${5:-}" '' "${6:-}") > "$tmp/log" 2>&1 || got=fail
    [ "$got" = "$2" ] || { echo "self-test: FAIL $1: $got"; tail -20 "$tmp/log"; exit 1; }
  }
  local self flags own=-Werror test='add_test(NAME t COMMAND t)'
  self=$(realpath "$0")
  flags='#if !defined(__PIC__) || defined(__PIE__) || !defined(NDEBUG) || !defined(__OPTIMIZE__)
#error not the flags of the port
#endif'
  try "the port's flags" pass "$flags
int main() {}" "$test"
  try "a warning is an error" fail 'int main() { int unused; }' "$test"
  own=''
  try "a warning in a core without -Werror" pass 'int main() { int unused; }' "$test"
  grep -q 'Wunused-variable' "$tmp/log" || { echo "self-test: FAIL no warning to judge"; exit 1; }
  try "the same with warnings-as-errors" fail 'int main() { int unused; }' "$test" '' true
  grep -Eq 'Werror(=|,-W)unused-variable' "$tmp/log" || { echo "self-test: FAIL warnings-as-errors: another reason"; exit 1; }
  if ! (cd "$tmp/repo"; "$self" core '' '' false) > "$tmp/log" 2>&1; then
    echo "self-test: FAIL false after true in one build directory"; tail -20 "$tmp/log"; exit 1
  fi
  try "warnings-as-errors without a warning" pass 'int main() {}' "$test" '' true
  try "warnings-as-errors neither true nor false" fail 'int main() {}' "$test" '' yes
  own=-Werror
  try "a failing test" fail 'int main() { return 1; }' "$test"
  try "no test" fail 'int main() {}' ''
  grep -q 'No tests were found' "$tmp/log" || { echo "self-test: FAIL no test: another reason"; exit 1; }
  # shellcheck disable=SC2016  # CMake expands it
  echo 'message(STATUS "installed: ${VCPKG_INSTALLED_DIR}")' > "$tmp/chain.cmake"
  try "vcpkg's toolchain" pass 'int main() {}' "$test" "$tmp/chain.cmake"
  grep -q "installed: $(realpath "$tmp")/repo/build/vcpkg_installed" "$tmp/log" || { echo "self-test: FAIL the toolchain is not used"; exit 1; }
  echo "self-test: PASS"
}

case ${1:-} in
  --self-test) self_test ;;
  '' | -*) echo "usage: core-release.sh SOURCE [TOOLCHAIN [INSTALLED_DIR [WARNINGS_AS_ERRORS]]] | --self-test" >&2; exit 2 ;;
  *) build "$@" ;;
esac
