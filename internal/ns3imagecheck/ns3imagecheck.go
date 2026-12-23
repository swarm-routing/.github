// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Package ns3imagecheck is the image check of an ns3-image.lock bump
// (#1208, epic #1205; maintainer decision 2026-12-08, #1197): before the lock
// moves the campaign image, each protocol's change-test smoke plan runs
// paired on the locked image and on the candidate, and the bump proceeds only
// when no gated metric moved.
//
//   - `bump BASE HEAD` compares the two locks' IMAGE_OPTIMIZED_DIGEST: a bump
//     prints `old=<image>`, `new=<image>` and `isolates=image|ns3`; anything else is not a bump and
//     the check has nothing to run.
//   - `derive` turns a protocol's tools/bench/campaigns/smoke.yaml into an
//     image-control plan (JSON, which sim-tools' change_plan.py reads): one
//     source_sha, arms `old` (the control) and `new` pinned to the two images,
//     `isolates: image` (`ns3` when the ns-3 release moves too), every job
//     and cell of the smoke plan with its inputs and seeds, only its arms
//     replaced.
//   - `seed` chooses the cells the cost store is seeded from (Seed): committed
//     cells of a smoke cell's shape, else the newest earlier check's smoke
//     cells, else every committed cell; it copies them to --out and prints
//     which source it used.
//   - `budget` is the guard before any dispatch: it sums the `limit` lines
//     `ns3-campaign plan` prints (cost.py's estimated minutes per job) and
//     refuses a total over --minutes, or any job, or a plan, whose cost is
//     unknown.
//   - `judge` reads `ns3-campaign verdicts`: every `new` line against the
//     control, per cell and protocol; a dPDR or d_NRL 95 % interval that
//     excludes zero is a move (exit 1), as is a line with no paired result;
//     a bound printed as ±0.00 (bench_parse rounds to two decimals) is a move
//     when the metric's Wilcoxon p is below 0.05.
package ns3imagecheck

import (
	"bufio"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"io/fs"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"gopkg.in/yaml.v3"
)

const (
	// the arms of a derived plan: the locked image is the control
	ArmOld = "old"
	ArmNew = "new"
)

var (
	digestRe = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
	commitRe = regexp.MustCompile(`^[0-9a-f]{40}$`)
	imageRe  = regexp.MustCompile(`^ghcr\.io/[a-z0-9._-]+/[a-z0-9._/-]+@sha256:[0-9a-f]{64}$`)
	// a `limit` line of `ns3-campaign plan`: label, `~12.3 min` or `<=12.3 min` or `unknown`
	limitRe = regexp.MustCompile(`^limit\t([^\t]+)\t(~|<=)?([0-9.]+ min|unknown)\t`)
	// a metric of bench_parse.fmt_paired: `dPDR +0.12 [-0.30,+0.54]pp`
	metricRe = regexp.MustCompile(`(dPDR|d_NRL) ([+-][0-9.]+) \[([+-][0-9.]+),([+-][0-9.]+)\](?:pp|ms)? p=(n/a|[0-9.eE+-]+)`)
)

// LockImage reads a lock's campaign image, NS3_IMAGE_REPO@IMAGE_OPTIMIZED_DIGEST,
// and its ns-3 release, NS3_VERSION.
func LockImage(text string) (string, string, error) {
	kv := map[string]string{}
	for _, line := range strings.Split(text, "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		if k, v, ok := strings.Cut(line, "="); ok {
			kv[strings.TrimSpace(k)] = strings.TrimSpace(v)
		}
	}
	repo, d := kv["NS3_IMAGE_REPO"], kv["IMAGE_OPTIMIZED_DIGEST"]
	if !digestRe.MatchString(d) || !strings.HasPrefix(repo, "ghcr.io/") {
		return "", "", fmt.Errorf("no NS3_IMAGE_REPO and IMAGE_OPTIMIZED_DIGEST (sha256:<64 hex>)")
	}
	return repo + "@" + d, kv["NS3_VERSION"], nil
}

func short(img string) string {
	_, d, _ := strings.Cut(img, "@sha256:")
	if len(d) < 7 {
		return d
	}
	return d[:7]
}

// Derive builds the image-control plan from a smoke plan's YAML.
func Derive(smoke []byte, sourceSHA, oldImg, newImg, isolates string) ([]byte, error) {
	if isolates != "image" && isolates != "ns3" {
		return nil, fmt.Errorf("isolates %q: image or ns3", isolates)
	}
	if !commitRe.MatchString(sourceSHA) {
		return nil, fmt.Errorf("source_sha %q is not a 40-hex commit", sourceSHA)
	}
	for _, img := range []string{oldImg, newImg} {
		if !imageRe.MatchString(img) {
			return nil, fmt.Errorf("image %q is not ghcr.io/<owner>/<name>@sha256:<64 hex>", img)
		}
	}
	if oldImg == newImg {
		return nil, fmt.Errorf("the old and the new image are the same, %s", oldImg)
	}
	var p map[string]any
	if err := yaml.Unmarshal(smoke, &p); err != nil {
		return nil, fmt.Errorf("the smoke plan: %v", err)
	}
	if p == nil {
		return nil, fmt.Errorf("the smoke plan is empty")
	}
	cells, ok := p["cells"].(map[string]any)
	if !ok || len(cells) == 0 {
		return nil, fmt.Errorf("the smoke plan has no cells")
	}
	if _, ok := p["repo"].(string); !ok {
		return nil, fmt.Errorf("the smoke plan names no repo")
	}
	// every job of the smoke plan is kept, its cells and inputs as they are: only its
	// arms become old and new (no jobs: one job over every cell)
	var jobs []any
	if src, ok := p["jobs"].([]any); ok {
		for _, j := range src {
			sj, ok := j.(map[string]any)
			if !ok {
				return nil, fmt.Errorf("a job of the smoke plan is not a mapping")
			}
			job := map[string]any{"cells": "*"}
			for k, v := range sj {
				job[k] = v
			}
			job["arms"] = []string{ArmOld, ArmNew}
			jobs = append(jobs, job)
		}
	}
	if len(jobs) == 0 {
		jobs = []any{map[string]any{"arms": []string{ArmOld, ArmNew}, "cells": "*"}}
	}
	// the arms, pins and image choices of the smoke plan are its own PR's, never the check's
	for _, k := range []string{"pins", "arms", "control", "jobs", "rolling_image", "freeze", "isolates", "allow_confounds", "legacy_images", "legacy_arms"} {
		delete(p, k)
	}
	p["generation"] = fmt.Sprintf("ns3-image-%s-%s", short(oldImg), short(newImg))
	p["source_sha"] = sourceSHA
	p["image"] = oldImg
	p["pins"] = map[string]any{ArmNew: map[string]any{"image": newImg}}
	p["arms"] = map[string]any{ArmOld: "", ArmNew: ""}
	p["control"] = ArmOld
	p["isolates"] = isolates
	p["jobs"] = jobs
	out, err := json.MarshalIndent(p, "", "  ")
	if err != nil {
		return nil, err
	}
	return append(out, '\n'), nil
}

// Budget sums the estimated minutes of `ns3-campaign plan`'s limit lines; an
// unknown job, or no samples at all, is an error, as is a total over max.
func Budget(planOutput string, max float64) (float64, int, error) {
	total, jobs := 0.0, 0
	for _, line := range strings.Split(planOutput, "\n") {
		if strings.HasPrefix(line, "limit\tno ##PERF## samples") {
			return 0, 0, fmt.Errorf("no ##PERF## samples: the cost is unknown (seed the store with cost.py seed DIR --append)")
		}
		m := limitRe.FindStringSubmatch(line)
		if m == nil {
			continue
		}
		if m[3] == "unknown" {
			return 0, 0, fmt.Errorf("job %s: its cost is unknown", m[1])
		}
		v, err := strconv.ParseFloat(strings.TrimSuffix(m[3], " min"), 64)
		if err != nil {
			return 0, 0, fmt.Errorf("job %s: %v", m[1], err)
		}
		total += v
		jobs++
	}
	if jobs == 0 {
		return 0, 0, fmt.Errorf("no limit line: `ns3-campaign plan` gave no estimate")
	}
	if total > max {
		return total, jobs, fmt.Errorf("the estimate, %.1f runner-minutes over %d job(s), is over the budget of %.0f", total, jobs, max)
	}
	return total, jobs, nil
}

// The seed sources of the cost store, in the order Seed tries them (#1208, the
// orchestrator's decision of 2026-12-10 on #1247): cost.py fits one curve per
// program, arm and profile over nNodes and time alone, so a heavier committed
// cell (an anchor) prices the smoke cells far too high.
const (
	SeedCommittedMatch = "committed cells matching a smoke cell"
	SeedPrevious       = "the smoke cells of the newest earlier image check"
	SeedCommittedAll   = "all committed cells (none matches a smoke cell)"
	SeedNone           = "none"
)

// keys that say how many seeds run or which arms, not what a run costs
var seedIgnore = map[string]bool{"runs": true, "firstRun": true, "protocols": true, "seed": true, "diag": true, "harness": true}

// parseArgs reads a command line's `--key=value` arguments.
func parseArgs(args string) map[string]string {
	kv := map[string]string{}
	for _, f := range strings.Fields(args) {
		if k, v, ok := strings.Cut(strings.TrimPrefix(f, "--"), "="); ok && strings.HasPrefix(f, "--") {
			kv[k] = v
		}
	}
	return kv
}

// smokeConfigs reads every cell's `--key=value` arguments of a derived plan.
func smokeConfigs(plan []byte) ([]map[string]string, error) {
	var p struct {
		Cells map[string]struct {
			Inputs map[string]any `json:"inputs"`
		} `json:"cells"`
		Jobs []struct {
			Cells  any            `json:"cells"`
			Inputs map[string]any `json:"inputs"`
		} `json:"jobs"`
	}
	if err := json.Unmarshal(plan, &p); err != nil {
		return nil, fmt.Errorf("the plan: %v", err)
	}
	if len(p.Cells) == 0 {
		return nil, fmt.Errorf("the plan has no cells")
	}
	names := make([]string, 0, len(p.Cells))
	for n := range p.Cells {
		names = append(names, n)
	}
	sort.Strings(names)
	// what each job dispatches: its inputs over each of its cells' inputs, as the
	// campaign plan applies them (no jobs: every cell as it is)
	var out []map[string]string
	if len(p.Jobs) == 0 {
		for _, n := range names {
			args, _ := p.Cells[n].Inputs["args"].(string)
			out = append(out, parseArgs(args))
		}
		return out, nil
	}
	for _, j := range p.Jobs {
		mine := names
		switch c := j.Cells.(type) {
		case string:
			if c != "*" && c != "" {
				mine = []string{c}
			}
		case []any:
			mine = nil
			for _, x := range c {
				if s, ok := x.(string); ok {
					mine = append(mine, s)
				}
			}
		}
		for _, n := range mine {
			cell, ok := p.Cells[n]
			if !ok {
				continue
			}
			args, _ := cell.Inputs["args"].(string)
			if a, ok := j.Inputs["args"].(string); ok {
				args = a
			}
			out = append(out, parseArgs(args))
		}
	}
	if len(out) == 0 {
		return nil, fmt.Errorf("the plan's jobs name none of its cells")
	}
	return out, nil
}

// cellConfigs reads a cell's scenario lines, `##CONFIG## key=value ...` (not
// the `##CONFIG## attr ...` ones).
func cellConfigs(text string) []map[string]string {
	var out []map[string]string
	for _, line := range strings.Split(text, "\n") {
		f := strings.Fields(line)
		if len(f) < 2 || f[0] != "##CONFIG##" || !strings.Contains(f[1], "=") {
			continue
		}
		kv := map[string]string{}
		for _, t := range f[1:] {
			if k, v, ok := strings.Cut(t, "="); ok {
				kv[k] = v
			}
		}
		out = append(out, kv)
	}
	return out
}

// sameShape: a cell's scenario line runs the smoke cell's configuration, so
// its ##PERF## rows price that cell. Both name nNodes and time, equal, and
// every other key they both name agrees (runs, seeds and arms aside).
func sameShape(cfg, smoke map[string]string) bool {
	for _, k := range []string{"nNodes", "time"} {
		if cfg[k] == "" || cfg[k] != smoke[k] {
			return false
		}
	}
	for k, v := range smoke {
		if seedIgnore[k] {
			continue
		}
		if c, ok := cfg[k]; ok && c != v {
			return false
		}
	}
	return true
}

// attributes are the protocol attributes (`--ns3::...=value`) a command line sets.
func attributes(kv map[string]string) map[string]string {
	out := map[string]string{}
	for k, v := range kv {
		if strings.HasPrefix(k, "ns3::") {
			out[k] = v
		}
	}
	return out
}

// sameAttributes: every `##ARGS##` line of the cell sets the attributes the
// smoke cell sets, and no other: an arm that switches a mechanism on costs what
// that mechanism costs. A cell from before `##ARGS##` has none to compare.
func sameAttributes(text string, smoke map[string]string) bool {
	want := attributes(smoke)
	for _, line := range strings.Split(text, "\n") {
		if args, ok := strings.CutPrefix(line, "##ARGS## "); ok && !maps.Equal(attributes(parseArgs(args)), want) {
			return false
		}
	}
	return true
}

// cellFiles lists every .txt under dir, sorted; a missing dir has none.
func cellFiles(dir string) ([]string, error) {
	if dir == "" {
		return nil, nil
	}
	if _, err := os.Stat(dir); os.IsNotExist(err) {
		return nil, nil
	}
	var out []string
	err := filepath.WalkDir(dir, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if !d.IsDir() && d.Type().IsRegular() && strings.HasSuffix(p, ".txt") {
			out = append(out, p)
		}
		return nil
	})
	sort.Strings(out)
	return out, err
}

// matching keeps the files with a scenario line of a smoke cell's shape, run
// with that cell's protocol attributes.
func matching(files []string, smoke []map[string]string) ([]string, error) {
	var out []string
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			return nil, err
		}
		hit := false
		for _, cfg := range cellConfigs(string(b)) {
			for _, s := range smoke {
				if sameShape(cfg, s) && sameAttributes(string(b), s) {
					hit = true
				}
			}
		}
		if hit {
			out = append(out, f)
		}
	}
	return out, nil
}

// Seed chooses the cells the cost store is seeded from: the committed cells
// that match a smoke cell; else the cells the newest earlier image check
// collected (the smoke's shape by construction, still matched); else every
// committed cell, as before. It returns the source and its files.
func Seed(plan []byte, committed, previous string) (string, []string, error) {
	smoke, err := smokeConfigs(plan)
	if err != nil {
		return "", nil, err
	}
	all, err := cellFiles(committed)
	if err != nil {
		return "", nil, err
	}
	if m, err := matching(all, smoke); err != nil || len(m) > 0 {
		return SeedCommittedMatch, m, err
	}
	prev, err := cellFiles(previous)
	if err != nil {
		return "", nil, err
	}
	if m, err := matching(prev, smoke); err != nil || len(m) > 0 {
		return SeedPrevious, m, err
	}
	if len(all) > 0 {
		return SeedCommittedAll, all, nil
	}
	return SeedNone, nil, nil
}

// Finding is one verdict line of the new image against the control.
type Finding struct {
	Cell, Proto, Line string
	Moved             []string // the metrics whose interval excludes zero
	Unpaired          bool
}

// moved decides one metric from its printed interval and Wilcoxon p. bench_parse
// prints the bounds to two decimals, so a bound printed as ±0.00 may hide a small
// but consistent shift (twenty deltas of +0.001 print as [+0.00,+0.00]); there
// the unrounded Wilcoxon p decides, as bench_parse prints it to three
// significant figures (`p=n/a` when every delta is zero: nothing moved).
func moved(loS, hiS, pS string) bool {
	lo, _ := strconv.ParseFloat(loS, 64)
	hi, _ := strconv.ParseFloat(hiS, 64)
	if lo > 0 || hi < 0 {
		return true
	}
	if lo != 0 && hi != 0 {
		return false // the printed interval spans zero, both ends clear of rounding
	}
	p, err := strconv.ParseFloat(pS, 64)
	return err == nil && p < 0.05
}

// Gate is the required check's first decision, from the `bump` job's result and
// output: judge (a bump that ran), pass (a bump job that succeeded and found no
// bump), or an error (the bump job did not succeed: failed, cancelled, skipped;
// never a pass, so a broken bump job cannot let a bump through unchecked).
func Gate(bumpResult, bump string) (judge bool, err error) {
	if bumpResult != "success" {
		return false, fmt.Errorf("the bump job ended %q: the image check did not run, so it cannot pass", bumpResult)
	}
	return bump == "true", nil
}

// Judge reads `ns3-campaign verdicts`' stdout.
func Judge(verdicts string) []Finding {
	var out []Finding
	sc := bufio.NewScanner(strings.NewReader(verdicts))
	sc.Buffer(make([]byte, 64*1024), 1024*1024)
	for sc.Scan() {
		f := strings.SplitN(sc.Text(), "\t", 4)
		if len(f) != 4 || f[0] != ArmNew || strings.Contains(f[2], " - ") {
			continue // the image line, the control's, or a protocol-minus-reference line
		}
		fd := Finding{Cell: f[1], Proto: f[2], Line: f[3]}
		ms := metricRe.FindAllStringSubmatch(f[3], -1)
		seen := map[string]bool{}
		for _, m := range ms {
			if moved(m[3], m[4], m[5]) {
				fd.Moved = append(fd.Moved, m[1])
			}
			seen[m[1]] = true
		}
		if !seen["dPDR"] || !seen["d_NRL"] {
			fd.Unpaired = true
		}
		out = append(out, fd)
	}
	sort.SliceStable(out, func(i, j int) bool {
		if out[i].Cell != out[j].Cell {
			return out[i].Cell < out[j].Cell
		}
		return out[i].Proto < out[j].Proto
	})
	return out
}

const usage = `usage: ns3-image-check bump BASE.lock HEAD.lock
       ns3-image-check derive SMOKE.yaml --source-sha SHA --old IMAGE --new IMAGE [--isolates image|ns3] [--out FILE]
       ns3-image-check seed PLAN.json --committed DIR [--previous DIR] --out DIR
       ns3-image-check budget --minutes N PLAN-OUTPUT
       ns3-image-check judge [--repo R] VERDICTS
       ns3-image-check gate --bump-result RESULT [--bump true|false]
`

// Main is the command: 0 ok (no bump, within budget, nothing moved), 1 a
// finding (over budget or unknown cost, a move), 2 an error.
func Main(args []string, stdout, stderr io.Writer) int {
	if len(args) == 0 {
		fmt.Fprint(stderr, usage)
		return 2
	}
	fs := flag.NewFlagSet("ns3-image-check "+args[0], flag.ContinueOnError)
	fs.SetOutput(stderr)
	fs.Usage = func() { fmt.Fprint(stderr, usage) }
	sha := fs.String("source-sha", "", "derive: the commit every cell runs")
	oldImg := fs.String("old", "", "derive: the locked image (the control)")
	newImg := fs.String("new", "", "derive: the candidate image")
	outPath := fs.String("out", "", "derive: write the plan here (default stdout); seed: copy the chosen cells here")
	isolates := fs.String("isolates", "image", "derive: image, or ns3 when the ns-3 release moves too")
	minutes := fs.Float64("minutes", 0, "budget: the runner-minutes the check may spend")
	repo := fs.String("repo", "", "judge: the repository, for the lines")
	bumpResult := fs.String("bump-result", "", "gate: the bump job's result (success, failure, cancelled, skipped)")
	bumpOut := fs.String("bump", "", "gate: the bump job's `bump` output")
	committed := fs.String("committed", "", "seed: the repository's committed cells (results/cells)")
	previous := fs.String("previous", "", "seed: the cells the newest earlier image check collected")
	// flags may follow the positional arguments
	var pos []string
	rest := args[1:]
	for len(rest) > 0 {
		if err := fs.Parse(rest); err != nil {
			return 2
		}
		if fs.NArg() == 0 {
			break
		}
		pos = append(pos, fs.Arg(0))
		rest = fs.Args()[1:]
	}
	read := func(p string) (string, bool) {
		b, err := os.ReadFile(p)
		if err != nil {
			fmt.Fprintf(stderr, "ns3-image-check: %v\n", err)
			return "", false
		}
		return string(b), true
	}
	switch args[0] {
	case "bump":
		if len(pos) != 2 {
			fs.Usage()
			return 2
		}
		base, ok1 := read(pos[0])
		head, ok2 := read(pos[1])
		if !ok1 || !ok2 {
			return 2
		}
		hi, hv, err := LockImage(head)
		if err != nil {
			fmt.Fprintf(stderr, "ns3-image-check: %s: %v\n", pos[1], err)
			return 2
		}
		bi, bv, err := LockImage(base)
		if err != nil || bi == hi {
			fmt.Fprintln(stdout, "bump=false")
			return 0
		}
		// a new ns-3 release comes with its image: the plan isolates the release
		isolates := "image"
		if hv != bv {
			isolates = "ns3"
		}
		fmt.Fprintf(stdout, "bump=true\nold=%s\nnew=%s\nisolates=%s\n", bi, hi, isolates)
		return 0
	case "derive":
		if len(pos) != 1 {
			fs.Usage()
			return 2
		}
		smoke, ok := read(pos[0])
		if !ok {
			return 2
		}
		plan, err := Derive([]byte(smoke), *sha, *oldImg, *newImg, *isolates)
		if err != nil {
			fmt.Fprintf(stderr, "ns3-image-check: %s: %v\n", pos[0], err)
			return 2
		}
		if *outPath == "" {
			_, _ = stdout.Write(plan)
			return 0
		}
		if err := os.WriteFile(*outPath, plan, 0o644); err != nil {
			fmt.Fprintf(stderr, "ns3-image-check: %v\n", err)
			return 2
		}
		fmt.Fprintf(stdout, "ns3-image-check: wrote %s (%s against %s)\n", *outPath, short(*newImg), short(*oldImg))
		return 0
	case "seed":
		if len(pos) != 1 || *committed == "" || *outPath == "" {
			fs.Usage()
			return 2
		}
		plan, ok := read(pos[0])
		if !ok {
			return 2
		}
		source, files, err := Seed([]byte(plan), *committed, *previous)
		if err != nil {
			fmt.Fprintf(stderr, "ns3-image-check: seed: %v\n", err)
			return 2
		}
		if err := os.MkdirAll(*outPath, 0o755); err != nil {
			fmt.Fprintf(stderr, "ns3-image-check: %v\n", err)
			return 2
		}
		for i, f := range files {
			b, err := os.ReadFile(f)
			if err == nil {
				err = os.WriteFile(filepath.Join(*outPath, fmt.Sprintf("%04d-%s", i, filepath.Base(f))), b, 0o644)
			}
			if err != nil {
				fmt.Fprintf(stderr, "ns3-image-check: %v\n", err)
				return 2
			}
		}
		fmt.Fprintf(stdout, "seed: %s, %d cell file(s)\n", source, len(files))
		return 0
	case "budget":
		if len(pos) != 1 || *minutes <= 0 {
			fs.Usage()
			return 2
		}
		text, ok := read(pos[0])
		if !ok {
			return 2
		}
		total, jobs, err := Budget(text, *minutes)
		if err != nil {
			fmt.Fprintf(stdout, "::error::budget: %v; nothing dispatched\n", err)
			return 1
		}
		fmt.Fprintf(stdout, "budget: ok, %.1f runner-minutes over %d job(s), within %.0f\n", total, jobs, *minutes)
		return 0
	case "gate":
		if len(pos) != 0 || *bumpResult == "" {
			fs.Usage()
			return 2
		}
		judge, err := Gate(*bumpResult, *bumpOut)
		if err != nil {
			fmt.Fprintf(stdout, "::error::%v\n", err)
			return 1
		}
		if !judge {
			// stdout is the step's GITHUB_OUTPUT: the one `judge=` record, the diagnostic on stderr
			fmt.Fprintln(stdout, "judge=false")
			fmt.Fprintln(stderr, "ns3-image-check: not a bump of the campaign image: nothing to check")
			return 0
		}
		fmt.Fprintln(stdout, "judge=true")
		return 0
	case "judge":
		if len(pos) != 1 {
			fs.Usage()
			return 2
		}
		text, ok := read(pos[0])
		if !ok {
			return 2
		}
		fds := Judge(text)
		if len(fds) == 0 {
			fmt.Fprintf(stdout, "::error::%sno verdict line of the new image against the old\n", prefix(*repo))
			return 1
		}
		bad := 0
		for _, f := range fds {
			switch {
			case f.Unpaired:
				bad++
				fmt.Fprintf(stdout, "UNPAIRED\t%s%s\t%s\t%s\n", prefix(*repo), f.Cell, f.Proto, f.Line)
			case len(f.Moved) > 0:
				bad++
				fmt.Fprintf(stdout, "MOVED %s\t%s%s\t%s\t%s\n", strings.Join(f.Moved, ","), prefix(*repo), f.Cell, f.Proto, f.Line)
			default:
				fmt.Fprintf(stdout, "held\t%s%s\t%s\t%s\n", prefix(*repo), f.Cell, f.Proto, f.Line)
			}
		}
		if bad > 0 {
			fmt.Fprintf(stdout, "ns3-image-check: %s%d of %d line(s) moved or unpaired: the bump is blocked\n", prefix(*repo), bad, len(fds))
			return 1
		}
		fmt.Fprintf(stdout, "ns3-image-check: %sno gated metric moved over %d line(s)\n", prefix(*repo), len(fds))
		return 0
	}
	fs.Usage()
	return 2
}

func prefix(repo string) string {
	if repo == "" {
		return ""
	}
	return repo + " "
}
