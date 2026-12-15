# Frappe Multibench

[![License: MIT](https://img.shields.io/badge/license-MIT-2f6f4f)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Ubuntu%2026.04%20%C2%B7%20WSL2-e95420)](docs/COMPATIBILITY.md)
[![Frappe](https://img.shields.io/badge/Frappe-v11%20to%20v16-0089ff)](docs/COMPATIBILITY.md)
[![GitHub stars](https://img.shields.io/github/stars/mokuken/frappe-multibench?style=flat&color=ec6500)](https://github.com/mokuken/frappe-multibench)

Provision an **isolated, version-pinned Frappe platform** on a fresh
**Ubuntu 26.04 LTS (WSL2)** machine, then create and manage **any number of
benches** from a local **web UI** — list, create, delete, install apps, and back
up/restore sites without memorising `bench` commands.

![Frappe Multibench dashboard showing five benches with their Frappe versions, pinned runtimes, ports and MariaDB/Redis health](docs/assets/dashboard.png)

*The dashboard: every bench, its pinned runtimes and ports, and the health of
its MariaDB and Redis services at a glance.*

Source and issue tracker: **https://github.com/mokuken/frappe-multibench**.
The manager checks that repository for newer commits and can fast-forward
itself from **Settings → Updates** (see [Updating](#updating)); existing benches
and their pins are never touched.

A fresh `./setup.sh` prepares the platform only: system packages, five Python
and six Node runtimes, the MariaDB tarballs, and the manager. **It creates no
benches.** Create them from the UI, choosing a v11/v12/v13/v14/v15/v16 preset or
your own values.

Built and verified on Ubuntu 26.04.1 LTS (WSL2, x86_64) in December 2026. The
web control room is documented in [docs/MANAGER.md](docs/MANAGER.md); the
platform and compatibility notes are in [`docs/`](docs/).

Every bench owns its **Python**, **Node**, **MariaDB server**, **two Redis
instances**, **ports**, **site**, **logs** and **venv**. Nothing that can cause
cross-version interference is shared. All database/cache servers are systemd
units that come back automatically after a reboot or `wsl --shutdown`.

---

## Quick start

### 1. Install Ubuntu 26.04 in WSL (once)

```powershell
wsl --install -d Ubuntu-26.04
wsl -d Ubuntu-26.04
# create your Linux username/password, then exit
```

Enable systemd inside WSL — add this to `/etc/wsl.conf`:

```ini
[boot]
systemd=true
```

Then from Windows: `wsl --shutdown`.

### 2. Run the installer (platform only — no benches)

Inside the Ubuntu shell:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/mokuken/frappe-multibench.git
cd frappe-multibench

./setup.sh --check                # preflight + print the plan, changes nothing
./setup.sh --install-helper       # platform + authorize the manager helper
```

`setup.sh` asks for your sudo password for the root stage (`00-system`). The
platform needs roughly **4–6 GB** of disk and a working internet connection
(GitHub, PyPI, archive.mariadb.org, nodejs.org). Each bench you create later
adds about **2–3 GB**.

If you prefer to authorize the helper separately, run `./setup.sh` and then
`./manager.sh --install-sudoers`.

Optional Windows convenience wrapper:

```powershell
.\bootstrap.ps1 -RepoUrl https://github.com/mokuken/frappe-multibench.git
```

It installs the WSL distro if missing, clones the repo inside WSL and runs
`setup.sh` (platform only). The first Ubuntu launch (user creation) is
interactive and must be done once before the wrapper can continue. Add
`-DryRun` to print the commands it would run in WSL without executing them.

### 3. Start the manager and create a bench

```bash
./manager.sh                     # http://127.0.0.1:8090
```

In the UI, open **New bench**, choose a preset (v11/v12/v13/v14/v15/v16) and a key, and
create it. The manager provisions that bench's MariaDB, Redis, systemd units,
`bench init`, site and apps in the background. When it finishes, open

```
http://<key>.localhost:<web-port>
```

Login user is `Administrator`; read the current password on the bench's
**Credentials** panel.

`*.localhost` resolves to `127.0.0.1` in current browsers. If yours does not,
add your bench keys to `C:\Windows\System32\drivers\etc\hosts`, e.g.:

```
127.0.0.1 mybench.localhost
```

---

## Frappe Multibench (web UI)

The repo ships a local web control room for the benches. It runs as your normal
user on `http://127.0.0.1:8090` and drives the same `bench` commands and
systemd units that the platform provides, so the pins and isolation are kept.

```bash
./manager.sh --install-sudoers   # once: install the narrow root helper
./manager.sh                     # start the UI (creates .venv on first run)
```

Open **http://127.0.0.1:8090**. From there you can:

- see every bench discovered under `$FRAPPE_ROOT/benches/*-bench`, with version,
  apps, sites, ports and service health;
- **create** a bench from a verified v11/v12/v13/v14/v15/v16 preset (pinned Python, Node,
  MariaDB and the standard port layout), from your own saved build matrix, or
  pick values yourself;
- **delete** a bench, with a typed confirmation;
- **start/stop/restart** the stack and the MariaDB + Redis units;
- **install/uninstall apps** by name, `name:ref`, Git URL, or `url@ref`,
  including private HTTPS repositories with a username and access token;
- create and **drop sites**;
- **back up and restore** a site (database + files + config), including uploads;
- **migrate, clear cache, toggle the scheduler, build, ping**;
- follow **background jobs** in a live, redacted log and cancel them;
- read DB/site credentials on demand and download backups;
- **check GitHub for updates** and fast-forward the manager checkout from
  **Settings → Updates** (existing benches and their pins stay untouched).

Everything privileged goes through a single root-owned helper,
`/usr/local/sbin/frappe-multibench-helper`, pinned by
`/etc/sudoers.d/frappe-multibench`. The web app itself never runs as root. Without
the helper it still lists and inspects benches in read-only mode.

Run it as a service with `./manager.sh --install-service`, then
`systemctl status frappe-multibench`. Full reference — options, environment
variables, API, security model and troubleshooting — is in
[docs/MANAGER.md](docs/MANAGER.md).

---

## Updating

The manager knows it is a git checkout and watches
[github.com/mokuken/frappe-multibench](https://github.com/mokuken/frappe-multibench):

- At startup, then every six hours, it checks the current branch's upstream in
  the background. When GitHub has newer commits, every page shows an
  **Update available** banner with the new commit subject and a link.
- **Settings → Updates** shows the local commit, the newest remote commit and a
  **Check GitHub now** button. On a clean checkout, **Update now** runs
  `git fetch` + `git merge --ff-only` as a tracked background job and refreshes
  the manager dependencies when `manager/requirements.txt` changed.
- Restart the manager afterwards to load the new code:

```bash
sudo systemctl restart frappe-multibench   # if installed as a service
# or stop the UI and start it again: ./manager.sh
```

The manual equivalent, from a terminal:

```bash
cd ~/frappe-multibench
git pull --ff-only
./manager.sh --bootstrap      # only reinstalls deps when requirements changed
./manager.sh
```

Updates only move the **manager checkout**. They never run `bench update`,
never touch `$FRAPPE_ROOT`, and never change an existing bench's Python, Node or
MariaDB pins. If a release changes `manager/privhelper.sh`, refresh the root
helper once with `./manager.sh --install-sudoers`; if it changes the platform
stages, re-run `./setup.sh` (it skips finished work).

Automatic updates are refused on a dirty checkout, a detached HEAD or a branch
without an upstream — commit/stash first or pull manually. Disable background
checks entirely with `FM_UPDATE_CHECK=0`.

---

## Bench presets

The manager ships six verified presets, each pinned to the newest release of
its Frappe major. They reuse the runtime pins that the compatibility fixes were
tested against, and allocate a fresh port block for each new bench.

| Preset | Frappe | Apps | Python (uv) | Node (nvm) | MariaDB |
|---|---|---|---|---|---|
| `v11` | 11.1.69 | ERPNext 11.1.78 | 3.8.20 | 10.24.1 | 10.6.28 |
| `v12` | 12.28.1 | ERPNext 12.31.0 | 3.8.20 | 12.22.12 | 10.6.28 |
| `v13` | 13.58.22 | ERPNext 13.55.2 | 3.10.22 | 16.20.2 | 10.6.28 |
| `v14` | 14.101.1 | ERPNext 14.92.15 | 3.11.18 | 18.20.8 | 10.6.28 |
| `v15` | 15.130.1 | ERPNext 15.129.0 | 3.12.16 | 20.20.2 | 10.6.28 |
| `v16` | 16.65.0 | ERPNext 16.63.0 | 3.14.11 | 24.24.0 | 11.8.10 |

You can override the key, Python, Node, MariaDB version, apps and ports in the
**New bench** form. Add an app by name with an optional branch/tag and Git URL;
the manager verifies the repository and ref with `git ls-remote` before adding
it to the list.

Need a combination the verified matrix does not cover? Open **Presets → Add a
build matrix** to pin your own Frappe ref and runtime versions. Custom matrices
are stored in `~/frappe/manager/presets.json`, show up next to the verified
presets on **New bench**, and can be removed again from Settings.

Tooling: `frappe-bench 5.31.1` (installed with `uv tool` on Python 3.12),
`uv` 0.13.x, `yarn 1.22.22`, distro Redis 8.0.x, wkhtmltopdf 0.12.6.1
(jammy build), MariaDB official binary tarballs.

Why these pins: see [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md). In short,
Frappe 11-15 need MariaDB 10.6 (`utf8mb4_unicode_ci`), Frappe 16 targets
MariaDB 11.8, and separate Node/Python runtimes are required to build the
respective asset pipelines. Frappe 11/12 stay on Python 3.8 (their code uses
`collections.Iterable`) and legacy Node versions for `node-sass`.

---

## What the installer does

The stages are idempotent; re-running skips work that is already done. The
default install is **platform only** and creates no benches.

| Stage | Runs as | Purpose |
|---|---|---|
| `00-system` | root | APT build/runtime packages, wkhtmltopdf, mask distro `redis-server`, create `~/frappe` tree |
| `01-runtimes` | user | `uv` + CPython 3.8/3.10/3.11/3.12/3.14, `nvm` + Node 10/12/16/18/20/24 + yarn, bench CLI, vendored PyPDF2 wheel |
| `03-mariadb` | user | download/verify MariaDB 10.6.28 + 11.8.10 tarballs, MySQL client aliases, 512M client packet cap; **no per-bench instances** |
| `20-manager` | user | create `.venv` and install the manager dependencies |

The manager then creates each bench's `my.cnf`, datadir, Redis configs, systemd
units, passwords, `bench init`, site and apps when you create it.

### Options

```
./setup.sh                     platform only (no benches)
./setup.sh --install-helper    also install the manager helper + sudoers rule
./setup.sh --check             preflight and stage plan only
./setup.sh --only 03-mariadb   run specific stages (comma-separated)
./setup.sh --from 03-mariadb   resume from a stage
./setup.sh --skip 20-manager   skip stages
./setup.sh --root /srv/frappe  install root (default: $HOME/frappe)
./setup.sh --user alice        account that owns the benches (default: invoking user)
```

Resume after a failure with `--from <stage>`; re-run the whole thing any time —
finished stages are detected and skipped. Existing benches, datadirs and
secrets are never modified by the platform run.

---

## Layout after install

```
~/frappe/
  benches/                               # empty after a platform install; <key>-bench/ per bench
  runtimes/mariadb/{10.6.28,11.8.10}/    # official tarballs, client aliases
  runtimes/wheels/pypdf2-1.26.0-*.whl    # vendored wheel for v13
  services/mariadb/<key>/{conf,data,logs,run}/   # created with each bench
  services/redis/<key>-{cache,queue}/    # created with each bench
  logs/                                  # provisioning + bench logs
  manager/                               # web UI state: benches.json, backups, jobs, uploads
  .secrets.env                           # created with the first bench; mode 600
```

On a clean platform install there are **no** `<key>-bench` directories and no
MariaDB/Redis service instances yet — the manager creates them per bench. The
repository itself contains no runtime data: `benches/`, `services/`,
`runtimes/`, `logs/` and `.secrets.env` are all created under `--root` and
ignored by git.

### Repository layout

```
setup.sh                 entrypoint / stage runner
bootstrap.ps1            optional Windows -> WSL bootstrap
manager.sh               web UI launcher (--bootstrap / --install-sudoers / --install-service)
manager/                 FastAPI control room, presets, jobs and update checker
tests/                   stdlib unittest suite for the manager core
lib/common.sh            user/root helpers, nvm/uv paths, logging
config/versions.sh       uv/nvm/MariaDB/bench/wheel versions
stages/                  00/01/03 platform stages + 20-manager bootstrap
assets/wheels/           vendored PyPDF2 1.26.0 wheel (sha256-pinned)
docs/                    manager + compatibility documentation
```

To change toolchain versions, edit **`config/versions.sh`**. Bench presets
(Frappe/app pins, Python, Node, MariaDB) live in `manager/config.py`. For an
existing bench, changing a version requires deleting and recreating that bench
— back up sites first.

---

## Verification

The default platform install ends after `20-manager`; there are no benches to
verify. Open the manager and create one.

The manager core has a stdlib test suite:

```bash
./manager.sh --bootstrap
.venv/bin/python -m unittest discover -s tests
```

Bench health is reported live in the UI on the Health page (`/health`):
`bench version`, MariaDB and Redis unit status, database/web/Socket.IO port
reachability, app-stack state, host dependency checks and disk space.
`/healthz` returns the manager liveness check as JSON for scripts. Backups and
restores run as tracked background jobs with redacted logs.

---

## Security notes

This is a **local development** setup, not a production deployment.

- MariaDB binds `127.0.0.1` only; Redis binds `127.0.0.1` only.
- `.secrets.env` is created with mode `600` and is git-ignored.
- Site admin user is `Administrator`; password is generated per site.
- No TLS, firewall, backup rotation or log rotation is configured for the
  benches. Add your own before exposing anything.
- The distro-wide `redis-server.service` is masked on purpose; the per-bench
  instances replace it.
- The web manager binds `127.0.0.1` by default, refuses a non-loopback bind
  without `FM_PASSWORD`, and runs as your user. Privileged systemd operations
  go through the single sudoers-pinned `frappe-multibench-helper`; revoke with
  `sudo rm /etc/sudoers.d/frappe-multibench /usr/local/sbin/frappe-multibench-helper`.

## Pinned, not rolling

Do **not** run `bench update` in a managed bench; it would move framework, apps
and Node dependencies and break the pins. To upgrade deliberately, create a new
bench at the desired preset, migrate/test a restored backup there, then remove
the old bench.

Updating Multibench itself ([see above](#updating)) is different: it only
fast-forwards the manager checkout and leaves every bench on its pins.

## Troubleshooting (quick)

| Symptom | Fix |
|---|---|
| `systemd is not PID 1` in preflight | enable systemd in `/etc/wsl.conf`, `wsl --shutdown`, retry |
| Multibench says helper `ok:false` | `./manager.sh --install-sudoers` as your normal user (needs `sudo` + `visudo`) |
| Multibench create/start/stop disabled | Expected without the helper; it still lists/inspects benches read-only |
| `ERROR 1045 Access denied` during bench creation | inspect the failed job log; the manager reads per-bench secrets from `.secrets.env` |
| Restore fails with `Got a packet bigger than 'max_allowed_packet' bytes` | the dump has a single 100MB+ `INSERT`; the manager sets 512M on both server and client — re-run `./setup.sh --only 03-mariadb` to refresh `~/.my.cnf` |
| v15 site lists an app but has no doctypes | use the manager's **Clear cache**, then reinstall the app |
| HRMS build fails (`ESM only`, `indexHtmlPath`, missing `./src/...`) | the manager applies the v15 HRMS patch automatically; check the failed job log |
| Port already in use | the manager refuses stale ports; stop the other process or pick another port block |
| MariaDB unit down | `systemctl status frappe-mariadb-<key>`; log in `services/mariadb/<key>/logs/mariadb.err` |
| `systemctl is-system-running` = `degraded` | WSL `getty@tty1`/`user@1000` noise; check the individual units |

Full manager reference: [docs/MANAGER.md](docs/MANAGER.md).

## Uninstall

Delete benches from the manager (each deletion stops its units and removes its
service files). To remove the platform:

```bash
sudo rm -f /etc/sudoers.d/frappe-multibench /usr/local/sbin/frappe-multibench-helper
rm -rf ~/frappe          # DESTROYS all sites, databases and backups
```

## Project links

- **Repository** — [github.com/mokuken/frappe-multibench](https://github.com/mokuken/frappe-multibench)
- **Issues** — [github.com/mokuken/frappe-multibench/issues](https://github.com/mokuken/frappe-multibench/issues)
- **Manager reference** — [docs/MANAGER.md](docs/MANAGER.md)
- **Compatibility notes** — [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)
- **Author** — Harly Khen V. Quimelat ([MokuKen](https://github.com/mokuken))

## License

MIT — see [LICENSE](LICENSE). Vendored PyPDF2 1.26.0 is BSD-licensed; MariaDB,
Frappe, ERPNext, HRMS and Node are fetched at install time under their own
licenses.
