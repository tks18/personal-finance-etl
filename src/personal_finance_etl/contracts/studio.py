"""Architectural contracts for PFETL Analytics Studio process orchestration.

Owns
----
- StudioStatus: Canonical lifecycle state enumeration for the managed Studio child process.
- StudioRuntime: Secret-free operational runtime metadata parsed from Studio's runtime JSON.
- StudioLaunchRequest: Typed launch parameters passing active profile paths and loopback options.
- StudioLogLine: Lightweight presentation wrapper for Studio child-process stdout/stderr lines.
- StudioStateSnapshot: Immutable point-in-time snapshot of Studio lifecycle and diagnostics.
- StudioProcessController: Protocol defining Core-to-Studio process lifecycle operations.

Does not own
-------------
- Subprocess execution, health polling, or executable discovery (owned by infrastructure.studio).
- Profile validation or application orchestration (owned by application.studio).
- UI widgets or Tkinter log batching (owned by presentation.desktop).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol, runtime_checkable

__all__ = [
    "StudioLaunchRequest",
    "StudioLogLine",
    "StudioProcessController",
    "StudioRuntime",
    "StudioStateSnapshot",
    "StudioStatus",
]


class StudioStatus(StrEnum):
    """Lifecycle states for the Core-managed Analytics Studio child process."""

    STOPPED = "STOPPED"
    STARTING = "STARTING"
    READY = "READY"
    STOPPING = "STOPPING"
    FAILED = "FAILED"


@dataclass(frozen=True)
class StudioRuntime:
    """Operational runtime metadata reported by the Analytics Studio server."""

    pid: int
    host: str
    port: int
    health_url: str
    version: str
    started_at: str


@dataclass(frozen=True)
class StudioLaunchRequest:
    """Launch parameters for starting Analytics Studio in server mode."""

    settings_path: str
    rules_path: str
    host: str = "127.0.0.1"
    port: int = 0
    auto_port: bool = True
    open_browser_on_ready: bool = True
    startup_timeout_seconds: float = 20.0
    configured_executable: str | None = None
    prefer_global_cli: bool = False


@dataclass(frozen=True)
class StudioLogLine:
    """Lightweight presentation record for Studio stdout/stderr output."""

    stream: Literal["stdout", "stderr"]
    message: str
    timestamp: datetime
    source: Literal["analytics_studio"] = "analytics_studio"


@dataclass(frozen=True)
class StudioStateSnapshot:
    """Point-in-time operational state of the managed Analytics Studio process."""

    status: StudioStatus
    runtime: StudioRuntime | None = None
    active_settings_path: str | None = None
    active_rules_path: str | None = None
    restart_required: bool = False
    error_message: str | None = None
    last_exit_code: int | None = None


@runtime_checkable
class StudioProcessController(Protocol):
    """Protocol for managing the Analytics Studio child process lifecycle."""

    def get_state(self) -> StudioStateSnapshot:
        """Return the current Studio process state snapshot."""
        ...

    def start(self, request: StudioLaunchRequest) -> StudioStateSnapshot:
        """Launch Analytics Studio asynchronously and begin readiness polling."""
        ...

    def stop(self) -> StudioStateSnapshot:
        """Gracefully stop the owned Analytics Studio child process."""
        ...

    def restart(self, request: StudioLaunchRequest) -> StudioStateSnapshot:
        """Stop the running Studio process and start it with the given request."""
        ...

    def open_browser(self) -> bool:
        """Open the validated Studio URL in the user's default web browser."""
        ...

    def drain_logs(self, max_items: int = 200) -> list[StudioLogLine]:
        """Drain up to `max_items` buffered stdout/stderr lines."""
        ...

    def notify_profile_changed(self, settings_path: str, rules_path: str) -> StudioStateSnapshot:
        """Mark restart_required if active Core profile differs from running Studio."""
        ...

    def is_refresh_in_progress(self) -> bool:
        """Return True if the managed Studio runtime refresh interlock is currently held."""
        ...

    def shutdown(self) -> bool:
        """Terminate any owned Studio process on Core exit; return True only if stopped."""
        ...
