# pyright: reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false
# pyright: reportPrivateUsage=false
# pyright: reportUnknownArgumentType=false
"""Tests for lazy startup imports, frozen resource isolation, dual bundles, and PE checks."""

from __future__ import annotations

import importlib.util
import json
import os
import struct
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import personal_finance_etl
from personal_finance_etl.contracts.studio import StudioLaunchRequest, StudioStatus
from personal_finance_etl.infrastructure.filesystem.paths import resource_path
from personal_finance_etl.infrastructure.studio.process_service import (
    CORE_PARENT_EXE_ENV,
    CORE_PARENT_MODE_ENV,
    CORE_PARENT_PID_ENV,
    StudioProcessService,
    _resolve_parent_command_executable,
    _resolve_parent_core_env,
    _shutdown_service_on_exit,
)
from personal_finance_etl.infrastructure.studio.resolver import (
    StudioBundleError,
    StudioCommand,
    discover_studio_executables,
    resolve_studio_executable,
)


def _load_windows_packaging() -> object:
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "windows_packaging.py"
    spec = importlib.util.spec_from_file_location("windows_packaging", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_win_pkg = _load_windows_packaging()
PE_SUBSYSTEM_WINDOWS_CUI: int = getattr(_win_pkg, "PE_SUBSYSTEM_WINDOWS_CUI")
PE_SUBSYSTEM_WINDOWS_GUI: int = getattr(_win_pkg, "PE_SUBSYSTEM_WINDOWS_GUI")
read_pe_subsystem = getattr(_win_pkg, "read_pe_subsystem")


def _write_synthetic_pe(path: Path, subsystem: int) -> None:
    """Create a minimal synthetic PE header file carrying the specified subsystem code."""
    buf = bytearray(256)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, 0x80)
    buf[0x80:0x84] = b"PE\x00\x00"
    opt = 0x80 + 24
    struct.pack_into("<H", buf, opt, 0x20B)  # PE32+
    struct.pack_into("<H", buf, opt + 68, subsystem)
    path.write_bytes(bytes(buf))


def test_lazy_package_exports_and_unknown_attr() -> None:
    assert "PersonalFinanceEngine" in dir(personal_finance_etl)
    assert "DesktopApp" in dir(personal_finance_etl)
    assert "main_cli" in dir(personal_finance_etl)
    assert "run_app" in dir(personal_finance_etl)
    with pytest.raises(AttributeError):
        getattr(personal_finance_etl, "DoesNotExistExport")


@pytest.mark.parametrize(
    "snippet",
    [
        "import json, sys, personal_finance_etl; print(json.dumps(sorted(sys.modules)))",
        "import json, sys; from personal_finance_etl.presentation.launcher import build_argument_parser; build_argument_parser(); print(json.dumps(sorted(sys.modules)))",
    ],
)
def test_package_and_parser_import_stay_lightweight(snippet: str) -> None:
    proc = subprocess.run(
        [sys.executable, "-c", snippet],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=True,
    )
    loaded = set(json.loads(proc.stdout))
    forbidden = {
        "polars",
        "pandas",
        "duckdb",
        "customtkinter",
        "personal_finance_etl.application.facade",
        "personal_finance_etl.presentation.desktop.app",
    }
    assert loaded.isdisjoint(forbidden), f"Heavy modules loaded eagerly: {loaded & forbidden}"


@pytest.mark.parametrize("flag", [["--version"], ["--help"], ["run", "--help"], ["gui", "--help"]])
def test_cli_probe_commands_exit_zero_quickly(flag: list[str]) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "personal_finance_etl", *flag],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stdout.strip()


def test_frozen_resource_path_never_falls_back_to_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle_dir = tmp_path / "bundle"
    meipass_dir = bundle_dir / "_internal"
    meipass_dir.mkdir(parents=True)
    target = meipass_dir / "presentation" / "assets" / "logo.ico"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"icon")

    rogue_cwd = tmp_path / "caller_cwd"
    rogue_asset = rogue_cwd / "presentation" / "assets" / "logo.ico"
    rogue_asset.parent.mkdir(parents=True)
    rogue_asset.write_bytes(b"rogue")

    monkeypatch.chdir(rogue_cwd)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass_dir), raising=False)
    monkeypatch.setattr(sys, "executable", str(bundle_dir / "PFETL.exe"))

    resolved = resource_path("presentation/assets/logo.ico")
    assert Path(resolved).resolve() == target.resolve()
    assert Path(resolved).resolve() != rogue_asset.resolve()

    missing = resource_path("presentation/assets/nonexistent.ico")
    assert str(meipass_dir) in missing
    assert str(rogue_cwd) not in missing


def test_parent_command_endpoint_maps_desktop_exe_to_sibling_console(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle_dir = tmp_path / "PFETL"
    (bundle_dir / "_internal").mkdir(parents=True)
    desktop_exe = bundle_dir / "PFETL Desktop.exe"
    console_exe = bundle_dir / "PFETL.exe"
    desktop_exe.write_bytes(b"gui")
    console_exe.write_bytes(b"cli")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir / "_internal"), raising=False)
    monkeypatch.setattr(sys, "executable", str(desktop_exe))

    assert _resolve_parent_command_executable() == str(console_exe)
    env = _resolve_parent_core_env()
    assert env[CORE_PARENT_EXE_ENV] == str(console_exe)
    assert env[CORE_PARENT_MODE_ENV] == "executable"
    assert env[CORE_PARENT_PID_ENV] == str(os.getpid())

    # Missing console sibling must fail closed instead of exporting windowed EXE
    console_exe.unlink()
    with pytest.raises(RuntimeError, match="missing console executable"):
        _resolve_parent_command_executable()


def test_process_service_start_reports_failed_on_incomplete_studio_bundle(tmp_path: Path) -> None:
    settings = tmp_path / "settings.toml"
    rules = tmp_path / "rules.toml"
    settings.write_text('[database]\ntarget_db_base_path = "."\n', encoding="utf-8")
    rules.write_text('[accounts]\nchecking = "1000"\n', encoding="utf-8")
    svc = StudioProcessService(runtime_dir=tmp_path / "rt")

    with patch(
        "personal_finance_etl.infrastructure.studio.process_service.resolve_studio_executable",
        side_effect=StudioBundleError("Incomplete Studio bundle"),
    ):
        snap = svc.start(StudioLaunchRequest(settings_path=str(settings), rules_path=str(rules)))

    assert snap.status == StudioStatus.FAILED
    assert "Incomplete Studio bundle" in (snap.error_message or "")


def test_resolver_normalizes_dual_bundle_and_errors_when_incomplete(tmp_path: Path) -> None:
    bundle_dir = tmp_path / "studio_bundle"
    (bundle_dir / "_internal").mkdir(parents=True)
    windowed_exe = bundle_dir / "PFETL Analytics Studio.exe"
    console_exe = bundle_dir / "pfetl-studio.exe"
    windowed_exe.write_bytes(b"gui")
    console_exe.write_bytes(b"cli")

    cmd = resolve_studio_executable(configured_path=str(windowed_exe))
    assert cmd is not None
    assert cmd.argv_prefix == [str(console_exe), "--cli"]
    assert cmd.source == "user-selected"

    # Removing console sibling raises StudioBundleError instead of falling through to PATH
    console_exe.unlink()
    with pytest.raises(StudioBundleError, match="missing console executable"):
        resolve_studio_executable(configured_path=str(windowed_exe))

    # Legacy standalone windowed executable without _internal remains supported
    legacy_dir = tmp_path / "legacy_studio"
    legacy_dir.mkdir()
    legacy_exe = legacy_dir / "PFETL Analytics Studio.exe"
    legacy_exe.write_bytes(b"legacy")
    legacy_cmd = resolve_studio_executable(configured_path=str(legacy_exe))
    assert legacy_cmd is not None
    assert legacy_cmd.argv_prefix == [str(legacy_exe), "--cli"]


def test_stop_uses_runtime_file_pid_during_starting_race(tmp_path: Path) -> None:
    rt_dir = tmp_path / "rt"
    rt_dir.mkdir()
    svc = StudioProcessService(runtime_dir=rt_dir)
    svc._runtime_file.write_text(
        json.dumps(
            {
                "pid": 888_777,
                "host": "127.0.0.1",
                "port": 55555,
                "health_url": "http://127.0.0.1:55555/healthz",
                "version": "2.1.3",
                "started_at": "2026-12-24T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    with svc._lock:
        svc._process = fake_proc
        svc._runtime = None
        svc._status = StudioStatus.STARTING

    with patch.object(svc, "_terminate_process") as mock_term:
        stopped = svc.stop()

    assert stopped.status == StudioStatus.STOPPED
    mock_term.assert_called_once()
    passed_runtime = mock_term.call_args.kwargs["runtime"]
    assert passed_runtime is not None
    assert passed_runtime.pid == 888_777


def test_atexit_shutdown_helper_calls_shutdown() -> None:
    import weakref

    svc = StudioProcessService()
    with patch.object(svc, "shutdown", return_value=True) as mock_shutdown:
        _shutdown_service_on_exit(weakref.ref(svc))
    mock_shutdown.assert_called_once()


def test_read_pe_subsystem_distinguishes_console_and_gui(tmp_path: Path) -> None:
    console_exe = tmp_path / "PFETL.exe"
    gui_exe = tmp_path / "PFETL Desktop.exe"
    _write_synthetic_pe(console_exe, PE_SUBSYSTEM_WINDOWS_CUI)
    _write_synthetic_pe(gui_exe, PE_SUBSYSTEM_WINDOWS_GUI)
    assert read_pe_subsystem(console_exe) == PE_SUBSYSTEM_WINDOWS_CUI
    assert read_pe_subsystem(gui_exe) == PE_SUBSYSTEM_WINDOWS_GUI


def test_discover_studio_executables_deduplicates_and_skips_missing(tmp_path: Path) -> None:
    installed_exe = tmp_path / "installed" / "bin" / "pfetl-studio.exe"
    path_exe = tmp_path / "path" / "pfetl-studio-server.exe"
    recent_exe = tmp_path / "custom" / "pfetl-studio.exe"
    missing_exe = tmp_path / "gone" / "pfetl-studio.exe"
    for p in (installed_exe, path_exe, recent_exe):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"stub")

    with (
        patch(
            "personal_finance_etl.infrastructure.studio.resolver._resolve_installed_registry",
            return_value=StudioCommand(
                argv_prefix=[str(installed_exe), "--cli"], source="installed-registry"
            ),
        ),
        patch(
            "personal_finance_etl.infrastructure.studio.resolver._resolve_default_installed",
            return_value=StudioCommand(
                argv_prefix=[str(installed_exe), "--cli"], source="installed-default"
            ),
        ),
        patch(
            "personal_finance_etl.infrastructure.studio.resolver._resolve_global_cli",
            return_value=StudioCommand(argv_prefix=[str(path_exe)], source="global-cli"),
        ),
        patch(
            "personal_finance_etl.infrastructure.studio.resolver._resolve_installed_package",
            return_value=None,
        ),
        patch(
            "personal_finance_etl.infrastructure.studio.resolver._resolve_dev_sibling",
            return_value=None,
        ),
    ):
        found = discover_studio_executables([str(installed_exe), str(recent_exe), str(missing_exe)])

    paths = [item.executable_path for item in found]
    assert paths == [str(installed_exe), str(path_exe), str(recent_exe)]
    assert found[0].label.startswith("[Installed]")
    assert found[1].label.startswith("[PATH]")
    assert found[2].label.startswith("[Recent]")


def test_job_handle_released_on_unexpected_exit(tmp_path: Path) -> None:
    svc = StudioProcessService(runtime_dir=tmp_path / "rt")
    dead_proc = MagicMock()
    dead_proc.poll.return_value = 3
    with svc._lock:
        svc._process = dead_proc
        svc._status = StudioStatus.READY
        svc._job_handle = 12345

    with patch(
        "personal_finance_etl.infrastructure.studio.process_service._close_win32_handle"
    ) as mock_close:
        state = svc.get_state()

    assert state.status == StudioStatus.FAILED
    assert state.last_exit_code == 3
    assert svc._job_handle is None
    mock_close.assert_called_once_with(12345)


def test_installer_script_enforces_safe_path_and_upgrade_guards() -> None:
    iss_path = Path(__file__).resolve().parents[1] / "packaging" / "windows" / "core.iss"
    text = iss_path.read_text(encoding="utf-8")
    assert "CloseApplications=no" in text
    assert "[InstallDelete]" not in text
    assert "RegQueryValueExW" in text
    assert "ExpandEnvironmentStringsW" in text
    assert "CreateToolhelp32Snapshot" in text
    assert "RemoveOwnedTokenOnce" in text
