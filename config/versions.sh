#!/usr/bin/env bash
# Pinned tool / runtime versions for the whole install. Source after lib/common.sh.

# uv-managed CPython builds (exact patch versions).
UV_PYTHONS=(3.8.20 3.10.22 3.11.18 3.12.16 3.14.11)

# nvm-managed Node builds (exact versions). v11 stays on Node 10 because its
# node-sass 4.9.0 lock has no Node 12 prebuilt binary; v12 uses Node 12.
NODE_VERSIONS=(10.24.1 12.22.12 16.20.2 18.20.8 20.20.2 24.24.0)

# MariaDB binary tarballs (from archive.mariadb.org).
MARIADB_VERSIONS=(10.6.28 11.8.10)
MARIADB_ARCHIVE_URL="https://archive.mariadb.org"

# Largest single statement a dump may contain. Real-world Frappe backups can
# have a single INSERT of ~179MB (tabEmail Queue), well above MariaDB's 16M
# default. Raise both the server and the clients used by `bench restore`.
# Values: human-readable for my.cnf / bytes for SET GLOBAL.
MARIADB_MAX_ALLOWED_PACKET="512M"
MARIADB_MAX_ALLOWED_PACKET_BYTES="536870912"

# Frappe bench CLI (installed with `uv tool` on its own Python).
BENCH_CLI_VERSION="5.31.1"
BENCH_CLI_PYTHON="3.12"

YARN_VERSION="1.22.22"

# v13 needs a prebuilt PyPDF2 wheel (the sdist has no PEP 517 backend). It is
# vendored under assets/wheels and exposed through UV_FIND_LINKS.
PYPDF2_VERSION="1.26.0"
PYPDF2_WHEEL="pypdf2-${PYPDF2_VERSION}-py3-none-any.whl"
PYPDF2_SHA256="0af4aa470e783d1aba1cfbf5c0d01212a75669153ab5597124f5266f1930272f"

# wkhtmltopdf: newest official amd64 build is the jammy one; deps exist on 26.04.
WKHTMLTOPDF_VERSION="0.12.6.1-3"
WKHTMLTOPDF_URL="https://github.com/wkhtmltopdf/packaging/releases/download/${WKHTMLTOPDF_VERSION}/wkhtmltox_${WKHTMLTOPDF_VERSION}.jammy_amd64.deb"
