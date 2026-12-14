#!/usr/bin/env bash
# Installer for the isolated Frappe platform + Frappe Multibench web UI.
#
# Prepares system packages, runtimes, MariaDB tarballs and the manager
# virtualenv, but creates NO benches. Create and manage benches from the web UI.
#
#   ./setup.sh                     # platform only (clean; no benches)
#   ./setup.sh --install-helper    # platform + authorize the manager helper
#   ./setup.sh --check             # preflight + print the plan, change nothing
#   ./setup.sh --only 03-mariadb
#   ./setup.sh --root /srv/frappe --user alice
#
# Stages are idempotent: re-running skips anything already provisioned.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Platform stages prepare everything a bench needs, but create no bench itself.
PLATFORM_STAGES=(
  00-system
  01-runtimes
  03-mariadb
  20-manager
)
ROOT_STAGES=" 00-system "

OPT_ROOT=""; OPT_USER=""; ONLY=""; FROM=""; SKIP=""; CHECK=0; INSTALL_HELPER=0

usage() {
  cat <<'EOF'
Frappe platform + manager installer (Ubuntu 26.04 / WSL2)

Usage: ./setup.sh [options]

  Prepares the platform only. Benches are created later from the web UI.

  --check              Run preflight and print the stage plan; change nothing.
  --root DIR           Install root (default: $HOME/frappe).
  --user USER          Account that owns benches (default: invoking user / SUDO_USER).
  --only LIST          Comma-separated stages to run.
  --from STAGE         Start at STAGE.
  --skip LIST          Comma-separated stages to skip.
  --install-helper     Also install the manager's root helper + sudoers rule.
  -h, --help           Show this help.

Stages:
  00-system     APT packages, wkhtmltopdf, ~/frappe tree
  01-runtimes   uv + Python, nvm + Node, bench CLI, vendored wheels
  03-mariadb    MariaDB runtime tarballs (no per-bench instances)
  20-manager    manager virtualenv + dependencies

After the install:
  ./manager.sh --install-sudoers   # once: enables create/start/stop/delete
  ./manager.sh                     # http://127.0.0.1:8090
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --root) OPT_ROOT="${2:?--root needs a value}"; shift 2 ;;
    --user) OPT_USER="${2:?--user needs a value}"; shift 2 ;;
    --only) ONLY="${2:?--only needs a value}"; shift 2 ;;
    --from) FROM="${2:?--from needs a value}"; shift 2 ;;
    --skip) SKIP="${2:?--skip needs a value}"; shift 2 ;;
    --check) CHECK=1; shift ;;
    --install-helper) INSTALL_HELPER=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

[ -n "$OPT_ROOT" ] && case "$OPT_ROOT" in
  "~") export FRAPPE_ROOT="$HOME" ;;
  "~/"*) export FRAPPE_ROOT="$HOME/${OPT_ROOT:2}" ;;
  *) export FRAPPE_ROOT="$OPT_ROOT" ;;
esac
[ -n "$OPT_USER" ] && export SETUP_USER="$OPT_USER"

ACTIVE_STAGES=("${PLATFORM_STAGES[@]}")

# shellcheck disable=SC1091
. "$REPO_ROOT/lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/versions.sh"

csv_to_space() { echo "${1//,/ }"; }
in_list() { local needle="$1" list=" $2 "; [[ "$list" == *" $needle "* ]]; }

preflight() {
  log "preflight"
  local os; os="$( (. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-unknown}") )"
  printf '    %-9s %s\n' "distro:" "$os"
  printf '    %-9s %s\n' "arch:" "$(uname -m)"
  getent passwd "$SETUP_USER" >/dev/null 2>&1 || die "user does not exist: $SETUP_USER"
  printf '    %-9s %s (%s)\n' "user:" "$SETUP_USER" "$SETUP_HOME"
  printf '    %-9s %s\n' "root:" "$FRAPPE_ROOT"
  printf '    %-9s %s\n' "repo:" "$REPO_ROOT"
  case "$os" in *26.04*) : ;; *) warn "expected Ubuntu 26.04; continuing anyway" ;; esac
  [ "$(uname -m)" = x86_64 ] || warn "MariaDB tarballs are x86_64; $(uname -m) needs a matching build"
  local avail=""
  avail=$(df -BG --output=avail "$(dirname "$FRAPPE_ROOT")" 2>/dev/null | tail -1 | tr -dc '0-9')
  printf '    %-9s %s\n' "disk free:" "${avail:-?}G"
  if [ -n "$avail" ] && [ "$avail" -lt 6 ]; then
    warn "less than 6G free; the platform needs ~4-6G (each bench adds ~2-3G)"
  fi
  if [ "$(ps -p 1 -o comm= 2>/dev/null)" != systemd ]; then
    die "systemd is not PID 1. In WSL, set '[boot] systemd=true' in /etc/wsl.conf, run 'wsl --shutdown', then retry."
  fi
  if ! is_root && ! sudo -n true 2>/dev/null; then
    warn "sudo will request your password for the root stage (00-system)"
  fi
  printf '    %-9s %s\n' "mode:" "platform only (no benches)"
  local c
  for c in git curl systemctl apt-get; do command -v "$c" >/dev/null 2>&1 || die "missing command: $c"; done
  if curl -fsS -m 8 -o /dev/null https://github.com 2>/dev/null; then
    printf '    %-9s %s\n' "network:" "ok"
  else
    warn "github.com not reachable (needed for git clones + tarballs)"
  fi
}

selected_stages() {
  local st started=0
  if [ -n "$ONLY" ]; then printf '%s\n' $(csv_to_space "$ONLY"); return; fi
  for st in "${ACTIVE_STAGES[@]}"; do
    if [ -n "$FROM" ]; then
      [ "$st" = "$FROM" ] && started=1
      [ "$started" = 1 ] || continue
    fi
    if [ -n "$SKIP" ] && in_list "$st" "$(csv_to_space "$SKIP")"; then continue; fi
    echo "$st"
  done
}

validate_selection() {
  local active=" ${ACTIVE_STAGES[*]} " st
  if [ -n "$ONLY" ]; then
    for st in $(csv_to_space "$ONLY"); do
      in_list "$st" "$active" || die "stage '$st' is not in the active set ($active)"
    done
  fi
  if [ -n "$FROM" ]; then
    in_list "$FROM" "$active" || die "stage '$FROM' is not in the active set ($active)"
    local found=0
    for st in "${ACTIVE_STAGES[@]}"; do [ "$st" = "$FROM" ] && found=1; done
    [ "$found" = 1 ] || die "unknown stage: $FROM"
  fi
}

validate_selection
preflight

if [ "$CHECK" = 1 ]; then
  log "plan (idempotent; each stage skips finished work)"
  selected_stages | sed 's/^/    /'
  exit 0
fi

while read -r st; do
  [ -n "$st" ] || continue
  script="$REPO_ROOT/stages/$st.sh"
  [ -f "$script" ] || die "missing stage script: $script"
  log "==================== $st ===================="
  if in_list "$st" "$ROOT_STAGES"; then
    run_as_root bash "$script"
  else
    run_as_user bash "$script"
  fi
done < <(selected_stages)

if [ "$INSTALL_HELPER" = 1 ]; then
  if is_root; then
    warn "--install-helper must run as your normal user; skipping helper install"
  else
    log "installing Frappe Multibench root helper"
    bash "$REPO_ROOT/manager.sh" --install-sudoers
  fi
fi

log "install complete"
cat <<EOF

  Platform ready. No benches were created.
  Root : $FRAPPE_ROOT

  Start Frappe Multibench:
    ./manager.sh --install-sudoers   # once: enables create/start/stop/delete
    ./manager.sh                     # http://127.0.0.1:8090

  Then create a bench from a v11/v12/v13/v14/v15/v16 preset in the web UI.

EOF
