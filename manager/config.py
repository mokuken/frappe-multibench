"""Paths, presets and runtime settings for Frappe Multibench."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

APP_NAME = "Frappe Multibench"
APP_VERSION = "1.1.0"
REPO_SLUG = "mokuken/frappe-multibench"
REPO_URL = f"https://github.com/{REPO_SLUG}"

# Verified build presets for the supported Frappe majors. Creating a bench from
# a preset reuses the pinned runtimes so the compatibility fixes still apply.
PRESETS: dict[str, dict[str, str]] = {
    "v11": {
        "label": "Frappe v11",
        "frappe_ref": "v11.1.69",
        "frappe_version": "11.1.69",
        "python": "3.8.20",
        "node": "10.24.1",
        "mariadb": "10.6.28",
        "apps": "erpnext:v11.1.78",
        "note": "Legacy 2019 stack. Installs ERPNext 11 by default; uses Python 3.8, Node 10 for node-sass 4.9 and MariaDB 10.6 with legacy pandas/MarkupSafe pins.",
    },
    "v12": {
        "label": "Frappe v12",
        "frappe_ref": "v12.28.1",
        "frappe_version": "12.28.1",
        "python": "3.8.20",
        "node": "12.22.12",
        "mariadb": "10.6.28",
        "apps": "erpnext:v12.31.0",
        "note": "Legacy 2020 stack. Installs ERPNext 12 by default; uses Python 3.8, Node 12 and MariaDB 10.6.",
    },
    "v13": {
        "label": "Frappe v13",
        "frappe_ref": "v13.58.22",
        "frappe_version": "13.58.22",
        "python": "3.10.22",
        "node": "16.20.2",
        "mariadb": "10.6.28",
        "apps": "erpnext:v13.55.2",
        "note": "Oldest supported stack. Installs ERPNext 13 by default; uses MariaDB 10.6, Node 16 and the vendored PyPDF2 wheel.",
    },
    "v14": {
        "label": "Frappe v14",
        "frappe_ref": "v14.101.1",
        "frappe_version": "14.101.1",
        "python": "3.11.18",
        "node": "18.20.8",
        "mariadb": "10.6.28",
        "apps": "erpnext:v14.92.15",
        "note": "ERPNext 14-era stack with MariaDB 10.6 and Node 18. Installs ERPNext 14 by default.",
    },
    "v15": {
        "label": "Frappe v15",
        "frappe_ref": "v15.130.1",
        "frappe_version": "15.130.1",
        "python": "3.12.16",
        "node": "20.20.2",
        "mariadb": "10.6.28",
        "apps": "erpnext:v15.129.0",
        "note": "Current stable. Installs ERPNext 15 by default; add HRMS after creation if you need it.",
    },
    "v16": {
        "label": "Frappe v16",
        "frappe_ref": "v16.65.0",
        "frappe_version": "16.65.0",
        "python": "3.14.11",
        "node": "24.24.0",
        "mariadb": "11.8.10",
        "apps": "erpnext:v16.63.0",
        "note": "Newest framework. MariaDB 11.8 and Node 24. Installs ERPNext 16 by default.",
    },
}

PRESET_BY_TAG = {p["frappe_ref"]: key for key, p in PRESETS.items()}

PRESET_FIELDS = ("label", "frappe_ref", "frappe_version", "python", "node", "mariadb", "apps", "note")
CUSTOM_PRESET_LIMIT = 50
VERSION3_RE = re.compile(r"^\d+\.\d+\.\d+$")
MARIADB_RE = re.compile(r"^\d+\.\d+(\.\d+)?$")
APP_SPEC_RE = re.compile(r"^[A-Za-z0-9_.-]+(:[A-Za-z0-9._/@+-]+)?$")


class PresetError(ValueError):
    """Raised when a custom build matrix is missing or invalid."""


# Ports on managed benches are laid out from the web port. New benches
# continue the same pattern so every stack stays visually predictable.
PORT_BASE = 8013
PORT_OFFSETS = {
    "web": 0,
    "socketio": 1000,
    "cache": 5100,
    "queue": 3100,
    "db": -4700,
    "file_watcher": -1300,
}

KEY_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
SITE_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{0,80}$")
REF_RE = re.compile(r"^[A-Za-z0-9._/@+-]{1,120}$")
PORT_RE = re.compile(r"^\d{1,5}$")

DEFAULT_FRAPPE_USER_PASSWORD_VAR = "ADMIN_{key}_PASSWORD"
DEFAULT_DB_PASSWORD_VAR = "MARIADB_{key}_ROOT"


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


@dataclass(slots=True)
class Settings:
    """Resolved filesystem + server settings for one manager process."""

    root: Path
    repo_root: Path
    home: Path
    user: str
    host: str = "127.0.0.1"
    port: int = 8090
    password: str = ""
    auth_user: str = "admin"
    max_upload_mb: int = 4096
    command_timeout: int = 3600
    max_allowed_packet: str = "512M"
    max_allowed_packet_bytes: int = 536870912
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def manager_dir(self) -> Path:
        return self.root / "manager"

    @property
    def state_file(self) -> Path:
        return self.manager_dir / "benches.json"

    @property
    def presets_file(self) -> Path:
        return self.manager_dir / "presets.json"

    @property
    def backups_dir(self) -> Path:
        return self.manager_dir / "backups"

    @property
    def jobs_dir(self) -> Path:
        return self.manager_dir / "jobs"

    @property
    def uploads_dir(self) -> Path:
        return self.manager_dir / "uploads"

    @property
    def run_dir(self) -> Path:
        return self.manager_dir / "run"

    @property
    def logs_dir(self) -> Path:
        return self.manager_dir / "logs"

    @property
    def secrets_file(self) -> Path:
        return self.root / ".secrets.env"

    @property
    def benches_dir(self) -> Path:
        return self.root / "benches"

    @property
    def services_dir(self) -> Path:
        return self.root / "services"

    @property
    def mariadb_runtime(self) -> Path:
        return self.root / "runtimes" / "mariadb"

    @property
    def repo_helper(self) -> Path:
        return self.repo_root / "manager" / "privhelper.sh"

    @property
    def helper_path(self) -> Path:
        """Prefer the root-owned helper installed by `--install-sudoers`.

        The sudoers rule pins the exact installed path, so that is the only
        helper the web app may invoke without a password. Falling back to the
        repo copy keeps read-only mode informative before installation.
        """
        installed = Path("/usr/local/sbin/frappe-multibench-helper")
        if installed.is_file():
            return installed
        return self.repo_helper

    @property
    def repo_setup(self) -> Path:
        return self.repo_root / "setup.sh"

    @property
    def nvm_dir(self) -> Path:
        return self.home / ".nvm"

    @property
    def uv_bin(self) -> Path:
        return self.home / ".local" / "bin" / "uv"

    @property
    def bench_cli(self) -> Path:
        return self.home / ".local" / "bin" / "bench"

    @property
    def uv_find_links(self) -> Path:
        return self.root / "runtimes" / "wheels"

    def ensure_dirs(self) -> None:
        for path in (
            self.manager_dir,
            self.backups_dir,
            self.jobs_dir,
            self.uploads_dir,
            self.run_dir,
            self.logs_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.manager_dir, 0o700)
            os.chmod(self.manager_dir / "backups", 0o700)
            os.chmod(self.manager_dir / "uploads", 0o700)
        except OSError:
            pass

    def python_for(self, version: str) -> Path | None:
        major = ".".join(version.split(".")[:2])
        candidates = [
            self.home
            / ".local"
            / "share"
            / "uv"
            / "python"
            / f"cpython-{version}-linux-x86_64-gnu"
            / "bin"
            / f"python{major}",
            self.home
            / ".local"
            / "share"
            / "uv"
            / "python"
            / f"cpython-{version}-linux-x86_64-gnu"
            / "bin"
            / "python3",
        ]
        for candidate in candidates:
            if candidate.exists():
                return candidate
        return None

    def node_bin_dir(self, version: str) -> Path:
        return self.nvm_dir / "versions" / "node" / f"v{version}" / "bin"

    def mariadb_bin_dir(self, version: str) -> Path:
        return self.mariadb_runtime / version / "bin"


def _find_repo_root() -> Path:
    # manager/config.py -> manager/ -> repo root
    return Path(__file__).resolve().parent.parent


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    home = Path(os.environ.get("FM_HOME") or os.environ.get("HOME") or Path.home())
    root_raw = os.environ.get("FM_ROOT") or os.environ.get("FRAPPE_ROOT") or "~/frappe"
    root = Path(os.path.expanduser(root_raw)).resolve()
    user = os.environ.get("FM_USER_NAME") or os.environ.get("USER") or os.environ.get("LOGNAME") or ""
    settings = Settings(
        root=root,
        repo_root=_find_repo_root(),
        home=home,
        user=user,
        host=os.environ.get("FM_HOST", "127.0.0.1"),
        port=_env_int("FM_PORT", 8090),
        password=os.environ.get("FM_PASSWORD", ""),
        auth_user=os.environ.get("FM_USER", "admin"),
        max_upload_mb=_env_int("FM_MAX_UPLOAD_MB", 4096),
        command_timeout=_env_int("FM_COMMAND_TIMEOUT", 3600),
    )
    return settings


def reset_settings() -> None:
    """Testing hook: drop the cached Settings object."""
    get_settings.cache_clear()


def _preset_slug(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    return slug[:24].strip("-") or "matrix"


def _normalise_preset(value: Any) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    preset = {field: str(value.get(field) or "") for field in PRESET_FIELDS}
    if not preset["label"] or not preset["frappe_ref"]:
        return None
    preset["custom"] = "1"
    return preset


def read_custom_presets(path: Path) -> dict[str, dict[str, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    raw = data.get("presets") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return {}
    presets: dict[str, dict[str, str]] = {}
    for key, value in raw.items():
        if str(key) in PRESETS:
            continue
        preset = _normalise_preset(value)
        if preset is not None:
            presets[str(key)] = preset
    return presets


def write_custom_presets(path: Path, presets: dict[str, dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "presets": presets}
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def custom_presets(settings: Settings) -> dict[str, dict[str, str]]:
    return read_custom_presets(settings.presets_file)


def all_presets(settings: Settings) -> dict[str, dict[str, str]]:
    merged = {key: dict(value) for key, value in PRESETS.items()}
    for key, preset in custom_presets(settings).items():
        if key not in merged:
            merged[key] = preset
    return merged


def _next_custom_key(label: str, existing: dict[str, Any]) -> str:
    base = f"custom-{_preset_slug(label)}"
    key = base
    suffix = 2
    while key in PRESETS or key in existing:
        key = f"{base}-{suffix}"
        suffix += 1
    return key


def save_custom_preset(settings: Settings, data: dict[str, Any]) -> tuple[str, dict[str, str]]:
    existing = custom_presets(settings)
    if len(existing) >= CUSTOM_PRESET_LIMIT:
        raise PresetError(f"At most {CUSTOM_PRESET_LIMIT} custom build matrices are supported")
    label = str(data.get("label") or data.get("name") or "").strip()
    if not label:
        raise PresetError("Give the build matrix a name")
    if len(label) > 60:
        raise PresetError("Build matrix name must be 60 characters or fewer")
    frappe_ref = str(data.get("frappe_ref") or "").strip()
    if not REF_RE.match(frappe_ref):
        raise PresetError("Enter a valid Frappe branch or tag")
    python = str(data.get("python") or "").strip()
    node = str(data.get("node") or "").strip()
    mariadb = str(data.get("mariadb") or "").strip()
    if not VERSION3_RE.match(python):
        raise PresetError("Enter a Python version such as 3.12.16")
    if not VERSION3_RE.match(node):
        raise PresetError("Enter a Node version such as 20.20.2")
    if not MARIADB_RE.match(mariadb):
        raise PresetError("Enter a MariaDB version such as 10.6.28")
    apps = " ".join(str(data.get("apps") or "").replace(",", " ").split())
    for spec in apps.split():
        if not APP_SPEC_RE.match(spec):
            raise PresetError(f"Invalid app spec: {spec!r}")
    frappe_version = str(data.get("frappe_version") or "").strip()
    if not frappe_version:
        match = re.match(r"^v?(\d+\.\d+\.\d+)$", frappe_ref)
        frappe_version = match.group(1) if match else ""
    key = str(data.get("key") or "").strip()
    if key:
        if key in PRESETS:
            raise PresetError("A verified preset already uses that key")
        if not re.match(r"^custom-[a-z0-9][a-z0-9-]{0,30}$", key):
            raise PresetError("Custom preset keys must look like custom-<name>")
    else:
        key = _next_custom_key(label, existing)
    key = key[:40]
    if key in existing:
        raise PresetError("That custom preset key already exists")
    preset = {
        "label": label,
        "frappe_ref": frappe_ref,
        "frappe_version": frappe_version,
        "python": python,
        "node": node,
        "mariadb": mariadb,
        "apps": apps,
        "note": str(data.get("note") or "").strip()[:400],
        "custom": "1",
    }
    existing[key] = preset
    write_custom_presets(settings.presets_file, existing)
    return key, preset


def delete_custom_preset(settings: Settings, key: str) -> None:
    existing = custom_presets(settings)
    if key not in existing:
        raise PresetError("Custom build matrix not found")
    existing.pop(key)
    write_custom_presets(settings.presets_file, existing)


def preset_for_tag(tag: str, presets: dict[str, dict[str, str]] | None = None) -> str | None:
    table = presets if presets is not None else PRESETS
    if not tag:
        return None
    tag = tag.strip()
    for key, preset in table.items():
        if preset.get("frappe_ref") == tag or preset.get("frappe_version") == tag:
            return key
    if tag.startswith("v"):
        series = tag[1:].split(".", 1)[0]
        candidate = f"v{series}"
        if candidate in table:
            return candidate
    return None


def derived_ports(web: int) -> dict[str, int]:
    return {name: web + offset for name, offset in PORT_OFFSETS.items()}
