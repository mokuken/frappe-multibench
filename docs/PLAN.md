# Plan — Four Independent Frappe Benches on Ubuntu 26.04

Reference host: **WSL2 Ubuntu 26.04.1 LTS**, glibc 2.43, systemd, x86_64.
Ubuntu 26.04 is the only WSL distro used for Frappe. The installer is
idempotent and can rebuild this layout on a fresh machine.

## Targets (pinned)

| Key | Bench | Frappe | Apps | Python | Node | MariaDB | Web | Socket.IO | Redis cache | Redis queue | DB port | Watcher |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `llib` | llib-bench | v13.58.22 | ERPNext v13.55.2 | 3.10.22 (uv) | 16.20.2 (nvm) | 10.6.28 | 8013 | 9013 | 13113 | 11113 | 3313 | 6713 |
| `aos` | aos-bench | v14.99.4 | ERPNext v14.70.0, HRMS v14.12.1 | 3.11.18 (uv) | 18.20.8 (nvm) | 10.6.28 | 8014 | 9014 | 13114 | 11114 | 3314 | 6714 |
| `cri` | cri-bench | v15.51.2 | ERPNext v15.47.5, HRMS v15.37.2 | 3.12.16 (uv) | 20.20.2 (nvm) | 10.6.28 | 8015 | 9015 | 13115 | 11115 | 3315 | 6715 |
| `cresco` | cresco-bench | v16.25.0 | — (Frappe only) | 3.14.11 (uv) | 24.24.0 (nvm) | 11.8.10 | 8016 | 9016 | 13116 | 11116 | 3316 | 6716 |

Bench CLI: `frappe-bench 5.31.1` on a dedicated Python 3.12 via `uv tool`.
`uv` 0.13.x, Node via `nvm`, `yarn 1.22.22`, Redis 8.0.x (2 instances per
bench), MariaDB 10.6.28 / 11.8.10 official tarballs.

## Why these DB versions

- Frappe v13/v14 predate MariaDB 11.x; **10.6** is the newest safe 10.x LTS.
  MariaDB 11.4+ defaults to `utf8mb4_uca1400_ai_ci`, which old Frappe does not
  expect.
- Frappe v15 also runs comfortably on 10.6 and every app here is tested against
  it.
- Frappe v16 targets MariaDB **11.8**, so `cresco` gets 11.8.10.
- Every bench gets its own datadir, socket, port and systemd unit; no shared
  server.

## Isolation model

Each bench owns:

- a `uv`-managed CPython venv (3.10 / 3.11 / 3.12 / 3.14),
- an `nvm`-managed Node version (16 / 18 / 20 / 24),
- one MariaDB instance (datadir, socket, port, log),
- two Redis instances (cache with LRU, queue with durable AOF),
- web / socketio / file-watcher ports,
- one site (`<key>.localhost`), logs and backups.

The only shared things are the host filesystem, CPU/RAM and the system Python
used to run helper scripts. `uv` never installs into the system Python.

## Install pipeline

`setup.sh` runs these stages in order. Root stages use `sudo`; the rest run as
the owning user. Every stage checks for existing work and skips it.

```
00-system       apt deps, wkhtmltopdf, mask distro redis, create tree
01-runtimes     uv + CPythons, nvm + Nodes + yarn, bench CLI, PyPDF2 wheel
02-secrets      .secrets.env (DB root + site admin passwords, mode 600)
03-mariadb      tarballs + sha256, per-bench my.cnf (512M packets), ~/.my.cnf, datadirs, mysql aliases
04-redis        eight configs
05-units        install/enable/start 4 MariaDB + 8 Redis systemd units
06-db-passwords set root passwords, verify TCP + collation
07-bench-init   bench init at the pinned framework tag + setuptools pin
08-config       common_site_config.json + isolated Procfile
09-new-site     bench new-site on the bench's own DB port
10-apps         get-app pinned tags, clear v15 cache, install-app
11-hrms-fix     HRMS 15.37.2 frappe-ui/vite patch + build (called by 10)
12-repin        setuptools 80.9.0, llib numpy 1.26.4, import checks
13-migrate      bench migrate per site
14-finalize     enable schedulers + inventory + storage
15-shell        generate use_bench, integrate .bashrc/.profile
16-verify       assert versions, apps, DB/Redis, ports, schedulers
```

Optional checks:

```
17-http-test    web-only serve: /login 200, ping pong, / redirect
18-start-test   full bench start: web + socketio + 1 worker + 1 scheduler
19-reboot-check systemd units + Redis PING + real TCP SELECT 1
```

Run `./setup.sh --tests` to include 17 and 18 after a normal install.

## Verification gates

1. **Pins** — `bench version`, `frappe.__version__`, app module versions, exact
   Python and Node versions per bench.
2. **Database** — `SELECT VERSION()` and `@@collation_server` over TCP for each
   isolated server; expected `10.6.28` / `11.8.10`, `utf8mb4_unicode_ci`.
3. **Sites** — `bench --site <site> execute frappe.ping` returns `pong`;
   `list-apps` contains exactly the expected apps; scheduler enabled.
4. **Services** — 12 units `enabled` + `active`; all eight Redis instances
   answer `PING`; no port collisions.
5. **HTTP** — `GET /login` → 200, `GET /api/method/ping` → `pong`, `GET /` → 200
   after redirects on all four.
6. **Full stack** — Socket.IO listening, one worker and one scheduler per bench
   during `bench start`.
7. **Cold boot** — after `wsl --shutdown` / terminate, units and all four
   databases return without manual intervention.

The reference run passed all gates; see [VERIFICATION.md](VERIFICATION.md).

## Status

The reference installation is complete and verified. `setup.sh` is the
reproducible encoding of that build. Changing versions/ports is a deliberate
act: edit `config/benches.sh`, remove the bench directory you want rebuilt, and
re-run the pipeline (back up its sites first).
