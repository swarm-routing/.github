// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Package canarywatch makes a red dependency canary visible (#1471).
// reusable-ns3-ci.yml's `ns-<version> debug canary` leg builds a caller on its
// dependencies' `main` (#411). It never fails the run, so a red one was seen by
// nobody.
//
// For every public org repository it finds the workflows that call
// reusable-ns3-ci.yml in the default branch's recent runs, and reads for each
// canary leg, by its name, the newest run in which it says something: the leg
// failed, or its `Build + test` step passed. A cancelled leg, a leg that did not
// start and one that is green with nothing built say nothing.
//
// One issue in that repository records the legs that failed, each with its run.
// A leg leaves the record by its own green in a later run only: not by a re-run
// of the failed run, another leg's green or its silence. The issue closes when
// the record is empty. Closing it by hand accepts the failures it records: only
// a later run's opens a new one.
package canarywatch

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"path"
	"regexp"
	"slices"
	"sort"
	"strings"

	"github.com/swarm-routing/.github/internal/github"
)

const (
	// Org is the organization whose repositories are watched.
	Org = "swarm-routing"
	// Title is the ticket's title, the same in every repository.
	Title = "[canary] the ns-3 CI fails on the dependencies' main"
	// called is the reusable workflow with the canary leg, up to its ref.
	called = Org + "/.github/.github/workflows/reusable-ns3-ci.yml@"
	// buildStep is the leg's step that proves the module built and its tests ran.
	buildStep = "Build + test"
	// bot opens the tickets; an issue of anybody else is never one.
	bot = "swarm-routing-bot[bot]"
	// lookBack is how many runs of a workflow are read for one that says something.
	lookBack = 20
	maxPages = 10
)

// Labels are the ticket's labels (CONTRIBUTING "Issues").
var Labels = []string{"bug", "ns3", "ci", "priority:P2"}

var (
	repoName = regexp.MustCompile(`^[A-Za-z0-9_.-]+$`)
	canary   = regexp.MustCompile(`(^|/ )ns-\S+ debug canary$`)
	marker   = regexp.MustCompile(`(?m)<!-- canary-watch (.*?)(?: -->|$)`)
)

type repo struct {
	Name     string `json:"name"`
	Private  bool   `json:"private"`
	Archived bool   `json:"archived"`
	Fork     bool   `json:"fork"`
	Default  string `json:"default_branch"`
}

type run struct {
	ID         int64  `json:"id"`
	Path       string `json:"path"`
	Event      string `json:"event"`
	SHA        string `json:"head_sha"`
	Conclusion string `json:"conclusion"`
	Created    string `json:"created_at"`
	URL        string `json:"html_url"`
	Referenced []struct {
		Path string `json:"path"`
	} `json:"referenced_workflows"`
}

// calls says whether the run called reusable-ns3-ci.yml.
func (x run) calls() bool {
	for _, ref := range x.Referenced {
		if strings.HasPrefix(ref.Path, called) {
			return true
		}
	}
	return false
}

type job struct {
	Name       string `json:"name"`
	Conclusion string `json:"conclusion"`
	URL        string `json:"html_url"`
	Steps      []struct {
		Name       string `json:"name"`
		Conclusion string `json:"conclusion"`
	} `json:"steps"`
}

type issue struct {
	Number int    `json:"number"`
	Body   string `json:"body"`
	User   struct {
		Login string `json:"login"`
	} `json:"user"`
	PR json.RawMessage `json:"pull_request"`
}

// leg is a canary leg that says something, and its run.
type leg struct {
	run run
	job job
	red bool
}

// name identifies the leg from run to run: workflow file and job.
func (l leg) name() string { return path.Base(l.run.Path) + ": " + l.job.Name }

// failure is a leg's last known failure, as the ticket records it.
type failure struct {
	Leg     string `json:"leg"`
	Run     int64  `json:"run"`
	URL     string `json:"url"`
	Created string `json:"created"`
	SHA     string `json:"sha"`
	Step    string `json:"step"`
}

// step is the leg's first failed step.
func (l leg) step() string {
	for _, s := range l.job.Steps {
		if s.Conclusion == "failure" || s.Conclusion == "timed_out" {
			return s.Name
		}
	}
	return "step not named"
}

type watcher struct {
	c   github.Client
	dry bool
}

func (w watcher) get(p string, into any) error {
	data, err := w.c.Do("GET", p, nil)
	if err != nil {
		return err
	}
	if err := json.Unmarshal(data, into); err != nil {
		return fmt.Errorf("GET %s: %v", p, err)
	}
	return nil
}

// repos are the public repositories, or the named ones that can be read; failed
// counts the others.
func (w watcher) repos(names []string, log io.Writer) (out []repo, failed int, err error) {
	if len(names) == 0 {
		out, err = github.List[repo](w.c, "orgs/"+Org+"/repos?type=public&sort=full_name", maxPages)
		return out, 0, err
	}
	for _, n := range names {
		if !repoName.MatchString(n) {
			return nil, 0, fmt.Errorf("%q is not a repository name", n)
		}
		var r repo
		if err := w.get("repos/"+Org+"/"+n, &r); err != nil {
			// without its name: it may be a private repository's, the log is public
			fmt.Fprintf(log, "a named repository: error: not readable (HTTP %d)\n", github.Status(err))
			failed++
			continue
		}
		out = append(out, r)
	}
	return out, failed, nil
}

// runs lists a page of the default branch's completed runs, newest first,
// without a pull request's (a fork's branch may have the same name).
func (w watcher) runs(r repo, from string, n int) ([]run, error) {
	var got struct {
		Runs []run `json:"workflow_runs"`
	}
	p := fmt.Sprintf("repos/%s/%s/actions/%sruns?branch=%s&status=completed&per_page=%d",
		Org, r.Name, from, url.QueryEscape(r.Default), n)
	if err := w.get(p, &got); err != nil {
		return nil, err
	}
	var out []run
	for _, x := range got.Runs {
		if x.Event == "push" || x.Event == "schedule" || x.Event == "workflow_dispatch" {
			out = append(out, x)
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].ID > out[j].ID })
	return out, nil
}

// callers are the workflow files whose recent runs called reusable-ns3-ci.yml.
func (w watcher) callers(r repo) ([]string, error) {
	recent, err := w.runs(r, "", 100)
	if err != nil {
		return nil, err
	}
	seen := map[string]bool{}
	var out []string
	for _, x := range recent {
		if f := path.Base(x.Path); x.calls() && !seen[f] {
			seen[f] = true
			out = append(out, f)
		}
	}
	sort.Strings(out)
	return out, nil
}

// newest is, for each canary leg of the workflow, the newest run in which it says
// something; has says whether a leg was seen at all, silent whether one of them
// said nothing. It reads all lookBack runs: a leg that the newer ones lack may
// have failed in an older one.
func (w watcher) newest(r repo, file string) (found []leg, has, silent bool, err error) {
	runs, err := w.runs(r, "workflows/"+url.PathEscape(file)+"/", lookBack)
	if err != nil {
		return nil, false, false, err
	}
	said := map[string]bool{} // by job name; false: seen, no verdict yet
	for _, x := range runs {
		if !x.calls() {
			continue
		}
		var got struct {
			Total int   `json:"total_count"`
			Jobs  []job `json:"jobs"`
		}
		if err := w.get(fmt.Sprintf("repos/%s/%s/actions/runs/%d/jobs?per_page=100", Org, r.Name, x.ID), &got); err != nil {
			return nil, false, false, err
		}
		if got.Total > len(got.Jobs) {
			return nil, false, false, fmt.Errorf("run %d has %d jobs, more than one page", x.ID, got.Total)
		}
		for _, j := range got.Jobs {
			if !canary.MatchString(j.Name) || said[j.Name] {
				continue
			}
			verdict := j.Conclusion == "failure" || j.Conclusion == "timed_out"
			red := verdict
			for _, s := range j.Steps {
				verdict = verdict || j.Conclusion == "success" && s.Name == buildStep && s.Conclusion == "success"
			}
			said[j.Name] = verdict
			if verdict {
				found = append(found, leg{x, j, red})
			}
		}
	}
	for _, verdict := range said {
		silent = silent || !verdict
	}
	sort.Slice(found, func(i, j int) bool { return found[i].name() < found[j].name() })
	return found, len(said) > 0, silent, nil
}

func short(sha string) string { return sha[:min(len(sha), 7)] }

// body is the ticket of the recorded failures; its marker is that record.
func body(failed []failure) (string, error) {
	record, err := json.Marshal(failed) // escapes `>`, so nothing in it ends the comment
	if err != nil {
		return "", err
	}
	var b strings.Builder
	b.WriteString("The dependency canary of the ns-3 CI fails: this repository's `main` does not build, or its tests " +
		"do not pass, on the `main` of the repositories it depends on (`canary-dependencies`). The canary blocks " +
		"nothing, so the run itself may be green. The next release of a dependency brings this failure here.\n\n" +
		"| Canary | Run | Commit | Failed step |\n|---|---|---|---|\n")
	for _, f := range failed {
		fmt.Fprintf(&b, "| `%s` | [%d](%s), %s | %s | %s |\n", f.Leg, f.Run, f.URL, f.Created, short(f.SHA),
			strings.ReplaceAll(f.Step, "|", `\|`))
	}
	b.WriteString("\n## What to do\n\n" +
		"1. Read the job's log. The fault is here, in a dependency's `main`, or in the runner (a failed download).\n" +
		"2. Fix it where it is; a dependency's fault gets its ticket there, linked here.\n" +
		"3. Nothing else: the canary runs on every push, on its schedule and on dispatch. This issue closes when each " +
		"canary above is green in a later run; a re-run of the run above does not count.\n" +
		"4. A canary above that no longer exists never turns green. Close this issue by hand once only such canaries " +
		"are left: a closed issue tracks none of its failures, and only a later run's failure opens a new one.\n\n" +
		"Opened by org-bot's `canary-watch` (swarm-routing/.github `cmd/canary-watch`, " +
		"swarm-routing/.github#1471), which rewrites this text when a canary fails again or recovers.\n")
	fmt.Fprintf(&b, "\n<!-- canary-watch %s -->\n", record)
	return b.String(), nil
}

// merge brings the recorded failures up to the legs' newest verdicts: a failure
// never moves back to an older run, and only its own leg's green in a later run
// removes it. again lists the legs that removed one.
func merge(was []failure, now []leg) (failed []failure, again []leg) {
	at := map[string]failure{}
	for _, f := range was {
		at[f.Leg] = f
	}
	for _, l := range now {
		f, ok := at[l.name()]
		switch {
		case l.red && l.run.ID >= f.Run:
			at[l.name()] = failure{l.name(), l.run.ID, l.job.URL, l.run.Created, l.run.SHA, l.step()}
		case !l.red && ok && l.run.ID > f.Run:
			delete(at, l.name())
			again = append(again, l)
		}
	}
	for _, f := range at {
		failed = append(failed, f)
	}
	sort.Slice(failed, func(i, j int) bool { return failed[i].Leg < failed[j].Leg })
	return failed, again
}

// record reads the failures an issue records; ok is false when it is no ticket.
// The bot's own issue with a marker is one: a marker anybody else wrote proves
// nothing.
func (i issue) record() (was []failure, ok bool, err error) {
	m := marker.FindStringSubmatch(i.Body)
	if len(i.PR) > 0 || i.User.Login != bot || m == nil {
		return nil, false, nil
	}
	if err := json.Unmarshal([]byte(m[1]), &was); err != nil {
		return nil, true, fmt.Errorf("#%d: its record cannot be read: %v", i.Number, err)
	}
	if len(was) == 0 { // `null` or `[]`: a ticket always records a failure
		return nil, true, fmt.Errorf("#%d: its record cannot be read: it has no failure", i.Number)
	}
	for _, f := range was {
		if f.Leg == "" || f.Run <= 0 { // no green could ever remove it
			return nil, true, fmt.Errorf("#%d: its record cannot be read: a failure without a leg or a run", i.Number)
		}
	}
	return was, true, nil
}

// fresh drops the red legs whose failure a closed ticket already records:
// somebody closed it knowing that run. Such a ticket changed after the run was
// made, so the listing starts at the oldest red run.
func (w watcher) fresh(r repo, now []leg) ([]leg, error) {
	since := ""
	for _, l := range now {
		if l.red && (since == "" || l.run.Created < since) {
			since = l.run.Created
		}
	}
	closed, err := github.List[issue](w.c, "repos/"+Org+"/"+r.Name+"/issues?state=closed&creator="+
		url.QueryEscape(bot)+"&since="+url.QueryEscape(since), maxPages)
	if err != nil {
		return nil, err
	}
	known := map[string]int64{}
	for _, i := range closed {
		was, _, err := i.record()
		if err != nil {
			return nil, err
		}
		for _, f := range was {
			known[f.Leg] = max(known[f.Leg], f.Run)
		}
	}
	var out []leg
	for _, l := range now {
		if !l.red || l.run.ID > known[l.name()] {
			out = append(out, l)
		}
	}
	return out, nil
}

// ticket is the repository's open ticket and the failures it records, nil when
// there is none.
func (w watcher) ticket(r repo) (*issue, []failure, error) {
	all, err := github.List[issue](w.c, "repos/"+Org+"/"+r.Name+"/issues?state=open", maxPages)
	if err != nil {
		return nil, nil, err
	}
	for _, i := range all {
		if was, ok, err := i.record(); err != nil {
			return nil, nil, err
		} else if ok {
			return &i, was, nil
		}
	}
	return nil, nil, nil
}

// keep opens the ticket or updates it; fresh says that it gets a failure which
// it did not record.
func (w watcher) keep(r repo, have *issue, text string, fresh bool) (string, error) {
	base := "repos/" + Org + "/" + r.Name + "/issues"
	switch {
	case have == nil && w.dry:
		return "dry run: would open a ticket", nil
	case have == nil:
		data, err := w.c.Do("POST", base, map[string]any{"title": Title, "body": text, "labels": Labels})
		if err != nil {
			return "", err
		}
		var got issue
		err = json.Unmarshal(data, &got)
		return fmt.Sprintf("opened #%d", got.Number), err
	case strings.TrimSpace(strings.ReplaceAll(have.Body, "\r\n", "\n")) == strings.TrimSpace(text):
		return fmt.Sprintf("#%d open, unchanged", have.Number), nil
	case w.dry:
		return fmt.Sprintf("dry run: would update #%d", have.Number), nil
	}
	change := map[string]any{"body": text}
	if fresh {
		// open again if somebody closed it since it was read: a closed ticket
		// accepts the failures it records, and nobody has seen this one
		change["state"] = "open"
	}
	_, err := w.c.Do("PATCH", fmt.Sprintf("%s/%d", base, have.Number), change)
	return fmt.Sprintf("updated #%d", have.Number), err
}

// settle closes the ticket: each canary it recorded is green in a later run.
func (w watcher) settle(r repo, have *issue, again []leg) (string, error) {
	if w.dry {
		return fmt.Sprintf("dry run: would close #%d", have.Number), nil
	}
	msg := "The canary is green again:\n"
	for _, l := range again {
		msg += fmt.Sprintf("- `%s`: [%d](%s) at %s, %s\n", l.name(), l.run.ID, l.job.URL, short(l.run.SHA), l.run.Created)
	}
	at := fmt.Sprintf("repos/%s/%s/issues/%d", Org, r.Name, have.Number)
	msg += "\n---\n_Generated by org-bot's `canary-watch` (swarm-routing/.github#1471)_"
	if _, err := w.c.Do("POST", at+"/comments", map[string]any{"body": msg}); err != nil {
		return "", err
	}
	_, err := w.c.Do("PATCH", at, map[string]any{"state": "closed", "state_reason": "completed"})
	return fmt.Sprintf("closed #%d", have.Number), err
}

// check watches one repository: what its canary says, and what was done; ""
// when it has no canary.
func (w watcher) check(r repo) (line string, red bool, err error) {
	files, err := w.callers(r)
	if err != nil {
		return "", false, err
	}
	var now []leg
	var said []string
	for _, f := range files {
		found, has, silent, err := w.newest(r, f)
		if err != nil {
			return "", false, fmt.Errorf("%s: %w", f, err)
		}
		if !has {
			continue
		}
		for _, l := range found {
			if l.red {
				red = true
				said = append(said, fmt.Sprintf("%s RED in run %d (%s)", l.name(), l.run.ID, l.step()))
			} else {
				said = append(said, fmt.Sprintf("%s green in run %d", l.name(), l.run.ID))
			}
		}
		if silent {
			said = append(said, f+": a canary without a verdict in its recent runs")
		}
		now = append(now, found...)
	}
	if len(said) == 0 {
		return "", false, nil
	}
	have, was, err := w.ticket(r)
	if err != nil {
		return "", red, err
	}
	if red {
		n := len(now)
		if now, err = w.fresh(r, now); err != nil {
			return "", red, err
		}
		if len(now) < n {
			said = append(said, "a failure that a closed ticket records opens none")
		}
	}
	failed, again := merge(was, now)
	act := ""
	if len(failed) > 0 {
		text, err := body(failed)
		if err != nil {
			return "", red, err
		}
		fresh := slices.ContainsFunc(failed, func(f failure) bool {
			return !slices.ContainsFunc(was, func(o failure) bool { return o.Leg == f.Leg && o.Run == f.Run })
		})
		act, err = w.keep(r, have, text, fresh)
		if err != nil {
			return "", red, err
		}
	} else if have != nil {
		if act, err = w.settle(r, have, again); err != nil {
			return "", red, err
		}
	}
	if act != "" {
		said = append(said, act)
	}
	return strings.Join(said, "; "), red, nil
}

// Run watches every public repository, or the named ones; one line for each
// with a canary. An unreadable repository is an error, never a green canary.
func Run(c github.Client, names []string, dry bool, out io.Writer) error {
	w := watcher{c, dry}
	repos, failed, err := w.repos(names, out)
	if err != nil {
		return err
	}
	checked, reds := 0, 0
	for _, r := range repos {
		if r.Private { // the log is public
			fmt.Fprintln(out, "a private repository, skipped")
			continue
		}
		if r.Archived || r.Fork {
			continue
		}
		line, red, err := w.check(r)
		if err != nil {
			fmt.Fprintf(out, "%s: error: %v\n", r.Name, err)
			failed++
			continue
		}
		if line == "" {
			continue
		}
		checked++
		if red {
			reds++
		}
		fmt.Fprintf(out, "%s: %s\n", r.Name, line)
	}
	fmt.Fprintf(out, "canary-watch: %d canaries, %d red, %d unreadable\n", checked, reds, failed)
	if failed > 0 {
		return errors.New("a repository could not be checked")
	}
	return nil
}

const usage = `usage: canary-watch [--dry-run] [--repos A,B]
Without --dry-run GH_TOKEN must be the org App's (` + bot + `): a ticket of another account is not found again.`

// Main is the command. GH_TOKEN: Actions read and Issues write on the watched
// repositories; no token is a dry run.
func Main(args []string, getenv func(string) string, client *http.Client, api string, stdout, stderr io.Writer) int {
	dry := false
	var names []string
	for i := 0; i < len(args); i++ {
		switch a := args[i]; {
		case a == "--dry-run":
			dry = true
		case a == "--repos" && i+1 < len(args):
			i++
			names = strings.FieldsFunc(args[i], func(c rune) bool { return c == ',' || c == ' ' })
		case a == "-h" || a == "--help":
			fmt.Fprintln(stdout, usage)
			return 0
		default:
			fmt.Fprintln(stderr, usage)
			return 2
		}
	}
	token := getenv("GH_TOKEN")
	if token == "" && !dry {
		fmt.Fprintln(stdout, "canary-watch: no GH_TOKEN: dry run")
		dry = true
	}
	c := github.Client{API: api, Token: token, UserAgent: "swarm-routing-canary-watch", HTTP: client}
	if err := Run(c, names, dry, stdout); err != nil {
		fmt.Fprintln(stderr, "canary-watch:", err)
		return 1
	}
	return 0
}
