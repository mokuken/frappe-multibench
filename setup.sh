#!/usr/bin/env bash
# One-shot installer for four isolated Frappe benches on Ubuntu 26.04 (WSL2).
#
#   ./setup.sh                 # install everything, then verify
#   ./setup.sh --check         # preflight + print the plan, change nothing
#   ./setup.sh --only 16-verify
#   ./setup.sh --from 07-bench-init
#   ./setup.sh --skip 13-migrate
#   ./setup.sh --root /srv/frappe --user alice
#   ./setup.sh --tests         # also run web + full-stack smoke tests
#
# Stages are idempotent: re-running skips anything already provisioned.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

ALL_STAGES=(
  00-system
  01-runtimes
  02-secrets
  03-mariadb
  04-redis
  05-units
  06-db-passwords
  07-bench-init
  08-config
  09-new-site
  10-apps
  12-repin
  13-migrate
  14-finalize
  15-shell
  16-verify
)
ROOT_STAGES=" 00-system 05-units "
TEST_STAGES=(17-http-test 18-start-test)

OPT_ROOT=""; OPT_USER=""; ONLY=""; FROM=""; SKIP=""; CHECK=0; WITH_TESTS=0

usage() {
  cat <<'EOF'
Frappe multi-bench installer (Ubuntu 26.04 / WSL2)

Usage: ./setup.sh [options]

  --check              Run preflight and print the stage plan; change nothing.
  --root DIR           Install root (default: $HOME/frappe).
  --user USER          Account that owns benches (default: invoking user / SUDO_USER).
  --only LIST          Comma-separated stages to run (e.g. 16-verify).
  --from STAGE         Start at STAGE (e.g. 07-bench-init).
  --skip LIST          Comma-separated stages to skip.
  --tests, --with-tests  Also run 17-http-test and 18-start-test for all benches.
  -h, --help           Show this help.

Stages:
  00-system 01-runtimes 02-secrets 03-mariadb 04-redis 05-units 06-db-passwords
  07-bench-init 08-config 09-new-site 10-apps 12-repin 13-migrate 14-finalize
  15-shell 16-verify  (11-hrms-fix is called by 10-apps)

Extra checks (not part of the default run):
  17-http-test 18-start-test 19-reboot-check
    ./setup.sh --tests                     # runs 17 + 18 after install
    ./setup.sh --only 19-reboot-check      # systemd + DB + Redis readiness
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
    --tests|--with-tests) WITH_TESTS=1; shift ;;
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

# shellcheck disable=SC1091
. "$REPO_ROOT/lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/versions.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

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
  if [ -n "$avail" ] && [ "$avail" -lt 15 ]; then warn "less than 15G free; a full install needs ~12-15G"; fi
  if [ "$(ps -p 1 -o comm= 2>/dev/null)" != systemd ]; then
    die "systemd is not PID 1. In WSL, set '[boot] systemd=true' in /etc/wsl.conf, run 'wsl --shutdown', then retry."
  fi
  if ! is_root && ! sudo -n true 2>/dev/null; then
    warn "sudo will request your password for the root stages (00-system, 05-units)"
  fi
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
  for st in "${ALL_STAGES[@]}"; do
    if [ -n "$FROM" ]; then
      [ "$st" = "$FROM" ] && started=1
      [ "$started" = 1 ] || continue
    fi
    if [ -n "$SKIP" ] && in_list "$st" "$(csv_to_space "$SKIP")"; then continue; fi
    echo "$st"
  done
  if [ "$WITH_TESTS" = 1 ]; then printf '%s\n' "${TEST_STAGES[@]}"; fi
}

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

log "install complete"
cat <<EOF

  Benches : $(bench_list | tr '\n' ' ')
  Root    : $FRAPPE_ROOT
  Secrets : $FRAPPE_ROOT/.secrets.env  (chmod 600)

  Start a stack:
    use_bench cri && bench start
    open http://cri.localhost:8015  (user Administrator)

  Re-verify any time:
    $REPO_ROOT/setup.sh --root $(printf '%q' "$FRAPPE_ROOT") --only 16-verify

EOF
