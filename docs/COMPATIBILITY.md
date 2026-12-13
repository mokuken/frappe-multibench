# Ubuntu 26.04 Compatibility Matrix

Verified on **Ubuntu 26.04.1 LTS (resolute)** under WSL2 — kernel
`6.18.33.2-microsoft-standard-WSL2`, glibc **2.43-2ubuntu2.8**, 12 vCPU,
7.6 GiB RAM. This is the only WSL distro used for Frappe.

Everything below was executed and checked on this host — no assumptions from
older Ubuntu releases. The fixes are encoded in the platform stages and in
[`manager/ops.py`](../manager/ops.py), which provisions each bench.

## Host-level compatibility

| Component | Ubuntu 26.04 status | What the platform does |
|---|---|---|
| Default Python | 3.14.4 only | `uv` provides 3.10.22 / 3.11.18 / 3.12.16 / 3.14.11 |
| `python3-distutils` | gone (removed in 3.12+) | `uv`-managed interpreters + `uv pip` |
| Default MariaDB | 11.8.6 only (no 10.6) | official tarballs 10.6.28 and 11.8.10, one server per bench |
| `mysqlclient` headers | `default-libmysqlclient-dev` unavailable/conflicting | `libmariadb-dev` (MariaDB connector headers are ABI-compatible) |
| `libxml2` | no candidate package | not needed; lxml wheels bundle their own libxml2 |
| `wkhtmltopdf` | not in 26.04 archive | jammy `wkhtmltopdf 0.12.6.1-3` .deb + `xfonts-75dpi`/`xfonts-base` |
| `libssl` | 3.x | Node 16/18/20/24 use their bundled OpenSSL |
| `redis-server` | 8.0.x in archive | per-bench instances, distro unit masked |
| systemd | present, reports `degraded` | WSL `getty@tty1`/`user@1000` noise; all Frappe units run fine |
| system Python packages | PEP 668 externally-managed | never install into system Python; `uv` everywhere |
| tarball MariaDB | ships only `mariadb*` client names | `stages/03-mariadb.sh` symlinks `mysql`, `mysqldump`, `mysqladmin`, ... inside each runtime |
| `libaio` | `libaio1t64` provides `libaio.so.1t64` | the MariaDB builds here do not link `libaio.so.1`; no shim needed |

## Preset pins

| Preset | Frappe | Apps | Python (uv) | Node (nvm) | Yarn | MariaDB (tarball) | Redis |
|---|---|---|---|---|---|---|---|
| `v13` | 13.58.22 (`5ec534b`) | ERPNext 13.55.2 (`37e00a6`) | 3.10.22 | 16.20.2 | 1.22.22 | **10.6.28** | 8.0.x |
| `v14` | 14.101.1 (`be2f624`) | ERPNext 14.92.15 (`bf3fbb9`) | 3.11.18 | 18.20.8 | 1.22.22 | **10.6.28** | 8.0.x |
| `v15` | 15.130.1 (`c159607`) | ERPNext 15.129.0 (`835041c`) | 3.12.16 | 20.20.2 | 1.22.22 | **10.6.28** | 8.0.x |
| `v16` | 16.65.0 (`314dec4`) | ERPNext 16.63.0 (`316a03a`) | 3.14.11 | 24.24.0 | 1.22.22 | **11.8.10** | 8.0.x |

Bench CLI `frappe-bench 5.31.1` is installed with `uv tool` on Python 3.12.
`uv` 0.13.15 was used for verification (bench 5.31.1 expects `uv~=0.13.5`).
All four verified presets install ERPNext only by default; remove it or add
HRMS and other apps when creating a bench, or save a custom build matrix under
**Presets**.

Every database uses `character_set_server=utf8mb4`,
`collation_server=utf8mb4_unicode_ci`, `log_bin=0`, `max_allowed_packet=512M`,
bind `127.0.0.1`, and per-bench socket/pid/log/tmp. `skip-name-resolve` is
**disabled** (bench creates site users as `user@localhost`; TCP connections from
127.0.0.1 resolve correctly).

## Known incompatibilities and fixes

### 1. `pkg_resources` missing on modern setuptools (v13 + v14 + v15)

setuptools ≥ 81 removed `pkg_resources`; `google-api-python-client` (pulled in
by ERPNext) still imports it:

```
ModuleNotFoundError: No module named 'pkg_resources'
```

Fix: the manager pins `setuptools==80.9.0` in v13/v14/v15 virtualenvs during
bench creation.

### 2. numpy 2 vs pandas 1.5.3 ABI (v13 only)

ERPNext 13 pins `pandas==1.5.3`, compiled against the NumPy 1.x C ABI:

```
ValueError: numpy.dtype size changed, may indicate binary incompatibility
```

Fix: the manager pins `numpy==1.26.4` in the v13 venv. v14/v15 do not pin
these.

### 3. `PyPDF2==1.26.0` sdist vs uv (v13 only)

Frappe 13 depends on `PyPDF2==1.26.0`, which has no wheel and no PEP 517 build
backend. `uv` refuses to build it here.

Fix: a locally built wheel is vendored at
`assets/wheels/pypdf2-1.26.0-py3-none-any.whl` (sha256 pinned in
`config/versions.sh`), copied to `runtimes/wheels/`, and exposed through
`UV_FIND_LINKS` during bench init and app installs.

### 4. MariaDB 11.8 collations are wrong for old Frappe

MariaDB 11.4+ defaults to `utf8mb4_uca1400_ai_ci`, which Frappe 13/14/15 do not
expect (`Unknown collation` / index-length errors on migrate). The v13/v14/v15
presets therefore use **10.6.28**; only v16 uses 11.8.10, which is what Frappe
16 targets.

Every generated `my.cnf` sets `character-set-server=utf8mb4` and
`collation-server=utf8mb4_unicode_ci` explicitly.

### 5. Frappe v15 caches `app_modules` in Redis — `install-app` silently no-ops

In v15, `setup_module_map()` caches `app_modules` in Redis. After
`bench get-app`, a stale map makes `sync_for()` during `install-app` create
**no doctypes** (the site ends up listed as installed but empty). `clear_cache()`
deletes the Redis key but does not reset the in-memory `local.app_modules`
inside the same process.

Fix: the manager runs `bench --site <site> clear-cache` **before every**
`install-app` and fails loudly on `An error occurred while installing` /
`Traceback`. v13/v14 do not cache this map.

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

Fix (`apply_hrms_patch` in `manager/ops.py`, idempotent):

- Pin `frappe-ui` to **0.1.120** — the newest **CJS** build that still exposes
  `vite/` and every deep `src/` path HRMS imports (≥0.1.140 is ESM-only,
  ≥0.1.220 blocks deep imports). Pin via `resolutions` on the workspace root +
  `frontend` + `roster`.
- Load the Vite configs as ESM by renaming `vite.config.js` →
  `vite.config.mjs` (tailwind/postcss configs stay CJS, so `"type": "module"`
  is **not** set).
- Disable the newer mandatory plugin: `frappeui({ buildConfig: false })` (HRMS
  configures `build.outDir` and copies `index.html` itself).
- The manager fetches hrms with `--skip-assets` first, then calls the fix and
  runs `bench build --app hrms`.

HRMS 14.12.1 has no package workspace and ships its static assets in the
repository, so it is fetched with `--skip-assets` and needs no frontend build.

### 7. `bench start` Procfile fought the isolated services

The generated Procfile started `redis-server config/redis_*.conf` (shared
ports 13000/11000) and web on 8000/8001/8002. The manager rewrites it so web
uses the bench port and Redis lines are removed — systemd owns Redis:

```
web: bench serve --port <bench-web-port>
socketio: bench socketio
watch: bench watch
schedule: bench schedule
worker: bench worker 1>> logs/worker.log 2>> logs/worker.error.log
```

### 8. Windows Node leaking into PATH

WSL appends `/mnt/c/Program Files/nodejs` in some shells, so `npx`/`yarn` could
resolve to Windows binaries. The manager builds each job's `PATH` with the
selected nvm Node first.

### 9. MariaDB tarball client names

The official tarballs ship `mariadb`, `mariadb-dump`, `mariadb-admin`, ... but
`bench new-site` shells out to `mysql`. `stages/03-mariadb.sh` creates
`mysql`, `mysqladmin`, `mysqlcheck`, `mysqldump`, `mysqlimport`, `mysqlshow`,
`mysqld`, `mysqld_safe` symlinks inside each runtime's `bin/` — never globally.

### 10. `mariadb-install-db` refuses to run as root

The manager initializes each datadir as the owning user, then installs/starts
the units through the root helper.

### 11. Real backups exceed MariaDB's default packet size

`bench restore` pipes the decompressed dump into `mysql` with
`os.system`, and that client does **not** read the per-bench `my.cnf` (Frappe
never passes `--defaults-file`). A real-world Frappe 14 dump had a single
`INSERT` into `tabEmail Queue` of ~179MB; with MariaDB's 16M default the import
died with:

```
Got a packet bigger than 'max_allowed_packet' bytes
```

Frappe does not surface the SQL error; it only reports
`Table 'tabDefaultValue' missing in the restored site` and leaves the
decompressed `.sql` behind.

Fix, applied for every bench:

- `max-allowed-packet=512M` in both `[mysqld]` and `[client]` of each
  `services/mariadb/<key>/conf/my.cnf`.
- A managed `[client]` block with `max-allowed-packet=512M` in the owning
  user's `~/.my.cnf`, which is what the `mysql` client spawned by
  `bench restore` actually reads (written by `stages/03-mariadb.sh`).
- `SET GLOBAL max_allowed_packet=536870912` at provisioning time so an
  already-running server is fixed without a restart.
- The manager reports the current server value in bench health.

The value is pinned once in `config/versions.sh`
(`MARIADB_MAX_ALLOWED_PACKET` / `_BYTES`). Refresh an existing install with
`./setup.sh --only 03-mariadb`.

## How compatibility is verified

- The platform stages are exercised by `./setup.sh --check` and by a real
  install on Ubuntu 26.04.1.
- The manager core has a stdlib `unittest` suite (`tests/test_manager.py`)
  covering presets, port allocation, app spec parsing, secrets handling and
  registry validation.
- Bench creation is verified live: `bench new-site` + `install-app`, DB over TCP
  to the isolated server, `bench migrate`, scheduler enabled, web
  `/api/method/ping` → `pong`, Socket.IO, and MariaDB/Redis units returning
  after `wsl --shutdown`.
