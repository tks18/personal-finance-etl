# pyright: reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false
# pyright: reportPrivateUsage=false
# pyright: reportUnknownArgumentType=false
"""Focused integration tests for PFETL Core x Analytics Studio orchestration."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from personal_finance_etl.application.facade import PersonalFinanceEngine
from personal_finance_etl.application.operator import OperatorService
from personal_finance_etl.application.studio import StudioLifecycleService
from personal_finance_etl.contracts.operator import StudioHealth
from personal_finance_etl.contracts.studio import (
    StudioLaunchRequest,
    StudioStatus,
)
from personal_finance_etl.infrastructure.preferences.repository import PreferencesManager
from personal_finance_etl.infrastructure.studio.process_service import StudioProcessService
from personal_finance_etl.infrastructure.studio.resolver import (
    StudioCommand,
    resolve_studio_executable,
)
from personal_finance_etl.presentation.desktop.logs_tab import LogsTab
from personal_finance_etl.presentation.desktop.run_tab import RunTab
from personal_finance_etl.presentation.desktop.state import AppState


def _write_profile(tmp_path: Path, name: str = "a") -> tuple[Path, Path]:
    settings = tmp_path / f"settings_{name}.toml"
    rules = tmp_path / f"rules_{name}.toml"
    settings.write_text('[database]\ntarget_db_base_path = "."\n', encoding="utf-8")
    rules.write_text('[accounts]\nchecking = "1000"\n', encoding="utf-8")
    return settings, rules


class _FakePipe:
    def __init__(self, lines: list[str]) -> None:
        self._lines = list(lines)
        self._idx = 0

    def readline(self) -> str:
        if self._idx < len(self._lines):
            val = self._lines[self._idx]
            self._idx += 1
            return val
        return ""

    def close(self) -> None:
        return None


class _FakeProcess:
    def __init__(
        self,
        *,
        pid: int = 999_999_991,
        stdout_lines: list[str] | None = None,
        stderr_lines: list[str] | None = None,
        exit_after_polls: int | None = None,
        exit_code: int = 0,
    ) -> None:
        self.pid = pid
        self.stdout = _FakePipe(stdout_lines or [])
        self.stderr = _FakePipe(stderr_lines or [])
        self._exit_after_polls = exit_after_polls
        self._exit_code = exit_code
        self._poll_count = 0
        self._returncode: int | None = None
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        if self._returncode is not None:
            return self._returncode
        self._poll_count += 1
        if self._exit_after_polls is not None and self._poll_count >= self._exit_after_polls:
            self._returncode = self._exit_code
        return self._returncode

    def terminate(self) -> None:
        self.terminated = True
        self._returncode = 0

    def kill(self) -> None:
        self.killed = True
        self._returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        _ = timeout
        if self._returncode is None:
            self._returncode = 0
        return self._returncode


def test_resolver_frozen_respects_user_and_global_cli_and_bundled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe_dir = tmp_path / "dist"
    studio_dir = exe_dir / "studio"
    studio_dir.mkdir(parents=True)
    bundled_exe = studio_dir / (
        "pfetl-analytics-studio.exe" if sys.platform == "win32" else "pfetl-analytics-studio"
    )
    bundled_exe.write_text("stub", encoding="utf-8")
    custom_exe = tmp_path / "custom-studio.exe"
    custom_exe.write_text("stub", encoding="utf-8")

    def _fake_which(_name: str) -> str:
        return "/usr/bin/pfetl-studio-server"

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "pfetl.exe"))
    monkeypatch.setattr("shutil.which", _fake_which)

    # Explicit user-selected executable wins when prefer_global_cli is False
    cmd_custom = resolve_studio_executable(configured_path=str(custom_exe), prefer_global_cli=False)
    assert cmd_custom is not None
    assert cmd_custom.source == "user-selected"

    # Global CLI wins when prefer_global_cli is True
    cmd_global = resolve_studio_executable(configured_path=str(custom_exe), prefer_global_cli=True)
    assert cmd_global is not None
    assert cmd_global.source == "global-cli"

    # Sibling bundled studio/ exe works in Auto mode when prefer_global_cli is False
    cmd_bundled = resolve_studio_executable(configured_path=None, prefer_global_cli=False)
    assert cmd_bundled is not None
    assert cmd_bundled.source == "bundled"
    assert cmd_bundled.argv_prefix == [str(bundled_exe), "--cli"]


def test_resolver_supports_custom_and_global_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)

    custom_exe = tmp_path / "pfetl-analytics-studio.exe"
    custom_exe.write_text("stub", encoding="utf-8")

    cmd_custom = resolve_studio_executable(configured_path=str(custom_exe))
    assert cmd_custom is not None
    assert cmd_custom.source == "user-selected"
    assert cmd_custom.argv_prefix == [str(custom_exe), "--cli"]

    def _fake_which_global(name: str) -> str | None:
        return "C:/global/pfetl-studio-server.exe" if name == "pfetl-studio-server" else None

    monkeypatch.setattr("shutil.which", _fake_which_global)
    cmd_global = resolve_studio_executable(configured_path=None, prefer_global_cli=True)
    assert cmd_global is not None
    assert cmd_global.source == "global-cli"
    assert cmd_global.argv_prefix == ["C:/global/pfetl-studio-server.exe"]


def test_preferences_remembers_recent_studio_executables_and_global_flag(tmp_path: Path) -> None:
    prefs = PreferencesManager(str(tmp_path / "prefs.json"))
    exe1 = tmp_path / "studio_1.exe"
    exe2 = tmp_path / "studio_2.exe"
    exe1.write_text("1", encoding="utf-8")
    exe2.write_text("2", encoding="utf-8")

    prefs.set_active_studio_executable(str(exe1))
    prefs.set_active_studio_executable(str(exe2))
    prefs.set_studio_prefer_global_cli(True)

    assert prefs.get_active_studio_executable() == str(exe2)
    assert prefs.get_recent_studio_executables() == [str(exe2), str(exe1)]
    assert prefs.get_studio_prefer_global_cli() is True

    prefs.set_active_studio_executable(None)
    assert prefs.get_active_studio_executable() is None
    assert prefs.get_recent_studio_executables() == [str(exe2), str(exe1)]


def test_process_service_missing_executable(tmp_path: Path) -> None:
    settings, rules = _write_profile(tmp_path)
    svc = StudioProcessService(runtime_dir=tmp_path / "rt")
    with patch(
        "personal_finance_etl.infrastructure.studio.process_service.resolve_studio_executable",
        return_value=None,
    ):
        snap = svc.start(StudioLaunchRequest(settings_path=str(settings), rules_path=str(rules)))
    assert snap.status == StudioStatus.FAILED
    assert snap.error_message == "Analytics Studio is not installed/bundled."


def test_process_service_launch_health_logs_stop_and_restart(tmp_path: Path) -> None:
    settings_a, rules_a = _write_profile(tmp_path, "a")
    settings_b, rules_b = _write_profile(tmp_path, "b")
    rt_dir = tmp_path / "rt"
    svc = StudioProcessService(runtime_dir=rt_dir)

    captured_argvs: list[list[str]] = []
    procs: list[_FakeProcess] = []

    def _fake_popen(argv: list[str], **_kwargs: Any) -> _FakeProcess:
        captured_argvs.append(argv)
        rt_idx = argv.index("--runtime-file") + 1
        rt_path = Path(argv[rt_idx])
        rt_path.parent.mkdir(parents=True, exist_ok=True)
        rt_path.write_text(
            json.dumps(
                {
                    "pid": 999_999_992,
                    "host": "127.0.0.1",
                    "port": 51234,
                    "health_url": "http://127.0.0.1:51234/healthz",
                    "version": "1.1.0",
                    "started_at": "2026-11-28T12:00:00Z",
                }
            ),
            encoding="utf-8",
        )
        proc = _FakeProcess(
            pid=999_999_992,
            stdout_lines=["Studio listening on 127.0.0.1:51234\n"],
            stderr_lines=["WARN sample stderr line\n"],
        )
        procs.append(proc)
        return proc

    with (
        patch(
            "personal_finance_etl.infrastructure.studio.process_service.resolve_studio_executable",
            return_value=StudioCommand(argv_prefix=["pfetl-studio-server"], source="test"),
        ),
        patch(
            "personal_finance_etl.infrastructure.studio.process_service.subprocess.Popen",
            side_effect=_fake_popen,
        ),
        patch(
            "personal_finance_etl.infrastructure.studio.process_service._probe_healthz",
            return_value={"status": "ready", "app": "pfetl-analytics-studio", "version": "1.1.0"},
        ),
        patch(
            "personal_finance_etl.infrastructure.studio.process_service.webbrowser.open",
            return_value=True,
        ) as mock_browser,
    ):
        snap = svc.start(
            StudioLaunchRequest(
                settings_path=str(settings_a),
                rules_path=str(rules_a),
                open_browser_on_ready=True,
                startup_timeout_seconds=3.0,
            )
        )
        assert snap.status == StudioStatus.STARTING
        assert "--no-browser" in captured_argvs[0]
        assert str(settings_a) in captured_argvs[0]
        assert str(rules_a) in captured_argvs[0]

        for _ in range(40):
            state = svc.get_state()
            if state.status == StudioStatus.READY:
                break
            time.sleep(0.05)

        ready = svc.get_state()
        assert ready.status == StudioStatus.READY
        assert ready.runtime is not None
        assert ready.runtime.port == 51234
        assert ready.runtime.version == "1.1.0"
        mock_browser.assert_called_once_with("http://127.0.0.1:51234")

        # Profile change marks restart_required
        changed = svc.notify_profile_changed(str(settings_b), str(rules_b))
        assert changed.restart_required is True

        # Logs captured
        logs = svc.drain_logs()
        streams = {entry.stream for entry in logs}
        assert "stdout" in streams
        assert "stderr" in streams

        # Restart launches with profile B
        svc.restart(
            StudioLaunchRequest(
                settings_path=str(settings_b),
                rules_path=str(rules_b),
                open_browser_on_ready=False,
                startup_timeout_seconds=3.0,
            )
        )
        assert procs[0].terminated is True
        assert str(settings_b) in captured_argvs[1]

        stopped = svc.stop()
        assert stopped.status == StudioStatus.STOPPED


def test_process_service_timeout_and_unexpected_exit(tmp_path: Path) -> None:
    settings, rules = _write_profile(tmp_path)
    svc = StudioProcessService(runtime_dir=tmp_path / "rt")

    def _fake_popen_timeout(_argv: list[str], **_kwargs: Any) -> _FakeProcess:
        return _FakeProcess(stderr_lines=["startup hung\n"])

    with (
        patch(
            "personal_finance_etl.infrastructure.studio.process_service.resolve_studio_executable",
            return_value=StudioCommand(argv_prefix=["pfetl-studio-server"], source="test"),
        ),
        patch(
            "personal_finance_etl.infrastructure.studio.process_service.subprocess.Popen",
            side_effect=_fake_popen_timeout,
        ),
    ):
        svc.start(
            StudioLaunchRequest(
                settings_path=str(settings),
                rules_path=str(rules),
                startup_timeout_seconds=0.3,
                open_browser_on_ready=False,
            )
        )
        for _ in range(30):
            if svc.get_state().status == StudioStatus.FAILED:
                break
            time.sleep(0.1)
        assert svc.get_state().status == StudioStatus.FAILED

    # Unexpected exit after READY
    proc_die = _FakeProcess(stderr_lines=["boom\n"], exit_after_polls=2, exit_code=2)
    with svc._lock:
        svc._process = proc_die  # type: ignore[assignment]
        svc._status = StudioStatus.READY
    assert svc.get_state().status == StudioStatus.READY  # poll 1
    failed = svc.get_state()  # poll 2 -> exits
    assert failed.status == StudioStatus.FAILED
    assert failed.last_exit_code == 2


def test_lifecycle_service_validates_profile(tmp_path: Path) -> None:
    ctrl = MagicMock()
    svc = StudioLifecycleService(controller=ctrl)
    snap = svc.start(str(tmp_path / "missing.toml"), "")
    assert snap.status == StudioStatus.FAILED
    assert "invalid" in (snap.error_message or "").lower()
    ctrl.start.assert_not_called()


def test_desktop_studio_card_states_and_logs_subtab(tk_root: Any, tmp_path: Path) -> None:
    settings, rules = _write_profile(tmp_path)
    engine = PersonalFinanceEngine()
    app_state = AppState(engine)
    app_state.set_active_config(str(settings))
    app_state.set_active_rules(str(rules))

    run_tab = RunTab(tk_root, engine=engine, app_state=app_state)
    logs_tab = LogsTab(tk_root, engine=engine, app_state=app_state)

    assert run_tab.run_studio_start_btn.cget("state") == "normal"
    assert run_tab.run_studio_open_btn.cget("state") == "disabled"
    assert run_tab.run_studio_exe_var.get() == "Auto (Global CLI / Installed)"
    assert run_tab.run_studio_browse_btn.cget("state") == "normal"

    logs_tab.show_studio_logs()
    assert logs_tab.active_subtab == "studio"
    logs_tab._clear_studio_logs()
    assert logs_tab.studio_logs_box.get("1.0", "end").strip() == ""


def test_doctor_includes_analytics_studio_health_check() -> None:
    inspector = MagicMock()
    inspector.discover_config_path.return_value = None
    inspector.discover_rules_path.return_value = None
    inspector.probe_market_data_provider.return_value = True
    inspector.check_studio_health.return_value = StudioHealth(
        available=True,
        source="global-cli",
        command_preview="pfetl-studio-server",
    )

    svc = OperatorService(inspector=inspector)
    report = svc.run_doctor()
    studio_checks = [c for c in report.checks if c.name == "Analytics Studio"]
    assert len(studio_checks) == 1
    assert studio_checks[0].status == "PASS"

    inspector.check_studio_health.return_value = StudioHealth(
        available=False,
        source=None,
        command_preview=None,
        error_message="Missing studio",
    )
    report_missing = svc.run_doctor()
    studio_warn = [c for c in report_missing.checks if c.name == "Analytics Studio"]
    assert len(studio_warn) == 1
    assert studio_warn[0].status == "WARN"

