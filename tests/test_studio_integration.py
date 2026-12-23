# pyright: reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false
# pyright: reportPrivateUsage=false
# pyright: reportUnknownArgumentType=false
"""Focused integration tests for PFETL Core x Analytics Studio orchestration."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from filelock import FileLock

from personal_finance_etl.application.facade import PersonalFinanceEngine
from personal_finance_etl.application.operator import OperatorService
from personal_finance_etl.application.studio import StudioLifecycleService
from personal_finance_etl.contracts.operator import StudioHealth
from personal_finance_etl.contracts.studio import (
    StudioLaunchRequest,
    StudioRuntime,
    StudioStateSnapshot,
    StudioStatus,
)
from personal_finance_etl.infrastructure.preferences.repository import PreferencesManager
from personal_finance_etl.infrastructure.studio.process_service import (
    CORE_PARENT_EXE_ENV,
    CORE_PARENT_MODE_ENV,
    CORE_PARENT_PID_ENV,
    STUDIO_OWNER_ENV,
    STUDIO_OWNER_VALUE,
    StudioProcessService,
    _resolve_parent_core_env,
)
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
    captured_envs: list[dict[str, str] | None] = []
    procs: list[_FakeProcess] = []

    def _fake_popen(argv: list[str], **kwargs: Any) -> _FakeProcess:
        captured_argvs.append(argv)
        captured_envs.append(kwargs.get("env"))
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
        assert captured_envs[0] is not None
        assert captured_envs[0][STUDIO_OWNER_ENV] == STUDIO_OWNER_VALUE
        expected_mode = (
            "executable"
            if (getattr(sys, "frozen", False) or getattr(sys, "_MEIPASS", None))
            else "module"
        )
        assert captured_envs[0][CORE_PARENT_EXE_ENV] == os.path.abspath(sys.executable)
        assert captured_envs[0][CORE_PARENT_MODE_ENV] == expected_mode
        assert captured_envs[0][CORE_PARENT_PID_ENV] == str(os.getpid())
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


def test_process_service_refresh_lock_refuses_stop_restart_and_shutdown(tmp_path: Path) -> None:
    settings, rules = _write_profile(tmp_path, "locked")
    svc = StudioProcessService(runtime_dir=tmp_path / "rt")
    lock_path = svc._refresh_lock_path
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    proc = _FakeProcess(pid=999_999_995)
    runtime = StudioRuntime(
        pid=999_999_995,
        host="127.0.0.1",
        port=54321,
        health_url="http://127.0.0.1:54321/healthz",
        version="2.1.0",
        started_at="2026-12-23T00:00:00Z",
    )
    with svc._lock:
        svc._process = proc  # type: ignore[assignment]
        svc._runtime = runtime
        svc._status = StudioStatus.READY

    # Hold lock from an independent child process to prove cross-process OS semantics
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import sys, time; from filelock import FileLock; "
                "lk = FileLock(sys.argv[1], preserve_lock_file=True); "
                "lk.acquire(); print('LOCKED', flush=True); "
                "sys.stdin.readline(); lk.release()"
            ),
            str(lock_path),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "LOCKED"
        assert svc.is_refresh_in_progress() is True

        refused_stop = svc.stop()
        assert refused_stop.status == StudioStatus.READY
        assert refused_stop.error_message is not None
        assert "refresh" in refused_stop.error_message.lower()
        assert proc.terminated is False
        # Clean state is not permanently polluted
        assert svc.get_state().status == StudioStatus.READY
        assert svc.get_state().error_message is None

        with patch(
            "personal_finance_etl.infrastructure.studio.process_service.subprocess.Popen"
        ) as mock_popen:
            refused_restart = svc.restart(
                StudioLaunchRequest(settings_path=str(settings), rules_path=str(rules))
            )
            assert refused_restart.status == StudioStatus.READY
            mock_popen.assert_not_called()

        assert svc.shutdown() is False
        assert proc.terminated is False
    finally:
        if holder.stdin is not None:
            holder.stdin.write("\n")
            holder.stdin.flush()
        holder.wait(timeout=5.0)

    assert svc.is_refresh_in_progress() is False
    assert lock_path.exists()
    assert svc.shutdown() is True
    assert proc.terminated is True
    assert svc.get_state().status == StudioStatus.STOPPED
    assert lock_path.exists()


def test_lifecycle_service_invalid_restart_respects_stop_refusal(tmp_path: Path) -> None:
    ctrl = MagicMock()
    refusal = StudioStateSnapshot(
        status=StudioStatus.READY,
        error_message="Refresh in progress.",
    )
    ctrl.stop.return_value = refusal
    svc = StudioLifecycleService(controller=ctrl)

    result = svc.restart(str(tmp_path / "missing.toml"), str(tmp_path / "missing_rules.toml"))
    assert result is refusal
    ctrl.stop.assert_called_once()


def test_run_tab_guards_competing_actions_during_studio_refresh(
    tk_root: Any, tmp_path: Path
) -> None:
    settings, rules = _write_profile(tmp_path, "guard")
    engine = PersonalFinanceEngine()
    app_state = AppState(engine)
    app_state.set_active_config(str(settings))
    app_state.set_active_rules(str(rules))
    run_tab = RunTab(tk_root, engine=engine, app_state=app_state)

    with (
        patch.object(engine, "is_studio_refresh_in_progress", return_value=True),
        patch.object(engine, "run_pipeline_async") as mock_run,
        patch.object(engine, "snapshot_database") as mock_snap,
        patch.object(engine, "restore_database") as mock_restore,
    ):
        run_tab._start_pipeline()
        run_tab._snapshot_db()
        run_tab._restore_db()

    mock_run.assert_not_called()
    mock_snap.assert_not_called()
    mock_restore.assert_not_called()


def test_desktop_on_close_vetoes_when_shutdown_refused() -> None:
    from personal_finance_etl.presentation.desktop.app import DesktopApp

    fake_app = MagicMock()
    fake_app._config_tab = None
    fake_app._logs_tab = None
    fake_app.active_tab_id = "run"
    fake_app.geometry.return_value = "1020x740"
    fake_app.engine.shutdown_studio.return_value = False

    with patch("personal_finance_etl.presentation.desktop.app.messagebox.showwarning") as mock_warn:
        DesktopApp._on_close(fake_app)

    mock_warn.assert_called_once()
    fake_app.destroy.assert_not_called()


def test_refresh_lock_preserves_lock_file_after_release(tmp_path: Path) -> None:
    lock_file = tmp_path / "rt.refresh.lock"
    lk = FileLock(str(lock_file), preserve_lock_file=True)
    with lk:
        assert lock_file.exists()
    assert lock_file.exists()


def test_resolve_parent_core_env_modes_and_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_exe = tmp_path / "bin" / "PFETL.exe"
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_text("stub", encoding="utf-8")

    # 1. Non-frozen -> module mode
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    env_mod = _resolve_parent_core_env()
    assert env_mod == {
        CORE_PARENT_EXE_ENV: os.path.abspath(str(fake_exe)),
        CORE_PARENT_MODE_ENV: "module",
        CORE_PARENT_PID_ENV: str(os.getpid()),
    }

    # 2. Frozen via sys.frozen -> executable mode
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    env_frozen = _resolve_parent_core_env()
    assert env_frozen[CORE_PARENT_MODE_ENV] == "executable"
    assert env_frozen[CORE_PARENT_EXE_ENV] == os.path.abspath(str(fake_exe))
    assert env_frozen[CORE_PARENT_PID_ENV] == str(os.getpid())

    # 3. Frozen via _MEIPASS only -> executable mode
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "meipass"), raising=False)
    env_meipass = _resolve_parent_core_env()
    assert env_meipass[CORE_PARENT_MODE_ENV] == "executable"

    # 4. Stale inherited env vars are overwritten on start()
    settings, rules = _write_profile(tmp_path, "parent_override")
    svc = StudioProcessService(runtime_dir=tmp_path / "rt")
    monkeypatch.setenv(CORE_PARENT_EXE_ENV, "C:/stale/old.exe")
    monkeypatch.setenv(CORE_PARENT_MODE_ENV, "stale-mode")
    monkeypatch.setenv(CORE_PARENT_PID_ENV, "1")
    captured: list[dict[str, str]] = []

    def _capture_popen(_argv: list[str], **kwargs: Any) -> _FakeProcess:
        captured.append(kwargs["env"])
        return _FakeProcess(pid=999_999_998)

    with (
        patch(
            "personal_finance_etl.infrastructure.studio.process_service.resolve_studio_executable",
            return_value=StudioCommand(argv_prefix=["pfetl-studio-server"], source="test"),
        ),
        patch(
            "personal_finance_etl.infrastructure.studio.process_service.subprocess.Popen",
            side_effect=_capture_popen,
        ),
    ):
        svc.start(
            StudioLaunchRequest(
                settings_path=str(settings),
                rules_path=str(rules),
                open_browser_on_ready=False,
                startup_timeout_seconds=1.0,
            )
        )
        svc.stop()

    assert len(captured) == 1
    assert captured[0][STUDIO_OWNER_ENV] == STUDIO_OWNER_VALUE
    assert captured[0][CORE_PARENT_EXE_ENV] == os.path.abspath(str(fake_exe))
    assert captured[0][CORE_PARENT_MODE_ENV] == "executable"
    assert captured[0][CORE_PARENT_PID_ENV] == str(os.getpid())


def test_resolve_parent_core_env_preserves_venv_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base_python = tmp_path / "system" / "python.exe"
    base_python.parent.mkdir(parents=True)
    base_python.write_text("system-python", encoding="utf-8")

    venv_python = tmp_path / "venv" / "Scripts" / "python.exe"
    venv_python.parent.mkdir(parents=True)
    try:
        venv_python.symlink_to(base_python)
    except OSError:
        pytest.skip("OS policy does not allow creating symlinks in this environment")

    monkeypatch.setattr(sys, "executable", str(venv_python))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)

    env = _resolve_parent_core_env()
    assert env[CORE_PARENT_EXE_ENV] == os.path.abspath(str(venv_python))
    assert env[CORE_PARENT_EXE_ENV] != str(base_python.resolve())
    assert env[CORE_PARENT_MODE_ENV] == "module"
    assert env[CORE_PARENT_PID_ENV] == str(os.getpid())

