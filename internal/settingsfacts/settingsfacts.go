// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Package settingsfacts reports the settings a session cannot read itself
// (#537): per repository the environments, their protection and the NAMES of
// the Actions secrets, and the org App installation's permissions, compared
// with their declaration (#542, templates/github-app/swarm-routing-bot.json).
//
// It only reads. No secret value can reach the output: GitHub's API returns
// none, an answer is decoded into types that hold names only, and a failed
// call is reported by its HTTP status, never by its body. A private
// repository is "private repository N" with counts in place of names
// (internal/repomask, #622).
package settingsfacts

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/swarm-routing/.github/internal/github"
	"github.com/swarm-routing/.github/internal/repomask"
)

const (
	// Org is the organization reported on.
	Org = "swarm-routing"
	// maxPages bounds a listing (100 items a page).
	maxPages = 10
)

var repoName = regexp.MustCompile(`^[A-Za-z0-9_.-]+$`)

// alwaysPrivate names the repositories masked even if GitHub calls them
// public: the private paper library is never named or linked.
var alwaysPrivate = map[string]bool{"papers": true}

// Env is one environment: its protection and its secrets' names.
type Env struct {
	Name              string   `json:"name"`
	Reviewers         []string `json:"reviewers"`
	PreventSelfReview bool     `json:"prevent_self_review"`
	WaitTimer         int      `json:"wait_timer"`
	// Branches is "any", "protected", or the deployment branch policies.
	Branches []string `json:"branches"`
	Secrets  []string `json:"secrets"`
}

// Repo is one repository's facts. A private one has only the counts.
type Repo struct {
	Name             string   `json:"name"`
	Private          bool     `json:"private"`
	Secrets          []string `json:"secrets,omitempty"`
	Environments     []Env    `json:"environments,omitempty"`
	SecretCount      int      `json:"secret_count"`
	EnvironmentCount int      `json:"environment_count"`
}

// Facts is the JSON artifact.
type Facts struct {
	Repositories []Repo        `json:"repositories"`
	OrgSecrets   []string      `json:"org_secrets"`
	Installation *Installation `json:"installation"`
	// Drift is the installation against its declaration, one line each.
	Drift []string `json:"drift"`
	// Unread names what could not be read, with the HTTP status.
	Unread []string `json:"unread"`
}

// readErr is an error's text without the answer's body.
func readErr(what string, err error) string {
	if s := github.Status(err); s != 0 {
		return fmt.Sprintf("%s: HTTP %d", what, s)
	}
	return what + ": no usable answer"
}

// pages reads a listing that is an object holding `key`: [...].
func pages[T any](c github.Client, path, key string) ([]T, error) {
	var all []T
	for page := 1; page <= maxPages; page++ {
		data, err := c.Do("GET", fmt.Sprintf("%s?per_page=100&page=%d", path, page), nil)
		if err != nil {
			return nil, err
		}
		var obj map[string]json.RawMessage
		if err := json.Unmarshal(data, &obj); err != nil {
			return nil, err
		}
		raw, ok := obj[key]
		if !ok {
			return nil, fmt.Errorf("no %q in the answer", key)
		}
		var got []T
		if err := json.Unmarshal(raw, &got); err != nil {
			return nil, err
		}
		all = append(all, got...)
		if len(got) < 100 {
			return all, nil
		}
	}
	return nil, fmt.Errorf("more than %d pages", maxPages)
}

type named struct {
	Name string `json:"name"`
}

func names(c github.Client, path, key string) ([]string, error) {
	got, err := pages[named](c, path, key)
	if err != nil {
		return nil, err
	}
	out := []string{}
	for _, n := range got {
		out = append(out, n.Name)
	}
	sort.Strings(out)
	return out, nil
}

type apiEnv struct {
	Name  string `json:"name"`
	Rules []struct {
		Type              string `json:"type"`
		WaitTimer         int    `json:"wait_timer"`
		PreventSelfReview bool   `json:"prevent_self_review"`
		Reviewers         []struct {
			Reviewer struct {
				Login string `json:"login"`
				Slug  string `json:"slug"`
			} `json:"reviewer"`
		} `json:"reviewers"`
	} `json:"protection_rules"`
	Policy *struct {
		Protected bool `json:"protected_branches"`
	} `json:"deployment_branch_policy"`
}

type apiRepo struct {
	Name     string `json:"name"`
	FullName string `json:"full_name"`
	Private  bool   `json:"private"`
	Archived bool   `json:"archived"`
}

// repoFacts reads one repository; unread lines name it as `shown`.
func repoFacts(c github.Client, r apiRepo, shown string, private bool) (Repo, []string) {
	out := Repo{Name: shown, Private: private}
	var unread []string
	base := "repos/" + r.FullName
	secrets, err := names(c, base+"/actions/secrets", "secrets")
	if err != nil {
		unread = append(unread, readErr(shown+": repository secrets", err))
	}
	envs, err := pages[apiEnv](c, base+"/environments", "environments")
	if err != nil {
		unread = append(unread, readErr(shown+": environments", err))
	}
	out.SecretCount, out.EnvironmentCount = len(secrets), len(envs)
	if private {
		return out, unread // counts only: an environment's or a secret's name may say what it is for
	}
	out.Secrets = secrets
	for _, a := range envs {
		e := Env{Name: a.Name, Reviewers: []string{}, Branches: []string{"any"}, Secrets: []string{}}
		for _, rule := range a.Rules {
			switch rule.Type {
			case "wait_timer":
				e.WaitTimer = rule.WaitTimer
			case "required_reviewers":
				e.PreventSelfReview = rule.PreventSelfReview
				for _, v := range rule.Reviewers {
					e.Reviewers = append(e.Reviewers, v.Reviewer.Login+v.Reviewer.Slug)
				}
			}
		}
		what := shown + ": environment " + a.Name
		path := base + "/environments/" + url.PathEscape(a.Name)
		if a.Policy != nil && a.Policy.Protected {
			e.Branches = []string{"protected"}
		} else if a.Policy != nil {
			if e.Branches, err = names(c, path+"/deployment-branch-policies", "branch_policies"); err != nil {
				e.Branches = []string{"unread"}
				unread = append(unread, readErr(what+": branch policies", err))
			}
		}
		if got, err := names(c, path+"/secrets", "secrets"); err != nil {
			unread = append(unread, readErr(what+": secrets", err))
		} else {
			e.Secrets = got
		}
		out.Environments = append(out.Environments, e)
	}
	sort.Slice(out.Environments, func(i, j int) bool { return out.Environments[i].Name < out.Environments[j].Name })
	return out, unread
}

// Collect reads the facts: with the installation token (c) the repositories
// (only `only`, when given) and the org's secret names, with the App's own
// JWT (app; its Token empty: not configured) the installation.
func Collect(c, app github.Client, only []string, decl Declaration) (Facts, error) {
	f := Facts{Repositories: []Repo{}, OrgSecrets: []string{}, Drift: []string{}, Unread: []string{}}
	var repos []apiRepo
	if len(only) == 0 {
		all, err := github.List[apiRepo](c, "orgs/"+Org+"/repos?type=all&sort=full_name", maxPages)
		if err != nil {
			return f, fmt.Errorf("%s", readErr("the organization's repositories", err))
		}
		repos = all
	}
	for _, n := range only {
		if !repoName.MatchString(n) {
			return f, fmt.Errorf("--repos: not a repository name")
		}
		data, err := c.Do("GET", "repos/"+Org+"/"+n, nil)
		if err != nil {
			// not by name: it may be a private repository
			return f, fmt.Errorf("%s", readErr("a repository of --repos", err))
		}
		var r apiRepo
		if err := json.Unmarshal(data, &r); err != nil {
			return f, fmt.Errorf("a repository of --repos: no usable answer")
		}
		repos = append(repos, r)
	}
	var mask repomask.Masker
	for _, r := range repos {
		if r.Archived {
			continue
		}
		private := r.Private || alwaysPrivate[strings.ToLower(r.Name)]
		got, unread := repoFacts(c, r, mask.Repo(r.Name, private, r.FullName, r.Name), private)
		f.Repositories = append(f.Repositories, got)
		f.Unread = append(f.Unread, unread...)
	}
	if got, err := names(c, "orgs/"+Org+"/actions/secrets", "secrets"); err != nil {
		f.Unread = append(f.Unread, readErr("organization secrets", err))
	} else {
		f.OrgSecrets = got
	}
	if app.Token == "" {
		f.Unread = append(f.Unread, "the App installation: BOT_APP_ID or BOT_APP_PRIVATE_KEY is not set")
		return f, nil
	}
	in, err := readInstallation(app)
	if err != nil {
		f.Unread = append(f.Unread, readErr("the App installation", err))
		return f, nil
	}
	f.Installation = &in
	f.Drift = append(f.Drift, Drift(decl, in)...)
	return f, nil
}

func orNone(s []string) string {
	if len(s) == 0 {
		return "none"
	}
	return strings.Join(s, ", ")
}

// Markdown is the run summary.
func (f Facts) Markdown(decl Declaration) string {
	var b strings.Builder
	b.WriteString("### settings-facts\n\nNames only, never a value.\n\n")
	b.WriteString("| Repository | Environment | Reviewers | Self-review | Wait (min) | Branches | Secrets |\n|---|---|---|---|---|---|---|\n")
	for _, r := range f.Repositories {
		if r.Private {
			fmt.Fprintf(&b, "| %s | %d environments | | | | | %d repository secrets |\n", r.Name, r.EnvironmentCount, r.SecretCount)
			continue
		}
		fmt.Fprintf(&b, "| %s | (repository) | | | | | %s |\n", r.Name, orNone(r.Secrets))
		for _, e := range r.Environments {
			self := "allowed"
			if e.PreventSelfReview {
				self = "prevented"
			}
			fmt.Fprintf(&b, "| %s | %s | %s | %s | %d | %s | %s |\n", r.Name, e.Name, orNone(e.Reviewers), self,
				e.WaitTimer, orNone(e.Branches), orNone(e.Secrets))
		}
	}
	fmt.Fprintf(&b, "\nOrganization secrets: %s\n", orNone(f.OrgSecrets))
	if f.Installation != nil {
		fmt.Fprintf(&b, "\nApp `%s`, installed on %s repositories:\n\n| Permission | Granted | Declared | Used by |\n|---|---|---|---|\n",
			f.Installation.AppSlug, f.Installation.RepositorySelection)
		rows := decl.byAPI()
		for _, k := range sortedKeys(f.Installation.Permissions) {
			d, ok := rows[k]
			used := strings.Join(d.UsedBy, ", ")
			if !ok {
				d.Level, used = "not declared", ""
			} else if used == "" {
				used = "reserved"
			}
			fmt.Fprintf(&b, "| `%s` | %s | %s | %s |\n", k, f.Installation.Permissions[k], d.Level, used)
		}
	}
	section := func(title string, lines []string) {
		if len(lines) > 0 {
			fmt.Fprintf(&b, "\n%s:\n\n- %s\n", title, strings.Join(lines, "\n- "))
		}
	}
	section("Drift from the declaration", f.Drift)
	section("Not read", f.Unread)
	fmt.Fprintf(&b, "\nsettings-facts: %d repositories, %d drift, %d not read\n", len(f.Repositories), len(f.Drift), len(f.Unread))
	return b.String()
}

const usage = `usage: settings-facts report --declaration FILE [--repos A,B] [--json FILE]
       settings-facts validate FILE

report: every unarchived org repository's (or --repos') environments, their
protection and secret names, the organization's secret names, and the App
installation's permissions against the declaration; Markdown on stdout, the
same facts as JSON with --json. Reads GH_TOKEN (an installation token),
BOT_APP_ID and BOT_APP_PRIVATE_KEY. Read-only; prints no value.
validate: check the declaration file, no network.
exit: 0 in sync, 1 drift, an invalid declaration or something not read, 2 usage`

// Main runs the command and returns its exit code.
func Main(args []string, getenv func(string) string, client *http.Client, api string, now time.Time, stdout, stderr io.Writer) int {
	fail := func(code int, msg any) int {
		fmt.Fprintln(stderr, "settings-facts:", msg)
		return code
	}
	if len(args) == 1 && (args[0] == "-h" || args[0] == "--help") {
		fmt.Fprintln(stdout, usage)
		return 0
	}
	if len(args) == 2 && args[0] == "validate" {
		d, err := load(args[1])
		if err != nil {
			return fail(1, err)
		}
		fmt.Fprintf(stdout, "settings-facts: %d permissions declared, %d without an API name\n", len(d.Permissions), len(d.unnamed()))
		return 0
	}
	if len(args) == 0 || args[0] != "report" {
		return fail(2, usage)
	}
	var file, jsonFile string
	var only []string
	for i := 1; i < len(args); i += 2 {
		if i+1 >= len(args) {
			return fail(2, usage)
		}
		switch v := args[i+1]; args[i] {
		case "--declaration":
			file = v
		case "--json":
			jsonFile = v
		case "--repos":
			for _, n := range strings.Split(v, ",") {
				if n = strings.TrimSpace(n); n != "" {
					only = append(only, n)
				}
			}
		default:
			return fail(2, usage)
		}
	}
	if file == "" {
		return fail(2, usage)
	}
	decl, err := load(file)
	if err != nil {
		return fail(1, err)
	}
	c := github.Client{API: api, Token: getenv("GH_TOKEN"), UserAgent: "swarm-routing-settings-facts", HTTP: client}
	app := c
	app.Token = ""
	if id, key := getenv("BOT_APP_ID"), getenv("BOT_APP_PRIVATE_KEY"); id != "" && key != "" {
		if app.Token, err = appJWT(id, key, now); err != nil {
			return fail(1, err)
		}
	}
	f, err := Collect(c, app, only, decl)
	if err != nil {
		return fail(1, err)
	}
	fmt.Fprint(stdout, f.Markdown(decl))
	if jsonFile != "" {
		data, err := json.MarshalIndent(f, "", "  ")
		if err != nil {
			return fail(1, err)
		}
		if err := os.WriteFile(jsonFile, append(data, '\n'), 0o644); err != nil {
			return fail(1, err)
		}
	}
	if len(f.Drift)+len(f.Unread) > 0 {
		return 1
	}
	return 0
}
