#!/usr/bin/env bash
# Stage 01 (user): uv + CPythons, nvm + Nodes + yarn, bench CLI, PyPDF2 wheel.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/versions.sh"

# --- uv -------------------------------------------------------------------
if [ -x "$UV_BIN" ]; then
  ok "uv present: $("$UV_BIN" --version)"
else
  log "installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  [ -x "$UV_BIN" ] || die "uv installer did not create $UV_BIN"
fi
export PATH="$SETUP_HOME/.local/bin:$PATH"

# --- uv CPythons ----------------------------------------------------------
log "uv python install: ${UV_PYTHONS[*]}"
"$UV_BIN" python install "${UV_PYTHONS[@]}"

# --- nvm + Node -----------------------------------------------------------
export NVM_DIR="$SETUP_HOME/.nvm"
if [ -s "$NVM_DIR/nvm.sh" ]; then
  ok "nvm present"
else
  log "installing nvm"
  git clone --depth 1 https://github.com/nvm-sh/nvm.git "$NVM_DIR"
fi
# shellcheck disable=SC1090
. "$NVM_DIR/nvm.sh"
for v in "${NODE_VERSIONS[@]}"; do
  log "node $v + yarn $YARN_VERSION"
  nvm install "$v"
  nvm use "$v" >/dev/null
  if [ "$(yarn --version 2>/dev/null)" != "$YARN_VERSION" ]; then
    npm install -g "yarn@$YARN_VERSION" >/dev/null 2>&1
  fi
done

# --- bench CLI ------------------------------------------------------------
if bench --version >/dev/null 2>&1 && [ "$(bench --version 2>/dev/null | tr -dc '0-9.')" = "$BENCH_CLI_VERSION" ]; then
  ok "bench CLI present: $(bench --version)"
else
  log "installing frappe-bench==$BENCH_CLI_VERSION (uv tool, python $BENCH_CLI_PYTHON)"
  "$UV_BIN" tool install "frappe-bench==$BENCH_CLI_VERSION" --python "$BENCH_CLI_PYTHON" --force
  hash -r
fi

# --- vendored PyPDF2 wheel (v13) -----------------------------------------
mkdir -p "$FRAPPE_ROOT/runtimes/wheels"
src="$REPO_ROOT/assets/wheels/$PYPDF2_WHEEL"
[ -f "$src" ] || die "vendored wheel missing: $src (v13 install needs it)"
echo "$PYPDF2_SHA256  $src" | sha256sum -c - >/dev/null \
  || die "checksum mismatch for $src"
cp -f "$src" "$FRAPPE_ROOT/runtimes/wheels/"
ok "PyPDF2 wheel: $FRAPPE_ROOT/runtimes/wheels/$PYPDF2_WHEEL"

ok "runtimes ready"
