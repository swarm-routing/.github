# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: GPL-2.0-only
#
# ns3-image-selftest.yml fixture, a `:subdir` dependency: the module finds its
# repository's ../core as swarm-routing/ARA's ns3/CMakeLists.txt does (the real
# path of this directory, so through ns-3's contrib/ link), and fails without
# it, as it did when the image copied only the subdirectory (#1127).
get_filename_component(_sibling_dir "${CMAKE_CURRENT_SOURCE_DIR}" REALPATH)
get_filename_component(_sibling_core "${_sibling_dir}/../core" ABSOLUTE)
if(NOT EXISTS "${_sibling_core}/sibling-core.h")
  message(FATAL_ERROR "sibling-hello: ${_sibling_core}/sibling-core.h not found; the build needs the module's whole checkout")
endif()
include_directories("${_sibling_core}")

build_lib(
  LIBNAME sibling-hello
  SOURCE_FILES model/sibling-hello.cc
  HEADER_FILES model/sibling-hello.h
  TEST_SOURCES test/sibling-hello-test-suite.cc
)
