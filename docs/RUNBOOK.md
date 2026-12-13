# Runbook — Four Independent Frappe Benches on Ubuntu 26.04 (WSL2)

Four fully independent benches under `${FRAPPE_ROOT:-$HOME/frappe}`. Each has
its own Python, Node, MariaDB server, two Redis instances, ports, site and logs.
Nothing is shared except the host filesystem and CPU/RAM.

Paths below use `~/frappe` (the default root). If you installed elsewhere, set
`FRAPPE_ROOT` or substitute your path.

## Install / re-provision

```bash
git clone https://github.com/<you>/frappe-multibench.git
cd frappe-multibench
./setup.sh --check
./setup.sh
```

Resume or re-run safely:

```bash
./setup.sh --from 13-migrate      # continue after a failure
./setup.sh --only 16-verify       # assertions only
./setup.sh --tests                # HTTP + full-stack smoke tests
./setup.sh --root /srv/frappe --user alice
```

Existing secrets, datadirs and benches are preserved; stages skip finished
work. `setup.sh` needs sudo for stages `00-system` and `05-units`.

## Port map

| Key | Site | Web | Socket.IO | Redis cache | Redis queue | MariaDB | File watcher |
|---|---|---|---|---|---|---|---|
| `llib` | llib.localhost | 8013 | 9013 | 13113 | 11113 | 3313 | 6713 |
| `aos` | aos.localhost | 8014 | 9014 | 13114 | 11114 | 3314 | 6714 |
| `cri` | cri.localhost | 8015 | 9015 | 13115 | 11115 | 3315 | 6715 |
| `cresco` | cresco.localhost | 8016 | 9016 | 13116 | 11116 | 3316 | 6716 |

Database and Redis servers are **systemd units** and start automatically when
WSL starts. Web/socketio/worker/scheduler are **not** systemd units — start them
with `bench start` in the bench you are working on (or use `bench serve` for web
only). Do not run two web servers on the same port.

## Daily use

```bash
# in a WSL shell
use_bench cri          # llib | aos | cri | cresco -> selects Node + MariaDB client, cd's in
bench start            # web + socketio + watch + scheduler + worker, Ctrl-C to stop
```

`use_bench` is defined in `~/frappe/scripts/frappe-env.sh`, which
`.bashrc`/`.profile` source automatically. It prepends the right nvm Node and
MariaDB `bin` directory to `PATH`. The bench CLI and `uv` are always available
via `~/.local/bin`.

Open the sites from Windows:

- http://llib.localhost:8013
- http://aos.localhost:8014
- http://cri.localhost:8015
- http://cresco.localhost:8016

`*.localhost` resolves to 127.0.0.1 on current Windows/browsers. If a browser
does not resolve it, add to `C:\Windows\System32\drivers\etc\hosts`:

```
127.0.0.1 llib.localhost aos.localhost cri.localhost cresco.localhost
```

Login user is `Administrator`; each site's admin password is in
`~/frappe/.secrets.env` (`ADMIN_LLIB_PASSWORD`, `ADMIN_AOS_PASSWORD`,
`ADMIN_CRI_PASSWORD`, `ADMIN_CRESCO_PASSWORD`). The file is `chmod 600` — keep
it that way and never commit it.

## Services

```bash
# status of DBs + Redis
./setup.sh --only 19-reboot-check

# all twelve units
for k in llib aos cri cresco; do
  systemctl status frappe-mariadb-$k frappe-redis-$k-cache frappe-redis-$k-queue
done

# restart one database / one redis
systemctl restart frappe-mariadb-cri
systemctl restart frappe-redis-cri-queue
```

Unit files live in `/etc/systemd/system/frappe-*.service`. Configs, datadirs,
sockets and logs live under `services/mariadb/<key>/` and
`services/redis/<key>-<kind>/`.

The distro-wide `redis-server.service` is masked on purpose: all eight Redis
instances are bench-specific.

## Bench operations

Always `use_bench <key>` first (it `cd`s into the bench), then run bench
commands:

```bash
bench --site cri.localhost list-apps
bench --site cri.localhost migrate
bench --site cri.localhost doctor
bench --site cri.localhost console          # interactive python with frappe
bench --site cri.localhost mariadb          # SQL shell for that site
bench build --app erpnext                   # rebuild assets
bench watch                                 # asset watcher (bench start already runs it)
```

### Create another site in an existing bench

```bash
use_bench aos
bench new-site staging.localhost \
  --mariadb-root-password "$(grep MARIADB_AOS_ROOT ~/frappe/.secrets.env | cut -d= -f2-)"
bench --site staging.localhost install-app erpnext
```

The MariaDB client must be on `PATH` for `new-site`; `use_bench` does that.
(v13/v14/v15 `new-site` do not accept `--mariadb-user-host-login-scope`; v16
does.)

### Backup / restore

```bash
bench --site aos.localhost backup --with-files
ls ~/frappe/benches/aos-bench/sites/aos.localhost/private/backups/

bench --site aos.localhost restore /path/to/db.sql.gz \
  --with-public-files ... --with-private-files ...
```

The installer raises `max_allowed_packet` to **512M** on each MariaDB server
*and* on the `mysql` client it shells out to, because real dumps can contain a
single ~179MB `INSERT` (e.g. `tabEmail Queue`). The server value lives in
`services/mariadb/<key>/conf/my.cnf`; the client value is a managed
`[client]` block in `~/.my.cnf`, added by stage 03. To retrofit an existing
install (or after changing `MARIADB_MAX_ALLOWED_PACKET` in
`config/versions.sh`):

```bash
./setup.sh --only 03-mariadb,06-db-passwords
```

If a restore does fail with `Got a packet bigger than 'max_allowed_packet' bytes`,
Frappe reports it as a missing `tabDefaultValue` and leaves the decompressed
`.sql` next to the backup; delete that file after fixing the cap.

## Pinned versions — do not run `bench update`

The tags are intentionally frozen. `bench update` would move the framework,
apps and Node dependencies and break the compatibility pins below. To move a
bench, do it deliberately on a copy, run the tests, then re-apply the pins.

Compatibility pins that must survive any `bench setup requirements` / pip /
yarn operation:

| Pin | Where | Why |
|---|---|---|
| `setuptools==80.9.0` | llib, aos, cri venvs | setuptools ≥ 81 removed `pkg_resources` (google-api-python-client needs it) |
| `numpy==1.26.4` | llib venv | pandas 1.5.3 is built against the NumPy 1.x C ABI |
| `UV_FIND_LINKS=~/frappe/runtimes/wheels` | llib installs | provides the local `PyPDF2==1.26.0` wheel |
| `frappe-ui==0.1.120` (`resolutions`) | cri hrms frontend + roster | newer frappe-ui is ESM-only and blocks HRMS's deep imports / requires `indexHtmlPath` |

Re-apply and verify the Python pins:

```bash
bash stages/12-repin.sh
```

Re-apply the HRMS frontend fix (needed only if HRMS is re-fetched/rebuilt):

```bash
bash stages/11-hrms-fix.sh cri
```

## Logs

| What | Where |
|---|---|
| `bench start` combined output | `~/frappe/logs/start-<key>.log` (when run via stage 18) |
| web-only serve output | `~/frappe/logs/http-<key>.log` |
| web / worker / scheduler | `benches/<key>-bench/logs/` (`web.log`, `worker.log`, `worker.error.log`, `scheduler.log`) |
| MariaDB | `services/mariadb/<key>/logs/mariadb.err` |
| Redis | `services/redis/<key>-<kind>/redis.log` |
| Install / migrate / app install | `~/frappe/logs/` |

## Verification (safe to re-run)

```bash
./setup.sh --only 16-verify       # versions, DB, ping, apps, ports, services
./setup.sh --only 17-http-test    # web-only serve on all four ports
./setup.sh --only 18-start-test   # full bench start: web+io+worker+scheduler
./setup.sh --only 19-reboot-check # systemd + Redis PING + real DB SELECT 1
./setup.sh --tests                # 17 + 18
```

The reference install passed 70/70 assertions plus all three smoke tests. See
[VERIFICATION.md](VERIFICATION.md).

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| preflight: `systemd is not PID 1` | add `[boot] systemd=true` to `/etc/wsl.conf`, `wsl --shutdown`, retry |
| `ModuleNotFoundError: No module named 'pkg_resources'` | setuptools pin lost — `./setup.sh --only 12-repin` |
| `numpy.dtype size changed` in llib | numpy pin lost — `./setup.sh --only 12-repin` |
| `ERROR 1045 Access denied` on `new-site` | wrong root password or MariaDB client not on PATH — `use_bench <key>` and check `.secrets.env` |
| Restore fails with `Got a packet bigger than 'max_allowed_packet' bytes` | dump has a single 100MB+ `INSERT`; run `./setup.sh --only 03-mariadb,06-db-passwords` to raise server + client caps to 512M |
| `Can't connect to MySQL server on 127.0.0.1:33xx` | that bench's DB unit is down: `systemctl status frappe-mariadb-<key>` |
| `Address already in use` on 8013–8016 | another `bench serve`/`bench start` is running — check `ss -ltnp`, then stop it |
| v15 site says app installed but has no doctypes | stale `app_modules` cache — `bench --site <site> clear-cache`, then reinstall the app |
| HRMS build: `frappe-ui/vite ... ESM only` / `indexHtmlPath is required` / `Missing "./src/..."` | `bash stages/11-hrms-fix.sh cri`, then `bench build --app hrms` |
| Redis `OOM command not allowed` | queue Redis is `noeviction` by design; drain workers or raise `maxmemory` in `services/redis/<key>-queue/redis.conf` |
| Assets 404 after switching Node versions | `use_bench <key>` then `bench build` |
| `wsl: Failed to start the systemd user session` | cosmetic WSL warning; system units still run — check `systemctl is-active` |
| `systemctl is-system-running` = `degraded` | WSL `getty@tty1`/`user@1000` noise; check individual units |
| Files under `~/frappe` owned by root after editing from Windows | `wsl.exe -d Ubuntu-26.04 -u root -- chown -R "$USER":"$USER" /home/<user>/frappe` |

## Disk hygiene

Reference footprint: ≈ 4.3 GB of benches + 4.2 GB of MariaDB
runtimes/datadirs. To reclaim space:

```bash
# old site backups
find ~/frappe/benches -path '*/private/backups/*' -mtime +30 -delete
# truncated logs
: > ~/frappe/benches/cri-bench/logs/web.log   # etc.
```

Do not delete `services/mariadb/*/data` or `benches/*/sites/*` — that is live
data.

## Changing versions, ports or bench keys

Edit [`config/benches.sh`](../config/benches.sh) and
[`config/versions.sh`](../config/versions.sh), then rebuild the affected bench.
A version change requires removing that bench directory (back up its sites
first) so stage 07 can re-init it; a port change only requires stage 08 +
`bench start` restart, plus stage 05 for DB/Redis units if database ports move.

```bash
# example: rebuild only cri after pinning a new framework tag
use_bench cri && bench --site cri.localhost backup --with-files
rm -rf ~/frappe/benches/cri-bench
./setup.sh --only 07-bench-init
./setup.sh --only 08-config
./setup.sh --only 09-new-site
./setup.sh --only 10-apps
./setup.sh --only 12-repin
./setup.sh --only 13-migrate
./setup.sh --only 16-verify
```

Keep the existing datadir if you are only re-initializing the bench; stage 03
and 06 will not touch an initialized datadir.
