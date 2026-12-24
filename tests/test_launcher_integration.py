# pyright: reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false
# pyright: reportPrivateUsage=false
# pyright: reportUnknownArgumentType=false
"""Focused integration tests for pfetl CLI/GUI entrypoints and module dispatch."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from personal_finance_etl.application.facade import PersonalFinanceEngine
from personal_finance_etl.contracts.observability import (
    DiagnosticSeverity,
    EventCode,
    EventOutcome,
    ObservabilityEvent,
    PresentationKind,
)
from personal_finance_etl.presentation.cli.app import _run_etl_progress, main_cli
from personal_finance_etl.presentation.desktop.app import DesktopApp
from personal_finance_etl.presentation.desktop.state import AppState
from personal_finance_etl.presentation.launcher import build_argument_parser, main


def _write_toml_pair(base_dir: Path, stem: str = "profile") -> tuple[Path, Path]:
    base_dir.mkdir(parents=True, exist_ok=True)
    cfg = base_dir / f"{stem}_settings.toml"
    rules = base_dir / f"{stem}_rules.toml"
    cfg.write_text('[database]\ntarget_db_base_path = "."\n', encoding="utf-8")
    rules.write_text('[accounts]\nchecking = "1000"\n', encoding="utf-8")
    return cfg, rules


def test_parser_supports_legacy_and_gui_subcommand() -> None:
    parser = build_argument_parser()

    args_naked = parser.parse_args([])
    assert args_naked.command is None
    assert args_naked.gui is False

    args_legacy_gui = parser.parse_args(["--gui"])
    assert args_legacy_gui.gui is True

    args_gui = parser.parse_args(["gui", "--config", "a.toml", "--rules", "b.toml"])
    assert args_gui.command == "gui"
    assert args_gui.config == "a.toml"
    assert args_gui.rules == "b.toml"

    args_run = parser.parse_args(["run", "-c", "a.toml", "-r", "b.toml", "--cron"])
    assert args_run.command == "run"
    assert args_run.cron is True

    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--definitely-unknown-flag"])
    assert exc.value.code != 0


def test_launcher_gui_requires_both_or_neither_without_initializing_tk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg, _ = _write_toml_pair(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pfetl", "gui", "--config", str(cfg)])
    with patch("personal_finance_etl.presentation.desktop.app.DesktopApp") as mock_desktop:
        with pytest.raises(SystemExit) as exc:
            main()
    assert exc.value.code == 2
    mock_desktop.assert_not_called()
    assert "both --config and --rules" in capsys.readouterr().err


def test_launcher_gui_rejects_missing_file_without_initializing_tk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg, _ = _write_toml_pair(tmp_path)
    missing_rules = tmp_path / "does_not_exist.toml"
    monkeypatch.setattr(
        sys, "argv", ["pfetl", "gui", "--config", str(cfg), "--rules", str(missing_rules)]
    )
    with patch("personal_finance_etl.presentation.desktop.app.DesktopApp") as mock_desktop:
        with pytest.raises(SystemExit) as exc:
            main()
    assert exc.value.code == 1
    mock_desktop.assert_not_called()
    assert "does not exist" in capsys.readouterr().err


def test_launcher_gui_accepts_unicode_and_spaces_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unicode_dir = tmp_path / "Finances ₹ 2026"
    cfg, rules = _write_toml_pair(unicode_dir, "my profile")
    monkeypatch.setattr(
        sys, "argv", ["pfetl", "gui", "--config", str(cfg), "--rules", str(rules)]
    )
    mock_app = MagicMock()
    with patch(
        "personal_finance_etl.presentation.desktop.app.DesktopApp", return_value=mock_app
    ) as mock_desktop:
        main()
    mock_desktop.assert_called_once_with(
        initial_config_path=os.path.abspath(str(cfg)),
        initial_rules_path=os.path.abspath(str(rules)),
    )
    mock_app.mainloop.assert_called_once()


def test_launcher_gui_allows_syntactically_invalid_readable_toml_for_editor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = tmp_path / "broken_settings.toml"
    rules = tmp_path / "broken_rules.toml"
    cfg.write_text("not valid toml === [", encoding="utf-8")
    rules.write_text("also broken === [", encoding="utf-8")
    monkeypatch.setattr(
        sys, "argv", ["pfetl", "gui", "--config", str(cfg), "--rules", str(rules)]
    )
    mock_app = MagicMock()
    with patch(
        "personal_finance_etl.presentation.desktop.app.DesktopApp", return_value=mock_app
    ) as mock_desktop:
        main()
    mock_desktop.assert_called_once()
    mock_app.mainloop.assert_called_once()


def test_app_state_explicit_pair_overrides_recents(tmp_path: Path) -> None:
    recent_cfg, recent_rules = _write_toml_pair(tmp_path, "recent")
    target_cfg, target_rules = _write_toml_pair(tmp_path, "target")

    engine = MagicMock(spec=PersonalFinanceEngine)
    engine.get_recent_configs.return_value = [str(recent_cfg)]
    engine.get_recent_rules.return_value = [str(recent_rules)]

    state = AppState(
        engine,
        initial_config_path=str(target_cfg),
        initial_rules_path=str(target_rules),
    )
    assert state.active_config_path == str(target_cfg)
    assert state.active_rules_path == str(target_rules)


def test_desktop_app_rejects_invalid_explicit_pair_before_tk(tmp_path: Path) -> None:
    cfg, _ = _write_toml_pair(tmp_path)
    with pytest.raises(ValueError, match="both initial_config_path and initial_rules_path"):
        DesktopApp(initial_config_path=str(cfg), initial_rules_path=None)

    with pytest.raises(ValueError, match="does not exist"):
        DesktopApp(initial_config_path=str(cfg), initial_rules_path=str(tmp_path / "missing.toml"))


def test_cli_cron_rejects_missing_empty_malformed_and_tmp_inputs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    parser = build_argument_parser()

    # 1. Missing args
    args_missing = parser.parse_args(["run", "--cron"])
    with pytest.raises(SystemExit) as exc:
        main_cli(args_missing)
    assert exc.value.code == 2
    assert "requires explicit --config and --rules" in capsys.readouterr().err

    # 2. Empty file
    cfg_empty = tmp_path / "empty.toml"
    cfg_empty.write_text("   \n", encoding="utf-8")
    _, rules_ok = _write_toml_pair(tmp_path, "ok")
    args_empty = parser.parse_args(["run", "-c", str(cfg_empty), "-r", str(rules_ok), "--cron"])
    with pytest.raises(SystemExit) as exc:
        main_cli(args_empty)
    assert exc.value.code == 1
    assert "empty" in capsys.readouterr().err.lower()

    # 3. Malformed TOML
    cfg_bad = tmp_path / "bad.toml"
    cfg_bad.write_text("[broken", encoding="utf-8")
    args_bad = parser.parse_args(["run", "-c", str(cfg_bad), "-r", str(rules_ok), "--cron"])
    with pytest.raises(SystemExit) as exc:
        main_cli(args_bad)
    assert exc.value.code == 1
    assert "invalid" in capsys.readouterr().err.lower()

    # 4. Mid-save .tmp marker
    cfg_mid, _ = _write_toml_pair(tmp_path, "midsave")
    Path(f"{cfg_mid}.tmp").write_text("saving", encoding="utf-8")
    args_tmp = parser.parse_args(["run", "-c", str(cfg_mid), "-r", str(rules_ok), "--cron"])
    with pytest.raises(SystemExit) as exc:
        main_cli(args_tmp)
    assert exc.value.code == 1
    assert "mid-save" in capsys.readouterr().err.lower()


def test_run_etl_progress_does_not_overwrite_failure_with_completion() -> None:
    def _fake_run_async(
        _cfg: str, _rules: str, on_status: Any
    ) -> threading.Thread:
        def _worker() -> None:
            on_status(
                ObservabilityEvent.create(
                    event_code=EventCode.RUN_FAILED,
                    message="Pipeline failed.",
                    severity=DiagnosticSeverity.ERROR,
                    outcome=EventOutcome.FAILED,
                    presentation_kind=PresentationKind.FAILURE,
                )
            )
            on_status(
                ObservabilityEvent.create(
                    event_code=EventCode.RUN_COMPLETED,
                    message="Synthetic completion.",
                    severity=DiagnosticSeverity.INFO,
                    outcome=EventOutcome.COMPLETED,
                    presentation_kind=PresentationKind.PROGRESS,
                )
            )

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        return t

    engine = MagicMock(spec=PersonalFinanceEngine)
    engine.run_pipeline_async.side_effect = _fake_run_async
    assert _run_etl_progress(engine, "a.toml", "b.toml") is False


def test_module_mode_version_and_cron_no_stdin_smoke() -> None:
    ver_proc = subprocess.run(
        [sys.executable, "-m", "personal_finance_etl", "--version"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert ver_proc.returncode == 0
    assert ver_proc.stdout.strip().startswith("pfetl v")
    assert "unknown" not in ver_proc.stdout.lower()

    fail_proc = subprocess.run(
        [sys.executable, "-m", "personal_finance_etl", "run", "--cron"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert fail_proc.returncode != 0
    assert "requires explicit --config and --rules" in fail_proc.stderr
