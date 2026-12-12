#!/usr/bin/env bash
# Stage 13 (user): run `bench migrate` on every site.
set -uo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

mkdir -p "$FRAPPE_ROOT/logs"
failed=0; rcs=""
for k in $(bench_list); do
  bench_meta "$k"
  [ -d "$B_DIR/apps/frappe" ] || { warn "$k not initialized"; continue; }
  use_node "$B_NODE"; use_dbclient "$B_DBVER"; export UV_FIND_LINKS
  cd "$B_DIR"
  log "$k: migrate"
  bench --site "$B_SITE" migrate >"$FRAPPE_ROOT/logs/migrate-$k.log" 2>&1
  rc=$?
  rcs="$rcs $k=$rc"
  tr '\r' '\n' < "$FRAPPE_ROOT/logs/migrate-$k.log" | grep -viE '^\s*$' | tail -n 5
  [ "$rc" -eq 0 ] || { warn "$k migrate exit $rc (see logs/migrate-$k.log)"; failed=1; }
done
log "migrate summary:$rcs"
exit "$failed"
