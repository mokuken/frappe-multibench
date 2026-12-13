"""Paths, presets and runtime settings for Frappe Manager."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

APP_NAME = "Frappe Manager"
APP_VERSION = "1.0.0"

# Verified build presets for the supported Frappe majors. Creating a bench from
# a preset reuses the pinned runtimes so the compatibility fixes still apply.
PRESETS: dict[str, dict[str, str]] = {
    "v13": {
        "label": "Frappe v13",
        "frappe_ref": "v13.58.22",
        "frappe_version": "13.58.22",
        "python": "3.10.22",
        "node": "16.20.2",
        "mariadb": "10.6.28",
        "apps": "erpnext:v13.55.2",
        "note": "Oldest supported stack. Uses MariaDB 10.6, Node 16 and the vendored PyPDF2 wheel.",
    },
    "v14": {
        "label": "Frappe v14",
        "frappe_ref": "v14.99.4",
        "frappe_version": "14.99.4",
        "python": "3.11.18",
        "node": "18.20.8",
        "mariadb": "10.6.28",
        "apps": "erpnext:v14.70.0 hrms:v14.12.1",
        "note": "ERPNext 14 + HRMS 14, MariaDB 10.6 and Node 18.",
    },
    "v15": {
        "label": "Frappe v15",
        "frappe_ref": "v15.51.2",
        "frappe_version": "15.51.2",
        "python": "3.12.16",
        "node": "20.20.2",
        "mariadb": "10.6.28",
        "apps": "erpnext:v15.47.5 hrms:v15.37.2",
        "note": "Current stable. Includes the HRMS frappe-ui patch when HRMS is selected.",
    },
    "v16": {
        "label": "Frappe v16",
        "frappe_ref": "v16.25.0",
        "frappe_version": "16.25.0",
        "python": "3.14.11",
        "node": "24.24.0",
        "mariadb": "11.8.10",
        "apps": "",
        "note": "Newest framework. MariaDB 11.8 and Node 24. Frappe only by default.",
    },
}

PRESET_BY_TAG = {p["frappe_ref"]: key for key, p in PRESETS.items()}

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
        installed = Path("/usr/local/sbin/frappe-manager-helper")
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


def preset_for_tag(tag: str) -> str | None:
    if not tag:
        return None
    if tag in PRESET_BY_TAG:
        return PRESET_BY_TAG[tag]
    if tag.startswith("v"):
        series = tag[1:].split(".", 1)[0]
        candidate = f"v{series}"
        return candidate if candidate in PRESETS else None
    return None


def derived_ports(web: int) -> dict[str, int]:
    return {name: web + offset for name, offset in PORT_OFFSETS.items()}
