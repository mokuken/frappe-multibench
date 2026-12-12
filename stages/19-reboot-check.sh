#!/usr/bin/env bash
# Stage 19 (user): cold-boot readiness check - systemd units, Redis PING and a
# real TCP SELECT 1 against every isolated database. Safe to run any time.
set -uo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

SEC="$FRAPPE_ROOT/.secrets.env"
[ -f "$SEC" ] || die "missing $SEC (run stage 02)"
# shellcheck disable=SC1090
. "$SEC"

READY=0
for i in $(seq 1 90); do
  ALL=1
  for k in $(bench_list); do
    bench_meta "$k"
    [ "$(systemctl is-active "frappe-mariadb-$k" 2>/dev/null)" = active ] || ALL=0
    [ "$(systemctl is-active "frappe-redis-$k-cache" 2>/dev/null)" = active ] || ALL=0
    [ "$(systemctl is-active "frappe-redis-$k-queue" 2>/dev/null)" = active ] || ALL=0
    [ "$(redis-cli -h 127.0.0.1 -p "$B_CACHE" ping 2>/dev/null)" = PONG ] || ALL=0
    [ "$(redis-cli -h 127.0.0.1 -p "$B_QUEUE" ping 2>/dev/null)" = PONG ] || ALL=0
    pwvar="$(db_pw_var "$k")"
    "$FRAPPE_ROOT/runtimes/mariadb/$B_DBVER/bin/mariadb" -h 127.0.0.1 -P "$B_DBPORT" \
      -u root -p"${!pwvar}" --connect-timeout=2 -N -e "select 1;" >/dev/null 2>&1 || ALL=0
  done
  if [ "$ALL" = 1 ]; then
    ok "all DB + Redis ready after ${i}s"
    READY=1
    break
  fi
  sleep 1
done
[ "$READY" = 1 ] || warn "not all services ready within 90s"

echo
echo "== units =="
for k in $(bench_list); do
  for u in "frappe-mariadb-$k" "frappe-redis-$k-cache" "frappe-redis-$k-queue"; do
    printf '    %-30s enabled=%-8s active=%s\n' "$u" \
      "$(systemctl is-enabled "$u" 2>/dev/null)" "$(systemctl is-active "$u" 2>/dev/null)"
  done
done

echo
echo "== listeners =="
ss -ltn 2>/dev/null | grep -E ':(331[3-6]|1311[3-6]|1111[3-6])\b' || true

echo
echo "== databases =="
for k in $(bench_list); do
  bench_meta "$k"
  pwvar="$(db_pw_var "$k")"
  printf '    %-8s ' "$k"
  "$FRAPPE_ROOT/runtimes/mariadb/$B_DBVER/bin/mariadb" -h 127.0.0.1 -P "$B_DBPORT" \
    -u root -p"${!pwvar}" -N -e "select concat(version(),' ',@@collation_server);" 2>/dev/null \
    || echo FAILED
done

[ "$READY" = 1 ] || exit 1
