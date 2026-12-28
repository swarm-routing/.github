// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

// Package releaseparagraph writes a release's changelog paragraph from the
// record when Commitizen's section is empty (#534): a release whose commits
// are only docs, ci, chore or lock bumps. Every statement is read from an
// input: the commit subjects since the last tag (a squash merge's subject is
// its pull request's title and number), the `*.lock` files at both ends, the
// issues labelled with the release, and the version's row in docs/roadmap.md.
// The caller extracts the files with git; the ci-tools image has none.
package releaseparagraph

import (
	"bufio"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"

	"github.com/swarm-routing/.github/internal/github"
)

// maxTitles bounds the changes and the issues named; the rest is a count.
const maxTitles = 25

var (
	tagRE     = regexp.MustCompile(`^v\d+\.\d+\.\d+$`)
	repoRE    = regexp.MustCompile(`^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`)
	subjectRE = regexp.MustCompile(`^([a-z]+)(?:\([^)]*\))?!?: (.+)$`)
	bareRef   = regexp.MustCompile(`(^|[\s(,\[])#(\d+)\b`)
	headingRE = regexp.MustCompile(`^## `)
	ticks     = regexp.MustCompile("`+")
	linkRE    = regexp.MustCompile(`!?\[([^\[\]]*)\]\([^()\s]*(?:\s+"[^"]*")?\)`)
	// live is what GitHub links or notifies without any markup: a URL, a mail
	// address, a mention (group 1 is the character before it).
	live = regexp.MustCompile("(?i)(?:[a-z][a-z0-9+.-]*://|www\\.|mailto:|xmpp:)[^\\s<>()\\[\\]`]+" +
		"|[\\w.+-]+@[\\w-]*\\.[a-z][\\w/.@-]*" +
		"|(^|[\\W_])@+[a-z0-9][\\w/.@-]*")
	entity = regexp.MustCompile(`&(#?\w+;)`)
	escape = strings.NewReplacer(`\`, `\\`, "`", "\\`", "[", `\[`, "]", `\]`, "<", "&lt;")
)

// kinds names each commit type in the order the paragraph lists them.
var kinds = []struct{ typ, name string }{
	{"feat", "Features"}, {"fix", "Fixes"}, {"perf", "Performance"},
	{"refactor", "Refactoring"}, {"revert", "Reverts"}, {"docs", "Documentation"},
	{"test", "Tests"}, {"build", "Build"}, {"ci", "CI"}, {"style", "Style"},
	{"chore", "Maintenance"}, {"", "Other"},
}

// Lock is a `*.lock` file's pinned release that changed; New is empty when the
// pin is gone.
type Lock struct{ Name, Old, New string }

// Input is the record the paragraph is written from.
type Input struct {
	Repo, Tag, Since string
	Subjects         []string
	Locks            []Lock
	Issues           []Issue
	Roadmap          string
}

// Issue is one issue labelled with the release.
type Issue struct {
	Number      int             `json:"number"`
	Title       string          `json:"title"`
	PullRequest json.RawMessage `json:"pull_request"`
}

// clean makes a title safe and unambiguous in the changelog: one line, a bare
// #N written with its repository, no HTML, no link and nobody notified. A
// closed code span is kept as it is, since nothing in it is live.
func clean(s, repo string) string {
	s = strings.Join(strings.Fields(s), " ")
	var b strings.Builder
	code := func(span string) {
		// two spans that touch would read as one
		if strings.HasSuffix(b.String(), "`") {
			b.WriteByte(' ')
		}
		b.WriteString(span)
	}
	runs := ticks.FindAllStringIndex(s, -1)
	text := 0
	for i := 0; i < len(runs); i++ {
		// a span ends at the next run of as many backticks
		for j := i + 1; j < len(runs); j++ {
			if runs[j][1]-runs[j][0] == runs[i][1]-runs[i][0] {
				plain(&b, code, s[text:runs[i][0]], repo)
				code(s[runs[i][0]:runs[j][1]])
				text, i = runs[j][1], j
				break
			}
		}
	}
	plain(&b, code, s[text:], repo)
	return b.String()
}

// plain writes text that is in no code span: a Markdown link as its text, what
// GitHub would link or notify as code, every other character as itself.
func plain(b *strings.Builder, code func(string), s, repo string) {
	s = unlink(s)
	put := func(t string) {
		t = bareRef.ReplaceAllString(t, "${1}"+repo+"#${2}")
		b.WriteString(escape.Replace(entity.ReplaceAllString(t, "&amp;$1")))
	}
	done := 0
	for _, m := range live.FindAllStringSubmatchIndex(s, -1) {
		start := m[0]
		if m[3] > 0 {
			start = m[3]
		}
		put(s[done:start])
		code("`" + s[start:m[1]] + "`")
		done = m[1]
	}
	put(s[done:])
}

// unlink writes each Markdown link as its text. A bracket behind a backslash
// opens or closes no link, so that text stays as it is.
func unlink(s string) string {
	escaped := func(t string) bool {
		return (len(t)-len(strings.TrimRight(t, `\`)))%2 == 1
	}
	var b strings.Builder
	done := 0
	for _, m := range linkRE.FindAllStringSubmatchIndex(s, -1) {
		if escaped(s[:m[2]-1]) || escaped(s[m[2]:m[3]]) {
			continue
		}
		start := m[0]
		if escaped(s[:start]) {
			start = m[2] - 1 // the backslash is the `!`'s: a link, no image
		}
		b.WriteString(s[done:start] + s[m[2]:m[3]])
		done = m[1]
	}
	return b.String() + s[done:]
}

func plural(n int, one string) string {
	if n == 1 {
		return "1 " + one
	}
	return fmt.Sprintf("%d %ss", n, one)
}

// Paragraph is the release's paragraph, one line; "" when the record is empty.
func Paragraph(in Input) string {
	byKind := map[string][]string{}
	n := 0
	for _, s := range in.Subjects {
		s = strings.TrimSpace(s)
		if s == "" || strings.HasPrefix(s, "chore(release): bump version ") {
			continue
		}
		typ, title := "", s
		if m := subjectRE.FindStringSubmatch(s); m != nil {
			for _, k := range kinds {
				if k.typ == m[1] {
					typ, title = m[1], m[2]
				}
			}
		}
		n++
		byKind[typ] = append(byKind[typ], clean(title, in.Repo))
	}
	if n == 0 && len(in.Locks) == 0 && len(in.Issues) == 0 {
		return ""
	}
	since := "the first commit"
	if in.Since != "" {
		since = in.Since
	}
	head := fmt.Sprintf("%s since %s", plural(n, "change"), since)
	if len(byKind["feat"]) == 0 && len(byKind["fix"]) == 0 {
		head += ", none of them a feature or a fix"
	}
	out := []string{head + "."}
	for _, l := range in.Locks {
		s := fmt.Sprintf("`%s` locks %s", l.Name, l.New)
		if l.New == "" {
			s = fmt.Sprintf("`%s` no longer locks %s", l.Name, l.Old)
		} else if l.Old != "" {
			s += " (before: " + l.Old + ")"
		}
		out = append(out, s+".")
	}
	left := maxTitles
	for _, k := range kinds {
		titles := byKind[k.typ]
		if len(titles) == 0 {
			continue
		}
		shown := titles[:min(len(titles), left)]
		left -= len(shown)
		if rest := len(titles) - len(shown); rest > 0 {
			shown = append(append([]string{}, shown...), fmt.Sprintf("%d more", rest))
		}
		out = append(out, k.name+": "+strings.Join(shown, "; ")+".")
	}
	if len(in.Issues) > 0 {
		issues := append([]Issue{}, in.Issues...)
		sort.Slice(issues, func(i, j int) bool { return issues[i].Number < issues[j].Number })
		var titles []string
		for _, i := range issues[:min(len(issues), maxTitles)] {
			titles = append(titles, fmt.Sprintf("%s (%s#%d)", clean(i.Title, in.Repo), in.Repo, i.Number))
		}
		if rest := len(issues) - len(titles); rest > 0 {
			titles = append(titles, fmt.Sprintf("%d more", rest))
		}
		out = append(out, "Issues of this release: "+strings.Join(titles, "; ")+".")
	}
	if row := ladderRow(in.Roadmap, in.Tag); row != "" {
		out = append(out, "Its row in `docs/roadmap.md`: "+strings.TrimSuffix(clean(row, in.Repo), ".")+".")
	}
	return strings.Join(out, " ")
}

// ladderRow is the text of the version's own table row, its first cell dropped.
func ladderRow(roadmap, tag string) string {
	for _, ln := range strings.Split(roadmap, "\n") {
		ln = strings.TrimSpace(ln)
		if !strings.HasPrefix(ln, "|") {
			continue
		}
		// `\|` is a pipe inside a cell, not a border
		cells := strings.Split(strings.Trim(strings.ReplaceAll(ln, `\|`, "\x00"), "|"), "|")
		first := strings.Fields(strings.ReplaceAll(cells[0], "*", ""))
		if len(first) == 0 || first[0] != tag {
			continue
		}
		var rest []string
		for _, c := range cells[1:] {
			if c = strings.TrimSpace(c); c != "" {
				rest = append(rest, strings.ReplaceAll(c, "\x00", "|"))
			}
		}
		return strings.Join(rest, "; ")
	}
	return ""
}

// lockTags reads every `*.lock` directly in dir: {file: "name tag"} of its
// first `<PREFIX>_REPO` / `<PREFIX>_TAG` pair, spaces around the `=` allowed as
// in tools/checks/release_lock.py.
func lockTags(dir string) (map[string]string, error) {
	out := map[string]string{}
	if dir == "" {
		return out, nil
	}
	// no Glob: it would read a `[` in dir as a pattern and drop read errors
	files, err := os.ReadDir(dir)
	if err != nil {
		return nil, err
	}
	for _, f := range files {
		if !strings.HasSuffix(f.Name(), ".lock") {
			continue
		}
		data, err := os.ReadFile(filepath.Join(dir, f.Name()))
		if err != nil {
			return nil, err
		}
		vals := map[string]string{}
		var repos []string
		for _, ln := range strings.Split(string(data), "\n") {
			k, v, ok := strings.Cut(ln, "=")
			k, v = strings.TrimSpace(k), strings.TrimSpace(v)
			if !ok || strings.HasPrefix(k, "#") {
				continue
			}
			vals[k] = v
			if p, ok := strings.CutSuffix(k, "_REPO"); ok {
				repos = append(repos, p)
			}
		}
		for _, p := range repos {
			if tag := vals[p+"_TAG"]; tag != "" {
				out[f.Name()] = vals[p+"_REPO"] + " " + tag
				break
			}
		}
	}
	return out, nil
}

// locks compares the lock files at both ends, sorted by name. Without the new
// end there is nothing to compare: no pin is called removed. A new end that is
// named but missing is an error, since every pin would read as removed.
func locks(oldDir, newDir string) ([]Lock, error) {
	if newDir == "" {
		return nil, nil
	}
	// the last release may have had no such directory; an entry of an existing
	// one that cannot be read stays an error
	if _, err := os.Stat(oldDir); errors.Is(err, fs.ErrNotExist) {
		oldDir = ""
	}
	was, err := lockTags(oldDir)
	if err != nil {
		return nil, err
	}
	now, err := lockTags(newDir)
	if err != nil {
		return nil, err
	}
	var out []Lock
	for name, v := range now {
		if was[name] != v {
			out = append(out, Lock{name, was[name], v})
		}
	}
	for name, v := range was {
		if now[name] == "" {
			out = append(out, Lock{name, v, ""})
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out, nil
}

// Insert puts the paragraph under the tag's heading when its section is
// empty; a section with a body is returned unchanged, no heading is an error.
func Insert(changelog, tag, paragraph string) (string, error) {
	lines := strings.SplitAfter(changelog, "\n")
	for i, ln := range lines {
		bare := strings.TrimRight(ln, "\r\n")
		if bare != "## "+tag && !strings.HasPrefix(bare, "## "+tag+" ") {
			continue
		}
		end := i + 1
		for end < len(lines) && !headingRE.MatchString(lines[end]) {
			if strings.TrimSpace(lines[end]) != "" {
				return changelog, nil
			}
			end++
		}
		text := strings.Join(lines[:i], "") + bare + "\n\n" + paragraph + "\n"
		if rest := strings.Join(lines[end:], ""); rest != "" {
			text += "\n" + rest
		}
		return text, nil
	}
	return "", fmt.Errorf("no '## %s' heading", tag)
}

// replace writes now over the file, which must still hold was. The new text
// goes to a file beside it that is renamed over it, so a failed write leaves
// the old text whole. The check is no lock: a write between it and the rename
// is lost, so the caller must be the file's only writer.
func replace(path, was, now string) error {
	path, err := filepath.EvalSymlinks(path)
	if err != nil {
		return err
	}
	info, err := os.Stat(path)
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(path), ".release-paragraph-*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name()) // gone already after the rename
	_, err = tmp.WriteString(now)
	err = errors.Join(err, tmp.Chmod(info.Mode().Perm()), tmp.Sync(), tmp.Close())
	if err != nil {
		return err
	}
	cur, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	if string(cur) != was {
		return fmt.Errorf("%s changed while its paragraph was written; not touched", path)
	}
	return os.Rename(tmp.Name(), path)
}

func readOptional(path string) (string, error) {
	if path == "" {
		return "", nil
	}
	data, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		return "", nil
	}
	return string(data), err
}

// Main runs the command: 0 written or already there, 1 nothing to say or a
// failure, 2 a usage error.
func Main(args []string, getenv func(string) string, hc *http.Client, api string, stdout, stderr io.Writer) int {
	fl := flag.NewFlagSet("release-paragraph", flag.ContinueOnError)
	fl.SetOutput(stderr)
	repo := fl.String("repo", "", "OWNER/NAME")
	tag := fl.String("tag", "", "the release, vX.Y.Z")
	since := fl.String("since", "", "the previous tag (empty: the first release)")
	log := fl.String("log", "", "file of commit subjects, one a line (git log --first-parent --format=%s)")
	oldLocks := fl.String("locks-old", "", "directory of the *.lock files at the previous tag")
	newLocks := fl.String("locks-new", "", "directory of the *.lock files now (must exist; empty: every pin is gone)")
	roadmap := fl.String("roadmap", "", "docs/roadmap.md (missing: no ladder)")
	changelog := fl.String("changelog", "", "CHANGELOG.md whose empty section gets the paragraph; without it, only print")
	if err := fl.Parse(args); err != nil {
		return 2
	}
	if fl.NArg() > 0 || !repoRE.MatchString(*repo) || !tagRE.MatchString(*tag) || *log == "" ||
		(*since != "" && !tagRE.MatchString(*since)) {
		fmt.Fprintln(stderr, "release-paragraph: need --repo OWNER/NAME --tag vX.Y.Z --log FILE [--since vX.Y.Z]")
		return 2
	}
	fail := func(err error) int {
		fmt.Fprintf(stderr, "release-paragraph: %v\n", err)
		return 1
	}
	in := Input{Repo: *repo, Tag: *tag, Since: *since}
	f, err := os.Open(*log)
	if err != nil {
		return fail(err)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		in.Subjects = append(in.Subjects, sc.Text())
	}
	if err := sc.Err(); err != nil {
		return fail(err)
	}
	if in.Locks, err = locks(*oldLocks, *newLocks); err != nil {
		return fail(err)
	}
	if in.Roadmap, err = readOptional(*roadmap); err != nil {
		return fail(err)
	}
	// The issues are the one network read; without them the paragraph still
	// says what changed, so a failure is a warning.
	c := github.Client{API: api, Token: getenv("GH_TOKEN"), UserAgent: "swarm-routing-release-paragraph", HTTP: hc}
	all, err := github.List[Issue](c, "repos/"+*repo+"/issues?state=all&labels=release:"+*tag, 10)
	if err != nil {
		fmt.Fprintf(stderr, "release-paragraph: warning: the issues labelled release:%s are left out: %v\n", *tag, err)
	}
	for _, i := range all {
		if len(i.PullRequest) == 0 {
			in.Issues = append(in.Issues, i)
		}
	}
	p := Paragraph(in)
	if p == "" {
		return fail(errors.New("no change, lock or issue on record: nothing to write"))
	}
	if *changelog != "" {
		text, err := os.ReadFile(*changelog)
		if err != nil {
			return fail(err)
		}
		out, err := Insert(string(text), *tag, p)
		if err != nil {
			return fail(fmt.Errorf("%s: %w", *changelog, err))
		}
		if out == string(text) {
			fmt.Fprintf(stderr, "release-paragraph: %s already has notes for %s; unchanged\n", *changelog, *tag)
			return 0
		}
		if err := replace(*changelog, string(text), out); err != nil {
			return fail(err)
		}
	}
	fmt.Fprintln(stdout, p)
	return 0
}
