"""FastAPI application for the Frappe Multibench web UI."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets as pysecrets
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.datastructures import UploadFile as StarletteUploadFile

from . import APP_NAME, APP_VERSION, backups, ops, updates
from .config import (
    REPO_URL,
    PresetError,
    Settings,
    all_presets,
    custom_presets,
    delete_custom_preset,
    get_settings,
    save_custom_preset,
)
from .registry import Registry, RegistryError, slugify_key
from .runner import JobManager
from .secrets import Secrets, SecretsError
from .services import (
    PrivilegeError,
    helper_available,
    invalidate_helper_cache,
    restart_stack,
    service_action,
    stack_status,
    start_stack,
    status as bench_status,
    stop_stack,
    tail_file,
)

settings: Settings = get_settings()
settings.ensure_dirs()
registry = Registry(settings)
secrets = Secrets(settings.secrets_file)
jobs = JobManager(settings, secrets)

STATIC_DIR = Path(__file__).resolve().parent / "static"
TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"


def _asset_version() -> str:
    """Fingerprint the static bundle so browsers cannot keep a stale script or stylesheet.

    Computed per render rather than once at import: a stylesheet edited while the
    server runs still gets a fresh URL, and the old one stops being marked immutable.
    """
    digest = hashlib.sha1()
    for path in sorted(STATIC_DIR.rglob("*")):
        if path.is_file():
            stat = path.stat()
            digest.update(path.relative_to(STATIC_DIR).as_posix().encode())
            digest.update(f"{stat.st_mtime_ns}:{stat.st_size}".encode())
    return digest.hexdigest()[:10]

app = FastAPI(title=APP_NAME, version=APP_VERSION, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


@app.on_event("startup")
async def _start_update_watcher() -> None:
    """Probe GitHub once per process, then every few hours (daemon thread)."""
    updates.start_background_check(settings)


# ---------------------------------------------------------------------------
# Presentation helpers
# ---------------------------------------------------------------------------
def _roles() -> list[dict[str, str]]:
    return [
        {"key": "db", "label": "MariaDB", "icon": "database"},
        {"key": "cache", "label": "Redis cache", "icon": "bolt"},
        {"key": "queue", "label": "Redis queue", "icon": "queue"},
    ]


def _bench_view(record, *, include_status: bool = True) -> dict[str, Any]:
    data = record.to_dict()
    data["status"] = bench_status(settings, record) if include_status else {}
    data["preset_data"] = all_presets(settings).get(record.preset, {})
    data["site_count"] = len(record.sites)
    data["app_count"] = len(record.apps)
    return data


def _dashboard_context(request: Request) -> dict[str, Any]:
    records = registry.all(force=True)
    benches = [_bench_view(record) for record in records]
    helper_ok, helper_detail = helper_available(settings)
    running = sum(1 for bench in benches if bench["status"].get("stack", {}).get("running"))
    healthy = sum(1 for bench in benches if bench["status"].get("services_ok"))
    sites = sum(bench["site_count"] for bench in benches)
    return {
        "request": request,
        "page": "dashboard",
        "benches": benches,
        "summary": {
            "benches": len(benches),
            "sites": sites,
            "running": running,
            "healthy": healthy,
            "apps": len(sorted({app for b in benches for app in b["apps"]})),
        },
        "jobs": jobs.list(4),
        "helper_ok": helper_ok,
        "helper_detail": helper_detail,
    }


def _human_bytes(value: int) -> str:
    number = float(max(0, value))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if number < 1024 or unit == "TB":
            return f"{number:.1f} {unit}" if unit != "B" else f"{int(number)} B"
        number /= 1024
    return f"{value} B"


def _bench_health(bench: dict[str, Any]) -> dict[str, Any]:
    """Turn one bench status into the labelled probes the Health page draws."""
    st = bench["status"]
    ports = bench.get("ports", {})
    units = st.get("units", {})
    stack = st.get("stack", {})

    def unit_probe(role: str, label: str, icon_name: str, ping: bool | None = None) -> dict[str, Any]:
        unit = units.get(role, {})
        detail = f"{unit.get('active', 'unknown')} · {unit.get('enabled', 'unknown')}"
        if ping is not None:
            detail = f"{'PONG' if ping else 'no reply'} · {detail}"
        return {
            "key": role,
            "label": label,
            "icon": icon_name,
            "ok": unit.get("active") == "active" and ping is not False,
            "detail": detail,
            "port": ports.get(role, 0),
        }

    probes = [
        unit_probe("db", "MariaDB", "database"),
        unit_probe("cache", "Redis cache", "bolt", st.get("redis_cache")),
        unit_probe("queue", "Redis queue", "queue", st.get("redis_queue")),
        {
            "key": "db_port",
            "label": "DB port",
            "icon": "link",
            "ok": bool(st.get("db_open")),
            "detail": f"127.0.0.1:{ports.get('db', '—')}",
            "port": ports.get("db", 0),
        },
        {
            "key": "web_port",
            "label": "Web port",
            "icon": "external",
            "ok": bool(st.get("web_open")),
            "detail": f"127.0.0.1:{ports.get('web', '—')}",
            "port": ports.get("web", 0),
        },
        {
            "key": "socketio_port",
            "label": "Socket.IO",
            "icon": "activity",
            "ok": bool(st.get("socketio_open")),
            "detail": f"127.0.0.1:{ports.get('socketio', '—')}",
            "port": ports.get("socketio", 0),
        },
        {
            "key": "stack",
            "label": "App stack",
            "icon": "play",
            "ok": bool(stack.get("running")),
            "detail": f"pid {stack.get('pid')}" if stack.get("running") else "not running",
            "port": 0,
        },
    ]
    passed = sum(1 for probe in probes if probe["ok"])
    stack_running = bool(stack.get("running"))
    if not st.get("services_ok"):
        state, state_label = "bad", "services down"
    elif stack_running and st.get("web_open"):
        state, state_label = "ok", "serving"
    elif stack_running:
        state, state_label = "warn", "web down"
    else:
        state, state_label = "idle", "stack stopped"
    return {
        "probes": probes,
        "passed": passed,
        "total": len(probes),
        "state": state,
        "state_label": state_label,
    }


def _health_context(request: Request) -> dict[str, Any]:
    records = registry.all(force=True)
    benches = [_bench_view(record) for record in records]
    for bench in benches:
        bench["health"] = _bench_health(bench)
    helper_ok, helper_detail = helper_available(settings)

    runtimes = (
        sorted(path.name for path in settings.mariadb_runtime.iterdir() if path.is_dir())
        if settings.mariadb_runtime.exists()
        else []
    )
    disk: dict[str, Any] | None = None
    try:
        usage = shutil.disk_usage(settings.root)
        disk = {
            "free_human": _human_bytes(usage.free),
            "total_human": _human_bytes(usage.total),
            "percent": round((usage.used / usage.total) * 100, 1) if usage.total else 0,
        }
    except OSError:
        disk = None

    def check(label: str, state: str, detail: str) -> dict[str, Any]:
        return {
            "label": label,
            "state": state,
            "verdict": {"ok": "pass", "warn": "warn", "bad": "fail", "idle": "idle"}[state],
            "detail": detail,
        }

    checks = [
        check("Manager process", "ok", f"v{APP_VERSION} · serving this page"),
        check(
            "Root helper",
            "ok" if helper_ok else "warn",
            helper_detail if helper_ok else f"{helper_detail} · view-only until installed",
        ),
        check(
            "Bench CLI",
            "ok" if settings.bench_cli.exists() else "bad",
            str(settings.bench_cli)
            if settings.bench_cli.exists()
            else f"not installed at {settings.bench_cli} · run ./setup.sh",
        ),
        check(
            "MariaDB runtimes",
            "ok" if runtimes else ("warn" if benches else "idle"),
            ", ".join(runtimes) if runtimes else f"none under {settings.mariadb_runtime}",
        ),
        check(
            "Secrets store",
            "ok" if settings.secrets_file.exists() else "idle",
            str(settings.secrets_file)
            + ("" if settings.secrets_file.exists() else " · created with the first bench"),
        ),
        check(
            "Manager manifest",
            "ok" if settings.state_file.exists() else "idle",
            str(settings.state_file)
            + ("" if settings.state_file.exists() else " · written with the first bench"),
        ),
    ]
    if disk is not None:
        percent = disk["percent"]
        checks.append(
            check(
                "Disk space",
                "ok" if percent < 85 else ("warn" if percent < 95 else "bad"),
                f"{disk['free_human']} free of {disk['total_human']} · {percent}% used",
            )
        )

    healthy = sum(1 for bench in benches if bench["status"].get("services_ok"))
    running = sum(1 for bench in benches if bench["status"].get("stack", {}).get("running"))
    web_open = sum(1 for bench in benches if bench["status"].get("web_open"))
    passed_checks = sum(1 for item in checks if item["state"] == "ok")
    warn_checks = sum(1 for item in checks if item["state"] == "warn")
    bad_checks = sum(1 for item in checks if item["state"] == "bad")
    idle_checks = sum(1 for item in checks if item["state"] == "idle")

    return {
        "request": request,
        "page": "health",
        "benches": benches,
        "summary": {
            "benches": len(benches),
            "healthy": healthy,
            "running": running,
            "web_open": web_open,
        },
        "checks": checks,
        "checks_passed": passed_checks,
        "checks_warn": warn_checks,
        "checks_bad": bad_checks,
        "checks_idle": idle_checks,
        "checks_total": len(checks),
        "runtimes": runtimes,
        "disk": disk,
        "helper_ok": helper_ok,
        "helper_detail": helper_detail,
    }


def _render(request: Request, template: str, context: dict[str, Any], status_code: int = 200) -> HTMLResponse:
    base = {
        "request": request,
        "app_name": APP_NAME,
        "app_version": APP_VERSION,
        "asset_v": _asset_version(),
        "now": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "helper_ok": helper_available(settings)[0],
        "helper_detail": helper_available(settings)[1],
        "recent_jobs": jobs.list(6),
        "settings": settings,
        "repo_url": REPO_URL,
        "update": updates.cached(settings),
    }
    base.update(context)
    return templates.TemplateResponse(request, template, base, status_code=status_code)


def _require_bench(key: str):
    record = registry.get(key)
    if not record:
        raise HTTPException(status_code=404, detail=f"Unknown bench: {key}")
    return record


def _json_error(exc: Exception, status_code: int = 400) -> JSONResponse:
    payload: dict[str, Any] = {"ok": False, "error": str(exc)}
    code = getattr(exc, "code", "")
    if isinstance(code, str) and code:
        payload["code"] = code
    return JSONResponse(status_code=status_code, content=payload)


def _submit(kind: str, title: str, fn, *, bench: str = "", params: dict[str, Any] | None = None) -> JSONResponse:
    job = jobs.submit(kind, title, fn, bench=bench, params=params)
    return JSONResponse({"ok": True, "job": job.to_dict()})


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        data = {}
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Expected a JSON object")
    return data


# ---------------------------------------------------------------------------
# Security middleware
# ---------------------------------------------------------------------------
@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path
    if settings.password and path not in ("/healthz",):
        header = request.headers.get("authorization", "")
        authorized = False
        if header.lower().startswith("basic "):
            try:
                raw = base64.b64decode(header.split(" ", 1)[1]).decode("utf-8")
                user, _, password = raw.partition(":")
                authorized = hmac.compare_digest(user, settings.auth_user) and hmac.compare_digest(
                    password, settings.password
                )
            except Exception:  # noqa: BLE001
                authorized = False
        if not authorized:
            return JSONResponse(
                {"ok": False, "error": "Authentication required"},
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="Frappe Multibench"'},
            )
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("origin")
        referer = request.headers.get("referer")
        allowed = {request.headers.get("host", ""), request.url.netloc}
        if origin:
            host = origin.split("://", 1)[-1].split("/", 1)[0]
            if host not in allowed:
                return JSONResponse({"ok": False, "error": "Cross-origin request blocked"}, status_code=403)
        elif referer:
            host = referer.split("://", 1)[-1].split("/", 1)[0]
            if host not in allowed:
                return JSONResponse({"ok": False, "error": "Cross-origin request blocked"}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    elif path.startswith("/static/fonts/"):
        # Bundled fonts never change in place, so keep them out of the
        # revalidation path. With font-display: optional a revalidated font is
        # often too late for first paint, which is what made type resize on
        # every reload. Rename a font file if its contents ever change.
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif path.startswith("/static/"):
        # Versioned URLs are immutable; anything else must revalidate so a new
        # deploy is never served a stale stylesheet or script.
        if request.query_params.get("v") == _asset_version():
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers.setdefault("Cache-Control", "no-cache")
    return response


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return _render(request, "dashboard.html", _dashboard_context(request))


@app.get("/benches/new", response_class=HTMLResponse)
async def new_bench_page(request: Request):
    ports = registry.allocate_ports()
    presets = all_presets(settings)
    requested = request.query_params.get("preset", "")
    default_preset = (
        requested
        if requested in presets
        else "v15" if "v15" in presets else next(iter(presets), "")
    )
    return _render(
        request,
        "new_bench.html",
        {
            "page": "new",
            "presets": presets,
            "default_preset": default_preset,
            "suggested_ports": ports,
            "suggested_key": "",
        },
    )


@app.get("/benches/{key}", response_class=HTMLResponse)
async def bench_page(request: Request, key: str):
    record = _require_bench(key)
    helper_ok, helper_detail = helper_available(settings)
    return _render(
        request,
        "bench.html",
        {
            "page": "bench",
            "bench": _bench_view(record),
            "record": record,
            "backups": backups.list_backups(settings, key),
            "logs": ops.bench_logs(settings, record),
            "usage": ops.disk_usage(settings, record),
            "preset": all_presets(settings).get(record.preset, {}),
            "helper_detail": helper_detail,
            "helper_ok": helper_ok,
            "roles": _roles(),
        },
    )


@app.get("/jobs", response_class=HTMLResponse)
async def jobs_page(request: Request):
    return _render(request, "jobs.html", {"page": "jobs", "jobs": jobs.list(80)})


@app.get("/jobs/{job_id}", response_class=HTMLResponse)
async def job_page(request: Request, job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return _render(
        request,
        "job.html",
        {"page": "jobs", "job": job, "log": jobs.tail(job_id, 1500)},
    )


@app.get("/presets", response_class=HTMLResponse)
async def presets_page(request: Request):
    presets = all_presets(settings)
    return _render(
        request,
        "presets.html",
        {
            "page": "presets",
            "verified_presets": {
                key: value for key, value in presets.items() if not value.get("custom")
            },
            "custom_presets": custom_presets(settings),
        },
    )


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    helper_ok, helper_detail = helper_available(settings)
    versions = {
        "mariadb": sorted(p.name for p in settings.mariadb_runtime.iterdir() if p.is_dir())
        if settings.mariadb_runtime.exists()
        else [],
        "node": sorted(
            p.parent.name.lstrip("v")
            for p in settings.nvm_dir.glob("versions/node/*/bin")
            if p.is_dir()
        )
        if settings.nvm_dir.exists()
        else [],
        "python": sorted(
            p.name.replace("cpython-", "").split("-linux")[0]
            for p in (settings.home / ".local" / "share" / "uv" / "python").glob("cpython-*")
            if p.is_dir()
        )
        if (settings.home / ".local" / "share" / "uv" / "python").exists()
        else [],
    }
    return _render(
        request,
        "settings.html",
        {
            "page": "settings",
            "helper_ok": helper_ok,
            "helper_detail": helper_detail,
            "versions": versions,
        },
    )


@app.get("/health", response_class=HTMLResponse)
async def health_page(request: Request):
    return _render(request, "health.html", _health_context(request))


@app.get("/healthz")
async def healthz():
    return {"ok": True, "app": APP_NAME, "version": APP_VERSION}


# ---------------------------------------------------------------------------
# Updates (public GitHub checkout)
# ---------------------------------------------------------------------------
@app.get("/api/update")
def api_update():
    return {"ok": True, "update": updates.cached(settings) or updates.check(settings)}


@app.post("/api/update/check")
def api_update_check():
    return {"ok": True, "update": updates.check(settings, force=True)}


@app.post("/api/update/apply")
def api_update_apply():
    state = updates.cached(settings) or updates.check(settings)
    if not state.get("can_apply"):
        return _json_error(
            RuntimeError(state.get("apply_blocked") or "No update is available to apply"),
            409,
        )
    remote = state.get("remote") or {}

    def fn(ctx):
        return updates.apply_update(settings, ctx)

    return _submit(
        "update",
        f"Update Multibench to {remote.get('short') or 'latest'}",
        fn,
        params={"from": (state.get("local") or {}).get("short", ""), "to": remote.get("short", "")},
    )


# ---------------------------------------------------------------------------
# Status APIs
# ---------------------------------------------------------------------------
@app.get("/api/status")
async def api_status():
    records = registry.all(force=True)
    data = [_bench_view(record) for record in records]
    return {
        "ok": True,
        "benches": data,
        "summary": {
            "benches": len(records),
            "sites": sum(len(r.sites) for r in records),
            "running": sum(1 for b in data if b["status"].get("stack", {}).get("running")),
            "healthy": sum(1 for b in data if b["status"].get("services_ok")),
        },
    }


@app.get("/api/benches")
async def api_benches():
    return {"ok": True, "benches": [b.to_dict() for b in registry.all(force=True)]}


# ---------------------------------------------------------------------------
# Build matrices (verified presets + user-defined)
# ---------------------------------------------------------------------------
@app.get("/api/presets")
async def api_presets():
    return {"ok": True, "presets": all_presets(settings), "custom": custom_presets(settings)}


@app.post("/api/presets")
async def api_create_preset(request: Request):
    data = await _json_body(request)
    try:
        key, preset = save_custom_preset(settings, data)
    except PresetError as exc:
        return _json_error(exc)
    return {"ok": True, "key": key, "preset": preset}


@app.post("/api/presets/{key}/delete")
async def api_delete_preset(key: str):
    try:
        delete_custom_preset(settings, key)
    except PresetError as exc:
        return _json_error(exc, 404)
    return {"ok": True, "deleted": key}


@app.post("/api/helper/check")
async def api_helper_check():
    invalidate_helper_cache()
    ok, detail = helper_available(settings, force=True)
    return {"ok": ok, "detail": detail}


# ---------------------------------------------------------------------------
# Create / delete
# ---------------------------------------------------------------------------
@app.post("/api/benches")
async def api_create_bench(request: Request):
    try:
        data = await _json_body(request)
        req = ops.parse_create_request(registry, data)
    except (RegistryError, SecretsError) as exc:
        return _json_error(exc)
    params = {
        "key": req.key,
        "site": req.site,
        "preset": req.preset,
        "frappe_ref": req.frappe_ref,
        "python": req.python,
        "node": req.node,
        "mariadb": req.mariadb,
        "ports": req.ports,
        "apps": [spec.label for spec in req.apps],
    }
    return _submit(
        "create",
        f"Create {req.key}-bench ({all_presets(settings).get(req.preset, {}).get('label', req.preset)})",
        lambda ctx: ops.create_bench(ctx, settings, registry, secrets, req),
        bench=req.key,
        params=params,
    )


@app.post("/api/benches/{key}/delete")
async def api_delete_bench(request: Request, key: str):
    record = _require_bench(key)
    data = await _json_body(request)
    confirm = str(data.get("confirm") or "")
    make_backup = bool(data.get("make_backup", True))
    purge_backups = bool(data.get("purge_backups", False))
    return _submit(
        "delete",
        f"Delete {key}-bench",
        lambda ctx: ops.delete_bench(
            ctx,
            settings,
            registry,
            secrets,
            record,
            confirm=confirm,
            make_backup=make_backup,
            purge_backups=purge_backups,
        ),
        bench=key,
        params={"confirm": confirm, "make_backup": make_backup, "purge_backups": purge_backups},
    )


# ---------------------------------------------------------------------------
# Service + stack control
# ---------------------------------------------------------------------------
@app.post("/api/benches/{key}/services/{action}")
async def api_services(request: Request, key: str, action: str):
    record = _require_bench(key)
    if action not in ("start", "stop", "restart"):
        raise HTTPException(status_code=400, detail="Invalid service action")
    try:
        service_action(settings, key, action)
    except PrivilegeError as exc:
        return _json_error(exc, 403)
    except Exception as exc:  # noqa: BLE001
        return _json_error(exc, 500)
    return {"ok": True, "action": action, "status": bench_status(settings, record)}


@app.post("/api/benches/{key}/stack/{action}")
async def api_stack(request: Request, key: str, action: str):
    record = _require_bench(key)
    try:
        if action == "start":
            result = start_stack(settings, record)
        elif action == "stop":
            result = stop_stack(settings, key)
        elif action == "restart":
            result = restart_stack(settings, record)
        else:
            raise HTTPException(status_code=400, detail="Invalid stack action")
    except PrivilegeError as exc:
        return _json_error(exc, 403)
    except Exception as exc:  # noqa: BLE001
        return _json_error(exc, 500)
    return {"ok": True, "action": action, "result": result, "status": bench_status(settings, record)}


@app.get("/api/benches/{key}/stack/log")
async def api_stack_log(key: str, lines: int = 250):
    _require_bench(key)
    path = settings.logs_dir / f"{key}-stack.log"
    return {"ok": True, "log": tail_file(path, lines)}


# ---------------------------------------------------------------------------
# Maintenance
# ---------------------------------------------------------------------------
@app.post("/api/benches/{key}/migrate")
async def api_migrate(request: Request, key: str):
    record = _require_bench(key)
    data = await _json_body(request)
    sites = data.get("sites") or [s.name for s in record.sites]
    if not isinstance(sites, list):
        return _json_error(RegistryError("sites must be a list"))
    return _submit(
        "migrate",
        f"Migrate {key}-bench",
        lambda ctx: ops.migrate(ctx, settings, record, [str(s) for s in sites]),
        bench=key,
    )


@app.post("/api/benches/{key}/clear-cache")
async def api_clear_cache(request: Request, key: str):
    record = _require_bench(key)
    data = await _json_body(request)
    sites = data.get("sites") or [s.name for s in record.sites]
    return _submit(
        "clear-cache",
        f"Clear cache on {key}-bench",
        lambda ctx: ops.clear_cache(ctx, settings, record, [str(s) for s in sites]),
        bench=key,
    )


@app.post("/api/benches/{key}/scheduler")
async def api_scheduler(request: Request, key: str):
    record = _require_bench(key)
    data = await _json_body(request)
    enable = bool(data.get("enable", True))
    sites = data.get("sites") or [s.name for s in record.sites]
    return _submit(
        "scheduler",
        f"{'Enable' if enable else 'Disable'} scheduler on {key}-bench",
        lambda ctx: ops.set_scheduler(ctx, settings, record, [str(s) for s in sites], enable),
        bench=key,
    )


@app.post("/api/benches/{key}/build")
async def api_build(request: Request, key: str):
    record = _require_bench(key)
    data = await _json_body(request)
    app = str(data.get("app") or "")
    return _submit(
        "build",
        f"Build assets on {key}-bench" + (f" ({app})" if app else ""),
        lambda ctx: ops.build_assets(ctx, settings, record, app),
        bench=key,
    )


@app.post("/api/benches/{key}/ping")
async def api_ping(request: Request, key: str):
    record = _require_bench(key)
    data = await _json_body(request)
    site = str(data.get("site") or record.site)
    try:
        result = ops.ping_site(settings, record, site)
    except RegistryError as exc:
        return _json_error(exc)
    return {"ok": result["ok"], "result": result}


@app.get("/api/benches/{key}/credentials")
async def api_credentials(key: str):
    record = _require_bench(key)
    return {"ok": True, "credentials": ops.site_credentials(settings, secrets, record)}


# ---------------------------------------------------------------------------
# Sites
# ---------------------------------------------------------------------------
@app.post("/api/benches/{key}/sites")
async def api_create_site(request: Request, key: str):
    record = _require_bench(key)
    data = await _json_body(request)
    site = str(data.get("site") or "").strip().lower()
    set_default = bool(data.get("set_default", False))
    return _submit(
        "site",
        f"Create site {site} on {key}-bench",
        lambda ctx: ops.create_site(ctx, settings, registry, secrets, record, site, set_default=set_default),
        bench=key,
        params={"site": site},
    )


@app.post("/api/benches/{key}/sites/{site}/drop")
async def api_drop_site(request: Request, key: str, site: str):
    record = _require_bench(key)
    data = await _json_body(request)
    confirm = str(data.get("confirm") or "")
    return _submit(
        "site-drop",
        f"Drop site {site}",
        lambda ctx: ops.drop_site(
            ctx, settings, registry, secrets, record, site, confirm=confirm, no_backup=bool(data.get("no_backup"))
        ),
        bench=key,
    )


# ---------------------------------------------------------------------------
# Apps
# ---------------------------------------------------------------------------
@app.post("/api/apps/verify")
def api_verify_app(data: dict[str, Any]):
    try:
        spec = ops.parse_app_item(data)
        if not spec:
            return _json_error(RegistryError("Enter an app name or a Git URL"))
        username, token = ops.resolve_app_credentials(secrets, spec)
        result = ops.verify_app(spec.name, spec.ref, spec.url, username, token)
    except RegistryError as exc:
        return _json_error(exc)
    return {"ok": True, **result}


@app.post("/api/benches/{key}/apps/install")
async def api_install_apps(request: Request, key: str):
    record = _require_bench(key)
    data = await _json_body(request)
    raw_apps = data.get("apps")
    if isinstance(raw_apps, str):
        raw_apps = [p for p in raw_apps.replace(",", " ").split() if p]
    if not isinstance(raw_apps, list) or not raw_apps:
        return _json_error(RegistryError("Select at least one app"))
    try:
        specs = [spec for item in raw_apps if (spec := ops.parse_app_item(item))]
    except RegistryError as exc:
        return _json_error(exc)
    deduped: dict[tuple[str, str, str], Any] = {}
    for spec in specs:
        deduped[(spec.name, spec.ref, spec.url)] = spec
    final = [spec for spec in deduped.values() if spec.name != "frappe"]
    if not final:
        return _json_error(RegistryError("Select at least one app"))
    sites = data.get("sites") or [record.site]
    if not isinstance(sites, list):
        return _json_error(RegistryError("sites must be a list"))
    return _submit(
        "install-app",
        f"Install {', '.join(spec.label for spec in final)} on {key}-bench",
        lambda ctx: ops.install_apps(ctx, settings, registry, secrets, record, final, [str(s) for s in sites]),
        bench=key,
        params={"apps": [spec.name for spec in final], "sites": sites},
    )


@app.post("/api/benches/{key}/apps/{app}/uninstall")
async def api_uninstall_app(request: Request, key: str, app: str):
    record = _require_bench(key)
    data = await _json_body(request)
    sites = data.get("sites") or [s.name for s in record.sites]
    remove = bool(data.get("remove_from_bench", False))
    return _submit(
        "uninstall-app",
        f"Uninstall {app} from {key}-bench",
        lambda ctx: ops.uninstall_app(ctx, settings, registry, record, app, [str(s) for s in sites], remove_from_bench=remove),
        bench=key,
    )


# ---------------------------------------------------------------------------
# Backups
# ---------------------------------------------------------------------------
@app.get("/api/benches/{key}/backups")
async def api_backups(key: str):
    _require_bench(key)
    return {"ok": True, "backups": backups.list_backups(settings, key)}


@app.post("/api/benches/{key}/backups")
async def api_create_backup(request: Request, key: str):
    record = _require_bench(key)
    data = await _json_body(request)
    sites = data.get("sites")
    with_files = bool(data.get("with_files", True))
    if sites:
        site_list = [str(s) for s in sites]
        if any(s not in [x.name for x in record.sites] for s in site_list):
            return _json_error(RegistryError("Unknown site in backup request"))

        def fn(ctx):
            result = []
            for site in site_list:
                result.append(backups.create_backup(ctx, settings, record, site, with_files=with_files))
            return {"backups": result}

        title = f"Back up {', '.join(site_list)} on {key}-bench"
    else:
        fn = lambda ctx: {"backups": backups.create_backups_all_sites(ctx, settings, record, with_files=with_files)}
        title = f"Back up all sites on {key}-bench"
    return _submit("backup", title, fn, bench=key, params={"sites": sites or [], "with_files": with_files})


@app.post("/api/benches/{key}/backups/{backup_id}/delete")
async def api_delete_backup(key: str, backup_id: str):
    _require_bench(key)
    try:
        backups.delete_backup(settings, key, backup_id)
    except backups.BackupError as exc:
        return _json_error(exc)
    return {"ok": True, "deleted": backup_id}


@app.get("/api/benches/{key}/backups/{backup_id}/download/{name}")
async def api_download_backup(key: str, backup_id: str, name: str):
    _require_bench(key)
    try:
        path, meta = backups.find_backup(settings, key, backup_id)
    except backups.BackupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    safe_name = Path(name).name
    if safe_name != name or safe_name not in {item["name"] for item in meta.get("files", [])}:
        raise HTTPException(status_code=404, detail="File not found")
    target = (path / safe_name).resolve()
    if path.resolve() not in target.parents:
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target, filename=safe_name, media_type="application/octet-stream")


@app.post("/api/benches/{key}/restore")
async def api_restore(request: Request, key: str):
    record = _require_bench(key)
    content_type = request.headers.get("content-type", "")
    backup_id = ""
    site = ""
    uploaded: dict[str, str] = {}
    upload_tokens: list[Path] = []
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        site = str(form.get("site") or "")
        backup_id = str(form.get("backup_id") or "")
        mapping = {
            "database": "database",
            "public_files": "public_files",
            "private_files": "private_files",
        }
        _cleanup_uploads(settings, force=False)
        for field, target in mapping.items():
            item = form.get(field)
            if isinstance(item, StarletteUploadFile) and item.filename:
                path = await _save_upload(item, field)
                uploaded[target] = str(path)
                upload_tokens.append(path)
    else:
        data = await _json_body(request)
        site = str(data.get("site") or "")
        backup_id = str(data.get("backup_id") or "")
        uploaded = {
            "database": str(data.get("database") or ""),
            "public_files": str(data.get("public_files") or ""),
            "private_files": str(data.get("private_files") or ""),
        }
    try:
        files = backups.resolve_restore_files(
            settings,
            key,
            backup_id=backup_id,
            uploaded_db=uploaded.get("database", ""),
            uploaded_public=uploaded.get("public_files", ""),
            uploaded_private=uploaded.get("private_files", ""),
        )
    except backups.BackupError as exc:
        return _json_error(exc)
    target_site = site or files.get("site") or record.site
    return _submit(
        "restore",
        f"Restore {target_site} on {key}-bench",
        lambda ctx: backups.restore_backup(ctx, settings, record, secrets, target_site, files),
        bench=key,
        params={"site": target_site, "backup_id": backup_id, "uploaded": [p.name for p in upload_tokens]},
    )


def _cleanup_uploads(settings: Settings, force: bool = False) -> None:
    cutoff = datetime.now(timezone.utc).timestamp() - (0 if force else 86400)
    try:
        entries = list(settings.uploads_dir.iterdir())
    except OSError:
        return
    for entry in entries:
        try:
            if entry.is_file() and entry.stat().st_mtime < cutoff:
                entry.unlink()
        except OSError:
            pass


async def _save_upload(upload: StarletteUploadFile, field: str) -> Path:
    original = Path(upload.filename or field).name
    if not original or original.startswith("."):
        raise HTTPException(status_code=400, detail="Invalid upload filename")
    allowed = (".sql", ".gz", ".tar", ".tgz", ".bz2", ".json")
    if not original.lower().endswith(allowed):
        raise HTTPException(status_code=400, detail="Unsupported backup file type")
    token = pysecrets.token_hex(6)
    target = settings.uploads_dir / f"{token}-{original}"
    limit = settings.max_upload_mb * 1024 * 1024
    written = 0
    try:
        with target.open("wb") as fh:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > limit:
                    raise HTTPException(status_code=413, detail=f"Upload exceeds {settings.max_upload_mb} MB")
                fh.write(chunk)
    except Exception:
        try:
            target.unlink()
        except OSError:
            pass
        raise
    os.chmod(target, 0o600)
    return target


# ---------------------------------------------------------------------------
# Logs + jobs
# ---------------------------------------------------------------------------
@app.get("/api/benches/{key}/logs")
async def api_logs(key: str):
    record = _require_bench(key)
    return {"ok": True, "logs": ops.bench_logs(settings, record)}


@app.get("/api/benches/{key}/logs/read")
async def api_read_log(key: str, path: str, lines: int = 250):
    record = _require_bench(key)
    try:
        text = ops.read_log(settings, record, path, lines)
    except RegistryError as exc:
        return _json_error(exc)
    return {"ok": True, "log": text}


@app.get("/api/jobs")
async def api_jobs():
    return {"ok": True, "jobs": [job.to_dict() for job in jobs.list(80)]}


@app.get("/api/jobs/{job_id}")
async def api_job(job_id: str, lines: int = 300):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"ok": True, "job": job.to_dict(), "log": jobs.tail(job_id, lines)}


@app.post("/api/jobs/{job_id}/cancel")
async def api_cancel_job(job_id: str):
    job = jobs.cancel(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"ok": True, "job": job.to_dict()}


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------
@app.exception_handler(RegistryError)
async def registry_error_handler(request: Request, exc: RegistryError):
    return _json_error(exc)


@app.exception_handler(PresetError)
async def preset_error_handler(request: Request, exc: PresetError):
    return _json_error(exc)


@app.exception_handler(SecretsError)
async def secrets_error_handler(request: Request, exc: SecretsError):
    return _json_error(exc)


def create_app() -> FastAPI:
    return app
