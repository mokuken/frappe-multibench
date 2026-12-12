#!/usr/bin/env bash
# Stage 08 (user): write isolated common_site_config.json + Procfile per bench.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

for k in $(bench_list); do
  bench_meta "$k"
  cfg="$B_DIR/sites/common_site_config.json"
  [ -f "$cfg" ] || { warn "$k: $cfg missing, skipping (bench not initialized?)"; continue; }
  backup_once "$cfg"
  python3 - "$cfg" "$B_WEB" "$B_SIO" "$B_CACHE" "$B_QUEUE" "$B_DBPORT" "$B_FWP" <<'PY'
import json, sys
f, web, sio, cache, queue, db, fwp = sys.argv[1:8]
with open(f) as fh:
    c = json.load(fh)
c["webserver_port"] = int(web)
c["socketio_port"] = int(sio)
c["redis_cache"] = f"redis://127.0.0.1:{cache}"
c["redis_queue"] = f"redis://127.0.0.1:{queue}"
c["redis_socketio"] = f"redis://127.0.0.1:{cache}"
c["db_host"] = "127.0.0.1"
c["db_port"] = str(db)
c["file_watcher_port"] = int(fwp)
c["gunicorn_workers"] = 4
c["background_workers"] = 1
c["developer_mode"] = 1
c["serve_default_site"] = True
with open(f, "w") as fh:
    json.dump(c, fh, indent=1, sort_keys=True)
    fh.write("\n")
PY

  # systemd owns Redis; web runs on the bench port.
  proc="$B_DIR/Procfile"
  [ -f "$proc" ] || { warn "$k: $proc missing, skipping"; continue; }
  backup_once "$proc"
  cat > "$proc" <<EOF
web: bench serve --port $B_WEB
socketio: bench socketio
watch: bench watch
schedule: bench schedule
worker: bench worker 1>> logs/worker.log 2>> logs/worker.error.log
EOF
  ok "$k config: web $B_WEB, socketio $B_SIO, db $B_DBPORT, redis $B_CACHE/$B_QUEUE"
done
