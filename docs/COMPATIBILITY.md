# Ubuntu 26.04 Compatibility Matrix

Verified on **Ubuntu 26.04.1 LTS (resolute)** under WSL2 — kernel
`6.18.33.2-microsoft-standard-WSL2`, glibc **2.43-2ubuntu2.8**, 12 vCPU,
7.6 GiB RAM. This is the only WSL distro used for Frappe.

Everything below was executed and checked on this host — no assumptions from
older Ubuntu releases. Every fix is encoded in [`stages/`](../stages/).

## Host-level compatibility

| Component | Ubuntu 26.04 status | What the installer does |
|---|---|---|
| Default Python | 3.14.4 only | `uv` provides 3.10.22 / 3.11.18 / 3.12.16 / 3.14.11 |
| `python3-distutils` | gone (removed in 3.12+) | `uv`-managed interpreters + `uv pip` |
| Default MariaDB | 11.8.6 only (no 10.6) | official tarballs 10.6.28 and 11.8.10, one server per bench |
| `mysqlclient` headers | `default-libmysqlclient-dev` unavailable/conflicting | `libmariadb-dev` (MariaDB connector headers are ABI-compatible) |
| `libxml2` | no candidate package | not needed; lxml wheels bundle their own libxml2 |
| `wkhtmltopdf` | not in 26.04 archive | jammy `wkhtmltopdf 0.12.6.1-3` .deb + `xfonts-75dpi`/`xfonts-base` |
| `libssl` | 3.x | Node 16/18/20/24 use their bundled OpenSSL |
| `redis-server` | 8.0.x in archive | eight isolated instances, distro unit masked |
| systemd | present, reports `degraded` | WSL `getty@tty1`/`user@1000` noise; all Frappe units run fine |
| system Python packages | PEP 668 externally-managed | never install into system Python; `uv` everywhere |
| tarball MariaDB | ships only `mariadb*` client names | `stages/03-mariadb.sh` symlinks `mysql`, `mysqldump`, `mysqladmin`, ... inside each runtime |
| `libaio` | `libaio1t64` provides `libaio.so.1t64` | the MariaDB builds here do not link `libaio.so.1`; no shim needed |

## Runtime pins per bench

| Key | Frappe | Apps | Python (uv) | Node (nvm) | Yarn | MariaDB (tarball) | Redis |
|---|---|---|---|---|---|---|---|
| `llib` | 13.58.22 (`5ec534b`) | ERPNext 13.55.2 (`37e00a6`) | 3.10.22 | 16.20.2 | 1.22.22 | **10.6.28** | 8.0.x |
| `aos` | 14.99.4 (`7e59019`) | ERPNext 14.70.0 (`dfaca93`), HRMS 14.12.1 (`d638dc6`) | 3.11.18 | 18.20.8 | 1.22.22 | **10.6.28** | 8.0.x |
| `cri` | 15.51.2 (`2a7bdde`) | ERPNext 15.47.5 (`08e58e1`), HRMS 15.37.2 (`f1a1321`) | 3.12.16 | 20.20.2 | 1.22.22 | **10.6.28** | 8.0.x |
| `cresco` | 16.25.0 (`9a8daf3`) | — (Frappe only) | 3.14.11 | 24.24.0 | 1.22.22 | **11.8.10** | 8.0.x |

Bench CLI `frappe-bench 5.31.1` is installed with `uv tool` on Python 3.12.
`uv` 0.13.15 was used for the reference build (bench 5.31.1 expects
`uv~=0.13.5`).

All four databases: `character_set_server=utf8mb4`,
`collation_server=utf8mb4_unicode_ci`, `log_bin=0`, `max_allowed_packet=512M`,
bind `127.0.0.1`, per-bench socket/pid/log/tmp. `skip-name-resolve` is
**disabled** (bench creates site users as `user@localhost`; TCP connections from
127.0.0.1 resolve correctly).

## Known incompatibilities and fixes

### 1. `pkg_resources` missing on modern setuptools (v13 + v14 + v15)

setuptools ≥ 81 removed `pkg_resources`; `google-api-python-client` (pulled in
by ERPNext) still imports it:

```
ModuleNotFoundError: No module named 'pkg_resources'
```

Fix: pin `setuptools==80.9.0` in the v13/v14/v15 virtualenvs. Applied early by
`stages/07-bench-init.sh` and re-applied by `stages/12-repin.sh`.

### 2. numpy 2 vs pandas 1.5.3 ABI (v13 only)

ERPNext 13 pins `pandas==1.5.3`, compiled against the NumPy 1.x C ABI:

```
ValueError: numpy.dtype size changed, may indicate binary incompatibility
```

Fix: `numpy==1.26.4` in the v13 venv (`stages/12-repin.sh`). v14/v15 do not
pin these.

### 3. `PyPDF2==1.26.0` sdist vs uv (v13 only)

Frappe 13 depends on `PyPDF2==1.26.0`, which has no wheel and no PEP 517 build
backend. `uv` refuses to build it here.

Fix: a locally built wheel is vendored at
`assets/wheels/pypdf2-1.26.0-py3-none-any.whl` (sha256 pinned in
`config/versions.sh`), copied to `runtimes/wheels/`, and exposed through
`UV_FIND_LINKS` during bench init and app installs.

### 4. MariaDB 11.8 collations are wrong for old Frappe

MariaDB 11.4+ defaults to `utf8mb4_uca1400_ai_ci`, which Frappe 13/14/15 do not
expect (`Unknown collation` / index-length errors on migrate). v13/v14/v15
therefore run **10.6.28**; only v16 (`cresco`) runs 11.8.10, which is what
Frappe 16 targets.

Every `my.cnf` sets `character-set-server=utf8mb4` and
`collation-server=utf8mb4_unicode_ci` explicitly.

### 5. Frappe v15 caches `app_modules` in Redis — `install-app` silently no-ops

In v15, `setup_module_map()` caches `app_modules` in Redis. After
`bench get-app`, a stale map makes `sync_for()` during `install-app` create
**no doctypes** (the site ends up listed as installed but empty). `clear_cache()`
deletes the Redis key but does not reset the in-memory `local.app_modules`
inside the same process.

Fix: `stages/10-apps.sh` runs `bench --site <site> clear-cache` **before every**
`install-app` and fails loudly on `An error occurred while installing` /
`Traceback`. v13/v14 do not cache this map, which is why they were unaffected.

### 6. HRMS v15.37.2 PWA/roster build vs modern `frappe-ui` (v15 only)

`hrms` declares `frappe-ui: ^0.1.72`, which now resolves to 0.1.278 —
**ESM-only**, with an `exports` map that blocks the deep `frappe-ui/src/...`
paths HRMS imports, and a **mandatory** `indexHtmlPath` in its Vite plugin.
Symptoms in sequence:

```
Failed to resolve "frappe-ui/vite". This package is ESM only but it was tried to load by require.
[frappeui-build-config-plugin] indexHtmlPath is required in buildConfig options
Missing "./src/resources/listResource" specifier in "frappe-ui" package
```

Fix (`stages/11-hrms-fix.sh`, idempotent):

- Pin `frappe-ui` to **0.1.120** — the newest **CJS** build that still exposes
  `vite/` and every deep `src/` path HRMS imports (≥0.1.140 is ESM-only,
  ≥0.1.220 blocks deep imports). Pin via `resolutions` on the workspace root +
  `frontend` + `roster`.
- Load the Vite configs as ESM by renaming `vite.config.js` →
  `vite.config.mjs` (tailwind/postcss configs stay CJS, so `"type": "module"`
  is **not** set).
- Disable the newer mandatory plugin: `frappeui({ buildConfig: false })` (HRMS
  configures `build.outDir` and copies `index.html` itself).
- `stages/10-apps.sh` fetches hrms with `--skip-assets` first, then calls the
  fix and runs `bench build --app hrms`.

HRMS 14.12.1 (`aos`) has no package workspace and ships its static assets in the
repository, so it is fetched with `--skip-assets` and needs no frontend build.

### 7. `bench start` Procfile fought the isolated services

The generated Procfile started `redis-server config/redis_*.conf` (shared
ports 13000/11000) and web on 8000/8001/8002. `stages/08-config.sh` rewrites it
so web uses the bench port and Redis lines are removed — systemd owns Redis:

```
web: bench serve --port 8013        # 8014 / 8015 / 8016 respectively
socketio: bench socketio
watch: bench watch
schedule: bench schedule
worker: bench worker 1>> logs/worker.log 2>> logs/worker.error.log
```

### 8. Windows Node leaking into PATH

WSL appends `/mnt/c/Program Files/nodejs` in some shells, so `npx`/`yarn` could
resolve to Windows binaries. The generated `scripts/frappe-env.sh` loads `nvm`
and puts the selected Node first; `.bashrc`/`.profile` source it and default to
Node 24.

### 9. MariaDB tarball client names

The official tarballs ship `mariadb`, `mariadb-dump`, `mariadb-admin`, ... but
`bench new-site` shells out to `mysql`. `stages/03-mariadb.sh` creates
`mysql`, `mysqladmin`, `mysqlcheck`, `mysqldump`, `mysqlimport`, `mysqlshow`,
`mysqld`, `mysqld_safe` symlinks inside each runtime's `bin/` — never globally.

### 10. `mariadb-install-db` refuses to run as root

The installer initializes datadirs as the owning user (`stages/03-mariadb.sh`)
and installs/starts the units separately as root (`stages/05-units.sh`).

### 11. Real backups exceed MariaDB's default packet size (all benches)

`bench restore` pipes the decompressed dump into `mysql` with
`os.system`, and that client does **not** read the per-bench `my.cnf` (Frappe
never passes `--defaults-file`). A real-world Frappe 14 dump had a single
`INSERT` into `tabEmail Queue` of ~179MB; with MariaDB's 16M default (and the
installer's former 64M cap) the import died with:

```
Got a packet bigger than 'max_allowed_packet' bytes
```

Frappe does not surface the SQL error; it only reports
`Table 'tabDefaultValue' missing in the restored site` and leaves the
decompressed `.sql` behind.

Fix, applied by the installer for every bench:

- `max-allowed-packet=512M` in both `[mysqld]` and `[client]` of each
  `services/mariadb/<key>/conf/my.cnf` (`stages/03-mariadb.sh`).
- A managed `[client]` block with `max-allowed-packet=512M` in the owning
  user's `~/.my.cnf`, which is what the `mysql` client spawned by
  `bench restore` actually reads (`stages/03-mariadb.sh`).
- `SET GLOBAL max_allowed_packet=536870912` at provisioning time so an
  already-running server is fixed without a restart
  (`stages/06-db-passwords.sh`).
- `16-verify` now asserts `@@global.max_allowed_packet >= 536870912`.

The value is pinned once in `config/versions.sh`
(`MARIADB_MAX_ALLOWED_PACKET` / `_BYTES`). Retrofit an existing install with
`./setup.sh --only 03-mariadb,06-db-passwords`.

## What was actually run to prove compatibility

See [VERIFICATION.md](VERIFICATION.md) for the recorded output:

- `bench new-site` + `install-app` on all four stacks, DB over TCP to the
  isolated servers.
- `bench migrate` exit 0 on all four sites.
- `bench doctor` clean (schedulers enabled, no pending failures).
- Full `bench start` per bench: web 200, `/api/method/ping` → `pong`, Socket.IO
  listening, 1 worker + 1 scheduler process.
- `wsl.exe --terminate Ubuntu-26.04` then cold boot: all 12 systemd units return
  and all four databases answer TCP queries within seconds.
- `setup.sh --only 16-verify` after the repo was assembled: 70/70 checks passed.
