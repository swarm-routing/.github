// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Package staleruns lists the org's unfinished workflow runs and says which
// are stale (#506):
//
//   - superseded: the run's commit is no longer its branch's (or PR's) head,
//     and a pull request's run is older than the closing of each PR of the
//     branch (else it may be the cleanup its closing started, and is kept);
//   - branch gone: its branch was deleted, and the run is older than its PR's
//     closing (a run of the PR's `closed` event, a cleanup, is kept);
//   - current: its commit is the head;
//   - protected: never cancelled. The default branch, `main`, a release
//     branch, a tag, the merge queue, also as the branch of the PR a run
//     names, and every event but a push, a pull
//     request and GitHub's own `dynamic` ones (a schedule, a dispatch, ...);
//   - unresolved: its branch or PR could not be read; kept.
//
// A `dynamic` run's head_branch is `refs/pull/N/head`: it is resolved through
// PR N, not as a branch name. By default it only reads; `--cancel` cancels
// superseded and branch-gone runs, at most MaxCancels a run of the tool, each
// only when the repository, the run, its ref and its PR, read again right before, still say
// so. GitHub accepts a cancel before the run ends, so it is "requested". A
// private repository is "private repository N", its branches unnamed
// (internal/repomask), also one made private since it was listed.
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
	if k.protected(run.HeadBranch) {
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

func (k *classifier) protected(branch string) bool {
	return branch == k.r.DefaultBranch || protected.MatchString(branch)
}

// pulls lists the PRs of a branch; an error too when there may be more than
// the one page read: a decision on part of them could cancel a run to keep.
func (k *classifier) pulls(owner, branch string) ([]pull, error) {
	var prs []pull
	err := k.get(fmt.Sprintf("repos/%s/pulls?state=all&per_page=100&head=%s", k.r.FullName,
		url.QueryEscape(owner+":"+branch)), &prs)
	if err == nil && len(prs) >= 100 {
		err = fmt.Errorf("a full page")
	}
	return prs, err
}

func (k *classifier) byBranch(run Run, branch string) (class, why string) {
	sha, ok, err := k.ref("heads", branch)
	if run.Event == "push" { // read last, to see a tag made meanwhile; judged first, as a branch may share its name
		if class, why := k.byTag(branch); class != "" {
			return class, why
		}
	}
	switch {
	case err != nil:
		return Unresolved, "the branch could not be read"
	case ok && sha == run.HeadSHA:
		return Current, "the branch's head"
	case ok && run.Event != "push":
		prs, err := k.pulls(k.owner(), branch)
		if err != nil || len(prs) == 0 {
			return Unresolved, "the branch moved on, its PRs could not be read"
		}
		if startedByClosing(run, prs) {
			return Protected, byClosing
		}
		return Superseded, "the branch moved on"
	case ok:
		return Superseded, "the branch moved on"
	case run.Event == "push":
		return Gone, "the branch was deleted"
	}
	if class, why := k.byTag(branch); class != "" {
		return class, why
	}
	// a pull request's run: one its `closed` event started also has no branch
	prs, err := k.pulls(k.owner(), branch)
	if err != nil || len(prs) == 0 {
		return Unresolved, "no branch, and its PR could not be read"
	}
	return closedBefore(run, prs)
}

// byTag: protected when a tag has the name, unresolved when that could not be
// read, "" when there is none.
func (k *classifier) byTag(name string) (class, why string) {
	switch _, tag, err := k.ref("tags", name); {
	case err != nil:
		return Unresolved, "the tag could not be read"
	case tag:
		return Protected, "a tag"
	}
	return "", ""
}

func (k *classifier) owner() string {
	owner, _, _ := strings.Cut(k.r.FullName, "/")
	return owner
}

const byClosing = "started by a PR's closing, or after it"

// startedByClosing: a PR of the branch was closed when the run was created or
// before, so the run may be the cleanup its `closed` event started.
func startedByClosing(run Run, prs []pull) bool {
	for _, p := range prs {
		if p.ClosedAt != nil && !run.CreatedAt.Before(*p.ClosedAt) {
			return true
		}
	}
	return false
}

// closedBefore: the branch is gone; the run is stale only if every PR of the
// branch was closed after the run was created.
func closedBefore(run Run, prs []pull) (class, why string) {
	if startedByClosing(run, prs) {
		return Protected, byClosing
	}
	for _, p := range prs {
		if p.ClosedAt == nil {
			return Unresolved, "the branch is gone, its PR open"
		}
	}
	return Gone, "the branch was deleted"
}

func (k *classifier) byPull(run Run, number string) (class, why string) {
	var p pull
	if err := k.get(fmt.Sprintf("repos/%s/pulls/%s", k.r.FullName, number), &p); err != nil || p.Head.SHA == "" {
		return Unresolved, "the PR could not be read"
	}
	if k.protected(p.Head.Ref) {
		return Protected, "a protected ref"
	}
	if p.Head.SHA != run.HeadSHA {
		if startedByClosing(run, []pull{p}) {
			return Protected, byClosing
		}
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

// byFork resolves a fork's run through this repository's PRs: the
// fork's branches are not read.
func (k *classifier) byFork(run Run) (class, why string) {
	owner, _, _ := strings.Cut(run.HeadRepo.FullName, "/")
	prs, err := k.pulls(owner, run.HeadBranch)
	if owner == "" || err != nil {
		return Unresolved, "a fork's run"
	}
	open := false
	for _, p := range prs {
		if p.State != "open" || p.repo() != run.HeadRepo.FullName {
			continue
		}
		if p.Head.SHA == run.HeadSHA {
			return Current, "the fork PR's head"
		}
		open = true
	}
	if open && startedByClosing(run, prs) {
		return Protected, byClosing
	}
	if open {
		return Superseded, "the fork's PR moved on"
	}
	return Unresolved, "a fork's run without an open PR"
}

// unfinished lists a repository's unfinished runs, oldest first, and the
// statuses whose list may be incomplete (GitHub serves 1000 runs of a query).
func unfinished(c github.Client, full string) (all []Run, cut []string, err error) {
	seen := map[int64]bool{} // a run may move between two status listings
	for _, st := range statuses {
		for page := 1; page <= maxPages; page++ {
			data, err := c.Do("GET", fmt.Sprintf("repos/%s/actions/runs?status=%s&per_page=100&page=%d", full, st, page), nil)
			if err != nil {
				return nil, nil, err
			}
			var got struct {
				Runs []Run `json:"workflow_runs"`
			}
			if err := json.Unmarshal(data, &got); err != nil {
				return nil, nil, err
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
			if page == maxPages {
				cut = append(cut, st)
			}
		}
	}
	sort.Slice(all, func(i, j int) bool { return all[i].ID < all[j].ID })
	return all, cut, nil
}

// stillStale reads the repository (its default branch may have changed), the
// run, its ref and its PR again, nothing from a cache:
// "" when the run is unfinished and still stale, else why it is left alone.
func stillStale(c github.Client, r Repo, id int64) (string, error) {
	data, err := c.Do("GET", fmt.Sprintf("repos/%s/actions/runs/%d", r.FullName, id), nil)
	if err != nil {
		return "", err
	}
	var run Run
	if err := json.Unmarshal(data, &run); err != nil {
		return "", err
	}
	if run.Status == "completed" {
		return "already finished", nil
	}
	if data, err = c.Do("GET", "repos/"+r.FullName, nil); err != nil {
		return "", err
	}
	var now Repo
	if err := json.Unmarshal(data, &now); err != nil {
		return "", err
	}
	if now.FullName != r.FullName || now.DefaultBranch == "" {
		return "", fmt.Errorf("the repository's answer is not usable")
	}
	if class, _ := newClassifier(c, now).classify(run); class != Superseded && class != Gone {
		return "kept: now " + class, nil
	}
	return "", nil
}

// cancel asks GitHub to cancel one run that is still stale: "cancel
// requested", "force-cancel requested" where it answered 409, "zombie" when it
// refuses both while the run is unfinished, or stillStale's reason to leave it.
func cancel(c github.Client, r Repo, id int64) (string, error) {
	post := c
	post.Once = true // after a rate-limit wait the run may be current
	for _, how := range []string{"cancel", "force-cancel"} {
		if why, err := stillStale(c, r, id); err != nil || why != "" {
			return why, err
		}
		_, err := post.Do("POST", fmt.Sprintf("repos/%s/actions/runs/%d/%s", r.FullName, id, how), nil)
		if err == nil {
			return how + " requested", nil
		}
		if github.Status(err) != http.StatusConflict {
			return "", err
		}
	}
	if why, err := stillStale(c, r, id); err != nil || why != "" {
		return why, err
	}
	return "zombie", nil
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
		if !strings.EqualFold(r.FullName, Org+"/"+n) { // GitHub follows a rename or a move
			return nil, fmt.Errorf("a repository of --repos: GitHub answers with another one (renamed or moved?)")
		}
		out = append(out, r)
	}
	return out, nil
}

// public reads a repository again: false when it is private now, or when that
// is not certain.
func public(c github.Client, r Repo) bool {
	data, err := c.Do("GET", "repos/"+r.FullName, nil)
	now := Repo{Private: true}
	return err == nil && json.Unmarshal(data, &now) == nil && now.FullName == r.FullName && !now.Private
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
	type zombie struct {
		r  Repo
		id int64
	}
	var zombies []zombie
	hidden := map[string]bool{} // private when last read: never named again
	// name is what to call a repository in the next line of the output, read
	// again for each: it may have been made private since
	name := func(r Repo) string {
		if !hidden[r.FullName] {
			hidden[r.FullName] = r.Private || alwaysPrivate[strings.ToLower(r.Name)] || !public(c, r)
		}
		return mask.Repo(r.Name, hidden[r.FullName], r.FullName, r.Name)
	}
	failed, tried, left := 0, 0, 0
	for _, r := range list {
		if r.Archived {
			continue
		}
		runs, cut, err := unfinished(c, r.FullName)
		if err != nil {
			shown := name(r)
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
			line := func() string {
				s := fmt.Sprintf("%s run %d", name(r), run.ID)
				if !hidden[r.FullName] {
					s += fmt.Sprintf(" (%s, %s, %s)", run.Name, run.HeadBranch, run.Status)
				}
				return s
			}
			if !stale {
				if verbose {
					fmt.Fprintf(out, "  %s: %s: %s\n", line(), class, why)
				}
				continue
			}
			verdict := "would cancel"
			var refused error
			if doCancel && tried == MaxCancels {
				verdict = "left for the next run"
				left++
			} else if doCancel {
				tried++
				if verdict, refused = cancel(c, r, run.ID); refused != nil {
					failed++
				} else {
					kind, _, _ := strings.Cut(verdict, ":")
					done[kind]++
				}
			}
			text := line() // after the cancel, and before the error is scrubbed
			if refused != nil {
				verdict = "FAILED: " + mask.Scrub(refused.Error())
			}
			if verdict == "zombie" {
				zombies = append(zombies, zombie{r, run.ID})
			}
			fmt.Fprintf(out, "  %s: %s: %s: %s\n", text, class, why, verdict)
		}
		if len(runs) > 0 {
			fmt.Fprintf(out, "%s: %s\n", name(r), counts(count, classes))
		}
		if len(cut) > 0 {
			fmt.Fprintf(out, "%s: INCOMPLETE: %d or more %s runs, GitHub lists no more\n", name(r), maxPages*100, strings.Join(cut, " and "))
			failed++
		}
	}
	fmt.Fprintf(out, "stale-runs: %s\n", counts(total, classes))
	if doCancel {
		fmt.Fprintf(out, "stale-runs: %s, %d left for the next run, %d failed\n",
			counts(done, []string{"cancel requested", "force-cancel requested", "kept", "already finished", "zombie"}), left, failed)
	}
	if len(zombies) > 0 {
		var named []string
		for _, z := range zombies {
			named = append(named, fmt.Sprintf("%s run %d", name(z.r), z.id))
		}
		fmt.Fprintf(out, "stale-runs: GitHub refuses to cancel these; report them to its support: %s\n", strings.Join(named, ", "))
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
--cancel, which requests the cancel of superseded and branch-gone runs only,
each after a second look right before; list again to see which have ended.
GitHub has no conditional cancel: a branch that moves back to a run's commit
between that look and the request has a current run cancelled (re-run it).
--verbose also lists the runs it keeps. GH_TOKEN: Actions, Contents and Pull
requests read (Actions write to cancel).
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
