"""Read/write the install's .secrets.env without ever logging its values."""

from __future__ import annotations

import os
import re
import secrets as pysecrets
import threading
from pathlib import Path

LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


class SecretsError(RuntimeError):
    pass


class Secrets:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._data: dict[str, str] | None = None
        self._mtime: float = 0.0

    # -- environment-style file -------------------------------------------
    def _load(self) -> dict[str, str]:
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            mtime = 0.0
        with self._lock:
            if self._data is not None and mtime == self._mtime:
                return self._data
            data: dict[str, str] = {}
            try:
                for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
                    stripped = line.strip()
                    if not stripped or stripped.startswith("#"):
                        continue
                    match = LINE_RE.match(stripped)
                    if match:
                        data[match.group(1)] = match.group(2)
            except OSError:
                pass
            self._data = data
            self._mtime = mtime
            return data

    def _write(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        old_umask = os.umask(0o077)
        try:
            with tmp.open("w", encoding="utf-8") as fh:
                fh.write("# Frappe Manager / frappe-multibench secrets\n")
                fh.write(f"# Updated: {__import__('datetime').datetime.now().isoformat(timespec='seconds')}\n")
                for key in sorted(data):
                    fh.write(f"{key}={data[key]}\n")
            os.replace(tmp, self.path)
            os.chmod(self.path, 0o600)
        finally:
            os.umask(old_umask)
        self._data = data
        try:
            self._mtime = self.path.stat().st_mtime
        except OSError:
            self._mtime = 0.0

    # -- public API --------------------------------------------------------
    def get(self, name: str, default: str = "") -> str:
        return self._load().get(name, default)

    def values(self) -> dict[str, str]:
        return dict(self._load())

    def redaction_values(self) -> list[str]:
        values = [v for v in self._load().values() if len(v) >= 8]
        return sorted(set(values), key=len, reverse=True)

    def ensure(self, key: str) -> dict[str, str]:
        """Create the DB root + site admin password for a bench if missing."""
        dbvar = self.db_var(key)
        adminvar = self.admin_var(key)
        with self._lock:
            data = self._load()
            changed = False
            if not data.get(dbvar):
                data[dbvar] = pysecrets.token_hex(16)
                changed = True
            if not data.get(adminvar):
                data[adminvar] = pysecrets.token_hex(16)
                changed = True
            if changed:
                self._write(data)
            return {dbvar: data[dbvar], adminvar: data[adminvar]}

    def remove(self, key: str) -> None:
        with self._lock:
            data = self._load()
            removed = data.pop(self.db_var(key), None), data.pop(self.admin_var(key), None)
            if any(removed):
                self._write(data)

    def set(self, name: str, value: str) -> None:
        self.set_many({name: value})

    def set_many(self, values: dict[str, str]) -> None:
        with self._lock:
            data = self._load()
            changed = False
            for name, value in values.items():
                if data.get(name) != value:
                    data[name] = value
                    changed = True
            if changed:
                self._write(data)

    def unset(self, name: str) -> None:
        with self._lock:
            data = self._load()
            if name in data:
                data.pop(name, None)
                self._write(data)

    # -- Git credentials for private app repositories ---------------------
    @staticmethod
    def _git_host_var(host: str) -> str:
        cleaned = re.sub(r"[^A-Za-z0-9]+", "_", host.strip().lower()).strip("_")
        return cleaned.upper()

    @classmethod
    def git_credential_var(cls, host: str, field: str) -> str:
        key = cls._git_host_var(host)
        if not key:
            raise SecretsError("Missing Git host for credential storage")
        return f"GIT_{field.upper()}_{key}"

    def set_git_credential(self, host: str, username: str, token: str) -> None:
        if not (host and username and token):
            return
        self.set_many(
            {
                self.git_credential_var(host, "user"): username,
                self.git_credential_var(host, "token"): token,
            }
        )

    def git_credential(self, host: str, username: str = "") -> tuple[str, str] | None:
        key = self._git_host_var(host)
        if not key:
            return None
        data = self._load()
        token = data.get(f"GIT_TOKEN_{key}", "")
        saved_user = data.get(f"GIT_USER_{key}", "")
        if not token or not (saved_user or username):
            return None
        if username and saved_user and username != saved_user:
            return None
        return saved_user or username, token

    def remove_git_credential(self, host: str) -> None:
        key = self._git_host_var(host)
        if not key:
            return
        with self._lock:
            data = self._load()
            removed = data.pop(f"GIT_USER_{key}", None), data.pop(f"GIT_TOKEN_{key}", None)
            if any(removed):
                self._write(data)

    def db_password(self, key: str) -> str:
        value = self.get(self.db_var(key))
        if not value:
            raise SecretsError(f"Missing database password for {key}; run the secrets stage")
        return value

    def admin_password(self, key: str) -> str:
        value = self.get(self.admin_var(key))
        if not value:
            raise SecretsError(f"Missing admin password for {key}; run the secrets stage")
        return value

    @staticmethod
    def _suffix(key: str) -> str:
        return key.upper().replace("-", "_")

    @classmethod
    def db_var(cls, key: str) -> str:
        return f"MARIADB_{cls._suffix(key)}_ROOT"

    @classmethod
    def admin_var(cls, key: str) -> str:
        return f"ADMIN_{cls._suffix(key)}_PASSWORD"
