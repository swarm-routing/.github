// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Command stale-runs lists, and with --cancel cancels, stale workflow runs (see internal/staleruns).
package main

import (
	"net/http"
	"os"
	"time"

	"github.com/swarm-routing/.github/internal/staleruns"
)

func main() {
	os.Exit(staleruns.Main(os.Args[1:], os.Getenv, &http.Client{Timeout: 60 * time.Second},
		"https://api.github.com", os.Stdout, os.Stderr))
}
