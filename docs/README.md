# Documentation

This directory documents the platform produced by [`setup.sh`](../setup.sh) on
**Ubuntu 26.04.1 LTS (WSL2)** and the [Frappe Multibench](MANAGER.md) web UI.

The default install prepares the platform only (system packages, runtimes,
MariaDB tarballs, manager) and creates no benches. Create benches from the
manager UI.

| Document | Contents |
|---|---|
| [MANAGER.md](MANAGER.md) | Web control room: install, run, bench lifecycle, apps, backups, jobs, security, API |
| [COMPATIBILITY.md](COMPATIBILITY.md) | Ubuntu 26.04 findings, exact pins, incompatibilities and fixes |

For installation, start with the [top-level README](../README.md).

## Architecture

```
                        Ubuntu 26.04 WSL2
 ┌──────────────────────────────────────────────────────────┐
 │  Frappe Multibench  (127.0.0.1:8090, runs as your user)  │
 │  FastAPI UI + JSON registry + background jobs            │
 └───────────────┬──────────────────────────────────────────┘
                 │ sudo-pinned helper
                 ▼
 ┌──────────────────────────────────────────────────────────┐
 │  Platform: uv Pythons + nvm Nodes + MariaDB tarballs      │
 └───────────────┬──────────────────────────────────────────┘
                 │ one isolated stack per bench
     ┌───────────┼───────────┬───────────┐
     ▼           ▼           ▼           ▼
  bench A     bench B     bench C     bench N
  Frappe 13   Frappe 14   Frappe 15   Frappe 16
  Python      Python      Python      Python
  Node        Node        Node        Node
  MariaDB     MariaDB     MariaDB     MariaDB
  2 Redis     2 Redis     2 Redis     2 Redis
  own ports   own ports   own ports   own ports
  own site    own site    own site    own site
```

Each bench's Python comes from `uv`, Node from `nvm`, and its database from an
official MariaDB binary tarball. Each database keeps its data in its own
`services/mariadb/<key>/data` directory; no server is shared between benches.

## Installed tree

```
${FRAPPE_ROOT:-$HOME/frappe}/
  benches/                              # empty until you create benches
  benches/<key>-bench/                  # bench init output (apps, env, sites)
  runtimes/mariadb/<version>/           # extracted MariaDB tarballs
  runtimes/wheels/                      # PyPDF2 1.26.0 wheel for v13
  services/mariadb/<key>/               # one isolated server per bench
  services/redis/<key>-{cache,queue}/   # two isolated Redis instances per bench
  logs/                                 # provisioning + bench logs
  manager/                              # registry, jobs, backups, uploads
  .secrets.env                          # mode 600, git-ignored
```

## Source of truth

- [`config/versions.sh`](../config/versions.sh) — uv/nvm/MariaDB/bench/PyPDF2 versions
- [`manager/config.py`](../manager/config.py) — v11/v12/v13/v14/v15/v16 presets (Frappe/app pins, Python, Node, MariaDB, port offsets)
- [`manager/constraints/`](../manager/constraints) — uv constraints/overrides for legacy v11/v12 dependencies

Change them there. The platform stages and the manager read the same pins.
