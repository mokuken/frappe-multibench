"""Frappe Multibench — a local web control room for isolated Frappe benches."""

from .config import APP_NAME, APP_VERSION, PRESETS, REPO_URL, get_settings

__version__ = APP_VERSION

__all__ = ["APP_NAME", "APP_VERSION", "REPO_URL", "__version__", "PRESETS", "get_settings"]
