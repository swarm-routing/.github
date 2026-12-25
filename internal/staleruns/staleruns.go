// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Package staleruns lists the org's unfinished workflow runs and says which
// are stale (#506):
//
//   - superseded: the run's commit is no longer its branch's (or PR's) head;
//   - branch gone: its branch was deleted, and the run is older than its PR's
//     closing (a run of the PR's `closed` event, a cleanup, is kept);
//   - current: its commit is the head;
//   - protected: never cancelled. The default branch, `main`, a release
//     branch, a tag, the merge queue, and every event but a push, a pull
//     request and GitHub's own `dynamic` ones (a schedule, a dispatch, ...);
//   - unresolved: its branch or PR could not be read; kept.
//
// A `dynamic` run's head_branch is `refs/pull/N/head`: it is resolved through
// PR N, not as a branch name. By default it only reads; `--cancel` cancels
// superseded and branch-gone runs, at most MaxCancels a run of the tool. A
// private repository is "private repository N", its branches unnamed
// (internal/repomask).
package staleruns

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/swarm-routing/.github/internal/github"
	"github.com/swarm-routing/.github/internal/repomask"
)

const (
	// Org is the organization read.
	Org = "swarm-routing"
	// MaxCancels bounds the runs one call cancels (golden rule 7).
	MaxCancels = 100
	// maxPages bounds a listing (100 items a page; GitHub serves at most 1000 runs of a query).
	maxPages = 10
)

// The classes of a run.
const (
	Current    = "current"
	Superseded = "superseded"
	Gone       = "branch gone"
	Protected  = "protected"
	Unresolved = "unresolved"
)

var classes = []string{Current, Superseded, Gone, Protected, Unresolved}

// statuses are the unfinished ones the runs API filters by.
var statuses = []string{"queued", "in_progress", "waiting", "pending", "requested"}

// alwaysPrivate names the repositories masked even if GitHub calls them
// public: the private paper library is never named or linked.
var alwaysPrivate = map[string]bool{"papers": true}

var (
	repoName  = regexp.MustCompile(`^[A-Za-z0-9_.-]+$`)
	pullRef   = regexp.MustCompile(`^refs/pull/(\d+)/(?:head|merge)$`)
	protected = regexp.MustCompile(`^(?:main|bot/release|releases?/.*|gh-readonly-queue/.*|refs/tags/.*)$`)
)

// Repo is the part of a repository read.
type Repo struct {
	Name          string `json:"name"`
	FullName      string `json:"full_name"`
	Private       bool   `json:"private"`
	Archived      bool   `json:"archived"`
	DefaultBranch string `json:"default_branch"`
}

// Run is the part of a workflow run read.
type Run struct {
	ID         int64     `json:"id"`
	Name       string    `json:"name"`
	Event      string    `json:"event"`
	Status     string    `json:"status"`
	HeadBranch string    `json:"head_branch"`
	HeadSHA    string    `json:"head_sha"`
	CreatedAt  time.Time `json:"created_at"`
	HeadRepo   struct {
		FullName string `json:"full_name"`
	} `json:"head_repository"`
}

type pull struct {
	State    string     `json:"state"`
	ClosedAt *time.Time `json:"closed_at"`
	Head     struct {
		Ref  string `json:"ref"`
		SHA  string `json:"sha"`
		Repo *struct {
			FullName string `json:"full_name"`
		} `json:"repo"`
	} `json:"head"`
}

func (p pull) repo() string {
	if p.Head.Repo == nil { // a deleted fork
		return ""
	}
	return p.Head.Repo.FullName
}

// classifier answers for one repository, reading each ref and PR once.
type classifier struct {
	c     github.Client
	r     Repo
	cache map[string][]byte
	errs  map[string]error
}

func newClassifier(c github.Client, r Repo) *classifier {
	return &classifier{c, r, map[string][]byte{}, map[string]error{}}
}

func (k *classifier) get(path string, into any) error {
	data, ok := k.cache[path]
	if !ok {
		data, k.errs[path] = k.c.Do("GET", path, nil)
		k.cache[path] = data
	}
	if err := k.errs[path]; err != nil {
		return err
	}
	return json.Unmarshal(data, into)
}

// ref is the commit of heads/<name> or tags/<name>; ok is false when there is none.
func (k *classifier) ref(kind, name string) (sha string, ok bool, err error) {
	parts := strings.Split(name, "/")
	for i, p := range parts {
		parts[i] = url.PathEscape(p)
	}
	var got struct {
		Object struct {
			SHA string `json:"sha"`
		} `json:"object"`
	}
	err = k.get(fmt.Sprintf("repos/%s/git/ref/%s/%s", k.r.FullName, kind, strings.Join(parts, "/")), &got)
	if github.Status(err) == http.StatusNotFound {
		return "", false, nil
	}
	if err == nil && got.Object.SHA == "" {
		err = fmt.Errorf("no commit in the answer")
	}
	return got.Object.SHA, err == nil, err
}

// Classify says which class a run is in, and why.
func (k *classifier) classify(run Run) (class, why string) {
	switch run.Event {
	case "push", "pull_request", "dynamic":
	default:
		return Protected, "event " + run.Event
	}
	if run.HeadBranch == "" {
		return Unresolved, "no branch"
	}
	if run.HeadBranch == k.r.DefaultBranch || protected.MatchString(run.HeadBranch) {
		return Protected, "a protected ref"
	}
	if m := pullRef.FindStringSubmatch(run.HeadBranch); m != nil {
		return k.byPull(run, m[1])
	}
	if run.HeadRepo.FullName != k.r.FullName {
		return k.byFork(run)
	}
	return k.byBranch(run, run.HeadBranch)
}

func (k *classifier) byBranch(run Run, branch string) (class, why string) {
	sha, ok, err := k.ref("heads", branch)
	switch {
	case err != nil:
		return Unresolved, "the branch could not be read"
	case ok && sha == run.HeadSHA:
		return Current, "the branch's head"
	case ok:
		return Superseded, "the branch moved on"
	}
	if _, tag, err := k.ref("tags", branch); err != nil {
		return Unresolved, "the tag could not be read"
	} else if tag {
		return Protected, "a tag"
	}
	if run.Event == "push" {
		return Gone, "the branch was deleted"
	}
	// a pull request's run: one its `closed` event started also has no branch
	owner, _, _ := strings.Cut(k.r.FullName, "/")
	var prs []pull
	if err := k.get(fmt.Sprintf("repos/%s/pulls?state=all&per_page=100&head=%s", k.r.FullName,
		url.QueryEscape(owner+":"+branch)), &prs); err != nil || len(prs) == 0 {
		return Unresolved, "no branch, and its PR could not be read"
	}
	return closedBefore(run, prs)
}

// closedBefore: the branch is gone; the run is stale only if every PR of the
// branch was closed after the run was created.
func closedBefore(run Run, prs []pull) (class, why string) {
	for _, p := range prs {
		if p.ClosedAt == nil {
			return Unresolved, "the branch is gone, its PR open"
		}
		if !run.CreatedAt.Before(*p.ClosedAt) {
			return Protected, "started by the PR's closing, or after it"
		}
	}
	return Gone, "the branch was deleted"
}

func (k *classifier) byPull(run Run, number string) (class, why string) {
	var p pull
	if err := k.get(fmt.Sprintf("repos/%s/pulls/%s", k.r.FullName, number), &p); err != nil || p.Head.SHA == "" {
		return Unresolved, "the PR could not be read"
	}
	if p.Head.SHA != run.HeadSHA {
		return Superseded, "the PR moved on"
	}
	if p.State == "open" {
		return Current, "the PR's head"
	}
	if p.repo() != k.r.FullName {
		return Unresolved, "a closed PR from a fork"
	}
	_, ok, err := k.ref("heads", p.Head.Ref)
	if err != nil {
		return Unresolved, "the PR's branch could not be read"
	}
	if ok {
		return Current, "the closed PR's head, its branch is there"
	}
	return closedBefore(run, []pull{p})
}

// byFork resolves a fork's run through this repository's open PRs: the
// fork's branches are not read.
func (k *classifier) byFork(run Run) (class, why string) {
	owner, _, _ := strings.Cut(run.HeadRepo.FullName, "/")
	var prs []pull
	if owner == "" || k.get(fmt.Sprintf("repos/%s/pulls?state=open&per_page=100&head=%s", k.r.FullName,
		url.QueryEscape(owner+":"+run.HeadBranch)), &prs) != nil {
		return Unresolved, "a fork's run"
	}
	for _, p := range prs {
		if p.repo() == run.HeadRepo.FullName && p.Head.SHA == run.HeadSHA {
			return Current, "the fork PR's head"
		}
	}
	for _, p := range prs {
		if p.repo() == run.HeadRepo.FullName {
			return Superseded, "the fork's PR moved on"
		}
	}
	return Unresolved, "a fork's run without an open PR"
}

// unfinished lists a repository's unfinished runs, oldest first.
func unfinished(c github.Client, full string) ([]Run, error) {
	seen := map[int64]bool{} // a run may move between two status listings
	var all []Run
	for _, st := range statuses {
		for page := 1; page <= maxPages; page++ {
			data, err := c.Do("GET", fmt.Sprintf("repos/%s/actions/runs?status=%s&per_page=100&page=%d", full, st, page), nil)
			if err != nil {
				return nil, err
			}
			var got struct {
				Runs []Run `json:"workflow_runs"`
			}
			if err := json.Unmarshal(data, &got); err != nil {
				return nil, err
			}
			for _, r := range got.Runs {
				if !seen[r.ID] {
					seen[r.ID] = true
					all = append(all, r)
				}
			}
			if len(got.Runs) < 100 {
				break
			}
		}
	}
	sort.Slice(all, func(i, j int) bool { return all[i].ID < all[j].ID })
	return all, nil
}

// cancel cancels one run: "cancelled", "force-cancelled", "already finished",
// or "zombie" when GitHub refuses both (409) while the run is unfinished.
func cancel(c github.Client, full string, id int64) (string, error) {
	path := fmt.Sprintf("repos/%s/actions/runs/%d", full, id)
	_, err := c.Do("POST", path+"/cancel", nil)
	if err == nil {
		return "cancelled", nil
	}
	if github.Status(err) != http.StatusConflict {
		return "", err
	}
	data, err := c.Do("GET", path, nil)
	if err != nil {
		return "", err
	}
	var r Run
	if err := json.Unmarshal(data, &r); err != nil {
		return "", err
	}
	if r.Status == "completed" {
		return "already finished", nil
	}
	if _, err = c.Do("POST", path+"/force-cancel", nil); err == nil {
		return "force-cancelled", nil
	}
	if github.Status(err) == http.StatusConflict {
		return "zombie", nil
	}
	return "", err
}

func repos(c github.Client, only []string) ([]Repo, error) {
	if len(only) == 0 {
		return github.List[Repo](c, "orgs/"+Org+"/repos?type=all&sort=full_name", maxPages)
	}
	var out []Repo
	for _, n := range only {
		if !repoName.MatchString(n) {
			return nil, fmt.Errorf("--repos: not a repository name")
		}
		data, err := c.Do("GET", "repos/"+Org+"/"+n, nil)
		if err != nil {
			return nil, fmt.Errorf("a repository of --repos: HTTP %d", github.Status(err)) // unnamed: it may be private
		}
		var r Repo
		if err := json.Unmarshal(data, &r); err != nil {
			return nil, fmt.Errorf("a repository of --repos: no usable answer")
		}
		out = append(out, r)
	}
	return out, nil
}

// Sweep reports, and with doCancel cancels, the stale runs. It returns the
// number of repositories or runs that failed.
func Sweep(c github.Client, only []string, doCancel, verbose bool, out io.Writer) (int, error) {
	list, err := repos(c, only)
	if err != nil {
		return 0, err
	}
	var mask repomask.Masker
	total := map[string]int{}
	done := map[string]int{}
	var zombies []string
	failed, tried, left := 0, 0, 0
	for _, r := range list {
		if r.Archived {
			continue
		}
		private := r.Private || alwaysPrivate[strings.ToLower(r.Name)]
		shown := mask.Repo(r.Name, private, r.FullName, r.Name)
		runs, err := unfinished(c, r.FullName)
		if err != nil {
			fmt.Fprintf(out, "%s: FAILED: %v\n", shown, mask.Error(err))
			failed++
			continue
		}
		k := newClassifier(c, r)
		count := map[string]int{}
		for _, run := range runs {
			class, why := k.classify(run)
			count[class]++
			total[class]++
			stale := class == Superseded || class == Gone
			line := fmt.Sprintf("%s run %d", shown, run.ID)
			if !private {
				line += fmt.Sprintf(" (%s, %s, %s)", run.Name, run.HeadBranch, run.Status)
			}
			if !stale {
				if verbose {
					fmt.Fprintf(out, "  %s: %s: %s\n", line, class, why)
				}
				continue
			}
			verdict := "would cancel"
			if doCancel && tried == MaxCancels {
				verdict = "left for the next run"
				left++
			} else if doCancel {
				tried++
				if verdict, err = cancel(c, r.FullName, run.ID); err != nil {
					verdict = "FAILED: " + mask.Scrub(err.Error())
					failed++
				} else {
					done[verdict]++
				}
				if verdict == "zombie" {
					zombies = append(zombies, fmt.Sprintf("%s run %d", shown, run.ID))
				}
			}
			fmt.Fprintf(out, "  %s: %s: %s: %s\n", line, class, why, verdict)
		}
		if len(runs) > 0 {
			fmt.Fprintf(out, "%s: %s\n", shown, counts(count, classes))
		}
	}
	fmt.Fprintf(out, "stale-runs: %s\n", counts(total, classes))
	if doCancel {
		fmt.Fprintf(out, "stale-runs: %s, %d left for the next run, %d failed\n",
			counts(done, []string{"cancelled", "force-cancelled", "already finished", "zombie"}), left, failed)
	}
	if len(zombies) > 0 {
		fmt.Fprintf(out, "stale-runs: GitHub refuses to cancel these; report them to its support: %s\n", strings.Join(zombies, ", "))
	}
	return failed, nil
}

func counts(n map[string]int, order []string) string {
	var s []string
	for _, c := range order {
		s = append(s, fmt.Sprintf("%d %s", n[c], c))
	}
	return strings.Join(s, ", ")
}

const usage = `usage: stale-runs [--repos A,B] [--cancel] [--verbose]

Lists every unfinished workflow run of the org's repositories (or --repos') as
current, superseded, branch gone, protected or unresolved. Read-only unless
--cancel, which cancels only superseded and branch-gone runs. --verbose also
lists the runs it keeps. GH_TOKEN: Actions read (write to cancel).
exit: 0 done, 1 something failed, 2 usage`

// Main runs the command and returns its exit code.
func Main(args []string, getenv func(string) string, client *http.Client, api string, stdout, stderr io.Writer) int {
	doCancel, verbose := false, false
	var only []string
	for i := 0; i < len(args); i++ {
		switch a := args[i]; {
		case a == "--cancel":
			doCancel = true
		case a == "--verbose":
			verbose = true
		case a == "--repos" && i+1 < len(args):
			i++
			for _, n := range strings.Split(args[i], ",") {
				if n = strings.TrimSpace(n); n != "" {
					only = append(only, n)
				}
			}
			if len(only) == 0 { // never the whole org by an empty list
				fmt.Fprintln(stderr, usage)
				return 2
			}
		case a == "-h" || a == "--help":
			fmt.Fprintln(stdout, usage)
			return 0
		default:
			fmt.Fprintln(stderr, usage)
			return 2
		}
	}
	c := github.Client{API: api, Token: getenv("GH_TOKEN"), UserAgent: "swarm-routing-stale-runs", HTTP: client}
	failed, err := Sweep(c, only, doCancel, verbose, stdout)
	if err != nil {
		fmt.Fprintln(stderr, "stale-runs:", err)
		return 1
	}
	if failed > 0 {
		return 1
	}
	return 0
}
