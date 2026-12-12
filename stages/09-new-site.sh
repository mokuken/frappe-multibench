#!/usr/bin/env bash
# Stage 09 (user): create the default site for each bench on its own MariaDB.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

SEC="$FRAPPE_ROOT/.secrets.env"
[ -f "$SEC" ] || die "missing $SEC (run stages/02-secrets.sh)"
# shellcheck disable=SC1090
. "$SEC"

mkdir -p "$FRAPPE_ROOT/logs"

for k in $(bench_list); do
  bench_meta "$k"
  [ -d "$B_DIR/apps/frappe" ] || { warn "$k not initialized; run stage 07 first"; continue; }
  use_node "$B_NODE"
  use_dbclient "$B_DBVER"
  cd "$B_DIR"

  if [ -d "sites/$B_SITE" ]; then
    ok "$k: site $B_SITE exists"
    continue
  fi

  rootvar="$(db_pw_var "$k")"; adminvar="$(admin_pw_var "$k")"
  log "$k: creating $B_SITE (db 127.0.0.1:$B_DBPORT)"
  bench new-site "$B_SITE" \
    --db-host 127.0.0.1 \
    --db-port "$B_DBPORT" \
    --db-root-username root \
    --db-root-password "${!rootvar}" \
    --admin-password "${!adminvar}" \
    --set-default 2>&1 | tee "$FRAPPE_ROOT/logs/new-site-$k.log"
done

ok "sites created"
