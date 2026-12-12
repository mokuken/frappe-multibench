#!/usr/bin/env bash
# Stage 11 (user, called by 10-apps for cri): make HRMS 15.37.2 buildable.
#
# frappe-ui drifts to an ESM-only release that blocks HRMS's deep src/ imports
# and requires a mandatory buildConfig.indexHtmlPath. Pin to 0.1.120 (newest CJS
# build with vite/ + all deep paths), load Vite configs as ESM, and disable the
# newer plugin. Idempotent; builds frontend + roster + the app bundle.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

BENCH="${1:-cri}"
[ "$BENCH" = cri ] || die "the HRMS 15 frappe-ui patch only applies to the cri bench"
bench_meta "$BENCH"
[ -d "$B_DIR/apps/hrms" ] || die "hrms not fetched in $BENCH bench"
use_node "$B_NODE"
cd "$B_DIR/apps/hrms"

python3 - <<'PY'
import json
PIN = "0.1.120"
root = "package.json"
d = json.load(open(root))
d.setdefault("resolutions", {})["frappe-ui"] = PIN
json.dump(d, open(root, "w"), indent=2); open(root, "a").write("\n")
for p in ("frontend/package.json", "roster/package.json"):
    d = json.load(open(p))
    d.setdefault("resolutions", {})["frappe-ui"] = PIN
    if "frappe-ui" in d.get("dependencies", {}):
        d["dependencies"]["frappe-ui"] = PIN
    json.dump(d, open(p, "w"), indent=2); open(p, "a").write("\n")
print("  pinned frappe-ui ->", PIN)
PY

for d in frontend roster; do
  [ -f "$d/vite.config.js" ] && [ ! -f "$d/vite.config.mjs" ] && mv "$d/vite.config.js" "$d/vite.config.mjs"
  f="$d/vite.config.mjs"
  if [ -f "$f" ] && ! grep -q "buildConfig: false" "$f"; then
    sed -i 's/frappeui()/frappeui({ buildConfig: false })/g' "$f"
    ok "patched $f"
  fi
done

log "yarn install (hrms workspace)"
yarn install --ignore-scripts >/tmp/hrms-root-install.log 2>&1 || {
  tail -20 /tmp/hrms-root-install.log; die "hrms yarn install failed"; }
python3 -c "import json;v=json.load(open('node_modules/frappe-ui/package.json'))['version'];print('  frappe-ui',v);assert v=='0.1.120'"

for d in frontend roster; do
  log "building hrms $d"
  ( cd "$d" && yarn build ) >"/tmp/hrms-$d-build.log" 2>&1 || {
    tail -25 "/tmp/hrms-$d-build.log"; die "hrms $d build failed"; }
done

log "bench build --app hrms"
cd "$B_DIR"
bench build --app hrms >"$FRAPPE_ROOT/logs/build-$BENCH-hrms.log" 2>&1 || {
  tail -25 "$FRAPPE_ROOT/logs/build-$BENCH-hrms.log"; die "bench build hrms failed"; }
ok "hrms buildable"
