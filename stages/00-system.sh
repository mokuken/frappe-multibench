#!/usr/bin/env bash
# Stage 00 (root): APT packages, wkhtmltopdf, disable distro Redis, create tree.
set -euo pipefail
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
. "$SELF_DIR/../lib/common.sh"
# shellcheck disable=SC1091
. "$REPO_ROOT/config/versions.sh"

[ "$(id -u)" -eq 0 ] || die "stage 00 must run as root (setup.sh handles this)"
export DEBIAN_FRONTEND=noninteractive

log "apt: base build + runtime packages"
apt-get update -qq
apt-get install -y --no-install-recommends \
  build-essential pkg-config git curl wget ca-certificates openssl \
  libffi-dev libssl-dev zlib1g-dev libbz2-dev liblzma-dev libreadline-dev \
  libsqlite3-dev libncurses-dev libjpeg-dev liblcms2-dev libopenjp2-7 \
  libblas-dev liblapack-dev libpq-dev libxrender1 libmariadb-dev \
  cron logrotate unzip xz-utils fontconfig fonts-dejavu-core fonts-liberation \
  libaio1t64 libncurses6 libtinfo6 software-properties-common \
  redis-server redis-tools xfonts-75dpi xfonts-base

if command -v wkhtmltopdf >/dev/null 2>&1; then
  ok "wkhtmltopdf present: $(wkhtmltopdf --version 2>/dev/null | head -1)"
else
  log "apt: wkhtmltopdf ${WKHTMLTOPDF_VERSION} (jammy build)"
  _tmp="$(mktemp -d)"; trap 'rm -rf "$_tmp"' EXIT
  curl -fL --retry 3 -o "$_tmp/wkhtmltox.deb" "$WKHTMLTOPDF_URL"
  apt-get install -y --no-install-recommends "$_tmp/wkhtmltox.deb"
fi

log "disabling distro-wide redis-server (benches run isolated instances)"
systemctl disable --now redis-server.service 2>/dev/null || true
systemctl mask redis-server.service 2>/dev/null || true

log "creating $FRAPPE_ROOT"
install -d -o "$SETUP_USER" -g "$SETUP_GROUP" \
  "$FRAPPE_ROOT" \
  "$FRAPPE_ROOT/benches" \
  "$FRAPPE_ROOT/runtimes" \
  "$FRAPPE_ROOT/runtimes/mariadb" \
  "$FRAPPE_ROOT/runtimes/wheels" \
  "$FRAPPE_ROOT/services" \
  "$FRAPPE_ROOT/logs" \
  "$FRAPPE_ROOT/docs" \
  "$FRAPPE_ROOT/scripts"

ok "system packages ready"
