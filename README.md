# Frappe Multibench

[![License: MIT](https://img.shields.io/badge/license-MIT-2f6f4f)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Ubuntu%2026.04%20%C2%B7%20WSL2-e95420)](docs/COMPATIBILITY.md)
[![Frappe](https://img.shields.io/badge/Frappe-v11%20to%20v16-0089ff)](docs/COMPATIBILITY.md)
[![GitHub stars](https://img.shields.io/github/stars/mokuken/frappe-multibench?style=flat&color=ec6500)](https://github.com/mokuken/frappe-multibench)

Run multiple Frappe versions side by side on one Ubuntu 26.04 (WSL2) machine. Each bench gets its own Python, Node, MariaDB, Redis, ports, site, and virtualenv, so versions do not interfere with each other.

You manage benches from a local web UI: create a bench from a preset, install apps, back up or restore sites, and run common maintenance tasks without memorizing long `bench` command sequences.

![Frappe Multibench dashboard showing benches with their Frappe versions, pinned runtimes, ports, and MariaDB/Redis health](docs/assets/dashboard.png)

## What you get

- **Isolated benches** for Frappe v11-v16, with pinned runtimes per bench.
- **Local web manager** at `http://127.0.0.1:8090` for day-to-day bench operations.
- **Background jobs with live logs** for long tasks like create, restore, install, and build.
- **Per-bench services** (MariaDB + two Redis instances) managed by systemd.
- **Safe updates for the manager**: pull the latest Multibench code without touching existing bench pins.

Project links: [Repository](https://github.com/mokuken/frappe-multibench) · [Issues](https://github.com/mokuken/frappe-multibench/issues) · [Manager docs](docs/MANAGER.md) · [Compatibility notes](docs/COMPATIBILITY.md)

## Quick start

### 1. Install Ubuntu 26.04 in WSL (Windows, once)

```powershell
wsl --install -d Ubuntu-26.04
wsl -d Ubuntu-26.04
# create your Linux username/password, then exit
```

Enable systemd in `/etc/wsl.conf` inside Ubuntu:

```ini
[boot]
systemd=true
```

Then restart WSL from Windows:

```powershell
wsl --shutdown
```

### 2. Install the platform

Run this inside the Ubuntu shell:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/mokuken/frappe-multibench.git
cd frappe-multibench

./setup.sh --check           # preflight check only; makes no changes
./setup.sh --install-helper  # install platform + authorize the manager helper
```

What this does:

- installs system packages and tooling;
- installs pinned Python/Node runtimes and MariaDB tarballs;
- prepares the manager virtualenv;
- **does not create any benches**.

Requirements: a working internet connection, about **4-6 GB** for the platform, and roughly **2-3 GB** per bench you create later.

> If you prefer, run `./setup.sh` first and authorize the helper later with `./manager.sh --install-sudoers`.

### 3. Start the manager and create a bench

```bash
./manager.sh
```

Open `http://127.0.0.1:8090`, click **New bench**, pick a preset (v11-v16), and create it. Provisioning runs in the background.

When the job finishes, open:

```text
http://<bench-key>.localhost:<web-port>
```

- Login user: `Administrator`
- Password: shown in the bench **Credentials** panel

`*.localhost` resolves to `127.0.0.1` in most modern browsers. If it does not, add the bench host to `C:\Windows\System32\drivers\etc\hosts`:

```text
127.0.0.1 mybench.localhost
```

### Optional: Windows bootstrap wrapper

```powershell
.\bootstrap.ps1 -RepoUrl https://github.com/mokuken/frappe-multibench.git
```

The wrapper can install the WSL distro, clone the repo inside WSL, and run `setup.sh`. The first Ubuntu launch (user creation) is still interactive. Use `-DryRun` to print the commands without executing them.

## Using the web manager

The manager is a local FastAPI app that runs as your normal user. It uses the same `bench` commands and systemd units that the platform provides.

```bash
./manager.sh --install-sudoers   # once: enables privileged actions
./manager.sh                     # start the UI
```

From the UI you can:

- list benches and see versions, apps, sites, ports, and service health;
- create benches from verified v11-v16 presets or custom values;
- start, stop, and restart bench services;
- install or uninstall apps (name, `name:ref`, Git URL, or `url@ref`);
- create and drop sites;
- back up and restore sites (database + files + config);
- run migrate, clear-cache, build, ping, and scheduler actions;
- view/download backups and follow redacted job logs;
- check for Multibench updates and apply them from **Settings > Updates**.

Privileged operations go through a single root-owned helper: `/usr/local/sbin/frappe-multibench-helper`, pinned by `/etc/sudoers.d/frappe-multibench`. The web app itself never runs as root.

Without the helper, the UI still works in read-only mode (list/inspect only).

Run as a service:

```bash
./manager.sh --install-service
systemctl status frappe-multibench
```

See [docs/MANAGER.md](docs/MANAGER.md) for options, API details, environment variables, and troubleshooting.

## Bench presets

Each preset uses a verified Frappe major version with pinned runtimes. You can override the key, runtimes, MariaDB version, apps, and ports in the **New bench** form.

| Preset | Frappe | Apps (default) | Python | Node | MariaDB |
|---|---|---|---|---|---|
| `v11` | 11.1.69 | ERPNext 11.1.78 | 3.8.20 | 10.24.1 | 10.6.28 |
| `v12` | 12.28.1 | ERPNext 12.31.0 | 3.8.20 | 12.22.12 | 10.6.28 |
| `v13` | 13.58.22 | ERPNext 13.55.2 | 3.10.22 | 16.20.2 | 10.6.28 |
| `v14` | 14.101.1 | ERPNext 14.92.15 | 3.11.18 | 18.20.8 | 10.6.28 |
| `v15` | 15.130.1 | ERPNext 15.129.0 | 3.12.16 | 20.20.2 | 10.6.28 |
| `v16` | 16.65.0 | ERPNext 16.63.0 | 3.14.11 | 24.24.0 | 11.8.10 |

Notes:

- Frappe 11-15 use MariaDB 10.6 (`utf8mb4_unicode_ci`); Frappe 16 uses MariaDB 11.8.
- Bench CLI is `frappe-bench 5.31.1` (installed with `uv tool` on Python 3.12).
- Other pinned tooling includes `uv`, Yarn 1.22.22, Redis 8.0.x (distro), wkhtmltopdf 0.12.6.1 (jammy build), and official MariaDB binary tarballs.
- Custom build matrices can be saved from **Presets > Add a build matrix** and are stored in `~/frappe/manager/presets.json`.

For the "why" behind these pins, see [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md).

## What `setup.sh` does

`setup.sh` is idempotent. Re-running it skips completed work. The default run prepares the platform only; it does not create benches.

| Stage | Runs as | Purpose |
|---|---|---|
| `00-system` | root | Install APT packages/wkhtmltopdf, mask distro `redis-server`, create `~/frappe` layout |
| `01-runtimes` | user | Install `uv`, CPython runtimes, `nvm`/Node/Yarn, bench CLI, vendored PyPDF2 wheel |
| `03-mariadb` | user | Download/verify MariaDB 10.6.28 + 11.8.10 tarballs and client aliases |
| `20-manager` | user | Create `.venv` and install manager dependencies |

Bench-specific services and files (MariaDB/Redis configs, datadirs, units, secrets, site) are created later by the manager when you create a bench.

Common options:

```bash
./setup.sh                     # platform only
./setup.sh --install-helper    # also install the manager helper + sudoers rule
./setup.sh --check             # preflight and plan only
./setup.sh --only 03-mariadb   # run selected stage(s)
./setup.sh --from 03-mariadb   # resume from a stage
./setup.sh --skip 20-manager   # skip stage(s)
./setup.sh --root /srv/frappe  # custom install root
```

## Updating

Updating Multibench updates the **manager code/checkout**. It does **not** upgrade existing benches or change their pinned runtimes.

- The manager checks GitHub on startup and every 6 hours (disable with `FM_UPDATE_CHECK=0`).
- When an update is available, the UI shows a banner and **Settings > Updates** can fast-forward a clean checkout.
- After updating, restart the manager:

```bash
sudo systemctl restart frappe-multibench   # if installed as a service
# or stop ./manager.sh and run it again
```

Manual update:

```bash
cd ~/frappe-multibench
git pull --ff-only
./manager.sh --bootstrap   # only reinstalls deps when requirements changed
./manager.sh
```

If a release changes `manager/privhelper.sh`, rerun `./manager.sh --install-sudoers`. If it changes platform stages, rerun `./setup.sh`.

## Layout

```text
~/frappe/
  benches/                               # <key>-bench/ directories (empty after platform-only install)
  runtimes/mariadb/{10.6.28,11.8.10}/    # MariaDB tarballs and client aliases
  runtimes/wheels/pypdf2-...whl          # vendored wheel for v13
  services/mariadb/<key>/...             # per-bench MariaDB config/data/logs/run
  services/redis/<key>-{cache,queue}/    # per-bench Redis instances
  logs/                                  # provisioning and bench logs
  manager/                               # manager state (bench registry, jobs, backups, uploads)
  .secrets.env                           # created with the first bench (mode 600)
```

Repository layout (source):

```text
setup.sh            stage runner / installer entrypoint
bootstrap.ps1       optional Windows -> WSL bootstrap
manager.sh          manager launcher
manager/            FastAPI app, presets, jobs, update checker
stages/             platform provisioning stages
lib/                shared shell helpers
config/             tool/runtime version pins
tests/              manager unit tests
docs/               manager and compatibility docs
```

## Verification

The platform install does not create a bench, so there is nothing to smoke-test until you create one. After creating a bench, use the manager **Health** page (`/health`) to check service status, ports, and basic bench health.

For the manager code itself:

```bash
./manager.sh --bootstrap
.venv/bin/python -m unittest discover -s tests
```

## Security notes

This project is designed for **local development**, not production hosting.

- MariaDB and Redis bind to `127.0.0.1` only.
- `.secrets.env` is mode `600` and git-ignored.
- The site admin user is `Administrator`; passwords are generated per site.
- No TLS, firewall hardening, backup rotation, or log rotation is configured for benches.
- The distro `redis-server.service` is masked on purpose; benches use per-bench Redis units.
- The manager binds to `127.0.0.1` by default and refuses non-loopback binds without `FM_PASSWORD`.
- Privileged actions are limited to the sudoers-pinned helper. Revoke with:

```bash
sudo rm /etc/sudoers.d/frappe-multibench /usr/local/sbin/frappe-multibench-helper
```

## Pinned versions (important)

Do **not** run `bench update` inside a managed bench. It can move framework/app/runtime pieces and break the version pins this project relies on.

To upgrade a bench deliberately:

1. Back up the site.
2. Create a new bench on the target preset.
3. Restore and test there.
4. Remove the old bench when ready.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `systemd is not PID 1` | Enable systemd in `/etc/wsl.conf`, run `wsl --shutdown`, then retry |
| Manager shows helper not available / read-only mode | Run `./manager.sh --install-sudoers` as your normal user |
| Create/start/stop actions are disabled | Expected without the helper; inspect mode still works |
| `ERROR 1045 Access denied` during bench creation | Check the failed job log; the manager reads per-bench secrets from `.secrets.env` |
| Restore fails with `max_allowed_packet` error | Re-run `./setup.sh --only 03-mariadb` to refresh the client config, then retry |
| v15 site lists an app but doctypes are missing | Use **Clear cache**, then reinstall the app |
| HRMS build fails on v15 (`ESM only`, `indexHtmlPath`, missing `./src/...`) | The manager applies the v15 HRMS patch automatically; inspect the job log |
| Port already in use | Pick another port block or stop the conflicting process |
| MariaDB unit is down | Check `systemctl status frappe-mariadb-<key>` and `~/frappe/services/mariadb/<key>/logs/mariadb.err` |
| `systemctl is-system-running` shows `degraded` | Common in WSL; check the specific Frappe/DB/Redis units instead |

For more details, see [docs/MANAGER.md](docs/MANAGER.md).

## Uninstall

Delete benches from the manager first (this stops units and removes bench service files). Then remove the platform:

```bash
sudo rm -f /etc/sudoers.d/frappe-multibench /usr/local/sbin/frappe-multibench-helper
rm -rf ~/frappe   # destroys all sites, databases, backups, and runtime data
```

## License

MIT. See [LICENSE](LICENSE).

Vendored PyPDF2 1.26.0 is BSD-licensed. MariaDB, Frappe, ERPNext, HRMS, Node, and other downloaded tools remain under their upstream licenses.
