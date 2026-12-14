"""Run the Frappe Multibench web UI with `python -m manager`."""

from __future__ import annotations

import argparse
import os
import sys

from .config import APP_NAME, APP_VERSION, get_settings


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m manager",
        description=f"{APP_NAME} {APP_VERSION} — local web control room for Frappe benches.",
    )
    parser.add_argument("--host", help="Bind address (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, help="Bind port (default: 8090).")
    parser.add_argument("--reload", action="store_true", help="Auto-reload on code changes (development).")
    parser.add_argument("--root", help="Frappe install root (default: ~/frappe).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.root:
        os.environ["FM_ROOT"] = os.path.abspath(os.path.expanduser(args.root))
    if args.host:
        os.environ["FM_HOST"] = args.host
    if args.port:
        os.environ["FM_PORT"] = str(args.port)

    settings = get_settings()
    host = args.host or settings.host
    port = args.port or settings.port

    if host not in ("127.0.0.1", "localhost", "::1") and not settings.password:
        print(
            "Refusing to bind a non-loopback address without authentication.\n"
            "Set FM_PASSWORD (and optionally FM_USER) before exposing the manager.",
            file=sys.stderr,
        )
        return 2

    settings.ensure_dirs()

    print(f"{APP_NAME} {APP_VERSION}")
    print(f"  install root : {settings.root}")
    print(f"  manager data : {settings.manager_dir}")
    print(f"  url          : http://{host}:{port}")
    if settings.password:
        print(f"  auth         : HTTP Basic ({settings.auth_user})")
    else:
        print("  auth         : none (loopback only)")

    try:
        import uvicorn
    except ImportError:
        print(
            "Uvicorn is not installed. Run ./manager.sh to create the virtualenv, "
            "or pip install -r manager/requirements.txt",
            file=sys.stderr,
        )
        return 1

    uvicorn.run(
        "manager.app:app",
        host=host,
        port=port,
        reload=args.reload,
        log_level="info",
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
