"""High-level bench operations used by the web API and background jobs."""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

from . import backups
from .config import PRESETS, REF_RE, Settings, all_presets
from .registry import BenchRecord, Registry, RegistryError, SiteInfo, slugify_key, utcnow, write_json
from .runner import CommandError, JobContext
from .secrets import Secrets
from .services import (
    PrivilegeError,
    bench_argv,
    build_env,
    clean_git_env,
    helper_available,
    install_services,
    remove_services,
    resolve_python,
    stop_stack,
    wait_for_db,
)

APP_NAME = "Frappe Multibench"
ASKPASS_SCRIPT = Path(__file__).resolve().with_name("git_askpass.sh")


class AppGitError(RegistryError):
    """A Git lookup failed in a way the UI can explain."""

    def __init__(self, message: str, code: str = "app_error") -> None:
        super().__init__(message)
        self.code = code



def _run(argv: list[str], *, cwd: Path | str | None = None, env: dict[str, str] | None = None, timeout: int = 20) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(a) for a in argv],
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _major(version: str) -> str:
    return version.split(".", 1)[0] if version else ""


def _new_site_args(
    record: BenchRecord,
    site: str,
    *,
    db_password: str,
    admin_password: str,
    set_default: bool = False,
) -> list[str]:
    major = _major(record.frappe_version)
    args: list[str] = ["new-site", site]
    # Frappe 11 reads the database address from common_site_config (written
    # before the site exists) and has no --db-host/--db-port flags.
    if major not in ("", "11"):
        args += ["--db-host", "127.0.0.1", "--db-port", str(record.db_port)]
    if major in ("11", "12"):
        args += ["--mariadb-root-username", "root", "--mariadb-root-password", db_password]
    else:
        args += ["--db-root-username", "root", "--db-root-password", db_password]
    args += ["--admin-password", admin_password]
    if set_default and major not in ("11", "12"):
        args.append("--set-default")
    return args


def _drop_site_args(
    record: BenchRecord,
    site: str,
    *,
    db_password: str,
    no_backup: bool,
) -> list[str]:
    major = _major(record.frappe_version)
    args: list[str] = ["drop-site", site]
    if major in ("11", "12"):
        # Older majors still expose the pre-rename root flags, and Frappe 11
        # always takes a safety backup (no --no-backup flag).
        args += ["--root-login", "root", "--root-password", db_password]
        if major == "12" and no_backup:
            args.append("--no-backup")
    else:
        args += ["--db-root-username", "root", "--db-root-password", db_password]
        if no_backup:
            args.append("--no-backup")
    args.append("--force")
    return args


def _installed_apps(bench_dir: Path) -> list[str]:
    path = bench_dir / "sites" / "apps.txt"
    try:
        return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return []


def _site_apps(bench_dir: Path, site: str) -> list[str]:
    config = bench_dir / "sites" / site / "site_config.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
        apps = data.get("installed_apps")
        if isinstance(apps, list) and apps:
            return [str(a) for a in apps]
    except (OSError, ValueError):
        pass
    return _installed_apps(bench_dir)


def _record_after_change(registry: Registry, settings: Settings, key: str) -> BenchRecord:
    registry.invalidate()
    record = registry.require(key)
    registry.save(record)
    return record


# ---------------------------------------------------------------------------
# Runtime preparation
# ---------------------------------------------------------------------------
def ensure_python(ctx: JobContext, settings: Settings, version: str) -> Path:
    found = settings.python_for(version)
    if found:
        ctx.log(f"Python {version}: {found}", "ok")
        return found
    if settings.uv_bin.exists():
        ctx.step(f"Installing CPython {version} with uv")
        ctx.command([str(settings.uv_bin), "python", "install", version], timeout=900)
        found = settings.python_for(version)
        if found:
            return found
    raise RuntimeError(
        f"Python {version} is not installed. Run ./setup.sh (stage 01) or "
        f"'uv python install {version}' and retry."
    )


def ensure_node(ctx: JobContext, settings: Settings, version: str) -> Path:
    node_dir = settings.node_bin_dir(version)
    if node_dir.is_dir():
        ctx.log(f"Node {version}: {node_dir}", "ok")
        return node_dir
    nvm_sh = settings.nvm_dir / "nvm.sh"
    if not nvm_sh.is_file():
        raise RuntimeError(f"Node {version} is not installed and nvm is missing at {nvm_sh}")
    if not re.match(r"^\d+\.\d+\.\d+$", version):
        raise RuntimeError("Invalid Node version")
    ctx.step(f"Installing Node {version} with nvm")
    env = build_env(settings, BenchRecord(key="runtime", name="runtime", dir=str(settings.root), site=""))
    env["NVM_DIR"] = str(settings.nvm_dir)
    ctx.command(
        [
            "bash",
            "-lc",
            f'. "{nvm_sh}" && nvm install {version}',
        ],
        env=env,
        timeout=900,
    )
    if not node_dir.is_dir():
        raise RuntimeError(f"Node {version} is still missing after nvm install")
    return node_dir


def ensure_mariadb(settings: Settings, version: str) -> Path:
    bindir = settings.mariadb_bin_dir(version)
    if (bindir / "mariadbd").exists() and (bindir / "mariadb").exists():
        return bindir
    raise RuntimeError(
        f"MariaDB {version} is not installed under {bindir}. Run ./setup.sh "
        "(stage 03) to download the verified tarballs."
    )


# ---------------------------------------------------------------------------
# Files written for a new bench
# ---------------------------------------------------------------------------
def write_mariadb_config(settings: Settings, record: BenchRecord) -> Path:
    base = settings.services_dir / "mariadb" / record.key
    for name in ("conf", "data", "logs", "run", "tmp"):
        (base / name).mkdir(parents=True, exist_ok=True)
    socket_path = base / "run" / "mysqld.sock"
    content = f"""[mysqld]
basedir={settings.mariadb_runtime / record.mariadb}
datadir={base / 'data'}
port={record.ports['db']}
bind-address=127.0.0.1
socket={socket_path}
pid-file={base / 'run' / 'mysqld.pid'}
log-error={base / 'logs' / 'mariadb.err'}
tmpdir={base / 'tmp'}
user={settings.user}
skip-log-bin
performance-schema=OFF
max-connections=100
max-allowed-packet={settings.max_allowed_packet}
character-set-server=utf8mb4
collation-server=utf8mb4_unicode_ci
innodb-buffer-pool-size=192M
innodb-file-per-table=1
innodb-strict-mode=1
aria-pagecache-buffer-size=48M

[client]
port={record.ports['db']}
socket={socket_path}
default-character-set=utf8mb4
max-allowed-packet={settings.max_allowed_packet}
"""
    path = base / "conf" / "my.cnf"
    path.write_text(content, encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def init_mariadb_datadir(ctx: JobContext, settings: Settings, record: BenchRecord) -> None:
    base = settings.services_dir / "mariadb" / record.key
    if (base / "data" / "mysql").is_dir():
        ctx.log("MariaDB datadir already initialized", "ok")
        return
    script = settings.mariadb_runtime / record.mariadb / "scripts" / "mariadb-install-db"
    if not script.exists():
        raise RuntimeError(f"mariadb-install-db not found: {script}")
    ctx.step(f"Initializing MariaDB datadir for {record.key}")
    ctx.command(
        [
            str(script),
            f"--defaults-file={base / 'conf' / 'my.cnf'}",
            "--auth-root-authentication-method=normal",
            "--skip-test-db",
        ],
        timeout=300,
    )


def write_redis_configs(settings: Settings, record: BenchRecord) -> None:
    for role in ("cache", "queue"):
        port = record.ports[role]
        directory = settings.services_dir / "redis" / f"{record.key}-{role}"
        (directory / "data").mkdir(parents=True, exist_ok=True)
        if role == "cache":
            extra = 'save ""\nappendonly no\nmaxmemory 256mb\nmaxmemory-policy allkeys-lru'
        else:
            extra = (
                'save ""\nappendonly yes\nappendfsync everysec\nappendfilename "appendonly.aof"\n'
                "maxmemory 256mb\nmaxmemory-policy noeviction"
            )
        content = f"""bind 127.0.0.1
protected-mode yes
port {port}
daemonize no
supervised no
loglevel notice
logfile {directory / 'redis.log'}
pidfile {directory / 'redis.pid'}
dir {directory / 'data'}
databases 16
{extra}
"""
        (directory / "redis.conf").write_text(content, encoding="utf-8")


def secure_database(ctx: JobContext, settings: Settings, record: BenchRecord, password: str) -> None:
    base = settings.services_dir / "mariadb" / record.key
    client = settings.mariadb_bin_dir(record.mariadb) / "mariadb"
    sql = (
        f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{password}';\n"
        f"CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED BY '{password}';\n"
        f"ALTER USER 'root'@'127.0.0.1' IDENTIFIED BY '{password}';\n"
        "GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION;\n"
        f"SET GLOBAL max_allowed_packet = {settings.max_allowed_packet_bytes};\n"
        "FLUSH PRIVILEGES;\n"
    )
    ctx.step(f"Setting MariaDB root password for {record.key}")
    ctx.command(
        [str(client), f"--defaults-file={base / 'conf' / 'my.cnf'}", "-u", "root", "-e", sql],
        label="ALTER USER root + GRANT (password hidden)",
        sensitive=True,
        timeout=90,
    )
    ctx.command(
        [
            str(client),
            "-h",
            "127.0.0.1",
            "-P",
            str(record.db_port),
            "-u",
            "root",
            f"-p{password}",
            "-N",
            "-e",
            "SELECT 1;",
        ],
        label="verifying TCP database login (password hidden)",
        sensitive=True,
        timeout=60,
    )


def write_common_config(settings: Settings, record: BenchRecord) -> None:
    path = Path(record.dir) / "sites" / "common_site_config.json"
    data: dict[str, Any] = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    data.update(
        {
            "webserver_port": record.ports["web"],
            "socketio_port": record.ports["socketio"],
            "redis_cache": f"redis://127.0.0.1:{record.ports['cache']}",
            "redis_queue": f"redis://127.0.0.1:{record.ports['queue']}",
            "redis_socketio": f"redis://127.0.0.1:{record.ports['cache']}",
            "db_host": "127.0.0.1",
            "db_port": str(record.ports["db"]),
            "file_watcher_port": record.ports["file_watcher"],
            "gunicorn_workers": 4,
            "background_workers": 1,
            "developer_mode": 1,
            "serve_default_site": True,
            "default_site": record.site,
            "frappe_user": settings.user,
            "live_reload": True,
            "rebase_on_pull": False,
            "shallow_clone": True,
            "use_redis_auth": False,
            "restart_supervisor_on_update": False,
            "restart_systemd_on_update": False,
        }
    )
    write_json(path, data, mode=0o644)


def write_procfile(settings: Settings, record: BenchRecord) -> None:
    path = Path(record.dir) / "Procfile"
    path.write_text(
        f"""web: bench serve --port {record.ports['web']}
socketio: bench socketio
watch: bench watch
schedule: bench schedule
worker: bench worker 1>> logs/worker.log 2>> logs/worker.error.log
""",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Apps
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AppSpec:
    """One app to fetch, with optional credentials for a private repository."""

    name: str
    ref: str = ""
    url: str = ""
    username: str = ""
    token: str = ""
    remember: bool = False

    @property
    def label(self) -> str:
        return f"{self.name}:{self.ref}" if self.ref else self.name


def _parse_app_specs(specs: Iterable[str]) -> list[tuple[str, str, str]]:
    """Parse app specs into (name, ref, url).

    Accepts `name`, `name:ref`, a Git URL, or a Git URL with `@ref`. The URL is
    kept so custom forks are fetched from the right place instead of assuming
    `github.com/frappe/<name>`.
    """
    parsed: list[tuple[str, str, str]] = []
    for raw in specs:
        spec = str(raw).strip()
        if not spec:
            continue
        url = ""
        if spec.startswith(("http://", "https://", "ssh://", "git@")):
            base, sep, ref = spec.rpartition("@")
            if not sep or "/" in ref:
                base, ref = spec, ""
            name = base.rstrip("/").rsplit("/", 1)[-1]
            if ":" in name:
                name = name.rsplit(":", 1)[-1]
            if name.endswith(".git"):
                name = name[:-4]
            url = base
            if not url.startswith(("http://", "https://", "ssh://", "git@")):
                raise RegistryError(f"Invalid app URL: {spec!r}")
        elif ":" in spec:
            name, ref = spec.split(":", 1)
            if not ref.strip():
                raise RegistryError(f"Invalid app spec (empty ref): {spec!r}")
        else:
            name, ref = spec, ""
        name = name.strip()
        ref = ref.strip()
        if not name or not re.match(r"^[A-Za-z0-9_.-]+$", name):
            raise RegistryError(f"Invalid app name: {name!r}")
        if ref and not REF_RE.match(ref):
            raise RegistryError(f"Invalid app ref for {name}")
        item = (name, ref, url)
        if item not in parsed:
            parsed.append(item)
    return parsed


def _default_ref(preset: str, app: str, presets: dict[str, dict[str, str]] | None = None) -> str:
    table = presets if presets is not None else PRESETS
    specs = table.get(preset, {}).get("apps", "")
    for spec in specs.split():
        name, _, ref = spec.partition(":")
        if name == app:
            return ref
    return ""


def _app_package_name(app_dir: Path, fallback: str) -> str:
    """Return the Frappe app package name for an apps/<dir> checkout.

    The repository/directory name can differ from the importable package name
    (e.g. a repo named 'my-app' containing package 'my_app'). Bench commands
    such as install-app expect the package name, not the repo directory name.
    """
    if (app_dir / fallback / "hooks.py").exists():
        return fallback
    try:
        for child in sorted(app_dir.iterdir()):
            if (
                child.is_dir()
                and not child.name.startswith((".", "_"))
                and (child / "hooks.py").exists()
            ):
                return child.name
    except Exception:
        pass
    return fallback


def _find_app_dir(bench_dir: Path, app: str, repository: str) -> Path:
    """Locate an app checkout in a bench.

    `bench get-app` may rename the checkout to the importable package name, so
    the directory is not always apps/<repo-name>. Match by git remote URL first,
    then fall back to the expected directory name.
    """
    direct = bench_dir / "apps" / app
    if direct.is_dir():
        return direct
    target = _normalize_remote(repository)
    apps_dir = bench_dir / "apps"
    if target and apps_dir.is_dir():
        try:
            for child in sorted(apps_dir.iterdir()):
                if not child.is_dir() or child.name.startswith((".", "_")):
                    continue
                remote = _checkout_remote(child)
                if remote and _normalize_remote(remote) == target:
                    return child
        except Exception:  # noqa: BLE001
            pass
    return direct


def _app_url(app: str, url: str = "") -> str:
    if url:
        return url
    return f"https://github.com/frappe/{app}"


def _resolve_app_target(name: str, ref: str, url: str) -> tuple[str, str, str]:
    """Normalise an app form into (name, ref, repository URL).

    A Git URL is authoritative: the app name is derived from it so the checkout
    directory, `apps.txt` entry and `install-app` argument always agree. Without
    a URL the official `frappe/<name>` repository is assumed.
    """
    name = name.strip()
    ref = ref.strip()
    url = url.strip()
    if url:
        parsed = _parse_app_specs([url])
        if not parsed:
            raise RegistryError("Enter an app name or a Git URL")
        derived, embedded_ref, base_url = parsed[0]
        if name and name != derived:
            raise RegistryError(f"That Git URL belongs to '{derived}', not '{name}'")
        name = derived
        ref = ref or embedded_ref
        url = base_url
    else:
        if not name:
            raise RegistryError("Enter an app name or a Git URL")
        url = _app_url(name)
    if not re.match(r"^[A-Za-z0-9_.-]+$", name):
        raise RegistryError(f"Invalid app name: {name!r}")
    if ref and not REF_RE.match(ref):
        raise RegistryError(f"Invalid branch or tag for {name}")
    return name, ref, url


def _git_host(url: str) -> str:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    return (parsed.hostname or "").lower()


def _validate_git_auth(url: str, username: str, token: str) -> None:
    try:
        parsed = urlsplit(url)
    except ValueError:
        parsed = None
    if parsed and (
        parsed.password
        or (parsed.username and parsed.scheme.lower() in {"http", "https"})
    ):
        raise RegistryError(
            "Do not put credentials in the Git URL; enter them in the username and token fields"
        )
    if not (username or token):
        return
    if not url.startswith("https://"):
        raise RegistryError("Private repository credentials require an https:// Git URL")
    if token and not username:
        raise RegistryError("Enter the Git username that owns the access token")
    if token and (len(token) > 512 or any(ch.isspace() for ch in token)):
        raise RegistryError("The access token contains invalid whitespace or is too long")
    if username and len(username) > 120:
        raise RegistryError("The Git username is too long")


def _display_url(url: str) -> str:
    """Drop any userinfo before a URL reaches a log or an error message."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return url
    if not (parsed.username or parsed.password):
        return url
    netloc = parsed.hostname or ""
    try:
        if parsed.port:
            netloc = f"{netloc}:{parsed.port}"
    except ValueError:
        pass
    return parsed._replace(netloc=netloc).geturl()


def _git_auth_env(
    env: dict[str, str],
    url: str,
    username: str = "",
    token: str = "",
) -> dict[str, str]:
    """Build a Git child environment that only uses the credentials we pass in.

    Ambient hooks (VS Code's askpass helper, cached credential stores) are
    stripped. The askpass helper reads the token from the environment, so the
    token never appears in argv, logs or the repository's remote URL.
    """
    host = _git_host(url)
    base = clean_git_env(dict(env))
    base["GIT_TERMINAL_PROMPT"] = "0"
    # An empty helper resets the configured list. Without this, a token in the
    # user's global git config could silently authenticate instead of ours.
    base["GIT_CONFIG_COUNT"] = "1"
    base["GIT_CONFIG_KEY_0"] = "credential.helper"
    base["GIT_CONFIG_VALUE_0"] = ""
    if username and token:
        if not host:
            raise RegistryError("Cannot apply credentials to this Git URL")
        try:
            os.chmod(ASKPASS_SCRIPT, 0o755)
        except OSError:
            pass
        base["GIT_ASKPASS"] = str(ASKPASS_SCRIPT)
        base["FM_GIT_HOST"] = host
        base["FM_GIT_USERNAME"] = username
        base["FM_GIT_PASSWORD"] = token
    else:
        # `true` produces no answer, so git fails fast instead of falling back
        # to an interactive prompt or a desktop credential store.
        base["GIT_ASKPASS"] = "true"
    return base


def parse_app_item(item: Any) -> AppSpec | None:
    """Parse one API app entry (string or object) and keep its credentials."""
    if isinstance(item, dict):
        name = str(item.get("name") or "").strip()
        ref = str(item.get("ref") or "").strip()
        url = str(item.get("url") or "").strip()
        username = str(item.get("username") or "").strip()
        token = str(item.get("token") or "").strip()
        remember = bool(item.get("remember", False))
        if not (name or url):
            return None
        name, ref, url = _resolve_app_target(name, ref, url)
        _validate_git_auth(url, username, token)
        return AppSpec(name, ref, url, username, token, remember)
    parsed = _parse_app_specs([str(item)])
    return AppSpec(*parsed[0]) if parsed else None


def resolve_app_credentials(secrets: Secrets, spec: AppSpec) -> tuple[str, str]:
    """Use an explicit token, or a saved one for the same host and username."""
    username, token = spec.username, spec.token
    if username and not token:
        saved = secrets.git_credential(_git_host(spec.url), username)
        if saved:
            return saved
    return username, token


def _short_ref(full_ref: str) -> str:
    for prefix in ("refs/heads/", "refs/tags/"):
        if full_ref.startswith(prefix):
            return full_ref[len(prefix) :]
    return full_ref


def verify_app(
    name: str,
    ref: str = "",
    url: str = "",
    username: str = "",
    token: str = "",
    timeout: int = 20,
) -> dict[str, Any]:
    """Check that an app repository and its requested branch/tag exist.

    Uses `git ls-remote` so GitHub, GitLab, self-hosted servers and SSH remotes
    all follow the same path as `bench get-app`. Prompts are disabled so a
    private or mistyped remote fails instead of hanging the UI. Credentials, when
    supplied, flow through an environment-backed askpass helper.
    """
    name, ref, url = _resolve_app_target(name, ref, url)
    _validate_git_auth(url, username, token)
    env = _git_auth_env(os.environ.copy(), url, username, token)
    env["GIT_LFS_SKIP_SMUDGE"] = "1"
    try:
        result = _run(["git", "ls-remote", "--symref", url], env=env, timeout=timeout)
    except FileNotFoundError:
        raise RegistryError("git is not installed on the manager host")
    except subprocess.TimeoutExpired:
        raise AppGitError(
            f"Timed out checking {_display_url(url)}. The repository may be private, unreachable or very slow.",
            "timeout",
        )
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        reason = detail[-1] if detail else f"git exited with status {result.returncode}"
        if username and token:
            raise AppGitError(
                f"Authentication failed for {_display_url(url)} ({reason}). Check the username and token, "
                "and make sure the token can read this repository.",
                "auth_failed",
            )
        raise AppGitError(
            f"App repository not found or private: {_display_url(url)} ({reason}). "
            "If it is private, enter a username and personal access token.",
            "auth_required",
        )

    refs: set[str] = set()
    default_branch = ""
    for line in result.stdout.splitlines():
        left, _, right = line.partition("\t")
        right = right.strip()
        if left.startswith("ref: ") and right == "HEAD":
            default_branch = _short_ref(left[5:].strip())
        elif right:
            refs.add(right)

    resolved_ref = ""
    ref_exists = False
    if ref:
        candidates = [ref] if ref.startswith("refs/") else [f"refs/heads/{ref}", f"refs/tags/{ref}"]
        resolved_ref = next((candidate for candidate in candidates if candidate in refs), "")
        ref_exists = bool(resolved_ref)
        if not resolved_ref and not re.match(r"^[0-9a-fA-F]{7,40}$", ref):
            available = sorted({_short_ref(item) for item in refs if item.startswith(("refs/heads/", "refs/tags/"))})
            suggestions = difflib.get_close_matches(ref, available, n=5, cutoff=0.55)
            hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
            raise RegistryError(f"Branch or tag '{ref}' was not found in {name}.{hint}")
        ref = _short_ref(resolved_ref) if resolved_ref else ref
    else:
        ref = default_branch
        ref_exists = bool(default_branch)

    return {
        "app": {
            "name": name,
            "ref": ref,
            "url": url,
            "default_branch": default_branch,
            "ref_exists": ref_exists,
            "verified": True,
        }
    }


def patch_legacy_db_port(ctx: JobContext, record: BenchRecord) -> None:
    """Teach Frappe 11/12 to use the bench's TCP port instead of always 3306.

    Both majors start a PyMySQL connection with the right port, but some
    `mysql`/`mysqldump` shell calls only pass the host. The manager gives each
    bench its own port, so those call sites are patched in place after
    `bench init` and before the site is created.
    """
    major = _major(record.frappe_version)
    app = Path(record.dir) / "apps" / "frappe" / "frappe"
    if major == "11":
        changes: dict[Path, list[tuple[str, str]]] = {
            app / "database.py": [
                (
                    "local_infile = self.local_infile)",
                    "local_infile = self.local_infile, port = int(frappe.conf.db_port or 3306))",
                )
            ],
            app / "model" / "db_schema.py": [
                ("-h{host} {target}", "-h{host} -P{port} {target}"),
                (
                    "host     = esc(frappe.db.host),",
                    "host     = esc(frappe.db.host),\n\t\t\tport     = esc(str(frappe.conf.db_port or 3306)),",
                ),
            ],
            app / "utils" / "backups.py": [
                ("-h %(db_host)s | gzip", "-h %(db_host)s -P %(db_port)s | gzip"),
                (
                    'backup_path_private_files=None, db_host="localhost"):',
                    'backup_path_private_files=None, db_host="localhost", db_port=3306):',
                ),
                ("self.db_host = db_host", "self.db_host = db_host\n\t\tself.db_port = db_port"),
                (
                    "db_host = frappe.db.host)",
                    "db_host = frappe.db.host, db_port = frappe.conf.db_port or 3306)",
                ),
            ],
            app / "commands" / "utils.py": [
                (
                    "'--pager=less -SFX',",
                    "'-P', frappe.conf.db_port or '3306',\n\t\t'--pager=less -SFX',",
                )
            ],
        }
    elif major == "12":
        changes = {
            # Used by `new-site` to import the framework SQL and by `restore`.
            app / "database" / "db_manager.py": [
                ("-h{host} {target}", "-h{host} -P{port} {target}"),
                (
                    "host=esc(frappe.db.host),",
                    "host=esc(frappe.db.host),\n\t\t\tport=esc(str(frappe.conf.db_port or 3306)),",
                ),
            ],
            app / "commands" / "utils.py": [
                (
                    "'--pager=less -SFX',",
                    "'-P', frappe.conf.db_port or '3306',\n\t\t'--pager=less -SFX',",
                )
            ],
        }
    else:
        return
    patched = 0
    for path, pairs in changes.items():
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        original = text
        for old, new in pairs:
            if new in text:
                continue
            if old not in text:
                raise RuntimeError(
                    f"Frappe {major} database-port patch failed: {old!r} not found in {path}"
                )
            text = text.replace(old, new)
        if text != original:
            path.write_text(text, encoding="utf-8")
            patched += 1
    ctx.step(f"Patched Frappe {major} database port handling ({patched} files)")


def apply_hrms_patch(ctx: JobContext, settings: Settings, record: BenchRecord) -> None:
    """Apply the HRMS 15 frappe-ui/vite build fix to a v15 bench."""
    app_dir = Path(record.dir) / "apps" / "hrms"
    if not app_dir.is_dir():
        return
    ctx.step("Applying the HRMS 15 frappe-ui/vite build patch")
    pin = "0.1.120"
    for rel in ("package.json", "frontend/package.json", "roster/package.json"):
        path = app_dir / rel
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        data.setdefault("resolutions", {})["frappe-ui"] = pin
        if rel != "package.json":
            deps = data.get("dependencies")
            if isinstance(deps, dict) and "frappe-ui" in deps:
                deps["frappe-ui"] = pin
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    for rel in ("frontend", "roster"):
        directory = app_dir / rel
        js = directory / "vite.config.js"
        mjs = directory / "vite.config.mjs"
        if js.is_file() and not mjs.exists():
            js.rename(mjs)
        if mjs.is_file():
            text = mjs.read_text(encoding="utf-8")
            if "buildConfig: false" not in text and "frappeui()" in text:
                mjs.write_text(text.replace("frappeui()", "frappeui({ buildConfig: false })"), encoding="utf-8")
    env = build_env(settings, record)
    ctx.command(["yarn", "install", "--ignore-scripts"], cwd=app_dir, env=env, timeout=1800)
    pkg = app_dir / "node_modules" / "frappe-ui" / "package.json"
    try:
        version = json.loads(pkg.read_text(encoding="utf-8")).get("version", "")
    except (OSError, ValueError):
        version = ""
    if version and version != pin:
        raise RuntimeError(f"Expected frappe-ui {pin}, found {version}")
    for rel in ("frontend", "roster"):
        directory = app_dir / rel
        if directory.is_dir():
            ctx.command(["yarn", "build"], cwd=directory, env=env, timeout=1800)
    ctx.command(
        bench_argv(settings, record, "build", "--app", "hrms"),
        cwd=record.dir,
        env=env,
        timeout=2400,
    )


def _normalize_remote(url: str) -> str:
    value = url.strip().rstrip("/")
    if value.endswith(".git"):
        value = value[:-4]
    return value.lower()


def _checkout_remote(app_dir: Path) -> str:
    for remote in ("upstream", "origin"):
        try:
            result = _run(["git", "remote", "get-url", remote], cwd=app_dir, timeout=10)
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    return ""


def install_apps(
    ctx: JobContext,
    settings: Settings,
    registry: Registry,
    secrets: Secrets,
    record: BenchRecord,
    apps: list[AppSpec],
    sites: list[str],
) -> dict[str, Any]:
    env = build_env(settings, record)
    bench_dir = Path(record.dir)
    presets = all_presets(settings)
    valid_sites = {s.name for s in record.sites}
    if record.site:
        valid_sites.add(record.site)
    for site in sites:
        if site not in valid_sites:
            raise RegistryError(f"Unknown site: {site}")

    installed: list[str] = []
    for spec in apps:
        app, ref, url = spec.name, spec.ref, spec.url
        repository = _app_url(app, url)
        username, token = resolve_app_credentials(secrets, spec)
        if token:
            ctx.redactor.add(token)
        git_env = _git_auth_env(env, repository, username, token)
        app_dir = _find_app_dir(bench_dir, app, repository)
        if not app_dir.is_dir():
            if not ref:
                ref = _default_ref(record.preset, app, presets)
            argv = ["get-app", repository]
            if ref:
                argv += ["--branch", ref]
            if app == "hrms" and _major(record.frappe_version) == "15":
                argv.append("--skip-assets")
            ctx.step(f"Fetching {app}" + (f" @ {ref}" if ref else ""))
            ctx.command(bench_argv(settings, record, *argv), cwd=record.dir, env=git_env, timeout=3600)
            # get-app can rename the checkout to the package name, so locate it again.
            app_dir = _find_app_dir(bench_dir, app, repository)
            if not app_dir.is_dir():
                raise RegistryError(f"{app} was fetched but no checkout was found in {bench_dir / 'apps'}")
        else:
            remote = _checkout_remote(app_dir)
            if remote and _normalize_remote(remote) != _normalize_remote(repository):
                raise RegistryError(
                    f"{app} already exists in this bench but points to {_display_url(remote)}, "
                    f"not {_display_url(repository)}. Remove the existing checkout before switching repositories."
                )
            ref_info = ""
            try:
                ref_info = _run(["git", "describe", "--tags", "--always"], cwd=app_dir).stdout.strip()
            except Exception:  # noqa: BLE001
                pass
            ctx.log(f"{app} already present" + (f" ({ref_info})" if ref_info else ""), "ok")

        if spec.remember and username and token:
            secrets.set_git_credential(_git_host(repository), username, token)
            ctx.redactor.add(token)
            ctx.log(f"Saved Git credentials for {_git_host(repository)}", "ok")

        # The repo/directory name can differ from the importable Frappe app
        # package name (e.g. repo directory 'my-app' -> package 'my_app').
        # bench install-app expects the package name.
        package = _app_package_name(app_dir, app_dir.name if app_dir.is_dir() else app)
        if package != app:
            ctx.log(f"Resolved app package '{package}' (from repo '{app}')", "ok")

        if package == "hrms" and _major(record.frappe_version) == "15":
            apply_hrms_patch(ctx, settings, record)

        for site in sites:
            current = _site_apps(bench_dir, site)
            if package in current or app in current:
                ctx.log(f"{package} already installed on {site}", "ok")
                continue
            ctx.command(
                bench_argv(settings, record, "--site", site, "clear-cache"),
                cwd=record.dir,
                env=env,
                allow_failure=True,
                timeout=180,
            )
            ctx.step(f"Installing {package} on {site}")
            ctx.command(
                bench_argv(settings, record, "--site", site, "install-app", package),
                cwd=record.dir,
                env=env,
                timeout=settings.command_timeout,
            )
            installed.append(f"{package}@{site}")
    _record_after_change(registry, settings, record.key)
    return {"installed": installed}


# ---------------------------------------------------------------------------
# Create bench
# ---------------------------------------------------------------------------
@dataclass
class CreateRequest:
    key: str
    site: str
    preset: str
    frappe_ref: str
    python: str
    node: str
    mariadb: str
    ports: dict[str, int]
    apps: list[AppSpec]
    admin_password: str
    notes: str


def parse_create_request(registry: Registry, data: dict[str, Any]) -> CreateRequest:
    presets = all_presets(registry.settings)
    preset_key = str(data.get("preset") or "").strip()
    if preset_key not in presets:
        raise RegistryError("Choose a supported Frappe version preset")
    preset = presets[preset_key]
    key = registry.validate_key(str(data.get("key") or ""))
    frappe_ref = str(data.get("frappe_ref") or preset["frappe_ref"]).strip()
    if not REF_RE.match(frappe_ref):
        raise RegistryError("Invalid Frappe branch/tag")
    site = registry.validate_site(str(data.get("site") or f"{key}.localhost"))
    python = str(data.get("python") or preset["python"]).strip()
    node = str(data.get("node") or preset["node"]).strip()
    mariadb = str(data.get("mariadb") or preset["mariadb"]).strip()
    if not re.match(r"^\d+\.\d+\.\d+$", python):
        raise RegistryError("Invalid Python version")
    if not re.match(r"^\d+\.\d+\.\d+$", node):
        raise RegistryError("Invalid Node version")
    if not re.match(r"^\d+\.\d+(\.\d+)?$", mariadb):
        raise RegistryError("Invalid MariaDB version")

    raw_ports = data.get("ports")
    if not isinstance(raw_ports, dict):
        raw_ports = {}
    web = raw_ports.get("web")
    if web in (None, ""):
        web = data.get("web_port")
    try:
        web_int = int(web) if web not in (None, "") else None
    except (TypeError, ValueError):
        raise RegistryError("Invalid web port")
    if web_int is not None and not (5724 <= web_int <= 60000):
        raise RegistryError("Web port must be between 5724 and 60000 so the derived ports stay valid")
    ports = registry.allocate_ports(web_int)

    raw_apps = data.get("apps")
    if raw_apps is None or raw_apps == "":
        raw_apps = preset.get("apps", "").split()
    elif isinstance(raw_apps, str):
        raw_apps = raw_apps.replace(",", " ").split()
    if not isinstance(raw_apps, (list, tuple)):
        raise RegistryError("Invalid app list")
    specs: list[AppSpec] = []
    for item in raw_apps:
        spec = parse_app_item(item)
        if spec:
            specs.append(spec)
    deduped: dict[tuple[str, str, str], AppSpec] = {}
    for spec in specs:
        deduped[(spec.name, spec.ref, spec.url)] = spec
    apps: list[AppSpec] = []
    for spec in deduped.values():
        if spec.name == "frappe":
            continue
        apps.append(replace(spec, ref=spec.ref or _default_ref(preset_key, spec.name, presets)))

    admin_password = str(data.get("admin_password") or "").strip()
    if admin_password and len(admin_password) < 8:
        raise RegistryError("Admin password must be at least 8 characters")
    return CreateRequest(
        key=key,
        site=site,
        preset=preset_key,
        frappe_ref=frappe_ref,
        python=python,
        node=node,
        mariadb=mariadb,
        ports=ports,
        apps=apps,
        admin_password=admin_password,
        notes=str(data.get("notes") or "")[:4000],
    )


def create_bench(
    ctx: JobContext,
    settings: Settings,
    registry: Registry,
    secrets: Secrets,
    req: CreateRequest,
) -> dict[str, Any]:
    available, detail = helper_available(settings, force=True)
    if not available:
        raise PrivilegeError(
            "Creating a bench needs the root helper for its MariaDB + Redis services. "
            f"Run './manager.sh --install-sudoers' first. Detail: {detail}"
        )
    if (settings.benches_dir / f"{req.key}-bench").exists():
        raise RegistryError("Bench directory already exists")
    ensure_python(ctx, settings, req.python)
    ensure_node(ctx, settings, req.node)
    ensure_mariadb(settings, req.mariadb)

    ctx.step(f"Allocating ports for {req.key}: " + ", ".join(f"{k}={v}" for k, v in req.ports.items()))
    if not all(_port_free(port) for port in req.ports.values()):
        raise RegistryError("One or more selected ports are no longer free")

    record = BenchRecord(
        key=req.key,
        name=f"{req.key}-bench",
        dir=str(settings.benches_dir / f"{req.key}-bench"),
        site=req.site,
        preset=req.preset,
        frappe_ref=req.frappe_ref,
        frappe_version=all_presets(settings).get(req.preset, {}).get("frappe_version", ""),
        python=req.python,
        node=req.node,
        mariadb=req.mariadb,
        ports=req.ports,
        apps=[],
        created_at=utcnow(),
        notes=req.notes,
        source="created",
    )
    registry.save(record)

    passwords = secrets.ensure(req.key)
    if req.admin_password:
        secrets.set(Secrets.admin_var(req.key), req.admin_password)
        passwords[Secrets.admin_var(req.key)] = req.admin_password
    db_password = passwords[Secrets.db_var(req.key)]
    admin_password = passwords[Secrets.admin_var(req.key)]
    for value in (db_password, admin_password):
        ctx.redactor.add(value)

    ctx.step("Writing isolated MariaDB + Redis configuration")
    try:
        write_mariadb_config(settings, record)
        write_redis_configs(settings, record)
        init_mariadb_datadir(ctx, settings, record)

        ctx.step("Installing and starting systemd services")
        install_services(settings, record)
        if not wait_for_db(settings, record, timeout=120):
            raise RuntimeError(
                f"MariaDB did not open port {record.db_port}. Check "
                f"{settings.services_dir / 'mariadb' / record.key / 'logs' / 'mariadb.err'}"
            )
        secure_database(ctx, settings, record, db_password)

        ctx.step(f"bench init {record.name} ({record.frappe_ref}, Python {record.python})")
        bench_dir = Path(record.dir)
        env = build_env(settings, record)
        python_path = settings.python_for(record.python)
        if not python_path:
            raise RuntimeError("Could not resolve the uv Python interpreter")
        ctx.command(
            bench_argv(
                settings,
                record,
                "init",
                "--frappe-branch",
                record.frappe_ref,
                "--python",
                str(python_path),
                "--no-backups",
                record.dir,
            ),
            cwd=settings.benches_dir,
            env=env,
            timeout=settings.command_timeout,
        )
        if not (bench_dir / "sites").is_dir():
            raise RuntimeError("bench init finished without a sites directory")
        if _major(record.frappe_version) in ("11", "12"):
            patch_legacy_db_port(ctx, record)
    except Exception:
        ctx.log(
            "Provisioning failed before the bench was usable; removing its services and registry entry. "
            "Directories are kept for inspection.",
            "warn",
        )
        try:
            remove_services(settings, record.key)
        except Exception as cleanup_exc:  # noqa: BLE001 - best effort rollback
            ctx.log(f"Could not remove services during rollback: {cleanup_exc}", "warn")
        try:
            registry.remove(req.key)
            secrets.remove(req.key)
        except Exception:  # noqa: BLE001
            pass
        raise

    setuptools_pin = {
        "11": "75.3.4",  # last setuptools with Python 3.8 support
        "12": "75.3.4",
        "13": "80.9.0",
        "14": "80.9.0",
        "15": "80.9.0",
    }.get(_major(record.frappe_version))
    if setuptools_pin:
        ctx.step(f"Pinning setuptools {setuptools_pin} (pkg_resources compatibility)")
        ctx.command(
            [
                str(settings.uv_bin),
                "pip",
                "install",
                "--quiet",
                "--python",
                str(bench_dir / "env" / "bin" / "python"),
                f"setuptools=={setuptools_pin}",
            ],
            cwd=record.dir,
            env=env,
            allow_failure=True,
            timeout=600,
        )
    if _major(record.frappe_version) == "13":
        ctx.command(
            [str(settings.uv_bin), "pip", "install", "--quiet", "--python", str(bench_dir / "env" / "bin" / "python"), "numpy==1.26.4"],
            cwd=record.dir,
            env=env,
            allow_failure=True,
            timeout=600,
        )

    write_common_config(settings, record)
    write_procfile(settings, record)

    ctx.step(f"Creating site {record.site}")
    ctx.command(
        bench_argv(
            settings,
            record,
            *_new_site_args(
                record,
                record.site,
                db_password=db_password,
                admin_password=admin_password,
                set_default=True,
            ),
        ),
        cwd=record.dir,
        env=env,
        timeout=settings.command_timeout,
    )

    if req.apps:
        install_apps(ctx, settings, registry, secrets, record, req.apps, [record.site])
    else:
        ctx.log("No extra apps requested (Frappe only)", "ok")

    ctx.step("Running migrate and enabling the scheduler")
    ctx.command(bench_argv(settings, record, "--site", record.site, "migrate"), cwd=record.dir, env=env, timeout=settings.command_timeout)
    ctx.command(
        bench_argv(settings, record, "--site", record.site, "enable-scheduler"),
        cwd=record.dir,
        env=env,
        allow_failure=True,
    )

    record = _record_after_change(registry, settings, req.key)
    record.apps = _installed_apps(bench_dir)
    record.sites = [
        SiteInfo(
            name=record.site,
            path=str(bench_dir / "sites" / record.site),
            apps=_site_apps(bench_dir, record.site),
            is_default=True,
        )
    ]
    registry.save(record)
    ctx.log(f"Bench ready at http://{record.site}:{record.web_port}", "ok")
    return {"key": record.key, "site": record.site, "url": f"http://{record.site}:{record.web_port}"}


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


# ---------------------------------------------------------------------------
# Delete bench
# ---------------------------------------------------------------------------
def delete_bench(
    ctx: JobContext,
    settings: Settings,
    registry: Registry,
    secrets: Secrets,
    record: BenchRecord,
    *,
    confirm: str,
    make_backup: bool,
    purge_backups: bool,
) -> dict[str, Any]:
    if confirm != record.key:
        raise RegistryError("Type the bench key exactly to confirm deletion")
    if not record.missing and record.sites:
        stop_stack(settings, record.key)
    if make_backup and record.sites:
        ctx.step("Creating a safety backup before deletion")
        backups.create_backups_all_sites(ctx, settings, record, with_files=True)
    ctx.step("Removing systemd services")
    try:
        remove_services(settings, record.key)
    except PrivilegeError:
        # If no units were ever installed, there is nothing to remove. But if
        # units exist, do not silently delete data underneath a live service.
        from .services import systemctl_state

        db_state = systemctl_state(f"frappe-mariadb-{record.key}")
        if db_state.get("active") not in ("inactive", "unknown", "failed"):
            raise
        ctx.log("No removable systemd units found", "warn")

    ctx.step("Deleting bench directories")
    targets = [
        settings.benches_dir / f"{record.key}-bench",
        settings.services_dir / "mariadb" / record.key,
        settings.services_dir / "redis" / f"{record.key}-cache",
        settings.services_dir / "redis" / f"{record.key}-queue",
    ]
    for target in targets:
        if not target.exists():
            continue
        resolved = target.resolve()
        allowed = settings.root.resolve()
        if allowed not in resolved.parents:
            raise RegistryError(f"Refusing to delete outside {allowed}: {resolved}")
        ctx.log(f"removing {target}")
        shutil.rmtree(resolved)
    secrets.remove(record.key)
    for path in (settings.run_dir / f"{record.key}.json", settings.logs_dir / f"{record.key}-stack.log"):
        try:
            path.unlink()
        except OSError:
            pass
    if purge_backups:
        bdir = settings.backups_dir / record.key
        if bdir.is_dir():
            shutil.rmtree(bdir)
    registry.remove(record.key)
    ctx.log(f"{record.key} deleted", "ok")
    return {"deleted": record.key}


# ---------------------------------------------------------------------------
# Sites
# ---------------------------------------------------------------------------
def create_site(
    ctx: JobContext,
    settings: Settings,
    registry: Registry,
    secrets: Secrets,
    record: BenchRecord,
    site: str,
    *,
    set_default: bool = False,
) -> dict[str, Any]:
    site = registry.validate_site(site, [record])
    db_password = secrets.db_password(record.key)
    admin_password = secrets.admin_password(record.key)
    env = build_env(settings, record)
    ctx.step(f"Creating site {site}")
    ctx.command(
        bench_argv(
            settings,
            record,
            *_new_site_args(
                record,
                site,
                db_password=db_password,
                admin_password=admin_password,
                set_default=set_default,
            ),
        ),
        cwd=record.dir,
        env=env,
        timeout=settings.command_timeout,
    )
    # Frappe 11/12 have no --set-default; `bench use` just records the name.
    if set_default and _major(record.frappe_version) in ("11", "12"):
        (Path(record.dir) / "sites" / "currentsite.txt").write_text(site, encoding="utf-8")
    ctx.command(
        bench_argv(settings, record, "--site", site, "enable-scheduler"),
        cwd=record.dir,
        env=env,
        allow_failure=True,
    )
    _record_after_change(registry, settings, record.key)
    return {"site": site}


def drop_site(
    ctx: JobContext,
    settings: Settings,
    registry: Registry,
    secrets: Secrets,
    record: BenchRecord,
    site: str,
    *,
    confirm: str,
    no_backup: bool = False,
) -> dict[str, Any]:
    if confirm != site:
        raise RegistryError("Type the site name exactly to confirm deletion")
    if site not in [s.name for s in record.sites]:
        raise RegistryError("Site not found on this bench")
    if len(record.sites) <= 1:
        raise RegistryError("Refusing to drop the last site on a bench; delete the bench instead")
    pw = secrets.db_password(record.key)
    major = _major(record.frappe_version)
    if major in ("11", "12") and not no_backup:
        # Their drop-site takes a safety backup; make sure the directory exists
        # so the backup is actually written before the site is archived.
        (Path(record.dir) / "sites" / site / "private" / "backups").mkdir(
            parents=True, exist_ok=True
        )
    ctx.step(f"Dropping site {site}")
    ctx.command(
        bench_argv(
            settings,
            record,
            *_drop_site_args(record, site, db_password=pw, no_backup=no_backup),
        ),
        cwd=record.dir,
        env=build_env(settings, record),
        timeout=settings.command_timeout,
    )
    _record_after_change(registry, settings, record.key)
    return {"dropped": site}


# ---------------------------------------------------------------------------
# Maintenance
# ---------------------------------------------------------------------------
def migrate(ctx: JobContext, settings: Settings, record: BenchRecord, sites: list[str] | None = None) -> dict[str, Any]:
    targets = sites or [s.name for s in record.sites]
    if not targets:
        raise RegistryError("No sites to migrate")
    env = build_env(settings, record)
    for site in targets:
        ctx.step(f"Migrating {site}")
        ctx.command(
            bench_argv(settings, record, "--site", site, "migrate"),
            cwd=record.dir,
            env=env,
            timeout=settings.command_timeout,
        )
    return {"migrated": targets}


def clear_cache(ctx: JobContext, settings: Settings, record: BenchRecord, sites: list[str] | None = None) -> dict[str, Any]:
    targets = sites or [s.name for s in record.sites]
    env = build_env(settings, record)
    for site in targets:
        ctx.command(
            bench_argv(settings, record, "--site", site, "clear-cache"),
            cwd=record.dir,
            env=env,
            allow_failure=True,
            timeout=300,
        )
    return {"cleared": targets}


def set_scheduler(ctx: JobContext, settings: Settings, record: BenchRecord, sites: list[str], enable: bool) -> dict[str, Any]:
    env = build_env(settings, record)
    action = "enable-scheduler" if enable else "disable-scheduler"
    for site in sites:
        ctx.step(f"{'Enabling' if enable else 'Disabling'} scheduler for {site}")
        ctx.command(
            bench_argv(settings, record, "--site", site, action),
            cwd=record.dir,
            env=env,
            timeout=300,
        )
    return {"scheduler": "enabled" if enable else "disabled", "sites": sites}


def build_assets(ctx: JobContext, settings: Settings, record: BenchRecord, app: str = "") -> dict[str, Any]:
    env = build_env(settings, record)
    argv = ["build"]
    if app:
        argv += ["--app", app]
    ctx.step("Building assets" + (f" for {app}" if app else " for all apps"))
    ctx.command(bench_argv(settings, record, *argv), cwd=record.dir, env=env, timeout=settings.command_timeout)
    return {"built": app or "all"}


def uninstall_app(
    ctx: JobContext,
    settings: Settings,
    registry: Registry,
    record: BenchRecord,
    app: str,
    sites: list[str],
    *,
    remove_from_bench: bool,
) -> dict[str, Any]:
    if app == "frappe":
        raise RegistryError("Frappe cannot be uninstalled")
    env = build_env(settings, record)
    bench_dir = Path(record.dir)
    # Accept either the repo directory name or the actual package name.
    package = app
    app_dir = bench_dir / "apps" / app
    if app_dir.is_dir():
        package = _app_package_name(app_dir, app)
    else:
        # Maybe the user passed the package name (or the repo name) but the
        # checkout directory is named differently.
        for child in (bench_dir / "apps").iterdir() if (bench_dir / "apps").is_dir() else []:
            if not child.is_dir():
                continue
            if _app_package_name(child, child.name) == app:
                package = app
                app = child.name
                break
            remote = _checkout_remote(child)
            remote_name = remote.rstrip("/").rsplit("/", 1)[-1]
            if remote_name.endswith(".git"):
                remote_name = remote_name[:-4]
            if remote_name == app:
                package = _app_package_name(child, child.name)
                app = child.name
                break
    for site in sites:
        installed = _site_apps(bench_dir, site)
        target = package if package in installed else (app if app in installed else None)
        if not target:
            ctx.log(f"{package} is not installed on {site}", "warn")
            continue
        ctx.step(f"Uninstalling {target} from {site}")
        ctx.command(
            bench_argv(settings, record, "--site", site, "uninstall-app", target, "--yes"),
            cwd=record.dir,
            env=env,
            timeout=settings.command_timeout,
        )
    if remove_from_bench:
        ctx.step(f"Removing {app} from the bench")
        ctx.command(
            bench_argv(settings, record, "remove-app", app),
            cwd=record.dir,
            env=env,
            timeout=settings.command_timeout,
        )
    _record_after_change(registry, settings, record.key)
    return {"uninstalled": package, "sites": sites}


# ---------------------------------------------------------------------------
# Info helpers
# ---------------------------------------------------------------------------
def site_credentials(settings: Settings, secrets: Secrets, record: BenchRecord) -> dict[str, Any]:
    admin = ""
    try:
        admin = secrets.admin_password(record.key)
    except Exception:  # noqa: BLE001
        pass
    root = ""
    try:
        root = secrets.db_password(record.key)
    except Exception:  # noqa: BLE001
        pass
    sites = []
    for site in record.sites:
        data = {}
        try:
            data = json.loads((Path(record.dir) / "sites" / site.name / "site_config.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        sites.append(
            {
                "name": site.name,
                "url": f"http://{site.name}:{record.web_port}",
                "db_name": data.get("db_name", ""),
                "db_user": data.get("db_user", ""),
                "db_password": data.get("db_password", ""),
            }
        )
    return {
        "admin_user": "Administrator",
        "admin_password": admin,
        "db_host": "127.0.0.1",
        "db_port": record.db_port,
        "db_root_user": "root",
        "db_root_password": root,
        "sites": sites,
    }


def ping_site(settings: Settings, record: BenchRecord, site: str) -> dict[str, Any]:
    if site not in [s.name for s in record.sites]:
        raise RegistryError("Site not found")
    env = build_env(settings, record)
    try:
        proc = _run(
            bench_argv(settings, record, "--site", site, "execute", "frappe.ping"),
            cwd=record.dir,
            env=env,
            timeout=45,
        )
        output = (proc.stdout or proc.stderr or "").strip().splitlines()
        return {"ok": proc.returncode == 0 and "pong" in (output[-1] if output else ""), "output": output[-1] if output else "", "returncode": proc.returncode}
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": "timed out", "returncode": 124}


def disk_usage(settings: Settings, record: BenchRecord) -> dict[str, Any]:
    def du(path: Path) -> int:
        if not path.exists():
            return 0
        try:
            proc = _run(["du", "-sb", str(path)], timeout=25)
            if proc.returncode == 0:
                return int(proc.stdout.split()[0])
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        return 0

    bench = du(Path(record.dir))
    db = du(settings.services_dir / "mariadb" / record.key)
    redis = du(settings.services_dir / "redis" / f"{record.key}-cache") + du(
        settings.services_dir / "redis" / f"{record.key}-queue"
    )
    backups_size = sum(p.stat().st_size for p in (settings.backups_dir / record.key).rglob("*") if p.is_file()) if (settings.backups_dir / record.key).exists() else 0
    usage = shutil.disk_usage(settings.root)
    return {
        "bench": bench,
        "bench_human": _human(bench),
        "database": db,
        "database_human": _human(db),
        "redis": redis,
        "redis_human": _human(redis),
        "backups": backups_size,
        "backups_human": _human(backups_size),
        "disk_free": usage.free,
        "disk_free_human": _human(usage.free),
        "disk_total_human": _human(usage.total),
        "disk_percent": round((usage.used / usage.total) * 100, 1) if usage.total else 0,
    }


def _human(value: int) -> str:
    number = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if number < 1024 or unit == "TB":
            return f"{number:.1f} {unit}" if unit != "B" else f"{int(number)} B"
        number /= 1024
    return f"{value} B"


def bench_logs(settings: Settings, record: BenchRecord) -> list[dict[str, Any]]:
    result = []
    candidates = [
        (Path(record.dir) / "logs", "bench"),
        (settings.logs_dir, "manager"),
        (settings.services_dir / "mariadb" / record.key / "logs", "mariadb"),
        (settings.services_dir / "redis" / f"{record.key}-cache", "redis-cache"),
        (settings.services_dir / "redis" / f"{record.key}-queue", "redis-queue"),
    ]
    for directory, group in candidates:
        try:
            files = sorted(directory.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            continue
        for path in files[:15]:
            try:
                stat = path.stat()
            except OSError:
                continue
            result.append(
                {
                    "name": path.name,
                    "group": group,
                    "path": str(path),
                    "size": stat.st_size,
                    "size_human": _human(stat.st_size),
                    "mtime": datetime.fromtimestamp(stat.st_mtime, timezone.utc).replace(microsecond=0).isoformat(),
                }
            )
    result.sort(key=lambda item: item["mtime"], reverse=True)
    return result


def read_log(settings: Settings, record: BenchRecord, relative: str, lines: int = 250) -> str:
    allowed = [
        (Path(record.dir) / "logs").resolve(),
        settings.logs_dir.resolve(),
        (settings.services_dir / "mariadb" / record.key / "logs").resolve(),
        (settings.services_dir / "redis" / f"{record.key}-cache").resolve(),
        (settings.services_dir / "redis" / f"{record.key}-queue").resolve(),
    ]
    path = Path(relative)
    if not path.is_absolute():
        path = settings.logs_dir / path
    resolved = path.resolve()
    if not any(base == resolved.parent or base in resolved.parents for base in allowed):
        raise RegistryError("Log path is not allowed")
    if not resolved.is_file():
        raise RegistryError("Log file not found")
    try:
        content = resolved.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise RegistryError(f"Cannot read log: {exc}") from exc
    return "\n".join(content[-max(1, min(lines, 5000)):]) + "\n"
