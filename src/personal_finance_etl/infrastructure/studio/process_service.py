"""Subprocess supervisor for PFETL Analytics Studio server lifecycle.

Owns
----
- Launching Studio in server mode (`--no-browser`, `--runtime-file`, `--settings`, `--rules`).
- Capturing stdout/stderr via background reader threads into a bounded queue.
- Polling runtime metadata and `GET /healthz` for authoritative readiness.
- Graceful termination, forced kill fallback, restart, browser launch, and exit monitoring.

Does not own
-------------
- Studio analytical internals, NiceGUI state, or database connections.
- UI widgets or Tkinter `.after()` loops (owned by presentation.desktop).
"""

from __future__ import annotations

import atexit
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import weakref
import webbrowser
from collections import deque
from ctypes import wintypes
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Literal, cast

import psutil
from filelock import FileLock, Timeout

from personal_finance_etl.contracts.studio import (
    StudioLaunchRequest,
    StudioLogLine,
    StudioProcessController,
    StudioRuntime,
    StudioStateSnapshot,
    StudioStatus,
)
from personal_finance_etl.infrastructure.filesystem.paths import get_temp_dir
from personal_finance_etl.infrastructure.studio.resolver import (
    StudioBundleError,
    resolve_studio_executable,
)

__all__ = [
    "CORE_PARENT_EXE_ENV",
    "CORE_PARENT_MODE_ENV",
    "CORE_PARENT_PID_ENV",
    "STUDIO_OWNER_ENV",
    "STUDIO_OWNER_VALUE",
    "StudioProcessService",
]

STUDIO_OWNER_ENV = "PFETL_STUDIO_OWNER"
STUDIO_OWNER_VALUE = "core-v1"
CORE_PARENT_EXE_ENV = "PFETL_CORE_PARENT_EXE"
CORE_PARENT_MODE_ENV = "PFETL_CORE_PARENT_MODE"  # "executable" | "module"
CORE_PARENT_PID_ENV = "PFETL_CORE_PARENT_PID"
_REFRESH_BUSY_MSG = (
    "Cannot stop Analytics Studio while a Core pipeline refresh is in progress. "
    "Wait for the refresh to complete and try again."
)

_MAX_LOG_LINES = 2000
_RECENT_STDERR_LIMIT = 15
_STOP_GRACE_SECONDS = 5.0
_POLL_INTERVAL_SECONDS = 0.25


_CONSOLE_CORE_NAME = "PFETL.exe"
_WINDOWED_CORE_NAME = "pfetl desktop.exe"
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000


class _JobObjectBasicLimitInfo(ctypes.Structure):  # pylint: disable=too-few-public-methods
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):  # pylint: disable=too-few-public-methods
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JobObjectExtendedLimitInfo(ctypes.Structure):  # pylint: disable=too-few-public-methods
    _fields_ = [
        ("BasicLimitInformation", _JobObjectBasicLimitInfo),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _create_kill_on_close_job(proc: subprocess.Popen[str]) -> int | None:
    """Attach a Windows child process to a Job Object that terminates it on handle close."""
    if sys.platform != "win32":
        return None
    proc_handle = getattr(proc, "_handle", None)
    if not isinstance(proc_handle, int) or proc_handle <= 0:
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        kernel32.SetInformationJobObject.restype = wintypes.BOOL
        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _JobObjectExtendedLimitInfo()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            job,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok or not kernel32.AssignProcessToJobObject(job, wintypes.HANDLE(proc_handle)):
            kernel32.CloseHandle(job)
            return None
        return int(job)
    except (OSError, AttributeError, ValueError):
        return None


def _close_win32_handle(handle: int | None) -> None:
    """Close a Win32 handle safely if valid."""
    if sys.platform != "win32" or handle is None or handle <= 0:
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle(wintypes.HANDLE(handle))
    except (OSError, AttributeError, ValueError):
        pass


def _resolve_parent_command_executable() -> str:
    """Resolve the command endpoint executable for the running Core host.

    In a dual-launcher OneDir bundle, when running as the windowed desktop
    launcher, route Studio command/probe calls through the sibling console
    executable while keeping the live desktop PID for window focus.
    """
    is_frozen = bool(getattr(sys, "frozen", False) or getattr(sys, "_MEIPASS", None))
    if not is_frozen:
        return os.path.abspath(sys.executable)

    exe_path = Path(os.path.abspath(sys.executable))
    if exe_path.name.lower() == _WINDOWED_CORE_NAME and (exe_path.parent / "_internal").is_dir():
        console_peer = exe_path.parent / _CONSOLE_CORE_NAME
        if console_peer.is_file():
            return str(console_peer)
        raise RuntimeError(
            f"PFETL Core bundle at '{exe_path.parent}' is incomplete: "
            f"missing console executable '{_CONSOLE_CORE_NAME}'. Reinstall or repair Core."
        )
    return str(exe_path)


def _resolve_parent_core_env() -> dict[str, str]:
    """Return environment hints identifying the running Core host process.

    Distinguishes the CLI command endpoint executable from the live window-owner
    PID. Preserves virtual-environment interpreter symlinks via ``os.path.abspath``.
    """
    is_frozen = bool(getattr(sys, "frozen", False) or getattr(sys, "_MEIPASS", None))
    return {
        CORE_PARENT_EXE_ENV: _resolve_parent_command_executable(),
        CORE_PARENT_MODE_ENV: "executable" if is_frozen else "module",
        CORE_PARENT_PID_ENV: str(os.getpid()),
    }


def _shutdown_service_on_exit(service_ref: weakref.ReferenceType[StudioProcessService]) -> None:
    """Terminate any still-running managed Studio process when the host interpreter exits."""
    service = service_ref()
    if service is not None:
        try:
            service.shutdown()
        except Exception:  # pylint: disable=broad-exception-caught
            pass


def _probe_healthz(health_url: str, timeout: float = 0.75) -> dict[str, object] | None:
    """Query Studio's `/healthz` endpoint and return parsed JSON if valid."""
    req = urllib.request.Request(health_url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            if getattr(resp, "status", 0) != 200:
                return None
            payload: object = json.loads(resp.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return cast(dict[str, object], payload)


def _parse_runtime_file(path: Path) -> StudioRuntime | None:
    """Parse Studio's runtime metadata JSON into a typed StudioRuntime."""
    if not path.is_file():
        return None
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    data = cast(dict[str, object], raw)
    pid = data.get("pid")
    host = data.get("host")
    port = data.get("port")
    health_url = data.get("health_url")
    version = data.get("version")
    started_at = data.get("started_at")
    if not isinstance(pid, int) or not isinstance(port, int):
        return None
    if not isinstance(host, str) or not isinstance(health_url, str):
        return None
    return StudioRuntime(
        pid=pid,
        host=host,
        port=port,
        health_url=health_url,
        version=str(version) if version is not None else "unknown",
        started_at=str(started_at) if started_at is not None else "",
    )


class StudioProcessService(StudioProcessController):  # pylint: disable=too-many-instance-attributes
    """Concrete process supervisor managing the Analytics Studio child server."""

    def __init__(self, runtime_dir: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._runtime_dir = runtime_dir or Path(get_temp_dir())
        self._runtime_file = self._runtime_dir / f"studio_runtime_{os.getpid()}.json"
        self._refresh_lock_path = Path(f"{self._runtime_file.resolve()}.refresh.lock")

        self._status: StudioStatus = StudioStatus.STOPPED
        self._runtime: StudioRuntime | None = None
        self._active_settings_path: str | None = None
        self._active_rules_path: str | None = None
        self._restart_required: bool = False
        self._error_message: str | None = None
        self._last_exit_code: int | None = None

        self._process: subprocess.Popen[str] | None = None
        self._job_handle: int | None = None
        self._reader_threads: list[threading.Thread] = []
        self._startup_thread: threading.Thread | None = None
        self._launch_generation: int = 0

        self._log_queue: deque[StudioLogLine] = deque(maxlen=_MAX_LOG_LINES)
        self._recent_stderr: deque[str] = deque(maxlen=_RECENT_STDERR_LIMIT)
        atexit.register(_shutdown_service_on_exit, weakref.ref(self))

    def _snapshot_locked(self) -> StudioStateSnapshot:
        """Build an immutable state snapshot while holding `self._lock`."""
        return StudioStateSnapshot(
            status=self._status,
            runtime=self._runtime,
            active_settings_path=self._active_settings_path,
            active_rules_path=self._active_rules_path,
            restart_required=self._restart_required,
            error_message=self._error_message,
            last_exit_code=self._last_exit_code,
        )

    def _release_job_handle_locked(self) -> None:
        """Close and clear the tracked Windows Job Object handle while holding `self._lock`."""
        handle = self._job_handle
        self._job_handle = None
        _close_win32_handle(handle)

    def _check_unexpected_exit_locked(self) -> None:
        """Transition READY -> FAILED if the owned child process exited unexpectedly."""
        if self._process is None:
            return
        exit_code = self._process.poll()
        if exit_code is None:
            return
        if self._status == StudioStatus.READY:
            self._status = StudioStatus.FAILED
            self._last_exit_code = exit_code
            stderr_tail = " | ".join(list(self._recent_stderr)[-3:])
            detail = f" ({stderr_tail})" if stderr_tail else ""
            self._error_message = (
                f"Analytics Studio exited unexpectedly with code {exit_code}.{detail}"
            )
            self._cleanup_runtime_file()
            self._process = None
            self._release_job_handle_locked()

    def get_state(self) -> StudioStateSnapshot:
        """Return the current Studio process state snapshot."""
        with self._lock:
            self._check_unexpected_exit_locked()
            return self._snapshot_locked()

    def _build_refresh_lock(self) -> FileLock:
        """Build the shared non-destructive lifecycle interlock for the runtime file."""
        return FileLock(str(self._refresh_lock_path), preserve_lock_file=True)

    def is_refresh_in_progress(self) -> bool:
        """Return True if the Studio refresh interlock is currently held by another process."""
        lock = self._build_refresh_lock()
        try:
            lock.acquire(blocking=False)
        except (Timeout, OSError):
            return True
        try:
            lock.release()
        except OSError:
            pass
        return False

    def _refusal_snapshot_locked(self, message: str) -> StudioStateSnapshot:
        """Build a refusal snapshot preserving live state without mutating status."""
        return StudioStateSnapshot(
            status=self._status,
            runtime=self._runtime,
            active_settings_path=self._active_settings_path,
            active_rules_path=self._active_rules_path,
            restart_required=self._restart_required,
            error_message=message,
            last_exit_code=self._last_exit_code,
        )

    def _cleanup_runtime_file(self) -> None:
        """Remove the Core-owned runtime metadata file if present (never remove refresh lock)."""
        try:
            self._runtime_file.unlink(missing_ok=True)
        except OSError:
            pass

    def _append_log(self, stream: Literal["stdout", "stderr"], line: str) -> None:
        """Append a captured process output line into the bounded queue."""
        cleaned = line.rstrip("\r\n")
        if not cleaned:
            return
        entry = StudioLogLine(
            stream=stream,
            message=cleaned,
            timestamp=datetime.now(UTC),
        )
        with self._lock:
            self._log_queue.append(entry)
            if stream == "stderr":
                self._recent_stderr.append(cleaned)

    def _start_stream_readers(self, proc: subprocess.Popen[str]) -> list[threading.Thread]:
        """Spawn daemon reader threads for stdout and stderr pipes."""
        threads: list[threading.Thread] = []

        def _read_pipe(pipe: IO[str] | None, stream: Literal["stdout", "stderr"]) -> None:
            if pipe is None:
                return
            try:
                for raw_line in iter(pipe.readline, ""):
                    self._append_log(stream, raw_line)
            except (OSError, ValueError):
                pass
            finally:
                try:
                    pipe.close()
                except OSError:
                    pass

        pipes: tuple[tuple[IO[str] | None, Literal["stdout", "stderr"]], ...] = (
            (proc.stdout, "stdout"),
            (proc.stderr, "stderr"),
        )
        for pipe, stream_name in pipes:
            thread = threading.Thread(
                target=_read_pipe,
                args=(pipe, stream_name),
                name=f"pfetl-studio-{stream_name}",
                daemon=True,
            )
            thread.start()
            threads.append(thread)
        return threads

    def _build_launch_argv(
        self,
        argv_prefix: list[str],
        request: StudioLaunchRequest,
    ) -> list[str]:
        """Construct the full server-mode launch command."""
        argv = [
            *argv_prefix,
            "--host",
            request.host,
            "--port",
            str(request.port),
        ]
        if request.auto_port:
            argv.append("--auto-port")
        argv.extend(
            [
                "--no-browser",
                "--runtime-file",
                str(self._runtime_file),
                "--settings",
                request.settings_path,
                "--rules",
                request.rules_path,
            ]
        )
        return argv

    def start(self, request: StudioLaunchRequest) -> StudioStateSnapshot:
        """Launch Analytics Studio in server mode and poll `/healthz` asynchronously."""
        with self._lock:
            self._check_unexpected_exit_locked()
            if self._status in (StudioStatus.STARTING, StudioStatus.READY) and self._process:
                if self._process.poll() is None:
                    return self._snapshot_locked()

            try:
                cmd = resolve_studio_executable(
                    request.configured_executable,
                    prefer_global_cli=request.prefer_global_cli,
                )
            except StudioBundleError as exc:
                self._status = StudioStatus.FAILED
                self._runtime = None
                self._error_message = str(exc)
                return self._snapshot_locked()
            if cmd is None:
                self._status = StudioStatus.FAILED
                self._runtime = None
                self._error_message = "Analytics Studio is not installed/bundled."
                return self._snapshot_locked()

            try:
                parent_env = _resolve_parent_core_env()
            except RuntimeError as exc:
                self._status = StudioStatus.FAILED
                self._runtime = None
                self._error_message = str(exc)
                return self._snapshot_locked()

            self._cleanup_runtime_file()
            self._runtime_dir.mkdir(parents=True, exist_ok=True)
            self._recent_stderr.clear()
            self._error_message = None
            self._last_exit_code = None
            self._runtime = None
            self._restart_required = False
            self._active_settings_path = request.settings_path
            self._active_rules_path = request.rules_path

            argv = self._build_launch_argv(cmd.argv_prefix, request)
            child_env = os.environ.copy()
            child_env[STUDIO_OWNER_ENV] = STUDIO_OWNER_VALUE
            child_env.update(parent_env)
            creation_flags = (
                int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if sys.platform == "win32" else 0
            )
            try:
                proc = subprocess.Popen(  # pylint: disable=consider-using-with
                    argv,
                    env=child_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=creation_flags,
                )
            except OSError as exc:
                self._status = StudioStatus.FAILED
                self._error_message = f"Failed to launch Analytics Studio: {exc}"
                return self._snapshot_locked()

            self._process = proc
            self._job_handle = _create_kill_on_close_job(proc)
            self._status = StudioStatus.STARTING
            self._launch_generation += 1
            generation = self._launch_generation
            self._reader_threads = self._start_stream_readers(proc)

            self._startup_thread = threading.Thread(
                target=self._monitor_startup,
                args=(
                    proc,
                    generation,
                    request.startup_timeout_seconds,
                    request.open_browser_on_ready,
                ),
                name="pfetl-studio-startup",
                daemon=True,
            )
            self._startup_thread.start()
            return self._snapshot_locked()

    def _monitor_startup(
        self,
        proc: subprocess.Popen[str],
        generation: int,
        timeout_seconds: float,
        open_browser_on_ready: bool,
    ) -> None:
        """Poll runtime metadata and `/healthz` until READY, FAILED, or cancelled."""
        deadline = time.monotonic() + max(1.0, timeout_seconds)
        discovered_runtime: StudioRuntime | None = None

        while time.monotonic() < deadline:
            with self._lock:
                if self._launch_generation != generation or self._status != StudioStatus.STARTING:
                    return

            exit_code = proc.poll()
            if exit_code is not None:
                with self._lock:
                    if self._launch_generation != generation:
                        return
                    self._status = StudioStatus.FAILED
                    self._last_exit_code = exit_code
                    stderr_tail = " | ".join(list(self._recent_stderr)[-3:])
                    detail = f" ({stderr_tail})" if stderr_tail else ""
                    self._error_message = (
                        f"Analytics Studio exited during startup with code {exit_code}.{detail}"
                    )
                    self._process = None
                    self._release_job_handle_locked()
                    self._cleanup_runtime_file()
                return

            if discovered_runtime is None:
                discovered_runtime = _parse_runtime_file(self._runtime_file)

            if discovered_runtime is not None:
                payload = _probe_healthz(discovered_runtime.health_url, timeout=0.75)
                if (
                    payload is not None
                    and payload.get("status") == "ready"
                    and payload.get("app") == "pfetl-analytics-studio"
                ):
                    with self._lock:
                        if (
                            self._launch_generation != generation
                            or self._status != StudioStatus.STARTING
                        ):
                            return
                        self._runtime = discovered_runtime
                        self._status = StudioStatus.READY
                        self._error_message = None
                    if open_browser_on_ready:
                        self.open_browser()
                    return

            time.sleep(_POLL_INTERVAL_SECONDS)

        # Startup timed out
        self._terminate_process(proc, runtime=discovered_runtime)
        with self._lock:
            if self._launch_generation != generation or self._status != StudioStatus.STARTING:
                return
            stderr_tail = " | ".join(list(self._recent_stderr)[-3:])
            detail = f" Last stderr: {stderr_tail}" if stderr_tail else ""
            self._status = StudioStatus.FAILED
            self._runtime = discovered_runtime
            self._error_message = (
                f"Analytics Studio failed to become ready within {timeout_seconds:.0f}s.{detail}"
            )
            self._process = None
            self._release_job_handle_locked()
            self._cleanup_runtime_file()

    def _terminate_process(
        self,
        proc: subprocess.Popen[str],
        runtime: StudioRuntime | None = None,
    ) -> None:
        """Gracefully terminate the owned Studio process tree with forced kill fallback."""
        targets: dict[int, psutil.Process] = {}
        root_pids: list[int] = []
        proc_pid = getattr(proc, "pid", None)
        if isinstance(proc_pid, int) and proc_pid > 0:
            root_pids.append(proc_pid)
        if runtime is not None and runtime.pid > 0 and runtime.pid not in root_pids:
            root_pids.append(runtime.pid)

        for rpid in root_pids:
            try:
                parent = psutil.Process(rpid)
                for child in parent.children(recursive=True):
                    targets[child.pid] = child
                targets[parent.pid] = parent
            except psutil.Error:
                pass

        # Terminate children before parent(s)
        ordered = list(targets.values())
        for p in ordered:
            try:
                p.terminate()
            except psutil.Error:
                pass

        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

        if ordered:
            _, alive = psutil.wait_procs(ordered, timeout=_STOP_GRACE_SECONDS)
            for p in alive:
                try:
                    p.kill()
                except psutil.Error:
                    pass
            if alive:
                psutil.wait_procs(alive, timeout=2.0)

        if proc.poll() is None:
            try:
                proc.wait(timeout=_STOP_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=2.0)
                except OSError:
                    pass

    def _if_stopped_snapshot_locked(self) -> StudioStateSnapshot | None:
        """Reset to STOPPED and return snapshot if no owned process is active."""
        self._check_unexpected_exit_locked()
        if self._process is not None:
            return None
        self._release_job_handle_locked()
        self._status = StudioStatus.STOPPED
        self._runtime = None
        self._restart_required = False
        self._cleanup_runtime_file()
        return self._snapshot_locked()

    def stop(self) -> StudioStateSnapshot:
        """Gracefully stop the owned Analytics Studio child process tree."""
        with self._lock:
            stopped = self._if_stopped_snapshot_locked()
            if stopped is not None:
                return stopped

        self._runtime_dir.mkdir(parents=True, exist_ok=True)
        refresh_lock = self._build_refresh_lock()
        try:
            refresh_lock.acquire(blocking=False)
        except Timeout:
            with self._lock:
                stopped = self._if_stopped_snapshot_locked()
                if stopped is not None:
                    return stopped
                return self._refusal_snapshot_locked(_REFRESH_BUSY_MSG)
        except OSError as exc:
            with self._lock:
                stopped = self._if_stopped_snapshot_locked()
                if stopped is not None:
                    return stopped
                return self._refusal_snapshot_locked(
                    f"Cannot stop Analytics Studio because the refresh interlock could not be acquired ({exc})."
                )

        try:
            with self._lock:
                stopped = self._if_stopped_snapshot_locked()
                if stopped is not None:
                    return stopped
                proc = self._process
                runtime = self._runtime or _parse_runtime_file(self._runtime_file)
                threads = list(self._reader_threads)
                job_handle = self._job_handle
                self._job_handle = None
                if proc is None:
                    _close_win32_handle(job_handle)
                    return self._snapshot_locked()
                self._launch_generation += 1
                self._status = StudioStatus.STOPPING

            self._terminate_process(proc, runtime=runtime)
            _close_win32_handle(job_handle)
            for thread in threads:
                thread.join(timeout=1.0)

            with self._lock:
                self._process = None
                self._reader_threads = []
                self._runtime = None
                self._restart_required = False
                self._status = StudioStatus.STOPPED
                self._error_message = None
                self._cleanup_runtime_file()
                return self._snapshot_locked()
        finally:
            try:
                refresh_lock.release()
            except OSError:
                pass

    def restart(self, request: StudioLaunchRequest) -> StudioStateSnapshot:
        """Stop the running Studio process and start it only if stop succeeded."""
        stop_snap = self.stop()
        if stop_snap.status != StudioStatus.STOPPED:
            return stop_snap
        return self.start(request)

    def open_browser(self) -> bool:
        """Open the validated Studio URL in the user's default web browser."""
        with self._lock:
            self._check_unexpected_exit_locked()
            if self._status != StudioStatus.READY or self._runtime is None:
                return False
            runtime = self._runtime

        payload = _probe_healthz(runtime.health_url, timeout=0.75)
        if (
            payload is None
            or payload.get("status") != "ready"
            or payload.get("app") != "pfetl-analytics-studio"
        ):
            with self._lock:
                self._check_unexpected_exit_locked()
            return False

        formatted_host = (
            f"[{runtime.host}]"
            if ":" in runtime.host and not runtime.host.startswith("[")
            else runtime.host
        )
        url = f"http://{formatted_host}:{runtime.port}"
        return bool(webbrowser.open(url))

    def drain_logs(self, max_items: int = 200) -> list[StudioLogLine]:
        """Drain up to `max_items` buffered stdout/stderr lines."""
        drained: list[StudioLogLine] = []
        with self._lock:
            while self._log_queue and len(drained) < max_items:
                drained.append(self._log_queue.popleft())
        return drained

    def notify_profile_changed(self, settings_path: str, rules_path: str) -> StudioStateSnapshot:
        """Mark restart_required if active Core profile differs from running Studio."""
        with self._lock:
            self._check_unexpected_exit_locked()
            if self._status in (StudioStatus.STARTING, StudioStatus.READY):
                same_settings = (self._active_settings_path or "") == settings_path
                same_rules = (self._active_rules_path or "") == rules_path
                self._restart_required = not (same_settings and same_rules)
            else:
                self._restart_required = False
            return self._snapshot_locked()

    def shutdown(self) -> bool:
        """Terminate any owned Studio process on Core exit; return True only if stopped."""
        snap = self.stop()
        return snap.status == StudioStatus.STOPPED
