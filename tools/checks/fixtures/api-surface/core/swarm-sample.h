// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only
//
// The fixture of api-surface-selftest.yml: a core/ with one frozen and one
// experimental item.
#ifndef SWARM_SAMPLE_H
#define SWARM_SAMPLE_H

namespace swarm::core {

struct Sample {
    int value = 1;
};

struct Trial {};

}  // namespace swarm::core

#endif  // SWARM_SAMPLE_H
