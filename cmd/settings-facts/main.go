// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Command settings-facts reports environments, secret names and the org App's permissions (see internal/settingsfacts).
package main

import (
	"net/http"
	"os"
	"time"

	"github.com/swarm-routing/.github/internal/settingsfacts"
)

func main() {
	os.Exit(settingsfacts.Main(os.Args[1:], os.Getenv, &http.Client{Timeout: 60 * time.Second},
		"https://api.github.com", time.Now(), os.Stdout, os.Stderr))
}
