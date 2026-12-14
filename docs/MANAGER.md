# Frappe Multibench

The **Frappe Multibench** is a local web control room for the benches in a
`frappe-multibench` install. It runs as your normal user on
`http://127.0.0.1:8090` and lets you list, create, delete and maintain benches
from a browser instead of typing long `bench` sequences.

It is a thin, opinionated wrapper: every operation calls the same `bench`
commands and systemd units that `setup.sh` produces, so the version pins and
isolation guarantees of the original install are preserved.

```
 ┌──────────────────────────┐        sudo -n (pinned)        ┌───────────────────────────┐
 │  Browser  →  FastAPI app │ ────────────────────────────► │ /usr/local/sbin/          │
 │  (your user, 127.0.0.1)  │   systemd + MariaDB/Redis     │ frappe-multibench-helper  │
 └────────────┬─────────────┘                               └────────────┬──────────────┘
              │ bench CLI / subprocess                                  │ systemctl
              ▼                                                         ▼
     ~/frappe/benches/<key>-bench                              frappe-mariadb-<key>,
     ~/frappe/.secrets.env                                     frappe-redis-<key>-{cache,queue}
```

---

## What it can do

- **List every bench** discovered under `$FRAPPE_ROOT/benches/*-bench`, plus any
  bench recorded in the manager registry (so a temporarily missing directory is
  still shown and can be repaired).
- **Create a bench** from a verified preset (v11 / v12 / v13 / v14 / v15 / v16) or a custom
  build matrix, with the right Python, Node, MariaDB and port layout, or pick
  individual values.
- **Delete a bench** with a typed confirmation; removes its sites, units,
  registry entry and secrets. Back up first if you need the data.
- **Start / stop / restart** the stack, and control the MariaDB + two Redis
  units independently.
- **Install and uninstall apps** by name, `name:ref`, Git URL, or Git URL with
  `@ref` (for forks), keeping the pinned refs.
- **Create and drop sites** inside a bench.
- **Back up and restore** a site (database + public + private files + site
  config), with upload of existing backup files.
- **Migrate, clear cache, toggle the scheduler, build assets, ping** a site.
- **Watch jobs** with live, redacted logs and cancel a running job.
- **Read credentials** (MariaDB root and site `Administrator`) on demand.
- **Download backups** and inspect on-disk logs and disk usage.
- **Check GitHub for updates** and fast-forward the manager checkout from
  **Settings → Updates**, without touching benches or their pinned runtimes.

---

## Requirements

- The manager runs on the same Ubuntu 26.04 host/WSL2 distro as the install.
- Python 3.11+ and either `uv` or `python3-venv` (the launcher creates
  `.venv` for you).
- A platform install (`./setup.sh`) at `$FRAPPE_ROOT` (default `~/frappe`).
  This prepares the runtimes, MariaDB tarballs and manager but creates no
  benches.
- `sudo` + `visudo` to install the root helper **once** if you want create,
  delete, start, stop and restart. Without the helper the UI still lists and
  inspects benches in read-only mode.

---

## Quick start

On a fresh Ubuntu 26.04 install, from the repository root:

```bash
./setup.sh                       # platform only: runtimes + MariaDB + manager venv
./manager.sh --install-sudoers   # once: install the narrow root helper
./manager.sh                     # start the web UI
```

Open **http://127.0.0.1:8090**, click **New bench**, and pick a preset. The
manager provisions that bench end-to-end (MariaDB, Redis, units, `bench init`,
site, apps) in the background. Create as many benches as you need from the
v11/v12/v13/v14/v15/v16 presets.

The first run creates `.venv`, installs `manager/requirements.txt`, and prints
the resolved install root, manager data directory and URL. Stop with `Ctrl-C`.

### Run as a service

```bash
./manager.sh --install-service
```

Installs `frappe-multibench.service`, a system unit that runs the manager as your
user (`Restart=on-failure`), and starts it. Manage it with:

```bash
systemctl status frappe-multibench
journalctl -u frappe-multibench -f
sudo systemctl disable --now frappe-multibench
```

### Options

```
./manager.sh --port 8091          start on a different port
./manager.sh --host 127.0.0.1     bind address
./manager.sh --root /srv/frappe   alternate install root
./manager.sh --reload             auto-reload (development)
./manager.sh --install-sudoers    install/refresh the root helper
./manager.sh --install-service    install the systemd unit
```

### Environment

| Variable | Default | Purpose |
|---|---|---|
| `FM_ROOT` | `~/frappe` | Install root (`FRAPPE_ROOT` also accepted). |
| `FM_HOST` | `127.0.0.1` | Bind address. Non-loopback requires `FM_PASSWORD`. |
| `FM_PORT` | `8090` | Bind port. |
| `FM_PASSWORD` | *(empty)* | Enable HTTP Basic auth. |
| `FM_USER` | `admin` | Basic-auth username. |
| `FM_MAX_UPLOAD_MB` | `4096` | Max restore upload size. |
| `FM_COMMAND_TIMEOUT` | `3600` | Per-command timeout (seconds). |
| `FM_UPDATE_CHECK` | `1` | Set to `0` / `false` to disable the background GitHub check. |
| `FM_UPDATE_INTERVAL` | `21600` | Seconds between background checks (6 hours; minimum 300). |
| `FM_UPDATE_TTL` | `900` | Seconds a check result stays cached before the next probe. |

---

## Updates

The manager runs from a git checkout and checks its current branch's upstream on
GitHub (`mokuken/frappe-multibench`). The first check runs at startup, then every
`FM_UPDATE_INTERVAL` seconds.

- A newer upstream commit raises an **Update available** banner on every page.
- **Settings → Updates** shows the local commit, the remote commit, the newest
  release tag (when GitHub has one) and a manual **Check GitHub now** button.
- **Update now** is enabled only on a clean checkout of a branch with an
  upstream. It runs as a normal background job: `git fetch --prune origin`,
  `git merge --ff-only <upstream>`, then `./manager.sh --bootstrap` when
  `manager/requirements.txt` changed.
- Restart the manager afterwards to load the new Python code. The job log says
  whether the root helper or platform stages also changed.

The update path is deliberately narrow: it never runs `bench update`, never
writes under `$FRAPPE_ROOT`, and never changes an existing bench's Python, Node
or MariaDB pins. Diverged histories, detached HEADs, dirty checkouts and offline
hosts are reported, not forced. Set `FM_UPDATE_CHECK=0` to stop all outbound
checks; manual `git pull --ff-only` keeps working.

---

## The UI

| Page | What you do there |
|---|---|
| **Dashboard** (`/`) | Every bench with version, apps, sites, ports, service health and a start/stop control. Live tiles refresh while jobs run. |
| **New bench** (`/benches/new`) | Pick a key, preset and optional apps; each custom app is checked against its Git remote (private repos ask for a username and token), and the derived ports preview before you commit. |
| **Presets** (`/presets`) | The verified v11/v12/v13/v14/v15/v16 build matrix plus your custom matrices; add or remove your own build matrix here. |
| **Bench** (`/benches/<key>`) | Overview, apps, sites, maintenance, backups, logs and credentials for one bench. |
| **Jobs** (`/jobs`) | All background jobs with status and redacted output. |
| **Job** (`/jobs/<id>`) | Live log stream for one job, with cancel. |
| **Health** (`/health`) | Host checks, disk, and every bench's systemd units and ports; `/healthz` stays available as JSON for scripts. |
| **Settings** (`/settings`) | Resolved paths, helper status, installed runtimes, GitHub update status and environment. |

Confirmations are required for destructive actions (delete bench, drop site,
restore, delete backup). Deleting a bench or dropping a site asks you to type
the key/name.

---

## Bench lifecycle

### Create

1. Choose a **key** (lowercase, `a-z0-9-`, 2–31 chars). This becomes
   `<key>-bench`, `<key>.localhost`, and the unit suffix.
2. Choose a **preset** (`v11`/`v12`/`v13`/`v14`/`v15`/`v16` or a custom build matrix).
   Verified presets carry the pinned Frappe ref, Python, Node and MariaDB
   version and install the matching ERPNext release by default. Custom
   matrices are created under **Presets** and stored in
   `<root>/manager/presets.json`.
3. Optionally add apps (`erpnext:v15.129.0`, `https://github.com/org/custom@v1.2`).
   Private HTTPS repositories also take `username` and `token` fields; the UI
   asks for them after verification reports `code: "auth_required"`.
4. Ports are derived from the web port with the standard offsets:
   socketio `+1000`, cache `+5100`, queue `+3100`, db `-4700`,
   file watcher `-1300`.

The job downloads/extracts the pinned MariaDB tarball if needed, generates
`my.cnf` and the Redis configs, installs and starts the three systemd units,
runs `bench init` at the pinned tag, writes `common_site_config.json`, creates
the site, installs the apps, applies the HRMS patch when HRMS is selected,
migrates, enables the scheduler and enables the stack. The bench is recorded in
`$FRAPPE_ROOT/manager/benches.json`.

> Creation needs the root helper. If `Settings.helper_path` resolves to the repo
> copy and `sudo -n` fails, the job stops before touching the system and the UI
> shows the helper error.

### Delete

Delete removes the bench directory, its sites, the three units and the registry
entry, and scrubs that bench's secrets. It is irreversible, so take a backup
first. The job refuses if a unit cannot be stopped.

---

## Apps

App specs accept:

| Spec | Meaning |
|---|---|
| `erpnext` | Frappe's `erpnext` repository at its default branch. |
| `erpnext:v15.129.0` | The same repo pinned to `v15.129.0`. |
| `https://github.com/org/app` | A fork or third-party app by URL. |
| `https://github.com/org/app@v1.2.3` | The URL pinned to a tag/branch. |

The URL is stored so forks are not silently rewritten to
`github.com/frappe/<name>`. Uninstalling an app runs
`bench --site <site> uninstall-app <app> --yes`; `frappe` itself cannot be
removed.

### Private repositories

Both **New bench → Add app** and **Bench → Apps → Fetch and install** verify the
repository first. When Git reports that the remote is missing or private, the
form reveals two fields:

| Field | Value |
|---|---|
| Git username | The account that owns the token. |
| Personal access token | A token with read access to the repository (for GitHub, a fine-grained token with **Contents: read**). |

Credentials are only accepted for `https://` URLs. The manager passes them to
Git through an environment-backed askpass helper, so the token never appears in
the command line, job log, `manager/jobs/*.json`, the registry, `apps.txt` or the
checkout's remote URL. Ambient credential hooks inherited from the launching
shell (VS Code's askpass helper, cached credential stores) are removed for
manager Git operations; private repositories therefore fail fast and ask instead
of succeeding invisibly.

Credentials are used for the duration of the job. Tick **Remember token for this
host** to store them per host in `$FRAPPE_ROOT/.secrets.env` (mode `600`) so a
later app from the same host can reuse them. Job logs redact the token. Remove a
saved credential by deleting the matching `GIT_USER_<HOST>` and
`GIT_TOKEN_<HOST>` lines from that file.

If `apps/<name>` already exists, the manager compares its `upstream`/`origin`
remote with the requested URL and reports a mismatch rather than pretending a
fresh fetch happened.

---

## Backups and restore

**Backup** runs `bench --site <site> backup --with-files` into a timestamped
folder under `$FRAPPE_ROOT/manager/backups/<key>/<site>__<timestamp>/`, and
classifies the database dump, public files, private files and site config. You
can download individual files from the bench page. Frappe 11/12 have no
`--backup-path` flag, so the manager lets them write to the site's standard
`sites/<site>/private/backups` directory and moves the new files into the same
per-bench store.

**Restore** accepts a backup from the manager's own store or an uploaded file
set, stops the stack, creates the site's database if needed, runs
`bench --site <site> restore` with the database and file archives, applies the
migrate step, and restarts the stack. Restore requires the MariaDB root
password and refuses oversized dumps unless the server's
`max_allowed_packet` is large enough (managed benches set it to 512M). For
Frappe 11/12 the manager passes their `--mariadb-root-*` flags and the
`--force` placement each major expects.

Uploads are size-checked and stored under `$FRAPPE_ROOT/manager/uploads` with
owner-only permissions.

---

## Jobs and logs

Long operations run in a background thread pool, so the browser never blocks:

- Each job gets a persistent log in `$FRAPPE_ROOT/manager/jobs/<job_id>.log`.
- Logs are **redacted**: known secret values and anything matching
  `--db-root-password=…`, `--admin-password=…`, `--encryption-key=…` are
  replaced with `****`. Commands whose arguments contain secrets are logged as
  `$ [command hidden: arguments contain secrets]`.
- The UI polls `/api/jobs/<id>` and follows the log; the job page streams it.
- A running job can be cancelled, which terminates its process group.

Job state lives in memory for the process lifetime; logs persist on disk so a
restart does not lose the history you can read.

---

## Security model

- The web app **never runs as root**. It binds `127.0.0.1` by default and
  refuses a non-loopback bind unless `FM_PASSWORD` is set.
- Privileged work goes through **one** root-owned script,
  `/usr/local/sbin/frappe-multibench-helper`, pinned by
  `/etc/sudoers.d/frappe-multibench` with `NOPASSWD` for that exact command path.
- The helper validates every argument (key, user, MariaDB version, ports) and
  generates the systemd units itself; it never accepts unit content from the
  caller. It only accepts `check`, `install`, `remove`, `start`, `stop`,
  `restart`, `status`.
- `.secrets.env` stays mode `600`. The manager reads it but never writes it to
  logs, the UI list, or job output. Credentials are shown only on the explicit
  credentials endpoint.
- `manager/benches.json`, backups, uploads and jobs live in
  `$FRAPPE_ROOT/manager` (mode `700`) and are created by the app.
- State-changing requests are origin-checked; cross-origin `POST`s are rejected.
- Update checks are outbound HTTPS reads of the public GitHub API plus
  `git ls-remote`. Applying an update requires an explicit click, a clean
  checkout and a fast-forward merge; the manager never auto-merges or resets.
- This is still a **local development** tool — there is no TLS, user
  management, or rate limiting. Put it behind your own proxy if you expose it.

To revoke privilege escalation at any time:

```bash
sudo rm /etc/sudoers.d/frappe-multibench /usr/local/sbin/frappe-multibench-helper
```

---

## Architecture

```
manager/
  __main__.py     argparse + uvicorn runner
  app.py          FastAPI app, routes, auth/origin middleware, uploads
  config.py       Settings, presets, port derivation, path resolution
  registry.py     bench discovery, benches.json, validation, port allocation
  secrets.py      .secrets.env read/write + redaction values
  runner.py       JobManager, streaming commands, cancellation, redacted logs
  services.py     helper calls, systemd/redis state, stack control, env
  backups.py      backup/restore pipelines, backup metadata
  ops.py          create/delete bench, apps, sites, maintenance
  updates.py      GitHub update check + fast-forward job
  privhelper.sh   validated root helper (installed by --install-sudoers)
  templates/      Jinja2 pages (base, dashboard, new_bench, bench, jobs, job, health, settings)
  static/         fm.css + fm.js (all UI behaviour)
```

The registry is the merge point: discovery reads
`$FRAPPE_ROOT/benches/*-bench`, reads each bench's `sites/common_site_config.json`
and Frappe `__init__.py`, and overlays the persisted manifest so notes and
intentionally-missing benches survive restarts.

### API

The UI is built on a small JSON API (all paths under the manager origin):

```
GET  /healthz                                   manager liveness as JSON
GET  /api/update                                cached update state (probes if empty)
POST /api/update/check                          force a GitHub check now
POST /api/update/apply                          fast-forward as a background job
GET  /api/status
GET  /api/benches
POST /api/benches
POST /api/apps/verify
GET  /api/presets
POST /api/presets
POST /api/presets/{key}/delete
POST /api/benches/{key}/delete
POST /api/benches/{key}/services/{action}      action = start|stop|restart|status
POST /api/benches/{key}/stack/{action}
GET  /api/benches/{key}/stack/log
POST /api/benches/{key}/migrate
POST /api/benches/{key}/clear-cache
POST /api/benches/{key}/scheduler
POST /api/benches/{key}/build
POST /api/benches/{key}/ping
GET  /api/benches/{key}/credentials
POST /api/benches/{key}/sites
POST /api/benches/{key}/sites/{site}/drop
POST /api/benches/{key}/apps/install
POST /api/benches/{key}/apps/{app}/uninstall
GET  /api/benches/{key}/backups
POST /api/benches/{key}/backups
POST /api/benches/{key}/backups/{backup_id}/delete
GET  /api/benches/{key}/backups/{backup_id}/download/{name}
POST /api/benches/{key}/restore
GET  /api/benches/{key}/logs
GET  /api/benches/{key}/logs/read
GET  /api/jobs
GET  /api/jobs/{job_id}
POST /api/jobs/{job_id}/cancel
```

Most mutating calls return a **job** you then poll. `GET /api/status` is a cheap
summary suitable for the dashboard tiles.

`POST /api/apps/verify` accepts one app object (`name`, `ref`, `url`,
`username`, `token`) and returns `{"ok": true, "app": {...}}`. A failed lookup
returns `{"ok": false, "error": "...", "code": "..."}` where `code` is
`auth_required` (no credentials supplied), `auth_failed` (credentials rejected)
or `timeout`. The same app object shape is accepted in `POST /api/benches` and
`POST /api/benches/{key}/apps/install`; tokens stay in the request and are never
written to job parameters.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `helper check` returns `ok:false` | Run `./manager.sh --install-sudoers` as your normal user. It needs `sudo` + `visudo`. |
| `sudo: interactive authentication is required` | The sudoers rule is missing or points at a different helper path. Reinstall the helper. |
| Create/start/stop/delete are disabled | Expected without the helper; the UI still lists and inspects benches. |
| `Refusing to bind a non-loopback address without authentication` | Set `FM_PASSWORD` before using `--host 0.0.0.0`. |
| Multibench starts but shows no benches | Check `FM_ROOT` / `--root` points at the install (default `~/frappe`), and that `benches/*-bench` exist. |
| Update status says `unknown` | The host could not reach GitHub. Check DNS/proxy, then **Check GitHub now**; manual `git pull` still works. |
| **Update now** is disabled | The checkout is dirty, detached, diverged, or has no upstream. Commit/stash or pull manually in a terminal. |
| New code not active after updating | Restart the manager (`sudo systemctl restart frappe-multibench`, or stop and run `./manager.sh`). |
| Restore fails on `max_allowed_packet` | The dump has a 100MB+ `INSERT`; every managed bench uses 512M on both server and client. Refresh `~/.my.cnf` with `./setup.sh --only 03-mariadb`. |
| A job is stuck | Open the job page, read the log, then cancel. Check the matching bench log under `$FRAPPE_ROOT/logs`. |
| Login/credentials wrong after restore | Restore can reset the site admin password; read the current value on the bench credentials panel. |
| Ports collide | Ports derive from the web port. Pick a different web port when creating the bench; the preview shows the derived set. |

Compatibility pins and why they exist: [COMPATIBILITY.md](COMPATIBILITY.md).

---

## Testing the manager

Unit tests use the standard library (no pytest) and never touch real benches:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

They cover preset completeness, port derivation, registry discovery against a
temporary fake root, key/site/app-spec validation, secrets persistence and
redaction.
