// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only
#ifndef SIBLING_CORE_H
#define SIBLING_CORE_H

/// ns3-image-selftest.yml fixture: a simulator-free core beside the ns-3
/// module, which reaches it as ../core, as ARA's ns3/ reaches its core/.
inline int SiblingCoreAnswer() { return 42; }

#endif  // SIBLING_CORE_H
