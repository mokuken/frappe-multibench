#!/usr/bin/env bash
# Stage 16 (user): assert exact versions, ports, DB isolation, apps and schedulers.
# Exits non-zero on the first bench with any failed check (all checks still run).
set -uo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/versions.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

SEC="$FRAPPE_ROOT/.secrets.env"
[ -f "$SEC" ] || die "missing $SEC (run stage 02)"
# shellcheck disable=SC1090
. "$SEC"

FAILED=0
CHECKS=0
pass() { CHECKS=$((CHECKS + 1)); printf '    %s ok %s %s\n' "$C_GREEN" "$C_RESET" "$*"; }
fail() { CHECKS=$((CHECKS + 1)); FAILED=1; printf '    %sFAIL%s %s\n' "$C_RED" "$C_RESET" "$*" >&2; }
check_eq() { # label expected actual
  if [ "$2" = "$3" ]; then pass "$1: $3"; else fail "$1: expected '$2', got '$3'"; fi
}
check_has() { # label needle haystack
  if printf '%s' "$3" | grep -Fxq -- "$2"; then pass "$1: $2"; else fail "$1: missing '$2'"; fi
}

for k in $(bench_list); do
  bench_meta "$k"
  echo
  echo "============================================================"
  echo "== $k-bench ($B_FRAPPE) =="

  if [ ! -x "$B_DIR/env/bin/python" ]; then
    fail "$k: bench not initialized ($B_DIR)"
    continue
  fi

  use_node "$B_NODE" >/dev/null 2>&1 || fail "$k: node $B_NODE unavailable"
  use_dbclient "$B_DBVER"
  cd "$B_DIR" || { fail "$k: cannot cd $B_DIR"; continue; }

  # --- runtimes ---------------------------------------------------------
  nodever="$(node -v 2>/dev/null)"
  check_eq "$k node" "v$B_NODE" "$nodever"
  pyver="$("$B_DIR/env/bin/python" -c 'import platform; print(platform.python_version())' 2>/dev/null)"
  check_eq "$k python" "$B_PYVER" "$pyver"

  # --- framework + app versions ----------------------------------------
  expected_frappe="${B_FRAPPE#v}"
  actual_frappe="$("$B_DIR/env/bin/python" -c 'import frappe; print(frappe.__version__)' 2>/dev/null)"
  check_eq "$k frappe" "$expected_frappe" "$actual_frappe"

  for spec in $B_APPS; do
    app="${spec%%:*}"; want="${spec##*:}"; want="${want#v}"
    got="$("$B_DIR/env/bin/python" -c "import $app; print(getattr($app, '__version__', ''))" 2>/dev/null)"
    check_eq "$k $app" "$want" "$got"
  done

  # --- database ---------------------------------------------------------
  pwvar="$(db_pw_var "$k")"; pw="${!pwvar}"
  dbinfo="$("$FRAPPE_ROOT/runtimes/mariadb/$B_DBVER/bin/mariadb" \
    -h 127.0.0.1 -P "$B_DBPORT" -u root -p"$pw" --connect-timeout=5 -N -B \
    -e "select concat(version(),'|',@@collation_server);" 2>/dev/null)"
  dbver="${dbinfo%%|*}"; dbcoll="${dbinfo##*|}"
  if [[ "$dbver" == "$B_DBVER"* ]]; then pass "$k mariadb: $dbver"; else fail "$k mariadb: expected $B_DBVER.*, got '$dbver'"; fi
  check_eq "$k collation" "utf8mb4_unicode_ci" "$dbcoll"

  packet="$("$FRAPPE_ROOT/runtimes/mariadb/$B_DBVER/bin/mariadb" \
    -h 127.0.0.1 -P "$B_DBPORT" -u root -p"$pw" --connect-timeout=5 -N -B \
    -e "select @@global.max_allowed_packet;" 2>/dev/null)"
  if [ "${packet:-0}" -ge "$MARIADB_MAX_ALLOWED_PACKET_BYTES" ]; then
    pass "$k max_allowed_packet: $packet"
  else
    fail "$k max_allowed_packet: expected >= $MARIADB_MAX_ALLOWED_PACKET_BYTES, got '${packet:-?}'"
  fi

  # --- site -------------------------------------------------------------
  ping="$(bench --site "$B_SITE" execute frappe.ping 2>/dev/null | tail -1 | tr -d '"')"
  check_eq "$k site ping" "pong" "$ping"

  apps="$(bench --site "$B_SITE" list-apps 2>/dev/null)"
  app_names="$(printf '%s\n' "$apps" | awk 'NF {print $1}')"
  check_has "$k apps" "frappe" "$app_names"
  for spec in $B_APPS; do
    check_has "$k apps" "${spec%%:*}" "$app_names"
  done

  if "$B_DIR/env/bin/python" - "$B_DIR/sites/$B_SITE/site_config.json" <<'PY' 2>/dev/null
import json, sys
raise SystemExit(0 if not json.load(open(sys.argv[1])).get("pause_scheduler") else 1)
PY
  then pass "$k scheduler enabled"; else fail "$k scheduler paused/missing (run bench enable-scheduler)"; fi

  # --- isolated ports in common_site_config ----------------------------
  if ! "$B_DIR/env/bin/python" - "$B_DIR/sites/common_site_config.json" "$B_WEB" "$B_SIO" "$B_CACHE" "$B_QUEUE" "$B_DBPORT" <<'PY'
import json, sys
f, web, sio, cache, queue, db = sys.argv[1:7]
c = json.load(open(f))
want = {
    "webserver_port": int(web),
    "socketio_port": int(sio),
    "redis_cache": f"redis://127.0.0.1:{cache}",
    "redis_queue": f"redis://127.0.0.1:{queue}",
    "db_port": str(db),
}
bad = {k: (v, c.get(k)) for k, v in want.items() if c.get(k) != v}
if bad:
    print("  mismatched:", bad)
    raise SystemExit(1)
PY
  then fail "$k common_site_config ports"; else pass "$k common_site_config ports"; fi

  # --- systemd units + Redis -------------------------------------------
  for u in "frappe-mariadb-$k" "frappe-redis-$k-cache" "frappe-redis-$k-queue"; do
    check_eq "$u active" "active" "$(systemctl is-active "$u" 2>/dev/null)"
  done
  check_eq "$k redis-cache PING" "PONG" "$(redis-cli -h 127.0.0.1 -p "$B_CACHE" ping 2>/dev/null)"
  check_eq "$k redis-queue PING" "PONG" "$(redis-cli -h 127.0.0.1 -p "$B_QUEUE" ping 2>/dev/null)"
done

echo
if [ "$FAILED" -eq 0 ]; then
  ok "all $CHECKS checks passed"
  exit 0
else
  die "verification failed ($CHECKS checks; see FAIL lines above)"
fi
