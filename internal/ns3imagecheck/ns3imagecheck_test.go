// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

package ns3imagecheck

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const (
	oldImg = "ghcr.io/swarm-routing/ns3-dev@sha256:adf4c856ebf6942ebf3006d1cc12e911ef36257f2cfd96492d8a7b44eeb79b6b"
	newImg = "ghcr.io/swarm-routing/ns3-dev@sha256:fe8b5b6103452c734f41725ef4dc314178d8bdf1fea8435c189126b45c4e6cfb"
	sha    = "3333333333333333333333333333333333333333"
)

func run(args ...string) (int, string, string) {
	var out, errb bytes.Buffer
	code := Main(args, &out, &errb)
	return code, out.String(), errb.String()
}

func lock(t *testing.T, dir, name, version, digest string) string {
	t.Helper()
	p := filepath.Join(dir, name)
	text := "# a lock\nNS3_VERSION=" + version + "\nNS3_IMAGE_REPO=ghcr.io/swarm-routing/ns3-dev\nIMAGE_OPTIMIZED_DIGEST=" + digest + "\n"
	if err := os.WriteFile(p, []byte(text), 0o644); err != nil {
		t.Fatal(err)
	}
	return p
}

func TestBump(t *testing.T) {
	d := t.TempDir()
	o := oldImg[len("ghcr.io/swarm-routing/ns3-dev@"):]
	n := newImg[len("ghcr.io/swarm-routing/ns3-dev@"):]
	base := lock(t, d, "base.lock", "3.49", o)
	same := lock(t, d, "same.lock", "3.49", o)
	patched := lock(t, d, "patched.lock", "3.49", n)
	release := lock(t, d, "release.lock", "3.50", n)
	if code, out, _ := run("bump", base, same); code != 0 || out != "bump=false\n" {
		t.Errorf("same digest: %d %q", code, out)
	}
	if code, out, _ := run("bump", base, patched); code != 0 || out != "bump=true\nold="+oldImg+"\nnew="+newImg+"\nisolates=image\n" {
		t.Errorf("a patched image: %d %q", code, out)
	}
	if code, out, _ := run("bump", base, release); code != 0 || !strings.HasSuffix(out, "isolates=ns3\n") {
		t.Errorf("a new ns-3 release: %d %q", code, out)
	}
	// a base with no lock yet (the lock's first PR) is no bump
	if code, out, _ := run("bump", filepath.Join(d, "none.lock"), patched); code != 2 {
		t.Errorf("a missing base: %d %q", code, out)
	}
	empty := filepath.Join(d, "empty.lock")
	_ = os.WriteFile(empty, []byte("# nothing\n"), 0o644)
	if code, out, _ := run("bump", empty, patched); code != 0 || out != "bump=false\n" {
		t.Errorf("a base with no digest: %d %q", code, out)
	}
	if code, _, _ := run("bump", base, empty); code != 2 {
		t.Error("a head with no digest is an error")
	}
}

// The derived plan: the smoke plan's cells, cap, program and repo; one
// source_sha; arms old (the control) and new pinned to the two images; the
// smoke plan's own pins and arms gone; its job's inputs kept.
func TestDerive(t *testing.T) {
	smoke, err := os.ReadFile("testdata/smoke.yaml")
	if err != nil {
		t.Fatal(err)
	}
	out, err := Derive(smoke, sha, oldImg, newImg, "image")
	if err != nil {
		t.Fatal(err)
	}
	var p map[string]any
	if err := json.Unmarshal(out, &p); err != nil {
		t.Fatal(err)
	}
	cells := p["cells"].(map[string]any)
	job := p["jobs"].([]any)[0].(map[string]any)
	pins := p["pins"].(map[string]any)
	switch {
	case p["generation"] != "ns3-image-adf4c85-fe8b5b6",
		p["source_sha"] != sha,
		p["image"] != oldImg,
		p["control"] != ArmOld,
		p["isolates"] != "image",
		p["repo"] != "swarm-routing/fixture",
		p["cap"] != float64(4),
		len(cells) != 2,
		len(p["arms"].(map[string]any)) != 2,
		len(pins) != 1,
		pins[ArmNew].(map[string]any)["image"] != newImg,
		job["cells"] != "*",
		job["inputs"].(map[string]any)["protocols"] != "fixture":
		t.Fatalf("derived plan:\n%s", out)
	}
	if arms := job["arms"].([]any); len(arms) != 2 || arms[0] != ArmOld || arms[1] != ArmNew {
		t.Fatalf("job arms %v", arms)
	}
	if strings.Contains(string(out), "1111111") || strings.Contains(string(out), "\"head\"") {
		t.Fatalf("the smoke plan's own pins or arms kept:\n%s", out)
	}
	again, _ := Derive(smoke, sha, oldImg, newImg, "image")
	if !bytes.Equal(out, again) {
		t.Fatal("not deterministic")
	}
	if out, _ := Derive(smoke, sha, oldImg, newImg, "ns3"); !strings.Contains(string(out), `"isolates": "ns3"`) {
		t.Fatal("--isolates ns3 not carried")
	}
	for name, args := range map[string][5]string{
		"short sha":    {"abc", oldImg, newImg, "image"},
		"tag image":    {sha, "ghcr.io/swarm-routing/ns3-dev:latest-optimized", newImg, "image"},
		"same images":  {sha, oldImg, oldImg, "image"},
		"bad isolates": {sha, oldImg, newImg, "args"},
	} {
		if _, err := Derive(smoke, args[0], args[1], args[2], args[3]); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
	for name, text := range map[string]string{
		"no cells": "repo: swarm-routing/x\ncells: {}\n",
		"no repo":  "cells: {a: {}}\n",
		"empty":    "",
		"not yaml": "cells: [\n",
	} {
		if _, err := Derive([]byte(text), sha, oldImg, newImg, "image"); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

func TestDeriveCommand(t *testing.T) {
	f := filepath.Join(t.TempDir(), "plan.json")
	code, out, errs := run("derive", "testdata/smoke.yaml", "--source-sha", sha, "--old", oldImg, "--new", newImg, "--out", f)
	if code != 0 || !strings.Contains(out, "fe8b5b6 against adf4c85") {
		t.Fatalf("%d %q %q", code, out, errs)
	}
	if b, err := os.ReadFile(f); err != nil || !json.Valid(b) {
		t.Fatalf("not JSON: %v", err)
	}
	if code, _, _ := run("derive", "testdata/smoke.yaml", "--source-sha", "x", "--old", oldImg, "--new", newImg); code != 2 {
		t.Error("a bad source sha must exit 2")
	}
}

// testdata/plan-output.txt is `ns3-campaign plan` on a derived plan (ARA's
// smoke, sim-tools 5c2e6b9, the store seeded from ARA's committed cells).
func TestBudget(t *testing.T) {
	if code, out, _ := run("budget", "--minutes", "60", "testdata/plan-output.txt"); code != 0 || !strings.Contains(out, "10.4 runner-minutes over 4 job(s)") {
		t.Fatalf("within budget: %d %q", code, out)
	}
	if code, out, _ := run("budget", "--minutes", "10", "testdata/plan-output.txt"); code != 1 || !strings.Contains(out, "over the budget of 10") {
		t.Fatalf("over budget: %d %q", code, out)
	}
	for name, text := range map[string]string{
		"no samples":  "limit\tno ##PERF## samples: no job's wall time is known, none is checked against 238 min\n",
		"unknown job": "limit\told/a\t~2.6 min\tok\nlimit\tnew/a\tunknown\t(no samples for its arms)\n",
		"no lines":    "old/a\tns-3 ?\n",
	} {
		if _, _, err := Budget(text, 600); err == nil {
			t.Errorf("%s: no refusal", name)
		}
	}
	if total, jobs, err := Budget("limit\tx\t<=5.0 min\tok\t(upper bound)\nlimit\ty\t~1.5 min\tOVER 238 min\n", 600); err != nil || total != 6.5 || jobs != 2 {
		t.Errorf("an upper bound and an OVER line: %v %v %v", total, jobs, err)
	}
	if code, _, _ := run("budget", "testdata/plan-output.txt"); code != 2 {
		t.Error("no --minutes must exit 2")
	}
}

// A bound printed as ±0.00 hides a small consistent shift: the Wilcoxon p decides
// there (CodeRabbit on #1225); every delta zero prints p=n/a and holds.
func TestJudgeRounding(t *testing.T) {
	for _, c := range []struct {
		line  string
		moved bool
	}{
		{"dPDR +0.00 [+0.00,+0.00]pp p=n/a  d_NRL +0.00 [+0.00,+0.00] p=n/a -> PAIRED-NOISE", false},
		{"dPDR +0.00 [+0.00,+0.00]pp p=n/a  d_NRL +0.00 [+0.00,+0.00] p=1.91e-06 -> PAIRED-NOISE", true},
		{"dPDR +0.10 [+0.00,+0.20]pp p=0.21  d_NRL +0.00 [-0.01,+0.01] p=0.9 -> PAIRED-NOISE", false},
		{"dPDR -0.10 [-0.20,-0.00]pp p=0.03  d_NRL +0.00 [-0.01,+0.01] p=0.9 -> PAIRED-NOISE", true},
		{"dPDR +0.10 [-0.30,+0.50]pp p=0.01  d_NRL +0.00 [-0.01,+0.01] p=0.9 -> PAIRED-NOISE", false},
	} {
		fds := Judge("new\tcell\tproto\tpaired 95% CI (n=20): " + c.line + "\n")
		if len(fds) != 1 || fds[0].Unpaired || (len(fds[0].Moved) > 0) != c.moved {
			t.Errorf("%q: %+v, want moved=%v", c.line, fds, c.moved)
		}
	}
}

// Every job of the smoke plan is kept with its cells and inputs; only its arms change.
func TestDeriveKeepsEveryJob(t *testing.T) {
	smoke := []byte("repo: swarm-routing/x\ncells: {a: {}, b: {}}\njobs:\n" +
		"  - {arms: [base, head], cells: [a], inputs: {protocols: x}}\n" +
		"  - {arms: [head], cells: [b], inputs: {protocols: \"x,aodv\"}}\n")
	out, err := Derive(smoke, sha, oldImg, newImg, "image")
	if err != nil {
		t.Fatal(err)
	}
	var p struct {
		Jobs []struct {
			Arms   []string       `json:"arms"`
			Cells  []string       `json:"cells"`
			Inputs map[string]any `json:"inputs"`
		} `json:"jobs"`
	}
	if err := json.Unmarshal(out, &p); err != nil {
		t.Fatal(err)
	}
	if len(p.Jobs) != 2 || p.Jobs[0].Cells[0] != "a" || p.Jobs[1].Cells[0] != "b" ||
		p.Jobs[1].Inputs["protocols"] != "x,aodv" || len(p.Jobs[1].Arms) != 2 || p.Jobs[1].Arms[1] != ArmNew {
		t.Fatalf("jobs:\n%s", out)
	}
	if _, err := Derive([]byte("repo: r\ncells: {a: {}}\njobs: [x]\n"), sha, oldImg, newImg, "image"); err == nil {
		t.Fatal("a job that is not a mapping accepted")
	}
}

func TestJudge(t *testing.T) {
	code, out, _ := run("judge", "--repo", "swarm-routing/fixture", "testdata/verdicts-held.txt")
	if code != 0 || strings.Count(out, "held\t") != 2 || !strings.Contains(out, "no gated metric moved over 2 line(s)") {
		t.Fatalf("held: %d %q", code, out)
	}
	code, out, _ = run("judge", "testdata/verdicts-moved.txt")
	if code != 1 || !strings.Contains(out, "MOVED dPDR\tgrid-rwp") || !strings.Contains(out, "MOVED d_NRL\tstatic-mesh") ||
		!strings.Contains(out, "UNPAIRED\tsparse") || !strings.Contains(out, "3 of 3 line(s) moved or unpaired") {
		t.Fatalf("moved: %d %q", code, out)
	}
	empty := filepath.Join(t.TempDir(), "v.txt")
	_ = os.WriteFile(empty, []byte("old\tgrid-rwp\tfixture\tpaired ...\n"), 0o644)
	if code, out, _ := run("judge", empty); code != 1 || !strings.Contains(out, "no verdict line") {
		t.Fatalf("no new line: %d %q", code, out)
	}
}

// The required check's three paths: a bump job that succeeded with no bump
// passes, one that succeeded with a bump is judged, and one that did not
// succeed fails, whatever its output says.
func TestGate(t *testing.T) {
	for _, c := range []struct {
		result, bump string
		code         int
		want         string
	}{
		// a pass's stdout is exactly the one GITHUB_OUTPUT record (CodeRabbit on #1228)
		{"success", "false", 0, "judge=false\n"},
		{"success", "", 0, "judge=false\n"},
		{"success", "true", 0, "judge=true\n"},
		{"failure", "", 1, `the bump job ended "failure"`},
		{"failure", "true", 1, `the bump job ended "failure"`},
		{"cancelled", "false", 1, `ended "cancelled"`},
		{"skipped", "", 1, `ended "skipped"`},
	} {
		code, out, _ := run("gate", "--bump-result", c.result, "--bump", c.bump)
		ok := code == c.code && strings.Contains(out, c.want) && !strings.Contains(out, "judge=") == (c.code != 0)
		if c.code == 0 {
			ok = code == 0 && out == c.want
		}
		if !ok {
			t.Errorf("gate %s/%q: %d %q, want %d %q", c.result, c.bump, code, out, c.code, c.want)
		}
	}
	if code, _, _ := run("gate"); code != 2 {
		t.Error("gate with no --bump-result must exit 2")
	}
}

func TestUsage(t *testing.T) {
	for _, args := range [][]string{{}, {"nope"}, {"bump", "a"}, {"derive"}, {"judge"}, {"judge", "testdata/missing.txt"}} {
		if code, _, _ := run(args...); code != 2 {
			t.Errorf("%v: exit %d, want 2", args, code)
		}
	}
}

// The cost store's seed (#1247): committed cells of a smoke cell's shape
// first (an anchor excluded), else the newest earlier check's smoke cells,
// else every committed cell, else none.
func TestSeed(t *testing.T) {
	smoke, err := os.ReadFile("testdata/smoke.yaml")
	if err != nil {
		t.Fatal(err)
	}
	plan, err := Derive(smoke, sha, oldImg, newImg, "image")
	if err != nil {
		t.Fatal(err)
	}
	const d = "testdata/seed/"
	base := func(fs []string) []string {
		var out []string
		for _, f := range fs {
			out = append(out, filepath.Base(f))
		}
		return out
	}
	for _, c := range []struct {
		name, committed, previous, source string
		files                             []string
	}{
		{"a committed smoke cell is kept, the anchors are not", d + "committed", d + "previous", SeedCommittedMatch, []string{"grid-rwp.txt"}},
		{"only anchors committed: the last check's smoke cells", d + "committed/anchors", d + "previous", SeedPrevious, []string{"static-mesh.txt"}},
		{"only anchors, no earlier check: every committed cell", d + "committed/anchors", d + "missing", SeedCommittedAll, []string{"bee-anchor-2.txt", "bee-anchor-w05e.txt"}},
		{"nothing at all", d + "missing", "", SeedNone, nil},
	} {
		source, files, err := Seed(plan, c.committed, c.previous)
		if err != nil {
			t.Fatalf("%s: %v", c.name, err)
		}
		if source != c.source || strings.Join(base(files), ",") != strings.Join(c.files, ",") {
			t.Errorf("%s: %q %v, want %q %v", c.name, source, base(files), c.source, c.files)
		}
	}
	if _, _, err := Seed([]byte("{}"), d+"committed", ""); err == nil {
		t.Error("a plan with no cells is an error")
	}
}

// The command copies the chosen cells and says where they came from.
func TestSeedCommand(t *testing.T) {
	dir := t.TempDir()
	planPath := filepath.Join(dir, "plan.json")
	if code, _, errOut := run("derive", "testdata/smoke.yaml", "--source-sha", sha, "--old", oldImg, "--new", newImg, "--out", planPath); code != 0 {
		t.Fatalf("derive: %d %s", code, errOut)
	}
	out := filepath.Join(dir, "seed")
	code, stdout, errOut := run("seed", planPath, "--committed", "testdata/seed/committed/anchors", "--previous", "testdata/seed/previous", "--out", out)
	if code != 0 || stdout != "seed: "+SeedPrevious+", 1 cell file(s)\n" {
		t.Fatalf("seed: %d %q %s", code, stdout, errOut)
	}
	got, err := os.ReadDir(out)
	if err != nil || len(got) != 1 || got[0].Name() != "0000-static-mesh.txt" {
		t.Errorf("the copied cells: %v %v", got, err)
	}
	if code, _, _ := run("seed", planPath, "--out", out); code != 2 {
		t.Error("seed without --committed is a usage error")
	}
}

// A job's own `args` override its cells' (the campaign plan applies a job's
// inputs over each cell's): the seed matches what the job dispatches.
func TestSeedJobArgs(t *testing.T) {
	plan := []byte(`{"cells": {"grid-rwp": {"inputs": {"args": "--scenario=paper --nNodes=50 --time=300 --pause=30"}}},
		"jobs": [{"arms": ["old", "new"], "cells": "*", "inputs": {"args": "--scenario=paper --nNodes=50 --time=300 --pause=300"}}]}`)
	source, files, err := Seed(plan, "testdata/seed/committed/smoke", "testdata/seed/previous")
	if err != nil {
		t.Fatal(err)
	}
	// the committed cell runs --pause=30, which the job does not: the last check's --pause=300 cell
	if source != SeedPrevious || len(files) != 1 || filepath.Base(files[0]) != "static-mesh.txt" {
		t.Errorf("a job's args override its cell's: %q %v", source, files)
	}
	named := []byte(`{"cells": {"a": {"inputs": {"args": "--nNodes=50 --time=300 --pause=30"}}, "b": {"inputs": {"args": "--nNodes=50 --time=300 --pause=300"}}},
		"jobs": [{"cells": ["b"]}]}`)
	if source, _, _ := Seed(named, "testdata/seed/committed/smoke", ""); source != SeedCommittedAll {
		t.Errorf("a job's named cells only: %q", source)
	}
}

// A cell whose arm sets a protocol attribute prices that arm, not the smoke
// cell of the same scenario (swarm-routing/HOPNET's flood-jitter A/B put the
// smoke's estimate over the budget on swarm-routing/.github#1330).
func TestSeedAttributes(t *testing.T) {
	const args = "--scenario=paper --nNodes=50 --time=300 --pause=30 --protocols=hopnet"
	const attr = " --ns3::hopnet::RoutingProtocol::FloodJitter=0.01"
	plan := func(args string) []byte {
		return []byte(`{"cells": {"grid-rwp": {"inputs": {"args": "` + args + `"}}}}`)
	}
	dir := t.TempDir()
	for name, extra := range map[string]string{"base.txt": "", "jitter.txt": attr} {
		cell := "##ARGS## routing-compare " + args + " --firstRun=1" + extra + "\n" +
			"##CONFIG## scenario=paper nNodes=50 time=300 runs=10 firstRun=1 pause=30 protocols=hopnet\n"
		if err := os.WriteFile(filepath.Join(dir, name), []byte(cell), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	for _, c := range []struct{ name, args, file string }{
		{"the smoke at the defaults", args, "base.txt"},
		{"a smoke that sets the attribute", args + attr, "jitter.txt"},
	} {
		source, files, err := Seed(plan(c.args), dir, "")
		if err != nil {
			t.Fatal(err)
		}
		if source != SeedCommittedMatch || len(files) != 1 || filepath.Base(files[0]) != c.file {
			t.Errorf("%s: %q %v, want %s alone", c.name, source, files, c.file)
		}
	}
}
