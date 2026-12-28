// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

package staleruns

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

const (
	before = "2026-11-10T10:00:00Z" // the runs' usual creation
	closed = "2026-11-10T12:00:00Z"
	after  = "2026-11-10T12:00:03Z"
)

func run(id int, event, branch, sha string, more ...string) string {
	created, repo := before, "swarm-routing/alpha"
	if len(more) > 0 {
		created = more[0]
	}
	if len(more) > 1 {
		repo = more[1]
	}
	return fmt.Sprintf(`{"id":%d,"name":"CI","event":%q,"status":"queued","head_branch":%q,"head_sha":%q,"created_at":%q,"head_repository":{"full_name":%q}}`,
		id, event, branch, sha, created, repo)
}

func pr(state, ref, sha, repo string) string {
	at := "null"
	if state == "closed" {
		at = `"` + closed + `"`
	}
	return fmt.Sprintf(`{"state":%q,"closed_at":%s,"head":{"ref":%q,"sha":%q,"repo":{"full_name":%q}}}`, state, at, ref, sha, repo)
}

// cases: run id -> its class. Every id outside superseded and gone must
// survive --cancel.
var cases = []struct {
	run, class string
}{
	{run(1, "pull_request", "claude/x", "new"), Current},
	{run(2, "pull_request", "claude/x", "old"), Superseded},
	{run(3, "push", "claude/x", "old"), Superseded},
	{run(4, "pull_request", "claude/merged", "m"), Gone},
	{run(5, "pull_request", "claude/merged", "m", after), Protected}, // the cleanup of its `closed` event
	{run(6, "push", "claude/deleted", "d"), Gone},
	// the cleanup of a closed PR stays, also when its branch moved on since
	{run(7, "pull_request", "claude/reused", "m"), Superseded},
	{run(8, "pull_request", "claude/reused", "m", after), Protected},
	{run(9, "pull_request", "claude/reused", "m", closed), Protected},
	// dynamic runs: refs/pull/N/head is a PR, not a branch name (the 2026-11-16 mistake)
	{run(10, "dynamic", "refs/pull/7/head", "new"), Current},
	{run(11, "dynamic", "refs/pull/7/head", "old"), Superseded},
	{run(12, "dynamic", "refs/pull/8/head", "m"), Gone},
	{run(13, "dynamic", "refs/pull/8/head", "m", after), Protected},
	{run(14, "dynamic", "refs/pull/404/head", "x"), Unresolved},
	{run(15, "dynamic", "refs/pull/9/head", "f"), Unresolved}, // closed, from a fork
	{run(16, "dynamic", "main", "old"), Protected},
	{run(17, "dynamic", "refs/pull/8/head", "older"), Superseded},
	{run(18, "dynamic", "refs/pull/8/head", "older", after), Protected},
	// the PR's own branch is a protected one
	{run(19, "dynamic", "refs/pull/10/head", "old"), Protected},
	// protected, whatever their commit
	{run(20, "push", "main", "old"), Protected},
	{run(21, "push", "trunk", "old"), Protected}, // the default branch
	{run(22, "push", "v1.2.3", "old"), Protected},
	{run(23, "pull_request", "bot/release", "old"), Protected},
	{run(24, "push", "release/1.x", "old"), Protected},
	{run(25, "merge_group", "gh-readonly-queue/main/pr-1-abc", "old"), Protected},
	{run(26, "schedule", "claude/x", "old"), Protected},
	{run(27, "workflow_dispatch", "claude/x", "old"), Protected},
	{run(28, "repository_dispatch", "claude/deleted", "old"), Protected},
	{run(29, "release", "v1.2.3", "old"), Protected},
	{run(30, "workflow_run", "claude/deleted", "old"), Protected},
	{run(31, "pull_request_target", "claude/deleted", "old"), Protected},
	{run(32, "push", "v2", "old"), Protected}, // a tag, and a branch of that name moved on
	{run(33, "push", "v3", "new"), Protected}, // a tag, and a branch of that name at the run's commit
	// kept: not readable, or no PR says when the branch went
	{run(40, "pull_request", "claude/broken", "x"), Unresolved},
	{run(41, "pull_request", "claude/nopr", "x"), Unresolved},
	{run(42, "push", "", "x"), Unresolved},
	{run(43, "dynamic", "refs/pull/11/head", "old"), Protected},
	{run(44, "pull_request", "claude/busy", "x"), Unresolved}, // a full page of PRs: there may be more
	{run(45, "pull_request", "claude/moved-nopr", "x"), Unresolved},
	// a fork's branch is resolved through the open PRs, never as a branch here
	{run(50, "pull_request", "claude/x", "f-new", before, "someone/alpha"), Current},
	{run(51, "pull_request", "claude/x", "f-old", before, "someone/alpha"), Superseded},
	{run(52, "pull_request", "claude/y", "f", before, "someone/alpha"), Unresolved},
	{run(53, "pull_request", "claude/busy", "f", before, "someone/alpha"), Unresolved},
	{run(54, "pull_request", "claude/again", "f-old", before, "someone/alpha"), Superseded},
	{run(55, "pull_request", "claude/again", "f-old", after, "someone/alpha"), Protected}, // its first PR's cleanup
	{run(56, "pull_request", "claude/done", "f", before, "someone/alpha"), Unresolved},
}

type fake struct {
	routes map[string]string
	status map[string]int // METHOD path -> status, default 200 (202 for a POST)
	posts  []string
	gets   []string
	onGet  func(path string) // before the answer
	onPost func(path string) // what changes on GitHub meanwhile
}

func (f *fake) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	path := strings.TrimPrefix(r.URL.RequestURI(), "/repos/swarm-routing/")
	if r.Method != "GET" {
		f.posts = append(f.posts, path)
		if f.onPost != nil {
			defer f.onPost(path)
		}
		if s := f.status["POST "+path]; s != 0 {
			w.WriteHeader(s)
			_, _ = w.Write([]byte(`{"message":"no"}`))
			return
		}
		w.WriteHeader(http.StatusAccepted)
		_, _ = w.Write([]byte(`{}`))
		return
	}
	f.gets = append(f.gets, path)
	if f.onGet != nil {
		f.onGet(path)
	}
	if strings.Contains(path, "actions/runs?status=") && f.routes[path] == "" {
		_, _ = w.Write([]byte(`{"workflow_runs":[]}`))
		return
	}
	if s := f.status["GET "+path]; s != 0 {
		w.WriteHeader(s)
		return
	}
	body, ok := f.routes[path]
	if !ok {
		w.WriteHeader(http.StatusNotFound)
		return
	}
	_, _ = w.Write([]byte(body))
}

func ref(sha string) string { return `{"object":{"sha":"` + sha + `"}}` }

func org() *fake {
	var runs []string
	for _, c := range cases {
		runs = append(runs, c.run)
	}
	const own = "swarm-routing/alpha"
	busy := func(repo string) string {
		return "[" + strings.TrimSuffix(strings.Repeat(pr("closed", "claude/busy", "x", repo)+",", 100), ",") + "]"
	}
	f := &fake{status: map[string]int{"GET alpha/git/ref/heads/claude/broken": 500}, routes: map[string]string{
		"/orgs/swarm-routing/repos?type=all&sort=full_name&per_page=100&page=1": `[
			{"name":"alpha","full_name":"swarm-routing/alpha","default_branch":"trunk"},
			{"name":"hush","full_name":"swarm-routing/hush","private":true,"default_branch":"main"},
			{"name":"old","full_name":"swarm-routing/old","archived":true}]`,
		"alpha": `{"name":"alpha","full_name":"swarm-routing/alpha","private":false,"default_branch":"trunk"}`,
		"alpha/actions/runs?status=queued&per_page=100&page=1":      `{"workflow_runs":[` + strings.Join(runs, ",") + `]}`,
		"alpha/actions/runs?status=in_progress&per_page=100&page=1": `{"workflow_runs":[` + runs[0] + `]}`, // moved between two listings
		"alpha/git/ref/heads/claude/x":                              ref("new"),
		"alpha/git/ref/tags/v2":                                     ref("t"),
		"alpha/git/ref/heads/v2":                                    ref("new"),
		"alpha/git/ref/tags/v3":                                     ref("t"),
		"alpha/git/ref/heads/v3":                                    ref("new"),
		"alpha/git/ref/tags/v1.2.3":                                 ref("t"),
		"alpha/pulls/7":                                             pr("open", "claude/x", "new", own),
		"alpha/pulls/8":                                             pr("closed", "claude/merged", "m", own),
		"alpha/pulls/9":                                             pr("closed", "claude/z", "f", "someone/alpha"),
		"alpha/pulls/10":                                            pr("open", "release/1.x", "new", own),
		"alpha/pulls/11":                                            pr("open", "trunk", "new", own),
		"alpha/git/ref/heads/claude/reused":                         ref("new"),
		"alpha/git/ref/heads/claude/moved-nopr":                     ref("new"),
		"alpha/pulls?state=all&per_page=100&head=swarm-routing%3Aclaude%2Freused":     "[" + pr("closed", "claude/reused", "m", own) + "]",
		"alpha/pulls?state=all&per_page=100&head=swarm-routing%3Aclaude%2Fx":          "[" + pr("open", "claude/x", "new", own) + "]",
		"alpha/pulls?state=all&per_page=100&head=swarm-routing%3Aclaude%2Fmoved-nopr": "[]",
		"alpha/pulls?state=all&per_page=100&head=swarm-routing%3Aclaude%2Fbusy":       busy(own),
		"alpha/pulls?state=all&per_page=100&head=someone%3Aclaude%2Fagain":            "[" + pr("open", "claude/again", "f-new", "someone/alpha") + "," + pr("closed", "claude/again", "f-old", "someone/alpha") + "]",
		"alpha/pulls?state=all&per_page=100&head=someone%3Aclaude%2Fbusy":             busy("someone/alpha"),
		"alpha/pulls?state=all&per_page=100&head=swarm-routing%3Aclaude%2Fmerged":     "[" + pr("closed", "claude/merged", "m", own) + "]",
		"alpha/pulls?state=all&per_page=100&head=swarm-routing%3Aclaude%2Fnopr":       "[]",
		"alpha/pulls?state=all&per_page=100&head=someone%3Aclaude%2Fx":                "[" + pr("open", "claude/x", "f-new", "someone/alpha") + "]",
		"alpha/pulls?state=all&per_page=100&head=someone%3Aclaude%2Fdone":             "[" + pr("closed", "claude/done", "f", "someone/alpha") + "]",
		"alpha/pulls?state=all&per_page=100&head=someone%3Aclaude%2Fy":                "[]",
		"hush/actions/runs?status=queued&per_page=100&page=1":                         `{"workflow_runs":[` + run(90, "push", "secret-topic", "x", before, "swarm-routing/hush") + `]}`,
	}}
	for _, c := range cases { // each run on its own, as the check before a cancel reads it
		var r Run
		_ = json.Unmarshal([]byte(c.run), &r)
		f.routes[fmt.Sprintf("alpha/actions/runs/%d", r.ID)] = c.run
	}
	return f
}

func sweep(t *testing.T, f *fake, args ...string) (int, string) {
	t.Helper()
	srv := httptest.NewServer(f)
	defer srv.Close()
	var so, se bytes.Buffer
	code := Main(args, func(string) string { return "" }, srv.Client(), srv.URL, &so, &se)
	return code, so.String() + se.String()
}

func TestClassify(t *testing.T) {
	f := org()
	code, out := sweep(t, f, "--verbose")
	if code != 0 || len(f.posts) != 0 {
		t.Fatalf("exit %d, writes %v (the default only reads)\n%s", code, f.posts, out)
	}
	for _, c := range cases {
		var r Run
		if err := json.Unmarshal([]byte(c.run), &r); err != nil {
			t.Fatal(err)
		}
		want := fmt.Sprintf("  alpha run %d (CI, %s, queued): %s: ", r.ID, r.HeadBranch, c.class)
		if strings.Count(out, want) != 1 {
			t.Errorf("want once %q", want)
		}
	}
	if t.Failed() {
		t.Log(out)
	}
	for _, hidden := range []string{"hush", "secret-topic", "old:"} {
		if strings.Contains(out, hidden) {
			t.Errorf("%q is in the output\n%s", hidden, out)
		}
	}
	if !strings.Contains(out, "private repository 1 run 90: branch gone") {
		t.Errorf("the private repository's run\n%s", out)
	}
}

// --cancel posts for the superseded and branch-gone runs and no other.
func TestCancelTouchesNoOtherRun(t *testing.T) {
	f := org()
	code, out := sweep(t, f, "--cancel", "--repos", "alpha")
	var want []string
	for _, c := range cases {
		var r Run
		_ = json.Unmarshal([]byte(c.run), &r)
		if c.class == Superseded || c.class == Gone {
			want = append(want, fmt.Sprintf("alpha/actions/runs/%d/cancel", r.ID))
		}
	}
	if code != 0 || strings.Join(f.posts, " ") != strings.Join(want, " ") {
		t.Errorf("exit %d\n got %v\nwant %v\n%s", code, f.posts, want, out)
	}
	if !strings.Contains(out, fmt.Sprintf("stale-runs: %d cancel requested, 0 force-cancel requested, 0 kept, 0 already finished, 0 zombie, 0 left for the next run, 0 failed", len(want))) {
		t.Error(out)
	}
}

func TestCancelRefused(t *testing.T) {
	f := org()
	f.status["POST alpha/actions/runs/2/cancel"] = 409 // still queued: force-cancel works
	f.status["POST alpha/actions/runs/3/cancel"] = 409 // refuses both
	f.status["POST alpha/actions/runs/3/force-cancel"] = 409
	f.status["POST alpha/actions/runs/4/cancel"] = 409 // finished before the cancel arrived
	f.status["POST alpha/actions/runs/6/cancel"] = 403
	f.status["POST alpha/actions/runs/7/cancel"] = 409 // finished before the force-cancel arrived
	f.status["POST alpha/actions/runs/7/force-cancel"] = 409
	f.status["POST alpha/actions/runs/11/cancel"] = 409 // current again before the force-cancel
	f.onPost = func(path string) {
		switch path {
		case "alpha/actions/runs/4/cancel":
			f.routes["alpha/actions/runs/4"] = done(f.routes["alpha/actions/runs/4"])
		case "alpha/actions/runs/7/force-cancel":
			f.routes["alpha/actions/runs/7"] = done(f.routes["alpha/actions/runs/7"])
		case "alpha/actions/runs/11/cancel":
			f.routes["alpha/pulls/7"] = pr("open", "claude/x", "old", "swarm-routing/alpha")
		}
	}
	code, out := sweep(t, f, "--cancel", "--repos", "alpha")
	for _, want := range []string{
		"run 2 (CI, claude/x, queued): superseded: the branch moved on: force-cancel requested",
		"run 3 (CI, claude/x, queued): superseded: the branch moved on: zombie",
		"run 4 (CI, claude/merged, queued): branch gone: the branch was deleted: already finished",
		"run 6 (CI, claude/deleted, queued): branch gone: the branch was deleted: FAILED: ",
		"run 7 (CI, claude/reused, queued): superseded: the branch moved on: already finished",
		"run 11 (CI, refs/pull/7/head, queued): superseded: the PR moved on: kept: now current",
		"report them to its support: alpha run 3\n",
		" 1 kept, 2 already finished, 1 zombie, 0 left for the next run, 1 failed",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q", want)
		}
	}
	if code != 1 {
		t.Errorf("exit %d, want 1", code)
	}
	for _, p := range f.posts {
		if p == "alpha/actions/runs/4/force-cancel" || p == "alpha/actions/runs/6/force-cancel" || p == "alpha/actions/runs/11/force-cancel" {
			t.Errorf("%s: force only an unfinished, still stale run GitHub answered 409 for", p)
		}
	}
	if t.Failed() {
		t.Log(out)
	}
}

func done(run string) string {
	return strings.Replace(run, `"status":"queued"`, `"status":"completed"`, 1)
}

// What changed since the listing keeps the run: nothing is posted for it.
func TestCancelReadsAgain(t *testing.T) {
	for _, c := range []struct {
		name, id string
		change   func(f *fake)
		want     string
	}{
		{"the branch is back at the run's commit", "3", func(f *fake) { f.routes["alpha/git/ref/heads/claude/x"] = ref("old") }, "kept: now current"},
		{"the run finished", "3", func(f *fake) { f.routes["alpha/actions/runs/3"] = done(f.routes["alpha/actions/runs/3"]) }, "already finished"},
		{"the run cannot be read", "3", func(f *fake) { f.status["GET alpha/actions/runs/3"] = 500 }, "FAILED: "},
		{"the branch cannot be read", "3", func(f *fake) { f.status["GET alpha/git/ref/heads/claude/x"] = 500 }, "kept: now unresolved"},
		{"the branch is the default one now", "3", func(f *fake) {
			f.routes["alpha"] = `{"name":"alpha","full_name":"swarm-routing/alpha","private":false,"default_branch":"claude/x"}`
		}, "kept: now protected"},
		{"the repository cannot be read", "3", func(f *fake) { f.status["GET alpha"] = 500 }, "FAILED: "},
		{"a tag of the branch's name appears while its ref is read", "3", func(f *fake) {
			f.onGet = func(path string) {
				if path == "alpha/git/ref/heads/claude/x" {
					f.routes["alpha/git/ref/tags/claude/x"] = ref("t")
				}
			}
		}, "kept: now protected"},
	} {
		f := org()
		first := true
		f.onPost = func(string) { // after the first cancel, run 2's, with every ref read once
			if first {
				first = false
				c.change(f)
			}
		}
		_, out := sweep(t, f, "--cancel", "--repos", "alpha")
		if !strings.Contains(out, ": "+c.want) || !strings.Contains(out, " run "+c.id) {
			t.Errorf("%s: no %q\n%s", c.name, c.want, out)
		}
		for _, p := range f.posts {
			if strings.HasPrefix(p, "alpha/actions/runs/"+c.id+"/") {
				t.Errorf("%s: %s", c.name, p)
			}
		}
	}
}

// A repository made private after the listing, or no longer readable, is
// named nowhere from then on, and neither are its branches and workflows.
func TestMadePrivateSince(t *testing.T) {
	for _, args := range [][]string{{"--verbose"}, {"--cancel"}} {
		for _, change := range []func(f *fake){
			func(f *fake) {
				f.routes["alpha"] = `{"name":"alpha","full_name":"swarm-routing/alpha","private":true,"default_branch":"trunk"}`
			},
			func(f *fake) { delete(f.routes, "alpha") },
			func(f *fake) { f.routes["alpha"] = "{}" },
			func(f *fake) { f.routes["alpha"] = `{"name":"alpha","full_name":"swarm-routing/alpha"}` }, // the flag missing
		} {
			f := org()
			f.status["POST alpha/actions/runs/3/cancel"] = 409 // a zombie, named in the last line too
			f.status["POST alpha/actions/runs/3/force-cancel"] = 409
			f.status["POST alpha/actions/runs/6/cancel"] = 403 // an error whose text names the path
			f.onGet = func(path string) {
				if strings.HasPrefix(path, "alpha/actions/runs?status=") {
					change(f)
				}
			}
			_, out := sweep(t, f, args...)
			for _, hidden := range []string{"alpha", "claude/", "CI", "trunk"} {
				if strings.Contains(out, hidden) {
					t.Errorf("%v: %q is in the output\n%s", args, hidden, out)
				}
			}
			if !strings.Contains(out, "private repository 1 run 2: superseded: ") {
				t.Errorf("%v: run 2\n%s", args, out)
			}
		}
	}
	// while a cancel is under way: the lines before stay, the rest is masked
	f := org()
	f.status["POST alpha/actions/runs/3/cancel"] = 403
	f.onPost = func(path string) {
		if path == "alpha/actions/runs/3/cancel" {
			f.routes["alpha"] = `{"name":"alpha","full_name":"swarm-routing/alpha","private":true,"default_branch":"trunk"}`
		}
	}
	_, out := sweep(t, f, "--cancel", "--repos", "alpha")
	first, rest, ok := strings.Cut(out, "private repository 1 run 3: superseded: the branch moved on: FAILED: ")
	if !ok || !strings.Contains(first, "alpha run 2 (CI, claude/x, queued)") || strings.Contains(rest, "alpha") || strings.Contains(rest, "claude/") {
		t.Errorf("made private during a cancel\n%s", out)
	}
	// after its last line, before the summary that names its zombies again:
	// the listing of the next repository is when it changes
	f = org()
	f.status["POST alpha/actions/runs/3/cancel"] = 409
	f.status["POST alpha/actions/runs/3/force-cancel"] = 409
	f.onGet = func(path string) {
		if strings.HasPrefix(path, "hush/actions/runs?status=") {
			f.routes["alpha"] = `{"name":"alpha","full_name":"swarm-routing/alpha","private":true,"default_branch":"trunk"}`
		}
	}
	_, out = sweep(t, f, "--cancel")
	if !strings.Contains(out, "alpha run 3 (CI, claude/x, queued): superseded: the branch moved on: zombie") ||
		!strings.Contains(out, "report them to its support: private repository 2 run 3\n") {
		t.Errorf("made private before the summary\n%s", out)
	}
}

// GitHub answers a renamed or moved repository's old name with the new one:
// none of its runs is read, and the answer's name is not printed.
func TestAnotherRepository(t *testing.T) {
	f := org()
	f.routes["was"] = f.routes["alpha"]
	f.routes["moved"] = `{"name":"moved","full_name":"someone/moved","default_branch":"main"}`
	for _, name := range []string{"was", "moved", "alpha,was"} {
		f.gets = nil
		code, out := sweep(t, f, "--cancel", "--repos", name)
		if code != 1 || !strings.Contains(out, "another one") || strings.Contains(out, "alpha") || strings.Contains(out, "someone") {
			t.Errorf("%s: exit %d\n%s", name, code, out)
		}
		if strings.Contains(strings.Join(f.gets, " "), "/actions/") || len(f.posts) != 0 {
			t.Errorf("%s: read %v, wrote %v", name, f.gets, f.posts)
		}
	}
	f.routes["Alpha"] = f.routes["alpha"]
	if code, out := sweep(t, f, "--repos", "Alpha"); code != 0 { // GitHub ignores case
		t.Errorf("exit %d\n%s", code, out)
	}
}

// GitHub serves at most 1000 runs of a query: a full last page is no complete list.
func TestIncompleteListing(t *testing.T) {
	f := org()
	for page := 1; page <= maxPages; page++ {
		var runs []string
		for i := 0; i < 100; i++ {
			runs = append(runs, run(page*1000+i, "push", "main", "old"))
		}
		f.routes[fmt.Sprintf("alpha/actions/runs?status=queued&per_page=100&page=%d", page)] = `{"workflow_runs":[` + strings.Join(runs, ",") + `]}`
	}
	code, out := sweep(t, f, "--repos", "alpha")
	if code != 1 || !strings.Contains(out, "alpha: INCOMPLETE: 1000 or more queued runs") || !strings.Contains(out, "1000 protected") {
		t.Errorf("exit %d\n%s", code, out)
	}
}

// A rate-limited cancel is not sent again after the wait: the run may be
// current by then.
func TestCancelIsSentOnce(t *testing.T) {
	f := org()
	f.status["POST alpha/actions/runs/2/cancel"] = 429
	_, out := sweep(t, f, "--cancel", "--repos", "alpha")
	if n := strings.Count(strings.Join(f.posts, " ")+" ", "runs/2/cancel "); n != 1 || !strings.Contains(out, "HTTP 429") {
		t.Errorf("sent %d times\n%s", n, out)
	}
}

func TestCancelIsBounded(t *testing.T) {
	f := org()
	var runs []string
	for i := 0; i < MaxCancels+3; i++ {
		runs = append(runs, run(1000+i, "push", "claude/x", "old"))
		f.routes[fmt.Sprintf("alpha/actions/runs/%d", 1000+i)] = runs[i]
	}
	f.routes["alpha/actions/runs?status=queued&per_page=100&page=1"] = `{"workflow_runs":[` + strings.Join(runs[:100], ",") + `]}`
	f.routes["alpha/actions/runs?status=queued&per_page=100&page=2"] = `{"workflow_runs":[` + strings.Join(runs[100:], ",") + `]}`
	_, out := sweep(t, f, "--cancel", "--repos", "alpha")
	if len(f.posts) != MaxCancels || !strings.Contains(out, "3 left for the next run") {
		t.Errorf("%d cancels\n%s", len(f.posts), out[max(0, len(out)-300):])
	}
}

func TestUsageAndFailures(t *testing.T) {
	for _, args := range [][]string{{"--x"}, {"--repos"}, {"--repos", " , "}} {
		if code, _ := sweep(t, org(), args...); code != 2 {
			t.Errorf("%v: exit %d, want 2", args, code)
		}
	}
	if code, out := sweep(t, org(), "--help"); code != 0 || !strings.Contains(out, "no conditional cancel") {
		t.Errorf("--help: exit %d\n%s", code, out)
	}
	if code, out := sweep(t, org(), "--repos", "nope"); code != 1 || strings.Contains(out, "nope") {
		t.Errorf("an unreadable repository: exit %d %s", code, out)
	}
	f := org()
	f.status["GET alpha/actions/runs?status=queued&per_page=100&page=1"] = 500
	delete(f.routes, "alpha/actions/runs?status=queued&per_page=100&page=1")
	f.routes["alpha/actions/runs?status=queued&per_page=100&page=1"] = "{"
	if code, out := sweep(t, f); code != 1 || !strings.Contains(out, "alpha: FAILED") || !strings.Contains(out, "private repository 1: ") {
		t.Errorf("one repository's failure does not stop the others: exit %d\n%s", code, out)
	}
}
