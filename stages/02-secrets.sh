#!/usr/bin/env bash
# Stage 02 (user): generate DB root + site admin passwords (idempotent).
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

SEC="$FRAPPE_ROOT/.secrets.env"
mkdir -p "$FRAPPE_ROOT"
if [ -f "$SEC" ]; then
  ok "secrets already exist: $SEC"
else
  log "generating $SEC"
  umask 077
  {
    echo "# generated $(date -u +%FT%TZ)"
    echo "# MariaDB root passwords + site Administrator passwords"
    for k in $(bench_list); do
      echo "MARIADB_$(echo "$k" | tr 'a-z' 'A-Z')_ROOT=$(openssl rand -hex 16)"
      echo "ADMIN_$(echo "$k" | tr 'a-z' 'A-Z')_PASSWORD=$(openssl rand -hex 16)"
    done
  } > "$SEC"
fi
chmod 600 "$SEC"
ok "secrets ready ($(wc -l < "$SEC") lines, mode 600)"
