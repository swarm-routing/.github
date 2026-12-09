// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Command ns3-image-pin checks and moves a protocol repository's pins on
// swarm-routing/.github's ns3-image.lock (see internal/ns3imagepin):
// `ns3-image-pin --lock LOCK [--root DIR] [--added FILE]... [--stale
// fail|warn|bump-pr] [--bump-open] [--bump [--write]]`.
package main

import (
	"os"

	"github.com/swarm-routing/.github/internal/ns3imagepin"
)

func main() {
	os.Exit(ns3imagepin.Main(os.Args[1:], os.Stdout, os.Stderr))
}
