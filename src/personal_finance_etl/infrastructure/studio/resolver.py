"""Executable resolver for PFETL Analytics Studio across runtime environments.

Owns
----
- Resolving the Studio server command across PyInstaller packaged distributions,
  user-selected executable paths, global PyPI CLI installs, installed Python packages,
  and sibling development workspaces.

Does not own
-------------
- Subprocess launching or health polling (owned by process_service).
- Preference persistence (owned by infrastructure.preferences).
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

__all__ = ["StudioCommand", "resolve_studio_executable"]

_STUDIO_EXE_NAMES = (
    ("pfetl-analytics-studio.exe", "PFETL Analytics Studio.exe")
    if sys.platform == "win32"
    else ("pfetl-analytics-studio", "PFETL Analytics Studio")
)
_SERVER_CLI_NAME = "pfetl-studio-server.exe" if sys.platform == "win32" else "pfetl-studio-server"
_MAIN_CLI_NAME = "pfetl-studio.exe" if sys.platform == "win32" else "pfetl-studio"


@dataclass(frozen=True)
class StudioCommand:
    """Resolved command prefix and origin label for launching Studio in server mode."""

    argv_prefix: list[str]
    source: str


def _command_for_explicit_path(path_str: str, source: str) -> StudioCommand | None:
    """Build a StudioCommand for a user-selected or discovered executable file."""
    candidate = Path(path_str).expanduser()
    if not candidate.is_file():
        return None
    name_lower = candidate.name.lower()
    if "pfetl-studio-server" in name_lower:
        return StudioCommand(argv_prefix=[str(candidate)], source=source)
    return StudioCommand(argv_prefix=[str(candidate), "--cli"], source=source)


def _resolve_frozen_bundled() -> StudioCommand | None:
    """Locate Studio bundled inside or alongside a PyInstaller frozen Core executable."""
    search_roots: list[Path] = [Path(sys.executable).resolve().parent]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass is not None:
        meipass_path = Path(str(meipass)).resolve()
        if meipass_path not in search_roots:
            search_roots.append(meipass_path)

    for root in search_roots:
        studio_dir = root / "studio"
        for exe_name in _STUDIO_EXE_NAMES:
            cmd = _command_for_explicit_path(str(studio_dir / exe_name), "bundled")
            if cmd is not None:
                return cmd
    return None


def _resolve_global_cli() -> StudioCommand | None:
    """Locate a globally installed `pfetl-studio-server` or `pfetl-studio` CLI on PATH."""
    server_bin = shutil.which("pfetl-studio-server")
    if server_bin:
        return StudioCommand(argv_prefix=[server_bin], source="global-cli")
    main_bin = shutil.which("pfetl-studio")
    if main_bin:
        return StudioCommand(argv_prefix=[main_bin, "--cli"], source="global-cli")
    return None


def _resolve_installed_package() -> StudioCommand | None:
    """Locate Studio installed in the active Python environment."""
    scripts_dir = Path(sys.executable).resolve().parent
    for cli_name, needs_cli_flag in ((_SERVER_CLI_NAME, False), (_MAIN_CLI_NAME, True)):
        candidate = scripts_dir / cli_name
        if candidate.is_file():
            prefix = [str(candidate), "--cli"] if needs_cli_flag else [str(candidate)]
            return StudioCommand(argv_prefix=prefix, source="installed-env")

    if importlib.util.find_spec("pfetl_analytics_studio") is not None:
        return StudioCommand(
            argv_prefix=[sys.executable, "-m", "pfetl_analytics_studio.cli", "--cli"],
            source="installed-module",
        )
    return None


def _resolve_dev_sibling() -> StudioCommand | None:
    """Locate Studio in a sibling development repository checkout."""
    repo_root = Path(__file__).resolve().parents[4]
    sibling_root = repo_root.parent / "pfetl-analytics-studio"
    if not sibling_root.is_dir():
        return None

    for exe_name in _STUDIO_EXE_NAMES:
        dist_exe = sibling_root / "dist" / exe_name
        cmd = _command_for_explicit_path(str(dist_exe), "dev-dist")
        if cmd is not None:
            return cmd

    venv_scripts = sibling_root / ".venv" / ("Scripts" if sys.platform == "win32" else "bin")
    venv_server = venv_scripts / _SERVER_CLI_NAME
    if venv_server.is_file():
        return StudioCommand(argv_prefix=[str(venv_server)], source="dev-venv")
    return None


def resolve_studio_executable(
    configured_path: str | None = None,
    *,
    prefer_global_cli: bool = False,
) -> StudioCommand | None:
    """Resolve the Studio server launch command without relying on PATH for packaged Core.

    Parameters
    ----------
    configured_path : str | None, optional
        Optional user-selected Studio executable path from preferences.
    prefer_global_cli : bool, default=False
        When True (and not running from a frozen packaged Core), prefer a globally
        installed `pfetl-studio-server` / `pfetl-studio` CLI over other non-bundled sources.

    Returns
    -------
    StudioCommand | None
        Resolved command prefix and source label, or None if Studio is unavailable.
    """
    is_frozen = bool(getattr(sys, "frozen", False) or getattr(sys, "_MEIPASS", None))

    if is_frozen:
        if configured_path and not prefer_global_cli:
            custom_cmd = _command_for_explicit_path(configured_path, "user-selected")
            if custom_cmd is not None:
                return custom_cmd
        if prefer_global_cli:
            global_cmd = _resolve_global_cli()
            if global_cmd is not None:
                return global_cmd
        bundled = _resolve_frozen_bundled()
        if bundled is not None:
            return bundled
        if configured_path:
            custom_cmd = _command_for_explicit_path(configured_path, "user-selected")
            if custom_cmd is not None:
                return custom_cmd
        return _resolve_global_cli()

    env_override = os.environ.get("PFETL_STUDIO_EXE")
    if env_override and not configured_path:
        env_cmd = _command_for_explicit_path(env_override, "env-override")
        if env_cmd is not None:
            return env_cmd

    if configured_path:
        custom_cmd = _command_for_explicit_path(configured_path, "user-selected")
        if custom_cmd is not None:
            return custom_cmd

    if prefer_global_cli:
        global_cmd = _resolve_global_cli()
        if global_cmd is not None:
            return global_cmd

    installed_cmd = _resolve_installed_package()
    if installed_cmd is not None:
        return installed_cmd

    if not prefer_global_cli:
        global_cmd = _resolve_global_cli()
        if global_cmd is not None:
            return global_cmd

    return _resolve_dev_sibling()
