#!/usr/bin/env bash
# Stage 10 (user): fetch pinned apps and install them on each default site.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

mkdir -p "$FRAPPE_ROOT/logs"

for k in $(bench_list); do
  bench_meta "$k"
  apps="$B_APPS"
  if [ -z "$apps" ]; then
    ok "$k: no apps to install (Frappe only)"
    continue
  fi
  use_node "$B_NODE"
  use_dbclient "$B_DBVER"
  export UV_FIND_LINKS
  cd "$B_DIR"

  for spec in $apps; do
    app="${spec%%:*}"; branch="${spec##*:}"
    if [ -d "apps/$app" ]; then
      cur="$(git -C "apps/$app" describe --tags --always 2>/dev/null || echo unknown)"
      ok "$k: $app present ($cur)"
      [ "$cur" = "$branch" ] || die "$k: apps/$app is at $cur, expected $branch (remove apps/$app to refetch)"
    else
      # hrms 15.x cannot build against the auto-resolved frappe-ui; fetch without
      # assets, apply the pin/patch, then build (see stage 11).
      extra=(); [ "$app" = hrms ] && extra+=(--skip-assets)
      log "$k: get-app $app @ $branch ${extra[*]:-}"
      bench get-app "https://github.com/frappe/$app" --branch "$branch" "${extra[@]}" \
        2>&1 | tee "$FRAPPE_ROOT/logs/get-app-$k-$app.log"
      cur="$(git -C "apps/$app" describe --tags --exact-match 2>/dev/null || git -C "apps/$app" rev-parse --short HEAD)"
      [ "$cur" = "$branch" ] || die "$k: $app fetched at $cur, expected $branch"
    fi

    # HRMS 15.37.2 needs the frappe-ui/vite patch + a workspace build. HRMS 14
    # has no package workspace and ships its static assets in the repo.
    installed="$(bench --site "$B_SITE" list-apps 2>/dev/null | awk 'NF {print $1}')"
    if printf '%s\n' "$installed" | grep -Fxq -- "$app"; then
      ok "$k: $app already installed"
      continue
    fi

    if [ "$app" = hrms ] && [ "$k" = cri ]; then
      log "$k: applying HRMS frontend build fix"
      bash "$SELF_DIR/11-hrms-fix.sh" cri
    fi

    # Frappe v15 caches app_modules in Redis; clear it so sync_for() sees the app.
    bench --site "$B_SITE" clear-cache >/dev/null 2>&1 || true
    log "$k: install-app $app"
    logf="$FRAPPE_ROOT/logs/install-$k-$app.log"
    bench --site "$B_SITE" install-app "$app" 2>&1 | tee "$logf" | tail -n 3
    if tr '\r' '\n' < "$logf" | grep -qE 'An error occurred while installing|Traceback \(most recent call last\)'; then
      die "$k: install-app $app failed (see $logf)"
    fi
  done
  echo -n "    apps: "; bench --site "$B_SITE" list-apps 2>/dev/null | tr '\n' ' '; echo
done

ok "apps installed"
