// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Command ns3-image-check is the image check of an ns3-image.lock bump (see
// internal/ns3imagecheck): `ns3-image-check bump|derive|budget|judge ...`.
package main

import (
	"os"

	"github.com/swarm-routing/.github/internal/ns3imagecheck"
)

func main() {
	os.Exit(ns3imagecheck.Main(os.Args[1:], os.Stdout, os.Stderr))
}
