#!/usr/bin/env bash
# Stage 12 (user): re-apply compatibility pins that a future bench op may undo.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

for k in llib aos cri; do
  bench_meta "$k"
  [ -x "$B_DIR/env/bin/python" ] || { warn "$k not initialized"; continue; }
  log "$k: setuptools 80.9.0 (provides pkg_resources)"
  "$UV_BIN" pip install --quiet --python "$B_DIR/env/bin/python" 'setuptools==80.9.0'
done

bench_meta llib
if [ -x "$B_DIR/env/bin/python" ]; then
  log "llib: numpy 1.26.4 (pandas 1.5.3 ABI)"
  "$UV_BIN" pip install --quiet --python "$B_DIR/env/bin/python" 'numpy==1.26.4'
fi

log "verifying imports"
bench_meta llib
"$B_DIR/env/bin/python" -c "import setuptools, pkg_resources, numpy, pandas; print('  llib ok', setuptools.__version__, numpy.__version__, pandas.__version__, pandas.DataFrame({'a':[1,2]}).sum().to_dict())" 2>/dev/null || warn "llib import check failed"
for k in aos cri; do
  bench_meta "$k"
  "$B_DIR/env/bin/python" -c "import setuptools, pkg_resources; print('  $k ok', setuptools.__version__)" 2>/dev/null || warn "$k import check failed"
done
bench_meta cresco
"$B_DIR/env/bin/python" -c "import frappe; print('  cresco frappe', frappe.__version__)" 2>/dev/null || warn "cresco import check failed"

ok "pins applied"
