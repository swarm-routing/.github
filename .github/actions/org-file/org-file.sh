#!/usr/bin/env bash
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
#
# The org's one download of a file of swarm-routing/.github (#1391), for the
# reusable workflows, whose jobs run in a caller's checkout.
# raw.githubusercontent.com answers 503 for minutes at a time (#1359): retried
# for four minutes, every 15 s. An error that a retry cannot clear (a 404)
# fails at once. The step's timeout-minutes stays above four per file.
#
#   org-file.sh ruff.toml ruff.toml                  # PATH OUT, at main
#   org-file.sh tools/versions.env "$src" "$sha"     # at a commit
#   org-file.sh --check [ROOT]  # no workflow or action downloads one another way
#   org-file.sh --self-test     # the same curl options against a local server
set -euo pipefail

# plain variables, not the environment's: only the self-test sets others
base=https://raw.githubusercontent.com/swarm-routing/.github
proto='=https'
delay=15

fetch() {  # PATH OUT [REF]
  curl --proto "$proto" --tlsv1.2 -fsSL --retry 20 --retry-delay "$delay" --retry-max-time 240 \
    --retry-connrefused --max-time 30 -o "$2" "$base/${3:-main}/$1"
}

check_workflows() {  # [ROOT]
  local bad
  [ -d "${1:-.}/.github" ] || { echo "org-file: no .github directory in ${1:-.}" >&2; return 2; }
  # every file there: an action may keep its download in a helper of any language
  bad=$(cd "${1:-.}"; grep -rnIs "raw\.githubusercontent\.com" .github/workflows .github/actions \
    | grep -v '^\.github/actions/org-file/') || true
  [ -n "$bad" ] || return 0
  echo "$bad"
  echo "::error::download a file of swarm-routing/.github with org-file.sh, it holds the retries (#1391)"
  return 1
}

self_test() {
  local tmp port
  tmp=$(mktemp -d)
  # shellcheck disable=SC2064  # tmp is this call's
  trap "kill \$(cat '$tmp/pid' 2> /dev/null) 2> /dev/null || true; rm -rf '$tmp'" EXIT
  # /<ref>/busy answers 503 twice, then the file; /<ref>/gone always 404
  cat > "$tmp/server.py" <<'PY'
import http.server, sys

class Handler(http.server.BaseHTTPRequestHandler):
    seen = 0

    def do_GET(self):
        with open(sys.argv[1], "a") as fh:
            fh.write(self.path + "\n")
        code = 404 if self.path.endswith("/gone") else 200
        if self.path.endswith("/busy"):
            Handler.seen += 1
            code = 503 if Handler.seen <= 2 else 200
        body = b"the file\n" if code == 200 else b"an error page\n"
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

http.server.HTTPServer(("127.0.0.1", int(sys.argv[2])), Handler).serve_forever()
PY
  port=$(python3 -I -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
  base="http://127.0.0.1:$port" proto='=http' delay=1
  check() {  # name path want-rc want-requests [ref]
    local rc=0
    rm -f "$tmp/out"; : > "$tmp/log"
    fetch "$2" "$tmp/out" ${5:+"$5"} 2> "$tmp/err" || rc=$?
    if [ "$rc" != "$3" ] || [ "$(grep -cx "/${5:-main}/$2" "$tmp/log")" != "$4" ]; then
      echo "self-test: FAIL $1 (rc $rc)"; cat "$tmp/log" "$tmp/err"; exit 1
    fi
    if [ "$rc" = 0 ] && [ "$(cat "$tmp/out")" != "the file" ]; then
      echo "self-test: FAIL $1: another text"; exit 1
    fi
  }
  # nothing listens yet: a refused connection is retried too
  (sleep 2; echo "$BASHPID" > "$tmp/pid"; exec python3 -I "$tmp/server.py" "$tmp/log" "$port") &
  check "a refused connection is retried" file 0 1
  check "a 503 that ends is retried" busy 0 3
  check "a 404 fails at once" gone 22 1
  check "a commit is read at that commit" file 0 1 0123abc
  # the live options: https only
  proto='=https'
  if fetch file "$tmp/out" 2> /dev/null; then echo "self-test: FAIL http is not refused"; exit 1; fi
  mkdir -p "$tmp/root/.github/workflows" "$tmp/root/.github/actions/org-file"
  echo "$base raw.githubusercontent.com" > "$tmp/root/.github/actions/org-file/org-file.sh"
  echo 'run: org-file.sh ruff.toml ruff.toml' > "$tmp/root/.github/workflows/a.yml"
  check_workflows "$tmp/root" || { echo "self-test: FAIL a workflow with org-file.sh is refused"; exit 1; }
  echo 'run: curl https://raw.githubusercontent.com/o/r/main/f' > "$tmp/root/.github/workflows/b.yml"
  if check_workflows "$tmp/root" > "$tmp/out" || ! grep -q '^\.github/workflows/b.yml:1:' "$tmp/out"; then
    echo "self-test: FAIL a plain download is not refused"; exit 1
  fi
  rm "$tmp/root/.github/workflows/b.yml"; mkdir "$tmp/root/.github/actions/x"
  echo 'urlretrieve("https://raw.githubusercontent.com/o/r/main/f", "f")' > "$tmp/root/.github/actions/x/fetch.py"
  if check_workflows "$tmp/root" > "$tmp/out" || ! grep -q '^\.github/actions/x/fetch.py:1:' "$tmp/out"; then
    echo "self-test: FAIL a download in an action's Python helper is not refused"; exit 1
  fi
  echo "self-test: PASS"
}

case ${1:-} in
  --self-test) self_test; exit ;;
  --check) check_workflows "${2:-.}"; exit ;;
esac
case $# in
  2 | 3) fetch "$@"; exit ;;
esac
echo "usage: org-file.sh PATH OUT [REF] | --check [ROOT] | --self-test" >&2
exit 2
