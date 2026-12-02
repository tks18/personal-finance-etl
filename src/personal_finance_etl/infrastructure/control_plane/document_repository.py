"""Document Vault repository for canonical documents, metadata, and content-addressed payloads.

Owns
----
- Transactional persistence for ``cp_documents``, ``cp_document_metadata``, and ``cp_document_payloads``.
- Typed scalar serialization for dynamic metadata (``text``, ``integer``, ``decimal``, ``boolean``, ``date``).
- Content-addressed payload deduplication and non-BLOB catalog/status queries.

Does not own
-------------
- Analytical artifact registry or ``cp_file_registry`` (owned by ``artifact_repository``).
- Filesystem traversal or period parsing (owned by ``filesystem.discovery`` and ``application.vault``).
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from personal_finance_etl.contracts.lifecycle import FailureDomain
from personal_finance_etl.infrastructure.control_plane.connection import SQLiteManager

__all__ = ["DocumentRepository"]

_DOCUMENT_COLUMNS = (
    "document_id, source_id, category, document_type, file_name, relative_path, "
    "extension, mime_type, file_size_bytes, file_mtime_ns, sha256, payload_id, "
    "document_date, period_start, period_end, calendar_year, financial_year, "
    "assessment_year, status, first_seen_run_id, first_seen_at, last_seen_run_id, "
    "last_seen_at, last_changed_run_id, last_changed_at"
)


def _serialize_metadata_value(value: Any) -> tuple[str, str]:
    """Serialize a scalar metadata value into ``(value_text, value_type)``."""
    if isinstance(value, bool):
        return ("true" if value else "false", "boolean")
    if isinstance(value, int):
        return (str(value), "integer")
    if isinstance(value, (float, Decimal)):
        return (str(value), "decimal")
    if isinstance(value, date):
        return (value.isoformat(), "date")
    return (str(value), "text")


def _row_to_document_dict(row: tuple[Any, ...]) -> dict[str, Any]:
    keys = [k.strip() for k in _DOCUMENT_COLUMNS.split(",")]
    return dict(zip(keys, row, strict=True))


class DocumentRepository:
    """Repository owning ``cp_documents``, ``cp_document_metadata``, and ``cp_document_payloads``."""

    def __init__(self, db: SQLiteManager) -> None:
        self.db = db

    def get_document(self, document_id: str) -> dict[str, Any] | None:
        """Fetch a single canonical document record by ``document_id``."""
        row = self.db.conn.execute(
            f"SELECT {_DOCUMENT_COLUMNS} FROM cp_documents WHERE document_id = ?",
            (document_id,),
        ).fetchone()
        return _row_to_document_dict(row) if row is not None else None

    def get_document_by_path(self, source_id: str, relative_path: str) -> dict[str, Any] | None:
        """Fetch a single canonical document record by ``(source_id, relative_path)``."""
        row = self.db.conn.execute(
            f"SELECT {_DOCUMENT_COLUMNS} FROM cp_documents WHERE source_id = ? AND relative_path = ?",
            (source_id, relative_path),
        ).fetchone()
        return _row_to_document_dict(row) if row is not None else None

    def list_documents_for_source(self, source_id: str) -> list[dict[str, Any]]:
        """List all known documents for ``source_id`` without reading payload BLOBs."""
        rows = self.db.conn.execute(
            f"SELECT {_DOCUMENT_COLUMNS} FROM cp_documents WHERE source_id = ? ORDER BY relative_path",
            (source_id,),
        ).fetchall()
        return [_row_to_document_dict(r) for r in rows]

    def get_document_metadata(self, document_id: str) -> dict[str, tuple[str, str]]:
        """Return ``{metadata_key: (value_text, value_type)}`` for ``document_id``."""
        rows = self.db.conn.execute(
            "SELECT metadata_key, value_text, value_type FROM cp_document_metadata WHERE document_id = ?",
            (document_id,),
        ).fetchall()
        return {str(k): (str(v), str(t)) for k, v, t in rows}

    def payload_exists(self, payload_id: str) -> bool:
        """Return True if ``payload_id`` is already stored in ``cp_document_payloads``."""
        row = self.db.conn.execute(
            "SELECT 1 FROM cp_document_payloads WHERE payload_id = ? LIMIT 1",
            (payload_id,),
        ).fetchone()
        return row is not None

    def insert_payload_if_absent(
        self,
        payload_id: str,
        sha256: str,
        byte_size: int,
        file_bytes: bytes,
        created_at: str,
    ) -> bool:
        """Insert a content-addressed payload if absent. Returns True if inserted."""
        with self.db.atomic():
            cursor = self.db.conn.execute(
                """
                INSERT OR IGNORE INTO cp_document_payloads (
                    payload_id, sha256, byte_size, file_bytes, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (payload_id, sha256, byte_size, file_bytes, created_at),
            )
            return cursor.rowcount == 1

    def get_payload_bytes(self, payload_id: str) -> bytes | None:
        """Retrieve raw payload bytes by ``payload_id``."""
        row = self.db.conn.execute(
            "SELECT file_bytes FROM cp_document_payloads WHERE payload_id = ?",
            (payload_id,),
        ).fetchone()
        return bytes(row[0]) if row is not None and row[0] is not None else None

    def upsert_document_with_metadata(  # pylint: disable=too-many-arguments
        self,
        *,
        document_id: str,
        source_id: str,
        category: str,
        document_type: str,
        file_name: str,
        relative_path: str,
        extension: str,
        mime_type: str | None,
        file_size_bytes: int,
        file_mtime_ns: int,
        sha256: str,
        payload_id: str,
        document_date: str | None,
        period_start: str | None,
        period_end: str | None,
        calendar_year: int | None,
        financial_year: str | None,
        assessment_year: str | None,
        run_id: str,
        observed_at: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Atomically upsert a canonical document and replace its dynamic metadata."""
        with self.db.atomic():
            existing = self.db.conn.execute(
                "SELECT sha256, first_seen_run_id, first_seen_at, last_changed_run_id, last_changed_at "
                "FROM cp_documents WHERE document_id = ?",
                (document_id,),
            ).fetchone()

            if existing is None:
                first_seen_run_id = run_id
                first_seen_at = observed_at
                last_changed_run_id = run_id
                last_changed_at = observed_at
            else:
                prev_sha, first_seen_run_id, first_seen_at, prev_changed_run, prev_changed_at = (
                    existing
                )
                if prev_sha != sha256:
                    last_changed_run_id = run_id
                    last_changed_at = observed_at
                else:
                    last_changed_run_id = prev_changed_run
                    last_changed_at = prev_changed_at

            self.db.conn.execute(
                """
                INSERT INTO cp_documents (
                    document_id, source_id, category, document_type, file_name,
                    relative_path, extension, mime_type, file_size_bytes, file_mtime_ns,
                    sha256, payload_id, document_date, period_start, period_end,
                    calendar_year, financial_year, assessment_year, status,
                    first_seen_run_id, first_seen_at, last_seen_run_id, last_seen_at,
                    last_changed_run_id, last_changed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id) DO UPDATE SET
                    source_id = excluded.source_id,
                    category = excluded.category,
                    document_type = excluded.document_type,
                    file_name = excluded.file_name,
                    relative_path = excluded.relative_path,
                    extension = excluded.extension,
                    mime_type = excluded.mime_type,
                    file_size_bytes = excluded.file_size_bytes,
                    file_mtime_ns = excluded.file_mtime_ns,
                    sha256 = excluded.sha256,
                    payload_id = excluded.payload_id,
                    document_date = excluded.document_date,
                    period_start = excluded.period_start,
                    period_end = excluded.period_end,
                    calendar_year = excluded.calendar_year,
                    financial_year = excluded.financial_year,
                    assessment_year = excluded.assessment_year,
                    status = 'ACTIVE',
                    last_seen_run_id = excluded.last_seen_run_id,
                    last_seen_at = excluded.last_seen_at,
                    last_changed_run_id = excluded.last_changed_run_id,
                    last_changed_at = excluded.last_changed_at
                """,
                (
                    document_id,
                    source_id,
                    category,
                    document_type,
                    file_name,
                    relative_path,
                    extension,
                    mime_type,
                    file_size_bytes,
                    file_mtime_ns,
                    sha256,
                    payload_id,
                    document_date,
                    period_start,
                    period_end,
                    calendar_year,
                    financial_year,
                    assessment_year,
                    first_seen_run_id,
                    first_seen_at,
                    run_id,
                    observed_at,
                    last_changed_run_id,
                    last_changed_at,
                ),
            )

            self.db.conn.execute(
                "DELETE FROM cp_document_metadata WHERE document_id = ?",
                (document_id,),
            )
            if metadata:
                rows = [
                    (document_id, str(k), *_serialize_metadata_value(v))
                    for k, v in metadata.items()
                ]
                self.db.conn.executemany(
                    """
                    INSERT INTO cp_document_metadata (
                        document_id, metadata_key, value_text, value_type
                    ) VALUES (?, ?, ?, ?)
                    """,
                    rows,
                )

    def mark_document_missing(self, document_id: str, run_id: str, observed_at: str) -> None:
        """Mark a document ``MISSING`` while preserving its registry row and payload."""
        with self.db.atomic():
            self.db.conn.execute(
                """
                UPDATE cp_documents
                SET status = 'MISSING', last_seen_run_id = ?, last_seen_at = ?
                WHERE document_id = ?
                """,
                (run_id, observed_at, document_id),
            )

    def mark_document_active(self, document_id: str, run_id: str, observed_at: str) -> None:
        """Mark a previously missing document ``ACTIVE``."""
        with self.db.atomic():
            self.db.conn.execute(
                """
                UPDATE cp_documents
                SET status = 'ACTIVE', last_seen_run_id = ?, last_seen_at = ?
                WHERE document_id = ?
                """,
                (run_id, observed_at, document_id),
            )

    def get_vault_summary(self) -> dict[str, Any]:
        """Return aggregate document counts by status and source without reading BLOBs."""
        total = self.db.conn.execute("SELECT COUNT(*) FROM cp_documents").fetchone()[0]
        active = self.db.conn.execute(
            "SELECT COUNT(*) FROM cp_documents WHERE status = 'ACTIVE'"
        ).fetchone()[0]
        missing = self.db.conn.execute(
            "SELECT COUNT(*) FROM cp_documents WHERE status = 'MISSING'"
        ).fetchone()[0]
        sources = self.db.conn.execute(
            "SELECT COUNT(DISTINCT source_id) FROM cp_documents"
        ).fetchone()[0]
        return {
            "total_documents": int(total),
            "active_documents": int(active),
            "missing_documents": int(missing),
            "source_count": int(sources),
        }

    @staticmethod
    def _application_version() -> str:
        try:
            return f"v{importlib.metadata.version('personal-finance-etl')}"
        except importlib.metadata.PackageNotFoundError:
            return "v-unknown"

    def start_vault_run(self, cfg_json: str | None = None) -> str:
        """Create a new Vault run in ``cp_vault_runs`` with an optional settings snapshot."""
        run_id = str(uuid.uuid4())
        now = datetime.now().isoformat(timespec="seconds")
        settings_id: str | None = None
        with self.db.atomic():
            if cfg_json:
                canonical_cfg = json.dumps(
                    json.loads(cfg_json), sort_keys=True, separators=(",", ":")
                )
                digest_cfg = hashlib.sha256(canonical_cfg.encode("utf-8")).hexdigest()
                settings_id = f"snap_set_{digest_cfg}"
                self.db.conn.execute(
                    """
                    INSERT OR IGNORE INTO cp_settings_snapshots (
                        snapshot_id, content_hash, canonical_payload, created_at
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (settings_id, digest_cfg, canonical_cfg, now),
                )
            self.db.conn.execute(
                """
                INSERT INTO cp_vault_runs (
                    run_id, started_at, status, application_version, schema_version, settings_snapshot_id
                ) VALUES (?, ?, 'STARTED', ?, ?, ?)
                """,
                (
                    run_id,
                    now,
                    self._application_version(),
                    f"v{self.db.SCHEMA_VERSION}",
                    settings_id,
                ),
            )
        return run_id

    def finish_vault_run(self, run_id: str, outcome: str, summary: dict[str, int]) -> None:
        """Finalize a Vault run with terminal outcome and aggregate counts."""
        now = datetime.now().isoformat(timespec="seconds")
        with self.db.atomic():
            cursor = self.db.conn.execute(
                """
                UPDATE cp_vault_runs
                SET finished_at = ?,
                    status = ?,
                    sources_total = ?,
                    sources_succeeded = ?,
                    sources_failed = ?,
                    documents_discovered = ?,
                    unchanged_count = ?,
                    new_count = ?,
                    changed_count = ?,
                    missing_count = ?,
                    payloads_stored = ?
                WHERE run_id = ?
                """,
                (
                    now,
                    outcome.strip().upper(),
                    summary.get("sources_total", 0),
                    summary.get("sources_succeeded", 0),
                    summary.get("sources_failed", 0),
                    summary.get("documents_discovered", 0),
                    summary.get("unchanged", 0),
                    summary.get("new", 0),
                    summary.get("changed", 0),
                    summary.get("missing", 0),
                    summary.get("payloads_stored", 0),
                    run_id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"Cannot finish unknown Vault run ID: {run_id}")

    def log_vault_failure(  # pylint: disable=too-many-arguments
        self,
        run_id: str,
        *,
        source_id: str | None,
        document_id: str | None,
        stage: str,
        error_type: str,
        error_message: str,
        failure_domain: FailureDomain,
    ) -> None:
        """Record a bounded Vault failure in ``cp_vault_run_failures``."""
        now = datetime.now().isoformat(timespec="seconds")
        with self.db.atomic():
            self.db.conn.execute(
                """
                INSERT INTO cp_vault_run_failures (
                    failure_id, run_id, source_id, document_id, stage,
                    error_type, error_message, failure_domain, occurred_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    run_id,
                    source_id,
                    document_id,
                    stage,
                    error_type,
                    error_message[:1000],
                    failure_domain.value,
                    now,
                ),
            )

    def recover_stale_vault_runs(self) -> int:
        """Mark interrupted ``STARTED`` Vault runs as ``FAILED``."""
        now = datetime.now().isoformat(timespec="seconds")
        recovered = 0
        with self.db.atomic():
            stale = self.db.conn.execute(
                "SELECT run_id, status FROM cp_vault_runs WHERE UPPER(status) = 'STARTED'"
            ).fetchall()
            for run_id, status in stale:
                cursor = self.db.conn.execute(
                    "UPDATE cp_vault_runs SET status = 'FAILED', finished_at = ? WHERE run_id = ?",
                    (now, run_id),
                )
                if cursor.rowcount == 1:
                    self.log_vault_failure(
                        run_id,
                        source_id=None,
                        document_id=None,
                        stage="RECOVERY",
                        error_type="InterruptedRunError",
                        error_message=f"Vault run left in {status} state and recovered as FAILED.",
                        failure_domain=FailureDomain.RECOVERY,
                    )
                    recovered += 1
        return recovered

    def get_latest_vault_run_summary(self) -> dict[str, Any] | None:
        """Return the most recent Vault run summary without reading BLOBs."""
        row = self.db.conn.execute(
            """
            SELECT run_id, started_at, finished_at, status,
                   sources_total, sources_succeeded, sources_failed,
                   documents_discovered, unchanged_count, new_count,
                   changed_count, missing_count, payloads_stored
            FROM cp_vault_runs
            ORDER BY started_at DESC, rowid DESC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            return None
        keys = (
            "run_id",
            "started_at",
            "finished_at",
            "outcome",
            "sources_total",
            "sources_succeeded",
            "sources_failed",
            "documents_discovered",
            "unchanged",
            "new",
            "changed",
            "missing",
            "payloads_stored",
        )
        return dict(zip(keys, row, strict=True))
