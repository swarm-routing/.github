// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

package canarywatch

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strconv"
	"strings"
	"testing"

	"github.com/swarm-routing/.github/internal/github"
)

type m = map[string]any

// fake is GitHub with one watched repository, ARA: its runs, newest first,
// the jobs of each, and its issues.
type fake struct {
	repos  []m
	runs   []m
	jobs   map[int][]m
	issues []m
	writes []string
	broken string // a path that answers 500
	stuck  bool   // an issue cannot be closed
	raced  bool   // somebody closes the open issues once they are listed
}

func (f *fake) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	if f.broken != "" && strings.HasPrefix(p, f.broken) {
		http.Error(w, "boom", http.StatusInternalServerError)
		return
	}
	var in m
	if b, _ := io.ReadAll(r.Body); len(b) > 0 {
		_ = json.Unmarshal(b, &in)
	}
	if r.Method != "GET" {
		f.writes = append(f.writes, r.Method+" "+p)
	}
	send := func(v any) { _ = json.NewEncoder(w).Encode(v) }
	const issues = "/repos/swarm-routing/ARA/issues"
	var id int
	switch {
	case p == "/orgs/swarm-routing/repos":
		send(f.repos)
	case strings.HasSuffix(p, "/actions/runs"), strings.HasSuffix(p, "/actions/workflows/ns3.yml/runs"):
		if q := r.URL.Query(); q.Get("branch") != "main" || q.Get("status") != "completed" {
			http.Error(w, "query", http.StatusBadRequest)
			return
		}
		if strings.Contains(p, "/ARA/") {
			send(m{"workflow_runs": f.runs})
		} else {
			send(m{"workflow_runs": []m{}})
		}
	case strings.HasSuffix(p, "/jobs"):
		_, _ = fmt.Sscanf(p, "/repos/swarm-routing/ARA/actions/runs/%d/jobs", &id)
		send(m{"total_count": len(f.jobs[id]), "jobs": f.jobs[id]})
	case p == issues && r.Method == "GET":
		open := []m{}
		for _, i := range f.issues {
			// a page is 100 issues, and ?since= is the oldest red run's time
			q := r.URL.Query()
			if q.Get("state") == "closed" && (q.Get("since") != "2026-12-28T10:33:00Z" || q.Get("creator") != bot || q.Has("labels")) {
				http.Error(w, "query", http.StatusBadRequest)
				return
			}
			if i["state"] == q.Get("state") {
				open = append(open, i)
			}
		}
		page, _ := strconv.Atoi(r.URL.Query().Get("page"))
		page = max(page, 1)
		send(open[min(100*(page-1), len(open)):min(100*page, len(open))])
		for _, i := range open {
			if f.raced {
				i["state"] = "closed"
			}
		}
	case p == issues:
		in["number"], in["state"], in["user"] = 7+len(f.issues), "open", m{"login": bot}
		f.issues = append(f.issues, in)
		send(in)
	case strings.HasSuffix(p, "/comments"):
		_, _ = fmt.Sscanf(p, issues+"/%d/comments", &id)
		f.issues[id-7]["comment"] = in["body"]
		send(m{})
	case f.stuck && in["state"] == "closed":
		http.Error(w, "boom", http.StatusInternalServerError)
	case strings.HasPrefix(p, issues+"/"):
		_, _ = fmt.Sscanf(p, issues+"/%d", &id)
		for k, v := range in {
			f.issues[id-7][k] = v
		}
		send(m{})
	default:
		http.NotFound(w, r)
	}
}

// add puts a run in front, with a canary leg of that conclusion ("" for a run
// without one) whose build step ended as build.
func (f *fake) add(id int, event, conclusion, build string) {
	f.runs = append([]m{{
		"id": id, "path": ".github/workflows/ns3.yml", "event": event, "conclusion": "success",
		"head_sha": fmt.Sprintf("%040d", id), "created_at": "2026-12-28T10:33:00Z",
		"referenced_workflows": []m{{"path": called + "abc"}},
	}}, f.runs...)
	jobs := []m{{"name": "ci / ns-latest debug", "conclusion": "success"}}
	if conclusion != "" {
		jobs = append(jobs, m{
			"name": "ci / ns-latest debug canary", "conclusion": conclusion, "html_url": fmt.Sprintf("https://x.example/%d", id),
			"steps": []m{{"name": "Check out dependencies", "conclusion": "success"}, {"name": buildStep, "conclusion": build}},
		})
	}
	f.jobs[id] = jobs
}

// twin is a second canary leg in the run, "" for none.
func (f *fake) twin(id int, conclusion string) {
	if conclusion != "" {
		f.jobs[id] = append(f.jobs[id], m{
			"name": "ci / ns-3.49 debug canary", "conclusion": conclusion,
			"steps": []m{{"name": buildStep, "conclusion": conclusion}},
		})
	}
}

// ticketOf is an open issue whose body records a failure in that run.
func ticketOf(number, run int, login string) m {
	return m{
		"number": number, "title": Title, "state": "open", "user": m{"login": login},
		"body": fmt.Sprintf(`<!-- canary-watch [{"leg":"ns3.yml: ci / ns-latest debug canary","run":%d}] -->`, run),
	}
}

func ara() *fake {
	return &fake{
		repos: []m{
			{"name": "ARA", "default_branch": "main"},
			{"name": "docs", "default_branch": "main"},
			{"name": "old", "default_branch": "main", "archived": true},
			{"name": "secret", "default_branch": "main", "private": true},
		},
		jobs: map[int][]m{},
	}
}

// watch runs the tool on every repository and returns its output and the writes.
func watch(t *testing.T, f *fake, dry bool) (string, []string, error) {
	t.Helper()
	srv := httptest.NewServer(f)
	defer srv.Close()
	f.writes = nil
	var out bytes.Buffer
	err := Run(github.Client{API: srv.URL, Token: "t", HTTP: srv.Client()}, nil, dry, &out)
	return out.String(), f.writes, err
}

func want(t *testing.T, f *fake, line string, writes int) {
	t.Helper()
	out, did, err := watch(t, f, false)
	if err != nil || !strings.Contains(out, line) || len(did) != writes {
		t.Fatalf("want %q and %d writes, got %q (err %v):\n%s", line, writes, did, err, out)
	}
}

func TestRedThenGreen(t *testing.T) {
	f := ara()
	f.add(10, "push", "success", "success")
	want(t, f, "ARA: ns3.yml: ci / ns-latest debug canary green in run 10\n", 0)

	f.add(11, "push", "failure", "failure")
	if out, did, err := watch(t, f, true); err != nil || len(did) != 0 || !strings.Contains(out, "dry run: would open") {
		t.Fatalf("dry run wrote %q (err %v):\n%s", did, err, out)
	}
	want(t, f, "ARA: ns3.yml: ci / ns-latest debug canary RED in run 11 (Build + test); opened #7\n", 1)
	i := f.issues[0]
	if i["title"] != Title || !reflect.DeepEqual(i["labels"], []any{"bug", "ns3", "ci", "priority:P2"}) ||
		!strings.Contains(i["body"].(string), "`ns3.yml: ci / ns-latest debug canary` | [11](https://x.example/11)") {
		t.Fatalf("the ticket: %v", i)
	}
	want(t, f, "#7 open, unchanged", 0)

	// none of these is a verdict, so the red run 11 stays the newest one
	f.add(12, "push", "cancelled", "cancelled")
	f.add(13, "push", "success", "skipped") // docs-only: green, nothing built
	f.add(14, "pull_request", "success", "success")
	want(t, f, "RED in run 11 (Build + test); #7 open, unchanged", 0)

	f.add(15, "schedule", "timed_out", "timed_out")
	want(t, f, "RED in run 15 (Build + test); updated #7", 1)
	if len(f.issues) != 1 {
		t.Fatalf("a second ticket: %v", f.issues)
	}

	// a re-run of the red run turns it green: that is no later run
	f.add(15, "schedule", "success", "success")
	f.runs = append(f.runs[:1], f.runs[2:]...)
	want(t, f, "green in run 15; #7 open, unchanged", 0)

	f.add(16, "schedule", "success", "success")
	if out, did, err := watch(t, f, true); err != nil || len(did) != 0 || !strings.Contains(out, "dry run: would close #7") {
		t.Fatalf("dry run wrote %q (err %v):\n%s", did, err, out)
	}
	want(t, f, "green in run 16; closed #7", 2)
	if i["state"] != "closed" || !strings.Contains(i["comment"].(string), "https://x.example/16") {
		t.Fatalf("not closed with the run: %v", i)
	}
	want(t, f, "ARA: ns3.yml: ci / ns-latest debug canary green in run 16\na private repository, skipped\ncanary-watch: 1 canaries, 0 red, 0 unreadable\n", 0)
}

// Each sequence ends with the ticket open: nothing in it is the failed leg's
// own green in a later run (review of #1477).
func TestStaysOpen(t *testing.T) {
	// a re-run that turns the newest failure into no verdict, then into a green
	f := ara()
	f.add(10, "push", "failure", "failure")
	f.add(20, "push", "failure", "failure")
	want(t, f, "RED in run 20 (Build + test); opened #7", 1)
	f.jobs[20][1]["conclusion"] = "cancelled"
	want(t, f, "RED in run 10 (Build + test); #7 open, unchanged", 0)
	f.jobs[20][1]["conclusion"] = "success"
	f.jobs[20][1]["steps"] = []m{{"name": buildStep, "conclusion": "success"}}
	want(t, f, "green in run 20; #7 open, unchanged", 0)
}

func TestTwoCanaries(t *testing.T) {
	const second = "ns3.yml: ci / ns-3.49 debug canary"
	f := ara()
	f.add(11, "push", "failure", "failure")
	f.twin(11, "failure")
	want(t, f, "opened #7", 1)
	f.add(12, "push", "success", "success")
	f.twin(12, "cancelled")
	want(t, f, second+" RED in run 11 (Build + test); ns3.yml: ci / ns-latest debug canary green in run 12; updated #7", 1)
	if b := f.issues[0]["body"].(string); !strings.Contains(b, second) || strings.Contains(b, "ns-latest") {
		t.Fatalf("the record keeps the wrong canary:\n%s", b)
	}
	// the failed one's run ages out: no verdict is no green
	f.runs = f.runs[:1]
	want(t, f, "green in run 12; ns3.yml: a canary without a verdict in its recent runs; #7 open, unchanged", 0)
	f.add(13, "push", "success", "success")
	want(t, f, "green in run 13; ns3.yml: a canary without a verdict in its recent runs; #7 open, unchanged", 0)
	f.add(14, "push", "success", "success")
	f.twin(14, "success")
	want(t, f, "closed #7", 2)
	if c := f.issues[0]["comment"].(string); !strings.Contains(c, second) || strings.Contains(c, "ns-latest") {
		t.Fatalf("the comment names the wrong canary:\n%s", c)
	}
}

func TestNoLeg(t *testing.T) {
	// a run that failed before its matrix was made does not hide the red one
	f := ara()
	f.add(11, "push", "failure", "failure")
	f.add(12, "push", "", "")
	f.runs[0]["conclusion"] = "failure"
	want(t, f, "RED in run 11 (Build + test); opened #7", 1)
	// nor does one that passed without it
	f.add(13, "push", "", "")
	want(t, f, "RED in run 11 (Build + test); #7 open, unchanged", 0)
	// a run that did not call the ns-3 CI is not read
	f.add(14, "push", "success", "success")
	f.runs[0]["referenced_workflows"] = []m{}
	want(t, f, "RED in run 11 (Build + test); #7 open, unchanged", 0)

	// a second canary that only the older run has
	f = ara()
	f.add(11, "push", "success", "success")
	f.twin(11, "failure")
	f.add(12, "push", "success", "success")
	want(t, f, "ci / ns-3.49 debug canary RED in run 11 (Build + test); ns3.yml: ci / ns-latest debug canary green in run 12; opened #7", 1)
}

// A ticket closed by hand stays closed for the failures it records, also while
// another canary has an open one.
func TestClosedByHand(t *testing.T) {
	f := ara()
	f.add(11, "push", "failure", "failure")
	want(t, f, "opened #7", 1)
	f.issues[0]["state"] = "closed"
	want(t, f, "RED in run 11 (Build + test); a failure that a closed ticket records opens none\n", 0)
	f.add(12, "push", "", "")
	f.twin(12, "failure")
	want(t, f, "opened #8", 1)
	want(t, f, "#8 open, unchanged", 0)
	if b := f.issues[1]["body"].(string); strings.Contains(b, "ns-latest") {
		t.Fatalf("the closed one is back:\n%s", b)
	}
	f.add(13, "push", "failure", "failure")
	want(t, f, "updated #8", 1)

	// closed while a new failure is being written: that one is still to be seen
	f.add(14, "push", "failure", "failure")
	f.raced = true
	want(t, f, "updated #8", 1)
	if f.issues[1]["state"] != "open" {
		t.Fatal("a new failure in a closed ticket")
	}
	// one canary recovers: what is left was on the ticket when it was closed
	f.add(15, "push", "success", "success")
	want(t, f, "updated #8", 1)
	if f.issues[1]["state"] != "closed" {
		t.Fatal("a recovery opened the ticket again")
	}

	// found behind a page of others, and without its labels
	f = ara()
	f.add(11, "push", "failure", "failure")
	for n := 0; n < 100; n++ {
		f.issues = append(f.issues, m{"number": 7 + n, "state": "closed", "user": m{"login": bot}, "body": ""})
	}
	last := ticketOf(107, 11, bot)
	last["state"] = "closed"
	f.issues = append(f.issues, last)
	want(t, f, "a failure that a closed ticket records opens none\n", 0)
	// more of them than the cap: an error, not a failure that nobody closed
	for n := 0; n < 1000; n++ {
		f.issues = append(f.issues, last)
	}
	if out, did, err := watch(t, f, false); err == nil || len(did) != 0 || !strings.Contains(out, "more than 10 pages") {
		t.Fatalf("writes %q, err %v:\n%s", did, err, out)
	}
}

// The comment comes before the close, so a ticket is never closed without its
// reason; a close that fails is an error and is tried again.
func TestCloseFails(t *testing.T) {
	f := ara()
	f.add(11, "push", "failure", "failure")
	want(t, f, "opened #7", 1)
	f.add(12, "push", "success", "success")
	f.stuck = true
	if out, _, err := watch(t, f, false); err == nil || !strings.Contains(out, "1 unreadable") || f.issues[0]["state"] != "open" {
		t.Fatalf("err %v:\n%s", err, out)
	}
	f.stuck = false
	want(t, f, "closed #7", 2)
}

func TestNoVerdict(t *testing.T) {
	f := ara()
	f.add(1, "push", "cancelled", "")
	want(t, f, "ARA: ns3.yml: a canary without a verdict in its recent runs\n", 0)
	// a ticket stays while nothing says that the canary is green
	f.issues = []m{ticketOf(7, 1, bot)}
	want(t, f, "in its recent runs; updated #7\n", 1)
	want(t, f, "in its recent runs; #7 open, unchanged\n", 0)

	// a caller without a canary; a person's issue, with a copied marker too, and
	// a pull request are no ticket and stay as they are
	f = ara()
	f.add(1, "push", "", "")
	want(t, f, "canary-watch: 0 canaries, 0 red, 0 unreadable\n", 0)
	f.add(2, "push", "success", "success")
	pr := ticketOf(8, 1, bot)
	pr["pull_request"] = m{}
	f.issues = []m{ticketOf(7, 1, "somebody"), pr}
	want(t, f, "green in run 2\n", 0)
	f.add(3, "push", "failure", "skipped")
	want(t, f, "RED in run 3 (step not named); opened #9", 1)
}

func TestUnreadable(t *testing.T) {
	f := ara()
	f.add(1, "push", "success", "success")
	f.issues = []m{ticketOf(7, 1, bot)}
	for _, broken := range []string{"/repos/swarm-routing/ARA/actions/runs", "/repos/swarm-routing/ARA/actions/runs/1/jobs", "/repos/swarm-routing/ARA/issues"} {
		f.broken = broken
		out, did, err := watch(t, f, false)
		if err == nil || len(did) != 0 || !strings.Contains(out, "ARA: error: ") || !strings.Contains(out, "1 unreadable") {
			t.Errorf("%s broken: writes %q, err %v:\n%s", broken, did, err, out)
		}
		if strings.Contains(out, "secret") {
			t.Errorf("a private repository named:\n%s", out)
		}
	}
}

// A record the bot can no longer read is an error, not a second ticket.
func TestBrokenRecord(t *testing.T) {
	f := ara()
	f.add(1, "push", "failure", "failure")
	f.issues = []m{ticketOf(7, 1, bot)}
	for _, broken := range []string{"<!-- canary-watch [oops] -->", "<!-- canary-watch [oops -->", "<!-- canary-watch [\n-->",
		"<!-- canary-watch null -->", "<!-- canary-watch [] -->",
		"<!-- canary-watch [{}] -->", `<!-- canary-watch [{"leg":"a"}] -->`, `<!-- canary-watch [{"run":1}] -->`} {
		for _, state := range []string{"open", "closed"} {
			f.issues[0]["body"], f.issues[0]["state"] = broken, state
			if out, did, err := watch(t, f, false); err == nil || len(did) != 0 || !strings.Contains(out, "#7: its record cannot be read") {
				t.Fatalf("%s %q: writes %q, err %v:\n%s", state, broken, did, err, out)
			}
		}
	}
}

func TestMain_(t *testing.T) {
	f := ara()
	f.add(1, "push", "failure", "failure")
	srv := httptest.NewServer(f)
	defer srv.Close()
	none := func(string) string { return "" }
	var out, errb bytes.Buffer
	if rc := Main([]string{"--nope"}, none, srv.Client(), srv.URL, &out, &errb); rc != 2 {
		t.Errorf("unknown flag: rc %d", rc)
	}
	if rc := Main(nil, none, srv.Client(), srv.URL, &out, &errb); rc != 0 || len(f.writes) != 0 ||
		!strings.Contains(out.String(), "no GH_TOKEN: dry run") || !strings.Contains(out.String(), "would open") {
		t.Errorf("no token: rc %d, writes %q\n%s%s", rc, f.writes, out.String(), errb.String())
	}
	if rc := Main([]string{"--repos", "a/b"}, none, srv.Client(), srv.URL, &out, &errb); rc != 1 {
		t.Errorf("a bad name: rc %d", rc)
	}
	// a name that cannot be read may be a private repository's
	out.Reset()
	errb.Reset()
	if rc := Main([]string{"--repos", "secret"}, none, srv.Client(), srv.URL, &out, &errb); rc != 1 ||
		strings.Contains(out.String()+errb.String(), "secret") || !strings.Contains(out.String(), "(HTTP 404)\ncanary-watch: 0 canaries, 0 red, 1 unreadable\n") {
		t.Errorf("an unreadable name: rc %d\n%s%s", rc, out.String(), errb.String())
	}
}
