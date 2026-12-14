"""Check GitHub for a newer Multibench checkout and fast-forward it safely.

The manager is a git checkout, so an update is a fast-forward of the current
branch plus a dependency refresh. Nothing in ``$FM_ROOT`` (benches, databases,
secrets) is touched: the platform stays pinned while the control room advances.

Checks use ``git ls-remote`` for the authoritative commit and the public GitHub
API for the human-readable commit/release details. Both are optional: when the
network is down the UI reports "unknown" instead of blocking.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import APP_NAME, APP_VERSION, REPO_SLUG, REPO_URL, Settings

GITHUB_API = "https://api.github.com/repos/{slug}"
GITHUB_TIMEOUT = 8


def _env_int(name: str, default: int, minimum: int) -> int:
    try:
        value = int(os.environ.get(name, "") or default)
    except ValueError:
        return default
    return max(minimum, value)


DEFAULT_TTL = _env_int("FM_UPDATE_TTL", 900, 60)
CHECK_INTERVAL = _env_int("FM_UPDATE_INTERVAL", 21600, 300)  # 6 hours

_REMOTE_RE = re.compile(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?$")
_VERSION_RE = re.compile(r"^v?(\d+(?:\.\d+)*)$")

_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.Lock()
_background_started = False
_background_lock = threading.Lock()


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------------------
# Small helpers (pure, unit-tested)
# ---------------------------------------------------------------------------
def parse_remote_slug(url: str) -> str:
    """Return ``owner/repo`` for a GitHub HTTPS or SSH remote URL."""
    match = _REMOTE_RE.search((url or "").strip().rstrip("/"))
    return f"{match.group(1)}/{match.group(2)}" if match else ""


def version_tuple(tag: str) -> tuple[int, ...]:
    """Turn ``v1.2.3`` into ``(1, 2, 3)``; non-versions produce ``()``."""
    match = _VERSION_RE.match((tag or "").strip())
    return tuple(int(part) for part in match.group(1).split(".")) if match else ()


def compare_state(
    local_sha: str,
    remote_sha: str,
    *,
    commits_ahead: int | None = None,
    commits_behind: int | None = None,
) -> str:
    """Classify two commits: ``up-to-date``, ``update-available``, ``ahead`` or ``diverged``."""
    if not local_sha or not remote_sha:
        return "unknown"
    if local_sha == remote_sha:
        return "up-to-date"
    if commits_behind == 0 and (commits_ahead or 0) > 0:
        return "ahead"
    if commits_behind and commits_ahead:
        return "diverged"
    return "update-available"


def apply_blocked(local: dict[str, Any], state: str) -> str:
    """Explain why an update cannot be applied automatically (empty when it can)."""
    if state == "up-to-date":
        return "Already up to date"
    if state == "ahead":
        return "Your checkout is ahead of GitHub; nothing to pull"
    if state == "diverged":
        return "Local and GitHub histories have diverged; merge manually"
    if state == "unknown":
        return "Could not determine the remote state"
    if not local.get("available"):
        return "The manager is not running from a git checkout"
    if local.get("dirty"):
        return "Commit or stash local changes before updating"
    if local.get("branch") in ("", "HEAD"):
        return "Check out a branch (not a detached HEAD) before updating"
    if not local.get("upstream"):
        return "The current branch has no upstream; set one with git branch --set-upstream-to"
    return ""


# ---------------------------------------------------------------------------
# Git + GitHub probes
# ---------------------------------------------------------------------------
def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    env.setdefault("GIT_ASKPASS", "true")
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o ConnectTimeout=8")
    return env


def _git(
    repo: Path,
    args: list[str],
    *,
    timeout: int = 10,
    check: bool = True,
) -> str:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_git_env(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        if check:
            raise RuntimeError(f"git {args[0]} failed: {exc}") from exc
        return ""
    if proc.returncode != 0:
        if check:
            detail = (proc.stderr or proc.stdout).strip().splitlines()
            raise RuntimeError(detail[-1] if detail else f"git {args[0]} failed ({proc.returncode})")
        return ""
    return proc.stdout.strip()


def _git_ok(repo: Path, args: list[str], *, timeout: int = 10) -> bool:
    """Run a git predicate (e.g. ``cat-file -e``) and report its exit status."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_git_env(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def _api(slug: str, path: str) -> Any:
    request = urllib.request.Request(
        GITHUB_API.format(slug=slug) + path,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{APP_NAME.replace(' ', '-')}/{APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=GITHUB_TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def local_state(settings: Settings) -> dict[str, Any]:
    """Everything the UI needs to know about the checked-out repository."""
    repo = settings.repo_root
    state: dict[str, Any] = {
        "available": False,
        "version": APP_VERSION,
        "commit": "",
        "short": "",
        "branch": "",
        "upstream": "",
        "describe": "",
        "dirty": False,
        "remote": "",
        "slug": REPO_SLUG,
        "repo_url": REPO_URL,
        "error": "",
    }
    commit = _git(repo, ["rev-parse", "HEAD"], check=False)
    if not commit:
        state["error"] = "The manager is not running from a git checkout"
        return state
    state["available"] = True
    state["commit"] = commit
    state["short"] = commit[:7]
    state["branch"] = _git(repo, ["rev-parse", "--abbrev-ref", "HEAD"], check=False)
    state["describe"] = _git(repo, ["describe", "--tags", "--always"], check=False)
    state["dirty"] = bool(_git(repo, ["status", "--porcelain", "--untracked-files=no"], check=False))
    state["remote"] = _git(repo, ["remote", "get-url", "origin"], check=False)
    slug = parse_remote_slug(state["remote"])
    if slug:
        state["slug"] = slug
        state["repo_url"] = f"https://github.com/{slug}"
    state["upstream"] = _git(
        repo,
        ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"],
        check=False,
    )
    if not state["upstream"] and state["branch"] not in ("", "HEAD"):
        state["upstream"] = f"origin/{state['branch']}"
    return state


def _remote_ref(local: dict[str, Any]) -> tuple[str, str, str]:
    """Return ``(remote name, remote branch ref, display label)`` to compare."""
    upstream = local.get("upstream") or ""
    if "/" in upstream:
        remote, branch = upstream.split("/", 1)
        return remote, f"refs/heads/{branch}", upstream
    branch = local.get("branch") or ""
    if branch and branch != "HEAD":
        return "origin", f"refs/heads/{branch}", f"origin/{branch}"
    return "origin", "HEAD", "origin/HEAD"


def _remote_sha(repo: Path, remote: str, ref: str, slug: str, branch: str) -> str:
    raw = _git(repo, ["ls-remote", remote, ref], timeout=15, check=False)
    for line in raw.splitlines():
        sha = line.split("\t", 1)[0].strip()
        if sha:
            return sha
    # Fall back to the API when git cannot reach the remote (proxy, no git creds).
    data = _api(slug, f"/commits/{branch or 'main'}")
    return str(data.get("sha") or "") if isinstance(data, dict) else ""


def _ancestry(repo: Path, local_sha: str, remote_sha: str) -> tuple[int | None, int | None]:
    """Count ``(local-only, remote-only)`` commits using the local git objects.

    GitHub's compare API cannot describe a commit it has never seen (a local
    commit that has not been pushed yet). When both commits exist locally this
    gives the authoritative direction without another network round-trip.
    """
    if not local_sha or not remote_sha or local_sha == remote_sha:
        return None, None

    def known(sha: str) -> bool:
        return _git_ok(repo, ["cat-file", "-e", f"{sha}^{{commit}}"])

    if not (known(local_sha) and known(remote_sha)):
        return None, None

    def count(rng: str) -> int | None:
        raw = _git(repo, ["rev-list", "--count", rng], check=False)
        return int(raw) if raw.isdigit() else None

    local_only = count(f"{remote_sha}..{local_sha}")
    remote_only = count(f"{local_sha}..{remote_sha}")
    return local_only, remote_only


def _compare(slug: str, local_sha: str, remote_sha: str) -> tuple[int | None, int | None, dict[str, Any]]:
    """Return ``(local-only commits, remote-only commits, display details)``."""
    data = _api(slug, f"/compare/{local_sha}...{remote_sha}")
    if not isinstance(data, dict):
        return None, None, {}
    remote_ahead = data.get("ahead_by")
    local_ahead = data.get("behind_by")
    newest = (data.get("commits") or [{}])[-1] if isinstance(data.get("commits"), list) else {}
    commit = newest.get("commit", {}) if isinstance(newest, dict) else {}
    return (
        int(local_ahead) if isinstance(local_ahead, int) else None,
        int(remote_ahead) if isinstance(remote_ahead, int) else None,
        {
            "subject": (commit.get("message") or "").splitlines()[0][:160],
            "date": ((commit.get("author") or {}).get("date") or ""),
        },
    )


def _error_state(message: str, local: dict[str, Any] | None = None) -> dict[str, Any]:
    local = local or {}
    return {
        "ok": True,
        "state": "unknown",
        "available": False,
        "can_apply": False,
        "apply_blocked": message,
        "error": message,
        "checked_at": utcnow(),
        "local": local,
        "remote": {
            "label": "",
            "branch": "",
            "commit": "",
            "short": "",
            "subject": "",
            "date": "",
            "version": "",
            "url": local.get("repo_url") or REPO_URL,
        },
        "commits_ahead": None,
        "commits_behind": None,
        "repo_url": local.get("repo_url") or REPO_URL,
    }


def probe(settings: Settings) -> dict[str, Any]:
    """Check the checkout against GitHub. Never raises for network failures."""
    local = local_state(settings)
    if not local.get("available"):
        return _error_state(local.get("error") or "The manager is not running from a git checkout", local)

    remote_name, ref, label = _remote_ref(local)
    branch = local.get("branch") or ""
    remote_sha = _remote_sha(settings.repo_root, remote_name, ref, local["slug"], branch)
    if not remote_sha:
        return _error_state("Could not reach GitHub; try again when online", local)

    result: dict[str, Any] = {
        "ok": True,
        "state": "up-to-date",
        "available": False,
        "can_apply": False,
        "apply_blocked": "",
        "error": "",
        "checked_at": utcnow(),
        "local": local,
        "remote": {
            "label": label,
            "branch": branch,
            "commit": remote_sha,
            "short": remote_sha[:7],
            "subject": "",
            "date": "",
            "version": "",
            "url": f"{local['repo_url']}/commits/{branch or 'main'}",
        },
        "commits_ahead": None,
        "commits_behind": None,
        "repo_url": local["repo_url"],
    }

    ahead: int | None = None
    behind: int | None = None
    if remote_sha != local["commit"]:
        ahead, behind, detail = _compare(local["slug"], local["commit"], remote_sha)
        # Prefer the local objects: they can classify commits GitHub has not seen.
        local_only, remote_only = _ancestry(settings.repo_root, local["commit"], remote_sha)
        if local_only is not None and remote_only is not None:
            ahead, behind = local_only, remote_only
        result["commits_behind"] = behind
        result["commits_ahead"] = ahead
        result["remote"].update({k: v for k, v in detail.items() if v})

        if not result["remote"]["subject"]:
            commit_data = _api(local["slug"], f"/commits/{branch or 'main'}")
            if isinstance(commit_data, dict):
                commit = commit_data.get("commit", {})
                result["remote"]["subject"] = (commit.get("message") or "").splitlines()[0][:160]
                result["remote"]["date"] = (commit.get("author") or {}).get("date") or ""

        release = _api(local["slug"], "/releases/latest")
        if isinstance(release, dict) and release.get("tag_name"):
            tag = str(release["tag_name"])
            local_tag = (local.get("describe") or "").split("-", 1)[0]
            if version_tuple(tag) and version_tuple(tag) > version_tuple(local_tag):
                result["remote"]["version"] = tag
                result["remote"]["url"] = str(release.get("html_url") or result["remote"]["url"])

    result["state"] = compare_state(
        local["commit"], remote_sha, commits_ahead=ahead, commits_behind=behind
    )
    result["available"] = result["state"] in ("update-available", "diverged")
    result["apply_blocked"] = apply_blocked(local, result["state"])
    result["can_apply"] = result["state"] == "update-available" and not result["apply_blocked"]
    return result


# ---------------------------------------------------------------------------
# Cache used by page renders and the background watcher
# ---------------------------------------------------------------------------
def check(settings: Settings, *, force: bool = False) -> dict[str, Any]:
    """Return the cached update state, probing GitHub at most once per TTL."""
    key = str(settings.repo_root)
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get(key)
    if cached and not force and now - cached[0] < DEFAULT_TTL:
        return cached[1]
    try:
        state = probe(settings)
    except Exception as exc:  # noqa: BLE001 - surfaced in the UI, never fatal
        state = _error_state(f"{type(exc).__name__}: {exc}")
    with _cache_lock:
        _cache[key] = (now, state)
    return state


def cached(settings: Settings) -> dict[str, Any] | None:
    """Return the last probe result without touching the network."""
    with _cache_lock:
        entry = _cache.get(str(settings.repo_root))
    return entry[1] if entry else None


def invalidate(settings: Settings) -> None:
    with _cache_lock:
        _cache.pop(str(settings.repo_root), None)


def check_enabled() -> bool:
    return os.environ.get("FM_UPDATE_CHECK", "1").strip().lower() not in ("0", "false", "no", "off")


def start_background_check(settings: Settings) -> threading.Thread | None:
    """Probe GitHub once at startup, then every ``CHECK_INTERVAL`` seconds."""
    global _background_started
    if not check_enabled():
        return None
    with _background_lock:
        if _background_started:
            return None
        _background_started = True

    def loop() -> None:
        while True:
            try:
                check(settings, force=True)
            except Exception:  # noqa: BLE001 - a watcher must never crash the app
                pass
            time.sleep(max(300, CHECK_INTERVAL))

    thread = threading.Thread(target=loop, name="frappe-multibench-update-check", daemon=True)
    thread.start()
    return thread


# ---------------------------------------------------------------------------
# Applying an update (runs inside a tracked background job)
# ---------------------------------------------------------------------------
def _digest(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def apply_update(settings: Settings, ctx: Any) -> dict[str, Any]:
    """Fast-forward the checkout and refresh manager dependencies."""
    repo = settings.repo_root
    local = local_state(settings)
    if not local.get("available"):
        raise RuntimeError("The manager is not running from a git checkout")
    if local.get("dirty"):
        raise RuntimeError("Commit or stash local changes before updating")
    branch = local.get("branch") or ""
    upstream = local.get("upstream") or ""
    if branch in ("", "HEAD"):
        raise RuntimeError("Check out a branch (not a detached HEAD) before updating")
    if not upstream:
        raise RuntimeError("The current branch has no upstream to pull from")

    before = _git(repo, ["rev-parse", "HEAD"])
    remote_name = upstream.split("/", 1)[0] if "/" in upstream else "origin"
    requirements = repo / "manager" / "requirements.txt"
    helper = repo / "manager" / "privhelper.sh"
    setup = repo / "setup.sh"
    requirements_before = _digest(requirements)
    helper_before = _digest(helper)
    setup_before = _digest(setup)

    ctx.step(f"Fetching {upstream}")
    ctx.command(["git", "fetch", "--prune", remote_name], cwd=repo, timeout=300, env=_git_env())

    ctx.step(f"Fast-forwarding {branch} to {upstream}")
    ctx.command(["git", "merge", "--ff-only", upstream], cwd=repo, timeout=300, env=_git_env())

    after = _git(repo, ["rev-parse", "HEAD"])
    if after == before:
        ctx.log("Already up to date", "ok")
        invalidate(settings)
        check(settings, force=True)
        return {
            "updated": False,
            "commit": after,
            "short": after[:7],
            "restart_required": False,
            "message": "Already up to date",
        }

    ctx.log(f"Updated {before[:7]} → {after[:7]}", "ok")
    ctx.command(
        ["git", "--no-pager", "log", "--oneline", "--no-decorate", f"{before}..{after}"],
        cwd=repo,
        allow_failure=True,
    )

    deps_changed = _digest(requirements) != requirements_before
    helper_changed = _digest(helper) != helper_before
    platform_changed = _digest(setup) != setup_before

    if deps_changed:
        ctx.step("Manager dependencies changed; refreshing .venv")
        ctx.command([str(repo / "manager.sh"), "--bootstrap"], cwd=repo, timeout=1800)
    else:
        ctx.log("Manager dependencies unchanged", "ok")

    if helper_changed:
        ctx.log(
            "The root helper changed. Run ./manager.sh --install-sudoers once to refresh it.",
            "warn",
        )
    if platform_changed:
        ctx.log(
            "Platform scripts changed. Re-run ./setup.sh to apply new pins or packages.",
            "warn",
        )

    invalidate(settings)
    try:
        check(settings, force=True)
    except Exception:  # noqa: BLE001 - the update already succeeded
        pass
    ctx.log("Restart the manager to load the new code (systemctl restart frappe-multibench, or stop and run ./manager.sh).", "warn")
    return {
        "updated": True,
        "commit": after,
        "short": after[:7],
        "previous": before[:7],
        "restart_required": True,
        "dependencies_changed": deps_changed,
        "helper_changed": helper_changed,
        "platform_changed": platform_changed,
        "message": f"Updated to {after[:7]}; restart the manager to finish",
    }
