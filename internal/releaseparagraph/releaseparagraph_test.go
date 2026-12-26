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
}

func TestUsage(t *testing.T) {
	for _, args := range [][]string{{}, {"--repo", "o/r", "--tag", "0.2.1", "--log", "x"}, {"--repo", "o", "--tag", "v0.2.1", "--log", "x"}} {
		if rc, _, _ := run(t, serve(t, 200, "[]"), args...); rc != 2 {
			t.Errorf("%v: rc %d, want 2", args, rc)
		}
	}
}
