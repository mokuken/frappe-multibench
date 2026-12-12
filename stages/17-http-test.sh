#!/usr/bin/env bash
# Stage 17 (user): web-only HTTP smoke test for every bench (no socketio/worker).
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

  LOG="$FRAPPE_ROOT/logs/http-$k.log"
  URL="http://127.0.0.1:$B_WEB"
  log "$k: bench serve --port $B_WEB"
  setsid bench serve --port "$B_WEB" --noreload >"$LOG" 2>&1 &
  PID=$!

  ready=0
  for _ in $(seq 1 60); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 -H "Host: $B_SITE" "$URL/login" 2>/dev/null || true)"
    if [ "$code" = 200 ]; then ready=1; break; fi
    kill -0 "$PID" 2>/dev/null || break
    sleep 1
  done

  if [ "$ready" != 1 ]; then
    fail "  $k: web did not return 200 on :$B_WEB"
    tail -n 30 "$LOG" | sed 's/^/      /'
    cleanup
    FAILED=1
    continue
  fi

  login="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H "Host: $B_SITE" "$URL/login")"
  ping="$(curl -s --max-time 10 -H "Host: $B_SITE" "$URL/api/method/ping")"
  root="$(curl -sL -o /dev/null -w '%{http_code}' --max-time 10 -H "Host: $B_SITE" "$URL/")"

  printf '    %-8s login=%s ping=%s root=%s\n' "$k" "$login" "$ping" "$root"
  [ "$login" = 200 ] || { fail "  $k: /login is $login"; FAILED=1; }
  case "$ping" in *pong*) : ;; *) fail "  $k: ping response '$ping'"; FAILED=1 ;; esac
  [ "$root" = 200 ] || { fail "  $k: / is $root"; FAILED=1; }

  cleanup
done

if [ "$FAILED" -eq 0 ]; then ok "HTTP smoke test passed"; else die "HTTP smoke test failed"; fi
