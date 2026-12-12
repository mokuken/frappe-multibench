#!/usr/bin/env bash
# Stage 07 (user): bench init at the pinned framework tag; pin setuptools early.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

mkdir -p "$FRAPPE_ROOT/logs"

for k in $(bench_list); do
  bench_meta "$k"
  if [ -d "$B_DIR/apps/frappe" ]; then
    ok "$B_NAME already initialized"
    continue
  fi
  use_node "$B_NODE"
  export UV_FIND_LINKS
  log "bench init $B_NAME ($B_FRAPPE, python $B_PYVER)"
  bench init --frappe-branch "$B_FRAPPE" --python "$B_PY" --no-backups "$B_DIR" \
    2>&1 | tee "$FRAPPE_ROOT/logs/init-$B_KEY.log"

  # setuptools >= 81 removed pkg_resources; google-api-python-client needs it.
  if [ "$k" != cresco ]; then
    log "pinning setuptools 80.9.0 for $k"
    "$UV_BIN" pip install --quiet --python "$B_DIR/env/bin/python" 'setuptools==80.9.0'
  fi
  "$B_DIR/env/bin/python" -c "import frappe;print('  frappe',frappe.__version__)" 2>/dev/null || true
done

ok "benches initialized"
