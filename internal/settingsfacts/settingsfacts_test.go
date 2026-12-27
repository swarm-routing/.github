// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: MIT OR GPL-2.0-only

package settingsfacts

import (
	"bytes"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const sentinel = "S3CR3T-VALUE"

var now = time.Date(2026, 12, 25, 12, 0, 0, 0, time.UTC)

// routes is a fake GitHub that hides the sentinel wherever an answer could
// carry a value: beside every name, and in every error body.
func routes() map[string]string {
	v := `,"value":"` + sentinel + `"`
	o := "/repos/swarm-routing/"
	return map[string]string{
		"/orgs/swarm-routing/repos": `[
			{"name":"bridge","full_name":"swarm-routing/bridge"},
			{"name":"hush","full_name":"swarm-routing/hush","private":true},
			{"name":"papers","full_name":"swarm-routing/papers"},
			{"name":"old","full_name":"swarm-routing/old","archived":true}]`,
		o + "bridge":                 `{"name":"bridge","full_name":"swarm-routing/bridge"}`,
		o + "bridge/actions/secrets": `{"secrets":[{"name":"ZED"` + v + `},{"name":"ALPHA"` + v + `}]}`,
		o + "bridge/environments": `{"environments":[
			{"name":"gitlab-write","protection_rules":[
				{"type":"wait_timer","wait_timer":30},
				{"type":"required_reviewers","prevent_self_review":true,"reviewers":[
					{"type":"User","reviewer":{"login":"octo"}},{"type":"Team","reviewer":{"slug":"crew"}}]},
				{"type":"branch_policy"}],
			 "deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}},
			{"name":"a/b","protection_rules":[],"deployment_branch_policy":null},
			{"name":"rel","deployment_branch_policy":{"protected_branches":true}}]}`,
		o + "bridge/environments/gitlab-write/deployment-branch-policies": `{"branch_policies":[{"name":"main"}]}`,
		o + "bridge/environments/gitlab-write/secrets":                    `{"secrets":[{"name":"GITLAB_TOKEN"` + v + `}]}`,
		o + "bridge/environments/a%2Fb/secrets":                           `{"secrets":[]}`,
		o + "bridge/environments/rel/secrets":                             `{"secrets":[]}`,
		o + "hush/actions/secrets":                                        `{"secrets":[{"name":"HUSH_KEY"` + v + `}]}`,
		o + "hush/environments":                                           `{"environments":[{"name":"hush-env"}]}`,
		o + "papers/actions/secrets":                                      `{"secrets":[]}`,
		o + "papers/environments":                                         `{"environments":[]}`,
		"/orgs/swarm-routing/actions/secrets":                             `{"secrets":[{"name":"BOT_APP_ID"` + v + `}]}`,
		"/orgs/swarm-routing/installation": `{"app_slug":"bot","repository_selection":"all",
			"permissions":{"contents":"write","metadata":"read"}` + v + `}`,
	}
}

func testKey(t *testing.T) (*rsa.PrivateKey, string) {
	t.Helper()
	k, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	return k, string(pem.EncodeToMemory(&pem.Block{Type: "RSA PRIVATE KEY", Bytes: x509.MarshalPKCS1PrivateKey(k)}))
}

const declared = `{"app":"bot","repository_selection":"all","permissions":[
	{"title":"Contents","api":"contents","level":"write","used_by":["org-bot"]},
	{"title":"Metadata","api":"metadata","level":"read","reserved":"always granted"}]}`

type result struct {
	code           int
	stdout, stderr string
	json           string
	auth           map[string]string // path -> Authorization
}

func run(t *testing.T, rt map[string]string, decl, key string, extra ...string) result {
	t.Helper()
	res := result{auth: map[string]string{}}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" {
			t.Errorf("%s %s: the tool only reads", r.Method, r.URL)
		}
		p := r.URL.EscapedPath()
		res.auth[p] = r.Header.Get("Authorization")
		body, ok := rt[p]
		if !ok {
			w.WriteHeader(http.StatusForbidden)
			body = `{"message":"` + sentinel + `"}`
		}
		_, _ = w.Write([]byte(body))
	}))
	defer srv.Close()
	dir := t.TempDir()
	file, out := filepath.Join(dir, "decl.json"), filepath.Join(dir, "facts.json")
	if err := os.WriteFile(file, []byte(decl), 0o600); err != nil {
		t.Fatal(err)
	}
	env := map[string]string{"GH_TOKEN": "tok-" + sentinel, "BOT_APP_ID": "42", "BOT_APP_PRIVATE_KEY": key}
	var so, se bytes.Buffer
	args := append([]string{"report", "--declaration", file, "--json", out}, extra...)
	res.code = Main(args, func(k string) string { return env[k] }, srv.Client(), srv.URL, now, &so, &se)
	data, _ := os.ReadFile(out)
	res.stdout, res.stderr, res.json = so.String(), se.String(), string(data)
	return res
}

func (r result) all() string { return r.stdout + r.stderr + r.json }

func TestReport(t *testing.T) {
	_, key := testKey(t)
	r := run(t, routes(), declared, key)
	if r.code != 0 {
		t.Fatalf("exit %d\n%s%s", r.code, r.stdout, r.stderr)
	}
	for _, want := range []string{
		"| bridge | (repository) | | | | | ALPHA, ZED |",
		"| bridge | gitlab-write | octo, crew | prevented | 30 | main | GITLAB_TOKEN |",
		"| bridge | a/b | none | allowed | 0 | any | none |",
		"| bridge | rel | none | allowed | 0 | protected | none |",
		"| private repository 1 | 1 environments | | | | | 1 repository secrets |",
		"| private repository 2 | 0 environments |",
		"Organization secrets: BOT_APP_ID",
		"| `contents` | write | write | org-bot |",
		"| `metadata` | read | read | reserved |",
		"settings-facts: 3 repositories, 0 drift, 0 not read",
	} {
		if !strings.Contains(r.stdout, want) {
			t.Errorf("missing %q in\n%s", want, r.stdout)
		}
	}
	for _, hidden := range []string{"hush", "HUSH_KEY", "papers", "| old |"} {
		if strings.Contains(r.all(), hidden) {
			t.Errorf("%q is in the output", hidden)
		}
	}
	var f Facts
	if err := json.Unmarshal([]byte(r.json), &f); err != nil || len(f.Repositories) != 3 || f.Installation == nil {
		t.Errorf("the JSON artifact: %v %+v", err, f)
	}
	if got := run(t, routes(), declared, key, "--repos", "bridge"); got.code != 0 || !strings.Contains(got.stdout, "settings-facts: 1 repositories") {
		t.Errorf("--repos: exit %d\n%s", got.code, got.stdout)
	}
}

// No value may reach stdout, stderr or the artifact, whatever is readable.
func TestNoSecretValueInTheOutput(t *testing.T) {
	_, key := testKey(t)
	check := func(name string, r result) {
		t.Helper()
		body := strings.Split(key, "\n")[1]
		if s := r.all(); strings.Contains(s, sentinel) || strings.Contains(s, body) {
			t.Errorf("%s: a value is in the output\n%s", name, s)
		}
	}
	check("all readable", run(t, routes(), declared, key))
	for path := range routes() { // each call refused in turn, the sentinel in its error body
		rt := routes()
		delete(rt, path)
		r := run(t, rt, declared, key)
		check("without "+path, r)
		if path != "/repos/swarm-routing/bridge" && r.code != 1 {
			t.Errorf("without %s: exit %d, want 1", path, r.code)
		}
		rt[path] = `{"` + sentinel // an answer that is not JSON
		check("broken "+path, run(t, rt, declared, key))
	}
	check("a bad key", run(t, routes(), declared, sentinel))
	bad := string(pem.EncodeToMemory(&pem.Block{Type: "RSA PRIVATE KEY", Bytes: []byte(sentinel)}))
	if r := run(t, routes(), declared, bad); r.code != 1 || !strings.Contains(r.stderr, "not an RSA key") {
		t.Errorf("a PEM that is no key: exit %d %s", r.code, r.stderr)
	}
}

func TestUnread(t *testing.T) {
	_, key := testKey(t)
	rt := routes()
	delete(rt, "/repos/swarm-routing/bridge/environments/gitlab-write/secrets")
	delete(rt, "/repos/swarm-routing/hush/actions/secrets")
	r := run(t, rt, declared, key)
	for _, want := range []string{"- bridge: environment gitlab-write: secrets: HTTP 403", "- private repository 1: repository secrets: HTTP 403"} {
		if !strings.Contains(r.stdout, want) {
			t.Errorf("missing %q in\n%s", want, r.stdout)
		}
	}
	if r := run(t, routes(), declared, ""); r.code != 1 || !strings.Contains(r.stdout, "BOT_APP_PRIVATE_KEY is not set") {
		t.Errorf("no key: exit %d\n%s", r.code, r.stdout)
	}
	if r := run(t, routes(), declared, key, "--repos", "no-such-repo"); r.code != 1 || strings.Contains(r.all(), "no-such-repo") {
		t.Errorf("an unreadable --repos is not named: exit %d\n%s", r.code, r.all())
	}
}

func TestDrift(t *testing.T) {
	_, key := testKey(t)
	for name, c := range map[string]struct{ perms, want string }{
		"more":       {`"contents":"write","metadata":"read","pages":"write"`, "pages: write is granted, not declared"},
		"less":       {`"metadata":"read"`, "contents: write is declared, not granted"},
		"wider":      {`"contents":"admin","metadata":"read"`, "contents: admin is granted, write declared"},
		"narrower":   {`"contents":"read","metadata":"read"`, "contents: read is granted, write declared"},
		"none given": {``, "the App installation: no usable answer"},
	} {
		rt := routes()
		rt["/orgs/swarm-routing/installation"] = `{"app_slug":"bot","repository_selection":"all","permissions":{` + c.perms + `}}`
		if r := run(t, rt, declared, key); r.code != 1 || !strings.Contains(r.stdout, "- "+c.want) {
			t.Errorf("%s: exit %d\n%s", name, r.code, r.stdout)
		}
	}
	rt := routes()
	rt["/orgs/swarm-routing/installation"] = `{"app_slug":"other","repository_selection":"selected","permissions":{"contents":"write","metadata":"read"}}`
	r := run(t, rt, declared, key)
	if !strings.Contains(r.stdout, `the App is "other"`) || !strings.Contains(r.stdout, `installed on "selected"`) {
		t.Errorf("slug and selection:\n%s", r.stdout)
	}
	unnamed := strings.Replace(declared, `"api":"metadata"`, `"api":""`, 1)
	r = run(t, routes(), unnamed, key)
	if r.code != 1 || !strings.Contains(r.stdout, "metadata: read is granted, not declared") || !strings.Contains(r.stdout, "Metadata (read): declared without its API name") {
		t.Errorf("a row without an API name is drift: exit %d\n%s", r.code, r.stdout)
	}
}

func TestValidate(t *testing.T) {
	for want, decl := range map[string]string{
		"":                                declared,
		"needs either used_by or res":     strings.Replace(declared, `"used_by":["org-bot"]`, `"reserved":""`, 1),
		"needs either used_by or reserve": strings.Replace(declared, `"used_by":["org-bot"]`, `"used_by":["x"],"reserved":"y"`, 1),
		`level "none"`:                    strings.Replace(declared, `"read"`, `"none"`, 1),
		`api "contents" is there twice`:   strings.Replace(declared, `"api":"metadata"`, `"api":"contents"`, 1),
		`title "Contents"`:                strings.Replace(declared, `"title":"Metadata"`, `"title":"Contents"`, 1),
		"repository_selection":            strings.Replace(declared, `"all"`, `"some"`, 1),
		"unknown field":                   strings.Replace(declared, `"reserved"`, `"reservd"`, 1),
		"no permissions":                  `{"app":"bot","repository_selection":"all"}`,
	} {
		file := filepath.Join(t.TempDir(), "d.json")
		if err := os.WriteFile(file, []byte(decl), 0o600); err != nil {
			t.Fatal(err)
		}
		var so, se bytes.Buffer
		code := Main([]string{"validate", file}, os.Getenv, nil, "", now, &so, &se)
		if (code == 0) != (want == "") || !strings.Contains(se.String(), want) {
			t.Errorf("%q: exit %d %s", want, code, se.String())
		}
	}
	for _, args := range [][]string{nil, {"report"}, {"report", "--json"}, {"report", "--x", "y"}, {"validate"}} {
		if code := Main(args, os.Getenv, nil, "", now, &bytes.Buffer{}, &bytes.Buffer{}); code != 2 {
			t.Errorf("%v: exit %d, want 2", args, code)
		}
	}
}

func TestTokens(t *testing.T) {
	k, key := testKey(t)
	r := run(t, routes(), declared, key)
	if got := r.auth["/orgs/swarm-routing/actions/secrets"]; got != "Bearer tok-"+sentinel {
		t.Errorf("the facts are read with %q", got)
	}
	jwt := strings.TrimPrefix(r.auth["/orgs/swarm-routing/installation"], "Bearer ")
	parts := strings.Split(jwt, ".")
	if len(parts) != 3 {
		t.Fatalf("the installation is not read with a JWT: %q", jwt)
	}
	sum := sha256.Sum256([]byte(parts[0] + "." + parts[1]))
	sig, _ := base64.RawURLEncoding.DecodeString(parts[2])
	if err := rsa.VerifyPKCS1v15(&k.PublicKey, crypto.SHA256, sum[:], sig); err != nil {
		t.Error(err)
	}
	var c struct {
		Iat, Exp int64
		Iss      string
	}
	raw, _ := base64.RawURLEncoding.DecodeString(parts[1])
	if err := json.Unmarshal(raw, &c); err != nil || c.Iss != "42" || c.Iat != now.Unix()-60 || c.Exp != now.Unix()+540 {
		t.Errorf("claims %s: %v", raw, err)
	}
	pk8, err := x509.MarshalPKCS8PrivateKey(k)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := appJWT("42", string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: pk8})), now); err != nil {
		t.Error("PKCS#8:", err)
	}
}
