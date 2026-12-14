"""Background jobs with persistent, redacted logs.

Every mutation exposed by the web UI runs as a job. Jobs survive a manager
restart as log files; a job that was running when the process died is marked
interrupted instead of pretending it succeeded.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .config import Settings
from .secrets import Secrets

ANSI_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
SECRET_ARG_RE = re.compile(
    r"(--(?:admin-password|db-root-password|password|root-password|encryption-key)[=\s]+)(\S+)",
    re.IGNORECASE,
)


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def strip_ansi(value: str) -> str:
    return ANSI_RE.sub("", value)


class CommandError(RuntimeError):
    def __init__(self, argv: list[str], returncode: int, tail: list[str]) -> None:
        self.argv = argv
        self.returncode = returncode
        self.tail = tail
        message = f"command failed ({returncode}): {' '.join(argv[:4])}"
        if tail:
            message += f"\n{tail[-1]}"
        super().__init__(message)


class JobCancelled(RuntimeError):
    pass


@dataclass
class Job:
    id: str
    kind: str
    title: str
    bench: str = ""
    status: str = "queued"
    created_at: str = field(default_factory=utcnow)
    started_at: str = ""
    ended_at: str = ""
    result: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    pid: int = 0
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def log_name(self) -> str:
        return f"{self.id}.log"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "bench": self.bench,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "result": self.result,
            "error": self.error,
            "pid": self.pid,
            "params": self.params,
        }


class JobContext:
    def __init__(self, manager: "JobManager", job: Job, redactor: "Redactor") -> None:
        self.manager = manager
        self.job = job
        self.redactor = redactor
        self._cancel = manager._cancel_events[job.id]

    def log(self, message: str = "", level: str = "info") -> None:
        message = self.redactor.redact(strip_ansi(str(message)))
        stamp = datetime.now().strftime("%H:%M:%S")
        prefix = f"{stamp} "
        if level == "step":
            text = f"{prefix}==> {message}"
        elif level == "warn":
            text = f"{prefix}warn {message}"
        elif level == "ok":
            text = f"{prefix} ok  {message}"
        elif level == "err":
            text = f"{prefix}FAIL {message}"
        else:
            text = f"{prefix}    {message}"
        self.manager._append(self.job, text)

    def step(self, message: str) -> None:
        self.log(message, "step")

    def check_cancel(self) -> None:
        if self._cancel.is_set() or self.manager._is_cancelled(self.job.id):
            raise JobCancelled("Job cancelled")

    def command(
        self,
        argv: list[str],
        *,
        cwd: Path | str | None = None,
        env: dict[str, str] | None = None,
        timeout: int | None = None,
        label: str = "",
        allow_failure: bool = False,
        sensitive: bool = False,
    ) -> tuple[int, list[str]]:
        self.check_cancel()
        if sensitive:
            self.log(label or "$ [command hidden: arguments contain secrets]")
        else:
            display = self.redactor.redact(" ".join(argv))
            self.log(label or f"$ {display}")
        try:
            proc = subprocess.Popen(
                [str(a) for a in argv],
                cwd=str(cwd) if cwd else None,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
        except OSError as exc:
            raise CommandError([str(a) for a in argv], 127, [str(exc)]) from exc
        self.job.pid = proc.pid
        self.manager._register_proc(self.job.id, proc)
        lines: list[str] = []
        deadline = time.monotonic() + (timeout or self.manager.settings.command_timeout)
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.rstrip("\n")
                if line:
                    lines.append(line)
                    if len(lines) > 400:
                        lines = lines[-400:]
                    self.log(line)
                self.check_cancel()
                if time.monotonic() > deadline:
                    self.log(f"timed out after {timeout or self.manager.settings.command_timeout}s", "err")
                    self._kill(proc)
                    raise CommandError([str(a) for a in argv], 124, lines)
            rc = proc.wait(timeout=30)
        except JobCancelled:
            self._kill(proc)
            raise
        finally:
            self.manager._unregister_proc(self.job.id)
            self.job.pid = 0
        if rc != 0 and not allow_failure:
            raise CommandError([str(a) for a in argv], rc, lines)
        return rc, lines

    def _kill(self, proc: subprocess.Popen[str]) -> None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            try:
                proc.terminate()
            except OSError:
                pass
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass

    def set_result(self, **kwargs: Any) -> None:
        self.job.result.update(kwargs)


class Redactor:
    def __init__(self, secrets: Secrets) -> None:
        self._values: list[str] = []
        self._lock = threading.Lock()
        self.refresh(secrets)

    def refresh(self, secrets: Secrets) -> None:
        with self._lock:
            self._values = secrets.redaction_values()

    def add(self, value: str) -> None:
        if value and len(value) >= 6:
            with self._lock:
                if value not in self._values:
                    self._values.append(value)
                    self._values.sort(key=len, reverse=True)

    def redact(self, text: str) -> str:
        text = SECRET_ARG_RE.sub(r"\1****", text)
        with self._lock:
            values = list(self._values)
        for value in values:
            if value and value in text:
                text = text.replace(value, "****")
        return text


class JobManager:
    def __init__(self, settings: Settings, secrets: Secrets) -> None:
        self.settings = settings
        self.secrets = secrets
        self.redactor = Redactor(secrets)
        self._jobs: dict[str, Job] = {}
        self._procs: dict[str, subprocess.Popen[str]] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="frappe-job")
        self.settings.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._load_existing()

    # -- persistence -------------------------------------------------------
    def _meta_path(self, job_id: str) -> Path:
        return self.settings.jobs_dir / f"{job_id}.json"

    def log_path(self, job_id: str) -> Path:
        return self.settings.jobs_dir / f"{job_id}.log"

    def _persist(self, job: Job) -> None:
        try:
            tmp = self._meta_path(job.id).with_suffix(".json.tmp")
            tmp.write_text(json.dumps(job.to_dict(), indent=2), encoding="utf-8")
            os.replace(tmp, self._meta_path(job.id))
        except OSError:
            pass

    def _load_existing(self) -> None:
        try:
            paths = sorted(self.settings.jobs_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            return
        for path in paths[:100]:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                job = Job(
                    id=data["id"],
                    kind=data.get("kind", "job"),
                    title=data.get("title", ""),
                    bench=data.get("bench", ""),
                    status=data.get("status", "unknown"),
                    created_at=data.get("created_at", ""),
                    started_at=data.get("started_at", ""),
                    ended_at=data.get("ended_at", ""),
                    result=data.get("result") or {},
                    error=data.get("error", ""),
                    params=data.get("params") or {},
                )
            except (OSError, ValueError, KeyError):
                continue
            if job.status in ("queued", "running"):
                job.status = "interrupted"
                job.ended_at = utcnow()
                job.error = "Multibench restarted while this job was running."
                self._persist(job)
            self._jobs[job.id] = job

    def _append(self, job: Job, text: str) -> None:
        try:
            with self.log_path(job.id).open("a", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except OSError:
            pass

    # -- process registry --------------------------------------------------
    def _register_proc(self, job_id: str, proc: subprocess.Popen[str]) -> None:
        with self._lock:
            self._procs[job_id] = proc

    def _unregister_proc(self, job_id: str) -> None:
        with self._lock:
            self._procs.pop(job_id, None)

    def _is_cancelled(self, job_id: str) -> bool:
        event = self._cancel_events.get(job_id)
        return bool(event and event.is_set())

    # -- lifecycle ---------------------------------------------------------
    def submit(
        self,
        kind: str,
        title: str,
        fn: Callable[[JobContext], Any],
        *,
        bench: str = "",
        params: dict[str, Any] | None = None,
    ) -> Job:
        job = Job(
            id=uuid.uuid4().hex[:12],
            kind=kind,
            title=title,
            bench=bench,
            params=params or {},
        )
        self._cancel_events[job.id] = threading.Event()
        with self._lock:
            self._jobs[job.id] = job
        self._persist(job)
        self._append(job, f"==> {title}")
        self._executor.submit(self._run, job, fn)
        return job

    def _run(self, job: Job, fn: Callable[[JobContext], Any]) -> None:
        job.status = "running"
        job.started_at = utcnow()
        self._persist(job)
        ctx = JobContext(self, job, self.redactor)
        try:
            result = fn(ctx)
            if job.status == "running":
                job.status = "success"
            if isinstance(result, dict):
                job.result.update(result)
        except JobCancelled:
            job.status = "cancelled"
            job.error = "Cancelled by user"
            ctx.log("cancelled by user", "warn")
        except CommandError as exc:
            job.status = "failed"
            job.error = self.redactor.redact(str(exc))
            ctx.log(job.error, "err")
        except Exception as exc:  # noqa: BLE001 - surfaced in the job log
            job.status = "failed"
            job.error = self.redactor.redact(f"{type(exc).__name__}: {exc}")
            ctx.log(job.error, "err")
        finally:
            job.ended_at = utcnow()
            self._persist(job)
            self._cancel_events.pop(job.id, None)
            self.redactor.refresh(self.secrets)

    def cancel(self, job_id: str) -> Job | None:
        job = self.get(job_id)
        if not job or job.status not in ("queued", "running"):
            return job
        event = self._cancel_events.get(job_id)
        if event:
            event.set()
        with self._lock:
            proc = self._procs.get(job_id)
        if proc:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                pass
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self, limit: int = 40) -> list[Job]:
        with self._lock:
            jobs = list(self._jobs.values())
        jobs.sort(key=lambda j: j.created_at, reverse=True)
        return jobs[:limit]

    def tail(self, job_id: str, lines: int = 300) -> str:
        path = self.log_path(job_id)
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                content = fh.readlines()
        except OSError:
            return ""
        return "".join(content[-max(1, min(lines, 5000)):])
