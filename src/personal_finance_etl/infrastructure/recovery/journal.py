"""Shared read-only guards for unresolved restore journals and stranded backup artifacts.

Owns
----
- Canonical restore journal and operation-specific backup naming constants.
- Read-only discovery of unresolved restore journals and stranded backup files.
- Fail-closed guard preventing startup, control-plane open, backup, or restore while
  an interrupted swap requires operator inspection.

Does not own
-------------
- Performing snapshot extraction, rename swaps, or rollbacks (owned by restore.py).
- Deleting or modifying recovery artifacts (strictly read-only).
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = [
    "BACKUP_MARKER",
    "JOURNAL_PREFIX",
    "JOURNAL_SUFFIX",
    "assert_no_unresolved_restore_state",
    "find_stranded_restore_backups",
    "find_unresolved_restore_journals",
]

JOURNAL_PREFIX = ".pfetl_restore_journal."
JOURNAL_SUFFIX = ".json"
BACKUP_MARKER = ".restore_bak."


def find_unresolved_restore_journals(base_path: str | os.PathLike[str]) -> list[Path]:
    """Return sorted unresolved restore journal files found inside base_path."""
    directory = Path(base_path) if base_path else Path(".")
    if not directory.is_dir():
        return []
    return sorted(
        directory / name
        for name in os.listdir(directory)
        if name.startswith(JOURNAL_PREFIX) and name.endswith(JOURNAL_SUFFIX)
    )


def find_stranded_restore_backups(base_path: str | os.PathLike[str]) -> list[Path]:
    """Return sorted stranded operation-specific restore backup files inside base_path."""
    directory = Path(base_path) if base_path else Path(".")
    if not directory.is_dir():
        return []
    return sorted(directory / name for name in os.listdir(directory) if BACKUP_MARKER in name)


def assert_no_unresolved_restore_state(
    base_path: str | os.PathLike[str],
    *,
    operation: str,
) -> None:
    """Raise RuntimeError if an interrupted restore left unresolved artifacts in base_path.

    Strictly non-mutating: preserves every journal, backup, and database file intact.
    """
    journals = find_unresolved_restore_journals(base_path)
    backups = find_stranded_restore_backups(base_path)
    if not journals and not backups:
        return

    parts: list[str] = []
    if journals:
        parts.append("journal(s): " + ", ".join(p.name for p in journals))
    if backups:
        parts.append("stranded backup file(s): " + ", ".join(p.name for p in backups))

    raise RuntimeError(
        f"Cannot proceed with {operation}: unresolved interrupted restore detected in "
        f"'{base_path}' ({'; '.join(parts)}). Preserve all files and complete operator "
        "inspection/recovery before retrying."
    )
