"""Application-layer lifecycle orchestration for PFETL Analytics Studio.

Owns
----
- Validating active Settings and FinancialRules TOML paths before launching Studio.
- Delegating process lifecycle operations to `StudioProcessController`.
- Tracking profile changes so Core recommends restart rather than hot mutation.

Does not own
-------------
- Subprocess execution or `/healthz` network probing (owned by infrastructure.studio).
- UI widgets or Tkinter event loops (owned by presentation.desktop).
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from personal_finance_etl.contracts.studio import (
    StudioLaunchRequest,
    StudioLogLine,
    StudioProcessController,
    StudioStateSnapshot,
    StudioStatus,
)

__all__ = [
    "StudioLifecycleService",
    "validate_profile_file",
    "validate_readable_profile_file",
]


def validate_profile_file(path_str: str, label: str) -> str | None:
    """Verify a TOML profile file exists, is a regular file, is readable, and is not mid-save."""
    if not path_str or not path_str.strip():
        return f"No active {label} file is selected."
    path = Path(path_str)
    if not path.is_file():
        return f"Active {label} file does not exist: {path_str}"
    tmp_lock = Path(f"{path_str}.tmp")
    if tmp_lock.exists():
        return f"Active {label} file appears to be mid-save; wait and retry."
    try:
        raw = path.read_bytes()
        if not raw.strip():
            return f"Active {label} file is empty: {path_str}"
        tomllib.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return f"Active {label} file is invalid ({exc})."
    return None


def validate_readable_profile_file(path_str: str, label: str) -> str | None:
    """Verify a profile path exists, is a regular file, and is readable without schema validation."""
    if not path_str or not path_str.strip():
        return f"No {label} file path was provided."
    path = Path(path_str)
    if not path.is_file():
        return f"{label} file does not exist or is not a regular file: {path_str}"
    try:
        with path.open("rb") as handle:
            handle.read(1)
    except OSError as exc:
        return f"{label} file is unreadable ({exc}): {path_str}"
    return None


_validate_profile_file = validate_profile_file


class StudioLifecycleService:
    """Application service coordinating Core-to-Studio lifecycle operations."""

    def __init__(self, controller: StudioProcessController) -> None:
        self._controller = controller
        self._last_validation_error: str | None = None

    def get_state(self) -> StudioStateSnapshot:
        """Return the current Studio process state snapshot."""
        state = self._controller.get_state()
        if state.status == StudioStatus.STOPPED and self._last_validation_error:
            return StudioStateSnapshot(
                status=StudioStatus.FAILED,
                runtime=state.runtime,
                active_settings_path=state.active_settings_path,
                active_rules_path=state.active_rules_path,
                restart_required=state.restart_required,
                error_message=self._last_validation_error,
                last_exit_code=state.last_exit_code,
            )
        return state

    def _validate_profile_pair(self, settings_path: str, rules_path: str) -> str | None:
        """Validate both Settings and FinancialRules TOML files before launch."""
        for path_str, label in ((settings_path, "Settings"), (rules_path, "FinancialRules")):
            err = _validate_profile_file(path_str, label)
            if err is not None:
                return err
        return None

    def start(
        self,
        settings_path: str,
        rules_path: str,
        *,
        open_browser: bool = True,
        configured_executable: str | None = None,
        prefer_global_cli: bool = False,
    ) -> StudioStateSnapshot:
        """Validate the active profile pair and launch Studio in server mode."""
        err = self._validate_profile_pair(settings_path, rules_path)
        if err is not None:
            self._last_validation_error = (
                "Studio could not start because the active Settings/FinancialRules profile is "
                f"invalid. {err}"
            )
            return StudioStateSnapshot(
                status=StudioStatus.FAILED,
                active_settings_path=settings_path or None,
                active_rules_path=rules_path or None,
                error_message=self._last_validation_error,
            )

        self._last_validation_error = None
        req = StudioLaunchRequest(
            settings_path=os.path.abspath(settings_path),
            rules_path=os.path.abspath(rules_path),
            open_browser_on_ready=open_browser,
            configured_executable=configured_executable,
            prefer_global_cli=prefer_global_cli,
        )
        return self._controller.start(req)

    def stop(self) -> StudioStateSnapshot:
        """Stop the managed Studio server process."""
        self._last_validation_error = None
        return self._controller.stop()

    def restart(
        self,
        settings_path: str,
        rules_path: str,
        *,
        open_browser: bool = True,
        configured_executable: str | None = None,
        prefer_global_cli: bool = False,
    ) -> StudioStateSnapshot:
        """Stop and relaunch Studio with the current active profile."""
        err = self._validate_profile_pair(settings_path, rules_path)
        if err is not None:
            stop_snap = self._controller.stop()
            if stop_snap.status != StudioStatus.STOPPED:
                return stop_snap
            self._last_validation_error = (
                "Studio could not restart because the active Settings/FinancialRules profile is "
                f"invalid. {err}"
            )
            return StudioStateSnapshot(
                status=StudioStatus.FAILED,
                active_settings_path=settings_path or None,
                active_rules_path=rules_path or None,
                error_message=self._last_validation_error,
            )

        self._last_validation_error = None
        req = StudioLaunchRequest(
            settings_path=os.path.abspath(settings_path),
            rules_path=os.path.abspath(rules_path),
            open_browser_on_ready=open_browser,
            configured_executable=configured_executable,
            prefer_global_cli=prefer_global_cli,
        )
        return self._controller.restart(req)

    def open_browser(self) -> bool:
        """Open the running Studio URL in the user's default browser."""
        return self._controller.open_browser()

    def drain_logs(self, max_items: int = 200) -> list[StudioLogLine]:
        """Drain buffered Studio stdout/stderr log lines."""
        return self._controller.drain_logs(max_items=max_items)

    def notify_profile_changed(self, settings_path: str, rules_path: str) -> StudioStateSnapshot:
        """Notify the controller that Core's active profile changed."""
        abs_settings = os.path.abspath(settings_path) if settings_path else ""
        abs_rules = os.path.abspath(rules_path) if rules_path else ""
        return self._controller.notify_profile_changed(abs_settings, abs_rules)

    def is_refresh_in_progress(self) -> bool:
        """Return True if the managed Studio runtime refresh interlock is currently held."""
        return self._controller.is_refresh_in_progress()

    def shutdown(self) -> bool:
        """Terminate any owned Studio process on Core shutdown; return True only if stopped."""
        self._last_validation_error = None
        return self._controller.shutdown()
