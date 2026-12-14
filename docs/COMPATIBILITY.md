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
| Default Python | 3.14.4 only | `uv` provides 3.8.20 / 3.10.22 / 3.11.18 / 3.12.16 / 3.14.11 |
| `python3-distutils` | gone (removed in 3.12+) | `uv`-managed interpreters + `uv pip` |
| Default MariaDB | 11.8.6 only (no 10.6) | official tarballs 10.6.28 and 11.8.10, one server per bench |
| `mysqlclient` headers | `default-libmysqlclient-dev` unavailable/conflicting | `libmariadb-dev` (MariaDB connector headers are ABI-compatible) |
| `libxml2` | no candidate package | not needed; lxml wheels bundle their own libxml2 |
| `wkhtmltopdf` | not in 26.04 archive | jammy `wkhtmltopdf 0.12.6.1-3` .deb + `xfonts-75dpi`/`xfonts-base` |
| `libssl` | 3.x | Node 10/12/16/18/20/24 use their bundled OpenSSL |
| `redis-server` | 8.0.x in archive | per-bench instances, distro unit masked |
| systemd | present, reports `degraded` | WSL `getty@tty1`/`user@1000` noise; all Frappe units run fine |
| system Python packages | PEP 668 externally-managed | never install into system Python; `uv` everywhere |
| tarball MariaDB | ships only `mariadb*` client names | `stages/03-mariadb.sh` symlinks `mysql`, `mysqldump`, `mysqladmin`, ... inside each runtime |
| `libaio` | `libaio1t64` provides `libaio.so.1t64` | the MariaDB builds here do not link `libaio.so.1`; no shim needed |

## Preset pins

| Preset | Frappe | Apps | Python (uv) | Node (nvm) | Yarn | MariaDB (tarball) | Redis |
|---|---|---|---|---|---|---|---|
| `v11` | 11.1.69 (`6a6a664`) | ERPNext 11.1.78 (`927d14e`) | 3.8.20 | 10.24.1 | 1.22.22 | **10.6.28** | 8.0.x |
| `v12` | 12.28.1 (`fc6438c`) | ERPNext 12.31.0 (`d6da1a9`) | 3.8.20 | 12.22.12 | 1.22.22 | **10.6.28** | 8.0.x |
| `v13` | 13.58.22 (`5ec534b`) | ERPNext 13.55.2 (`37e00a6`) | 3.10.22 | 16.20.2 | 1.22.22 | **10.6.28** | 8.0.x |
| `v14` | 14.101.1 (`be2f624`) | ERPNext 14.92.15 (`bf3fbb9`) | 3.11.18 | 18.20.8 | 1.22.22 | **10.6.28** | 8.0.x |
| `v15` | 15.130.1 (`c159607`) | ERPNext 15.129.0 (`835041c`) | 3.12.16 | 20.20.2 | 1.22.22 | **10.6.28** | 8.0.x |
| `v16` | 16.65.0 (`314dec4`) | ERPNext 16.63.0 (`316a03a`) | 3.14.11 | 24.24.0 | 1.22.22 | **11.8.10** | 8.0.x |

Bench CLI `frappe-bench 5.31.1` is installed with `uv tool` on Python 3.12.
`uv` 0.13.15 was used for verification (bench 5.31.1 expects `uv~=0.13.5`).
All six verified presets install ERPNext only by default; remove it or add
HRMS and other apps when creating a bench, or save a custom build matrix under
**Presets**.

Every database uses `character_set_server=utf8mb4`,
`collation_server=utf8mb4_unicode_ci`, `log_bin=0`, `max_allowed_packet=512M`,
bind `127.0.0.1`, and per-bench socket/pid/log/tmp. `skip-name-resolve` is
**disabled** (bench creates site users as `user@localhost`; TCP connections from
127.0.0.1 resolve correctly).

## Known incompatibilities and fixes

### 1. `pkg_resources` missing on modern setuptools (v11-v15)

setuptools ≥ 81 removed `pkg_resources`; `google-api-python-client` (pulled in
by ERPNext) still imports it:

```
ModuleNotFoundError: No module named 'pkg_resources'
```

Fix: the manager pins setuptools in old virtualenvs during bench creation —
`80.9.0` for v13-v15, and `75.3.4` (the last release supporting Python 3.8)
for v11/v12.

### 2. Python 3.8 for Frappe 11/12

Frappe 11 and 12 call `collections.Iterable`, which was removed in Python 3.10.
`uv`'s oldest standalone CPython is 3.8.20, so both presets use it. The code and
ERPNext 11/12 imports were verified on 3.8.20.

### 3. Old NumPy / pandas pins (v11 and v12)

ERPNext 11 pins `pandas==0.24.2`, whose metadata uses the invalid requirement
`pytz>=2011k`, so `uv` refuses to resolve it. The closest Python 3.8 wheel is
`pandas==0.25.3`, installed through a uv override at
`manager/constraints/v11-overrides.txt`. That pandas release still uses the
`np.bool` alias, removed in NumPy 1.24.

v12 resolves `pandas>=0.24,<1.2` to 1.1.5 automatically, but its
`openpyxl==2.6.4` imports `numpy.float`, another alias removed in NumPy 1.24:

```
AttributeError: module 'numpy' has no attribute 'float'
```

A `numpy<1.20` constraint is applied to both presets through
`manager/constraints/v11.txt` and `manager/constraints/v12.txt`.

### 4. numpy 2 vs pandas 1.5.3 ABI (v13 only)

ERPNext 13 pins `pandas==1.5.3`, compiled against the NumPy 1.x C ABI:

```
ValueError: numpy.dtype size changed, may indicate binary incompatibility
```

Fix: the manager pins `numpy==1.26.4` in the v13 venv. v14/v15 do not pin
these.

### 5. Jinja2 2.11 needs MarkupSafe < 2.1 (v11 and v12)

Frappe 11 and 12 use `Jinja2` 2.11, which imports `soft_unicode` from
MarkupSafe; MarkupSafe 2.1 removed it. A uv constraint pins `MarkupSafe<2.1`
for both presets.

### 6. node-sass 4.9 needs Node 10 (v11 only)

Frappe 11's lockfile resolves `node-sass` to 4.9.0, which has no Node 12 binary
and then tries to compile with a node-gyp that looks for a `python` executable.
The v11 preset therefore uses Node 10.24.1 (the last Node 10 release), which has
a prebuilt node-sass 4.9.0 binary. v12's node-sass 4.13.1 builds on Node 12.22.12.

### 7. `PyPDF2==1.26.0` sdist vs uv (v13 only)

Frappe 13 depends on `PyPDF2==1.26.0`, which has no wheel and no PEP 517 build
backend. `uv` refuses to build it here.

Fix: a locally built wheel is vendored at
`assets/wheels/pypdf2-1.26.0-py3-none-any.whl` (sha256 pinned in
`config/versions.sh`), copied to `runtimes/wheels/`, and exposed through
`UV_FIND_LINKS` during bench init and app installs.

### 8. MariaDB 11.8 collations are wrong for old Frappe

MariaDB 11.4+ defaults to `utf8mb4_uca1400_ai_ci`, which Frappe 11-15 do not
expect (`Unknown collation` / index-length errors on migrate). The v11-v15
presets therefore use **10.6.28**; only v16 uses 11.8.10, which is what Frappe
16 targets.

Every generated `my.cnf` sets `character-set-server=utf8mb4` and
`collation-server=utf8mb4_unicode_ci` explicitly.

### 9. Frappe v15 caches `app_modules` in Redis — `install-app` silently no-ops

In v15, `setup_module_map()` caches `app_modules` in Redis. After
`bench get-app`, a stale map makes `sync_for()` during `install-app` create
**no doctypes** (the site ends up listed as installed but empty). `clear_cache()`
deletes the Redis key but does not reset the in-memory `local.app_modules`
inside the same process.

Fix: the manager runs `bench --site <site> clear-cache` **before every**
`install-app` and fails loudly on `An error occurred while installing` /
`Traceback`. v13/v14 do not cache this map.

### 10. HRMS v15.37.2 PWA/roster build vs modern `frappe-ui` (v15 only)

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

### 11. `bench start` Procfile fought the isolated services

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

### 12. Windows Node leaking into PATH

WSL appends `/mnt/c/Program Files/nodejs` in some shells, so `npx`/`yarn` could
resolve to Windows binaries. The manager builds each job's `PATH` with the
selected nvm Node first.

### 13. MariaDB tarball client names

The official tarballs ship `mariadb`, `mariadb-dump`, `mariadb-admin`, ... but
`bench new-site` shells out to `mysql`. `stages/03-mariadb.sh` creates
`mysql`, `mysqladmin`, `mysqlcheck`, `mysqldump`, `mysqlimport`, `mysqlshow`,
`mysqld`, `mysqld_safe` symlinks inside each runtime's `bin/` — never globally.

### 14. `mariadb-install-db` refuses to run as root

The manager initializes each datadir as the owning user, then installs/starts
the units through the root helper.

### 15. Real backups exceed MariaDB's default packet size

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

### 16. Frappe 11/12 ignore the bench database port in shell clients

Each bench gets its own MariaDB TCP port, and the older majors mostly honour it
through PyMySQL and `site_config.json`. Their `mysql`/`mysqldump` shell calls do
not:

- v11's `database.py` opened PyMySQL without a port; `model/db_schema.py`
  restore, `utils/backups.py` dumps and the `mariadb` console omitted `-P`.
- v12's `database/db_manager.py restore_database` (used by `new-site` and
  `restore`) and its `mariadb` console omitted `-P`. Its backups already pass the
  port.

Symptom during `bench new-site` or `bench restore`:

```
ERROR 2002 (HY000): Can't connect to server on '127.0.0.1' (115)
```

Fix: `patch_legacy_db_port` in `manager/ops.py` patches the affected call sites
in place after `bench init`, passing `frappe.conf.db_port` with a 3306 fallback.
The patch is idempotent and applied to v11 and v12.

v11's backup code also assumes `sites/<site>/private/backups` already exists and
otherwise prints a backup path without writing a file. For v11/v12,
`create_backup` creates that directory, runs `bench backup`, then moves the new
files into the manager's own backup store.

### 17. Legacy `bench` flags differ by major

`frappe-bench 5.31.1` loads `new-site`, `backup`, `restore` and `install-app`
from the target bench's own Frappe app, so the accepted flags change by major:

| Command | v11 | v12 | v13+ |
|---|---|---|---|
| `new-site` DB address | reads `common_site_config.json` | `--db-host` / `--db-port` | `--db-host` / `--db-port` |
| `new-site` root credentials | `--mariadb-root-username/password` | `--mariadb-root-username/password` | `--db-root-username/password` |
| `new-site` default site | not supported; written to `currentsite.txt` | not supported; written to `currentsite.txt` | `--set-default` |
| `restore` root credentials | `--mariadb-root-username/password` | `--mariadb-root-username/password` | `--db-root-username/password` |
| `restore --force` | app-group flag, before `restore` | subcommand flag | subcommand flag |
| `drop-site` root credentials | `--root-login` / `--root-password` | `--root-login` / `--root-password` | `--db-root-username/password` |
| `drop-site --no-backup` | not supported (always backs up) | supported | supported |
| `backup --backup-path` | not supported | not supported | supported |

The manager encodes these differences in `_new_site_args`, `_drop_site_args`,
`create_backup` and `restore_backup`, so the same UI works across all presets.
For v11/v12 `create_site`, "set as default" is emulated by writing
`sites/currentsite.txt`, and legacy `drop-site` pre-creates the site backup
directory so its mandatory safety backup is written.

## How compatibility is verified

- The platform stages are exercised by `./setup.sh --check` and by a real
  install on Ubuntu 26.04.1.
- The manager core has a stdlib `unittest` suite (`tests/test_manager.py`)
  covering presets, port allocation, app spec parsing, secrets handling and
  registry validation.
- The v11 and v12 presets were verified with `bench init` (including the
  node-sass asset build), `bench get-app erpnext`, `bench new-site`,
  `install-app`, and `bench migrate` on Python 3.8.20 with Node 10.24.1 and
  12.22.12 respectively.
- Manager backups and restores were verified against both legacy benches:
  `bench backup` produced a real MariaDB dump, `bench restore` recreated the
  site with files, and `frappe.get_installed_apps()` still reported
  `['frappe', 'erpnext']` afterwards.
- Bench creation is verified live: `bench new-site` + `install-app`, DB over TCP
  to the isolated server, `bench migrate`, scheduler enabled, web
  `/api/method/ping` → `pong`, Socket.IO, and MariaDB/Redis units returning
  after `wsl --shutdown`.
