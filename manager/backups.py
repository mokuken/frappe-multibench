"""Backup and restore helpers built on `bench backup` / `bench restore`."""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import Settings
from .registry import BenchRecord
from .runner import JobContext
from .secrets import Secrets
from .services import bench_argv, build_env, stack_status, start_stack, stop_stack

SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_.@+-]{1,120}$")

# Frappe 11/12 do not expose --backup-path / --db-root-username; they write
# backups into sites/<site>/private/backups and use the mariadb-root-* flags.
LEGACY_BACKUP_MAJORS = ("11", "12")


def _major(record: BenchRecord) -> str:
    return record.frappe_version.split(".", 1)[0] if record.frappe_version else ""


def _legacy_backup_dir(record: BenchRecord, site: str) -> Path:
    return Path(record.dir) / "sites" / site / "private" / "backups"


class BackupError(RuntimeError):
    pass


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def safe_id(value: str) -> str:
    if not SAFE_ID_RE.match(value) or value in (".", ".."):
        raise BackupError("Invalid backup identifier")
    return value


def _classify(files: list[Path]) -> dict[str, str]:
    classified = {"database": "", "public_files": "", "private_files": "", "site_config": ""}
    for path in files:
        name = path.name.lower()
        if name.endswith("site_config_backup.json") or name.endswith("site-config-backup.json"):
            classified["site_config"] = str(path)
        elif "private" in name and (name.endswith(".tar") or name.endswith(".tar.gz") or name.endswith(".tgz")):
            classified["private_files"] = str(path)
        elif name.endswith("-files.tar") or name.endswith("-files.tar.gz") or name.endswith("-files.tgz"):
            classified["public_files"] = str(path)
        elif name.endswith(".sql.gz") or name.endswith(".sql") or name.endswith(".sql.bz2"):
            classified["database"] = str(path)
    return classified


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{size} B"


def _meta_from_dir(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    data["id"] = path.name
    data["path"] = str(path)
    data.setdefault("files", [])
    total = 0
    for item in data["files"]:
        p = path / item.get("name", "")
        if p.is_file():
            item["size"] = p.stat().st_size
            item["size_human"] = _human_size(item["size"])
            total += item["size"]
    data["size"] = total
    data["size_human"] = _human_size(total)
    return data


def list_backups(settings: Settings, key: str) -> list[dict[str, Any]]:
    dest = settings.backups_dir / key
    try:
        dirs = [p for p in dest.iterdir() if p.is_dir()]
    except OSError:
        return []
    result = []
    for path in dirs:
        meta = _meta_from_dir(path)
        if meta:
            result.append(meta)
    result.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return result


def find_backup(settings: Settings, key: str, backup_id: str) -> tuple[Path, dict[str, Any]]:
    safe_id(backup_id)
    path = settings.backups_dir / key / backup_id
    if not path.is_dir():
        raise BackupError("Backup not found")
    meta = _meta_from_dir(path)
    if not meta:
        raise BackupError("Backup metadata is missing or damaged")
    return path, meta


def delete_backup(settings: Settings, key: str, backup_id: str) -> None:
    path, _ = find_backup(settings, key, backup_id)
    resolved = path.resolve()
    base = (settings.backups_dir / key).resolve()
    if base not in resolved.parents:
        raise BackupError("Refusing to delete outside the backup directory")
    shutil.rmtree(resolved)


def create_backup(
    ctx: JobContext,
    settings: Settings,
    record: BenchRecord,
    site: str,
    *,
    with_files: bool = True,
    label: str = "",
) -> dict[str, Any]:
    if not site:
        raise BackupError("A site is required")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_id = f"{site}__{stamp}"
    dest = settings.backups_dir / record.key / backup_id
    suffix = 1
    while dest.exists():
        suffix += 1
        dest = settings.backups_dir / record.key / f"{backup_id}-{suffix}"
    backup_id = dest.name
    dest.mkdir(parents=True, exist_ok=False)
    os.chmod(dest, 0o700)
    ctx.step(f"Backing up {site} on {record.key}-bench" + (" (database + files)" if with_files else " (database)"))
    legacy = _major(record) in LEGACY_BACKUP_MAJORS
    args = ["--site", site, "backup"]
    if not legacy:
        args += ["--backup-path", str(dest)]
    if with_files:
        args.append("--with-files")
    if legacy:
        # Frappe 11/12 always write into sites/<site>/private/backups and their
        # backup code does not create that directory, so make it first and move
        # the resulting files into the manager's backup store.
        site_backup_dir = _legacy_backup_dir(record, site)
        site_backup_dir.mkdir(parents=True, exist_ok=True)
        before = {p.name for p in site_backup_dir.iterdir() if p.is_file()}
        ctx.command(
            bench_argv(settings, record, *args),
            cwd=record.dir,
            env=build_env(settings, record),
            label=f"bench {label}backup {'--with-files ' if with_files else ''}(legacy site backup dir)",
            timeout=settings.command_timeout,
        )
        produced = [p for p in site_backup_dir.iterdir() if p.is_file() and p.name not in before]
        for path in produced:
            shutil.move(str(path), str(dest / path.name))
    else:
        ctx.command(
            bench_argv(settings, record, *args),
            cwd=record.dir,
            env=build_env(settings, record),
            label=f"bench {label}backup {'--with-files ' if with_files else ''}--backup-path {dest}",
            timeout=settings.command_timeout,
        )
    files = sorted(p for p in dest.iterdir() if p.is_file())
    if not files:
        raise BackupError("bench backup finished but produced no files")
    classified = _classify(files)
    if not classified["database"]:
        raise BackupError("No database backup was produced")
    meta = {
        "id": backup_id,
        "bench": record.key,
        "site": site,
        "created_at": utcnow(),
        "with_files": with_files,
        "files": [{"name": p.name, "size": p.stat().st_size} for p in files],
        "database": Path(classified["database"]).name,
        "public_files": Path(classified["public_files"]).name if classified["public_files"] else "",
        "private_files": Path(classified["private_files"]).name if classified["private_files"] else "",
        "site_config": Path(classified["site_config"]).name if classified["site_config"] else "",
    }
    (dest / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    ctx.log(f"backup stored in {dest}", "ok")
    return meta


def create_backups_all_sites(
    ctx: JobContext,
    settings: Settings,
    record: BenchRecord,
    *,
    with_files: bool = True,
) -> list[dict[str, Any]]:
    sites = [site.name for site in record.sites]
    if not sites:
        raise BackupError("This bench has no sites")
    backups = []
    for site in sites:
        backups.append(create_backup(ctx, settings, record, site, with_files=with_files))
    return backups


def resolve_restore_files(
    settings: Settings,
    key: str,
    *,
    backup_id: str = "",
    uploaded_db: str = "",
    uploaded_public: str = "",
    uploaded_private: str = "",
) -> dict[str, str]:
    if backup_id:
        path, meta = find_backup(settings, key, backup_id)
        result = {
            "database": str(path / meta["database"]) if meta.get("database") else "",
            "public_files": str(path / meta["public_files"]) if meta.get("public_files") else "",
            "private_files": str(path / meta["private_files"]) if meta.get("private_files") else "",
            "site": meta.get("site", ""),
        }
    else:
        uploads = settings.uploads_dir.resolve()
        for field, value in (
            ("database", uploaded_db),
            ("public files", uploaded_public),
            ("private files", uploaded_private),
        ):
            if value and uploads not in Path(value).resolve().parents:
                raise BackupError(f"Uploaded {field} must come from the manager upload directory")
        result = {
            "database": uploaded_db,
            "public_files": uploaded_public,
            "private_files": uploaded_private,
            "site": "",
        }
    if not result["database"] or not Path(result["database"]).is_file():
        raise BackupError("A database backup file is required")
    for field in ("public_files", "private_files"):
        if result[field] and not Path(result[field]).is_file():
            raise BackupError(f"Uploaded {field.replace('_', ' ')} file is missing")
    return result


def restore_backup(
    ctx: JobContext,
    settings: Settings,
    record: BenchRecord,
    secrets: Secrets,
    site: str,
    files: dict[str, str],
    *,
    migrate_after: bool = True,
) -> dict[str, Any]:
    if not site:
        raise BackupError("Choose a site to restore into")
    if site not in [s.name for s in record.sites] and site != record.site:
        raise BackupError(f"Site '{site}' does not exist on this bench; create it first")
    was_running = stack_status(settings, record.key, record)["running"]
    stack = stop_stack(settings, record.key)
    if stack.get("stopped"):
        ctx.log("stopped the running bench application stack", "warn")

    pw = secrets.db_password(record.key)
    major = _major(record)
    args = ["--site", site]
    # Frappe 11 only accepts --force on the app group (before the subcommand);
    # v12 accepts it on `restore` itself.
    if major == "11":
        args.append("--force")
    args += ["restore", files["database"]]
    if major in LEGACY_BACKUP_MAJORS:
        args += ["--mariadb-root-username", "root", "--mariadb-root-password", pw]
    else:
        args += ["--db-root-username", "root", "--db-root-password", pw]
    if major != "11":
        args.append("--force")
    if files.get("public_files"):
        args += ["--with-public-files", files["public_files"]]
    if files.get("private_files"):
        args += ["--with-private-files", files["private_files"]]
    ctx.step(f"Restoring database into {site}")
    ctx.command(
        bench_argv(settings, record, *args),
        cwd=record.dir,
        env=build_env(settings, record),
        label=f"bench restore {Path(files['database']).name} -> {site}",
        timeout=settings.command_timeout,
    )

    if migrate_after:
        ctx.step("Running bench migrate after restore")
        ctx.command(
            bench_argv(settings, record, "--site", site, "migrate"),
            cwd=record.dir,
            env=build_env(settings, record),
            timeout=settings.command_timeout,
        )
        ctx.command(
            bench_argv(settings, record, "--site", site, "clear-cache"),
            cwd=record.dir,
            env=build_env(settings, record),
            allow_failure=True,
        )
        ctx.command(
            bench_argv(settings, record, "--site", site, "enable-scheduler"),
            cwd=record.dir,
            env=build_env(settings, record),
            allow_failure=True,
        )
    ctx.log(f"restore into {site} completed", "ok")
    if was_running:
        try:
            start_stack(settings, record)
            ctx.log("restarted the bench application stack", "ok")
        except Exception as exc:  # noqa: BLE001 - restore already succeeded
            ctx.log(f"restore succeeded but the stack did not restart: {exc}", "warn")
    return {"site": site, "restored": True}
