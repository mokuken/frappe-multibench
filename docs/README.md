# Documentation

This directory documents the reference four-bench build produced by
[`setup.sh`](../setup.sh) on **Ubuntu 26.04.1 LTS (WSL2)**.

| Document | Contents |
|---|---|
| [PLAN.md](PLAN.md) | Targets, version rationale, stage pipeline, verification gates |
| [COMPATIBILITY.md](COMPATIBILITY.md) | Ubuntu 26.04 findings, exact pins, every incompatibility and its fix |
| [RUNBOOK.md](RUNBOOK.md) | Day-to-day commands, services, backups, troubleshooting |
| [VERIFICATION.md](VERIFICATION.md) | Recorded proof: versions, migrate, HTTP, cold boot, repo checks |

For installation, start with the [top-level README](../README.md).

## Architecture

```
                        Ubuntu 26.04 WSL2
 ┌──────────────┬──────────────┬──────────────┬──────────────┐
 │  llib-bench  │   aos-bench  │   cri-bench  │ cresco-bench │
 │  Frappe v13  │  Frappe v14  │  Frappe v15  │  Frappe v16  │
 │  ERPNext 13  │  ERPNext 14  │  ERPNext 15  │  frappe only │
 │              │  HRMS 14     │  HRMS 15     │              │
 ├──────────────┼──────────────┼──────────────┼──────────────┤
 │ Python 3.10  │ Python 3.11  │ Python 3.12  │ Python 3.14  │
 │ Node 16      │ Node 18      │ Node 20      │ Node 24      │
 │ MariaDB 10.6 │ MariaDB 10.6 │ MariaDB 10.6 │ MariaDB 11.8 │
 │ Redis cache  │ Redis cache  │ Redis cache  │ Redis cache  │
 │ Redis queue  │ Redis queue  │ Redis queue  │ Redis queue  │
 │ :8013        │ :8014        │ :8015        │ :8016        │
 └──────────────┴──────────────┴──────────────┴──────────────┘
        ▲              ▲              ▲              ▲
        └──────────────┴──────────────┴──────────────┘
              12 systemd units (4 DB + 8 Redis)
```

Each bench's Python comes from `uv`, Node from `nvm`, and its database from an
official MariaDB binary tarball. Each database keeps its data in its own
`services/mariadb/<key>/data` directory; no server is shared between benches.

## Installed tree

```
${FRAPPE_ROOT:-$HOME/frappe}/
  benches/<key>-bench/                  # bench init output (apps, env, sites)
  runtimes/mariadb/<version>/           # extracted MariaDB tarballs
  runtimes/wheels/                      # PyPDF2 1.26.0 wheel for v13
  services/mariadb/<key>/               # one isolated server per bench
  services/redis/<key>-{cache,queue}/   # eight isolated Redis instances
  scripts/frappe-env.sh                 # generated use_bench helper
  logs/                                 # provisioning + test logs
  .secrets.env                          # mode 600, git-ignored
```

## Source of truth

All versions, ports, apps and bench keys live in:

- [`config/benches.sh`](../config/benches.sh) — four benches, pins, ports, apps
- [`config/versions.sh`](../config/versions.sh) — uv/nvm/MariaDB/bench/PyPDF2 versions

Change them there; the stages read the same manifest.
