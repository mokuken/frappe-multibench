#!/usr/bin/env bash
# Stage 14 (user): enable schedulers and print the final inventory.
set -uo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

for k in $(bench_list); do
  bench_meta "$k"
  [ -d "$B_DIR/apps/frappe" ] || continue
  use_node "$B_NODE"; use_dbclient "$B_DBVER"
  ( cd "$B_DIR" && bench --site "$B_SITE" enable-scheduler >/dev/null 2>&1 ) \
    && ok "$k: scheduler enabled" || warn "$k: could not enable scheduler"
done

echo
log "systemd units"
for k in "${BENCH_KEYS[@]}"; do
  for u in "frappe-mariadb-$k" "frappe-redis-$k-cache" "frappe-redis-$k-queue"; do
    printf '    %-30s %s\n' "$u" "$(systemctl is-active "$u" 2>/dev/null)"
  done
done

echo
log "benches"
for k in "${BENCH_KEYS[@]}"; do
  bench_meta "$k"
  printf '    %-8s %-14s site=%-16s web=%s db=%s\n' \
    "$k" "$B_FRAPPE" "$B_SITE" "$B_WEB" ":$B_DBPORT"
done

echo
log "storage"
du -sh "$FRAPPE_ROOT"/benches/* 2>/dev/null | sed 's/^/    /'
du -sh "$FRAPPE_ROOT"/services/mariadb/* 2>/dev/null | sed 's/^/    /'
df -h "$FRAPPE_ROOT" | tail -1 | sed 's/^/    /'
