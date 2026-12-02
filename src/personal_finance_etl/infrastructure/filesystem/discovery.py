"""Generic filesystem file discovery primitive.

Owns
----
- Directory validation and deterministic file traversal (recursive or immediate).
- Case-insensitive extension filtering and temporary/lock file exclusion (`~`).
- POSIX path normalization.

Does not own
-------------
- Analytical statement categorization or Vault domain semantics.
- Control Plane persistence or file hashing.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

__all__ = ["discover_files"]


def discover_files(
    root: str | os.PathLike[str],
    recursive: bool = True,
    extensions: Sequence[str] | None = None,
) -> list[str]:
    """Discover files under ``root`` with deterministic ordering and POSIX slashes.

    Parameters
    ----------
    root : str | os.PathLike[str]
        Root directory to scan.
    recursive : bool, default=True
        Whether to traverse subdirectories recursively.
    extensions : Sequence[str] | None, default=None
        Optional case-insensitive extension allowlist (with or without leading dot).

    Returns
    -------
    list[str]
        Sorted list of normalized file paths using ``/`` separators.

    Raises
    ------
    FileNotFoundError
        If ``root`` does not exist.
    NotADirectoryError
        If ``root`` exists but is not a directory.
    """
    root_path = Path(os.fspath(root))
    if not root_path.exists():
        raise FileNotFoundError(f"Discovery root does not exist: '{root_path}'.")
    if not root_path.is_dir():
        raise NotADirectoryError(f"Discovery root is not a directory: '{root_path}'.")

    allowed_exts: set[str] | None = None
    if extensions is not None and len(extensions) > 0:
        allowed_exts = {ext.strip().lower().lstrip(".") for ext in extensions if ext.strip()}

    discovered: list[str] = []
    if recursive:
        for dirpath, _dirnames, filenames in os.walk(root_path):
            for name in filenames:
                if name.startswith("~"):
                    continue
                if allowed_exts is not None:
                    ext = Path(name).suffix.lower().lstrip(".")
                    if ext not in allowed_exts:
                        continue
                discovered.append(os.path.join(dirpath, name).replace("\\", "/"))
    else:
        with os.scandir(root_path) as entries:
            for entry in entries:
                if not entry.is_file() or entry.name.startswith("~"):
                    continue
                if allowed_exts is not None:
                    ext = Path(entry.name).suffix.lower().lstrip(".")
                    if ext not in allowed_exts:
                        continue
                discovered.append(entry.path.replace("\\", "/"))

    discovered.sort()
    return discovered
