// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

package settingsfacts

import (
	"bytes"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"os"
	"sort"
	"time"

	"github.com/swarm-routing/.github/internal/github"
)

// Permission is one row of the declaration: used by something, or reserved.
type Permission struct {
	// Title is the name GitHub's settings page shows.
	Title string `json:"title"`
	// API is the name the API returns; empty while no run has shown it
	// (GitHub's published schema lacks some), which is drift until filled in.
	API string `json:"api"`
	// Level is read, write or admin.
	Level string `json:"level"`
	// UsedBy names the workflows and tools that need it.
	UsedBy []string `json:"used_by,omitempty"`
	// Reserved says why an unused permission is kept.
	Reserved string `json:"reserved,omitempty"`
}

// Declaration is templates/github-app/swarm-routing-bot.json.
type Declaration struct {
	App                 string       `json:"app"`
	RepositorySelection string       `json:"repository_selection"`
	Permissions         []Permission `json:"permissions"`
}

// Installation is the part of the App's installation reported.
type Installation struct {
	AppSlug             string            `json:"app_slug"`
	RepositorySelection string            `json:"repository_selection"`
	Permissions         map[string]string `json:"permissions"`
}

func load(file string) (Declaration, error) {
	var d Declaration
	data, err := os.ReadFile(file)
	if err != nil {
		return d, err
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&d); err != nil {
		return d, fmt.Errorf("%s: %v", file, err)
	}
	return d, d.validate()
}

func (d Declaration) validate() error {
	var errs []error
	bad := func(format string, a ...any) { errs = append(errs, fmt.Errorf("declaration: "+format, a...)) }
	if d.App == "" || (d.RepositorySelection != "all" && d.RepositorySelection != "selected") {
		bad("app, or repository_selection (all or selected), is missing")
	}
	if len(d.Permissions) == 0 {
		bad("no permissions")
	}
	titles, apis := map[string]bool{}, map[string]bool{}
	for _, p := range d.Permissions {
		if p.Title == "" || titles[p.Title] {
			bad("title %q is empty or there twice", p.Title)
		}
		if p.API != "" && apis[p.API] {
			bad("api %q is there twice", p.API)
		}
		titles[p.Title], apis[p.API] = true, true
		if p.Level != "read" && p.Level != "write" && p.Level != "admin" {
			bad("%s: level %q is not read, write or admin", p.Title, p.Level)
		}
		if (len(p.UsedBy) > 0) == (p.Reserved != "") {
			bad("%s: needs either used_by or reserved", p.Title)
		}
	}
	return errors.Join(errs...)
}

func (d Declaration) byAPI() map[string]Permission {
	m := map[string]Permission{}
	for _, p := range d.Permissions {
		if p.API != "" {
			m[p.API] = p
		}
	}
	return m
}

func (d Declaration) unnamed() (out []Permission) {
	for _, p := range d.Permissions {
		if p.API == "" {
			out = append(out, p)
		}
	}
	return out
}

func sortedKeys(m map[string]string) []string {
	var out []string
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// Drift compares the installation with the declaration, in both directions.
func Drift(d Declaration, in Installation) []string {
	var out []string
	if in.AppSlug != d.App {
		out = append(out, fmt.Sprintf("the App is %q, declared %q", in.AppSlug, d.App))
	}
	if in.RepositorySelection != d.RepositorySelection {
		out = append(out, fmt.Sprintf("installed on %q repositories, declared %q", in.RepositorySelection, d.RepositorySelection))
	}
	rows := d.byAPI()
	for _, k := range sortedKeys(in.Permissions) {
		if p, ok := rows[k]; !ok {
			out = append(out, fmt.Sprintf("%s: %s is granted, not declared", k, in.Permissions[k]))
		} else if p.Level != in.Permissions[k] {
			out = append(out, fmt.Sprintf("%s: %s is granted, %s declared", k, in.Permissions[k], p.Level))
		}
	}
	for _, p := range d.Permissions {
		if p.API == "" {
			out = append(out, fmt.Sprintf("%s (%s): declared without its API name; take it from the undeclared ones", p.Title, p.Level))
		} else if in.Permissions[p.API] == "" {
			out = append(out, fmt.Sprintf("%s: %s is declared, not granted", p.API, p.Level))
		}
	}
	return out
}

func readInstallation(app github.Client) (Installation, error) {
	var in Installation
	data, err := app.Do("GET", "orgs/"+Org+"/installation", nil)
	if err != nil {
		return in, err
	}
	if err := json.Unmarshal(data, &in); err != nil {
		return in, err
	}
	if len(in.Permissions) == 0 {
		return in, errors.New("no permissions in the answer")
	}
	return in, nil
}

// appJWT is the App's own token (RS256, 9 minutes; GitHub allows 10), which
// alone may read the installation. An error never quotes the key.
func appJWT(id, key string, now time.Time) (string, error) {
	block, _ := pem.Decode([]byte(key))
	if block == nil {
		return "", errors.New("BOT_APP_PRIVATE_KEY is not a PEM key")
	}
	priv, err := x509.ParsePKCS1PrivateKey(block.Bytes)
	if err != nil {
		k, err := x509.ParsePKCS8PrivateKey(block.Bytes)
		var ok bool
		if priv, ok = k.(*rsa.PrivateKey); err != nil || !ok {
			return "", errors.New("BOT_APP_PRIVATE_KEY is not an RSA key")
		}
	}
	claims, err := json.Marshal(map[string]any{"iat": now.Add(-time.Minute).Unix(), "exp": now.Add(9 * time.Minute).Unix(), "iss": id})
	if err != nil {
		return "", err
	}
	enc := base64.RawURLEncoding.EncodeToString
	msg := enc([]byte(`{"alg":"RS256","typ":"JWT"}`)) + "." + enc(claims)
	sum := sha256.Sum256([]byte(msg))
	sig, err := rsa.SignPKCS1v15(rand.Reader, priv, crypto.SHA256, sum[:])
	if err != nil {
		return "", errors.New("BOT_APP_PRIVATE_KEY cannot sign")
	}
	return msg + "." + enc(sig), nil
}
