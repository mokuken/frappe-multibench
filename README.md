# frappe-multibench

Provision **four fully isolated, version-pinned Frappe benches** on a fresh
**Ubuntu 26.04 LTS (WSL2)** machine with one idempotent script.

Built and verified on Ubuntu 26.04.1 LTS (WSL2, x86_64) in December 2026. The
reference install and every compatibility fix are documented in
[`docs/`](docs/).

```
llib-bench    v13   Frappe 13.58.22  + ERPNext 13.55.2
aos-bench     v14   Frappe 14.99.4   + ERPNext 14.70.0  + HRMS 14.12.1
cri-bench     v15   Frappe 15.51.2   + ERPNext 15.47.5  + HRMS 15.37.2
cresco-bench  v16   Frappe 16.25.0   (Frappe only)
```

Every bench owns its **Python**, **Node**, **MariaDB server**, **two Redis
instances**, **ports**, **site**, **logs** and **venv**. Nothing that can cause
cross-version interference is shared. All 12 database/cache servers are systemd
units that come back automatically after a reboot or `wsl --shutdown`.

---

## Quick start

### 1. Install Ubuntu 26.04 in WSL (once)

From **PowerShell** (Windows 11):

```powershell
wsl --install -d Ubuntu-26.04
wsl -d Ubuntu-26.04
# create your Linux username/password, then exit
```

Ubuntu 26.04 WSL images normally run systemd. Check with
`ps -p 1 -o comm=`. If it does not print `systemd`, add this to `/etc/wsl.conf`,
run `wsl --shutdown`, and reopen:

```ini
[boot]
systemd=true
```

### 2. Run the installer

Inside the Ubuntu shell:

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/<you>/frappe-multibench.git
cd frappe-multibench

./setup.sh --check     # preflight + print the plan, changes nothing
./setup.sh             # full install, then 66 assertions across all four benches
```

`setup.sh` asks for your sudo password for the two root stages. A full install
needs roughly **12–15 GB** of disk and a working internet connection (GitHub,
PyPI, archive.mariadb.org, nodejs.org).

Optional Windows convenience wrapper:

```powershell
.\bootstrap.ps1 -RepoUrl https://github.com/<you>/frappe-multibench.git
```

It installs the WSL distro if missing, clones the repo inside WSL and runs
`setup.sh`. The first Ubuntu launch (user creation) is interactive and must be
done once before the wrapper can continue. Add `-DryRun` to print the commands
it would run in WSL without executing them.

### 3. Use a bench

```bash
use_bench cri          # llib | aos | cri | cresco
bench start            # web + socketio + watch + worker + scheduler
```

Open **http://cri.localhost:8015**. Login user is `Administrator`; the password
is in `~/frappe/.secrets.env` (`ADMIN_CRI_PASSWORD`).

`*.localhost` resolves to `127.0.0.1` in current browsers. If yours does not,
add to `C:\Windows\System32\drivers\etc\hosts`:

```
127.0.0.1 llib.localhost aos.localhost cri.localhost cresco.localhost
```

---

## Version and port matrix

| Key | Bench | Frappe | Apps | Python (uv) | Node (nvm) | MariaDB | Web | Socket.IO | Redis cache | Redis queue | DB | Watcher |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `llib` | llib-bench | 13.58.22 | ERPNext 13.55.2 | 3.10.22 | 16.20.2 | 10.6.28 | 8013 | 9013 | 13113 | 11113 | 3313 | 6713 |
| `aos` | aos-bench | 14.99.4 | ERPNext 14.70.0, HRMS 14.12.1 | 3.11.18 | 18.20.8 | 10.6.28 | 8014 | 9014 | 13114 | 11114 | 3314 | 6714 |
| `cri` | cri-bench | 15.51.2 | ERPNext 15.47.5, HRMS 15.37.2 | 3.12.16 | 20.20.2 | 10.6.28 | 8015 | 9015 | 13115 | 11115 | 3315 | 6715 |
| `cresco` | cresco-bench | 16.25.0 | — (Frappe only) | 3.14.11 | 24.24.0 | 11.8.10 | 8016 | 9016 | 13116 | 11116 | 3316 | 6716 |

Tooling: `frappe-bench 5.31.1` (installed with `uv tool` on Python 3.12),
`uv` 0.13.x, `yarn 1.22.22`, distro Redis 8.0.x, wkhtmltopdf 0.12.6.1
(jammy build), MariaDB official binary tarballs.

Why these pins: see [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md). In short,
Frappe 13/14/15 need MariaDB 10.6 (`utf8mb4_unicode_ci`), Frappe 16 targets
MariaDB 11.8, and four separate Node/Python runtimes are required to build the
respective asset pipelines.

---

## What the installer does

The stages are idempotent; re-running skips work that is already done.

| Stage | Runs as | Purpose |
|---|---|---|
| `00-system` | root | APT build/runtime packages, wkhtmltopdf, mask distro `redis-server`, create `~/frappe` tree |
| `01-runtimes` | user | `uv` + CPython 3.10/3.11/3.12/3.14, `nvm` + Node 16/18/20/24 + yarn, bench CLI, vendored PyPDF2 wheel |
| `02-secrets` | user | generate `.secrets.env` (DB root + site admin passwords, mode 600) |
| `03-mariadb` | user | download/verify MariaDB 10.6.28 + 11.8.10 tarballs, per-bench `my.cnf` (512M `max-allowed-packet` server + client), `~/.my.cnf` client cap, datadirs, MySQL client aliases |
| `04-redis` | user | eight isolated Redis configs (cache = LRU, queue = durable AOF) |
| `05-units` | root | install + enable + start 12 systemd units |
| `06-db-passwords` | user | set root passwords, verify TCP login and collation |
| `07-bench-init` | user | `bench init` at the pinned framework tag |
| `08-config` | user | per-bench `common_site_config.json` + isolated `Procfile` |
| `09-new-site` | user | create `<key>.localhost` on that bench's MariaDB |
| `10-apps` | user | fetch pinned apps, clear v15 app cache, `install-app` |
| `11-hrms-fix` | user | HRMS 15.37.2 frappe-ui/vite patch + workspace build (called by 10) |
| `12-repin` | user | re-apply `setuptools==80.9.0`, llib `numpy==1.26.4` |
| `13-migrate` | user | `bench migrate` on every site |
| `14-finalize` | user | enable schedulers, print inventory/storage |
| `15-shell` | user | generate `use_bench` and integrate `.bashrc`/`.profile` |
| `16-verify` | user | assert exact versions, apps, DB/Redis, ports, schedulers |

Extra checks (not part of the default run):

```bash
./setup.sh --tests                     # 17-http-test + 18-start-test (all benches)
./setup.sh --only 17-http-test         # web-only serve, GET /login + ping
./setup.sh --only 18-start-test        # full bench start: web+socketio+worker+scheduler
./setup.sh --only 19-reboot-check      # systemd + Redis PING + real TCP SELECT 1
```

### Options

```
./setup.sh --check              preflight and stage plan only
./setup.sh --only 16-verify     run specific stages (comma-separated)
./setup.sh --from 13-migrate    resume from a stage
./setup.sh --skip 13-migrate    skip stages
./setup.sh --root /srv/frappe   install root (default: $HOME/frappe)
./setup.sh --user alice         account that owns the benches (default: invoking user)
./setup.sh --tests              run the HTTP + full-stack smoke tests
```

Resume after a failure with `--from <stage>`; re-run the whole thing any time —
finished stages are detected and skipped. Existing secrets and datadirs are
never regenerated or overwritten.

---

## Layout after install

```
~/frappe/
  benches/{llib,aos,cri,cresco}-bench/   # apps, env, sites, node_modules, logs
  runtimes/mariadb/{10.6.28,11.8.10}/    # official tarballs, per-bench clients
  runtimes/wheels/pypdf2-1.26.0-*.whl    # vendored wheel for v13
  services/mariadb/<key>/{conf,data,logs,run}/   # one server per bench
  services/redis/<key>-{cache,queue}/    # eight isolated Redis instances
  scripts/frappe-env.sh                  # generated use_bench selector
  logs/                                  # init/get-app/install/migrate/http/start logs
  .secrets.env                           # chmod 600, never committed
```

The repository itself contains no runtime data: `benches/`, `services/`,
`runtimes/`, `logs/` and `.secrets.env` are all created under `--root` and
ignored by git.

### Repository layout

```
setup.sh                 entrypoint / stage runner
bootstrap.ps1            optional Windows -> WSL bootstrap
lib/common.sh            user/root helpers, nvm/uv paths, logging
config/benches.sh        keys, pins, ports, apps       <- edit this to change the build
config/versions.sh       uv/nvm/MariaDB/bench/wheel versions
stages/                  00..19 provisioning + verification stages
assets/wheels/           vendored PyPDF2 1.26.0 wheel (sha256-pinned)
docs/                    plan, compatibility, runbook, verification
```

To change versions, ports or apps, edit **`config/benches.sh`** (and
`config/versions.sh` for toolchain pins). For an existing bench, changing a
version requires removing that bench directory and letting stage 07/10 recreate
it — back up sites first.

---

## Verification

`./setup.sh` finishes with `16-verify`, which fails loudly unless all of these
match: exact Python/Node versions, Frappe + app versions, MariaDB version and
`utf8mb4_unicode_ci`, site ping `pong`, installed apps, scheduler enabled,
isolated ports, 12 active units and Redis `PONG`.

The reference run on Ubuntu 26.04.1 passed **70/70** checks, `17-http-test`,
`18-start-test` and `19-reboot-check` on all four benches. Recorded output and
the cold-boot proof are in [docs/VERIFICATION.md](docs/VERIFICATION.md).

```bash
./setup.sh --only 16-verify
./setup.sh --tests
```

## Security notes

This is a **local development** setup, not a production deployment.

- MariaDB binds `127.0.0.1` only; Redis binds `127.0.0.1` only.
- `.secrets.env` is created with mode `600` and is git-ignored.
- Site admin user is `Administrator`; password is generated per site.
- No TLS, firewall, backup rotation or log rotation is configured for the
  benches. Add your own before exposing anything.
- The distro-wide `redis-server.service` is masked on purpose; the eight bench
  instances replace it.

## Pinned, not rolling

Do **not** run `bench update` in these benches; it would move framework, apps and
Node dependencies and break the pins. To upgrade deliberately, copy the bench,
move it, run the tests, then re-apply the compatibility pins documented in
[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md).

## Troubleshooting (quick)

| Symptom | Fix |
|---|---|
| `systemd is not PID 1` in preflight | enable systemd in `/etc/wsl.conf`, `wsl --shutdown`, retry |
| `ERROR 1045 Access denied` on new-site | MariaDB client not on PATH or wrong secret — `use_bench <key>`, check `.secrets.env` |
| Restore fails with `Got a packet bigger than 'max_allowed_packet' bytes` | the dump has a single 100MB+ `INSERT`; re-run `./setup.sh --only 03-mariadb,06-db-passwords` to raise the server + client caps to 512M |
| `pkg_resources` / `numpy.dtype` errors | `./setup.sh --only 12-repin` |
| v15 site lists an app but has no doctypes | `bench --site cri.localhost clear-cache`, reinstall |
| HRMS build fails (`ESM only`, `indexHtmlPath`, missing `./src/...`) | `bash stages/11-hrms-fix.sh cri`, then `bench build --app hrms` |
| Port already in use (8013–8016) | stop the other `bench serve`/`bench start`; check `ss -ltnp` |
| MariaDB unit down | `systemctl status frappe-mariadb-<key>`; log in `services/mariadb/<key>/logs/mariadb.err` |
| `systemctl is-system-running` = `degraded` | WSL `getty@tty1`/`user@1000` noise; check the individual units |

Full runbook: [docs/RUNBOOK.md](docs/RUNBOOK.md).

## Uninstall

```bash
for k in llib aos cri cresco; do
  sudo systemctl disable --now frappe-mariadb-$k frappe-redis-$k-cache frappe-redis-$k-queue
  sudo rm -f /etc/systemd/system/frappe-mariadb-$k.service \
             /etc/systemd/system/frappe-redis-$k-cache.service \
             /etc/systemd/system/frappe-redis-$k-queue.service
done
sudo systemctl daemon-reload
rm -rf ~/frappe          # DESTROYS all sites, databases and backups
```

## License

MIT — see [LICENSE](LICENSE). Vendored PyPDF2 1.26.0 is BSD-licensed; MariaDB,
Frappe, ERPNext, HRMS and Node are fetched at install time under their own
licenses.
