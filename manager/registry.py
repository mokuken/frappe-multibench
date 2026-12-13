"""Bench discovery + the small persistent registry that backs the web UI."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .config import (
    KEY_RE,
    PORT_BASE,
    SITE_RE,
    Settings,
    all_presets,
    derived_ports,
    preset_for_tag,
)

VERSION_RE = re.compile(r'^__version__\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)
MAX_PORTS = 65535


class RegistryError(RuntimeError):
    pass


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(path: Path, data: Any, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def port_free(port: int) -> bool:
    if not (1024 <= port <= MAX_PORTS):
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def port_open(port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def slugify_key(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9-]+", "-", value)
    value = re.sub(r"-{2,}", "-", value).strip("-")
    if value and not value[0].isalpha():
        value = f"b-{value}"
    return value[:31]


def _run_short(argv: list[str], cwd: Path | None = None, timeout: float = 5.0) -> str:
    try:
        proc = subprocess.run(
            argv,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return (proc.stdout or proc.stderr or "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _read_version_file(bench_dir: Path) -> str:
    init = bench_dir / "apps" / "frappe" / "frappe" / "__init__.py"
    try:
        content = init.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    match = VERSION_RE.search(content)
    return match.group(1) if match else ""


def _read_python_version(bench_dir: Path) -> str:
    cfg = bench_dir / "env" / "pyvenv.cfg"
    try:
        for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip().lower().startswith(("version_info", "version")):
                _, _, value = line.partition("=")
                value = value.strip().split()[0] if value.strip() else ""
                if value and value[0].isdigit():
                    return value
    except OSError:
        pass
    python = bench_dir / "env" / "bin" / "python"
    if python.exists():
        return _run_short([str(python), "-c", "import sys;print('.'.join(map(str, sys.version_info[:3])))"])
    return ""


def _read_db_version(root: Path, key: str) -> str:
    mycnf = root / "services" / "mariadb" / key / "conf" / "my.cnf"
    try:
        content = mycnf.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    match = re.search(r"^basedir=(.+)/?$", content, re.MULTILINE)
    if not match:
        return ""
    return Path(match.group(1).rstrip("/")).name


def _read_apps(bench_dir: Path) -> list[str]:
    path = bench_dir / "sites" / "apps.txt"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    apps = []
    for line in lines:
        app = line.strip()
        if app and not app.startswith("#") and app not in apps:
            apps.append(app)
    return apps


@dataclass(slots=True)
class SiteInfo:
    name: str
    path: str
    db_name: str = ""
    apps: list[str] = field(default_factory=list)
    paused: bool = False
    is_default: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "db_name": self.db_name,
            "apps": self.apps,
            "paused": self.paused,
            "is_default": self.is_default,
        }


@dataclass(slots=True)
class BenchRecord:
    key: str
    name: str
    dir: str
    site: str
    preset: str = ""
    frappe_ref: str = ""
    frappe_version: str = ""
    python: str = ""
    node: str = ""
    mariadb: str = ""
    ports: dict[str, int] = field(default_factory=dict)
    apps: list[str] = field(default_factory=list)
    sites: list[SiteInfo] = field(default_factory=list)
    created_at: str = ""
    notes: str = ""
    missing: bool = False
    source: str = "discovered"

    @property
    def web_port(self) -> int:
        return int(self.ports.get("web", 0) or 0)

    @property
    def db_port(self) -> int:
        return int(self.ports.get("db", 0) or 0)

    @property
    def path(self) -> Path:
        return Path(self.dir)

    @property
    def label(self) -> str:
        return f"{self.key}-bench"

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "dir": self.dir,
            "site": self.site,
            "preset": self.preset,
            "frappe_ref": self.frappe_ref,
            "frappe_version": self.frappe_version,
            "python": self.python,
            "node": self.node,
            "mariadb": self.mariadb,
            "ports": self.ports,
            "apps": self.apps,
            "sites": [site.to_dict() for site in self.sites],
            "created_at": self.created_at,
            "notes": self.notes,
            "missing": self.missing,
            "source": self.source,
            "web_url": f"http://{self.site}:{self.web_port}" if self.site and self.web_port else "",
        }

    def manifest(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "dir": self.dir,
            "site": self.site,
            "preset": self.preset,
            "frappe_ref": self.frappe_ref,
            "frappe_version": self.frappe_version,
            "python": self.python,
            "node": self.node,
            "mariadb": self.mariadb,
            "ports": self.ports,
            "apps": self.apps,
            "created_at": self.created_at,
            "notes": self.notes,
            "source": self.source,
        }

    @classmethod
    def from_manifest(cls, key: str, data: dict[str, Any]) -> "BenchRecord":
        return cls(
            key=key,
            name=str(data.get("name") or f"{key}-bench"),
            dir=str(data.get("dir") or ""),
            site=str(data.get("site") or ""),
            preset=str(data.get("preset") or ""),
            frappe_ref=str(data.get("frappe_ref") or ""),
            frappe_version=str(data.get("frappe_version") or ""),
            python=str(data.get("python") or ""),
            node=str(data.get("node") or ""),
            mariadb=str(data.get("mariadb") or ""),
            ports={k: int(v) for k, v in (data.get("ports") or {}).items()},
            apps=list(data.get("apps") or []),
            created_at=str(data.get("created_at") or ""),
            notes=str(data.get("notes") or ""),
            missing=bool(data.get("missing")),
            source=str(data.get("source") or "manifest"),
        )


def _discover_sites(bench_dir: Path, bench_apps: list[str], default_site: str) -> list[SiteInfo]:
    sites_dir = bench_dir / "sites"
    try:
        entries = sorted(sites_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    sites: list[SiteInfo] = []
    for entry in entries:
        if not entry.is_dir() or entry.name.startswith(("assets", "apps")):
            continue
        config_path = entry / "site_config.json"
        if not config_path.is_file():
            continue
        config = read_json(config_path, {}) or {}
        installed = config.get("installed_apps")
        if not isinstance(installed, list) or not installed:
            installed = bench_apps
        sites.append(
            SiteInfo(
                name=entry.name,
                path=str(entry),
                db_name=str(config.get("db_name") or ""),
                apps=[str(a) for a in installed],
                paused=bool(config.get("pause_scheduler")),
                is_default=entry.name == default_site,
            )
        )
    return sites


def discover_bench(settings: Settings, bench_dir: Path) -> BenchRecord:
    key = bench_dir.name[:-6] if bench_dir.name.endswith("-bench") else bench_dir.name
    common = read_json(bench_dir / "sites" / "common_site_config.json", {}) or {}
    apps = _read_apps(bench_dir)
    sites = _discover_sites(bench_dir, apps, str(common.get("default_site") or ""))
    site = str(common.get("default_site") or (sites[0].name if sites else f"{key}.localhost"))
    frappe_version = _read_version_file(bench_dir)
    frappe_ref = _run_short(["git", "describe", "--tags", "--always"], cwd=bench_dir / "apps" / "frappe")
    presets = all_presets(settings)
    preset = preset_for_tag(frappe_ref, presets) or preset_for_tag(f"v{frappe_version}", presets) or ""
    if not preset and frappe_version:
        series = frappe_version.split(".", 1)[0]
        if f"v{series}" in presets:
            preset = f"v{series}"
    python = _read_python_version(bench_dir)
    if not python and preset:
        python = presets[preset]["python"]
    node = presets.get(preset, {}).get("node", "")
    mariadb = _read_db_version(settings.root, key)
    if not mariadb and preset:
        mariadb = presets[preset]["mariadb"]
    ports = {
        "web": int(common.get("webserver_port") or 0),
        "socketio": int(common.get("socketio_port") or 0),
        "cache": _redis_port(common.get("redis_cache")),
        "queue": _redis_port(common.get("redis_queue")),
        "db": int(common.get("db_port") or 0),
        "file_watcher": int(common.get("file_watcher_port") or 0),
    }
    try:
        created = datetime.fromtimestamp(bench_dir.stat().st_mtime, timezone.utc).replace(microsecond=0)
        created_at = created.isoformat()
    except OSError:
        created_at = ""
    return BenchRecord(
        key=key,
        name=bench_dir.name,
        dir=str(bench_dir),
        site=site,
        preset=preset,
        frappe_ref=frappe_ref or (presets[preset]["frappe_ref"] if preset else ""),
        frappe_version=frappe_version or (presets[preset]["frappe_version"] if preset else ""),
        python=python,
        node=node,
        mariadb=mariadb,
        ports=ports,
        apps=apps,
        sites=sites,
        created_at=created_at,
        source="discovered",
    )


def _redis_port(url: Any) -> int:
    if not url:
        return 0
    match = re.search(r":(\d+)\s*$", str(url).rstrip("/"))
    return int(match.group(1)) if match else 0


class Registry:
    """Merges on-disk benches with the manager's persisted metadata."""

    def __init__(self, settings: Settings, ttl: float = 4.0) -> None:
        self.settings = settings
        self.ttl = ttl
        self._lock = threading.RLock()
        self._cache: dict[str, BenchRecord] | None = None
        self._cache_at = 0.0
        self._manifest: dict[str, Any] = {}

    # -- persistence -------------------------------------------------------
    def _load_manifest(self) -> dict[str, Any]:
        data = read_json(self.settings.state_file, {}) or {}
        benches = data.get("benches")
        return benches if isinstance(benches, dict) else {}

    def _save_manifest(self, records: dict[str, BenchRecord]) -> None:
        payload = {
            "version": 1,
            "updated_at": utcnow(),
            "benches": {key: rec.manifest() for key, rec in sorted(records.items())},
        }
        write_json(self.settings.state_file, payload)

    # -- discovery ---------------------------------------------------------
    def _discover(self) -> dict[str, BenchRecord]:
        manifest = self._load_manifest()
        records: dict[str, BenchRecord] = {
            key: BenchRecord.from_manifest(key, data)
            for key, data in manifest.items()
            if isinstance(data, dict)
        }
        try:
            bench_dirs = sorted(self.settings.benches_dir.iterdir(), key=lambda p: p.name)
        except OSError:
            bench_dirs = []
        for bench_dir in bench_dirs:
            if not bench_dir.is_dir() or not bench_dir.name.endswith("-bench"):
                continue
            if not (bench_dir / "sites").is_dir():
                continue
            try:
                discovered = discover_bench(self.settings, bench_dir)
            except Exception:  # discovery must never take down the dashboard
                continue
            existing = records.get(discovered.key)
            if existing:
                # Keep operator notes but trust live files for everything else.
                discovered.notes = existing.notes
                discovered.source = existing.source
                if existing.ports.get("web") and not discovered.ports.get("web"):
                    discovered.ports = existing.ports
                if existing.created_at and not discovered.created_at:
                    discovered.created_at = existing.created_at
            records[discovered.key] = discovered
        # Manifest entries whose bench directory disappeared stay visible.
        for rec in records.values():
            rec.missing = not Path(rec.dir).is_dir()
        return records

    def _snapshot(self, force: bool = False) -> dict[str, BenchRecord]:
        with self._lock:
            expired = (time.monotonic() - self._cache_at) > self.ttl
            if force or self._cache is None or expired:
                self._cache = self._discover()
                self._cache_at = time.monotonic()
                try:
                    self._save_manifest(self._cache)
                except OSError:
                    pass
            return self._cache

    def invalidate(self) -> None:
        with self._lock:
            self._cache = None
            self._cache_at = 0.0

    # -- public API --------------------------------------------------------
    def all(self, force: bool = False) -> list[BenchRecord]:
        return sorted(self._snapshot(force).values(), key=lambda r: (r.web_port or 0, r.key))

    def keys(self) -> list[str]:
        return [r.key for r in self.all()]

    def get(self, key: str) -> BenchRecord | None:
        return self._snapshot().get(key)

    def require(self, key: str) -> BenchRecord:
        record = self.get(key)
        if not record:
            raise RegistryError(f"Unknown bench: {key}")
        return record

    def save(self, record: BenchRecord) -> None:
        with self._lock:
            records = self._snapshot()
            records[record.key] = record
            self._save_manifest(records)
            self._cache = records
            self._cache_at = time.monotonic()

    def remove(self, key: str) -> None:
        with self._lock:
            records = self._snapshot()
            records.pop(key, None)
            self._save_manifest(records)
            self._cache = records
            self._cache_at = time.monotonic()

    def update_notes(self, key: str, notes: str) -> BenchRecord:
        record = self.require(key)
        record.notes = notes[:4000]
        self.save(record)
        return record

    def used_ports(self) -> set[int]:
        used: set[int] = set()
        for record in self.all():
            used.update(int(v) for v in record.ports.values() if v)
        return used

    def allocate_ports(self, web: int | None = None) -> dict[str, int]:
        used = self.used_ports()
        if web is not None:
            ports = derived_ports(web)
            if any(p in used for p in ports.values()):
                raise RegistryError(f"Port set derived from {web} overlaps an existing bench")
            busy = [p for p in ports.values() if not port_free(p)]
            if busy:
                raise RegistryError(f"Ports already in use: {', '.join(map(str, busy))}")
            return ports
        for candidate in range(PORT_BASE, 62000):
            ports = derived_ports(candidate)
            if any(p in used for p in ports.values()):
                continue
            if not all(port_free(p) for p in ports.values()):
                continue
            return ports
        raise RegistryError("Could not find a free six-port block")

    def validate_key(self, key: str) -> str:
        key = slugify_key(key)
        if not KEY_RE.match(key):
            raise RegistryError("Bench key must start with a letter and contain only a-z, 0-9 and -")
        if key in self._snapshot():
            raise RegistryError(f"Bench '{key}' already exists")
        if (self.settings.benches_dir / f"{key}-bench").exists():
            raise RegistryError(f"Directory already exists: {key}-bench")
        return key

    def validate_site(self, site: str, benches: Iterable[BenchRecord] = ()) -> str:
        site = site.strip().lower()
        if not SITE_RE.match(site) or ".." in site or site.startswith(("-", ".")):
            raise RegistryError("Site name is not valid")
        for record in list(benches) + self.all():
            if record.site == site or any(s.name == site for s in record.sites):
                raise RegistryError(f"Site '{site}' is already used by {record.key}-bench")
        return site

    def summary(self) -> dict[str, Any]:
        records = self.all()
        sites = sum(len(r.sites) for r in records)
        apps = sorted({app for r in records for app in r.apps})
        return {
            "benches": len(records),
            "sites": sites,
            "apps": apps,
            "running": sum(1 for r in records if port_open(r.web_port)) if records else 0,
        }

    def delete_state_files(self, key: str) -> None:
        """Remove manager-owned state for a bench (backups, pid, logs)."""
        for path in (
            self.settings.backups_dir / key,
            self.settings.run_dir / f"{key}.pid",
            self.settings.run_dir / f"{key}.json",
        ):
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                elif path.exists():
                    path.unlink()
            except OSError:
                pass

    def write_manifest(self, records: dict[str, BenchRecord] | None = None) -> None:
        with self._lock:
            self._save_manifest(records or self._snapshot())
