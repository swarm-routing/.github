// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Package canarywatch makes a red dependency canary visible (#1471).
// reusable-ns3-ci.yml's `ns-<version> debug canary` leg builds a caller on its
// dependencies' `main` (#411). It never fails the run, so a red one was seen by
// nobody.
//
// For every public org repository it finds the workflows that call
// reusable-ns3-ci.yml in the default branch's recent runs, and reads the
// newest run whose canary leg says something: the leg failed, or its
// `Build + test` step passed. A cancelled leg, a leg still to run and a
// docs-only one, green with nothing built, say nothing. While that run is red,
// one issue in that repository stays open, updated in place. A later run's
// green leg closes it; a re-run of the red run does not.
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
	"sort"
	"strconv"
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
	// lookBack is how many runs of a workflow are read for one that says something.
	lookBack = 20
	maxPages = 10
)

// Labels are the ticket's labels (CONTRIBUTING "Issues").
var Labels = []string{"bug", "ns3", "ci", "priority:P2"}

var (
	repoName = regexp.MustCompile(`^[A-Za-z0-9_.-]+$`)
	canary   = regexp.MustCompile(`(^|/ )ns-\S+ debug canary$`)
	marker   = regexp.MustCompile(`<!-- canary-watch run=(\d+) -->`)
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
	Number int             `json:"number"`
	Title  string          `json:"title"`
	Body   string          `json:"body"`
	PR     json.RawMessage `json:"pull_request"`
}

// leg is a canary leg that says something, and its run.
type leg struct {
	run run
	job job
	red bool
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

func (w watcher) repos(names []string) ([]repo, error) {
	if len(names) == 0 {
		return github.List[repo](w.c, "orgs/"+Org+"/repos?type=public&sort=full_name", maxPages)
	}
	var out []repo
	for _, n := range names {
		if !repoName.MatchString(n) {
			return nil, fmt.Errorf("%q is not a repository name", n)
		}
		var r repo
		if err := w.get("repos/"+Org+"/"+n, &r); err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, nil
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
		for _, ref := range x.Referenced {
			if f := path.Base(x.Path); strings.HasPrefix(ref.Path, called) && !seen[f] {
				seen[f] = true
				out = append(out, f)
			}
		}
	}
	sort.Strings(out)
	return out, nil
}

// newest is the workflow's newest canary leg that says something, nil when it
// has no such leg in lookBack runs; has says whether it has a canary at all.
func (w watcher) newest(r repo, file string) (found *leg, has bool, err error) {
	runs, err := w.runs(r, "workflows/"+url.PathEscape(file)+"/", lookBack)
	if err != nil {
		return nil, false, err
	}
	for _, x := range runs {
		var got struct {
			Total int   `json:"total_count"`
			Jobs  []job `json:"jobs"`
		}
		if err := w.get(fmt.Sprintf("repos/%s/%s/actions/runs/%d/jobs?per_page=100", Org, r.Name, x.ID), &got); err != nil {
			return nil, false, err
		}
		if got.Total > len(got.Jobs) {
			return nil, false, fmt.Errorf("run %d has %d jobs, more than one page", x.ID, got.Total)
		}
		here := false
		var green *leg
		for _, j := range got.Jobs {
			if !canary.MatchString(j.Name) {
				continue
			}
			here, has = true, true
			switch j.Conclusion {
			case "failure", "timed_out":
				return &leg{x, j, true}, true, nil
			case "success":
				for _, s := range j.Steps {
					if s.Name == buildStep && s.Conclusion == "success" {
						green = &leg{x, j, false}
					}
				}
			}
		}
		if green != nil {
			return green, true, nil
		}
		// a cancelled run may have ended before its matrix was made; any
		// other run without the leg is a caller without a canary
		if !here && x.Conclusion != "cancelled" {
			return nil, has, nil
		}
	}
	return nil, has, nil
}

func short(sha string) string { return sha[:min(len(sha), 7)] }

// body is the ticket of a repository's red legs; its marker names the newest run.
func body(red []leg) string {
	var b strings.Builder
	last := int64(0)
	b.WriteString("The dependency canary of the ns-3 CI fails: this repository's `main` does not build, or its tests " +
		"do not pass, on the `main` of the repositories it depends on (`canary-dependencies`). The canary blocks " +
		"nothing, so the run itself may be green. The next release of a dependency brings this failure here.\n\n" +
		"| Workflow | Run | Commit | Failed step |\n|---|---|---|---|\n")
	for _, l := range red {
		last = max(last, l.run.ID)
		fmt.Fprintf(&b, "| `%s` | [%s](%s), %s | %s | %s |\n", path.Base(l.run.Path), l.job.Name, l.job.URL,
			l.run.Created, short(l.run.SHA), strings.ReplaceAll(l.step(), "|", `\|`))
	}
	b.WriteString("\n## What to do\n\n" +
		"1. Read the job's log. The fault is here, in a dependency's `main`, or in the runner (a failed download).\n" +
		"2. Fix it where it is; a dependency's fault gets its ticket there, linked here.\n" +
		"3. Nothing else: the canary runs on every push, on its schedule and on dispatch, and a green leg of a " +
		"later run closes this issue. A re-run of the run above does not.\n\n" +
		"Opened by org-bot's hourly `canary-watch` (swarm-routing/.github `cmd/canary-watch`, " +
		"swarm-routing/.github#1471), which updates this text when a newer run fails.\n")
	fmt.Fprintf(&b, "\n<!-- canary-watch run=%d -->\n", last)
	return b.String()
}

// open is the repository's open ticket, nil when there is none.
func (w watcher) open(r repo) (*issue, error) {
	all, err := github.List[issue](w.c, "repos/"+Org+"/"+r.Name+"/issues?state=open", maxPages)
	if err != nil {
		return nil, err
	}
	for _, i := range all {
		if len(i.PR) == 0 && i.Title == Title && marker.MatchString(i.Body) {
			return &i, nil
		}
	}
	return nil, nil
}

// keep opens the ticket or updates it.
func (w watcher) keep(r repo, have *issue, text string) (string, error) {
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
	_, err := w.c.Do("PATCH", fmt.Sprintf("%s/%d", base, have.Number), map[string]any{"body": text})
	return fmt.Sprintf("updated #%d", have.Number), err
}

// settle closes the ticket when every workflow's green leg is of a later run.
func (w watcher) settle(r repo, have *issue, green []leg) (string, error) {
	was, err := strconv.ParseInt(marker.FindStringSubmatch(have.Body)[1], 10, 64)
	if err != nil {
		return "", err
	}
	msg := "The canary is green again:\n"
	for _, l := range green {
		if l.run.ID <= was {
			return fmt.Sprintf("#%d stays open: the green leg is no later run's", have.Number), nil
		}
		msg += fmt.Sprintf("- `%s`: [%s](%s) at %s, %s\n", path.Base(l.run.Path), l.job.Name, l.job.URL, short(l.run.SHA), l.run.Created)
	}
	if w.dry {
		return fmt.Sprintf("dry run: would close #%d", have.Number), nil
	}
	at := fmt.Sprintf("repos/%s/%s/issues/%d", Org, r.Name, have.Number)
	msg += "\n---\n_Generated by org-bot's `canary-watch` (swarm-routing/.github#1471)_"
	if _, err := w.c.Do("POST", at+"/comments", map[string]any{"body": msg}); err != nil {
		return "", err
	}
	_, err = w.c.Do("PATCH", at, map[string]any{"state": "closed", "state_reason": "completed"})
	return fmt.Sprintf("closed #%d", have.Number), err
}

// check watches one repository: what its canary says, and what was done; ""
// when it has no canary.
func (w watcher) check(r repo) (line string, red bool, err error) {
	files, err := w.callers(r)
	if err != nil {
		return "", false, err
	}
	var reds, greens []leg
	var said []string
	silent := false
	for _, f := range files {
		l, has, err := w.newest(r, f)
		switch {
		case err != nil:
			return "", false, fmt.Errorf("%s: %w", f, err)
		case !has:
			continue
		case l == nil:
			silent = true
			said = append(said, f+" no verdict in its recent runs")
		case l.red:
			reds = append(reds, *l)
			said = append(said, fmt.Sprintf("%s RED in run %d (%s)", f, l.run.ID, l.step()))
		default:
			greens = append(greens, *l)
			said = append(said, fmt.Sprintf("%s green in run %d", f, l.run.ID))
		}
	}
	if len(said) == 0 {
		return "", false, nil
	}
	have, err := w.open(r)
	if err != nil {
		return "", false, err
	}
	act := ""
	switch {
	case len(reds) > 0:
		act, err = w.keep(r, have, body(reds))
	case have != nil && silent:
		act = fmt.Sprintf("#%d stays open", have.Number)
	case have != nil:
		act, err = w.settle(r, have, greens)
	}
	if err != nil {
		return "", len(reds) > 0, err
	}
	if act != "" {
		said = append(said, act)
	}
	return strings.Join(said, "; "), len(reds) > 0, nil
}

// Run watches every public repository, or the named ones; one line for each
// with a canary. An unreadable repository is an error, never a green canary.
func Run(c github.Client, names []string, dry bool, out io.Writer) error {
	w := watcher{c, dry}
	repos, err := w.repos(names)
	if err != nil {
		return err
	}
	checked, reds, failed := 0, 0, 0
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

const usage = "usage: canary-watch [--dry-run] [--repos A,B]"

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
