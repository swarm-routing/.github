// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Command release-paragraph writes the changelog paragraph of a release whose
// Commitizen section is empty (see internal/releaseparagraph).
package main

import (
	"net/http"
	"os"
	"time"

	"github.com/swarm-routing/.github/internal/releaseparagraph"
)

func main() {
	os.Exit(releaseparagraph.Main(os.Args[1:], os.Getenv, &http.Client{Timeout: 60 * time.Second},
		"https://api.github.com", os.Stdout, os.Stderr))
}
