#!/usr/bin/env bash
# Single source of truth for the four benches. Source after lib/common.sh.
#
# Each bench is fully isolated: its own Python, Node, MariaDB server, two Redis
# instances, ports, site and logs. Change versions/ports here only.

BENCH_KEYS=(llib aos cri cresco)

# Framework tag per bench (bench init --frappe-branch).
declare -A BENCH_FRAPPE=(
  [llib]=v13.58.22
  [aos]=v14.99.4
  [cri]=v15.51.2
  [cresco]=v16.25.0
)

# Exact uv CPython per bench.
declare -A BENCH_PYVER=(
  [llib]=3.10.22
  [aos]=3.11.18
  [cri]=3.12.16
  [cresco]=3.14.11
)

# Exact nvm Node per bench.
declare -A BENCH_NODE=(
  [llib]=16.20.2
  [aos]=18.20.8
  [cri]=20.20.2
  [cresco]=24.24.0
)

# Isolated MariaDB tarball per bench.
declare -A BENCH_DBVER=(
  [llib]=10.6.28
  [aos]=10.6.28
  [cri]=10.6.28
  [cresco]=11.8.10
)

# Apps as "name:tag" pairs (empty = Frappe only).
declare -A BENCH_APPS=(
  [llib]="erpnext:v13.55.2"
  [aos]="erpnext:v14.70.0 hrms:v14.12.1"
  [cri]="erpnext:v15.47.5 hrms:v15.37.2"
  [cresco]=""
)

# Ports: web socketio redis-cache redis-queue mariadb file-watcher
declare -A BENCH_WEB=(   [llib]=8013 [aos]=8014 [cri]=8015 [cresco]=8016 )
declare -A BENCH_SIO=(   [llib]=9013 [aos]=9014 [cri]=9015 [cresco]=9016 )
declare -A BENCH_CACHE=( [llib]=13113 [aos]=13114 [cri]=13115 [cresco]=13116 )
declare -A BENCH_QUEUE=( [llib]=11113 [aos]=11114 [cri]=11115 [cresco]=11116 )
declare -A BENCH_DBPORT=([llib]=3313 [aos]=3314 [cri]=3315 [cresco]=3316 )
declare -A BENCH_FWP=(   [llib]=6713 [aos]=6714 [cri]=6715 [cresco]=6716 )

bench_list() { printf '%s\n' "${BENCH_KEYS[@]}"; }

bench_key() {
  case "${1:-}" in
    llib|llib-bench)     echo llib ;;
    aos|aos-bench)       echo aos ;;
    cri|cri-bench)       echo cri ;;
    cresco|cresco-bench) echo cresco ;;
    *) return 2 ;;
  esac
}

# Resolve the interpreter path for an exact uv Python version.
bench_python() {
  local v="$1" major="${1%.*}" p
  if [ -x "${UV_BIN:-}" ]; then
    if p="$("$UV_BIN" python find "$v" 2>/dev/null)" && [ -x "$p" ]; then
      echo "$p"; return 0
    fi
  fi
  p="$SETUP_HOME/.local/share/uv/python/cpython-$v-linux-x86_64-gnu/bin/python$major"
  echo "$p"
}

# Populate B_* for one bench: B_KEY B_NAME B_DIR B_SITE B_FRAPPE B_PYVER B_PY
# B_NODE B_DBVER B_APPS B_WEB B_SIO B_CACHE B_QUEUE B_DBPORT B_FWP
bench_meta() {
  local k
  k=$(bench_key "${1:-}") || { echo "unknown bench: ${1:-}" >&2; return 2; }
  B_KEY=$k
  B_NAME="$k-bench"
  B_DIR="$FRAPPE_ROOT/benches/$B_NAME"
  B_SITE="$k.localhost"
  B_FRAPPE=${BENCH_FRAPPE[$k]}
  B_PYVER=${BENCH_PYVER[$k]}
  B_NODE=${BENCH_NODE[$k]}
  B_DBVER=${BENCH_DBVER[$k]}
  B_APPS=${BENCH_APPS[$k]}
  B_WEB=${BENCH_WEB[$k]}
  B_SIO=${BENCH_SIO[$k]}
  B_CACHE=${BENCH_CACHE[$k]}
  B_QUEUE=${BENCH_QUEUE[$k]}
  B_DBPORT=${BENCH_DBPORT[$k]}
  B_FWP=${BENCH_FWP[$k]}
  B_PY="$(bench_python "$B_PYVER")"
}

# Echo the "name:tag" app pairs for a bench.
bench_apps() { bench_meta "${1:-}" >/dev/null 2>&1; printf '%s\n' "$B_APPS"; }

# Echo the env-var name holding a bench's MariaDB root password.
db_pw_var()   { echo "MARIADB_$(echo "$1" | tr 'a-z' 'A-Z')_ROOT"; }
admin_pw_var(){ echo "ADMIN_$(echo "$1" | tr 'a-z' 'A-Z')_PASSWORD"; }
