#!/usr/bin/env bash
# Shared helpers for the installer. Source this file; do not execute it.

REPO_ROOT="${REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"

# ---------------------------------------------------------------------------
# Who owns the benches, and where do they live?
#   - Run as a normal user  -> that user owns everything, sudo used for root work.
#   - Run via sudo          -> SUDO_USER owns everything.
#   - Run as root directly  -> first uid>=1000 user owns everything.
# Override with SETUP_USER / FRAPPE_ROOT env vars (setup.sh exposes flags).
# ---------------------------------------------------------------------------
if [ -z "${SETUP_USER:-}" ]; then
  if [ "$(id -u)" -eq 0 ]; then
    SETUP_USER="${SUDO_USER:-}"
    if [ -z "$SETUP_USER" ] || [ "$SETUP_USER" = root ]; then
      SETUP_USER="$(getent passwd | awk -F: '$3>=1000 && $3<65534 {print $1; exit}')"
    fi
  else
    SETUP_USER="$(id -un)"
  fi
fi
[ -n "${SETUP_USER:-}" ] || SETUP_USER="$(id -un)"

if [ -z "${SETUP_HOME:-}" ]; then
  SETUP_HOME="$(getent passwd "$SETUP_USER" 2>/dev/null | cut -d: -f6 || true)"
fi
[ -n "${SETUP_HOME:-}" ] || SETUP_HOME="/home/$SETUP_USER"
SETUP_GROUP="$(id -gn "$SETUP_USER" 2>/dev/null || echo "$SETUP_USER")"
FRAPPE_ROOT="${FRAPPE_ROOT:-$SETUP_HOME/frappe}"

export REPO_ROOT SETUP_USER SETUP_HOME SETUP_GROUP FRAPPE_ROOT
export NVM_DIR="$SETUP_HOME/.nvm"
export UV_BIN="$SETUP_HOME/.local/bin/uv"
export UV_FIND_LINKS="$FRAPPE_ROOT/runtimes/wheels"
export PATH="$SETUP_HOME/.local/bin:$PATH"

# Colours (disabled when not a tty)
if [ -t 1 ]; then
  C_RESET=$'\033[0m'; C_BLUE=$'\033[1;34m'; C_GREEN=$'\033[1;32m'
  C_YELLOW=$'\033[1;33m'; C_RED=$'\033[1;31m'
else
  C_RESET=""; C_BLUE=""; C_GREEN=""; C_YELLOW=""; C_RED=""
fi
log()  { printf '%s==>%s %s\n' "$C_BLUE" "$C_RESET" "$*"; }
ok()   { printf '%s ok %s %s\n' "$C_GREEN" "$C_RESET" "$*"; }
warn() { printf '%swarn%s %s\n' "$C_YELLOW" "$C_RESET" "$*" >&2; }
fail() { printf '%sFAIL%s %s\n' "$C_RED" "$C_RESET" "$*" >&2; }
die()  { printf '%serr%s %s\n' "$C_RED" "$C_RESET" "$*" >&2; exit 1; }

is_root() { [ "$(id -u)" -eq 0 ]; }

# Run a command as root (directly when already root, otherwise via sudo).
as_root() {
  if is_root; then "$@"
  else command -v sudo >/dev/null 2>&1 || die "sudo is required for: $*"; sudo "$@"; fi
}

# Run a command as root, forwarding our resolved paths.
run_as_root() {
  local -a e=(FRAPPE_ROOT="$FRAPPE_ROOT" SETUP_USER="$SETUP_USER"
              SETUP_HOME="$SETUP_HOME" REPO_ROOT="$REPO_ROOT")
  if is_root; then env "${e[@]}" "$@"; else sudo env "${e[@]}" "$@"; fi
}

# Run a command as the owning (non-root) user.
run_as_user() {
  if [ "$(id -un)" = "$SETUP_USER" ]; then
    env FRAPPE_ROOT="$FRAPPE_ROOT" SETUP_USER="$SETUP_USER" \
        SETUP_HOME="$SETUP_HOME" REPO_ROOT="$REPO_ROOT" "$@"
  else
    runuser -u "$SETUP_USER" -- env \
      HOME="$SETUP_HOME" USER="$SETUP_USER" LOGNAME="$SETUP_USER" \
      FRAPPE_ROOT="$FRAPPE_ROOT" SETUP_USER="$SETUP_USER" \
      SETUP_HOME="$SETUP_HOME" REPO_ROOT="$REPO_ROOT" \
      PATH="$SETUP_HOME/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
      "$@"
  fi
}

chown_user() { as_root chown -R "$SETUP_USER:$SETUP_GROUP" "$@"; }

backup_once() { [ -f "$1.orig" ] || cp -p "$1" "$1.orig"; }

load_nvm() {
  [ -s "$NVM_DIR/nvm.sh" ] || die "nvm missing at $NVM_DIR (run stages/01-runtimes.sh)"
  # shellcheck disable=SC1090
  . "$NVM_DIR/nvm.sh"
}
use_node() {
  load_nvm
  nvm use "$1" >/dev/null 2>&1 || die "Node $1 not installed (run stages/01-runtimes.sh)"
}
use_dbclient() { export PATH="$FRAPPE_ROOT/runtimes/mariadb/$1/bin:$PATH"; }
