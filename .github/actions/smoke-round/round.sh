#!/usr/bin/env bash
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
#
# One round of the image check's smoke (#1461), in the directory with
# plan.json: `round.sh run` reads the cells' state once a minute and dispatches
# those not sent yet, up to the plan's cap. When every cell has finished it
# collects them, writes verdicts.txt and sets SMOKE_DONE=true for the job. When
# the round's time is over it exits 0 without that, and the next round goes on
# from ns3-campaign's own log with a new token: the bot's App token lives one
# hour, and the cells can wait longer than that for a runner.
# It fails when a cell did not succeed, when a dispatch is refused, and when a
# second read in a row is refused with 401: a token that new does not recover,
# so waiting on would only hold the runner. Any other failed read is tried again.
#
#   round.sh run
#   round.sh --self-test     # a fake ns3-campaign
#
# ROUND_SECONDS (2820), ROUND_POLL (60) and CAMPAIGN are set by the self-test.
set -euo pipefail

round() {
  local end=$((SECONDS + ${ROUND_SECONDS:-2820})) refused=0
  local -a campaign
  read -ra campaign <<< "${CAMPAIGN:-python3 -m ns3_tool.campaign}"
  while :; do
    if "${campaign[@]}" status plan.json > status.new 2> status.err; then
      mv status.new status.txt  # a failed read leaves the last good one
      cat status.err
      : > status.err
      refused=0
      if grep -q $'\tnot-dispatched$' status.txt; then
        # without --wait it returns at the cap; the cells left are sent by a later pass
        "${campaign[@]}" dispatch plan.json || return 1
      elif ! grep -qE $'\t(queued|in_progress|waiting|pending|requested)$' status.txt; then
        break
      fi
    else
      tail -n 1 status.err
      if grep -q 'HTTP 401' status.err; then
        refused=$((refused + 1))
        if [ "$refused" -ge 2 ]; then
          echo "::error::the bot token is refused (HTTP 401) twice in a row: not waiting any longer"
          return 1
        fi
      else
        refused=0
      fi
    fi
    if [ "$SECONDS" -ge "$end" ]; then
      echo "this round's time is over, cells are not finished: the next round goes on with a new token"
      [ ! -s status.err ] || echo "::warning::the last read failed: $(tail -n 1 status.err)"
      return 0
    fi
    sleep "${ROUND_POLL:-60}"
  done
  cat status.txt
  if grep -qv $'\tsuccess$' status.txt; then
    echo "::error::cells that did not succeed:"
    grep -v $'\tsuccess$' status.txt
    return 1
  fi
  "${campaign[@]}" collect plan.json --out cells || return 1
  "${campaign[@]}" verdicts plan.json --dir cells > verdicts.txt || return 1
  cat verdicts.txt
  echo "SMOKE_DONE=true" >> "$GITHUB_ENV"
}

self_test() {
  local tmp rc
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' RETURN
  # a fake ns3-campaign: each `status` takes the next line of $tmp/script, one word per cell,
  # or an HTTP code; the last line repeats
  cat > "$tmp/campaign" <<'SH'
#!/usr/bin/env bash
echo "$*" >> calls
case $1 in
  dispatch) [ ! -e refuse ] || exit 1 ;;
  status)
    line=$(head -n 1 script)
    [ "$(wc -l < script)" -le 1 ] || { tail -n +2 script > rest; mv rest script; }
    case $line in [0-9]*) echo "Traceback" >&2; echo "RuntimeError: rest GET x: HTTP $line: y" >&2; exit 1 ;; esac
    n=0; for s in $line; do n=$((n + 1)); printf 'c%s\t%s\t%s\n' "$n" "$n" "$s"; done
    echo "summary: $line" >&2 ;;
  verdicts) echo "verdict line" ;;
esac
SH
  chmod +x "$tmp/campaign"
  export CAMPAIGN="$tmp/campaign" ROUND_POLL=0 GITHUB_ENV="$tmp/env"
  start() { rm -f "$tmp"/{calls,refuse,env,verdicts.txt}; : > "$tmp/env"; printf '%s\n' "$@" > "$tmp/script"; }
  check() {  # name seconds want-rc want-done(true|false) want-dispatches
    rc=0; (cd "$tmp" && ROUND_SECONDS=$2 round) > "$tmp/out" 2>&1 || rc=$?
    if ! { [ "$rc" = "$3" ] && [ "$(grep -cx SMOKE_DONE=true "$tmp/env")" = "$([ "$4" = true ] && echo 1 || echo 0)" ] \
           && [ "$(grep -c '^dispatch plan.json$' "$tmp/calls")" = "$5" ]; }; then
      echo "self-test: FAIL $1 (rc $rc)"; cat "$tmp/out" "$tmp/calls" "$tmp/env"; exit 1
    fi
  }
  start "not-dispatched not-dispatched" "success not-dispatched" "in_progress queued" "success success"
  check "dispatches until every cell is sent, then waits" 60 0 true 2
  grep -qx 'verdict line' "$tmp/verdicts.txt" || { echo "self-test: FAIL no verdicts.txt"; exit 1; }
  start "in_progress success"
  check "a round ends with cells running" 0 0 false 0
  check "so does the next" 0 0 false 0
  echo "success success" > "$tmp/script"
  check "the round after them finishes" 0 0 true 0
  start "in_progress" 401 401 "success"
  check "a second 401 in a row ends it" 60 1 false 0
  grep -q '::error::the bot token is refused' "$tmp/out" || { echo "self-test: FAIL no ::error::"; exit 1; }
  [ "$(grep -c ^status "$tmp/calls")" = 3 ] || { echo "self-test: FAIL it polled on"; exit 1; }
  start 401 502 401 "in_progress" 401 502 502 "success"
  check "single 401s and other failures are read again" 60 0 true 0
  start "success failure"
  check "a cell that failed" 60 1 false 0
  start "in_progress success" 502
  check "a round that ends on failed reads" 2 0 false 0
  grep -qx $'c1\t1\tin_progress' "$tmp/status.txt" || { echo "self-test: FAIL the last good status is lost"; exit 1; }
  grep -q '::warning::the last read failed: RuntimeError: rest GET x: HTTP 502' "$tmp/out" \
    || { echo "self-test: FAIL the last error is not named"; cat "$tmp/out"; exit 1; }
  start "not-dispatched" "success"; : > "$tmp/refuse"
  check "a refused dispatch" 60 1 false 1
  echo "self-test: PASS"
}

case ${1:-} in
  --self-test) self_test ;;
  run) round ;;
  *) echo "usage: round.sh run | --self-test" >&2; exit 2 ;;
esac
