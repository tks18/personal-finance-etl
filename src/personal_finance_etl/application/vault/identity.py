"""Deterministic identity derivation for Vault documents and payloads.

Windows Case-Sensitivity Policy
-------------------------------
Relative paths preserve their original case (with POSIX ``/`` separators and no
leading ``./``) when deriving ``document_id = SHA256(source_id + ":" + relative_path)``.
This avoids silent cross-platform collisions while remaining invariant under
source-root relocation.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
from pathlib import Path

from personal_finance_etl.infrastructure.control_plane.hashing import compute_file_hash

__all__ = ["derive_document_id", "derive_payload_id", "normalize_relative_path"]


def normalize_relative_path(
    file_path: str | os.PathLike[str], source_root: str | os.PathLike[str]
) -> str:
    """Compute a POSIX-normalized relative path from ``source_root`` to ``file_path``.

    Raises
    ------
    ValueError
        If ``file_path`` is not located under ``source_root``.
    """
    file_p = Path(os.fspath(file_path))
    root_p = Path(os.fspath(source_root))
    rel = file_p.relative_to(root_p)
    normalized = posixpath.normpath(rel.as_posix()).lstrip("./")
    if not normalized or normalized == ".":
        raise ValueError(
            f"Path '{file_path}' does not resolve to a relative file under '{source_root}'."
        )
    return normalized


def derive_document_id(source_id: str, normalized_relative_path: str) -> str:
    """Derive a stable logical document ID from ``source_id`` and ``normalized_relative_path``."""
    if not source_id or not normalized_relative_path:
        raise ValueError("source_id and normalized_relative_path must be non-empty.")
    payload = f"{source_id}:{normalized_relative_path}".encode()
    return hashlib.sha256(payload).hexdigest()


def derive_payload_id(file_path: str | os.PathLike[str]) -> str:
    """Derive content-addressed payload ID (SHA-256) using the shared streaming helper."""
    return compute_file_hash(os.fspath(file_path))
