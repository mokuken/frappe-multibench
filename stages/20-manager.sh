#!/usr/bin/env bash
# Stage 20 (user): create the Frappe Multibench virtualenv and install its deps.
#
# This does not start the manager and does not change sudoers. It only makes
# `./manager.sh` ready to run on first launch.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"

log "bootstrapping Frappe Multibench (.venv + dependencies)"
bash "$REPO_ROOT/manager.sh" --bootstrap
ok "manager ready: run ./manager.sh --install-sudoers, then ./manager.sh"
