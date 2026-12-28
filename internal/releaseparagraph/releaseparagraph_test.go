// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

package releaseparagraph

import (
	"bytes"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func serve(t *testing.T, status int, body string) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Query().Get("labels") != "release:v0.2.1" {
			t.Errorf("unexpected call %s %s", r.Method, r.URL)
		}
		w.WriteHeader(status)
		fmt.Fprint(w, body)
	}))
	t.Cleanup(srv.Close)
	return srv
}

func run(t *testing.T, srv *httptest.Server, args ...string) (int, string, string) {
	t.Helper()
	var out, errb bytes.Buffer
	rc := Main(args, func(string) string { return "" }, srv.Client(), srv.URL, &out, &errb)
	return rc, out.String(), errb.String()
}

var record = []string{
	"--repo", "swarm-routing/BeeAdHoc", "--tag", "v0.2.1", "--since", "v0.2.0",
	"--log", "testdata/log.txt", "--locks-old", "testdata/old", "--locks-new", "testdata/new",
	"--roadmap", "testdata/roadmap.md",
}

// A docs-only release shaped like BeeAdHoc v0.2.1: a factual paragraph that
// cites its sources, written into the empty section and nowhere else.
func TestDocsOnlyRelease(t *testing.T) {
	srv := serve(t, 200, `[{"number":160,"title":"Freeze on swarm-core v1.0.0"},{"number":161,"title":"x","pull_request":{}}]`)
	cl := filepath.Join(t.TempDir(), "CHANGELOG.md")
	before := "## v0.2.1 (2026-11-16)\n\n\n## v0.2.0 (2026-11-16)\n\n### Feat\n\n- x\n"
	if err := os.WriteFile(cl, []byte(before), 0o644); err != nil {
		t.Fatal(err)
	}
	rc, out, errs := run(t, srv, append(record, "--changelog", cl)...)
	want, err := os.ReadFile("testdata/want.md")
	if err != nil {
		t.Fatal(err)
	}
	if rc != 0 || out != string(want) {
		t.Fatalf("rc %d, stderr %q\n got %s\nwant %s", rc, errs, out, want)
	}
	got, _ := os.ReadFile(cl)
	if string(got) != "## v0.2.1 (2026-11-16)\n\n"+string(want)+"\n## v0.2.0 (2026-11-16)\n\n### Feat\n\n- x\n" {
		t.Fatalf("CHANGELOG.md:\n%s", got)
	}
	// a second run leaves the section alone
	if rc, _, errs = run(t, srv, append(record, "--changelog", cl)...); rc != 0 || !strings.Contains(errs, "unchanged") {
		t.Fatalf("rerun: rc %d, %q", rc, errs)
	}
	if again, _ := os.ReadFile(cl); !bytes.Equal(again, got) {
		t.Fatal("rerun changed CHANGELOG.md")
	}
}

func TestIssuesUnreadableIsAWarning(t *testing.T) {
	rc, out, errs := run(t, serve(t, 403, "no"), record...)
	if rc != 0 || strings.Contains(out, "Issues of this release") || !strings.Contains(errs, "warning") {
		t.Fatalf("rc %d, out %q, stderr %q", rc, out, errs)
	}
}

func TestNothingOnRecord(t *testing.T) {
	log := filepath.Join(t.TempDir(), "log")
	if err := os.WriteFile(log, []byte("chore(release): bump version 0.2.0 to 0.2.1\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	rc, out, _ := run(t, serve(t, 200, "[]"), "--repo", "o/r", "--tag", "v0.2.1", "--log", log)
	if rc != 1 || out != "" {
		t.Fatalf("rc %d, out %q", rc, out)
	}
}

func TestParagraph(t *testing.T) {
	// Commitizen can miss a tag: a feature on record is never denied
	got := Paragraph(Input{Repo: "o/r", Tag: "v1.0.0", Subjects: []string{"feat(core)!: new API (#3)", "no type"}})
	if got != "2 changes since the first commit. Features: new API (o/r#3). Other: no type." {
		t.Error(got)
	}
	var many []string
	for i := 0; i < maxTitles+5; i++ {
		many = append(many, "docs: a")
	}
	if got := Paragraph(Input{Repo: "o/r", Tag: "v1.0.1", Subjects: many}); !strings.Contains(got, "; 5 more.") {
		t.Error("no bound:", got)
	}
}

func TestClean(t *testing.T) {
	for in, want := range map[string]string{
		"bump @types/node (#4)":       "bump `@types/node` (o/r#4)",
		"see swarm-routing/x#5, #6":   "see swarm-routing/x#5, o/r#6",
		"a <img src=x>\n## v9":        "a &lt;img src=x> ## v9",
		"pin action@v2 and a `@name`": "pin action@v2 and a `@name`",
		// mentions beside backticks, and what a page would turn into one
		"a `@name b":             "a \\` `@name` b",
		"`run @name now`, @me":   "`run @name now`, `@me`",
		"``a`@name``":            "``a`@name``",
		"``a``@name":             "``a`` `@name`",
		"``a `b` @name":          "\\`\\`a `b` `@name`",
		"@@one @two@three,@4":    "`@@one` `@two@three`,`@4`",
		"_@x /@name":             "_`@x` /`@name`",
		`\@name &#64;name a & b`: "\\\\`@name` &amp;#64;name a & b",
		// links, spelled out or bare
		"see [the docs](https://x.example/a \"t\") (#4)": "see the docs (o/r#4)",
		"![i](x.png) [#7](../7) [ci] go":                 "i o/r#7 \\[ci\\] go",
		"[a](b(c)) [d]: e":                               "\\[a\\](b(c)) \\[d\\]: e",
		"at https://x.example/@a, WWW.x.example":         "at `https://x.example/@a,` `WWW.x.example`",
		"[`x`](https://x.example)":                       "\\[`x`\\](`https://x.example`)",
		`accept \[a-z](suffix) [b](c)`:                   `accept \\\[a-z\](suffix) b`,
		`\\[a](b) [c\](d)`:                               `\\\\a \[c\\\](d)`,
		`\![a](b) \\![c](d)`:                             `\\!a \\\\c`,
		"mail a.b@x.example":                             "mail `a.b@x.example`",
		"a@b.example@name":                               "`a@b.example@name`",
		`ends in \`:                                      `ends in \\`,
	} {
		if got := clean(in, "o/r"); got != want {
			t.Errorf("clean(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestInsert(t *testing.T) {
	if _, err := Insert("## v0.2.10 (x)\n", "v0.2.1", "p"); err == nil {
		t.Error("v0.2.10's heading taken for v0.2.1's")
	}
	if got, err := Insert("## v0.2.1\n", "v0.2.1", "p"); err != nil || got != "## v0.2.1\n\np\n" {
		t.Errorf("last section: %q, %v", got, err)
	}
}

func TestLadderRow(t *testing.T) {
	text := "| v0.2.0 | needs v0.2.1 |\n| **v0.2.1** \"lock\" | the pin | planned |\n"
	if got := ladderRow(text, "v0.2.1"); got != "the pin; planned" {
		t.Errorf("%q", got)
	}
	if got := ladderRow(`| v0.2.1 | A\|B | ends in \||`+"\n", "v0.2.1"); got != "A|B; ends in |" {
		t.Errorf("escaped pipes: %q", got)
	}
}

func TestUsage(t *testing.T) {
	for _, args := range [][]string{{}, {"--repo", "o/r", "--tag", "0.2.1", "--log", "x"}, {"--repo", "o", "--tag", "v0.2.1", "--log", "x"}} {
		if rc, _, _ := run(t, serve(t, 200, "[]"), args...); rc != 2 {
			t.Errorf("%v: rc %d, want 2", args, rc)
		}
	}
}

func TestLocks(t *testing.T) {
	was, now := t.TempDir(), filepath.Join(t.TempDir(), "new[1]")
	if err := os.Mkdir(now, 0o755); err != nil {
		t.Fatal(err)
	}
	for path, text := range map[string]string{
		filepath.Join(was, "a.lock"):      "A_REPO=o/a\nA_TAG=v1.0.0\n",
		filepath.Join(now, "a.lock"):      " # a comment\nA_REPO = o/a\n  A_TAG\t= v1.1.0 \n",
		filepath.Join(was, "gone.lock"):   "G_REPO=o/g\nG_TAG=v2.0.0\n",
		filepath.Join(was, "unpin.lock"):  "U_REPO=o/u\nU_TAG=v3.0.0\n",
		filepath.Join(now, "unpin.lock"):  "# nothing\n",
		filepath.Join(was, "spaces.lock"): "S_REPO=o/s\nS_TAG=v4.0.0\n",
		filepath.Join(now, "spaces.lock"): "S_REPO = o/s\nS_TAG = v4.0.0\n",
	} {
		if err := os.WriteFile(path, []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	got, err := locks(was, now)
	if err != nil {
		t.Fatal(err)
	}
	want := "1 change since the first commit, none of them a feature or a fix." +
		" `a.lock` locks o/a v1.1.0 (before: o/a v1.0.0)." +
		" `gone.lock` no longer locks o/g v2.0.0. `unpin.lock` no longer locks o/u v3.0.0. Documentation: x."
	if p := Paragraph(Input{Repo: "o/r", Tag: "v1.0.0", Subjects: []string{"docs: x"}, Locks: got}); p != want {
		t.Errorf("\n got %s\nwant %s", p, want)
	}
	if got, err := locks(was, ""); err != nil || len(got) != 0 {
		t.Errorf("no --locks-new: %v, %v", got, err)
	}
	if got, err := locks(was, filepath.Join(now, "missing")); err == nil {
		t.Errorf("a missing --locks-new called the pins removed: %v", got)
	}
	if got, err := locks(filepath.Join(was, "missing"), now); err != nil || len(got) != 2 {
		t.Errorf("a missing --locks-old: %v, %v", got, err)
	}
	if err := os.Symlink("gone", filepath.Join(was, "z.lock")); err != nil {
		t.Fatal(err)
	}
	if got, err := locks(was, now); err == nil {
		t.Errorf("an unreadable lock in --locks-old dropped its pins: %v", got)
	}
}

func TestReplace(t *testing.T) {
	dir := t.TempDir()
	path, old := filepath.Join(dir, "CHANGELOG.md"), filepath.Join(dir, "old")
	if err := os.WriteFile(path, []byte("one"), 0o640); err != nil {
		t.Fatal(err)
	}
	if err := os.Link(path, old); err != nil {
		t.Fatal(err)
	}
	// a change since the read wins
	if err := replace(path, "zero", "two"); err == nil || !strings.Contains(err.Error(), "changed while") {
		t.Errorf("stale: %v", err)
	}
	if got, _ := os.ReadFile(path); string(got) != "one" {
		t.Errorf("stale write went through: %q", got)
	}
	if err := replace(path, "one", "two"); err != nil {
		t.Fatal(err)
	}
	// the old file still has its text: it was replaced, never truncated
	was, _ := os.ReadFile(old)
	got, _ := os.ReadFile(path)
	info, _ := os.Stat(path)
	left, _ := os.ReadDir(dir)
	if string(was) != "one" || string(got) != "two" || info.Mode().Perm() != 0o640 || len(left) != 2 {
		t.Errorf("old %q, new %q, mode %v, %d files", was, got, info.Mode(), len(left))
	}
}
