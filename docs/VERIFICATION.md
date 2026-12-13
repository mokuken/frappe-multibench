# Verification Report

Date: **2026-12-12** · Host: WSL2 `Ubuntu-26.04` (Ubuntu 26.04.1 LTS, glibc
2.43, kernel 6.18.33.2-microsoft-standard-WSL2)

The reference install used the Linux user `harly` and the default root
`/home/harly/frappe`; substitute your own user and `FRAPPE_ROOT` when reading
the paths below.

All results below were produced by running the commands, not copied from
documentation. The reference build was executed end-to-end, then the installer
stages in this repository were run against it for verification and idempotency.
Re-run any check with:

```bash
./setup.sh --only 16-verify
./setup.sh --only 17-http-test
./setup.sh --only 18-start-test
./setup.sh --only 19-reboot-check
```

## 1. Versions and runtime isolation

```
== llib-bench (v13.58.22) ==
node: v16.20.2
python: Python 3.10.22 at /home/harly/frappe/benches/llib-bench/env/bin/python
frappe: 13.58.22
  app erpnext  13.55.2
db: 10.6.28-MariaDB | utf8mb4_unicode_ci | utf8mb4
site ping: "pong"
apps: frappe erpnext
============================================================
== aos-bench (v14.99.4) ==
node: v18.20.8
python: Python 3.11.18 at /home/harly/frappe/benches/aos-bench/env/bin/python
frappe: 14.99.4
  app erpnext  14.70.0
  app hrms     14.12.1
db: 10.6.28-MariaDB | utf8mb4_unicode_ci | utf8mb4
site ping: "pong"
apps: frappe erpnext hrms
============================================================
== cri-bench (v15.51.2) ==
node: v20.20.2
python: Python 3.12.16 at /home/harly/frappe/benches/cri-bench/env/bin/python
frappe: 15.51.2
  app erpnext  15.47.5
  app hrms     15.37.2
db: 10.6.28-MariaDB | utf8mb4_unicode_ci | utf8mb4
site ping: "pong"
apps: frappe erpnext hrms
============================================================
== cresco-bench (v16.25.0) ==
node: v24.24.0
python: Python 3.14.11 at /home/harly/frappe/benches/cresco-bench/env/bin/python
frappe: 16.25.0
db: 11.8.10-MariaDB | utf8mb4_unicode_ci | utf8mb4
site ping: pong
apps: frappe
```

`bench version` per bench matches the pinned tags exactly:

| Key | frappe | erpnext | hrms |
|---|---|---|---|
| llib | 13.58.22 (`5ec534b`) | 13.55.2 (`37e00a6`) | — |
| aos | 14.99.4 (`7e59019`) | 14.70.0 (`dfaca93`) | 14.12.1 (`d638dc6`) |
| cri | 15.51.2 (`2a7bdde`) | 15.47.5 (`08e58e1`) | 15.37.2 (`f1a1321`) |
| cresco | 16.25.0 (`9a8daf3`) | — | — |

Python pins verified (`stages/12-repin.sh`): `setuptools==80.9.0` on
llib/aos/cri, `numpy==1.26.4` + `pandas==1.5.3` on llib (`import numpy, pandas;
{'a': 3}`), the PyPDF2 wheel resolved for llib, and frappe 16.25.0 on cresco.

## 2. Database isolation

Each bench talks to its own `mariadbd` process with its own datadir, socket and
port. Site configs store `db_host=127.0.0.1` plus the bench-specific `db_port`;
database names are bench-generated hashes:

| Key | DB name | Port | Tables | DocTypes |
|---|---|---|---|---|
| llib | `_e1c280a74c71a5f9` | 3313 | 1009 | 1091 |
| aos | `_f3b80214c54b9136` | 3314 | 875 | 935 |
| cri | `_c17349c357e9c330` | 3315 | 834 | 908 |
| cresco | `_4bdc93a9481b961d` | 3316 | 239 | 275 |

`bench --site <site> execute frappe.ping` / `GET /api/method/ping` returns
`pong`/`{"message":"pong"}` for all four.

## 3. Migrations

`bench --site <site> migrate` completed with **exit code 0** on all four (logs
in `~/frappe/logs/migrate-<key>.log`), with no error/traceback lines:

- llib: Frappe + ERPNext doctypes updated, customizations applied, search index
  built.
- aos: Frappe + ERPNext + HRMS doctypes updated, dashboards synced.
- cri: Frappe + ERPNext + HRMS doctypes updated.
- cresco: full v16 migrate pipeline (`Syncing fixtures/jobs/languages`, orphan
  cleanup, hooks).

`bench doctor` after migrate: no scheduler-disabled warning on any site
(schedulers enabled via `bench enable-scheduler`), no failures listed.
`pause_scheduler` is unset on all four.

## 4. HTTP / full-stack start

`bench start` per bench (isolated Procfile), then:

| Key | `GET /login` | `GET /api/method/ping` | Socket.IO | Worker | Scheduler |
|---|---|---|---|---|---|
| llib :8013 | 200 | `{"message":"pong"}` | 9013 listening | 1 | 1 |
| aos :8014 | 200 | `{"message":"pong"}` | 9014 listening | 1 | 1 |
| cri :8015 | 200 | `{"message":"pong"}` | 9015 listening | 1 | 1 |
| cresco :8016 | 200 | `{"message":"pong"}` | 9016 listening | 1 | 1 |

Web-only serve (stage 17) also returned 200 for `/login`, `pong` for
`/api/method/ping`, and 200 for `GET /` after redirects on all four. Use one or
the other, never both on the same port.

## 5. Services and persistence

Twelve systemd units, all `enabled` + `active`:

```
frappe-mariadb-llib    3313     frappe-redis-llib-cache   13113   frappe-redis-llib-queue   11113
frappe-mariadb-aos     3314     frappe-redis-aos-cache    13114   frappe-redis-aos-queue    11114
frappe-mariadb-cri     3315     frappe-redis-cri-cache    13115   frappe-redis-cri-queue    11115
frappe-mariadb-cresco  3316     frappe-redis-cresco-cache 13116   frappe-redis-cresco-queue 11116
```

Redis: all eight answer `PING` → `PONG`; `redis_version:8.0.5`. Cache instances
use `maxmemory 256mb` + `allkeys-lru` (`appendonly no`); queue instances use
`noeviction` + `appendonly yes` (durable jobs).

**Cold-boot test:** `wsl.exe --terminate Ubuntu-26.04`, then a fresh start.
Readiness loop (systemd state + Redis PING + real `SELECT 1` over TCP per
database) reported:

```
all DB + Redis ready after 2s
llib    10.6.28-MariaDB utf8mb4_unicode_ci
aos     10.6.28-MariaDB utf8mb4_unicode_ci
cri     10.6.28-MariaDB utf8mb4_unicode_ci
cresco  11.8.10-MariaDB utf8mb4_unicode_ci
```

All twelve units came back `enabled=enabled active=active`; listeners present
on 3313–3316, 13113–13116, 11113–11116. `systemctl is-system-running` says
`degraded` only because `user@1000.service` (the systemd user session) fails in
WSL — not a Frappe service.

## 6. Shell integration

In a fresh login shell:

```
node=/home/harly/.nvm/versions/node/v24.24.0/bin/node  v24.24.0
bench=/home/harly/.local/bin/bench  5.31.1
uv=/home/harly/.local/bin/uv  0.13.15
use_bench available
bench=cri-bench node=v20.20.2 python=Python 3.12.16
```

`use_bench llib|aos|cri|cresco` switches Node and MariaDB client paths and
`cd`s into the bench; `bench` and `uv` are always available regardless of
Windows PATH leakage.

## 7. Installer verification

- `./setup.sh --check` prints the 16-stage plan with distro, arch, user, root,
  disk and network preflight — no changes.
- `./setup.sh --only 16-verify` → **all 70 checks passed** on the reference
  install (exact Node/Python/Frappe/app versions, MariaDB version + collation +
  512M `max_allowed_packet`, site ping, installed apps, scheduler state,
  per-bench ports, 12 units, 8 Redis PONGs).
- `./setup.sh --only 17-http-test` → login 200 / ping `{"message":"pong"}` /
  root 200 on all four benches.
- `./setup.sh --only 18-start-test` → login 200, ping pong, Socket.IO
  listening, 1 worker + 1 scheduler on all four benches.
- `./setup.sh --only 19-reboot-check` → `all DB + Redis ready after 1s`; all
  twelve units enabled+active; listeners and database versions as above.
- Idempotency: stages `02-secrets`, `04-redis` and `15-shell` were re-run
  against a temporary root (`/tmp/frappe-repo-test`) and produced the same
  secrets/configs without error; `03-mariadb` re-ran against the reference root
  and reported all four runtimes/datadirs present, re-creating the client
  aliases.
- The vendored wheel checksum is verified before use
  (`pypdf2-1.26.0-py3-none-any.whl`,
  `0af4aa470e783d1aba1cfbf5c0d01212a75669153ab5597124f5266f1930272f`).

## 8. Disk footprint

```
benches/llib-bench      858M
benches/aos-bench       965M
benches/cri-bench       1.7G
benches/cresco-bench    820M
services/mariadb/llib   289M     services/mariadb/aos    316M
services/mariadb/cri    308M     services/mariadb/cresco 198M
runtimes/mariadb/10.6.28 1016M   runtimes/mariadb/11.8.10 1.3G
runtimes/wheels          64K
filesystem              15G used / 942G free
```

Cleanup levers if space is ever needed: `benches/*/logs/*.log`,
`benches/*/sites/*/private/backups`, `services/mariadb/*/logs/*.err`, and an
unused MariaDB tarball (keep both only if you intend to re-create a bench).
