#!/usr/bin/env bash
# Stage 06 (user): set MariaDB root passwords and verify TCP logins.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/versions.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/benches.sh"

SEC="$FRAPPE_ROOT/.secrets.env"
[ -f "$SEC" ] || die "missing $SEC (run stages/02-secrets.sh)"
# shellcheck disable=SC1090
. "$SEC"

for k in $(bench_list); do
  conf="$FRAPPE_ROOT/services/mariadb/$k/conf/my.cnf"
  client="$FRAPPE_ROOT/runtimes/mariadb/${BENCH_DBVER[$k]}/bin/mariadb"
  pwvar="$(db_pw_var "$k")"
  pw="${!pwvar}"

  if "$client" --defaults-file="$conf" -u root -e 'SELECT 1;' >/dev/null 2>&1; then
    auth=(-u root)
  elif "$client" --defaults-file="$conf" -u root -p"$pw" -e 'SELECT 1;' >/dev/null 2>&1; then
    auth=(-u root -p"$pw")
  else
    die "cannot authenticate to MariaDB $k via socket $conf/run"
  fi

  log "setting root password for $k"
  "$client" --defaults-file="$conf" "${auth[@]}" 2>/dev/null <<SQL
ALTER USER 'root'@'localhost' IDENTIFIED BY '$pw';
CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED BY '$pw';
ALTER USER 'root'@'127.0.0.1' IDENTIFIED BY '$pw';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION;
SET GLOBAL max_allowed_packet = $MARIADB_MAX_ALLOWED_PACKET_BYTES;
FLUSH PRIVILEGES;
SQL

  printf '    %-8s ' "$k"
  "$client" -h 127.0.0.1 -P "${BENCH_DBPORT[$k]}" -u root -p"$pw" --connect-timeout=5 -N \
    -e "select concat(version(),' | ',@@collation_server,' | log_bin=',@@log_bin,' | max_allowed_packet=',@@global.max_allowed_packet);" 2>/dev/null \
    || die "TCP login failed for $k"
done

ok "databases secured"
