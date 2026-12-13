#!/usr/bin/env bash
# Stage 03 (user): download MariaDB tarballs, write my.cnf, init datadirs.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/versions.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

# The tarball only ships mariadb* client names, but `bench new-site` shells out
# to plain mysql/mysqladmin. Keep the aliases inside the isolated runtime bin.
link_clients() {
  local dir="$1" pair name target
  for pair in mysql=mariadb mysqladmin=mariadb-admin mysqlcheck=mariadb-check \
              mysqldump=mariadb-dump mysqlimport=mariadb-import mysqlshow=mariadb-show \
              mysqld=mariadbd mysqld_safe=mariadbd-safe; do
    name="${pair%%=*}"; target="${pair##*=}"
    [ -x "$dir/bin/$target" ] && ln -sf "$target" "$dir/bin/$name"
  done
}

# `bench restore` pipes the dump into `mysql` without --defaults-file, so the
# per-bench my.cnf is not read. Add a managed [client] block to the owning
# user's ~/.my.cnf so the client cap matches the server; otherwise a single
# large INSERT aborts with "Got a packet bigger than 'max_allowed_packet'".
ensure_client_packet_size() {
  local cnf="$SETUP_HOME/.my.cnf"
  local begin="# >>> frappe-multibench mysql client >>>"
  local line="max-allowed-packet=$MARIADB_MAX_ALLOWED_PACKET"

  touch "$cnf"
  if grep -qF "$begin" "$cnf"; then
    if grep -qF "$line" "$cnf"; then
      ok "~/.my.cnf client packet size: $MARIADB_MAX_ALLOWED_PACKET"
    else
      warn "~/.my.cnf managed block does not set $line; edit it manually"
    fi
  elif grep -qF "$line" "$cnf"; then
    ok "~/.my.cnf already sets $line"
  elif grep -qiE '^[[:space:]]*max[-_]allowed[-_]packet[[:space:]]*=' "$cnf"; then
    warn "~/.my.cnf already sets max-allowed-packet; leaving it unchanged (ensure it is >= $MARIADB_MAX_ALLOWED_PACKET for large dumps)"
  else
    printf '\n%s\n[client]\n%s\n# <<< frappe-multibench mysql client <<<\n' \
      "$begin" "$line" >> "$cnf"
    ok "set client max-allowed-packet=$MARIADB_MAX_ALLOWED_PACKET in ~/.my.cnf"
  fi

  if is_root; then chown "$SETUP_USER:$SETUP_GROUP" "$cnf"; fi
}

fetch_mariadb() {
  local ver="$1" dir="$FRAPPE_ROOT/runtimes/mariadb/$ver" url filename
  if [ -x "$dir/bin/mariadbd" ]; then
    link_clients "$dir"
    ok "MariaDB $ver present"
    return 0
  fi
  url="$MARIADB_ARCHIVE_URL/mariadb-$ver/bintar-linux-systemd-x86_64/"
  filename="$(curl -fsSL "$url" | grep -o 'href="mariadb-[^"]*linux-systemd-x86_64\.tar\.gz"' | head -1 | sed 's/href="//;s/"$//')"
  [ -n "$filename" ] || die "could not locate a tarball for MariaDB $ver"
  log "downloading MariaDB $ver ($filename)"
  curl -fL --retry 3 -o "/tmp/$filename" "$url$filename"
  if curl -fsSL "${url}sha256sums.txt" -o /tmp/mariadb-sha256sums.txt 2>/dev/null; then
    ( cd /tmp && grep " $filename\$" mariadb-sha256sums.txt | sha256sum -c - ) || die "checksum failed for MariaDB $ver"
  else
    warn "no checksum file for $ver; skipping verification"
  fi
  rm -rf "$dir" "$dir.extract"
  mkdir -p "$dir.extract"
  tar -xzf "/tmp/$filename" -C "$dir.extract" --strip-components=1
  mv "$dir.extract" "$dir"
  rm -f "/tmp/$filename"
  link_clients "$dir"
  "$dir/bin/mariadbd" --version
}

for ver in "${MARIADB_VERSIONS[@]}"; do fetch_mariadb "$ver"; done

for k in $(bench_list); do
  bench_meta "$k"
  base="$FRAPPE_ROOT/services/mariadb/$k"
  mkdir -p "$base"/{conf,data,logs,run,tmp}
  cat > "$base/conf/my.cnf" <<EOF
[mysqld]
basedir=$FRAPPE_ROOT/runtimes/mariadb/$B_DBVER
datadir=$base/data
port=$B_DBPORT
bind-address=127.0.0.1
socket=$base/run/mysqld.sock
pid-file=$base/run/mysqld.pid
log-error=$base/logs/mariadb.err
tmpdir=$base/tmp
user=$SETUP_USER
skip-log-bin
performance-schema=OFF
max-connections=100
max-allowed-packet=$MARIADB_MAX_ALLOWED_PACKET
character-set-server=utf8mb4
collation-server=utf8mb4_unicode_ci
innodb-buffer-pool-size=192M
innodb-file-per-table=1
innodb-strict-mode=1
aria-pagecache-buffer-size=48M

[client]
port=$B_DBPORT
socket=$base/run/mysqld.sock
default-character-set=utf8mb4
max-allowed-packet=$MARIADB_MAX_ALLOWED_PACKET
EOF
  if [ ! -d "$base/data/mysql" ]; then
    log "initializing MariaDB datadir for $k ($B_DBVER :$B_DBPORT)"
    "$FRAPPE_ROOT/runtimes/mariadb/$B_DBVER/scripts/mariadb-install-db" \
      --defaults-file="$base/conf/my.cnf" \
      --auth-root-authentication-method=normal \
      --skip-test-db > "$base/logs/install.log" 2>&1
  else
    ok "$k datadir present"
  fi
done

ensure_client_packet_size

ok "MariaDB instances prepared"
