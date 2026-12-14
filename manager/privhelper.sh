#!/usr/bin/env bash
# Narrow, root-only helper for Frappe Multibench.
#
# The web app runs as the owning user and may invoke ONLY this script through
# `sudo -n`. Every argument is validated here, and this script is the only
# thing the sudoers rule allows. It never accepts unit-file content from the
# caller; it generates the units itself.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: privhelper.sh <action> [args]

  check
  install KEY ROOT USER MARIADB_VERSION DB_PORT CACHE_PORT QUEUE_PORT
  remove KEY
  start|stop|restart|status KEY
EOF
}

[ "$(id -u)" -eq 0 ] || { echo "privhelper must run as root" >&2; exit 1; }

KEY_RE='^[a-z][a-z0-9-]{1,30}$'
USER_RE='^[a-z_][a-z0-9_-]{0,31}$'
DBVER_RE='^[0-9]+(\.[0-9]+){1,3}$'
PORT_RE='^[0-9]{1,5}$'

die() { echo "privhelper: $*" >&2; exit 1; }

validate_key() {
  [[ "${1:-}" =~ $KEY_RE ]] || die "invalid key"
}
validate_user() {
  [[ "${1:-}" =~ $USER_RE ]] || die "invalid user"
  id "$1" >/dev/null 2>&1 || die "user does not exist: $1"
}
validate_dbver() {
  [[ "${1:-}" =~ $DBVER_RE ]] || die "invalid MariaDB version"
}
validate_port() {
  local port="${1:-}"
  [[ "$port" =~ $PORT_RE ]] || die "invalid port: $port"
  [ "$port" -ge 1024 ] && [ "$port" -le 65535 ] || die "port out of range: $port"
}
validate_root() {
  local root="${1:-}"
  [ -n "$root" ] || die "missing root"
  [ "${root:0:1}" = "/" ] || die "root must be absolute"
  case "$root" in *$'\n'*|*..*) die "invalid root" ;; esac
  [ -d "$root" ] || die "root does not exist: $root"
}

unit_file() { echo "/etc/systemd/system/$1.service"; }

write_units() {
  local key="$1" root="$2" user="$3" dbver="$4" dbport="$5" cache="$6" queue="$7"
  local group bindir base redis_bin
  group="$(id -gn "$user")"
  bindir="$root/runtimes/mariadb/$dbver/bin"
  base="$root/services/mariadb/$key"
  redis_bin="$(command -v redis-server 2>/dev/null || true)"
  [ -n "$redis_bin" ] || redis_bin="/usr/bin/redis-server"
  [ -x "$bindir/mariadbd" ] || die "mariadbd missing under $bindir"
  [ -f "$base/conf/my.cnf" ] || die "missing $base/conf/my.cnf"
  [ -f "$root/services/redis/$key-cache/redis.conf" ] || die "missing redis cache config"
  [ -f "$root/services/redis/$key-queue/redis.conf" ] || die "missing redis queue config"

  cat > "/etc/systemd/system/frappe-mariadb-$key.service" <<EOF
[Unit]
Description=Frappe isolated MariaDB $key ($dbver, port $dbport)
After=network.target local-fs.target

[Service]
Type=simple
User=$user
Group=$group
Environment=HOME=$root
LimitNOFILE=65535
ExecStart=$bindir/mariadbd --defaults-file=$base/conf/my.cnf
Restart=on-failure
RestartSec=3
TimeoutStopSec=120
KillSignal=SIGTERM
SendSIGKILL=yes

[Install]
WantedBy=multi-user.target
EOF

  cat > "/etc/systemd/system/frappe-redis-$key-cache.service" <<EOF
[Unit]
Description=Frappe isolated Redis $key cache (port $cache)
After=network.target

[Service]
Type=simple
User=$user
Group=$group
Environment=HOME=$root
ExecStart=$redis_bin $root/services/redis/$key-cache/redis.conf
Restart=on-failure
RestartSec=2
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
EOF

  cat > "/etc/systemd/system/frappe-redis-$key-queue.service" <<EOF
[Unit]
Description=Frappe isolated Redis $key queue (port $queue)
After=network.target

[Service]
Type=simple
User=$user
Group=$group
Environment=HOME=$root
ExecStart=$redis_bin $root/services/redis/$key-queue/redis.conf
Restart=on-failure
RestartSec=2
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
EOF
}

units_for() {
  local key="$1"
  echo "frappe-mariadb-$key"
  echo "frappe-redis-$key-cache"
  echo "frappe-redis-$key-queue"
}

action="${1:-}"
[ -n "$action" ] || { usage; exit 2; }

case "$action" in
  check)
    echo "ok"
    ;;
  install)
    [ $# -eq 8 ] || { usage; exit 2; }
    key="$2"; root="$3"; user="$4"; dbver="$5"; dbport="$6"; cache="$7"; queue="$8"
    validate_key "$key"
    validate_root "$root"
    validate_user "$user"
    validate_dbver "$dbver"
    validate_port "$dbport"
    validate_port "$cache"
    validate_port "$queue"
    write_units "$key" "$root" "$user" "$dbver" "$dbport" "$cache" "$queue"
    systemctl daemon-reload
    while read -r unit; do
      systemctl enable "$unit" >/dev/null 2>&1 || true
    done < <(units_for "$key")
    systemctl restart "frappe-mariadb-$key" "frappe-redis-$key-cache" "frappe-redis-$key-queue"
    echo "installed $key services"
    ;;
  remove)
    [ $# -eq 2 ] || { usage; exit 2; }
    key="$2"; validate_key "$key"
    while read -r unit; do
      systemctl disable --now "$unit" >/dev/null 2>&1 || true
      rm -f "$(unit_file "$unit")"
    done < <(units_for "$key")
    systemctl daemon-reload
    echo "removed $key services"
    ;;
  start|stop|restart)
    [ $# -eq 2 ] || { usage; exit 2; }
    key="$2"; validate_key "$key"
    systemctl "$action" "frappe-mariadb-$key" "frappe-redis-$key-cache" "frappe-redis-$key-queue"
    echo "$action $key services"
    ;;
  status)
    [ $# -eq 2 ] || { usage; exit 2; }
    key="$2"; validate_key "$key"
    while read -r unit; do
      printf '%-32s %-8s %s\n' "$unit" "$(systemctl is-enabled "$unit" 2>/dev/null || true)" \
        "$(systemctl is-active "$unit" 2>/dev/null || true)"
    done < <(units_for "$key")
    ;;
  *)
    usage
    exit 2
    ;;
esac
