# pylint: skip-file
"""Windows OneDir, Inno Setup installer, and portable ZIP packaging helpers."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

PE_SUBSYSTEM_WINDOWS_GUI = 2
PE_SUBSYSTEM_WINDOWS_CUI = 3

REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = REPO_ROOT / "main.spec"
ISS_PATH = REPO_ROOT / "packaging" / "windows" / "core.iss"
VERSION_INFO_PATH = REPO_ROOT / "version_info.txt"
WINDOWS_DIST_ROOT = REPO_ROOT / "dist" / "windows"
ONEDIR_BUNDLE_DIR = WINDOWS_DIST_ROOT / "PFETL"
RELEASE_DIR = WINDOWS_DIST_ROOT / "release"
CONSOLE_EXE_NAME = "PFETL.exe"
DESKTOP_EXE_NAME = "PFETL Desktop.exe"


def get_project_version(repo_root: Path = REPO_ROOT) -> str:
    """Read authoritative project version from pyproject.toml."""
    pyproject_data = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    return str(pyproject_data["project"]["version"])


def read_pe_subsystem(exe_path: Path) -> int:
    """Read the PE Optional Header Subsystem field from a Windows executable."""
    data = exe_path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError(f"Not a valid PE executable (missing MZ header): {exe_path}")
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_offset + 24 > len(data) or data[pe_offset : pe_offset + 4] != b"PE\x00\x00":
        raise ValueError(f"Not a valid PE executable (missing PE signature): {exe_path}")
    opt_header_offset = pe_offset + 24
    if opt_header_offset + 70 > len(data):
        raise ValueError(f"Truncated PE optional header: {exe_path}")
    magic = struct.unpack_from("<H", data, opt_header_offset)[0]
    if magic not in (0x10B, 0x20B):
        raise ValueError(f"Unsupported PE optional header magic 0x{magic:x}: {exe_path}")
    return int(struct.unpack_from("<H", data, opt_header_offset + 68)[0])


def _verify_version_info_matches(expected_version: str, version_info_path: Path = VERSION_INFO_PATH) -> None:
    """Ensure version_info.txt reports the same FileVersion and ProductVersion."""
    text = version_info_path.read_text(encoding="utf-8")
    for key in ("FileVersion", "ProductVersion"):
        match = re.search(rf"StringStruct\('{key}',\s*'([^']+)'\)", text)
        if not match:
            raise ValueError(f"Missing {key} entry in {version_info_path}")
        if match.group(1) != expected_version:
            raise ValueError(
                f"{key} mismatch in {version_info_path}: found {match.group(1)!r}, "
                f"expected {expected_version!r}"
            )


def write_sha256_file(artifact_path: Path) -> Path:
    """Compute SHA-256 digest and write a sibling ``.sha256`` checksum file."""
    digest = hashlib.sha256()
    with artifact_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    checksum_path = Path(f"{artifact_path}.sha256")
    checksum_path.write_text(f"{digest.hexdigest()}  {artifact_path.name}\n", encoding="utf-8")
    return checksum_path


def find_iscc() -> Path:
    """Locate the Inno Setup compiler without relying on hardcoded machine paths."""
    env_override = os.environ.get("ISCC_PATH")
    if env_override:
        candidate = Path(env_override)
        if candidate.is_file():
            return candidate
        raise FileNotFoundError(f"ISCC_PATH does not point to an existing file: {candidate}")

    on_path = shutil.which("ISCC.exe") or shutil.which("iscc")
    if on_path:
        return Path(on_path)

    for base_env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base_val = os.environ.get(base_env)
        if not base_val:
            continue
        base_path = Path(base_val)
        for rel in (
            "Inno Setup 7/ISCC.exe",
            "Inno Setup 6/ISCC.exe",
            "Programs/Inno Setup 7/ISCC.exe",
            "Programs/Inno Setup 6/ISCC.exe",
        ):
            candidate = base_path / rel
            if candidate.is_file():
                return candidate

    if sys.platform == "win32":
        import winreg

        uninstall_roots = (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
            ),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        )
        for hive, root_key in uninstall_roots:
            try:
                with winreg.OpenKey(hive, root_key) as root:
                    sub_idx = 0
                    while True:
                        try:
                            sub_name = winreg.EnumKey(root, sub_idx)
                        except OSError:
                            break
                        sub_idx += 1
                        try:
                            with winreg.OpenKey(root, sub_name) as sub:
                                disp, _ = winreg.QueryValueEx(sub, "DisplayName")
                                if "inno setup" not in str(disp).lower():
                                    continue
                                loc, _ = winreg.QueryValueEx(sub, "InstallLocation")
                                candidate = Path(str(loc)) / "ISCC.exe"
                                if candidate.is_file():
                                    return candidate
                        except OSError:
                            continue
            except OSError:
                continue

    raise FileNotFoundError(
        "Inno Setup compiler (ISCC.exe) not found. Install Inno Setup or set ISCC_PATH."
    )


def verify_onedir_bundle(bundle_dir: Path = ONEDIR_BUNDLE_DIR, expected_version: str | None = None) -> None:
    """Validate that the OneDir bundle contains both launchers, one payload, and matching metadata."""
    version = expected_version or get_project_version()
    console_exe = bundle_dir / CONSOLE_EXE_NAME
    desktop_exe = bundle_dir / DESKTOP_EXE_NAME
    internal_dir = bundle_dir / "_internal"

    for required in (console_exe, desktop_exe, internal_dir):
        if not required.exists():
            raise FileNotFoundError(f"Incomplete OneDir bundle — missing: {required}")

    console_sub = read_pe_subsystem(console_exe)
    desktop_sub = read_pe_subsystem(desktop_exe)
    if console_sub != PE_SUBSYSTEM_WINDOWS_CUI:
        raise ValueError(
            f"Expected console PE subsystem ({PE_SUBSYSTEM_WINDOWS_CUI}) for {console_exe.name}, "
            f"got {console_sub}."
        )
    if desktop_sub != PE_SUBSYSTEM_WINDOWS_GUI:
        raise ValueError(
            f"Expected Windows GUI PE subsystem ({PE_SUBSYSTEM_WINDOWS_GUI}) for {desktop_exe.name}, "
            f"got {desktop_sub}."
        )

    _verify_version_info_matches(version)

    proc = subprocess.run(
        [str(console_exe), "--version"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"{console_exe.name} --version failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )
    expected_out = f"pfetl v{version}"
    if proc.stdout.strip() != expected_out:
        raise ValueError(
            f"CLI version mismatch: got {proc.stdout.strip()!r}, expected {expected_out!r}"
        )


def build_onedir() -> int:
    """Build and verify the PyInstaller OneDir dual-launcher bundle."""
    version = get_project_version()
    _verify_version_info_matches(version)

    work_dir = REPO_ROOT / "build" / "windows"
    if ONEDIR_BUNDLE_DIR.exists():
        shutil.rmtree(ONEDIR_BUNDLE_DIR)
    if work_dir.exists():
        shutil.rmtree(work_dir)
    WINDOWS_DIST_ROOT.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "-y",
        "--distpath",
        str(WINDOWS_DIST_ROOT),
        "--workpath",
        str(work_dir),
        str(SPEC_PATH),
    ]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, check=False)
    if proc.returncode != 0:
        return proc.returncode

    verify_onedir_bundle(ONEDIR_BUNDLE_DIR, expected_version=version)
    print(f"Verified OneDir bundle at: {ONEDIR_BUNDLE_DIR}")
    return 0


def build_portable() -> int:
    """Package the verified OneDir bundle into a versioned portable ZIP with checksum."""
    version = get_project_version()
    verify_onedir_bundle(ONEDIR_BUNDLE_DIR, expected_version=version)
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)

    archive_path = RELEASE_DIR / f"PFETL-Core-{version}-windows-x64-portable.zip"
    if archive_path.exists():
        archive_path.unlink()

    with zipfile.ZipFile(archive_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(ONEDIR_BUNDLE_DIR.rglob("*")):
            if file_path.is_file():
                arcname = Path("PFETL") / file_path.relative_to(ONEDIR_BUNDLE_DIR)
                zf.write(file_path, arcname=str(arcname))

    checksum_path = write_sha256_file(archive_path)
    print(f"Built portable archive: {archive_path}")
    print(f"Wrote checksum: {checksum_path}")
    return 0


def build_installer() -> int:
    """Compile the Inno Setup per-user installer from the verified OneDir bundle."""
    version = get_project_version()
    verify_onedir_bundle(ONEDIR_BUNDLE_DIR, expected_version=version)
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)

    iscc = find_iscc()
    if not ISS_PATH.is_file():
        raise FileNotFoundError(f"Installer script missing: {ISS_PATH}")

    setup_base_name = f"PFETL-Core-{version}-windows-x64-setup"
    cmd = [
        str(iscc),
        f"/DAppVersion={version}",
        f"/DSourceDir={ONEDIR_BUNDLE_DIR}",
        f"/DOutputDir={RELEASE_DIR}",
        f"/DOutputBaseFilename={setup_base_name}",
        str(ISS_PATH),
    ]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, check=False)
    if proc.returncode != 0:
        return proc.returncode

    setup_exe = RELEASE_DIR / f"{setup_base_name}.exe"
    if not setup_exe.is_file():
        raise FileNotFoundError(f"Expected installer output missing: {setup_exe}")
    checksum_path = write_sha256_file(setup_exe)
    print(f"Built installer: {setup_exe}")
    print(f"Wrote checksum: {checksum_path}")
    return 0


def build_windows() -> int:
    """Run OneDir build, Inno Setup installer build, and portable ZIP build sequentially."""
    for step in (build_onedir, build_installer, build_portable):
        rc = step()
        if rc != 0:
            return rc
    return 0
