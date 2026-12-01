#!/usr/bin/env bash
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
#
# This repository's own licence-header check: the one definition ci.yml's
# "Licence headers" step and the local commands (AGENTS.md, docs/development.md,
# docs/tools.md) share (#1107). Everything here is dual-licensed tooling except
# the ns-3 fixture module of ns3-ci-selftest.yml, GPL-2.0-only (LICENSING.md).
set -euo pipefail
cd "$(dirname "$0")/../.."
fx=tools/checks/fixtures/ns3-ci/protocol-hello
exec tools/checks/check-headers.sh --dual '' \
  --gpl-only "$fx/model/protocol-hello.h" \
  --gpl-only "$fx/model/protocol-hello.cc" \
  --gpl-only "$fx/test/protocol-hello-test-suite.cc" .
