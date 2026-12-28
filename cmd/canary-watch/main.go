// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Command canary-watch keeps a ticket open in a repository whose dependency
// canary fails (see internal/canarywatch).
package main

import (
	"net/http"
	"os"
	"time"

	"github.com/swarm-routing/.github/internal/canarywatch"
)

func main() {
	os.Exit(canarywatch.Main(os.Args[1:], os.Getenv, &http.Client{Timeout: 60 * time.Second},
		"https://api.github.com", os.Stdout, os.Stderr))
}
