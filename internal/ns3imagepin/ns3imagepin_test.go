// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

package ns3imagepin

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const (
	lockFile  = "testdata/ns3-image.lock"
	oldCommit = "1111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	oldDigest = "sha256:2222222bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
	histDig   = "sha256:3333333ccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
)

func lock(t *testing.T) Lock {
	t.Helper()
	b, err := os.ReadFile(lockFile)
	if err != nil {
		t.Fatal(err)
	}
	l, err := ParseLock(string(b))
	if err != nil {
		t.Fatal(err)
	}
	return l
}

func put(t *testing.T, root, rel, text string) {
	t.Helper()
	p := filepath.Join(root, rel)
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(p, []byte(text), 0o644); err != nil {
		t.Fatal(err)
	}
}

func get(t *testing.T, root, rel string) string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(root, rel))
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

func cell(dep string) string {
	return "jobs:\n  cell:\n    with:\n      dependencies: |\n" +
		"        swarm-core=swarm-routing/swarm-adapter-ns3@8181a491cff4dbde8b0fdd7b11278fc022b0a172\n" +
		"        routing-bench=" + dep + ":ns3/routing-bench\n"
}

func plan(image string) string {
	return "# a plan\ngeneration: g\nrepo: swarm-routing/X\nimage: " + image + "\ncells: {}\n"
}

const agents = "# AGENTS.md\n\nCells run on ns3-dev 3.49-optimized by digest (`sha256:2222222…`, the image\n" +
	"`smoke.yaml` names) and routing-bench at swarm-routing/sim-tools `1111111` (the guard).\n" +
	"History: the v0.1.0 anchor ran routing-bench 1111111 on sha256:3333333.\n"

// a stale protocol repository: the old harness under its old name, a smoke
// plan on an old digest, a record plan on another, AGENTS.md naming both
func stale(t *testing.T) string {
	root := t.TempDir()
	put(t, root, CellWorkflow, cell("swarm-routing/ns3-tools@"+oldCommit))
	put(t, root, SmokePlan, plan("ghcr.io/swarm-routing/ns3-dev@"+oldDigest))
	put(t, root, PlanDir+"anchor.yaml", plan("ghcr.io/swarm-routing/ns3-dev@"+histDig))
	put(t, root, Agents, agents)
	return root
}

func run(args ...string) (int, string, string) {
	var out, errb bytes.Buffer
	code := Main(args, &out, &errb)
	return code, out.String(), errb.String()
}

func TestParseLock(t *testing.T) {
	l := lock(t)
	if !strings.HasPrefix(l.Image(), "ghcr.io/swarm-routing/ns3-dev@sha256:") || len(l.BenchCommit) != 40 || l.BenchRepo != "swarm-routing/sim-tools" {
		t.Fatalf("parsed %+v", l)
	}
	b, _ := os.ReadFile(lockFile)
	for name, edit := range map[string][2]string{
		"short digest": {l.Digest, "sha256:abc"},
		"short commit": {l.BenchCommit, "5c2e6b9"},
		"not ghcr":     {"ghcr.io/swarm-routing/ns3-dev", "docker.io/x/ns3-dev"},
		"bench repo":   {"ROUTING_BENCH_REPO=swarm-routing/sim-tools", "ROUTING_BENCH_REPO=sim-tools"},
	} {
		if _, err := ParseLock(strings.Replace(string(b), edit[0], edit[1], 1)); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
	if _, err := ParseLock("NOT A LINE\n"); err == nil {
		t.Error("a line with no = accepted")
	}
}

func TestCurrentRepositoryPasses(t *testing.T) {
	l := lock(t)
	root := t.TempDir()
	put(t, root, CellWorkflow, cell(l.BenchRepo+"@"+l.BenchCommit))
	put(t, root, SmokePlan, plan(l.Image()))
	put(t, root, PlanDir+"new.yaml", plan(l.Image()))
	code, out, errs := run("--lock", lockFile, "--root", root, "--added", PlanDir+"new.yaml", "--added", "README.md")
	if code != 0 || errs != "" || !strings.Contains(out, "ok (1 new plan(s) checked, 0 stale pin(s))") {
		t.Fatalf("exit %d, %q, %q", code, out, errs)
	}
	if code, out, _ := run("--lock", lockFile, "--root", root, "--bump"); code != 0 || !strings.Contains(out, "current") {
		t.Fatalf("--bump on a current repository: %d %q", code, out)
	}
}

// A stale template pin is the lock's move: red under fail, a warning under
// warn, and under bump-pr red only while the bump PR is open. Plans on main
// are never checked.
func TestStaleModes(t *testing.T) {
	root := stale(t)
	code, out, _ := run("--lock", lockFile, "--root", root)
	if code != 1 || strings.Count(out, "::error::") != 2 || strings.Contains(out, "anchor.yaml") {
		t.Fatalf("fail: %d %q", code, out)
	}
	code, out, _ = run("--lock", lockFile, "--root", root, "--stale", "warn")
	if code != 0 || strings.Count(out, "::warning::") != 2 || strings.Contains(out, "::error::") {
		t.Fatalf("warn: %d %q", code, out)
	}
	if code, _, _ = run("--lock", lockFile, "--root", root, "--stale", "bump-pr"); code != 0 {
		t.Fatalf("bump-pr, no bump PR: %d", code)
	}
	if code, _, _ = run("--lock", lockFile, "--root", root, "--stale", "bump-pr", "--bump-open"); code != 1 {
		t.Fatalf("bump-pr with the bump PR open: %d", code)
	}
}

// A plan a PR adds must name the locked image, and its cells' harness must be
// the locked one: hard findings, red even under warn.
func TestAddedPlans(t *testing.T) {
	l := lock(t)
	root := stale(t)
	put(t, root, PlanDir+"tag.yaml", plan("ghcr.io/swarm-routing/ns3-dev:latest-optimized"))
	put(t, root, PlanDir+"ok.yml", plan(l.Image()))
	put(t, root, PlanDir+"none.yaml", "generation: g\n")
	code, out, _ := run("--lock", lockFile, "--root", root, "--stale", "warn",
		"--added", PlanDir+"tag.yaml", "--added", PlanDir+"ok.yml", "--added", PlanDir+"none.yaml", "--added", PlanDir+"gone.yaml")
	if code != 1 {
		t.Fatalf("exit %d: %q", code, out)
	}
	for _, want := range []string{
		"tag.yaml: arm (plan) of a new plan runs image ghcr.io/swarm-routing/ns3-dev:latest-optimized",
		"none.yaml: arm (plan) of a new plan has no image",
		"ok.yml: a new plan whose cells build routing-bench swarm-routing/ns3-tools@1111111",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q in %q", want, out)
		}
	}
	if strings.Contains(out, "gone.yaml") || strings.Contains(out, "ok.yml: arm") {
		t.Errorf("a removed plan or the right image reported: %q", out)
	}
	// with the harness current, the plan on the lock's image passes
	put(t, root, CellWorkflow, cell(l.BenchRepo+"@"+l.BenchCommit))
	if code, out, _ := run("--lock", lockFile, "--root", root, "--stale", "warn", "--added", PlanDir+"ok.yml"); code != 0 {
		t.Fatalf("a good plan on a current harness: %d %q", code, out)
	}
}

// What sim-tools' change_plan.py would run is what is checked (CodeRabbit on
// #1222): a quoted image, an arm's `pins.<arm>.image`, JSON and TOML change
// plans, the caller workflow the plan names; a TOML release plan is a warning.
func TestAddedPlanShapes(t *testing.T) {
	l := lock(t)
	root := t.TempDir()
	put(t, root, CellWorkflow, cell(l.BenchRepo+"@"+l.BenchCommit))
	put(t, root, SmokePlan, plan(l.Image()))
	put(t, root, ".github/workflows/old-cell.yml", cell("swarm-routing/sim-tools@"+oldCommit))
	debug := "ghcr.io/swarm-routing/ns3-dev@sha256:fe8b5b6103452c734f41725ef4dc314178d8bdf1fea8435c189126b45c4e6cfb"
	cases := map[string]struct {
		text, want string // want "": passes
	}{
		"quoted.yaml":   {"generation: g\nimage: \"" + l.Image() + "\"  # the shared pin\n", ""},
		"override.yaml": {"generation: g\nimage: " + l.Image() + "\narms: {base: \"\", head: \"\"}\npins:\n  head: {image: " + debug + "}\n", "arm head of a new plan runs image " + debug},
		"repeat.yaml":   {"generation: g\nimage: " + l.Image() + "\narms: {base: \"\"}\npins:\n  base: {image: " + l.Image() + ", source_sha: " + oldCommit + "}\n", ""},
		"plan.json":     {`{"generation": "g", "image": "` + debug + `"}`, "arm (plan) of a new plan runs image " + debug},
		"change.toml":   {"generation = \"g\"\nimage = \"" + debug + "\"\n", "arm (plan) of a new plan runs image " + debug},
		"other.yaml":    {"generation: g\nworkflow: old-cell.yml\nimage: " + l.Image() + "\n", "build routing-bench swarm-routing/sim-tools@1111111"},
		"nowhere.yaml":  {"generation: g\nworkflow: gone-cell.yml\nimage: " + l.Image() + "\n", "dispatched through .github/workflows/gone-cell.yml, which does not exist"},
		"broken.json":   {`{"generation": `, "a new plan that does not parse"},
	}
	for name, c := range cases {
		put(t, root, PlanDir+name, c.text)
		code, out, _ := run("--lock", lockFile, "--root", root, "--added", PlanDir+name)
		switch {
		case c.want == "" && code != 0:
			t.Errorf("%s: %d %q", name, code, out)
		case c.want != "" && (code != 1 || !strings.Contains(out, c.want)):
			t.Errorf("%s: %d %q, want %q", name, code, out, c.want)
		}
	}
	put(t, root, PlanDir+"release.toml", "name = \"r\"\nbase = \"3.48-optimized\"\n")
	if code, out, _ := run("--lock", lockFile, "--root", root, "--added", PlanDir+"release.toml"); code != 0 || !strings.Contains(out, "::warning::") || !strings.Contains(out, "release plan") {
		t.Errorf("a TOML release plan: %d %q", code, out)
	}
}

// The smoke plan's image with quotes and a trailing comment is read, and a bump
// keeps both; a smoke plan with no image line it can read is a hard finding.
func TestSmokeImageForms(t *testing.T) {
	l := lock(t)
	root := t.TempDir()
	put(t, root, CellWorkflow, cell(l.BenchRepo+"@"+l.BenchCommit))
	put(t, root, SmokePlan, "generation: s\nimage: 'ghcr.io/swarm-routing/ns3-dev@"+oldDigest+"'  # the shared pin\n")
	if code, out, _ := run("--lock", lockFile, "--root", root, "--stale", "warn"); code != 0 || !strings.Contains(out, "1 stale pin(s)") {
		t.Fatalf("a quoted, commented smoke image: %d %q", code, out)
	}
	if code, _, _ := run("--lock", lockFile, "--root", root, "--bump", "--write"); code != 0 {
		t.Fatal("bump")
	}
	if got := get(t, root, SmokePlan); got != "generation: s\nimage: '"+l.Image()+"' # the shared pin\n" {
		t.Errorf("bumped smoke plan: %q", got)
	}
	put(t, root, SmokePlan, "generation: s\nimage:\n  ghcr.io/x\n")
	if code, out, _ := run("--lock", lockFile, "--root", root, "--stale", "warn"); code != 1 || !strings.Contains(out, "no top-level `image: <image>` line") {
		t.Errorf("an unreadable smoke image: %d %q", code, out)
	}
}

// A cell workflow or ns3-tools.lock that exists but cannot be read is an error
// (exit 2), never "nothing to pin".
func TestReadErrors(t *testing.T) {
	for _, rel := range []string{CellWorkflow, ToolsLock} {
		root := t.TempDir()
		if err := os.MkdirAll(filepath.Join(root, rel), 0o755); err != nil { // a directory: read fails
			t.Fatal(err)
		}
		if code, out, errs := run("--lock", lockFile, "--root", root); code != 2 {
			t.Errorf("%s unreadable: %d %q %q", rel, code, out, errs)
		}
	}
}

// --bump lists, --bump --write moves: the cell's routing-bench line (to the
// lock's repository too), the smoke plan's image, AGENTS.md's full and short
// forms; the record plan and the history line's bare short commit stay.
func TestBump(t *testing.T) {
	l := lock(t)
	root := stale(t)
	before := map[string]string{}
	for _, f := range []string{CellWorkflow, SmokePlan, Agents, PlanDir + "anchor.yaml"} {
		before[f] = get(t, root, f)
	}
	code, out, _ := run("--lock", lockFile, "--root", root, "--bump")
	if code != 0 || !strings.Contains(out, "4 line(s) would move") {
		t.Fatalf("--bump: %d %q", code, out)
	}
	for f, b := range before {
		if get(t, root, f) != b {
			t.Fatalf("--bump without --write changed %s", f)
		}
	}
	code, out, _ = run("--lock", lockFile, "--root", root, "--bump", "--write")
	if code != 0 || !strings.Contains(out, "4 line(s) moved") {
		t.Fatalf("--bump --write: %d %q", code, out)
	}
	if got := get(t, root, CellWorkflow); got != cell(l.BenchRepo+"@"+l.BenchCommit) {
		t.Errorf("cell workflow:\n%s", got)
	}
	if got := get(t, root, SmokePlan); got != plan(l.Image()) {
		t.Errorf("smoke plan:\n%s", got)
	}
	if get(t, root, PlanDir+"anchor.yaml") != before[PlanDir+"anchor.yaml"] {
		t.Error("a record plan moved")
	}
	a := get(t, root, Agents)
	want := strings.NewReplacer("`sha256:2222222…`", "`"+l.Digest[:14]+"…`", "`1111111`", "`"+l.BenchCommit[:7]+"`").Replace(agents)
	if a != want {
		t.Errorf("AGENTS.md:\n%s\nwant:\n%s", a, want)
	}
	if !strings.Contains(a, "routing-bench 1111111 on sha256:3333333") {
		t.Error("the history line moved")
	}
	if code, _, _ := run("--lock", lockFile, "--root", root); code != 0 {
		t.Fatal("not current after --bump --write")
	}
	if code, out, _ := run("--lock", lockFile, "--root", root, "--bump", "--write"); code != 0 || !strings.Contains(out, "current") {
		t.Fatalf("a second bump: %q", out)
	}
}

// The lock's commit under sim-tools' old name, ns3-tools, is current: no
// finding and nothing to move (the name alone would only change cell keys).
func TestRenamedRepositoryIsCurrent(t *testing.T) {
	l := lock(t)
	root := t.TempDir()
	put(t, root, CellWorkflow, cell("swarm-routing/ns3-tools@"+l.BenchCommit))
	put(t, root, SmokePlan, plan(l.Image()))
	if code, out, _ := run("--lock", lockFile, "--root", root); code != 0 || !strings.Contains(out, "0 stale pin(s)") {
		t.Fatalf("check: %d %q", code, out)
	}
	if code, out, _ := run("--lock", lockFile, "--root", root, "--bump"); code != 0 || !strings.Contains(out, "current") {
		t.Fatalf("bump: %d %q", code, out)
	}
	if sameHarness("swarm-routing/other@"+l.BenchCommit, l.BenchRepo+"@"+l.BenchCommit) {
		t.Fatal("another repository at the same commit counted as the harness")
	}
}

// A tag in the smoke plan moves to the digest; AGENTS.md has nothing of it.
func TestBumpFromTag(t *testing.T) {
	l := lock(t)
	root := t.TempDir()
	put(t, root, CellWorkflow, cell(l.BenchRepo+"@"+l.BenchCommit))
	put(t, root, SmokePlan, plan("ghcr.io/swarm-routing/ns3-dev:latest-optimized"))
	put(t, root, Agents, agents)
	if code, out, _ := run("--lock", lockFile, "--root", root, "--bump", "--write"); code != 0 || !strings.Contains(out, "1 line(s) moved") {
		t.Fatalf("%d %q", code, out)
	}
	if get(t, root, Agents) != agents {
		t.Error("AGENTS.md moved with no old digest")
	}
}

func TestNothingToPin(t *testing.T) {
	core := t.TempDir()
	put(t, core, Agents, agents)
	if code, out, _ := run("--lock", lockFile, "--root", core); code != 0 || !strings.Contains(out, "runs no cells") {
		t.Fatalf("no cell workflow: %d %q", code, out)
	}
	own := stale(t)
	put(t, own, ToolsLock, "ROUTING_BENCH_TAG=v1\n")
	if code, out, _ := run("--lock", lockFile, "--root", own); code != 0 || !strings.Contains(out, "by release") {
		t.Fatalf("ns3-tools.lock: %d %q", code, out)
	}
	noline := t.TempDir()
	put(t, noline, CellWorkflow, "jobs: {}\n")
	if code, out, _ := run("--lock", lockFile, "--root", noline, "--stale", "warn"); code != 1 || !strings.Contains(out, "no `routing-bench=") {
		t.Fatalf("a cell workflow with no routing-bench line: %d %q", code, out)
	}
}

// The fixture the reusable check's self-test runs on is current with the
// fixture lock, and its template pins are both read.
func TestFixtureRepo(t *testing.T) {
	r, err := Scan("testdata/repo")
	if err != nil || len(r.Bench) != 1 || r.SmokeLine == 0 {
		t.Fatalf("scan: %+v %v", r, err)
	}
	if code, out, _ := run("--lock", lockFile, "--root", "testdata/repo"); code != 0 || !strings.Contains(out, "0 stale pin(s)") {
		t.Fatalf("%d %q", code, out)
	}
}

func TestUsage(t *testing.T) {
	for _, args := range [][]string{
		{},
		{"--lock", lockFile, "--write"},
		{"--lock", lockFile, "--stale", "sometimes"},
		{"--lock", "testdata/missing.lock"},
		{"--lock", lockFile, "extra"},
	} {
		if code, _, _ := run(args...); code != 2 {
			t.Errorf("%v: exit %d, want 2", args, code)
		}
	}
}
