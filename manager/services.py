"""Systemd, redis, process and environment helpers for benches."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import Settings
from .registry import BenchRecord, port_open

PRIV_CACHE_SECONDS = 20.0
_priv_lock = threading.Lock()
_priv_cache: dict[str, tuple[float, bool, str]] = {}

# Git credentials inherited from the launching shell (VS Code's askpass helper,
# credential cache variables, one-shot config entries) must never silently
# authenticate a background job. Git operations opt back in through an explicit
# askpass helper built in ops.py.
GIT_ENV_KEYS = {
    "GIT_ASKPASS",
    "SSH_ASKPASS",
    "SSH_ASKPASS_REQUIRE",
    "VSCODE_GIT_IPC_HANDLE",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_TERMINAL_PROMPT",
}
GIT_ENV_PREFIXES = ("VSCODE_GIT_ASKPASS", "GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")


def clean_git_env(env: dict[str, str]) -> dict[str, str]:
    """Remove ambient Git/GUI credential hooks from a child environment."""
    for key in list(env):
        if key in GIT_ENV_KEYS or key.startswith(GIT_ENV_PREFIXES):
            env.pop(key, None)
    return env


class PrivilegeError(RuntimeError):
    pass


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def unit_name(key: str, role: str) -> str:
    if role == "db":
        return f"frappe-mariadb-{key}"
    return f"frappe-redis-{key}-{role}"


def unit_names(key: str) -> dict[str, str]:
    return {"db": unit_name(key, "db"), "cache": unit_name(key, "cache"), "queue": unit_name(key, "queue")}


def _which(name: str) -> str:
    return shutil.which(name) or ""


def helper_available(settings: Settings, force: bool = False) -> tuple[bool, str]:
    """Return (available, detail) for the whitelisted root helper."""
    key = str(settings.helper_path)
    now = time.monotonic()
    with _priv_lock:
        cached = _priv_cache.get(key)
        if cached and not force and (now - cached[0]) < PRIV_CACHE_SECONDS:
            return cached[1], cached[2]
    if not settings.helper_path.is_file():
        result = (False, f"helper not found: {settings.helper_path}")
        with _priv_lock:
            _priv_cache[key] = (now, *result)
        return result
    if not _which("sudo"):
        result = (False, "sudo is not installed")
    else:
        try:
            proc = subprocess.run(
                ["sudo", "-n", str(settings.helper_path), "check"],
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
            )
            if proc.returncode == 0:
                result = (True, "passwordless helper ready")
            else:
                detail = (proc.stderr or proc.stdout or "").strip()
                result = (False, detail or "sudo requires a password")
        except (OSError, subprocess.SubprocessError) as exc:
            result = (False, str(exc))
    with _priv_lock:
        _priv_cache[key] = (now, *result)
    return result


def invalidate_helper_cache() -> None:
    with _priv_lock:
        _priv_cache.clear()


def run_helper(settings: Settings, *args: str, timeout: int = 90, check: bool = True) -> subprocess.CompletedProcess[str]:
    available, detail = helper_available(settings)
    if not available:
        raise PrivilegeError(
            "The root helper is not authorized. Run './manager.sh --install-sudoers' "
            f"once in the terminal. Detail: {detail}"
        )
    argv = ["sudo", "-n", str(settings.helper_path), *args]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise PrivilegeError(f"Could not run root helper: {exc}") from exc
    if check and proc.returncode != 0:
        message = (proc.stderr or proc.stdout or "").strip() or f"exit {proc.returncode}"
        raise PrivilegeError(f"Root helper failed: {message}")
    return proc


def systemctl_state(unit: str) -> dict[str, str]:
    result = {"unit": unit, "active": "unknown", "enabled": "unknown", "detail": ""}
    try:
        active = subprocess.run(
            ["systemctl", "is-active", unit], capture_output=True, text=True, timeout=6, check=False
        )
        result["active"] = (active.stdout or active.stderr or "unknown").strip() or "unknown"
        enabled = subprocess.run(
            ["systemctl", "is-enabled", unit], capture_output=True, text=True, timeout=6, check=False
        )
        result["enabled"] = (enabled.stdout or enabled.stderr or "unknown").strip() or "unknown"
    except (OSError, subprocess.SubprocessError) as exc:
        result["detail"] = str(exc)
    return result


def redis_ping(port: int, timeout: float = 0.6) -> bool:
    if not port:
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
            sock.sendall(b"*1\r\n$4\r\nPING\r\n")
            data = sock.recv(64)
            return b"PONG" in data
    except OSError:
        return False


def pidfile(settings: Settings, key: str) -> Path:
    return settings.run_dir / f"{key}.json"


def read_stack(settings: Settings, key: str) -> dict[str, Any]:
    try:
        data = json.loads(pidfile(settings, key).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    # Reap a child that has already exited. A dead child stays a zombie until
    # someone waits on it, and killpg(pid, 0) still succeeds for zombies, so a
    # stopped stack would keep reporting "running" (and every stop would wait
    # for the full timeout) until the manager process exited.
    try:
        if os.waitpid(pid, os.WNOHANG)[0] == pid:
            return False
    except ChildProcessError:
        # Not our child (for example a stack left over from an earlier manager
        # process). Fall through to the process-group probe.
        pass
    except OSError:
        pass
    # Catch zombies that are not our direct children as well.
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        if stat.rpartition(")")[2].split()[0] == "Z":
            return False
    except (OSError, IndexError):
        pass
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def stack_status(settings: Settings, key: str, record: BenchRecord | None = None) -> dict[str, Any]:
    data = read_stack(settings, key)
    pid = int(data.get("pid") or 0)
    alive = _pid_alive(pid)
    if not alive and data:
        try:
            pidfile(settings, key).unlink()
        except OSError:
            pass
        data = {}
        pid = 0
    return {
        "running": alive,
        "pid": pid,
        "started_at": data.get("started_at", ""),
        "log": data.get("log", ""),
        "port_open": port_open(record.web_port) if record else False,
    }


def status(settings: Settings, record: BenchRecord) -> dict[str, Any]:
    units = {role: systemctl_state(name) for role, name in unit_names(record.key).items()}
    stack = stack_status(settings, record.key, record)
    cache_ok = redis_ping(record.ports.get("cache", 0))
    queue_ok = redis_ping(record.ports.get("queue", 0))
    db_ok = port_open(record.db_port)
    web_ok = port_open(record.web_port)
    socketio_ok = port_open(record.ports.get("socketio", 0))
    services_ok = (
        units["db"]["active"] == "active"
        and units["cache"]["active"] == "active"
        and units["queue"]["active"] == "active"
        and cache_ok
        and queue_ok
        and db_ok
    )
    return {
        "key": record.key,
        "units": units,
        "stack": stack,
        "db_open": db_ok,
        "web_open": web_ok,
        "socketio_open": socketio_ok,
        "redis_cache": cache_ok,
        "redis_queue": queue_ok,
        "services_ok": services_ok,
        "healthy": services_ok and web_ok,
        "missing": record.missing,
    }


def resolve_python(settings: Settings, record: BenchRecord) -> str:
    candidates = []
    if record.python:
        found = settings.python_for(record.python)
        if found:
            candidates.append(str(found))
    env_python = Path(record.dir) / "env" / "bin" / "python"
    if env_python.exists():
        candidates.append(str(env_python))
    if settings.uv_bin.exists() and record.python:
        try:
            proc = subprocess.run(
                [str(settings.uv_bin), "python", "find", record.python],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                candidates.insert(0, proc.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            pass
    return candidates[0] if candidates else ""


def build_env(settings: Settings, record: BenchRecord) -> dict[str, str]:
    env = os.environ.copy()
    parts: list[str] = []
    node_bin = settings.node_bin_dir(record.node)
    if record.node and node_bin.is_dir():
        parts.append(str(node_bin))
    if settings.uv_bin.parent.is_dir():
        parts.append(str(settings.uv_bin.parent))
    db_bin = settings.mariadb_bin_dir(record.mariadb)
    if record.mariadb and db_bin.is_dir():
        parts.append(str(db_bin))
    current = env.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    env["PATH"] = ":".join(parts + [current])
    env["HOME"] = str(settings.home)
    env["USER"] = settings.user
    env["LOGNAME"] = settings.user
    env["NVM_DIR"] = str(settings.nvm_dir)
    env["FRAPPE_ROOT"] = str(settings.root)
    env["UV_FIND_LINKS"] = str(settings.uv_find_links)
    # Old majors need dependency pins that cannot live in the upstream
    # requirements (invalid metadata, removed aliases). `uv` honours these
    # files for every nested pip call, including `bench init`/`get-app`.
    major = record.frappe_version.split(".", 1)[0] if record.frappe_version else ""
    if major:
        constraints_dir = settings.repo_root / "manager" / "constraints"
        constraints = constraints_dir / f"v{major}.txt"
        if constraints.is_file():
            env["UV_CONSTRAINT"] = str(constraints)
        overrides = constraints_dir / f"v{major}-overrides.txt"
        if overrides.is_file():
            env["UV_OVERRIDE"] = str(overrides)
    env.setdefault("LANG", "C.UTF-8")
    return clean_git_env(env)


def bench_cli_path(settings: Settings) -> str:
    if settings.bench_cli.exists():
        return str(settings.bench_cli)
    found = _which("bench")
    if not found:
        raise RuntimeError(
            "The bench CLI is not installed. Run ./setup.sh first (stage 01 installs frappe-bench)."
        )
    return found


def bench_argv(settings: Settings, record: BenchRecord, *args: str) -> list[str]:
    return [bench_cli_path(settings), *args]


def wait_for_port(port: int, timeout: float = 90.0, process: subprocess.Popen[str] | None = None) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if port_open(port):
            return True
        if process is not None and process.poll() is not None:
            return port_open(port)
        time.sleep(0.5)
    return port_open(port)


# -- systemd actions -------------------------------------------------------
def install_services(settings: Settings, record: BenchRecord) -> None:
    run_helper(
        settings,
        "install",
        record.key,
        str(settings.root),
        settings.user,
        record.mariadb,
        str(record.ports.get("db", 0)),
        str(record.ports.get("cache", 0)),
        str(record.ports.get("queue", 0)),
        timeout=180,
    )


def remove_services(settings: Settings, key: str) -> None:
    run_helper(settings, "remove", key, timeout=120)


def service_action(settings: Settings, key: str, action: str) -> None:
    if action not in ("start", "stop", "restart"):
        raise ValueError("invalid service action")
    run_helper(settings, action, key, timeout=180)


def wait_for_db(settings: Settings, record: BenchRecord, timeout: float = 90.0) -> bool:
    return wait_for_port(record.db_port, timeout=timeout)


# -- bench application stack ----------------------------------------------
def start_stack(settings: Settings, record: BenchRecord) -> dict[str, Any]:
    current = stack_status(settings, record.key, record)
    if current["running"]:
        return {"already_running": True, **current}
    cli = bench_cli_path(settings)
    env = build_env(settings, record)
    log_path = settings.logs_dir / f"{record.key}-stack.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"\n\n===== start {utcnow()} =====\n")
        log.flush()
        proc = subprocess.Popen(
            [cli, "start"],
            cwd=record.dir,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    data = {
        "pid": proc.pid,
        "started_at": utcnow(),
        "log": str(log_path),
        "command": "bench start",
    }
    pidfile(settings, record.key).write_text(json.dumps(data), encoding="utf-8")
    return {"already_running": False, **data}


def stop_stack(settings: Settings, key: str, timeout: float = 12.0) -> dict[str, Any]:
    data = read_stack(settings, key)
    pid = int(data.get("pid") or 0)
    if not pid or not _pid_alive(pid):
        try:
            pidfile(settings, key).unlink()
        except OSError:
            pass
        return {"stopped": False, "reason": "not running"}
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        pass
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            break
        time.sleep(0.3)
    if _pid_alive(pid):
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        pidfile(settings, key).unlink()
    except OSError:
        pass
    return {"stopped": True}


def restart_stack(settings: Settings, record: BenchRecord) -> dict[str, Any]:
    stop_stack(settings, record.key)
    return start_stack(settings, record)


def tail_file(path: Path, lines: int = 200) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            content = fh.readlines()
    except OSError:
        return ""
    return "".join(content[-max(1, min(lines, 5000)):])
