"""Executable resolver for PFETL Analytics Studio across runtime environments.

Owns
----
- Resolving the Studio server command across packaged distributions, user-selected
  executable paths, Windows registry installs, global CLI installs, installed Python
  packages, and sibling development workspaces.
- Normalizing dual-launcher bundles so windowed selections route through the
  matching console endpoint without silently falling back to unrelated installs.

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

__all__ = [
    "DiscoveredStudio",
    "StudioBundleError",
    "StudioCommand",
    "discover_studio_executables",
    "resolve_studio_executable",
]

_CONSOLE_CLI_NAME = "pfetl-studio.exe" if sys.platform == "win32" else "pfetl-studio"
_WINDOWED_EXE_NAME = (
    "PFETL Analytics Studio.exe" if sys.platform == "win32" else "PFETL Analytics Studio"
)
_LEGACY_CLI_EXE_NAME = (
    "pfetl-analytics-studio.exe" if sys.platform == "win32" else "pfetl-analytics-studio"
)
_SERVER_CLI_NAME = "pfetl-studio-server.exe" if sys.platform == "win32" else "pfetl-studio-server"
_STUDIO_EXE_NAMES = (_CONSOLE_CLI_NAME, _LEGACY_CLI_EXE_NAME, _WINDOWED_EXE_NAME)
_STUDIO_REG_KEY = r"Software\PFETL\Studio"
_STUDIO_REG_INSTALL_DIR = "InstallDir"


class StudioBundleError(RuntimeError):
    """Raised when a recognized dual-launcher Studio bundle is missing its console endpoint."""


@dataclass(frozen=True)
class StudioCommand:
    """Resolved command prefix and origin label for launching Studio in server mode."""

    argv_prefix: list[str]
    source: str


def _is_dual_bundle_dir(directory: Path) -> bool:
    """Return True when directory matches the OneDir layout containing ``_internal``."""
    return (directory / "_internal").is_dir()


def _command_for_explicit_path(path_str: str, source: str) -> StudioCommand | None:
    """Build a StudioCommand for a user-selected or discovered executable file.

    When a windowed Studio launcher inside a recognized dual-launcher bundle is
    supplied, normalize to its sibling console executable. If that console
    sibling is missing, raise ``StudioBundleError`` instead of falling through.
    """
    candidate = Path(path_str).expanduser()
    if not candidate.is_file():
        return None
    name_lower = candidate.name.lower()
    if "pfetl-studio-server" in name_lower:
        return StudioCommand(argv_prefix=[str(candidate)], source=source)

    if name_lower == _WINDOWED_EXE_NAME.lower() and _is_dual_bundle_dir(candidate.parent):
        console_peer = candidate.parent / _CONSOLE_CLI_NAME
        if console_peer.is_file():
            return StudioCommand(argv_prefix=[str(console_peer), "--cli"], source=source)
        raise StudioBundleError(
            f"Analytics Studio bundle at '{candidate.parent}' is incomplete: "
            f"missing console executable '{_CONSOLE_CLI_NAME}'. Reinstall or repair Studio."
        )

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


def _resolve_installed_registry() -> StudioCommand | None:
    """Locate an installed Studio console executable via the per-user Windows registry."""
    if sys.platform != "win32":
        return None
    try:
        import winreg  # pylint: disable=import-outside-toplevel

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _STUDIO_REG_KEY) as key:
            install_dir_raw, _ = winreg.QueryValueEx(key, _STUDIO_REG_INSTALL_DIR)
    except OSError:
        return None
    if not isinstance(install_dir_raw, str) or not install_dir_raw.strip():
        return None
    install_dir = Path(install_dir_raw.strip())
    if not install_dir.is_absolute():
        return None
    bin_console = install_dir / "bin" / _CONSOLE_CLI_NAME
    if bin_console.is_file():
        return StudioCommand(argv_prefix=[str(bin_console), "--cli"], source="installed-registry")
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
    scripts_dir = Path(os.path.abspath(sys.executable)).parent
    for cli_name, needs_cli_flag in ((_SERVER_CLI_NAME, False), (_CONSOLE_CLI_NAME, True)):
        candidate = scripts_dir / cli_name
        if candidate.is_file():
            prefix = [str(candidate), "--cli"] if needs_cli_flag else [str(candidate)]
            return StudioCommand(argv_prefix=prefix, source="installed-env")

    if importlib.util.find_spec("pfetl_analytics_studio") is not None:
        return StudioCommand(
            argv_prefix=[
                os.path.abspath(sys.executable),
                "-m",
                "pfetl_analytics_studio.cli",
                "--cli",
            ],
            source="installed-module",
        )
    return None


def _resolve_dev_sibling() -> StudioCommand | None:
    """Locate Studio in a sibling development repository checkout."""
    repo_root = Path(__file__).resolve().parents[4]
    sibling_root = repo_root.parent / "pfetl-analytics-studio"
    if not sibling_root.is_dir():
        return None

    onedir_console = (
        sibling_root / "dist" / "windows" / "PFETL Analytics Studio" / _CONSOLE_CLI_NAME
    )
    if onedir_console.is_file():
        return StudioCommand(argv_prefix=[str(onedir_console), "--cli"], source="dev-dist")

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


@dataclass(frozen=True)
class DiscoveredStudio:
    """Discovered Studio executable candidate surfaced in operator selectors."""

    executable_path: str
    source: str
    label: str


_SOURCE_LABELS: dict[str, str] = {
    "bundled": "Bundled",
    "installed-registry": "Installed",
    "installed-default": "Installed",
    "global-cli": "PATH",
    "installed-env": "Python Env",
    "dev-dist": "Dev Build",
    "dev-venv": "Dev Venv",
    "user-selected": "Recent",
}


def _resolve_default_installed() -> StudioCommand | None:
    """Locate Studio at the standard per-user Windows installation directory."""
    if sys.platform != "win32":
        return None
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return None
    bin_console = Path(local_app_data) / "Programs" / "PFETL" / "Studio" / "bin" / _CONSOLE_CLI_NAME
    if bin_console.is_file():
        return StudioCommand(argv_prefix=[str(bin_console), "--cli"], source="installed-default")
    return None


def discover_studio_executables(
    recent_paths: list[str] | None = None,
) -> list[DiscoveredStudio]:
    """Enumerate unique available Studio executable candidates across known locations.

    Performs fast filesystem, registry, and PATH checks without spawning subprocesses.
    """
    candidates: list[StudioCommand] = []

    is_frozen = bool(getattr(sys, "frozen", False) or getattr(sys, "_MEIPASS", None))
    if is_frozen:
        try:
            bundled = _resolve_frozen_bundled()
            if bundled is not None:
                candidates.append(bundled)
        except StudioBundleError:
            pass

    for probe in (
        _resolve_installed_registry,
        _resolve_default_installed,
        _resolve_global_cli,
        _resolve_installed_package,
        _resolve_dev_sibling,
    ):
        try:
            found = probe()
        except StudioBundleError:
            found = None
        if found is not None and found.source != "installed-module":
            candidates.append(found)

    for raw_path in recent_paths or ():
        try:
            custom = _command_for_explicit_path(raw_path, "user-selected")
        except StudioBundleError:
            custom = None
        if custom is not None:
            candidates.append(custom)

    seen: set[str] = set()
    discovered: list[DiscoveredStudio] = []
    for cmd in candidates:
        exe_path = cmd.argv_prefix[0]
        norm_key = os.path.normcase(os.path.abspath(exe_path))
        if norm_key in seen:
            continue
        seen.add(norm_key)
        tag = _SOURCE_LABELS.get(cmd.source, cmd.source)
        discovered.append(
            DiscoveredStudio(
                executable_path=exe_path,
                source=cmd.source,
                label=f"[{tag}] {os.path.basename(exe_path)} — {exe_path}",
            )
        )
    return discovered


def _resolve_auto_installed() -> StudioCommand | None:
    """Resolve Studio via PATH, the Windows per-user registry, or default install folder."""
    global_cmd = _resolve_global_cli()
    if global_cmd is not None:
        return global_cmd
    reg_cmd = _resolve_installed_registry()
    if reg_cmd is not None:
        return reg_cmd
    return _resolve_default_installed()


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

    Raises
    ------
    StudioBundleError
        When a recognized dual-launcher bundle is missing its console peer executable.
    """
    is_frozen = bool(getattr(sys, "frozen", False) or getattr(sys, "_MEIPASS", None))

    if is_frozen:
        if configured_path and not prefer_global_cli:
            custom_cmd = _command_for_explicit_path(configured_path, "user-selected")
            if custom_cmd is not None:
                return custom_cmd
        if prefer_global_cli:
            global_cmd = _resolve_auto_installed()
            if global_cmd is not None:
                return global_cmd
        bundled = _resolve_frozen_bundled()
        if bundled is not None:
            return bundled
        if configured_path:
            custom_cmd = _command_for_explicit_path(configured_path, "user-selected")
            if custom_cmd is not None:
                return custom_cmd
        return _resolve_auto_installed()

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
        global_cmd = _resolve_auto_installed()
        if global_cmd is not None:
            return global_cmd

    installed_cmd = _resolve_installed_package()
    if installed_cmd is not None:
        return installed_cmd

    if not prefer_global_cli:
        global_cmd = _resolve_auto_installed()
        if global_cmd is not None:
            return global_cmd

    return _resolve_dev_sibling()
