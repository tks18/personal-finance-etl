"""Vault synchronization application service and typed result/status DTOs."""

from __future__ import annotations

import mimetypes
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from personal_finance_etl.application.vault.identity import (
    derive_document_id,
    derive_payload_id,
    normalize_relative_path,
)
from personal_finance_etl.application.vault.period import derive_period
from personal_finance_etl.config.settings import DocumentSourceSettings, Settings
from personal_finance_etl.contracts.event_transport import EventQueue, NullEventQueue
from personal_finance_etl.contracts.lifecycle import FailureDomain
from personal_finance_etl.contracts.observability import (
    DiagnosticSeverity,
    ErrorDetails,
    EventCode,
    EventOutcome,
    PresentationKind,
)
from personal_finance_etl.infrastructure.control_plane.facade import ControlPlane
from personal_finance_etl.infrastructure.filesystem.discovery import discover_files
from personal_finance_etl.infrastructure.observability import (
    ObservabilityEmitter,
    get_global_emitter,
)

__all__ = [
    "VaultSourceSummary",
    "VaultStatus",
    "VaultSyncResult",
    "VaultSyncService",
]


@dataclass(frozen=True, slots=True)
class VaultSourceSummary:
    """Per-source synchronization outcome and counts."""

    source_id: str
    category: str
    document_type: str
    outcome: str
    discovered: int = 0
    unchanged: int = 0
    new: int = 0
    changed: int = 0
    missing: int = 0
    payloads_stored: int = 0
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class VaultSyncResult:
    """Aggregate outcome and metrics for a Vault synchronization run."""

    run_id: str | None
    outcome: str
    enabled: bool
    sources_total: int = 0
    sources_succeeded: int = 0
    sources_failed: int = 0
    documents_discovered: int = 0
    unchanged: int = 0
    new: int = 0
    changed: int = 0
    missing: int = 0
    payloads_stored: int = 0
    finished_at: str | None = None
    source_summaries: tuple[VaultSourceSummary, ...] = field(default_factory=tuple)
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class VaultStatus:
    """Read-only status snapshot for Document Vault configuration and store."""

    enabled: bool
    configured_sources: int
    total_documents: int = 0
    active_documents: int = 0
    missing_documents: int = 0
    stored_sources: int = 0
    last_run_id: str | None = None
    last_outcome: str | None = None
    last_finished_at: str | None = None


class VaultSyncService:
    """Orchestrates incremental Document Vault synchronization and read-only status."""

    def __init__(
        self,
        cfg: Settings,
        status_queue: EventQueue | None = None,
        emitter: ObservabilityEmitter | None = None,
    ) -> None:
        self.cfg = cfg
        self.status_queue = status_queue or NullEventQueue()
        self.emitter = emitter or get_global_emitter()

    def _create_control_plane(self) -> ControlPlane:
        return ControlPlane(
            self.cfg.database.target_db_base_path,
            self.cfg.database.raw_document_store_name,
        )

    def sync(self) -> VaultSyncResult:
        """Execute an incremental Document Vault synchronization run."""
        if not self.cfg.documents.enabled:
            return VaultSyncResult(
                run_id=None,
                outcome="SKIPPED",
                enabled=False,
                finished_at=datetime.now().isoformat(timespec="seconds"),
            )

        cp = self._create_control_plane()
        run_id: str | None = None
        try:
            cp.open()
            cp.db.ensure_schema()
            cp.documents.recover_stale_vault_runs()
            run_id = cp.documents.start_vault_run(cfg_json=self.cfg.model_dump_json())

            self.emitter.emit_event(
                event_code=EventCode.VAULT_SYNC_START,
                message=f"Starting Vault sync for {len(self.cfg.documents.sources)} source(s).",
                component="vault",
                operation="sync",
                entity_type="vault_run",
                entity_id=run_id,
                outcome=EventOutcome.STARTED,
            )

            summaries = [self._sync_source(cp, run_id, src) for src in self.cfg.documents.sources]
            result = self._aggregate_result(run_id, summaries)
            cp.documents.finish_vault_run(
                run_id,
                result.outcome,
                {
                    "sources_total": result.sources_total,
                    "sources_succeeded": result.sources_succeeded,
                    "sources_failed": result.sources_failed,
                    "documents_discovered": result.documents_discovered,
                    "unchanged": result.unchanged,
                    "new": result.new,
                    "changed": result.changed,
                    "missing": result.missing,
                    "payloads_stored": result.payloads_stored,
                },
            )
            self.emitter.emit_event(
                event_code=EventCode.VAULT_SYNC_COMPLETED,
                message=(
                    f"Vault sync {result.outcome}: "
                    f"{result.new} new, {result.changed} changed, "
                    f"{result.unchanged} unchanged, {result.missing} missing."
                ),
                component="vault",
                operation="sync",
                entity_type="vault_run",
                entity_id=run_id,
                rows=result.documents_discovered,
                outcome=EventOutcome.FAILED
                if result.outcome == "FAILED"
                else EventOutcome.COMPLETED,
            )
            return result
        except Exception as exc:
            if run_id is not None and cp.db.is_open:
                cp.documents.log_vault_failure(
                    run_id,
                    source_id=None,
                    document_id=None,
                    stage="VAULT_SYNC",
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    failure_domain=FailureDomain.SQLITE_COMMIT,
                )
                cp.documents.finish_vault_run(
                    run_id,
                    "FAILED",
                    {"sources_total": len(self.cfg.documents.sources)},
                )
            self.emitter.emit_event(
                event_code=EventCode.VAULT_SYNC_COMPLETED,
                message=f"Vault sync FAILED: {exc}",
                severity=DiagnosticSeverity.ERROR,
                presentation_kind=PresentationKind.FAILURE,
                outcome=EventOutcome.FAILED,
                error=ErrorDetails(
                    exception_type=type(exc).__name__,
                    exception_message=str(exc),
                    failure_domain=FailureDomain.SQLITE_COMMIT,
                    traceback_summary="",
                ),
                component="vault",
                operation="sync",
                entity_type="vault_run",
                entity_id=run_id,
            )
            return VaultSyncResult(
                run_id=run_id,
                outcome="FAILED",
                enabled=True,
                sources_total=len(self.cfg.documents.sources),
                sources_failed=len(self.cfg.documents.sources),
                finished_at=datetime.now().isoformat(timespec="seconds"),
                error_message=str(exc),
            )
        finally:
            cp.close()

    def _sync_source(
        self,
        cp: ControlPlane,
        run_id: str,
        src: DocumentSourceSettings,
    ) -> VaultSourceSummary:
        """Synchronize a single configured document source with isolated failure handling."""
        try:
            candidates = discover_files(
                src.path, recursive=src.recursive, extensions=src.extensions
            )
        except OSError as exc:
            cp.documents.log_vault_failure(
                run_id,
                source_id=src.id,
                document_id=None,
                stage="VAULT_DISCOVERY",
                error_type=type(exc).__name__,
                error_message=str(exc),
                failure_domain=FailureDomain.SOURCE_DISCOVERY,
            )
            self.emitter.emit_event(
                event_code=EventCode.VAULT_SOURCE_SYNC,
                message=f"Vault source '{src.id}' discovery failed: {exc}",
                severity=DiagnosticSeverity.ERROR,
                outcome=EventOutcome.FAILED,
                error=ErrorDetails(
                    exception_type=type(exc).__name__,
                    exception_message=str(exc),
                    failure_domain=FailureDomain.SOURCE_DISCOVERY,
                    traceback_summary="",
                ),
                component="vault",
                operation="source_sync",
                entity_type="vault_source",
                entity_id=src.id,
            )
            return VaultSourceSummary(
                source_id=src.id,
                category=src.category,
                document_type=src.type,
                outcome="FAILED",
                error_message=str(exc),
            )

        existing_by_id = {
            doc["document_id"]: doc for doc in cp.documents.list_documents_for_source(src.id)
        }
        seen_ids: set[str] = set()
        counts = {"unchanged": 0, "new": 0, "changed": 0, "missing": 0, "payloads_stored": 0}
        traversal_complete = True

        for file_path in candidates:
            ok = self._process_candidate(
                cp, run_id, src, file_path, existing_by_id, seen_ids, counts
            )
            if not ok:
                traversal_complete = False

        if traversal_complete:
            now = datetime.now().isoformat(timespec="seconds")
            for doc_id, prev in existing_by_id.items():
                if doc_id not in seen_ids and prev["status"] == "ACTIVE":
                    cp.documents.mark_document_missing(doc_id, run_id, now)
                    counts["missing"] += 1
                    self.emitter.emit_event(
                        event_code=EventCode.VAULT_DOCUMENT_MISSING,
                        message=f"Vault document marked MISSING: {doc_id}",
                        component="vault",
                        operation="mark_missing",
                        entity_type="vault_document",
                        entity_id=doc_id,
                    )

        outcome = "SUCCESS" if traversal_complete else "PARTIAL"
        self.emitter.emit_event(
            event_code=EventCode.VAULT_SOURCE_SYNC,
            message=(
                f"Vault source '{src.id}' {outcome}: "
                f"{len(candidates)} discovered, {counts['new']} new, "
                f"{counts['changed']} changed, {counts['unchanged']} unchanged, "
                f"{counts['missing']} missing."
            ),
            component="vault",
            operation="source_sync",
            entity_type="vault_source",
            entity_id=src.id,
            rows=len(candidates),
        )
        return VaultSourceSummary(
            source_id=src.id,
            category=src.category,
            document_type=src.type,
            outcome=outcome,
            discovered=len(candidates),
            unchanged=counts["unchanged"],
            new=counts["new"],
            changed=counts["changed"],
            missing=counts["missing"],
            payloads_stored=counts["payloads_stored"],
        )

    def _process_candidate(  # pylint: disable=too-many-arguments,too-many-locals
        self,
        cp: ControlPlane,
        run_id: str,
        src: DocumentSourceSettings,
        file_path: str,
        existing_by_id: dict[str, dict[str, Any]],
        seen_ids: set[str],
        counts: dict[str, int],
    ) -> bool:
        """Process one discovered file; return False if an OS/read error occurred."""
        rel_path = normalize_relative_path(file_path, src.path)
        doc_id = derive_document_id(src.id, rel_path)
        seen_ids.add(doc_id)
        now = datetime.now().isoformat(timespec="seconds")

        try:
            stat = os.stat(file_path)
            existing = existing_by_id.get(doc_id)
            if (
                existing is not None
                and existing["file_size_bytes"] == stat.st_size
                and existing["file_mtime_ns"] == stat.st_mtime_ns
            ):
                if existing["status"] == "MISSING":
                    cp.documents.mark_document_active(doc_id, run_id, now)
                counts["unchanged"] += 1
                return True

            payload_id = derive_payload_id(file_path)
            if not payload_id:
                raise FileNotFoundError(f"File vanished before hashing: '{file_path}'.")

            if not cp.documents.payload_exists(payload_id):
                raw_bytes = Path(file_path).read_bytes()
                if cp.documents.insert_payload_if_absent(
                    payload_id, payload_id, len(raw_bytes), raw_bytes, now
                ):
                    counts["payloads_stored"] += 1
        except OSError as exc:
            cp.documents.log_vault_failure(
                run_id,
                source_id=src.id,
                document_id=doc_id,
                stage="VAULT_FILE_READ",
                error_type=type(exc).__name__,
                error_message=str(exc),
                failure_domain=FailureDomain.SOURCE_DISCOVERY,
            )
            return False

        file_name = os.path.basename(file_path)
        ext = Path(file_name).suffix.lower().lstrip(".")
        mime_type, _ = mimetypes.guess_type(file_name)
        period = derive_period(src.period, rel_path, file_name)

        cp.documents.upsert_document_with_metadata(
            document_id=doc_id,
            source_id=src.id,
            category=src.category,
            document_type=src.type,
            file_name=file_name,
            relative_path=rel_path,
            extension=ext,
            mime_type=mime_type,
            file_size_bytes=stat.st_size,
            file_mtime_ns=stat.st_mtime_ns,
            sha256=payload_id,
            payload_id=payload_id,
            document_date=period.document_date,
            period_start=period.period_start,
            period_end=period.period_end,
            calendar_year=period.calendar_year,
            financial_year=period.financial_year,
            assessment_year=period.assessment_year,
            run_id=run_id,
            observed_at=now,
            metadata=dict(src.metadata),
        )

        if existing is None:
            counts["new"] += 1
            self.emitter.emit_event(
                event_code=EventCode.VAULT_DOCUMENT_STORED,
                message=f"Vault document stored: {doc_id}",
                component="vault",
                operation="store_document",
                entity_type="vault_document",
                entity_id=doc_id,
            )
        elif existing["sha256"] != payload_id:
            counts["changed"] += 1
            self.emitter.emit_event(
                event_code=EventCode.VAULT_DOCUMENT_CHANGED,
                message=f"Vault document changed: {doc_id}",
                component="vault",
                operation="update_document",
                entity_type="vault_document",
                entity_id=doc_id,
            )
        else:
            counts["unchanged"] += 1
        return True

    @staticmethod
    def _aggregate_result(run_id: str, summaries: list[VaultSourceSummary]) -> VaultSyncResult:
        sources_total = len(summaries)
        sources_failed = sum(1 for s in summaries if s.outcome == "FAILED")
        sources_succeeded = sources_total - sources_failed

        if sources_total == 0 or sources_failed == 0:
            outcome = "SUCCESS"
        elif sources_succeeded > 0:
            outcome = "PARTIAL"
        else:
            outcome = "FAILED"

        return VaultSyncResult(
            run_id=run_id,
            outcome=outcome,
            enabled=True,
            sources_total=sources_total,
            sources_succeeded=sources_succeeded,
            sources_failed=sources_failed,
            documents_discovered=sum(s.discovered for s in summaries),
            unchanged=sum(s.unchanged for s in summaries),
            new=sum(s.new for s in summaries),
            changed=sum(s.changed for s in summaries),
            missing=sum(s.missing for s in summaries),
            payloads_stored=sum(s.payloads_stored for s in summaries),
            finished_at=datetime.now().isoformat(timespec="seconds"),
            source_summaries=tuple(summaries),
        )

    def get_status(self) -> VaultStatus:
        """Return read-only Vault status without acquiring write locks or reading BLOBs."""
        db_path = (
            Path(self.cfg.database.target_db_base_path) / self.cfg.database.raw_document_store_name
        )
        base_status = VaultStatus(
            enabled=self.cfg.documents.enabled,
            configured_sources=len(self.cfg.documents.sources),
        )
        if not db_path.exists():
            return base_status

        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            conn.execute("PRAGMA query_only = ON;")
            tables = {
                str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "cp_documents" not in tables:
                return base_status

            total = int(conn.execute("SELECT COUNT(*) FROM cp_documents").fetchone()[0])
            active = int(
                conn.execute(
                    "SELECT COUNT(*) FROM cp_documents WHERE status = 'ACTIVE'"
                ).fetchone()[0]
            )
            missing = int(
                conn.execute(
                    "SELECT COUNT(*) FROM cp_documents WHERE status = 'MISSING'"
                ).fetchone()[0]
            )
            sources = int(
                conn.execute("SELECT COUNT(DISTINCT source_id) FROM cp_documents").fetchone()[0]
            )

            last_run_id: str | None = None
            last_outcome: str | None = None
            last_finished_at: str | None = None
            if "cp_vault_runs" in tables:
                row = conn.execute(
                    """
                    SELECT run_id, status, finished_at
                    FROM cp_vault_runs
                    ORDER BY started_at DESC, rowid DESC
                    LIMIT 1
                    """
                ).fetchone()
                if row is not None:
                    last_run_id, last_outcome, last_finished_at = row[0], row[1], row[2]

            return VaultStatus(
                enabled=self.cfg.documents.enabled,
                configured_sources=len(self.cfg.documents.sources),
                total_documents=total,
                active_documents=active,
                missing_documents=missing,
                stored_sources=sources,
                last_run_id=last_run_id,
                last_outcome=last_outcome,
                last_finished_at=last_finished_at,
            )
        finally:
            conn.close()
