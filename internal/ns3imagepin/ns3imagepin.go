// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Package ns3imagepin checks and moves a protocol repository's pins on the
// org's one simulator image and harness, swarm-routing/.github's
// ns3-image.lock (#1207, epic #1205; maintainer decision 2026-12-08, #1197).
//
// A repository's pins are:
//
//   - the routing-bench dependency of .github/workflows/benchmark-cell.yml,
//     `routing-bench=<repo>@<commit>:<path>`, which every cell of every plan
//     builds: the lock's ROUTING_BENCH_REPO at ROUTING_BENCH_BUILD_COMMIT;
//   - the `image:` of the change-test template plan,
//     tools/bench/campaigns/smoke.yaml: the lock's NS3_IMAGE_REPO at
//     IMAGE_OPTIMIZED_DIGEST;
//   - AGENTS.md's mentions of those two: the old full values, `sha256:<7 hex>`
//     and a backticked 7-hex commit (moved by --bump; never checked, never
//     a finding).
//
// Plan files already on main are the record of what ran and are never
// checked or moved. A plan file a PR adds (--added) must name the locked
// image by digest, and the harness it will run on, benchmark-cell.yml's, must
// be the locked one: both are hard findings. A stale template pin is the
// lock's move, not the change's (--stale, as check-swarm-core-pin.py, #586):
// `fail`; `warn` (pull requests and merge groups: a warning, exit 0);
// `bump-pr` (main: red only while org-bot's bump PR is open, --bump-open).
//
// A repository with no benchmark-cell.yml runs no cells and has nothing to
// pin; one with ns3-tools.lock (AntHocNet) moves through that lock, by
// release, and is not checked here.
package ns3imagepin

import (
	"bufio"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"

	"github.com/BurntSushi/toml"
	"gopkg.in/yaml.v3"
)

// The pin sites, relative to the repository's root.
const (
	CellWorkflow = ".github/workflows/benchmark-cell.yml"
	SmokePlan    = "tools/bench/campaigns/smoke.yaml"
	PlanDir      = "tools/bench/campaigns/"
	Agents       = "AGENTS.md"
	ToolsLock    = "ns3-tools.lock"
)

// Lock is the part of ns3-image.lock this package reads.
type Lock struct {
	ImageRepo    string // NS3_IMAGE_REPO
	Digest       string // IMAGE_OPTIMIZED_DIGEST, sha256:<64 hex>
	NS3Version   string // NS3_VERSION
	BenchRepo    string // ROUTING_BENCH_REPO
	BenchCommit  string // ROUTING_BENCH_BUILD_COMMIT
	BenchRelease string // ROUTING_BENCH_TAG
}

// Image is the locked campaign image, `<repo>@sha256:<64 hex>`.
func (l Lock) Image() string { return l.ImageRepo + "@" + l.Digest }

var (
	digestRe = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
	commitRe = regexp.MustCompile(`^[0-9a-f]{40}$`)
	repoRe   = regexp.MustCompile(`^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`)
	// a cell workflow's routing-bench dependency line
	benchRe = regexp.MustCompile(`^(\s*)routing-bench=([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)@([0-9a-f]{40})(:\S*)?(\s*)$`)
	// a plan's top-level image line: the value plain or quoted, a trailing comment kept
	imageRe = regexp.MustCompile(`^image:[ \t]*(["']?)([^"'#\s]+)(["']?)[ \t]*(#.*)?$`)
)

// ParseLock reads ns3-image.lock (KEY=VALUE, `#` comments) and checks the
// values this package uses.
func ParseLock(text string) (Lock, error) {
	kv := map[string]string{}
	sc := bufio.NewScanner(strings.NewReader(text))
	for n := 1; sc.Scan(); n++ {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		k, v, ok := strings.Cut(line, "=")
		if !ok {
			return Lock{}, fmt.Errorf("line %d: not KEY=VALUE: %q", n, line)
		}
		kv[strings.TrimSpace(k)] = strings.TrimSpace(v)
	}
	l := Lock{
		ImageRepo:    kv["NS3_IMAGE_REPO"],
		Digest:       kv["IMAGE_OPTIMIZED_DIGEST"],
		NS3Version:   kv["NS3_VERSION"],
		BenchRepo:    kv["ROUTING_BENCH_REPO"],
		BenchCommit:  kv["ROUTING_BENCH_BUILD_COMMIT"],
		BenchRelease: kv["ROUTING_BENCH_TAG"],
	}
	switch {
	case !strings.HasPrefix(l.ImageRepo, "ghcr.io/"):
		return Lock{}, fmt.Errorf("NS3_IMAGE_REPO %q is not a ghcr.io image", l.ImageRepo)
	case !digestRe.MatchString(l.Digest):
		return Lock{}, fmt.Errorf("IMAGE_OPTIMIZED_DIGEST %q is not sha256:<64 hex>", l.Digest)
	case !repoRe.MatchString(l.BenchRepo):
		return Lock{}, fmt.Errorf("ROUTING_BENCH_REPO %q is not owner/name", l.BenchRepo)
	case !commitRe.MatchString(l.BenchCommit):
		return Lock{}, fmt.Errorf("ROUTING_BENCH_BUILD_COMMIT %q is not a 40-hex commit", l.BenchCommit)
	}
	return l, nil
}

// Move is one line a bump rewrites.
type Move struct {
	File, Old, New string
	Line           int
}

// Repo is what a repository pins.
type Repo struct {
	Root string
	// the cell workflow's routing-bench lines: repo@commit per line number
	Bench map[int]string
	// the template plan's image line (0: no smoke.yaml or no image line)
	SmokeLine  int
	SmokeImage string
	smokeQuote string // the quote around the value, kept by a bump
	smokeTail  string // a trailing comment, kept by a bump
	smokeFound bool   // the repository has a smoke plan
}

func read(root, rel string) (string, bool, error) {
	b, err := os.ReadFile(filepath.Join(root, rel))
	if os.IsNotExist(err) {
		return "", false, nil
	}
	if err != nil {
		return "", false, err
	}
	return string(b), true, nil
}

// templateImage finds the smoke plan's top-level `image:` line: its number,
// value, quote and trailing comment (0: none).
func templateImage(text string) (int, string, string, string) {
	for i, line := range strings.Split(text, "\n") {
		if m := imageRe.FindStringSubmatch(line); m != nil && m[1] == m[3] {
			return i + 1, m[2], m[1], m[4]
		}
	}
	return 0, "", "", ""
}

// benchLines reads a cell workflow's routing-bench lines: repo@commit per line number.
func benchLines(text string) map[int]string {
	out := map[int]string{}
	for i, line := range strings.Split(text, "\n") {
		if m := benchRe.FindStringSubmatch(line); m != nil {
			out[i+1] = m[2] + "@" + m[3]
		}
	}
	return out
}

// DefaultCaller is the cell workflow a change-test plan dispatches when it names none
// (sim-tools change_plan.py's WORKFLOW).
const DefaultCaller = "benchmark-cell.yml"

// Plan is what a campaign plan pins, as sim-tools' change_plan.py reads it: each
// arm's effective image (its `pins.<arm>.image`, else the plan's `image`) and
// the caller workflow its cells are dispatched through.
type Plan struct {
	Images  map[string]string // arm -> image ("" when it has none)
	Caller  string
	Release bool // a TOML plan with no `generation`: a release plan (campaign.py), not a change test
}

// ParsePlan reads a plan by its extension: YAML (.yaml, .yml), JSON or TOML.
func ParsePlan(path, text string) (Plan, error) {
	var p map[string]any
	var err error
	switch {
	case strings.HasSuffix(path, ".yaml") || strings.HasSuffix(path, ".yml"):
		err = yaml.Unmarshal([]byte(text), &p)
	case strings.HasSuffix(path, ".json"):
		err = json.Unmarshal([]byte(text), &p)
	case strings.HasSuffix(path, ".toml"):
		_, err = toml.Decode(text, &p)
	default:
		return Plan{}, fmt.Errorf("not a plan format (.yaml, .yml, .json, .toml)")
	}
	if err != nil {
		return Plan{}, err
	}
	if p == nil {
		p = map[string]any{}
	}
	if _, ok := p["generation"]; !ok && strings.HasSuffix(path, ".toml") {
		return Plan{Release: true}, nil
	}
	str := func(v any) string { s, _ := v.(string); return s }
	pl := Plan{Images: map[string]string{}, Caller: DefaultCaller}
	if w := str(p["workflow"]); w != "" {
		pl.Caller = w
	}
	top := str(p["image"])
	pins, _ := p["pins"].(map[string]any)
	arms := map[string]bool{}
	if a, ok := p["arms"].(map[string]any); ok {
		for k := range a {
			arms[k] = true
		}
	}
	for k := range pins {
		arms[k] = true
	}
	if len(arms) == 0 {
		pl.Images["(plan)"] = top
	}
	for arm := range arms {
		img := top
		if pin, ok := pins[arm].(map[string]any); ok {
			if v := str(pin["image"]); v != "" {
				img = v
			}
		}
		pl.Images[arm] = img
	}
	return pl, nil
}

func isPlan(p string) bool {
	if !strings.HasPrefix(p, PlanDir) {
		return false
	}
	for _, ext := range []string{".yaml", ".yml", ".json", ".toml"} {
		if strings.HasSuffix(p, ext) {
			return true
		}
	}
	return false
}

// Scan reads a repository's pins.
func Scan(root string) (Repo, error) {
	r := Repo{Root: root, Bench: map[int]string{}}
	text, ok, err := read(root, CellWorkflow)
	if err != nil || !ok {
		return r, err
	}
	r.Bench = benchLines(text)
	smoke, ok, err := read(root, SmokePlan)
	if err != nil {
		return r, err
	}
	if ok {
		r.smokeFound = true
		r.SmokeLine, r.SmokeImage, r.smokeQuote, r.smokeTail = templateImage(smoke)
	}
	return r, nil
}

// renamed repositories: the old name, which GitHub redirects, names the same
// commits (sim-tools was ns3-tools until 2026-11; its cells' lines still say so)
var renamed = map[string]string{"swarm-routing/ns3-tools": "swarm-routing/sim-tools"}

// sameHarness: repo@commit and the lock's repo@commit name one commit, under
// either name of a renamed repository. A line that names the right commit by
// the old name is current: moving the name alone would change every cell's
// reuse key and open a PR that builds nothing new.
func sameHarness(got, want string) bool {
	norm := func(s string) string {
		repo, commit, _ := strings.Cut(s, "@")
		if n, ok := renamed[repo]; ok {
			repo = n
		}
		return repo + "@" + commit
	}
	return norm(got) == norm(want)
}

// Findings of a check: hard ones fail on every event, stale ones per --stale.
type Findings struct {
	Hard, Stale, Warn []string
}

func lines(m map[int]string) []int {
	ks := make([]int, 0, len(m))
	for k := range m {
		ks = append(ks, k)
	}
	sort.Ints(ks)
	return ks
}

// Check compares a repository's pins and the plans a PR adds with the lock.
func Check(r Repo, l Lock, added []string) (Findings, error) {
	var f Findings
	harness := l.BenchRepo + "@" + l.BenchCommit
	if len(r.Bench) == 0 {
		f.Hard = append(f.Hard, fmt.Sprintf("%s: no `routing-bench=<repo>@<commit>` dependency line", CellWorkflow))
	}
	for _, n := range lines(r.Bench) {
		if got := r.Bench[n]; !sameHarness(got, harness) {
			f.Stale = append(f.Stale, fmt.Sprintf("%s:%d: routing-bench %s, the lock's is %s", CellWorkflow, n, got, harness))
		}
	}
	if r.smokeFound && r.SmokeLine == 0 {
		f.Hard = append(f.Hard, fmt.Sprintf("%s: no top-level `image: <image>` line", SmokePlan))
	}
	if r.SmokeLine > 0 && r.SmokeImage != l.Image() {
		f.Stale = append(f.Stale, fmt.Sprintf("%s:%d: image %s, the lock's is %s", SmokePlan, r.SmokeLine, r.SmokeImage, l.Image()))
	}
	sort.Strings(added)
	for _, p := range added {
		if !isPlan(p) {
			continue
		}
		text, ok, err := read(r.Root, p)
		if err != nil {
			return f, err
		}
		if !ok {
			continue // added and then removed in the same PR
		}
		pl, err := ParsePlan(p, text)
		if err != nil {
			f.Hard = append(f.Hard, fmt.Sprintf("%s: a new plan that does not parse: %v", p, err))
			continue
		}
		if pl.Release {
			f.Warn = append(f.Warn, fmt.Sprintf("%s: a TOML plan with no `generation` is a release plan (campaign.py: its `base`), not checked here", p))
			continue
		}
		arms := make([]string, 0, len(pl.Images))
		for a := range pl.Images {
			arms = append(arms, a)
		}
		sort.Strings(arms)
		for _, a := range arms {
			switch img := pl.Images[a]; {
			case img == "":
				f.Hard = append(f.Hard, fmt.Sprintf("%s: arm %s of a new plan has no image; the lock's is %s", p, a, l.Image()))
			case img != l.Image():
				f.Hard = append(f.Hard, fmt.Sprintf("%s: arm %s of a new plan runs image %s; the lock's is %s", p, a, img, l.Image()))
			}
		}
		// the harness of the caller the plan's cells are dispatched through
		wf := ".github/workflows/" + pl.Caller
		caller, ok, err := read(r.Root, wf)
		if err != nil {
			return f, err
		}
		bench := benchLines(caller)
		switch {
		case !ok:
			f.Hard = append(f.Hard, fmt.Sprintf("%s: a new plan dispatched through %s, which does not exist", p, wf))
		case len(bench) == 0:
			f.Hard = append(f.Hard, fmt.Sprintf("%s: a new plan dispatched through %s, which names no routing-bench", p, wf))
		default:
			for _, n := range lines(bench) {
				if !sameHarness(bench[n], harness) {
					f.Hard = append(f.Hard, fmt.Sprintf("%s: a new plan whose cells build routing-bench %s (%s:%d); move it to %s first", p, bench[n], wf, n, harness))
				}
			}
		}
	}
	return f, nil
}

func short(s string, n int) string {
	if len(s) < n {
		return s
	}
	return s[:n]
}

// agentsMoves replaces, in AGENTS.md, the old full values and their short
// forms (`sha256:<7>` and a backticked 7-hex commit) with the new ones.
func agentsMoves(text string, pairs [][2]string) (string, []Move) {
	var moves []Move
	ls := strings.Split(text, "\n")
	for i, line := range ls {
		orig := line
		for _, p := range pairs {
			old, nw := p[0], p[1]
			if old == nw || old == "" {
				continue
			}
			line = strings.ReplaceAll(line, old, nw)
			if strings.HasPrefix(old, "sha256:") {
				line = regexp.MustCompile(regexp.QuoteMeta(short(old, 14))+`\b`).ReplaceAllString(line, short(nw, 14))
			} else {
				line = strings.ReplaceAll(line, "`"+short(old, 7)+"`", "`"+short(nw, 7)+"`")
			}
		}
		if line != orig {
			moves = append(moves, Move{File: Agents, Line: i + 1, Old: orig, New: line})
			ls[i] = line
		}
	}
	return strings.Join(ls, "\n"), moves
}

// Bump rewrites the template pins to the lock and returns the lines it moved
// (none: the repository is current). With write false it only lists them.
func Bump(r Repo, l Lock, write bool) ([]Move, error) {
	var moves []Move
	harness := l.BenchRepo + "@" + l.BenchCommit
	var pairs [][2]string
	if len(r.Bench) > 0 {
		text, _, err := read(r.Root, CellWorkflow)
		if err != nil {
			return nil, err
		}
		ls := strings.Split(text, "\n")
		for _, n := range lines(r.Bench) {
			if sameHarness(r.Bench[n], harness) {
				continue
			}
			m := benchRe.FindStringSubmatch(ls[n-1])
			nw := m[1] + "routing-bench=" + harness + m[4] + m[5]
			moves = append(moves, Move{File: CellWorkflow, Line: n, Old: ls[n-1], New: nw})
			old := r.Bench[n]
			pairs = append(pairs, [2]string{old[strings.Index(old, "@")+1:], l.BenchCommit})
			ls[n-1] = nw
		}
		if write && len(moves) > 0 {
			if err := os.WriteFile(filepath.Join(r.Root, CellWorkflow), []byte(strings.Join(ls, "\n")), 0o644); err != nil {
				return nil, err
			}
		}
	}
	if r.SmokeLine > 0 && r.SmokeImage != l.Image() {
		text, _, err := read(r.Root, SmokePlan)
		if err != nil {
			return nil, err
		}
		ls := strings.Split(text, "\n")
		nw := "image: " + r.smokeQuote + l.Image() + r.smokeQuote
		if r.smokeTail != "" {
			nw += " " + r.smokeTail
		}
		moves = append(moves, Move{File: SmokePlan, Line: r.SmokeLine, Old: ls[r.SmokeLine-1], New: nw})
		if _, d, ok := strings.Cut(r.SmokeImage, "@"); ok && digestRe.MatchString(d) {
			pairs = append(pairs, [2]string{d, l.Digest})
		}
		ls[r.SmokeLine-1] = nw
		if write {
			if err := os.WriteFile(filepath.Join(r.Root, SmokePlan), []byte(strings.Join(ls, "\n")), 0o644); err != nil {
				return nil, err
			}
		}
	}
	if len(pairs) > 0 {
		text, ok, err := read(r.Root, Agents)
		if err != nil {
			return nil, err
		}
		if ok {
			out, am := agentsMoves(text, pairs)
			moves = append(moves, am...)
			if write && len(am) > 0 {
				if err := os.WriteFile(filepath.Join(r.Root, Agents), []byte(out), 0o644); err != nil {
					return nil, err
				}
			}
		}
	}
	return moves, nil
}

type list []string

func (s *list) String() string     { return strings.Join(*s, ",") }
func (s *list) Set(v string) error { *s = append(*s, v); return nil }

const usage = `usage: ns3-image-pin --lock NS3-IMAGE.LOCK [--root DIR] [--added FILE]...
                     [--stale fail|warn|bump-pr] [--bump-open] [--bump [--write]]
`

// Main is the command: exit 0 clean (or stale under warn), 1 findings, 2 an error.
func Main(args []string, stdout, stderr io.Writer) int {
	fs := flag.NewFlagSet("ns3-image-pin", flag.ContinueOnError)
	fs.SetOutput(stderr)
	fs.Usage = func() { fmt.Fprint(stderr, usage) }
	lockPath := fs.String("lock", "", "swarm-routing/.github's ns3-image.lock")
	root := fs.String("root", ".", "the protocol repository's checkout")
	var added list
	fs.Var(&added, "added", "a file the change adds (repeatable; plan files are checked)")
	stale := fs.String("stale", "fail", "a stale template pin: fail, warn or bump-pr")
	bumpOpen := fs.Bool("bump-open", false, "org-bot's org-bot/ns3-image-pin branch exists (--stale bump-pr)")
	bump := fs.Bool("bump", false, "list the lines a bump moves (with --write, move them)")
	write := fs.Bool("write", false, "with --bump: rewrite the files")
	if err := fs.Parse(args); err != nil {
		return 2
	}
	if *lockPath == "" || fs.NArg() > 0 || (*write && !*bump) {
		fs.Usage()
		return 2
	}
	switch *stale {
	case "fail", "warn", "bump-pr":
	default:
		fmt.Fprintf(stderr, "ns3-image-pin: --stale %q: fail, warn or bump-pr\n", *stale)
		return 2
	}
	b, err := os.ReadFile(*lockPath)
	if err != nil {
		fmt.Fprintf(stderr, "ns3-image-pin: %v\n", err)
		return 2
	}
	l, err := ParseLock(string(b))
	if err != nil {
		fmt.Fprintf(stderr, "ns3-image-pin: %s: %v\n", *lockPath, err)
		return 2
	}
	if _, ok, err := read(*root, ToolsLock); err != nil {
		fmt.Fprintf(stderr, "ns3-image-pin: %v\n", err)
		return 2
	} else if ok {
		fmt.Fprintf(stdout, "ns3-image-pin: %s: the image and harness move through it, by release; nothing to check here\n", ToolsLock)
		return 0
	}
	if _, ok, err := read(*root, CellWorkflow); err != nil {
		fmt.Fprintf(stderr, "ns3-image-pin: %v\n", err)
		return 2
	} else if !ok {
		fmt.Fprintf(stdout, "ns3-image-pin: no %s: the repository runs no cells; nothing to pin\n", CellWorkflow)
		return 0
	}
	r, err := Scan(*root)
	if err != nil {
		fmt.Fprintf(stderr, "ns3-image-pin: %v\n", err)
		return 2
	}
	if *bump {
		moves, err := Bump(r, l, *write)
		if err != nil {
			fmt.Fprintf(stderr, "ns3-image-pin: %v\n", err)
			return 2
		}
		if len(moves) == 0 {
			fmt.Fprintf(stdout, "ns3-image-pin: current: image %s, routing-bench %s@%s\n", short(l.Digest, 14), l.BenchRepo, short(l.BenchCommit, 7))
			return 0
		}
		verb := "would move"
		if *write {
			verb = "moved"
		}
		for _, m := range moves {
			fmt.Fprintf(stdout, "%s %s:%d\n  - %s\n  + %s\n", verb, m.File, m.Line, strings.TrimSpace(m.Old), strings.TrimSpace(m.New))
		}
		fmt.Fprintf(stdout, "ns3-image-pin: %d line(s) %s to ns-3 %s %s and routing-bench %s@%s\n", len(moves), verb, l.NS3Version, short(l.Digest, 14), l.BenchRepo, short(l.BenchCommit, 7))
		return 0
	}
	f, err := Check(r, l, added)
	if err != nil {
		fmt.Fprintf(stderr, "ns3-image-pin: %v\n", err)
		return 2
	}
	for _, w := range f.Warn {
		fmt.Fprintf(stdout, "::warning::%s\n", w)
	}
	for _, h := range f.Hard {
		fmt.Fprintf(stdout, "::error::%s\n", h)
	}
	staleFails := *stale == "fail" || (*stale == "bump-pr" && *bumpOpen)
	for _, s := range f.Stale {
		if staleFails {
			fmt.Fprintf(stdout, "::error::%s\n", s)
		} else {
			fmt.Fprintf(stdout, "::warning::%s (the lock moved: org-bot's ns3-image-pin PR moves it)\n", s)
		}
	}
	if len(f.Hard) > 0 || (staleFails && len(f.Stale) > 0) {
		fmt.Fprintf(stdout, "ns3-image-pin: %d finding(s), %d stale pin(s)\n", len(f.Hard), len(f.Stale))
		return 1
	}
	fmt.Fprintf(stdout, "ns3-image-pin: ok (%d new plan(s) checked, %d stale pin(s)): image %s, routing-bench %s@%s\n", countPlans(added), len(f.Stale), short(l.Digest, 14), l.BenchRepo, short(l.BenchCommit, 7))
	return 0
}

func countPlans(added []string) int {
	n := 0
	for _, p := range added {
		if isPlan(p) {
			n++
		}
	}
	return n
}
