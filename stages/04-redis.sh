#!/usr/bin/env bash
# Stage 04 (user): write the eight isolated Redis configs + data dirs.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

for k in $(bench_list); do
  bench_meta "$k"
  for role in cache queue; do
    if [ "$role" = cache ]; then
      port="$B_CACHE"
      extra=$'save ""\nappendonly no\nmaxmemory 256mb\nmaxmemory-policy allkeys-lru'
    else
      port="$B_QUEUE"
      extra=$'save ""\nappendonly yes\nappendfsync everysec\nappendfilename "appendonly.aof"\nmaxmemory 256mb\nmaxmemory-policy noeviction'
    fi
    dir="$FRAPPE_ROOT/services/redis/$k-$role"
    mkdir -p "$dir/data"
    cat > "$dir/redis.conf" <<EOF
bind 127.0.0.1
protected-mode yes
port $port
daemonize no
supervised no
loglevel notice
logfile $dir/redis.log
pidfile $dir/redis.pid
dir $dir/data
databases 16
$extra
EOF
  done
  ok "redis configs for $k (cache :$B_CACHE, queue :$B_QUEUE)"
done
