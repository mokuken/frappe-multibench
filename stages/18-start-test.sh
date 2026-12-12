#!/usr/bin/env bash
# Stage 18 (user): full `bench start` smoke test for every bench
# (web + socketio + watch + worker + scheduler) using the generated Procfile.
set -uo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

mkdir -p "$FRAPPE_ROOT/logs"
FAILED=0
PID=""
cleanup() {
  [ -n "$PID" ] || return 0
  kill -- -"$PID" 2>/dev/null || true
  sleep 1
  kill -9 -- -"$PID" 2>/dev/null || true
  wait "$PID" 2>/dev/null || true
  PID=""
}
trap cleanup EXIT

for k in $(bench_list); do
  bench_meta "$k"
  [ -x "$B_DIR/env/bin/python" ] || { warn "$k not initialized"; FAILED=1; continue; }
  use_node "$B_NODE"
  use_dbclient "$B_DBVER"
  cd "$B_DIR" || { warn "$k: cannot cd"; FAILED=1; continue; }

  LOG="$FRAPPE_ROOT/logs/start-$k.log"
  URL="http://127.0.0.1:$B_WEB"
  log "$k: bench start (web :$B_WEB, socketio :$B_SIO)"
  setsid bench start >"$LOG" 2>&1 &
  PID=$!

  ready=0
  for _ in $(seq 1 90); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 -H "Host: $B_SITE" "$URL/login" 2>/dev/null || true)"
    if [ "$code" = 200 ]; then ready=1; break; fi
    kill -0 "$PID" 2>/dev/null || break
    sleep 1
  done

  if [ "$ready" != 1 ]; then
    fail "  $k: web did not return 200 on :$B_WEB"
    tail -n 50 "$LOG" | sed 's/^/      /'
    cleanup
    FAILED=1
    continue
  fi

  login="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H "Host: $B_SITE" "$URL/login")"
  ping="$(curl -s --max-time 10 -H "Host: $B_SITE" "$URL/api/method/ping")"
  if ss -ltn 2>/dev/null | grep -q ":$B_SIO "; then sio=yes; else sio=no; fi
  workers="$(pgrep -fc 'bench worker' 2>/dev/null || true)"
  schedulers="$(pgrep -fc 'bench schedule' 2>/dev/null || true)"
  workers="${workers:-0}"; schedulers="${schedulers:-0}"

  printf '    %-8s login=%s ping=%s socketio=%s workers=%s schedulers=%s\n' \
    "$k" "$login" "$ping" "$sio" "$workers" "$schedulers"
  [ "$login" = 200 ] || { fail "  $k: /login is $login"; FAILED=1; }
  case "$ping" in *pong*) : ;; *) fail "  $k: ping response '$ping'"; FAILED=1 ;; esac
  [ "$sio" = yes ] || { fail "  $k: socketio :$B_SIO not listening"; FAILED=1; }
  [ "$workers" -ge 1 ] || { fail "  $k: no worker process"; FAILED=1; }
  [ "$schedulers" -ge 1 ] || { fail "  $k: no scheduler process"; FAILED=1; }

  echo "    -- $k log tail --"
  tail -n 8 "$LOG" | sed 's/^/      /'
  cleanup
done

if [ "$FAILED" -eq 0 ]; then ok "full-stack start test passed"; else die "full-stack start test failed"; fi
