#!/usr/bin/env bash
# Stage 05 (root): install + start the 12 systemd units (4 MariaDB, 8 Redis).
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

[ "$(id -u)" -eq 0 ] || die "stage 05 must run as root (setup.sh handles this)"
REDIS_BIN="$(command -v redis-server 2>/dev/null || echo /usr/bin/redis-server)"

for k in "${BENCH_KEYS[@]}"; do
  dbver=${BENCH_DBVER[$k]}
  dbport=${BENCH_DBPORT[$k]}
  cache=${BENCH_CACHE[$k]}
  queue=${BENCH_QUEUE[$k]}
  base="$FRAPPE_ROOT/services/mariadb/$k"
  bindir="$FRAPPE_ROOT/runtimes/mariadb/$dbver/bin"

  cat > "/etc/systemd/system/frappe-mariadb-$k.service" <<EOF
[Unit]
Description=Frappe isolated MariaDB $k ($dbver, port $dbport)
After=network.target local-fs.target

[Service]
Type=simple
User=$SETUP_USER
Group=$SETUP_GROUP
Environment=HOME=$SETUP_HOME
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

  for role in cache queue; do
    if [ "$role" = cache ]; then port=$cache; else port=$queue; fi
    dir="$FRAPPE_ROOT/services/redis/$k-$role"
    cat > "/etc/systemd/system/frappe-redis-$k-$role.service" <<EOF
[Unit]
Description=Frappe isolated Redis $k $role (port $port)
After=network.target

[Service]
Type=simple
User=$SETUP_USER
Group=$SETUP_GROUP
Environment=HOME=$SETUP_HOME
ExecStart=$REDIS_BIN $dir/redis.conf
Restart=on-failure
RestartSec=2
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
EOF
  done
done

systemctl daemon-reload
for k in "${BENCH_KEYS[@]}"; do
  systemctl enable "frappe-mariadb-$k" "frappe-redis-$k-cache" "frappe-redis-$k-queue" >/dev/null 2>&1
  systemctl restart "frappe-mariadb-$k" "frappe-redis-$k-cache" "frappe-redis-$k-queue"
done

log "waiting for MariaDB sockets"
for k in "${BENCH_KEYS[@]}"; do
  for _ in $(seq 1 90); do
    [ -S "$FRAPPE_ROOT/services/mariadb/$k/run/mysqld.sock" ] && break
    sleep 1
  done
  printf '    %-8s mariadb=%-8s cache=%-8s queue=%s\n' "$k" \
    "$(systemctl is-active "frappe-mariadb-$k")" \
    "$(systemctl is-active "frappe-redis-$k-cache")" \
    "$(systemctl is-active "frappe-redis-$k-queue")"
done
ok "services installed and started"
